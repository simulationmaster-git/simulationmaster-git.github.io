"""Checks of the helical antenna designer.  Run: python test_helix_antenna.py   (about 20 seconds)"""
import collections
import math
import os
import re
import tempfile

import numpy as np

import helix_antenna as ha
import helix_antenna_export as ex
from helix_antenna import Helix, Solution, wire_path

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
    except ha.DesignError as e:
        return text in str(e)
    return False


def closed(T):
    """Every edge belongs to two triangles that run through it in opposite directions"""
    key = lambda p: tuple(np.round(p, 5) + 0.0); n = collections.Counter((key(t[i - 1]), key(t[i])) for t in T for i in range(3)); return all(v == 1 and n.get((q, p)) == 1 for (p, q), v in n.items())


volume = lambda T: float(np.sum(T[:, 0] * np.cross(T[:, 1], T[:, 2])) / 6); db = lambda v: 10 * math.log10(v)

# inputs
for text, kw in (("frequency", dict(freq=0.01)), ("turns", dict(freq=2.4, turns=2)), ("turns", dict(freq=2.4, turns=21)), ("pitch", dict(freq=2.4, pitch=20)), ("wire", dict(freq=2.4, wire=5)), ("ground plane", dict(freq=2.4, plate=20)), ("rim", dict(freq=2.4, cup=90))):
    check(f"refused with a hint: {kw}", refused(text, lambda: Helix(**kw)))

# the solver
for kw in (dict(freq=2.4), dict(freq=2.4, turns=4, cup=40, hand=1), dict(freq=1.2, turns=15)):
    h = Helix(**kw); s = h.solve(); x, w = np.polynomial.legendre.leggauss(40); th, ph = np.meshgrid(np.degrees(np.arccos(x)), np.arange(20) * 18.0, indexing="ij"); r, l = s.gain(th.ravel(), ph.ravel()); power = float(np.sum((r + l).reshape(th.shape).mean(1) * w) / 2)
    check(f"radiated power is the input power: {kw}", abs(power - 1) < 0.005, f"{power:.4f}"); r, l = (float(v[0]) for v in s.gain(0.0)); check("  a right-hand helix radiates right-hand circular waves" if not h.hand else "  a left-hand helix radiates left-hand circular waves", (r > 50 * l) == (not h.hand) and max(r, l) > 50 * min(r, l), f"{db(r):.1f} and {db(l):.1f} dBic")
a, b = Helix(2.4, 6).summary(), Helix(2.4, 6, hand=1).summary(); check("both hands give the same figures", all(abs(a[k] - b[k]) < 1e-6 for k in a))
a, b = Helix(2.4, 6, wire=1.5, plate=100).figures(), Helix(0.24, 6, wire=15, plate=1000).figures(); check("ten times larger works at a tenth of the frequency", abs(a["gain"] - b["gain"]) < 1e-6 and abs(a["s11"] - b["s11"]) < 1e-3)
f = np.arange(2.2, 2.61, 0.02); g = np.array([Helix.figures(h24, q)["gain"] for h24 in [Helix(2.4)] for q in f]); check("no jumps in the gain curve", abs(np.diff(g, 2)).max() < 0.08, f"largest kink {abs(np.diff(g, 2)).max():.3f} dB")

# complete antennas by finite elements (NGSolve): wire of radius 0.006 wavelengths, pitch 12.5 degrees, ground plane 0.8 wavelengths, at 2.4 GHz
for turns, circ, cup, z0, gain, axial in ((5, 1.10, 0.0, None, 11.32, 1.2), (5, 1.18, 0.0, 76, 11.9, None), (8, 1.12, 0.0, 84, 13.07, 1.32), (5, 1.18, 0.25, 82, 11.67, 1.45)):
    P, m = wire_path(turns, circ, 12.5, 0.02 if z0 else 0.03); rad = np.full(len(P) - 1, 0.006)
    if z0:
        rad[1:1 + m] = 0.04 * math.exp(-z0 / 60)
    r, l = (float(v[0]) for v in Solution(P, rad, 0.4, cup).gain(0.0)); p, q = math.sqrt(r), math.sqrt(l); ar = 20 * math.log10((p + q) / (p - q)); check(f"finite elements, {turns} turns" + (", with a rim" if cup else "") + (", matched" if z0 else ", without strip"), abs(db(r) - gain) < 0.25 and (axial is None or abs(ar - axial) < 0.25), f"gain {gain} dBic, here {db(r):.2f}" + (f"; axial ratio {axial} dB, here {ar:.2f}" if axial else ""))
s = Helix(2.4).summary(); check("finite elements, the 2.4 GHz example", abs(s["gain"] - 13.24) < 0.25 and abs(s["axial"] - 1.10) < 0.1 and s["s11"] < -20, f"gain 13.24 dBic, here {s['gain']:.2f}; axial ratio 1.10 dB, here {s['axial']:.2f}; S11 -21 dB, here {s['s11']:.0f}")

# Published: H. E. King and J. L. Wong, "Characteristics of 1 to 8 wavelength uniform helical antennas", IEEE Trans. Antennas Propag. 28, 1980: formula for the highest gain, fitted to measurements
for turns in (5, 8, 12, 18):
    h = Helix(1.0, turns, pitch=12.8, plate=0.75 * ha.C0, cup=0.25 * ha.C0); rows = h.sweep(np.arange(0.92, 1.161, 0.02)); best = max(rows, key=lambda r: r["gain"]); lam = ha.C0 / best["freq"]
    want = db(8.3 * (math.pi * h.diameter / lam) ** (math.sqrt(turns + 2) - 1) * (turns * h.spacing / lam) ** 0.8 * (math.tan(math.radians(12.5)) / math.tan(math.radians(12.8))) ** (math.sqrt(turns) / 2)); check(f"published formula for the highest gain, {turns} turns", abs(best["gain"] - want) < 1.0, f"{want:.1f} dBic, here {best['gain']:.1f}; at the design frequency {best['gain'] - h.figures()['gain']:.1f} dB less")

# designs
for kw in (dict(freq=2.4), dict(freq=1.575, turns=5), dict(freq=0.435, turns=12, hand=1), dict(freq=5.8, turns=16), dict(freq=10.4, turns=10), dict(freq=2.4, turns=3, wire=2.5), dict(freq=2.4, turns=7, pitch=11, cup=35)):
    h = Helix(**kw); s = h.summary(); check(f"design {kw}", s["s11"] < -17 and s["axial"] < 3.2 and s["gain"] > 9.5, f"gain {s['gain']:.1f} dBic, axial ratio {s['axial']:.1f} dB, S11 {s['s11']:.0f} dB, beam {s['beamwidth']:.0f} deg, strip {h.strip[0]:.1f} x {h.strip[1]:.1f} mm")

# the files
for kw in (dict(freq=2.4), dict(freq=2.4, turns=4, cup=30, hand=1), dict(freq=0.435, turns=6)):
    h = Helix(**kw); w = ex.Wire(h); body = ex.solids(h); check(f"closed surfaces: {kw}", all(closed(T) for T in body.values())); check("  volume of the wire", abs(volume(body["wire"]) / (math.pi / 4 * h.wire ** 2 * (h.length + ex.plate_thickness(h))) - 1) < 0.05)
    hold = ex.Holder(h); T = [hold.triangles(k) for k in (0, 1)]; check("  closed surfaces of the holder", all(closed(q) for q in T) and closed(hold.printed())); t = np.linspace(w.rb / w.turn, h.turns, 4000); hit = 0
    for k in (0, 1):                                                       # the plates in place: no point of the wire may lie inside
        g = -1 if h.hand else 1; a = g * math.radians(hold.TURNED + 90 * k); x, z, fill = hold.plates[k]
        for v in np.arange(12) * math.pi / 6:
            p = np.array([(lambda P, T, N, B: P + w.a * (math.cos(v) * N + math.sin(v) * B))(*w.frame(*w.helix(q))) for q in t]); X = p[:, 0] * math.cos(a) + p[:, 1] * math.sin(a); Y = -p[:, 0] * math.sin(a) + p[:, 1] * math.cos(a)
            for i in range(5):
                for j in range(len(z) - 1):
                    hit += fill[i, j] and int(np.sum((X > x[i]) & (X < x[i + 1]) & (abs(Y) < hold.t / 2) & (p[:, 2] > z[j][0] + Y * hold.slope * z[j][1]) & (p[:, 2] < z[j + 1][0] + Y * hold.slope * z[j + 1][1])))
    check("  the wire fits into the notches", hit == 0)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "x"); names = ex.export_all(p, h, h.sweep([h.freq])); check("  all files are written", all(os.path.getsize(n) > 0 for n in names) and len(names) == 8, ", ".join(os.path.basename(n)[1:] for n in names)); step = read(p + ".step"); use = collections.Counter(re.findall(r"ORIENTED_EDGE\('',\*,\*,(#\d+)", step)); check("  STEP: every edge joins two faces", len(use) == step.count("EDGE_CURVE") and set(use.values()) == {2} and step.count("MANIFOLD_SOLID_BREP") == 3, f"{step.count('ADVANCED_FACE')} faces, 3 solids")
        with open(p + ".stl", "rb") as f:
            q = f.read()
        check("  STL: length of the file", len(q) == 84 + 50 * int(np.frombuffer(q[80:84], "<u4")[0])); dxf = read(p + "_holder.dxf"); check("  DXF: two closed lines", dxf.count("POLYLINE") == 2 and dxf.count("SEQEND") == 2 and dxf.rstrip().endswith("EOF"))
        nec = read(p + ".nec"); check("  NEC file: one line per piece of the wire", len(re.findall(r"^GW ", nec, re.M)) == len(w.h._wire(h.freq)[1]) and nec.rstrip().endswith("EN")); macro = read(p + "_cst.bas"); text = re.findall(r'^  L "(.*)"$', macro, re.M); check("  CST macro: the same commands as the direct link", [q.replace('""', '"') for q in text] == [r for _, c in ex.cst_steps(h, 0.7 * h.freq, 1.3 * h.freq) for r in c.strip().split("\n")])

print("\nAll checks passed." if not failed else f"\n{len(failed)} failed: " + ", ".join(failed)); raise SystemExit(bool(failed))
