"""
simple_antennas.py - four antennas that work in all directions around them, for a 50 ohm cable.

    Simple(kind, freq)    kind 0 ground plane, 1 dipole, 2 J-pole, 3 collinear.  Finds the lengths
    .figures(f)           impedance, SWR and gain towards the horizon at a frequency
    .summary(), .sweep(), .pattern(), .cuts(), .bends()

Sizes are in mm and frequencies in MHz.  The antennas stand upright along z.  The currents come from wire_solver.py.

Ground plane: one wire up and 3 to 8 wires down at a slope, all of the same length, with the length that takes the reactance out of the input.
Dipole:       the same for a straight wire that is fed in its middle.
J-pole:       half a wave that is fed at its lower end by a quarter wave of two wires, closed at the bottom.  The place where the cable goes on gives 50 ohm.
Collinear:    2 to 4 straight parts of 0.53 wavelengths on a J.  Hairpins between them turn the phase round, so that all parts work together.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from wire_solver import C0, Network, Wires, count, decibel, swr, tip

KINDS = ("Ground plane", "Dipole", "J-pole", "Collinear")
SIGMA = 5.8e7                                                               # copper, S/m
PLASTIC = {"PVC": 3.0, "PE": 2.3}                                           # dielectric constant of the insulation
PART = 0.53                                                                 # straight parts of the collinear antenna (wavelengths)
LEAD = 0.5                                                                  # radius of the ends of the cable (mm)


class DesignError(ValueError):
    """An input that does not give an antenna"""


def usual_wire(f: float) -> float:
    return 6.0 if f < 100 else 4.0 if f < 300 else 2.0 if f < 1500 else 1.5 if f < 2500 else 1.0


def gaps(lam: float, d: float, outer: float, kind: int) -> Tuple[float, float]:
    """Smallest and largest distance of the two wires of a J, from middle to middle.  Thin wires far apart cannot match a collinear antenna"""
    return max(2.2 * d, 1.3 * outer), 0.05 * lam if kind == 2 else min(0.05 * lam, 8 * d)


def usual_gap(lam: float, d: float, outer: float) -> float:
    g = max(min(5 * d, 0.035 * lam), 2.5 * d, 1.6 * outer); return float(math.floor(g + 0.5)) if g >= 5 else math.floor(2 * g + 0.5) / 2


@dataclass
class Simple:
    kind: int                                                               # see KINDS
    freq: float
    wire: Optional[float] = None                                            # diameter of the metal, None: suits the frequency
    coat: Optional[float] = None                                            # diameter over the insulation, None: bare wire
    eps: float = PLASTIC["PVC"]                                             # dielectric constant of the insulation
    radials: int = 4                                                        # ground plane: number and slope of the lower wires (degrees)
    slope: float = 45.0
    gap: Optional[float] = None                                             # J-pole and collinear: distance of the two wires, None: suits the frequency
    parts: int = 2                                                          # collinear: straight parts above the J

    def __post_init__(self):
        if self.kind not in range(4):
            raise DesignError("The kind of antenna must be 0 to 3.")
        if not (math.isfinite(self.freq) and 50 <= self.freq <= 3000):
            raise DesignError("The frequency must be 50 to 3000 MHz.")
        lam = self.lam = C0 / self.freq; self.wire = self.wire or usual_wire(self.freq)
        if not 0.0006 * lam * 0.995 <= self.wire <= 0.014 * lam * 1.005:
            raise DesignError(f"The wire must be {0.0006 * lam:.2g} to {0.014 * lam:.2g} mm thick at this frequency.")
        if self.coat is not None and not self.wire < self.coat <= min(3 * self.wire, 0.024 * lam) * 1.005:
            raise DesignError(f"The diameter over the insulation must be more than {self.wire:.3g} mm and at most {min(3 * self.wire, 0.024 * lam):.3g} mm." if self.wire < 0.024 * lam else "The insulation is too thick for this frequency.")
        if self.coat is not None and not 1 <= self.eps <= 5:
            raise DesignError("The dielectric constant of the insulation must be 1 to 5.")
        if self.kind == 0 and not (self.radials == int(self.radials) and 3 <= self.radials <= 8):
            raise DesignError("The number of lower wires must be 3 to 8.")
        if self.kind == 0 and not 0 <= self.slope <= 60:
            raise DesignError("The slope of the lower wires must be 0 to 60 degrees.")
        if self.kind == 3 and self.parts not in (2, 3, 4):
            raise DesignError("The collinear antenna has 2 to 4 straight parts.")
        self.a = self.wire / 2 / lam; self.top = self.stub = self.tap = self.hairpin = self.length = 0.0; self.lead = min(LEAD, self.wire / 2)
        if self.kind >= 2:
            outer = self.coat or self.wire; self.gap = self.gap or usual_gap(lam, self.wire, outer); low, high = gaps(lam, self.wire, outer, self.kind)
            if not low * 0.995 <= self.gap <= high * 1.005:
                raise DesignError(f"The distance of the two wires must be {low:.2g} to {high:.2g} mm, from middle to middle.")
        else:
            self.gap = float(min(15, max(2, math.floor(0.015 * lam + 0.5)))) if self.kind == 1 else 0.0         # dipole: between the two halves
        [self._equal, self._equal, self._j, self._j][self.kind]()

    # -- the lengths
    def _equal(self) -> None:
        """Ground plane and dipole: the length without reactance"""
        l = self._zero(lambda v: self._try(v).imag); self.length = (l - tip(self.a)) * self.lam

    def _j(self) -> None:
        """J-pole and collinear: the parts above, then the short wire and the place of the cable for 50 ohm"""
        g = self.gap / self.lam
        if self.kind == 2:                                                  # half a wave: as long as a dipole without reactance
            l = self._zero(lambda v: self._try(v, 1).imag); parts, self.pins = [2 * l], []; start = [(s, t) for s in (0.18, 0.195, 0.21, 0.225, 0.24, 0.255, 0.27) for t in (0.018, 0.035)]
        else:
            parts = [PART] * self.parts; lo, hi = 0.10, 0.29; q = (math.sqrt(5) - 1) / 2; mean = lambda h: self._mean(self._net_j(parts, [h] * (self.parts - 1), 0.27, 0.04, g, 1.0)); u, v = hi - q * (hi - lo), lo + q * (hi - lo); gu, gv = mean(u), mean(v)
            for _ in range(9):                                              # the hairpins that give the most gain towards the horizon
                if gu > gv:
                    hi, v, gv = v, u, gu; u = hi - q * (hi - lo); gu = mean(u)
                else:
                    lo, u, gu = u, v, gv; v = lo + q * (hi - lo); gv = mean(v)
            self.pins = [(lo + hi) / 2] * (self.parts - 1); start = [(s, max(0.02, s - 0.225) + t) for s in (0.235, 0.26, 0.285, 0.315, 0.35, 0.39) for t in (0.0, 0.035)]
        self.up = parts
        for first in sorted(start, key=lambda s: abs(self._miss(*s)))[:5]:
            x, m = self._newton(np.array(first))
            if abs(m) < 0.02:
                break
        if abs(m) > 0.02:
            raise DesignError("No good match for these sizes. Try another distance of the two wires or another thickness.")
        self.stub, self.tap, self.hairpin = x[0] * self.lam, x[1] * self.lam, (self.pins[0] if self.pins else 0.0) * self.lam; self.top = (parts[-1] - tip(self.a)) * self.lam; self.length = sum(p * self.lam for p in parts) - tip(self.a) * self.lam + len(self.pins) * self.gap + self.stub

    def _newton(self, x: np.ndarray) -> Tuple[np.ndarray, complex]:
        m = self._miss(*x)
        for _ in range(40):
            if abs(m) < 1e-6:
                break
            e = 1e-5; J = np.array([(self._miss(x[0] + e, x[1]) - m) / e, (self._miss(x[0], x[1] + e) - m) / e]); d = -np.linalg.solve(np.array([J.real, J.imag]), [m.real, m.imag]); k = min(1.0, 0.03 / np.abs(d).max())
            while True:
                y = x + k * d; n = self._miss(*y) if 0.12 < y[0] < 0.48 and 0.004 < y[1] < y[0] - 0.05 else 9.0
                if abs(n) < abs(m) or k < 1e-3:
                    break
                k /= 2
            if abs(n) >= abs(m):
                break
            x, m = y, n
        return x, m

    @staticmethod
    def _zero(f: Callable[[float], float]) -> float:
        """First place where f changes from minus to plus (steps, then regula falsi, Illinois variant)"""
        q = 0.16; b = f(q); p, a = q, b; side = 0; m = q
        while b < 0 and q < 0.3:
            p, a = q, b; q += 0.02; b = f(q)
        for _ in range(60):
            m = (p * b - q * a) / (b - a); c = f(m)
            if abs(c) < 1e-8:
                break
            if c < 0:
                p, a, b, side = m, c, b / 2 if side < 0 else b, -1
            else:
                q, b, a, side = m, c, a / 2 if side > 0 else a, 1
        return m

    # -- the wires.  k: frequency over the design frequency
    def _kw(self, k: float) -> Dict:
        return dict(coat=(self.coat / 2 / self.lam * k, self.eps) if self.coat else None, loss=math.sqrt(math.pi * self.freq * k * 1e6 * 4e-7 * math.pi / SIGMA))

    def _try(self, l: float, kind: Optional[int] = None, k: float = 1.0) -> complex:
        """Impedance of a ground plane or a dipole with this electrical length"""
        n = Network(); self.w = None; kind = self.kind if kind is None else kind
        if kind == 1:
            n.line((0, 0, -l * k), (0, 0, l * k), 14, self.a * k); fed = n.node((0, 0, 0))
        else:
            n.line((0, 0, 0), (0, 0, l * k), 7, self.a * k); q = math.radians(self.slope); fed = 0
            for i in range(int(self.radials)):
                p = 2 * math.pi * i / self.radials; n.line((0, 0, 0), (l * k * math.cos(q) * math.cos(p), l * k * math.cos(q) * math.sin(p), -l * k * math.sin(q)), 7, self.a * k)
        self.w = n.wires(**self._kw(k)); return self.w.drive(fed)

    def _net_j(self, up: Sequence[float], pins: Sequence[float], stub: float, tap: float, gap: float, k: float) -> Wires:
        n = Network(); a, g, s, t = self.a * k, gap * k, stub * k, tap * k; low = 1 if self.kind == 2 else 2 if self.coat else 3; line = lambda p, q, m: n.line(p, q, m, a)
        line((0, 0, t), (0, 0, s), 7); z = s
        for i, l in enumerate(up):
            line((0, 0, z), (0, 0, z + l * k), count(l)); z += l * k
            if i < len(pins):
                h = pins[i] * k; line((0, 0, z), (0, h, z), 6); line((0, h, z), (0, h, z + g), 1); line((0, h, z + g), (0, 0, z + g), 6); z += g
        line((0, 0, t), (0, 0, 0), low); line((0, 0, 0), (g, 0, 0), 1); line((g, 0, 0), (g, 0, t), low); line((g, 0, t), (g, 0, s), 7); n.line((0, 0, t), (g, 0, t), 2, self.lead / self.lam * k, False); w = n.wires(**self._kw(k)); self.zin = w.drive(n.node((g / 2, 0, t))); self.w = w; return w

    def _miss(self, stub: float, tap: float) -> complex:
        self._net_j(self.up, self.pins, stub, tap, self.gap / self.lam, 1.0); return (self.zin - 50) / (self.zin + 50)

    @staticmethod
    def _mean(w: Wires, theta: float = math.pi / 2) -> float:
        """Gain at an angle from the vertical, averaged all around"""
        return float(np.mean(w.gain(theta, np.arange(8) * math.pi / 4)))

    def solve(self, f: Optional[float] = None) -> Tuple[Wires, complex]:
        k = (f or self.freq) / self.freq; shift = tip(self.a * k) / k - tip(self.a)            # the ends act a little different at other frequencies
        if self.kind < 2:
            z = self._try(self.length / self.lam + tip(self.a) + shift, k=k)
        else:
            up = list(self.up); up[-1] += shift; self._net_j(up, self.pins, self.stub / self.lam, self.tap / self.lam, self.gap / self.lam, k); z = self.zin
        return self.w, z

    # -- results
    def figures(self, f: Optional[float] = None) -> Dict[str, float]:
        """Impedance, SWR and gain towards the horizon (dBi, average all around)"""
        f = f or self.freq; w, z = self.solve(f); return {"freq": f, "r": z.real, "x": z.imag, "swr": swr(z), "gain": float(decibel(self._mean(w)))}

    def pattern(self, step: float = 2.0) -> Tuple[np.ndarray, np.ndarray]:
        """Heights above the horizon from -90 to 90 degrees, gain in dBi, average all around"""
        w, _ = self.solve(); e = np.arange(-90, 90 + step / 2, step); g = w.gain(np.radians(90 - e)[:, None], (np.arange(8) * math.pi / 4)[None]).reshape(len(e), 8); return e, decibel(g.mean(1))

    def summary(self) -> Dict[str, float]:
        out = self.figures(); w = self.w; round_ = decibel(w.gain(math.pi / 2, np.radians(np.arange(0, 360, 15)))); e, g = self.pattern(1.0); i = int(np.argmax(g)); out.update(uneven=float(round_.max() - round_.min()), best=float(g[i]), at=float(e[i])); return out

    def sweep(self, progress: Optional[Callable[[str], None]] = None) -> List[Dict[str, float]]:
        """Figures around the design frequency: 15 % to both sides, 7.5 % for J-pole and collinear"""
        out = []; d = 0.01 if self.kind < 2 else 0.005
        for i in range(-15, 16):
            if progress:
                progress(f"{self.freq * (1 + d * i):.4g} MHz")
            out.append(self.figures(self.freq * (1 + d * i)))
        return out

    # -- for the workshop
    def height(self) -> float:
        """From the lowest to the highest point"""
        return self.length * (1 + math.sin(math.radians(self.slope))) if self.kind == 0 else 2 * self.length if self.kind == 1 else self.length

    def bend(self) -> float:
        """Radius of the bends, to the middle of the wire"""
        return min(1.5 * (self.coat or self.wire), self.gap / 2)

    def corners(self) -> List[Tuple[float, float, float]]:
        """J-pole and collinear: corners of the wire, from the end of the short wire to the top"""
        P = [(self.gap, 0.0, self.stub), (self.gap, 0.0, 0.0), (0.0, 0.0, 0.0)]; z = self.stub
        for i in range(len(self.pins)):
            z += self.up[i] * self.lam; P += [(0.0, 0.0, z), (0.0, self.hairpin, z), (0.0, self.hairpin, z + self.gap), (0.0, 0.0, z + self.gap)]; z += self.gap
        return P + [(0.0, 0.0, z + self.top)]

    def bends(self) -> Tuple[List[Tuple[float, str]], float]:
        """J-pole and collinear: marks for the middle of every bend, measured along the straight wire from the end of the short part, and the length of the wire"""
        P = self.corners(); s = 0.0; out = []; c = (2 - math.pi / 2) * self.bend(); say = ["90 degrees to the side", "90 degrees up"] + ["90 degrees out, square to the two lower wires", "90 degrees up", "90 degrees back", "90 degrees up"] * len(self.pins)
        for i in range(1, len(P) - 1):
            s += math.dist(P[i - 1], P[i]); out.append((s - c * (i - 0.5), say[i - 1]))
        return out, s + math.dist(P[-2], P[-1]) - c * (len(P) - 2)

    def cuts(self) -> List[Tuple[str, float, str]]:
        """What to cut: name, length in mm, remark"""
        if self.kind == 0:
            return [("upright wire", self.length, "from the socket to the tip")] + [(f"lower wire {i + 1}", self.length, "from the middle of the socket to the tip") for i in range(int(self.radials))]
        if self.kind == 1:
            return [("upper half", self.length - self.gap / 2, ""), ("lower half", self.length - self.gap / 2, f"{self.gap:g} mm between the halves")]
        return [("wire", self.bends()[1], "one piece")]


def band(rows: Sequence[Dict[str, float]], f: float, level: float = 2.0) -> Optional[Tuple[Optional[float], Optional[float]]]:
    """Range around f with an SWR below a level.  An end outside the calculated range is None"""
    edge = lambda a, b: a["freq"] + (b["freq"] - a["freq"]) * (level - a["swr"]) / (b["swr"] - a["swr"]); i = min(range(len(rows)), key=lambda k: abs(rows[k]["freq"] - f))
    if rows[i]["swr"] > level:
        return None
    a = b = i
    while a > 0 and rows[a - 1]["swr"] <= level:
        a -= 1
    while b < len(rows) - 1 and rows[b + 1]["swr"] <= level:
        b += 1
    return edge(rows[a - 1], rows[a]) if a else None, edge(rows[b], rows[b + 1]) if b < len(rows) - 1 else None
