"""
slotted_waveguide_export.py - files and CST models of a slotted waveguide.

    name.txt         slot file: position, tilt, depth, width in every line
    name.step        solid model (STEP AP214, mm)
    name.stl         the same as triangles
    name_cst.bas     macro that builds the model in CST Studio Suite
    name_pattern.csv, name_match.csv   estimated gain and S11

construct_in_cst() sends the model to CST on Windows directly, as the MATLAB version did (needs CST and pywin32).

!! The macro and the direct link follow the CST documentation and the CST-MATLAB-API.  They have not been run in a CST installation.
"""
from __future__ import annotations

import math
import os
from typing import Dict, List, Sequence, Tuple

import numpy as np

import slotted_waveguide as sw
from slotted_waveguide import Guide, Slot

COPPER = "Copper (annealed)"
Point = Tuple[float, float, float]


# --------------------------------------------------------------------------- #
# solid model: flat faces
# --------------------------------------------------------------------------- #
def faces(g: Guide, slots: Sequence[Slot]) -> List[List[List[Point]]]:
    """All faces of the metal.  A face is a list of closed lines, the outer one first, seen from outside it runs counter-clockwise.  Neighbouring faces
    share their corner points, so the faces close the body without gaps"""
    bad = sw.problems(g, slots)
    if bad:
        raise ValueError(bad[0])
    A, B, t, L = g.a / 2, g.b / 2, g.wall, g.length; X, Y, E = A + t, B + t, L - t
    cuts = []                                                              # (lower edge, upper edge) at height y, x of the end of the cut, goes through the wall
    for s in slots:
        c, T, z = math.cos(math.radians(s.tilt)), math.tan(math.radians(s.tilt)), L - s.position; h = s.width / 2 / c
        cuts.append((lambda y, z=z, T=T, h=h: z + y * T - h, lambda y, z=z, T=T, h=h: z + y * T + h, X - s.depth if abs(s.depth - t) > 1e-9 else A, s.depth > t - 1e-9))
    cuts.sort(key=lambda q: q[0](0)); out: List[List[List[Point]]] = []

    def face(*loops, turn=False):
        clean = []
        for q in loops:
            q = [tuple(round(v, 9) + 0.0 for v in p) for p in q]; q = [p for i, p in enumerate(q) if p != q[i - 1]]; clean.append(q[::-1] if turn else q)
        out.append(clean)
    x0 = lambda x, y0, y1, z0, z1: [(x, y0, z0), (x, y1, z0), (x, y1, z1), (x, y0, z1)]                                 # looks towards +x
    z0 = lambda x, y, z: [(-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z)]                                                 # looks towards +z
    face(x0(-X, -Y, Y, 0, L), turn=True); face(x0(-A, -B, B, 0, E)); face(z0(X, Y, L)); face(z0(A, B, E), turn=True)        # back wall outside and inside, closed end outside and inside
    face(z0(X, Y, 0)[::-1], z0(A, B, 0))                                                                                    # open end: a ring
    for x, y, end, through, turn in ((X, Y, L, cuts, False), (A, B, E, [q for q in cuts if q[3]], True)):                   # slotted wall, outside and inside
        edge = [(0.0, 0.0)] + [v for lo, hi, _, _ in through for v in ((lo(-y), lo(y)), (hi(-y), hi(y)))] + [(end, end)]
        for (p, q), (r, s) in zip(edge[::2], edge[1::2]):
            face([(x, -y, p), (x, y, q), (x, y, s), (x, -y, r)], turn=turn)
        for side in (1, -1):                                                                                                # the two broad walls with a notch at every slot
            line = [(-x, side * y, 0.0), (-x, side * y, end), (x, side * y, end)]
            for lo, hi, xe, _ in reversed(through):
                xe = min(xe, x); line += [(x, side * y, hi(side * y)), (xe, side * y, hi(side * y)), (xe, side * y, lo(side * y)), (x, side * y, lo(side * y))]
            face(line + [(x, side * y, 0.0)], turn=turn != (side < 0))
    for lo, hi, xe, through in cuts:                                                                                        # the walls of the slots
        c = [(xe, -Y), (X, -Y), (X, Y), (xe, Y)] + ([(xe, B), (A, B), (A, -B), (xe, -B)] if through else [])
        face([(x, y, lo(y)) for x, y in c]); face([(x, y, hi(y)) for x, y in c], turn=True)
        for y0, y1 in (((B, Y), (-Y, -B)) if through else ((-Y, Y),)):
            face([(xe, y0, lo(y0)), (xe, y1, lo(y1)), (xe, y1, hi(y1)), (xe, y0, hi(y0))])
    return out


def _normal(q: Sequence[Point]) -> np.ndarray:
    p = np.array(q); n = np.cross(p, np.roll(p, -1, 0)).sum(0); return n / np.linalg.norm(n)


def triangles(g: Guide, slots: Sequence[Slot]) -> np.ndarray:
    """Surface as triangles (n, 3, 3) that meet corner to corner"""
    out = []
    for loops in faces(g, slots):
        if len(loops) == 2:                                                 # the ring at the open end
            o, i = loops; i = i[::-1]
            for k in range(4):
                a = o[k]; j = min(range(4), key=lambda q: math.dist(a, i[q])); b = o[(k + 1) % 4]; m = min(range(4), key=lambda q: math.dist(b, i[q])); out += [(a, b, i[m]), (a, i[m], i[j])]
            continue
        q = loops[0]; n = _normal(q); k = int(np.argmax(abs(n))); u, v = [(1, 2), (2, 0), (0, 1)][k]; s = 1 if n[k] > 0 else -1
        P = [(p[u] * s, p[v], p) for p in q]; area = lambda a, b, c: (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        while len(P) > 3:                                                   # cut off one corner after the other
            best = None
            for i in range(len(P)):
                a, b, c = P[i - 1], P[i], P[(i + 1) % len(P)]; w = area(a, b, c)
                if w <= 1e-9 or any(r not in (a, b, c) and area(a, b, r) >= -1e-9 and area(b, c, r) >= -1e-9 and area(c, a, r) >= -1e-9 for r in P):
                    continue
                shape = w / max(math.dist(a[:2], b[:2]), math.dist(b[:2], c[:2]), math.dist(c[:2], a[:2])) ** 2
                if best is None or shape > best[0]:
                    best = (shape, i)
            if best is None:
                raise ValueError("the surface could not be split into triangles")
            i = best[1]; out.append((P[i - 1][2], P[i][2], P[(i + 1) % len(P)][2])); del P[i]
        out.append(tuple(p[2] for p in P))
    return np.array(out)


def write_stl(path: str, g: Guide, slots: Sequence[Slot]) -> None:
    T = triangles(g, slots); n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); n /= np.linalg.norm(n, axis=1)[:, None]
    rec = np.zeros(len(T), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]); rec["n"], rec["v"] = n, T
    with open(path, "wb") as f:
        f.write(b"slotted waveguide, mm".ljust(80)); f.write(np.uint32(len(T)).tobytes()); f.write(rec.tobytes())


def write_step(path: str, g: Guide, slots: Sequence[Slot], name: str = "slotted waveguide") -> None:
    """One solid with flat faces.  Opens in every CAD program and in CST, HFSS and FEKO"""
    lines: List[str] = []; num = lambda v: f"{v:.9g}" + ("" if any(c in f"{v:.9g}" for c in ".e") else "."); vec = lambda v: "(" + ",".join(num(float(q) + 0.0) for q in v) + ")"

    def add(text):
        lines.append(f"#{len(lines) + 1}={text};"); return f"#{len(lines)}"
    app = add("APPLICATION_CONTEXT('automotive design')"); add(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,{app})")
    ctx = add(f"PRODUCT_CONTEXT('',{app},'mechanical')"); prod = add(f"PRODUCT('{name}','{name}','',({ctx}))"); add(f"PRODUCT_RELATED_PRODUCT_CATEGORY('part','',({prod}))")
    form = add(f"PRODUCT_DEFINITION_FORMATION('','',{prod})"); dc = add(f"PRODUCT_DEFINITION_CONTEXT('part definition',{app},'design')"); pd = add(f"PRODUCT_DEFINITION('design','',{form},{dc})"); shape = add(f"PRODUCT_DEFINITION_SHAPE('','',{pd})")
    mm = add("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))"); rad = add("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))"); sr = add("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    tol = add(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-6),{mm},'distance_accuracy_value','')")
    space = add(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT(({tol}))GLOBAL_UNIT_ASSIGNED_CONTEXT(({mm},{rad},{sr}))REPRESENTATION_CONTEXT('',''))")
    axis = lambda p, n, r: add(f"AXIS2_PLACEMENT_3D('',{add(f'''CARTESIAN_POINT('',{vec(p)})''')},{add(f'''DIRECTION('',{vec(n)})''')},{add(f'''DIRECTION('',{vec(r)})''')})")
    corner: Dict[Point, Tuple[str, str]] = {}; edge: Dict[Tuple[Point, Point], str] = {}; shell = []

    def vertex(p):
        if p not in corner:
            c = add(f"CARTESIAN_POINT('',{vec(p)})"); corner[p] = (c, add(f"VERTEX_POINT('',{c})"))
        return corner[p]

    def oriented(p, q):
        if (q, p) in edge:
            return add(f"ORIENTED_EDGE('',*,*,{edge[(q, p)]},.F.)")
        if (p, q) not in edge:
            (a, va), (_, vb) = vertex(p), vertex(q); d = np.subtract(q, p); n = float(np.linalg.norm(d)); v = add(f"VECTOR('',{add(f'''DIRECTION('',{vec(d / n)})''')},1.)"); edge[(p, q)] = add(f"EDGE_CURVE('',{va},{vb},{add(f'''LINE('',{a},{v})''')},.T.)")
        return add(f"ORIENTED_EDGE('',*,*,{edge[(p, q)]},.T.)")
    for loops in faces(g, slots):
        n = _normal(loops[0]); r = np.subtract(loops[0][1], loops[0][0]); r = r / np.linalg.norm(r); bounds = []
        for i, q in enumerate(loops):
            bounds.append(add(f"{'FACE_BOUND' if i else 'FACE_OUTER_BOUND'}('',{add('EDGE_LOOP(' + chr(39) * 2 + ',(' + ','.join(oriented(q[k], q[(k + 1) % len(q)]) for k in range(len(q))) + '))')},.T.)"))
        shell.append(add(f"ADVANCED_FACE('',({','.join(bounds)}),{add(f'''PLANE('',{axis(loops[0][0], n, r)})''')},.T.)"))
    body = add(f"MANIFOLD_SOLID_BREP('{name}',{add('CLOSED_SHELL(' + chr(39) * 2 + ',(' + ','.join(shell) + '))')})")
    rep = add(f"ADVANCED_BREP_SHAPE_REPRESENTATION('',({axis((0, 0, 0), (0, 0, 1), (1, 0, 0))},{body}),{space})"); add(f"SHAPE_DEFINITION_REPRESENTATION({shape},{rep})")
    with open(path, "w", newline="\n") as f:
        f.write("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('slotted waveguide, millimetres'),'2;1');\nFILE_NAME('" + os.path.basename(path).replace("'", "") + "','2026-01-01T00:00:00',(''),(''),'slotted_waveguide_tool.py','','');\n"
                "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n" + "\n".join(lines) + "\nENDSEC;\nEND-ISO-10303-21;\n")


# --------------------------------------------------------------------------- #
# CST Studio Suite
# --------------------------------------------------------------------------- #
def _with(name: str, rows) -> str:
    return f"With {name}\n" + "".join(f"     .{r[0]}" + (" " + ", ".join(f'"{v:.9g}"' if isinstance(v, float) else f'"{v}"' for v in r[1:]) if len(r) > 1 else "") + "\n" for r in rows) + "End With\n"


def _brick(name, component, x, y, z) -> str:
    return _with("Brick", [("Reset",), ("Name", name), ("Component", component), ("Material", COPPER), ("Xrange", *map(float, x)), ("Yrange", *map(float, y)), ("Zrange", *map(float, z)), ("Create",)])


def setup_steps(fmin: float, fmax: float) -> List[Tuple[str, str]]:
    """Units, frequency range, open boundaries, empty background and copper, with the settings of the CST-MATLAB-API that the MATLAB version used"""
    sides = ("Xmin", "Xmax", "Ymin", "Ymax", "Zmin", "Zmax")
    return [
        ("units and frequency", _with("Units", [("Geometry", "mm"), ("Frequency", "GHz"), ("Time", "ns"), ("TemperatureUnit", "Kelvin"), ("Voltage", "V"), ("Current", "A"), ("Resistance", "Ohm"), ("Conductance", "S"), ("Capacitance", "PikoF"), ("Inductance", "NanoH")])
         + f'Solver.FrequencyRange "{fmin:g}", "{fmax:g}"\n'),
        ("boundaries", _with("Boundary", [(s, "expanded open") for s in sides] + [(a + "symmetry", "none") for a in "XYZ"] + [("ApplyInAllDirections", "False")])),
        ("background", _with("Background", [("ResetBackground",)] + [(s + "Space", "0.0") for s in sides] + [("ApplyInAllDirections", "False")])
         + _with("Material", [("Reset",), ("FrqType", "all"), ("Type", "Normal"), ("MaterialUnit", "Frequency", "Hz"), ("MaterialUnit", "Geometry", "m"), ("MaterialUnit", "Time", "s"), ("MaterialUnit", "Temperature", "Kelvin"), ("Epsilon", "1.0"), ("Mue", "1.0"),
                              ("Sigma", "0.0"), ("TanD", "0.0"), ("TanDFreq", "0.0"), ("TanDGiven", "False"), ("TanDModel", "ConstSigma"), ("SigmaM", "0"), ("TanDM", "0.0"), ("TanDMFreq", "0.0"), ("TanDMGiven", "False"), ("TanDMModel", "ConstSigma"),
                              ("DispModelEps", "None"), ("DispModelMue", "None"), ("Colour", "0.6", "0.6", "0.6"), ("ChangeBackgroundMaterial",)])),
        ("copper", _with("Material", [("Reset",), ("Name", COPPER), ("FrqType", "all"), ("Type", "Lossy metal"), ("SetMaterialUnit", "GHz", "mm"), ("Mue", "1.0"), ("Kappa", "5.8e+007"), ("Rho", "8930.0"), ("ThermalType", "Normal"), ("ThermalConductivity", "401.0"),
                                      ("Colour", "1", "1", "0"), ("Wireframe", "False"), ("Transparency", "0"), ("Create",)]))]


def cst_steps(g: Guide, slots: Sequence[Slot], fmin: float, fmax: float) -> List[Tuple[str, str]]:
    """The model as (title, VBA text) for the history list, in the order of the MATLAB version: waveguide, hollow, slots, subtract"""
    X, Y, L = g.a / 2 + g.wall, g.b / 2 + g.wall, g.length; tube = "Slot_waveguide:Waveguide"
    out = setup_steps(fmin, fmax) + [("waveguide", _brick("Waveguide", "Slot_waveguide", (-X, X), (-Y, Y), (0, L)) + _brick("Waveguide_in", "Slot_waveguide", (-g.a / 2, g.a / 2), (-g.b / 2, g.b / 2), (0, L - g.wall)) + f'Solid.Subtract "{tube}", "{tube}_in"\n')]
    for i, s in enumerate(slots, 1):
        z = L - s.position
        out.append((f"slot {i}", _brick(i, "Slot", (X - s.depth, X), (-3 * Y, 3 * Y), (z - s.width / 2, z + s.width / 2))
                    + _with("Transform", [("Reset",), ("Name", f"Slot:{i}"), ("Origin", "Free"), ("Center", X - s.depth / 2, 0.0, float(z)), ("Angle", float(s.tilt), 0.0, 0.0), ("MultipleObjects", "False"), ("GroupObjects", "False"), ("Repetitions", "1"), ("MultipleSelection", "False"), ("Transform", "Shape", "Rotate")])
                    + (f'Solid.Add "Slot:1", "Slot:{i}"\n' if i > 1 else "")))
    if slots:
        out.append(("cut the slots", f'Solid.Subtract "{tube}", "Slot:1"\n'))
    return out


def write_cst_macro(path: str, g: Guide, slots: Sequence[Slot], fmin: float, fmax: float) -> None:
    """Macro for the VBA editor of CST (new, empty project).  Every slot is one line that can be changed by hand"""
    q = lambda s: '"' + s.replace('"', '""') + '"'; steps = cst_steps(g, [], fmin, fmax); X, Y, L = g.a / 2 + g.wall, g.b / 2 + g.wall, g.length
    M = ["' Slotted waveguide, written by slotted_waveguide_tool.py", "' Open a new, empty Microwave Studio project, then open this file in the VBA macro editor and run it.", "Option Explicit", "Dim H As String", "", "Sub Main"]
    M += [f"  Step{i}" for i in range(1, len(steps) + 1)] + ["  ' number, position from the closed end, tilt (deg), depth, width (mm)"] + [f"  Slot {i}, {s.position:.6g}, {s.tilt:.6g}, {s.depth:.6g}, {s.width:.6g}" for i, s in enumerate(slots, 1)]
    if slots:
        M += ['  AddToHistory "cut the slots", "Solid.Subtract " & Q("Slot_waveguide:Waveguide") & ", " & Q("Slot:1")']
    M += ["End Sub", ""]
    for i, (title, code) in enumerate(steps, 1):
        M += [f"Sub Step{i}", '  H = ""'] + [f"  L {q(r)}" for r in code.strip().split("\n")] + [f"  AddToHistory {q(title)}, H", "End Sub", ""]
    M += ["Sub L(s As String)", "  H = H & s & vbLf", "End Sub", "", "Function Q(s As String) As String", "  Q = Chr(34) & s & Chr(34)", "End Function", "",
          "Function N(v As Double) As String", '  N = Q(Replace(Trim(Str(v)), ",", "."))', "End Function", "",
          "Sub Slot(i As Integer, position As Double, tilt As Double, depth As Double, width As Double)", "  Dim z As Double", f"  z = {L:.9g} - position", '  H = ""',
          '  L "With Brick"', '  L "     .Reset"', '  L "     .Name " & Q(CStr(i))', '  L "     .Component " & Q("Slot")', f'  L "     .Material " & Q("{COPPER}")',
          f'  L "     .Xrange " & N({X:.9g} - depth) & ", " & N({X:.9g})', f'  L "     .Yrange " & N({-3 * Y:.9g}) & ", " & N({3 * Y:.9g})', '  L "     .Zrange " & N(z - width / 2) & ", " & N(z + width / 2)', '  L "     .Create"', '  L "End With"',
          '  L "With Transform"', '  L "     .Reset"', '  L "     .Name " & Q("Slot:" & CStr(i))', '  L "     .Origin " & Q("Free")', f'  L "     .Center " & N({X:.9g} - depth / 2) & ", " & N(0) & ", " & N(z)', '  L "     .Angle " & N(tilt) & ", " & N(0) & ", " & N(0)',
          '  L "     .MultipleObjects " & Q("False")', '  L "     .GroupObjects " & Q("False")', '  L "     .Repetitions " & Q("1")', '  L "     .MultipleSelection " & Q("False")', '  L "     .Transform " & Q("Shape") & ", " & Q("Rotate")', '  L "End With"',
          '  If i > 1 Then L "Solid.Add " & Q("Slot:1") & ", " & Q("Slot:" & CStr(i))', '  AddToHistory "slot " & CStr(i), H', "End Sub", ""]
    with open(path, "w", newline="\r\n") as f:
        f.write("\n".join(M))


def write_text(path: str, text: str) -> None:
    with open(path, "w", newline="\n") as f:
        f.write(text)


def write_csv(path: str, head: Sequence[str], rows) -> None:
    write_text(path, ",".join(head) + "\n" + "".join(",".join(f"{v:.6g}" for v in r) + "\n" for r in rows))


def export_all(base: str, a: sw.Antenna, fmin: float, fmax: float) -> List[str]:
    """All files.  Returns their names"""
    base = os.path.splitext(base)[0] if os.path.splitext(base)[1].lower() in (".txt", ".step", ".stl", ".bas", ".csv") else base; g, s = a.guide, a.slots; db = lambda v: 10 * math.log10(max(float(v), 1e-9)); out = []

    def add(end, write):
        write(base + end); out.append(base + end)
    add(".txt", lambda p: write_text(p, sw.slot_text(s))); add(".step", lambda p: write_step(p, g, s)); add(".stl", lambda p: write_stl(p, g, s)); add("_cst.bas", lambda p: write_cst_macro(p, g, s, fmin, fmax))
    if s and sw.C0 / a.freq < 2 * g.a:
        x = np.linspace(-90, 90, 721); add("_pattern.csv", lambda p: write_csv(p, ("angle_deg", "gain_dbi", "cross_polar_dbi"), [(q, db(c), db(d)) for q, c, d in zip(x, *a.pattern(x))]))
        f = [v for v in np.linspace(fmin, fmax, 201) if v > 1.01 * sw.C0 / 2 / g.a]; add("_match.csv", lambda p: write_csv(p, ("freq_ghz", "s11_db", "gain_ahead_dbi"), [(v, 2 * db(abs(a.excite(v)[0])), db(a.pattern([0.0], v)[0][0])) for v in f]))
    return out


def construct_in_cst(g: Guide, slots: Sequence[Slot], fmin: float, fmax: float, progress=None):
    """Opens a new project in CST Studio Suite (Windows) and builds the antenna"""
    steps = cst_steps(g, slots, fmin, fmax)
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
