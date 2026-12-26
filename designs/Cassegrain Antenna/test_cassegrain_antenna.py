"""Checks of the Cassegrain designer.  Run: python test_cassegrain_antenna.py   (a few seconds)"""
import collections
import math
import os
import re
import tempfile

import numpy as np

import cassegrain_antenna as ca
import cassegrain_antenna_export as ex
from cassegrain_antenna import C0, Cassegrain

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
    except ca.DesignError as e:
        return text in str(e)
    return False


def closed(T):
    """Every edge belongs to two triangles that run through it in opposite directions"""
    key = lambda p: tuple(np.round(p, 5) + 0.0); n = collections.Counter((key(t[i - 1]), key(t[i])) for t in T for i in range(3)); return all(v == 1 and n.get((q, p)) == 1 for (p, q), v in n.items())


volume = lambda T: float(np.sum(T[:, 0] * np.cross(T[:, 1], T[:, 2])) / 6)

# inputs
for text, kw in (("frequency", dict(freq=0, diameter=1)), ("dish must be", dict(freq=12, diameter=0.5)), ("f/D", dict(freq=12, diameter=3.7, fd=0.1)), ("feed angle", dict(freq=12, diameter=3.7, feed_angle=60)), ("edge taper", dict(freq=12, diameter=3.7, taper=1)), ("surface error", dict(freq=12, diameter=3.7, rms=5)), ("subreflector", dict(freq=12, diameter=3.7, sub=20))):
    check(f"refused with a hint: {kw}", refused(text, lambda: Cassegrain(**kw)))

# geometry: every ray must hit both surfaces by the law of reflection, leave parallel to the axis and need the same way to the opening
for kw in (dict(freq=14, diameter=4.5, feed_angle=25), dict(freq=6, diameter=13, fd=0.3, feed_angle=12), dict(freq=12, diameter=3.7, fd=0.6, feed_angle=20, sub=600)):
    c = Cassegrain(**kw); way, turn, edge = [], 0.0, 0.0; top = 2 * c.F
    for q in np.linspace(0.5, c.feed_angle, 9):
        p = [np.array(v) for v in c.ray(q)]; way.append(math.dist(p[0], p[1]) + math.dist(p[1], p[2]) + top - p[2][1]); d = [(b - a) / np.linalg.norm(b - a) for a, b in zip(p[:2], p[1:])] + [np.array([0.0, 1.0])]
        for i, f in ((1, c.sub_profile), (2, c.dish_profile)):
            z, s = f(p[i][0]); n = np.array([-s, 1.0]) / math.hypot(1, s); edge = max(edge, abs(z - p[i][1])); turn = max(turn, np.linalg.norm(d[i - 1] - 2 * (d[i - 1] @ n) * n - d[i]))
    check(f"rays: {kw}", np.ptp(way) < 1e-8 * c.D and turn < 1e-9 and edge < 1e-8 * c.D and abs(p[2][0] - c.D / 2) < 1e-6 and abs(p[1][0] - c.sub / 2) < 1e-6, f"ways equal within {np.ptp(way):.0e} mm")

# the calculation
want = [[1, 0.7651976866, -0.1775967713, 0.1670246643], [0, 0.4400505857, -0.3275791376, 0.0668331242], [0, 0.1149034849, 0.0465651163, -0.1603413519]]; check("Bessel functions against tables", max(abs(np.array(a) - b).max() for a, b in zip(ca.bessel(np.array([0.0, 1.0, 5.0, 20.0])), want)) < 1e-8 and max(abs(a[0] - a[1]) for a in ca.bessel(np.array([8 - 1e-9, 8.0]))) < 1e-7)
for kw in (dict(freq=14, diameter=4.5, feed_angle=25), dict(freq=30, diameter=0.6, feed_angle=15), dict(freq=30, diameter=9, feed_angle=20, taper=15)):
    c = Cassegrain(**kw); e = c.solve(); size = c.D / c.lam; check(f"efficiencies: {kw}", all(0.5 < e[k] < 1.0 for k in ("past_sub", "past_dish", "illumination")) and abs(e["blockage"] - 1) < 0.2 and abs(e["gain"] - 10 * math.log10(e["total"] * (math.pi * size) ** 2)) < 1e-9, f"{100 * e['total']:.1f} %, gain {e['gain']:.2f} dBi, beam {e['beamwidth'] * size:.0f} deg x wavelength / diameter")
    n = c._prepare() or [len(p[0].r) for p in c.parts]; keep = ca._nodes; ca._nodes = lambda m: keep(int(1.35 * m)); d = Cassegrain(**kw); g = c.gain([0, 1, 3, 10, 20]) - d.gain([0, 1, 3, 10, 20]); ca._nodes = keep; check("  finer rings change nothing", abs(d.gain([0.0])[0] - c.gain([0.0])[0]) < 0.002 and abs(g).max() < 0.1, f"{n[0]} and {n[1]} rings, gain {g[0]:+.4f} dB, at 20 deg {g[-1]:+.3f} dB")
a, b = Cassegrain(14, 4.5, rms=0.5, struts=3).solve(), Cassegrain(14, 4.5).solve(); check("surface errors by Ruze's formula, supports by their area", abs((b["gain"] - a["gain"]) - (10 * math.log10(math.e) * (4 * math.pi * 0.5 * 14 / C0) ** 2 - 20 * math.log10(0.97))) < 1e-9)
best = [Cassegrain(12, 6, sub=q * Cassegrain(12, 6).sub).solve() for q in (0.5, 1.0, 2.0)]; best = [e["past_sub"] * e["past_dish"] * e["illumination"] for e in best]; check("a larger subreflector loses less past the dish", best[0] < best[1] < best[2])

# rigorous: method of moments for bodies of revolution (Reflector Antenna Design Tool on this site), with a hole as large as the subreflector in the dish: gain, first sidelobe
for kw, gain, lobe in ((dict(freq=C0 / 10, diameter=0.5, feed_angle=25), 42.54, -20.2), (dict(freq=C0 / 10, diameter=1.0, feed_angle=25), 48.41, -23.0), (dict(freq=C0 / 10, diameter=1.0, feed_angle=15), 48.63, -26.2), (dict(freq=C0 / 10, diameter=1.0, feed_angle=20, taper=16, fd=0.45), 48.56, -24.4), (dict(freq=14, diameter=4.5, feed_angle=25), 54.99, -23.3)):
    c = Cassegrain(**kw); e = c.solve(); size = c.D / c.lam; check(f"method of moments, {size:.0f} wavelengths, feed angle {c.feed_angle:g}", abs(e["gain"] - gain) < (0.35 if size < 60 else 0.2) and abs(e["sidelobe"] - lobe) < 3.5, f"gain {gain} dBi, here {e['gain']:.2f}; first sidelobe {lobe} dB, here {e['sidelobe']:.1f}")

# the line for the sidelobes
check("ITU line", abs(float(ca.itu_line(1)) - 29) < 1e-9 and abs(float(ca.itu_line(10)) - 4) < 1e-9 and abs(float(ca.itu_line(22)) + 3.5) < 1e-9 and abs(float(ca.itu_line(40)) - (32 - 25 * math.log10(40))) < 1e-9 and float(ca.itu_line(60)) == -10)
s = Cassegrain(14, 4.5, feed_angle=25).sidelobes(); g = Cassegrain(14, 4.5, feed_angle=25).gain(s["angle"]); check("sidelobe peaks lie on the pattern", abs(g - s["gain"]).max() < 0.5 and s["first"] == 1.0, f"{len(g)} peaks, {100 * s['share']:.0f} % below the line")

# the files
for kw in (dict(freq=14, diameter=4.5, feed_angle=25), dict(freq=30, diameter=0.6)):
    c = Cassegrain(**kw); body = ex.solids(c); t, u = ex.thickness(c); check(f"closed surfaces: {kw}", all(closed(T) for T in body.values())); check("  volume of the dish", abs(volume(body["dish"]) / (math.pi / 4 * (c.D ** 2 - ex.hole(c) ** 2) * t) - 1) < 0.002)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "x"); names = ex.export_all(p, c); check("  all files are written", all(os.path.getsize(n) > 0 for n in names) and len(names) == 8, ", ".join(os.path.basename(n)[1:] for n in names)); step = read(p + ".step"); use = collections.Counter(re.findall(r"ORIENTED_EDGE\('',\*,\*,(#\d+)", step)); check("  STEP: every edge joins two faces", len(use) == step.count("EDGE_CURVE") and set(use.values()) == {2} and step.count("MANIFOLD_SOLID_BREP") == 2, f"{step.count('ADVANCED_FACE')} faces, 2 solids")
        with open(p + ".stl", "rb") as f:
            q = f.read()
        check("  STL: length of the file", len(q) == 84 + 50 * int(np.frombuffer(q[80:84], "<u4")[0])); rows = np.array([[float(v) for v in r.split(",")] for r in read(p + "_profile.csv").splitlines()[1:]]); check("  profile file", abs(rows[:, 1] - rows[:, 0] ** 2 / 4 / c.F).max() < 1e-3 and abs(rows[-1, 2] - c.sub / 2) < 1e-3)
        macro = read(p + "_cst.bas"); order = re.findall(r"^  (Part\d+)$", macro.split("End Sub")[0], re.M); parts = dict(re.findall(r"^Sub (Part\d+)\n(.*?)^End Sub", macro, re.M | re.S)); text = [q.replace('""', '"') for k in order for q in re.findall(r'^  L "(.*)"$', parts[k], re.M)]; check("  CST macro: the same commands as the direct link", text == [r for _, code in ex.cst_steps(c, 0.95 * c.freq, 1.05 * c.freq) for r in code.strip().split("\n")])
        ffs = [r.split() for r in read(p + "_feed.ffs").splitlines() if re.match(r"\s*\d+\.\d+\s+\d+\.\d+\s", r) and len(r.split()) == 6]; E = np.array(ffs, float); th, ph = np.radians(E[:, 1]), E[:, 0]; m = ph < 359; power = float(np.sum((E[m, 2] ** 2 + E[m, 4] ** 2) * np.sin(th[m])) / 2 / ca.ETA * math.radians(1) * math.radians(10)); check("  feed file: 1 W radiated", abs(power - 1) < 0.01, f"{power:.4f}")

print("\nAll checks passed." if not failed else f"\n{len(failed)} failed: " + ", ".join(failed)); raise SystemExit(bool(failed))
