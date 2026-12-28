"""
qfh_antenna.py - quadrifilar helix antenna (QFH) with half a turn, for circular polarisation over the whole sky.

    Quadrifilar(freq)     finds the sizes of its two loops
    .figures(f)           impedance, SWR, gain to the zenith and axial ratio at a frequency
    .summary(), .sweep(), .pattern(), .cuts(), .marks()

Sizes are in mm and frequencies in MHz.  The antenna stands upright along z, with the cable at the top, at z = 0.

Two loops of wire stand in each other, a quarter of a turn apart.  Each has an arm across the top, two sides that wind half a turn round the mast on their way down, and an arm
across the bottom.  The larger loop is a little too long for the frequency and the smaller one a little too short, so their currents are a quarter of a period apart, and the
antenna sends circular polarisation.  The tool changes the heights of both loops until no wave with the wrong sense goes to the zenith.  The currents come from wire_solver.py.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from wire_solver import C0, Wires, decibel, swr

HANDS = ("right-hand circular (RHCP)", "left-hand circular (LHCP)")
SIGMA = 5.8e7                                                               # copper, S/m
PLASTIC = {"PVC": 3.0, "PE": 2.3}                                           # dielectric constant of the insulation
SIZES = (0.6, 0.8, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0, 15.0, 18.0, 22.0)             # usual thicknesses of wire and pipe
CURVE = 4 / 3 * math.tan(math.pi / 8)                                       # a cubic curve with this handle is a quarter of a circle
CUT = 4 * (2 - math.pi / 2)                                                 # four round bends make a loop shorter by this many radii
# length of both loops in wavelengths, for ratio - 0.44, ln(radius / 0.0018 wavelengths) and bend radius in hundredths of a wavelength.  Start of the search
TERMS = ((0, 0, 0), (0, 0, 1), (0, 1, 0), (0, 2, 0), (1, 0, 0), (1, 1, 0), (2, 0, 0), (0, 1, 1), (0, 0, 2), (1, 0, 1), (2, 1, 0), (1, 2, 0))
FIT = ((1.0394, -0.01239, 0.00907, 0.00144, 0.0395, 0.0126, 0.0584, -0.00171, 0.00158, 0.00257, -0.00235, 0.00278), (1.09377, -0.01161, 0.02454, 0.00438, 0.12635, 0.03162, -0.10071, -0.00163, 0.00172, 0.00412, -0.05795, 0.00445))


class DesignError(ValueError):
    """An input that does not give an antenna"""


def usual_wire(f: float) -> float:
    return min(SIZES, key=lambda d: abs(math.log(d / (0.0037 * C0 / f))))


def usual_bend(outer: float) -> float:
    return max(1.0, math.floor(2 * outer + 0.5))


class Loop:
    """Middle line of one loop.  height: from the top arm to the bottom arm, width: from side to side, bend: radius of the corners, turn: +1 if the sides wind counter-clockwise on
    their way down (seen from above), start: angle of the first arm"""

    def __init__(self, height: float, width: float, bend: float, turn: int = 1, start: float = 0.0):
        self.H, self.R, self.r, self.turn, self.start = height, width / 2, bend, turn, start; self.S = math.hypot(height, math.pi * width / 2); self.f = bend / self.S

    def side(self, v) -> np.ndarray:
        """Point on the side, v from 0 (top) to 1 (bottom)"""
        v = np.asarray(v, float); q = self.start + self.turn * math.pi * v; return np.stack([self.R * np.cos(q), self.R * np.sin(q), -self.H * v], -1)

    def way(self, v: float) -> np.ndarray:
        """Direction of the side"""
        q = self.start + self.turn * math.pi * v; w = self.turn * math.pi * self.R; return np.array([-w * math.sin(q), w * math.cos(q), -self.H]) / self.S

    def out(self, v: float) -> np.ndarray:
        q = self.start + self.turn * math.pi * v; return np.array([math.cos(q), math.sin(q), 0.0])

    def corners(self) -> Tuple[np.ndarray, np.ndarray]:
        """Both round corners as cubic curves: four control points each"""
        r, k, f = self.r, CURVE * self.r, self.f; A, B, E, F = self.side(0.0) - r * self.out(0), self.side(1.0) - r * self.out(1), self.side(f), self.side(1 - f)
        return np.array([A, A + k * self.out(0), E - k * self.way(f), E]), np.array([F, F + k * self.way(1 - f), B + k * self.out(1), B])

    @staticmethod
    def curve(c: np.ndarray, t) -> np.ndarray:
        t = np.asarray(t, float)[..., None]; return (1 - t) ** 3 * c[0] + 3 * (1 - t) ** 2 * t * c[1] + 3 * (1 - t) * t * t * c[2] + t ** 3 * c[3]

    def pieces(self, arm: int, bend: int, side: int) -> np.ndarray:
        """The closed loop in straight pieces, from the middle of the top arm.  The corners lie a little outside the curve, so that the pieces are as long as the curve"""
        up, low = self.corners(); line = lambda a, b, n: [a + (b - a) * i / n for i in range(1, n + 1)]

        def corner(c):
            t = np.arange(1, bend + 1) / bend; P = self.curve(c, t); q = math.pi / 4 / bend; M = c[0] + c[3] - (c[0] + (c[1] - c[0]) / CURVE + c[3] - (c[3] - c[2]) / CURVE) / 2; P[:-1] = M + (P[:-1] - M) * (q / math.sin(q)); return list(P)
        v = self.f + (1 - 2 * self.f) * np.arange(1, side + 1) / side; H = self.side(v); q = math.pi * (1 - 2 * self.f) / side / 2; H[:-1, :2] *= q / math.sin(q); down = np.array([0, 0, -self.H]); P = np.array([np.zeros(3)] + line(np.zeros(3), up[0], arm) + corner(up) + list(H) + corner(low) + line(low[3], down, arm))
        return np.concatenate([P, (P[::-1][1:] * [-1, -1, 1])[:-1]])

    def length(self) -> float:
        """Length of the wire, all the way round"""
        return 4 * self.R + 2 * self.S - CUT * self.r


@dataclass
class Quadrifilar:
    freq: float
    wire: Optional[float] = None                                            # diameter of the metal, None: suits the frequency
    coat: Optional[float] = None                                            # diameter over the insulation, None: bare metal
    eps: float = PLASTIC["PVC"]                                             # dielectric constant of the insulation
    ratio: float = 0.44                                                     # width over height of both loops
    bend: Optional[float] = None                                            # radius of the corners to the middle of the wire, None: twice the thickness
    hand: int = 0                                                           # see HANDS

    def __post_init__(self):
        if not (math.isfinite(self.freq) and 50 <= self.freq <= 3000):
            raise DesignError("The frequency must be 50 to 3000 MHz.")
        lam = self.lam = C0 / self.freq; self.wire = self.wire or usual_wire(self.freq)
        if not 0.0008 * lam * 0.995 <= self.wire <= 0.01 * lam * 1.005:
            raise DesignError(f"The wire or pipe must be {0.0008 * lam:.2g} to {0.01 * lam:.2g} mm thick at this frequency.")
        if self.coat is not None and not self.wire < self.coat <= min(3 * self.wire, 0.02 * lam) * 1.005:
            raise DesignError(f"The diameter over the insulation must be more than {self.wire:.3g} mm and at most {min(3 * self.wire, 0.02 * lam):.3g} mm.")
        if self.coat is not None and not 1 <= self.eps <= 5:
            raise DesignError("The dielectric constant of the insulation must be 1 to 5.")
        if not 0.25 <= self.ratio <= 0.7:
            raise DesignError("The width must be 0.25 to 0.7 times the height.")
        if self.hand not in (0, 1):
            raise DesignError("The polarisation must be 0 (right-hand) or 1 (left-hand).")
        outer = self.coat or self.wire; self.bend = self.bend or usual_bend(outer); most = 0.06 * self.ratio * lam
        if not 0.55 * outer * 0.995 <= self.bend <= most * 1.005:
            raise DesignError(f"The radius of the corners must be {0.55 * outer:.2g} to {most:.2g} mm." if 0.55 * outer < most else "This wire is too thick for such a slim antenna.")
        self.a = self.wire / 2 / lam; self._search()

    # -- sizes
    def _loops(self, x: Sequence[float], k: float = 1.0) -> List[Loop]:
        """x: heights in wavelengths, k: frequency over the design frequency"""
        turn = -1 if self.hand else 1; return [Loop(h * k, self.ratio * h * k, self.bend / self.lam * k, turn, i * turn * math.pi / 2) for i, h in enumerate(x)]

    def _wires(self, x: Sequence[float], k: float = 1.0) -> Wires:
        P, S, feed = [], [], []; r = self.bend / self.lam
        for l in self._loops(x, k):
            n = [max(m, int(math.ceil(v / s - 1e-9))) for m, v, s in ((1, l.R / k - r, 0.03), (1, math.pi / 2 * r, 0.009), (4, l.S / k - 2 * r, 0.03))]; p = l.pieces(*n); o = len(P); feed.append(o); P += list(p); S += [(o + j, o + (j + 1) % len(p)) for j in range(len(p))]
        w = Wires(P, S, self.a * k, coat=(self.coat / 2 / self.lam * k, self.eps) if self.coat else None, loss=math.sqrt(math.pi * self.freq * k * 1e6 * 4e-7 * math.pi / SIGMA)); w.z = w.drive(feed); return w

    def _wrong(self, x) -> np.ndarray:
        """Wave with the wrong sense at the zenith, over the right one"""
        a, b = self._wires(x).far(0.0, 0.0); s = 1j if self.hand == 0 else -1j; g = ((a - s * b) / (a + s * b))[0]; return np.array([g.real, g.imag])

    def _search(self) -> None:
        r = self.bend / self.lam; d, l, c = self.ratio - 0.44, math.log(self.a / 0.0018), 100 * r; around = 2 * self.ratio + 2 * math.sqrt(1 + (math.pi * self.ratio / 2) ** 2); slow = 1.0
        if self.coat:
            slow = 1 / math.sqrt(1 + (1 - 1 / self.eps) * math.log(self.coat / self.wire) / math.log(0.044 / self.a))
        x = np.array([(sum(q * d ** i * l ** j * c ** k for q, (i, j, k) in zip(fit, TERMS)) * slow + CUT * r) / around for fit in FIT]); e = self._wrong(x)
        for _ in range(30):
            if np.abs(e).max() < 1e-7:
                break
            h = 1e-5; J = np.array([(self._wrong(x + [h, 0]) - e) / h, (self._wrong(x + [0, h]) - e) / h]).T; step = -np.linalg.solve(J, e); k = min(1.0, 0.01 / np.abs(step).max())
            while True:
                y = x + k * step; n = self._wrong(y)
                if np.linalg.norm(n) < np.linalg.norm(e) or k < 1e-3:
                    break
                k /= 2
            if np.linalg.norm(n) >= np.linalg.norm(e):
                break
            x, e = y, n
        size = (x * around - CUT * r) / slow
        if np.abs(e).max() > 1e-3 or not 0.95 < size[0] < size[1] < 1.2:
            raise DesignError("No sizes found for these inputs. Try another thickness or another width.")
        self.x = x; self.small, self.large = [Loop(l.H * self.lam, 2 * l.R * self.lam, self.bend, l.turn, l.start) for l in self._loops(x)]

    # -- results
    def solve(self, f: Optional[float] = None) -> Wires:
        return self._wires(self.x, (f or self.freq) / self.freq)

    def _both(self, w: Wires, theta, phi) -> Tuple[np.ndarray, np.ndarray]:
        """Gain (ratio) with the right sense and with the wrong one"""
        r, l = w.circular(theta, phi); return (r, l) if self.hand == 0 else (l, r)

    def _mean(self, w: Wires, height) -> Tuple[np.ndarray, np.ndarray]:
        """The same for heights above the horizon in degrees, averaged all around"""
        h = np.atleast_1d(np.asarray(height, float)); a, b = self._both(w, np.radians(90 - h)[:, None], (np.arange(8) * math.pi / 4 + 0.2)[None]); return a.reshape(len(h), 8).mean(1), b.reshape(len(h), 8).mean(1)

    def figures(self, f: Optional[float] = None) -> Dict[str, float]:
        """Impedance and SWR, gain to the zenith and 10 degrees above the horizon (dBic), axial ratio at the zenith (dB)"""
        f = f or self.freq; w = self.solve(f); g, x = self._both(w, 0.0, 0.0); p, q = math.sqrt(g[0]), math.sqrt(x[0]); return {"freq": f, "r": w.z.real, "x": w.z.imag, "swr": swr(w.z), "gain": float(decibel(g[0])), "low": float(decibel(self._mean(w, 10.0)[0][0])), "axial": float(20 * math.log10((p + q) / max(abs(p - q), 1e-9)))}

    def pattern(self, step: float = 2.0) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Heights above the horizon from -90 to 90 degrees, gain with the right and the wrong sense (dBic), average all around"""
        e = np.arange(-90, 90 + step / 2, step); a, b = self._mean(self.solve(), e); return e, decibel(a), decibel(b)

    def summary(self) -> Dict[str, float]:
        """Adds the beam width, the highest gain below the horizon and the gain at some heights"""
        out = self.figures(); e, a, b = self.pattern(1.0); lost = np.nonzero(a[90:] >= a[180] - 3)[0][0]; e3 = lost + 90 - (a[90 + lost] - a[180] + 3) / (a[90 + lost] - a[89 + lost]) if a[90 + lost] > a[89 + lost] else 90.0 + lost
        out.update(width=2 * (180 - e3), behind=float(decibel((10 ** (a[:91] / 10) + 10 ** (b[:91] / 10))[0]))); out.update({f"at{h}": float(a[90 + h]) for h in (0, 10, 20, 30, 45, 60)}); return out

    def sweep(self, progress: Optional[Callable[[str], None]] = None) -> List[Dict[str, float]]:
        """Figures up to 6 % around the design frequency"""
        out = []
        for i in range(-15, 16):
            if progress:
                progress(f"{self.freq * (1 + 0.004 * i):.4g} MHz")
            out.append(self.figures(self.freq * (1 + 0.004 * i)))
        return out

    # -- for the workshop
    def gap(self) -> float:
        """From the middle of the antenna to the end of each top arm"""
        return max(0.8 * (self.coat or self.wire), 0.0016 * self.lam)

    def marks(self, l: Loop) -> Tuple[List[float], float]:
        """Middle of the four bends, measured along the straight wire from one end, and the length of the wire.  Both ends lie at the top, `gap` away from the middle"""
        c = CUT / 4 * l.r; g = self.gap(); s = [l.R - g, l.R - g + l.S, 3 * l.R - g + l.S, 3 * l.R - g + 2 * l.S]; return [v - c * (i + 0.5) for i, v in enumerate(s)], l.length() - 2 * g


def band(rows: Sequence[Dict[str, float]], f: float, key: str, level: float) -> Optional[Tuple[Optional[float], Optional[float]]]:
    """Range around f where a value stays below a level.  An end outside the calculated range is None"""
    edge = lambda a, b: a["freq"] + (b["freq"] - a["freq"]) * (level - a[key]) / (b[key] - a[key]); i = min(range(len(rows)), key=lambda k: abs(rows[k]["freq"] - f))
    if rows[i][key] > level:
        return None
    a = b = i
    while a > 0 and rows[a - 1][key] <= level:
        a -= 1
    while b < len(rows) - 1 and rows[b + 1][key] <= level:
        b += 1
    return edge(rows[a - 1], rows[a]) if a else None, edge(rows[b], rows[b + 1]) if b < len(rows) - 1 else None
