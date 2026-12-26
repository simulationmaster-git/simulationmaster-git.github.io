"""
cassegrain_antenna.py - Cassegrain dish: a paraboloid, a hyperboloid subreflector and a feed that looks at the subreflector.

    Cassegrain(freq, diameter, ...)    geometry for a frequency and a dish
        .solve()                       currents: gain, efficiencies, pattern
        .sidelobes()                   sidelobe peaks against the lines of Recommendations ITU-R S.580 and S.465

The axis is z, the vertex of the dish lies at z = 0 and the dish looks up.  Sizes are in mm (only the diameter of the dish is entered in m), frequencies in
GHz, angles in degrees.

Geometry: the subreflector is a hyperboloid.  One of its foci is the focus F1 of the dish, the other one, F2, is the place of the feed.  The angle under
which the feed sees the edge of the subreflector fixes the magnification M = tan(rim angle / 2) / tan(feed angle / 2).  The antenna then works like a single
dish with M times the focal length.

Method: physical optics on bodies of revolution.  The feed drives currents on the subreflector, and their near field drives currents on the dish.  All
fields vary with cos(phi) or sin(phi), so only the profiles are cut into rings.  The far field is the sum of the feed, of both currents and of the currents that
the finished beam drives on the subreflector.  The last ones are the blockage.  cassegrain-antenna.js on the website does the same.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

C0, ETA, K = 299.792458, 376.730313668, 2 * math.pi                           # mm x GHz, ohm, wave number for lengths in wavelengths
WIDE = 30.0                                                                    # the pattern is worked out up to this angle
Triple = Tuple[np.ndarray, np.ndarray, np.ndarray]


class DesignError(ValueError):
    """An input that cannot work.  The text says what to change"""


# --------------------------------------------------------------------------- #
# mathematics.  Lengths in wavelengths
# --------------------------------------------------------------------------- #
def bessel(x: np.ndarray) -> Triple:
    """J0, J1 and J2 for x >= 0: power series up to 8, Hankel's series beyond"""
    x = np.asarray(x, float); out = [np.empty_like(x) for _ in range(3)]; low = x < 8; a, y = x[low], x[~low]; u = a * a / 4
    for v in (0, 1, 2):
        s = np.ones_like(u)
        for k in range(26, 0, -1):
            s = 1 - u / (k * (k + v)) * s
        out[v][low] = s * (1, a / 2, u / 2)[v]
    for v in (0, 1):
        m, z = 4 * v * v, 8 * y; t, P, Q = np.ones_like(y), np.ones_like(y), np.zeros_like(y)
        for k in range(1, 10):                                                # P: even terms, Q: odd terms, signs + - - + ...
            t = t * (m - (2 * k - 1) ** 2) / (k * z)
            if k % 2:
                Q = Q + (1 if k % 4 == 1 else -1) * t
            else:
                P = P + (1 if k % 4 == 0 else -1) * t
        c = y - v * math.pi / 2 - math.pi / 4; out[v][~low] = np.sqrt(2 / math.pi / y) * (P * np.cos(c) - Q * np.sin(c))
    out[2][~low] = 2 * out[1][~low] / y - out[0][~low]; return out[0], out[1], out[2]


def _nodes(n: int) -> Tuple[np.ndarray, np.ndarray]:
    x, w = np.polynomial.legendre.leggauss(n); return (x + 1) / 2, w / 2


@dataclass
class Rings:
    """Profile cut into rings: radius, height, slope, weight (with the length of the profile and the radius)"""
    r: np.ndarray
    z: np.ndarray
    d: np.ndarray
    w: np.ndarray


def current(H: Triple, s: Rings, up: bool) -> Triple:
    """J = 2 n x H as (rho cos, phi sin, z cos) from H as (rho sin, phi cos, z sin).  up: the lit side looks towards +z"""
    n = np.sqrt(1 + s.d ** 2); nr, nz = (-s.d / n, 1 / n) if up else (s.d / n, -1 / n); return -2 * nz * H[1], 2 * (nz * H[0] - nr * H[2]), 2 * nr * H[1]


def near(s: Rings, J: Triple, r: np.ndarray, z: np.ndarray) -> Triple:
    """Magnetic field of the currents at the rings (r, z)"""
    out = np.zeros((3, len(r)), complex); a, b, c = (v * s.w for v in J)
    for i in range(len(r)):
        dz = z[i] - s.z; far = float(np.max(K * s.r * r[i] / np.sqrt(dz ** 2 + (r[i] - s.r) ** 2 + 2 * r[i] * s.r))); n = int((2 * far + 6 * (2 * far) ** (1 / 3) + 16) / 2) // 2 * 1 + 9; q = np.cos(np.arange(n + 1) * math.pi / n); w = np.full(n + 1, 2 * math.pi / n); w[0] = w[-1] = math.pi / n
        R = np.sqrt((r[i] - s.r)[:, None] ** 2 + 2 * r[i] * s.r[:, None] * (1 - q) + dz[:, None] ** 2); k = (1 + 1j * K * R) * np.exp(-1j * K * R) / (4 * math.pi * R ** 3) * w; k0 = k.sum(1); k1 = k @ q; k2 = k @ q ** 2; k3 = k @ q ** 3; t = k0 - k2; e = b * k2 - a * t
        out[0, i] = np.sum(dz * e - c * s.r * t); out[1, i] = np.sum(c * (r[i] * k1 - s.r * k2) - dz * (a * k2 - b * t)); out[2, i] = np.sum((a + b) * s.r * (k1 - k3) - r[i] * e + s.r * (b * k3 - a * (k1 - k3)))
    return out[0], out[1], out[2]


def far(s: Rings, J: Triple, th: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Far field: E_theta / cos(phi) and E_phi / sin(phi)"""
    A, B = np.empty(len(th), complex), np.empty(len(th), complex); a, b, c = (v * s.w for v in J); step = max(1, 2000000 // len(s.r))
    for i in range(0, len(th), step):
        st, ct = np.sin(th[i:i + step])[:, None], np.cos(th[i:i + step])[:, None]; j0, j1, j2 = bessel(K * s.r * st); q = np.exp(1j * K * s.z * ct); p, m = j0 - j2, j0 + j2
        A[i:i + step] = np.sum(q * (ct * (a * p - b * m) - 2j * st * c * j1), 1); B[i:i + step] = np.sum(q * (b * p - a * m), 1)
    f = -1j * K * ETA / 4; return f * A, f * B


# --------------------------------------------------------------------------- #
# antenna
# --------------------------------------------------------------------------- #
def best_subreflector(size: float, fd: float, feed_angle: float, taper: float) -> float:
    """Diameter (in the unit of size, the dish diameter in wavelengths) for the highest efficiency: diffraction against blockage.  P.-S. Kildal, "The effects of
    subreflector diffraction on the aperture efficiency of a conventional Cassegrain antenna", IEEE Trans. Antennas Propag. 31, 1983"""
    rim = 2 * math.atan(1 / 4 / fd); return size * (math.cos(math.radians(feed_angle) / 2) ** 4 / ((4 * math.pi) ** 2 * math.sin(rim)) * 10 ** (-taper / 10) / size) ** 0.2


def itu_line(angle):
    """Gain in dBi that sidelobe peaks should stay below: 29 - 25 log(angle) up to 20 degrees (S.580), then level until it meets 32 - 25 log(angle) (S.465)"""
    a = np.asarray(angle, float); return np.where(a <= 20, 29 - 25 * np.log10(np.maximum(a, 1e-3)), np.minimum(-3.5, np.where(a < 48, 32 - 25 * np.log10(np.maximum(a, 1e-3)), -10)))


@dataclass
class Cassegrain:
    freq: float                                                             # GHz
    diameter: float                                                         # dish, in m
    fd: float = 0.35                                                        # focal length / diameter of the dish
    feed_angle: float = 15.0                                                # half angle under which the feed sees the subreflector
    taper: float = 12.0                                                     # the feed is this much weaker at the edge of the subreflector (dB)
    sub: Optional[float] = None                                             # diameter of the subreflector in mm, None: the best one
    rms: float = 0.0                                                        # surface error (mm)
    struts: float = 0.0                                                     # share of the dish that the supports block (%)

    def __post_init__(self):
        if not (math.isfinite(self.freq) and 0.5 <= self.freq <= 100):
            raise DesignError("The frequency must be 0.5 to 100 GHz.")
        lam = self.lam = C0 / self.freq; self.D = 1000 * self.diameter; size = self.D / lam
        if not 49.99 <= size <= 1500.1:
            raise DesignError(f"The dish must be {50 * lam / 1000:.3g} to {1500 * lam / 1000:.4g} m wide at this frequency (50 to 1500 wavelengths).")
        for v, lo, hi, name in ((self.fd, 0.25, 0.6, "f/D of the dish"), (self.feed_angle, 8, 40, "feed angle"), (self.taper, 6, 25, "edge taper"), (self.struts, 0, 15, "share of the supports")):
            if not lo <= v <= hi:
                raise DesignError(f"The {name} must be {lo} to {hi}.")
        if not 0 <= self.rms <= lam / 15:
            raise DesignError(f"The surface error must be 0 to {lam / 15:.2g} mm at this frequency.")
        self.auto = self.sub is None; self.sub = self.sub if self.sub is not None else max(5 * lam, best_subreflector(size, self.fd, self.feed_angle, self.taper) * lam)
        if not 4 * lam * 0.999 <= self.sub <= min(0.25 * self.D, 150 * lam):
            raise DesignError(f"The subreflector must be {4 * lam:.3g} to {min(0.25 * self.D, 150 * lam):.4g} mm wide.")
        te = math.radians(self.feed_angle); self.F = self.fd * self.D; self.rim = 2 * math.atan(self.D / 4 / self.F); self.M = math.tan(self.rim / 2) / math.tan(te / 2); self.ecc = (self.M + 1) / (self.M - 1); R = self.sub / 2
        self.a = R * (self.ecc * math.cos(te) - 1) / ((self.ecc ** 2 - 1) * math.sin(te)); self.c = self.ecc * self.a; self.b2 = self.c ** 2 - self.a ** 2
        self.depth = self.D ** 2 / 16 / self.F; self.feed_z = self.F - 2 * self.c; self.sub_z = self.F - self.c + self.a; self.sub_depth = float(self.sub_profile(R)[0]) - self.sub_z; self.n = self.taper / -20 / math.log10(math.cos(te))
        # the smallest horn with this taper: the main mode of a corrugated horn, J0(2.405 r / radius) across its opening
        lo, hi = 0.5, 5.4; want = 10 ** (-self.taper / 20)
        for _ in range(50):
            u = (lo + hi) / 2; lo, hi = (u, hi) if float(bessel(np.array([u]))[0][0]) / (1 - (u / 2.404826) ** 2) > want else (lo, u)
        self.horn = lo / math.pi / math.sin(te) * lam; self.horn_shadow = 4 * self.F * math.tan(math.atan(self.horn / 2 / (self.F - self.feed_z)) / 2)

    # -- profiles, mm
    def dish_profile(self, r):
        r = np.asarray(r, float); return r * r / 4 / self.F, r / 2 / self.F

    def sub_profile(self, r):
        r = np.asarray(r, float); s = np.sqrt(1 + r * r / self.b2); return self.F - self.c + self.a * s, self.a * r / self.b2 / s

    def ray(self, angle: float) -> List[Tuple[float, float]]:
        """Points (r, z) of the ray that leaves the feed under this angle (degrees): feed, subreflector, dish, height of the rim"""
        t = math.radians(angle); p = self.b2 / (self.c * math.cos(t) - self.a); s = (p * math.sin(t), self.feed_z + p * math.cos(t)); q = 2 * math.atan(self.M * math.tan(t / 2)); r = 2 * self.F * math.tan(q / 2); return [(0.0, self.feed_z), s, (r, float(self.dish_profile(r)[0])), (r, max(self.depth, s[1]))]

    # -- fields, in wavelengths
    def _rings(self, R: float, profile, n: int) -> Rings:
        x, w = _nodes(n); r = x * R / self.lam; z, d = profile(r * self.lam); return Rings(r, z / self.lam, d, w * R / self.lam * np.sqrt(1 + d * d) * r)

    def _feed(self, r: np.ndarray, z: np.ndarray) -> Triple:
        """H of the feed: cos(theta)^n, the same in all planes"""
        dz = z - self.feed_z / self.lam; R = np.hypot(r, dz); c, s = dz / R, r / R; h = c ** self.n * np.exp(-1j * K * R) / R / ETA; return h * c, h, -h * s

    def _prepare(self) -> None:
        if hasattr(self, "parts"):
            return
        lam = self.lam; size, small = self.D / lam, self.sub / lam; F = self.F / lam
        dish = self._rings(self.D / 2, self.dish_profile, math.ceil(0.62 * math.pi * size / 2 + 0.02 * size) + 24); sub = self._rings(self.sub / 2, self.sub_profile, math.ceil(1.35 * math.pi * small) + 16); J1 = current(self._feed(sub.r, sub.z), sub, False)
        # field on the dish.  Without the phase of the way from F1 it is smooth: it is worked out at a few points and drawn through them
        m = min(len(dish.r), math.ceil(4.2 * small) + 24); x, wx = _nodes(m); to = lambda r, z: np.exp(1j * K * np.hypot(r, F - z)); rc = x * size / 2; zc = rc ** 2 / 4 / F; H = [v * to(rc, zc) for v in near(sub, J1, rc, zc)]
        if m < len(dish.r):
            v = (-1.0) ** np.arange(len(x)) * np.sqrt(x * (1 - x) * wx); d = dish.r[:, None] / (size / 2) - x; d = np.where(d == 0, 1e-300, d); q = v / d; q /= q.sum(1)[:, None]; H = [q @ h for h in H]
        else:
            H = [np.asarray(h) for h in H]
        H = tuple(h / to(dish.r, dish.z) for h in H); J2 = current(H, dish, True)
        # the finished beam meets the subreflector on its way out: the field on the dish at the same radius, reflected and carried up as a plane wave
        zu = sub.r ** 2 / 4 / F; a, b, c = near(sub, J1, sub.r, zu); d = sub.r / 2 / F; n = np.sqrt(1 + d * d); nr, nz = -d / n, 1 / n; hn = nr * a + nz * c; up = np.exp(-1j * K * (sub.z - zu)); J3 = current(((a - 2 * hn * nr) * up, b * up, (c - 2 * hn * nz) * up), sub, False)
        self.parts = ((dish, J2), (sub, tuple(p + q for p, q in zip(J1, J3)))); self.field, self.gain0 = H, 2 * (2 * self.n + 1)

    def _pattern(self, th: np.ndarray, only_dish: bool = False) -> Tuple[np.ndarray, np.ndarray]:
        """Co-polar and cross-polar field for circular polarisation, so that gain = |field|^2"""
        self._prepare(); th = np.radians(np.asarray(th, float)); A = B = 0
        for s, J in self.parts[:1] if only_dish else self.parts:
            p, q = far(s, J, th); A = A + p; B = B + q
        if not only_dish:
            g = np.maximum(np.cos(th), 0) ** self.n * np.exp(1j * K * self.feed_z / self.lam * np.cos(th)); A = A + g; B = B - g
        f = math.sqrt(self.gain0) / 2; return f * (A - B), f * (A + B)

    def gain(self, th) -> np.ndarray:
        """Co-polar gain in dBi at angles from the axis (degrees), without surface errors and supports"""
        return 10 * np.log10(np.maximum(abs(self._pattern(np.atleast_1d(th))[0]) ** 2, 1e-9))

    def solve(self) -> Dict[str, float]:
        """Gain and efficiencies (ratios).  The product of the efficiencies is the total one"""
        self._prepare(); size = self.D / self.lam; full = (math.pi * size) ** 2; dish = self.parts[0][0]; a, b, c = self.field; F = self.F / self.lam; r1 = np.hypot(dish.r, F - dish.z); slant = (F - dish.z + dish.d * dish.r) / r1 / np.sqrt(1 + dish.d ** 2)
        got = float(math.pi * ETA / 2 * np.sum((abs(a) ** 2 + abs(b) ** 2 + abs(c) ** 2) * slant * dish.w) * ETA * (2 * self.n + 1) / math.pi); sub = 1 - math.cos(math.radians(self.feed_angle)) ** (2 * self.n + 1); alone = abs(self._pattern([0.0], True)[0][0]) ** 2; all_ = abs(self._pattern([0.0])[0][0]) ** 2
        e = dict(past_sub=sub, past_dish=got / sub, illumination=alone / full / got, blockage=all_ / alone, supports=(1 - self.struts / 100) ** 2, surface=math.exp(-(4 * math.pi * self.rms / self.lam) ** 2)); e["total"] = math.prod(e.values()); e["gain"] = 10 * math.log10(e["total"] * full)
        t = np.linspace(0, 4.5 * 57.3 / size, 451); g = self.gain(t); i = int(np.argmax(g < g[0] - 3.0103)); e["beamwidth"] = 2 * float(t[i - 1] + (t[i] - t[i - 1]) * (g[i - 1] - g[0] + 3.0103) / (g[i - 1] - g[i])); k = next((j for j in range(i, len(g) - 1) if g[j] > g[j - 1] and g[j] >= g[j + 1]), len(g) - 1); e["sidelobe"], e["sidelobe_angle"] = float(g[k] - g[0]), float(t[k]); return e

    def sidelobes(self) -> Dict[str, object]:
        """Peaks of the sidelobes from 1 degree (or 100 wavelengths / diameter) to 30 degrees, and the share of the peaks up to 20 degrees that lies below the line"""
        size = self.D / self.lam; first = max(1.0, 100 / size); step = 57.3 / size / 6; t = np.arange(first - step, WIDE + 2 * step, step); g = self.gain(t); i = np.where((g[1:-1] > g[:-2]) & (g[1:-1] >= g[2:]))[0] + 1; p = (g[i - 1] - g[i + 1]) / 2 / (g[i - 1] - 2 * g[i] + g[i + 1])
        at, top = t[i] + p * step, g[i] - (g[i - 1] - g[i + 1]) * p / 4; keep = (at >= first) & (at <= WIDE); at, top = at[keep], top[keep]; m = at <= 20; over = top - itu_line(at); return dict(angle=at, gain=top, line=itu_line(at), first=first, share=float(np.mean(over[m] <= 0)) if m.any() else 1.0, worst=float(over[m].max()) if m.any() else -99.0, worst_angle=float(at[m][np.argmax(over[m])]) if m.any() else 0.0)
