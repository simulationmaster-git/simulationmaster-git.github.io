"""Checks of the Yagi antenna designer.  Run: python test_yagi_antenna.py   (about 20 seconds)"""
import collections
import math
import os
import re
import tempfile

import numpy as np

import yagi_antenna as ya
import yagi_antenna_export as ex
from yagi_antenna import C0, ETA, K, M, Currents, Yagi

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
    except ya.DesignError as e:
        return text in str(e)
    return False


def closed(T):
    """Every edge belongs to two triangles that run through it in opposite directions"""
    key = lambda p: tuple(np.round(p, 5) + 0.0); n = collections.Counter((key(t[i - 1]), key(t[i])) for t in T for i in range(3)); return all(v == 1 and n.get((q, p)) == 1 for (p, q), v in n.items())


def radiated(s):
    """Radiated power over input power: the gain, averaged over all directions"""
    u, w = np.polynomial.legendre.leggauss(60); p = np.arange(48) / 48 * 2 * math.pi; along = (np.sqrt(1 - u[:, None] ** 2) * np.cos(p)).ravel(); front = np.repeat(u, 48); q = K * along; L = s.h[:, None] / M; n = np.arange(M)
    f = L[..., None] * np.sinc(L * q / K)[:, None] ** 2 * np.cos((L * n)[..., None] * q) * np.where(n, 2.0, 1.0)[:, None]; F = np.sum(np.einsum("im,imt->it", s.I, f) * np.exp(1j * K * s.x[:, None] * front), 0)
    return float(np.sum((ETA * K * K / (4 * math.pi) * abs(F) ** 2 * (1 - along ** 2) / s.y.real).reshape(-1, 48).mean(1) * w) / 2)


db = lambda v: 10 * math.log10(v)

# inputs
for text, kw in (("frequency", dict(freq=20)), ("rods", dict(freq=437, rods=2)), ("rods", dict(freq=437, rods=21)), ("thick", dict(freq=437, rod=20)), ("boom", dict(freq=437, rod=4, boom=5)), ("boom", dict(freq=2400, rod=1, mount=1, boom=15))):
    check(f"refused with a hint: {kw}", refused(text, lambda: Yagi(**kw)))

# the solver
for n in (3, 7, 14):
    y = Yagi(437, n, 4); s = Currents(y.place, y.e, y.rod / 2 / y.lam); check(f"radiated power is the input power, {n} rods", abs(radiated(s) - 1) < 0.002, f"{radiated(s):.4f}")
a, b = Yagi(437, 6, 4.0).figures(), Yagi(87.4, 6, 20.0, boom=40.0).figures(); check("five times larger works at a fifth of the frequency", abs(a["gain"] - b["gain"]) < 0.02 and abs(a["back"] - b["back"]) < 0.2)

# Measured: P. P. Viezbicke, "Yagi Antenna Design", NBS Technical Note 688, 1976, table 1.  Rods 0.0085 wavelengths thick, reflector 0.2 behind the driven rod
for boom, reflector, directors, step, gain in ((0.4, 0.482, (0.442,), 0.2, 9.25), (0.8, 0.482, (0.428, 0.424, 0.428), 0.2, 11.35), (1.2, 0.482, (0.428, 0.420, 0.420, 0.428), 0.25, 12.35), (2.2, 0.482, (0.432, 0.415, 0.407, 0.398) + (0.390,) * 4 + (0.398, 0.407), 0.2, 14.40),
                                               (3.2, 0.482, (0.428, 0.420, 0.407, 0.398, 0.394, 0.390) + (0.386,) * 9, 0.2, 15.55), (4.2, 0.475, (0.424, 0.424, 0.420, 0.407, 0.403, 0.398, 0.394) + (0.390,) * 6, 0.308, 16.35)):
    a = 0.00425; s = Currents([-0.2, 0.0] + [step * (i + 1) for i in range(len(directors))], [v / 2 + ya.tip(a) for v in (reflector, 0.46) + directors], a); g = db(float(s.gain(0)[0])); check(f"measured by NBS, boom of {boom} wavelengths", abs(g - gain) < 0.5, f"{gain} dBi, here {g:.2f}")

# NEC-2 (nec2c, 21 pieces for every rod, aluminium) with the files that this tool writes: gain, front to back, impedance
for kw, gain, back, z in ((dict(freq=437, rods=3, rod=4.0), 7.75, 19.9, 45 + 2j), (dict(freq=437, rods=5, rod=4.0), 10.71, 19.4, 46 + 2j), (dict(freq=437, rods=7, rod=4.0), 13.02, 26.4, 45 + 2j), (dict(freq=437, rods=10, rod=4.0), 15.15, 19.9, 45 + 2j), (dict(freq=437, rods=20, rod=4.0), 18.81, 22.8, 45 + 2j), (dict(freq=437, rods=7, rod=1.0), 13.01, 25.9, 47 + 0j), (dict(freq=1296, rods=12, rod=2.0), 16.06, 19.7, 45 + 2j)):
    s = Yagi(**kw).figures(); check(f"NEC-2: {kw}", abs(s["gain"] - gain) < 0.06 and abs(s["back"] - back) < 1.0 and abs(complex(s["r"], s["x"]) - z) < 2.0, f"{gain} dBi, here {s['gain']:.2f}; back {back} dB, here {s['back']:.1f}")

# Metal boom, measured: G. Fletcher, VK2KU, "Effects of Boom and Element Diameters on Yagi Element Lengths", QEX, January 2000: 432.2 MHz, round boom of 20.2 mm, rod of
# 4.76 mm through it and touching: 308.60 mm act like 299.45 mm.  A round boom shortens about 12 % less than the square ones of this tool (finite elements)
lam = C0 / 432.2; a = 2.38 / lam; h = 299.45 / 2 / lam + ya.tip(a); c = 2 * lam * (ya.length_for(ya.reactance(h, a) - 0.88 * ya.boom_reactance(3, a, 20.2 / lam), a) - h); check("measured effect of a metal boom", abs(c - 9.15) < 1.0, f"9.15 mm, here {c:.2f}")
c = [Yagi(437, 7, 4.0, m).cut[0] for m in range(4)]; check("the closer the boom, the longer the rods", c[0] < c[1] < c[2] < c[3], ", ".join(f"{v:.1f}" for v in c) + " mm")

# designs
for kw in (dict(freq=145.9, rods=5, boom=20.0), dict(freq=437, rods=4), dict(freq=437, rods=12, rod=6.0), dict(freq=1090, rods=9, boom=8.0), dict(freq=2400, rods=20, rod=1.0, boom=4.0), dict(freq=143, rods=3, rod=8.0, mount=3, boom=25.0)):
    y = Yagi(**kw); s = y.summary(); check(f"design {kw}", s["s11"] < -17 and s["behind"] > 14 and s["side"] > 13 and s["gain"] > 7.5, f"gain {s['gain']:.1f} dBi, behind {s['behind']:.0f} dB, S11 {s['s11']:.0f} dB, beam {s['along']:.0f} x {s['across']:.0f} deg, boom {y.length:.0f} mm")

# the files
for kw in (dict(freq=437, rod=4.0), dict(freq=437, rods=5, rod=4.0, mount=2), dict(freq=145, rods=4, mount=3, boom=20.0), dict(freq=1296, rods=12, rod=2.0, mount=1, boom=8.0)):
    y = Yagi(**kw); body = ex.solids(y); b = ex.Boom(y); inner = y.boom - 2 * b.wall; volume = (y.boom ** 2 - (inner ** 2 if b.wall else 0)) * (b.z[1] - b.z[0]) - sum(2 * b.wall * math.pi * r * r for _, r in b.holes); check(f"closed surfaces: {kw}", all(closed(T) for T in body.values())); check("  volume of the boom", abs(ex._volume(body["boom"]) / volume - 1) < 0.002)
    if y.mount < 2:
        H = [ex.Holder(y, d) for d in (False, True)]; T = [h.triangles() for h in H]; check("  closed surfaces of the holders", all(closed(t) for t in T) and closed(ex.holders(y)) and all(ex._volume(t) > 0 for t in T))
        check("  the boom and the rods fit into them", all(abs(t[t[..., 1].mean(1) < -1e-9][..., 0]).min() > y.boom / 2 for t in T) and all(h.r > y.rod / 2 and h.c == y.rise for h in H))
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "x"); names = ex.export_all(p, y, y.sweep([y.freq])); check("  all files are written", all(os.path.getsize(n) > 0 for n in names) and len(names) == (8 if y.mount < 2 else 7), ", ".join(os.path.basename(n)[1:] for n in names)); step = read(p + ".step"); use = collections.Counter(re.findall(r"ORIENTED_EDGE\('',\*,\*,(#\d+)", step)); check("  STEP: every edge joins two faces", len(use) == step.count("EDGE_CURVE") and set(use.values()) == {2} and step.count("MANIFOLD_SOLID_BREP") == y.rods + 2, f"{step.count('ADVANCED_FACE')} faces, {y.rods + 2} solids")
        with open(p + ".stl", "rb") as f:
            q = f.read()
        check("  STL: length of the file", len(q) == 84 + 50 * int(np.frombuffer(q[80:84], "<u4")[0])); nec = read(p + ".nec"); check("  NEC file: one line for every rod", len(re.findall(r"^GW ", nec, re.M)) == y.rods and nec.rstrip().endswith("EN")); macro = read(p + "_cst.bas"); text = re.findall(r'^  L "(.*)"$', macro, re.M)
        check("  CST macro: the same commands as the direct link", [q.replace('""', '"') for q in text] == [r for _, c in ex.cst_steps(y, 0.85 * y.freq, 1.15 * y.freq) for r in c.strip().split("\n")]); check("  cutting list: one line for every rod", len(read(p + "_list.csv").strip().split("\n")) == y.rods + 1)

print("\nAll checks passed." if not failed else f"\n{len(failed)} failed: " + ", ".join(failed)); raise SystemExit(bool(failed))
