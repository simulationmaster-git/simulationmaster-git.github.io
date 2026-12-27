"""
fss_export.py - files and CST models of a frequency selective surface.

    name.step                                boards and copper of a small part of the panel as solids (STEP AP214, mm)
    name.dxf                                 drawing of the whole panel with the layers BOARD and COPPER
    name_copper.gbr, name_outline.gbr        for the board maker: Gerber RS-274X
    name_te.s2p, name_tm.s2p                 S-parameters at the chosen angle (Touchstone)
    name_frequency.csv, name_angles.csv      results
    name_cst.bas                             macro that builds one cell between periodic walls in CST Studio Suite, with the angles as parameters

construct_in_cst() sends the cell to CST on Windows directly (needs CST and pywin32).

!! The macro and the direct link follow the CST documentation and the CST-MATLAB-API.  They have not been run in a CST installation.
"""
from __future__ import annotations

import math
import os
from typing import Dict, List, Sequence, Tuple

import numpy as np

from fss import Board, Design, DesignError, Surface, decibel

COPPER, FOIL = "Copper (annealed)", 0.035                                   # thickness of the copper (mm)
PART = 8                                                                    # rows and columns of pieces in the STEP file, at most
LARGEST = 50000                                                             # pieces on a panel


# --------------------------------------------------------------------------- #
# shape: the copper lies between z = 0 and z = FOIL, the board behind it below, the board in front of it above.  The wave comes from above
# --------------------------------------------------------------------------- #
def places(d: Design, width: float, height: float) -> List[Tuple[float, float]]:
    """Middle of every piece that fits on a panel of this size, row by row"""
    o = d.surface.shape.outline()[0]; (x0, x1), (y0, y1) = ((-o / 2, o / 2),) * 2 if not isinstance(o, list) else ((min(q[i] for q in o), max(q[i] for q in o)) for i in (0, 1)); p = d.p; row = p if d.lattice == "square" else p * math.sqrt(3) / 2; free = 0.05 * p
    W, H = width - (x1 - x0) - 2 * free, height - (y1 - y0) - 2 * free
    if W < 0 or H < 0:
        raise DesignError(f"The panel is too small for one {'hole' if d.holes else 'piece'}.")
    nx, ny = int(W / p + 1e-9) + 1, int(H / row + 1e-9) + 1
    if d.lattice != "square" and d.layers == 2 and ny % 2 == 0:             # an odd number of rows, so that the second panel fits behind the first when it is turned over
        ny -= 1
    if nx * ny > LARGEST:
        raise DesignError(f"The panel would have {nx * ny} {'holes' if d.holes else 'pieces'}. Up to {LARGEST} are possible.")
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2; out = []; shift = d.lattice != "square" and ny > 1; wide = shift and (nx - 0.5) * p <= W + 1e-9
    for j in range(ny):
        n = nx - (1 if shift and not wide and j % 2 else 0); a = (-p / 4 if j % 2 == 0 else p / 4) if wide else 0.0; out += [(a + (i - (n - 1) / 2) * p - cx, (j - (ny - 1) / 2) * row - cy) for i in range(n)]
    return out


def layers(d: Design) -> List[Tuple[str, float, float, float]]:
    """All flat parts from the front to the back: name, dielectric constant (0: copper), lower and upper end.  Two layers: the second panel is the mirror image of the first"""
    out, z = [], FOIL
    for i, b in enumerate(d.front):
        out.insert(0, (f"cover{i + 1 if len(d.front) > 1 else ''}", b.eps, z, z + b.h)); z += b.h
    out.append(("copper", 0.0, 0.0, FOIL)); z = 0.0
    for i, b in enumerate(d.back):
        out.append((f"board{i + 1 if len(d.back) > 1 else ''}", b.eps, z - b.h, z)); z -= b.h
    if d.layers == 2:
        m = 2 * z - d.gap; first = list(out)
        if d.foam > 1:
            out.append(("foam", d.foam, z - d.gap, z))
        out += [(n + "_back", e, m - b, m - a) for n, e, a, b in reversed(first)]
    return out


def moved(o, at: Tuple[float, float]):
    """An outline at another place: corners, or middle and radius of a circle"""
    return [(x + at[0], y + at[1]) for x, y in o] if isinstance(o, list) else (at[0], at[1], o / 2)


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
        write_text(path, f"ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('{self.name}, millimetres'),'2;1');\nFILE_NAME('" + os.path.basename(path).replace("'", "") + "','2026-01-01T00:00:00',(''),(''),'fss_tool.py','','');\nFILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n" + "\n".join(self.lines) + "\nENDSEC;\nEND-ISO-10303-21;\n")


X, Y, Z = np.eye(3)


def _prism(s: Step, name: str, loops: Sequence[object], z0: float, z1: float) -> None:
    """Upright solid.  loops: the outer edge and then the edges of the holes, each as corners (counter-clockwise) or as (x, y, radius)"""
    top, low = [], []
    for i, o in enumerate(loops):
        side = 1 if i == 0 else -1
        if isinstance(o, tuple):
            c = np.array([o[0], o[1], 0.0]); u, v = (s.circle(c + z * Z, Z, X, o[2]) for z in (z0, z1)); wall = s.cylinder(c + z0 * Z, Z, X, o[2]); l = [s.line(c + z0 * Z + k * o[2] * X, c + z1 * Z + k * o[2] * X) for k in (1, -1)]
            for k in (0, 1):
                a, b = l[k], l[1 - k]; s.face(wall, [[f"+{u[k]}", f"+{b}", f"-{v[k]}", f"-{a}"] if side > 0 else [f"-{u[k]}", f"+{a}", f"+{v[k]}", f"-{b}"]], side > 0)
        else:
            n = len(o); P = [[np.array([x, y, z]) for x, y in o] for z in (z0, z1)]; u, v = ([s.line(q[k], q[(k + 1) % n]) for k in range(n)] for q in P); up = [s.line(P[0][k], P[1][k]) for k in range(n)]
            for k in range(n):
                e = P[0][(k + 1) % n] - P[0][k]; m = (k + 1) % n; s.face(s.plane(P[0][k], side * np.array([e[1], -e[0], 0]) / np.hypot(e[0], e[1]), Z), [[f"+{u[k]}", f"+{up[m]}", f"-{v[k]}", f"-{up[k]}"] if side > 0 else [f"-{u[k]}", f"+{up[k]}", f"+{v[k]}", f"-{up[m]}"]])
        fwd = lambda q: [f"+{e}" for e in q]; back = lambda q: [f"-{e}" for e in reversed(q)]; top.append(fwd(v) if side > 0 else back(v)); low.append(back(u) if side > 0 else fwd(u))
    s.face(s.plane((0, 0, z1), Z, X), top); s.face(s.plane((0, 0, z0), -Z, X), low); s.solid(name)


def write_step(path: str, d: Design, width: float, height: float) -> None:
    """A part of the panel with at most PART rows and columns"""
    W, H = min(width, PART * d.p + 0.01), min(height, PART * d.p + 0.01); s = Step("frequency selective surface"); P = places(d, W, H); box = [(-W / 2, -H / 2), (W / 2, -H / 2), (W / 2, H / 2), (-W / 2, H / 2)]; o = d.surface.shape.outline()
    for name, eps, z0, z1 in layers(d):
        if eps:
            _prism(s, name, [box], z0, z1); continue
        if d.holes:
            _prism(s, name, [box] + [moved(o[0], q) for q in P], z0, z1)
        for i, q in enumerate(P, 1):                                        # the pieces, or what is left inside the holes
            if not d.holes or len(o) > 1:
                _prism(s, f"{name} {i}", [moved(v, q) for v in (o[1:] if d.holes else o)], z0, z1)
    s.write(path)


# --------------------------------------------------------------------------- #
# board maker
# --------------------------------------------------------------------------- #
def write_dxf(path: str, d: Design, width: float, height: float) -> None:
    """DXF in its oldest and simplest form (R12), in mm"""
    W, H = width / 2, height / 2; out = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009", "9", "$INSUNITS", "70", "4", "0", "ENDSEC", "0", "SECTION", "2", "TABLES", "0", "TABLE", "2", "LAYER", "70", "2"]
    for name, colour in (("BOARD", 7), ("COPPER", 30)):
        out += ["0", "LAYER", "2", name, "70", "0", "62", str(colour), "6", "CONTINUOUS"]
    out += ["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]

    def draw(layer, o):
        if isinstance(o, tuple):
            out.extend(["0", "CIRCLE", "8", layer, "10", f"{o[0]:.4f}", "20", f"{o[1]:.4f}", "30", "0.0", "40", f"{o[2]:.4f}"]); return
        out.extend(["0", "POLYLINE", "8", layer, "66", "1", "70", "1", "10", "0.0", "20", "0.0", "30", "0.0"])
        for x, y in o:
            out.extend(["0", "VERTEX", "8", layer, "10", f"{x:.4f}", "20", f"{y:.4f}", "30", "0.0"])
        out.extend(["0", "SEQEND", "8", layer])
    draw("BOARD", [(-W, -H), (W, -H), (W, H), (-W, H)])
    for q in places(d, width, height):
        for o in d.surface.shape.outline():
            draw("COPPER", moved(o, q))
    write_text(path, "\n".join(out + ["0", "ENDSEC", "0", "EOF"]) + "\n")


def _gerber(path: str, function: str, body: Sequence[str]) -> None:
    write_text(path, "\n".join(["G04 written by fss_tool.py*", f"%TF.FileFunction,{function}*%", "%TF.FilePolarity,Positive*%", "%FSLAX46Y46*%", "%MOMM*%", *body, "M02*"]) + "\n")


def write_gerber(copper: str, outline: str, d: Design, width: float, height: float) -> None:
    """The copper seen from the front, and the outline of the board"""
    n = lambda v: str(int(round(v * 1e6))); at = lambda x, y, k: f"X{n(x)}Y{n(y)}D0{k}*"; W, H = width / 2, height / 2; box = [at(-W, -H, 2), at(W, -H, 1), at(W, H, 1), at(-W, H, 1), at(-W, -H, 1)]; flash = [at(x, y, 3) for x, y in places(d, width, height)]; tools, body = [], []
    for i, o in enumerate(d.surface.shape.outline()):
        if isinstance(o, list):                                             # a shape of its own: outline with its corners
            tools += [f"%AMSHAPE{i}*", f"4,1,{len(o)}," + ",\n".join(f"{x:.6f},{y:.6f}" for x, y in o + o[:1]) + ",0*%", f"%ADD1{i}SHAPE{i}*%"]
        else:
            tools.append(f"%ADD1{i}C,{o:.6f}*%")
        body += [f"%LP{'DC'[(i + d.holes) % 2]}*%", f"D1{i}*"] + flash
    if d.holes:
        body = ["%LPD*%", "G01*", "G36*", *box, "G37*"] + body
    _gerber(copper, "Copper,L1,Top", tools + body); _gerber(outline, "Profile,NP", ["%ADD10C,0.100000*%", "%LPD*%", "G01*", "D10*", *box])


# --------------------------------------------------------------------------- #
# CST Studio Suite
# --------------------------------------------------------------------------- #
def _with(name: str, rows) -> str:
    return f"With {name}\n" + "".join(f"     .{r[0]}" + (" " + ", ".join(f'"{v + 0.0:.7g}"' if isinstance(v, float) else f'"{v}"' for v in r[1:]) if len(r) > 1 else "") + "\n" for r in rows) + "End With\n"


def _brick(name: str, material: str, x, y, z) -> str:
    return _with("Brick", [("Reset",), ("Name", name), ("Component", "fss"), ("Material", material)] + [(k, float(a), float(b)) for k, (a, b) in zip(("Xrange", "Yrange", "Zrange"), (x, y, z))] + [("Create",)])


def _solid(name: str, o, z0: float, z1: float) -> str:
    """Upright solid of copper from an outline"""
    if isinstance(o, tuple):
        return _with("Cylinder", [("Reset",), ("Name", name), ("Component", "fss"), ("Material", COPPER), ("OuterRadius", float(o[2])), ("InnerRadius", 0.0), ("Axis", "z"), ("Zrange", float(z0), float(z1)), ("Xcenter", float(o[0])), ("Ycenter", float(o[1])), ("Segments", "0"), ("Create",)])
    return _with("Extrude", [("Reset",), ("Name", name), ("Component", "fss"), ("Material", COPPER), ("Mode", "Pointlist"), ("Height", float(z1 - z0)), ("Twist", 0.0), ("Taper", 0.0), ("Origin", 0.0, 0.0, float(z0)), ("Uvector", 1.0, 0.0, 0.0), ("Vvector", 0.0, 1.0, 0.0), ("Point", *(float(v) for v in o[0]))] + [("LineTo", float(x), float(y)) for x, y in o[1:] + o[:1]] + [("Create",)])


def _stuff(name: str, b: Board, f: float, colour: Tuple[str, str, str]) -> str:
    return _with("Material", [("Reset",), ("Name", name), ("FrqType", "all"), ("Type", "Normal"), ("SetMaterialUnit", "GHz", "mm"), ("Epsilon", float(b.eps)), ("Mue", "1.0"), ("TanD", float(b.tan)), ("TanDFreq", float(f)), ("TanDGiven", "True"), ("TanDModel", "ConstTanD"), ("Colour", *colour), ("Create",)])


def cst_steps(d: Design) -> List[Tuple[str, str]]:
    """One cell between periodic walls as (title, VBA text) for the history list.  The parameters theta and phi are the direction the wave comes from"""
    f, p, x, y = d.freq, d.p, d.p / 2, d.p / 2 * (1 if d.lattice == "square" else math.sqrt(3) / 2); top = min(2 * f, 0.99 * d.second_beam(d.theta)); L = layers(d); stuff = {n: b for bs, k in ((d.front, "cover"), (d.back, "board")) for i, b in enumerate(bs) for n in (f"{k}{i + 1 if len(bs) > 1 else ''}",)}
    if d.layers == 2 and d.foam > 1:
        stuff["foam"] = Board(d.foam, 0.0, d.gap)
    sides = [("Xmin", "unit cell"), ("Xmax", "unit cell"), ("Ymin", "unit cell"), ("Ymax", "unit cell"), ("Zmin", "expanded open"), ("Zmax", "expanded open")]
    walls = _with("Boundary", sides + [(q + "symmetry", "none") for q in "XYZ"] + [("ApplyInAllDirections", "False"), ("XPeriodicShift", "0.0"), ("YPeriodicShift", "0.0"), ("ZPeriodicShift", "0.0"), ("PeriodicUseConstantAngles", "True"), ("SetPeriodicBoundaryAngles", "theta", "phi"), ("SetPeriodicBoundaryAnglesDirection", "inward"), ("UnitCellFitToBoundingBox", "False"), ("UnitCellDs1", float(p)), ("UnitCellDs2", float(p)), ("UnitCellAngle", "90.0" if d.lattice == "square" else "60.0")])
    steps = [("units and frequency", _with("Units", [("Geometry", "mm"), ("Frequency", "GHz"), ("Time", "ns"), ("TemperatureUnit", "Kelvin"), ("Voltage", "V"), ("Current", "A"), ("Resistance", "Ohm"), ("Conductance", "S"), ("Capacitance", "PikoF"), ("Inductance", "NanoH")]) + f'Solver.FrequencyRange "{0.3 * f:.6g}", "{top:.6g}"\n'),
             ("materials", _with("Material", [("Reset",), ("Name", COPPER), ("FrqType", "all"), ("Type", "Lossy metal"), ("SetMaterialUnit", "GHz", "mm"), ("Mue", "1.0"), ("Kappa", "5.8e+007"), ("Colour", "1", "0.7", "0.4"), ("Create",)]) + "".join(_stuff(n, b, f, ("0.9", "0.9", "0.9") if n == "foam" else ("0.45", "0.65", "0.5")) for n, b in stuff.items())),
             ("boundaries", walls)]
    for name, eps, z0, z1 in L:
        if eps:
            steps.append((name, _brick(name, name.replace("_back", ""), (-x, x), (-y, y), (z0, z1))))
    o = d.surface.shape.outline(); near = [(i * p + (0 if d.lattice == "square" else j * p / 2), j * 2 * y) for j in (0, -1, 1, -2, 2) for i in (0, -1, 1, -2, 2)]

    def reach(q) -> bool:                                                   # does this copy reach into the cell?
        v = moved(o[0], q); a, b, c, e = (v[0] - v[2], v[0] + v[2], v[1] - v[2], v[1] + v[2]) if isinstance(v, tuple) else (min(w[0] for w in v), max(w[0] for w in v), min(w[1] for w in v), max(w[1] for w in v)); return a < x - 1e-9 and b > -x + 1e-9 and c < y - 1e-9 and e > -y + 1e-9
    P = [q for q in near if reach(q)]
    for name, eps, z0, z1 in L:
        if eps:
            continue
        whole = len(P) == 1 and (o[0] / 2 <= min(x, y) if not isinstance(o[0], list) else all(abs(a) <= x and abs(b) <= y for a, b in o[0])); code = ""; cut = lambda a, b: f'Solid.Subtract "fss:{a}", "fss:{b}"\n'; add = lambda a, b: f'Solid.Add "fss:{a}", "fss:{b}"\n'
        for i, q in enumerate(P):                                           # the pieces of the cell and what reaches in from the cells around it
            for k, v in enumerate(o):
                code += _solid(f"part{i}_{k}", moved(v, q), z0, z1)
            if len(o) > 1:
                code += cut(f"part{i}_0", f"part{i}_1")
            if i:
                code += add("part0_0", f"part{i}_0")
        if whole and not d.holes:                                           # one piece inside the cell
            code += f'Solid.Rename "fss:part0_0", "{name}"\n'
        else:
            code += _brick(name, COPPER, (-x, x), (-y, y), (z0, z1)) + (cut(name, "part0_0") if d.holes else f'Solid.Intersect "fss:{name}", "fss:part0_0"\n')
        steps.append((name, code))
    port = lambda z: [("Port", z), ("SetNumberOfModesConsidered", "2"), ("SetDistanceToReferencePlane", "0.0"), ("SetUseCircularPolarization", "False")]
    return steps + [("wave ports", _with("FloquetPort", [("Reset",), ("SetDialogTheta", "0"), ("SetDialogPhi", "0"), ("SetPolarizationIndependentOfScanAnglePhi", "0.0", "False"), ("SetSortCode", "+beta/pw"), ("SetCustomizedListFlag", "False")] + port("Zmin") + port("Zmax"))), ("solver", 'ChangeSolverType "HF Frequency Domain"\n')]


def write_cst_macro(path: str, d: Design) -> None:
    """Macro for the VBA editor of CST (new, empty project)"""
    q = lambda s: '"' + s.replace('"', '""') + '"'; steps = cst_steps(d)
    M = ["' One cell of a frequency selective surface between periodic walls, written by fss_tool.py", "' Open a new, empty Microwave Studio project, then open this file in the VBA macro editor and run it.", "Option Explicit", "Dim H As String", "", "Sub Main", f'  StoreParameter "theta", {d.theta:g}', f'  StoreParameter "phi", {d.phi:g}'] + [f"  Step{i}" for i in range(1, len(steps) + 1)] + ["End Sub", ""]
    for i, (name, code) in enumerate(steps, 1):
        M += [f"Sub Step{i}", '  H = ""'] + [f"  L {q(r)}" for r in code.strip().split("\n")] + [f"  AddToHistory {q(name)}, H", "End Sub", ""]
    with open(path, "w", newline="\r\n") as f:
        f.write("\n".join(M + ["Sub L(s As String)", "  H = H & s & vbLf", "End Sub", ""]))


def construct_in_cst(d: Design, progress=None):
    """Opens a new project in CST Studio Suite (Windows) and builds the cell"""
    steps = cst_steps(d)
    try:
        import win32com.client  # type: ignore
    except ImportError:
        raise RuntimeError("The direct link needs Windows, CST Studio Suite and pywin32 (pip install pywin32). Elsewhere use Export: the file name_cst.bas builds the same model.") from None
    mws = win32com.client.Dispatch("CSTStudio.Application").NewMWS(); mws.StoreParameter("theta", d.theta); mws.StoreParameter("phi", d.phi)
    for i, (title, code) in enumerate(steps):
        if progress:
            progress(f"CST: {title} ({i + 1} of {len(steps)})")
        mws.AddToHistory(title, code)
    return mws


# --------------------------------------------------------------------------- #
# results and all files
# --------------------------------------------------------------------------- #
def write_text(path: str, text: str) -> None:
    with open(path, "w", newline="\n") as f:
        f.write(text)


def write_csv(path: str, head: Sequence[str], rows) -> None:
    write_text(path, ",".join(head) + "\n" + "".join(",".join(f"{v:.6g}" for v in r) + "\n" for r in rows))


def write_touchstone(te: str, tm: str, d: Design) -> None:
    """S-parameters at the angle of the design.  Port 1 is in front, port 2 behind; both lie on the outer faces"""
    f, T, R = d.curve(); s = d.surface; Q = R if d.layers == 2 else Surface(s.shape, d.holes, d.p, d.lattice, d.back, d.front, None, d.freq).curve(f, d.theta, d.phi)[1]; pair = lambda v: f"{abs(v):.6f} {math.degrees(math.atan2(v.imag, v.real)):.3f}"
    for i, (path, name) in enumerate(((te, "TE: electric field parallel to the surface"), (tm, "TM: magnetic field parallel to the surface"))):
        write_text(path, f"! Frequency selective surface, wave at {d.theta:g} deg, direction {d.phi:g} deg, written by fss_tool.py\n! {name}\n! S11: reflection in front, S22: behind, S21 = S12: transmission.  Fields along the surface, on the outer faces.  Normalised to the wave, not to 50 ohm\n# GHz S MA R 50\n" + "".join(f"{v:.6f} {pair(R[k, i, i])} {pair(T[k, i, i])} {pair(T[k, i, i])} {pair(Q[k, i, i])}\n" for k, v in enumerate(f)))


def frequency_rows(d: Design) -> Tuple[List[str], List[Tuple[float, ...]]]:
    f, T, R = d.curve(); deg = lambda v: np.degrees(np.angle(v)); return ["frequency_ghz"] + [f"{q}_{k}_{u}" for q in ("transmission", "reflection") for k in ("te", "tm") for u in ("db", "deg")], list(zip(f, *(c for M in (T, R) for i in (0, 1) for c in (decibel(M[:, i, i]), deg(M[:, i, i])))))


def export_all(base: str, d: Design, width: float = 200.0, height: float = 200.0) -> List[str]:
    """All files.  width, height: size of the panel in mm.  Returns the names"""
    base = os.path.splitext(base)[0] if os.path.splitext(base)[1].lower() in (".step", ".bas", ".csv", ".dxf", ".gbr", ".s2p") else base; places(d, width, height); os.makedirs(os.path.dirname(base) or ".", exist_ok=True); out = []

    def add(ends, write):
        q = [base + e for e in ends]; write(*q); out.extend(q)
    add([".step"], lambda q: write_step(q, d, width, height)); add([".dxf"], lambda q: write_dxf(q, d, width, height)); add(["_copper.gbr", "_outline.gbr"], lambda a, b: write_gerber(a, b, d, width, height)); add(["_te.s2p", "_tm.s2p"], lambda a, b: write_touchstone(a, b, d))
    add(["_frequency.csv"], lambda q: write_csv(q, *frequency_rows(d))); add(["_angles.csv"], lambda q: write_csv(q, ("angle_deg", "transmission_te_db", "transmission_tm_db", "reflection_te_db", "reflection_tm_db", "axial_ratio_behind_db", "axial_ratio_reflected_db"), d.angles(step=1.0))); add(["_cst.bas"], lambda q: write_cst_macro(q, d)); return out
