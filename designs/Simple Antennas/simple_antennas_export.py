"""
simple_antennas_export.py - files and CST model of a ground plane, a dipole, a J-pole or a collinear antenna.

    name.step          the wires as solids (STEP AP214, mm)
    name.stl           the same as triangles
    name_holder.stl    part for a 3D printer: a holder on a square arm for the dipole, a clip for J-pole and collinear.  Print two or more clips
    name.nec           input file for NEC-2
    name_cst.bas       macro that builds the model in CST Studio Suite
    name_list.csv      what to cut and where to bend
    name_pattern.csv, name_sweep.csv   results

construct_in_cst() sends the model to CST on Windows directly (needs CST and pywin32).

!! The macro and the direct link follow the CST documentation and the CST-MATLAB-API.  They have not been run in a CST installation.
"""
from __future__ import annotations

import math
import os
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from simple_antennas import C0, KINDS, SIGMA, Simple

COPPER = "Copper (annealed)"
X, Y, Z = np.eye(3)


# --------------------------------------------------------------------------- #
# shape
# --------------------------------------------------------------------------- #
def port_gap(s: Simple) -> float:
    """Gap in the wire for the cable.  Ground plane: between the disc and the upright wire"""
    return min(2.0, 0.008 * s.lam) if s.kind == 0 else s.gap


def disc(s: Simple) -> Tuple[float, float]:
    """Radius and thickness of the disc that joins the lower wires of a ground plane antenna"""
    return max(6.0, 2.5 * s.wire), 2.0


def paths(s: Simple) -> List[Tuple[str, np.ndarray]]:
    """Name and corners of every wire.  J-pole and collinear: one bent wire"""
    if s.kind == 0:
        q = math.radians(s.slope); t = -disc(s)[1] / 2; out = [("upright wire", np.array([[0, 0, port_gap(s)], [0, 0, s.length]]))]
        for i in range(int(s.radials)):
            p = 2 * math.pi * i / s.radials; e = s.length * np.array([math.cos(q) * math.cos(p), math.cos(q) * math.sin(p), -math.sin(q)]); out.append((f"lower wire {i + 1}", np.array([[0, 0, t], e])))
        return out
    if s.kind == 1:
        return [("upper half", np.array([[0, 0, s.gap / 2], [0, 0, s.length]])), ("lower half", np.array([[0, 0, -s.length], [0, 0, -s.gap / 2]]))]
    return [("wire", np.array(s.corners(), float))]


def _unit(v) -> np.ndarray:
    return np.asarray(v, float) / np.linalg.norm(v)


def _track(P: np.ndarray, r: float) -> List[Tuple]:
    """A wire with round bends of radius r: straight pieces ('line', from, to) and bends ('bend', centre, from, to, axis)"""
    out = []; a = P[0]
    for i in range(1, len(P) - 1):
        u, v = _unit(P[i] - P[i - 1]), _unit(P[i + 1] - P[i]); p, q = P[i] - r * u, P[i] + r * v
        if np.linalg.norm(p - a) > 1e-6:
            out.append(("line", a, p))
        out.append(("bend", P[i] - r * u + r * v, p, q, np.cross(u, v))); a = q
    return out + [("line", a, P[-1])]


def tube(P: np.ndarray, a: float, r: float = 0.0, sides: int = 20, steps: int = 6) -> np.ndarray:
    """Round wire along the corners P as triangles"""
    T = _unit(P[1] - P[0]); U = _unit(np.cross(T, X if abs(T[0]) < 0.9 else Y)); V = np.cross(T, U); q = np.arange(sides) / sides * 2 * math.pi; ring = lambda p: p + a * (np.cos(q)[:, None] * U + np.sin(q)[:, None] * V); R = [ring(P[0])]
    for t in _track(P, r):
        if t[0] == "line":
            R.append(ring(t[2]))
        else:
            _, c, p, _, n = t; e = _unit(p - c); f = np.cross(n, e); U0, V0 = U, V
            for k in range(1, steps + 1):
                w = math.pi / 2 * k / steps; turn = lambda v: math.cos(w) * v + math.sin(w) * np.cross(n, v) + (1 - math.cos(w)) * (n @ v) * n; U, V = turn(U0), turn(V0); R.append(ring(c + r * (math.cos(w) * e + math.sin(w) * f)))
    return loft(np.array(R))


def loft(R: np.ndarray) -> np.ndarray:
    """Closed body between rings of points"""
    n = R.shape[1]; j = np.roll(np.arange(n), -1); A, B = R[:-1], R[1:]; T = [np.stack([A, A[:, j], B[:, j]], 2).reshape(-1, 3, 3), np.stack([A, B[:, j], B], 2).reshape(-1, 3, 3)]
    for e, turn in ((R[0], True), (R[-1], False)):
        t = np.stack([np.repeat(e[:1], n - 2, 0), e[1:-1], e[2:]], 1); T.append(t[:, ::-1] if turn else t)
    return np.concatenate(T)


def solids(s: Simple) -> Dict[str, np.ndarray]:
    out = {n: tube(P, s.wire / 2, s.bend() if s.kind >= 2 else 0.0) for n, P in paths(s)}
    if s.kind == 0:
        r, t = disc(s); out["disc"] = tube(np.array([[0, 0, -t], [0, 0, 0]], float), r, sides=48)
    return out


def write_stl(path: str, T: np.ndarray, text: str = "simple antenna, mm") -> None:
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); n /= np.maximum(np.linalg.norm(n, axis=1), 1e-30)[:, None]; rec = np.zeros(len(T), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]); rec["n"], rec["v"] = n, T
    with open(path, "wb") as f:
        f.write(text.encode("ascii").ljust(80)); f.write(np.uint32(len(T)).tobytes()); f.write(rec.tobytes())


# --------------------------------------------------------------------------- #
# parts for a 3D printer: a cross-section made of cells that is pulled along one axis
# --------------------------------------------------------------------------- #
def _ears(c: Sequence[Tuple[float, float]]) -> List[List[Tuple[float, float]]]:
    """Cuts a polygon (counter-clockwise) into triangles, always the ear with the best shape first"""
    area = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]); c = list(c); out = []
    while len(c) > 3:
        best = None
        for i in range(len(c)):
            p, q, r = c[i - 1], c[i], c[(i + 1) % len(c)]; s = area(p, q, r)
            if s <= 1e-9 or any(v not in (p, q, r) and area(p, q, v) >= -1e-9 and area(q, r, v) >= -1e-9 and area(r, p, v) >= -1e-9 for v in c):
                continue
            shape = s / max(math.dist(p, q), math.dist(q, r), math.dist(r, p)) ** 2
            if best is None or shape > best[0]:
                best = shape, i
        i = best[1]; out.append([c[i - 1], c[i], c[(i + 1) % len(c)]]); del c[i]
    return out + [c]


def pull(cells: Sequence[Sequence[Tuple[float, float]]], z: Sequence[float], fill: Sequence[set]) -> np.ndarray:
    """Surface of the filled cells.  cells: polygons (x, y) that share their corners, z: heights of the layers, fill: the filled cells of every layer"""
    key = lambda p: (round(p[0], 6), round(p[1], 6)); owner = {(key(p), key(q)): i for i, c in enumerate(cells) for p, q in zip(c, c[1:] + c[:1])}; ears = [_ears(c) for c in cells]; T = []
    for k, f in enumerate(fill):
        z0, z1 = z[k], z[k + 1]
        for i in f:
            c = cells[i]
            for p, q in zip(c, c[1:] + c[:1]):
                if owner.get((key(q), key(p))) not in f:
                    T += [[(*p, z0), (*q, z0), (*q, z1)], [(*p, z0), (*q, z1), (*p, z1)]]
            if k == 0 or i not in fill[k - 1]:
                T += [[(*v, z0) for v in t[::-1]] for t in ears[i]]
            if k == len(fill) - 1 or i not in fill[k + 1]:
                T += [[(*v, z1) for v in t] for t in ears[i]]
    return np.array(T, float)


class Clip:
    """Holds the two wires of a J in open slots, or one wire in one of them, on a round or square pole.  A cable tie goes round the waist.  The wires run along z, the first one at
    x = 0 and the second one at x = gap, both at y = 0.  The pole lies in the notch at the back"""
    SIDE, FLOOR, WAIST, HEIGHT = 3.2, 2.4, 1.6, (0.0, 3.0, 8.2, 11.2)

    def __init__(self, s: Simple):
        w = s.coat or s.wire; r = self.r = w / 2 + 0.1; g = self.gap = s.gap; a, b = -r - self.SIDE, g + r + self.SIDE; m = (a + b) / 2; self.notch = v = min(8.0, (b - a) / 2 - self.WAIST - 1.0); front = r + 0.6; self.back = back = -(r + self.FLOOR + v); u = self.WAIST
        slot = lambda x: [(x - r, front)] + [(x + r * math.cos(math.radians(q)), r * math.sin(math.radians(q))) for q in range(180, 361, 30)] + [(x + r, front)]
        body = [(a + u, back), (m - v, back), (m, back + v), (m + v, back), (b - u, back), (b - u, front)] + slot(g)[::-1] + slot(0.0)[::-1] + [(a + u, front)]
        self.cells = [body, [(a, back), (a + u, back), (a + u, front), (a, front)], [(b - u, back), (b, back), (b, front), (b - u, front)]]; self.fill = [{0, 1, 2}, {0}, {0, 1, 2}]; self.pole = back + v

    def triangles(self) -> np.ndarray:
        return pull(self.cells, self.HEIGHT, self.fill)


class Holder:
    """Holds the two halves of a dipole on a square arm of wood or plastic.  Each half ends in an open trough, where the cable is soldered to it, and a wall keeps them apart.  Two cheeks
    sit beside the arm, a screw of 3 mm through one of them holds it.  Here the dipole runs along z, the arm along y, and the arm lies at negative x"""
    SCREW, ARM = 2.7, 15.0                                                  # hole for a screw that cuts its own thread, width of the arm (mm)

    def __init__(self, s: Simple):
        D, d = self.ARM, s.coat or s.wire; r = self.r = d / 2 + 0.1; t = max(2.4, 0.15 * D); w = self.w = max(5.0, r + 3, 0.25 * D); c = self.rise = max(D / 2, d / 2 + 1.2); self.top = c + r + max(2.0, r); g = 0.8 * D; half = D / 2 + 0.2; m = s.gap / 2 + max(8.0, 2 * d)
        self.cells = self._around(0.0, self.top, c, r, w) + self._around(-g, 0.0, -g / 2, self.SCREW / 2, w); x = sorted({round(v, 6) for v in (half, half + t, s.gap / 2, m, max(m, half + t) + max(10.0, 3 * d))}); self.z = [-v for v in x[::-1]] + x; self.fill = []
        for p, q in zip(self.z, self.z[1:]):                                # cells: 0 above and 1 below the wire, 2 and 3 its hole, 4 and 5 the cheek
            e = abs(p + q) / 2; f = {1} if s.gap / 2 < e < m else {0, 1, 2, 3} if e < s.gap / 2 else {0, 1}; self.fill.append(f | {4, 5} if half < e < half + t else f)

    @staticmethod
    def _around(x0: float, x1: float, c: float, r: float, w: float, n: int = 12) -> List[List[Tuple[float, float]]]:
        """A rectangle with a round hole as four cells: beyond and before the middle of the hole, and the two halves of the hole.  Points are (x, y)"""
        far = [(c + r * math.sin(math.pi * k / n), -r * math.cos(math.pi * k / n)) for k in range(n + 1)]; low = [(2 * c - v[0], v[1]) for v in far]
        return [[(c, -w), (x1, -w), (x1, w), (c, w)] + far[::-1], [(c, w), (x0, w), (x0, -w), (c, -w)] + low, far, low[::-1]]

    def triangles(self) -> np.ndarray:
        """With the wire at x = 0"""
        return pull(self.cells, self.z, self.fill) - [self.rise, 0, 0]

    def printed(self) -> np.ndarray:
        """Upside down on the bed, so that nothing hangs in the air"""
        T = self.triangles(); return np.stack([T[..., 2], T[..., 1], self.top - self.rise - T[..., 0]], 2)


def printed(s: Simple) -> Optional[np.ndarray]:
    """The part for the printer.  A ground plane antenna needs none, the socket holds it"""
    return None if s.kind == 0 else Holder(s).printed() if s.kind == 1 else Clip(s).triangles()


# --------------------------------------------------------------------------- #
# STEP
# --------------------------------------------------------------------------- #
class Step:
    """Writes round wires with bends.  Opens in CAD programs and in CST, HFSS and FEKO"""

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

    def way(self, v) -> str:
        return self.add(f"DIRECTION('',{self.vec(v)})")

    def vertex(self, p) -> Tuple[str, str]:
        k = tuple(np.round(np.asarray(p, float), 7) + 0.0)
        if k not in self.points:
            c = self.add(f"CARTESIAN_POINT('',{self.vec(p)})"); self.points[k] = (c, self.add(f"VERTEX_POINT('',{c})"))
        return self.points[k]

    def axes(self, p, n, r) -> str:
        c = self.add(f"CARTESIAN_POINT('',{self.vec(p)})"); return self.add(f"AXIS2_PLACEMENT_3D('',{c},{self.way(n)},{self.way(r)})")

    def edge(self, p, q, curve: str) -> str:
        return self.add(f"EDGE_CURVE('',{self.vertex(p)[1]},{self.vertex(q)[1]},{curve},.T.)")

    def line(self, p, q) -> str:
        d = _unit(np.subtract(q, p)); v = self.way(d); w = self.add(f"VECTOR('',{v},1.)"); return self.edge(p, q, self.add(f"LINE('',{self.vertex(p)[0]},{w})"))

    def arc(self, centre, n, p, q) -> str:
        """Part of a circle around n from p to q"""
        r = np.subtract(p, centre); return self.edge(p, q, self.add(f"CIRCLE('',{self.axes(centre, n, _unit(r))},{self.num(np.linalg.norm(r))})"))

    def face(self, surface: str, loop: Sequence[str]) -> None:
        """loop: edges with a sign in front, counter-clockwise seen from outside"""
        e = ",".join(self.add(f"ORIENTED_EDGE('',*,*,{v[1:]},{'.T.' if v[0] == '+' else '.F.'})") for v in loop); l = self.add(f"EDGE_LOOP('',({e}))"); b = self.add(f"FACE_OUTER_BOUND('',{l},.T.)"); self.shell.append(self.add(f"ADVANCED_FACE('',({b}),{surface},.T.)"))

    def tube(self, name: str, P: np.ndarray, a: float, r: float = 0.0) -> None:
        """Round wire along the corners P.  Every ring has four corners, so that the seams run through bends in any of the main directions"""
        T = _unit(P[1] - P[0]); U = _unit(np.cross(T, X if abs(T[0]) < 0.9 else Y)); V = np.cross(T, U); corners = lambda p: [p + a * U, p + a * V, p - a * U, p - a * V]

        def ring(p, T, C):
            return [self.arc(p, T, C[i], C[(i + 1) % 4]) for i in range(4)]
        C = corners(P[0]); R = ring(P[0], T, C); self.face(self.add(f"PLANE('',{self.axes(P[0], -T, U)})"), [f"-{R[3]}", f"-{R[2]}", f"-{R[1]}", f"-{R[0]}"])
        for t in _track(P, r):
            if t[0] == "line":
                end = t[2]; D = corners(end); S = ring(end, T, D); seam = [self.line(p, q) for p, q in zip(C, D)]; surface = self.add(f"CYLINDRICAL_SURFACE('',{self.axes(t[1], T, U)},{self.num(a)})")
            else:
                _, c, p, end, n = t; turn = lambda v: np.cross(n, v) + (n @ v) * n; T, U, V = turn(T), turn(U), turn(V); D = corners(end); S = ring(end, T, D); seam = [self.arc(c + n * ((q - c) @ n), n, q, w) for q, w in zip(C, D)]; surface = self.add(f"TOROIDAL_SURFACE('',{self.axes(c, n, _unit(p - c))},{self.num(r)},{self.num(a)})")
            for i in range(4):
                self.face(surface, [f"+{R[i]}", f"+{seam[(i + 1) % 4]}", f"-{S[i]}", f"-{seam[i]}"])
            C, R = D, S
        self.face(self.add(f"PLANE('',{self.axes(P[-1], T, U)})"), [f"+{v}" for v in R]); self.items.append(self.add(f"MANIFOLD_SOLID_BREP('{name}',{self.add('CLOSED_SHELL(' + chr(39) * 2 + ',(' + ','.join(self.shell) + '))')})")); self.shell = []; self.points = {}

    def write(self, path: str) -> None:
        rep = self.add(f"ADVANCED_BREP_SHAPE_REPRESENTATION('',({self.axes((0, 0, 0), (0, 0, 1), (1, 0, 0))},{','.join(self.items)}),{self.space})"); self.add(f"SHAPE_DEFINITION_REPRESENTATION({self.shape},{rep})")
        write_text(path, f"ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('{self.name}, millimetres'),'2;1');\nFILE_NAME('" + os.path.basename(path).replace("'", "") + "','2026-01-01T00:00:00',(''),(''),'simple_antennas_tool.py','','');\nFILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n" + "\n".join(self.lines) + "\nENDSEC;\nEND-ISO-10303-21;\n")


def write_step(path: str, s: Simple) -> None:
    f = Step(KINDS[s.kind].lower() + " antenna")
    for n, P in paths(s):
        f.tube(n, P, s.wire / 2, s.bend() if s.kind >= 2 else 0.0)
    if s.kind == 0:
        r, t = disc(s); f.tube("disc", np.array([[0, 0, -t], [0, 0, 0]], float), r)
    f.write(path)


# --------------------------------------------------------------------------- #
# NEC-2
# --------------------------------------------------------------------------- #
def nec_wires(s: Simple) -> Tuple[List[Tuple[np.ndarray, np.ndarray, int, float]], int]:
    """Straight wires for NEC-2: from, to, number of segments, radius.  And the number of the wire with the source"""
    a = s.wire / 2
    if s.kind == 0:
        return [(np.zeros(3) if i else P[0] * 0, P[1], 21, a) for i, (_, P) in enumerate(paths(s))], 0
    if s.kind == 1:
        return [(np.array([0, 0, -s.length]), np.array([0, 0, s.length]), 41, a)], 0
    P = [np.array(p, float) for p in s.corners()]; size = s.gap / 3; t = s.tap; seg = lambda p, q, d: max(1, int(round(np.linalg.norm(np.subtract(q, p)) / d))); low, first = np.array([0, 0, t]), np.array([0, 0, s.stub]); side = np.array([s.gap, 0, t]); pts = [P[0], side, P[1], P[2], low, first] + P[3:]
    big = min(s.lam / 60, 3 * size); out = [(p, q, seg(p, q, size if k < 5 else big if np.linalg.norm(q - p) > 1.5 * s.gap else size), a) for k, (p, q) in enumerate(zip(pts, pts[1:]))]; return out + [(low, side, 3, a)], len(out)


def nec_deck(s: Simple) -> str:
    """The wires in free space.  NEC-2 knows no insulation: with insulated wire, the file has the antenna of bare wire for the same frequency"""
    b = Simple(s.kind, s.freq, s.wire, None, s.eps, s.radials, s.slope, s.gap or None, s.parts) if s.coat else s; w, fed = nec_wires(b); n = w[fed][2]; d = 0.12 if s.kind < 2 else 0.06; f0, f1 = (1 - d) * s.freq, (1 + d) * s.freq
    out = [f"CM {KINDS[s.kind]} antenna for {s.freq:g} MHz, wire of {s.wire:g} mm.  Written by simple_antennas_tool.py", "CM The antenna stands along z in free space."] + (["CM NEC-2 knows no insulation, so these are the lengths for bare wire.  The insulated wire has to be shorter."] if s.coat else []) + ["CE"]
    out += [f"GW {i + 1},{m}," + ",".join(f"{v / 1000 + 0.0:.6f}" for v in (*p, *q)) + f",{r / 1000:.6f}" for i, (p, q, m, r) in enumerate(w)]
    return "\n".join(out + ["GE 0", f"LD 5,0,0,0,{SIGMA:g}", f"EX 0,{fed + 1},{1 if s.kind == 0 else n // 2 + 1},0,1.0,0.0", f"FR 0,1,0,0,{s.freq:.7g},0", "RP 0,91,8,1000,0.0,0.0,2.0,45.0", f"FR 0,25,0,0,{f0:.7g},{(f1 - f0) / 24:.7g}", "RP 0,1,1,1000,90.0,0.0,1.0,1.0", "EN"]) + "\n"


# --------------------------------------------------------------------------- #
# CST Studio Suite
# --------------------------------------------------------------------------- #
def _with(name: str, rows) -> str:
    return f"With {name}\n" + "".join(f"     .{r[0]}" + (" " + ", ".join(f'"{v + 0.0:.7g}"' if isinstance(v, float) else f'"{v}"' for v in r[1:]) if len(r) > 1 else "") + "\n" for r in rows) + "End With\n"


def _local(p, d) -> str:
    """Local coordinates with their w axis along d"""
    u = _unit(np.cross(d, X if abs(d[0]) < 0.9 else Y)); return _with("WCS", [("SetNormal", *map(float, d)), ("SetOrigin", *map(float, p)), ("SetUVector", *map(float, u)), ("ActivateWCS", "local")])


def _cylinder(name: str, p, q, r: float, material: str, part: str) -> str:
    d = np.subtract(q, p); l = float(np.linalg.norm(d))
    return _local(p, d / l) + _with("Cylinder", [("Reset",), ("Name", name), ("Component", part), ("Material", material), ("OuterRadius", float(r)), ("InnerRadius", "0"), ("Axis", "z"), ("Zrange", "0", l), ("Xcenter", "0"), ("Ycenter", "0"), ("Segments", "0"), ("Create",)]) + 'WCS.ActivateWCS "global"\n'


def _ball(name: str, p, r: float, material: str, part: str) -> str:
    return _with("Sphere", [("Reset",), ("Name", name), ("Component", part), ("Material", material), ("Axis", "z"), ("CenterRadius", float(r)), ("TopRadius", "0"), ("BottomRadius", "0"), ("Center", *map(float, p)), ("Segments", "0"), ("Create",)])


def setup_steps(fmin: float, fmax: float) -> List[Tuple[str, str]]:
    """Units, frequency range, open boundaries, empty background and copper, with the settings of the CST-MATLAB-API"""
    sides = ("Xmin", "Xmax", "Ymin", "Ymax", "Zmin", "Zmax")
    return [
        ("units and frequency", _with("Units", [("Geometry", "mm"), ("Frequency", "MHz"), ("Time", "ns"), ("TemperatureUnit", "Kelvin"), ("Voltage", "V"), ("Current", "A"), ("Resistance", "Ohm"), ("Conductance", "S"), ("Capacitance", "PikoF"), ("Inductance", "NanoH")]) + f'Solver.FrequencyRange "{fmin:g}", "{fmax:g}"\n'),
        ("boundaries", _with("Boundary", [(s, "expanded open") for s in sides] + [(a + "symmetry", "none") for a in "XYZ"] + [("ApplyInAllDirections", "False")])),
        ("background", _with("Background", [("ResetBackground",)] + [(s + "Space", "0.0") for s in sides] + [("ApplyInAllDirections", "False")])
         + _with("Material", [("Reset",), ("FrqType", "all"), ("Type", "Normal"), ("MaterialUnit", "Frequency", "Hz"), ("MaterialUnit", "Geometry", "m"), ("MaterialUnit", "Time", "s"), ("MaterialUnit", "Temperature", "Kelvin"), ("Epsilon", "1.0"), ("Mue", "1.0"),
                              ("Sigma", "0.0"), ("TanD", "0.0"), ("TanDFreq", "0.0"), ("TanDGiven", "False"), ("TanDModel", "ConstSigma"), ("SigmaM", "0"), ("TanDM", "0.0"), ("TanDMFreq", "0.0"), ("TanDMGiven", "False"), ("TanDMModel", "ConstSigma"),
                              ("DispModelEps", "None"), ("DispModelMue", "None"), ("Colour", "0.6", "0.6", "0.6"), ("ChangeBackgroundMaterial",)])),
        ("copper", _with("Material", [("Reset",), ("Name", COPPER), ("FrqType", "all"), ("Type", "Lossy metal"), ("SetMaterialUnit", "GHz", "mm"), ("Mue", "1.0"), ("Kappa", "5.8e+007"), ("Rho", "8930.0"), ("ThermalType", "Normal"), ("ThermalConductivity", "401.0"),
                                      ("Colour", "1", "1", "0"), ("Wireframe", "False"), ("Transparency", "0"), ("Create",)]))]


def cst_steps(s: Simple, fmin: float, fmax: float) -> List[Tuple[str, str]]:
    """The model as (title, VBA text) for the history list.  Bends are sharp corners, rounded with balls.  A discrete port takes the place of the cable"""
    a = s.wire / 2; steps = setup_steps(fmin, fmax); wires = paths(s)

    def body(P, r, material, part):
        """One wire: cylinders with balls in the corners, joined"""
        code = _cylinder("wire", P[0], P[1], r, material, part)
        for i in range(1, len(P) - 1):
            code += _ball(f"ball_{i}", P[i], r, material, part) + f'Solid.Add "{part}:wire", "{part}:ball_{i}"\n' + _cylinder(f"piece_{i}", P[i], P[i + 1], r, material, part) + f'Solid.Add "{part}:wire", "{part}:piece_{i}"\n'
        return code
    names = [n.replace(" ", "_") for n, _ in wires]
    if s.kind == 0:
        r, t = disc(s); code = _cylinder("plate", (0, 0, -t), (0, 0, 0), r, COPPER, "disc")
        for i, (n, (_, P)) in enumerate(zip(names[1:], wires[1:]), 1):
            code += _cylinder(f"wire_{i}", P[0], P[1], a, COPPER, "disc") + f'Solid.Add "disc:plate", "disc:wire_{i}"\n'
        steps += [("lower wires", code), ("upright wire", body(wires[0][1], a, COPPER, names[0]))]; port = ((0.0, 0.0, 0.0), (0.0, 0.0, port_gap(s)))
    else:
        steps += [("wires", "".join(body(P, a, COPPER, n) for n, (_, P) in zip(names, wires)))]; port = ((0.0, 0.0, -s.gap / 2), (0.0, 0.0, s.gap / 2)) if s.kind == 1 else ((0.0 + a, 0.0, s.tap), (s.gap - a, 0.0, s.tap))
    if s.coat:                                                              # the insulation, with the metal cut out.  J-pole and collinear: bare next to the cable
        steps.append(("plastic", _with("Material", [("Reset",), ("Name", "Insulation"), ("FrqType", "all"), ("Type", "Normal"), ("SetMaterialUnit", "GHz", "mm"), ("Epsilon", float(s.eps)), ("Mue", "1.0"), ("TanD", "0.0"), ("Colour", "0.3", "0.6", "0.3"), ("Create",)]))); code = ""
        for n, (_, P) in zip(names, wires):
            code += body(P, s.coat / 2, "Insulation", n + "_coat") + f'Solid.Insert "{n}_coat:wire", "{"disc:plate" if s.kind == 0 and n.startswith("lower") else n + ":wire"}"\n'
        if s.kind >= 2:
            for i, x in enumerate((0.0, s.gap)):
                code += _with("Brick", [("Reset",), ("Name", f"window_{i}"), ("Component", "cut"), ("Material", "Vacuum"), ("Xrange", x - s.coat / 2, x + s.coat / 2), ("Yrange", -s.coat / 2, s.coat / 2), ("Zrange", max(s.coat / 2, s.tap - 2), float(s.tap + 2)), ("Create",)]) + f'Solid.Insert "cut:window_{i}", "wire:wire"\nSolid.Subtract "wire_coat:wire", "cut:window_{i}"\n'
        steps.append(("insulation", code))
    return steps + [
        ("port", _with("DiscretePort", [("Reset",), ("PortNumber", "1"), ("Type", "SParameter"), ("Label", ""), ("Impedance", "50"), ("VoltagePortImpedance", "0.0"), ("Voltage", "1.0"), ("Current", "1.0"), ("SetP1", "False", *map(float, port[0])), ("SetP2", "False", *map(float, port[1])), ("InvertDirection", "False"), ("LocalCoordinates", "False"), ("Monitor", "True"), ("Radius", "0.0"), ("Wire", ""), ("Position", "end1"), ("Create",)])),
        ("far field", _with("Monitor", [("Reset",), ("Name", f"farfield (f={s.freq:g})"), ("Domain", "Frequency"), ("FieldType", "Farfield"), ("Frequency", float(s.freq)), ("UseSubvolume", "False"), ("ExportFarfieldSource", "False"), ("Create",)]))]


def write_cst_macro(path: str, s: Simple, fmin: float, fmax: float) -> None:
    """Macro for the VBA editor of CST (new, empty project)"""
    q = lambda t: '"' + t.replace('"', '""') + '"'; steps = cst_steps(s, fmin, fmax)
    m = [f"' {KINDS[s.kind]} antenna, written by simple_antennas_tool.py", "' Open a new, empty Microwave Studio project, then open this file in the VBA macro editor and run it.", "Option Explicit", "Dim H As String", "", "Sub Main"] + [f"  Step{i}" for i in range(1, len(steps) + 1)] + ["End Sub", ""]
    for i, (title, code) in enumerate(steps, 1):
        m += [f"Sub Step{i}", '  H = ""'] + [f"  L {q(r)}" for r in code.strip().split("\n")] + [f"  AddToHistory {q(title)}, H", "End Sub", ""]
    with open(path, "w", newline="\r\n") as f:
        f.write("\n".join(m + ["Sub L(s As String)", "  H = H & s & vbLf", "End Sub", ""]))


def construct_in_cst(s: Simple, fmin: float, fmax: float, progress=None):
    """Opens a new project in CST Studio Suite (Windows) and builds the antenna"""
    steps = cst_steps(s, fmin, fmax)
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
    write_text(path, ",".join(head) + "\n" + "".join(",".join(v if isinstance(v, str) else f"{v:.6g}" for v in r) + "\n" for r in rows))


def workshop(s: Simple) -> List[Tuple[str, str, str]]:
    """What to cut, where to bend and where the cable goes: name, mm, remark"""
    out = [(n, f"{l:.1f}", r) for n, l, r in s.cuts()]
    if s.kind >= 2:
        out += [(f"bend {i + 1}", f"{v:.1f}", t) for i, (v, t) in enumerate(s.bends()[0])] + [("cable", f"{s.tap:.1f}", "above the bottom, inner conductor to the long side, screen to the short side"), ("short side", f"{s.stub:.1f}", "height above the bottom"), ("between the wires", f"{s.gap:.1f}", "from middle to middle")]
    return out


def export_all(base: str, s: Simple, sweep=None) -> List[str]:
    """All files.  Returns their names.  sweep: results of s.sweep(), worked out here if they are missing"""
    base = os.path.splitext(base)[0] if os.path.splitext(base)[1].lower() in (".step", ".stl", ".bas", ".csv", ".nec") else base; os.makedirs(os.path.dirname(base) or ".", exist_ok=True); out = []; d = 0.25 if s.kind < 2 else 0.15

    def add(end, write):
        write(base + end); out.append(base + end)
    add(".step", lambda p: write_step(p, s)); add(".stl", lambda p: write_stl(p, np.concatenate(list(solids(s).values())))); part = printed(s)
    if part is not None:
        add("_holder.stl", lambda p: write_stl(p, part, "holder for a dipole, mm" if s.kind == 1 else "clip for a J-pole, mm"))
    add(".nec", lambda p: write_text(p, nec_deck(s))); add("_cst.bas", lambda p: write_cst_macro(p, s, (1 - d) * s.freq, (1 + d) * s.freq)); add("_list.csv", lambda p: write_csv(p, ("part", "mm", "remark"), [(a, b, c.replace(",", ";")) for a, b, c in workshop(s)]))
    add("_pattern.csv", lambda p: write_csv(p, ("height_above_horizon_deg", "gain_dbi"), zip(*s.pattern()))); add("_sweep.csv", lambda p: write_csv(p, ("freq_mhz", "swr", "gain_horizon_dbi", "resistance_ohm", "reactance_ohm"), [(r["freq"], r["swr"], r["gain"], r["r"], r["x"]) for r in sweep or s.sweep()])); return out
