"""Checks of the phased array designer.  Run: python test_phased_array.py   (about 20 seconds)"""
import collections
import math
import os
import re
import tempfile

import numpy as np

import phased_array as pa
import phased_array_export as ex
from phased_array import Cell, Panel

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
    except pa.DesignError as e:
        return text in str(e)
    return False


def closed(T):
    """Every edge belongs to two triangles that run through it in opposite directions"""
    key = lambda p: tuple(np.round(p, 5) + 0.0); n = collections.Counter((key(t[i - 1]), key(t[i])) for t in T for i in range(3)); return all(v == 1 and n.get((q, p)) == 1 for (p, q), v in n.items())


volume = lambda T: float(np.sum(T[:, 0] * np.cross(T[:, 1], T[:, 2])) / 6)
db = lambda v: 10 * math.log10(v)
level = lambda g: 20 * math.log10(abs(g) + 1e-9)

# inputs
for text, kw in (("frequency", dict(freq=0.5)), ("patches in a row", dict(freq=10, nx=1)), ("rows", dict(freq=10, ny=65)), ("distance", dict(freq=10, step=30)), ("dielectric", dict(freq=10, eps=12)), ("loss tangent", dict(freq=10, tan=0.2)), ("thick", dict(freq=10, h=5)), ("bits", dict(freq=10, bits=1)), ("steered", dict(freq=10, theta=80))):
    check(f"refused with a hint: {kw}", refused(text, lambda: Panel(**kw)))

# the solver
for n, x, v in ((0, 2.404825557695773, 0.0), (1, 3.831705970207512, 0.0), (5, 10.0, -0.23406152818679363), (0, 40.0, 0.00736689058423751), (2, 0.05, 0.00031243490091988454)):
    check(f"Bessel function J{n}({x:.4g})", abs(float(pa.bessel([x], 6)[n][0]) - v) < 1e-12)
c = Cell(15.0, 13.0, 7.2, 1.6, 0.3, 1.524, 3.55)
for u, v, f in ((0.0, 0.0, 10.0), (0.5, 0.2, 10.0), (0.0, 0.8, 9.0), (-0.3, 0.6, 11.0)):
    z, out = c.solve(u, v, f, 0.0); w = c.solve(-u, -v, f, 0.0)[0]; check(f"without losses all power leaves, direction {u} {v} at {f:g} GHz", abs(out / (0.5 * z.real) - 1) < 1e-6, f"{out / (0.5 * z.real):.7f}"); check("  the opposite direction gives the same impedance", abs(z - w) < 1e-6 * abs(z))

# Finite elements (NGSolve): one patch of the finished 10 GHz panel between periodic walls, with its coaxial line.  S11 in dB
p = Panel(10); e = p.element
for f, t, want in ((9.5, 0, -8.1), (9.75, 0, -13.8), (10.25, 0, -13.7), (10.5, 0, -8.4), (10, 30, -19.9), (10, 45, -12.7), (10, 60, -6.1)):
    g = level(e.port(t, 0, f)[0]); check(f"finite elements: {f:g} GHz, steered {t} deg along the rows", abs(g - want) < 1.1, f"{want} dB, here {g:.1f}")
# Complete panel of 8 x 8 patches with all couplings and edges (method of moments): gain in dBi
for t, q, want in ((0, 0, 22.94), (15, 0, 22.76), (30, 0, 22.14), (30, 90, 22.15), (45, 0, 20.84), (45, 45, 21.02), (45, 90, 20.92)):
    p.steer(t, q); g = db(float(p.gain_uv(*pa.direction(t, q)))); check(f"complete panel, steered {t} deg, direction {q}", abs(g - want) < 0.4, f"{want} dBi, here {g:.2f}")

# the beam
for side in pa.TAPERS[1:]:
    a = pa.taylor(24, side); t = np.linspace(0, math.pi, 6001); F = abs(np.exp(1j * np.outer(t, np.arange(24))) @ a) ** 2; k = int(np.argmax((F[1:] > F[:-1]))); check(f"amplitudes for side lobes of {side} dB", abs(db(F[0] / F[k:].max()) - side) < 1.5, f"{db(F[0] / F[k:].max()):.1f} dB")
p = Panel(10, 12, 6, side=25, theta=35, phi=110); n = 401; G = p.sky_map(n); q = np.linspace(-1, 1, n); i, j = np.unravel_index(int(np.argmax(G)), G.shape); u, v = pa.direction(35, 110); check("the beam points where it should", math.hypot(q[i] - u, q[j] - v) < 0.03, f"{q[i]:.3f} {q[j]:.3f}, wanted {u:.3f} {v:.3f}")
U, V = np.meshgrid(q, q, indexing="ij"); W = np.hypot(U, V); total = float(np.sum(np.where(W < 0.999, G / np.sqrt(np.maximum(1 - W * W, 1e-6)), 0)) * (q[1] - q[0]) ** 2 / (4 * math.pi)); check("not more power leaves than goes in", 0.8 < total < 1.0, f"{total:.3f}"); s = p.summary(); check("figures", s["side"] > 20 and 0.9 < s["efficiency"] < 1 and s["s11"] < -10, f"gain {s['gain']:.1f} dBi, side lobe {s['side']:.1f} dB, efficiency {s['efficiency']:.3f}")
q = Panel(10, bits=2, theta=20, phi=30); check("phase shifters with 2 bits have steps of 90 deg", bool(np.all(np.abs(q.phase / 90 - np.round(q.phase / 90)) < 1e-9))); check("  they cost gain", q.summary()["gain"] < Panel(10, theta=20, phi=30).summary()["gain"] - 0.3)
q = Panel(10, step=24); check("patches far apart give a second beam", q.grating(0) < 20 and Panel(10, step=13.5).grating(0) == 90, f"from {q.grating(0):g} deg")
for kw in (dict(freq=28, nx=16, ny=16), dict(freq=2.4, nx=4, ny=4, eps=4.3, tan=0.02, h=1.6), dict(freq=12, eps=2.2, tan=0.0009, h=0.787), dict(freq=1.6, eps=2.2, tan=0.0009, h=3.175), dict(freq=20, eps=6.15, tan=0.0025, h=0.635)):
    q = Panel(**kw); g = level(q.element.port(0)[0]); b = pa.band(q.sweep(), q.freq); check(f"design {kw}", g < -40 and b is not None, f"patch {q.element.side:.2f} mm, pin at {q.element.feed:.2f} mm, gain {q.summary()['gain']:.1f} dBi, S11 {g:.0f} dB")

# the files
for kw in (dict(freq=10, nx=4, ny=3, theta=30, phi=20), dict(freq=28, nx=2, ny=5, bits=3, side=20, theta=40, phi=90)):
    p = Panel(**kw); S = ex.solids(p); W, H, r, R, below = ex.sizes(p); n = p.nx * p.ny; k = 8 * math.sin(math.pi / 8); area = 4 * W * H; want = {"board": (area - n * k * r * r) * p.h, "ground plane": (area - n * k * R * R) * ex.FOIL, "patches": n * p.element.side ** 2 * ex.FOIL, "pins": n * k * r * r * (p.h + below)}
    check(f"closed surfaces: {kw}", all(closed(T) for T in S.values())); check("  volumes", all(abs(volume(S[q]) / want[q] - 1) < 1e-6 for q in want))
    with tempfile.TemporaryDirectory() as d:
        b = os.path.join(d, "x"); names = ex.export_all(b, p); check("  all files are written", len(names) == 12 and all(os.path.getsize(q) > 0 for q in names), ", ".join(os.path.basename(q)[1:] for q in names)); step = read(b + ".step"); use = collections.Counter(re.findall(r"ORIENTED_EDGE\('',\*,\*,(#\d+)", step)); check("  STEP: every edge joins two faces", len(use) == step.count("EDGE_CURVE") and set(use.values()) == {2} and step.count("MANIFOLD_SOLID_BREP") == 2 * n + 2, f"{2 * n + 2} solids")
        with open(b + ".stl", "rb") as f:
            q = f.read()
        check("  STL: length of the file", len(q) == 84 + 50 * int(np.frombuffer(q[80:84], "<u4")[0])); at = [(int(x) / 1e6, int(y) / 1e6) for x, y in re.findall(r"^X(-?\d+)Y(-?\d+)D03\*$", read(b + "_top.gbr"), re.M)]; check("  Gerber: patches", np.allclose(at, ex.places(p), atol=1e-5)); at = [(int(x) / 1e6 - p.element.feed, int(y) / 1e6) for x, y in re.findall(r"^X(-?\d+)Y(-?\d+)D03\*$", read(b + "_ground.gbr"), re.M)]; check("  Gerber: openings and rings", np.allclose(at, ex.places(p) * 2, atol=1e-5))
        at = [(float(x) - p.element.feed, float(y)) for x, y in re.findall(r"^X(-?[\d.]+)Y(-?[\d.]+)$", read(b + ".drl"), re.M)]; check("  drill file", np.allclose(at, ex.places(p), atol=1e-3)); q = read(b + ".dxf"); check("  DXF: outline, patches, pins and openings", q.count("POLYLINE") == n + 1 and q.count("CIRCLE") == 2 * n and q.rstrip().endswith("EOF"))
        rows = [list(map(float, l.split(","))) for l in read(b + "_phases.csv").strip().split("\n")[1:]]; w = np.array([l[5] * np.exp(1j * math.radians(l[7])) * np.exp(2j * math.pi / p.lam * (l[3] * pa.direction(p.theta, p.phi)[0] + l[4] * pa.direction(p.theta, p.phi)[1])) for l in rows]); check("  phases: all patches add up in the beam", len(rows) == n and abs(w.sum()) > (0.999 if not p.bits else 0.96) * abs(w).sum())
        for name, steps in (("cell", ex.cell_steps(p)), ("panel", ex.panel_steps(p))):
            check(f"  CST macro of the {name}: the same commands as the steps", [q.replace('""', '"') for q in re.findall(r'^  L "(.*)"$', read(f"{b}_{name}_cst.bas"), re.M)] == [l for _, c in steps for l in c.strip().split("\n")])
        check("  CST macro of the panel: a port and a phase for every patch", read(b + "_panel_cst.bas").count(".PortNumber") == n == read(b + "_panel_cst.bas").count(".ExcitationPortMode"))
p = Panel(10, 40, 40); check("more than 1024 patches: board files only", refused("1024", lambda: ex.solids(p)))
with tempfile.TemporaryDirectory() as d:
    check("  the other files are written", len(ex.export_all(os.path.join(d, "x"), p)) == 9)

print("\nAll checks passed." if not failed else f"\n{len(failed)} failed: " + ", ".join(failed)); raise SystemExit(bool(failed))
