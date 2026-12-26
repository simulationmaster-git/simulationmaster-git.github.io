"""Checks of the slotted waveguide designer.  Run: python test_slotted_waveguide.py   (a few seconds)"""
import collections
import math
import os
import re
import tempfile

import numpy as np

import slotted_waveguide as sw
import slotted_waveguide_export as ex
from slotted_waveguide import Guide, Slot

EXAMPLE = "20 20 3 0.3\n30 -35 2 0.5\n40 30 1 0.4\n50 -20 3 1\n"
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
    except sw.DesignError as e:
        return text in str(e)
    return False


def volume(g, slots):
    """Metal: outside minus inside minus slots.  A tilted slot has the same length along z everywhere"""
    X, Y = g.a + 2 * g.wall, g.b + 2 * g.wall; v = X * Y * g.length - g.a * g.b * (g.length - g.wall)
    for s in slots:
        v -= s.width / math.cos(math.radians(s.tilt)) * (s.depth * Y - max(0.0, s.depth - g.wall) * g.b)
    return v


# the slot file
slots = sw.read_slots(EXAMPLE); guide = Guide()
check("slot file of the MATLAB version", slots == [Slot(20, 20, 3, 0.3), Slot(30, -35, 2, 0.5), Slot(40, 30, 1, 0.4), Slot(50, -20, 3, 1)])
check("commas, tabs, comments and empty lines", sw.read_slots("# comment\n\n20,20,3,0.3\n30\t-35\t2;0.5\n") == slots[:2])
check("writing and reading gives the same slots", sw.read_slots(sw.slot_text(slots)) == slots and sw.slot_text(slots) == EXAMPLE)
check("a line that is not a slot is reported", refused("line 2", lambda: sw.read_slots("20 20 3 0.3\nabc")) and refused("line 1", lambda: sw.read_slots("20 20 3")))

# the model
for name, g, s in (("example", guide, slots), ("no slots", guide, []), ("a groove that does not go through", guide, [Slot(50, 10, 0.6, 1)]), ("ten slots", *(lambda a: (a.guide, a.slots))(sw.design(10, 10, 25)))):
    T = ex.triangles(g, s); v = float(np.sum(T[:, 0] * np.cross(T[:, 1], T[:, 2])) / 6); edges = collections.Counter((tuple(t[i - 1]), tuple(t[i])) for t in T for i in range(3))
    check(f"closed surface: {name}", all(n == 1 and edges.get((q, p)) == 1 for (p, q), n in edges.items()), f"{len(T)} triangles"); check(f"volume: {name}", abs(v / volume(g, s) - 1) < 1e-9, f"{v:.2f} mm3")
check("slots that cannot be cut are refused", bool(sw.problems(guide, [Slot(2, 20, 3, 1)])) and bool(sw.problems(guide, [Slot(98, 20, 3, 1)])) and bool(sw.problems(guide, [Slot(40, 30, 3, 1), Slot(43, -30, 3, 1)])) and bool(sw.problems(guide, [Slot(40, 10, 30, 1)])) and not sw.problems(guide, slots))
with tempfile.TemporaryDirectory() as d:
    p = os.path.join(d, "x"); a = sw.Antenna(guide, slots, 10.0); names = ex.export_all(p, a, 9, 11); check("all files are written", all(os.path.getsize(n) > 0 for n in names) and len(names) == 6, ", ".join(os.path.basename(n)[1:] for n in names))
    step = read(p + ".step"); use = collections.Counter(re.findall(r"ORIENTED_EDGE\('',\*,\*,(#\d+)", step)); check("STEP: every edge joins two faces", len(use) == step.count("EDGE_CURVE") and set(use.values()) == {2}, f"{step.count('ADVANCED_FACE')} faces")
    with open(p + ".stl", "rb") as f:
        q = f.read()
    check("STL: length of the file", len(q) == 84 + 50 * int(np.frombuffer(q[80:84], "<u4")[0]))
    macro = read(p + "_cst.bas"); check("CST macro: the numbers of the slot file", [tuple(map(float, m.split(", ")[1:])) for m in re.findall(r"^  Slot (.*)$", macro, re.M)] == [tuple(s) for s in slots])
check("CST: one step per slot", [t for t, _ in ex.cst_steps(guide, slots, 9, 11)][-5:] == ["slot 1", "slot 2", "slot 3", "slot 4", "cut the slots"])

# the design
for n, level in ((6, 20), (10, 25), (16, 30), (40, 25)):
    c = sw.taper(n, level); u = np.linspace(0, 1, 40001); f = abs(np.exp(2j * np.pi * 0.66 * np.outer(u, np.arange(n))) @ c) / c.sum(); i = int(np.argmax((f[1:-1] < f[:-2]) & (f[1:-1] < f[2:]))) + 1
    check(f"taper of {n} slots", abs(20 * math.log10(f[i:].max()) + level) < 0.6, f"asked for -{level}, got {20 * math.log10(f[i:].max()):.1f} dB")
for kw in (dict(freq=10, n=6), dict(freq=10, n=10, sidelobes=20), dict(freq=10, n=24, sidelobes=30), dict(freq=3, n=6, a=72.14, b=34.04, wall=2), dict(freq=32, n=8, a=7.11, b=3.56, wall=0.3)):
    a = sw.design(**kw); s = a.summary(); share = abs(a.excite(a.freq)[1]) ** 2; b = a.band()
    check(f"design {kw}", s["s11"] < 0.03 and abs(share.sum() + s["s11"] ** 2 - 1) < 1e-9 and abs(s["angle"]) < 0.1 and b is not None and b[0] < a.freq < b[1], f"gain {s['gain']:.1f} dBi, {b[0]:.2f} to {b[1]:.2f} GHz")
a = sw.design(10, 20); lam = sw.C0 / 10; d = a.slots[1].position - a.slots[0].position; check("beam width of equal slots", abs(a.summary()["beamwidth"] / math.degrees(0.886 * lam / 20 / d) - 1) < 0.01, f"{a.summary()['beamwidth']:.2f} deg"); check("cross-polar lobes", abs(a.summary()["cross_angle"] - math.degrees(math.asin(lam / 2 / d))) < 2, f"{a.summary()['cross_angle']:.0f} deg")
check("too few slots are refused with a hint", refused("Use at least", lambda: sw.design(12, 5))); check("a frequency outside the waveguide is refused", refused("works from", lambda: sw.design(7, 8))); check("a thick wall is refused", refused("Mill", lambda: sw.design(10, 8, wall=5)))

# Published: Kumar et al., Defence Science Journal, use slots of 0.4625 wavelengths in WR-90, wall 1.27 mm, width 0.05 wavelengths, 9.1 to 9.5 GHz
length = [sw.slot_data(22.86 / lam, 10.16 / lam, 1.27 / lam, 0.05, q)[0] for lam in (sw.C0 / 9.1, sw.C0 / 9.3, sw.C0 / 9.5) for q in (10, 15, 20)]
check("slot length against published designs", max(abs(v / 0.4625 - 1) for v in length) < 0.025, f"0.4625 wavelengths, here {min(length):.4f} to {max(length):.4f}")
# Published: Chou et al., Journal of Marine Science and Technology, 2015, curves from HFSS for slots 1.8 mm wide.  The paper does not give the waveguide, its wall
# and the frequency: WR-90, 1.27 mm and 9.4 GHz are assumed here
lam = sw.C0 / 9.4; slot = lambda q: sw.slot_data(22.86 / lam, 10.16 / lam, 1.27 / lam, 1.8 / lam, q); worst = [0.0, 0.0]
for g in (0.04, 0.06, 0.08, 0.10):
    tilt = next(q for q in np.arange(5, 30, 0.01) if slot(q)[1] >= g); depth = 1.27 + (slot(tilt)[0] * lam - 10.16 / math.cos(math.radians(tilt))) / 2
    worst = [max(worst[0], abs(tilt - (-900.7 * g * g + 237.6 * g + 2.0))), max(worst[1], abs(depth - (114.1 * g * g - 19.9 * g + 4.3)))]
check("tilt and depth against published curves", worst[0] < 1.0 and worst[1] < 0.2, f"largest difference {worst[0]:.1f} deg and {worst[1]:.2f} mm")

print("\nAll checks passed." if not failed else f"\n{len(failed)} failed: " + ", ".join(failed)); raise SystemExit(bool(failed))
