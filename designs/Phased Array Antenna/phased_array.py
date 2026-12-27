"""
phased_array.py - flat panel of square patches that steers its beam with phase shifters.

    Element(freq, dx, dy, eps, tan, h)     one patch inside an endless panel: finds its size and the place of the feed pin
    .port(theta, phi, f)                   reflection at the pin and power that leaves, with all patches fed for that direction
    Panel(freq, nx, ny, ...)               the whole panel: element, amplitudes and phases, pattern, gain, G/T, EIRP

The patch currents run along x, the rows too.  theta is the angle from straight ahead (+z), phi the direction, counted from x to y.  Sizes are in mm, frequencies in GHz,
the time factor is exp(+j w t).

Method.  Element: spectral method of moments for an endless panel on a grounded board, with 13 currents on the patch that have the right behaviour at its edges.  The pin
is a thin tube with the same current all along, which spreads into the patch over a round disc, so that all sums converge.  Surface waves in the board, couplings between
all patches and blind angles are therefore included.  Panel: the gain of one patch inside the endless panel times the sum over all patches.

Sources: D. M. Pozar and D. H. Schaubert, "Analysis of an infinite array of rectangular microstrip patches with idealized probe feeds", IEEE Trans. Antennas Propag. 32,
1984, for the method.  T. T. Taylor, "Design of line-source antennas for narrow beamwidth and low side lobes", IRE Trans. Antennas Propag. 3, 1955, for the amplitudes.
The capacitance of the opening in the ground plane was fitted to finite element simulations.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

C0, ETA, PI = 299.792458, 376.730313668, math.pi                            # mm GHz, ohm
SIGMA = 5.8e7                                                               # copper, S/m
HOLE = 3.35                                                                 # opening in the ground plane / pin: a 50 ohm coaxial line with PTFE
MODES, TAIL = 6, 40                                                         # Floquet waves in every sum, and in the part that is the same for all angles
BOARDS = {"RO4003C": (3.55, 0.0027, (0.203, 0.305, 0.406, 0.508, 0.813, 1.524)), "RT/duroid 5880": (2.2, 0.0009, (0.127, 0.254, 0.381, 0.508, 0.787, 1.575, 3.175)), "FR-4": (4.3, 0.02, (0.2, 0.4, 0.8, 1.0, 1.6, 2.4, 3.2))}
TAPERS = (0, 20, 25, 30, 35)                                                # side lobes in dB, 0: all patches alike


class DesignError(ValueError):
    """An input that does not give a panel"""


# --------------------------------------------------------------------------- #
# Bessel functions
# --------------------------------------------------------------------------- #
def bessel(x, top: int) -> np.ndarray:
    """J_0 ... J_top (top + 1, ...) for real x >= 0"""
    x = np.abs(np.asarray(x, float)); out = np.zeros((top + 1,) + x.shape); lo, hi = x < 0.1, x >= 25; mid = ~lo & ~hi
    if lo.any():
        q = x[lo] / 2
        for n in range(top + 1):
            out[n][lo] = q ** n / math.factorial(n) * (1 - q * q / (n + 1) * (1 - q * q / (2 * (n + 2)) * (1 - q * q / (3 * (n + 3)))))
    if mid.any():                                                           # backwards from a high order
        v = x[mid]; a, b, s = np.zeros_like(v), np.full_like(v, 1e-200), 0.0; keep = {}
        for n in range(60, 0, -1):
            a, b = b, 2 * n / v * b - a
            if n - 1 <= top:
                keep[n - 1] = b
            if n % 2 and n > 1:
                s = s + 2 * b
        for n in range(top + 1):
            out[n][mid] = keep[n] / (s + b)
    if hi.any():                                                            # far out: Hankel's series for J_0 and J_1, then upwards
        v = x[hi]; J = []
        for n in (0, 1):
            m = 4 * n * n; p, q, t = 1.0, 0.0, 1.0
            for k in range(1, 13):
                t = t * (m - (2 * k - 1) ** 2) / (k * 8 * v); s = (1, 1, -1, -1)[k % 4]
                p, q = (p + s * t, q) if k % 2 == 0 else (p, q + s * t)
            c = v - (n / 2 + 0.25) * PI; J.append(np.sqrt(2 / (PI * v)) * (p * np.cos(c) - q * np.sin(c)))
        for n in range(1, top):
            J.append(2 * n / v * J[n] - J[n - 1])
        for n in range(top + 1):
            out[n][hi] = J[n]
    return out


def _signed(j: np.ndarray, x: np.ndarray) -> np.ndarray:
    """J_n of a negative number"""
    return j * np.where((x < 0) & (np.arange(len(j)) % 2 == 1).reshape((-1,) + (1,) * x.ndim), -1.0, 1.0)


def _root(v) -> np.ndarray:
    """Square root of a wave number: outgoing or decaying"""
    s = np.sqrt(np.asarray(v, complex)); return np.where(s.imag > 0, -s, np.where((s.imag == 0) & (s.real < 0), -s, s))


# --------------------------------------------------------------------------- #
# one patch in an endless panel
# --------------------------------------------------------------------------- #
class Cell:
    """A patch of side L with a pin of radius r at (x, 0).  orders: number of currents along x and y"""

    def __init__(self, dx: float, dy: float, L: float, x: float, r: float, h: float, eps: float, orders: Tuple[int, int, int, int] = (3, 3, 2, 2), tail: Sequence[int] = (TAIL, 2 * TAIL)):
        self.dx, self.dy, self.L, self.x, self.r, self.h, self.eps = dx, dy, L, x, r, h, eps; self.disc = L / 2 - abs(x); a, b, c, d = orders
        self.fx, self.fy = [(m, n) for m in range(a) for n in range(b)], [(m, n) for m in range(c) for n in range(d)]; self.n = len(self.fx) + len(self.fy)
        # high terms: static form, the same for all angles and nearly so for all frequencies.  What two lengths of the sum give is carried on to an endless one
        T = [self._tail(t) for t in tail]; self.E, self.H, self.F = T[0] if len(T) == 1 else (2 * v - u for u, v in zip(*T))

    def _waves(self, kx: np.ndarray, ky: np.ndarray):
        """Transforms of the currents, along the direction of the wave (tm) and across it (te).  The last one is the pin with its disc, without its size T"""
        KX, KY = (v.ravel() for v in np.meshgrid(kx, ky, indexing="ij")); B = np.hypot(KX, KY); mid = B < 1e-9; B = np.where(mid, 1e-9, B); cx, cy = np.where(mid, 1.0, KX / B), np.where(mid, 0.0, KY / B); top = max(m for q in self.fx + self.fy for m in q) + 1
        a, b = (np.where(abs(k) < 1e-9, 1e-9, k) * self.L / 2 for k in (kx, ky)); ja, jb = _signed(bessel(a, top), a), _signed(bessel(b, top), b); U = lambda m, j, v: PI * 1j ** m * (m + 1) * j[m + 1] / v; V = lambda n, j: PI * 1j ** n * j[n]; q = self.L ** 2 / 4
        F = [(q * np.outer(U(m, ja, a), V(n, jb)).ravel(), 0) for m, n in self.fx] + [(q * np.outer(V(m, ja), U(n, jb, b)).ravel(), 1) for m, n in self.fy]
        return np.array([f * (cy if s else cx) for f, s in F]), np.array([f * (cx if s else -cy) for f, s in F]), B, np.exp(1j * KX * self.x), mid, KY

    def _tail(self, t: int):
        q = np.arange(-t, t + 1); tm, te, B, e, _, _ = self._waves(2 * PI / self.dx * q, 2 * PI / self.dy * q); far = (np.maximum(abs(q)[:, None], abs(q)[None]) > MODES).ravel(); tm, te, B, e = tm[:, far], te[:, far], B[far], e[far]; A = self.dx * self.dy
        T = -2 * bessel(B * self.disc, 1)[1] / (B * B * self.disc); P = np.vstack([tm, 1j * T * e]); Q = np.vstack([te, 0 * e]); S = np.zeros_like(P); S[-1] = -1j * bessel(B * self.r, 0)[0] / B ** 3 * e; w = ETA * B / (1 + self.eps)
        return (P.conj() * w) @ P.T / A, (Q.conj() * (ETA / 2 / B)) @ Q.T / A, ((P.conj() * w) @ S.T + (S.conj() * w) @ P.T) * self.eps / A

    def solve(self, u: float, v: float, f: float, tan: float):
        """Impedance at the pin, and power that leaves for a current of 1.  u, v: direction.  tan: loss tangent"""
        k = 2 * PI * f / C0; A = self.dx * self.dy; q = np.arange(-MODES, MODES + 1); tm, te, B, e, mid, KY = self._waves(k * u + 2 * PI / self.dx * q, k * v + 2 * PI / self.dy * q); eps = self.eps * (1 - 1j * tan); k2 = eps * k * k; b2 = B * B
        z0, z1 = _root(k * k - b2), _root(k2 - b2); cot = 1 / np.tan(z1 * self.h); Zm = ETA / (k / z0 - 1j * eps * k / z1 * cot); Ze = ETA / (z0 / k - 1j * z1 / k * cot); j0 = bessel(B * self.r, 0)[0]
        T = np.where(mid, 0, j0 * k2 / (B * z1 * z1) - 2 * bessel(B * self.disc, 1)[1] / (b2 * self.disc)); test = np.vstack([tm.conj(), -1j * T * e.conj()]); tm = np.vstack([tm, 1j * T * e]); te = np.vstack([te, 0 * e])
        M = ((test * Zm) @ tm.T + (te.conj() * Ze) @ te.T) / A + (self.E + k * k * self.F) / (1j * k) + self.H * 1j * k; n = self.n; I = np.append(-np.linalg.solve(M[:n, :n], M[:n, n]), 1.0)
        # pins between two plates without gaps, summed in closed form
        kx = k * u + 2 * PI / self.dx * np.arange(-60, 61); g = 1j * _root(k2 - kx * kx); p = np.exp(1j * k * v * self.dy); w = np.exp(-g * self.dy); near, far = np.exp(-g * self.r), np.exp(-g * (self.dy - self.r))
        s = np.sum(((near + far / p) / (1 - w / p) + (near + far * p) / (1 - w * p)) / (4 * g * self.dx)) + np.sum((j0 * j0 - np.cos(KY * self.r)) / (b2 - k2)) / A
        z = 1j * k * ETA * self.h * s + M[n] @ I; i = MODES * (2 * MODES + 1) + MODES; a, b = Zm[i] * (tm[:, i] @ I) / A, Ze[i] * (te[:, i] @ I) / A; c = z0[i].real / k
        return complex(z), float(0.5 * A * (abs(a) ** 2 / c + abs(b) ** 2 * c) / ETA) if c > 1e-9 else 0.0


def usual_board(f: float, name: str = "RO4003C") -> float:
    """Thickest usual board up to 0.052 wavelengths"""
    s = BOARDS.get(name, BOARDS["RO4003C"])[2]; return max([v for v in s if v <= 0.052 * C0 / f] or [s[0]])


def usual_pin(f: float) -> float:
    return min(1.3, max(0.2, math.floor(0.2 * C0 / f + 0.5) / 10))


class Element:
    """Square patch that is matched to 50 ohm when the panel looks straight ahead"""

    def __init__(self, freq: float, dx: float, dy: float, eps: float, tan: float, h: float, pin: Optional[float] = None):
        self.freq, self.dx, self.dy, self.eps, self.tan, self.h = freq, dx, dy, eps, tan, h; lam = C0 / freq; self.pin = pin or usual_pin(freq); self.shunt = 8.8541878e-3 * eps * max(0.0, 1.45 * h - 1.525 * self.pin)       # pF, at the opening in the ground plane
        L = 0.4 * lam / math.sqrt(eps)
        for _ in range(20):                                                 # a single patch, as a line that is open at both ends
            w = L / h; e = (eps + 1) / 2 + (eps - 1) / 2 / math.sqrt(1 + 12 / w); L = lam / 2 / math.sqrt(e) - 0.824 * h * (e + 0.3) * (w + 0.264) / ((e - 0.258) * (w + 0.8))
        self.extra = 0.0; q = self._search(L, 0.25 * L, 3); self.extra = self._rest(*q); q = self._search(*q, 12); self.extra = self._rest(*q); self.side, self.feed = self._search(*q, 12); self.cell = Cell(dx, dy, self.side, self.feed, self.pin / 2, h, eps)

    def loss(self, f: float) -> float:
        """Loss tangent with the loss in the copper: skin depth over the height of the board"""
        return self.tan + 1e3 / (self.h * math.sqrt(PI * f * 1e9 * 4e-7 * PI * SIGMA))

    def _rest(self, L: float, x: float) -> float:
        """What more currents on the patch add to the impedance (ohm).  It is a reactance that hardly changes with angle and frequency"""
        z = [Cell(self.dx, self.dy, L, x, self.pin / 2, self.h, self.eps, o, (TAIL,)).solve(0, 0, self.freq, 0.0)[0] for o in ((3, 3, 2, 2), (7, 7, 7, 7))]; return (z[1] - z[0]).imag

    def _reflect(self, z: complex, f: float) -> complex:
        y = 1 / (z + 1j * self.extra) + 2j * PI * f * 1e-3 * self.shunt; return (1 - 50 * y) / (1 + 50 * y)

    def _search(self, L: float, x: float, steps: int) -> Tuple[float, float]:
        """Side and place of the pin with the least reflection"""
        L0, top = L, 0.94 * min(self.dx, self.dy); tan = self.loss(self.freq); lam = 1e-3
        def miss(L, x):
            g = self._reflect(Cell(self.dx, self.dy, L, x, self.pin / 2, self.h, self.eps).solve(0, 0, self.freq, tan)[0], self.freq); return np.array([g.real, g.imag])
        def inside(L, x):
            L = min(max(L, 0.7 * L0), 1.2 * L0, top); return L, min(max(x, 0.06 * L, self.pin / 2), 0.42 * L)
        L, x = inside(L, x); r = miss(L, x); d = 2e-3 * L0
        for _ in range(steps):
            if r @ r < 1e-6:
                break
            J = np.stack([(miss(L + d, x) - r) / d, (miss(L, x + d) - r) / d], 1); A, b = J.T @ J, -J.T @ r
            for _ in range(6):
                s = np.linalg.solve(A + lam * np.diag(np.diag(A)), b); s *= min(1.0, 0.06 * L0 / max(abs(s).max(), 1e-12)); q = inside(L + s[0], x + s[1]); n = miss(*q)
                if n @ n < r @ r:
                    (L, x), r, lam = q, n, max(lam / 10, 1e-6); break
                lam = min(lam * 10, 1e6)
            else:
                break
        return L, x

    def port(self, theta: float, phi: float = 0.0, f: Optional[float] = None) -> Tuple[complex, float]:
        """Reflection at the pin with all patches fed for the direction, and the gain of one patch there with the others on 50 ohm (ratio)"""
        f = f or self.freq; t, p = math.radians(theta), math.radians(phi); z, out = self.cell.solve(math.sin(t) * math.cos(p), math.sin(t) * math.sin(p), f, self.loss(f)); g = self._reflect(z, f); i = abs((1 + g) / (z + 1j * self.extra)) ** 2
        return g, 4 * PI * self.dx * self.dy * math.cos(t) * (f / C0) ** 2 * out * i * 100          # power that can be had from a wave of 1 V in 50 ohm: 1/100 W

    def table(self) -> np.ndarray:
        """Gain of one patch (19 angles from 0 to 90 degrees, 7 directions from 0 to 90 degrees).  The other quarters are the same"""
        return np.array([[self.port(5.0 * i, 15.0 * j)[1] if i < 18 else 0.0 for j in range(7)] for i in range(19)])


# --------------------------------------------------------------------------- #
# the panel
# --------------------------------------------------------------------------- #
def taylor(n: int, side: float) -> np.ndarray:
    """Amplitudes for side lobes of `side` dB, the largest is 1"""
    if not side or n < 3:
        return np.ones(n)
    A = math.acosh(10 ** (side / 20)) / PI; m = math.ceil(2 * A * A + 0.5) + 1; s = m * m / (A * A + (m - 0.5) ** 2); p = (2 * np.arange(n) - n + 1) / n; a = np.ones(n)
    for i in range(1, m):
        u = math.prod(1 - i * i / (s * (A * A + (k - 0.5) ** 2)) for k in range(1, m)); v = math.prod(1 - i * i / (k * k) for k in range(1, m) if k != i); a += 2 * (-1) ** (i + 1) * u / (2 * v) * np.cos(i * PI * p)
    return a / a.max()


@dataclass
class Panel:
    freq: float                                                             # design frequency
    nx: int = 8                                                             # patches in a row
    ny: int = 8                                                             # rows
    step: Optional[float] = None                                            # from patch to patch, None: half a wavelength
    eps: float = 3.55                                                       # board
    tan: float = 0.0027
    h: Optional[float] = None                                               # its thickness, None: suits the frequency
    side: int = 0                                                           # side lobes in dB, one of TAPERS
    bits: int = 0                                                           # of the phase shifters, 0: no steps
    noise: float = 2.0                                                      # noise figure behind every patch (dB)
    power: float = 20.0                                                     # transmit power of the strongest patch (dBm)
    sky: float = 30.0                                                       # noise temperature that the beam sees (K)
    theta: float = 0.0                                                      # beam: angle from straight ahead, direction
    phi: float = 0.0
    element: Element = field(init=False, repr=False)

    def __post_init__(self):
        if not (math.isfinite(self.freq) and 1 <= self.freq <= 40):
            raise DesignError("The frequency must be 1 to 40 GHz.")
        lam = self.lam = C0 / self.freq; self.step = self.step or float(f"{lam / 2:.3g}"); self.h = self.h or usual_board(self.freq)
        for n, name in ((self.nx, "patches in a row"), (self.ny, "rows")):
            if not (n == int(n) and 2 <= n <= 64):
                raise DesignError(f"The number of {name} must be 2 to 64.")
        self.nx, self.ny = int(self.nx), int(self.ny)
        if not 0.4 * lam * 0.995 <= self.step <= 0.9 * lam * 1.005:
            raise DesignError(f"The distance of the patches must be {0.4 * lam:.3g} to {0.9 * lam:.3g} mm at this frequency.")
        if not 1.5 <= self.eps <= 10.5:
            raise DesignError("The dielectric constant must be 1.5 to 10.5.")
        if not 0 <= self.tan <= 0.05:
            raise DesignError("The loss tangent must be 0 to 0.05.")
        low, high = 0.008 * lam, 0.11 * lam / math.sqrt(self.eps)
        if not low * 0.995 <= self.h <= high * 1.005:
            raise DesignError(f"The board must be {low:.2g} to {high:.2g} mm thick at this frequency.")
        if self.side not in TAPERS or self.bits not in (0, 2, 3, 4, 5, 6):
            raise DesignError("Side lobes must be 0, 20, 25, 30 or 35 dB, and phase shifters have 2 to 6 bits, or 0 for no steps.")
        self.element = Element(self.freq, self.step, self.step, self.eps, self.tan, self.h); self.grid = self.element.table(); self.x, self.y = ((np.arange(n) - (n - 1) / 2) * self.step for n in (self.nx, self.ny)); self.amp = np.outer(taylor(self.nx, self.side), taylor(self.ny, self.side)); self.steer(self.theta, self.phi)
        if self.element.side > 0.92 * self.step:
            raise DesignError("The patches do not fit next to each other. Use a board with a higher dielectric constant or a larger distance.")

    # -- beam
    def steer(self, theta: float, phi: float) -> "Panel":
        """Sets the phases (degrees) for a beam in this direction"""
        if not 0 <= theta <= 75:
            raise DesignError("The beam can be steered 0 to 75 degrees from straight ahead.")
        self.theta, self.phi = theta, phi; k = 360 / self.lam; u, v = direction(theta, phi); p = -k * (u * self.x[:, None] + v * self.y[None]); s = 360 / 2 ** self.bits if self.bits else 0.0; p = np.floor(p / s + 0.5) * s if s else p; self.phase = p - 360 * np.floor(p / 360); self.w = self.amp * np.exp(1j * np.radians(self.phase)); return self

    def patch_gain(self, theta, phi) -> np.ndarray:
        """Gain of one patch in the panel (ratio), between the points of the table"""
        t = np.clip(np.asarray(theta, float) / 5, 0, 18); p = np.abs((np.asarray(phi, float) + 90) % 180 - 90) / 15; i, j = np.minimum(t.astype(int), 17), np.minimum(p.astype(int), 5); a, b = t - i, p - j; g = self.grid; return (1 - a) * ((1 - b) * g[i, j] + b * g[i, j + 1]) + a * ((1 - b) * g[i + 1, j] + b * g[i + 1, j + 1])

    def gain_uv(self, u, v) -> np.ndarray:
        """Gain (ratio) in directions given by their parts along x and y"""
        u, v = np.broadcast_arrays(np.asarray(u, float), np.asarray(v, float)); k = 2 * PI / self.lam; r = np.hypot(u, v); F = np.sum((np.exp(1j * k * u[..., None] * self.x) @ self.w) * np.exp(1j * k * v[..., None] * self.y), -1)
        return np.where(r < 1, self.patch_gain(np.degrees(np.arcsin(np.minimum(r, 1))), np.degrees(np.arctan2(v, u))) * abs(F) ** 2 / np.sum(self.amp ** 2), 0.0)

    def cut(self, angles, across: bool = False) -> np.ndarray:
        """Gain (ratio) along a line over the sky through the beam: in the plane in which it is steered, or across it.  Angles in degrees; along the first line they are
        counted from straight ahead, along the second one from the beam"""
        a = np.radians(np.asarray(angles, float)); t, p = math.radians(self.theta), math.radians(self.phi)
        if not across:
            return np.where(abs(np.degrees(a)) < 90, self.gain_uv(np.sin(a) * math.cos(p), np.sin(a) * math.sin(p)), 0.0)
        return np.where(np.cos(a) * math.cos(t) > 0, self.gain_uv(np.cos(a) * math.sin(t) * math.cos(p) - np.sin(a) * math.sin(p), np.cos(a) * math.sin(t) * math.sin(p) + np.sin(a) * math.cos(p)), 0.0)

    def beam_width(self, across: bool = False) -> Optional[float]:
        """Width 3 dB below the beam (degrees).  None if it does not fall that far before the horizon"""
        s = 0.0 if across else self.theta; top = float(self.cut([s], across)[0]); out = 0.0
        for d in (1, -1):
            a, last = 0.0, top; h = 0.02 * math.degrees(self.lam / (self.step * max(self.nx, self.ny)))
            while True:
                a += h; g = float(self.cut([s + d * a], across)[0])
                if abs(s + d * a) >= 90:
                    return None
                if g < top / 2:
                    out += a - h * (top / 2 - g) / (last - g); break
                last = g
        return out

    def sky_map(self, n: int = 181) -> np.ndarray:
        """Gain (ratio) over the whole sky, n x n points of u and v from -1 to 1"""
        q = np.linspace(-1, 1, n); k = 2 * PI / self.lam; F = np.exp(1j * k * np.outer(q, self.x)) @ self.w @ np.exp(1j * k * np.outer(self.y, q)); U, V = np.meshgrid(q, q, indexing="ij"); r = np.hypot(U, V); return np.where(r < 1, self.patch_gain(np.degrees(np.arcsin(np.minimum(r, 1))), np.degrees(np.arctan2(V, U))) * abs(F) ** 2 / np.sum(self.amp ** 2), 0.0)

    def side_lobe(self, n: Optional[int] = None) -> Optional[Tuple[float, float, float]]:
        """Strongest lobe besides the beam: dB below it, angle and direction"""
        n = n or (361 if max(self.nx, self.ny) > 24 else 181); G = self.sky_map(n); u, v = direction(self.theta, self.phi); s = (round((u + 1) / 2 * (n - 1)), round((v + 1) / 2 * (n - 1)))
        while True:                                                         # to the top of the beam, then downhill on all sides
            near = [(i, j) for i in range(s[0] - 1, s[0] + 2) for j in range(s[1] - 1, s[1] + 2) if 0 <= i < n and 0 <= j < n]; t = max(near, key=lambda q: G[q])
            if G[t] <= G[s]:
                break
            s = t
        seen = np.zeros((n, n), bool); seen[s] = True; todo = [s]
        while todo:
            i, j = todo.pop()
            for q in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                if 0 <= q[0] < n and 0 <= q[1] < n and not seen[q] and G[q] <= G[i, j]:
                    seen[q] = True; todo.append(q)
        rest = np.where(seen, 0, G); i, j = np.unravel_index(int(np.argmax(rest)), G.shape)
        if rest[i, j] <= 1e-6 * G[s]:
            return None
        a, b = 2 * i / (n - 1) - 1, 2 * j / (n - 1) - 1; return 10 * math.log10(G[s] / rest[i, j]), math.degrees(math.asin(min(1.0, math.hypot(a, b)))), math.degrees(math.atan2(b, a))

    # -- figures
    def grating(self, phi: float) -> float:
        """Largest steering angle in this direction without a second main beam (degrees)"""
        q = self.lam / self.step
        for t in np.arange(0, 90.01, 0.5):
            u, v = direction(float(t), phi)
            if any(math.hypot(u - m * q, v - n * q) < 1 for m in (-1, 0, 1) for n in (-1, 0, 1) if m or n):
                return max(0.0, float(t) - 0.5)
        return 90.0

    def efficiency(self) -> float:
        """Power that leaves, over the power that the patches accept"""
        g, p = self.element.port(0); return p / (4 * PI * self.step ** 2 / self.lam ** 2 * (1 - abs(g) ** 2))

    def summary(self) -> Dict[str, float]:
        db = lambda v: 10 * math.log10(max(v, 1e-12)); u, v = direction(self.theta, self.phi); top = float(self.gain_uv(u, v)); a = self.amp; n = float(np.sum(a) ** 2 / np.sum(a * a)); g, p = self.element.port(self.theta, self.phi); e = self.efficiency(); T = e * self.sky + (1 - e) * 290 + 290 * (10 ** (self.noise / 10) - 1); s = self.side_lobe()
        return {"gain": db(top), "ahead": db(self.element.port(0)[1] * n), "width": self.beam_width(), "across": self.beam_width(True), "side": s[0] if s else None, "side_theta": s[1] if s else None, "side_phi": s[2] if s else None, "s11": 20 * math.log10(max(abs(g), 1e-3)), "grating": self.grating(self.phi),
                "gt": db(top) - db(T), "eirp": self.power - 30 + db(top * float(np.sum(a * a))), "dish": self.lam / PI * math.sqrt(top / 0.65), "efficiency": e, "step_x": -360 * u * self.step / self.lam, "step_y": -360 * v * self.step / self.lam}

    def scan(self) -> List[Tuple[float, float, float, float, float]]:
        """For steering angles from 0 to 75 degrees: gain (dBi) along the rows and across them, S11 (dB) of a patch along and across"""
        a = self.amp; n = float(np.sum(a) ** 2 / np.sum(a * a)); out = []
        for t in np.arange(0, 75.1, 2.5):
            q = [self.element.port(float(t), p) for p in (0.0, 90.0)]; out.append((float(t), *(10 * math.log10(max(v[1] * n, 1e-9)) for v in q), *(20 * math.log10(max(abs(v[0]), 1e-3)) for v in q)))
        return out

    def sweep(self) -> List[Tuple[float, float]]:
        """S11 (dB) of a patch from 10 % below to 10 % above the design frequency, straight ahead"""
        return [(self.freq * (1 + 0.01 * i), 20 * math.log10(max(abs(self.element.port(0, 0, self.freq * (1 + 0.01 * i))[0]), 1e-3))) for i in range(-10, 11)]


def direction(theta: float, phi: float) -> Tuple[float, float]:
    t, p = math.radians(theta), math.radians(phi); return math.sin(t) * math.cos(p), math.sin(t) * math.sin(p)


def band(rows: Sequence[Tuple[float, float]], f: float, level: float = -10.0) -> Optional[Tuple[Optional[float], Optional[float]]]:
    """Range around f in which S11 stays below a level.  An end that lies outside the calculated range is None"""
    i = min(range(len(rows)), key=lambda k: abs(rows[k][0] - f)); edge = lambda p, q: p[0] + (q[0] - p[0]) * (level - p[1]) / (q[1] - p[1])
    if rows[i][1] > level:
        return None
    a = b = i
    while a > 0 and rows[a - 1][1] <= level:
        a -= 1
    while b < len(rows) - 1 and rows[b + 1][1] <= level:
        b += 1
    return edge(rows[a - 1], rows[a]) if a else None, edge(rows[b], rows[b + 1]) if b < len(rows) - 1 else None
