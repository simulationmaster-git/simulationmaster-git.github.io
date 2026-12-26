"""
helix_antenna.py - axial-mode helical antenna over a round ground plane, flat or with a rim (cup).

    Helix(freq, turns, ...)    sizes of the antenna for a frequency
        .solve(f)              currents at a frequency: gain, pattern, axial ratio
        .impedance(f)          input impedance, with the matching strip
        .summary(), .sweep()   main figures, and the same over frequency

Lengths are in mm, frequencies in GHz, angles in degrees.  The axis is z, the ground plane lies at z = 0 and the wire starts at (R, 0, 0).

The wire rises from the connector to the height of the strip, runs level for a fifth of a turn and then climbs with a constant pitch.  The level part
carries a strip of copper, which brings the input to 50 ohm.

Method: thin-wire method of moments (triangles, Galerkin).  The ground plane carries ring currents, one Fourier term after the other around the axis, as
Mautz and Harrington do for bodies of revolution.  The foot of the wire feeds a small patch of the plane.  The impedance is worked out over an endless
plane, where the narrow gap under the strip is exact.  helix-antenna.js on the website does the same.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

C0, ETA, K = 299.792458, 376.730313668, 2 * math.pi                           # mm x GHz, ohm, wave number for lengths in wavelengths
FLAT, STEPS, MODES, RING = 0.2, 12, 6, 0.05                                    # level part of a turn, pieces per turn, Fourier terms, width of a ring
HANDS = ("right-hand circular", "left-hand circular")


class DesignError(ValueError):
    """An input that cannot work.  The text says what to change"""


def _gauss(n: int) -> Tuple[np.ndarray, np.ndarray]:
    x, w = np.polynomial.legendre.leggauss(n); return (x + 1) / 2, w / 2


G3, G4, G16 = _gauss(3), _gauss(4), _gauss(16)


# --------------------------------------------------------------------------- #
# wire with itself.  Lengths in wavelengths from here on
# --------------------------------------------------------------------------- #
def wire_path(turns: float, circ: float, pitch: float, h: float, hand: int = 1) -> Tuple[np.ndarray, int]:
    """Corners of the wire, 12 for a turn, on a polygon with the same area as the circle.  Second: number of pieces of the level part"""
    r = circ / 2 / math.pi * math.sqrt((2 * math.pi / STEPS) / math.sin(2 * math.pi / STEPS)); s = circ * math.tan(math.radians(pitch)); m = max(1, round(FLAT * STEPS)); n = round((turns - FLAT) * STEPS)
    t = np.concatenate([np.arange(m) / m * FLAT, FLAT + np.arange(n + 1) / n * (turns - FLAT)]); P = np.stack([r * np.cos(K * t), hand * r * np.sin(K * t), h + s * np.maximum(0, t - FLAT)], 1)
    return np.concatenate([[[r, 0, 0]], P]), m


def wire_matrix(P: np.ndarray, rad: np.ndarray, image: bool) -> np.ndarray:
    """Impedances between the triangle functions at the corners (all but the last).  image: reaction with the mirror image in the plane z = 0"""
    A, D = P[:-1], P[1:] - P[:-1]; L = np.linalg.norm(D, axis=1); T = D / L[:, None]; M = len(L); x, w = G4; obs = (A[:, None] + D[:, None] * x[None, :, None]).reshape(-1, 3); a2 = (np.repeat(rad, 4)[:, None] ** 2 + rad[None] ** 2) / 2
    m = np.array([1, 1, -1.0]) if image else np.ones(3); d = obs[:, None] - (A * m)[None]; u0 = np.einsum("ijk,jk->ij", d, T * m); rho2 = np.maximum(np.einsum("ijk,ijk->ij", d, d) - u0 ** 2, 0) + a2; rho = np.sqrt(rho2)
    f0 = (np.arcsinh((L - u0) / rho) + np.arcsinh(u0 / rho)).astype(complex); f1 = (np.sqrt((L - u0) ** 2 + rho2) - np.sqrt(u0 ** 2 + rho2) + u0 * f0) / L                    # 1/R exactly, the rest by points
    for q, v in zip(x, w):
        R = np.sqrt((L * q - u0) ** 2 + rho2); g = (np.exp(-1j * K * R) - 1) / R * v * L; f0 += g; f1 += g * q
    o = (L[:, None] * w[None]).ravel()[:, None] / (4 * math.pi); s = np.tile(x, M)[:, None]; add = lambda f: (o * f).reshape(M, 4, M).sum(1)
    r00, r01, r10, r11 = add(f0), add(f1), add(s * f0), add(s * f1); tt = T @ (T * (np.array([-1, -1, 1.0]) if image else 1)).T; b = (-1 if image else 1) * r00 / K / (L[:, None] * L[None]); Z = np.zeros((M + 1, M + 1), complex); i = np.arange(M)
    for p, q, a in ((0, 0, r00 - r01 - r10 + r11), (0, 1, r01 - r11), (1, 0, r10 - r11), (1, 1, r11)):
        np.add.at(Z, (i[:, None] + p, i[None] + q), 1j * ETA * (K * tt * a - (1 if p == q else -1) * b))
    return Z[:M, :M]


# --------------------------------------------------------------------------- #
# ground plane
# --------------------------------------------------------------------------- #
def ring_kernel(rho, z, rs, zs, least, count: int) -> np.ndarray:
    """Integral of exp(-jkR)/(4 pi R) cos(n psi) over a ring, n = 0 .. count-1 (first index)"""
    g = np.sqrt(np.maximum(rho * rs, 1e-12)); d = np.sqrt((rho - rs) ** 2 + (z - zs) ** 2 + least ** 2); um = np.arcsinh(math.pi * g / d); u = um[..., None] * G16[0]; psi = (d / g)[..., None] * np.sinh(u)
    R = np.sqrt(d[..., None] ** 2 + 4 * (g[..., None] * np.sin(psi / 2)) ** 2); G = np.exp(-1j * K * R) / (4 * math.pi * R) * um[..., None] * G16[1] * (d / g)[..., None] * np.cosh(u) * 2; return np.stack([np.sum(G * np.cos(n * psi), -1) for n in range(count)])


def _parts(k: np.ndarray, n: int):
    a = abs(n); lo = a - 1 if a else 1; return k[a], (k[lo] + k[a + 1]) / 2, np.sign(n) * (k[lo] - k[a + 1]) / 2


class Plate:
    """Round plate of radius Rd with a rim of height cup, cut into rings.  Two points on every ring"""

    def __init__(self, Rd: float, cup: float = 0.0):
        n = max(5, math.ceil(Rd / RING - 1e-9)); P = [(Rd * i / n, 0.0) for i in range(n + 1)]
        if cup > 0:
            m = max(2, math.ceil(cup / RING - 1e-9)); P += [(Rd, cup * (i + 1) / m) for i in range(m)]
        P = np.array(P); M = len(P) - 1; A, D = P[:-1], P[1:] - P[:-1]; L = np.linalg.norm(D, axis=1); f = np.array([0.25, 0.75]); self.r, self.z = ((A[:, None, i] + D[:, None, i] * f).ravel() for i in (0, 1)); self.w = np.repeat(L / 2, 2); self.tr, self.tz = (np.repeat(D[:, i] / L, 2) for i in (0, 1))
        T, S, F = np.zeros((M + 1, 2 * M)), np.zeros((M + 1, 2 * M)), np.zeros((M, 2 * M))
        for i in range(M):
            T[i, 2 * i:2 * i + 2] = 0.75, 0.25; T[i + 1, 2 * i:2 * i + 2] = 0.25, 0.75; S[i, 2 * i:2 * i + 2] = -1 / L[i]; S[i + 1, 2 * i:2 * i + 2] = 1 / L[i]; F[i, 2 * i:2 * i + 2] = self.r[2 * i:2 * i + 2]
        # triangles along the profile (radius times current), constant ring currents: so a current that runs in closed loops has no charge at all,
        # and the equations have no false resonances
        self.T, self.S, self.F = T[1:M], S[1:M], F

    def react(self, r, z, Jr, Jp, Jz, dv, least, phase=None) -> Dict[int, np.ndarray]:
        """Reaction of points of current with the ring functions, for every term n.  The J are (functions, points), dv is the charge"""
        k = ring_kernel(r[:, None], z[:, None], self.r[None], self.z[None], least, MODES + 2); T, S, F = self.T * self.w, self.S * self.w, self.F * self.w; out = {}
        for n in range(-MODES, MODES + 1):
            k0, kc, ks = _parts(k, n); e = 1 if phase is None else np.exp(1j * n * phase); a, b, c, d = Jr * e, Jp * e, Jz * e, dv * e
            t = K * (a @ kc @ (T * self.tr).T + 1j * b @ ks @ (T * self.tr).T + c @ k0 @ (T * self.tz).T) - d @ k0 @ S.T / K; f = K * (-1j * a @ ks @ F.T + b @ kc @ F.T) - 1j * n / K * d @ k0 @ (F / self.r).T; out[n] = np.concatenate([t, f], 1)
        return out

    def matrices(self) -> Dict[int, np.ndarray]:
        """The plate with itself"""
        q = len(self.r); T, S, F = self.T * self.w, self.S * self.w, self.F * self.w; o = np.zeros_like(T); least = np.where(np.eye(q) > 0, 0.2231 * self.w, 0); a = self.react(self.r, self.z, T * self.tr, o, T * self.tz, S, least); b = self.react(self.r, self.z, 0 * F, F, 0 * F, 0 * F, least); c = self.react(self.r, self.z, 0 * F, 0 * F, 0 * F, F / self.r, least)
        return {n: np.concatenate([a[n], b[n] - 1j * n * c[n]]) for n in a}


def _foot(base: float, S0: float):
    """The patch of the plate that takes the current of the wire: points, current and charge"""
    s, w = (v * S0 for v in _gauss(4)); t = (np.arange(12) + 0.5) / 12 * K; S, T = (v.ravel() for v in np.meshgrid(s, t, indexing="ij")); W = (np.outer(w * s, np.full(12, K / 12))).ravel(); J = -(1 - (S / S0) ** 2) / (2 * math.pi * S) * W
    return base + S * np.cos(T), S * np.sin(T), J * np.cos(T), J * np.sin(T), W / (math.pi * S0 ** 2)


def _foot_self(S0: float) -> complex:
    u = K * S0; q = (0.135095 - 0.079577j * u - 0.072051 * u ** 2 / 2 + 0.079577j * u ** 3 / 6 + 0.098812 * u ** 4 / 24) / S0; return 1j * ETA * (K * S0 * (0.034024 + u * u / 2 * 0.003906) - q / K)


class Solution:
    """Currents for 1 V at the foot"""

    def __init__(self, P: np.ndarray, rad: np.ndarray, Rd: float, cup: float):
        M = len(P) - 1; base = P[0, 0]; plate = Plate(Rd, cup); S0 = min(0.09, 0.8 * (Rd - base), 0.8 * base); Z = wire_matrix(P, rad, False); x, w = G3; D = P[1:] - P[:-1]; X = (P[:-1, None] + D[:, None] * x[None, :, None]).reshape(-1, 3); q = np.arange(3 * M); seg = q // 3; xx, ww = np.tile(x, M), np.tile(w, M)
        F, G = np.zeros((M + 1, 3 * M)), np.zeros((M + 1, 3 * M)); F[seg, q] = (1 - xx) * ww; F[seg + 1, q] = xx * ww; G[seg, q] = -ww; G[seg + 1, q] = ww; F, G, V, a = F[:M], G[:M], D[seg], rad[seg]
        polar = lambda x, y, jx, jy: (np.hypot(x, y), np.arctan2(y, x), (jx * x + jy * y) / np.hypot(x, y), (-jx * y + jy * x) / np.hypot(x, y)); r, ph, vr, vp = polar(X[:, 0], X[:, 1], V[:, 0], V[:, 1]); B = plate.react(r, X[:, 2], F * vr, F * vp, F * V[:, 2], G, a[:, None], ph)
        fx, fy, jx, jy, ch = _foot(base, S0); r, ph, jr, jp = polar(fx, fy, jx, jy); f = plate.react(r, 0 * r, jr[None], jp[None], 0 * jr[None], ch[None], 0.2231 * plate.w[0], ph)
        for n in B:
            B[n][0] += f[n][0]
        R = np.sqrt((X[:, None, 0] - fx) ** 2 + (X[:, None, 1] - fy) ** 2 + X[:, None, 2] ** 2 + a[:, None] ** 2); g = np.exp(-1j * K * R) / (4 * math.pi * R); v = g @ ch; on = np.hypot(X[:, 0] - base, X[:, 1]) < 1e-9; z = np.sqrt(X[on, 2] ** 2 + a[on] ** 2)
        v[on] = (np.exp(-1j * K * z) - np.exp(-1j * K * np.sqrt(S0 ** 2 + z ** 2))) / (2j * K * math.pi * S0 ** 2); c = 1j * ETA * (K * (F * V[:, 0]) @ (g @ jx) + K * (F * V[:, 1]) @ (g @ jy) - G @ v / K); Z[0] += c; Z[:, 0] += c; Z[0, 0] += _foot_self(S0)
        A = plate.matrices(); sol = {n: np.linalg.solve(A[n], B[-n].T) / (2 * math.pi) for n in A}
        for n in A:
            Z -= 1j * ETA * B[n] @ sol[n]
        e = np.zeros(M, complex); e[0] = 1; I = np.linalg.solve(Z, e); self.current, self.power = I, 0.5 * I[0].real
        # all currents as points, for the far field
        m = 4 * MODES + 12; t = np.arange(m) / m * K; nt = len(plate.T); Jt = Jf = 0
        for n in A:
            c = -sol[n] @ I; wave = np.exp(1j * n * t); Jt = Jt + (c[:nt] @ plate.T)[:, None] * wave; Jf = Jf + (c[nt:] @ plate.F)[:, None] * wave
        W = plate.w[:, None] * K / m; cs, sn = np.cos(t), np.sin(t); ring = [plate.r[:, None] * cs, plate.r[:, None] * sn, np.repeat(plate.z[:, None], m, 1)]; J = [(Jt * plate.tr[:, None] * cs - Jf * sn) * W, (Jt * plate.tr[:, None] * sn + Jf * cs) * W, Jt * plate.tz[:, None] * W]
        self.points = np.concatenate([X, np.stack([fx, fy, 0 * fx], 1), np.stack([v.ravel() for v in ring], 1)]); self.J = np.concatenate([(F.T @ I)[:, None] * V, np.stack([jx, jy, 0 * jx], 1) * I[0], np.stack([v.ravel() for v in J], 1)])

    def gain(self, theta, phi=0.0) -> Tuple[np.ndarray, np.ndarray]:
        """Right-hand and left-hand circular gain as ratios.  theta from the axis"""
        th, ph = (np.radians(v) for v in np.broadcast_arrays(np.atleast_1d(np.asarray(theta, float)), np.asarray(phi, float))); st, ct, sp, cp = np.sin(th), np.cos(th), np.sin(ph), np.cos(ph); N = np.exp(1j * K * np.stack([st * cp, st * sp, ct], 1) @ self.points.T) @ self.J
        a = np.sum(N * np.stack([ct * cp, ct * sp, -st], 1), 1); b = np.sum(N * np.stack([-sp, cp, 0 * sp], 1), 1); q = ETA * K * K / (16 * math.pi) / self.power; return q * abs(a + 1j * b) ** 2, q * abs(a - 1j * b) ** 2


# --------------------------------------------------------------------------- #
# antenna
# --------------------------------------------------------------------------- #
def best_circumference(turns: float, pitch: float, radius: float) -> float:
    """Circumference in wavelengths where the gain is 0.3 dB below its peak, on the safe side of it.  Above the peak the beam falls apart quickly.
    Fitted to 2700 simulations with this program: 3 to 20 turns, 10 to 16 degrees, wire radius 0.002 to 0.01 wavelengths"""
    n, p, a = 1 / turns, (pitch - 13) / 10, math.log(min(max(radius, 0.001), 0.012) / 0.005); return 0.9687 + 1.7587 * n - 2.6987 * n * n + 0.253 * p - 0.1579 * p * n - 0.0491 * a + 0.1157 * a * n


def strip_ratio(z0: float) -> float:
    """Width / height of a strip over a plane in air for this line impedance"""
    line = lambda u: 60 * math.log(8 / u + u / 4) if u <= 1 else 120 * math.pi / (u + 1.393 + 0.667 * math.log(u + 1.444)); lo, hi = 0.05, 20.0
    for _ in range(60):
        m = (lo + hi) / 2; lo, hi = (m, hi) if line(m) > z0 else (lo, m)
    return lo


@dataclass
class Helix:
    freq: float                                                             # design frequency
    turns: int = 8
    wire: Optional[float] = None                                            # diameter of the wire, None: 0.012 wavelengths
    pitch: float = 13.0                                                     # angle of the wire to the ground plane
    hand: int = 0                                                           # 0: right-hand circular, 1: left-hand
    plate: Optional[float] = None                                           # diameter of the ground plane, None: 0.8 wavelengths
    cup: float = 0.0                                                        # height of its rim

    def __post_init__(self):
        if not (math.isfinite(self.freq) and 0.05 <= self.freq <= 30):
            raise DesignError("The frequency must be 0.05 to 30 GHz.")
        lam = self.lam = C0 / self.freq; short = lambda v: float(f"{v:.2g}"); self.wire = self.wire or short(0.012 * lam); self.plate = self.plate or short(0.8 * lam)
        if not (self.turns == int(self.turns) and 3 <= self.turns <= 20):
            raise DesignError("The number of turns must be 3 to 20.")
        if not 10 <= self.pitch <= 16:
            raise DesignError("The pitch angle must be 10 to 16 degrees.")
        for v, lo, hi, name in ((self.wire, 0.002, 0.024, "wire diameter"), (self.plate, 0.5, 1.5, "ground plane")):
            if not lo * lam * 0.995 <= v <= hi * lam * 1.005:
                raise DesignError(f"The {name} must be {lo * lam:.3g} to {hi * lam:.3g} mm at this frequency.")
        if not 0 <= self.cup <= 0.5 * lam:
            raise DesignError(f"The rim must be 0 to {0.5 * lam:.3g} mm high at this frequency.")
        self.turns = int(self.turns); c = best_circumference(self.turns, self.pitch, self.wire / 2 / lam); self.diameter = c * lam / math.pi; self.spacing = c * lam * math.tan(math.radians(self.pitch)); self.start = 0.02 * lam; self.height = self.start + (self.turns - FLAT) * self.spacing
        self.length = self.start + FLAT * math.pi * self.diameter + (self.turns - FLAT) * math.hypot(math.pi * self.diameter, self.spacing); self._match()

    # -- matching strip
    def _wire(self, f: float) -> Tuple[np.ndarray, np.ndarray]:
        lam = C0 / f; P, m = wire_path(self.turns, math.pi * self.diameter / lam, self.pitch, self.start / lam, -1 if self.hand else 1); rad = np.full(len(P) - 1, self.wire / 2 / lam); rad[1:1 + m] = 2 * self.start / lam * math.exp(-self.strip_z0 / 60); return P, rad

    def _match(self) -> None:
        """Strip that brings the input closest to 50 ohm.  As a wire it has the radius that gives the same line impedance"""
        def miss(z):
            self.strip_z0 = z; g = self.impedance(self.freq); return abs((g - 50) / (g + 50))
        lo, hi = 50.0, 130.0; q = (math.sqrt(5) - 1) / 2; a, b = hi - q * (hi - lo), lo + q * (hi - lo); fa, fb = miss(a), miss(b)
        for _ in range(9):
            if fa < fb:
                hi, b, fb = b, a, fa; a = hi - q * (hi - lo); fa = miss(a)
            else:
                lo, a, fa = a, b, fb; b = lo + q * (hi - lo); fb = miss(b)
        self.strip_z0 = (lo + hi) / 2; self.strip = (FLAT * math.pi * self.diameter, 0.89 * strip_ratio(self.strip_z0) * self.start)        # length and width; 0.89 from finite elements

    def impedance(self, f: float) -> complex:
        P, rad = self._wire(f); Z = wire_matrix(P, rad, False) + wire_matrix(P, rad, True); e = np.zeros(len(Z), complex); e[0] = 1; return complex(1 / np.linalg.solve(Z, e)[0])

    # -- results
    def solve(self, f: Optional[float] = None) -> Solution:
        f = f or self.freq; lam = C0 / f; return Solution(*self._wire(f), self.plate / 2 / lam, self.cup / lam)

    def figures(self, f: Optional[float] = None, s: Optional[Solution] = None) -> Dict[str, float]:
        """Gain on the axis in the wanted polarisation (dBic), axial ratio (dB), reflection at 50 ohm (dB)"""
        f = f or self.freq; s = s or self.solve(f); r, l = (float(v[0]) for v in s.gain(0.0)); p, q = math.sqrt(r), math.sqrt(l); z = self.impedance(f); return dict(freq=f, gain=10 * math.log10(max((r, l)[self.hand], 1e-9)), axial=20 * math.log10((p + q) / max(abs(p - q), 1e-9)), s11=20 * math.log10(max(abs((z - 50) / (z + 50)), 1e-3)), r=z.real, x=z.imag)

    def summary(self) -> Dict[str, float]:
        """Figures at the design frequency, with the beam width and the largest gain more than 100 degrees from the axis"""
        s = self.solve(); out = self.figures(self.freq, s); t = np.arange(0, 180.01, 1.5); width = []; back = 0.0
        for ph in (0, 45, 90, 135, 180, 225, 270, 315):
            g = s.gain(t, ph); v = g[self.hand]; i = int(np.argmax(v < v[0] / 2)); width.append(t[i - 1] + 1.5 * (v[i - 1] - v[0] / 2) / (v[i - 1] - v[i])); back = max(back, float((g[0] + g[1])[t > 99].max()))
        out["beamwidth"] = 2 * float(np.mean(width)); out["back"] = 10 * math.log10(back) - out["gain"]; out["kraus"] = 10.8 + 10 * math.log10((math.pi * self.diameter / self.lam) ** 2 * self.turns * self.spacing / self.lam); return out

    def sweep(self, freqs: Optional[Sequence[float]] = None, progress=None) -> List[Dict[str, float]]:
        out = []; freqs = freqs if freqs is not None else self.freq * np.arange(0.75, 1.2001, 0.025)
        for i, f in enumerate(freqs):
            if progress:
                progress(f"{f:.3f} GHz ({i + 1} of {len(freqs)})")
            out.append(self.figures(float(f)))
        return out


def band(rows: Sequence[Dict[str, float]], freq: float, key: str, level: float, above: bool) -> Optional[Tuple[Optional[float], Optional[float]]]:
    """Range around freq in which a figure stays above (or below) a level.  A missing end, None, lies outside the sweep"""
    good = lambda r: r[key] >= level if above else r[key] <= level; edge = lambda p, q: p["freq"] + (q["freq"] - p["freq"]) * (level - p[key]) / (q[key] - p[key]); i = int(np.argmin([abs(r["freq"] - freq) for r in rows]))
    if not good(rows[i]):
        return None
    a = b = i
    while a > 0 and good(rows[a - 1]):
        a -= 1
    while b < len(rows) - 1 and good(rows[b + 1]):
        b += 1
    return edge(rows[a - 1], rows[a]) if a else None, edge(rows[b], rows[b + 1]) if b < len(rows) - 1 else None
