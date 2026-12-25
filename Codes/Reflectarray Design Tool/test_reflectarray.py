"""
test_reflectarray.py - checks of the reflectarray tool.    python test_reflectarray.py    (under a minute)
"""
import dataclasses
import math
import os
import re
import subprocess
import sys
import tempfile

import numpy as np

import reflectarray as ra
import reflectarray_export as ex
from reflectarray import ElementData, Reflectarray, Settings, direction, wrap
from unit_cell import C0, ELEMENTS, Layer, UnitCell

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = []


def check(name, value, limit, unit=""):
    ok = bool(value <= limit); RESULTS.append(ok); print(f"{'PASS' if ok else 'FAIL'}  {name}: {value:.3g} {unit} (limit {limit:g})", flush=True)


def matlab_sizes(s: Settings, phase, dim):
    """The loops of reflectarray_gui_v5.m, line by line, for data that cover the phase"""
    k = 2 * math.pi / (299792458 * 1000 / (s.freq_ghz * 1e9)); rad = s.width_mm; out = []; o = np.argsort(phase); sind, cosd = (lambda a: math.sin(math.radians(a))), (lambda a: math.cos(math.radians(a)))
    xi = -rad / 2 + (rad / 2) % s.cell_x_mm
    while xi <= rad / 2 + 1e-9:
        yi = -rad / 2 + (rad / 2) % s.cell_y_mm
        while yi <= rad / 2 + 1e-9:
            if math.sqrt(xi ** 2 + yi ** 2) < rad / 2:
                R = math.sqrt((s.feed_x_mm - xi) ** 2 + (s.feed_y_mm - yi) ** 2 + s.feed_z_mm ** 2)
                p = k * (R - sind(s.theta_deg) * (xi * cosd(s.phi_deg) + yi * sind(s.phi_deg))) + math.radians(s.phase_ref_deg)
                out.append((xi, yi, float(np.interp(math.degrees(p % (2 * math.pi)) - 180, np.array(phase)[o], np.array(dim)[o]))))
            yi += s.cell_y_mm
        xi += s.cell_x_mm
    return np.array(out)


def main():
    print("-- element solver"); L = [Layer(1.5, 2.2)]; ph = lambda r: math.degrees(np.angle(r))
    u = UnitCell("Square patch", 15, 15, L); t = 1j * math.tan(2 * math.pi * 10 / C0 * 1.5 * math.sqrt(2.2)) / math.sqrt(2.2)
    check("bare board: phase against the exact formula", abs(wrap(ph(u.reflection(0, 10)[0, 0]) - ph((t - 1) / (t + 1)))), 1e-9, "deg")
    worst = 0
    for kind in ELEMENTS:
        c = UnitCell(kind, 15, 15, L)
        for th, p in ((0, 0), (35, 20)):
            R = c.reflection(9, 10, th, p); co, si = math.cos(math.radians(p)), math.sin(math.radians(p)); U = np.array([[co, -si], [si, co]]); Y = np.sqrt([1 / math.cos(math.radians(th)), math.cos(math.radians(th))]); S = np.diag(Y) @ U.T @ R @ U @ np.diag(1 / Y)
            worst = max(worst, np.abs(S @ S.conj().T - np.eye(2)).max())
    check("no loss: all power is reflected, five elements, two directions", worst, 1e-9)
    # square patch 9 mm, cell 15 mm: a separate FDTD simulation with cells of 0.25 and 0.125 mm, extrapolated
    fdtd = dict(zip((8, 9, 10, 11, 12), (123.8, 79.5, -51.5, -136.4, -164.4)))
    check("square patch against FDTD, 8 to 12 GHz", max(abs(wrap(ph(u.reflection(9, f)[0, 0]) - v)) for f, v in fdtd.items()), 4.5, "deg")
    fine = {k: UnitCell(k, 15, 15, L, n=18) for k in ELEMENTS}; shift = 0
    for k in ELEMENTS:                                                                      # difference to a finer mesh, expressed as an error of the size
        c = UnitCell(k, 15, 15, L); z = {"Cross dipole": 10.5, "Square ring": 7.0, "Ring and patch": 12.5}.get(k, 9.3); a, b = c.reflection(z, 10)[0, 0], c.reflection(z * 1.01, 10)[0, 0]
        shift = max(shift, abs(np.angle(fine[k].reflection(z, 10)[0, 0] / a)) / max(abs(np.angle(b / a)), 1e-3))
    check("mesh error, as an error of the size", shift, 1.0, "%")
    lossy = UnitCell("Square patch", 15, 15, [Layer(1.5, 2.2, 0.002)], sigma=5.8e7); check("with loss: reflection below 1", abs(lossy.reflection(9.2, 10)[0, 0]) - 1, -0.001)

    print("-- phase and sizes"); z = (0.5, 1.5, 2.5, 3.5, 4.5); p = (180, 90, 0, -90, -180)
    for s in (Settings(), Settings(width_mm=150, freq_ghz=24, feed_x_mm=-40, feed_y_mm=10, feed_z_mm=140, theta_deg=20, phi_deg=30, cell_x_mm=6, cell_y_mm=5, phase_ref_deg=74.5)):
        a = Reflectarray(s, ElementData(z, p)); m = matlab_sizes(s, p, z); i = np.lexsort((np.round(a.y, 6), np.round(a.x, 6)))
        check(f"{len(a.x)} elements: number as in MATLAB", abs(len(m) - len(a.x)), 0); check("    largest difference in size", max(np.abs(a.size[i] - m[:, 2]).max(), np.abs(a.x[i] - m[:, 0]).max()), 1e-6, "mm")
    d = ElementData((0.2, 1.5, 2.5, 3.5, 4.5), (140, 130, 0, -150, -175)); a = Reflectarray(Settings(), d); e = np.abs(a.error)
    check("phase outside the data: nearest end is used", float(np.max(e - np.minimum(np.abs(wrap(a.required - 140)), np.abs(wrap(a.required + 175))))), 1e-6, "deg")
    S = Settings(auto_ref=True); data, cell = ra.solve_element(S); a = Reflectarray(S, data, cell); m = a.metrics()
    check("best phase reference: loss by phase errors", m["phase_db"], 0.06, "dB"); check("    not worse than reference 0", Reflectarray(Settings(), data, cell).peak()[1] - m["gain_dbi"], 0.005, "dB")
    ideal = ElementData(np.linspace(0.5, 4.5, 80), np.linspace(180, -180, 80))
    for n, loss in ((1, 3.92), (2, 0.91), (3, 0.22)):                                         # (sin x / x)^2, x = pi / 2^n
        s = Settings(bits=n, width_mm=300, feed_z_mm=270); check(f"{2 ** n} phase states: loss {loss} dB", abs(Reflectarray(s, ideal).metrics()["phase_db"] - loss), 0.25, "dB")

    print("-- gain and pattern")
    check("spillover against 1 - cos^(2q+1)", abs(m["spill_db"] + 10 * math.log10(1 - math.cos(math.atan(95 / 170)) ** 14)), 0.02, "dB")
    w, ww = np.polynomial.legendre.leggauss(120); w, ww = (w + 1) / 2, ww / 2; f = np.linspace(0, 2 * np.pi, 300, endpoint=False); st = np.sqrt(1 - w * w)
    D = np.stack([np.outer(st, np.cos(f)), np.outer(st, np.sin(f)), np.outer(w, np.ones(300))], -1).reshape(-1, 3)
    for th, x in ((0, 0), (40, -70)):
        s = dataclasses.replace(S, theta_deg=th, phi_deg=90, feed_y_mm=x); b = Reflectarray(s, data, cell); W = b.reflected()
        power = np.sum((np.abs(b.far(D, W)) ** 2).sum(1).reshape(120, 300).sum(1) * ww) * 2 * np.pi / 300 / (4 * np.pi); sent = np.sum(np.abs(W.E) ** 2) * s.cell_x_mm * s.cell_y_mm / (2 * ra.ETA0)
        check(f"beam at {th} deg: radiated power / power leaving the elements", abs(power / sent - 1), 0.003); q = b.metrics(); check("    direction", math.hypot(q["theta"] - th, (q["phi"] - 90) * math.sin(math.radians(th))), 0.15, "deg")
    far = Reflectarray(Settings(shape="rectangle", width_mm=150, height_mm=100, feed_z_mm=1e5, feed_value=0)); q = far.metrics(); check("uniform rectangle: gain without spillover = 4 pi A / lambda^2", abs(q["gain_dbi"] + q["spill_db"] - q["area_gain_dbi"]), 0.1, "dB"); check("    first sidelobe -13.3 dB", abs(q["sll"][0] + 13.3), 0.3, "dB")
    b = Reflectarray(Settings(theta_deg=15, more_beams="15, 180; 25, 90, -3"), data, cell); g = b.metrics()["beams"]; check("three beams: levels 0, 0, -3 dB", max(abs(g[1][2] - g[0][2]), abs(g[2][2] - g[0][2] + 3)), 0.3, "dB"); check("    directions", max(math.degrees(math.acos(min(float(direction(q[0][0], q[0][1]) @ q[1]), 1))) for q in g), 0.2, "deg")
    complete_arrays()
    r = ra.band(a, np.linspace(29.5, 34.5, 7)); v = ra.bandwidth(r); check("band sweep: best near the design frequency", abs(r[int(np.argmax([q['gain_dbi'] for q in r]))]["freq"] - 32), 1.0, "GHz"); check("    1 dB band 8 to 12 %", abs((v[1] - v[0]) / 32 * 100 - 10), 2.0, "%")
    r = ra.feed_distance(S, data); g = [q["gain_dbi"] for q in r]; check("feed distance: the best lies inside the sweep", 0 if 0 < int(np.argmax(g)) < len(g) - 1 else 1, 0)
    s = dataclasses.replace(S, oblique=True, width_mm=80, feed_x_mm=-40, feed_z_mm=60); d2, c2 = ra.solve_element(s); b = Reflectarray(s, d2, c2); i = int(np.argmax(b.inc_theta)); R = c2.reflection(b.size[i], 32, b.inc_theta[i], b.inc_phi[i])
    t = b.E[i, :2]; check("oblique incidence: table against the solver at the outermost element", abs(wrap(ph((R @ t)[0] / t[0]) - b.achieved[i])), 6, "deg")

    print("-- files")
    with tempfile.TemporaryDirectory() as T:
        F = lambda n: os.path.join(T, n)
        open(F("a.txt"), "w").write("# phase; size; loss\n-90; 3.5; 0.3\n180; 0.5; 0.1\n0; 2.5; 0.2\n"); d = ElementData.from_file(F("a.txt")); check("element data in any order, with loss", abs(d.sizes[0] - 0.5) + abs(d.phase[0] - 180) + abs(20 * math.log10(d.amp[1]) + 0.2), 1e-9)
        bad = 0
        for text in ("hello\n", "1 2\n", "10 -3\n5 2\n"):
            open(F("b.txt"), "w").write(text)
            try:
                ElementData.from_file(F("b.txt")); bad += 1
            except ra.DesignError:
                pass
        check("wrong files give a message", bad, 0)
        for kind in ELEMENTS:
            s = dataclasses.replace(S, element=kind, width_mm=60, theta_deg=10); c = s.cell(); lo, hi = s.sizes(); zz = np.linspace(lo, hi, 12); b = Reflectarray(s, ElementData(zz, np.linspace(170, -170, 12)), c); names = ex.export_all(F("x"), b); n = len(b.x)
            area = sum(abs(_area(q)) * (1 if k % 2 == 0 else -1) for i in range(n) for k, q in enumerate(ex.outline(kind, b.size[i], s.ratio or None)))
            loops = {"Square ring": 2, "Ring and patch": 3}.get(kind, 1); dxf = open(names[2]).read(); check(f"{kind}: closed lines in the DXF", abs(len(re.findall(r"^POLYLINE$", dxf, re.M)) - loops * n), 0)
            check("    metal area in the Gerber file", abs(_gerber_area(open(names[3]).read()) / area - 1), 1e-3); steps = "".join(q for _, q in ex.cst_steps(b)); check("    CST: one element per position", abs(len(re.findall(r'\.Name "e\d+"', steps)) - n) + abs(len(re.findall(r"^  E \d+,", open(names[5]).read(), re.M)) - n), 0)
        check("table of the elements: lines", abs(len(open(names[0]).readlines()) - n - 1), 0); check("project file: same settings", 0 if Settings.load(names[6]) == s else 1, 0)
        o = subprocess.run([sys.executable, os.path.join(HERE, "reflectarray_tool.py"), "--ideal", "--theta-deg", "20", "--width-mm", "100", "--png", F("p.png")], capture_output=True, text=True); t = re.search(r"at theta ([\d.]+)", o.stdout); check("command line: direction of the beam", abs(float(t.group(1)) - 20) if t and o.returncode == 0 and os.path.exists(F("p_pattern.png")) else 99, 0.2, "deg")
    print(f"\n{sum(RESULTS)} of {len(RESULTS)} checks passed"); return 0 if all(RESULTS) else 1


def complete_arrays():
    """9 x 9 square patches at 10 GHz lit by a plane wave: peak of the far field from FDTD simulations of the whole array (cells of 0.5 mm), relative to
    a uniform aperture of the same size.  The phases of the patches are those of the same FDTD grid."""
    sizes = {0: (14, 14, 14, 14, 14, 14, 14, 14, 14), 25: (10, 5, 8, 8, 9, 13, 7, 8, 9), 40: (10, 7, 8, 10, 7, 8, 9, 6, 8)}                             # mm, along x
    d = ElementData(np.arange(4, 14.5), [140.1, 137.0, 130.1, 111.9, 45.0, -97.2, -144.3, -158.5, -164.5, -167.9, -170.9]); plate = 81 * 225 / (C0 / 10)
    for th, pol, fullwave in ((0, "x", 0.28), (25, "x", -1.09), (25, "y", -2.32), (40, "x", -2.12), (40, "y", -2.29)):
        a = Reflectarray(Settings(freq_ghz=10, shape="rectangle", width_mm=134.9, height_mm=134.9, cell_x_mm=15, cell_y_mm=15, feed_z_mm=1e6, feed_value=0, theta_deg=th, polarisation=pol), d); a._use(np.array(sizes[th])[np.round(a.x / 15).astype(int) + 4])
        D = direction(np.arange(-90, 90.5), 0.0); peak = 20 * math.log10(np.sqrt((np.abs(a.far(D)) ** 2).sum(1)).max() * 1e6 / math.sqrt(2) / plate)
        check(f"complete array, beam at {th} deg, {pol} polarisation: {peak:.2f} dB, FDTD {fullwave:.2f} dB", abs(peak - fullwave), 1.2 if (th, pol) == (25, "y") else 0.5, "dB")


def _area(p):
    return 0.5 * float(np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1]))


def _gerber_area(t):
    total, sign = 0.0, 1
    for part in re.findall(r"%LP([DC])\*%|G36\*\n(.*?)G37\*", t, re.S):
        if part[0]:
            sign = 1 if part[0] == "D" else -1
        else:
            total += sign * abs(_area(np.array([[float(a), float(b)] for a, b in re.findall(r"X(-?\d+)Y(-?\d+)D0[12]", part[1])][:-1]) / 1e6))
    return total


if __name__ == "__main__":
    sys.exit(main())
