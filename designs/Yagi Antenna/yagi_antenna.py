"""
yagi_antenna.py - Yagi antenna: a driven rod, a reflector behind it and directors in front, all in one plane on a boom.

    Yagi(freq, rods)      finds the sizes for a 50 ohm input
    .figures(f)           gain, what goes straight back, S11 and impedance at a frequency
    .summary(), .sweep(), .pattern()

Method: thin-wire method of moments with triangle functions on half of every rod, because both halves carry the same current.  Sizes are in mm and
frequencies in MHz, the solver works in wavelengths, the time factor is exp(+j w t).  The rods run along x, the beam goes along +z.

DESIGNS was found by searching for the most gain with a 50 ohm input, side lobes 15 dB and lobes behind 20 dB below the beam, and S11 below -16 dB within
1.5 % of the frequency, for rods 0.006 wavelengths thick.  tip() and boom_reactance() were fitted to full-wave simulations of a single rod.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

ETA, C0, K = 376.730313668, 299792.458, 2 * math.pi                         # ohm, mm MHz
M = 7                                                                       # unknown currents on half a rod
SIGMA = 3.5e7                                                               # aluminium, S/m
MOUNTS = ("Wood or plastic boom", "Metal boom, rods above it", "Metal boom, rods through it, insulated", "Metal boom, rods through it, touching")

# Places along the boom in 1/1000 of a wavelength, counted from the driven rod, and electrical lengths in 1/10000: reflector, driven rod, directors
DESIGNS: Dict[int, Tuple[List[int], List[int]]] = {
    3: ([-254, 0, 168], [4952, 4697, 4191]),
    4: ([-240, 0, 167, 443], [4996, 4701, 4350, 3984]),
    5: ([-199, 0, 101, 335, 630], [4869, 4811, 4511, 4363, 4116]),
    6: ([-232, 0, 141, 396, 740, 1055], [4874, 4748, 4473, 4356, 4242, 4106]),
    7: ([-228, 0, 120, 362, 719, 1091, 1426], [4897, 4778, 4513, 4365, 4263, 4169, 4129]),
    8: ([-238, 0, 123, 372, 707, 1110, 1519, 1834], [4898, 4766, 4506, 4375, 4279, 4147, 4161, 4187]),
    9: ([-242, 0, 116, 356, 701, 1082, 1514, 1911, 2234], [4876, 4777, 4525, 4378, 4287, 4183, 4127, 4154, 4203]),
    10: ([-242, 0, 120, 360, 705, 1093, 1502, 1932, 2341, 2670], [4868, 4784, 4526, 4391, 4285, 4196, 4150, 4094, 4139, 4229]),
    11: ([-250, 0, 127, 370, 725, 1109, 1526, 1944, 2388, 2797, 3141], [4866, 4777, 4523, 4385, 4278, 4195, 4148, 4098, 4069, 4118, 4207]),
    12: ([-225, 0, 107, 339, 683, 1062, 1465, 1886, 2319, 2753, 3172, 3519], [4876, 4826, 4548, 4413, 4298, 4228, 4173, 4123, 4083, 4068, 4103, 4222]),
    13: ([-202, 0, 94, 315, 651, 1023, 1420, 1837, 2268, 2706, 3141, 3564, 3929], [4875, 4881, 4574, 4435, 4318, 4247, 4192, 4143, 4102, 4074, 4068, 4099, 4216]),
    14: ([-211, 0, 100, 322, 662, 1036, 1432, 1847, 2277, 2716, 3159, 3598, 4025, 4396], [4869, 4864, 4577, 4432, 4317, 4247, 4195, 4149, 4106, 4072, 4050, 4050, 4086, 4206]),
    15: ([-218, 0, 106, 329, 670, 1049, 1445, 1857, 2285, 2723, 3168, 3615, 4057, 4488, 4865], [4865, 4845, 4579, 4430, 4315, 4246, 4197, 4154, 4113, 4077, 4048, 4032, 4035, 4072, 4191]),
    16: ([-227, 0, 111, 336, 678, 1059, 1456, 1868, 2293, 2730, 3175, 3625, 4075, 4521, 4956, 5337], [4860, 4832, 4581, 4426, 4313, 4245, 4198, 4157, 4119, 4082, 4050, 4026, 4014, 4020, 4059, 4176]),
    17: ([-236, 0, 116, 346, 688, 1072, 1471, 1882, 2305, 2738, 3188, 3638, 4088, 4538, 4988, 5432, 5812], [4853, 4821, 4581, 4421, 4310, 4243, 4198, 4161, 4124, 4085, 4050, 4029, 4013, 4002, 4004, 4044, 4167]),
    18: ([-246, 0, 123, 359, 702, 1090, 1492, 1903, 2321, 2757, 3207, 3657, 4107, 4557, 5007, 5457, 5907, 6297], [4844, 4801, 4577, 4414, 4306, 4239, 4197, 4163, 4127, 4085, 4052, 4033, 4019, 4007, 3997, 3995, 4027, 4144]),
    19: ([-253, 0, 128, 371, 714, 1105, 1511, 1924, 2339, 2772, 3222, 3672, 4122, 4573, 5023, 5473, 5923, 6373, 6778], [4845, 4786, 4573, 4407, 4301, 4234, 4193, 4163, 4130, 4089, 4055, 4038, 4026, 4017, 4007, 3997, 3989, 4004, 4096]),
    20: ([-250, 0, 128, 371, 712, 1104, 1513, 1929, 2344, 2769, 3219, 3670, 4120, 4570, 5021, 5471, 5921, 6371, 6821, 7232], [4859, 4761, 4570, 4409, 4302, 4232, 4190, 4162, 4134, 4095, 4057, 4041, 4032, 4025, 4017, 4008, 3994, 3977, 3975, 4042])
}
REF = 0.003                                                                 # radius of the rods in the table (wavelengths)


class DesignError(ValueError):
    """An input that does not give an antenna"""


def _gauss(n: int) -> Tuple[np.ndarray, np.ndarray]:
    x, w = np.polynomial.legendre.leggauss(n); return (x + 1) / 2, w / 2


G2, G4 = _gauss(2), _gauss(4)


def tip(a: float) -> float:
    """A solid rod with flat ends acts longer than the thin wire of this solver, by this much at each end (wavelengths).  a: radius"""
    l = math.log(a / 0.004); return 0.003748 - 0.001287 * a / 0.004 + 0.001961 * l + 0.000394 * l * l


# --------------------------------------------------------------------------- #
# solver
# --------------------------------------------------------------------------- #
def _pair(hi: float, hj: float, d: float, own: bool) -> np.ndarray:
    """Reaction of the functions of two rods (M, M).  d: distance, or the radius for a rod with itself"""
    X, W = G4 if own or d < 0.12 else G2; Li, Lj = hi / M, hj / M; p = np.arange(M); z = Li * (p[:, None] + X)
    u = np.stack([z, -z])[..., None] - Lj * p                                # (sign, piece of i, point, piece of j): place along the piece of j
    v = Lj * X - u[..., None]; R = np.sqrt(v * v + d * d); near = own & (abs(u - Lj / 2) < 2.6 * max(Li, Lj)); g = (np.exp(-1j * K * R) - near[..., None]) * W * Lj / R; f0, f1 = g.sum(-1), (g * X).sum(-1)
    if own:                                                                 # near by, 1/R is integrated exactly and only the rest by points
        s = np.arcsinh((Lj - u) / d) + np.arcsinh(u / d); f0 = f0 + near * s; f1 = f1 + near * (np.sqrt((Lj - u) ** 2 + d * d) - np.sqrt(u * u + d * d) + u * s) / Lj
    w = W * Li / (4 * math.pi); e = np.stack([1 - X, X]); a, b = f0[0] + f0[1], f1[0] + f1[1]; dd = np.einsum("paq,a->pq", f0[0] - f0[1], w) / (Li * Lj); Z = np.zeros((M + 1, M + 1), complex)
    for i in (0, 1):                                                        # function 0 falls along a piece, function 1 rises
        for j, f in ((0, a - b), (1, b)):
            Z[i:M + i, j:M + j] += 2j * ETA * (K * np.einsum("paq,a->pq", f, w * e[i]) - (1 if i == j else -1) * dd / K)
    return Z[:M, :M]


class Currents:
    """Currents for 1 V in the middle of the rod `fed`.  x: places, h: electrical half-lengths, a: radius (wavelengths), loss: surface resistance (ohm)"""

    def __init__(self, x: Sequence[float], h: Sequence[float], a: float, loss: float = 0.0, fed: int = 1):
        n = len(x); Z = np.zeros((n, M, n, M), complex)
        for i in range(n):
            for j in range(i, n):
                Z[i, :, j, :] = q = _pair(h[i], h[j], a if i == j else abs(x[i] - x[j]), i == j)
                if i != j:
                    Z[j, :, i, :] = q.T
            s = 2 * (1 + 1j) * loss / (K * a) * h[i] / M / 6; Z[i, :, i, :] += s * (np.diag([2.0] + [4.0] * (M - 1)) + np.eye(M, k=1) + np.eye(M, k=-1))
        e = np.zeros(n * M, complex); e[fed * M] = 1; self.I = np.linalg.solve(Z.reshape(n * M, n * M), e).reshape(n, M); self.x, self.h, self.y = np.asarray(x, float), np.asarray(h, float), complex(self.I[fed, 0])

    def gain(self, angle, across: bool = False) -> np.ndarray:
        """Gain as a ratio at an angle (degrees) from the beam, in the plane of the rods or across it"""
        t = np.radians(np.atleast_1d(np.asarray(angle, float))); q = 0 * t if across else K * np.sin(t); L = self.h[:, None] / M; n = np.arange(M); w = L[..., None] * np.sinc(L * q / K)[:, None] ** 2 * np.cos((L * n)[..., None] * q) * np.where(n, 2.0, 1.0)[:, None]
        F = np.sum(np.einsum("im,imt->it", self.I, w) * np.exp(1j * K * self.x[:, None] * np.cos(t)), 0); return ETA * K * K / (4 * math.pi) * abs(F) ** 2 * (1.0 if across else np.cos(t) ** 2) / self.y.real


def reactance(h: float, a: float) -> float:
    """Of one rod alone, in its middle (ohm).  h: electrical half-length"""
    return (1 / Currents([0.0], [h], a, fed=0).y).imag


def length_for(x: float, a: float) -> float:
    """Electrical half-length with this reactance"""
    lo, hi = 0.1, 0.3
    for _ in range(40):
        m = (lo + hi) / 2; lo, hi = (m, hi) if reactance(m, a) < x else (lo, m)
    return (lo + hi) / 2


def boom_reactance(mount: int, a: float, boom: float, rise: float = 0.0) -> float:
    """A metal boom makes a rod act shorter, like a negative reactance (ohm) in its middle.  Fitted to finite element simulations with square tubes 0.01 to 0.06
    wavelengths wide.  a: radius of the rod, boom: width, rise: middle of the rod above the top of the boom (wavelengths)"""
    l = math.log(2 * a / boom); s = rise / boom + 0.5; return [0.0, -ETA * boom * (0.72 / s + 0.083 / s ** 3 - 3.77 * boom / s), -ETA * boom * (0.993 - 0.139 * l - 7.95 * boom), -ETA * boom * (1.215 - 0.666 * l - 10.82 * boom)][mount]


# --------------------------------------------------------------------------- #
# antenna
# --------------------------------------------------------------------------- #
def usual_rod(f: float) -> float:
    d = 0.006 * C0 / f; return 12.0 if d > 12 else float(math.floor(d + 0.5)) if d > 3 else max(0.5, math.floor(2 * d + 0.5) / 2)


def usual_boom(f: float) -> float:
    return 30.0 if f < 100 else 20.0 if f < 300 else 15.0 if f < 1000 else 10.0 if f < 1500 else 6.0


@dataclass
class Yagi:
    freq: float                                                             # design frequency
    rods: int = 7                                                           # with the reflector and the driven rod
    rod: Optional[float] = None                                             # diameter, None: suits the frequency
    mount: int = 0                                                          # see MOUNTS
    boom: Optional[float] = None                                            # width of the square boom, None: suits the frequency

    def __post_init__(self):
        if not (math.isfinite(self.freq) and 50 <= self.freq <= 3000):
            raise DesignError("The frequency must be 50 to 3000 MHz.")
        if not (self.rods == int(self.rods) and 3 <= self.rods <= 20):
            raise DesignError("The number of rods must be 3 to 20.")
        lam = self.lam = C0 / self.freq; self.rods = int(self.rods); self.rod = self.rod or usual_rod(self.freq); self.boom = self.boom or usual_boom(self.freq)
        if not 0.001 * lam * 0.995 <= self.rod <= 0.016 * lam * 1.005:
            raise DesignError(f"The rods must be {0.001 * lam:.2g} to {0.016 * lam:.2g} mm thick at this frequency.")
        if self.mount not in range(4):
            raise DesignError("The mounting must be 0 to 3.")
        low = max(1.6 * self.rod, 4.0); high = 60.0 if not self.mount else min(60.0, 0.06 * lam)
        if not low * 0.995 <= self.boom <= high * 1.005:
            raise DesignError(f"The boom must be {low:.2g} to {high:.2g} mm wide" + (" at this frequency." if low <= high else ": choose thinner rods or a boom of wood or plastic."))
        a = self.rod / 2 / lam; x, l = DESIGNS[self.rods]; self.place = [v / 1000 for v in x]; self.e = [length_for(reactance(v / 20000, REF), a) for v in l]; self._match(a)
        self.rise = max(self.boom / 2, self.rod / 2 + 1.2)                  # middle of the rods above the boom, if they do not go through it
        cut = lambda h: length_for(reactance(h, a) - boom_reactance(self.mount, a, self.boom / lam, self.rise / lam), a) if self.mount else h
        self.cut = [2 * lam * ((h if i == 1 else cut(h)) - tip(a)) for i, h in enumerate(self.e)]; self.x = [(p - self.place[0]) * lam for p in self.place]
        self.gap = float(min(15, max(2, math.floor(0.015 * lam + 0.5)))); self.end = float(max(math.floor(0.02 * lam + 0.5), math.ceil(self.boom))); self.length = self.x[-1] + 2 * self.end        # between the halves of the driven rod, boom beyond the outer rods

    def _match(self, a: float) -> None:
        """Length of the driven rod with the least reflection"""
        def miss(h):
            self.e[1] = h; z = 1 / Currents(self.place, self.e, a).y; return abs((z - 50) / (z + 50))
        q = (math.sqrt(5) - 1) / 2; lo, hi = self.e[1] * 0.93, self.e[1] * 1.07; u, v = hi - q * (hi - lo), lo + q * (hi - lo); fu, fv = miss(u), miss(v)
        for _ in range(24):
            if fu < fv:
                hi, v, fv = v, u, fu; u = hi - q * (hi - lo); fu = miss(u)
            else:
                lo, u, fu = u, v, fv; v = lo + q * (hi - lo); fv = miss(v)
        self.e[1] = (lo + hi) / 2

    # -- results
    def solve(self, f: Optional[float] = None) -> Currents:
        f = f or self.freq; s = f / self.freq; a = self.rod / 2 / self.lam; shift = tip(a * s) - tip(a) * s
        return Currents([p * s for p in self.place], [h * s + shift for h in self.e], a * s, math.sqrt(math.pi * f * 1e6 * 4e-7 * math.pi / SIGMA))

    def figures(self, f: Optional[float] = None, s: Optional[Currents] = None) -> Dict[str, float]:
        """Gain (dBi), what goes straight back (dB below the gain) and S11 (dB)"""
        f = f or self.freq; s = s or self.solve(f); z = 1 / s.y; g = _db(s.gain([0, 180])); return {"freq": f, "gain": float(g[0]), "back": float(g[0] - g[1]), "s11": 20 * math.log10(max(abs((z - 50) / (z + 50)), 1e-3)), "r": z.real, "x": z.imag}

    def pattern(self, step: float = 1.0) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Angles from 0 to 180 degrees, gain in dBi in the plane of the rods and across it"""
        s = self.solve(); t = np.arange(0, 180 + step / 2, step); return t, _db(s.gain(t)), _db(s.gain(t, True))

    def summary(self) -> Dict[str, float]:
        """Figures at the design frequency, with the beam widths, the strongest side lobe (first 90 degrees) and the strongest lobe behind"""
        out = self.figures(); t, *cuts = self.pattern(0.5); side = back = -99.0
        for key, y in zip(("along", "across"), cuts):
            i = 1
            while i < len(y) and y[i] > y[0] - 3.0103:
                i += 1
            out[key] = 2 * float(t[i - 1] + 0.5 * (y[i - 1] - y[0] + 3.0103) / (y[i - 1] - y[i]))
            while i < len(y) - 1 and not (y[i] <= y[i - 1] and y[i] < y[i + 1]):          # the first dip
                i += 1
            for k in range(i, len(y)):
                if t[k] >= 90:
                    back = max(back, y[k])
                elif y[k] >= y[k - 1] and y[k] >= y[k + 1]:
                    side = max(side, y[k])
        out["side"], out["behind"] = float(out["gain"] - side), float(out["gain"] - back); return out

    def sweep(self, freqs: Optional[Sequence[float]] = None, progress: Optional[Callable[[str], None]] = None) -> List[Dict[str, float]]:
        """Figures from 6 % below to 6 % above the design frequency"""
        out = []
        for f in freqs if freqs is not None else [self.freq * (1 + 0.005 * i) for i in range(-12, 13)]:
            if progress:
                progress(f"{f:.4g} MHz")
            out.append(self.figures(f))
        return out


def _db(v) -> np.ndarray:
    return 10 * np.log10(np.maximum(v, 1e-9))


def band(rows: Sequence[Dict[str, float]], f: float, key: str, level: float, above: bool = False) -> Optional[Tuple[Optional[float], Optional[float]]]:
    """Range around f in which a figure stays above (or below) a level.  An end that lies outside the calculated range is None"""
    good = lambda r: r[key] >= level if above else r[key] <= level; edge = lambda a, b: a["freq"] + (b["freq"] - a["freq"]) * (level - a[key]) / (b[key] - a[key]); i = min(range(len(rows)), key=lambda k: abs(rows[k]["freq"] - f))
    if not good(rows[i]):
        return None
    a = b = i
    while a > 0 and good(rows[a - 1]):
        a -= 1
    while b < len(rows) - 1 and good(rows[b + 1]):
        b += 1
    return edge(rows[a - 1], rows[a]) if a else None, edge(rows[b], rows[b + 1]) if b < len(rows) - 1 else None
