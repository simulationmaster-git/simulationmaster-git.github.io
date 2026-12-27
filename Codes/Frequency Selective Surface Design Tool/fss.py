"""
fss.py - frequency selective surfaces: a pattern of metal pieces, or of holes in a metal sheet, that blocks or passes one band.

    Shape(name, d, w)                      the metal piece or the hole: outline, and the functions that describe the current on it
    Surface(shape, holes, p, lattice, ...) the endless surface with its boards.  .solve(f, theta, phi) gives transmission and reflection
    Design(freq, ...)                      finds the sizes for a frequency, or takes yours, and works out bands, angles and axial ratio

Sizes are in mm, frequencies in GHz, angles in degrees; the time factor is exp(+j w t).  theta is the angle from straight ahead, phi the direction of the wave along the
surface, counted from the x axis.  TE: electric field parallel to the surface, TM: magnetic field parallel to it.

Method.  Spectral method of moments (Galerkin) for one cell of the endless surface.  The current is made of functions that have the right behaviour at the edges of the metal,
along the edge and across it, so that about a hundred of them give the resonance within 1 %.  Holes are solved with the electric field in them, by the same functions turned by
90 degrees.  The waves far beyond the visible range are summed once for every surface.  Two layers are solved as two halves, with a magnetic and an electric wall in the middle.

Sources: R. Mittra, C. H. Chan and T. Cwik, "Techniques for analyzing frequency selective surfaces - a review", Proc. IEEE 76, 1988, for the method.
B. A. Munk, "Frequency Selective Surfaces: Theory and Design", Wiley, 2000, for the shapes and for what to expect of them.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np

C0, PI = 299.792458, math.pi                                                # mm GHz
MODES = 8                                                                   # waves in every direction that are worked out for every frequency and angle
NODES = 9                                                                   # frequencies that are worked out in full for a curve
SHAPES = {"loop": "Square loop", "ring": "Ring", "cross": "Cross", "jerusalem": "Jerusalem cross", "tripole": "Tripole", "patch": "Square", "disc": "Round"}
STRIPS = ("loop", "ring", "cross", "jerusalem", "tripole")                  # shapes with a strip width
LATTICES = {"square": "Square", "triangle": "Triangular"}


class DesignError(ValueError):
    """An input that does not give a surface"""


class Board(NamedTuple):
    eps: float                                                              # dielectric constant
    tan: float                                                              # loss tangent
    h: float                                                                # thickness


# --------------------------------------------------------------------------- #
# Bessel functions
# --------------------------------------------------------------------------- #
def bessel(x, top: int) -> np.ndarray:
    """J_0 ... J_top (top + 1, ...) for real x of any sign"""
    s = np.asarray(x, float); x = np.abs(s); out = np.zeros((top + 1,) + x.shape); lo, hi = x < 0.1, x >= 25; mid = ~lo & ~hi
    if lo.any():
        q = x[lo] / 2
        for n in range(top + 1):
            out[n][lo] = q ** n / math.factorial(n) * (1 - q * q / (n + 1) * (1 - q * q / (2 * (n + 2)) * (1 - q * q / (3 * (n + 3)))))
    if mid.any():                                                           # backwards from a high order
        v = x[mid]; a, b, t = np.zeros_like(v), np.full_like(v, 1e-200), 0.0; keep = {}
        for n in range(60, 0, -1):
            a, b = b, 2 * n / v * b - a
            if n - 1 <= top:
                keep[n - 1] = b
            if n % 2 and n > 1:
                t = t + 2 * b
        for n in range(top + 1):
            out[n][mid] = keep[n] / (t + b)
    if hi.any():                                                            # far out: Hankel's series for J_0 and J_1, then upwards
        v = x[hi]; J = []
        for n in (0, 1):
            m = 4 * n * n; p, q, t = 1.0, 0.0, 1.0
            for k in range(1, 13):
                t = t * (m - (2 * k - 1) ** 2) / (k * 8 * v); g = (1, 1, -1, -1)[k % 4]; p, q = (p + g * t, q) if k % 2 == 0 else (p, q + g * t)
            c = v - (n / 2 + 0.25) * PI; J.append(np.sqrt(2 / (PI * v)) * (p * np.cos(c) - q * np.sin(c)))
        for n in range(1, top):
            J.append(2 * n / v * J[n] - J[n - 1])
        for n in range(top + 1):
            out[n][hi] = J[n]
    neg = s < 0
    for n in range(1, top + 1, 2):
        out[n][neg] *= -1
    return out


def spherical(x, top: int) -> np.ndarray:
    """j_0 ... j_top (top + 1, ...) for real x >= 0"""
    x = np.asarray(x, float); out = np.zeros((top + 1,) + x.shape); lo = x < top + 2.0
    if lo.any():                                                            # backwards, set right with the sum of (2 n + 1) j_n^2 = 1
        v = np.maximum(x[lo], 1e-9); a, b, t = np.zeros_like(v), np.full_like(v, 1e-150), 0.0; keep = {}
        for n in range(top + 24, 0, -1):
            a, b = b, (2 * n + 1) / v * b - a; big = np.abs(b) > 1e100
            if big.any():
                for m in keep:
                    keep[m] = np.where(big, keep[m] * 1e-100, keep[m])
                a, b, t = np.where(big, a * 1e-100, a), np.where(big, b * 1e-100, b), np.where(big, t * 1e-200, t)
            t = t + (2 * n - 1) * b * b
            if n - 1 <= top:
                keep[n - 1] = b
        j0, j1 = np.sin(v) / v, np.sin(v) / v ** 2 - np.cos(v) / v; s = np.sign(np.where((v < 1) | (np.abs(j0) > np.abs(j1)), j0 * keep[0], j1 * keep.get(1, keep[0]))) / np.sqrt(t)
        for n in range(top + 1):
            out[n][lo] = keep[n] * s
    hi = ~lo
    if hi.any():
        v = x[hi]; J = [np.sin(v) / v, np.sin(v) / v ** 2 - np.cos(v) / v]
        for n in range(1, top):
            J.append((2 * n + 1) / v * J[n] - J[n - 1])
        for n in range(top + 1):
            out[n][hi] = J[n]
    return out


# --------------------------------------------------------------------------- #
# functions for the current on a metal piece.  ft(kx, ky): their transforms, along the direction of the wave (tm) and across it (te)
# --------------------------------------------------------------------------- #
def _polar(kx, ky):
    k = np.hypot(kx, ky); mid = k < 1e-12; q = np.where(mid, 1, k); return k, np.where(mid, 1.0, kx / q), np.where(mid, 0.0, ky / q)


def _hat(k: np.ndarray, a: float, b: float, c: float) -> np.ndarray:
    """Transform of a triangle that rises from a to b and falls to c"""
    p, q = 1 / (b - a), 1 / (c - b); low = np.abs(k) * (c - a) < 0.08; s = np.where(low, 1, k); f = -(p * np.exp(1j * s * a) - (p + q) * np.exp(1j * s * b) + q * np.exp(1j * s * c)) / (s * s)
    m = ((a + b + c) / 3, (a * a + b * b + c * c + a * b + b * c + c * a) / 6, (a ** 3 + b ** 3 + c ** 3 + a * a * (b + c) + b * b * (a + c) + c * c * (a + b) + a * b * c) / 10)
    return np.where(low, (c - a) / 2 * (1 + 1j * k * m[0] - k * k * m[1] / 2 - 1j * k ** 3 * m[2] / 6), f)


class Strip:
    """Straight strip.  Along it, the current is a chain of triangles between the nodes, with T_n(s) / sqrt(1 - s^2) from edge to edge.  Across it, it is constant from node to
    node, with sqrt(1 - s^2) U_n(s) from edge to edge.  Strips may lie on top of each other, as in the corners of a loop"""

    def __init__(self, x: float, y: float, angle: float, w: float, nodes: Sequence[float], orders: Tuple[int, int] = (2, 2)):
        self.x, self.y, self.c, self.s, self.w, self.nodes, self.orders = x, y, math.cos(math.radians(angle)), math.sin(math.radians(angle)), w, np.asarray(nodes, float), orders

    def ft(self, kx, ky):
        u, v = kx * self.c + ky * self.s, -kx * self.s + ky * self.c; place = np.exp(1j * (kx * self.x + ky * self.y)); N = self.nodes; a, b = self.orders; z = np.where(np.abs(v) < 1e-9, 1e-9, v) * self.w / 2; J = bessel(z, max(a, b + 1))
        along = [_hat(u, *N[i:i + 3]) * 1j ** n * J[n] * place for i in range(len(N) - 2) for n in range(a)]
        across = [(q - p) * np.sinc(u * (q - p) / 2 / PI) * np.exp(1j * u * (p + q) / 2) * 1j ** n * (n + 1) * J[n + 1] / z * place for p, q in zip(N[:-1], N[1:]) for n in range(b)]
        _, cx, cy = _polar(kx, ky); L, A = np.array(along), np.array(across); X, Y = np.vstack([L * self.c, -A * self.s]), np.vstack([L * self.s, A * self.c]); return X * cx + Y * cy, Y * cx - X * cy


class Plate:
    """Square piece of side d: polynomials in both directions with the right behaviour at the edges"""

    def __init__(self, d: float, orders: Tuple[int, int] = (4, 5)):
        self.d, self.orders = d, orders

    def ft(self, kx, ky):
        a, b = (np.where(np.abs(k) < 1e-9, 1e-9, k) * self.d / 2 for k in (kx, ky)); M, N = self.orders; ja, jb = bessel(a, max(M, N)), bessel(b, max(M, N)); U = lambda m, j, v: 1j ** m * (m + 1) * j[m + 1] / v; T = lambda n, j: 1j ** n * j[n]
        X = np.array([U(m, ja, a) * T(n, jb) for m in range(M) for n in range(N)]); Y = np.array([T(n, ja) * U(m, jb, b) for m in range(M) for n in range(N)]); _, cx, cy = _polar(kx, ky); return np.vstack([X * cx, Y * cy]), np.vstack([-X * cy, Y * cx])


class Disc:
    """Round piece of diameter d: closed current loops that are strongest at the edge, and smooth currents that end at the edge.  Both with polynomials up to the order N"""

    def __init__(self, d: float, N: int = 4):
        self.a, self.N = d / 2, N

    def ft(self, kx, ky):
        k, cx, cy = _polar(kx, ky); x = k * self.a; z = np.where(x < 1e-9, 1e-9, x); al = np.arctan2(cy, cx); j = spherical(x, self.N + 1); tm, te = [], []
        for n in range(self.N + 1):
            for turn in ((np.cos(n * al), np.sin(n * al)) if n else (np.ones_like(al),)):
                tm.append(0j * x); te.append(1j ** (n - 1) * x * j[n + 1] / z * turn)
                for i in range((self.N - 1 - n) // 2 + 1):
                    f = 1j ** n * (2 * i + 1) * j[n + i + 1] / z ** (i + 1) * turn; tm += [f * cx, f * cy]; te += [-f * cy, f * cx]
        return np.array(tm), np.array(te)


class Ring:
    """Ring of outer diameter d and strip width w: waves around it, with the same behaviour from edge to edge as on a straight strip"""

    def __init__(self, d: float, w: float, N: int = 5, orders: Tuple[int, int] = (2, 2)):
        self.r, self.w, self.N, self.orders = (d - w) / 2, w, N, orders

    def ft(self, kx, ky):
        k, cx, cy = _polar(kx, ky); al = np.arctan2(cy, cx); kk, back = np.unique(np.round(k, 9), return_inverse=True); q = int(math.ceil(kk.max() * self.w / 4)) + 10; a, b = self.orders; t = (np.arange(q) + 0.5) / q * PI; s1 = np.cos(t); t2 = np.arange(1, q + 1) / (q + 1) * PI; s2 = np.cos(t2)
        def radial(s, weights):                                             # integrals across the strip of J_n'(k r) r and n J_n(k r) / k
            r = self.r + s * self.w / 2; J = bessel(np.maximum(np.outer(kk, r), 1e-9), self.N + 1); D = [-J[1]] + [(J[n - 1] - J[n + 1]) / 2 for n in range(1, self.N + 1)]; Q = [0 * J[0]] + [(J[n - 1] + J[n + 1]) / 2 for n in range(1, self.N + 1)]
            return [[(g @ (r * o))[back] for o in weights] for g in D], [[(g @ (r * o))[back] for o in weights] for g in Q]
        D1, Q1 = radial(s1, [np.cos(m * t) / q for m in range(a)]); D2, Q2 = radial(s2, [np.sin((m + 1) * t2) * np.sin(t2) / (q + 1) for m in range(b)]); tm, te = [], []
        for n in range(self.N + 1):
            u = 1j ** ((n - 1) % 4); c, s = np.cos(n * al), np.sin(n * al)
            for m in range(a):                                              # around: cos and sin
                tm.append(u * s * Q1[n][m]); te.append(u * c * D1[n][m])
                if n:
                    tm.append(-u * c * Q1[n][m]); te.append(u * s * D1[n][m])
            for m in range(b):                                              # across
                tm.append(u * c * D2[n][m]); te.append(-u * s * Q2[n][m])
                if n:
                    tm.append(u * s * D2[n][m]); te.append(u * c * Q2[n][m])
        return np.array(tm), np.array(te)


def _spread(a: float, b: float, n: int) -> np.ndarray:
    """n + 1 nodes from a to b, close together at both ends"""
    return a + (b - a) * (1 - np.cos(np.arange(n + 1) / n * PI)) / 2


def _ending(a: float, b: float, n: int) -> np.ndarray:
    """n + 1 nodes from a to b, close together at b"""
    return a + (b - a) * np.sin(np.arange(n + 1) / n * PI / 2)


# --------------------------------------------------------------------------- #
# the metal piece, or the hole
# --------------------------------------------------------------------------- #
class Shape:
    """d: outer size, w: width of the strips.  Tripole: d is the circle through the ends of its arms.  Jerusalem cross: its end strips are half as long as d"""

    def __init__(self, name: str, d: float, w: float = 0.0):
        if name not in SHAPES:
            raise DesignError(f"Unknown shape: {name}")
        self.name, self.d, self.w = name, d, w if name in STRIPS else 0.0; self.parts = self._parts()

    def _parts(self) -> list:
        d, w, h, c = self.d, self.w, self.d / 2, (self.d - self.w) / 2
        if self.name == "patch":
            return [Plate(d)]
        if self.name == "disc":
            return [Disc(d)]
        if self.name == "ring":
            return [Ring(d, w)]
        if self.name == "loop":
            n = np.r_[-h, _spread(w - h, h - w, 5), h]; return [Strip(0, q * c, 0, w, n) for q in (-1, 1)] + [Strip(q * c, 0, 90, w, n) for q in (-1, 1)]
        if self.name == "tripole":
            n = np.r_[np.linspace(-w / math.sqrt(3), w / 2, 7)[:-1], _ending(w / 2, h, 5)]; return [Strip(0, 0, a, w, n) for a in (0, 120, 240)]
        if self.name == "cross":
            e = _ending(w / 2, h, 5); n = np.r_[-e[::-1], e]; return [Strip(0, 0, a, w, n) for a in (0, 90)]
        a = _spread(w / 2, h - w, 4); m = np.linspace(0, w, 3); n = np.r_[-h + m[:-1], -a[::-1], 0, a, h - w + m[1:]]; e = _ending(w / 2, d / 4, 3); q = np.r_[-e[::-1], 0, e]
        return [Strip(0, 0, t, w, n) for t in (0, 90)] + [Strip(k * c, 0, 90, w, q) for k in (-1, 1)] + [Strip(0, k * c, 0, w, q) for k in (-1, 1)]

    def ft(self, kx, ky) -> Tuple[np.ndarray, np.ndarray]:
        """Transforms of all functions (functions, waves)"""
        q = [p.ft(kx, ky) for p in self.parts]; return np.vstack([a for a, _ in q]), np.vstack([b for _, b in q])

    @property
    def smallest(self) -> float:
        """What the waves have to resolve"""
        return self.w or self.d / 3

    def outline(self) -> List[object]:
        """The outer edge and, for a loop or a ring, the inner one: a list of corners (counter-clockwise), or the diameter of a circle"""
        d, w, h = self.d, self.w, self.d / 2; box = lambda a: [(-a, -a), (a, -a), (a, a), (-a, a)]
        if self.name in ("disc", "ring"):
            return [d] + ([d - 2 * w] if self.name == "ring" else [])
        if self.name in ("patch", "loop"):
            return [box(h)] + ([box(h - w)] if self.name == "loop" else [])
        b = w / 2; turn = lambda q, t: (q[0] * math.cos(t) - q[1] * math.sin(t), q[0] * math.sin(t) + q[1] * math.cos(t))
        if self.name == "tripole":
            return [[turn(q, t * 2 * PI / 3) for t in range(3) for q in ((h, -b), (h, b), (b / math.sqrt(3), b))]]
        arm = [(b, -b), (h, -b), (h, b), (b, b)] if self.name == "cross" else [(b, -b), (h - w, -b), (h - w, -d / 4), (h, -d / 4), (h, d / 4), (h - w, d / 4), (h - w, b), (b, b)]
        return [[turn(q, t * PI / 2) for t in range(4) for q in arm[1:]]]

    def area(self) -> float:
        def one(q):
            return PI * q * q / 4 if not isinstance(q, list) else sum(q[i - 1][0] * q[i][1] - q[i][0] * q[i - 1][1] for i in range(len(q))) / 2
        q = [one(o) for o in self.outline()]; return q[0] - sum(q[1:])


# --------------------------------------------------------------------------- #
# boards.  Admittances are relative to that of free space
# --------------------------------------------------------------------------- #
def _kz(k2) -> np.ndarray:
    """Square root of a wave number: outgoing or decaying"""
    s = np.sqrt(np.asarray(k2, complex)); return np.where((s.imag > 0) | ((s.imag == 0) & (s.real < 0)), -s, s)


def look(k0: float, kt2, boards: Sequence[Board], pol: str, behind="air"):
    """Admittance of a stack of boards as the screen sees it, and the voltage behind the stack over that at the screen.  behind: what comes after it: air, a magnetic wall
    ("open"), an electric one ("short"), or an admittance"""
    kz = _kz(k0 * k0 - kt2); Y = (k0 / kz if pol == "TM" else kz / k0) if isinstance(behind, str) else behind; go = np.ones_like(kz)
    for i, b in enumerate(reversed(list(boards))):
        e = b.eps * (1 - 1j * b.tan); kz = _kz(k0 * k0 * e - kt2); Yc = e * k0 / kz if pol == "TM" else kz / k0; E = np.exp(-2j * kz * b.h); t = -1j * (1 - E) / (1 + E)
        if i == 0 and isinstance(behind, str) and behind != "air":
            Y = Yc * 1j * t if behind == "open" else Yc / (1j * t); go = 0 * kz; continue
        go = go * 2 * np.exp(-1j * kz * b.h) / ((1 + E) + Y / Yc * (1 - E)); Y = Yc * (Y + 1j * Yc * t) / (Yc + 1j * Y * t)
    return Y, go


# --------------------------------------------------------------------------- #
# the endless surface
# --------------------------------------------------------------------------- #
class Surface:
    """shape: the piece of metal, or with holes=True the hole in a metal sheet.  p: from piece to piece along the x axis.  front, back: boards on both sides, counted from the
    metal outwards; the wave comes from the front.  gap: a second, mirrored layer behind this distance of foam or air.  f0: the frequency for which the far waves are summed"""

    def __init__(self, shape: Shape, holes: bool, p: float, lattice: str = "square", front: Sequence[Board] = (), back: Sequence[Board] = (), gap: Optional[Board] = None, f0: float = 10.0):
        self.shape, self.holes, self.p, self.lattice, self.front, self.back, self.gap = shape, holes, p, lattice, list(front), list(back), gap; q = self.q = 2 * PI / p; self.k0 = 2 * PI * f0 / C0
        self.B = np.array([[q, 0], [0, q]]) if lattice == "square" else np.array([[q, -q / math.sqrt(3)], [0, 2 * q / math.sqrt(3)]]); self.A = p * p * (1 if lattice == "square" else math.sqrt(3) / 2)
        half = self.back + [Board(gap.eps, gap.tan, gap.h / 2)] if gap else []; self.ends = [("open", half), ("short", half)] if gap else [("air", self.back)]; self.low = self._waves(0, MODES * q * 1.000001); self.tails = self._far()

    def _waves(self, lo: float, hi: float) -> np.ndarray:
        """The waves of the lattice with a wave number above lo and up to hi, the slowest first"""
        m = np.arange(-int(hi / self.q * 1.2) - 2, int(hi / self.q * 1.2) + 3); G = (m[:, None, None] * self.B[0] + m[None, :, None] * self.B[1]).reshape(-1, 2); r = np.hypot(G[:, 0], G[:, 1]); i = np.nonzero((r <= hi) & (r > lo - (lo == 0)))[0]; return G[i[np.argsort(r[i], kind="stable")]]

    def _functions(self, kx, ky):
        tm, te = self.shape.ft(kx, ky); return (-te, tm) if self.holes else (tm, te)

    def _kernel(self, k0, kt2, pol, end, back):
        Y = look(k0, kt2, self.front, pol)[0] + look(k0, kt2, back, pol, end)[0]; return Y if self.holes else 1 / Y

    def _far(self) -> list:
        """Sums over the waves beyond MODES, for f0 and straight ahead.  What two lengths of the sum give is carried on to an endless one"""
        K = max(28.0, min(2.6 * self.p / self.shape.smallest, 120.0)) * self.q * (1 + 1e-9); G = self._waves(MODES * self.q * 1.000001, 2 * K); G = G[(G[:, 1] > 1e-9) | ((np.abs(G[:, 1]) <= 1e-9) & (G[:, 0] > 0))]; k2 = np.sum(G * G, 1); w = np.where(k2 <= K * K, 2.0, 4.0) / self.A      # half of the waves: the others give the same
        F = [(q.real, q.imag) for q in self._functions(G[:, 0], G[:, 1])]; return [[(a * z) @ a.T + (b * z) @ b.T for (a, b), z in zip(F, (w * self._kernel(self.k0, k2, pol, *e) for pol in ("TM", "TE")))] for e in self.ends]

    def _near(self, f: float, theta: float, phi: float) -> Tuple[np.ndarray, np.ndarray]:
        """The functions at the waves up to MODES, for one frequency and angle"""
        u = 2 * PI * f / C0 * math.sin(math.radians(theta)); p = math.radians(phi)
        if u < 1e-9:
            self._ahead = getattr(self, "_ahead", None) or self._functions(self.low[:, 0], self.low[:, 1]); return self._ahead
        return self._functions(self.low[:, 0] + u * math.cos(p), self.low[:, 1] + u * math.sin(p))

    def _solve(self, f: float, theta: float, phi: float, few: Optional[list] = None, keep: Optional[list] = None) -> Tuple[np.ndarray, np.ndarray]:
        """Transmission and reflection as [out][in] with the order TE, TM.  few: for every end tm, te and far sums of a small set of functions.  keep: collects the currents"""
        t, p = math.radians(theta), math.radians(phi); k0 = 2 * PI * f / C0; u = k0 * math.sin(t); k2 = (self.low[:, 0] + u * math.cos(p)) ** 2 + (self.low[:, 1] + u * math.sin(p)) ** 2; r = k0 / self.k0; a, b = (r, 1 / r) if self.holes else (1 / r, r)
        few = few or [(*self._near(f, theta, phi), far) for far in self.tails]; Y0 = {"TE": math.cos(t), "TM": 1 / math.cos(t)}; out = []
        for i, (end, back) in enumerate(self.ends):
            tm, te, far = few[i]; Z = ((tm.conj() * self._kernel(k0, k2, "TM", end, back)) @ tm.T + (te.conj() * self._kernel(k0, k2, "TE", end, back)) @ te.T) / self.A + far[0] * a + far[1] * b
            F = {"TM": tm[:, 0], "TE": te[:, 0]} if u > 1e-9 else {"TM": tm[:, 0] * math.cos(p) + te[:, 0] * math.sin(p), "TE": te[:, 0] * math.cos(p) - tm[:, 0] * math.sin(p)}; P = {}
            for q in ("TE", "TM"):
                (Yu, up), (Yd, go) = look(k0, u * u, self.front, q), look(k0, u * u, back, q, end); P[q] = Yu + Yd, 2 * Y0[q] * up / (Yu + Yd), up, go, 2 * Y0[q] / (Y0[q] + look(k0, u * u, self.front[::-1], q, Yd)[0]) - 1
            I = np.linalg.solve(Z, np.stack([F[q].conj() * P[q][1] * (P[q][0] if self.holes else 1) for q in ("TE", "TM")], 1)); T, R = np.zeros((2, 2), complex), np.zeros((2, 2), complex)
            if keep is not None:
                keep[i].append(I)
            for m, x in enumerate(("TE", "TM")):
                Y, V0, up, go, R0 = P[x]
                for n, y in enumerate(("TE", "TM")):
                    s, one, size = F[x] @ I[:, n] / self.A, float(m == n), math.sqrt(Y0[x] / Y0[y]); V = s if self.holes else V0 * one - s / Y; T[m, n] = V * go * size; R[m, n] = ((V - V0 * one) * up + R0 * one) * size
            out.append((T, R))
        return out[0] if len(out) == 1 else ((out[0][1] - out[1][1]) / 2, (out[0][1] + out[1][1]) / 2)

    def solve(self, f: float, theta: float = 0.0, phi: float = 0.0) -> Tuple[np.ndarray, np.ndarray]:
        """Transmission and reflection at one frequency: two tables [out][in] with the order TE, TM.  The sum of the squares is the power"""
        return self._solve(f, theta, phi)

    def curve(self, freqs: Sequence[float], theta: float = 0.0, phi: float = 0.0) -> Tuple[np.ndarray, np.ndarray]:
        """The same for many frequencies below the second beam: (frequencies, 2, 2) each.  The currents at nine of them, mixed, give those at all others"""
        freqs = np.asarray(freqs, float); lo, hi, n = freqs.min(), freqs.max(), NODES; a = (np.arange(n) + 0.5) / n * PI; at = (lo + hi) / 2 - (hi - lo) / 2 * np.cos(a); wt = np.sin(a) * (-1.0) ** np.arange(n)
        if len(freqs) <= n:
            q = [self._solve(f, theta, phi) for f in freqs]; return np.array([t for t, _ in q]), np.array([r for _, r in q])
        F = [self._near(f, theta, phi) for f in at]; keep = [[] for _ in self.ends]; [self._solve(f, theta, phi, [(*g, far) for far in self.tails], keep) for f, g in zip(at, F)]; small = []
        for I, far in zip(keep, self.tails):
            X = np.hstack(I); Q, s, _ = np.linalg.svd(X / np.linalg.norm(X, axis=0), full_matrices=False); Q = Q[:, s > 1e-9 * s[0]]; G = [np.array([Q.T @ g[i] for g in F]) for i in (0, 1)]; small.append((*G, [Q.conj().T @ t @ Q for t in far]))
        out = []
        for f in freqs:                                                     # between the nine, the functions follow from a polynomial
            d = f - at; c = np.eye(n)[int(np.argmin(abs(d)))] if abs(d).min() < 1e-9 else wt / d / np.sum(wt / d); out.append(self._solve(f, theta, phi, [(np.tensordot(c, g[0], 1), np.tensordot(c, g[1], 1), g[2]) for g in small]))
        return np.array([t for t, _ in out]), np.array([r for _, r in out])


# --------------------------------------------------------------------------- #
# bands
# --------------------------------------------------------------------------- #
class Band(NamedTuple):
    """mid: where metal pieces block best, or where holes pass best (two layers: the middle of the deepest part, or of the band).  lo, hi: edges, None beyond the range that was
    looked at.  best: transmission at mid in dB"""
    mid: float
    lo: Optional[float]
    hi: Optional[float]
    best: float


def decibel(v) -> np.ndarray:
    return 20 * np.log10(np.maximum(np.abs(v), 1e-6))


def bands(f, t, holes: bool, layers: int = 1) -> List[Band]:
    """All bands in the transmission t: below -10 dB for metal pieces, down to 3 dB below the top for holes"""
    f, a, q = np.asarray(f, float), decibel(t), np.abs(t) ** 2; s = a if holes else -a; n = len(f); out: List[Tuple[int, int, Band]] = []

    def edges(k: int, e: float):                                            # from the top number k down to the level e on both sides
        i = j = k
        while i >= 0 and s[i] >= e:
            i -= 1
        while j < n and s[j] >= e:
            j += 1
        return i, j, float(f[i] + (f[i + 1] - f[i]) * (e - s[i]) / (s[i + 1] - s[i])) if i >= 0 else None, float(f[j - 1] + (f[j] - f[j - 1]) * (e - s[j - 1]) / (s[j] - s[j - 1])) if j < n else None
    for k in sorted((k for k in range(1, n - 1) if s[k] >= s[k - 1] and s[k] > s[k + 1]), key=lambda k: -s[k]):
        e = s[k] - 3 if holes else 10.0
        if s[k] < (-3 if holes else e) or any(i < k < j for i, j, _ in out):
            continue
        i, j, lo, hi = edges(k, e); c = q[k - 1] - 2 * q[k] + q[k + 1]; mid = float(f[k] + (f[k + 1] - f[k - 1]) / 4 * (q[k - 1] - q[k + 1]) / c) if c else float(f[k])
        if layers == 2:
            u, v = (lo, hi) if holes else edges(k, 5 + min(s[k], 60.0) / 2)[2:]; mid = (u + v) / 2 if u and v else mid
        out.append((i, j, Band(mid, lo, hi, float(np.interp(mid, f, a)))))
    return sorted((b for _, _, b in out), key=lambda b: b.mid)


def first(found: Sequence[Band], f) -> Optional[Band]:
    """The lowest band that is not much narrower than the widest one"""
    width = lambda b: math.log((b.hi or f[-1]) / (b.lo or f[0])); return next((b for b in found if width(b) > 0.3 * max(width(c) for c in found)), None)


# --------------------------------------------------------------------------- #
# design
# --------------------------------------------------------------------------- #
WIDTH, CLOSE = 0.08, 0.1                                                    # without sizes: strip width over size, gap between neighbours over their distance
START = {"loop": 0.37, "ring": 0.43, "cross": 0.57, "jerusalem": 0.375, "tripole": 0.46, "patch": 0.6, "disc": 0.6}                    # first guess of the distance in wavelengths of the board
GAP, THIN, THICK = 0.02, 0.02, 0.25                                         # limits: gap and strip width over the distance, strip width over the size
BOARDS = {"RO4003C": (3.55, 0.0027), "RO4350B": (3.66, 0.0037), "RT/duroid 5880": (2.2, 0.0009), "RO3003": (3.0, 0.001), "Polyimide film": (3.4, 0.005), "FR-4": (4.3, 0.02)}


def apart(shape: Shape, p: float, lattice: str) -> float:
    """Smallest distance between two neighbours, 0 if they touch"""
    o = shape.outline()[0]; steps = [(p, 0.0), (0.0, p), (p, p), (p, -p)] if lattice == "square" else [(p, 0.0), (p / 2, p * math.sqrt(3) / 2), (-p / 2, p * math.sqrt(3) / 2)]
    if not isinstance(o, list):
        return max(0.0, p - o)
    A = np.array(o, float); n = np.roll(np.arange(len(A)), -1); best = 1e9; turn = lambda a, b: a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]

    def near(P, a, b):                                                      # points to edges
        e = b - a; t = np.clip(np.sum((P[:, None] - a) * e, 2) / np.sum(e * e, 1), 0, 1); return np.hypot(*np.moveaxis(P[:, None] - a - t[..., None] * e, 2, 0)).min()
    for s in steps:
        B = A + s; a, b, c, d = A[:, None], A[n][:, None], B[None], B[n][None]
        if np.any((turn(b - a, c - a) * turn(b - a, d - a) <= 0) & (turn(d - c, a - c) * turn(d - c, b - c) <= 0) & (np.abs(turn(b - a, d - c)) > 1e-12)):
            return 0.0
        best = min(best, near(A, B, B[n]), near(B, A, A[n]))
    return float(best)


def usual(name: str, lattice: str) -> float:
    """Size over distance that leaves the gap CLOSE"""
    lo, hi = 0.2, 1.7
    for _ in range(40):
        m = (lo + hi) / 2; lo, hi = (m, hi) if apart(Shape(name, m, m * WIDTH), 1.0, lattice) >= CLOSE else (lo, m)
    return lo


@dataclass
class Design:
    """freq: the band to block (metal pieces) or to pass (holes).  Sizes that are not given are worked out: the distance p, or with a given p the size d.  back, front: boards
    behind the metal and in front of it.  layers = 2: a second, mirrored panel behind a gap of foam or air, a quarter of a wave if no gap is given"""
    freq: float
    shape: str = "loop"
    holes: bool = False
    lattice: str = "square"
    p: Optional[float] = None
    d: Optional[float] = None
    w: Optional[float] = None
    back: Sequence[Board] = (Board(3.55, 0.0027, 0.508),)
    front: Sequence[Board] = ()
    layers: int = 1
    gap: Optional[float] = None
    foam: float = 1.0
    theta: float = 0.0
    phi: float = 0.0

    def __post_init__(self):
        self.back, self.front = [Board(*b) for b in self.back], [Board(*b) for b in self.front]
        if not (math.isfinite(self.freq) and 0.3 <= self.freq <= 110):
            raise DesignError("The frequency must be 0.3 to 110 GHz.")
        self.lam = C0 / self.freq
        if self.shape not in SHAPES or self.lattice not in LATTICES or self.layers not in (1, 2):
            raise DesignError("Unknown shape, lattice or number of layers.")
        for b in self.back + self.front:
            if not (1 <= b.eps <= 13 and 0 <= b.tan <= 0.1):
                raise DesignError("Boards: the dielectric constant must be 1 to 13 and the loss tangent 0 to 0.1.")
            if not 0 < b.h <= self.lam / math.sqrt(b.eps):
                raise DesignError(f"A board with this dielectric constant can be up to {self.lam / math.sqrt(b.eps):.3g} mm thick at this frequency.")
        if not 0 <= self.theta <= 75:
            raise DesignError("The angle must be 0 to 75 degrees from straight ahead.")
        if self.layers == 2:
            if not 1 <= self.foam <= 4:
                raise DesignError("The dielectric constant between the layers must be 1 to 4.")
            self.gap = round(self.lam / math.sqrt(self.foam) / 4, 2) if self.gap is None else self.gap
            if not 0.02 * self.lam <= self.gap <= 2 * self.lam:
                raise DesignError(f"The layers must be {0.02 * self.lam:.2g} to {2 * self.lam:.3g} mm apart.")
        self.given = [k for k in ("p", "d", "w") if getattr(self, k) is not None]
        for k in self.given:
            if not 0 < getattr(self, k) < 2 * self.lam:
                raise DesignError(f"The sizes must be 0 to {2 * self.lam:.3g} mm at this frequency.")
        if "w" in self.given and self.w < 0.002 * self.lam:
            raise DesignError(f"The strips must be at least {0.002 * self.lam:.2g} mm wide at this frequency.")
        self._sizes()

    # -- sizes
    def _width(self, d: float) -> float:
        return 0.0 if self.shape not in STRIPS else self.w if "w" in self.given else d * WIDTH

    def _build(self, p: float, d: float, w: float) -> Surface:
        return Surface(Shape(self.shape, d, w), self.holes, p, self.lattice, self.front, self.back, Board(self.foam, 0.0, self.gap) if self.layers == 2 else None, self.freq)

    def _limits(self, p: float, d: float, w: float) -> Optional[str]:
        """What is wrong with these sizes"""
        if w or self.shape in STRIPS:
            if w < THIN * p * 0.9999:
                return f"The strips must be at least {THIN * p:.2g} mm wide."
            if w > THICK * d * 1.0001:
                return f"The strips can be up to {THICK * d:.3g} mm wide."
        if apart(Shape(self.shape, d, w), p, self.lattice) < GAP * p * 0.9999:
            return f"The {'holes' if self.holes else 'pieces'} do not fit next to each other. Make them smaller or their distance larger."
        return None

    def second_beam(self, theta: float = 0.0, p: Optional[float] = None) -> float:
        """Frequency from which on a part of the wave goes into other directions, whatever the direction phi"""
        return C0 / ((p or self.p) * (1 if self.lattice == "square" else math.sqrt(3) / 2) * (1 + math.sin(math.radians(theta))))

    def _two(self, theta: Optional[float] = None) -> bool:
        """Do TE and TM differ?"""
        return (self.theta if theta is None else theta) > 0 or (self.lattice == "square") == (self.shape == "tripole") and self.shape not in ("ring", "disc")

    def _middle(self, s: Surface) -> Optional[float]:
        """Middle of the band at the angle theta, between TE and TM"""
        m = self._found(s, self.theta); return None if None in m else sum(b.mid for b in m) / len(m)

    def _found(self, s: Surface, theta: float) -> Tuple[Optional[Band], Optional[Band]]:
        """The band for TE and for TM"""
        top = self.second_beam(theta, s.p) * 0.998; f = np.linspace(0.12 * top, top, 260); T, _ = s.curve(f, theta, self.phi); return tuple(first(bands(f, T[:, i, i], self.holes, self.layers), f) for i in (0, 1))

    def _sizes(self) -> None:
        """Looks for the sizes that put the band at the frequency"""
        ratio = usual(self.shape, self.lattice); given = self.given; self.d = self.d if "d" in given else None
        if "d" in given:                                                    # nothing to look for: the distance follows the size
            p = self.p if "p" in given else self._neat(self.d / ratio); d, w = self.d, self._width(self.d); w = w if "w" in given else self._neat(w); bad = self._limits(p, d, w)
            if bad:
                raise DesignError(bad)
            self.p, self.w, self.surface = p, w, self._build(p, d, w); return
        fixed = "p" in given; none = f"This pattern has no band of its own below the frequency at which a second beam appears{f' at {self.theta:g} degrees' if self.theta else ''}. Choose another shape, a smaller angle or another board."
        if fixed and self.second_beam(self.theta) <= self.freq * 1.01:
            raise DesignError(f"With {self.p:g} mm from piece to piece a second beam appears from {self.second_beam(self.theta):.4g} GHz on{f' at {self.theta:g} degrees' if self.theta else ''}. Make the distance smaller.")
        if fixed:                                                           # the size may lie between these
            lo, hi = 0.25 * self.p, 1.6 * self.p; fits = lambda d: self._limits(self.p, d, self._width(d)) is None; a = np.linspace(lo, hi, 136); ok = [q for q in a if fits(q)]
            if not ok:
                raise DesignError(self._limits(self.p, ratio * self.p, self._width(ratio * self.p)) or "No size fits.")
            lo, hi = ok[0], ok[-1]
        boards = self.back + self.front; e = sum(b.eps * b.h for b in boards) / sum(b.h for b in boards) if boards else 1.0; x = math.log(ratio * self.p if fixed else START[self.shape] * self.lam / math.sqrt((1 + e) / 2 if self.back else 1)); old = small = large = None
        if fixed:
            x = min(max(x, math.log(lo)), math.log(hi))
        for n in range(41):
            size = math.exp(x); p = self.p if fixed else size; d = size if fixed else ratio * p; m = self._middle(self._build(p, d, self._width(d)))
            if m is None and not fixed:
                raise DesignError(none)
            y = math.log(m / self.freq) if m else 0.35                      # above 0: the band lies too high, the size is too small
            if abs(y) < 2e-4:
                break
            small, large = (x, large) if y > 0 else (small, x); slope = -1.0 if old is None or m is None or abs(x - old[0]) < 1e-9 else min(max((y - old[1]) / (x - old[0]), -4.0), -0.4); old = (x, y) if m else None; new = x - y / slope
            if small is not None and large is not None:
                if abs(large - small) < 2e-4 or n == 40:                    # the band jumps over the frequency
                    raise DesignError(f"No size puts the band at {self.freq:g} GHz with these boards. Choose a thinner board, another shape or another distance.")
                new = new if min(small, large) < new < max(small, large) else (small + large) / 2
            if fixed:
                new = min(max(new, math.log(lo)), math.log(hi))
                if abs(new - x) < 1e-9:
                    raise DesignError(f"With {self.p:g} mm from piece to piece the band lies {'above' if y > 0 else 'below'} {self.freq:g} GHz, whatever the size. Make the distance {'larger' if y > 0 else 'smaller'}.")
            x = new
        self.p = p if fixed else self._neat(p); self.d = self._neat(d); self.w = self.w if "w" in given else self._neat(self._width(d)); bad = self._limits(self.p, self.d, self.w)
        if bad:
            raise DesignError(bad)
        self.surface = self._build(self.p, self.d, self.w)

    @staticmethod
    def _neat(v: float) -> float:
        return round(v, 2 if v >= 10 else 3)

    # -- results
    def curve(self, theta: Optional[float] = None, n: int = 300) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Frequencies, transmission and reflection (frequencies, 2, 2) up to twice the frequency, or up to the second beam"""
        t = self.theta if theta is None else theta; f = np.linspace(0.3 * self.freq, min(2 * self.freq, 0.998 * self.second_beam(t)), n); return (f, *self.surface.curve(f, t, self.phi))

    def found(self, theta: Optional[float] = None) -> Tuple[Optional[Band], Optional[Band]]:
        """The band for TE and for TM.  Straight ahead, TE is the field across the direction phi and TM the field along it"""
        return self._found(self.surface, self.theta if theta is None else theta)

    def both(self, theta: Optional[float] = None) -> Optional[Tuple[Optional[float], Optional[float]]]:
        """Where TE and TM are both in the band"""
        a, b = self.found(theta)
        if not a or not b:
            return None
        lo, hi = (max(a.lo, b.lo) if a.lo and b.lo else a.lo or b.lo), (min(a.hi, b.hi) if a.hi and b.hi else a.hi or b.hi); return None if lo and hi and lo >= hi else (lo, hi)

    def angles(self, f: Optional[float] = None, step: float = 5.0) -> List[Tuple[float, ...]]:
        """For one frequency: angle, transmission TE and TM, reflection TE and TM (dB), axial ratio of a circular wave behind the surface and of the reflected one (dB).  Ends at the second beam"""
        f = f or self.freq; out = []
        for t in np.arange(0, 75 + step / 2, step):
            if self.second_beam(t) <= f:
                break
            T, R = self.surface.solve(f, t, self.phi); out.append((float(t), *(float(decibel(M[i, i])) for M in (T, R) for i in (0, 1)), axial(T), axial(R)))
        return out

    def tolerance(self, edge: float = 0.02) -> float:
        """How far the band moves, in percent, when every edge of the copper lies further out by this much (mm)"""
        g = -2 * edge if self.holes else 2 * edge; m = self._middle(self._build(self.p, self.d + g, self.w + g if self.w else 0.0)); return 100 * (m / self._middle(self.surface) - 1) if m else float("nan")

    def summary(self) -> Dict[str, object]:
        T, R = self.surface.solve(self.freq, self.theta, self.phi); s = self.surface.shape; part = s.area() / self.surface.A
        return dict(gap=apart(s, self.p, self.lattice), metal=1 - part if self.holes else part, second=self.second_beam(self.theta), ahead=self.second_beam(0.0), through=[float(decibel(T[i, i])) for i in (0, 1)], back=[float(decibel(R[i, i])) for i in (0, 1)], lost=[float(1 - np.sum(np.abs(T[:, i]) ** 2) - np.sum(np.abs(R[:, i]) ** 2)) for i in (0, 1)],
                    circular=axial(T if self.holes else R), bands=self.found(), both=self.both(), tolerance=self.tolerance())


def axial(M: np.ndarray) -> float:
    """Axial ratio in dB of a circular wave after a table [out][in] with the order TE, TM: the worse one of the two directions of turn, at most 40 dB"""
    worst = 0.0
    for s in (1, -1):
        e = M @ np.array([1, 1j * s]); a, b = abs(e[0] - 1j * e[1]), abs(e[0] + 1j * e[1]); worst = max(worst, 40.0 if abs(a - b) < 0.0099 * (a + b) else 20 * math.log10((a + b) / abs(a - b)))
    return round(worst, 6)
