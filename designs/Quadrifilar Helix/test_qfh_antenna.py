"""Checks of the quadrifilar helix antenna.  Run: python test_qfh_antenna.py   (a few seconds)"""
import collections
import math
import os
import re
import tempfile

import numpy as np

import qfh_antenna_export as ex
from qfh_antenna import C0, DesignError, Loop, Quadrifilar, band
from wire_solver import Wires, decibel, swr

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
    except DesignError as e:
        return text in str(e)
    return False


def closed(T):
    """Every edge belongs to two triangles that run through it in opposite directions"""
    key = lambda p: tuple(np.round(p, 5) + 0.0); n = collections.Counter((key(t[i - 1]), key(t[i])) for t in T for i in range(3)); return all(v == 1 and n.get((q, p)) == 1 for (p, q), v in n.items())


def volume(T):
    return float(np.sum(T[:, 0] * np.cross(T[:, 1], T[:, 2])) / 6)


# inputs
for text, kw in (("frequency", dict(freq=20)), ("thick", dict(freq=137.5, wire=30)), ("thick", dict(freq=137.5, wire=1)), ("insulation", dict(freq=137.5, wire=3, coat=2)), ("width", dict(freq=137.5, ratio=0.1)), ("corners", dict(freq=137.5, bend=2)), ("corners", dict(freq=137.5, bend=90)), ("polarisation", dict(freq=137.5, hand=2))):
    check(f"refused with a hint: {kw}", refused(text, lambda: Quadrifilar(**kw)))
check("refused with a hint: a mast of 20 mm for pipe of 8 mm", refused("mast", lambda: ex.Head(Quadrifilar(137.5), 20)))

# the solver
q = Quadrifilar(137.5); w = q.solve(); u, g = np.polynomial.legendre.leggauss(40); p = np.arange(24) / 24 * 2 * math.pi; power = float((w.gain(np.arccos(u)[:, None], p[None]).reshape(40, 24).mean(1) * g).sum() / 2); check("radiated power is the input power", abs(power - 1) < 0.01, f"{power:.4f}, the rest heats the copper")
a, b = Quadrifilar(137.5, 8.0, bend=16), Quadrifilar(1375, 0.8, bend=1.6); check("ten times smaller works at ten times the frequency", abs(a.small.H / b.small.H / 10 - 1) < 1e-3 and abs(a.large.H / b.large.H / 10 - 1) < 1e-3, f"{a.small.H:.1f} and {b.small.H:.2f} mm")
a, b = Quadrifilar(137.5), Quadrifilar(137.5, hand=1); check("the left-hand antenna is a mirror image", abs(a.small.H - b.small.H) < 1e-3 and abs(a.figures()["low"] - b.figures()["low"]) < 0.01)

# Exact solution of the real surface (method of moments, RWG functions).  The large loop hangs a little lower than here, so that the arms do not touch at the top
for d, r, ratio, x, drop, z, gain in ((8, 15, 0.44, (686.0, 719.9), 12.8, 32.4 - 13.2j, 4.80), (3.2, 6, 0.44, (681.0, 708.7), 5.12, 33.3 - 9.7j, 4.82), (16, 25, 0.36, (756.1, 793.4), 25.6, 27.0 - 14.0j, 4.48)):
    lam = C0 / 137.5; P, S, feed = [], [], []
    for i, h in enumerate(x):
        l = Loop(h / lam, ratio * h / lam, r / lam, 1, i * math.pi / 2); o = len(P); feed.append(o); P += list(l.pieces(max(1, math.ceil((l.R - l.r) / 0.03)), max(1, math.ceil(math.pi / 2 * l.r / 0.009)), 14) - [0, 0, i * drop / lam]); n = len(P) - o; S += [(o + j, o + (j + 1) % n) for j in range(n)]
    w = Wires(P, S, d / 2 / lam); y = w.drive(feed); right, left = w.circular(0.0, 0.0); check(f"exact solution of the surface: pipe of {d} mm, width {ratio} of the height", abs(y - z) < 1.5 and abs(decibel(right[0]) - gain) < 0.06 and decibel(left[0] / right[0]) < -40, f"{z:.1f} here {y:.1f} ohm, gain {gain} here {decibel(right[0]):.2f} dBic, wrong sense at the sizes of this tool {decibel(left[0] / right[0]):.0f} dB")

# NEC-2 (nec2c) with the files that this tool writes.  Gain after the usual correction for the power balance of NEC-2.  NEC-2 finds right-hand circular waves for hand = 0
for kw, match, gain, low in ((dict(freq=137.5), 1.54, 4.80, 0.03), (dict(freq=437), 1.54, 4.80, 0.03), (dict(freq=1575.42), 1.49, 4.77, 0.04), (dict(freq=145.9, ratio=0.6), 1.45, 5.09, -0.31)):
    q = Quadrifilar(**kw); r = q.figures(); a, b = q._mean(q.solve(), 10.0); both = float(decibel(a[0] + b[0])); check(f"NEC-2: {kw}", abs(r["swr"] - match) < 0.1 and abs(r["gain"] - gain) < 0.08 and abs(both - low) < 0.1, f"SWR {match} here {r['swr']:.2f}, gain straight up {gain} here {r['gain']:.2f}, 10 degrees above the horizon {low} here {both:.2f} dBi")

# designs
for kw in (dict(freq=137.5), dict(freq=137.5, wire=3.5, coat=5.0), dict(freq=137.5, wire=8.1, coat=10.3), dict(freq=145.9, wire=4.0, ratio=0.3), dict(freq=437, wire=2.0, ratio=0.6, hand=1), dict(freq=1575.42), dict(freq=60, wire=15.0)):
    q = Quadrifilar(**kw); r = q.summary(); b = band(q.sweep(), q.freq, "axial", 3); check(f"design {kw}", r["axial"] < 0.01 and r["swr"] < 2.1 and 4 < r["gain"] < 5.3 and r["low"] > -1 and r["behind"] < -5 and q.small.H < q.large.H, f"heights {q.small.H:.1f} and {q.large.H:.1f} mm, SWR {r['swr']:.2f}, gain {r['gain']:.1f} dBic, at 10 degrees {r['low']:.1f} dBic")

# the files
for kw in (dict(freq=137.5), dict(freq=137.5, wire=3.5, coat=5.0, hand=1, ratio=0.35), dict(freq=437), dict(freq=1575.42)):
    q = Quadrifilar(**kw); body = ex.solids(q); check(f"closed surfaces: {kw}", all(closed(T) and volume(T) > 0 for T in body.values()))
    for l, n in ((q.small, "small"), (q.large, "large")):
        T = ex.tube(q, l, q.wire / 2, 60); check(f"  length of the wire, {n} loop", abs(volume(T) / (math.pi * q.wire ** 2 / 4 * q.marks(l)[1]) - 1) < 0.005, f"{q.marks(l)[1]:.1f} mm")
    h = ex.Head(q) if q.freq < 1000 else None; check("  no head for such a small antenna", refused("too small", lambda: ex.Head(q))) if not h else check("  head and lid: closed surfaces, flat on the bed", closed(h.body) and closed(h.lid) and volume(h.body) > 0 and volume(h.lid) > 0 and abs(h.printed()[..., 2].min()) < 1e-6, f"mast of {h.mast:g} mm, {'four screws' if h.screws else 'no screws'}")
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "x"); names = ex.export_all(p, q, [q.figures()]); check("  all files are written", all(os.path.getsize(n) > 0 for n in names) and len(names) == (8 if h else 7), ", ".join(os.path.basename(n)[1:] for n in names)); step = read(p + ".step"); use = collections.Counter(re.findall(r"ORIENTED_EDGE\('',\*,\*,(#\d+)", step))
        check("  STEP: every edge joins two faces", len(use) == step.count("EDGE_CURVE") and set(use.values()) == {2} and step.count("MANIFOLD_SOLID_BREP") == 2, f"{step.count('ADVANCED_FACE')} faces, 2 solids")
        with open(p + ".stl", "rb") as f:
            t = f.read()
        check("  STL: length of the file", len(t) == 84 + 50 * int(np.frombuffer(t[80:84], "<u4")[0])); nec = read(p + ".nec"); check("  NEC file: starts with its comments and ends with EN", nec.startswith("CM ") and nec.rstrip().endswith("EN") and len(re.findall(r"^GW ", nec, re.M)) > 60); text = re.findall(r'^  L "(.*)"$', read(p + "_cst.bas"), re.M)
        check("  CST macro: the same commands as the direct link", [t.replace('""', '"') for t in text] == [r for _, c in ex.cst_steps(q, 0.85 * q.freq, 1.15 * q.freq) for r in c.strip().split("\n")]); check("  list for the workshop", len(read(p + "_list.csv").strip().split("\n")) == 1 + len(ex.workshop(q, h)))

print("\nAll checks passed." if not failed else f"\n{len(failed)} failed: " + ", ".join(failed)); raise SystemExit(bool(failed))
