"""Checks of the simple antennas.  Run: python test_simple_antennas.py   (a few seconds)"""
import collections
import math
import os
import re
import tempfile

import numpy as np

import simple_antennas as sa
import simple_antennas_export as ex
from simple_antennas import C0, KINDS, DesignError, Simple, band
from wire_solver import Network, decibel, swr, tip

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


def radiated(w):
    """Radiated power over input power: the gain, averaged over all directions"""
    u, g = np.polynomial.legendre.leggauss(40); p = np.arange(24) / 24 * 2 * math.pi; return float((w.gain(np.arccos(u)[:, None], p[None]).reshape(40, 24).mean(1) * g).sum() / 2)


# inputs
for text, kw in (("frequency", dict(kind=0, freq=20)), ("wire", dict(kind=0, freq=868, wire=8)), ("wire", dict(kind=1, freq=868, wire=0.1)), ("insulation", dict(kind=0, freq=868, wire=2, coat=1.5)), ("slope", dict(kind=0, freq=868, slope=80)), ("lower wires", dict(kind=0, freq=868, radials=2)), ("distance", dict(kind=2, freq=868, gap=2)), ("distance", dict(kind=3, freq=868, wire=1, gap=15)), ("straight parts", dict(kind=3, freq=868, parts=5)), ("kind", dict(kind=4, freq=868))):
    check(f"refused with a hint: {kw}", refused(text, lambda: Simple(**kw)))

# the solver
for kw in (dict(kind=0, freq=1090), dict(kind=1, freq=162), dict(kind=2, freq=868), dict(kind=3, freq=868, parts=3)):
    s = Simple(**kw); s.wire *= 1; w, z = s.solve(); lossless = Network(); lossless.nodes, lossless.pieces, lossless.radius, lossless.covered = list(w.nodes), [tuple(p) for p in w.pieces], list(w.a), list(w.covered); w2 = lossless.wires(); w2.drive(sorted({w.f[i][0] for i in w.fed})); check(f"radiated power is the input power: {KINDS[s.kind]}", abs(radiated(w2) - 1) < 0.002, f"{radiated(w2):.4f}, with copper losses {radiated(w):.4f}")
a = Simple(3, 868, 2.0, gap=10.0); sa.LEAD *= 10; b = Simple(3, 86.8, 20.0, gap=100.0); sa.LEAD /= 10; check("ten times larger works at a tenth of the frequency", abs(a.length * 10 / b.length - 1) < 1e-3 and abs(a.figures()["gain"] - b.figures()["gain"]) < 0.02, f"{a.length:.1f} and {b.length:.1f} mm")

# Exact solution of the real surface (method of moments, RWG functions, round wires with flat ends): impedance at three frequencies
for name, s, own, F, Z in (("J-pole, 2 mm wire", Simple(2, 868, 2.0, gap=8.0), dict(stub=85.0, tap=7.0, up=160.0), (840, 868, 895), (66.7 + 57.7j, 45.7 + 9.4j, 18.7 + 13.9j)),):
    s.stub, s.tap = own["stub"], own["tap"]; s.up = [own["up"] / s.lam + tip(s.a)]; z = [s.solve(f)[1] for f in F]; check(f"exact solution of the surface: {name}", all(abs((p - 50) / (p + 50) - (q - 50) / (q + 50)) < 0.05 for p, q in zip(z, Z)), ", ".join(f"{q:.0f} here {p:.0f}" for p, q in zip(z, Z)))
for l, f, exact in ((62.18, 1009, 39.7 - 33.3j), (62.18, 1090, 52.2 - 2.7j), (62.18, 1190, 73.3 + 34.3j), (68.76, 985, 51.5 - 4.1j), (68.76, 1090, 76.3 + 40.1j)):
    s = Simple(0, 1090, 2.0); s.length = l; z = s.solve(f)[1]; g = float(decibel(s.w.gain(math.pi / 2, 0.0)[0])); check(f"exact solution of the surface: ground plane, wires of {l} mm at {f} MHz", abs(z - exact) < 4 and (f != 1090 or abs(g - 1.91) < 0.05), f"{exact:.1f} here {z:.1f}, SWR {swr(exact):.2f} here {swr(z):.2f}")
for h, d, coat, er, z in ((80, 2.0, None, 1.0, 71.0 - 4.2j), (80, 0.8, None, 1.0, 67.5 - 17.4j), (80, 2.0, 3.6, 3.3, 84.1 + 38.2j), (75, 1.4, 2.8, 3.3, 63.3 - 3.5j), (75, 0.8, 2.4, 2.3, 62.2 - 3.1j)):
    s = Simple(1, 868, d, coat, er); s.length = h; q = s.solve()[1]; check(f"finite elements: dipole of 2 x {h} mm, wire {d} mm" + (f", {coat} mm with insulation" if coat else ""), abs(q - z) < 4, f"{z:.0f} here {q:.0f}")

# NEC-2 (nec2c) with the files that this tool writes: SWR where this tool has the match, gain to the horizon after the usual correction for the power balance of NEC-2
for kw, match, gain in ((dict(kind=0, freq=1090), 1.02, 1.88), (dict(kind=0, freq=162, radials=3, slope=30), 1.17, 1.76), (dict(kind=1, freq=433), 1.44, 2.14), (dict(kind=2, freq=868), 1.16, 2.26), (dict(kind=2, freq=145), 1.22, 2.24), (dict(kind=2, freq=1090, wire=1.5, gap=8.0), 1.12, 2.26), (dict(kind=3, freq=868, parts=2), 1.08, 5.01), (dict(kind=3, freq=915, parts=3), 1.07, 5.71), (dict(kind=3, freq=1090, parts=4), 1.11, 6.04), (dict(kind=3, freq=145, parts=2), 1.15, 5.06)):
    r = Simple(**kw).figures(); check(f"NEC-2: {KINDS[kw['kind']]} {({k: v for k, v in kw.items() if k != 'kind'})}", abs(r["gain"] - gain) < 0.08 and abs(r["swr"] - match) < 0.25, f"SWR {match} here {r['swr']:.2f}, gain {gain} dBi here {r['gain']:.2f}")

# designs
for kw, low, wide in ((dict(kind=0, freq=868), 1.8, 0.12), (dict(kind=0, freq=127, wire=3.0), 1.8, 0.09), (dict(kind=0, freq=868, wire=1.8, coat=3.4), 1.8, 0.12), (dict(kind=1, freq=162), 2.1, 0.06), (dict(kind=2, freq=446, wire=2.0), 2.1, 0.035), (dict(kind=2, freq=868, wire=1.4, coat=2.8), 2.0, 0.035), (dict(kind=3, freq=915, parts=2), 4.8, 0.045), (dict(kind=3, freq=1090, parts=4), 5.8, 0.045), (dict(kind=3, freq=868, wire=1.8, coat=3.4, parts=3), 5.5, 0.045), (dict(kind=3, freq=2442, parts=2), 4.4, 0.045)):
    s = Simple(**kw); r = s.summary(); rows = s.sweep(); b = band(rows, s.freq); lo, hi = b[0] or rows[0]["freq"], b[1] or rows[-1]["freq"]; check(f"design {KINDS[s.kind]} {({k: v for k, v in kw.items() if k != 'kind'})}", r["swr"] < (1.1 if s.kind != 1 else 1.5) and r["gain"] > low and (hi - lo) / s.freq > wide and r["uneven"] < 1.7, f"SWR {r['swr']:.2f}, gain {r['gain']:.1f} dBi, SWR below 2 from {lo:.0f} to {hi:.0f} MHz, height {s.height():.0f} mm")
s, c = Simple(0, 868, 1.8), Simple(0, 868, 1.8, 3.4); check("insulation makes the wires shorter", 0.92 < c.length / s.length < 0.97, f"{s.length:.1f} and {c.length:.1f} mm")

# the files
for kw in (dict(kind=0, freq=1090), dict(kind=0, freq=162, radials=3, slope=0, coat=5.0), dict(kind=1, freq=433), dict(kind=2, freq=868), dict(kind=2, freq=2442, wire=1.5), dict(kind=3, freq=915, parts=3, wire=1.8, coat=3.4)):
    s = Simple(**kw); body = ex.solids(s); check(f"closed surfaces: {KINDS[s.kind]} {({k: v for k, v in kw.items() if k != 'kind'})}", all(closed(T) and volume(T) > 0 for T in body.values())); part = ex.printed(s)
    if s.kind >= 2:
        l = s.bends()[1]; T = ex.tube(ex.paths(s)[0][1], s.wire / 2, s.bend(), sides=60, steps=30); check("  length of the wire", abs(volume(T) / (math.pi * s.wire ** 2 / 4 * l) - 1) < 0.004, f"{l:.1f} mm")
    if part is not None:
        check("  closed surface of the printed part, flat on the bed", closed(part) and volume(part) > 0 and abs(part[..., 2].min()) < 1e-6)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "x"); names = ex.export_all(p, s, [s.figures()]); check("  all files are written", all(os.path.getsize(n) > 0 for n in names) and len(names) == (8 if s.kind else 7), ", ".join(os.path.basename(n)[1:] for n in names)); step = read(p + ".step"); use = collections.Counter(re.findall(r"ORIENTED_EDGE\('',\*,\*,(#\d+)", step)); n = len(body)
        check("  STEP: every edge joins two faces", len(use) == step.count("EDGE_CURVE") and set(use.values()) == {2} and step.count("MANIFOLD_SOLID_BREP") == n, f"{step.count('ADVANCED_FACE')} faces, {n} solids")
        with open(p + ".stl", "rb") as f:
            q = f.read()
        check("  STL: length of the file", len(q) == 84 + 50 * int(np.frombuffer(q[80:84], "<u4")[0])); nec = read(p + ".nec"); check("  NEC file: starts with its comments and ends with EN", nec.startswith("CM ") and nec.rstrip().endswith("EN") and len(re.findall(r"^GW ", nec, re.M)) == len(ex.nec_wires(s)[0])); macro = read(p + "_cst.bas"); text = re.findall(r'^  L "(.*)"$', macro, re.M); e = 0.25 if s.kind < 2 else 0.15
        check("  CST macro: the same commands as the direct link", [t.replace('""', '"') for t in text] == [r for _, c in ex.cst_steps(s, (1 - e) * s.freq, (1 + e) * s.freq) for r in c.strip().split("\n")]); check("  list for the workshop", len(read(p + "_list.csv").strip().split("\n")) == 1 + len(ex.workshop(s)))

print("\nAll checks passed." if not failed else f"\n{len(failed)} failed: " + ", ".join(failed)); raise SystemExit(bool(failed))
