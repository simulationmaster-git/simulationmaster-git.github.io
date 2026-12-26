"""
helix_antenna_export.py - files and CST model of a helical antenna.

    name.step          wire, matching strip and ground plane as solids (STEP AP214, mm)
    name.stl           the same as triangles
    name_holder.stl    holder for the wire, laid flat for a 3D printer: two plates that slide into each other, and a foot.  From 12 mm diameter
    name_holder.dxf    the two plates for a laser cutter
    name.nec           input file for NEC-2: the wire over an endless ground plane
    name_cst.bas       macro that builds the model in CST Studio Suite
    name_pattern.csv, name_sweep.csv   results

construct_in_cst() sends the model to CST on Windows directly (needs CST and pywin32).

!! The macro and the direct link follow the CST documentation and the CST-MATLAB-API.  They have not been run in a CST installation.
"""
from __future__ import annotations

import math
import os
from typing import Dict, List, Sequence, Tuple

import numpy as np

import helix_antenna as ha
from helix_antenna import C0, FLAT, Helix

COPPER = "Copper (annealed)"
SHEET = 0.25                                                                # thickness of the strip (mm)


# --------------------------------------------------------------------------- #
# shape
# --------------------------------------------------------------------------- #
def plate_thickness(h: Helix) -> float:
    """Sheet for the ground plane: 2 mm, less for small antennas"""
    return min((0.5, 1.0, 1.5, 2.0), key=lambda t: abs(t - 0.02 * h.plate))


def hole(h: Helix) -> float:
    """Diameter of the hole for the wire: with the wire in it a 50 ohm coaxial line in air"""
    return h.wire * math.exp(50 / 59.96)


class Wire:
    """Centre line of the wire.  It lies on a cylinder, so it is given by the way s around the cylinder and the height z.
    Pieces: straight up through the ground plane, a bend, the level part, a soft change of slope, the helix"""

    def __init__(self, h: Helix):
        self.h, self.R, self.a = h, h.diameter / 2, h.wire / 2; self.z0 = h.start + self.a; self.rb = min(1.5 * self.a, 0.7 * self.z0); self.hand = -1 if h.hand else 1; self.soft = 0.04; self.bottom = -plate_thickness(h); self.turn = 2 * math.pi * self.R

    def rise(self, t: float) -> Tuple[float, float]:
        """Height and slope dz/dt of the level part and the helix at t turns"""
        S, e, u = self.h.spacing, self.soft, t - FLAT
        return (self.z0 if u <= -e else self.z0 + S * u if u >= e else self.z0 + S * (u + e) ** 2 / 4 / e), (0.0 if u <= -e else S if u >= e else S * (u + e) / 2 / e)

    def bend(self, b: float):
        """Point (s, z) and direction of the bend, b from 0 to 90 degrees"""
        return (self.rb * (1 - math.cos(b)), self.z0 - self.rb + self.rb * math.sin(b)), (math.sin(b), math.cos(b))

    def helix(self, t: float):
        z, dz = self.rise(t); n = math.hypot(self.turn, dz); return (t * self.turn, z), (self.turn / n, dz / n)

    def frame(self, at, way):
        """Point in space, direction of the wire T, N away from the axis, B = T x N"""
        q = at[0] / self.R; c, s, g = math.cos(q), math.sin(q) * self.hand, self.hand; T = np.array([-way[0] * s * g, way[0] * c * g, way[1]]); N = np.array([c, s, 0.0]); return np.array([self.R * c, self.R * s, at[1]]), T, N, np.cross(T, N)

    def pieces(self, steps: int):
        """[(function of the parameter, its values)] for the bend and for the rest"""
        first = self.rb / self.turn; t = [first] + [q for q in np.arange(1, self.h.turns * steps + 1) / steps if q > first + 0.3 / steps]; t = sorted(set(np.round(t + [FLAT + self.soft * v for v in (-1, -0.5, 0, 0.5, 1)], 12))); keep = [t[0]]
        for q in t[1:]:
            if q - keep[-1] > 0.25 * self.soft:
                keep.append(q)
        return [(self.bend, list(np.linspace(0, math.pi / 2, 7))), (self.helix, keep)]


def strip_corners(h: Helix):
    """Radii, heights and angle (radians) of the matching strip.  It starts at the foot of the wire, its middle lies at the start height"""
    l, w = h.strip; return h.diameter / 2 - w / 2, h.diameter / 2 + w / 2, h.start - SHEET / 2, h.start + SHEET / 2, l / (h.diameter / 2)


# --------------------------------------------------------------------------- #
# triangles
# --------------------------------------------------------------------------- #
def _loft(rings: np.ndarray, close: bool = True) -> List[np.ndarray]:
    """Closed body between rings of points (k, m, 3)"""
    k, m = rings.shape[:2]; j = np.arange(m); n = (j + 1) % m; T = []
    for i in range(k - 1):
        a, b, c, d = rings[i, j], rings[i, n], rings[i + 1, n], rings[i + 1, j]; T += [np.stack([a, b, c], 1), np.stack([a, c, d], 1)]
    for r, turn in ((rings[0], True), (rings[-1], False)):
        t = np.stack([np.repeat(r[:1], m - 2, 0), r[1:-1], r[2:]], 1); T.append(t[:, ::-1] if turn else t)
    return T


def wire_triangles(h: Helix, steps: int = 32, sides: int = 16) -> np.ndarray:
    w = Wire(h); v = np.arange(sides) / sides * 2 * math.pi; rings = []
    for at, way in [((0.0, w.bottom), (0.0, 1.0))] + [f(q) for i, (f, qs) in enumerate(w.pieces(steps)) for q in (qs if i == 0 else qs[1:])]:
        P, T, N, B = w.frame(at, way); rings.append(P + w.a * (np.outer(np.cos(v), N) + np.outer(np.sin(v), B)))
    return np.concatenate(_loft(np.array(rings)))


def strip_triangles(h: Helix, steps: int = 24) -> np.ndarray:
    r0, r1, z0, z1, end = strip_corners(h); g = -1 if h.hand else 1; rings = []
    for q in np.linspace(0, end, steps + 1):
        c, s = math.cos(q), math.sin(q) * g; ring = [(r0 * c, r0 * s, z0), (r0 * c, r0 * s, z1), (r1 * c, r1 * s, z1), (r1 * c, r1 * s, z0)]; rings.append(ring if g > 0 else ring[::-1])
    return np.concatenate(_loft(np.array(rings)))


def plate_triangles(h: Helix, sides: int = 72) -> np.ndarray:
    """Ground plane with the hole for the wire and the rim.  The hole is joined to the outline by rings of points that grow from one circle to the other"""
    t, R, r, x = plate_thickness(h), h.plate / 2, hole(h) / 2, h.diameter / 2; q = np.arange(sides) / sides * 2 * math.pi; c = np.stack([np.cos(q), np.sin(q)], 1); T = []; inner = R - t if h.cup else R

    def flat(a, b, z, up):                                                     # between two closed lines of points
        A, B = (np.column_stack([v, np.full(sides, z)]) for v in (a, b)); n = np.roll(np.arange(sides), -1); s = [np.stack([A, B, B[n]], 1), np.stack([A, B[n], A[n]], 1)]; T.extend(s if up else [v[:, ::-1] for v in s])

    def wall(a, z0, z1, out):
        A, B = np.column_stack([a, np.full(sides, z0)]), np.column_stack([a, np.full(sides, z1)]); n = np.roll(np.arange(sides), -1); s = [np.stack([A, A[n], B[n]], 1), np.stack([A, B[n], B], 1)]; T.extend(s if out else [v[:, ::-1] for v in s])
    foot = c * r + [x, 0]; mid = lambda edge: [foot] + [foot + (edge - foot) * k for k in (0.25, 1)]
    for z, edge, up in ((0.0, c * inner, True), (-t, c * R, False)):
        lines = mid(edge)
        for a, b in zip(lines, lines[1:]):
            flat(a, b, z, up)
    wall(foot, -t, 0.0, False); wall(c * R, -t, h.cup, True)
    if h.cup:
        wall(c * inner, 0.0, h.cup, False); flat(c * inner, c * R, h.cup, True)
    return np.concatenate(T)


def solids(h: Helix) -> Dict[str, np.ndarray]:
    return {"wire": wire_triangles(h), "strip": strip_triangles(h), "ground plane": plate_triangles(h)}


def write_stl(path: str, T: np.ndarray, text: str = "helical antenna, mm") -> None:
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); n /= np.maximum(np.linalg.norm(n, axis=1), 1e-30)[:, None]; rec = np.zeros(len(T), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]); rec["n"], rec["v"] = n, T
    with open(path, "wb") as f:
        f.write(text.encode("ascii").ljust(80)); f.write(np.uint32(len(T)).tobytes()); f.write(rec.tobytes())


# --------------------------------------------------------------------------- #
# holder for the wire
# --------------------------------------------------------------------------- #
class Holder:
    """Two flat plates that slide into each other and hold the wire in notches, four in every turn.  They stand 10 degrees beside the foot of the wire, so
    they miss it and the strip (on the other side for a left-handed helix).  Every plate is a grid: lines x across it, lines z along it, and the cells that are filled"""
    TURNED = -10.0                                                          # angle of the first plate
    SMALLEST = 12.0                                                         # below this diameter the notches are too fine to print
    SCREW = 2.7                                                             # holes of the foot, for screws of 3 mm that cut their own thread

    def __init__(self, h: Helix):
        if h.diameter < self.SMALLEST:
            raise ha.DesignError(f"The holder is made for helices of at least {self.SMALLEST:g} mm diameter.")
        w = Wire(h); D = h.diameter; self.h = h; self.t = t = min((1.0, 1.5, 2.0, 3.0, 4.0, 5.0), key=lambda v: abs(v - 0.065 * D)); play = min(0.2, 0.05 * t); self.slot = t + play; self.slope = math.tan(math.radians(h.pitch)) * w.hand; self.R = D / 2
        self.gap = h.wire / math.cos(math.radians(h.pitch)) + play; self.inner = self.R - h.wire / 2 - play / 2 - t * t / 8 / self.R; self.r = self.R - max(h.strip[1], h.wire) / 2 - 0.5 * t; self.base = min(2.0, 0.7 * t) if self.r / math.sqrt(2) - self.slot / 2 > 2.6 * self.SCREW else 0.0; self.top = w.rise(h.turns)[0] + max(1.5 * h.wire, t); self.mid = (self.base + self.top) / 2; self.plates = [self._plate(w, k) for k in (0, 1)]

    def _plate(self, w: Wire, k: int):
        """k 0: slot from below to the middle, k 1: from above.  Lines z carry the sign of their slope: the wire crosses the two edges in opposite directions"""
        low, high = self.base, self.top; cuts = {1: [], -1: []}
        for side in (1, -1):
            first = (self.TURNED + 90 * k + (0 if side > 0 else 180)) / 360; n = math.ceil(FLAT - first)
            while first + n < self.h.turns:
                z = w.rise(first + n)[0]; e = self.gap / 2 + (self.t * abs(self.slope) / 4 if first + n < FLAT + w.soft else 0); a, b = z - e, z + e; cuts[side].append((low if a - low < self.t else a, b)); n += 1
        z = sorted([(low, 0), (self.mid, 0), (high, 0)] + [(v, s) for s, c in cuts.items() for q in c for v in q if v > low]); x = [-self.R, -self.inner, -self.slot / 2, self.slot / 2, self.inner, self.R]; fill = np.ones((5, len(z) - 1), bool)
        for i, (p, q) in enumerate(zip(z, z[1:])):
            m = (p[0] + q[0]) / 2; fill[0, i] = not any(a < m < b for a, b in cuts[-1]); fill[4, i] = not any(a < m < b for a, b in cuts[1]); fill[2, i] = (m > self.mid) == (k == 0)
        return x, z, fill

    def outline(self, k: int) -> List[List[Tuple[float, float]]]:
        """Closed lines of a plate for a laser: straight notches, wide enough for the slope of the wire.  Without the foot, so it starts at the ground plane"""
        x, z, fill = self.plates[k]; e = self.t / 2 * abs(self.slope); z = [v if s == 0 else v for v, s in z]; edge = {}
        def zed(i):                                                             # a notch is wider by the slope of the wire over the thickness
            s = self.plates[k][1][i][1]
            if s == 0:
                return z[i] if i else 0.0
            c = 4 if s > 0 else 0; below = fill[c, i - 1] if i else False; return z[i] + (-e if below else e)
        for i in range(5):
            for j in range(len(z) - 1):
                if not fill[i, j]:
                    continue
                for (di, dj), a, b in (((0, -1), (i, j), (i + 1, j)), ((1, 0), (i + 1, j), (i + 1, j + 1)), ((0, 1), (i + 1, j + 1), (i, j + 1)), ((-1, 0), (i, j + 1), (i, j))):
                    p, q = i + di, j + dj
                    if not (0 <= p < 5 and 0 <= q < len(z) - 1 and fill[p, q]):
                        edge[a] = b
        out = []
        while edge:
            a = start = next(iter(edge)); line = []
            while True:
                line.append((x[a[0]], zed(a[1]))); a = edge.pop(a)
                if a == start:
                    break
            n = len(line); out.append([line[i] for i in range(n) if abs((line[i][0] - line[i - 1][0]) * (line[(i + 1) % n][1] - line[i][1]) - (line[i][1] - line[i - 1][1]) * (line[(i + 1) % n][0] - line[i][0])) > 1e-9])
        return out

    def triangles(self, k: int) -> np.ndarray:
        """A plate in its own frame: x across, y through the thickness, z along"""
        x, z, fill = self.plates[k]; y = [-self.t / 2, self.t / 2]
        return _blocks(x, y, [v for v, _ in z], fill[:, None, :], lambda p: np.column_stack([p[:, 0], p[:, 1], p[:, 2] + p[:, 1] * self.slope * np.array([s for _, s in z])[p[:, 3].astype(int)]]))

    def foot(self):
        """Square block with a cross of grooves for the plates and four holes for screws.  None if there is no room for it"""
        q, s, d = self.r / math.sqrt(2), self.slot / 2, self.SCREW; m = (q + s) / 2
        if not self.base:
            return None
        x = [-q, -m - d / 2, -m + d / 2, -s, s, m - d / 2, m + d / 2, q]; fill = np.ones((7, 7, 2), bool); fill[3, :, 1] = fill[:, 3, 1] = False
        for i in (1, 5):
            for j in (1, 5):
                fill[i, j] = False
        return _blocks(x, x, [0.0, self.base, self.base + 2 * self.t], fill)

    def printed(self) -> np.ndarray:
        """Everything flat on the bed: the plates side by side, the foot below them"""
        out = []; step = 2 * self.R + 4
        for k in (0, 1):
            T = self.triangles(k).reshape(-1, 3); out.append(np.column_stack([T[:, 0] + k * step, T[:, 2], self.t / 2 - T[:, 1]]).reshape(-1, 3, 3))       # laid on its back
        f = self.foot()
        if f is not None:
            out.append(f - [0, self.r / math.sqrt(2) + 4 - self.base, 0])
        return np.concatenate(out)


def _blocks(x, y, z, fill: np.ndarray, bend=None) -> np.ndarray:
    """Surface of the filled cells of a grid as triangles that meet corner to corner"""
    n = fill.shape; X = [np.asarray(v, float) for v in (x, y, z)]; T = []
    full = np.zeros([v + 2 for v in n], bool); full[1:-1, 1:-1, 1:-1] = fill
    for ax in range(3):
        u, v = (ax + 1) % 3, (ax + 2) % 3
        for side in (0, 1):
            other = np.roll(full, 1 if side == 0 else -1, ax); idx = np.argwhere((full & ~other)[1:-1, 1:-1, 1:-1])
            if not len(idx):
                continue
            c = []
            for du, dv in ((0, 0), (1, 0), (1, 1), (0, 1)):
                i = idx.copy(); i[:, ax] += side; i[:, u] += du; i[:, v] += dv; c.append(i)
            if side == 0:
                c = c[::-1]
            T += [np.stack([c[0], c[1], c[2]], 1), np.stack([c[0], c[2], c[3]], 1)]
    I = np.concatenate(T).reshape(-1, 3); P = np.column_stack([X[k][I[:, k]] for k in range(3)] + [I[:, 2]]); P = bend(P) if bend else P[:, :3]; return P.reshape(-1, 3, 3)


def write_dxf(path: str, loops: Sequence[Sequence[Tuple[float, float]]]) -> None:
    """Closed lines in the oldest and simplest form of DXF (R12), in mm"""
    out = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009", "9", "$INSUNITS", "70", "4", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for q in loops:
        out += ["0", "POLYLINE", "8", "CUT", "66", "1", "70", "1", "10", "0.0", "20", "0.0", "30", "0.0"]
        for a, b in q:
            out += ["0", "VERTEX", "8", "CUT", "10", f"{a:.4f}", "20", f"{b:.4f}", "30", "0.0"]
        out += ["0", "SEQEND", "8", "CUT"]
    write_text(path, "\n".join(out + ["0", "ENDSEC", "0", "EOF"]) + "\n")


# --------------------------------------------------------------------------- #
# STEP
# --------------------------------------------------------------------------- #
def _spline(u: Sequence[float], P: np.ndarray, d0: np.ndarray, d1: np.ndarray) -> np.ndarray:
    """Control points (n + 2, ...) of the cubic B-spline through the points P at u, with the slopes d0 and d1 at its ends"""
    n = len(u); k = np.concatenate([[u[0]] * 3, u, [u[-1]] * 3]); A = np.zeros((n + 2, n + 2)); b = np.zeros((n + 2,) + P.shape[1:]); A[0, 0] = A[-1, -1] = 1; b[0], b[-1] = P[0], P[-1]
    q = 3 / (u[1] - u[0]); A[1, 0], A[1, 1], b[1] = -q, q, d0; q = 3 / (u[-1] - u[-2]); A[-2, -2], A[-2, -1], b[-2] = -q, q, d1
    for i in range(1, n - 1):                                                  # the three functions that are not zero at the knot
        t = u[i]; j = i + 3; a = (k[j + 1] - t) / (k[j + 1] - k[j - 1]); c = (t - k[j - 1]) / (k[j + 1] - k[j - 1])
        A[i + 1, i:i + 3] = a * (k[j + 1] - t) / (k[j + 1] - k[j - 2]), a * (t - k[j - 2]) / (k[j + 1] - k[j - 2]) + c * (k[j + 2] - t) / (k[j + 2] - k[j - 1]), c * (t - k[j - 1]) / (k[j + 2] - k[j - 1]); b[i + 1] = P[i]
    return np.linalg.solve(A, b.reshape(n + 2, -1)).reshape(b.shape)


class Step:
    """Writes solids with flat, round and free faces.  Opens in CAD programs and in CST, HFSS and FEKO"""

    def __init__(self, name: str):
        self.lines: List[str] = []; self.name, self.items = name, []; self.points: Dict[Tuple[float, ...], Tuple[str, str]] = {}; self.shell: List[str] = []; add = self.add
        app = add("APPLICATION_CONTEXT('automotive design')"); add(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,{app})"); ctx = add(f"PRODUCT_CONTEXT('',{app},'mechanical')"); prod = add(f"PRODUCT('{name}','{name}','',({ctx}))"); add(f"PRODUCT_RELATED_PRODUCT_CATEGORY('part','',({prod}))")
        form = add(f"PRODUCT_DEFINITION_FORMATION('','',{prod})"); dc = add(f"PRODUCT_DEFINITION_CONTEXT('part definition',{app},'design')"); pd = add(f"PRODUCT_DEFINITION('design','',{form},{dc})"); self.shape = add(f"PRODUCT_DEFINITION_SHAPE('','',{pd})")
        mm = add("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))"); rad = add("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))"); sr = add("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())"); tol = add(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-5),{mm},'distance_accuracy_value','')")
        self.space = add(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT(({tol}))GLOBAL_UNIT_ASSIGNED_CONTEXT(({mm},{rad},{sr}))REPRESENTATION_CONTEXT('',''))")

    def add(self, text: str) -> str:
        self.lines.append(f"#{len(self.lines) + 1}={text};"); return f"#{len(self.lines)}"

    @staticmethod
    def num(v) -> str:
        t = f"{float(v) + 0.0:.10g}"; t = "0" if t == "-0" else t; return t.replace("e", ".E") if "e" in t and "." not in t else t.replace("e", "E") if "." in t else t + "."

    def vec(self, v) -> str:
        return "(" + ",".join(self.num(round(float(q), 10)) for q in v) + ")"

    def point(self, p) -> str:
        return self.add(f"CARTESIAN_POINT('',{self.vec(p)})")

    def vertex(self, p) -> Tuple[str, str]:
        k = tuple(np.round(p, 7) + 0.0)
        if k not in self.points:
            c = self.point(p); self.points[k] = (c, self.add(f"VERTEX_POINT('',{c})"))
        return self.points[k]

    def axes(self, p, n, r) -> str:
        return self.add(f"AXIS2_PLACEMENT_3D('',{self.point(p)},{self.add(chr(68) + 'IRECTION(' + chr(39) * 2 + ',' + self.vec(n) + ')')},{self.add('DIRECTION(' + chr(39) * 2 + ',' + self.vec(r) + ')')})")

    # -- edges: the result is used with + or - for its direction
    def edge(self, p, q, curve: str) -> str:
        return self.add(f"EDGE_CURVE('',{self.vertex(p)[1]},{self.vertex(q)[1]},{curve},.T.)")

    def line(self, p, q) -> str:
        d = np.subtract(q, p); d = d / np.linalg.norm(d); return self.edge(p, q, self.add(f"LINE('',{self.vertex(p)[0]},{self.add('VECTOR(' + chr(39) * 2 + ',' + self.add('DIRECTION(' + chr(39) * 2 + ',' + self.vec(d) + ')') + ',1.)')})"))

    def arcs(self, centre, n, r, radius, angles: Sequence[float]) -> List[str]:
        """Arcs of one circle around n between the angles, counted from r"""
        centre, n, r = (np.asarray(v, float) for v in (centre, n, r)); b = np.cross(n, r); at = lambda q: centre + radius * (math.cos(q) * r + math.sin(q) * b); c = self.add(f"CIRCLE('',{self.axes(centre, n, r)},{self.num(radius)})"); return [self.edge(at(p), at(q), c) for p, q in zip(angles, angles[1:])]

    def free(self, u, P) -> str:
        """Edge along a cubic B-spline with the control points P"""
        c = "(" + ",".join(self.point(p) for p in P) + ")"; m = "(4," + "1," * (len(u) - 2) + "4)"; k = self.vec(u); return self.edge(P[0], P[-1], self.add(f"B_SPLINE_CURVE_WITH_KNOTS('',3,{c},.UNSPECIFIED.,.F.,.F.,{m},{k},.UNSPECIFIED.)"))

    # -- faces
    def plane(self, p, n, r) -> str:
        return self.add(f"PLANE('',{self.axes(p, n, r)})")

    def cylinder(self, p, n, r, radius) -> str:
        return self.add(f"CYLINDRICAL_SURFACE('',{self.axes(p, n, r)},{self.num(radius)})")

    def tube(self, u, P, w) -> str:
        """Free surface: cubic along u, half a circle across, control points P (along, 5) with the weights w"""
        pts = "(" + ",".join("(" + ",".join(self.point(p) for p in row) + ")" for row in P) + ")"; row = self.vec(w)
        return self.add(f"(BOUNDED_SURFACE()B_SPLINE_SURFACE(3,2,{pts},.UNSPECIFIED.,.F.,.F.,.F.)B_SPLINE_SURFACE_WITH_KNOTS((4,{'1,' * (len(u) - 2)}4),(3,2,3),{self.vec(u)},(0.,1.,2.),.UNSPECIFIED.)GEOMETRIC_REPRESENTATION_ITEM()RATIONAL_B_SPLINE_SURFACE(({','.join([row] * len(P))}))REPRESENTATION_ITEM('')SURFACE())")

    def face(self, surface: str, loops: Sequence[Sequence[str]], same: bool = True) -> None:
        """loops: edges with a sign in front, counter-clockwise seen from outside, the outer line first.  same: the surface looks outwards"""
        b = []
        for i, q in enumerate(loops):
            e = ",".join(self.add(f"ORIENTED_EDGE('',*,*,{v[1:]},{'.T.' if v[0] == '+' else '.F.'})") for v in q); b.append(self.add(f"{'FACE_BOUND' if i else 'FACE_OUTER_BOUND'}('',{self.add('EDGE_LOOP(' + chr(39) * 2 + ',(' + e + '))')},.T.)"))
        self.shell.append(self.add(f"ADVANCED_FACE('',({','.join(b)}),{surface},{'.T.' if same else '.F.'})"))

    def solid(self, name: str) -> None:
        self.items.append(self.add(f"MANIFOLD_SOLID_BREP('{name}',{self.add('CLOSED_SHELL(' + chr(39) * 2 + ',(' + ','.join(self.shell) + '))')})")); self.shell = []; self.points = {}

    def write(self, path: str) -> None:
        rep = self.add(f"ADVANCED_BREP_SHAPE_REPRESENTATION('',({self.axes((0, 0, 0), (0, 0, 1), (1, 0, 0))},{','.join(self.items)}),{self.space})"); self.add(f"SHAPE_DEFINITION_REPRESENTATION({self.shape},{rep})")
        write_text(path, f"ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('{self.name}, millimetres'),'2;1');\nFILE_NAME('" + os.path.basename(path).replace("'", "") + "','2026-01-01T00:00:00',(''),(''),'helix_antenna_tool.py','','');\nFILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n" + "\n".join(self.lines) + "\nENDSEC;\nEND-ISO-10303-21;\n")


def _step_wire(s: Step, h: Helix) -> None:
    w = Wire(h); a = w.a; HALF = math.sqrt(0.5); weights = (1, HALF, 1, HALF, 1); PI = math.pi

    def ring(f):                                                            # the end of a piece: two half circles
        P, T, N, _ = f; return s.arcs(P, T, N, a, (0, PI, 2 * PI))
    start = w.frame((0.0, w.bottom), (0.0, 1.0)); up = w.frame(*w.bend(0.0)); rings = [ring(start), ring(up)]; N = start[2]
    seams = [s.line(start[0] + a * k * N, up[0] + a * k * N) for k in (1, -1)]; around = s.cylinder(start[0], (0, 0, 1), N, a)
    loop = lambda r0, r1, half, seam: [f"+{seam[1 - half]}", f"-{r1[half]}", f"-{seam[half]}", f"+{r0[half]}"]                 # along the far seam, back across the end, back along the near seam
    s.face(s.plane(start[0], (0, 0, -1), N), [[f"-{rings[0][1]}", f"-{rings[0][0]}"]])
    for half in (0, 1):
        s.face(around, [loop(rings[0], rings[1], half, seams)])
    for f, u in w.pieces(16):
        across = lambda q: np.array([(lambda P, T, N, B: P + a * k * (math.cos(v) * N + math.sin(v) * B))(*w.frame(*f(q))) for v, k in zip(np.arange(9) * PI / 4, (1, 1 / HALF) * 4 + (1,))])      # control points of the full circle
        e = 1e-5 * (u[-1] - u[0]); slope = lambda q: (across(q + e) - across(q - e)) / 2 / e; P = _spline(u, np.array([across(q) for q in u]), slope(u[0]), slope(u[-1])); P[0], P[-1] = across(u[0]), across(u[-1])
        rings.append(ring(w.frame(*f(u[-1])))); seams = [s.free(u, P[:, 0]), s.free(u, P[:, 4])]
        for half in (0, 1):
            s.face(s.tube(u, P[:, 4 * half:4 * half + 5], weights), [loop(rings[-2], rings[-1], half, seams)], False)
    P, T, N, _ = w.frame(*f(u[-1])); s.face(s.plane(P, T, N), [[f"+{rings[-1][0]}", f"+{rings[-1][1]}"]]); s.solid("wire")


def _step_strip(s: Step, h: Helix) -> None:
    r0, r1, z0, z1, end = strip_corners(h); X, Z = (1, 0, 0), (0, 0, 1)
    if h.hand:                                                              # turned clockwise: count from its other end
        X = (math.cos(end), -math.sin(end), 0)
    X = np.array(X, float); Y = np.cross(Z, X); at = lambda q, r, z: r * (math.cos(q) * X + math.sin(q) * Y) + [0, 0, z]; arc = {(r, z): s.arcs((0, 0, z), Z, X, r, (0, end))[0] for r in (r0, r1) for z in (z0, z1)}
    across = {(q, z): s.line(at(q, r0, z), at(q, r1, z)) for q in (0, end) for z in (z0, z1)}; up = {(q, r): s.line(at(q, r, z0), at(q, r, z1)) for q in (0, end) for r in (r0, r1)}
    s.face(s.plane((0, 0, z1), Z, X), [[f"+{arc[r1, z1]}", f"-{across[end, z1]}", f"-{arc[r0, z1]}", f"+{across[0, z1]}"]]); s.face(s.plane((0, 0, z0), (0, 0, -1), X), [[f"-{arc[r1, z0]}", f"-{across[0, z0]}", f"+{arc[r0, z0]}", f"+{across[end, z0]}"]])
    s.face(s.cylinder((0, 0, 0), Z, X, r1), [[f"+{arc[r1, z0]}", f"+{up[end, r1]}", f"-{arc[r1, z1]}", f"-{up[0, r1]}"]]); s.face(s.cylinder((0, 0, 0), Z, X, r0), [[f"-{arc[r0, z0]}", f"+{up[0, r0]}", f"+{arc[r0, z1]}", f"-{up[end, r0]}"]], False)
    s.face(s.plane(at(0, r0, z0), -Y, X), [[f"+{across[0, z0]}", f"+{up[0, r1]}", f"-{across[0, z1]}", f"-{up[0, r0]}"]]); n = math.cos(end) * Y - math.sin(end) * X; s.face(s.plane(at(end, r0, z0), n, math.cos(end) * X + math.sin(end) * Y), [[f"-{across[end, z0]}", f"+{up[end, r0]}", f"+{across[end, z1]}", f"-{up[end, r1]}"]]); s.solid("matching strip")


def _step_plate(s: Step, h: Helix) -> None:
    t, R, r, x = plate_thickness(h), h.plate / 2, hole(h) / 2, h.diameter / 2; X, Z, D = (1, 0, 0), (0, 0, 1), (0, 0, -1); PI = math.pi
    circle = lambda c, q, z: s.arcs((c, 0, z), Z, X, q, (0, PI, 2 * PI)); fwd = lambda c: [f"+{c[0]}", f"+{c[1]}"]; back = lambda c: [f"-{c[1]}", f"-{c[0]}"]

    def wall(c, q, low, high, z0, z1, out):
        a, b = (s.line((c + k * q, 0, z0), (c + k * q, 0, z1)) for k in (1, -1)); surface = s.cylinder((c, 0, 0), Z, X, q)
        for i, (p, e) in enumerate(((a, b), (b, a))):
            s.face(surface, [[f"+{low[i]}", f"+{e}", f"-{high[i]}", f"-{p}"] if out else [f"-{low[i]}", f"+{p}", f"+{high[i]}", f"-{e}"]], out)
    low, high = circle(0, R, -t), circle(0, R, h.cup); foot = [circle(x, r, z) for z in (-t, 0.0)]; wall(0, R, low, high, -t, h.cup, True); wall(x, r, *foot, -t, 0.0, False); s.face(s.plane((0, 0, -t), D, X), [back(low), fwd(foot[0])])
    if h.cup:
        a, b = circle(0, R - t, 0.0), circle(0, R - t, h.cup); wall(0, R - t, a, b, 0.0, h.cup, False); s.face(s.plane((0, 0, h.cup), Z, X), [fwd(high), back(b)]); high = a
    s.face(s.plane((0, 0, 0), Z, X), [fwd(high), back(foot[1])]); s.solid("ground plane")


def write_step(path: str, h: Helix) -> None:
    s = Step("helical antenna"); _step_wire(s, h); _step_strip(s, h); _step_plate(s, h); s.write(path)


# --------------------------------------------------------------------------- #
# NEC-2
# --------------------------------------------------------------------------- #
def nec_deck(h: Helix) -> str:
    """The wire in straight pieces.  Without the matching strip, because NEC-2 is not reliable where the thickness of a wire changes"""
    lam = h.lam / 1000; P = h._wire(h.freq)[0] * lam; f = [0.75 * h.freq, 1.2 * h.freq]; n = 19
    out = [f"CM Helical antenna for {h.freq:g} GHz, {h.turns} turns, {ha.HANDS[h.hand]}.  Written by helix_antenna_tool.py", "CM The ground plane has no end, so nothing goes to the back.  The matching strip is left out: NEC-2 is not reliable", "CM where the thickness of a wire changes.  The impedance is therefore the one without the strip, about 100 ohm.", "CE"]
    out += [f"GW {i + 1},{2 if i else 1}," + ",".join(f"{v:.7f}" for v in (*P[i], *P[i + 1])) + f",{h.wire / 2000:.7f}" for i in range(len(P) - 1)]
    return "\n".join(out + ["GE 1", "GN 1", "EX 0,1,1,0,1.0,0.0", f"FR 0,1,0,0,{1000 * h.freq:.6g},0", "RP 0,91,2,1000,0.0,0.0,1.0,90.0", f"FR 0,{n},0,0,{1000 * f[0]:.6g},{1000 * (f[1] - f[0]) / (n - 1):.6g}", "RP 0,1,1,1000,0.0,0.0,1.0,1.0", "EN"]) + "\n"


# --------------------------------------------------------------------------- #
# CST Studio Suite
# --------------------------------------------------------------------------- #
def _with(name: str, rows) -> str:
    return f"With {name}\n" + "".join(f"     .{r[0]}" + (" " + ", ".join(f'"{v + 0.0:.7g}"' if isinstance(v, float) else f'"{v}"' for v in r[1:]) if len(r) > 1 else "") + "\n" for r in rows) + "End With\n"


def _part(kind: str, name: str, rows) -> str:
    return _with(kind, [("Reset",), ("Name", name), ("Component", "helix"), ("Material", COPPER), *rows, ("Create",)])


def _tube(name: str, axis_at, r_out: float, r_in: float, z0: float, z1: float) -> str:
    return _part("Cylinder", name, [("OuterRadius", float(r_out)), ("InnerRadius", float(r_in)), ("Axis", "z"), ("Zrange", float(z0), float(z1)), ("Xcenter", float(axis_at[0])), ("Ycenter", float(axis_at[1])), ("Segments", "0")])


def _ball(name: str, at, r: float) -> str:
    return _part("Sphere", name, [("Axis", "z"), ("CenterRadius", float(r)), ("TopRadius", "0"), ("BottomRadius", "0"), ("Center", *(float(v) for v in at)), ("Segments", "0")])


def _sweep(name: str, laws, t0: float, t1: float, P, T, N, r: float) -> str:
    """Round wire along a curve given by formulas.  The circle lies across the start of the curve"""
    wcs = _with("WCS", [("SetNormal", *map(float, T)), ("SetOrigin", *map(float, P)), ("SetUVector", *map(float, N)), ("ActivateWCS", "local")])
    return (wcs + _with("Circle", [("Reset",), ("Name", "circle"), ("Curve", name + "_section"), ("Radius", float(r)), ("Xcenter", "0.0"), ("Ycenter", "0.0"), ("Segments", "0"), ("Create",)]) + 'WCS.ActivateWCS "global"\n'
            + _with("AnalyticalCurve", [("Reset",), ("Name", "line"), ("Curve", name + "_path"), ("LawX", laws[0]), ("LawY", laws[1]), ("LawZ", laws[2]), ("ParameterRange", float(t0), float(t1)), ("Create",)])
            + _with("SweepCurve", [("Reset",), ("Name", name), ("Component", "helix"), ("Material", COPPER), ("Twistangle", "0.0"), ("Taperangle", "0.0"), ("Path", name + "_path:line"), ("Curve", name + "_section:circle"), ("Create",)]))


def setup_steps(fmin: float, fmax: float) -> List[Tuple[str, str]]:
    """Units, frequency range, open boundaries, empty background and copper, with the settings of the CST-MATLAB-API"""
    sides = ("Xmin", "Xmax", "Ymin", "Ymax", "Zmin", "Zmax")
    return [
        ("units and frequency", _with("Units", [("Geometry", "mm"), ("Frequency", "GHz"), ("Time", "ns"), ("TemperatureUnit", "Kelvin"), ("Voltage", "V"), ("Current", "A"), ("Resistance", "Ohm"), ("Conductance", "S"), ("Capacitance", "PikoF"), ("Inductance", "NanoH")]) + f'Solver.FrequencyRange "{fmin:g}", "{fmax:g}"\n'),
        ("boundaries", _with("Boundary", [(s, "expanded open") for s in sides] + [(a + "symmetry", "none") for a in "XYZ"] + [("ApplyInAllDirections", "False")])),
        ("background", _with("Background", [("ResetBackground",)] + [(s + "Space", "0.0") for s in sides] + [("ApplyInAllDirections", "False")])
         + _with("Material", [("Reset",), ("FrqType", "all"), ("Type", "Normal"), ("MaterialUnit", "Frequency", "Hz"), ("MaterialUnit", "Geometry", "m"), ("MaterialUnit", "Time", "s"), ("MaterialUnit", "Temperature", "Kelvin"), ("Epsilon", "1.0"), ("Mue", "1.0"),
                              ("Sigma", "0.0"), ("TanD", "0.0"), ("TanDFreq", "0.0"), ("TanDGiven", "False"), ("TanDModel", "ConstSigma"), ("SigmaM", "0"), ("TanDM", "0.0"), ("TanDMFreq", "0.0"), ("TanDMGiven", "False"), ("TanDMModel", "ConstSigma"),
                              ("DispModelEps", "None"), ("DispModelMue", "None"), ("Colour", "0.6", "0.6", "0.6"), ("ChangeBackgroundMaterial",)])),
        ("copper", _with("Material", [("Reset",), ("Name", COPPER), ("FrqType", "all"), ("Type", "Lossy metal"), ("SetMaterialUnit", "GHz", "mm"), ("Mue", "1.0"), ("Kappa", "5.8e+007"), ("Rho", "8930.0"), ("ThermalType", "Normal"), ("ThermalConductivity", "401.0"),
                                      ("Colour", "1", "1", "0"), ("Wireframe", "False"), ("Transparency", "0"), ("Create",)]))]


def cst_steps(h: Helix, fmin: float, fmax: float) -> List[Tuple[str, str]]:
    """The model as (title, VBA text) for the history list.  A discrete port fills the gap between the ground plane and the foot of the wire"""
    w = Wire(h); R, a, z0, S, g = w.R, w.a, w.z0, h.spacing, w.hand; t = plate_thickness(h); gap = float(f"{0.35 * (h.start - SHEET / 2):.2g}"); n = lambda v: f"{v:.7g}"; TAU = 2 * math.pi; mid = TAU * FLAT; end = TAU * h.turns
    x, y = f"{n(R)}*cos(t)", f"{n(g * R)}*sin(t)"; P, T, N, _ = w.frame((0.0, z0), (1.0, 0.0)); k = w.turn / math.hypot(w.turn, S); up = S / math.hypot(w.turn, S); Q, V, M, _ = w.frame((FLAT * w.turn, z0), (k, up)); r0, r1, s0, s1, sector = strip_corners(h)
    line = [(r1 * math.cos(q), g * r1 * math.sin(q)) for q in np.linspace(0, sector, 25)] + [(r0 * math.cos(q), g * r0 * math.sin(q)) for q in np.linspace(sector, 0, 25)]
    plate = _tube("ground_plane", (0, 0), h.plate / 2, 0, -t, 0) + (_tube("rim", (0, 0), h.plate / 2, h.plate / 2 - t, 0, h.cup) + 'Solid.Add "helix:ground_plane", "helix:rim"\n' if h.cup else "")
    strip = _part("Extrude", "strip", [("Mode", "Pointlist"), ("Height", float(SHEET)), ("Twist", "0.0"), ("Taper", "0.0"), ("Origin", "0.0", "0.0", float(s0)), ("Uvector", "1.0", "0.0", "0.0"), ("Vvector", "0.0", "1.0", "0.0"), ("Point", *map(float, line[0]))] + [("LineTo", *map(float, p)) for p in line[1:]])
    return setup_steps(fmin, fmax) + [
        ("ground plane", plate),
        ("foot of the wire", _tube("wire", (R, 0), a, 0, gap, z0) + _ball("corner_1", P, a) + 'Solid.Add "helix:wire", "helix:corner_1"\n'),
        ("level part", _sweep("level", (x, y, n(z0)), 0.0, mid, P, T, N, a) + 'Solid.Add "helix:wire", "helix:level"\n'),
        ("helix", _ball("corner_2", Q, a) + 'Solid.Add "helix:wire", "helix:corner_2"\n' + _sweep("turns", (x, y, f"{n(z0)}+{n(S / TAU)}*(t-{n(mid)})"), mid, end, Q, V, M, a) + 'Solid.Add "helix:wire", "helix:turns"\n'),
        ("matching strip", strip + 'Solid.Add "helix:wire", "helix:strip"\n'),
        ("port", _with("DiscretePort", [("Reset",), ("PortNumber", "1"), ("Type", "SParameter"), ("Label", ""), ("Impedance", "50"), ("VoltagePortImpedance", "0.0"), ("Voltage", "1.0"), ("Current", "1.0"), ("SetP1", "False", float(R), "0.0", "0.0"), ("SetP2", "False", float(R), "0.0", float(gap)), ("InvertDirection", "False"), ("LocalCoordinates", "False"), ("Monitor", "True"), ("Radius", "0.0"), ("Wire", ""), ("Position", "end1"), ("Create",)])),
        ("far field", _with("Monitor", [("Reset",), ("Name", f"farfield (f={h.freq:g})"), ("Domain", "Frequency"), ("FieldType", "Farfield"), ("Frequency", float(h.freq)), ("UseSubvolume", "False"), ("ExportFarfieldSource", "False"), ("Create",)]))]


def write_cst_macro(path: str, h: Helix, fmin: float, fmax: float) -> None:
    """Macro for the VBA editor of CST (new, empty project)"""
    q = lambda s: '"' + s.replace('"', '""') + '"'; steps = cst_steps(h, fmin, fmax)
    M = ["' Helical antenna, written by helix_antenna_tool.py", "' Open a new, empty Microwave Studio project, then open this file in the VBA macro editor and run it.", "Option Explicit", "Dim H As String", "", "Sub Main"] + [f"  Step{i}" for i in range(1, len(steps) + 1)] + ["End Sub", ""]
    for i, (title, code) in enumerate(steps, 1):
        M += [f"Sub Step{i}", '  H = ""'] + [f"  L {q(r)}" for r in code.strip().split("\n")] + [f"  AddToHistory {q(title)}, H", "End Sub", ""]
    with open(path, "w", newline="\r\n") as f:
        f.write("\n".join(M + ["Sub L(s As String)", "  H = H & s & vbLf", "End Sub", ""]))


def construct_in_cst(h: Helix, fmin: float, fmax: float, progress=None):
    """Opens a new project in CST Studio Suite (Windows) and builds the antenna"""
    steps = cst_steps(h, fmin, fmax)
    try:
        import win32com.client  # type: ignore
    except ImportError:
        raise RuntimeError("The direct link needs Windows, CST Studio Suite and pywin32 (pip install pywin32). Elsewhere use Export: the file name_cst.bas builds the same model.") from None
    mws = win32com.client.Dispatch("CSTStudio.Application").NewMWS()
    for i, (title, code) in enumerate(steps):
        if progress:
            progress(f"CST: {title} ({i + 1} of {len(steps)})")
        mws.AddToHistory(title, code)
    return mws


# --------------------------------------------------------------------------- #
# all files
# --------------------------------------------------------------------------- #
def write_text(path: str, text: str) -> None:
    with open(path, "w", newline="\n") as f:
        f.write(text)


def write_csv(path: str, head: Sequence[str], rows) -> None:
    write_text(path, ",".join(head) + "\n" + "".join(",".join(f"{v:.6g}" for v in r) + "\n" for r in rows))


def export_all(base: str, h: Helix, sweep=None) -> List[str]:
    """All files.  Returns their names.  sweep: results of h.sweep(), worked out here if they are missing"""
    base = os.path.splitext(base)[0] if os.path.splitext(base)[1].lower() in (".step", ".stl", ".bas", ".csv", ".nec", ".dxf") else base; os.makedirs(os.path.dirname(base) or ".", exist_ok=True); out = []; db = lambda v: 10 * np.log10(np.maximum(v, 1e-9))

    def add(end, write):
        write(base + end); out.append(base + end)

    def pattern(p):
        s = h.solve(); t = np.arange(-180, 181.0); g = [db(v) for ph in (0, 90) for v in s.gain(abs(t), np.where(t < 0, ph + 180.0, ph))]; write_csv(p, ("angle_deg", "rhcp_dbic_phi0", "lhcp_dbic_phi0", "rhcp_dbic_phi90", "lhcp_dbic_phi90"), zip(t, *g))
    add(".step", lambda p: write_step(p, h)); add(".stl", lambda p: write_stl(p, np.concatenate(list(solids(h).values()))))
    if h.diameter >= Holder.SMALLEST:
        holder = Holder(h); side = 2 * holder.R + 5; add("_holder.stl", lambda p: write_stl(p, holder.printed(), "holder for a helical antenna, mm")); add("_holder.dxf", lambda p: write_dxf(p, [[(x + k * side, z) for x, z in q] for k in (0, 1) for q in holder.outline(k)]))
    add(".nec", lambda p: write_text(p, nec_deck(h))); add("_cst.bas", lambda p: write_cst_macro(p, h, 0.7 * h.freq, 1.3 * h.freq))
    add("_pattern.csv", pattern); add("_sweep.csv", lambda p: write_csv(p, ("freq_ghz", "gain_dbic", "axial_ratio_db", "s11_db", "resistance_ohm", "reactance_ohm"), [(r["freq"], r["gain"], r["axial"], r["s11"], r["r"], r["x"]) for r in sweep or h.sweep()])); return out
