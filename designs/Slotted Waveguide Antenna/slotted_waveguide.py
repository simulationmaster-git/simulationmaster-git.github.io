"""
slotted_waveguide.py - antenna made of tilted slots in the narrow wall of a rectangular waveguide.

    Guide, Slot                 the waveguide and its slots, with the same four numbers per slot as the MATLAB version
    read_slots, write_slots     slot file
    design(...)                 position, tilt and depth of every slot for a frequency, a number of slots and a sidelobe level
    Antenna                     S11, gain and pattern of any list of slots (estimates from a circuit model)

Lengths are in mm, frequencies in GHz, angles in degrees.

The waveguide lies along z as in the CST model: x runs across its broad side and y across its narrow side.  The open end, where the signal goes in,
is at z = 0 and the closed end at z = length.  The slots are cut into the narrow wall at x = a/2.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np

C0 = 299.792458                                                             # speed of light, mm x GHz

# inside width and height (mm), recommended band (GHz)
WAVEGUIDES: Dict[str, Tuple[float, float, float, float]] = {
    "WR-284": (72.14, 34.04, 2.6, 3.95), "WR-187": (47.55, 22.15, 3.95, 5.85), "WR-137": (34.85, 15.80, 5.85, 8.2), "WR-112": (28.50, 12.62, 7.05, 10.0),
    "WR-90": (22.86, 10.16, 8.2, 12.4), "WR-62": (15.80, 7.90, 12.4, 18.0), "WR-42": (10.67, 4.32, 18.0, 26.5), "WR-28": (7.11, 3.56, 26.5, 40.0),
    "WR-22": (5.69, 2.84, 33.0, 50.0), "WR-15": (3.76, 1.88, 50.0, 75.0), "WR-10": (2.54, 1.27, 75.0, 110.0)}


class DesignError(ValueError):
    """An input that cannot work.  The text says what to change"""


class Slot(NamedTuple):
    position: float                                                         # from the outside of the closed end to the middle of the slot
    tilt: float                                                             # from upright; the sign gives the direction
    depth: float                                                            # from the outside of the narrow wall, so the wall is included
    width: float


@dataclass
class Guide:
    a: float = 22.86                                                        # broad side, inside
    b: float = 10.16                                                        # narrow side, inside
    wall: float = 1.0
    length: float = 100.0                                                   # over all, with the wall at the closed end


# --------------------------------------------------------------------------- #
# slot file
# --------------------------------------------------------------------------- #
def read_slots(text: str) -> List[Slot]:
    """One slot per line: position, tilt, depth, width, separated by spaces, tabs, commas or semicolons.  Empty lines and lines that start with # or %
    are left out"""
    out = []
    for i, line in enumerate(text.splitlines(), 1):
        line = line.strip().lstrip("\ufeff")
        if not line or line[0] in "#%":
            continue
        q = [v for v in re.split(r"[\s,;]+", line) if v]
        try:
            v = [float(p) for p in q]
        except ValueError:
            raise DesignError(f"line {i} of the slot file is not a list of numbers: {line[:60]}") from None
        if len(v) < 4 or not all(map(math.isfinite, v)):
            raise DesignError(f"line {i} of the slot file needs four numbers: position, tilt, depth and width")
        out.append(Slot(*v[:4]))
    return out


def slot_text(slots: Sequence[Slot]) -> str:
    """The slot file.  No headings, so the MATLAB version can read it too"""
    n = lambda v, d: f"{v:.{d}f}".rstrip("0").rstrip(".") if "." in f"{v:.{d}f}" else f"{v:.{d}f}"
    return "".join(f"{n(s.position, 3)} {n(s.tilt, 2)} {n(s.depth, 3)} {n(s.width, 3)}\n" for s in slots)


def problems(g: Guide, slots: Sequence[Slot]) -> List[str]:
    """What cannot be built, as sentences.  An empty list means that the model is fine"""
    if not all(math.isfinite(v) and v > 0 for v in (g.a, g.b, g.wall, g.length)):
        return ["The sizes of the waveguide must be larger than zero."]
    if g.length <= 2 * g.wall:
        return ["The waveguide must be longer than its closed end is thick."]
    out = []; X, Y, E = g.a / 2 + g.wall, g.b / 2 + g.wall, g.length - g.wall; lines = []
    for i, s in enumerate(slots, 1):
        if not (s.width > 0 and s.depth > 0):
            out.append(f"Slot {i}: depth and width must be larger than zero."); continue
        if s.depth >= X + g.a / 2:
            out.append(f"Slot {i} is deeper than the waveguide is wide."); continue
        if abs(s.tilt) > 60:
            out.append(f"Slot {i}: the tilt must be between -60 and 60 degrees."); continue
        c = math.cos(math.radians(s.tilt)); d = Y * math.tan(math.radians(s.tilt)); h = s.width / 2 / c; z = g.length - s.position
        if z + abs(d) + h >= E:
            out.append(f"Slot {i} runs into the closed end. Move it further away.")
        elif z - abs(d) - h <= 0:
            out.append(f"Slot {i} runs out of the open end. Make the waveguide longer.")
        else:
            lines.append((z, d, h, i))
    lines.sort()
    for (z0, d0, h0, i), (z1, d1, h1, j) in zip(lines, lines[1:]):
        if min(z1 - d1 - z0 + d0, z1 + d1 - z0 - d0) <= h0 + h1:
            out.append(f"Slots {min(i, j)} and {max(i, j)} touch each other.")
    return out


# --------------------------------------------------------------------------- #
# one slot among equal neighbours
# --------------------------------------------------------------------------- #
# Fitted to about 100 full-wave simulations (finite elements) of a slot in an endless row with the tilt alternating every half guide wavelength.
# Range: a/wavelength 0.62 to 0.95, b/a 0.405 to 0.5, wall 0.012 to 0.11, slot width 0.02 to 0.1 wavelengths, tilt 5 to 40 degrees.
RANGE = {"a": (0.62, 0.955), "b/a": (0.40, 0.50), "wall": (0.012, 0.11), "width": (0.02, 0.10), "tilt": (0.0, 40.0)}
FIT_LENGTH: Tuple[float, ...] = (0.5276, 0.1684, -0.9096, 2.846, -1.375, 0.9087, 0.04129, 0.1208, 0.9629, -0.00388, -0.03219, -0.4885, 0.5492, -0.2139, -0.4668, -0.2911, 0.9901, -1.125, -0.1064)
FIT_G: Tuple[float, ...] = (0.06777, 0.4843, 3.481, -6.522, -9.419, 1.68, 0.6951, -0.7684, 2.23, 0.9989, 16.15, 1.323, -2.968, -59.79, 3.677)
FIT_SHARP: Tuple[float, ...] = (3.414, -2.115, 8.354, 7.82, -29.88, 0.09752, -0.8146, -0.1667, -0.4872, 3.841, -14.4, -2.587, 0.1549)
FIT_B: Tuple[float, ...] = (0.004684, 0.1917, 0.008882, -0.04008, -0.02198)
# Directivity across the waveguide (1, outside width and height in wavelengths), and power and directivity of the field across it.  From simulations of
# the cross-section and of twelve complete antennas
ACROSS = (1.70, -0.21, 4.59)
CROSS = (1.67, 6.0, 2.05)


def slot_data(a: float, b: float, wall: float, width: float, tilt: float) -> Tuple[float, float, float, float]:
    """Sizes in wavelengths.  Returns the slot length at resonance (wavelengths, measured on the inside faces), the conductance g at resonance
    relative to the waveguide, how fast the slot falls out of resonance, and the small susceptance that every cut adds"""
    clip = lambda v, k: min(max(v, RANGE[k][0]), RANGE[k][1])
    x, r, t, w = clip(a, "a") - 0.75, math.log(clip(b / a, "b/a") / 0.4444), clip(wall, "wall"), clip(width, "width") - 0.05
    T, lw = math.sin(math.radians(clip(abs(tilt), "tilt"))) ** 2, math.log((w + 0.05) / 0.05); dot = lambda c, v: sum(p * q for p, q in zip(c, v))
    length = dot(FIT_LENGTH, (1, x, x * x, x ** 3, t, t * t, r, w, w * w, T, T * T, x * T, t * T, x * t, x * r, w * T, x * w, t * w, r * T))
    k = math.exp(dot(FIT_G, (1, x, x * x, t, t * t, r, w, T, T * T, x * T, x * t, x * r, t * T, t * w, w * T)))
    sharp = math.exp(dot(FIT_SHARP, (1, x, x * x, t, t * t, r, lw, lw * lw, T, x * T, t * T, lw * t, lw * T)))
    # Stevenson's formula for a thin slot in the narrow wall, times the correction k
    s, q = math.sin(math.radians(tilt)), math.sqrt(1 - 0.25 / a ** 2)
    g = k * 30 / (73 * math.pi) / (q * a ** 3 * b) * (s * math.cos(math.pi / 2 * q * s) / (1 - (q * s) ** 2)) ** 2
    return length, g, sharp, dot(FIT_B, (1, w, w * w, x, t))


# --------------------------------------------------------------------------- #
# design
# --------------------------------------------------------------------------- #
def taper(n: int, sidelobes: float) -> np.ndarray:
    """Amplitude of every slot for sidelobes this many dB below the main beam, 0: all equal.  Taylor's distribution for a row of separate sources
    (Villeneuve, 1984): the first three zeros on each side as in a Dolph-Chebyshev array, stretched, the others as in a uniform one"""
    if not sidelobes or n < 3:
        return np.ones(n)
    x0 = math.cosh(math.acosh(10 ** (sidelobes / 20)) / (n - 1)); zero = lambda p: 2 * math.acos(math.cos((2 * p - 1) * math.pi / (2 * (n - 1))) / x0)
    m = n // 2; near = 4 if n > 8 else m + 1; stretch = 2 * math.pi * near / n / zero(near) if n > 8 else 1.0; c = np.ones(1)
    for p in range(1, (n - 1) // 2 + 1):
        c = np.convolve(c, [1, -2 * math.cos(stretch * zero(p) if p < near else 2 * math.pi * p / n), 1])
    if n % 2 == 0:
        c = np.convolve(c, [1, 1])
    return c / c.max()


def _solve(f: float, amp: np.ndarray, a: float, b: float, wall: float, width: float):
    """Tilt and depth for these amplitudes, or None when a slot would have to be tilted too far"""
    lam = C0 / f; A, B, t, w = a / lam, b / lam, wall / lam, width / lam; lo, hi = 0.5, 40.0; fits = lambda q: slot_data(A, B, t, w, q)[0] - B / math.cos(math.radians(q)) >= 0.004
    if not fits(lo):
        return None
    if not fits(hi):                                                        # the upright height of a tilted slot must stay below the resonant length
        p, q = lo, hi
        for _ in range(40):
            p, q = ((p + q) / 2, q) if fits((p + q) / 2) else (p, (p + q) / 2)
        hi = p
    top = slot_data(A, B, t, w, hi)[1]; tilt = np.zeros(len(amp))
    for _ in range(12):
        g = (amp / np.cos(np.radians(tilt))) ** 2; g /= g.sum()               # the conductances add up to 1; the wanted field is the part along the guide
        if g.max() > top:
            return None
        for i, want in enumerate(g):
            p, q = lo, hi
            for _ in range(40):
                p, q = ((p + q) / 2, q) if slot_data(A, B, t, w, (p + q) / 2)[1] < want else (p, (p + q) / 2)
            tilt[i] = p
    d = [slot_data(A, B, t, w, q) for q in tilt]; shift = sum(q[3] for q in d) / sum(q[1] * q[2] for q in d)      # tunes out what the cuts add
    return tilt, np.array([wall + max((q[0] + shift) * lam - b / math.cos(math.radians(v)), 0.004 * lam) / 2 for q, v in zip(d, tilt)])


def design(freq: float, n: int = 10, sidelobes: float = 0.0, a: float = 22.86, b: float = 10.16, wall: float = 1.0, width: Optional[float] = None) -> "Antenna":
    """Slots half a guide wavelength apart with alternating tilt, fed from one end: all of them radiate in phase and together they match the waveguide"""
    if not all(math.isfinite(v) and v > 0 for v in (freq, a, b, wall)):
        raise DesignError("Frequency and sizes must be larger than zero.")
    lam = C0 / freq; width = width or float(f"{0.05 * lam:.2g}"); f0 = C0 / a
    if not RANGE["a"][0] <= a / lam <= RANGE["a"][1]:
        raise DesignError(f"This waveguide works from {RANGE['a'][0] * f0:.3g} to {RANGE['a'][1] * f0:.3g} GHz here. Change the frequency or the waveguide.")
    if not RANGE["b/a"][0] <= b / a <= RANGE["b/a"][1] + 0.005:
        raise DesignError(f"The narrow side must be {RANGE['b/a'][0]:g} to {RANGE['b/a'][1]:g} times the broad side, {RANGE['b/a'][0] * a:.4g} to {RANGE['b/a'][1] * a:.4g} mm.")
    for v, k in ((wall, "wall"), (width, "width")):
        lo, hi = RANGE[k][0] * lam, (RANGE[k][1] if k == "wall" else 0.08) * lam
        if not lo * 0.999 <= v <= hi * 1.001:
            raise DesignError(f"The {'wall thickness' if k == 'wall' else 'slot width'} must be {lo:.2g} to {hi:.2g} mm at this frequency." + (" Mill a thicker wall down at the slots." if k == "wall" and v > hi else ""))
    if not (n == int(n) and 2 <= n <= 100):
        raise DesignError("The number of slots must be 2 to 100.")
    if sidelobes and not 15 <= sidelobes <= 40:
        raise DesignError("The sidelobe level must be 15 to 40 dB, or 0 for equal slots.")
    n = int(n); r = _solve(freq, taper(n, sidelobes), a, b, wall, width)
    if r is None:
        more = next((m for m in range(n + 1, 101) if _solve(freq, taper(m, sidelobes), a, b, wall, width)), None)
        raise DesignError(f"The slots would have to be tilted too far. Use at least {more} slots." if more else "No slot of this kind fits here. Use a lower frequency or a thinner wall.")
    lg = lam / math.sqrt(1 - (lam / 2 / a) ** 2)
    return Antenna(Guide(a, b, wall, wall + lg / 4 + n * lg / 2), [Slot(wall + lg / 4 + i * lg / 2, float(q if i % 2 == 0 else -q), float(d), width) for i, (q, d) in enumerate(zip(*r))], freq)


# --------------------------------------------------------------------------- #
# S11, gain and pattern
# --------------------------------------------------------------------------- #
class Antenna:
    """A waveguide with slots.  Every slot is an admittance across the waveguide, which ends in a short circuit"""

    def __init__(self, guide: Guide, slots: Sequence[Slot], freq: float):
        self.guide, self.slots, self.freq = guide, list(slots), float(freq); bad = problems(guide, slots)
        if bad:
            raise DesignError(bad[0])

    def excite(self, f: float) -> Tuple[complex, np.ndarray]:
        """Reflection at the last slot and the wave radiated by every slot, for an incoming wave of 1.  abs()**2 of it is the share of the power"""
        g, lam = self.guide, C0 / f
        if lam >= 2 * g.a:
            raise DesignError(f"The waveguide carries no wave below {C0 / 2 / g.a:.3g} GHz.")
        beta = 2 * math.pi / lam * math.sqrt(1 - (lam / 2 / g.a) ** 2); V, I, at = 0j, 1 + 0j, 0.0; e = np.zeros(len(self.slots), complex)
        for i in sorted(range(len(self.slots)), key=lambda q: self.slots[q].position):
            s = self.slots[i]; p = beta * (s.position - g.wall - at); at = s.position - g.wall; V, I = V * math.cos(p) + 1j * I * math.sin(p), I * math.cos(p) + 1j * V * math.sin(p)
            if s.depth < g.wall:
                continue                                                    # a groove that does not reach the inside
            L0, G, sharp, b0 = slot_data(g.a / lam, g.b / lam, g.wall / lam, s.width / lam, s.tilt); h = 1 / (1 + 1j * sharp * ((g.b / math.cos(math.radians(s.tilt)) + 2 * (s.depth - g.wall)) / lam - L0))
            e[i] = V * math.sqrt(G) * h * (1 if s.tilt >= 0 else -1); I += V * (G * h + 1j * b0)
        wave = (V + I) / 2; return complex((V - I) / 2 / wave), e / wave

    def s11(self, freqs) -> np.ndarray:
        return np.array([self.excite(float(f))[0] for f in np.atleast_1d(freqs)])

    def pattern(self, angles, f: Optional[float] = None) -> Tuple[np.ndarray, np.ndarray]:
        """Gain (as a ratio, reflection included) in the plane through the waveguide and the slots.  Angles from the normal of the slotted wall,
        positive towards the closed end.  First the wanted part, with the field along the waveguide, then the part with the field across it"""
        f = f or self.freq; g = self.guide; lam = C0 / f; _, e = self.excite(f); t = np.radians([s.tilt for s in self.slots]); z = -np.array([s.position for s in self.slots]) / lam; W, H = (g.a + 2 * g.wall) / lam, (g.b + 2 * g.wall) / lam
        v = np.sin(np.radians(np.atleast_1d(np.asarray(angles, float)))); power = float(np.sum(abs(e) ** 2))
        if power < 1e-12:
            return np.zeros(len(v)), np.zeros(len(v))
        u = np.linspace(-1, 1, 1 + 2 * max(150, int(math.ceil(8 * (z.max() - z.min()))))); w = np.full(len(u), 4.0); w[::2] = 2; w[0] = w[-1] = 1; w *= (u[1] - u[0]) / 3      # Simpson's rule
        wave = lambda amp, q: abs(np.exp(2j * math.pi * np.outer(q, z)) @ amp) ** 2
        co = wave(e * np.cos(t), v) / (w @ wave(e * np.cos(t), u)); other = float(np.sum(abs(e * np.sin(t)) ** 2) / np.sum(abs(e * np.cos(t)) ** 2)) * (CROSS[0] + CROSS[1] * (min(max(g.b / g.a, 0.4), 0.5) - 0.4444)); cross = 0 * co
        if other > 1e-12:
            cross = wave(e * np.sin(t), v) * (1 - v * v) / (w @ (wave(e * np.sin(t), u) * (1 - u * u)))
        return 2 * (ACROSS[0] + ACROSS[1] * W + ACROSS[2] * H) * power / (1 + other) * co, 2 * CROSS[2] * power * other / (1 + other) * cross

    def band(self, level: float = -10.0) -> Optional[Tuple[float, float]]:
        """Lowest and highest frequency around the design frequency with S11 below this level"""
        lim = 10 ** (level / 20); f0 = self.freq
        if abs(self.excite(f0)[0]) > lim:
            return None
        out = []
        for sign, end in ((-1, max(0.8 * f0, 1.02 * C0 / 2 / self.guide.a)), (1, min(1.2 * f0, 0.99 * C0 / self.guide.a))):
            p = f0; step = 0.0005 * f0 * sign
            while (p + step - end) * sign < 0 and abs(self.excite(p + step)[0]) <= lim:
                p += step
            q = p + step
            for _ in range(12):
                m = (p + q) / 2; p, q = (m, q) if abs(self.excite(m)[0]) <= lim else (p, m)
            out.append(p)
        return out[0], out[1]

    def summary(self) -> Dict[str, float]:
        """Main figures at the design frequency"""
        x = np.linspace(-90, 90, 3601); co, cross = self.pattern(x); i = int(np.argmax(co)); out = dict(s11=abs(self.excite(self.freq)[0]), gain=10 * math.log10(max(co[i], 1e-9)), angle=float(x[i])); half = co[i] / 2; side = 0.0
        for sign, key in ((-1, "low"), (1, "high")):
            j = i
            while 0 < j < len(x) - 1 and co[j] > half:
                j += sign
            out[key] = float(x[j] - sign * (half - co[j]) / (co[j - sign] - co[j]) * (x[1] - x[0])) if co[j] <= half else float(x[j])
            while 0 < j < len(x) - 1 and co[j + sign] <= co[j]:
                j += sign
            rest = co[:j + 1] if sign < 0 else co[j:]; side = max(side, float(rest.max()) if 0 < j < len(x) - 1 else 0.0)
        out["beamwidth"] = out["high"] - out["low"]; out["sidelobes"] = 10 * math.log10(max(side, 1e-12) / co[i]); j = int(np.argmax(cross)); out["cross"] = 10 * math.log10(max(cross[j], 1e-12) / co[i]); out["cross_angle"] = abs(float(x[j]))
        W, H = (self.guide.a + 2 * self.guide.wall) * self.freq / C0, (self.guide.b + 2 * self.guide.wall) * self.freq / C0; out["across"] = 139 - 115 * H; return out
