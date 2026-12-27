"""
phased_array_export.py - files and CST models of a flat panel phased array.

    name.step            board, ground plane, patches and pins as solids (STEP AP214, mm)
    name.stl             the same as triangles
    name.dxf             drawing of the board with the layers BOARD, PATCH, PIN and OPENING
    name_top.gbr, name_ground.gbr, name_outline.gbr, name.drl     for the board maker: Gerber RS-274X and Excellon
    name_phases.csv      amplitude and phase of every patch for the chosen beam
    name_pattern.csv, name_steering.csv     results
    name_cell_cst.bas    macro that builds one patch in an endless panel in CST Studio Suite, with the steering angle as a parameter
    name_panel_cst.bas   macro that builds the whole panel, with the phases of the chosen beam

construct_in_cst() sends the whole panel to CST on Windows directly (needs CST and pywin32).

!! The macros and the direct link follow the CST documentation and the CST-MATLAB-API.  They have not been run in a CST installation.
"""
from __future__ import annotations

import math
import os
from typing import Dict, List, Sequence, Tuple

import numpy as np

import phased_array as pa
from phased_array import C0, DesignError, Panel

COPPER, FOIL = "Copper (annealed)", 0.035                                   # thickness of the copper (mm)
RING = 0.15                                                                 # copper around the pins on the side of the ground plane, for the board maker
LARGEST = 1024                                                              # patches in the CAD files and the CST model of the panel


# --------------------------------------------------------------------------- #
# shape: the ground plane ends at z = 0, the board lies above it, the patches on top.  The beam goes up
# --------------------------------------------------------------------------- #
def sizes(p: Panel) -> Tuple[float, float, float, float, float]:
    """Half the width and half the height of the board, radius of the pins and of the openings, length of the pins below the ground plane"""
    r = p.element.pin / 2; return p.nx * p.step / 2, p.ny * p.step / 2, r, r * pa.HOLE, 2 * r * pa.HOLE


def places(p: Panel) -> List[Tuple[float, float]]:
    """Middle of every patch, row by row"""
    return [(float(x), float(y)) for y in p.y for x in p.x]


def _few(p: Panel) -> None:
    if p.nx * p.ny > LARGEST:
        raise DesignError(f"The CAD files and the CST model of the panel are made for at most {LARGEST} patches.")


# --------------------------------------------------------------------------- #
# triangles
# --------------------------------------------------------------------------- #
def _box(x0, x1, y0, y1, z0, z1) -> np.ndarray:
    c = np.array([(x, y, z) for z in (z0, z1) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]); f = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7)] + [t for i in range(4) for t in ((i, (i + 1) % 4, (i + 1) % 4 + 4), (i, (i + 1) % 4 + 4, i + 4))]; return c[np.array(f)]


def _pin(x, y, r, z0, z1, sides: int = 16) -> np.ndarray:
    q = np.arange(sides) / sides * 2 * math.pi; a, b = (np.stack([x + r * np.cos(q), y + r * np.sin(q), np.full(sides, z)], 1) for z in (z0, z1)); n = np.roll(np.arange(sides), -1); T = [np.stack([a, a[n], b[n]], 1), np.stack([a, b[n], b], 1)]
    for e, turn in ((a, True), (b, False)):
        t = np.stack([np.repeat(e[:1], sides - 2, 0), e[1:-1], e[2:]], 1); T.append(t[:, ::-1] if turn else t)
    return np.concatenate(T)


def _sheet(p: Panel, r: float, z0: float, z1: float, sides: int = 16) -> np.ndarray:
    """Plate over the whole panel with a round hole for every pin.  One field for every patch, so that all triangles meet corner to corner"""
    s = p.step / 2; q = np.radians(-135 + 360 * np.arange(sides) / sides); hole = np.stack([p.element.feed + r * np.cos(q), r * np.sin(q)], 1); corner = np.array([(-s, -s), (s, -s), (s, s), (-s, s)], float); n = sides // 4; F = []
    for k in range(4):                                                      # from corner to corner around the hole
        A, B = corner[k], corner[(k + 1) % 4]; m = k * n + n // 2; F.append([A, B, hole[m % sides]]); F += [[A if j < m else B, hole[(j + 1) % sides], hole[j % sides]] for j in range(k * n, k * n + n)]
    F = np.array(F); T = []; at = lambda t, z: np.concatenate([t, np.full(t.shape[:2] + (1,), z)], 2)
    wall = np.array([t for j in range(sides) for a, b in [(hole[j], hole[(j + 1) % sides])] for t in ([(*a, z0), (*a, z1), (*b, z1)], [(*a, z0), (*b, z1), (*b, z0)])], float); one = np.concatenate([at(F, z1), at(F, z0)[:, ::-1], wall])
    for x, y in places(p):
        T.append(one + [x, y, 0])
    W, H = p.nx * s, p.ny * s; xs, ys = np.arange(p.nx + 1) * p.step - W, np.arange(p.ny + 1) * p.step - H; edge = [(xs[i], -H, xs[i + 1], -H) for i in range(p.nx)] + [(W, ys[i], W, ys[i + 1]) for i in range(p.ny)] + [(xs[i + 1], H, xs[i], H) for i in range(p.nx)] + [(-W, ys[i + 1], -W, ys[i]) for i in range(p.ny)]
    T.append(np.array([t for a, b, c, d in edge for t in ([(a, b, z0), (c, d, z0), (c, d, z1)], [(a, b, z0), (c, d, z1), (a, b, z1)])], float)); return np.concatenate(T)


def solids(p: Panel) -> Dict[str, np.ndarray]:
    _few(p); W, H, r, R, below = sizes(p); s = p.element.side / 2; f = p.element.feed; out = {"board": _sheet(p, r, 0.0, p.h), "ground plane": _sheet(p, R, -FOIL, 0.0)}; out["patches"] = np.concatenate([_box(x - s, x + s, y - s, y + s, p.h, p.h + FOIL) for x, y in places(p)]); out["pins"] = np.concatenate([_pin(x + f, y, r, -below, p.h) for x, y in places(p)]); return out


def write_stl(path: str, T: np.ndarray, text: str = "phased array, mm") -> None:
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); n /= np.maximum(np.linalg.norm(n, axis=1), 1e-30)[:, None]; rec = np.zeros(len(T), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]); rec["n"], rec["v"] = n, T
    with open(path, "wb") as f:
        f.write(text.encode("ascii").ljust(80)); f.write(np.uint32(len(T)).tobytes()); f.write(rec.tobytes())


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
        write_text(path, f"ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('{self.name}, millimetres'),'2;1');\nFILE_NAME('" + os.path.basename(path).replace("'", "") + "','2026-01-01T00:00:00',(''),(''),'phased_array_tool.py','','');\nFILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n" + "\n".join(self.lines) + "\nENDSEC;\nEND-ISO-10303-21;\n")


X, Y, Z = np.eye(3)
FWD, BACK = (lambda c: [f"+{c[0]}", f"+{c[1]}"]), (lambda c: [f"-{c[1]}", f"-{c[0]}"])


def _wall(s: Step, a: List[str], b: List[str], p, q, axis, side, r: float, out: bool) -> None:
    """Round wall between the circles a and b (around `axis`, at p and q), as two halves"""
    p, q = np.asarray(p, float), np.asarray(q, float); l = [s.line(p + k * r * side, q + k * r * side) for k in (1, -1)]; surface = s.cylinder(p, axis, side, r)
    for i in (0, 1):
        u, v = l[i], l[1 - i]; s.face(surface, [[f"+{a[i]}", f"+{v}", f"-{b[i]}", f"-{u}"] if out else [f"-{a[i]}", f"+{u}", f"+{b[i]}", f"-{v}"]], out)


def write_step(path: str, p: Panel) -> None:
    _few(p); s = Step("phased array"); W, H, r, R, below = sizes(p); a, f = p.element.side / 2, p.element.feed

    def block(name, x0, x1, y0, y1, z0, z1, q=0.0):
        """Block, with a round hole of radius q for every pin"""
        c = [[np.array([x, y, z]) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))] for z in (z0, z1)]; e = [[s.line(v[k], v[(k + 1) % 4]) for k in range(4)] for v in c]; up = [s.line(c[0][k], c[1][k]) for k in range(4)]; holes = [[s.circle((x + f, y, z), Z, X, q) for x, y in places(p)] if q else [] for z in (z0, z1)]
        s.face(s.plane(c[1][0], Z, X), [[f"+{v}" for v in e[1]]] + [BACK(v) for v in holes[1]]); s.face(s.plane(c[0][0], -Z, X), [[f"-{v}" for v in e[0][::-1]]] + [FWD(v) for v in holes[0]])
        for k, n in enumerate((-Y, X, Y, -X)):
            s.face(s.plane(c[0][k], n, Z), [[f"+{e[0][k]}", f"+{up[(k + 1) % 4]}", f"-{e[1][k]}", f"-{up[k]}"]])
        for (x, y), u, v in zip(places(p) if q else [], *holes):
            _wall(s, u, v, (x + f, y, z0), (x + f, y, z1), Z, X, q, False)
        s.solid(name)
    block("board", -W, W, -H, H, 0.0, p.h, r); block("ground plane", -W, W, -H, H, -FOIL, 0.0, R)
    for i, (x, y) in enumerate(places(p), 1):
        block(f"patch {i}", x - a, x + a, y - a, y + a, p.h, p.h + FOIL); u, v = (s.circle((x + f, y, z), Z, X, r) for z in (-below, p.h)); _wall(s, u, v, (x + f, y, -below), (x + f, y, p.h), Z, X, r, True); s.face(s.plane((x + f, y, -below), -Z, X), [BACK(u)]); s.face(s.plane((x + f, y, p.h), Z, X), [FWD(v)]); s.solid(f"pin {i}")
    s.write(path)


# --------------------------------------------------------------------------- #
# board maker
# --------------------------------------------------------------------------- #
def write_dxf(path: str, p: Panel) -> None:
    """DXF in its oldest and simplest form (R12), in mm"""
    W, H, r, R, _ = sizes(p); a, f = p.element.side / 2, p.element.feed; out = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009", "9", "$INSUNITS", "70", "4", "0", "ENDSEC", "0", "SECTION", "2", "TABLES", "0", "TABLE", "2", "LAYER", "70", "4"]
    for name, colour in (("BOARD", 7), ("PATCH", 30), ("PIN", 1), ("OPENING", 5)):
        out += ["0", "LAYER", "2", name, "70", "0", "62", str(colour), "6", "CONTINUOUS"]
    out += ["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]

    def box(layer, x0, y0, x1, y1):
        out.extend(["0", "POLYLINE", "8", layer, "66", "1", "70", "1", "10", "0.0", "20", "0.0", "30", "0.0"])
        for u, v in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            out.extend(["0", "VERTEX", "8", layer, "10", f"{u:.4f}", "20", f"{v:.4f}", "30", "0.0"])
        out.extend(["0", "SEQEND", "8", layer])
    box("BOARD", -W, -H, W, H)
    for x, y in places(p):
        box("PATCH", x - a, y - a, x + a, y + a)
        for layer, q in (("PIN", r), ("OPENING", R)):
            out += ["0", "CIRCLE", "8", layer, "10", f"{x + f:.4f}", "20", f"{y:.4f}", "30", "0.0", "40", f"{q:.4f}"]
    write_text(path, "\n".join(out + ["0", "ENDSEC", "0", "EOF"]) + "\n")


def _gerber(path: str, function: str, body: Sequence[str]) -> None:
    write_text(path, "\n".join(["G04 written by phased_array_tool.py*", f"%TF.FileFunction,{function}*%", "%TF.FilePolarity,Positive*%", "%FSLAX46Y46*%", "%MOMM*%", *body, "M02*"]) + "\n")


def write_gerber(top: str, ground: str, outline: str, p: Panel) -> None:
    """Copper on the side of the patches, copper on the side of the ground plane with its openings, and the outline.  Both sides are seen from the front"""
    n = lambda v: str(int(round(v * 1e6))); at = lambda x, y, d: f"X{n(x)}Y{n(y)}D0{d}*"; W, H, r, R, _ = sizes(p); f = p.element.feed; box = [at(-W, -H, 2), at(W, -H, 1), at(W, H, 1), at(-W, H, 1), at(-W, -H, 1)]; ring = r + min(RING, (R - r) / 2)
    _gerber(top, "Copper,L1,Top", [f"%ADD10R,{p.element.side:.6f}X{p.element.side:.6f}*%", "%LPD*%", "D10*"] + [at(x, y, 3) for x, y in places(p)])
    _gerber(ground, "Copper,L2,Bot", [f"%ADD10C,{2 * R:.6f}*%", f"%ADD11C,{2 * ring:.6f}*%", "%LPD*%", "G01*", "G36*", *box, "G37*", "%LPC*%", "D10*"] + [at(x + f, y, 3) for x, y in places(p)] + ["%LPD*%", "D11*"] + [at(x + f, y, 3) for x, y in places(p)])
    _gerber(outline, "Profile,NP", ["%ADD10C,0.100000*%", "%LPD*%", "G01*", "D10*", *box])


def write_drill(path: str, p: Panel) -> None:
    """Excellon file: the pins as plated holes"""
    write_text(path, "\n".join(["M48", ";written by phased_array_tool.py", "FMAT,2", "METRIC,TZ", f"T01C{p.element.pin:.3f}", "%", "G90", "G05", "T01"] + [f"X{x + p.element.feed:.4f}Y{y:.4f}" for x, y in places(p)] + ["T00", "M30"]) + "\n")


# --------------------------------------------------------------------------- #
# CST Studio Suite
# --------------------------------------------------------------------------- #
def _with(name: str, rows) -> str:
    return f"With {name}\n" + "".join(f"     .{r[0]}" + (" " + ", ".join(f'"{v + 0.0:.7g}"' if isinstance(v, float) else f'"{v}"' for v in r[1:]) if len(r) > 1 else "") + "\n" for r in rows) + "End With\n"


def _brick(name: str, part: str, material: str, x, y, z) -> str:
    return _with("Brick", [("Reset",), ("Name", name), ("Component", part), ("Material", material)] + [(k, float(a), float(b)) for k, (a, b) in zip(("Xrange", "Yrange", "Zrange"), (x, y, z))] + [("Create",)])


def _round(name: str, part: str, material: str, at, r: float, inner: float, z) -> str:
    return _with("Cylinder", [("Reset",), ("Name", name), ("Component", part), ("Material", material), ("OuterRadius", float(r)), ("InnerRadius", float(inner)), ("Axis", "z"), ("Zrange", float(z[0]), float(z[1])), ("Xcenter", float(at[0])), ("Ycenter", float(at[1])), ("Segments", "0"), ("Create",)])


def _stuff(name: str, eps: float, tan: float, f: float, colour: Tuple[str, str, str]) -> str:
    return _with("Material", [("Reset",), ("Name", name), ("FrqType", "all"), ("Type", "Normal"), ("SetMaterialUnit", "GHz", "mm"), ("Epsilon", float(eps)), ("Mue", "1.0"), ("TanD", float(tan)), ("TanDFreq", float(f)), ("TanDGiven", "True"), ("TanDModel", "ConstTanD"), ("Colour", *colour), ("Create",)])


def _setup(p: Panel, boundary: str) -> List[Tuple[str, str]]:
    f = p.freq; return [
        ("units and frequency", _with("Units", [("Geometry", "mm"), ("Frequency", "GHz"), ("Time", "ns"), ("TemperatureUnit", "Kelvin"), ("Voltage", "V"), ("Current", "A"), ("Resistance", "Ohm"), ("Conductance", "S"), ("Capacitance", "PikoF"), ("Inductance", "NanoH")]) + f'Solver.FrequencyRange "{0.85 * f:.6g}", "{1.15 * f:.6g}"\n'),
        ("materials", _with("Material", [("Reset",), ("Name", COPPER), ("FrqType", "all"), ("Type", "Lossy metal"), ("SetMaterialUnit", "GHz", "mm"), ("Mue", "1.0"), ("Kappa", "5.8e+007"), ("Colour", "1", "0.7", "0.4"), ("Create",)]) + _stuff("board", p.eps, p.tan, f, ("0.45", "0.65", "0.5")) + _stuff("PTFE", 2.1, 0.0002, f, ("0.9", "0.9", "0.9"))),
        ("boundaries", boundary)]


def _port(i: int, x: float, y: float, R: float, z: float) -> str:
    return _with("Port", [("Reset",), ("PortNumber", str(i)), ("Label", ""), ("NumberOfModes", "1"), ("AdjustPolarization", "False"), ("PolarizationAngle", "0.0"), ("ReferencePlaneDistance", "0"), ("TextSize", "50"), ("Coordinates", "Free"), ("Orientation", "zmin"), ("PortOnBound", "False"), ("ClipPickedPortToBound", "False"), ("Xrange", x - R, x + R), ("Yrange", y - R, y + R), ("Zrange", z, z), ("XrangeAdd", "0.0", "0.0"), ("YrangeAdd", "0.0", "0.0"), ("ZrangeAdd", "0.0", "0.0"), ("SingleEnded", "False"), ("Create",)])


def cell_steps(p: Panel) -> List[Tuple[str, str]]:
    """One patch between periodic walls as (title, VBA text) for the history list.  The coax goes through a block of copper below the ground plane.
    The parameters theta and phi are the direction of the beam"""
    s, (_, _, r, R, below), a, f = p.step / 2, sizes(p), p.element.side / 2, p.element.feed; sides = [("Xmin", "unit cell"), ("Xmax", "unit cell"), ("Ymin", "unit cell"), ("Ymax", "unit cell"), ("Zmin", "electric"), ("Zmax", "expanded open")]
    walls = _with("Boundary", sides + [(q + "symmetry", "none") for q in "XYZ"] + [("ApplyInAllDirections", "False"), ("XPeriodicShift", "0.0"), ("YPeriodicShift", "0.0"), ("ZPeriodicShift", "0.0"), ("PeriodicUseConstantAngles", "True"), ("SetPeriodicBoundaryAngles", "theta", "phi"), ("SetPeriodicBoundaryAnglesDirection", "outward"), ("UnitCellFitToBoundingBox", "True"), ("UnitCellDs1", float(p.step)), ("UnitCellDs2", float(p.step)), ("UnitCellAngle", "90.0")])
    return _setup(p, walls) + [
        ("board", _brick("board", "cell", "board", (-s, s), (-s, s), (0, p.h)) + _round("hole", "cell", "board", (f, 0), r, 0, (0, p.h)) + 'Solid.Subtract "cell:board", "cell:hole"\n'),
        ("ground plane and coax", _brick("ground", "cell", COPPER, (-s, s), (-s, s), (-below, 0)) + _round("opening", "cell", COPPER, (f, 0), R, 0, (-below, 0)) + 'Solid.Subtract "cell:ground", "cell:opening"\n' + _round("ptfe", "cell", "PTFE", (f, 0), R, r, (-below, 0))),
        ("patch and pin", _brick("patch", "cell", COPPER, (-a, a), (-a, a), (p.h, p.h + FOIL)) + _round("pin", "cell", COPPER, (f, 0), r, 0, (-below, p.h))),
        ("port", _port(1, f, 0.0, R, -below)),
        ("wave port above", _with("FloquetPort", [("Reset",), ("SetDialogTheta", "0"), ("SetDialogPhi", "0"), ("SetPolarizationIndependentOfScanAnglePhi", "0.0", "False"), ("SetSortCode", "+beta/pw"), ("SetCustomizedListFlag", "False"), ("Port", "Zmax"), ("SetNumberOfModesConsidered", "2"), ("SetDistanceToReferencePlane", "0.0"), ("SetUseCircularPolarization", "False")])),
        ("solver", 'ChangeSolverType "HF Frequency Domain"\n')]


def panel_steps(p: Panel, group: int = 8) -> List[Tuple[str, str]]:
    """The whole panel.  One patch with its coax is built and copied over the panel, every patch gets a port, and all ports are driven at once with the phases of the beam"""
    _few(p); W, H, r, R, below = sizes(p); a, f = p.element.side / 2, p.element.feed; x0, y0 = places(p)[0]; shell = 1.45 * R; at = (x0 + f, y0); n = p.nx * p.ny
    walls = _with("Boundary", [(q, "expanded open") for q in ("Xmin", "Xmax", "Ymin", "Ymax", "Zmin", "Zmax")] + [(q + "symmetry", "none") for q in "XYZ"] + [("ApplyInAllDirections", "False")])

    def copy(name):
        """Repeats a shape along x and then along y, and joins the copies to it"""
        t = lambda v, m: _with("Transform", [("Reset",), ("Name", name), ("Vector", *(float(q) for q in v)), ("UsePickedPoints", "False"), ("InvertPickedPoints", "False"), ("MultipleObjects", "True"), ("GroupObjects", "True"), ("Repetitions", str(m)), ("MultipleSelection", "False"), ("Destination", ""), ("Material", ""), ("Transform", "Shape", "Translate")]); return t((p.step, 0, 0), p.nx - 1) + t((0, p.step, 0), p.ny - 1)
    # joined copies keep the name of the first shape, so one step along x and one along y cover the panel
    parts = [("pins", "pin", _round("pin", "panel", COPPER, at, r, 0, (-below, p.h))), ("patches", "patch", _brick("patch", "panel", COPPER, (x0 - a, x0 + a), (y0 - a, y0 + a), (p.h, p.h + FOIL))), ("ptfe", "ptfe", _round("ptfe", "panel", "PTFE", at, R, r, (-below, 0))), ("shells", "shell", _round("shell", "panel", COPPER, at, shell, R, (-below, -FOIL)))]
    steps = _setup(p, walls) + [("board", _brick("board", "panel", "board", (-W, W), (-H, H), (0, p.h)) + _round("hole", "panel", "board", at, r, 0, (0, p.h)) + copy("panel:hole") + 'Solid.Subtract "panel:board", "panel:hole"\n'),
                                ("ground plane", _brick("ground", "panel", COPPER, (-W, W), (-H, H), (-FOIL, 0)) + _round("opening", "panel", COPPER, at, R, 0, (-FOIL, 0)) + copy("panel:opening") + 'Solid.Subtract "panel:ground", "panel:opening"\n')] + [(title, code + copy("panel:" + name)) for title, name, code in parts]
    P = places(p)
    for i in range(0, n, group):
        steps.append((f"ports {i + 1} to {min(n, i + group)}", "".join(_port(k + 1, P[k][0] + f, P[k][1], R, -below) for k in range(i, min(n, i + group)))))
    w = [(p.amp[i, j], p.phase[i, j]) for j in range(p.ny) for i in range(p.nx)]; steps.append(("far field", _with("Monitor", [("Reset",), ("Name", f"farfield (f={p.freq:g})"), ("Domain", "Frequency"), ("FieldType", "Farfield"), ("Frequency", float(p.freq)), ("UseSubvolume", "False"), ("ExportFarfieldSource", "False"), ("Create",)])))
    steps.append(("drive all ports", _with("Solver", [("ResetExcitationModes",), ("SParameterPortExcitation", "False"), ("SimultaneousExcitation", "True"), ("SetSimultaneousExcitAutoLabel", "False"), ("SetSimultaneousExcitationLabel", f"beam {p.theta:g} {p.phi:g}"), ("SetSimultaneousExcitationOffset", "Phaseshift"), ("PhaseRefFrequency", float(p.freq)), ("ExcitationSelectionShowAdditionalSettings", "False")])))
    for i in range(0, n, 256):
        steps.append((f"amplitudes and phases {i + 1} to {min(n, i + 256)}", _with("Solver", [("ExcitationPortMode", str(k + 1), "1", float(w[k][0]), float(w[k][1]), "default", "True") for k in range(i, min(n, i + 256))])))
    return steps


def write_cst_macro(path: str, steps: Sequence[Tuple[str, str]], title: str, parameters: Sequence[Tuple[str, float]] = ()) -> None:
    """Macro for the VBA editor of CST (new, empty project)"""
    q = lambda s: '"' + s.replace('"', '""') + '"'
    M = [f"' {title}, written by phased_array_tool.py", "' Open a new, empty Microwave Studio project, then open this file in the VBA macro editor and run it.", "Option Explicit", "Dim H As String", "", "Sub Main"] + [f'  StoreParameter "{k}", {v:g}' for k, v in parameters] + [f"  Step{i}" for i in range(1, len(steps) + 1)] + ["End Sub", ""]
    for i, (name, code) in enumerate(steps, 1):
        M += [f"Sub Step{i}", '  H = ""'] + [f"  L {q(r)}" for r in code.strip().split("\n")] + [f"  AddToHistory {q(name)}, H", "End Sub", ""]
    with open(path, "w", newline="\r\n") as f:
        f.write("\n".join(M + ["Sub L(s As String)", "  H = H & s & vbLf", "End Sub", ""]))


def construct_in_cst(p: Panel, progress=None):
    """Opens a new project in CST Studio Suite (Windows) and builds the panel"""
    steps = panel_steps(p)
    try:
        import win32com.client  # type: ignore
    except ImportError:
        raise RuntimeError("The direct link needs Windows, CST Studio Suite and pywin32 (pip install pywin32). Elsewhere use Export: the file name_panel_cst.bas builds the same model.") from None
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


def phase_rows(p: Panel) -> List[Tuple[float, ...]]:
    return [(j * p.nx + i + 1, i + 1, j + 1, p.x[i], p.y[j], p.amp[i, j], 20 * math.log10(max(p.amp[i, j], 1e-6)), p.phase[i, j]) for j in range(p.ny) for i in range(p.nx)]


def export_all(base: str, p: Panel) -> List[str]:
    """All files.  Returns their names.  A panel of more than 1024 patches gets no CAD files and no CST model of the whole panel"""
    base = os.path.splitext(base)[0] if os.path.splitext(base)[1].lower() in (".step", ".stl", ".bas", ".csv", ".dxf", ".gbr", ".drl") else base; os.makedirs(os.path.dirname(base) or ".", exist_ok=True); out = []; db = lambda v: 10 * np.log10(np.maximum(v, 1e-9))

    def add(end, write):
        write(base + end); out.append(base + end)

    def pattern(path):
        t = np.arange(-90, 90.5, 0.5); write_csv(path, ("angle_deg", "gain_dbi_in_the_steering_plane", "gain_dbi_across_it_angle_from_the_beam"), zip(t, db(p.cut(t)), db(p.cut(t, True))))
    small = p.nx * p.ny <= LARGEST
    if small:
        add(".step", lambda q: write_step(q, p)); add(".stl", lambda q: write_stl(q, np.concatenate(list(solids(p).values()))))
    add(".dxf", lambda q: write_dxf(q, p)); g = [base + e for e in ("_top.gbr", "_ground.gbr", "_outline.gbr")]; write_gerber(*g, p); out += g; add(".drl", lambda q: write_drill(q, p))
    add("_phases.csv", lambda q: write_csv(q, ("patch", "column", "row", "x_mm", "y_mm", "amplitude", "amplitude_db", "phase_deg"), phase_rows(p))); add("_pattern.csv", pattern); add("_steering.csv", lambda q: write_csv(q, ("angle_deg", "gain_dbi_along_the_rows", "gain_dbi_across_the_rows", "s11_db_along", "s11_db_across"), p.scan()))
    add("_cell_cst.bas", lambda q: write_cst_macro(q, cell_steps(p), "One patch of a phased array between periodic walls", (("theta", 0.0), ("phi", 0.0))))
    if small:
        add("_panel_cst.bas", lambda q: write_cst_macro(q, panel_steps(p), "Phased array"))
    return out
