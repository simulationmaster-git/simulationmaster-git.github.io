"""
qfh_antenna_export.py - files and CST model of a quadrifilar helix antenna.

    name.step          both loops as solids (STEP AP214, mm)
    name.stl           the same as triangles
    name_head.stl      part for a 3D printer: head for the top of the mast with its lid.  It holds the four upper arms and covers the solder joints
    name.nec           input file for NEC-2
    name_cst.bas       macro that builds the model in CST Studio Suite
    name_list.csv      sizes, marks for the bends and holes in the mast
    name_pattern.csv, name_sweep.csv   results

construct_in_cst() sends the model to CST on Windows directly (needs CST and pywin32).

!! The macro and the direct link follow the CST documentation and the CST-MATLAB-API.  They have not been run in a CST installation.
"""
from __future__ import annotations

import math
import os
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from qfh_antenna import HANDS, SIGMA, DesignError, Loop, Quadrifilar

COPPER = "Copper (annealed)"
NAMES = ("small loop", "large loop")
X, Y, Z = np.eye(3)


# --------------------------------------------------------------------------- #
# shape
# --------------------------------------------------------------------------- #
def usual_mast(q: Quadrifilar) -> float:
    """Outer diameter of the mast, a tube of plastic"""
    return min((10.0, 12.0, 16.0, 20.0, 25.0, 32.0, 40.0, 50.0), key=lambda m: abs(m - max(0.13 * 2 * q.small.R, 3.6 * (q.coat or q.wire) + 6)))


def way(q: Quadrifilar, l: Loop) -> List[Tuple[str, Callable, float, float]]:
    """Middle line of a loop from one end at the top to the other.  Pieces: kind, point for a parameter, and the range of the parameter"""
    m = Loop(l.H, 2 * l.R, l.r, l.turn, l.start + math.pi); g = q.gap(); (up, low), (up2, low2) = l.corners(), m.corners(); straight = lambda a, b: ("line", lambda t: a + (b - a) * np.asarray(t, float)[..., None], 0.0, 1.0); f = l.f
    return [straight(g * l.out(0), up[0]), ("curve", lambda t: Loop.curve(up, t), 0.0, 1.0), ("side", l.side, f, 1 - f), ("curve", lambda t: Loop.curve(low, t), 0.0, 1.0), straight(low[3], low2[3]), ("curve", lambda t: Loop.curve(low2, 1 - np.asarray(t, float)), 0.0, 1.0),
            ("side", lambda t: m.side(1 - np.asarray(t, float)), f, 1 - f), ("curve", lambda t: Loop.curve(up2, 1 - np.asarray(t, float)), 0.0, 1.0), straight(up2[0], g * m.out(0))]


def _slope(f: Callable, t: float, t0: float, t1: float) -> np.ndarray:
    e = 1e-5 * (t1 - t0); return (f(t + e) - f(t - e)) / (2 * e)


def _unit(v) -> np.ndarray:
    return np.asarray(v, float) / np.linalg.norm(v)


class Frames:
    """Places along a piece with the direction T of the wire and a direction N across it that does not twist"""

    def __init__(self, piece, N, fine: int):
        kind, f, t0, t1 = piece; self.f, self.t0, self.t1 = f, t0, t1; self.t = np.linspace(t0, t1, fine + 1); self.P = f(self.t); self.T = np.array([_unit(_slope(f, t, t0, t1)) for t in self.t]); self.N = [_unit(N - (N @ self.T[0]) * self.T[0])]
        for i in range(fine):                                               # two reflections carry N on without a twist
            v = self.P[i + 1] - self.P[i]; c = v @ v; r = self.N[-1] - 2 / c * (v @ self.N[-1]) * v; T = self.T[i] - 2 / c * (v @ self.T[i]) * v; w = self.T[i + 1] - T; e = w @ w; self.N.append(r - 2 / e * (w @ r) * w if e > 1e-24 else r)
        self.N = np.array(self.N)

    def ring(self, i: int, a: float, sides: int) -> np.ndarray:
        v = np.arange(sides) / sides * 2 * math.pi; return self.P[i] + a * (np.outer(np.cos(v), self.N[i]) + np.outer(np.sin(v), np.cross(self.T[i], self.N[i])))


STEPS = {"line": 1, "curve": 6, "side": 40}


def tube(q: Quadrifilar, l: Loop, a: float, sides: int = 20) -> np.ndarray:
    """A loop as triangles"""
    N = Z; R = []
    for p in way(q, l):
        s = STEPS[p[0]]; k = {"line": 1, "curve": 2, "side": 4}[p[0]]; F = Frames(p, N, s * k); N = F.N[-1]; R += [F.ring(i, a, sides) for i in range(0 if not R else k, s * k + 1, k)]
    return loft(np.array(R))


def loft(R: np.ndarray) -> np.ndarray:
    """Closed body between rings of points"""
    n = R.shape[1]; j = np.roll(np.arange(n), -1); A, B = R[:-1], R[1:]; T = [np.stack([A, A[:, j], B[:, j]], 2).reshape(-1, 3, 3), np.stack([A, B[:, j], B], 2).reshape(-1, 3, 3)]
    for e, turn in ((R[0], True), (R[-1], False)):
        t = np.stack([np.repeat(e[:1], n - 2, 0), e[1:-1], e[2:]], 1); T.append(t[:, ::-1] if turn else t)
    return np.concatenate(T)


def solids(q: Quadrifilar) -> Dict[str, np.ndarray]:
    return {n: tube(q, l, q.wire / 2) for n, l in zip(NAMES, (q.small, q.large))}


def write_stl(path: str, T: np.ndarray, text: str = "quadrifilar helix antenna, mm") -> None:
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


class Head:
    """Sits on the mast, a tube.  The upper arms lie in four slots that are open at the top, and their ends meet in the space in the middle, where the cable comes up through the mast.
    The lid presses on the arms.  If there is room, four screws of 3 mm hold it, otherwise glue.  Heights count from the middle of the arms"""
    SCREW, FREE, LID, OVER = 2.7, 3.4, 2.6, 3.0                             # hole for a screw that cuts its own thread, hole in the lid, thickness of the lid, plastic above the arms

    def __init__(self, q: Quadrifilar, mast: Optional[float] = None):
        o = q.coat or q.wire; low, high = math.ceil(max(10.0, 2.2 * o + 5.5)), math.floor(min(110.0, 0.3 * 2 * q.small.R)); M = self.mast = float(mast or min(max(usual_mast(q), low), high))
        if not low <= M <= high:
            raise DesignError(f"The head is made for a mast of {low} to {high} mm." if low <= high else "This antenna is too small for a printed head.")
        w = self.slot = o + 0.4; Rs = self.Rs = M / 2 + 0.2; Ro = self.Ro = Rs + max(3.0, 0.08 * M); self.screws = Rs - 6.4 >= max(0.9 * w, 1.1 * o + 1); Rc = self.Rc = Rs - (6.4 if self.screws else 2.4); self.hole = Rs - 3.2
        self.z = [0.0] * 5; self.z[4] = o / 2 + self.OVER; self.z[3] = -o / 2 - 0.1; self.z[1] = self.z[3] - max(8.0, o); self.z[2] = max(self.z[1] + 2, self.z[4] - 12); self.z[0] = self.z[1] - max(20.0, 0.8 * M); z = self.z
        cells, kind = self._cells(w, self.SCREW); fill = lambda *names: {i for i, k in enumerate(kind) if k in names}; every = ("inner", "outer", "in slot", "out slot", "hole"); order = sorted({*z}); lay = []
        for p, r in zip(order, order[1:]):
            m = (p + r) / 2; use = set(every)
            if m < z[1]:
                use -= {"inner", "in slot", "hole"}
            if m > z[3]:
                use -= {"in slot", "out slot"}
            if m > z[2] and self.screws:
                use -= {"hole"}
            lay.append(fill(*use))
        self.body = pull(cells, order, lay); cells, kind = self._cells(w - 0.6, self.FREE); cells.append([p for k in range(4) for p in self._turn(self.rim, k)]); kind.append("middle"); t = z[4]
        self.lid = pull(cells, [t - self.OVER + 0.1, t, t + self.LID], [{i for i, k in enumerate(kind) if k in ("in slot", "out slot")}, {i for i, k in enumerate(kind) if k != "hole" or not self.screws}])

    @staticmethod
    def _turn(P, k: int):
        for _ in range(k):
            P = [(-y, x) for x, y in P]
        return [(round(x, 9) + 0.0, round(y, 9) + 0.0) for x, y in P]

    def _cells(self, w: float, d: float):
        """Cross-section as polygons: in every quarter the wall in two rings, with a hole for a screw, and the slot at its start"""
        Rc, Rs, Ro = self.Rc, self.Rs, self.Ro; n = 8; at = lambda R, q: (R * math.cos(q), R * math.sin(q)); arc = lambda R: [at(R, e + (math.pi / 2 - 2 * e) * i / (2 * n)) for e in (math.asin(w / 2 / R),) for i in range(2 * n + 1)]        # from slot to slot, point n at 45 degrees
        c, s, o = arc(Rc), arc(Rs), arc(Ro); cells, kind = [], []; edge = lambda R: [(R * math.cos(math.asin(w / 2 / R)), -w / 2), (R, 0.0), (R * math.cos(math.asin(w / 2 / R)), w / 2)]; self.rim = edge(Rc)[:2] + c[:-1]
        if self.screws:
            m = at(self.hole, math.pi / 4); half = lambda a, b: [(m[0] + d / 2 * math.cos(a + (b - a) * i / 8), m[1] + d / 2 * math.sin(a + (b - a) * i / 8)) for i in range(9)]; q = math.pi / 4; right, left = half(q + math.pi, q + 2 * math.pi), half(q, q + math.pi)
            parts = [("inner", s[:n + 1] + right[::-1] + c[:n + 1][::-1]), ("inner", s[n:] + c[n:][::-1] + left[::-1]), ("hole", right[:-1] + left[:-1])]
        else:
            parts = [("inner", s + c[::-1])]
        parts += [("outer", o + s[::-1]), ("in slot", edge(Rs) + edge(Rc)[::-1]), ("out slot", edge(Ro) + edge(Rs)[::-1])]
        for k in range(4):
            for name, P in parts:
                cells.append(self._turn(P, k)); kind.append(name)
        return cells, kind

    def printed(self) -> np.ndarray:
        """Body and lid side by side, both upside down, so that nothing needs a support"""
        flip = lambda T, top: np.stack([T[..., 0], -T[..., 1], top - T[..., 2]], -1); return np.concatenate([flip(self.body, self.z[4]), flip(self.lid, self.z[4] + self.LID) + [2 * self.Ro + 4, 0, 0]])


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
        write_text(path, f"ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('{self.name}, millimetres'),'2;1');\nFILE_NAME('" + os.path.basename(path).replace("'", "") + "','2026-01-01T00:00:00',(''),(''),'qfh_antenna_tool.py','','');\nFILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n" + "\n".join(self.lines) + "\nENDSEC;\nEND-ISO-10303-21;\n")


def _step_loop(s: Step, q: Quadrifilar, l: Loop, name: str) -> None:
    """Straight parts are cylinders, corners and sides are free surfaces.  Every ring of the wire has two halves"""
    a = q.wire / 2; HALF = math.sqrt(0.5); weights = (1, HALF, 1, HALF, 1); PI = math.pi; N = Z; rings = []; pieces = way(q, l)
    loop = lambda r0, r1, half, seam: [f"+{seam[1 - half]}", f"-{r1[half]}", f"-{seam[half]}", f"+{r0[half]}"]                 # along the far seam, back across the end, back along the near seam
    for kind, f, t0, t1 in pieces:
        n = {"line": 1, "curve": 6, "side": 14}[kind]; k = {"line": 1, "curve": 6, "side": 16}[kind]; F = Frames((kind, f, t0, t1), N, n * k); N = F.N[-1]; ring = lambda i: s.arcs(F.P[i], F.T[i], F.N[i], a, (0, PI, 2 * PI))
        if not rings:
            rings.append(ring(0)); s.face(s.plane(F.P[0], -F.T[0], F.N[0]), [[f"-{rings[0][1]}", f"-{rings[0][0]}"]])
        rings.append(ring(-1))
        if kind == "line":
            seams = [s.line(F.P[0] + a * e * F.N[0], F.P[-1] + a * e * F.N[-1]) for e in (1, -1)]; round_ = s.cylinder(F.P[0], F.T[0], F.N[0], a)
            for half in (0, 1):
                s.face(round_, [loop(rings[-2], rings[-1], half, seams)])
            continue
        v = np.arange(9) * PI / 4; w = np.array([1, 1 / HALF] * 4 + [1]); u = F.t[::k]                      # control points of the full circle, and how they move at both ends
        across = np.array([F.P[i] + a * w[:, None] * (np.outer(np.cos(v), F.N[i]) + np.outer(np.sin(v), np.cross(F.T[i], F.N[i]))) for i in range(0, n * k + 1, k)]); slopes = []
        for i, t in ((0, t0), (-1, t1)):
            e = 1e-4 * (t1 - t0); dT = (_unit(_slope(f, t + e, t0, t1)) - _unit(_slope(f, t - e, t0, t1))) / (2 * e); T, M = F.T[i], F.N[i]; B = np.cross(T, M); slopes.append(_slope(f, t, t0, t1) + a * w[:, None] * (np.outer(np.cos(v), -(M @ dT) * T) + np.outer(np.sin(v), -(B @ dT) * T)))
        C = _spline(u, across, *slopes); C[0], C[-1] = across[0], across[-1]; seams = [s.free(u, C[:, 0]), s.free(u, C[:, 4])]
        for half in (0, 1):
            s.face(s.tube(u, C[:, 4 * half:4 * half + 5], weights), [loop(rings[-2], rings[-1], half, seams)], False)
    s.face(s.plane(F.P[-1], F.T[-1], F.N[-1]), [[f"+{rings[-1][0]}", f"+{rings[-1][1]}"]]); s.solid(name)


def write_step(path: str, q: Quadrifilar) -> None:
    s = Step("quadrifilar helix antenna")
    for n, l in zip(NAMES, (q.small, q.large)):
        _step_loop(s, q, l, n)
    s.write(path)


# --------------------------------------------------------------------------- #
# NEC-2
# --------------------------------------------------------------------------- #
def nec_deck(q: Quadrifilar) -> str:
    """Both loops in straight pieces.  They start at two points beside the middle, with the source on a short wire between them.  NEC-2 knows no insulation: with insulated wire, the file
    has the antenna of bare wire for the same frequency"""
    b = Quadrifilar(q.freq, q.wire, None, q.eps, q.ratio, q.bend, q.hand) if q.coat else q; a = b.wire / 2; A = 3 * a / 2 * _unit(b.small.out(0) + b.large.out(0)); wires = [(A, -A)]; f0, f1 = 0.95 * q.freq, 1.05 * q.freq
    for l in (b.small, b.large):
        P = l.pieces(max(1, math.ceil((l.R - l.r) / b.lam / 0.025)), max(1, math.ceil(math.pi / 2 * l.r / b.lam / 0.008)), max(4, math.ceil((l.S - 2 * l.r) / b.lam / 0.02))); P = np.vstack([A, P[1:], -A]); wires += list(zip(P, P[1:]))
    out = [f"CM Quadrifilar helix antenna for {q.freq:g} MHz, {HANDS[q.hand]}, wire of {q.wire:g} mm.  Written by qfh_antenna_tool.py", "CM It stands along z in free space, with the cable at z = 0."] + (["CM NEC-2 knows no insulation, so these are the sizes for bare wire.  The insulated wire has to be shorter."] if q.coat else []) + ["CE"]
    out += [f"GW {i + 1},1," + ",".join(f"{v / 1000 + 0.0:.6f}" for v in (*p, *r)) + f",{a / 1000:.6f}" for i, (p, r) in enumerate(wires)]
    return "\n".join(out + ["GE 0", f"LD 5,0,0,0,{SIGMA:g}", "EX 0,1,1,0,1.0,0.0", f"FR 0,1,0,0,{q.freq:.7g},0", "RP 0,91,8,1000,0.0,0.0,2.0,45.0", f"FR 0,21,0,0,{f0:.7g},{(f1 - f0) / 20:.7g}", "RP 0,1,1,1000,0.0,0.0,1.0,1.0", "EN"]) + "\n"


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


def _sweep(name: str, laws: Sequence[str], t0: float, t1: float, P, T, N, r: float, material: str, part: str) -> str:
    """Round wire along a curve given by formulas.  The circle lies across the start of the curve"""
    c = part + "_" + name; wcs = _with("WCS", [("SetNormal", *map(float, T)), ("SetOrigin", *map(float, P)), ("SetUVector", *map(float, N)), ("ActivateWCS", "local")])
    return (wcs + _with("Circle", [("Reset",), ("Name", "circle"), ("Curve", c + "_section"), ("Radius", float(r)), ("Xcenter", "0.0"), ("Ycenter", "0.0"), ("Segments", "0"), ("Create",)]) + 'WCS.ActivateWCS "global"\n'
            + _with("AnalyticalCurve", [("Reset",), ("Name", "line"), ("Curve", c + "_path"), ("LawX", laws[0]), ("LawY", laws[1]), ("LawZ", laws[2]), ("ParameterRange", float(t0), float(t1)), ("Create",)])
            + _with("SweepCurve", [("Reset",), ("Name", name), ("Component", part), ("Material", material), ("Twistangle", "0.0"), ("Taperangle", "0.0"), ("Path", c + "_path:line"), ("Curve", c + "_section:circle"), ("Create",)]))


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


def _loop_code(q: Quadrifilar, l: Loop, r: float, material: str, part: str) -> str:
    """One loop from nine pieces, joined to the solid "wire" """
    num = lambda v: f"{v + 0.0:.9g}"; g = q.gap(); m = Loop(l.H, 2 * l.R, l.r, l.turn, l.start + math.pi); code = ""; first = True

    def join(text: str, name: str) -> None:
        nonlocal code, first
        code += text + ("" if first else f'Solid.Add "{part}:wire", "{part}:{name}"\n'); first = False

    def bend(c: np.ndarray, name: str) -> None:                             # cubic curve as a polynomial of t
        k = [c[0], 3 * (c[1] - c[0]), 3 * (c[0] - 2 * c[1] + c[2]), c[3] - c[0] + 3 * (c[1] - c[2])]; T = _unit(c[1] - c[0]); N = _unit(Z - (Z @ T) * T); join(_sweep(name, [f"({num(k[0][i])})+({num(k[1][i])})*t+({num(k[2][i])})*t^2+({num(k[3][i])})*t^3" for i in range(3)], 0.0, 1.0, c[0], T, N, r, material, part), name)
    (up, low), (up2, low2) = l.corners(), m.corners(); join(_cylinder("wire", g * l.out(0), up[0], r, material, part), "wire")
    for i, (e, a, b) in enumerate(((l, up, low), (m, up2, low2)), 1):
        bend(a, f"bend_{2 * i - 1}"); s, w = num(e.start), num(e.turn); P, T = e.side(e.f), e.way(e.f); q0, q1 = math.pi * e.f, math.pi * (1 - e.f)
        join(_sweep(f"side_{i}", [f"{num(e.R)}*cos({s}+({w})*t)", f"{num(e.R)}*sin({s}+({w})*t)", f"-({num(e.H / math.pi)})*t"], q0, q1, P, T, e.out(e.f), r, material, part), f"side_{i}"); bend(b, f"bend_{2 * i}")
    join(_cylinder("lower_arm", low[3], low2[3], r, material, part), "lower_arm"); join(_cylinder("arm_2", up2[0], g * m.out(0), r, material, part), "arm_2"); return code


def cst_steps(q: Quadrifilar, fmin: float, fmax: float) -> List[Tuple[str, str]]:
    """The model as (title, VBA text) for the history list.  Two thin links join the arms in pairs, and a discrete port between them takes the place of the cable"""
    a = q.wire / 2; steps = setup_steps(fmin, fmax); g = q.gap(); A, B = q.small.out(0), q.large.out(0); parts = [n.replace(" ", "_") for n in NAMES]
    steps += [(n, _loop_code(q, l, a, COPPER, p)) for n, l, p in zip(NAMES, (q.small, q.large), parts)]; thin = min(1.0, a / 2)
    steps.append(("links at the top", _cylinder("link_1", g * A, g * B, thin, COPPER, "links") + _cylinder("link_2", -g * A, -g * B, thin, COPPER, "links") + f'Solid.Add "{parts[0]}:wire", "links:link_1"\nSolid.Add "{parts[0]}:wire", "{parts[1]}:wire"\nSolid.Add "{parts[0]}:wire", "links:link_2"\n'))
    if q.coat:                                                              # the insulation, with the metal cut out
        steps.append(("plastic", _with("Material", [("Reset",), ("Name", "Insulation"), ("FrqType", "all"), ("Type", "Normal"), ("SetMaterialUnit", "GHz", "mm"), ("Epsilon", float(q.eps)), ("Mue", "1.0"), ("TanD", "0.0"), ("Colour", "0.3", "0.6", "0.3"), ("Create",)])))
        steps += [(n + ", insulation", _loop_code(q, l, q.coat / 2, "Insulation", p + "_coat") + f'Solid.Insert "{p}_coat:wire", "{parts[0]}:wire"\n') for n, l, p in zip(NAMES, (q.small, q.large), parts)]
    P = g / 2 * (A + B); return steps + [
        ("port", _with("DiscretePort", [("Reset",), ("PortNumber", "1"), ("Type", "SParameter"), ("Label", ""), ("Impedance", "50"), ("VoltagePortImpedance", "0.0"), ("Voltage", "1.0"), ("Current", "1.0"), ("SetP1", "False", *map(float, -P)), ("SetP2", "False", *map(float, P)), ("InvertDirection", "False"), ("LocalCoordinates", "False"), ("Monitor", "True"), ("Radius", "0.0"), ("Wire", ""), ("Position", "end1"), ("Create",)])),
        ("far field", _with("Monitor", [("Reset",), ("Name", f"farfield (f={q.freq:g})"), ("Domain", "Frequency"), ("FieldType", "Farfield"), ("Frequency", float(q.freq)), ("UseSubvolume", "False"), ("ExportFarfieldSource", "False"), ("Create",)]))]


def write_cst_macro(path: str, q: Quadrifilar, fmin: float, fmax: float) -> None:
    """Macro for the VBA editor of CST (new, empty project)"""
    quote = lambda t: '"' + t.replace('"', '""') + '"'; steps = cst_steps(q, fmin, fmax)
    m = ["' Quadrifilar helix antenna, written by qfh_antenna_tool.py", "' Open a new, empty Microwave Studio project, then open this file in the VBA macro editor and run it.", "Option Explicit", "Dim H As String", "", "Sub Main"] + [f"  Step{i}" for i in range(1, len(steps) + 1)] + ["End Sub", ""]
    for i, (title, code) in enumerate(steps, 1):
        m += [f"Sub Step{i}", '  H = ""'] + [f"  L {quote(r)}" for r in code.strip().split("\n")] + [f"  AddToHistory {quote(title)}, H", "End Sub", ""]
    with open(path, "w", newline="\r\n") as f:
        f.write("\n".join(m + ["Sub L(s As String)", "  H = H & s & vbLf", "End Sub", ""]))


def construct_in_cst(q: Quadrifilar, fmin: float, fmax: float, progress=None):
    """Opens a new project in CST Studio Suite (Windows) and builds the antenna"""
    steps = cst_steps(q, fmin, fmax)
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


def workshop(q: Quadrifilar, head: Optional[Head] = None) -> List[Tuple[str, str, str]]:
    """Sizes of both loops, with the marks for the bends and the lengths for pipe with elbows: name, mm, remark.  With the printed head, also the places of the holes in the mast"""
    out = []
    for n, l in zip(NAMES, (q.small, q.large)):
        marks, wire = q.marks(l); g = q.gap()
        out += [(f"{n}: height", f"{l.H:.1f}", "from the middle of the upper arms to the middle of the lower arm"), (f"{n}: width", f"{2 * l.R:.1f}", "from middle to middle"), (f"{n}: wire in one piece", f"{wire:.1f}", f"both ends at the top; {g:.1f} mm away from the middle of the mast")]
        out += [(f"{n}: bend {i + 1}", f"{v:.1f}", "from one end of the straight wire to the middle of the bend") for i, v in enumerate(marks)]
        out += [(f"{n}: upper arms", f"{l.R - g:.1f}", "two pieces; if made of pipe with elbows; from the end to the middle of the corner"), (f"{n}: sides", f"{l.S:.1f}", "two pieces; along the pipe; from corner to corner"), (f"{n}: lower arm", f"{2 * l.R:.1f}", "one piece; from corner to corner")]
    if head:
        out += [(f"mast: hole for the {n}", f"{l.H + head.z[1]:.1f}", f"from the top edge of a mast of {head.mast:g} mm to the middle of the hole; with the printed head") for n, l in zip(NAMES, (q.small, q.large))]
    return out + [("radius of the corners", f"{q.bend:.1f}", "to the middle of the wire")]


def export_all(base: str, q: Quadrifilar, sweep=None, mast: Optional[float] = None) -> List[str]:
    """All files.  Returns their names.  sweep: results of q.sweep(), worked out here if they are missing.  mast: outer diameter of the mast for the printed head"""
    base = os.path.splitext(base)[0] if os.path.splitext(base)[1].lower() in (".step", ".stl", ".bas", ".csv", ".nec") else base; os.makedirs(os.path.dirname(base) or ".", exist_ok=True); out = []

    def add(end, write):
        write(base + end); out.append(base + end)
    add(".step", lambda p: write_step(p, q)); add(".stl", lambda p: write_stl(p, np.concatenate(list(solids(q).values()))))
    try:
        head = Head(q, mast)
    except DesignError:
        if mast:
            raise
        head = None
    if head:
        add("_head.stl", lambda p: write_stl(p, head.printed(), f"head for a mast of {head.mast:g} mm, mm"))
    add(".nec", lambda p: write_text(p, nec_deck(q))); add("_cst.bas", lambda p: write_cst_macro(p, q, 0.85 * q.freq, 1.15 * q.freq)); add("_list.csv", lambda p: write_csv(p, ("part", "mm", "remark"), workshop(q, head)))
    add("_pattern.csv", lambda p: write_csv(p, ("height_above_horizon_deg", "gain_right_sense_dbic", "gain_wrong_sense_dbic"), zip(*q.pattern()))); add("_sweep.csv", lambda p: write_csv(p, ("freq_mhz", "swr", "gain_zenith_dbic", "gain_10_deg_dbic", "axial_ratio_zenith_db", "resistance_ohm", "reactance_ohm"), [(r["freq"], r["swr"], r["gain"], r["low"], r["axial"], r["r"], r["x"]) for r in sweep or q.sweep()])); return out
