"""Checks of the tool for frequency selective surfaces.  Run: python test_fss.py   (about a minute)"""
import collections
import math
import os
import re
import tempfile

import numpy as np

import fss
import fss_export as ex
from fss import Board, Design, Shape, Surface, bands, decibel, first

failed = []


def read(path):
    with open(path) as f:
        return f.read()


def check(name, ok, detail=""):
    print(("ok      " if ok else "FAILED  ") + name + (f"   {detail}" if detail else ""))
    if not ok:
        failed.append(name)


def refused(text, job):
    try:
        job()
    except fss.DesignError as e:
        return text in str(e)
    return False


def middle(name, p, d, w, holes=False, lattice="square", back=(), f0=12.0):
    """Best frequency straight ahead, field along x"""
    s = Surface(Shape(name, d, w), holes, p, lattice, back=back, f0=f0); f = np.linspace(0.75 * f0, 1.25 * f0, 401); T, _ = s.curve(f); return first(bands(f, T[:, 1, 1], holes), f).mid


# inputs
for text, kw in (("frequency", dict(freq=200)), ("Unknown", dict(freq=10, shape="star")), ("dielectric", dict(freq=10, back=[Board(20, 0, 1)])), ("thick", dict(freq=10, back=[Board(4, 0, 20)])), ("angle", dict(freq=10, theta=80)), ("at least", dict(freq=10, w=0.1)), ("can be up to", dict(freq=10, p=8, d=6, w=3)), ("do not fit", dict(freq=10, p=5, d=5)), ("second beam", dict(freq=10, p=40)), ("larger", dict(freq=10, p=3)), ("mm apart", dict(freq=10, layers=2, gap=0.1))):
    check(f"refused with a hint: {kw}", refused(text, lambda: Design(**kw)))

# the functions
for n, x, v in ((0, 2.404825557695773, 0.0), (1, 3.831705970207512, 0.0), (5, 10.0, -0.23406152818679363), (0, 40.0, 0.00736689058423751), (3, -2.0, -0.12894324947440206)):
    check(f"Bessel function J{n}({x:.4g})", abs(float(fss.bessel([x], 6)[n][0]) - v) < 1e-12)
for n, x, v in ((0, 0.5, math.sin(0.5) / 0.5), (1, 0.5, math.sin(0.5) / 0.25 - math.cos(0.5) / 0.5), (2, 20.0, 0.04942336049549436 - math.sin(20) / 20 - 0.0)):
    y = float(fss.spherical([x], 4)[n][0]); v = (3 / x ** 2 - 1) * math.sin(x) / x - 3 * math.cos(x) / x ** 2 if n == 2 else v; check(f"spherical Bessel function j{n}({x:g})", abs(y - v) < 1e-12)
for name in fss.SHAPES:                                                     # outlines: area by counting points, and no contact at the usual size
    s = Shape(name, 8.0, 0.8); a = np.arange(-4.5, 4.5, 0.03); X, Y = (q.ravel() for q in np.meshgrid(a, a))
    def inside(o):
        if not isinstance(o, list):
            return np.hypot(X, Y) <= o / 2
        c = np.zeros(len(X), bool)
        for i in range(len(o)):
            (x0, y0), (x1, y1) = o[i - 1], o[i]
            if y0 != y1:
                c ^= ((y0 > Y) != (y1 > Y)) & (X < (x1 - x0) * (Y - y0) / (y1 - y0) + x0)
        return c
    o = s.outline(); n = inside(o[0]) & (~inside(o[1]) if len(o) > 1 else True); check(f"outline of the {fss.SHAPES[name].lower()}", abs(np.sum(n) * 0.03 ** 2 / s.area() - 1) < 0.02 and all(abs(fss.apart(Shape(name, r, r * fss.WIDTH), 1.0, q) - fss.CLOSE) < 1e-6 for q in fss.LATTICES for r in (fss.usual(name, q),)))

# laws that hold for every surface without losses
F, G = [Board(2.2, 0, 0.5)], [Board(6.0, 0, 1.0), Board(3.0, 0, 0.4)]
for name in fss.SHAPES:
    a, b = (Surface(Shape(name, 7.5, 0.7), h, 10, "triangle", f0=12) for h in (False, True)); (T, _), (U, _) = a.solve(12, 40, 25), b.solve(12, 40, 25); e = max(abs(U[1, 1] + T[0, 0] - 1), abs(U[0, 0] + T[1, 1] - 1))
    p = [np.sum(abs(t) ** 2, 0) + np.sum(abs(r) ** 2, 0) for h in (False, True) for t, r in (Surface(Shape(name, 6.5, 0.7), h, 9, "square", F, G, f0=9).solve(9.5, 35, 20),)]; check(f"{fss.SHAPES[name].lower()}: holes and pieces add up to 1, no power is lost", e < 1e-9 and np.allclose(p, 1, atol=1e-6), f"{e:.0e} {np.abs(np.array(p) - 1).max():.0e}")
s = Shape("tripole", 7.0, 0.7); A, B = (Surface(s, False, 9, "triangle", q, r, f0=9).solve(9.5, 35, 20)[0] for q, r in ((F, G), (G, F))); check("the same transmission from the other side", np.allclose(np.abs(A), np.abs(B).T, atol=1e-6))
T, R = Surface(s, True, 9, "triangle", F, G, Board(1.05, 0, 6.0), 9).solve(9.5, 35, 20); check("two layers: no power is lost", np.allclose(np.sum(abs(T) ** 2, 0) + np.sum(abs(R) ** 2, 0), 1, atol=1e-6))
g = 14.0; one = Surface(Shape("loop", 7, 0.7), True, 9, back=[Board(3.55, 0, 0.5)], f0=9); two = Surface(Shape("loop", 7, 0.7), True, 9, back=[Board(3.55, 0, 0.5)], gap=Board(1, 0, g), f0=9); turned = Surface(Shape("loop", 7, 0.7), True, 9, front=[Board(3.55, 0, 0.5)], f0=9); worst = 0.0
for f in (8.0, 9.0, 10.0):                                                  # far apart, only the plain wave runs between the layers
    (t, r), (_, q), (T, R) = one.solve(f, 30), turned.solve(f, 30), two.solve(f, 30); w = np.exp(-2j * math.pi * f / fss.C0 * math.cos(math.radians(30)) * g)
    worst = max(worst, max(abs(T[i, i] - t[i, i] ** 2 * w / (1 - q[i, i] ** 2 * w * w)) for i in (0, 1)))
check("two layers far apart: the same as one after the other", worst < 2e-3, f"{worst:.0e}")
s = Surface(Shape("jerusalem", 7.5, 0.6), False, 9, "triangle", F, G, f0=9); f = np.linspace(4, 14, 41); T, R = s.curve(f, 50, 15); e = max(abs(s.solve(v, 50, 15)[0] - t).max() for v, t in zip(f[::8], T[::8])); check("the fast curve agrees with single frequencies", e < 1e-3, f"{e:.0e}")

# Finite elements (NGSolve), pieces of metal, 10 mm from middle to middle: best frequency in GHz
B1, B2 = [Board(3.55, 0.0027, 1.524)], [Board(3.55, 0.0027, 0.508)]
for name, d, w, lattice, back, want in (("loop", 8, 0.8, "square", (), 12.86), ("loop", 9, 1.5, "square", (), 12.71), ("loop", 8, 0.8, "triangle", (), 11.81), ("loop", 8, 0.8, "square", B1, 8.84), ("ring", 8, 0.8, "square", (), 15.98), ("ring", 8, 0.8, "triangle", (), 15.87), ("ring", 8, 0.4, "square", B2, 10.88), ("cross", 8, 0.8, "square", (), 18.35), ("cross", 9, 1.5, "square", (), 16.63), ("cross", 9, 1.5, "triangle", (), 17.55), ("jerusalem", 8, 0.8, "square", (), 12.28), ("jerusalem", 8, 0.8, "triangle", (), 12.58), ("tripole", 8, 0.8, "square", (), 18.90), ("tripole", 9, 0.5, "triangle", (), 17.07)):
    m = middle(name, 10, d, w, False, lattice, back, want); check(f"finite elements: {fss.SHAPES[name].lower()} {d} x {w} mm, {fss.LATTICES[lattice].lower()} lattice{', on a board' if back else ''}", abs(m / want - 1) < 0.01, f"{want} GHz, here {m:.2f}")
s = Surface(Shape("loop", 8, 0.8), False, 10, back=B1, f0=9)
for f, te, tm in ((7.0, -10.94, -6.17), (10.0, -8.80, -8.08)):              # the same, wave at 45 degrees: transmission in dB
    T, _ = s.solve(f, 45); check(f"finite elements: loop on a board at 45 deg, {f:g} GHz", abs(decibel(T[0, 0]) - te) < 0.8 and abs(decibel(T[1, 1]) - tm) < 0.8, f"TE {te}, here {decibel(T[0, 0]):.2f}, TM {tm}, here {decibel(T[1, 1]):.2f} dB")
for name, d, holes, want in (("disc", 8, False, 0.304), ("disc", 8, True, 0.930), ("patch", 7.5, False, 0.281), ("patch", 7.5, True, 0.925)):
    T, _ = Surface(Shape(name, d), holes, 10, back=B1, f0=16).solve(17.0); check(f"finite elements: {'hole' if holes else 'piece'}, {fss.SHAPES[name].lower()}, 17 GHz", abs(abs(T[1, 1]) - want) < 0.01, f"|S21| {want}, here {abs(T[1, 1]):.3f}")

# designs
for kw in (dict(freq=10), dict(freq=10, theta=45), dict(freq=30, shape="ring", holes=True, layers=2, foam=1.05), dict(freq=5.8, shape="jerusalem", lattice="triangle", theta=30), dict(freq=20, shape="tripole", holes=True, lattice="triangle", front=B2), dict(freq=10, shape="cross", p=11), dict(freq=14, shape="disc", holes=True), dict(freq=1.6, shape="loop", back=[Board(4.3, 0.02, 1.6)])):
    d = Design(**kw); s = d.summary(); m = sum(b.mid for b in s["bands"]) / 2; check(f"design {({k: v for k, v in kw.items() if k != 'front'})}", abs(m / d.freq - 1) < 0.002 and s["gap"] >= 0.019 * d.p and abs(s["tolerance"]) < 5, f"distance {d.p:g}, size {d.d:g}, strips {d.w:g} mm, band at {m:.3f} GHz")
d = Design(10, theta=30); a = d.angles(); check("angles", abs(a[0][1] - a[0][2]) < 1e-3 and a[0][6] < 1e-3 and a[-1][0] == 75 and a[6][2] < -30, f"{len(a)} angles, TM at 30 deg {a[6][2]:.1f} dB"); check("circular waves", fss.axial(np.eye(2)) == 0 and abs(fss.axial(np.diag([1, 0.5])) - 6.02) < 0.01 and fss.axial(np.diag([1, 0])) == 40)

# the files
for kw in (dict(freq=10, theta=30), dict(freq=24, shape="ring", holes=True, layers=2, foam=1.05), dict(freq=10, shape="tripole", lattice="triangle", front=[Board(3, 0.001, 0.25)]), dict(freq=12, shape="jerusalem", holes=True, lattice="triangle")):
    d = Design(**kw); W, H = 120.0, 90.0; P = ex.places(d, W, H); o = d.surface.shape.outline(); r = d.d / 2; check(f"panel {({k: v for k, v in kw.items() if k != 'front'})}", len(P) > 20 and max(abs(x) for x, _ in P) + 0.5 * r < W / 2 and max(abs(y) for _, y in P) + 0.5 * r < H / 2 and all(math.hypot(a[0] - b[0], a[1] - b[1]) > 0.999 * d.p for i, a in enumerate(P[:60]) for b in P[:i]), f"{len(P)} pieces or holes")
    with tempfile.TemporaryDirectory() as q:
        b = os.path.join(q, "x"); names = ex.export_all(b, d, W, H); check("  all files are written", len(names) == 9 and all(os.path.getsize(v) > 0 for v in names), ", ".join(os.path.basename(v)[1:] for v in names)); step = read(b + ".step"); use = collections.Counter(re.findall(r"ORIENTED_EDGE\('',\*,\*,(#\d+),", step)); n = len(ex.places(d, ex.PART * d.p + 0.01, ex.PART * d.p + 0.01)); L = ex.layers(d); solids = sum(1 if e else (1 if d.holes else 0) + (n if not d.holes or len(o) > 1 else 0) for _, e, _, _ in L)
        check("  STEP: every edge is used twice, all solids are there", set(use.values()) == {2} and step.count("MANIFOLD_SOLID_BREP") == solids, f"{solids} solids")
        dxf = read(b + ".dxf").split("\n"); check("  DXF", len(dxf) % 2 == 1 and sum(dxf.count(k) for k in ("CIRCLE", "POLYLINE")) == len(P) * len(o) + 1)
        g = read(b + "_copper.gbr"); check("  Gerber", g.count("D03*") == len(P) * len(o) and g.count("%LPD*%") >= 1 and g.endswith("M02*\n") and max(map(len, g.split("\n"))) < 200)
        rows = [l.split() for l in read(b + "_te.s2p").split("\n") if l and l[0] not in "!#"]; check("  Touchstone", len(rows) == 300 and all(len(v) == 9 for v in rows) and all(float(v[1]) ** 2 + float(v[3]) ** 2 < 1.0001 for v in rows)); c = read(b + "_cst.bas"); subs = re.findall(r"^Sub Step\d+$", c, re.M)
        check("  CST macro", c.count("AddToHistory") == len(subs) == len(ex.cst_steps(d)) and len(re.findall(r'L "With ', c)) == len(re.findall(r'L "End With"', c)) and f'Angle ""{"90" if d.lattice == "square" else "60"}.0""' in c and all(l.count('"') % 2 == 0 for l in c.split("\n") if not l.startswith("'")))
for kw in (dict(shape="tripole", holes=True, lattice="triangle"), dict(shape="ring", lattice="triangle"), dict(shape="loop")):
    d = Design(10, layers=2, **kw); P = ex.places(d, 150, 173); near = lambda s: {(round(x, 6) + 0.0, round(s * y, 6) + 0.0) for x, y in P}; check(f"the second panel fits behind the first when it is turned over: {kw['shape']}", near(1) == near(-1), f"{len(P)} pieces or holes")
check("a panel that is too small is refused", refused("too small", lambda: ex.places(Design(10), 3, 3)))

print("\n" + ("All checks passed." if not failed else f"{len(failed)} checks FAILED: " + "; ".join(failed))); raise SystemExit(bool(failed))
