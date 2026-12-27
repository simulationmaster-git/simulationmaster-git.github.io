"""
yagi_antenna_export.py - files and CST model of a Yagi antenna.

    name.step          rods and boom as solids (STEP AP214, mm)
    name.stl           the same as triangles
    name_holders.stl   two holders for a 3D printer: one for a rod, one for the driven rod.  Only where the rods lie on top of the boom
    name.nec           input file for NEC-2
    name_cst.bas       macro that builds the model in CST Studio Suite
    name_list.csv      cutting list: place and length of every rod
    name_pattern.csv, name_sweep.csv   results

construct_in_cst() sends the model to CST on Windows directly (needs CST and pywin32).

!! The macro and the direct link follow the CST documentation and the CST-MATLAB-API.  They have not been run in a CST installation.
"""
from __future__ import annotations

import math
import os
from typing import Dict, List, Sequence, Tuple

import numpy as np

import yagi_antenna as ya
from yagi_antenna import C0, MOUNTS, Yagi

METAL = "Aluminum"


# --------------------------------------------------------------------------- #
# shape: the rods lie along x at y = 0, the beam goes along +z, the reflector is at z = 0
# --------------------------------------------------------------------------- #
def rods(y: Yagi) -> List[Tuple[float, float, float]]:
    """(place z, from x, to x) of every piece of rod.  The driven one has two halves"""
    out = []
    for i, (z, l) in enumerate(zip(y.x, y.cut)):
        out += [(z, -l / 2, -y.gap / 2), (z, y.gap / 2, l / 2)] if i == 1 else [(z, -l / 2, l / 2)]
    return out


class Boom:
    """Square boom: a bar of wood or plastic, or a metal tube.  Where the rods go through, the tube has holes: tight ones if they touch it, wider ones for an insulating
    sleeve.  The halves of the driven rod always sit in a holder of plastic, so its hole is a wide one too"""

    def __init__(self, y: Yagi):
        D = y.boom; self.size, self.wall = D, 0.0 if not y.mount else min(max(1.0, float(round(0.08 * D, 1))), D / 4); self.z = (-y.end, y.x[-1] + y.end); self.y = 0.0 if y.mount >= 2 else -y.rise - D / 2
        r = y.rod / 2; self.holes = [(z, 1.35 * r if y.mount == 2 or i == 1 else r) for i, z in enumerate(y.x)] if y.mount >= 2 else []


# --------------------------------------------------------------------------- #
# triangles
# --------------------------------------------------------------------------- #
def rod_triangles(z: float, x0: float, x1: float, r: float, sides: int = 24) -> np.ndarray:
    q = np.arange(sides) / sides * 2 * math.pi; ring = lambda x: np.stack([np.full(sides, x), r * np.cos(q), z + r * np.sin(q)], 1); a, b = ring(x0), ring(x1); n = np.roll(np.arange(sides), -1); T = [np.stack([a, a[n], b[n]], 1), np.stack([a, b[n], b], 1)]
    for e, turn in ((a, True), (b, False)):
        t = np.stack([np.repeat(e[:1], sides - 2, 0), e[1:-1], e[2:]], 1); T.append(t[:, ::-1] if turn else t)
    return np.concatenate(T)


def boom_triangles(b: Boom, sides: int = 24) -> np.ndarray:
    """The walls are cut into fields, one for every hole, so that all triangles meet corner to corner"""
    T: List[Sequence[Sequence[float]]] = []; Z = [b.z[0]] + [(p[0] + q[0]) / 2 for p, q in zip(b.holes, b.holes[1:])] + [b.z[1]]; H, h = b.size / 2, b.size / 2 - b.wall

    def quad(*c):
        T.append([c[0], c[1], c[2]]); T.append([c[0], c[2], c[3]])
    for i, (z0, z1) in enumerate(zip(Z, Z[1:])):
        for R, out in ((H, 1),) + (((h, -1),) if b.wall else ()):
            for s in (1, -1):
                f = [(R, b.y + s * R, z0), (-R, b.y + s * R, z0), (-R, b.y + s * R, z1), (R, b.y + s * R, z1)]; quad(*(f if s * out > 0 else f[::-1]))       # above and below
                f = [(s * R, b.y - R, z0), (s * R, b.y + R, z0), (s * R, b.y + R, z1), (s * R, b.y - R, z1)]
                if not b.holes:
                    quad(*(f if s * out > 0 else f[::-1])); continue
                zc, r = b.holes[i]; n = sides // 4; p = [(s * R, b.y + r * math.cos(q), zc + r * math.sin(q)) for q in (math.radians(-135 + 360 * k / sides) for k in range(sides))]; F = []
                for k in range(4):                                                      # the four sides of the field, from corner to corner
                    A, B = f[k], f[(k + 1) % 4]; m = k * n + n // 2; F.append([A, B, p[m % sides]]); F += [[A if j < m else B, p[(j + 1) % sides], p[j % sides]] for j in range(k * n, k * n + n)]
                T.extend(F if s * out > 0 else [t[::-1] for t in F])
        if b.holes:
            zc, r = b.holes[i]
            for s in (1, -1):
                for k in range(sides):
                    u, v = (math.radians(-135 + 360 * j / sides) for j in (k, k + 1)); c = [(s * x, b.y + r * math.cos(q), zc + r * math.sin(q)) for x, q in ((h, u), (h, v), (H, v), (H, u))]; quad(*(c if s < 0 else c[::-1]))
    for z, up in ((b.z[0], False), (b.z[1], True)):
        o = [(H, b.y + H, z), (-H, b.y + H, z), (-H, b.y - H, z), (H, b.y - H, z)]
        if not b.wall:
            quad(*(o if up else o[::-1])); continue
        i_ = [(v[0] * h / H, b.y + (v[1] - b.y) * h / H, z) for v in o]
        for k in range(4):
            c = [o[k], o[(k + 1) % 4], i_[(k + 1) % 4], i_[k]]; quad(*(c if up else c[::-1]))
    return np.array(T, float)


def solids(y: Yagi) -> Dict[str, np.ndarray]:
    out = {f"rod {i + 1}": rod_triangles(z, a, b, y.rod / 2) for i, (z, a, b) in enumerate(rods(y))}; out["boom"] = boom_triangles(Boom(y)); return out


def write_stl(path: str, T: np.ndarray, text: str = "yagi antenna, mm") -> None:
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); n /= np.maximum(np.linalg.norm(n, axis=1), 1e-30)[:, None]; rec = np.zeros(len(T), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]); rec["n"], rec["v"] = n, T
    with open(path, "wb") as f:
        f.write(text.encode("ascii").ljust(80)); f.write(np.uint32(len(T)).tobytes()); f.write(rec.tobytes())


# --------------------------------------------------------------------------- #
# holders
# --------------------------------------------------------------------------- #
class Holder:
    """Block of plastic that sits on the boom, with two cheeks beside it.  The rod goes through it, a screw of 3 mm through a cheek holds it.  The one for the driven rod is longer:
    both halves end in an open trough, where the cable is soldered to them, and a wall keeps them apart.  Drawn as a cross-section (z, y) that is pulled along x"""
    SCREW = 2.7                                                             # hole for a screw that cuts its own thread

    def __init__(self, y: Yagi, driven: bool = False):
        D = y.boom; r = self.r = y.rod / 2 + 0.1; self.t = t = min(5.0, max(2.4, 0.15 * D)); self.w = w = max(5.0, r + 3, 0.25 * D); self.c = c = y.rise; self.top = c + r + max(2.0, r); self.deep = g = min(20.0, max(6.0, 0.8 * D)); self.driven = driven
        self.cells = self._around(0.0, self.top, c, r, w) + self._around(-g, 0.0, -g / 2, self.SCREW / 2, w); half = D / 2; UPPER, LOWER, HOLE_U, HOLE_L, CHEEK = 0, 1, 2, 3, (4, 5)
        play = 0.2; a, b = half + play, half + play + t; x = [a, b]
        if driven:
            m = y.gap / 2 + max(8.0, 2 * y.rod); x += [y.gap / 2, m, max(m, b) + max(10.0, 3 * y.rod)]
        x = sorted(set(round(v, 6) for v in x)); self.x = [-v for v in x[::-1]] + x; self.fill = []
        for p, q in zip(self.x, self.x[1:]):
            m_ = abs(p + q) / 2; f = {UPPER, LOWER}
            if a < m_ < b:
                f |= set(CHEEK)
            if driven and m_ < m:
                f = (f - {UPPER}) if m_ > y.gap / 2 else f | {HOLE_U, HOLE_L}
            self.fill.append(f)

    @staticmethod
    def _around(y0: float, y1: float, c: float, r: float, w: float, n: int = 12) -> List[List[Tuple[float, float]]]:
        """A rectangle with a round hole as four cells: above and below the middle of the hole, and the two halves of the hole.  All counter-clockwise"""
        up = [(r * math.cos(math.pi * k / n), c + r * math.sin(math.pi * k / n)) for k in range(n + 1)]; low = [(v[0], 2 * c - v[1]) for v in up]
        return [[(w, c), (w, y1), (-w, y1), (-w, c)] + up[::-1], [(-w, c), (-w, y0), (w, y0), (w, c)] + low, up, low[::-1]]

    def triangles(self) -> np.ndarray:
        """Surface of the filled cells: a face where the neighbour is empty"""
        key = lambda p: (round(p[0], 6), round(p[1], 6)); owner = {}; T = []
        for i, c in enumerate(self.cells):
            for p, q in zip(c, c[1:] + c[:1]):
                owner[key(p), key(q)] = i
        ears = [_ears(c) for c in self.cells]; at = lambda x, p: (x, p[1], p[0])                        # (z, y) of the section to (x, y, z)
        for k, f in enumerate(self.fill):
            x0, x1 = self.x[k], self.x[k + 1]
            for i in f:
                c = self.cells[i]
                for p, q in zip(c, c[1:] + c[:1]):
                    if owner.get((key(q), key(p))) not in f:
                        T += [[at(x0, p), at(x0, q), at(x1, q)], [at(x0, p), at(x1, q), at(x1, p)]]
                if k == 0 or i not in self.fill[k - 1]:
                    T += [[at(x0, v) for v in t[::-1]] for t in ears[i]]
                if k == len(self.fill) - 1 or i not in self.fill[k + 1]:
                    T += [[at(x1, v) for v in t] for t in ears[i]]
        return np.array(T, float)[:, ::-1] if _volume(np.array(T, float)) < 0 else np.array(T, float)

    def printed(self) -> np.ndarray:
        """Upside down on the bed, so that nothing hangs in the air"""
        T = self.triangles(); return np.stack([T[..., 0], T[..., 2], self.top - T[..., 1]], 2)


def _volume(T: np.ndarray) -> float:
    return float(np.sum(T[:, 0] * np.cross(T[:, 1], T[:, 2])) / 6)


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


def holders(y: Yagi) -> np.ndarray:
    """One holder for a rod and the one for the driven rod, side by side"""
    a, b = Holder(y), Holder(y, True); return np.concatenate([a.printed(), b.printed() + [0, a.w + b.w + 5, 0]])


# --------------------------------------------------------------------------- #
# STEP
# --------------------------------------------------------------------------- #
class Step:
    """Writes solids with flat and round faces.  Opens in CAD programs and in CST, HFSS and FEKO"""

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

    def way(self, v) -> str:
        return self.add(f"DIRECTION('',{self.vec(v)})")

    def vertex(self, p) -> Tuple[str, str]:
        k = tuple(np.round(np.asarray(p, float), 7) + 0.0)
        if k not in self.points:
            c = self.point(p); self.points[k] = (c, self.add(f"VERTEX_POINT('',{c})"))
        return self.points[k]

    def axes(self, p, n, r) -> str:
        return self.add(f"AXIS2_PLACEMENT_3D('',{self.point(p)},{self.way(n)},{self.way(r)})")

    # -- edges: the result is used with + or - for its direction
    def edge(self, p, q, curve: str) -> str:
        return self.add(f"EDGE_CURVE('',{self.vertex(p)[1]},{self.vertex(q)[1]},{curve},.T.)")

    def line(self, p, q) -> str:
        d = np.subtract(q, p); return self.edge(p, q, self.add(f"LINE('',{self.vertex(p)[0]},{self.add('VECTOR(' + chr(39) * 2 + ',' + self.way(d / np.linalg.norm(d)) + ',1.)')})"))

    def circle(self, centre, n, r, radius) -> List[str]:
        """Two half circles around n, counted from r"""
        centre, n, r = (np.asarray(v, float) for v in (centre, n, r)); c = self.add(f"CIRCLE('',{self.axes(centre, n, r)},{self.num(radius)})"); a, b = centre + radius * r, centre - radius * r; return [self.edge(a, b, c), self.edge(b, a, c)]

    # -- faces
    def plane(self, p, n, r) -> str:
        return self.add(f"PLANE('',{self.axes(p, n, r)})")

    def cylinder(self, p, n, r, radius) -> str:
        return self.add(f"CYLINDRICAL_SURFACE('',{self.axes(p, n, r)},{self.num(radius)})")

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
        write_text(path, f"ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('{self.name}, millimetres'),'2;1');\nFILE_NAME('" + os.path.basename(path).replace("'", "") + "','2026-01-01T00:00:00',(''),(''),'yagi_antenna_tool.py','','');\nFILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n" + "\n".join(self.lines) + "\nENDSEC;\nEND-ISO-10303-21;\n")


X, Y, Z = np.eye(3)
FWD, BACK = (lambda c: [f"+{c[0]}", f"+{c[1]}"]), (lambda c: [f"-{c[1]}", f"-{c[0]}"])


def _wall(s: Step, a: List[str], b: List[str], p, q, axis, side, r: float, out: bool) -> None:
    """Round wall between the circles a and b (around `axis`, at p and q), as two halves"""
    p, q = np.asarray(p, float), np.asarray(q, float); l = [s.line(p + k * r * side, q + k * r * side) for k in (1, -1)]; surface = s.cylinder(p, axis, side, r)
    for i in (0, 1):
        u, v = l[i], l[1 - i]; s.face(surface, [[f"+{a[i]}", f"+{v}", f"-{b[i]}", f"-{u}"] if out else [f"-{a[i]}", f"+{u}", f"+{b[i]}", f"-{v}"]], out)


def write_step(path: str, y: Yagi) -> None:
    s = Step("yagi antenna"); r = y.rod / 2
    for i, (z, x0, x1) in enumerate(rods(y)):
        a, b = (s.circle((x, 0, z), X, Y, r) for x in (x0, x1)); _wall(s, a, b, (x0, 0, z), (x1, 0, z), X, Y, r, True); s.face(s.plane((x0, 0, z), -X, Y), [BACK(a)]); s.face(s.plane((x1, 0, z), X, Y), [FWD(b)]); s.solid(f"rod {i + 1}")
    b = Boom(y); z0, z1 = b.z

    def frame(R):
        """Corners and edges of a square tube wall: round the ends, then along"""
        c = [np.array([p * R, b.y + q * R, 0.0]) for p, q in ((1, -1), (1, 1), (-1, 1), (-1, -1))]; ends = [[s.line(c[k] + [0, 0, z], c[(k + 1) % 4] + [0, 0, z]) for k in range(4)] for z in (z0, z1)]; return ends, [s.line(v + [0, 0, z0], v + [0, 0, z1]) for v in c]
    H, h = b.size / 2, b.size / 2 - b.wall; normal = [X, Y, -X, -Y]; outer = frame(H); inner = frame(h) if b.wall else None; circle = {(R, k, i): s.circle((k * R, b.y, z), X, Y, q) for i, (z, q) in enumerate(b.holes) for k in (1, -1) for R in (H, h)}
    for (ends, long_), R, out in ((outer, H, True),) + (((inner, h, False),) if inner else ()):
        for k in range(4):
            n = normal[k] if out else -normal[k]; loop = [f"+{ends[0][k]}", f"+{long_[(k + 1) % 4]}", f"-{ends[1][k]}", f"-{long_[k]}"]; loop = loop if out else [("-" if e[0] == "+" else "+") + e[1:] for e in loop[::-1]]; side = 1 if k == 0 else -1
            cut = [(BACK if n[0] > 0 else FWD)(circle[R, side, i]) for i in range(len(b.holes))] if k in (0, 2) else []; s.face(s.plane(normal[k] * R + [0, b.y, z0], n, Z), [loop] + cut)
    for i, (z, q) in enumerate(b.holes):
        for k in (1, -1):
            _wall(s, *((circle[h, k, i], circle[H, k, i], (k * h, b.y, z), (k * H, b.y, z)) if k > 0 else (circle[H, k, i], circle[h, k, i], (k * H, b.y, z), (k * h, b.y, z))), X, Y, q, False)
    for e, z, n in ((0, z0, -Z), (1, z1, Z)):
        a = [f"+{v}" for v in outer[0][e]]; loops = [a if e else [f"-{v[1:]}" for v in a[::-1]]]
        if inner:
            i_ = [f"+{v}" for v in inner[0][e]]; loops.append([f"-{v[1:]}" for v in i_[::-1]] if e else i_)
        s.face(s.plane((0, b.y, z), n, X), loops)
    s.solid("boom"); s.write(path)


# --------------------------------------------------------------------------- #
# NEC-2
# --------------------------------------------------------------------------- #
def nec_deck(y: Yagi) -> str:
    """The rods in free space.  Their lengths are the ones without a metal boom, which NEC-2 cannot model"""
    n = 21; a = y.rod / 2 / y.lam; l = [2 * y.lam * (h - ya.tip(a)) for h in y.e]; f = [0.94 * y.freq, 1.06 * y.freq]
    out = [f"CM Yagi antenna for {y.freq:g} MHz, {y.rods} rods.  Written by yagi_antenna_tool.py", "CM The rods run along x, the beam goes along +z."] + (["CM The lengths are the ones without the metal boom, which NEC-2 cannot model.  They are shorter than the rods to cut."] if y.mount else []) + ["CE"]
    out += [f"GW {i + 1},{n},{-v / 2000:.6f},0,{z / 1000:.6f},{v / 2000:.6f},0,{z / 1000:.6f},{y.rod / 2000:.6f}" for i, (z, v) in enumerate(zip(y.x, l))]
    return "\n".join(out + ["GE 0", f"LD 5,0,0,0,{ya.SIGMA:g}", f"EX 0,2,{n // 2 + 1},0,1.0,0.0", f"FR 0,1,0,0,{y.freq:.7g},0", "RP 0,181,2,1000,0.0,0.0,1.0,90.0", f"FR 0,25,0,0,{f[0]:.7g},{(f[1] - f[0]) / 24:.7g}", "RP 0,1,1,1000,0.0,0.0,1.0,1.0", "EN"]) + "\n"


# --------------------------------------------------------------------------- #
# CST Studio Suite
# --------------------------------------------------------------------------- #
def _with(name: str, rows) -> str:
    return f"With {name}\n" + "".join(f"     .{r[0]}" + (" " + ", ".join(f'"{v + 0.0:.7g}"' if isinstance(v, float) else f'"{v}"' for v in r[1:]) if len(r) > 1 else "") + "\n" for r in rows) + "End With\n"


def _rod(name: str, z: float, x0: float, x1: float, r: float, part: str = "rods") -> str:
    return _with("Cylinder", [("Reset",), ("Name", name), ("Component", part), ("Material", METAL), ("OuterRadius", float(r)), ("InnerRadius", "0"), ("Axis", "x"), ("Xrange", float(x0), float(x1)), ("Ycenter", "0"), ("Zcenter", float(z)), ("Segments", "0"), ("Create",)])


def _bar(name: str, R: float, y: float, z0: float, z1: float) -> str:
    return _with("Brick", [("Reset",), ("Name", name), ("Component", "boom"), ("Material", METAL), ("Xrange", -float(R), float(R)), ("Yrange", float(y - R), float(y + R)), ("Zrange", float(z0), float(z1)), ("Create",)])


def setup_steps(fmin: float, fmax: float) -> List[Tuple[str, str]]:
    """Units, frequency range, open boundaries, empty background and aluminium, with the settings of the CST-MATLAB-API"""
    sides = ("Xmin", "Xmax", "Ymin", "Ymax", "Zmin", "Zmax")
    return [
        ("units and frequency", _with("Units", [("Geometry", "mm"), ("Frequency", "MHz"), ("Time", "ns"), ("TemperatureUnit", "Kelvin"), ("Voltage", "V"), ("Current", "A"), ("Resistance", "Ohm"), ("Conductance", "S"), ("Capacitance", "PikoF"), ("Inductance", "NanoH")]) + f'Solver.FrequencyRange "{fmin:g}", "{fmax:g}"\n'),
        ("boundaries", _with("Boundary", [(s, "expanded open") for s in sides] + [(a + "symmetry", "none") for a in "XYZ"] + [("ApplyInAllDirections", "False")])),
        ("background", _with("Background", [("ResetBackground",)] + [(s + "Space", "0.0") for s in sides] + [("ApplyInAllDirections", "False")])
         + _with("Material", [("Reset",), ("FrqType", "all"), ("Type", "Normal"), ("MaterialUnit", "Frequency", "Hz"), ("MaterialUnit", "Geometry", "m"), ("MaterialUnit", "Time", "s"), ("MaterialUnit", "Temperature", "Kelvin"), ("Epsilon", "1.0"), ("Mue", "1.0"),
                              ("Sigma", "0.0"), ("TanD", "0.0"), ("TanDFreq", "0.0"), ("TanDGiven", "False"), ("TanDModel", "ConstSigma"), ("SigmaM", "0"), ("TanDM", "0.0"), ("TanDMFreq", "0.0"), ("TanDMGiven", "False"), ("TanDMModel", "ConstSigma"),
                              ("DispModelEps", "None"), ("DispModelMue", "None"), ("Colour", "0.6", "0.6", "0.6"), ("ChangeBackgroundMaterial",)])),
        ("aluminium", _with("Material", [("Reset",), ("Name", METAL), ("FrqType", "all"), ("Type", "Lossy metal"), ("SetMaterialUnit", "GHz", "mm"), ("Mue", "1.0"), ("Kappa", "3.56e+007"), ("Rho", "2700.0"), ("ThermalType", "Normal"), ("ThermalConductivity", "237.0"),
                                         ("Colour", "0.8", "0.8", "0.85"), ("Wireframe", "False"), ("Transparency", "0"), ("Create",)]))]


def cst_steps(y: Yagi, fmin: float, fmax: float) -> List[Tuple[str, str]]:
    """The model as (title, VBA text) for the history list.  A discrete port joins the halves of the driven rod.  A boom of wood or plastic is left out"""
    r = y.rod / 2; b = Boom(y); names = ["reflector", "driven_1", "driven_2"] + [f"director_{i}" for i in range(1, y.rods - 1)]; code = "".join(_rod(n, z, a, c, r) for n, (z, a, c) in zip(names, rods(y))); steps = setup_steps(fmin, fmax) + [("rods", code)]
    if y.mount:
        tube = _bar("boom", b.size / 2, b.y, *b.z) + _bar("inside", b.size / 2 - b.wall, b.y, *b.z) + 'Solid.Subtract "boom:boom", "boom:inside"\n'
        for i, (z, q) in enumerate(b.holes):
            tube += _rod(f"hole_{i + 1}", z, -b.size, b.size, q, "boom") + f'Solid.Subtract "boom:boom", "boom:hole_{i + 1}"\n'
        steps.append(("boom", tube))
    z = float(y.x[1])
    return steps + [
        ("port", _with("DiscretePort", [("Reset",), ("PortNumber", "1"), ("Type", "SParameter"), ("Label", ""), ("Impedance", "50"), ("VoltagePortImpedance", "0.0"), ("Voltage", "1.0"), ("Current", "1.0"), ("SetP1", "False", -y.gap / 2, "0.0", z), ("SetP2", "False", y.gap / 2, "0.0", z), ("InvertDirection", "False"), ("LocalCoordinates", "False"), ("Monitor", "True"), ("Radius", "0.0"), ("Wire", ""), ("Position", "end1"), ("Create",)])),
        ("far field", _with("Monitor", [("Reset",), ("Name", f"farfield (f={y.freq:g})"), ("Domain", "Frequency"), ("FieldType", "Farfield"), ("Frequency", float(y.freq)), ("UseSubvolume", "False"), ("ExportFarfieldSource", "False"), ("Create",)]))]


def write_cst_macro(path: str, y: Yagi, fmin: float, fmax: float) -> None:
    """Macro for the VBA editor of CST (new, empty project)"""
    q = lambda s: '"' + s.replace('"', '""') + '"'; steps = cst_steps(y, fmin, fmax)
    m = ["' Yagi antenna, written by yagi_antenna_tool.py", "' Open a new, empty Microwave Studio project, then open this file in the VBA macro editor and run it.", "Option Explicit", "Dim H As String", "", "Sub Main"] + [f"  Step{i}" for i in range(1, len(steps) + 1)] + ["End Sub", ""]
    for i, (title, code) in enumerate(steps, 1):
        m += [f"Sub Step{i}", '  H = ""'] + [f"  L {q(r)}" for r in code.strip().split("\n")] + [f"  AddToHistory {q(title)}, H", "End Sub", ""]
    with open(path, "w", newline="\r\n") as f:
        f.write("\n".join(m + ["Sub L(s As String)", "  H = H & s & vbLf", "End Sub", ""]))


def construct_in_cst(y: Yagi, fmin: float, fmax: float, progress=None):
    """Opens a new project in CST Studio Suite (Windows) and builds the antenna"""
    steps = cst_steps(y, fmin, fmax)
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


def cutting_list(y: Yagi) -> List[Tuple[str, float, float, str]]:
    """Name, middle of the rod from the rear end of the boom, length to cut, remark"""
    name = ["reflector", "driven rod"] + [f"director {i}" for i in range(1, y.rods - 1)]; return [(n, y.end + z, l, f"two halves of {(l - y.gap) / 2:.1f} mm with a gap of {y.gap:g} mm" if i == 1 else "") for i, (n, z, l) in enumerate(zip(name, y.x, y.cut))]


def export_all(base: str, y: Yagi, sweep=None) -> List[str]:
    """All files.  Returns their names.  sweep: results of y.sweep(), worked out here if they are missing"""
    base = os.path.splitext(base)[0] if os.path.splitext(base)[1].lower() in (".step", ".stl", ".bas", ".csv", ".nec") else base; os.makedirs(os.path.dirname(base) or ".", exist_ok=True); out = []

    def add(end, write):
        write(base + end); out.append(base + end)
    add(".step", lambda p: write_step(p, y)); add(".stl", lambda p: write_stl(p, np.concatenate(list(solids(y).values()))))
    if y.mount < 2:
        add("_holders.stl", lambda p: write_stl(p, holders(y), "holders for a yagi antenna, mm"))
    add(".nec", lambda p: write_text(p, nec_deck(y))); add("_cst.bas", lambda p: write_cst_macro(p, y, 0.85 * y.freq, 1.15 * y.freq)); add("_list.csv", lambda p: write_csv(p, ("rod", "from_end_of_boom_mm", "length_mm", "remark"), [(n, f"{z:.1f}", f"{l:.1f}", q) for n, z, l, q in cutting_list(y)]))
    add("_pattern.csv", lambda p: write_csv(p, ("angle_deg", "gain_dbi_in_the_plane_of_the_rods", "gain_dbi_across_it"), zip(*y.pattern()))); add("_sweep.csv", lambda p: write_csv(p, ("freq_mhz", "gain_dbi", "front_to_back_db", "s11_db", "resistance_ohm", "reactance_ohm"), [(r["freq"], r["gain"], r["back"], r["s11"], r["r"], r["x"]) for r in sweep or y.sweep()])); return out
