"""
reflectarray.py - design and analysis of printed reflectarrays.

A flat surface of printed elements reflects the spherical wave of a feed into one or several beams.  Every element gets
the size whose reflection phase makes up for the path from the feed:

    phase(i) = k (R_i - r_i . r0) + reference          R_i: feed to element, r0: direction of the beam

This is the formula of the MATLAB program reflectarray_gui_v5.m, and with the same inputs the element sizes are the same.
Added: element data from the built-in solver (unit_cell.py), gain, losses and patterns, several beams, bandwidth, best
feed distance, etching errors.

Lengths in mm, frequencies in GHz, angles in degrees.  z points away from the surface; the feed is at z > 0.  A direction
(theta, phi) is measured from +z and, in the plane of the surface, from +x.  Time factor exp(+j w t).
"""
from __future__ import annotations

import dataclasses
import json
import math
import os
from typing import Callable, List, Optional, Sequence, Tuple

import numpy as np

from unit_cell import C0, ELEMENTS, ETA0, RATIO, Layer, UnitCell, adaptive_sizes, size_range

POLARISATIONS = ("x", "y", "RHCP", "LHCP")
SHAPES = ("circle", "rectangle")
FEED_MODELS = ("cos^q exponent q", "gain (dBi)", "edge taper (dB)")


class DesignError(ValueError):
    """An input that cannot work, with a message for the user"""


def wrap(deg):
    """Angle in -180 ... 180 (180 stays 180, as the end of a phase curve)"""
    d = np.asarray(deg, float)
    w = (d + 180.0) % 360.0 - 180.0
    return np.where((w == -180.0) & (d > 0), 180.0, w)


# --------------------------------------------------------------------------- #
# element data: reflection against size
# --------------------------------------------------------------------------- #
class ElementData:
    """Reflection of the element for a list of sizes (increasing).

    phase  unwrapped, degrees; amp  magnitude (1 = no loss)
    s      optional, for oblique incidence: complex array [size, theta, plane (phi = 0, 45), wave (TM, TE)] of the ratio
           reflected / incident tangential field, for the angles `thetas`"""

    def __init__(self, sizes, phase_deg, amp=None, source: str = "", thetas=None, s=None):
        self.sizes = np.asarray(sizes, float); self.phase = np.asarray(phase_deg, float)
        self.amp = np.ones_like(self.sizes) if amp is None else np.asarray(amp, float)
        self.source, self.thetas, self.s = source, thetas, s
        if len(self.sizes) < 2 or np.any(np.diff(self.sizes) <= 0):
            raise DesignError("the element data need at least two different sizes")

    # -- sources
    @classmethod
    def from_file(cls, path: str) -> "ElementData":
        """Text file with one line per size: reflection phase (deg), size (mm) and, optionally, loss (dB).
        Commas, semicolons, tabs and spaces separate; lines that are not numbers are skipped."""
        rows = []
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    v = [float(q) for q in line.replace(",", " ").replace(";", " ").split()]
                except ValueError:
                    continue
                if len(v) >= 2 and all(math.isfinite(q) for q in v[:3]):
                    rows.append(v)
        if len(rows) < 2:
            raise DesignError(f"{os.path.basename(path)}: no element data found. Expected at least two lines with phase (deg) and size (mm)")
        rows.sort(key=lambda v: v[1])
        size = np.array([v[1] for v in rows]); phase = np.array([v[0] for v in rows])
        keep = np.r_[True, np.diff(size) > 0]                                 # the same size twice: the first one counts
        if size[0] < 0:
            raise DesignError(f"{os.path.basename(path)}: the sizes in the second column have to be 0 or more")
        amp = 10 ** (-np.abs(np.array([v[2] if len(v) > 2 else 0.0 for v in rows])) / 20)
        # a jump of more than 180 deg between neighbours that comes from wrapping is undone; coarse tables that fall steadily stay as they are
        p, a_ = phase[keep], amp[keep]
        if np.any(np.diff(p) > 180) or np.any(np.diff(p) < -300):
            p = np.degrees(np.unwrap(np.radians(p)))
        return cls(size[keep], p, a_, os.path.basename(path))

    @classmethod
    def from_cell(cls, cell: UnitCell, lo: float, hi: float, f_ghz: float, theta_max: float = 0.0, progress: Optional[Callable] = None) -> "ElementData":
        """From the solver.  theta_max > 0: also for oblique incidence up to that angle"""
        say = progress or (lambda s: None)
        sizes, r = adaptive_sizes(cell, lo, hi, f_ghz, progress=lambda i, n: say(f"element: {i} sizes"))
        d = cls(sizes, np.degrees(np.unwrap(np.angle(r))), np.abs(r), f"{cell.kind.lower()}, solver at {f_ghz:g} GHz")
        if theta_max > 1:
            d.thetas = np.linspace(0, theta_max, 2 + int(theta_max // 20)); d.s = d._oblique(cell, f_ghz, say)
        return d

    def _oblique(self, cell, f_ghz, say):
        s = np.empty((len(self.sizes), len(self.thetas), 2, 2), complex)
        for j, t in enumerate(self.thetas):
            for m, ph in enumerate((0.0, 45.0)):
                say(f"element at {t:.0f} deg of incidence")
                c, q = math.cos(math.radians(ph)), math.sin(math.radians(ph)); U = np.array([[c, -q], [q, c]])
                for i, d in enumerate(self.sizes):
                    s[i, j, m] = np.diag(U.T @ cell.reflection(d, f_ghz, t, ph) @ U)
        return s

    def at_frequency(self, cell: UnitCell, f_ghz: float) -> "ElementData":
        """The same sizes at another frequency"""
        r = np.array([cell.reflection(d, f_ghz)[0, 0] for d in self.sizes])
        d = ElementData(self.sizes, np.degrees(np.unwrap(np.angle(r))), np.abs(r), self.source)
        if self.s is not None:
            d.thetas = self.thetas; d.s = d._oblique(cell, f_ghz, lambda s: None)
        return d

    # -- use
    @property
    def range_deg(self) -> float:
        return float(np.ptp(self.phase))

    @property
    def slope(self) -> float:
        """Largest change of the phase with the size, deg / mm"""
        return float(np.abs(np.diff(self.phase) / np.diff(self.sizes)).max())

    def tables(self, theta, phi) -> Tuple[np.ndarray, np.ndarray]:
        """Reflection of the TM and the TE part for every size at the given directions of incidence: two arrays [direction, size]"""
        if self.s is None:
            r = self.amp * np.exp(1j * np.radians(self.phase))
            t = np.broadcast_to(r, (len(theta), len(r)))
            return t, t
        j = np.clip(np.searchsorted(self.thetas, theta) - 1, 0, len(self.thetas) - 2)
        w = np.clip((theta - self.thetas[j]) / (self.thetas[j + 1] - self.thetas[j]), 0, 1)[:, None]
        c = 0.5 + 0.5 * np.cos(4 * np.radians(phi))[:, None]                 # the element is the same after 90 deg and mirrored at 45 deg
        out = []
        for k in (0, 1):
            S = self.s[:, :, :, k]
            q = lambda i: _mix(S[:, i, 1].T, S[:, i, 0].T, c)
            out.append(_mix(q(j), q(j + 1), w))
        return out[0], out[1]


def _mix(a, b, w):
    """Between two complex numbers in magnitude and phase"""
    return (np.abs(a) + w * (np.abs(b) - np.abs(a))) * np.exp(1j * (np.angle(a) + w * np.angle(b / a)))


# --------------------------------------------------------------------------- #
# inputs
# --------------------------------------------------------------------------- #
@dataclasses.dataclass
class Settings:
    """All inputs.  The defaults of the first block are those of the MATLAB program."""
    freq_ghz: float = 32.0
    shape: str = "circle"                    # circle (diameter = width) or rectangle
    width_mm: float = 190.0
    height_mm: float = 190.0                 # rectangle only
    cell_x_mm: float = 4.7
    cell_y_mm: float = 4.7
    feed_x_mm: float = 0.0
    feed_y_mm: float = 0.0
    feed_z_mm: float = 170.0
    theta_deg: float = 0.0
    phi_deg: float = 0.0
    phase_ref_deg: float = 0.0
    auto_ref: bool = False                   # choose the phase reference that gives the highest gain
    more_beams: str = ""                     # "theta, phi[, level dB]; ..."
    # feed
    aim_x_mm: float = 0.0
    aim_y_mm: float = 0.0
    feed_model: str = FEED_MODELS[0]
    feed_value: float = 6.5
    polarisation: str = "x"
    blockage_mm: float = 0.0                 # diameter of the feed, as a shadow
    # element
    element: str = "Square patch"
    ratio: float = 0.0                       # 0: the usual value of this element
    eps_r: float = 2.2
    tan_d: float = 0.0009
    h_mm: float = 0.508
    foam_mm: float = 0.0                     # second layer between the board and the ground plane
    foam_eps: float = 1.05
    copper_um: float = 17.0
    sigma: float = 5.8e7
    size_min_mm: float = 0.0                 # 0: automatic
    size_max_mm: float = 0.0
    gap_mm: float = 0.15                     # smallest gap between neighbours
    step_mm: float = 0.0                     # sizes rounded to this step, 0: exact
    bits: int = 0                            # 0: any phase; n: 2^n phase states
    oblique: bool = False                    # use the real angle of incidence at every element
    etch_mm: float = 0.02                    # etching error for the report
    data_file: str = ""                      # element data from this file instead of the solver

    # -- derived
    def check(self) -> "Settings":
        def need(ok, text):
            if not ok:
                raise DesignError(text)
        for f in dataclasses.fields(self):
            v = getattr(self, f.name)
            need(not isinstance(v, float) or math.isfinite(v), f"{f.name} is not a number")
        need(self.freq_ghz > 0, "the frequency has to be above 0")
        need(self.shape in SHAPES, f"unknown shape '{self.shape}'"); need(self.polarisation in POLARISATIONS, f"unknown polarisation '{self.polarisation}'")
        need(self.element in ELEMENTS, f"unknown element '{self.element}'"); need(self.feed_model in FEED_MODELS, f"unknown feed model '{self.feed_model}'")
        need(self.width_mm > 0 and (self.shape == "circle" or self.height_mm > 0), "the aperture has to be larger than 0")
        need(self.cell_x_mm > 0 and self.cell_y_mm > 0, "the cell has to be larger than 0")
        need(self.width_mm / self.cell_x_mm * self.size_y / self.cell_y_mm <= 4e5, "more than 400 000 elements: use a larger cell or a smaller aperture")
        need(self.feed_z_mm > 0, "the feed has to be in front of the surface: z above 0")
        need(all(0 <= b[0] < 85 for b in self.beams), "the beam has to be 0 to 85 deg from the normal of the surface")
        need(0 <= self.bits <= 6, "phase bits: 0 (any phase) to 6"); need(self.step_mm >= 0 and self.blockage_mm >= 0 and self.gap_mm >= 0, "steps, gaps and diameters cannot be negative")
        return self

    @property
    def size_y(self) -> float:
        return self.width_mm if self.shape == "circle" else self.height_mm

    @property
    def wavelength(self) -> float:
        return C0 / self.freq_ghz

    @property
    def beams(self) -> List[Tuple[float, float, float]]:
        out = [(float(self.theta_deg), float(self.phi_deg), 0.0)]
        for part in self.more_beams.replace("\n", ";").split(";"):
            if part.strip():
                try:
                    v = [float(q) for q in part.replace(",", " ").split()]
                except ValueError:
                    v = []
                if len(v) not in (2, 3):
                    raise DesignError(f"more beams: '{part.strip()}' is not 'theta, phi' or 'theta, phi, level in dB'")
                out.append((v[0], v[1], v[2] if len(v) > 2 else 0.0))
        return out

    @property
    def layers(self) -> List[Layer]:
        return [Layer(self.h_mm, self.eps_r, self.tan_d)] + ([Layer(self.foam_mm, self.foam_eps, 0.0)] if self.foam_mm > 0 else [])

    def cell(self, n: int = 10) -> UnitCell:
        try:
            return UnitCell(self.element, self.cell_x_mm, self.cell_y_mm, self.layers, self.ratio or None, self.sigma or None, n)
        except ValueError as e:
            raise DesignError(str(e)) from None

    def sizes(self) -> Tuple[float, float]:
        try:
            return size_range(self.element, min(self.cell_x_mm, self.cell_y_mm), self.size_min_mm or None, self.size_max_mm or None, self.gap_mm)
        except ValueError as e:
            raise DesignError(str(e)) from None

    def save(self, path: str) -> None:
        with open(path, "w") as f:
            json.dump(dataclasses.asdict(self), f, indent=1)

    @classmethod
    def load(cls, path: str) -> "Settings":
        try:
            with open(path) as f:
                d = json.load(f)
            names = {f.name for f in dataclasses.fields(cls)}
            return cls(**{k: v for k, v in d.items() if k in names}).check()
        except (json.JSONDecodeError, TypeError, AttributeError) as e:
            raise DesignError(f"{os.path.basename(path)} is not a reflectarray project ({e})") from None


# --------------------------------------------------------------------------- #
# feed
# --------------------------------------------------------------------------- #
class Feed:
    """Balanced feed with the power pattern cos^2q(angle), 1 W radiated into the half space in front of it"""

    def __init__(self, s: Settings, x: np.ndarray, y: np.ndarray):
        self.r = np.array([s.feed_x_mm, s.feed_y_mm, s.feed_z_mm], float)
        a = np.array([s.aim_x_mm, s.aim_y_mm, 0.0]) - self.r
        self.axis = a / np.linalg.norm(a)
        c = np.array([1.0, 0, 0]) - self.axis[0] * self.axis
        if np.linalg.norm(c) < 1e-6:
            raise DesignError("the feed points along the surface: move it or its aim")
        self.ex = c / np.linalg.norm(c); self.ey = -np.cross(self.axis, self.ex)       # right-handed with the axis pointing at the surface: ex, ey as seen from above
        d = np.stack([x, y, np.zeros_like(x)], 1) - self.r
        self.dist = np.linalg.norm(d, axis=1); self.n = d / self.dist[:, None]
        self.cos = np.clip(self.n @ self.axis, 0, 1)
        self.q = self._q(s, x, y)
        self.gain_dbi = 10 * math.log10(2 * (2 * self.q + 1))

    def _q(self, s, x, y) -> float:
        v = s.feed_value
        if s.feed_model == FEED_MODELS[0]:
            q = v
        elif s.feed_model == FEED_MODELS[1]:
            q = (10 ** (v / 10) / 2 - 1) / 2
        else:                                                                          # from the taper at the edge, space loss included
            e = np.argmax(np.where(self.cos > 0.02, self.dist / np.maximum(self.cos, 0.02), 0))
            space = 20 * math.log10(self.dist[e] / np.linalg.norm(np.array([s.aim_x_mm, s.aim_y_mm, 0.0]) - self.r))
            q = max((abs(v) - space) / (-20 * math.log10(min(float(self.cos[e]), 0.99999))), 0.0)
        if not 0 <= q < 1e4:
            raise DesignError("the feed pattern is not possible: q has to be 0 or more (gain 3 dBi or more)")
        return float(q)

    def field(self, pol: str) -> np.ndarray:
        """Electric field (V/m times mm, without the phase and 1/R) at every element, complex [n, 3]"""
        u, v, w = self.n @ self.ex, self.n @ self.ey, self.cos
        t = 1 + w                                                                     # Ludwig 3: field of a balanced feed, polarised along ex
        co = lambda a, b, sa, sb: (1 - sa * sa / t)[:, None] * a - (sa * sb / t)[:, None] * b - sa[:, None] * self.axis
        Ex, Ey = co(self.ex, self.ey, u, v), co(self.ey, self.ex, v, u)
        p = {"x": (1, 0), "y": (0, 1), "RHCP": (1 / math.sqrt(2), 1j / math.sqrt(2)), "LHCP": (1 / math.sqrt(2), -1j / math.sqrt(2))}[pol]
        amp = math.sqrt(2 * ETA0 * 2 * (2 * self.q + 1) / (4 * math.pi)) * self.cos ** self.q
        return amp[:, None] * (p[0] * Ex + p[1] * Ey)


# --------------------------------------------------------------------------- #
# the design
# --------------------------------------------------------------------------- #
@dataclasses.dataclass
class Wave:
    """What leaves the surface: E [elements, 2] (x and y part), wavenumber, and the scale of its far field"""
    E: np.ndarray
    k: float
    scale: float


def grid(s: Settings) -> Tuple[np.ndarray, np.ndarray]:
    """Centres of the elements.  One element is at (0, 0), as in the MATLAB program"""
    ax = [(-w / 2 + (w / 2) % p) + p * np.arange(int(math.floor((w - (w / 2) % p) / p + 1e-9)) + 1) for w, p in ((s.width_mm, s.cell_x_mm), (s.size_y, s.cell_y_mm))]
    X, Y = np.meshgrid(ax[0], ax[1], indexing="ij")
    X, Y = X.ravel(), Y.ravel()
    k = np.hypot(X, Y) < s.width_mm / 2 if s.shape == "circle" else (np.abs(X) < s.width_mm / 2) & (np.abs(Y) < s.size_y / 2)
    return X[k], Y[k]


def direction(theta, phi) -> np.ndarray:
    t, p = np.radians(theta), np.radians(phi)
    return np.stack([np.sin(t) * np.cos(p), np.sin(t) * np.sin(p), np.cos(t)], -1)


class Reflectarray:
    """The design for `s` with the element data `data`.

    x, y        element centres
    required    phase that every element should have (deg, -180 ... 180)
    size        chosen size (mm); achieved: its phase (deg); error: achieved - required (deg)"""

    def __init__(self, s: Settings, data: Optional[ElementData] = None, cell: Optional[UnitCell] = None, sizes: Optional[np.ndarray] = None, reference: Optional[float] = None):
        self.s = s.check(); self.data = data; self.cell = cell
        self.x, self.y = grid(s)
        if len(self.x) < 4:
            raise DesignError("the aperture holds fewer than 4 elements")
        self.feed = Feed(s, self.x, self.y)
        self.k = 2 * np.pi / s.wavelength
        self.E = self.feed.field(s.polarisation)
        n = -self.feed.n                                                              # from the element to the feed
        self.inc_theta = np.degrees(np.arccos(np.clip(n[:, 2], -1, 1))); self.inc_phi = np.degrees(np.arctan2(n[:, 1], n[:, 0]))
        if np.any(self.feed.cos <= 0):
            raise DesignError("part of the surface is behind the feed: move the feed further away or change its aim")
        # The two parts of the wave at every element (in the plane of incidence, and across), as the root of the power that crosses the surface:
        # tangential field times the root of the wave admittance.  Without loss an element changes only their phases.
        a = np.radians(self.inc_phi); c, q = np.cos(a), np.sin(a); w = np.sqrt(np.cos(np.radians(self.inc_theta)))
        self.Etm, self.Ete = (self.E[:, 0] * c + self.E[:, 1] * q) / w, (-self.E[:, 0] * q + self.E[:, 1] * c) * w
        self.cq = (c, q)
        p = {"x": (1, 0), "y": (0, 1), "RHCP": (2 ** -0.5, 1j * 2 ** -0.5), "LHCP": (2 ** -0.5, -1j * 2 ** -0.5)}[s.polarisation]
        self.p = np.array(p)                                                          # wanted direction of the field along the surface, before and after the reflection
        self.a = np.abs(np.conj(p[0]) * (self.Etm * c - self.Ete * q) + np.conj(p[1]) * (self.Etm * q + self.Ete * c)) / self.feed.dist     # co-polar illumination
        self.reference = s.phase_ref_deg if reference is None else reference
        self._path = np.degrees(self._field_phase())
        self.size = self.achieved = self.error = None
        if data is None:
            self.required = wrap(self._path + self.reference + 180.0)
            return
        self._tab = self._co_table(data)
        if sizes is not None:
            self.required = wrap(self._path + self.reference + 180.0); self._use(np.asarray(sizes, float))
        else:
            if s.auto_ref and reference is None:
                self.reference = self._best_reference()
            self.required = wrap(self._path + self.reference + 180.0); self._choose()

    # -- phase
    def _field_phase(self) -> np.ndarray:
        """Phase (rad) that the reflection has to add, for one or several beams"""
        R = self.feed.dist; b = self.s.beams
        if len(b) == 1:
            d = direction(b[0][0], b[0][1]); return self.k * (R - self.x * d[0] - self.y * d[1])
        D = np.array([direction(t, p) for t, p, _ in b]); want = 10 ** (np.array([l for _, _, l in b]) / 20)
        P = np.exp(1j * self.k * (D[:, 0, None] * self.x + D[:, 1, None] * self.y))    # field of every element towards every beam
        a = self.a; w = want.astype(complex)
        X, Y = [np.sinc(self.k * D[:, i] * p / 2 / np.pi) for i, p in enumerate((self.s.cell_x_mm, self.s.cell_y_mm))]; el = X * Y * (1 + D[:, 2]) / 2      # pattern of one cell
        for _ in range(100):                                                            # phases and weights that give the wanted levels
            psi = np.angle(w @ np.conj(P)); F = P @ (a * np.exp(1j * psi)); g = np.abs(F) * el
            w = np.abs(w) * (want / (g / g.max())) ** 0.5 * np.exp(1j * np.angle(F)); w /= np.abs(w).max()
        return psi + self.k * R

    def _co_table(self, data: ElementData) -> np.ndarray:
        """Co-polar reflection of every element for every size [n, sizes]"""
        tm, te = data.tables(self.inc_theta, self.inc_phi)
        c, q = self.cq; ptm, pte = np.conj(self.p[0]) * c + np.conj(self.p[1]) * q, -np.conj(self.p[0]) * q + np.conj(self.p[1]) * c
        a, b = ptm * self.Etm, pte * self.Ete
        return (a[:, None] * tm + b[:, None] * te) / (a + b)[:, None]

    def _targets(self, required):
        """Wanted phase, on the available states"""
        if not self.s.bits:
            return required
        st = 360.0 / 2 ** self.s.bits
        return wrap(np.round(required / st) * st)

    def _choose(self) -> None:
        self.size = self._pick(self._tab, self._targets(self.required))
        if self.s.step_mm > 0:
            self.size = np.clip(np.round(self.size / self.s.step_mm) * self.s.step_mm, self.data.sizes[0], self.data.sizes[-1])
        self._use(self.size)

    def _pick(self, tab, target) -> np.ndarray:
        """Size with the target phase.  Several solutions: the one that depends least on the size.  None: the nearest phase"""
        d = self.data.sizes; out = np.empty(len(target)); block = max(1, int(4e6 // len(d)))
        for i in range(0, len(target), block):
            T = tab[i:i + block]; u = np.unwrap(np.angle(T), axis=1) / (2 * np.pi) - target[i:i + block, None] / 360.0
            if len(T) and self.data.s is None:                                         # keep a coarse table of a file as it is
                u = np.broadcast_to(self.data.phase / 360.0, T.shape) - target[i:i + block, None] / 360.0
            lo, hi = u[:, :-1], u[:, 1:]
            m = np.where(hi > lo, np.ceil(np.minimum(lo, hi) - 1e-9), np.floor(np.maximum(lo, hi) + 1e-9))      # whole turn inside the interval, if any
            inside = (m >= np.minimum(lo, hi) - 1e-9) & (m <= np.maximum(lo, hi) + 1e-9)
            span = np.where(np.abs(hi - lo) < 1e-12, 1e-12, hi - lo)
            w = np.clip((m - lo) / span, 0, 1); slope = np.where(inside, np.abs(hi - lo) / np.diff(d), np.inf)
            j = np.argmin(slope, axis=1); r = np.arange(len(j)); ok = np.isfinite(slope[r, j])
            near = np.argmin(np.abs(u - np.round(u)), axis=1)
            out[i:i + block] = np.where(ok, d[j] + w[r, j] * (d[j + 1] - d[j]), d[near])
        return out

    def _values(self, tab, size) -> np.ndarray:
        d = self.data.sizes; j = np.clip(np.searchsorted(d, size) - 1, 0, len(d) - 2); r = np.arange(len(size))
        w = np.clip((size - d[j]) / (d[j + 1] - d[j]), 0, 1); a, b = tab[r, j], tab[r, j + 1]
        if self.data.s is None:
            return (self.data.amp[j] + w * (self.data.amp[j + 1] - self.data.amp[j])) * np.exp(1j * np.radians(self.data.phase[j] + w * (self.data.phase[j + 1] - self.data.phase[j])))
        return _mix(a, b, w)

    def _use(self, size) -> None:
        self.size = size
        self.co = self._values(self._tab, size)
        self.achieved = np.degrees(np.angle(self.co)); self.error = wrap(self.achieved - self.required)

    def _best_reference(self) -> float:
        a = self.a

        def score(ref):
            req = wrap(self._path + ref + 180.0); v = self._values(self._tab, self._pick(self._tab, self._targets(req)))
            return abs(np.sum(a * v * np.exp(-1j * np.radians(req))))
        c = np.arange(0, 360, 15.0); b = c[int(np.argmax([score(v) for v in c]))]
        f = b + np.arange(-12, 13, 3.0); b = f[int(np.argmax([score(v) for v in f]))]
        return float(b % 360)

    # -- fields
    def reflected(self, data: Optional[ElementData] = None, k: Optional[float] = None, ideal: bool = False, size=None) -> "Wave":
        """The wave that leaves the surface: x and y part at every element, with the phase of the path"""
        k = k or self.k; inc = np.exp(-1j * k * self.feed.dist) / self.feed.dist; c, q = self.cq
        if ideal or self.data is None:
            rtm = rte = np.exp(1j * np.radians(self.required))
        else:
            size = self.size if size is None else size
            data = data or self.data; tm, te = data.tables(self.inc_theta, self.inc_phi); keep = self.data; self.data = data
            try:
                rtm, rte = self._values(tm, size), self._values(te, size)
            finally:
                self.data = keep
        a, b = rtm * self.Etm * inc, rte * self.Ete * inc
        return self._wave(np.stack([a * c - b * q, a * q + b * c], 1), k)

    def _wave(self, E, k) -> "Wave":
        """Scales the far field so that it carries the power that leaves the elements.  (Uniform cells alone would lose power for tilted beams.)"""
        s = self.s; n = int(4.5 * k / (2 * np.pi) * max(s.width_mm, s.size_y)); n = min(max(n + 1 - n % 2, 121), 1201)
        w = Wave(E, k, 1.0); g, F = self._uv(n, 1.0, w)
        o = (np.arange(6) - 2.5) / 6 * (g[1] - g[0]); u = (g[:, None] + o).ravel(); W = 1 - u[:, None] ** 2 - u[None, :] ** 2
        W = np.where(W > 0, 1 / np.sqrt(np.maximum(W, 1e-12)), 0).reshape(n, 6, n, 6).mean((1, 3)) * (g[1] - g[0]) ** 2      # solid angle of every point
        radiated = np.sum((np.abs(F) ** 2).sum(-1) * W) / (4 * np.pi)
        return Wave(E, k, math.sqrt(np.sum(np.abs(E) ** 2) * s.cell_x_mm * s.cell_y_mm / (2 * ETA0) / radiated))

    def lit(self) -> np.ndarray:
        """Elements outside the shadow of the feed"""
        if self.s.blockage_mm <= 0:
            return np.ones(len(self.x), bool)
        d = direction(*self.s.beams[0][:2]); z = self.s.feed_z_mm / d[2]
        return np.hypot(self.x + z * d[0] - self.s.feed_x_mm, self.y + z * d[1] - self.s.feed_y_mm) > self.s.blockage_mm / 2

    def far(self, dirs: np.ndarray, wave: Optional["Wave"] = None) -> np.ndarray:
        """Far field (theta, phi components) in sqrt(gain) towards unit vectors dirs [m, 3].  Gain is relative to the power radiated by the feed."""
        w = wave or self.reflected(); E = w.E * self.lit()[:, None]; k = w.k
        dirs = np.atleast_2d(dirs); u, v = dirs[:, 0], dirs[:, 1]
        F = np.empty((len(dirs), 2), complex); step = max(1, int(3e7 // len(self.x)))
        for i in range(0, len(dirs), step):
            F[i:i + step] = np.exp(1j * k * (np.outer(u[i:i + step], self.x) + np.outer(v[i:i + step], self.y))) @ E
        return w.scale * self._components(F, u, v, dirs[:, 2], k)

    def _components(self, F, u, v, w, k):
        """Sum over the elements -> theta and phi components of the far field, in sqrt(gain).  Every cell is a small uniform aperture with
        electric and magnetic field"""
        px, py = self.s.cell_x_mm, self.s.cell_y_mm
        r = np.hypot(u, v); m = r > 1e-12; r1 = np.where(m, r, 1); c, q = np.where(m, u / r1, 1.0), np.where(m, v / r1, 0.0)
        n = k / (2 * math.pi) * math.sqrt(4 * math.pi / (2 * ETA0)) * px * py * np.sinc(k * u * px / 2 / np.pi) * np.sinc(k * v * py / 2 / np.pi) * (1 + np.clip(w, 0, 1)) / 2
        return n[..., None] * np.stack([F[..., 0] * c + F[..., 1] * q, -F[..., 0] * q + F[..., 1] * c], -1)

    def _uv(self, n, span, wave, shadow=False):
        """Far field on a grid of u = sin theta cos phi and v = sin theta sin phi"""
        E = wave.E * self.lit()[:, None] if shadow else wave.E
        g = np.linspace(-span, span, n); xs, ix = np.unique(np.round(self.x, 6), return_inverse=True); ys, iy = np.unique(np.round(self.y, 6), return_inverse=True)
        A = np.zeros((2, len(xs), len(ys)), complex); A[:, ix, iy] = E.T
        P, Q = np.exp(1j * wave.k * np.outer(g, xs)), np.exp(1j * wave.k * np.outer(ys, g))
        U, V = np.meshgrid(g, g, indexing="ij"); W = np.sqrt(np.maximum(1 - U ** 2 - V ** 2, 0))
        return g, wave.scale * self._components(np.stack([P @ A[0] @ Q, P @ A[1] @ Q], -1), U, V, W, wave.k)

    def split(self, F, dirs) -> Tuple[np.ndarray, np.ndarray]:
        """Co- and cross-polar parts (Ludwig 3; for circular polarisation right and left hand)"""
        a = np.arctan2(dirs[..., 1], dirs[..., 0]); c, q = np.cos(a), np.sin(a)
        ex, ey = F[..., 0] * c - F[..., 1] * q, F[..., 0] * q + F[..., 1] * c
        p = np.conj(self.p)
        return p[0] * ex + p[1] * ey, -np.conj(p[1]) * ex + np.conj(p[0]) * ey

    def map(self, n: int = 241, span: float = 1.0, wave=None):
        """Gain (co, cross; dBi) over u = sin theta cos phi, v = sin theta sin phi, -span ... span"""
        g, F = self._uv(n, span, wave or self.reflected(), True); U, V = np.meshgrid(g, g, indexing="ij"); W2 = 1 - U ** 2 - V ** 2
        co, cx = self.split(F, np.stack([U, V, W2], -1))
        db = lambda f: np.where(W2 >= 0, 20 * np.log10(np.maximum(np.abs(f), 1e-6)), np.nan)
        return g, db(co), db(cx)

    # -- results
    def peak(self, beam: int = 0, wave=None) -> Tuple[np.ndarray, float]:
        """Direction and co-polar gain (dBi) of the maximum near a beam"""
        t, p, _ = self.s.beams[beam]; d0 = direction(t, p); step = 0.25 * self.s.wavelength / max(self.s.width_mm, self.s.size_y)
        wave = wave or self.reflected(); best = d0[:2]
        for _ in range(5):
            o = step * np.arange(-4, 5); U, V = np.meshgrid(best[0] + o, best[1] + o, indexing="ij"); u, v = U.ravel(), V.ravel(); m = u * u + v * v < 0.9999; u, v = u[m], v[m]
            d = np.stack([u, v, np.sqrt(1 - u * u - v * v)], 1); g = np.abs(self.split(self.far(d, wave), d)[0]); i = int(np.argmax(g)); best = np.array([u[i], v[i]]); step /= 3
        d = np.array([best[0], best[1], math.sqrt(max(1 - best @ best, 0))])
        return d, float(20 * np.log10(g[i]))

    def cuts(self, beam: int = 0, wave=None, n: int = 1801, span: float = 90.0):
        """Two cuts through the maximum of a beam: in the plane of the beam and the normal, and across it.
        Returns [(angle, co dBi, cross dBi, angle of the maximum)] ; the first cut runs over theta (negative: other side)"""
        wave = wave or self.reflected(); d, _ = self.peak(beam, wave); th = math.degrees(math.acos(min(d[2], 1))); ph = self.s.beams[beam][1] if th < 0.02 else math.degrees(math.atan2(d[1], d[0]))
        if math.cos(math.radians(ph - self.s.beams[beam][1])) < 0:                    # keep the sense of phi that the user gave
            ph, th = ph + 180, -th
        a = np.linspace(-span, span, n); out = []
        e1 = direction(90.0, ph); d1 = np.cos(np.radians(a))[:, None] * np.array([0, 0, 1.0]) + np.sin(np.radians(a))[:, None] * e1
        e2 = direction(90.0, ph + 90); d2 = np.cos(np.radians(a))[:, None] * d + np.sin(np.radians(a))[:, None] * e2
        for D, a0 in ((d1, th), (d2, 0.0)):
            co, cx = self.split(self.far(D, wave), D); f = lambda q: 20 * np.log10(np.maximum(np.abs(q), 1e-6)); out.append((a, f(co), f(cx), a0))
        return out

    def metrics(self) -> dict:
        """Gain, where the power goes, beamwidths and sidelobes"""
        s, A = self.s, self.s.cell_x_mm * self.s.cell_y_mm; E = self.reflected(); lam = s.wavelength; lit = self.lit()
        d, g = self.peak(0, E); I = np.sum(np.abs(self.E) ** 2, 1) / (2 * ETA0) / self.feed.dist ** 2
        hit = float(np.sum(I * np.cos(np.radians(self.inc_theta))) * A)
        co = self.a
        db = lambda v: 10 * math.log10(max(float(v), 1e-12))
        r = dict(gain_dbi=g, theta=math.degrees(math.acos(min(d[2], 1))), phi=math.degrees(math.atan2(d[1], d[0])) if d[2] < 0.999999 else 0.0, elements=len(self.x), feed_gain_dbi=self.feed.gain_dbi, q=self.feed.q,
                 spill_db=-db(hit), taper_db=-db(np.sum(co) ** 2 / len(co) / np.sum(co ** 2)), edge_taper_db=20 * math.log10(co.max() / co[self._rim()].mean()),
                 max_incidence=float(self.inc_theta.max()), area_gain_dbi=db(4 * math.pi * len(self.x) * A / lam ** 2), reference=self.reference % 360)
        r["tilt_db"] = -10 * math.log10(d[2])
        r["efficiency"] = 10 ** ((g - r["area_gain_dbi"]) / 10)
        if lit.all():
            r["block_db"] = 0.0
        else:
            r["block_db"] = -20 * math.log10(max(float(co[lit].sum() / co.sum()), 1e-6))
        if self.data is not None:
            v = np.abs(self.co); r["loss_db"] = -db(np.sum(co ** 2 * v ** 2) / np.sum(co ** 2))
            r["phase_db"] = -20 * math.log10(max(abs(np.sum(co * v * np.exp(1j * np.radians(self.error)))) / np.sum(co * v), 1e-6))
            r["error_rms"] = float(np.sqrt(np.sum(co * self.error ** 2) / np.sum(co))); r["range"] = self.data.range_deg; r["slope"] = self.data.slope
            r["out_of_range"] = float(np.mean(np.abs(self.error) > 1.0)); r["size_min"], r["size_max"] = float(self.size.min()), float(self.size.max())
            if s.etch_mm > 0:
                lo, hi = self.data.sizes[[0, -1]]
                r["etch"] = [self.peak(0, self.reflected(size=np.clip(self.size + e, lo, hi)))[1] - g for e in (-s.etch_mm, s.etch_mm)]
        c = self.cuts(0, E); r["cuts"] = c; r["hpbw"] = [_width(a, q, a0) for a, q, _, a0 in c]; r["sll"] = [_sidelobe(a, q, a0) for a, q, _, a0 in c]
        r["xpol_db"] = float(np.nanmax(self.map(181, 1.0, E)[2]) - g)
        if len(s.beams) > 1:
            r["beams"] = [(b,) + self.peak(i, E) for i, b in enumerate(s.beams)]
        return r

    def _rim(self):
        t = np.hypot(self.x / (self.s.width_mm / 2), self.y / (self.s.size_y / 2)) if self.s.shape == "circle" else np.maximum(np.abs(self.x) / (self.s.width_mm / 2), np.abs(self.y) / (self.s.size_y / 2))
        return t >= np.sort(t)[-max(4, len(t) // 25)]


def _width(a, g, a0, drop=3.0103):
    i = int(np.argmin(np.abs(a - a0))); i = max(range(max(i - 3, 0), min(i + 4, len(a))), key=lambda j: g[j]); lim = g[i] - drop; out = []
    for st in (-1, 1):
        j = i
        while 0 < j < len(a) - 1 and g[j] > lim:
            j += st
        if g[j] > lim:
            return None
        out.append(a[j - st] + (lim - g[j - st]) / (g[j] - g[j - st]) * (a[j] - a[j - st]))
    return float(out[1] - out[0])


def _sidelobe(a, g, a0):
    """Highest lobe outside the main beam, relative to its maximum"""
    i = int(np.argmin(np.abs(a - a0))); i = max(range(max(i - 3, 0), min(i + 4, len(a))), key=lambda j: g[j]); best = None
    for st in (-1, 1):
        j = i
        while 0 < j < len(a) - 1 and (g[j + st] <= g[j] or g[j] > g[i] - 3):
            j += st
        r = g[:j + 1] if st < 0 else g[j:]
        if len(r) > 2 and 0 < j < len(a) - 1:
            best = max(best if best is not None else -999.0, float(r.max() - g[i]))
    return best


# --------------------------------------------------------------------------- #
# steps used by the window and the command line
# --------------------------------------------------------------------------- #
def solve_element(s: Settings, progress=None) -> Tuple[ElementData, UnitCell]:
    s.check(); cell = s.cell(); lo, hi = s.sizes(); tmax = 0.0
    if s.oblique:
        x, y = grid(s); tmax = float(np.degrees(np.arctan2(np.hypot(x - s.feed_x_mm, y - s.feed_y_mm), s.feed_z_mm)).max())
        if tmax > 75:
            raise DesignError("the outer elements are lit at more than 75 deg: move the feed further away")
    return ElementData.from_cell(cell, lo, hi, s.freq_ghz, tmax, progress), cell


def band(a: Reflectarray, freqs: Sequence[float], progress=None, stop=None) -> List[dict]:
    """Gain of the finished design at other frequencies, towards the wanted beam and at the maximum.  With the solver the elements are
    calculated again at every frequency; with data from a file their phase is taken as constant."""
    out = []; d0 = direction(*a.s.beams[0][:2])[None]
    for i, f in enumerate(freqs):
        if stop and stop():
            break
        if progress:
            progress(f"{f:.3f} GHz ({i + 1} of {len(freqs)})")
        k = 2 * np.pi * f / C0; data = a.data
        if a.cell is not None and a.data is not None and abs(f - a.s.freq_ghz) > 1e-9:
            data = a.data.at_frequency(a.cell, f)
        E = a.reflected(data, k); co = a.split(a.far(d0, E), d0)[0]
        out.append(dict(freq=float(f), gain_dbi=float(20 * np.log10(max(abs(co[0]), 1e-6))), peak_dbi=a.peak(0, E)[1], loss_db=float(-10 * np.log10(np.sum(np.abs(E.E) ** 2) / np.sum(np.abs(a.Etm / a.feed.dist) ** 2 + np.abs(a.Ete / a.feed.dist) ** 2)))))
    return out


def bandwidth(rows: List[dict], drop: float = 1.0) -> Optional[Tuple[float, float]]:
    """Band around the best frequency in which the gain stays within `drop` dB; None if it is wider than the sweep"""
    f = np.array([r["freq"] for r in rows]); g = np.array([r["gain_dbi"] for r in rows])
    if len(f) < 3:
        return None
    i = int(np.argmax(g)); out = []
    for st in (-1, 1):
        j = i
        while 0 < j < len(f) - 1 and g[j] > g[i] - drop:
            j += st
        if g[j] > g[i] - drop:
            return None
        out.append(float(f[j - st] + (g[i] - drop - g[j - st]) / (g[j] - g[j - st]) * (f[j] - f[j - st])))
    return out[0], out[1]


def feed_distance(s: Settings, data: Optional[ElementData], n: int = 21, progress=None, stop=None) -> List[dict]:
    """Gain against the distance of the feed, from 0.4 to 1.6 times the width of the surface.  The feed moves along its line to the aim."""
    p = np.array([s.feed_x_mm, s.feed_y_mm, s.feed_z_mm]); c = np.array([s.aim_x_mm, s.aim_y_mm, 0.0]); L = np.linalg.norm(p - c); u = (p - c) / L; out = []
    if s.feed_model == FEED_MODELS[2]:
        raise DesignError("give the feed as an exponent or a gain: with a fixed edge taper the feed would change with the distance")
    if data is not None and data.s is not None:
        data = ElementData(data.sizes, data.phase, data.amp, data.source)             # the angles change with the distance; normal incidence is used here
    for i, r in enumerate(np.linspace(0.4, 1.6, n) * max(s.width_mm, s.size_y)):
        if stop and stop():
            break
        if progress:
            progress(f"distance {i + 1} of {n}")
        q = c + r * u
        t = dataclasses.replace(s, feed_x_mm=float(q[0]), feed_y_mm=float(q[1]), feed_z_mm=float(q[2]))
        try:
            a = Reflectarray(t, data)
        except DesignError:
            continue
        A = s.cell_x_mm * s.cell_y_mm; I = np.sum(np.abs(a.E) ** 2, 1) / (2 * ETA0) / a.feed.dist ** 2; g = a.peak()[1]
        out.append(dict(distance=float(r), x=float(q[0]), y=float(q[1]), z=float(q[2]), gain_dbi=g, spill_db=-10 * math.log10(float(np.sum(I * np.cos(np.radians(a.inc_theta))) * A)),
                        max_incidence=float(a.inc_theta.max())))
    if not out:
        raise DesignError("no usable feed distance found")
    return out


def warnings(a: Reflectarray) -> List[str]:
    s, out = a.s, []
    lam = s.wavelength; t = max(b[0] for b in s.beams); lim = lam / (1 + math.sin(math.radians(max(t, a.inc_theta.max()))))
    if max(s.cell_x_mm, s.cell_y_mm) > lam / (1 + math.sin(math.radians(t))) + 1e-9:
        out.append(f"the cell is too large for this beam: grating lobes appear above {lam / (1 + math.sin(math.radians(t))):.2f} mm")
    elif max(s.cell_x_mm, s.cell_y_mm) > lim + 1e-9:
        out.append(f"cells above {lim:.2f} mm can cause grating lobes for the steepest rays from the feed")
    if a.data is not None:
        c = min(s.cell_x_mm, s.cell_y_mm)
        if a.size.max() > c + 1e-9:
            out.append(f"elements of {a.size.max():.2f} mm overlap in cells of {c:g} mm")
        elif a.size.max() > c - s.gap_mm + 1e-9:
            out.append(f"the largest elements leave a gap of only {c - a.size.max():.3f} mm")
        if a.data.range_deg < 300:
            out.append(f"the element covers only {a.data.range_deg:.0f} deg of phase: a thinner board or lower permittivity, or the ring and patch, covers more")
        if a.data.s is None and a.inc_theta.max() > 40:
            out.append(f"the outer elements are lit at up to {a.inc_theta.max():.0f} deg, but the element data are for normal incidence")
    if np.hypot(s.feed_x_mm + 0 * a.x, s.feed_y_mm).max() < s.width_mm / 2 and s.blockage_mm <= 0 and len(s.beams) == 1:
        d = direction(*s.beams[0][:2]); z = s.feed_z_mm / d[2]; xs, ys = s.feed_x_mm - z * d[0], s.feed_y_mm - z * d[1]
        if (np.hypot(xs, ys) < s.width_mm / 2) if s.shape == "circle" else (abs(xs) < s.width_mm / 2 and abs(ys) < s.size_y / 2):
            out.append("the feed stands in the beam: enter its diameter as Feed blockage, or move it to the side")
    return out


def report(a: Reflectarray, m: Optional[dict] = None, rows: Optional[List[dict]] = None) -> str:
    s = a.s; m = dict(m or a.metrics()); f = lambda v, u="", d=1: "?" if v is None else f"{v:.{d}f}{u}"; L = []
    for q in ("spill_db", "taper_db", "phase_db", "loss_db", "block_db"):
        if q in m:
            m[q] = m[q] if m[q] > 0 else 0.0
    L.append(f"{m['elements']} elements of {s.cell_x_mm:g} x {s.cell_y_mm:g} mm ({s.cell_x_mm / s.wavelength:.2f} x {s.cell_y_mm / s.wavelength:.2f} wavelengths) at {s.freq_ghz:g} GHz, {s.shape} "
             + (f"{s.width_mm:g} mm" if s.shape == "circle" else f"{s.width_mm:g} x {s.height_mm:g} mm"))
    L.append(f"feed: ({s.feed_x_mm:g}, {s.feed_y_mm:g}, {s.feed_z_mm:g}) mm, {m['feed_gain_dbi']:.1f} dBi (q = {m['q']:.2f}), {s.polarisation} polarisation; edge taper {m['edge_taper_db']:.1f} dB, largest angle of incidence {m['max_incidence']:.0f} deg")
    if a.data is not None:
        L.append(f"element: {a.data.source}; phase range {m['range']:.0f} deg, up to {m['slope']:.0f} deg per mm; sizes used {m['size_min']:.3f} to {m['size_max']:.3f} mm")
        L.append(f"phase reference: {m['reference']:.0f} deg" + (" (chosen automatically)" if s.auto_ref else ""))
    L.append("")
    L.append(f"gain                     {m['gain_dbi']:7.2f} dBi at theta {m['theta']:.2f}, phi {m['phi']:.1f} deg" + ("" if a.data is not None else "   (ideal phases: no element data yet)"))
    L.append(f"aperture efficiency      {m['efficiency'] * 100:7.1f} %   (uniform aperture of this size: {m['area_gain_dbi']:.2f} dBi)")
    L.append(f"  spillover              {m['spill_db']:7.2f} dB\n  illumination taper     {m['taper_db']:7.2f} dB")
    if a.data is not None:
        L.append(f"  phase errors           {m['phase_db']:7.2f} dB   (rms {m['error_rms']:.1f} deg; {m['out_of_range'] * 100:.0f} % of the elements miss their phase by more than 1 deg)")
        L.append(f"  loss in board and metal{m['loss_db']:7.2f} dB")
    if m["tilt_db"] > 0.005:
        L.append(f"  tilt of the beam       {m['tilt_db']:7.2f} dB   (the surface looks smaller from the side)")
    if m["block_db"]:
        L.append(f"  feed blockage          {m['block_db']:7.2f} dB")
    if s.polarisation in ("RHCP", "LHCP"):
        L.append(f"the reflection turns {s.polarisation} of the feed into {'LHCP' if s.polarisation == 'RHCP' else 'RHCP'} in the beam")
    L.append(f"half-power width         {f(m['hpbw'][0], '', 2):>7} / {f(m['hpbw'][1], '', 2)} deg   (in the plane of the beam / across)")
    L.append(f"highest sidelobe         {f(m['sll'][0]):>7} / {f(m['sll'][1])} dB")
    L.append(f"cross-polarisation       {m['xpol_db']:7.1f} dB   (highest in any direction)" if m["xpol_db"] > -60 else "cross-polarisation         below -60 dB with this ideal feed and symmetric elements")
    for b, d, g in m.get("beams", []):
        L.append(f"beam at theta {b[0]:g}, phi {b[1]:g}: {g:.2f} dBi at theta {math.degrees(math.acos(min(d[2], 1))):.2f} deg")
    if m.get("etch"):
        L.append(f"etching error            all sizes {s.etch_mm:g} mm smaller / larger: gain {m['etch'][0]:+.2f} / {m['etch'][1]:+.2f} dB")
    if rows:
        b = bandwidth(rows)
        L.append("1 dB gain bandwidth      " + (f"{b[0]:.2f} to {b[1]:.2f} GHz ({(b[1] - b[0]) / s.freq_ghz * 100:.1f} %)" if b else "wider than the sweep") + ("" if a.cell is not None else "   (upper limit: element phase taken as constant)"))
    for w in warnings(a):
        L.append("note: " + w)
    return "\n".join(L)
