"""
unit_cell.py - reflection of a printed reflectarray element in an infinite periodic grid.

Method: periodic method of moments.  The metal (thin sheet) is meshed with rooftop functions on a grid that follows its
edges and scales with the element, so the phase curve is smooth in the size.  The fields are summed over the Floquet
modes of the grid; the layers below the metal and the ground plane are exact (transmission lines for TE and TM waves).

    layers = [Layer(h_mm, eps_r, tan_d), ...]   from the metal down to the ground plane (e.g. substrate, then foam)

The result is the 2 x 2 matrix that turns the tangential incident field into the tangential reflected field in the plane
of the metal, for any direction of incidence.  Time factor exp(+j w t), lengths in mm, frequencies in GHz.
"""
from __future__ import annotations

import dataclasses
import math
from typing import Callable, List, Optional, Sequence, Tuple

import numpy as np

C0 = 299.792458                    # mm GHz
ETA0 = 376.730313668
MU0 = 4e-7 * math.pi

ELEMENTS = ("Square patch", "Cross dipole", "Circular patch", "Square ring", "Ring and patch")
# meaning and usual value of the "Width / size" ratio of each element (None: not used)
RATIO = {"Square patch": None, "Cross dipole": 0.2, "Circular patch": None, "Square ring": 0.12, "Ring and patch": 0.10}
EDGE = 0.085                       # a rooftop mesh carries a little too little current at the edges of the metal, as if the metal ended about a
#                                    tenth of a cell too early.  The lines at the edges are moved out by that amount; see _edges.
EDGE_END = 0.04                    # the same for the ends of the arms of a cross.  Both were set by comparison with meshes 4 times as fine.
RATIO_TEXT = {"Cross dipole": "arm width / arm length", "Square ring": "strip width / size", "Ring and patch": "strip and gap width / size"}


@dataclasses.dataclass(frozen=True)
class Layer:
    h_mm: float
    eps_r: float = 1.0
    tan_d: float = 0.0


# --------------------------------------------------------------------------- #
# geometry: grid lines and the cells that are metal, for an element of size 1
# --------------------------------------------------------------------------- #
def _split(points: Sequence[float], n: float, grade: float) -> np.ndarray:
    """Grid lines through all points, about n cells per unit length, finer towards the points"""
    out = [points[0]]
    for a, b in zip(points[:-1], points[1:]):
        m = max(2, int(round((b - a) * n)))
        t = np.linspace(-1, 1, m + 1)
        t = (1 - grade) * t + grade * np.sin(0.5 * np.pi * t)
        out += list((a + b) / 2 + (b - a) / 2 * t[1:])
    return np.array(out)


def _edges(g: np.ndarray, metal: Callable) -> np.ndarray:
    """Moves the lines with metal on one side only away from the metal by EDGE cells.  metal(c): is there metal at c, on the way out from the centre?"""
    d = np.diff(g); c = metal(np.abs((g[1:] + g[:-1]) / 2)); q = g.copy()
    for i in range(len(g)):
        left, right = i > 0 and c[i - 1], i < len(d) and c[i]
        if left and not right:
            q[i] += EDGE * d[i - 1]
        elif right and not left:
            q[i] -= EDGE * d[i]
    return q


def element_mesh(kind: str, ratio: Optional[float] = None, n: int = 10) -> Tuple[np.ndarray, np.ndarray]:
    """(grid lines, metal cells) of an element of size 1, the same in x and y"""
    if kind not in ELEMENTS:
        raise ValueError(f"unknown element '{kind}' (use one of {', '.join(ELEMENTS)})")
    r = RATIO[kind] if ratio is None else float(ratio)
    if kind == "Square patch":
        g = _split([-0.5, 0.5], n, 0.45)
        return _edges(g, lambda c: c < 1), np.ones((len(g) - 1,) * 2, bool)
    if kind == "Circular patch":                                      # staircase with the area of the circle
        m = n + 4 + n % 2
        g = np.linspace(-0.5, 0.5, m + 1); c = (g[1:] + g[:-1]) / 2
        X, Y = np.meshgrid(c, c, indexing="ij"); M = np.hypot(X, Y) <= 0.5
        return g * math.sqrt(math.pi / 4 / (M.sum() / m ** 2)), M
    top = {"Cross dipole": 0.9, "Square ring": 0.45, "Ring and patch": 0.2}[kind]
    if not 0.01 <= r <= top:
        raise ValueError(f"width / size of a {kind.lower()} has to be between 0.01 and {top}")
    if kind == "Cross dipole":
        g = _split([-0.5, -r / 2, r / 2, 0.5], 1.8 * n, 0.45)
        c = np.abs((g[1:] + g[:-1]) / 2) < r / 2
        h = g.copy(); h[0] -= EDGE_END * (g[1] - g[0]); h[-1] += EDGE_END * (g[1] - g[0])
        return h, c[:, None] | c[None, :]
    if kind == "Square ring":
        g = _split([-0.5, -0.5 + r, 0.5 - r, 0.5], n, 0.45)
        c = np.abs((g[1:] + g[:-1]) / 2)
        m = np.maximum(c[:, None], c[None, :])
        return _edges(g, lambda q: q > 0.5 - r), m > 0.5 - r
    a, b = 0.5 - r, 0.5 - 2 * r                                       # ring, gap and patch
    g = _split([-0.5, -a, -b, b, a, 0.5], n, 0.45)
    c = np.abs((g[1:] + g[:-1]) / 2)
    m = np.maximum(c[:, None], c[None, :])
    return _edges(g, lambda q: (q > a) | (q < b)), (m > a) | (m < b)


def outline(kind: str, size: float, ratio: Optional[float] = None, segments: int = 36) -> List[np.ndarray]:
    """Closed outlines of the metal (n, 2) about (0, 0); a hole has the opposite direction of rotation (clockwise)"""
    s = size / 2; r = RATIO[kind] if ratio is None else float(ratio)
    sq = lambda q: np.array([[-q, -q], [q, -q], [q, q], [-q, q]])
    if kind == "Square patch":
        return [sq(s)]
    if kind == "Circular patch":
        t = np.linspace(0, 2 * np.pi, segments, endpoint=False)
        return [s * np.stack([np.cos(t), np.sin(t)], 1)]
    w = r * size
    if kind == "Cross dipole":
        q = w / 2
        return [np.array([[-q, -s], [q, -s], [q, -q], [s, -q], [s, q], [q, q], [q, s], [-q, s], [-q, q], [-s, q], [-s, -q], [-q, -q]])]
    if kind == "Square ring":
        return [sq(s), sq(s - w)[::-1]]
    return [sq(s), sq(s - w)[::-1], sq(s - 2 * w)]


# --------------------------------------------------------------------------- #
# layers
# --------------------------------------------------------------------------- #
def _sqrt(v):
    """Square root with the imaginary part <= 0 (outgoing or decaying)"""
    s = np.sqrt(np.asarray(v, complex))
    return np.where(s.imag > 0, -s, np.where((s.imag == 0) & (s.real < 0), -s, s))


def surface_impedance(sigma: Optional[float], f_ghz: float) -> complex:
    """Of a good conductor, ohm per square; None: perfect conductor"""
    return 0j if not sigma else (1 + 1j) * math.sqrt(math.pi * f_ghz * 1e9 * MU0 / sigma)


def sheet_impedance(kt2, f_ghz: float, layers: Sequence[Layer], sigma: Optional[float] = None, ground: bool = True):
    """(Z_TM, Z_TE, Gamma_TM, Gamma_TE): tangential field per sheet current, and reflection of the layers without the metal"""
    k0 = 2 * np.pi * f_ghz / C0
    kz0 = _sqrt(k0 ** 2 - kt2)
    kz0 = np.where(np.abs(kz0) < 1e-9 * k0, 1e-9 * k0, kz0)
    out, gam = [], []
    for tm in (True, False):
        y0 = k0 / kz0 / ETA0 if tm else kz0 / k0 / ETA0
        z = np.full(np.shape(kt2), surface_impedance(sigma, f_ghz)) if ground else 1 / y0
        for l in reversed(list(layers)):
            if l.h_mm <= 0:
                continue
            e = l.eps_r * (1 - 1j * l.tan_d)
            kz = _sqrt(e * k0 ** 2 - kt2); kz = np.where(np.abs(kz) < 1e-9 * k0, 1e-9 * k0, kz)
            zl = ETA0 * kz / (e * k0) if tm else ETA0 * k0 / kz
            t = 1j * np.tan(kz * l.h_mm)
            z = zl * (z + zl * t) / (zl + z * t)
        z = np.where(np.abs(z) < 1e-12, 1e-12, z)
        y = 1 / z
        out.append(1 / (y0 + y)); gam.append((y0 - y) / (y0 + y))
    return out[0], out[1], gam[0], gam[1]


# --------------------------------------------------------------------------- #
# the moment method
# --------------------------------------------------------------------------- #
def _tri(k, a):
    """Integral of (1 - t / a) exp(-j k t), t = 0 ... a"""
    s = 1j * k; x = s * a
    small = np.abs(x) < 1e-3
    xx = np.where(small, 1.0, x)
    return a * np.where(small, 0.5 - x / 6 + x * x / 24, 1 / xx - (1 - np.exp(-xx)) / xx ** 2)


class UnitCell:
    """One element in a periodic grid of px x py (mm)."""

    def __init__(self, kind: str, px: float, py: float, layers: Sequence[Layer], ratio: Optional[float] = None, sigma: Optional[float] = None,
                 n: int = 10, modes: float = 2.6, ground: bool = True):
        self.kind, self.px, self.py, self.layers, self.ratio, self.sigma = kind, float(px), float(py), tuple(layers), ratio, sigma
        self.ground, self.modes = ground, modes
        if min(self.px, self.py) <= 0:
            raise ValueError("the cell has to be larger than 0")
        if any(l.h_mm < 0 or l.eps_r < 1 or l.tan_d < 0 for l in self.layers) or (ground and sum(l.h_mm for l in self.layers) <= 0):
            raise ValueError("the layers need a thickness above 0, a permittivity of at least 1 and a loss tangent of at least 0")
        self.g, self.mask = element_mesh(kind, ratio, n)
        i, j = np.nonzero(self.mask[:-1] & self.mask[1:]); self.ix = (i, j)              # current along x across line i + 1, in row j
        i, j = np.nonzero(self.mask[:, :-1] & self.mask[:, 1:]); self.iy = (i, j)
        self.n_unknowns = len(self.ix[0]) + len(self.iy[0])
        self._fx, self._fy = self._functions(*self.ix), self._functions(*self.iy[::-1])

    def _functions(self, a, b):
        """Every rooftop as (line, width before, width after, start and end across), for size 1"""
        g, d = self.g, np.diff(self.g)
        return g[a + 1], d[a], d[a + 1], g[b], g[b + 1]

    def grating_free(self, f_ghz: float, theta_deg: float) -> bool:
        return max(self.px, self.py) * (1 + math.sin(math.radians(theta_deg))) < C0 / f_ghz

    def reflection(self, size: float, f_ghz: float, theta_deg: float = 0.0, phi_deg: float = 0.0) -> np.ndarray:
        """2 x 2 matrix: tangential reflected field (x, y) = R (tangential incident field), phase reference in the plane of the metal.
        The wave comes from the direction (theta, phi)."""
        k0 = 2 * np.pi * f_ghz / C0
        st = math.sin(math.radians(theta_deg)); kx0, ky0 = -k0 * st * math.cos(math.radians(phi_deg)), -k0 * st * math.sin(math.radians(phi_deg))
        z_tm, z_te, g_tm, g_te = sheet_impedance(np.array([kx0 ** 2 + ky0 ** 2]), f_ghz, self.layers, self.sigma, self.ground)
        c, s = math.cos(math.radians(phi_deg)), math.sin(math.radians(phi_deg))
        U = np.array([[c, -s], [s, c]])                                                  # columns: TM and TE direction of the tangential field
        dya = lambda tm, te: U @ np.diag([complex(tm[0]), complex(te[0])]) @ U.T
        R0 = dya(g_tm, g_te)
        if size <= 0:
            return R0
        g = self.g * size
        if g[-1] - g[0] > min(self.px, self.py) * (1 + 1e-9):
            raise ValueError(f"an element of {size:.4g} mm does not fit into the cell")
        d = np.diff(g)
        m = [int(math.ceil(self.modes * p / (2 * np.median(d)))) + 2 for p in (self.px, self.py)]
        m = [min(max(q, 12), 70) for q in m]
        kx = kx0 + 2 * np.pi / self.px * np.arange(-m[0], m[0] + 1); ky = ky0 + 2 * np.pi / self.py * np.arange(-m[1], m[1] + 1)

        def transform(f, k_along, k_across):                                             # of every rooftop, separable
            x0, a1, a2, lo, hi = [q[:, None] * size for q in f]
            w = hi - lo
            return (np.exp(1j * k_along * x0) * (_tri(k_along, a1) + np.conj(_tri(k_along, a2))),
                    np.exp(1j * k_across * (lo + hi) / 2) * w * np.sinc(k_across * w / (2 * np.pi)))
        Tx, Py = transform(self._fx, kx, ky); Ty, Px = transform(self._fy, ky, kx)
        (ax, bx), (ay, by) = self.ix, self.iy
        Fx = (Tx[:, :, None] * Py[:, None, :]).reshape(len(ax), -1)
        Fy = (Px[:, :, None] * Ty[:, None, :]).reshape(len(ay), -1)
        KX, KY = [q.ravel() for q in np.meshgrid(kx, ky, indexing="ij")]
        k2 = KX ** 2 + KY ** 2
        ztm, zte, _, _ = sheet_impedance(k2, f_ghz, self.layers, self.sigma, self.ground)
        q = np.where(k2 > 0, k2, 1.0)
        cc, ss, cs = np.where(k2 > 0, KX ** 2 / q, 1.0), np.where(k2 > 0, KY ** 2 / q, 0.0), KX * KY / q
        A = self.px * self.py
        Gxx, Gyy, Gxy = (ztm * cc + zte * ss) / A, (ztm * ss + zte * cc) / A, (ztm - zte) * cs / A
        Zxx = (np.conj(Fx) * Gxx) @ Fx.T; Zyy = (np.conj(Fy) * Gyy) @ Fy.T; Zxy = (np.conj(Fx) * Gxy) @ Fy.T; Zyx = (np.conj(Fy) * Gxy) @ Fx.T
        Z = np.block([[Zxx, Zxy], [Zyx, Zyy]])
        zs = surface_impedance(self.sigma, f_ghz)
        if zs:
            Z[:len(ax), :len(ax)] += zs * self._gram(d, ax, bx); Z[len(ax):, len(ax):] += zs * self._gram(d, by, ay)
        i0 = m[0] * (2 * m[1] + 1) + m[1]                                                # the plane wave itself
        F0 = np.block([[Fx[:, i0][:, None], np.zeros((len(ax), 1))], [np.zeros((len(ay), 1)), Fy[:, i0][:, None]]])
        cur = np.linalg.solve(Z, np.conj(F0) @ (np.eye(2) + R0))
        return R0 - dya(z_tm, z_te) @ (F0.T @ cur) / A

    @staticmethod
    def _gram(d, along, across):
        """Overlap integrals of the rooftops: `along` = index of the line that the current crosses, `across` = row"""
        same = across[:, None] == across[None, :]
        w = d[across][:, None]
        di = along[:, None] - along[None, :]
        own = (d[along] + d[along + 1]) / 3
        G = np.where(di == 0, own[:, None], 0.0) + np.where(di == 1, d[along][:, None] / 6, 0.0) + np.where(di == -1, d[along + 1][:, None] / 6, 0.0)
        return np.where(same, G * w, 0.0)


# --------------------------------------------------------------------------- #
# phase curves
# --------------------------------------------------------------------------- #
def size_range(kind: str, cell: float, min_size: Optional[float] = None, max_size: Optional[float] = None, gap: float = 0.0) -> Tuple[float, float]:
    top = cell - gap
    lo = 0.1 * cell if min_size is None else min_size
    hi = 0.96 * cell if max_size is None else max_size
    if kind == "Circular patch":
        top *= 0.985                                                                     # the stepped outline is a little wider than the circle
    hi = min(hi, top)
    if not 0 < lo < hi:
        raise ValueError("the smallest element has to be smaller than the largest one, and both have to fit into the cell")
    return lo, hi


def curve(cell: UnitCell, sizes, f_ghz: float, theta_deg: float = 0.0, phi_deg: float = 0.0, progress: Optional[Callable] = None) -> np.ndarray:
    """Reflection matrices (len(sizes), 2, 2)"""
    out = []
    for i, s in enumerate(np.atleast_1d(sizes)):
        out.append(cell.reflection(float(s), f_ghz, theta_deg, phi_deg))
        if progress:
            progress(i + 1, len(sizes))
    return np.array(out)


def adaptive_sizes(cell: UnitCell, lo: float, hi: float, f_ghz: float, step_deg: float = 12.0, n0: int = 17, n_max: int = 60, progress=None):
    """Sizes with at most about step_deg of phase between them (normal incidence), and the reflection of the x polarisation"""
    s = list(np.linspace(lo, hi, n0)); r = [cell.reflection(v, f_ghz)[0, 0] for v in s]
    while len(s) < n_max:
        dp = np.abs(np.angle(np.array(r[1:]) / np.array(r[:-1])))
        i = int(np.argmax(dp))
        if dp[i] <= math.radians(step_deg) or s[i + 1] - s[i] < 1e-4 * hi:
            break
        v = (s[i] + s[i + 1]) / 2
        s.insert(i + 1, v); r.insert(i + 1, cell.reflection(v, f_ghz)[0, 0])
        if progress:
            progress(len(s), n_max)
    return np.array(s), np.array(r)
