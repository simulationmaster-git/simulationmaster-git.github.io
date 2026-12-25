#!/usr/bin/env python3
"""
Horn Simulator - rectangular waveguide-fed horn with a rectangular aperture.

Install :  pip install numpy matplotlib PySide6-Essentials
Run     :  python horn_simulator.py

What it computes
    * S11 at the waveguide port (TE10), full-wave: mode matching through the flare
      plus the exact radiation admittance of the aperture in a large metal plane.
    * Far field from the solved aperture field: cuts, 3D pattern, gain, beamwidth,
      side lobes, cross-polarisation and phase centre.
    * A PDF report with dimensions, drawings, S11, far field and gain over frequency.
    * STEP solids: the metal horn, or the inner air volume for CST / HFSS / openEMS.
      The horn can carry a standard port flange with its bolt holes.

Assumptions
    * Perfect conductor, so gain includes no ohmic loss.
    * TE10 feed and a horn that is symmetric about both centre planes.
    * S11 is for an aperture ending in a large metal plane. For a bare thin-walled horn the
      true S11 differs by up to about 0.04 (linear), so a -20 dB peak can move by 1 to 2 dB
      and deep nulls can shift.
    * The "Free-standing" pattern model has no diffraction from the rim or the outside of the
      horn. Main beam and gain are accurate, side lobes are good to 1 or 2 dB, and levels
      behind the horn are rough (typically several dB too low).

Flanges
    * Outline, thickness and hole positions follow IEC 60154-2 and MIL-DTL-3922/67 as tabulated in
      SPINNER TD-00077 issue L, checked against the Flann flange data sheet. Nominal values without
      tolerances: check the standard itself before you manufacture.
    * Flat flanges only. Gasket grooves, chokes, corner chamfers and the raised centre of the round
      dowelled flanges are left out. 4-40 threads are plain 2.26 mm tap-drill holes.
    * WR-975 and larger get the outline without holes, because the source does not give the
      position of every hole.
    * The flange has no influence on the simulated S11 or pattern.

Checked against an independent FDTD model (WR-90, 8.2 to 12.4 GHz)
    * S11 of a flanged open guide and a flanged 40 x 30 x 30 mm horn: within 0.01 (linear).
    * Gain at 10 GHz: 15.72 against 15.74 dBi for 70 x 52 x 60 mm, and 11.43 against 11.61 dBi for
      40 x 30 x 30 mm.

Axes: x = broad wall (H-plane), y = narrow wall (E-plane), z = boresight.
STEP files have z = 0 at the waveguide port. Far-field phase is referred to the
aperture centre. Time convention exp(+jwt).
"""
import csv
import datetime
import io
import json
import math
import sys
import textwrap
from dataclasses import asdict, dataclass, fields, replace
from functools import lru_cache

try:
    import matplotlib
    import numpy as np
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.cm import ScalarMappable
    from matplotlib.collections import LineCollection
    from matplotlib.colors import LinearSegmentedColormap, Normalize
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D
    from matplotlib.patches import Circle, Polygon, Rectangle
    from matplotlib.ticker import MaxNLocator
    from matplotlib.tri import Triangulation
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
except ImportError as e:
    sys.exit(f"Missing package: {e.name}\nInstall with:  pip install numpy matplotlib PySide6-Essentials")

APP = "Horn Simulator"
C0 = 299792458.0
ETA0 = 376.730313668

# EIA name, IEC name, a (inch), b (inch), recommended band (GHz)
WAVEGUIDES = [
    ("WR-2300", "R3", 23.0, 11.5, 0.32, 0.45), ("WR-2100", "R4", 21.0, 10.5, 0.35, 0.50),
    ("WR-1800", "R5", 18.0, 9.0, 0.45, 0.63), ("WR-1500", "R6", 15.0, 7.5, 0.50, 0.75),
    ("WR-1150", "R8", 11.5, 5.75, 0.63, 0.97), ("WR-975", "R9", 9.75, 4.875, 0.75, 1.15),
    ("WR-770", "R12", 7.7, 3.85, 0.97, 1.45), ("WR-650", "R14", 6.5, 3.25, 1.15, 1.72),
    ("WR-510", "R18", 5.1, 2.55, 1.45, 2.20), ("WR-430", "R22", 4.3, 2.15, 1.72, 2.60),
    ("WR-340", "R26", 3.4, 1.7, 2.20, 3.30), ("WR-284", "R32", 2.84, 1.34, 2.60, 3.95),
    ("WR-229", "R40", 2.29, 1.145, 3.30, 4.90), ("WR-187", "R48", 1.872, 0.872, 3.95, 5.85),
    ("WR-159", "R58", 1.59, 0.795, 4.90, 7.05), ("WR-137", "R70", 1.372, 0.622, 5.85, 8.20),
    ("WR-112", "R84", 1.122, 0.497, 7.05, 10.0), ("WR-102", "", 1.02, 0.51, 7.00, 11.0),
    ("WR-90", "R100", 0.9, 0.4, 8.20, 12.4), ("WR-75", "R120", 0.75, 0.375, 10.0, 15.0),
    ("WR-62", "R140", 0.622, 0.311, 12.4, 18.0), ("WR-51", "R180", 0.51, 0.255, 15.0, 22.0),
    ("WR-42", "R220", 0.42, 0.17, 18.0, 26.5), ("WR-34", "R260", 0.34, 0.17, 22.0, 33.0),
    ("WR-28", "R320", 0.28, 0.14, 26.5, 40.0), ("WR-22", "R400", 0.224, 0.112, 33.0, 50.0),
    ("WR-19", "R500", 0.188, 0.094, 40.0, 60.0), ("WR-15", "R620", 0.148, 0.074, 50.0, 75.0),
    ("WR-12", "R740", 0.122, 0.061, 60.0, 90.0), ("WR-10", "R900", 0.1, 0.05, 75.0, 110.0),
    ("WR-8", "R1200", 0.08, 0.04, 90.0, 140.0), ("WR-6", "R1400", 0.065, 0.0325, 110.0, 170.0),
    ("WR-5", "R1800", 0.051, 0.0255, 140.0, 220.0), ("WR-4", "R2200", 0.043, 0.0215, 172.0, 260.0),
    ("WR-3", "R2600", 0.034, 0.017, 220.0, 330.0),
]
NO_FLANGE, PLAIN = "None", "Plain plate"


@dataclass(frozen=True)
class Flange:
    """Port flange. w is along x (broad wall), h along y, all in mm. holes: (x, y, diameter, use)."""
    key: str
    label: str
    family: str              # "cover", "contact" or "plain"
    w: float
    h: float
    t: float
    holes: tuple = ()
    round: bool = False
    pattern: str = ""


def _mirror(points, d, use="bolt"):
    out = []
    for x, y in points:
        for q in ((x, y), (-x, y), (-x, -y), (x, -y)):
            q = tuple(0.0 if v == 0 else float(v) for v in q)
            if (*q, d, use) not in out:
                out.append((*q, d, use))
    return tuple(out)


def _build_flanges():
    lib, by_wg = {}, {}

    def put(wgs, fl):
        lib[fl.key] = fl
        for w in wgs.split():
            by_wg.setdefault("WR-" + w, []).append(fl.key)

    # Square cover flanges: WR, IEC, UG equivalent, side, thickness, hole y, hole x, hole diameter
    for wr, iec, ug, side, t, y, x, d in (
            (112, 84, "", 47.8, 6.4, 18.72, 17.17, 4.17), (90, 100, "UG-39/U", 41.4, 4.1, 16.26, 15.49, 4.17),
            (75, 120, "", 38.1, 4.1, 14.25, 13.21, 4.0), (62, 140, "UG-419/U", 33.3, 4.8, 12.14, 12.62, 4.0),
            (51, 180, "", 30.1, 4.1, 11.25, 10.285, 4.0), (42, 220, "UG-595/U", 22.4, 4.1, 8.51, 8.13, 3.0),
            (34, 260, "", 22.1, 4.1, 7.90, 7.50, 3.0), (28, 320, "UG-599/U", 19.1, 2.8, 6.73, 6.35, 3.0)):
        put(str(wr), Flange(f"UBR {iec}", f"UBR {iec}{' / ' + ug if ug else ''}, square", "cover", side, side, t,
                            _mirror([(x, y)], d), False, f"holes at x ±{x:g}, y ±{y:g}"))
    # Round cover flanges: WR, IEC, diameter, bolt circle, holes, hole diameter
    for wr, iec, dia, pcd, n, d in ((187, 48, 92.2, 82.55, 8, 5.0), (159, 58, 85.9, 76.20, 6, 5.0),
                                    (137, 70, 79.5, 69.85, 6, 5.0)):
        ring = tuple((pcd / 2 * math.cos(q), pcd / 2 * math.sin(q), d, "bolt")
                     for q in (math.pi / 2 + 2 * math.pi * i / n for i in range(n)))
        put(str(wr), Flange(f"UAR {iec}", f"UAR {iec}, round", "cover", dia, dia, 6.4, ring, True,
                            f"holes on a {pcd:g} mm circle"))
    # Round dowelled millimetre-wave flanges. Screws on the axes, dowels at 45 degrees. Seen from the
    # mating side with the broad wall horizontal, the pins are upper left and lower right.
    for wgs, key, dia, pcd in (("22", "UG-383/U", 28.58, 23.812), ("19", "UG-383/U-M", 28.58, 23.812),
                               ("15", "UG-385/U", 19.05, 14.288), ("12", "UG-387/U", 19.05, 14.288),
                               ("10 8 6 5 4 3", "UG-387/U-M", 19.05, 14.288)):
        c, q = pcd / 2, pcd / 2 * math.sqrt(0.5)
        holes = _mirror([(c, 0), (0, c)], 2.26, "4-40 tap drill") + (
            (q, q, 1.56, "dowel pin"), (-q, -q, 1.56, "dowel pin"),
            (-q, q, 1.70, "dowel hole"), (q, -q, 1.70, "dowel hole"))
        put(wgs, Flange(key, f"{key}, round, dowelled", "cover", dia, dia, 4.064, holes, True,
                        f"holes on a {pcd:g} mm circle"))
    # Rectangular contact flanges: WR, IEC, h, w, thickness, E, F, G, H, D, hole diameter.
    # Side rows sit at y = E with x = G (and D, and 0), end holes at x = H with y = F (or 0).
    for wr, iec, h, w, t, E, F, G, H, D, d in (
            (2300, 3, 384.2, 676.3, 15.88, 0, 0, 0, 0, 0, 0), (2100, 4, 358.8, 625.5, 15.88, 0, 0, 0, 0, 0, 0),
            (1800, 5, 317.5, 546.1, 9.52, 0, 0, 0, 0, 0, 0), (1500, 6, 279.4, 469.9, 9.52, 0, 0, 0, 0, 0, 0),
            (1150, 8, 234.96, 381.0, 9.52, 0, 0, 0, 0, 0, 0), (975, 9, 212.73, 336.55, 9.52, 0, 0, 0, 0, 0, 0),
            (770, 12, 187.36, 284.98, 9.52, 74.30, 25.40, 101.60, 123.19, 50.80, 10.4),
            (650, 14, 138.1, 220.7, 12.7, 58.69, 31.73, 60.30, 100.00, 0, 8.0),
            (510, 18, 120.0, 185.0, 12.7, 50.04, 25.02, 50.04, 82.50, 0, 8.0),
            (430, 22, 106.4, 161.1, 12.7, 43.69, 23.82, 45.39, 70.99, 0, 6.35),
            (340, 26, 95.3, 138.1, 12.7, 38.10, 17.04, 34.14, 59.53, 0, 6.35),
            (284, 32, 76.2, 114.3, 10.0, 29.57, 14.68, 32.54, 48.61, 0, 6.35),
            (229, 40, 69.9, 98.4, 10.0, 26.67, 12.70, 27.18, 41.15, 0, 6.35),
            (187, 48, 63.5, 88.9, 10.0, 23.22, 11.12, 14.30, 35.92, None, 6.35),
            (159, 58, 61.9, 81.0, 10.0, 22.23, 9.52, 12.70, 32.33, None, 6.35),
            (137, 70, 49.2, 68.3, 10.0, 18.26, 7.94, 11.11, 27.79, None, 5.0),
            (112, 84, 44.5, 63.5, 7.5, 16.27, 7.94, 9.52, 24.21, None, 4.0),
            (90, 100, 40.5, 53.2, 7.5, 14.68, 7.94, 7.94, 21.03, None, 4.0),
            (75, 120, 39.5, 49.0, 7.5, 14.29, 0, 7.94, 19.05, None, 4.0),
            (62, 140, 36.5, 44.5, 7.5, 12.70, 0, 5.97, 16.67, None, 4.0),
            (51, 180, 35.5, 42.0, 7.5, 12.70, 0, 5.97, 15.87, None, 4.0),
            (42, 220, 32.0, 38.0, 6.5, 10.00, 0, 5.10, 14.00, None, 3.0),
            (34, 260, 32.0, 36.0, 6.5, 10.00, 0, 5.10, 13.00, None, 3.0),
            (28, 320, 31.0, 34.0, 6.5, 9.70, 0, 5.10, 12.20, None, 3.0)):
        holes, pattern = (), "outline only, no holes"
        if d:                                    # D is None: no hole on the centre line of the side rows
            rows = [(G, E)] + ([(D, E)] if D else []) + ([(0, E)] if D is not None else [])
            holes = _mirror(rows + [(H, F)], d)
            xs, ys = (", ".join(f"±{v:g}" if v else "0" for v in sorted({abs(q[i]) for q in holes})) for i in (0, 1))
            pattern = f"holes at x {xs}\nand y {ys}"
        eia = f" / CPR {wr}F" if iec <= 100 else ""
        put(str(wr), Flange(f"UDR {iec}", f"UDR {iec}{eia}, rectangular", "contact", w, h, t, holes, False, pattern))
    return lib, by_wg


FLANGES, FLANGES_FOR = _build_flanges()


def flange_choices(waveguide, a_mm):
    """Standard flanges for a waveguide. A custom size gets those of the nearest standard guide."""
    if waveguide not in [w[0] for w in WAVEGUIDES]:
        waveguide = min((w for w in WAVEGUIDES if w[0] in FLANGES_FOR), key=lambda w: abs(math.log(w[2] * 25.4 / a_mm)))[0]
    return FLANGES_FOR.get(waveguide, [])


# name: (target number of aperture modes, flare steps per wavelength)
ACCURACY = {"Fast": (80, 12), "Standard": (160, 24), "Fine": (300, 36)}
FREE, PLATE = "Free-standing horn", "Aperture in large metal plate"


@dataclass
class Params:
    """All inputs. Lengths in mm, frequencies in GHz."""
    waveguide: str = "WR-90"
    a: float = 22.86
    b: float = 10.16
    feed: float = 25.0
    A: float = 70.0
    B: float = 52.0
    length: float = 60.0
    wall: float = 2.0
    flange: str = "UBR 100"
    flange_w: float = 41.4
    flange_h: float = 41.4
    flange_t: float = 4.1
    f1: float = 8.2
    f2: float = 12.4
    points: int = 43
    accuracy: str = "Standard"
    ff: float = 10.0
    model: str = FREE

    @property
    def fc(self):
        return C0 / (2 * self.a * 1e-3) / 1e9

    def port_flange(self):
        """The flange to build, or None. The thickness can always be changed, the size only on a plain plate."""
        if self.flange == NO_FLANGE:
            return None
        if self.flange in FLANGES:
            return replace(FLANGES[self.flange], t=self.flange_t)
        return Flange(PLAIN, PLAIN, "plain", self.flange_w, self.flange_h, self.flange_t)

    def bolt_room(self):
        """Free length (mm) behind the flange for a bolt head twice as wide as its hole, or None."""
        fl = self.port_flange()
        bolts = [q for q in fl.holes if "dowel" not in q[3]] if fl else []
        if not bolts:
            return None
        ox, oy, back = self.outer_offsets()
        hx, hy, start, end = self.a / 2 + self.wall, self.b / 2 + self.wall, self.feed - back, self.feed + self.length
        part = lambda gap, grow: 0.0 if gap <= 0 else gap / grow if grow > 0 else math.inf
        hit = [max(part(abs(x) - d - hx, self.A / 2 + ox - hx), part(abs(y) - d - hy, self.B / 2 + oy - hy))
               for x, y, d, _ in bolts]
        return start + min(hit) * (end - start) - fl.t if min(hit) <= 1 else math.inf

    def outer_offsets(self):
        """Wall offset at the aperture (x, y) and how far behind the throat the outer flare starts."""
        tx = math.atan((self.A - self.a) / 2 / self.length)
        ty = math.atan((self.B - self.b) / 2 / self.length)
        back = self.wall * max(math.tan(tx / 2), math.tan(ty / 2))
        return self.wall / math.cos(tx), self.wall / math.cos(ty), back

    def problem(self):
        """Reason the horn cannot be simulated, or ''."""
        if self.b > self.a:
            return "Waveguide height b must not exceed width a."
        if self.A < self.a or self.B < self.b:
            return "The aperture must be at least as large as the waveguide."
        if self.f2 <= self.f1:
            return "Stop frequency must be above start frequency."
        if self.f1 < 1.03 * self.fc:
            return f"Start frequency must be above {1.03 * self.fc:.4g} GHz (TE10 cut-off is {self.fc:.4g})."
        lam = C0 / (self.f2 * 1e9) * 1e3
        if self.A * self.B > 500 * lam * lam or max(self.A, self.B) > 40 * lam or self.length > 120 * lam:
            return "Horn is too large in wavelengths for this solver (limit about 22 x 22)."
        return ""

    def step_problem(self):
        """Reason the metal solid cannot be built, or ''."""
        fl = self.port_flange()
        need = self.outer_offsets()[2] + (fl.t if fl else 0)
        if self.feed <= need:
            return f"Metal model needs a feed length above {need:.3g} mm for this wall and flange."
        if fl:
            hx, hy = self.a / 2 + self.wall, self.b / 2 + self.wall
            if (math.hypot(hx, hy) >= fl.w / 2) if fl.round else (hx >= fl.w / 2 or hy >= fl.h / 2):
                return "The flange must be larger than the waveguide outside dimensions."
            if any(math.hypot(max(abs(x) - hx, 0), max(abs(y) - hy, 0)) <= d / 2 for x, y, d, _ in fl.holes):
                return "The flange holes cut into the waveguide wall. Use a thinner wall or another flange."
        return ""


# ----------------------------------------------------------------------------------------
#  Field solver
# ----------------------------------------------------------------------------------------
def _sinc(x):
    return np.sinc(x / np.pi)


@lru_cache(maxsize=256)
def _leggauss(n):
    return np.polynomial.legendre.leggauss(n)


def _gauss(n, lo, hi):
    x, w = _leggauss(n)
    return 0.5 * (hi - lo) * x + 0.5 * (hi + lo), 0.5 * (hi - lo) * w


class ModeSet:
    """TE and TM modes (m odd, n even) of a centred a x b guide with cut-off wavenumber <= kmax."""

    def __init__(self, a, b, kmax):
        self.a, self.b = a, b
        rows = [(1, 0, 0)]
        for m in range(1, max(2, int(kmax * a / np.pi) + 2), 2):
            for n in range(0, int(kmax * b / np.pi) + 2, 2):
                if math.hypot(m * np.pi / a, n * np.pi / b) <= kmax:
                    if (m, n) != (1, 0):
                        rows.append((m, n, 0))
                    if n > 0:
                        rows.append((m, n, 1))
        r = np.array(rows)
        self.size = len(rows)
        self.tm = r[:, 2].astype(bool)
        self.kx, self.ky = r[:, 0] * np.pi / a, r[:, 1] * np.pi / b
        self.kc = np.hypot(self.kx, self.ky)
        norm = np.where(r[:, 1] == 0, math.sqrt(2.0), 2.0) / (self.kc * math.sqrt(a * b))
        # Ex = cx sin(kx x) sin(ky y),  Ey = cy cos(kx x) cos(ky y),  integral |e|^2 dS = 1
        self.cx = np.where(self.tm, -self.kx, self.ky) * norm
        self.cy = np.where(self.tm, self.ky, self.kx) * norm

    def line(self, k0):
        """Propagation constant and wave admittance (times eta0) of every mode."""
        kz = np.sqrt((k0 * k0 - self.kc ** 2) * (1 - 1e-12j) + 0j)
        kz = np.where(kz.imag > 0, -kz, kz)
        return 1j * kz, np.where(self.tm, k0 / kz, kz / k0)

    def spectrum(self, kx, ky):
        """Fourier transforms of Ex and Ey of every mode at the wavenumbers kx, ky (all real)."""
        ha, hb = self.a / 2, self.b / 2
        kx, ky = kx[:, None], ky[:, None]
        xm, xp = _sinc((kx - self.kx) * ha), _sinc((kx + self.kx) * ha)
        ym, yp = _sinc((ky - self.ky) * hb), _sinc((ky + self.ky) * hb)
        return (-self.cx * (ha * hb) * (xm - xp) * (ym - yp),
                self.cy * (ha * hb) * (xm + xp) * (ym + yp))

    def fields(self, x, y):
        """Ex and Ey of every mode at points x, y."""
        x, y = np.asarray(x)[..., None], np.asarray(y)[..., None]
        return (self.cx * np.sin(self.kx * x) * np.sin(self.ky * y),
                self.cy * np.cos(self.kx * x) * np.cos(self.ky * y))


def mode_overlap(small, large):
    """M[i, j] = integral of e_i(small) . e_j(large) over the smaller cross-section."""
    def pair(p, q, h):
        d, s = _sinc((p[:, None] - q[None]) * h), _sinc((p[:, None] + q[None]) * h)
        return h * (d + s), h * (d - s)
    xc, xs = pair(small.kx, large.kx, small.a / 2)
    yc, ys = pair(small.ky, large.ky, small.b / 2)
    return np.outer(small.cx, large.cx) * xs * ys + np.outer(small.cy, large.cy) * xc * yc


def radiation_admittance(modes, k0, kint):
    """Admittance matrix (times eta0) of the aperture modes looking into the half space."""
    diag = math.hypot(modes.a, modes.b)

    def block(kr, w_tm, w_te):
        ph, wp = _gauss(int(kr.max() * diag * 0.275) + 14, 0, np.pi / 2)
        KR, PH = np.meshgrid(kr, ph, indexing="ij")
        c, s = np.cos(PH).ravel(), np.sin(PH).ravel()
        fx, fy = modes.spectrum(KR.ravel() * c, KR.ravel() * s)
        radial = fx * c[:, None] + fy * s[:, None]
        azimuth = fy * c[:, None] - fx * s[:, None]
        return (radial.T @ (np.outer(w_tm, wp).ravel()[:, None] * radial)
                + azimuth.T @ (np.outer(w_te, wp).ravel()[:, None] * azimuth))

    count = lambda span: int(span * diag * 0.275) + 14
    # visible region -> conductance
    t, w = _gauss(count(k0), 0, np.pi / 2)
    G = block(k0 * np.sin(t), w * k0**2 * np.sin(t), w * k0**2 * np.sin(t) * np.cos(t)**2)
    # evanescent region -> susceptance (kr = k0 cosh u removes the edge singularity)
    k1 = min(1.6 * k0, kint)
    u, w = _gauss(count(k1 - k0), 0, math.acosh(k1 / k0))
    S = block(k0 * np.cosh(u), w * k0**2 * np.cosh(u), -w * k0**2 * np.sinh(u)**2 * np.cosh(u))
    lo = k1
    while lo < 0.999 * kint:
        hi = min(kint, 2 * lo)
        kr, w = _gauss(count(hi - lo), lo, hi)
        q = np.sqrt(kr**2 - k0**2)
        S = S + block(kr, w * k0 * kr / q, -w * q * kr / k0)
        lo = hi
    return (G + 1j * S) / np.pi**2


@dataclass
class Solution:
    f: float                 # Hz
    s11: complex             # at the waveguide port
    V: np.ndarray            # aperture mode voltages, 1 W incident
    I: np.ndarray            # aperture mode currents
    sections: list           # (z in m, ModeSet, V) along the horn
    scale: float = 0.0       # power correction of the free-standing pattern, set on first use

    @property
    def power(self):
        """Power through the aperture in W (equals 1 - |S11|^2)."""
        return 0.5 * float(np.real(np.vdot(self.I, self.V)))


class HornSolver:
    """The flare is a staircase of short uniform guides. The aperture admittance matrix is carried
    back to the throat, then the TE10 wave is carried forward to get the aperture field."""

    def __init__(self, a, b, A, B, length, feed, fmax, n_modes=160, steps_per_wave=24):
        lam = C0 / fmax
        self.length, self.feed = length, feed
        self.kmax = max(1.35 * 2 * np.pi / lam, math.sqrt(8 * np.pi * n_modes / (A * B)))
        flare = max(A - a, B - b)
        self.steps = max(1, math.ceil(max(length, flare) * steps_per_wave / lam)) if flare > 1e-9 else 1
        self.dz = length / self.steps
        t = (np.arange(self.steps) + 0.5) / self.steps
        sizes = [(a, b)] + [(a + (A - a) * s, b + (B - b) * s) for s in t] + [(A, B)]
        self.modes = [ModeSet(p, q, self.kmax) for p, q in sizes]
        self.M = [mode_overlap(p, q) for p, q in zip(self.modes[:-1], self.modes[1:])]

    @classmethod
    def from_params(cls, p, accuracy=None):
        n, s = ACCURACY[accuracy or p.accuracy]
        return cls(*(1e-3 * v for v in (p.a, p.b, p.A, p.B, p.length, p.feed)), p.f2 * 1e9, n, s)

    def solve(self, f):
        k0 = 2 * np.pi * f / C0
        Y_ap = Y = radiation_admittance(self.modes[-1], k0, 3 * self.kmax)
        transfer = []
        for i in range(self.steps, 0, -1):
            Y = self.M[i] @ Y @ self.M[i].T
            g, y0 = self.modes[i].line(k0)
            gl = g * self.dz
            C, S = y0 / np.tanh(gl), y0 / np.sinh(np.where(gl.real > 300, 300, gl))
            d = np.diag_indices(len(g))
            Y[d] += C
            X = np.linalg.solve(Y, np.diag(S))
            transfer.append(X)
            Y = -S[:, None] * X
            Y[d] += C
        Y = self.M[0] @ Y @ self.M[0].T
        g, y0 = self.modes[0].line(k0)
        R = np.linalg.solve(np.diag(y0) + Y, np.diag(y0) - Y)[:, 0]
        inc = math.sqrt(2 * ETA0 / y0[0].real)                       # 1 W incident at the port
        at_throat = inc * np.exp(-g[0] * self.feed)
        sections = []
        for z in np.linspace(0, self.feed, max(2, int(self.feed / self.dz) + 1)):
            V = R * at_throat * np.exp(-g * (self.feed - z))
            V[0] += inc * np.exp(-g[0] * z)
            sections.append((z, self.modes[0], V))
        V = sections[-1][2]
        for i in range(1, self.steps + 1):
            V = transfer[-i] @ (self.M[i - 1].T @ V)
            sections.append((self.feed + i * self.dz, self.modes[i], V))
        V = self.M[-1].T @ V
        sections[-1] = (self.feed + self.length, self.modes[-1], V)
        return Solution(f, R[0] * np.exp(-2 * g[0] * self.feed), V, Y_ap @ V / ETA0, sections)

    def far_field(self, sol, theta, phi, model=FREE):
        """r E_theta and r E_phi (V) without the factor exp(-jkr), 1 W incident. Angles in radians.

        The free-standing model leaves out currents on the outside of the horn, so on its own it
        radiates 1 to 4 % too little power (more for a bare waveguide). The pattern is scaled so that
        radiated and accepted power agree. This brings the gain within 0.2 dB of FDTD results."""
        k0 = 2 * np.pi * sol.f / C0
        if model == FREE and not sol.scale:
            size = k0 * math.hypot(self.modes[-1].a, self.modes[-1].b)
            x, w = _leggauss(int(size / 2) + 24)
            ph, wp = _gauss(int(size / 4) + 8, 0, np.pi / 2)
            sol.scale = 1.0
            Et, Ep = self.far_field(sol, np.arccos(x)[:, None], ph[None], FREE)
            radiated = 4 * float(w @ (abs(Et)**2 + abs(Ep)**2) @ wp) / (2 * ETA0)
            sol.scale = math.sqrt(sol.power / radiated)
        th, ph = np.broadcast_arrays(np.asarray(theta, float), np.asarray(phi, float))
        shape, th, ph = th.shape, th.ravel(), ph.ravel()
        ct, st, cp, sp = np.cos(th), np.sin(th), np.cos(ph), np.sin(ph)
        fx, fy = self.modes[-1].spectrum(k0 * st * cp, k0 * st * sp)
        Px, Py = fx @ sol.V, fy @ sol.V
        if model == PLATE:                                           # nothing behind the plate
            c = 1j * k0 / (2 * np.pi) * (ct >= -1e-12)
            Et, Ep = c * (Px * cp + Py * sp), c * ct * (Py * cp - Px * sp)
        else:                                                        # aperture E and H in free space
            Qx, Qy = -fy @ sol.I, fx @ sol.I
            c = 1j * k0 / (4 * np.pi) * sol.scale
            Et = c * (Px * cp + Py * sp + ETA0 * ct * (Qy * cp - Qx * sp))
            Ep = c * (ct * (Py * cp - Px * sp) - ETA0 * (Qy * sp + Qx * cp))
        return Et.reshape(shape), Ep.reshape(shape)


def db(x, floor=1e-12):
    return 10 * np.log10(np.maximum(x, floor))


def co_cross(Et, Ep, phi):
    """Ludwig-3 components for a y-polarised horn."""
    return Et * np.sin(phi) + Ep * np.cos(phi), Et * np.cos(phi) - Ep * np.sin(phi)


def beam_metrics(theta, gain):
    """Half-power beamwidth and highest side lobe of a symmetric cut (theta in deg from 0, gain in dB)."""
    peak = gain.max()
    i = int(gain.argmax())
    below = np.nonzero(gain[i:] < peak - 3.0103)[0]
    hpbw = float("nan")
    if len(below):
        j = i + below[0]
        hpbw = 2 * np.interp(peak - 3.0103, [gain[j], gain[j - 1]], [theta[j], theta[j - 1]])
    lobes = [gain[n] for n in range(i + 1, len(gain) - 1)
             if theta[n] < 90 and gain[n] >= gain[n - 1] and gain[n] > gain[n + 1] and gain[n] > peak - 60]
    return hpbw, (max(lobes) - peak if lobes else float("nan"))


def phase_centre(theta, field, k0, hpbw):
    """Distance (m) of the phase centre in front of the aperture, fitted over the 3 dB beam."""
    if not np.isfinite(hpbw):
        return float("nan")
    sel = theta <= max(hpbw / 2, 2.0)
    c = np.cos(np.radians(theta[sel]))
    return float(np.polyfit(k0 * c, np.unwrap(np.angle(field[sel])), 1)[0])


def analyse(solver, sol, model, n_theta=721, full=True):
    """Cuts and headline numbers for one frequency."""
    th = np.linspace(0, 180, n_theta)
    to_gain = 4 * np.pi / (2 * ETA0) / sol.power
    out = {"f": sol.f, "s11": sol.s11, "theta": th, "mismatch_db": float(db(1 - abs(sol.s11)**2)), "cuts": {}}
    k0 = 2 * np.pi * sol.f / C0
    for key, phi in (("E", 90.0), ("H", 0.0)) + ((("D", 45.0),) if full else ()):
        p = math.radians(phi)
        co, cx = co_cross(*solver.far_field(sol, np.radians(th), p, model), p)
        g = db(abs(co)**2 * to_gain)
        cut = {"phi": phi, "co": g, "cx": db(abs(cx)**2 * to_gain)}
        cut["hpbw"], cut["sll"] = beam_metrics(th, g)
        cut["pc"] = phase_centre(th, co, k0, cut["hpbw"]) if full else None
        out["cuts"][key] = cut
    out["boresight"] = float(out["cuts"]["E"]["co"][0])
    out["peak"] = float(max(c["co"].max() for c in out["cuts"].values()))
    if full:
        front = th <= 90
        out["xpol"] = float(out["cuts"]["D"]["cx"][front].max() - out["peak"])
    return out


def size_for_gain(a, b, gain_dbi, f, solver_fmax):
    """Optimum pyramidal horn (mm in, mm out) for a gain, then trimmed with the field solver."""
    lam = C0 / f * 1e3
    target, eff = gain_dbi, 0.51
    best, error = None, 1e9
    for _ in range(5):
        G = 10 ** (target / 10)
        r = np.roots([1, -a, 0, 3 * b * G * lam**2 / (8 * np.pi * eff), -3 * (G * lam**2 / (4 * np.pi * eff))**2 / 2])
        r = [x.real for x in r if abs(x.imag) < 1e-6 * lam and x.real > a]
        if not r:
            return None
        A = min(r)
        B = G * lam**2 / (4 * np.pi * eff * A)
        L = A * (A - a) / (3 * lam)
        if B <= b * 1.02 or L < 0.1 * lam:
            return None
        s = HornSolver(a * 1e-3, b * 1e-3, A * 1e-3, B * 1e-3, L * 1e-3, 0.0, solver_fmax, *ACCURACY["Fast"])
        got = analyse(s, s.solve(f), FREE, 181, False)["boresight"]
        if abs(got - gain_dbi) < error:
            best, error = (A, B, L), abs(got - gain_dbi)
        if error < 0.01:
            break
        target += gain_dbi - got
    return best


# ----------------------------------------------------------------------------------------
#  Solid geometry and STEP export
# ----------------------------------------------------------------------------------------
def _clean(rings):
    """Drop repeated and collinear rings, which would create needless faces."""
    out = []
    for r in rings:
        if out and max(abs(p - q) for p, q in zip(out[-1], r)) < 1e-9:
            continue
        if len(out) >= 2:
            (z0, x0, y0), (z1, x1, y1), (z2, x2, y2) = out[-2], out[-1], r
            if abs((x1 - x0) * (z2 - z0) - (x2 - x0) * (z1 - z0)) < 1e-9 and \
               abs((y1 - y0) * (z2 - z0) - (y2 - y0) * (z1 - z0)) < 1e-9 and abs(z2 - z0) > 1e-9:
                out.pop()
        out.append(r)
    return out


def metal_rings(p):
    """Rectangles (z, half width, half height) running along the outside, then back along the inside."""
    ox, oy, back = p.outer_offsets()
    hx, hy = p.a / 2 + p.wall, p.b / 2 + p.wall
    end = p.feed + p.length
    outer = []
    fl = p.port_flange()
    if fl:                                       # these two rings are circles when the flange is round
        outer += [(0.0, fl.w / 2, fl.h / 2), (fl.t, fl.w / 2, fl.h / 2), (fl.t, hx, hy)]
    else:
        outer += [(0.0, hx, hy)]
    outer += [(p.feed - back, hx, hy), (end, p.A / 2 + ox, p.B / 2 + oy)]
    inner = [(end, p.A / 2, p.B / 2), (p.feed, p.a / 2, p.b / 2), (0.0, p.a / 2, p.b / 2)]
    return _clean(outer) + _clean(inner)


def air_rings(p):
    return _clean([(0.0, p.a / 2, p.b / 2), (p.feed, p.a / 2, p.b / 2), (p.feed + p.length, p.A / 2, p.B / 2)])


def write_step(path, rings, tube, name, flange=None):
    """Write one watertight solid as STEP AP214, in mm.
    tube=True joins the last ring to the first (metal shell). tube=False caps both ends (air volume).
    flange: the Flange whose outline is rings 0 and 1. Adds its holes and, if round, its round edge."""
    ent = []

    def add(s):
        ent.append(s)
        return len(ent)

    def num(v):
        s = f"{(0.0 if abs(v) < 1e-12 else v):.10G}"
        if "E" in s:
            m, e = s.split("E")
            return (m if "." in m else m + ".") + "E" + e
        return s if "." in s else s + "."

    refs = lambda ids: "(" + ",".join(f"#{i}" for i in ids) + ")"
    point = lambda v: add("CARTESIAN_POINT('',(" + ",".join(num(c) for c in v) + "))")
    direction = lambda v: add("DIRECTION('',(" + ",".join(num(c) for c in v / np.linalg.norm(v)) + "))")

    X, Z = np.array([1.0, 0, 0]), np.array([0, 0, 1.0])
    axes = lambda origin, z, x: add(f"AXIS2_PLACEMENT_3D('',#{point(origin)},#{direction(z)},#{direction(x)})")
    disc = {0, 1} if flange and flange.round else set()
    P = [np.array([(x, y, z), (-x, y, z), (-x, -y, z), (x, -y, z)], float) for z, x, y in rings]
    vert = [[] if i in disc else [add(f"VERTEX_POINT('',#{point(v)})") for v in ring] for i, ring in enumerate(P)]

    def edge(v1, p1, v2, p2):
        d = p2 - p1
        vec = add(f"VECTOR('',#{direction(d)},{num(float(np.linalg.norm(d)))})")
        line = add(f"LINE('',#{point(p1)},#{vec})")
        return add(f"EDGE_CURVE('',#{v1},#{v2},#{line},.T.)")

    def circle(cx, cy, rad, z):
        """Two half-circle edges, counter-clockwise seen from +z: (vertices, points, edges)."""
        pts = [np.array([cx + rad, cy, z]), np.array([cx - rad, cy, z])]
        v = [add(f"VERTEX_POINT('',#{point(q)})") for q in pts]
        c = add(f"CIRCLE('',#{axes((cx, cy, z), Z, X)},{num(rad)})")
        return v, pts, [add(f"EDGE_CURVE('',#{v[j]},#{v[1 - j]},#{c},.T.)") for j in (0, 1)]

    n = len(rings)
    discs = {i: circle(0.0, 0.0, rings[i][1], rings[i][0]) for i in disc}
    around = [discs[i][2] if i in disc else
              [edge(vert[i][j], P[i][j], vert[i][(j + 1) % 4], P[i][(j + 1) % 4]) for j in range(4)] for i in range(n)]
    faces = []

    def face(loops, origin, normal, xdir, radius=None, outward=True):
        """Plane, or with radius a cylinder about normal. outward=False: metal is outside the cylinder."""
        bounds = []
        for k, loop in enumerate(loops):
            oriented = [add(f"ORIENTED_EDGE('',*,*,#{e},{'.T.' if fwd else '.F.'})") for e, fwd in loop]
            el = add(f"EDGE_LOOP('',{refs(oriented)})")
            bounds.append(add(f"FACE_{'OUTER_' if k == 0 else ''}BOUND('',#{el},.T.)"))
        ax = axes(origin, normal, xdir)
        surf = add(f"PLANE('',#{ax})" if radius is None else f"CYLINDRICAL_SURFACE('',#{ax},{num(radius)})")
        faces.append(add(f"ADVANCED_FACE('',{refs(bounds)},#{surf},{'.T.' if outward else '.F.'})"))

    def cylinder(low, high, cx, cy, rad, z, outward):
        """Two half cylinders between two circles, which avoids a seam edge."""
        rail = [edge(low[0][j], low[1][j], high[0][j], high[1][j]) for j in (0, 1)]
        for j in (0, 1):
            loop = [(low[2][j], True), (rail[1 - j], True), (high[2][j], False), (rail[j], False)]
            if not outward:
                loop = [(e, not fwd) for e, fwd in reversed(loop)]
            face([loop], (cx, cy, z), Z, X, rad, outward)

    forward = lambda i: [(e, True) for e in around[i]]
    reverse = lambda i: [(e, False) for e in reversed(around[i])]
    drilled = []
    if flange:
        for x, y, d, _ in flange.holes:
            low, high = circle(x, y, d / 2, rings[0][0]), circle(x, y, d / 2, rings[1][0])
            cylinder(low, high, x, y, d / 2, rings[0][0], False)
            drilled.append((low[2], high[2]))
    for i in range(n if tube else n - 1):
        k = (i + 1) % n
        if abs(rings[i][0] - rings[k][0]) < 1e-9:                    # flat rim: rectangle with a hole
            bigger = rings[i][1] > rings[k][1]
            loops = [forward(i), reverse(k)] if bigger else [reverse(k), forward(i)]
            if flange and i == 1:                                    # back of the flange
                loops += [[(e, False) for e in reversed(high)] for _, high in drilled]
            if flange and k == 0:                                    # mating face
                loops += [[(e, True) for e in low] for low, _ in drilled]
            face(loops, P[i][0], np.array([0, 0, 1.0 if bigger else -1.0]), X)
        elif i in disc:
            cylinder(discs[0], discs[1], 0.0, 0.0, rings[0][1], rings[0][0], True)
        else:                                                        # four side walls
            rail = [edge(vert[i][j], P[i][j], vert[k][j], P[k][j]) for j in range(4)]
            for j in range(4):
                q = (j + 1) % 4
                u, v = P[i][q] - P[i][j], P[k][j] - P[i][j]
                face([[(around[i][j], True), (rail[q], True), (around[k][j], False), (rail[j], False)]],
                     P[i][j], np.cross(u, v), u)
    if not tube:
        face([reverse(0)], P[0][0], np.array([0, 0, -1.0]), X)
        face([forward(n - 1)], P[-1][0], np.array([0, 0, 1.0]), X)

    shell = add(f"CLOSED_SHELL('',{refs(faces)})")
    solid = add(f"MANIFOLD_SOLID_BREP('{name}',#{shell})")
    origin = add(f"AXIS2_PLACEMENT_3D('',#{point((0, 0, 0))},#{direction(np.array([0, 0, 1.0]))},#{direction(X)})")
    mm = add("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
    rad = add("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    sr = add("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    unc = add(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-6),#{mm},'distance_accuracy_value','')")
    ctx = add("(GEOMETRIC_REPRESENTATION_CONTEXT(3)"
              f"GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{unc}))"
              f"GLOBAL_UNIT_ASSIGNED_CONTEXT((#{mm},#{rad},#{sr}))REPRESENTATION_CONTEXT('','3D'))")
    shape = add(f"ADVANCED_BREP_SHAPE_REPRESENTATION('{name}',(#{origin},#{solid}),#{ctx})")
    app = add("APPLICATION_CONTEXT('core data for automotive mechanical design processes')")
    add(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#{app})")
    pctx = add(f"PRODUCT_CONTEXT('',#{app},'mechanical')")
    prod = add(f"PRODUCT('{name}','{name}','',(#{pctx}))")
    add(f"PRODUCT_RELATED_PRODUCT_CATEGORY('part',$,(#{prod}))")
    form = add(f"PRODUCT_DEFINITION_FORMATION('','',#{prod})")
    dctx = add(f"PRODUCT_DEFINITION_CONTEXT('part definition',#{app},'design')")
    pdef = add(f"PRODUCT_DEFINITION('design','',#{form},#{dctx})")
    pds = add(f"PRODUCT_DEFINITION_SHAPE('','',#{pdef})")
    add(f"SHAPE_DEFINITION_REPRESENTATION(#{pds},#{shape})")
    stamp = datetime.datetime.now().isoformat(timespec="seconds")
    with open(path, "w", encoding="ascii", newline="\n") as fh:
        fh.write("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('Horn antenna'),'2;1');\n")
        fh.write(f"FILE_NAME('{name}.step','{stamp}',(''),(''),'{APP}','{APP}','');\n")
        fh.write("FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n")
        fh.writelines(f"#{i}={s};\n" for i, s in enumerate(ent, 1))
        fh.write("ENDSEC;\nEND-ISO-10303-21;\n")


# ----------------------------------------------------------------------------------------
#  Result files
# ----------------------------------------------------------------------------------------
def describe(p):
    return (f"{p.waveguide} a={p.a:g} b={p.b:g} feed={p.feed:g} A={p.A:g} B={p.B:g} length={p.length:g} mm")


def write_touchstone(path, p, freqs, s11):
    with open(path, "w", encoding="ascii", newline="\n") as fh:
        fh.write(f"! {APP}: {describe(p)}\n! S11 at the waveguide port, normalised to the TE10 mode impedance\n")
        fh.write("# GHZ S RI R 50\n")
        for f, s in zip(freqs, s11):
            fh.write(f"{f / 1e9:.9g} {s.real:.9e} {s.imag:.9e}\n")


def write_far_field(path, p, solver, sol, model, step):
    th = np.linspace(0, 180, int(round(180 / step)) + 1)
    ph = np.arange(int(round(360 / step))) * step
    TH, PH = np.meshgrid(th, ph, indexing="ij")
    Et, Ep = solver.far_field(sol, np.radians(TH), np.radians(PH), model)
    co, cx = co_cross(Et, Ep, np.radians(PH))
    k = 4 * np.pi / (2 * ETA0)
    gain = db((abs(Et)**2 + abs(Ep)**2) * k / sol.power)
    cols = [TH, PH, Et.real, Et.imag, Ep.real, Ep.imag, gain, gain + db(1 - abs(sol.s11)**2),
            db(abs(co)**2 * k / sol.power), db(abs(cx)**2 * k / sol.power)]
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(f"# {APP}: {describe(p)}\n# frequency {sol.f / 1e9:.9g} GHz, {model}\n")
        fh.write("# fields are r*E in V for 1 W incident, exp(-jkr) removed, phase origin at aperture centre\n")
        w = csv.writer(fh)
        w.writerow(["theta_deg", "phi_deg", "re_Etheta", "im_Etheta", "re_Ephi", "im_Ephi",
                    "gain_dBi", "realized_gain_dBi", "gain_co_dBi", "gain_cross_dBi"])
        for row in zip(*(c.ravel() for c in cols)):
            w.writerow([f"{row[0]:g}", f"{row[1]:g}"] + [f"{v:.6e}" for v in row[2:6]] + [f"{v:.4f}" for v in row[6:]])


def write_cuts(path, p, res, model):
    c = res["cuts"]
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(f"# {APP}: {describe(p)}\n# frequency {res['f'] / 1e9:.9g} GHz, {model}, gain in dBi (Ludwig-3)\n")
        w = csv.writer(fh)
        w.writerow(["theta_deg", "E_plane_co", "H_plane_co", "D45_plane_co", "D45_plane_cross"])
        for row in zip(res["theta"], c["E"]["co"], c["H"]["co"], c["D"]["co"], c["D"]["cx"]):
            w.writerow([f"{row[0]:g}"] + [f"{v:.4f}" for v in row[1:]])


# ----------------------------------------------------------------------------------------
#  Plots, shared by the window and the PDF report
# ----------------------------------------------------------------------------------------
INK, MUTED, GRID, SURFACE = "#191919", "#666666", "#e4e4e4", "#ffffff"
BLUE, ORANGE, AQUA, YELLOW, RED = "#257de0", "#f47230", "#00b894", "#f2a600", "#c92f30"
METAL, EDGE = "#c3ccd6", "#4a5560"
SEQ = LinearSegmentedColormap.from_list("seq", ["#ffffff", "#cce3fd", "#84b9f3", "#338ced", "#1757ac", "#0e3d7e"])
DIV = LinearSegmentedColormap.from_list("div", ["#0f4a96", "#338ced", "#efefef", "#ec4647", "#8f1f20"])
STYLE = {
    "font.family": "DejaVu Sans", "figure.dpi": 100, "font.size": 9, "axes.titlesize": 10, "axes.titleweight": "bold",
    "axes.titlelocation": "left", "axes.edgecolor": "#bdbdbd", "axes.labelcolor": MUTED, "text.color": INK,
    "xtick.color": MUTED, "ytick.color": MUTED, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "axes.axisbelow": True, "axes.spines.top": False, "axes.spines.right": False, "lines.linewidth": 2,
    "legend.frameon": False, "figure.facecolor": SURFACE, "axes.facecolor": SURFACE}


def _two_planes(ax, half_h, half_e, gap):
    """Stack the H-plane above the E-plane on one axis, so that both always have the same scale.
    Returns the height of the two centre lines and labels the ticks from each centre line."""
    centre_h, centre_e = half_e + gap + half_h, 0.0
    big = max(half_h, half_e)
    ticks = MaxNLocator(4, steps=[1, 2, 2.5, 5, 10]).tick_values(-big, big)
    pairs = [(c + v, f"{v:g}".replace("-", "\u2212")) for c, h in ((centre_h, half_h), (centre_e, half_e)) for v in ticks if abs(v) <= h * 1.001]
    ax.set_yticks([q[0] for q in pairs], [q[1] for q in pairs])
    ax.set_aspect("equal")
    ax.grid(False)
    ax.set_xlabel("z (mm)")
    return centre_h, centre_e


def flange_mesh(fl, p):
    """Flange faces with their holes, hole walls and outer edge as small polygons for the 3D view."""
    step = min(fl.w, fl.h) / 36

    def rectangle(hx, hy):
        nx, ny = max(4, round(2 * hx / step)), max(4, round(2 * hy / step))
        u, v = np.linspace(-hx, hx, nx + 1)[:-1], np.linspace(-hy, hy, ny + 1)[:-1]
        return np.concatenate([np.column_stack([u, 0 * u - hy]), np.column_stack([0 * v + hx, v]),
                               np.column_stack([-u, 0 * u + hy]), np.column_stack([0 * v - hx, -v])])

    def ring(cx, cy, rad, n):
        t = np.linspace(0, 2 * np.pi, n + 1)[:-1]
        return np.column_stack([cx + rad * np.cos(t), cy + rad * np.sin(t)])

    edge = ring(0, 0, fl.w / 2, 96) if fl.round else rectangle(fl.w / 2, fl.h / 2)
    holes = [ring(x, y, d / 2, 20) for x, y, d, _ in fl.holes]
    out = []
    for z, hx, hy in ((0.0, p.a / 2, p.b / 2), (fl.t, p.a / 2 + p.wall, p.b / 2 + p.wall)):
        pts = np.concatenate([edge, rectangle(hx, hy)] + holes)
        tri = Triangulation(pts[:, 0], pts[:, 1]).triangles
        mid = pts[tri].mean(axis=1)
        keep = ~((abs(mid[:, 0]) < hx) & (abs(mid[:, 1]) < hy))
        for x, y, d, _ in fl.holes:
            keep &= np.hypot(mid[:, 0] - x, mid[:, 1] - y) > d / 2 * 0.98
        out += [[(z, *pts[k]) for k in t] for t in tri[keep]]
    for loop in holes + [edge]:
        nxt = np.roll(loop, -1, axis=0)
        out += [[(0.0, *u), (0.0, *v), (fl.t, *v), (fl.t, *u)] for u, v in zip(loop, nxt)]
    return out


def shape_of(p):
    """(rings, True, flange) of the metal horn, or of the inner volume when the metal cannot be built."""
    return (metal_rings(p), True, p.port_flange()) if not p.step_problem() else (air_rings(p), False, None)


def plot_horn(ax, p, rasterized=False):
    rings, tube, fl = shape_of(p)
    corner = lambda r: [(r[0], sx * r[1], sy * r[2]) for sx, sy in ((1, 1), (-1, 1), (-1, -1), (1, -1))]
    quads, light = [], np.array([-0.45, 0.35, 0.82])
    for i in range(len(rings) if tube else len(rings) - 1):
        if fl and i in (0, 1, len(rings) - 1):
            continue                                                 # drawn by flange_mesh
        if tube and rings[i][1:] == rings[(i + 1) % len(rings)][1:] == (p.a / 2, p.b / 2):
            continue                                                 # inside of the feed, hidden by its outside
        A, B = corner(rings[i]), corner(rings[(i + 1) % len(rings)])
        quads += [[A[j], A[(j + 1) % 4], B[(j + 1) % 4], B[j]] for j in range(4)]
    plain = len(quads)
    quads += flange_mesh(fl, p) if fl else []
    shade, lines = [], []
    for i, q in enumerate(quads):
        n = np.cross(np.subtract(q[1], q[0]), np.subtract(q[-1], q[0]))
        n = n / (np.linalg.norm(n) or 1)
        s = 0.62 + 0.36 * abs(n @ light)
        shade.append((0.80 * s, 0.86 * s, 0.93 * s))
        lines.append(EDGE if i < plain else shade[-1])
    zmax = p.feed + p.length
    hx, hy = max(r[1] for r in rings), max(r[2] for r in rings)
    ax.set(xlim=(0, zmax), ylim=(-hx, hx), zlim=(-hy, hy))
    ax.set_title("" if tube else "Inner volume only", y=0.95)
    ax.set_box_aspect((zmax, 2 * hx, 2 * hy), zoom=1.05)
    ax.add_collection3d(Poly3DCollection(quads, facecolors=shade, edgecolors=lines, linewidths=0.7, rasterized=rasterized))
    ax.set_xlabel("z (mm)")
    ax.set_ylabel("x (mm)")
    ax.set_zlabel("y (mm)")
    ax.view_init(24, 38)
    ax.locator_params(nbins=4)
    for pane in (ax.xaxis, ax.yaxis, ax.zaxis):
        pane.set_pane_color((1, 1, 1, 0))


def plot_sections(ax, p):
    """Both centre-plane sections at one scale, with the main dimensions."""
    rings, tube, fl = shape_of(p)
    zmax = p.feed + p.length
    at = (p.feed + (fl.t if fl else 0.2 * p.feed)) / 2               # where the waveguide size is marked
    halo = dict(fc=SURFACE, ec="none", pad=0.8, alpha=0.85)
    half_h, half_e = max(r[1] for r in rings), max(r[2] for r in rings)
    unit = (half_h + half_e) / 100
    centres = _two_planes(ax, half_h, half_e, 26 * unit)
    arrow = dict(arrowstyle="<->", color=BLUE, lw=1, shrinkA=0, shrinkB=0)
    for c, k, half, name, big, small in ((centres[0], 1, half_h, "H-plane section, x (mm)", ("A", p.A), ("a", p.a)),
                                         (centres[1], 2, half_e, "E-plane section, y (mm)", ("B", p.B), ("b", p.b))):
        for sgn in (1, -1):
            outline = [(r[0], c + sgn * r[k]) for r in rings]
            if tube:
                ax.add_patch(Polygon(outline, closed=True, fc=METAL, ec=EDGE, lw=0.8))
            else:
                ax.plot(*zip(*outline), color=EDGE, lw=1.5)
        ax.text(0, c + half + 5 * unit, name, fontweight="bold", va="bottom")
        ax.annotate("", (zmax * 1.05, c + big[1] / 2), (zmax * 1.05, c - big[1] / 2), arrowprops=arrow)
        ax.text(zmax * 1.08, c, f"{big[0]} = {big[1]:g}", va="center", fontsize=8.5)
        ax.text(at + zmax * 0.025, c, f"{small[0]} = {small[1]:g}", va="center", fontsize=8.5, bbox=halo)
        ax.annotate("", (at, c + small[1] / 2), (at, c - small[1] / 2), arrowprops=arrow)
    low = -half_e - 9 * unit
    ax.annotate("", (p.feed, low), (zmax, low), arrowprops=arrow)
    ax.text(p.feed + p.length / 2, low - 3 * unit, f"L = {p.length:g}", ha="center", va="top", fontsize=8.5)
    ax.set(xlim=(-0.03 * zmax, 1.42 * zmax), ylim=(low - 17 * unit, centres[0] + half_h + 17 * unit))
    ax.tick_params(length=0)
    count = int(np.clip(round(3.5 * zmax / (half_h + half_e)), 2, 5))  # few ticks on a drawing that is tall and narrow
    ticks = [t for t in MaxNLocator(count, steps=[1, 2, 5, 10]).tick_values(0, zmax) if 0 <= t <= zmax]
    ax.set_xticks(ticks, [f"{t:g}" for t in ticks])


def flange_lines(fl):
    """Size, holes and pattern of a flange in words."""
    kinds = {}
    for *_, d, use in fl.holes:
        kinds[(d, use)] = kinds.get((d, use), 0) + 1
    size = f"\u00d8{fl.w:g}" if fl.round else f"{fl.w:g} \u00d7 {fl.h:g}"
    text = [f"{size} \u00d7 {fl.t:g} mm"]
    text += [f"{n} \u00d7 \u00d8{d:g}" + ("" if use == "bolt" else f" {use}") for (d, use), n in kinds.items()]
    return text + (fl.pattern.split("\n") if fl.pattern else [])


def plot_flange(ax, fl, p, words=True):
    """The mating face as you see it when you look into the port, so x runs to the left."""
    style = dict(fc=METAL, ec=EDGE, lw=0.8)
    hole = dict(fc=SURFACE, ec=EDGE, lw=0.8)
    ax.add_patch(Circle((0, 0), fl.w / 2, **style) if fl.round else Rectangle((-fl.w / 2, -fl.h / 2), fl.w, fl.h, **style))
    ax.add_patch(Rectangle((-p.a / 2, -p.b / 2), p.a, p.b, **hole))
    for x, y, d, use in fl.holes:
        ax.add_patch(Circle((-x, y), d / 2, **{**hole, "fc": EDGE if use == "dowel pin" else SURFACE}))
    if words:
        ax.text(fl.w * 0.58, 0, "\n".join(flange_lines(fl)), va="center", fontsize=8.5, linespacing=1.5)
    ax.set(xlim=(-fl.w * 0.53, fl.w * 0.53 + (1.6 * fl.h if words else 0)), ylim=(-fl.h * 0.53, fl.h * 0.53),
           title=f"Port flange, mating face: {fl.label.split(',')[0]}" if words else "Port flange, mating face")
    ax.set_aspect("equal", anchor="W")
    ax.axis("off")


def s11_db(s11):
    return 20 * np.log10(np.maximum(abs(s11), 1e-6))


def vswr(s11):
    m = np.minimum(abs(s11), 1 - 1e-9)
    return (1 + m) / (1 - m)


def plot_s11(ax, d):
    f, y = d["f"] / 1e9, s11_db(d["s11"])
    ax.plot(f, y, color=BLUE)
    ax.set(title="S11 (dB)", ylim=(min(-30, 5 * math.floor(y.min() / 5)), 0), xlim=(f[0], f[-1]))


def plot_vswr(ax, d):
    f, y = d["f"] / 1e9, vswr(d["s11"])
    ax.plot(f, y, color=BLUE)
    ax.set(title="VSWR", xlabel="Frequency (GHz)", ylim=(1, max(1.5, 1.1 * y.max())), xlim=(f[0], f[-1]))


def plot_smith(ax, d):
    t = np.linspace(0, 2 * np.pi, 361)
    ax.set_aspect("equal")
    ax.axis("off")
    seg = [np.column_stack([r / (1 + r) + np.cos(t) / (1 + r), np.sin(t) / (1 + r)]) for r in (0.2, 0.5, 1, 2, 5)]
    z = np.append(0, np.geomspace(1e-3, 1e3, 200))
    for x in (0.2, 0.5, 1, 2, 5):
        g = (z + 1j * x - 1) / (z + 1j * x + 1)
        seg += [np.column_stack([g.real, g.imag]), np.column_stack([g.real, -g.imag])]
    ax.add_collection(LineCollection(seg, colors=GRID, linewidths=0.8))
    ax.plot([-1, 1], [0, 0], color=GRID, lw=0.8)
    ax.plot(np.cos(t), np.sin(t), color="#9a9a9a", lw=1)
    for r in (0.2, 0.5, 1, 2, 5):
        ax.text((r - 1) / (r + 1) + 0.012, 0.012, f"{r:g}", fontsize=7.5, color=MUTED)
    s, f = d["s11"], d["f"] / 1e9
    ax.plot(s.real, s.imag, color=BLUE)
    for i in (0, -1):
        ax.plot(s.real[i], s.imag[i], "o", ms=8, mfc=BLUE if i else "white", mec=BLUE, mew=2, label=f"{f[i]:g} GHz")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.01), ncols=2)
    ax.set(xlim=(-1.06, 1.06), ylim=(-1.06, 1.06), title="Smith chart, port reference")


def plot_gain(ax, d):
    f, gain, real = d["f"] / 1e9, d["gain"], d["gain"] + db(1 - abs(d["s11"])**2)
    ax.plot(f, gain, color=BLUE, label="Gain")
    ax.plot(f, real, color=ORANGE, ls="--", label="Realized gain (includes mismatch)")
    ax.set(title="Boresight gain (dBi)", xlim=(f[0], f[-1]),
           ylim=(math.floor(real.min() - 0.3), math.ceil(gain.max() + 0.3)))
    ax.legend(loc="lower right")


def plot_beamwidth(ax, d):
    f = d["f"] / 1e9
    ax.plot(f, d["hpbw_e"], color=BLUE, label="E-plane")
    ax.plot(f, d["hpbw_h"], color=ORANGE, ls="--", label="H-plane")
    ax.set(title="Half-power beamwidth (degrees)", xlabel="Frequency (GHz)", xlim=(f[0], f[-1]))
    ax.legend(loc="upper right")


def plot_cuts(ax, p, r, name="Gain"):
    """Pattern cuts on a polar or a plain axis. Returns the angles and the curves."""
    polar = ax.name == "polar"
    shift = r["mismatch_db"] if name != "Gain" else 0.0
    th, c = r["theta"], r["cuts"]
    keep = th <= 90 if p.model == PLATE else th <= 180
    both = lambda y: np.concatenate([y[keep][:0:-1], y[keep]]) + shift
    ang = np.concatenate([-th[keep][:0:-1], th[keep]])
    series = [("E-plane", both(c["E"]["co"]), BLUE, "-"), ("H-plane", both(c["H"]["co"]), ORANGE, "--"),
              ("45° plane", both(c["D"]["co"]), AQUA, "-."), ("45° cross-pol", both(c["D"]["cx"]), YELLOW, ":")]
    top = 5 * math.ceil((r["peak"] + shift + 0.01) / 5)
    floor = top - 45
    for n, y, col, ls in series:
        ax.plot(np.radians(ang) if polar else ang, np.maximum(y, floor - (0 if polar else 50)), color=col, ls=ls, label=n)
    ax.set_ylim(floor, top)
    ax.set_title(f"{name} (dBi) at {p.ff:g} GHz")
    if polar:
        ax.set_theta_zero_location("N")
        ax.set_theta_direction(-1)
        ax.set_thetagrids(range(0, 360, 30), [f"{a if a <= 180 else a - 360}°" for a in range(0, 360, 30)])
        ax.set_yticks(range(floor + 5, top + 1, 10))
        ax.set_rlabel_position(105)
        ax.spines["polar"].set_color("#bdbdbd")
    else:
        ax.set_xticks(range(-180, 181, 30))
        ax.set_xlim(ang[0], ang[-1])
        ax.set_xlabel("Angle from boresight (degrees)")
    return ang, series


def plot_pattern(ax, r):
    """3D pattern, radius and colour in dB. Returns the colour scale."""
    t, f, g = r["sphere"]
    depth = 30.0
    R = np.clip(g - r["peak"] + depth, 0, None) / depth
    T, F = np.meshgrid(t, f, indexing="ij")
    X, Y, Z = R * np.cos(T), R * np.sin(T) * np.cos(F), R * np.sin(T) * np.sin(F)
    mid = 0.25 * (R[1:, 1:] + R[:-1, 1:] + R[1:, :-1] + R[:-1, :-1])
    ax.plot_surface(X, Y, Z, facecolors=SEQ(0.12 + 0.88 * mid), rstride=1, cstride=1, linewidth=0,
                    antialiased=False, shade=False, rasterized=True)
    m = max(abs(Y).max(), abs(Z).max(), 0.2)
    ax.set(xlim=(min(X.min(), 0), 1), ylim=(-m, m), zlim=(-m, m))
    ax.set_box_aspect((1 - min(X.min(), 0), 2 * m, 2 * m), zoom=1.15)
    ax.set_axis_off()
    ax.view_init(22, 52)
    ax.set_title("3D pattern, top 30 dB")
    return ScalarMappable(Normalize(-depth, 0), LinearSegmentedColormap.from_list("cut", SEQ(np.linspace(0.12, 1, 64))))


def field_maps(sol):
    """Instantaneous Ey on both centre planes as (z, s, value) in mm, with one common normalisation."""
    u, maps = np.linspace(-1, 1, 121), {}
    for plane in "HE":
        rows = []
        for z, m, v in sol.sections:
            s = u * (m.a if plane == "H" else m.b) / 2
            ey = m.fields(s, 0 * s)[1] if plane == "H" else m.fields(0 * s, s)[1]
            # scaled by guide size so that the wave stays visible all the way to the aperture
            rows.append((np.full_like(u, z * 1e3), s * 1e3, (ey @ v).real * math.sqrt(m.a * m.b)))
        maps[plane] = [np.array(q) for q in zip(*rows)]
    lim = max(abs(q[2]).max() for q in maps.values())
    return {k: (z, s, f / lim) for k, (z, s, f) in maps.items()}


def plot_fields(ax, p, sol):
    """Ey on the H-plane and the E-plane with the same scale in mm and the same colour scale."""
    maps = field_maps(sol)
    half_h, half_e = p.A / 2, p.B / 2
    unit = (half_h + half_e) / 100
    centres = _two_planes(ax, half_h, half_e, 26 * unit)
    for c, plane, half, axis in ((centres[0], "H", half_h, "x"), (centres[1], "E", half_e, "y")):
        z, s, f = maps[plane]
        im = ax.pcolormesh(z, c + s, f, cmap=DIV, vmin=-1, vmax=1, shading="gouraud", rasterized=True)
        ax.text(0, c + half + 5 * unit, f"Ey in the {plane}-plane at {p.ff:g} GHz, {axis} (mm)", fontweight="bold", va="bottom")
    zmax = p.feed + p.length
    ax.set(xlim=(0, zmax), ylim=(-half_e - 3 * unit, centres[0] + half_h + 17 * unit))
    return im


def plot_aperture(ax, sol):
    _, m, v = sol.sections[-1]
    x, y = np.linspace(-m.a / 2, m.a / 2, 141), np.linspace(-m.b / 2, m.b / 2, 111)
    ex, ey = m.fields(*np.meshgrid(x, y, indexing="ij"))
    E = np.sqrt(abs(ex @ v)**2 + abs(ey @ v)**2)
    im = ax.pcolormesh(x * 1e3, y * 1e3, (E / np.percentile(E, 99.5)).T, cmap=SEQ, vmin=0, vmax=1, shading="gouraud",
                       rasterized=True)
    ax.set(title="|E| in the aperture", xlabel="x (mm)", ylabel="y (mm)")
    ax.set_aspect("equal")
    ax.grid(False)
    return im


def plot_phase(ax, sol):
    _, m, v = sol.sections[-1]
    x, y = np.linspace(-m.a / 2, m.a / 2, 141), np.linspace(-m.b / 2, m.b / 2, 111)
    for n, s, pts, col, ls in (("E-plane", y * 1e3, (0 * y, y), BLUE, "-"), ("H-plane", x * 1e3, (x, 0 * x), ORANGE, "--")):
        e = m.fields(*pts)[1] @ v
        edge = 3 if n == "H-plane" else 0                            # Ey vanishes at the side walls
        q = np.degrees(np.unwrap(np.angle(e[edge:len(e) - edge])))
        ax.plot(s[edge:len(s) - edge], q - q[len(q) // 2], color=col, ls=ls, label=n)
    ax.set(title="Aperture phase error (degrees)", xlabel="Distance from centre (mm)")
    ax.legend(loc="lower center", ncols=2)


# ----------------------------------------------------------------------------------------
#  PDF report
# ----------------------------------------------------------------------------------------
def _show(v, spec, unit=""):
    return "none" if not np.isfinite(v) else format(v, spec) + unit


def dimension_rows(p):
    """(name, value) pairs. All lengths in mm."""
    lam = C0 / (p.ff * 1e9) * 1e3
    deg = lambda big, small: math.degrees(math.atan((big - small) / 2 / p.length))
    rows = [("Waveguide", p.waveguide), ("Waveguide width a", f"{p.a:g} mm"), ("Waveguide height b", f"{p.b:g} mm"),
            ("Feed length", f"{p.feed:g} mm"), ("Aperture width A", f"{p.A:g} mm  ({p.A / lam:.2f} \u03bb)"),
            ("Aperture height B", f"{p.B:g} mm  ({p.B / lam:.2f} \u03bb)"), ("Flare length L", f"{p.length:g} mm"),
            ("Total length", f"{p.feed + p.length:g} mm"),
            ("Flare half angle, H-plane", f"{deg(p.A, p.a):.2f}°"), ("Flare half angle, E-plane", f"{deg(p.B, p.b):.2f}°"),
            ("Wall thickness", f"{p.wall:g} mm")]
    fl = p.port_flange()
    if not p.step_problem():
        ox, oy, _ = p.outer_offsets()
        rows.append(("Aperture outside, W \u00d7 H", f"{p.A + 2 * ox:.2f} \u00d7 {p.B + 2 * oy:.2f} mm"))
    rows.append(("Port flange", fl.label.split(",")[0] if fl else "none"))
    if fl:
        names = ["Flange size"] + ["Flange holes"] + [""] * 8
        rows += list(zip(names, flange_lines(fl)))
    return rows


def result_rows(p, r):
    """RF results at the far-field frequency: (name, E-plane or single value, H-plane value or None)."""
    lam, c = C0 / r["f"], r["cuts"]
    eff = 10 ** (r["boresight"] / 10) * lam**2 / (4 * np.pi * p.A * p.B * 1e-6)
    mm = lambda v: _show(-1e3 * v, ".3g", " mm")
    return [("Half-power beamwidth", _show(c["E"]["hpbw"], ".1f", "°"), _show(c["H"]["hpbw"], ".1f", "°")),
            ("Highest side lobe, front half", _show(c["E"]["sll"], ".1f", " dB"), _show(c["H"]["sll"], ".1f", " dB")),
            ("Phase centre behind aperture", mm(c["E"]["pc"]), mm(c["H"]["pc"])),
            ("Peak gain", f"{r['peak']:.2f} dBi", None),
            ("Realized gain, with mismatch", f"{r['peak'] + r['mismatch_db']:.2f} dBi", None),
            ("Aperture efficiency", f"{100 * eff:.0f} %", None),
            ("Highest cross-pol, 45° plane", f"{r['xpol']:.1f} dB", None),
            ("S11 at the port", f"{s11_db(r['s11']):.1f} dB, {np.degrees(np.angle(r['s11'])):.0f}°", None),
            ("VSWR", f"{vswr(r['s11']):.2f}", None)]


NOTES = [
    "S11 comes from full-wave mode matching through the flare, with the aperture in a large metal plane. On a bare "
    "thin-walled horn S11 can differ by up to about 0.04 (linear), so a -20 dB peak can move by 1 to 2 dB.",
    "The metal is a perfect conductor. Gain includes no ohmic loss.",
    "In the free-standing pattern model gain and main beam are accurate and side lobes are good to 1 or 2 dB. Levels "
    "behind the horn are rough and usually too low.",
    "Flange sizes are nominal values from published tables. Check the flange standard before you manufacture.",
    "x is the broad wall (H-plane), y the narrow wall (E-plane), z the boresight direction with z = 0 at the port. "
    "The phase centre is measured from the aperture plane towards the port."]


def write_report(path, far, sweep):
    """A4 report with dimensions, drawings and RF results. far = (params, solver, solution, result)."""
    p, solver, sol, r = far
    d, W, H, M = sweep, 8.27, 11.69, 0.75
    pages = 5
    today = datetime.date.today().isoformat()
    name = f"{p.waveguide} horn" if p.waveguide != "Custom" else "Horn"
    buf = io.BytesIO()

    def page(number, heading):
        fig = Figure(figsize=(W, H))
        put = lambda x, y, text, **kw: fig.text(x / W, 1 - y / H, text, **{"va": "baseline", **kw})
        put(M, 0.62, f"{name}, aperture {p.A:g} \u00d7 {p.B:g} mm", fontsize=8.5, color=MUTED)
        put(W - M, 0.62, today, fontsize=8.5, color=MUTED, ha="right")
        put(M, H - 0.45, APP, fontsize=8.5, color=MUTED)
        put(W - M, H - 0.45, f"Page {number} of {pages}", fontsize=8.5, color=MUTED, ha="right")
        put(M, 1.12, heading, fontsize=17, fontweight="bold")
        # axes placed in inches from the top left corner of the sheet
        box = lambda x, y, w, h, **kw: fig.add_axes((x / W, 1 - (y + h) / H, w / W, h / H), **kw)
        return fig, put, box

    def table(fig, put, x, y, widths, rows, head=None, step=0.215, size=9, left=1):
        """Text table. The first `left` columns are left aligned, the others right aligned."""
        edges = [x + sum(widths[:i]) for i in range(len(widths) + 1)]
        rule = lambda yy, col: fig.add_artist(Line2D([x / W, edges[-1] / W], [1 - yy / H] * 2, color=col, lw=0.7))
        cells = lambda yy, row, **kw: [
            put(edges[i] if i < left else edges[i + 1], yy, str(t), fontsize=size, ha="left" if i < left else "right", **kw)
            for i, t in enumerate(row) if t is not None]
        if head:
            cells(y, head, color=MUTED)
            rule(y + 0.07, "#9a9a9a")
            y += step
        for row in rows:
            cells(y, row)
            rule(y + 0.07, GRID)
            y += step
        return y

    with matplotlib.rc_context({**STYLE, "pdf.fonttype": 42}), \
            PdfPages(buf, metadata={"Title": f"{name} {p.A:g} x {p.B:g} x {p.length:g} mm", "Creator": APP}) as pdf:
        save = lambda fig: pdf.savefig(fig, dpi=220)

        # 1: dimensions
        fig, put, box = page(1, "Horn antenna report")
        about = f"At {p.ff:g} GHz unless stated otherwise. Sweep {p.f1:g} to {p.f2:g} GHz. Pattern model: {p.model.lower()}."
        for i, line in enumerate(textwrap.wrap(about, 100)):
            put(M, 1.38 + 0.17 * i, line, fontsize=9)
        c = r["cuts"]
        worst = int(np.argmax(abs(d["s11"])))
        keys = [("Gain", f"{r['peak']:.2f} dBi"),
                ("Beamwidth E / H", f"{_show(c['E']['hpbw'], '.1f')}° / {_show(c['H']['hpbw'], '.1f')}°"),
                ("Worst S11 in sweep", f"{s11_db(d['s11'])[worst]:.1f} dB"), ("Worst VSWR", f"{vswr(d['s11'])[worst]:.2f}")]
        for i, (k, v) in enumerate(keys):
            put(M + 1.72 * i, 1.80, k, fontsize=8.5, color=MUTED)
            put(M + 1.72 * i, 2.07, v, fontsize=13.5, fontweight="bold")
        put(M, 2.60, "Dimensions", fontsize=12, fontweight="bold")
        rows = dimension_rows(p)
        end = table(fig, put, M, 2.88, (1.95, 1.75), rows, left=1)
        ax = box(4.65, 2.55, 2.95, 3.3, projection="3d")
        plot_horn(ax, p, rasterized=True)
        ax.set_title("")
        ax.set_axis_off()
        problem = p.step_problem()
        if problem:
            for line in textwrap.wrap(f"Drawings show the inner volume only. {problem}", 105):
                put(M, end + 0.08, line, fontsize=8.5, color=RED)
                end += 0.18
        fl, y = shape_of(p)[2], max(end + 0.05, 6.55)
        plot_sections(box(M + 0.25, y, 4.2 if fl else W - 2 * M - 0.25, 10.50 - y), p)
        if fl:
            plot_flange(box(5.45, y + 0.35, 1.9, 1.9 * min(1.5, fl.h / fl.w)), fl, p, words=False)
        save(fig)

        # 2: S-parameters
        fig, put, box = page(2, "S-parameters")
        ax = box(M + 0.35, 1.65, 3.55, 2.1)
        plot_s11(ax, d)
        ax.tick_params(labelbottom=False)
        plot_vswr(box(M + 0.35, 4.10, 3.55, 1.25), d)
        plot_smith(box(5.0, 2.05, 2.6, 2.6), d)
        n = len(d["f"])
        pick = np.unique(np.round(np.linspace(0, n - 1, min(n, 22))).astype(int))
        put(M, 6.20, "Results over frequency", fontsize=12, fontweight="bold")
        s, real = d["s11"], d["gain"] + db(1 - abs(d["s11"])**2)
        rows = [(f"{d['f'][i] / 1e9:.5g}", f"{s11_db(s)[i]:.2f}", f"{np.degrees(np.angle(s[i])):.1f}", f"{vswr(s)[i]:.3f}",
                 f"{d['gain'][i]:.2f}", f"{real[i]:.2f}", _show(d["hpbw_e"][i], ".1f"), _show(d["hpbw_h"][i], ".1f"))
                for i in pick]
        table(fig, put, M, 6.48, (0.62, 0.78, 0.92, 0.72, 0.85, 1.0, 0.94, 0.94), rows,
              ("GHz", "S11 dB", "Phase °", "VSWR", "Gain dBi", "Realized dBi", "HPBW E °", "HPBW H °"), step=0.192, size=8.5, left=0)
        save(fig)

        # 3: far field
        fig, put, box = page(3, f"Far field at {p.ff:g} GHz")
        ax = box(M + 0.35, 1.65, W - 2 * M - 0.35, 2.6)
        plot_cuts(ax, p, r)
        ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.17), ncols=4)
        ax = box(M + 0.35, 5.95, 2.6, 2.6, projection="polar")
        plot_cuts(ax, p, r)
        ax.set_title("Polar view", pad=14)
        ax = box(4.25, 5.65, 3.2, 2.75, projection="3d")
        bar = fig.colorbar(plot_pattern(ax, r), cax=box(4.95, 8.45, 1.9, 0.09), orientation="horizontal")
        bar.set_label("dB from peak", fontsize=8.5)
        bar.outline.set_visible(False)
        results = result_rows(p, r)
        table(fig, put, M, 9.35, (1.95, 0.62, 0.68), results[:3], ("", "E-plane", "H-plane"), size=8.5)
        table(fig, put, 4.25, 9.35, (2.05, 1.22), [q[:2] for q in results[3:]], size=8.5)
        save(fig)

        # 4: gain and beamwidth
        fig, put, box = page(4, "Gain and beamwidth over frequency")
        plot_gain(box(M + 0.35, 1.65, W - 2 * M - 0.35, 3.6), d)
        plot_beamwidth(box(M + 0.35, 5.85, W - 2 * M - 0.35, 3.6), d)
        save(fig)

        # 5: fields and notes
        fig, put, box = page(5, "Fields in the horn")
        im = plot_fields(box(M + 0.35, 1.45, 3.35, 4.75), p, sol)
        bar = fig.colorbar(im, cax=box(M + 0.95, 6.72, 2.1, 0.09), orientation="horizontal")
        bar.set_label("Ey at one instant, scaled to guide size", fontsize=8.5)
        bar.outline.set_visible(False)
        im = plot_aperture(box(5.35, 1.75, 1.75, 1.75), sol)
        bar = fig.colorbar(im, cax=box(7.25, 1.95, 0.08, 1.35))
        bar.outline.set_visible(False)
        ax = box(5.35, 4.35, 2.15, 1.85)
        plot_phase(ax, sol)
        ax.set_title("Aperture phase error (°)")
        ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.24), ncols=2, columnspacing=1, handlelength=1.8)
        put(M, 7.62, "Method and limits", fontsize=12, fontweight="bold")
        y = 7.90
        for note in NOTES + [f"Solved with {solver.modes[-1].size} aperture modes and {solver.steps} flare steps "
                             f"({p.accuracy.lower()} accuracy)."]:
            for i, line in enumerate(textwrap.wrap(note, 99)):
                if i == 0:
                    put(M, y, "\u2022", fontsize=9)
                put(M + 0.15, y, line, fontsize=9)
                y += 0.18
            y += 0.07
        save(fig)
    with open(path, "wb") as fh:
        fh.write(buf.getvalue())


# ----------------------------------------------------------------------------------------
#  GUI
# ----------------------------------------------------------------------------------------
def run_gui(argv):
    import os
    os.environ["QT_API"] = "pyside6"
    try:
        from PySide6 import QtCore, QtGui, QtWidgets
        matplotlib.use("QtAgg")
    except ImportError as e:
        sys.exit(f"Missing package: {e.name}\nInstall with:  pip install numpy matplotlib PySide6-Essentials")
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT

    Qt = QtCore.Qt
    matplotlib.rcParams.update(STYLE)

    class Num(QtWidgets.QDoubleSpinBox):
        """Number box that takes both 12.5 and 12,5 and ignores accidental wheel turns."""

        def __init__(self, value, lo, hi, decimals=3, suffix=""):
            super().__init__()
            loc = QtCore.QLocale.c()
            loc.setNumberOptions(QtCore.QLocale.NumberOption.OmitGroupSeparator)
            self.setLocale(loc)
            self.setDecimals(decimals)
            self.setRange(lo, hi)
            self.setSuffix(suffix)
            self.setStepType(QtWidgets.QAbstractSpinBox.StepType.AdaptiveDecimalStepType)
            self.setKeyboardTracking(False)
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.setValue(value)

        def validate(self, text, pos):
            return super().validate(text.replace(",", "."), pos)

        def valueFromText(self, text):
            return super().valueFromText(text.replace(",", "."))

        def textFromValue(self, v):
            s = f"{v:.{self.decimals()}f}"
            return s.rstrip("0").rstrip(".") if "." in s else s

        def wheelEvent(self, e):
            super().wheelEvent(e) if self.hasFocus() else e.ignore()

    class Combo(QtWidgets.QComboBox):
        def __init__(self, items=()):
            super().__init__()
            self.addItems(list(items))
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            self.setMinimumContentsLength(10)

        def wheelEvent(self, e):
            super().wheelEvent(e) if self.hasFocus() else e.ignore()

    class Worker(QtCore.QThread):
        """Solves the far-field frequency first, then the sweep. Newer jobs cancel older ones."""
        far = QtCore.Signal(int, object)
        sweep = QtCore.Signal(int, object)
        progress = QtCore.Signal(int, int)
        failed = QtCore.Signal(int, str)

        def __init__(self, job, params, solver, do_sweep):
            super().__init__()
            self.job, self.p, self.solver, self.do_sweep, self.cancelled = job, params, solver, do_sweep, False

        def run(self):
            try:
                p = self.p
                solver = self.solver or HornSolver.from_params(p)
                sol = solver.solve(p.ff * 1e9)
                res = analyse(solver, sol, p.model)
                th, ph = np.radians(np.linspace(0, 180, 91)), np.radians(np.linspace(0, 360, 73))
                Et, Ep = solver.far_field(sol, th[:, None], ph[None], p.model)
                res["sphere"] = (th, ph, db((abs(Et)**2 + abs(Ep)**2) * 4 * np.pi / (2 * ETA0) / sol.power))
                if self.cancelled:
                    return
                self.far.emit(self.job, (p, solver, sol, res))
                if not self.do_sweep:
                    return
                freqs = np.linspace(p.f1, p.f2, p.points) * 1e9
                rows = []
                for i, f in enumerate(freqs):
                    s = solver.solve(f)
                    rows.append((s.s11, analyse(solver, s, p.model, 361, False)))
                    if self.cancelled:
                        return
                    self.progress.emit(self.job, int(100 * (i + 1) / len(freqs)))
                self.sweep.emit(self.job, {
                    "p": p, "f": freqs, "s11": np.array([r[0] for r in rows]),
                    "gain": np.array([r[1]["boresight"] for r in rows]),
                    "hpbw_e": np.array([r[1]["cuts"]["E"]["hpbw"] for r in rows]),
                    "hpbw_h": np.array([r[1]["cuts"]["H"]["hpbw"] for r in rows])})
            except Exception as e:                                   # shown in the status bar
                self.failed.emit(self.job, f"{type(e).__name__}: {e}")

    class Plot(QtWidgets.QWidget):
        """Matplotlib canvas with toolbar and a readout that follows the mouse."""

        def __init__(self):
            super().__init__()
            self.fig = Figure()
            self.fig.set_layout_engine("constrained", h_pad=0.09, w_pad=0.07)
            self.canvas = FigureCanvasQTAgg(self.fig)
            bar = NavigationToolbar2QT(self.canvas, self, coordinates=False)
            bar.setIconSize(QtCore.QSize(16, 16))
            lay = QtWidgets.QVBoxLayout(self)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(0)
            lay.addWidget(self.canvas, 1)
            lay.addWidget(bar)
            self.tips = {}
            self.canvas.mpl_connect("motion_notify_event", self._move)

        def track(self, ax, xlabel, series):
            """series: list of (name, x, y, format)."""
            line = ax.axvline(series[0][1][0], color="#9a9a9a", lw=1, visible=False)
            text = ax.annotate("", (0, 1), xycoords=("data", "axes fraction"), xytext=(8, -6), va="top",
                               textcoords="offset points", fontsize=8.5, visible=False, zorder=20,
                               bbox=dict(boxstyle="round,pad=0.45", fc="#ffffff", ec="#c8c8c8"))
            text.set_in_layout(False)
            self.tips[ax] = (line, text, xlabel, series)

        def _move(self, e):
            changed = False
            for ax, (line, text, xlabel, series) in self.tips.items():
                on = e.inaxes is ax and e.xdata is not None
                if on:
                    x = series[0][1]
                    i = int(np.argmin(abs(x - e.xdata)))
                    line.set_xdata([x[i], x[i]])
                    text.set_text("\n".join([xlabel.format(x[i])] + [f"{n}  {f.format(y[i])}" for n, _, y, f in series]))
                    right = ax.transData.transform((x[i], 0))[0] > ax.bbox.x0 + 0.62 * ax.bbox.width
                    text.xy = (x[i], 1)
                    text.set_position((-8 if right else 8, -6))
                    text.set_ha("right" if right else "left")
                if on or line.get_visible():
                    line.set_visible(on)
                    text.set_visible(on)
                    changed = True
            if changed:
                self.canvas.draw_idle()

        def reset(self):
            self.tips.clear()
            self.fig.clear()

    class Tile(QtWidgets.QFrame):
        def __init__(self, title):
            super().__init__()
            self.setObjectName("tile")
            lay = QtWidgets.QVBoxLayout(self)
            lay.setContentsMargins(12, 8, 12, 8)
            lay.setSpacing(1)
            self.head, self.value, self.note = (QtWidgets.QLabel(t) for t in (title, "–", ""))
            for w, n in ((self.head, "tileHead"), (self.value, "tileValue"), (self.note, "tileNote")):
                w.setObjectName(n)
                lay.addWidget(w)

        def show_value(self, value, note):
            self.value.setText(value)
            self.note.setText(note)

    class Main(QtWidgets.QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle(APP)
            self.resize(1380, 880)
            self.job, self.worker, self.old = 0, None, []
            self.far, self.swp, self.loading = None, None, False
            self.solver_key = None
            self.style = None                                        # flange family to keep between waveguides
            self.timer = QtCore.QTimer(self, singleShot=True, interval=500)
            self.timer.timeout.connect(self.simulate)
            self._build()
            self.put(Params())
            self.changed()

        # ---- layout ----
        def _build(self):
            form_host = QtWidgets.QWidget()
            col = QtWidgets.QVBoxLayout(form_host)
            col.setContentsMargins(14, 12, 14, 12)
            col.setSpacing(8)

            def group(title, rows):
                head = QtWidgets.QLabel(title)
                head.setObjectName("group")
                col.addWidget(head)
                form = QtWidgets.QFormLayout()
                form.setVerticalSpacing(5)
                form.setFieldGrowthPolicy(QtWidgets.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
                for label, w in rows:
                    form.addRow(label, w) if label else form.addRow(w)
                col.addLayout(form)
                col.addSpacing(6)

            d = Params()
            self.wg = Combo()
            for n, iec, a, b, f1, f2 in WAVEGUIDES:
                self.wg.addItem(f"{n}{'  (' + iec + ')' if iec else ''}   {f1:g}–{f2:g} GHz", n)
            self.wg.addItem("Custom size", "Custom")
            mm = lambda v, lo=0.01, hi=20000: Num(v, lo, hi, 3, " mm")
            self.w = {"a": mm(d.a), "b": mm(d.b), "feed": mm(d.feed, 0.0), "A": mm(d.A), "B": mm(d.B),
                      "length": mm(d.length), "wall": mm(d.wall), "flange_w": mm(d.flange_w),
                      "flange_h": mm(d.flange_h), "flange_t": mm(d.flange_t), "f1": Num(d.f1, 0.01, 2000, 4, " GHz"),
                      "f2": Num(d.f2, 0.01, 2000, 4, " GHz"), "ff": Num(d.ff, 0.01, 2000, 4, " GHz")}
            self.points = QtWidgets.QSpinBox(minimum=2, maximum=1001, value=d.points, keyboardTracking=False)
            self.accuracy = Combo(ACCURACY)
            self.flange = Combo()
            self.flange_note = QtWidgets.QLabel(wordWrap=True)
            self.flange_note.setObjectName("hint")
            self.cutoff = QtWidgets.QLabel()
            self.cutoff.setObjectName("hint")
            group("Waveguide input", [("Standard", self.wg), ("Width a", self.w["a"]), ("Height b", self.w["b"]),
                                      ("Feed length", self.w["feed"]), ("", self.cutoff)])
            group("Horn", [("Aperture width A", self.w["A"]), ("Aperture height B", self.w["B"]),
                           ("Flare length L", self.w["length"])])
            self.target = Num(15, 8, 27, 2, " dBi")
            fit = QtWidgets.QPushButton("Size for gain")
            fit.setToolTip("Sets A, B and L to the optimum horn (shortest for its gain) at the far-field frequency")
            fit.clicked.connect(self.fit_gain)
            row = QtWidgets.QHBoxLayout()
            row.addWidget(self.target, 1)
            row.addWidget(fit, 1)
            col.insertLayout(col.count() - 1, row)
            group("Metal and port flange (STEP)", [
                ("Wall thickness", self.w["wall"]), ("Flange", self.flange), ("Flange width", self.w["flange_w"]),
                ("Flange height", self.w["flange_h"]), ("Flange thickness", self.w["flange_t"]), ("", self.flange_note)])
            group("Frequency sweep", [("Start", self.w["f1"]), ("Stop", self.w["f2"]), ("Points", self.points),
                                      ("Accuracy", self.accuracy)])
            self.auto = QtWidgets.QCheckBox("Update results automatically")
            self.auto.setChecked(True)
            self.go = QtWidgets.QPushButton("Simulate")
            self.go.setObjectName("primary")
            self.go.clicked.connect(self.simulate)
            self.error = QtWidgets.QLabel(wordWrap=True)
            self.error.setObjectName("error")
            col.addStretch(1)

            scroll = QtWidgets.QScrollArea(widgetResizable=True, frameShape=QtWidgets.QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setWidget(form_host)
            foot = QtWidgets.QVBoxLayout()
            foot.setContentsMargins(14, 8, 14, 12)
            for w in (self.error, self.auto, self.go):
                foot.addWidget(w)
            left = QtWidgets.QWidget(objectName="left")
            left.setFixedWidth(326)
            ll = QtWidgets.QVBoxLayout(left)
            ll.setContentsMargins(0, 0, 0, 0)
            ll.setSpacing(0)
            ll.addWidget(scroll, 1)
            ll.addLayout(foot)

            self.tiles = {k: Tile(t) for k, t in (("gain", "Gain"), ("bw", "Beamwidth E / H"), ("sll", "Side lobe E / H"),
                                                  ("xpol", "Cross-pol, 45° plane"), ("pc", "Phase centre E / H"),
                                                  ("s11", "Worst S11 in sweep"))}
            tiles = QtWidgets.QHBoxLayout()
            tiles.setSpacing(8)
            for t in self.tiles.values():
                tiles.addWidget(t, 1)

            self.p_geo, self.p_s, self.p_far, self.p_gain, self.p_field = (Plot() for _ in range(5))
            self.view = Combo(["Polar", "Cartesian"])
            self.quantity = Combo(["Gain", "Realized gain"])
            self.model = Combo([FREE, PLATE])
            self.step = Combo(["1", "2", "5"])
            self.step.setCurrentText("2")
            save_ff = QtWidgets.QPushButton("Export far field…")
            save_ff.clicked.connect(self.save_far)
            bar = QtWidgets.QHBoxLayout()
            for label, w in (("Frequency", self.w["ff"]), ("Model", self.model), ("Plot", self.view),
                             ("Value", self.quantity), ("Export step (°)", self.step)):
                l = QtWidgets.QLabel(label)
                l.setObjectName("hint")
                bar.addWidget(l)
                bar.addWidget(w)
                bar.addSpacing(6)
            self.model.setMinimumContentsLength(24)
            self.step.setMinimumContentsLength(2)
            bar.addStretch(1)
            bar.addWidget(save_ff)
            far_tab = QtWidgets.QWidget()
            fl = QtWidgets.QVBoxLayout(far_tab)
            fl.setContentsMargins(8, 8, 8, 0)
            fl.addLayout(bar)
            fl.addWidget(self.p_far, 1)
            self.tabs = QtWidgets.QTabWidget(documentMode=True)
            for w, t in ((self.p_geo, "Geometry"), (self.p_s, "S-parameters"), (far_tab, "Far field"),
                         (self.p_gain, "Gain vs frequency"), (self.p_field, "Fields in horn")):
                self.tabs.addTab(w, t)

            right = QtWidgets.QWidget()
            rl = QtWidgets.QVBoxLayout(right)
            rl.setContentsMargins(12, 12, 12, 4)
            rl.setSpacing(10)
            rl.addLayout(tiles)
            rl.addWidget(self.tabs, 1)
            host = QtWidgets.QWidget()
            hl = QtWidgets.QHBoxLayout(host)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setSpacing(0)
            hl.addWidget(left)
            hl.addWidget(right, 1)
            self.setCentralWidget(host)

            tb = self.addToolBar("Main")
            tb.setMovable(False)
            tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            act = lambda text, fn, key=None: tb.addAction(self._action(text, fn, key))
            act("Open…", self.open_project, "Ctrl+O")
            act("Save…", self.save_project, "Ctrl+S")
            tb.addSeparator()
            act("Export PDF report…", self.save_report, "Ctrl+P")
            act("Export STEP: metal horn…", lambda: self.save_step(True), "Ctrl+E")
            act("Export STEP: air volume…", lambda: self.save_step(False))
            tb.addSeparator()
            act("Export S11 (.s1p)…", self.save_s1p)
            act("Export far field…", self.save_far)
            act("Export cuts…", self.save_cuts)
            self.bar = QtWidgets.QProgressBar(maximumWidth=220, textVisible=False)
            self.bar.hide()
            self.statusBar().addPermanentWidget(self.bar)

            self.wg.currentIndexChanged.connect(self.pick_waveguide)
            for k in ("a", "b"):
                self.w[k].valueChanged.connect(self.custom_waveguide)
            for k, w in self.w.items():
                w.valueChanged.connect(self.far_changed if k == "ff" else self.changed)
            self.points.valueChanged.connect(self.changed)
            self.accuracy.currentIndexChanged.connect(self.changed)
            self.flange.currentIndexChanged.connect(self.pick_flange)
            self.model.currentIndexChanged.connect(self.changed)
            self.view.currentIndexChanged.connect(self.draw_far)
            self.quantity.currentIndexChanged.connect(self.draw_far)
            self.auto.toggled.connect(lambda on: on and self.changed())

        def _action(self, text, fn, key):
            a = QtGui.QAction(text, self)
            a.triggered.connect(lambda *_: fn())
            if key:
                a.setShortcut(key)
            return a

        # ---- parameters ----
        def get(self):
            p = Params(waveguide=self.wg.currentData(), flange=self.flange.currentData(), points=self.points.value(),
                       accuracy=self.accuracy.currentText(), model=self.model.currentText())
            for k, w in self.w.items():
                setattr(p, k, w.value())
            return p

        def put(self, p):
            self.loading = True
            i = self.wg.findData(p.waveguide)
            self.wg.setCurrentIndex(i if i >= 0 else self.wg.count() - 1)
            for k, w in self.w.items():
                w.setValue(getattr(p, k))
            self.list_flanges(p)
            self.points.setValue(p.points)
            self.accuracy.setCurrentText(p.accuracy)
            self.model.setCurrentText(p.model)
            self.loading = False

        def list_flanges(self, p):
            """Fill the flange list for this waveguide and select p.flange."""
            if p.flange in FLANGES and self.style is None:
                self.style = FLANGES[p.flange].family
            keys = list(flange_choices(p.waveguide, p.a))
            if p.flange in FLANGES and p.flange not in keys:
                keys.append(p.flange)
            self.flange.blockSignals(True)
            self.flange.clear()
            for k in keys:
                self.flange.addItem(FLANGES[k].label, k)
            self.flange.addItem("Plain plate, own size", PLAIN)
            self.flange.addItem("No flange", NO_FLANGE)
            i = self.flange.findData(p.flange)
            self.flange.setCurrentIndex(i if i >= 0 else self.flange.findData(PLAIN))
            self.flange.view().setMinimumWidth(self.flange.view().sizeHintForColumn(0) + 28)
            self.flange.blockSignals(False)

        def pick_flange(self):
            """Load the size of the chosen standard flange."""
            if self.loading:
                return
            fl = FLANGES.get(self.flange.currentData())
            self.style = fl.family if fl else None
            if fl:
                self.loading = True
                for k, v in (("flange_w", fl.w), ("flange_h", fl.h), ("flange_t", fl.t)):
                    self.w[k].setValue(v)
                self.loading = False
            self.changed()

        def pick_waveguide(self):
            """Load the standard size and scale the rest of the horn with the waveguide."""
            row = next((r for r in WAVEGUIDES if r[0] == self.wg.currentData()), None)
            if self.loading or row is None:
                return
            p, k = self.get(), row[2] * 25.4 / self.w["a"].value()
            # values that sat at a limit restart from the default proportions, so they do not drift
            if p.feed <= (p.flange_t + 3 * p.wall) * 1.01:
                p.feed = 1.1 * p.a
            if p.wall in (0.5, 5.0):
                p.wall = 0.0875 * p.a
            nice = lambda v: float(f"{v:.3g}")
            p.a, p.b, p.f1, p.f2 = round(row[2] * 25.4, 4), round(row[3] * 25.4, 4), row[4], row[5]
            p.ff = nice((row[4] + row[5]) / 2)
            for n in ("feed", "A", "B", "length", "flange_w", "flange_h"):
                setattr(p, n, nice(getattr(p, n) * k))
            p.wall = nice(min(max(p.wall * k, 0.5), 5.0))
            p.flange_t = nice(min(max(p.flange_t * k, 1.5), 15.0))
            p.B = max(p.B, nice(p.b * 1.5))
            p.flange_w = max(p.flange_w, nice(p.a + 2 * p.wall + 6))
            p.flange_h = max(p.flange_h, nice(p.b + 2 * p.wall + 6))
            p.waveguide = row[0]
            if self.style:                                           # same style in the new size if there is one
                keys = flange_choices(p.waveguide, p.a)
                style = [q for q in keys if FLANGES[q].family == self.style]
                p.flange = (style or keys or [PLAIN])[0]
                if p.flange in FLANGES:
                    fl = FLANGES[p.flange]
                    p.flange_w, p.flange_h, p.flange_t = fl.w, fl.h, fl.t
            p.feed = max(p.feed, nice(p.flange_t + 3 * p.wall))
            self.put(p)
            self.changed()

        def custom_waveguide(self):
            if not self.loading:
                self.loading = True
                self.wg.setCurrentIndex(self.wg.count() - 1)
                self.loading = False

        def fit_gain(self):
            p = self.get()
            if p.f1 < 1.03 * p.fc or p.f2 <= p.f1 or p.ff > p.f2 or p.ff < 1.03 * p.fc:
                return self.say(p.problem() or "Set the far-field frequency inside the sweep first.")
            QtWidgets.QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                r = size_for_gain(p.a, p.b, self.target.value(), p.ff * 1e9, p.f2 * 1e9)
            finally:
                QtWidgets.QApplication.restoreOverrideCursor()
            if r is None:
                return self.say(f"No optimum horn gives {self.target.value():g} dBi from this waveguide. Try a higher gain.")
            p.A, p.B, p.length = (float(f"{v:.4g}") for v in r)
            self.put(p)
            self.changed()

        def say(self, text):
            self.statusBar().showMessage(text, 12000)

        # ---- running ----
        def changed(self, *_):
            if self.loading:
                return
            p = self.get()
            for k in ("flange_w", "flange_h"):
                self.w[k].setEnabled(p.flange == PLAIN)
            self.w["flange_t"].setEnabled(p.flange != NO_FLANGE)
            self.flange_note.setText(self.flange_text(p))
            self.flange_note.setVisible(bool(self.flange_note.text()))
            self.cutoff.setText(f"TE10 cut-off {p.fc:.4g} GHz, TE20 {2 * p.fc:.4g} GHz")
            problem = p.problem()
            self.error.setText(problem or p.step_problem())
            self.error.setVisible(bool(self.error.text()))
            self.go.setEnabled(not problem)
            self.stop()
            if problem:
                return self.timer.stop()
            self.draw_geometry(p)
            if self.far_ok(p) and self.sweep_ok(p):
                return                                               # e.g. only metal dimensions changed
            if self.auto.isChecked():
                self.timer.start()
            else:
                self.say("Inputs changed. Press Simulate to update the results.")

        @staticmethod
        def flange_text(p):
            fl = p.port_flange()
            if fl is None or fl.family == "plain":
                return ""
            if not fl.holes:
                return "Outline only. The source does not give the position of every hole."
            if p.A < p.a or p.B < p.b:
                return ""
            room = p.bolt_room()
            return "The flare does not cover the bolts." if math.isinf(room) else \
                f"{max(room, 0):.3g} mm free behind the bolts before the flare."

        def far_changed(self, *_):
            if self.loading:
                return
            p = self.get()
            if p.problem():
                return
            if not p.f1 <= p.ff <= p.f2:
                return self.say(f"Far-field frequency must be inside the sweep, {p.f1:g} to {p.f2:g} GHz.")
            self.changed()

        @staticmethod
        def rf_key(p, sweep):
            keys = ["a", "b", "feed", "A", "B", "length", "f2", "accuracy", "model"] + (["f1", "points"] if sweep else ["ff"])
            return tuple(getattr(p, k) for k in keys)

        def far_ok(self, p):
            """True when the stored far field belongs to these inputs."""
            return self.far is not None and self.rf_key(self.far[0], False) == self.rf_key(p, False)

        def sweep_ok(self, p):
            """True when the stored sweep belongs to these inputs."""
            return self.swp is not None and self.rf_key(self.swp["p"], True) == self.rf_key(p, True)

        def stop(self):
            self.job += 1
            self.bar.hide()
            if self.worker:
                self.worker.cancelled = True
                self.old.append(self.worker)
                self.worker = None
            self.old = [w for w in self.old if w.isRunning()]

        def simulate(self):
            self.timer.stop()
            p = self.get()
            if p.problem():
                return
            if not p.f1 <= p.ff <= p.f2:
                p.ff = float(f"{min(max(p.ff, p.f1), p.f2):.4g}")
                p.ff = min(max(p.ff, p.f1), p.f2)
                self.put(p)
            self.stop()
            key = tuple(getattr(p, k) for k in ("a", "b", "feed", "A", "B", "length", "f2", "accuracy"))
            solver = self.far[1] if self.far and self.solver_key == key else None
            self.pending_key = key
            w = self.worker = Worker(self.job, p, solver, not self.sweep_ok(p))
            w.far.connect(self.on_far)
            w.sweep.connect(self.on_sweep)
            w.progress.connect(lambda j, v: j == self.job and self.bar.setValue(v))
            w.failed.connect(lambda j, m: j == self.job and (self.bar.hide(), self.say(m)))
            self.bar.setValue(0)
            self.bar.show()
            self.statusBar().showMessage("Solving…")
            w.start()

        def on_far(self, job, data):
            if job != self.job:
                return
            self.far, self.solver_key = data, self.pending_key
            self.draw_far()
            self.draw_fields()
            self.update_tiles()
            if not self.worker.do_sweep:
                self.done()

        def on_sweep(self, job, data):
            if job != self.job:
                return
            self.swp = data
            self.draw_sweep()
            self.update_tiles()
            self.done()

        def done(self):
            self.bar.hide()
            _, solver, _, _ = self.far
            self.say(f"Solved with {solver.modes[-1].size} aperture modes and {solver.steps} flare steps.")

        def closeEvent(self, e):
            self.stop()
            for w in self.old:
                w.wait(5000)
            super().closeEvent(e)

        # ---- drawing ----
        def update_tiles(self):
            if self.far:
                p, _, _, r = self.far
                c, num = r["cuts"], lambda v, s: "none" if not np.isfinite(v) else format(v, s)
                self.tiles["gain"].show_value(f"{r['peak']:.2f} dBi", f"{r['peak'] + r['mismatch_db']:.2f} realized, {p.ff:g} GHz")
                self.tiles["bw"].show_value(f"{num(c['E']['hpbw'], '.1f')}° / {num(c['H']['hpbw'], '.1f')}°", "half power")
                self.tiles["sll"].show_value(f"{num(c['E']['sll'], '.1f')} / {num(c['H']['sll'], '.1f')}", "dB from peak, front half")
                self.tiles["xpol"].show_value(f"{r['xpol']:.1f} dB", "from peak, front half")
                self.tiles["pc"].show_value(f"{num(-1e3 * c['E']['pc'], '.3g')} / {num(-1e3 * c['H']['pc'], '.3g')} mm",
                                            "behind the aperture plane")
            if self.swp:
                i = int(np.argmax(abs(self.swp["s11"])))
                m = abs(self.swp["s11"][i])
                self.tiles["s11"].show_value(f"{20 * math.log10(m):.1f} dB",
                                             f"VSWR {(1 + m) / (1 - m):.2f} at {self.swp['f'][i] / 1e9:.4g} GHz")

        def draw_geometry(self, p):
            self.p_geo.reset()
            fig, fl = self.p_geo.fig, shape_of(p)[2]
            gs = fig.add_gridspec(2, 2, width_ratios=[1.35, 1], height_ratios=[2.4, 1])
            plot_horn(fig.add_subplot(gs[:, 0], projection="3d"), p)
            plot_sections(fig.add_subplot(gs[0, 1] if fl else gs[:, 1]), p)
            if fl:
                plot_flange(fig.add_subplot(gs[1, 1]), fl, p)
            self.p_geo.canvas.draw_idle()

        def draw_sweep(self):
            d = self.swp
            f, s11 = d["f"] / 1e9, d["s11"]
            self.p_s.reset()
            fig = self.p_s.fig
            gs = fig.add_gridspec(2, 2, width_ratios=[1.35, 1], height_ratios=[1.5, 1])
            ax = fig.add_subplot(gs[0, 0])
            av = fig.add_subplot(gs[1, 0], sharex=ax)
            plot_s11(ax, d)
            plot_vswr(av, d)
            plot_smith(fig.add_subplot(gs[:, 1]), d)
            self.p_s.track(ax, "{:.4g} GHz", [("S11", f, s11_db(s11), "{:.2f} dB"), ("Phase", f, np.degrees(np.angle(s11)), "{:.1f}°")])
            self.p_s.track(av, "{:.4g} GHz", [("VSWR", f, vswr(s11), "{:.3f}")])
            self.p_s.canvas.draw_idle()

            self.p_gain.reset()
            a1, a2 = self.p_gain.fig.subplots(2, 1, sharex=True)
            plot_gain(a1, d)
            plot_beamwidth(a2, d)
            self.p_gain.track(a1, "{:.4g} GHz", [("Gain", f, d["gain"], "{:.2f} dBi"),
                                                 ("Realized", f, d["gain"] + db(1 - abs(s11)**2), "{:.2f} dBi")])
            self.p_gain.track(a2, "{:.4g} GHz", [("E-plane", f, d["hpbw_e"], "{:.2f}°"), ("H-plane", f, d["hpbw_h"], "{:.2f}°")])
            self.p_gain.canvas.draw_idle()

        def draw_far(self, *_):
            if not self.far:
                return
            p, _, _, r = self.far
            self.p_far.reset()
            fig = self.p_far.fig
            gs = fig.add_gridspec(1, 2, width_ratios=[1.35, 1])
            polar = self.view.currentIndex() == 0
            ax = fig.add_subplot(gs[0, 0], projection="polar" if polar else None)
            ang, series = plot_cuts(ax, p, r, self.quantity.currentText())
            ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.07 if polar else -0.12), ncols=4)
            if not polar:
                self.p_far.track(ax, "{:.2f}°", [(n, ang, y, "{:.2f} dBi") for n, y, _, _ in series])
            a3 = fig.add_subplot(gs[0, 1], projection="3d")
            bar = fig.colorbar(plot_pattern(a3, r), ax=a3, shrink=0.5, pad=0.0, location="bottom")
            bar.set_label("dB from peak")
            bar.outline.set_visible(False)
            self.p_far.canvas.draw_idle()

        def draw_fields(self):
            p, _, sol, _ = self.far
            self.p_field.reset()
            fig = self.p_field.fig
            gs = fig.add_gridspec(2, 2, width_ratios=[1.35, 1])
            ax = fig.add_subplot(gs[:, 0])
            fig.colorbar(plot_fields(ax, p, sol), ax=ax, shrink=0.6, location="left",
                         label="Ey at one instant, scaled to guide size").outline.set_visible(False)
            ax = fig.add_subplot(gs[0, 1])
            fig.colorbar(plot_aperture(ax, sol), ax=ax, shrink=0.8, label="Relative").outline.set_visible(False)
            plot_phase(fig.add_subplot(gs[1, 1]), sol)
            self.p_field.canvas.draw_idle()

        # ---- files ----
        def ask(self, title, name, kind):
            path, _ = QtWidgets.QFileDialog.getSaveFileName(self, title, name, kind)
            return path

        def write(self, path, fn):
            if not path:
                return
            try:
                fn(path)
                self.say(f"Saved {path}")
            except OSError as e:
                QtWidgets.QMessageBox.warning(self, APP, f"Could not save the file.\n{e}")

        def base(self, p):
            return f"horn_{p.waveguide.replace('-', '')}_{p.A:g}x{p.B:g}x{p.length:g}"

        def save_step(self, metal):
            p = self.get()
            bad = p.problem() if not metal else (p.problem() or p.step_problem())
            if bad:
                return QtWidgets.QMessageBox.warning(self, APP, bad)
            name = self.base(p) + ("" if metal else "_air")
            self.write(self.ask("Export STEP", name + ".step", "STEP (*.step *.stp)"),
                       lambda path: write_step(path, metal_rings(p) if metal else air_rings(p), metal,
                                               "horn_metal" if metal else "horn_air", p.port_flange() if metal else None))

        def ready(self, ok):
            if ok(self.get()):
                return True
            self.say("Results are not up to date. Wait for the simulation to finish, or press Simulate.")
            return False

        def save_report(self):
            if not self.ready(lambda p: self.far_ok(p) and self.sweep_ok(p)):
                return
            _, solver, sol, res = self.far
            p = self.get()                                           # with the current wall and flange
            path = self.ask("Export PDF report", self.base(p) + "_report.pdf", "PDF (*.pdf)")
            QtWidgets.QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                self.write(path, lambda q: write_report(q, (p, solver, sol, res), self.swp))
            finally:
                QtWidgets.QApplication.restoreOverrideCursor()

        def save_s1p(self):
            if self.ready(self.sweep_ok):
                d = self.swp
                self.write(self.ask("Export S11", self.base(d["p"]) + ".s1p", "Touchstone (*.s1p)"),
                           lambda path: write_touchstone(path, d["p"], d["f"], d["s11"]))

        def save_far(self):
            if self.ready(self.far_ok):
                p, solver, sol, _ = self.far
                step = float(self.step.currentText())
                self.write(self.ask("Export far field", f"{self.base(p)}_{p.ff:g}GHz_farfield.csv", "CSV (*.csv)"),
                           lambda path: write_far_field(path, p, solver, sol, p.model, step))

        def save_cuts(self):
            if self.ready(self.far_ok):
                p, _, _, res = self.far
                self.write(self.ask("Export cuts", f"{self.base(p)}_{p.ff:g}GHz_cuts.csv", "CSV (*.csv)"),
                           lambda path: write_cuts(path, p, res, p.model))

        def save_project(self):
            p = self.get()

            def dump(path):
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(asdict(p), fh, indent=2)
            self.write(self.ask("Save horn", self.base(p) + ".json", "Horn (*.json)"), dump)

        def open_project(self):
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open horn", "", "Horn (*.json)")
            if not path:
                return
            try:
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
                p = Params()
                for f in fields(Params):
                    if f.name in data:
                        setattr(p, f.name, type(getattr(p, f.name))(data[f.name]))
                if p.flange not in FLANGES and p.flange != NO_FLANGE:
                    p.flange = NO_FLANGE if data.get("flange") is False else PLAIN   # files of the first version
            except (OSError, ValueError, TypeError) as e:
                return QtWidgets.QMessageBox.warning(self, APP, f"Could not open the file.\n{e}")
            self.style = None
            self.put(p)
            self.changed()

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(argv)
    app.setStyle("Fusion")
    pal = QtGui.QPalette()                                           # light look on every system theme
    for role, col in (("Window", "#f4f5f7"), ("Base", "#ffffff"), ("AlternateBase", "#f4f5f7"), ("Button", "#ffffff"),
                      ("Text", INK), ("WindowText", INK), ("ButtonText", INK), ("ToolTipBase", "#ffffff"),
                      ("ToolTipText", INK), ("Highlight", BLUE), ("HighlightedText", "#ffffff"), ("PlaceholderText", MUTED)):
        pal.setColor(getattr(QtGui.QPalette.ColorRole, role), QtGui.QColor(col))
    for role in ("Text", "WindowText", "ButtonText"):
        pal.setColor(QtGui.QPalette.ColorGroup.Disabled, getattr(QtGui.QPalette.ColorRole, role), QtGui.QColor("#a9a9a9"))
    app.setPalette(pal)
    app.setStyleSheet(f"""
        #left {{ background: #ffffff; border-right: 1px solid #dfe2e6; }}
        #left QScrollArea, #left QScrollArea > QWidget > QWidget {{ background: #ffffff; }}
        #group {{ font-weight: 600; }}
        #hint {{ color: {MUTED}; }}
        #error {{ color: {RED}; }}
        #tile {{ background: #ffffff; border: 1px solid #dfe2e6; border-radius: 6px; }}
        #tileHead, #tileNote {{ color: {MUTED}; font-size: 11px; }}
        #tileValue {{ font-size: 17px; font-weight: 600; }}
        #primary {{ background: {BLUE}; color: #ffffff; border: none; border-radius: 5px; padding: 8px; font-weight: 600; }}
        #primary:hover {{ background: #1b64be; }}
        #primary:disabled {{ background: #c9ced6; }}
        QToolBar {{ background: #ffffff; border: none; border-bottom: 1px solid #dfe2e6; padding: 3px 8px; spacing: 2px; }}
        QToolBar QToolButton {{ padding: 4px 9px; border-radius: 4px; }}
        QToolBar QToolButton:hover {{ background: #eaf2fc; }}
        QTabWidget > QWidget > QWidget {{ background: #ffffff; }}
        NavigationToolbar2QT {{ border: none; }}
    """)
    win = Main()
    return app, win


def main():
    app, win = run_gui(sys.argv)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
