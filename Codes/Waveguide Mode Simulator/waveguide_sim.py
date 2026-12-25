#!/usr/bin/env python3
"""
Waveguide mode simulator: TE and TM modes in rectangular and circular guides.

    pip install numpy scipy matplotlib PySide6      (Python 3.9+, matplotlib 3.6+)

    python waveguide_sim.py                                  open the interactive app
    python waveguide_sim.py --report --mode TE10 --freq 10   print every number
    python waveguide_sim.py --export out                     save all figures + CSV
    python waveguide_sim.py --animate wave.gif               save the travelling wave
    python waveguide_sim.py --verify                         check against a FEM solver

    python waveguide_sim.py --guide circ --radius 11.91 --mode TM01 --freq 12 --report

Only the interactive app needs PySide6.

Conventions
    Fields vary as exp(j*w*t - gamma*z), gamma = alpha + j*beta. SI units inside;
    millimetres and GHz at the interface.
    Rectangular TE_mn / TM_mn: m half-waves along x (width a), n along y (height b).
    Circular TE_nm / TM_nm: n full periods around the axis, m-th radial zero.

Model limits
    Straight, uniform, single-material guide. Wall loss uses the perturbation method
    (smooth good conductor), so it is not valid within about 1 % of cutoff.
"""

from __future__ import annotations

import argparse
import csv
import math
import re
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
from matplotlib import colors as mcolors
from matplotlib.figure import Figure
from matplotlib.patches import Circle, Rectangle
from matplotlib.ticker import LogLocator, NullLocator
from scipy import special

C0 = 299_792_458.0
MU0 = 4e-7 * math.pi
EPS0 = 1.0 / (MU0 * C0**2)
NP_TO_DB = 20.0 / math.log(10.0)

# ----------------------------------------------------------------------------
# Library data
# ----------------------------------------------------------------------------

# name: (width a, height b in mm, recommended band in GHz)
RECT_PRESETS = {
    "WR-650 (L band)": (165.10, 82.55, 1.12, 1.70),
    "WR-430": (109.22, 54.61, 1.70, 2.60),
    "WR-340": (86.36, 43.18, 2.20, 3.30),
    "WR-284 (S band)": (72.136, 34.036, 2.60, 3.95),
    "WR-187 (C band)": (47.5488, 22.1488, 3.95, 5.85),
    "WR-137": (34.8488, 15.7988, 5.85, 8.20),
    "WR-112": (28.4988, 12.6238, 7.05, 10.0),
    "WR-90 (X band)": (22.86, 10.16, 8.20, 12.4),
    "WR-75": (19.05, 9.525, 10.0, 15.0),
    "WR-62 (Ku band)": (15.7988, 7.8994, 12.4, 18.0),
    "WR-42 (K band)": (10.668, 4.318, 18.0, 26.5),
    "WR-28 (Ka band)": (7.112, 3.556, 26.5, 40.0),
    "WR-22 (Q band)": (5.6896, 2.8448, 33.0, 50.0),
    "WR-15 (V band)": (3.7592, 1.8796, 50.0, 75.0),
    "WR-10 (W band)": (2.54, 1.27, 75.0, 110.0),
}

# DC conductivity, S/m
WALLS = {
    "Copper": 5.813e7,
    "Silver": 6.173e7,
    "Gold": 4.098e7,
    "Aluminium": 3.816e7,
    "Brass": 2.564e7,
    "Stainless steel": 1.1e6,
    "Perfect conductor": math.inf,
}

# relative permittivity, loss tangent (typical values near 10 GHz)
FILLS = {
    "Air / vacuum": (1.0, 0.0),
    "PTFE (Teflon)": (2.08, 4e-4),
    "Polyethylene": (2.25, 4e-4),
    "Polystyrene": (2.54, 3.3e-4),
    "Fused quartz": (3.78, 1e-4),
    "Alumina": (9.8, 3e-4),
}


# ----------------------------------------------------------------------------
# Modes and guides
# ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Mode:
    family: str  # "TE" or "TM"
    i: int  # rectangular: m    circular: n (azimuthal)
    j: int  # rectangular: n    circular: m (radial)
    kc: float = field(compare=False)  # cutoff wavenumber, rad/m

    @property
    def name(self) -> str:
        sep = "," if max(self.i, self.j) > 9 else ""
        return f"{self.family}{self.i}{sep}{self.j}"

    @property
    def tex(self) -> str:
        sep = "," if max(self.i, self.j) > 9 else ""
        return rf"$\mathrm{{{self.family}}}_{{{self.i}{sep}{self.j}}}$"


def parse_mode_name(text: str) -> tuple[str, int, int]:
    """Accept TE10, te_10, 'TE 1 0', TE1,0 and TE12,3."""
    s = text.strip().upper()
    match = re.match(r"^(TE|TM)[\s_]*(\d+)[\s,\-_]+(\d+)", s) or re.match(
        r"^(TE|TM)[\s_]*(\d)(\d)(?!\d)", s
    )
    if not match:
        raise ValueError(f"'{text}' is not a mode name. Try TE10, TM11 or TE12,3.")
    return match[1], int(match[2]), int(match[3])


class Guide:
    """Shared behaviour. Subclasses supply the geometry and the scalar potential."""

    def modes(self, count: int) -> list[Mode]:
        """The first `count` modes, sorted by cutoff."""
        kc_max = 4.0 / math.sqrt(self.area)
        while True:
            found = self._modes_below(kc_max)
            if len(found) >= count:
                found.sort(key=lambda md: (round(md.kc, 6), md.family, md.i, md.j))
                return found[:count]
            kc_max *= 1.4

    def parse(self, text: str) -> Mode:
        return self.mode(*parse_mode_name(text))


@dataclass(frozen=True)
class RectGuide(Guide):
    a: float  # inner width along x, m
    b: float  # inner height along y, m
    kind = "rect"

    @property
    def area(self):
        return self.a * self.b

    @property
    def extent(self):
        return 0.0, self.a, 0.0, self.b

    def describe(self):
        return f"Rectangular {self.a * 1e3:g} × {self.b * 1e3:g} mm"

    def patch(self, scale=1e3, **kw):
        return Rectangle((0, 0), self.a * scale, self.b * scale, **kw)

    def inside(self, x, y, shrink=1.0):
        return np.ones(np.broadcast(x, y).shape, bool)

    def mode(self, family, m, n):
        if family == "TE" and m == n == 0:
            raise ValueError("TE00 does not exist: at least one index must be 1 or more.")
        if family == "TM" and (m == 0 or n == 0):
            raise ValueError(f"TM{m}{n} does not exist: both indices must be 1 or more.")
        return Mode(family, m, n, math.hypot(m * math.pi / self.a, n * math.pi / self.b))

    def _modes_below(self, kc_max):
        out = []
        for m in range(int(kc_max * self.a / math.pi) + 1):
            for n in range(int(kc_max * self.b / math.pi) + 1):
                if m == n == 0:
                    continue
                md = self.mode("TE", m, n)
                if md.kc <= kc_max:
                    out.append(md)
                    if m and n:
                        out.append(self.mode("TM", m, n))
        return out

    def potential(self, mode, x, y, rot=0.0):
        """Axial field shape psi and its x, y derivatives."""
        kx, ky = mode.i * math.pi / self.a, mode.j * math.pi / self.b
        cx, sx, cy, sy = np.cos(kx * x), np.sin(kx * x), np.cos(ky * y), np.sin(ky * y)
        if mode.family == "TE":
            return cx * cy, -kx * sx * cy, -ky * cx * sy
        return sx * sy, kx * cx * sy, ky * sx * cy

    def norm(self, mode):
        """Integral of psi^2 over the cross-section."""
        return self.area / ((2 if mode.i else 1) * (2 if mode.j else 1))

    def wall_loss_factor(self, mode, u):
        """alpha_c * eta / Rs as a function of u = (fc/f)^2, for u < 1."""
        a, b, m, n = self.a, self.b, mode.i, mode.j
        root = np.sqrt(1 - u)
        if mode.family == "TM":
            r = b / a
            return 2 / (b * root) * (m**2 * r**3 + n**2) / (m**2 * r**2 + n**2)
        if n == 0:
            return (1 + 2 * b / a * u) / (b * root)
        if m == 0:
            return (1 + 2 * a / b * u) / (a * root)
        r = b / a
        shape = r * (r * m**2 + n**2) / (r**2 * m**2 + n**2)
        return 2 / (b * root) * ((1 + r) * u + (1 - u) * shape)

    def wall(self, per_side=60):
        """Points around the wall, anticlockwise from the lower-left corner."""
        t = (np.arange(per_side) + 0.5) / per_side
        o, i = np.zeros(per_side), np.ones(per_side)
        a, b = self.a, self.b
        x = np.concatenate([t * a, a * i, (1 - t) * a, o])
        y = np.concatenate([o, t * b, b * i, (1 - t) * b])
        tx = np.concatenate([i, o, -i, o])
        ty = np.concatenate([o, i, o, -i])
        s = np.concatenate([t * a, a + t * b, a + b + t * a, 2 * a + b + t * b])
        ds = np.concatenate([i * a, i * b, i * a, i * b]) / per_side
        return x, y, tx, ty, s, ds

    def wall_labels(self):
        a, b = self.a, self.b
        edges = [0, a, a + b, 2 * a + b, 2 * (a + b)]
        mids = [(p + q) / 2 for p, q in zip(edges, edges[1:])]
        return edges, mids, ["Bottom\ny = 0", "Right\nx = a", "Top\ny = b", "Left\nx = 0"]

    def arrow_points(self, across=15):
        ny = max(3, round(across * self.b / self.a)) if self.a >= self.b else across
        nx = across if self.a >= self.b else max(3, round(across * self.a / self.b))
        x = (np.arange(nx) + 0.5) / nx * self.a
        y = (np.arange(ny) + 0.5) / ny * self.b
        gx, gy = np.meshgrid(x, y)
        return gx.ravel(), gy.ravel()


@dataclass(frozen=True)
class CircGuide(Guide):
    a: float  # inner radius, m
    kind = "circ"

    @property
    def area(self):
        return math.pi * self.a**2

    @property
    def extent(self):
        return -self.a, self.a, -self.a, self.a

    def describe(self):
        return f"Circular, radius {self.a * 1e3:g} mm"

    def patch(self, scale=1e3, **kw):
        return Circle((0, 0), self.a * scale, **kw)

    def inside(self, x, y, shrink=1.0):
        return np.hypot(x, y) <= self.a * shrink * (1 + 1e-12)

    def mode(self, family, n, m):
        if m == 0:
            raise ValueError(f"{family}{n}{m} does not exist: the radial index starts at 1.")
        zeros = special.jnp_zeros if family == "TE" else special.jn_zeros
        return Mode(family, n, m, float(zeros(n, m)[-1]) / self.a)

    def _modes_below(self, kc_max):
        x_max, out = kc_max * self.a, []
        count = int(x_max / math.pi) + 2
        for n in range(int(x_max) + 1):  # the first zero always exceeds n
            for family, zeros in (("TE", special.jnp_zeros), ("TM", special.jn_zeros)):
                for m, z in enumerate(zeros(n, count), 1):
                    if z <= x_max:
                        out.append(Mode(family, n, m, float(z) / self.a))
        return out

    def potential(self, mode, x, y, rot=0.0):
        n, kc = mode.i, mode.kc
        r, phi = np.hypot(x, y), np.arctan2(y, x)
        arg = n * (phi - rot)
        jn = special.jv(n, kc * r)
        d_r = kc * special.jvp(n, kc * r) * np.cos(arg)
        # n*J_n(u)/u = (J_{n-1} + J_{n+1})/2 keeps the axis free of 0/0
        lobe = kc * (special.jv(n - 1, kc * r) + special.jv(n + 1, kc * r)) / 2 if n else 0.0
        d_phi = -lobe * np.sin(arg)
        c, s = np.cos(phi), np.sin(phi)
        return jn * np.cos(arg), d_r * c - d_phi * s, d_r * s + d_phi * c

    def norm(self, mode):
        n, p = mode.i, mode.kc * self.a
        angular = math.pi * (2 if n == 0 else 1)
        if mode.family == "TE":
            radial = self.a**2 / 2 * (1 - (n / p) ** 2) * special.jv(n, p) ** 2
        else:
            radial = self.a**2 / 2 * special.jvp(n, p) ** 2
        return angular * radial

    def wall_loss_factor(self, mode, u):
        root = np.sqrt(1 - u)
        if mode.family == "TM":
            return 1 / (self.a * root)
        n, p = mode.i, mode.kc * self.a
        return (u + n**2 / (p**2 - n**2)) / (self.a * root)

    def wall(self, per_side=60):
        count = 4 * per_side
        phi = (np.arange(count) + 0.5) / count * 2 * math.pi
        c, s = np.cos(phi), np.sin(phi)
        return self.a * c, self.a * s, -s, c, self.a * phi, np.full(count, 2 * math.pi * self.a / count)

    def wall_labels(self):
        q = math.pi * self.a / 2
        ticks = [0, q, 2 * q, 3 * q, 4 * q]
        return ticks, ticks, [f"φ = {d}°" for d in (0, 90, 180, 270, 360)]

    def arrow_points(self, across=15):
        t = ((np.arange(across) + 0.5) / across * 2 - 1) * self.a
        gx, gy = np.meshgrid(t, t)
        keep = self.inside(gx, gy, 0.96)
        return gx[keep], gy[keep]


# ----------------------------------------------------------------------------
# Solver
# ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Simulation:
    """A guide, what fills it, what it is made of, and how it is driven."""

    guide: Guide
    freq: float  # Hz
    eps_r: float = 1.0
    mu_r: float = 1.0
    tan_d: float = 0.0
    sigma: float = WALLS["Copper"]
    power: float = 1.0  # W carried by the mode
    e_break: float = 3e6  # breakdown field, V/m
    rot: float = 0.0  # circular guides: rotation of the pattern, rad

    # --- material ---
    @property
    def v(self):
        """Wave speed in the unbounded filling."""
        return C0 / math.sqrt(self.eps_r * self.mu_r)

    @property
    def eta(self):
        return math.sqrt(MU0 * self.mu_r / (EPS0 * self.eps_r))

    @property
    def eps(self):
        return EPS0 * self.eps_r * (1 - 1j * self.tan_d)

    @property
    def mu(self):
        return MU0 * self.mu_r

    # --- quantities that accept arrays of frequency ---
    def cutoff(self, mode):
        return mode.kc * self.v / (2 * math.pi)

    def gamma(self, mode, f):
        """Complex propagation constant, including dielectric loss."""
        w = 2 * math.pi * np.asarray(f, float)
        return np.sqrt(mode.kc**2 - w**2 * self.mu * self.eps + 0j)

    def surface_resistance(self, f):
        return np.sqrt(math.pi * np.asarray(f, float) * MU0 / self.sigma)

    def alpha_wall(self, mode, f):
        """Conductor attenuation in Np/m; NaN at and below cutoff."""
        f = np.asarray(f, float)
        u = (self.cutoff(mode) / f) ** 2
        safe = np.where(u < 1 - 2e-6, u, np.nan)
        return self.surface_resistance(f) / self.eta * self.guide.wall_loss_factor(mode, safe)

    def impedance(self, mode, f):
        """Transverse wave impedance E_t / H_t."""
        w, g = 2 * math.pi * np.asarray(f, float), self.gamma(mode, f)
        return 1j * w * self.mu / g if mode.family == "TE" else g / (1j * w * self.eps)

    def solve(self, mode: Mode) -> "Solution":
        return Solution(self, mode)

    # --- facts about the whole guide ---
    def modes(self, count):
        return self.guide.modes(count)

    def propagating(self, limit=400):
        return [m for m in self.modes(limit) if self.cutoff(m) < self.freq]

    def single_mode_band(self):
        """Dominant cutoff to the next distinct cutoff."""
        first, *rest = self.modes(6)
        nxt = next(m for m in rest if m.kc > first.kc * (1 + 1e-9))
        return first, nxt, self.cutoff(first), self.cutoff(nxt)

    def partners(self, mode, count=200):
        """Other modes sharing this cutoff."""
        return [m for m in self.modes(count) if m != mode and abs(m.kc / mode.kc - 1) < 1e-6]


class Solution:
    """One mode at one frequency, scaled to the requested power."""

    def __init__(self, sim: Simulation, mode: Mode):
        self.sim, self.mode = sim, mode
        g, w = sim.guide, 2 * math.pi * sim.freq
        self.w = w
        self.fc = sim.cutoff(mode)
        self.ratio = sim.freq / self.fc
        self.propagates = self.ratio > 1 + 1e-6
        self.gamma = complex(sim.gamma(mode, sim.freq))
        self.beta = self.gamma.imag if self.propagates else 0.0
        self.z_wave = complex(sim.impedance(mode, sim.freq))
        self.alpha_d = self.gamma.real
        self.alpha_c = float(sim.alpha_wall(mode, sim.freq)) if self.propagates else math.nan

        # Transverse fields are E = c_e * vec_e, H = c_h * vec_h times the potential
        kc2 = mode.kc**2
        if mode.family == "TE":
            c_e, c_h = 1j * w * sim.mu / kc2, -self.gamma / kc2
        else:
            c_e, c_h = -self.gamma / kc2, 1j * w * sim.eps / kc2
        self._c = (c_e, c_h)

        # P = 1/2 Re(E x H*).z over the section, with |grad psi|^2 integrating to kc^2 |psi|^2
        self.amp = 1.0
        unit_power = -0.5 * (c_e * np.conj(c_h)).real * kc2 * g.norm(mode)
        if self.propagates:
            self.amp = math.sqrt(sim.power / unit_power)
        self._find_peaks()
        if not self.propagates:  # no real power flows, so scale to 1 V/m peak instead
            self.amp = 1.0 / self.e_peak
            self._find_peaks()

    # --- fields ---
    def fields(self, x, y):
        """Complex phasors (Ex, Ey, Ez, Hx, Hy, Hz) at z = 0."""
        psi, px, py = self.sim.guide.potential(self.mode, np.asarray(x, float), np.asarray(y, float), self.sim.rot)
        psi, px, py = self.amp * psi, self.amp * px, self.amp * py
        c_e, c_h = self._c
        zero = np.zeros_like(psi, complex)
        if self.mode.family == "TE":
            return -c_e * py, c_e * px, zero, c_h * px, c_h * py, psi + 0j
        return c_e * px, c_e * py, psi + 0j, c_h * py, -c_h * px, zero

    def section(self, n=161):
        """Fields sampled over the bounding box of the cross-section."""
        n = min(801, max(n, 14 * max(self.mode.i, self.mode.j) + 1))  # resolve high orders
        x0, x1, y0, y1 = self.sim.guide.extent
        w, h = x1 - x0, y1 - y0
        nx = n if w >= h else max(41, round(n * w / h)) | 1  # odd, so the centre is sampled
        ny = n if h >= w else max(41, round(n * h / w)) | 1
        x, y = np.linspace(x0, x1, nx), np.linspace(y0, y1, ny)
        gx, gy = np.meshgrid(x, y)
        return x, y, self.sim.guide.inside(gx, gy), self.fields(gx, gy)

    def _find_peaks(self):
        _, _, ok, (ex, ey, ez, hx, hy, hz) = self.section(201)
        x, y, *_ = self.sim.guide.wall()
        wx, wy, wz, vx, vy, vz = self.fields(x, y)

        # transverse and axial parts are in quadrature (propagating) so the peak in
        # time is the larger of the two; in phase (cut off, one field) they add
        def peak(tx, ty, tz):
            a2 = np.abs(tx) ** 2 + np.abs(ty) ** 2 + np.abs(tz) ** 2
            p2 = np.abs(tx**2 + ty**2 + tz**2)
            return np.sqrt((a2 + p2) / 2)

        self.e_peak = float(max(peak(ex, ey, ez)[ok].max(), peak(wx, wy, wz).max()))
        self.h_peak = float(max(peak(hx, hy, hz)[ok].max(), peak(vx, vy, vz).max()))

    def snapshot_phase(self):
        """Phases that make the transverse E and H patterns real and at their peak."""
        c_e, c_h = self._c
        pe = np.exp(-1j * np.angle(c_e))
        return (pe, pe) if self.propagates else (pe, np.exp(-1j * np.angle(c_h)))

    # --- derived quantities ---
    @property
    def length(self):
        """Length of guide worth drawing: two guide wavelengths, or the decay."""
        return 4 * math.pi / self.beta if self.propagates else 4 / self.gamma.real

    @property
    def p_max(self):
        return self.sim.power * (self.sim.e_break / self.e_peak) ** 2 if self.propagates else math.nan

    @property
    def v_phase(self):
        return self.w / self.beta if self.propagates else math.inf

    @property
    def v_group(self):
        return self.sim.v * math.sqrt(1 - 1 / self.ratio**2) if self.propagates else 0.0

    def headline(self):
        f = f"{self.sim.freq / 1e9:.4g} GHz"
        if self.propagates:
            return f"{self.mode.name} propagates at {f}"
        return f"{self.mode.name} is cut off at {f}"

    def report(self):
        """Every number, grouped, as [(section, [(label, value), ...]), ...]."""
        sim, md = self.sim, self.mode
        prop = self.propagates
        first, nxt, f1, f2 = sim.single_mode_band()
        carried = sim.propagating()
        same = [m.name for m in sim.partners(md)]
        if sim.guide.kind == "circ" and md.i:
            same.append("its own 2nd polarization")
        dash = "none (cut off)"
        cutoff = [
            ("Cutoff frequency", eng(self.fc, "Hz", 5)),
            ("Cutoff wavelength", eng(2 * math.pi / md.kc, "m")),
            ("Cutoff wavenumber", f"{md.kc:.4g} rad/m"),
            ("f / fc", f"{self.ratio:.4g}"),
            ("Same cutoff as", ", ".join(same) or "no other mode"),
        ]
        wave = [
            ("Phase constant β", f"{self.beta:.4g} rad/m" if prop else dash),
            ("Guide wavelength", eng(2 * math.pi / self.beta, "m") if prop else dash),
            ("Wavelength in open fill", eng(sim.v / sim.freq, "m")),
            ("Phase velocity", f"{self.v_phase / C0:.4g} c" if prop else dash),
            ("Group velocity", f"{self.v_group / C0:.4g} c" if prop else dash),
            ("Group delay", f"{1e9 / self.v_group:.4g} ns/m" if prop else dash),
            ("Wave impedance", fmt_z(self.z_wave)),
            ("Impedance of open fill", f"{sim.eta:.4g} Ω"),
        ]
        rs = float(sim.surface_resistance(sim.freq))
        loss = [("Surface resistance", eng(rs, "Ω"))]
        if rs:
            loss.append(("Skin depth", eng(1 / (sim.sigma * rs), "m")))
        if prop:
            total = self.alpha_c + self.alpha_d
            loss += [
                ("Wall loss", f"{self.alpha_c * NP_TO_DB:.4g} dB/m"),
                ("Dielectric loss", f"{self.alpha_d * NP_TO_DB:.4g} dB/m"),
                ("Total loss", f"{total * NP_TO_DB:.4g} dB/m"),
            ]
        else:
            loss.append(("Evanescent decay", f"{self.gamma.real * NP_TO_DB:.4g} dB/m"))
        if prop:
            drive = [
                ("Power carried", eng(sim.power, "W")),
                ("Peak E field", eng(self.e_peak, "V/m")),
                ("Peak H field", eng(self.h_peak, "A/m")),
                ("Breakdown power", f"{eng(self.p_max, 'W')} (at {sim.e_break / 1e6:g} MV/m)"),
            ]
        else:
            drive = [
                ("Power carried", dash),
                ("Peak E field", "1 V/m (reference)"),
                ("Peak H field", eng(self.h_peak, "A/m")),
            ]
        count = f"{len(carried)}" if len(carried) < 400 else "400 or more"
        if sim.guide.kind == "circ" and any(m.i for m in carried):
            count += " (polarizations counted once)"
        guide = [
            ("Dominant mode", f"{first.name}, {eng(f1, 'Hz')}"),
            ("Next mode", f"{nxt.name}, {eng(f2, 'Hz')}"),
            ("Single-mode band", f"{f1 / 1e9:.4g} to {f2 / 1e9:.4g} GHz"),
            ("Modes propagating now", count),
        ]
        return [
            ("Cutoff", cutoff),
            ("Propagation", wave),
            ("Loss", loss),
            ("Field strength", drive),
            ("This guide", guide),
        ]


def eng(value, unit, digits=4):
    """Engineering notation: 0.0397 m -> '39.7 mm'."""
    if value == 0 or not math.isfinite(value):
        return f"{value:g} {unit}"
    prefixes = {-12: "p", -9: "n", -6: "µ", -3: "m", 0: "", 3: "k", 6: "M", 9: "G", 12: "T"}
    exp = min(12, max(-12, 3 * math.floor(math.log10(abs(value)) / 3 + 1e-12)))
    return f"{value / 10**exp:.{digits}g} {prefixes[exp]}{unit}"


def fmt_z(z):
    if abs(z.imag) < 1e-3 * abs(z):
        return f"{z.real:.4g} Ω"
    if abs(z.real) < 1e-3 * abs(z):
        return f"{'j' if z.imag > 0 else '−j'}{abs(z.imag):.4g} Ω (reactive)"
    return f"{z.real:.4g} {'+' if z.imag > 0 else '−'} j{abs(z.imag):.4g} Ω"


MODE_COLUMNS = [
    "Mode", "Cutoff (GHz)", "Cutoff wavelength (mm)", "State", "Beta (rad/m)",
    "Guide wavelength (mm)", "Wave impedance (ohm)", "Loss (dB/m)", "Same cutoff as",
]  # fmt: skip


def mode_rows(sim, modes):
    """One row per mode at the operating frequency. Loss is decay when cut off."""
    rows = []
    for md in modes:
        fc = sim.cutoff(md)
        g, z = complex(sim.gamma(md, sim.freq)), complex(sim.impedance(md, sim.freq))
        on = sim.freq > fc * (1 + 1e-6)
        loss = (float(sim.alpha_wall(md, sim.freq)) + g.real if on else g.real) * NP_TO_DB
        same = [m.name for m in modes if m != md and abs(m.kc / md.kc - 1) < 1e-6]
        rows.append([
            md.name, f"{fc / 1e9:.4f}", f"{2e3 * math.pi / md.kc:.3f}",
            "propagates" if on else "cut off",
            f"{g.imag:.2f}" if on else "", f"{2e3 * math.pi / g.imag:.3f}" if on else "",
            f"{z.real:.1f}" if on else f"{z.imag:+.1f}j", f"{loss:.4g}", " ".join(same),
        ])  # fmt: skip
    return rows


# ----------------------------------------------------------------------------
# Independent check: finite elements
# ----------------------------------------------------------------------------


def fem_cutoffs(guide, family, count, density=60):
    """Cutoff wavenumbers from linear triangular finite elements.

    Solves K u = kc^2 M u with nothing taken from the closed-form solution. TE modes
    have a free (Neumann) wall and TM modes a zero (Dirichlet) wall.
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import eigsh
    from scipy.spatial import Delaunay

    if guide.kind == "rect":
        nx = density if guide.a >= guide.b else max(12, round(density * guide.a / guide.b))
        ny = density if guide.b >= guide.a else max(12, round(density * guide.b / guide.a))
        gx, gy = np.meshgrid(np.linspace(0, guide.a, nx + 1), np.linspace(0, guide.b, ny + 1))
        pts = np.column_stack([gx.ravel(), gy.ravel()])
        edge = np.isin(gx.ravel(), [0, guide.a]) | np.isin(gy.ravel(), [0, guide.b])
        k = np.arange((nx + 1) * ny).reshape(ny, nx + 1)[:, :-1].ravel()
        tri = np.vstack([
            np.column_stack([k, k + 1, k + nx + 2]),
            np.column_stack([k, k + nx + 2, k + nx + 1]),
        ])  # fmt: skip
    else:
        rings = density // 2
        pts = [np.zeros((1, 2))]
        for i in range(1, rings + 1):
            phi = np.arange(6 * i) * 2 * math.pi / (6 * i)
            pts.append(guide.a * i / rings * np.column_stack([np.cos(phi), np.sin(phi)]))
        pts = np.vstack(pts)
        edge = np.arange(len(pts)) >= len(pts) - 6 * rings
        tri = Delaunay(pts).simplices

    p = pts[tri]
    d = np.stack([p[:, 1] - p[:, 2], p[:, 2] - p[:, 0], p[:, 0] - p[:, 1]], axis=1)
    twice = np.abs(d[:, 0, 0] * d[:, 1, 1] - d[:, 0, 1] * d[:, 1, 0])
    keep = twice > 1e-9 * twice.max()
    tri, d, twice = tri[keep], d[keep], twice[keep]
    ke = np.einsum("tik,tjk->tij", d, d) / (2 * twice)[:, None, None]
    me = (np.ones((3, 3)) + np.eye(3))[None] * (twice / 24)[:, None, None]
    rows, cols = np.repeat(tri, 3, axis=1).ravel(), np.tile(tri, (1, 3)).ravel()
    size = (len(pts), len(pts))
    stiff = coo_matrix((ke.ravel(), (rows, cols)), size).tocsc()
    mass = coo_matrix((me.ravel(), (rows, cols)), size).tocsc()
    if family == "TM":
        free = np.flatnonzero(~edge)
        stiff, mass = stiff[free][:, free], mass[free][:, free]
    extra = 1 if family == "TE" else 0  # the constant solution is not a mode
    shift = -0.5 / guide.area
    lam = eigsh(stiff, count + extra, mass, sigma=shift, which="LM", return_eigenvectors=False)
    return np.sqrt(np.sort(lam)[extra:])


def verify(sim, count=8):
    """Print closed-form cutoffs next to finite-element ones. Returns the worst error."""
    worst = 0.0
    print(f"{sim.guide.describe()}: closed form against finite elements\n")
    print(f"{'Mode':<8}{'Closed form':>14}{'FEM':>14}{'Difference':>13}")
    for family in ("TE", "TM"):
        exact = []
        for md in (m for m in sim.modes(80) if m.family == family):
            # both polarizations of a circular mode appear in the FEM spectrum
            exact += [md] * (2 if sim.guide.kind == "circ" and md.i else 1)
        for md, kc in zip(exact, fem_cutoffs(sim.guide, family, count)):
            err = kc / md.kc - 1
            worst = max(worst, abs(err))
            f_fem = kc * sim.v / (2 * math.pi)
            print(f"{md.name:<8}{sim.cutoff(md) / 1e9:>10.4f} GHz{f_fem / 1e9:>10.4f} GHz{err:>12.3%}")
    print(f"\nLargest difference: {worst:.3%}")
    return worst


# ----------------------------------------------------------------------------
# Plot styling
# ----------------------------------------------------------------------------

INK, MUTED, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
BLUE, ORANGE = "#257de0", "#f47230"  # E field / TE and H field / TM
OTHER = "#b3b3b3"  # context lines


def _ramp(name, *stops):
    return mcolors.LinearSegmentedColormap.from_list(name, stops)


CMAP_E = _ramp("e", "#f6fafe", "#cce3fd", "#84b9f3", "#338ced", "#2370cd")
CMAP_H = _ramp("h", "#fef9f6", "#fddccb", "#f9ab84", "#f47230", "#d4551b")
CMAP_S = _ramp("s", "#f4fbf9", "#c5eee5", "#76d8c3", "#00b894", "#00937a")
CMAP_SIGNED = _ramp("signed", "#1b64be", "#84b9f3", "#efefef", "#f2a3a3", "#c93334")


def style(ax, title=None, xlabel=None, ylabel=None, grid=False):
    ax.set_facecolor("white")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(AXIS)
    ax.tick_params(colors=MUTED, labelsize=8.5, length=3, color=AXIS)
    if title:
        ax.set_title(title, loc="left", fontsize=10.5, color=INK, pad=7)
    if xlabel:
        ax.set_xlabel(xlabel, fontsize=9, color=MUTED)
    if ylabel:
        ax.set_ylabel(ylabel, fontsize=9, color=MUTED)
    if grid:
        ax.grid(True, color=GRID, lw=0.8)
        ax.set_axisbelow(True)


def scale_bar(fig, image, ax, label):
    bar = fig.colorbar(image, cax=ax.inset_axes([1.025, 0, 0.03, 1]))
    bar.outline.set_visible(False)
    bar.ax.tick_params(colors=MUTED, labelsize=8, length=0)
    bar.set_label(label, fontsize=8.5, color=MUTED)
    bar.ax.yaxis.get_offset_text().set(size=8, color=MUTED)
    return bar


def unit_scale(peak, unit):
    """Pick a prefix so that colour bars read in tidy numbers."""
    for factor, prefix in ((1e6, "M"), (1e3, "k"), (1, ""), (1e-3, "m"), (1e-6, "µ"), (1e-9, "n")):
        if peak >= factor:
            return factor, prefix + unit
    return 1e-12, "p" + unit


def frame_section(ax, guide, axis_labels=True):
    """Equal aspect, drawn wall, room for the wall line. Returns the clip patch."""
    x0, x1, y0, y1 = (v * 1e3 for v in guide.extent)
    pad = 0.03 * max(x1 - x0, y1 - y0)
    ax.set(xlim=(x0 - pad, x1 + pad), ylim=(y0 - pad, y1 + pad), aspect="equal")
    ax.add_patch(guide.patch(fill=False, ec="#5c5c5c", lw=2.2, zorder=5))
    for sp in ax.spines.values():
        sp.set_visible(False)
    if axis_labels:
        ax.set_xlabel("x (mm)", fontsize=9, color=MUTED)
        ax.set_ylabel("y (mm)", fontsize=9, color=MUTED)
    clip = guide.patch(transform=ax.transData)
    return clip


def section_image(ax, guide, x, y, data, clip, cmap, vmin, vmax):
    dx, dy = (x[1] - x[0]) * 500, (y[1] - y[0]) * 500  # half a pixel, in mm
    im = ax.imshow(
        data, origin="lower", cmap=cmap, vmin=vmin, vmax=vmax, interpolation="bilinear",
        extent=(x[0] * 1e3 - dx, x[-1] * 1e3 + dx, y[0] * 1e3 - dy, y[-1] * 1e3 + dy), zorder=1,
    )  # fmt: skip
    im.set_clip_path(clip)
    return im


def arrows(ax, x, y, u, v, peak, longest, **kw):
    """Arrows centred on their points; `longest` is the length in x units at `peak`."""
    u, v = np.array(u, float), np.array(v, float)
    small = np.hypot(u, v) < 0.05 * peak
    u[small] = v[small] = np.nan
    opts = dict(
        pivot="mid", color=INK, width=0.0042, headwidth=3.6, headlength=4.2,
        headaxislength=3.8, minlength=0, zorder=3, scale=peak / longest, scale_units="x",
    )  # fmt: skip
    return ax.quiver(x, y, u, v, **{**opts, **kw})


# ----------------------------------------------------------------------------
# Views. Each draws on a Figure and returns update(phase) if it can animate. A view may
# also set fig.moving (artists that change with phase), fig.pick_mode and fig.readout.
# ----------------------------------------------------------------------------


def draw_fields(fig, sim, mode):
    """Cross-section: transverse E, transverse H, axial field, power density."""
    sol, g = sim.solve(mode), sim.guide
    x, y, ok, (ex, ey, ez, hx, hy, hz) = sol.section()
    ax_pts, ay_pts = g.arrow_points(13 if g.kind == "circ" else 17)
    pts = sol.fields(ax_pts, ay_pts)
    pe, ph = sol.snapshot_phase()
    axs = fig.subplots(2, 2)
    spacing = np.diff(np.unique(np.round(ax_pts * 1e3, 6))).min()

    def vector_panel(ax, fx, fy, qx, qy, ph, cmap, unit, title):
        mag = np.hypot(np.abs(fx), np.abs(fy))
        top = mag[ok].max()
        factor, label = unit_scale(top, unit)
        clip = frame_section(ax, g)
        im = section_image(ax, g, x, y, mag / factor, clip, cmap, 0, top / factor)
        qx, qy = (qx * ph).real, (qy * ph).real
        arrows(ax, ax_pts * 1e3, ay_pts * 1e3, qx, qy, top, spacing * 1.05)
        style(ax, title)
        scale_bar(fig, im, ax, label)

    vector_panel(axs[0, 0], ex, ey, pts[0], pts[1], pe, CMAP_E, "V/m", "Transverse E field")
    vector_panel(axs[0, 1], hx, hy, pts[3], pts[4], ph, CMAP_H, "A/m", "Transverse H field")

    ax = axs[1, 0]
    te = mode.family == "TE"
    axial = (hz if te else ez).real
    top = np.abs(axial[ok]).max()
    factor, label = unit_scale(top, "A/m" if te else "V/m")
    im = section_image(ax, g, x, y, axial / factor, frame_section(ax, g), CMAP_SIGNED, -top / factor, top / factor)
    style(ax, "Axial field " + ("Hz (Ez = 0 for TE)" if te else "Ez (Hz = 0 for TM)"))
    scale_bar(fig, im, ax, label)

    ax = axs[1, 1]
    clip = frame_section(ax, g)
    style(ax, "Power density along z (time average)")
    if sol.propagates:
        flow = 0.5 * (ex * np.conj(hy) - ey * np.conj(hx)).real
        top = flow[ok].max()
        factor, label = unit_scale(top, "W/m²")
        im = section_image(ax, g, x, y, flow / factor, clip, CMAP_S, 0, top / factor)
        scale_bar(fig, im, ax, label)
    else:
        x0, x1, y0, y1 = (v * 1e3 for v in g.extent)
        ax.text((x0 + x1) / 2, (y0 + y1) / 2, "Below cutoff:\nno power flows",
                ha="center", va="center", color=MUTED, fontsize=10)  # fmt: skip
    note = f"{sim.power:g} W carried" if sol.propagates else "scaled to 1 V/m peak"
    fig.suptitle(f"{mode.tex} cross-section at {sim.freq / 1e9:.4g} GHz, {note}",
                 x=0.01, ha="left", fontsize=12, color=INK)  # fmt: skip
    return None


def cut_positions(sol):
    """Planes through the strongest E field (rectangular) or the axis (circular)."""
    g = sol.sim.guide
    if g.kind == "circ":
        return 0.0, 0.0
    x, y, _, (ex, ey, ez, *_) = sol.section(121)
    energy = abs(ex) ** 2 + abs(ey) ** 2 + abs(ez) ** 2

    def middle_of_best(profile, axis):
        best = np.flatnonzero(profile >= profile.max() * (1 - 1e-6))
        # prefer the plane nearest the centre when several are equally good
        centre = (axis[0] + axis[-1]) / 2
        return float(axis[best[np.argmin(np.abs(axis[best] - centre))]])

    return middle_of_best(energy.sum(axis=0), x), middle_of_best(energy.sum(axis=1), y)


def draw_propagation(fig, sim, mode):
    """Longitudinal cuts of the travelling (or decaying) wave."""
    sol, g = sim.solve(mode), sim.guide
    x0, y0 = cut_positions(sol)
    gx0, gx1, gy0, gy1 = g.extent
    length = sol.length
    z = np.linspace(0, length, 181)
    zq = (np.arange(25) + 0.5) / 25 * length
    axs = fig.subplots(2, 2, sharex=True)
    parts = []

    planes = [
        (f"Top view, plane y = {y0 * 1e3:.4g} mm", "x (mm)", gx0, gx1, lambda t: (t, np.full_like(t, y0))),
        (f"Side view, plane x = {x0 * 1e3:.4g} mm", "y (mm)", gy0, gy1, lambda t: (np.full_like(t, x0), t)),
    ]
    for row, (title, ylabel, lo, hi, line) in enumerate(planes):
        t = np.linspace(lo, hi, 61)
        tq = lo + (np.arange(9) + 0.5) / 9 * (hi - lo)
        fine, coarse = sol.fields(*line(t)), sol.fields(*line(tq))
        for col in range(2):
            ax = axs[row, col]
            fld = fine[3 * col : 3 * col + 3]
            q = coarse[3 * col : 3 * col + 3]
            top = sol.e_peak if col == 0 else sol.h_peak
            unit = "V/m" if col == 0 else "A/m"
            factor, label = unit_scale(top, unit)
            im = ax.imshow(
                np.zeros((t.size, z.size)), origin="lower", aspect="auto", interpolation="bilinear",
                cmap=CMAP_E if col == 0 else CMAP_H, vmin=0, vmax=top / factor,
                extent=(0, length * 1e3, lo * 1e3, hi * 1e3),
            )  # fmt: skip
            zz, tt = np.meshgrid(zq * 1e3, tq * 1e3)
            blank = np.full(zz.shape, np.nan)
            quiver = arrows(ax, zz, tt, blank, blank, top, length * 1e3 / 25 * 1.15, width=0.0045)
            ring = ax.scatter(zz, tt, s=0, facecolors="none", edgecolors=INK, linewidths=0.8, zorder=3)
            dot = ax.scatter(zz, tt, s=0, c=INK, linewidths=0, zorder=3)
            cross = ax.scatter(zz, tt, s=0, c=INK, marker="x", linewidths=0.8, zorder=3)
            style(ax, f"{'E' if col == 0 else 'H'} field. {title}",
                  "z (mm)" if row else None, ylabel if col == 0 else None)  # fmt: skip
            for side in ("top", "bottom"):  # the guide walls
                ax.spines[side].set(visible=True, color="#5c5c5c", linewidth=2.2)
            for side in ("left", "right"):
                ax.spines[side].set_visible(False)
            if row == 0:
                ax.tick_params(labelbottom=False)
            scale_bar(fig, im, ax, label)
            parts.append((im, quiver, ring, dot, cross, fld, q, row, top, factor))

    if sol.propagates:
        what = f"two guide wavelengths ({length * 1e3:.4g} mm) shown"
    else:
        what = f"cut off, decays {sol.gamma.real * NP_TO_DB:.4g} dB/m"
    fig.suptitle(f"{mode.tex} along the guide at {sim.freq / 1e9:.4g} GHz: {what}",
                 x=0.01, ha="left", fontsize=12, color=INK)  # fmt: skip
    fig.supxlabel("Arrows lie in the plane. A ringed dot points towards you, a ringed cross points away.", fontsize=9, color=MUTED)
    shape = np.exp(-sol.gamma * z)[None, :]
    shape_q = np.exp(-sol.gamma * zq)[None, :]

    def update(phase):
        spin = np.exp(1j * phase)
        for im, quiver, ring, dot, cross, fld, q, row, top, factor in parts:
            now = [(f[:, None] * shape * spin).real for f in fld]
            im.set_data(np.sqrt(sum(v**2 for v in now)) / factor)
            fx, fy, fz = [(f[:, None] * shape_q * spin).real for f in q]
            # viewed with z to the right: +y faces you in the top view, -x in the side view
            up, out = (fx, fy) if row == 0 else (fy, -fx)
            flat = np.hypot(fz, up)
            facing = np.abs(out) > flat
            strong = np.where(facing, np.abs(out), flat) > 0.05 * top
            show = strong & ~facing
            quiver.set_UVC(np.where(show, fz, np.nan), np.where(show, up, np.nan))
            size = np.where(strong & facing, np.abs(out) / top, 0).ravel()
            towards = out.ravel() > 0
            ring.set_sizes(70 * size)
            dot.set_sizes(np.where(towards, 11 * size, 0))
            cross.set_sizes(np.where(towards, 0, 22 * size))

    update(0.0)
    fig.moving = [a for part in parts for a in part[:5]]
    fig.moving += [ax.spines[side] for ax in axs.flat for side in ("top", "bottom")]
    return update


def draw_3d(fig, sim, mode):
    """E arrows through the volume and H arrows on one plane, over one guide wavelength."""
    sol, g = sim.solve(mode), sim.guide
    length = sol.length / 2 if sol.propagates else sol.length / 1.6
    ax = fig.add_subplot(projection="3d")
    x0, x1, y0, y1 = (v * 1e3 for v in g.extent)
    zl = length * 1e3
    w, h = x1 - x0, y1 - y0

    # plot axes are (z, x, y) so that the guide lies on its side
    if g.kind == "rect":
        for cx in (x0, x1):
            for cy in (y0, y1):
                ax.plot([0, zl], [cx, cx], [cy, cy], color="#8a8a8a", lw=1.2)
        for cz in (0, zl):
            ax.plot([cz] * 5, [x0, x1, x1, x0, x0], [y0, y0, y1, y1, y0], color="#8a8a8a", lw=1.6)
        ex, ey = g.arrow_points(6)
    else:
        phi = np.linspace(0, 2 * math.pi, 73)
        for cz in np.linspace(0, zl, 5):
            edge = cz in (0, zl)
            ax.plot(np.full(73, cz), x1 * np.cos(phi), x1 * np.sin(phi),
                    color="#8a8a8a" if edge else "#d0d0d0", lw=1.6 if edge else 0.8)  # fmt: skip
        for p in np.arange(8) * math.pi / 4:
            ax.plot([0, zl], [x1 * math.cos(p)] * 2, [x1 * math.sin(p)] * 2, color="#d0d0d0", lw=0.8)
        ex, ey = g.arrow_points(5)
    _, plane = cut_positions(sol)
    hx = g.extent[0] + (np.arange(7) + 0.5) / 7 * (g.extent[1] - g.extent[0])
    hy = np.full_like(hx, plane)
    x, y, z = (v * 1e3 for v in (np.array([g.extent[0], g.extent[1]]), plane, length))
    ax.plot([0, z, z, 0, 0], [x[0], x[0], x[1], x[1], x[0]], [y] * 5, color=ORANGE, lw=0.8, alpha=0.6)
    ax.plot_surface(np.array([[0, z], [0, z]]), np.array([[x[0]] * 2, [x[1]] * 2]), np.full((2, 2), y),
                    color=ORANGE, alpha=0.08, shade=False)  # fmt: skip

    sets = []  # colour, peak, positions, fields along z, decay along z
    for color, peak, px, py, nz, take in (
        (BLUE, sol.e_peak, ex, ey, 10, slice(0, 3)),
        (ORANGE, sol.h_peak, hx, hy, 16, slice(3, 6)),
    ):
        zq = (np.arange(nz) + 0.5) / nz * length
        full = (px.size, nz)
        spots = [np.broadcast_to(v, full) * 1e3 for v in (zq[None, :], px[:, None], py[:, None])]
        sets.append((color, peak, spots, sol.fields(px, py)[take], np.exp(-sol.gamma * zq)[None, :]))

    # draw to scale unless that would make the guide a needle or a coin
    stretch = float(np.clip(zl / max(w, h), 1.3, 2.6))
    box = np.array([stretch, w / max(w, h), h / max(w, h)])
    ax.set_box_aspect(box, zoom=0.95)
    per_unit = np.array([zl, w, h]) / box  # data units per unit of screen length
    reach = 0.24
    held = []

    def update(phase):
        while held:
            held.pop().remove()
        spin = np.exp(1j * phase)
        for color, peak, spots, f, decay in sets:
            vx, vy, vz = [(c[:, None] * decay * spin).real / peak for c in f]
            keep = np.sqrt(vx**2 + vy**2 + vz**2) > 0.12
            if not keep.any():
                continue
            d = np.array([vz[keep], vx[keep], vy[keep]]) * (per_unit * reach)[:, None]
            p = np.array([v[keep] for v in spots]) - d / 2
            held.append(ax.quiver(*p, *d, color=color, lw=1.5, arrow_length_ratio=0.35, clip_on=False))
            held[-1].set_in_layout(False)

    for artist in (*ax.lines, *ax.collections):
        artist.set_clip_on(False)  # the outline may reach past the axes rectangle
        artist.set_in_layout(False)
    update(0.0)
    ax.set(xlim=(0, zl), ylim=(x0, x1), zlim=(y0, y1))
    ax.set_xlabel("z (mm)", fontsize=9, color=MUTED, labelpad=8)
    ax.set_ylabel("x (mm)", fontsize=9, color=MUTED, labelpad=4)
    ax.set_zlabel("y (mm)", fontsize=9, color=MUTED, labelpad=0)
    ax.tick_params(colors=MUTED, labelsize=8)
    ax.locator_params(axis="z", nbins=4)
    ax.locator_params(axis="y", nbins=5)
    for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
        axis.pane.set_visible(False)
        axis.line.set_color(AXIS)
    ax.grid(False)
    ax.view_init(elev=22, azim=-62)
    for color, name in ((BLUE, "E field"), (ORANGE, f"H field, on plane y = {plane * 1e3:.4g} mm")):
        ax.plot([], [], [], color=color, lw=2, label=name)
    ax.legend(loc="upper right", frameon=False, fontsize=9.5, labelcolor=INK)
    span = "one guide wavelength" if sol.propagates else "evanescent decay"
    fig.suptitle(f"{mode.tex} in 3D at {sim.freq / 1e9:.4g} GHz, {span}",
                 x=0.01, ha="left", fontsize=12, color=INK)  # fmt: skip
    return update


def draw_walls(fig, sim, mode):
    """Surface current on the inside wall, unrolled flat."""
    sol, g = sim.solve(mode), sim.guide
    wx, wy, tx, ty, s, _ = g.wall(40)
    _, _, _, hx, hy, hz = sol.fields(wx, wy)
    around, along = hz, -(hx * tx + hy * ty)  # J = n x H with n pointing into the guide
    length = sol.length
    z = np.linspace(0, length, 161)
    perimeter = g.wall_labels()[0][-1]
    # sizes evaluated over a full cycle so that the colour scale stays fixed
    both, diff = np.abs(around) ** 2 + np.abs(along) ** 2, np.abs(around**2 + along**2)
    top = float(np.sqrt((both + diff) / 2).max())
    factor, label = unit_scale(top, "A/m")

    ax = fig.subplots()
    im = ax.imshow(
        np.zeros((s.size, z.size)), origin="lower", aspect="auto", cmap=CMAP_H, vmin=0, vmax=top / factor,
        interpolation="bilinear", extent=(0, length * 1e3, 0, perimeter * 1e3),
    )  # fmt: skip
    nz = 29
    zq = (np.arange(nz) + 0.5) / nz * length
    if g.kind == "rect":  # sample every wall evenly so that no arrow sits on a corner
        pick = np.concatenate([40 * k + np.arange(3, 40, 5 if span > 0.6 * max(g.a, g.b) else 9)
                               for k, span in enumerate((g.a, g.b, g.a, g.b))])  # fmt: skip
    else:
        pick = np.arange(4, s.size, 8)
    zz, ss = np.meshgrid(zq * 1e3, s[pick] * 1e3)
    blank = np.full(zz.shape, np.nan)
    quiver = arrows(ax, zz, ss, blank, blank, top, length * 1e3 / nz * 1.2, width=0.0024)
    edges, mids, names = g.wall_labels()
    folds = [ax.axhline(e * 1e3, color="#5c5c5c", lw=1.4) for e in edges[1:-1] if g.kind == "rect"]
    style(ax, None, "z (mm)")
    ax.set_yticks([m * 1e3 for m in mids], names)
    ax.tick_params(axis="y", length=0)
    ax.spines["left"].set_visible(False)
    scale_bar(fig, im, ax, f"Surface current ({label})")
    fig.suptitle(f"{mode.tex} wall current at {sim.freq / 1e9:.4g} GHz, wall unrolled flat",
                 x=0.01, ha="left", fontsize=12, color=INK)  # fmt: skip
    fig.supxlabel("A narrow slot along the arrows barely disturbs the mode. A slot across them radiates.",
                  fontsize=9, color=MUTED)  # fmt: skip
    ez, ezq = np.exp(-sol.gamma * z)[None, :], np.exp(-sol.gamma * zq)[None, :]

    def update(phase):
        spin = np.exp(1j * phase)
        im.set_data(np.hypot((around[:, None] * ez * spin).real, (along[:, None] * ez * spin).real) / factor)
        u, v = (along[pick, None] * ezq * spin).real, (around[pick, None] * ezq * spin).real
        weak = np.hypot(u, v) < 0.06 * top
        quiver.set_UVC(np.where(weak, np.nan, u), np.where(weak, np.nan, v))

    update(0.0)
    fig.moving = [im, *folds, quiver]
    return update


def _context_modes(sim, mode, count=6):
    """The lowest modes with distinct cutoffs, plus the selected one."""
    groups = []
    for md in sim.modes(40):
        if groups and abs(md.kc / groups[-1][0].kc - 1) < 1e-6:
            groups[-1].append(md)
        elif len(groups) < count:
            groups.append([md])
        else:
            break
    if not any(mode in grp for grp in groups):
        groups[-1] = [mode]
    return groups


def _end_labels(ax, x, items, log=False):
    """Name lines at their right-hand end, nudged apart with leader lines."""
    lo, hi = ax.get_ylim()
    to = (lambda v: math.log10(v)) if log else (lambda v: v)
    span = to(hi) - to(lo)
    pos = sorted(((to(yv) - to(lo)) / span, yv, text, bold) for yv, text, bold in items)
    gap, placed = 0.062, []
    for frac, *_ in pos:
        placed.append(max(frac, placed[-1] + gap) if placed else frac)
    over = max(0.0, placed[-1] - 1.0) if placed else 0.0
    placed = [p - over for p in placed]
    for i in range(len(placed) - 2, -1, -1):
        placed[i] = min(placed[i], placed[i + 1] - gap)
    for (frac, yv, text, bold), p in zip(pos, placed):
        ax.annotate(
            text, xy=(x, yv), xycoords="data", xytext=(1.035, p), textcoords="axes fraction",
            fontsize=8.5, va="center", color=INK if bold else MUTED, fontweight="bold" if bold else "normal",
            arrowprops=dict(arrowstyle="-", color=AXIS, lw=0.8, shrinkA=1, shrinkB=0), annotation_clip=False,
        )  # fmt: skip


def draw_dispersion(fig, sim, mode):
    """Dispersion, velocities, impedance and loss against frequency."""
    sol = sim.solve(mode)
    fc, f0 = sol.fc, sim.freq
    f_dom = sim.cutoff(sim.modes(1)[0])
    f_max = max(3 * f_dom, 1.25 * f0, 1.6 * fc)
    groups = _context_modes(sim, mode)
    axs = fig.subplots(2, 2)
    ghz = 1e9

    def names(grp):
        return " ".join(m.tex for m in grp[:3])

    ax = axs[0, 0]
    style(ax, "Dispersion", "Frequency (GHz)", "Phase constant β (rad/m)", grid=True)
    f = np.linspace(0, f_max, 400)
    ax.plot(f / ghz, 2 * math.pi * f / sim.v, color=MUTED, lw=1.5, ls=(0, (6, 4)))
    labels = [(2 * math.pi * f_max / sim.v, "Open fill", False)]
    for grp in groups:
        md, chosen = grp[0], mode in grp
        fcm = sim.cutoff(md)
        if fcm >= f_max:
            continue
        ff = fcm + (f_max - fcm) * np.linspace(0, 1, 300) ** 2
        beta = np.sqrt(np.maximum((2 * math.pi * ff / sim.v) ** 2 - md.kc**2, 0))
        ax.plot(ff / ghz, beta, color=BLUE if chosen else OTHER, lw=2.2 if chosen else 1.4, zorder=4 if chosen else 2)
        labels.append((beta[-1], names(grp), chosen))
    if sol.propagates:
        ax.plot(f0 / ghz, sol.beta, "o", ms=8, mfc=BLUE, mec="white", mew=2, zorder=6)
    ax.set(xlim=(0, f_max / ghz), ylim=(0, None))
    _end_labels(ax, f_max / ghz, labels)

    above = fc * (1 + 1e-5) + (f_max - fc) * np.linspace(0, 1, 500) ** 2.5
    root = np.sqrt(1 - (fc / above) ** 2)

    ax = axs[0, 1]
    style(ax, f"Wave speed, {mode.tex}", "Frequency (GHz)", "Speed / c", grid=True)
    rel = sim.v / C0
    ax.plot(above / ghz, rel / root, color=BLUE, lw=2, label="Phase velocity")
    ax.plot(above / ghz, rel * root, color=ORANGE, lw=2, label="Group velocity")
    ax.axhline(rel, color=MUTED, lw=1.5, ls=(0, (6, 4)))
    ax.set(xlim=(0, f_max / ghz), ylim=(0, 3.2 * rel))
    _end_labels(ax, f_max / ghz, [(rel / root[-1], "Phase", False), (rel, "Open fill", False), (rel * root[-1], "Group", False)])
    ax.legend(loc="upper right", frameon=False, fontsize=8.5, labelcolor=MUTED)

    ax = axs[1, 0]
    style(ax, f"Wave impedance, {mode.tex}", "Frequency (GHz)", "Impedance (Ω)", grid=True)
    z_line = sim.eta / root if mode.family == "TE" else sim.eta * root
    ax.plot(above / ghz, z_line, color=BLUE, lw=2)
    ax.axhline(sim.eta, color=MUTED, lw=1.5, ls=(0, (6, 4)))
    ax.set(xlim=(0, f_max / ghz), ylim=(0, 3.2 * sim.eta if mode.family == "TE" else 1.25 * sim.eta))
    _end_labels(ax, f_max / ghz, [(sim.eta, f"η = {sim.eta:.0f} Ω", False), (z_line[-1], mode.tex, True)])

    ax = axs[1, 1]
    style(ax, "Loss, wall plus dielectric", "Frequency (GHz)", "Loss (dB/m)", grid=True)
    curves = []
    for grp in groups:
        for md in grp:
            fcm = sim.cutoff(md)
            if fcm >= f_max / 1.01:
                continue
            ff = fcm * 1.01 + (f_max - fcm * 1.01) * np.linspace(0, 1, 300) ** 2
            total = (sim.alpha_wall(md, ff) + sim.gamma(md, ff).real) * NP_TO_DB
            curves.append((md, ff, total))
    if curves and all(np.nanmax(t) > 0 for *_, t in curves):
        for md, ff, total in curves:
            chosen = md == mode
            ax.plot(ff / ghz, total, color=BLUE if chosen else OTHER, lw=2.2 if chosen else 1.4, zorder=4 if chosen else 2)
        lows, ends = min(np.nanmin(t) for *_, t in curves), max(t[-1] for *_, t in curves)
        ax.set_yscale("log")
        ax.set(xlim=(0, f_max / ghz), ylim=(lows / 1.6, max(ends, lows * 4) * 4))
        ax.yaxis.set_major_locator(LogLocator(subs=(1, 2, 5)))
        ax.yaxis.set_major_formatter(lambda v, _: f"{v:g}")
        ax.yaxis.set_minor_locator(NullLocator())
        _end_labels(ax, f_max / ghz, [(t[-1], md.tex, md == mode) for md, _, t in curves], log=True)
        if sol.propagates:
            here = (sol.alpha_c + sol.alpha_d) * NP_TO_DB
            ax.plot(f0 / ghz, here, "o", ms=8, mfc=BLUE, mec="white", mew=2, zorder=6)
    else:
        ax.text(0.5, 0.5, "Lossless: perfect walls\nand loss-free filling", transform=ax.transAxes,
                ha="center", va="center", color=MUTED, fontsize=10)  # fmt: skip
        ax.set(xlim=(0, f_max / ghz), yticks=[])
    for ax in axs.flat:
        ax.axvline(f0 / ghz, color=MUTED, lw=1.2, ls=(0, (6, 4)), zorder=1)
    fig.suptitle(f"{mode.tex} against frequency. Vertical line: {f0 / ghz:.4g} GHz",
                 x=0.01, ha="left", fontsize=12, color=INK)  # fmt: skip

    def readout(event):
        if event.inaxes not in list(axs.flat) or not event.xdata or event.xdata <= 0:
            return None
        s = replace(sim, freq=event.xdata * ghz).solve(mode)
        if not s.propagates:
            return f"{event.xdata:.4g} GHz: {mode.name} cut off, decays {s.gamma.real * NP_TO_DB:.4g} dB/m"
        return (f"{event.xdata:.4g} GHz: β {s.beta:.4g} rad/m, vp {s.v_phase / C0:.4g} c, vg {s.v_group / C0:.4g} c, "
                f"Z {abs(s.z_wave):.4g} Ω, loss {(s.alpha_c + s.alpha_d) * NP_TO_DB:.4g} dB/m")  # fmt: skip

    fig.readout = readout
    return None


def draw_cutoffs(fig, sim, mode, count=18):
    """Each bar starts at a mode's cutoff and covers the band where it propagates."""
    modes = sim.modes(count)
    if mode not in modes:
        modes = modes[:-1] + [mode]
    fc = np.array([sim.cutoff(m) for m in modes]) / 1e9
    f0 = sim.freq / 1e9
    right = max(fc.max() * 1.12, f0 * 1.12)
    ax = fig.subplots()
    style(ax, None, "Frequency (GHz)")
    rows = np.arange(len(modes))
    for fam, color in (("TE", BLUE), ("TM", ORANGE)):
        sel = np.array([m.family == fam for m in modes])
        if sel.any():
            ax.barh(rows[sel], right - fc[sel], left=fc[sel], height=0.56, color=color, label=fam)
    for r, m, v in zip(rows, modes, fc):
        chosen = m == mode
        ax.text(v - right * 0.007, r, f"{v:.4g}", ha="right", va="center", fontsize=8.5,
                color=INK if chosen else MUTED, fontweight="bold" if chosen else "normal",
                bbox=dict(fc="white", ec="none", pad=1), zorder=4)  # fmt: skip
    ax.axvline(f0, color=INK, lw=1.5, ls=(0, (6, 4)))
    ax.text(f0, -1.0, f"operating at {f0:.4g} GHz", ha="center", va="center", fontsize=9, color=INK,
            bbox=dict(fc="white", ec="none", pad=1.5))  # fmt: skip
    ax.set_yticks(rows, [m.tex for m in modes])
    for lab, m in zip(ax.get_yticklabels(), modes):
        lab.set(color=INK if m == mode else MUTED, fontsize=11 if m == mode else 9.5)
    ax.set(xlim=(0, right), ylim=(len(modes) - 0.4, -1.6))
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    ax.legend(loc="lower right", bbox_to_anchor=(1, 1), ncols=2, frameon=False, fontsize=9.5, labelcolor=INK)
    first, nxt, f1, f2 = sim.single_mode_band()
    fig.suptitle(
        f"Where each mode propagates. Only {first.tex} from {f1 / 1e9:.4g} to {f2 / 1e9:.4g} GHz",
        x=0.01, ha="left", fontsize=12, color=INK,
    )  # fmt: skip

    def pick(event):
        if event.inaxes is ax and event.ydata is not None and 0 <= round(event.ydata) < len(modes):
            return modes[round(event.ydata)]
        return None

    fig.pick_mode = pick
    return None


def draw_gallery(fig, sim, mode, count=12):
    """Transverse E pattern of the lowest modes."""
    modes = sim.modes(count)
    if mode not in modes:
        modes = modes[:-1] + [mode]
    g = sim.guide
    axs = fig.subplots(*((4, 3) if g.kind == "rect" and g.a > 1.6 * g.b else (3, 4)))
    px, py = g.arrow_points(9)
    spacing = np.diff(np.unique(np.round(px * 1e3, 6))).min()
    owner = {}
    for ax, md in zip(axs.flat, modes):
        sol = sim.solve(md)
        x, y, ok, f = sol.section(81)
        q = sol.fields(px, py)
        pe, _ = sol.snapshot_phase()
        mag = np.hypot(np.abs(f[0]), np.abs(f[1]))
        top = mag[ok].max()
        clip = frame_section(ax, g, axis_labels=False)
        section_image(ax, g, x, y, mag, clip, CMAP_E, 0, top)
        arrows(ax, px * 1e3, py * 1e3, (q[0] * pe).real, (q[1] * pe).real, top, spacing * 1.05, width=0.008)
        ax.set(xticks=[], yticks=[])
        state = "" if sol.propagates else ", cut off"
        ax.set_title(f"{md.tex}  {sol.fc / 1e9:.4g} GHz{state}", fontsize=9.5, loc="left",
                     color=INK if md == mode or sol.propagates else MUTED)  # fmt: skip
        if md == mode:
            ax.add_patch(g.patch(fill=False, ec=BLUE, lw=3.4, zorder=6))
        owner[ax] = md
    fig.suptitle(f"Transverse E field of the lowest modes, each on its own scale. State at {sim.freq / 1e9:.4g} GHz",
                 x=0.01, ha="left", fontsize=12, color=INK)  # fmt: skip
    fig.pick_mode = lambda event: owner.get(event.inaxes)
    return None


VIEWS = [
    ("Fields", "fields", draw_fields),
    ("Propagation", "propagation", draw_propagation),
    ("3D", "3d", draw_3d),
    ("Wall currents", "wall_currents", draw_walls),
    ("Dispersion and loss", "dispersion", draw_dispersion),
    ("Cutoff chart", "cutoffs", draw_cutoffs),
    ("Mode gallery", "gallery", draw_gallery),
]


def make_figure(draw, sim, mode, size=(11.5, 7.2), dpi=130):
    """Build one view as a stand-alone Figure (works in notebooks and scripts)."""
    fig = Figure(figsize=size, dpi=dpi, facecolor="white", layout="constrained")
    fig.get_layout_engine().set(w_pad=0.1, h_pad=0.1, wspace=0.03, hspace=0.05)
    update = draw(fig, sim, mode)
    return fig, update


# ----------------------------------------------------------------------------
# Export
# ----------------------------------------------------------------------------


def report_text(sim, mode):
    sol = sim.solve(mode)
    lines = [sim.guide.describe(), sol.headline()]
    for section, rows in sol.report():
        lines += ["", section]
        lines += [f"  {label:<32}{value}" for label, value in rows]
    return "\n".join(lines)


def write_mode_csv(path, sim, count=60):
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        out = csv.writer(fh)
        out.writerow(MODE_COLUMNS)
        out.writerows(mode_rows(sim, sim.modes(count)))


def export_all(folder, sim, mode):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for _, slug, draw in VIEWS:
        fig, _ = make_figure(draw, sim, mode)
        fig.savefig(folder / f"{mode.name.replace(',', '-')}_{slug}.png")
    write_mode_csv(folder / "modes.csv", sim)
    (folder / "report.txt").write_text(report_text(sim, mode) + "\n", encoding="utf-8")
    return folder


def export_animation(path, sim, mode, draw=draw_propagation, frames=30, fps=15):
    from matplotlib.animation import FuncAnimation, PillowWriter

    fig, update = make_figure(draw, sim, mode, size=(11, 6.2), dpi=90)
    anim = FuncAnimation(fig, lambda k: update(2 * math.pi * k / frames) or (), frames=frames)
    anim.save(path, writer=PillowWriter(fps=fps))


# ----------------------------------------------------------------------------
# Interactive app
# ----------------------------------------------------------------------------


def run_app(sim, mode):
    try:
        from PySide6 import QtCore, QtGui, QtWidgets as W
    except ImportError:
        sys.exit("The interactive app needs PySide6:  pip install PySide6\n"
                 "Without it you can still use --report, --export, --animate and --verify.")  # fmt: skip
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT

    class Toolbar(NavigationToolbar2QT):
        def save_figure(self, *args):
            moving = self.canvas.figure.moving  # savefig skips artists marked as animated
            for artist in moving:
                artist.set_animated(False)
            try:
                return super().save_figure(*args)
            finally:
                for artist in moving:
                    artist.set_animated(True)

    class View(W.QWidget):
        """One tab: a canvas, its toolbar, and the drawing function behind it."""

        def __init__(self, app, draw):
            super().__init__()
            self.app, self.draw_view, self.update_phase, self.stale = app, draw, None, True
            self.backdrop = None  # everything except fig.moving, so frames redraw quickly
            self.fig = Figure(facecolor="white", dpi=88)
            self.canvas = FigureCanvasQTAgg(self.fig)
            self.canvas.setMinimumSize(620, 460)
            self.bar = Toolbar(self.canvas, self, coordinates=False)
            self.bar.setIconSize(QtCore.QSize(18, 18))
            box = W.QVBoxLayout(self)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(0)
            box.addWidget(self.canvas, 1)
            box.addWidget(self.bar)
            self.canvas.mpl_connect("button_press_event", self.clicked)
            self.canvas.mpl_connect("motion_notify_event", self.moved)
            self.canvas.mpl_connect("resize_event", lambda _: self.arrange())
            self.canvas.mpl_connect("draw_event", self.drawn)

        def rebuild(self):
            view = None
            if self.fig.axes and hasattr(self.fig.axes[0], "elev"):  # keep the 3D camera
                view = self.fig.axes[0].elev, self.fig.axes[0].azim
            self.fig.clear()
            self.fig.pick_mode = self.fig.readout = None
            self.fig.moving = []
            self.update_phase = self.draw_view(self.fig, self.app.sim, self.app.mode)
            if view:
                self.fig.axes[0].view_init(*view)
            if self.update_phase:
                self.update_phase(self.app.phase)
            for artist in self.fig.moving:
                artist.set_animated(True)
            self.stale = False
            self.bar.update()
            self.arrange()
            self.canvas.draw_idle()

        def arrange(self):
            """Lay out once per rebuild or resize, not on every animation frame."""
            self.backdrop = None
            if not self.fig.axes:
                return
            self.fig.set_layout_engine("constrained", w_pad=0.1, h_pad=0.1, wspace=0.03, hspace=0.05)
            self.fig.draw_without_rendering()
            self.fig.set_layout_engine("none")

        def drawn(self, _event):
            if self.fig.axes and self.fig.moving:
                self.backdrop = self.canvas.copy_from_bbox(self.fig.bbox)
                for artist in self.fig.moving:
                    self.fig.draw_artist(artist)

        def show_phase(self, phase):
            self.update_phase(phase)
            if self.backdrop is None:
                self.canvas.draw_idle()
                return
            self.canvas.restore_region(self.backdrop)
            for artist in self.fig.moving:
                self.fig.draw_artist(artist)
            self.canvas.blit(self.fig.bbox)

        def clicked(self, event):
            if self.fig.pick_mode and not self.bar.mode:
                found = self.fig.pick_mode(event)
                if found:
                    self.app.set_mode(found)

        def moved(self, event):
            text = ""
            if self.fig.readout:
                text = self.fig.readout(event) or ""
            elif self.fig.pick_mode:
                found = self.fig.pick_mode(event)
                text = f"Click to select {found.name}" if found else ""
            elif self.draw_view is draw_fields and event.inaxes and event.xdata is not None:
                text = self.app.field_at(event.xdata / 1e3, event.ydata / 1e3)
            elif self.draw_view is draw_3d:
                text = "Drag to rotate, right-drag to zoom"
            self.app.statusBar().showMessage(text)

    class App(W.QMainWindow):
        def __init__(self, sim, mode):
            super().__init__()
            self.sim, self.mode, self.phase, self.loading = sim, mode, 0.0, True
            self.setWindowTitle("Waveguide mode simulator")
            self.resize(1420, 860)

            self.tabs = W.QTabWidget()
            self.tabs.setDocumentMode(True)
            self.views = [View(self, draw) for *_, draw in VIEWS]
            for (title, *_), view in zip(VIEWS, self.views):
                self.tabs.addTab(view, title)
            self.table = W.QTableWidget()
            self.table.setColumnCount(len(MODE_COLUMNS))
            self.table.setHorizontalHeaderLabels(MODE_COLUMNS)
            self.table.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers)
            self.table.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
            self.table.setSelectionMode(W.QAbstractItemView.SelectionMode.SingleSelection)
            self.table.verticalHeader().hide()
            self.table.setAlternatingRowColors(True)
            self.table.cellClicked.connect(lambda r, _: self.set_mode(self.listed[r]))
            self.tabs.addTab(self.table, "Mode table")
            self.tabs.currentChanged.connect(lambda _: self.show_current())

            centre = W.QWidget()
            col = W.QVBoxLayout(centre)
            col.setContentsMargins(0, 0, 0, 0)
            col.addWidget(self.tabs, 1)
            col.addLayout(self.build_player())
            split = W.QSplitter()
            split.addWidget(self.build_controls())
            split.addWidget(centre)
            split.addWidget(self.build_readout())
            split.setStretchFactor(1, 1)
            split.setSizes([270, 850, 300])
            self.setCentralWidget(split)

            self.timer = QtCore.QTimer(self, interval=40)
            self.timer.timeout.connect(self.tick)
            self.pending = QtCore.QTimer(self, singleShot=True, interval=60)
            self.pending.timeout.connect(self.apply)
            self.load_controls()
            self.loading = False
            self.apply()

        # --- building the window ---
        def spin(self, low, high, digits, suffix="", step=None):
            box = W.QDoubleSpinBox()
            box.setRange(low, high)
            box.setDecimals(digits)
            box.setSuffix(suffix)
            box.setKeyboardTracking(False)
            if step:
                box.setSingleStep(step)
            else:
                box.setStepType(W.QAbstractSpinBox.StepType.AdaptiveDecimalStepType)
            box.valueChanged.connect(self.changed)
            return box

        def build_controls(self):
            panel = W.QWidget()
            col = W.QVBoxLayout(panel)
            col.setContentsMargins(12, 12, 8, 12)

            def group(title, rows):
                box = W.QGroupBox(title)
                form = W.QFormLayout(box)
                form.setFieldGrowthPolicy(W.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
                for label, widget in rows:
                    form.addRow(label, widget) if label else form.addRow(widget)
                col.addWidget(box)
                return form

            self.shape = W.QComboBox()
            self.shape.addItems(["Rectangular", "Circular"])
            self.shape.currentIndexChanged.connect(self.shape_changed)
            self.preset = W.QComboBox()
            self.preset.addItems(["Custom size", *RECT_PRESETS])
            self.preset.activated.connect(self.preset_changed)
            self.width = self.spin(0.05, 5000, 4, " mm")
            self.height = self.spin(0.05, 5000, 4, " mm")
            self.radius = self.spin(0.05, 5000, 4, " mm")
            self.form = group("Guide", [
                ("Shape", self.shape), ("Standard", self.preset), ("Width a", self.width),
                ("Height b", self.height), ("Radius a", self.radius),
            ])  # fmt: skip

            self.mode_box = W.QComboBox()
            self.mode_box.setEditable(True)
            self.mode_box.setInsertPolicy(W.QComboBox.InsertPolicy.NoInsert)
            self.mode_box.setCompleter(None)  # completion would append the cutoff to typed names
            self.mode_box.setToolTip("Pick from the list or type any mode, such as TE32")
            self.mode_box.activated.connect(lambda i: self.set_mode(self.listed[i]))
            self.mode_box.lineEdit().returnPressed.connect(self.mode_typed)
            self.polar = W.QComboBox()
            self.polar.addItems(["cos nφ", "sin nφ"])
            self.polar.currentIndexChanged.connect(self.changed)
            self.freq = self.spin(0.001, 3000, 4, " GHz")
            self.slider = W.QSlider(QtCore.Qt.Orientation.Horizontal)
            self.slider.setRange(0, 1000)
            self.slider.valueChanged.connect(self.slid)
            self.form2 = group("Mode and drive", [
                ("Mode", self.mode_box), ("Pattern", self.polar), ("Frequency", self.freq), ("", self.slider),
            ])  # fmt: skip
            self.power = self.spin(1e-6, 1e9, 3, " W")
            self.form2.addRow("Power", self.power)
            self.ebreak = self.spin(0.01, 1000, 2, " MV/m")
            self.ebreak.setToolTip("Dry air at sea level breaks down near 3 MV/m")
            self.form2.addRow("Breakdown", self.ebreak)

            self.fill = W.QComboBox()
            self.fill.addItems(["Custom", *FILLS])
            self.fill.activated.connect(self.fill_changed)
            self.eps = self.spin(1, 1000, 3, step=0.1)
            self.mu = self.spin(0.1, 1000, 3, step=0.1)
            self.tan = self.spin(0, 1, 5, step=1e-4)
            self.wall = W.QComboBox()
            self.wall.addItems(["Custom", *WALLS])
            self.wall.activated.connect(self.wall_changed)
            self.sigma = self.spin(1e-3, 1000, 3, " MS/m")
            group("Materials", [
                ("Filling", self.fill), ("Permittivity εr", self.eps), ("Permeability µr", self.mu),
                ("Loss tangent", self.tan), ("Wall", self.wall), ("Conductivity", self.sigma),
            ])  # fmt: skip

            save = W.QPushButton("Export figures and data…")
            save.clicked.connect(self.export)
            col.addWidget(save)
            col.addStretch(1)
            scroll = W.QScrollArea()
            scroll.setWidget(panel)
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(W.QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setMinimumWidth(276)
            return scroll

        def build_player(self):
            row = W.QHBoxLayout()
            row.setContentsMargins(10, 0, 10, 8)
            self.play = W.QPushButton("Play")
            self.play.setCheckable(True)
            self.play.toggled.connect(self.toggle)
            self.play.setShortcut("Space")
            self.phase_slider = W.QSlider(QtCore.Qt.Orientation.Horizontal)
            self.phase_slider.setRange(0, 359)
            self.phase_slider.valueChanged.connect(self.phase_moved)
            self.phase_text = W.QLabel("Phase 0°")
            self.phase_text.setMinimumWidth(80)
            for w in (self.play, self.phase_slider, self.phase_text):
                row.addWidget(w)
            return row

        def build_readout(self):
            self.info = W.QTextBrowser()
            self.info.setFrameShape(W.QFrame.Shape.NoFrame)
            self.info.setMinimumWidth(280)
            return self.info

        # --- controls to simulation ---
        def load_controls(self):
            g, s = self.sim.guide, self.sim
            rect = g.kind == "rect"
            self.shape.setCurrentIndex(0 if rect else 1)
            self.width.setValue(g.a * 1e3 if rect else 22.86)
            self.height.setValue(g.b * 1e3 if rect else 10.16)
            self.radius.setValue(11.91 if rect else g.a * 1e3)
            self.freq.setValue(s.freq / 1e9)
            self.power.setValue(s.power)
            self.ebreak.setValue(s.e_break / 1e6)
            self.eps.setValue(s.eps_r)
            self.mu.setValue(s.mu_r)
            self.tan.setValue(s.tan_d)
            self.sigma.setValue(min(s.sigma, 1e9) / 1e6)
            self.perfect = math.isinf(s.sigma)
            self.polar.setCurrentIndex(1 if s.rot else 0)
            self.match_presets()

        def match_presets(self):
            """Show the preset name whenever the numbers happen to match one."""
            size = next((k for k, v in RECT_PRESETS.items()
                         if abs(v[0] - self.width.value()) + abs(v[1] - self.height.value()) < 1e-3), "Custom size")  # fmt: skip
            self.preset.setCurrentText(size)
            fill = next((k for k, v in FILLS.items()
                         if abs(v[0] - self.eps.value()) + abs(v[1] - self.tan.value()) < 1e-6
                         and self.mu.value() == 1), "Custom")  # fmt: skip
            self.fill.setCurrentText(fill)
            wall = "Perfect conductor" if self.perfect else next(
                (k for k, v in WALLS.items() if abs(v / 1e6 - self.sigma.value()) < 1e-3), "Custom")  # fmt: skip
            self.wall.setCurrentText(wall)

        def changed(self, *_):
            if self.sender() is self.sigma:
                self.perfect = False
            if not self.loading:
                self.pending.start()

        def shape_changed(self, *_):
            if self.loading:
                return
            rect = self.shape.currentIndex() == 0
            guide = RectGuide(self.width.value() / 1e3, self.height.value() / 1e3) if rect else CircGuide(self.radius.value() / 1e3)
            self.mode = guide.modes(1)[0]
            self.recentre(guide)
            self.pending.start()

        def recentre(self, guide):
            """Move the frequency to the middle of the new guide's single-mode band."""
            _, _, f1, f2 = replace(self.sim, guide=guide).single_mode_band()
            self.freq.setValue((f1 + f2) / 2e9 if f2 / f1 < 2.2 else 1.5 * f1 / 1e9)

        def preset_changed(self, *_):
            if self.preset.currentText() in RECT_PRESETS:
                a, b, lo, hi = RECT_PRESETS[self.preset.currentText()]
                self.width.setValue(a)
                self.height.setValue(b)
                self.freq.setValue((lo + hi) / 2 / math.sqrt(self.eps.value() * self.mu.value()))

        def fill_changed(self, *_):
            if self.fill.currentText() in FILLS:
                eps, tan = FILLS[self.fill.currentText()]
                self.eps.setValue(eps)
                self.mu.setValue(1.0)
                self.tan.setValue(tan)

        def wall_changed(self, *_):
            sigma = WALLS.get(self.wall.currentText())
            if sigma is None:
                return
            if math.isfinite(sigma):
                self.sigma.setValue(sigma / 1e6)
            self.perfect = math.isinf(sigma)
            self.pending.start()

        def slid(self, value):
            if not self.loading:
                lo, hi = self.slider_range
                self.freq.setValue((lo + (hi - lo) * value / 1000) / 1e9)

        def mode_typed(self):
            typed = re.sub(r"\s+[\d.e+-]+\s*GHz$", "", self.mode_box.currentText())
            try:
                self.set_mode(self.sim.guide.parse(typed))
            except ValueError as err:
                self.statusBar().showMessage(str(err), 6000)
                self.refresh_mode_box()

        def set_mode(self, mode):
            self.mode = mode
            self.apply()

        def apply(self):
            """Read the controls, solve, and refresh whatever is on screen."""
            self.pending.stop()
            rect = self.shape.currentIndex() == 0
            guide = RectGuide(self.width.value() / 1e3, self.height.value() / 1e3) if rect else CircGuide(self.radius.value() / 1e3)
            self.mode = guide.mode(self.mode.family, self.mode.i, self.mode.j)
            turn = math.pi / (2 * self.mode.i) if not rect and self.mode.i and self.polar.currentIndex() else 0.0
            self.sim = Simulation(
                guide, self.freq.value() * 1e9, self.eps.value(), self.mu.value(), self.tan.value(),
                math.inf if self.perfect else self.sigma.value() * 1e6, self.power.value(),
                self.ebreak.value() * 1e6, turn,
            )  # fmt: skip
            self.loading = True
            self.match_presets()
            for w, show in ((self.preset, rect), (self.width, rect), (self.height, rect), (self.radius, not rect)):
                self.form.setRowVisible(w, show)
            self.form2.setRowVisible(self.polar, not rect and self.mode.i > 0)
            self.sigma.setEnabled(not self.perfect)
            f1 = self.sim.cutoff(self.sim.modes(1)[0])
            self.slider_range = lo, hi = 0.5 * f1, 4 * f1
            self.slider.setValue(round((self.sim.freq - lo) / (hi - lo) * 1000))
            self.listed = self.sim.modes(60)
            if self.mode not in self.listed:
                self.listed.append(self.mode)
            self.refresh_mode_box()
            self.loading = False
            for v in self.views:
                v.stale = True
            self.table_stale = True
            self.show_info()
            self.show_current()

        def refresh_mode_box(self):
            self.mode_box.blockSignals(True)
            self.mode_box.clear()
            self.mode_box.addItems([f"{m.name}   {self.sim.cutoff(m) / 1e9:.4g} GHz" for m in self.listed])
            self.mode_box.setCurrentIndex(self.listed.index(self.mode))
            self.mode_box.blockSignals(False)

        # --- output ---
        def show_current(self):
            page = self.tabs.currentWidget()
            if page is self.table:
                if self.table_stale:
                    self.fill_table()
            elif page.stale:
                page.rebuild()
            elif page.update_phase:
                page.show_phase(self.phase)
            moving = page is not self.table and page.update_phase is not None
            self.play.setEnabled(moving)
            self.phase_slider.setEnabled(moving)

        def fill_table(self):
            rows = mode_rows(self.sim, self.listed)
            self.table.setRowCount(len(rows))
            for r, row in enumerate(rows):
                for c, text in enumerate(row):
                    cell = W.QTableWidgetItem(text)
                    if 0 < c < 8 and c != 3:
                        cell.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
                    if row[3] == "cut off":
                        cell.setForeground(QtGui.QColor(MUTED))
                    self.table.setItem(r, c, cell)
            self.table.resizeColumnsToContents()
            self.table.selectRow(self.listed.index(self.mode))
            self.table_stale = False

        def show_info(self):
            sol = self.sim.solve(self.mode)
            mark = "●" if sol.propagates else "○"
            html = [f"<p style='font-size:15px; margin:10px 0 2px'><b>{mark} {sol.headline()}</b></p>",
                    f"<p style='color:{MUTED}; margin:0 0 6px'>{self.sim.guide.describe()}</p><table width='100%'>"]  # fmt: skip
            for section, rows in sol.report():
                html.append(f"<tr><td colspan='2' style='padding-top:10px'><b>{section}</b></td></tr>")
                for label, value in rows:
                    html.append(f"<tr><td style='color:{MUTED}; padding:2px 8px 2px 0'>{label}</td><td align='right'>{value}</td></tr>")
            html.append("</table>")
            place = self.info.verticalScrollBar().value()
            self.info.setHtml("".join(html))
            self.info.verticalScrollBar().setValue(place)

        def field_at(self, x, y):
            if self.sim.guide.kind == "rect":
                inside = 0 <= x <= self.sim.guide.a and 0 <= y <= self.sim.guide.b
            else:
                inside = bool(self.sim.guide.inside(x, y))
            if not inside:
                return ""
            f = [abs(complex(v)) for v in self.sim.solve(self.mode).fields(x, y)]
            parts = [f"{n} {eng(v, u, 3)}" for n, v, u in zip(("Ex", "Ey", "Ez", "Hx", "Hy", "Hz"), f, ["V/m"] * 3 + ["A/m"] * 3)]
            return f"x {x * 1e3:.3g} mm, y {y * 1e3:.3g} mm:   " + "   ".join(parts)

        # --- animation ---
        def toggle(self, on):
            self.play.setText("Pause" if on else "Play")
            self.play.setShortcut("Space")  # setText clears it
            self.timer.start() if on else self.timer.stop()

        def tick(self):
            if self.play.isEnabled():
                self.phase_slider.setValue((self.phase_slider.value() + 6) % 360)

        def phase_moved(self, degrees):
            self.phase = math.radians(degrees)
            self.phase_text.setText(f"Phase {degrees}°")
            self.show_current()

        def export(self):
            folder = W.QFileDialog.getExistingDirectory(self, "Choose a folder for the figures and data")
            if folder:
                W.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
                try:
                    export_all(folder, self.sim, self.mode)
                    self.statusBar().showMessage(f"Saved {len(VIEWS)} figures, modes.csv and report.txt to {folder}", 8000)
                except OSError as err:
                    W.QMessageBox.warning(self, "Could not export", str(err))
                finally:
                    W.QApplication.restoreOverrideCursor()

    qt = W.QApplication.instance() or W.QApplication(sys.argv[:1])
    qt.setStyle("Fusion")
    pal = QtGui.QPalette()  # fixed light palette, to match the white plots
    roles = QtGui.QPalette.ColorRole
    for role, color in (
        (roles.Window, "#f9f9f9"), (roles.WindowText, INK), (roles.Base, "#ffffff"), (roles.AlternateBase, "#f6f6f6"),
        (roles.Text, INK), (roles.Button, "#f3f3f3"), (roles.ButtonText, INK), (roles.Highlight, BLUE),
        (roles.HighlightedText, "#ffffff"), (roles.ToolTipBase, "#ffffff"), (roles.ToolTipText, INK),
        (roles.PlaceholderText, MUTED),
    ):  # fmt: skip
        pal.setColor(role, QtGui.QColor(color))
    for role in (roles.Text, roles.ButtonText, roles.WindowText):
        pal.setColor(QtGui.QPalette.ColorGroup.Disabled, role, QtGui.QColor("#a5a5a5"))
    qt.setPalette(pal)
    window = App(sim, mode)
    window.show()
    return qt, window


# ----------------------------------------------------------------------------
# Command line
# ----------------------------------------------------------------------------


def main(argv=None):
    ap = argparse.ArgumentParser(description="Waveguide mode simulator (rectangular and circular).")
    ap.add_argument("--guide", choices=["rect", "circ"], default="rect")
    ap.add_argument("--a", type=float, default=22.86, help="rectangular width, mm (default: WR-90)")
    ap.add_argument("--b", type=float, default=10.16, help="rectangular height, mm")
    ap.add_argument("--radius", type=float, default=11.91, help="circular radius, mm")
    ap.add_argument("--mode", help="such as TE10 or TM11 (default: the dominant mode)")
    ap.add_argument("--freq", type=float, help="GHz (default: 1.5 x the mode's cutoff)")
    ap.add_argument("--eps-r", type=float, default=1.0, help="relative permittivity of the filling")
    ap.add_argument("--mu-r", type=float, default=1.0, help="relative permeability of the filling")
    ap.add_argument("--tan-d", type=float, default=0.0, help="loss tangent of the filling")
    ap.add_argument("--sigma", type=float, default=WALLS["Copper"], help="wall conductivity, S/m ('inf' for perfect)")
    ap.add_argument("--power", type=float, default=1.0, help="power carried by the mode, W")
    ap.add_argument("--report", action="store_true", help="print every number and exit")
    ap.add_argument("--export", metavar="FOLDER", help="save all figures, a mode CSV and a report")
    ap.add_argument("--animate", metavar="FILE.gif", help="save the travelling wave as a GIF")
    ap.add_argument("--verify", action="store_true", help="compare cutoffs with a finite-element solution")
    args = ap.parse_args(argv)

    for name in ("a", "b", "radius", "eps_r", "mu_r", "sigma", "power"):
        if not getattr(args, name) > 0:
            ap.error(f"--{name.replace('_', '-')} must be greater than zero")
    if args.freq is not None and not args.freq > 0:
        ap.error("--freq must be greater than zero")
    if args.tan_d < 0:
        ap.error("--tan-d cannot be negative")
    guide = RectGuide(args.a / 1e3, args.b / 1e3) if args.guide == "rect" else CircGuide(args.radius / 1e3)
    try:
        mode = guide.parse(args.mode) if args.mode else guide.modes(1)[0]
    except ValueError as err:
        ap.error(str(err))
    sim = Simulation(guide, 1e9, args.eps_r, args.mu_r, args.tan_d, args.sigma, args.power)
    sim = replace(sim, freq=args.freq * 1e9 if args.freq else 1.5 * sim.cutoff(mode))

    if args.report:
        print(report_text(sim, mode))
    if args.verify:
        verify(sim)
    if args.export:
        print(f"Saved to {export_all(args.export, sim, mode)}")
    if args.animate:
        export_animation(args.animate, sim, mode)
        print(f"Saved {args.animate}")
    if not (args.report or args.verify or args.export or args.animate):
        qt, _window = run_app(sim, mode)
        sys.exit(qt.exec())


if __name__ == "__main__":
    main()
