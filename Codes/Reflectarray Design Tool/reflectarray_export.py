"""
reflectarray_export.py - files of a finished design.

    name_elements.csv    position, wanted and achieved phase, size of every element
    name_pattern.csv     the two cuts through the beam
    name.dxf             artwork for the board maker (mm): layer METAL, layer BOARD
    name_top.gbr         the same as a Gerber file (RS-274X), name_outline.gbr: board outline
    name_cst.bas         VBA macro that builds the antenna in CST Studio Suite (board, ground plane, elements)
    name.json            all inputs, to continue later

construct_in_cst() sends the same model to CST on Windows directly (needs CST and pywin32).

!! The CST files and the direct link were written from the CST documentation.  They have not been run in a CST installation.
"""
from __future__ import annotations

import math
import os
from typing import List, Tuple

import numpy as np

from reflectarray import Reflectarray
from unit_cell import RATIO, outline

COPPER = "Copper (annealed)"


def _need_sizes(a: Reflectarray) -> None:
    if a.data is None or a.size is None:
        raise ValueError("load or calculate the element data first: without them the elements have no size")


def board(a: Reflectarray, margin: float = 0.0) -> np.ndarray:
    """Outline of the board (n, 2), counter-clockwise"""
    s = a.s
    if s.shape == "circle":
        t = np.linspace(0, 2 * np.pi, 180, endpoint=False); r = s.width_mm / 2 + margin
        r = max(r, float(np.hypot(np.abs(a.x) + s.cell_x_mm / 2, np.abs(a.y) + s.cell_y_mm / 2).max()) + margin)
        return r * np.stack([np.cos(t), np.sin(t)], 1)
    x, y = [max(w / 2, float(np.abs(q).max()) + p / 2) + margin for w, q, p in ((s.width_mm, a.x, s.cell_x_mm), (s.size_y, a.y, s.cell_y_mm))]
    return np.array([[-x, -y], [x, -y], [x, y], [-x, y]])


# --------------------------------------------------------------------------- #
# tables
# --------------------------------------------------------------------------- #
def write_elements(path: str, a: Reflectarray) -> None:
    _need_sizes(a)
    with open(path, "w") as f:
        f.write("number,x_mm,y_mm,size_mm,required_phase_deg,phase_deg,error_deg,reflection_db,incidence_deg\n")
        for i in range(len(a.x)):
            f.write(f"{i + 1},{a.x[i]:.4f},{a.y[i]:.4f},{a.size[i]:.4f},{a.required[i]:.3f},{a.achieved[i]:.3f},{a.error[i]:.3f},{20 * math.log10(max(abs(a.co[i]), 1e-9)):.3f},{a.inc_theta[i]:.2f}\n")


def write_pattern(path: str, a: Reflectarray) -> None:
    c = a.cuts()
    with open(path, "w") as f:
        f.write(f"# {a.s.freq_ghz:g} GHz. Cut 1: plane of the beam and the normal, angle = theta. Cut 2: across it, angle from the maximum at theta {c[0][3]:.2f} deg\n")
        f.write("angle_deg,cut1_co_dbi,cut1_cross_dbi,cut2_co_dbi,cut2_cross_dbi\n")
        for v in zip(c[0][0], c[0][1], c[0][2], c[1][1], c[1][2]):
            f.write(",".join(f"{q:.4f}" for q in v) + "\n")


# --------------------------------------------------------------------------- #
# artwork
# --------------------------------------------------------------------------- #
def _loops(a: Reflectarray) -> List[Tuple[int, List[np.ndarray]]]:
    r = a.s.ratio or RATIO[a.s.element]
    return [(i, [q + (a.x[i], a.y[i]) for q in outline(a.s.element, a.size[i], r)]) for i in range(len(a.x))]


def write_dxf(path: str, a: Reflectarray) -> None:
    """DXF R12 in mm.  Rings are two closed lines on the layer METAL: the metal is between them"""
    _need_sizes(a); o = []; g = lambda c, v: o.append(f"{c}\n{v}")
    P = board(a); x, y = np.abs(P).max(0)
    g(0, "SECTION"); g(2, "HEADER"); g(9, "$ACADVER"); g(1, "AC1009"); g(9, "$INSUNITS"); g(70, 4); g(9, "$MEASUREMENT"); g(70, 1)
    g(9, "$EXTMIN"); g(10, f"{-x:.4f}"); g(20, f"{-y:.4f}"); g(9, "$EXTMAX"); g(10, f"{x:.4f}"); g(20, f"{y:.4f}"); g(0, "ENDSEC")
    g(0, "SECTION"); g(2, "TABLES"); g(0, "TABLE"); g(2, "LAYER"); g(70, 2)
    for n, c in (("METAL", 1), ("BOARD", 7)):
        g(0, "LAYER"); g(2, n); g(70, 0); g(62, c); g(6, "CONTINUOUS")
    g(0, "ENDTAB"); g(0, "ENDSEC"); g(0, "SECTION"); g(2, "ENTITIES")

    def line(pts, layer):
        g(0, "POLYLINE"); g(8, layer); g(66, 1); g(10, "0.0"); g(20, "0.0"); g(30, "0.0"); g(70, 1)
        for p in pts:
            g(0, "VERTEX"); g(8, layer); g(10, f"{p[0]:.5f}"); g(20, f"{p[1]:.5f}"); g(30, "0.0")
        g(0, "SEQEND"); g(8, layer)
    if a.s.shape == "circle":
        g(0, "CIRCLE"); g(8, "BOARD"); g(10, "0.0"); g(20, "0.0"); g(30, "0.0"); g(40, f"{np.hypot(*P[0]):.5f}")
    else:
        line(P, "BOARD")
    for _, loops in _loops(a):
        for q in loops:
            line(q, "METAL")
    g(0, "ENDSEC"); g(0, "EOF")
    with open(path, "w") as f:
        f.write("\n".join(o) + "\n")


def _gerber(path: str, a: Reflectarray, regions, outline_pts=None) -> None:
    n = lambda v: f"{int(round(v * 1e6))}"
    with open(path, "w") as f:
        f.write("G04 reflectarray tool*\n%FSLAX46Y46*%\n%MOMM*%\n%LPD*%\n%ADD10C,0.100000*%\nG01*\n")
        clear = False
        for pts, hole in regions:
            if hole != clear:
                f.write("%LPC*%\n" if hole else "%LPD*%\n"); clear = hole
            f.write(f"G36*\nX{n(pts[0][0])}Y{n(pts[0][1])}D02*\n" + "".join(f"X{n(p[0])}Y{n(p[1])}D01*\n" for p in list(pts[1:]) + [pts[0]]) + "G37*\n")
        if outline_pts is not None:
            q = outline_pts; f.write(f"D10*\nX{n(q[0][0])}Y{n(q[0][1])}D02*\n" + "".join(f"X{n(p[0])}Y{n(p[1])}D01*\n" for p in list(q[1:]) + [q[0]]))
        f.write("M02*\n")


def write_gerber(path_top: str, path_outline: str, a: Reflectarray) -> None:
    _need_sizes(a); L = _loops(a); depth = max(len(q) for _, q in L)
    _gerber(path_top, a, [(q[k], k % 2 == 1) for k in range(depth) for _, q in L])             # all metal, then all holes, then what is inside them
    _gerber(path_outline, a, [], board(a))


# --------------------------------------------------------------------------- #
# CST Studio Suite
# --------------------------------------------------------------------------- #
def _brick(name, comp, mat, x, y, z) -> str:
    r = lambda k, v: f'     .{k} "{v[0]:.6g}", "{v[1]:.6g}"\n'
    return f'With Brick\n     .Reset\n     .Name "{name}"\n     .Component "{comp}"\n     .Material "{mat}"\n' + r("Xrange", x) + r("Yrange", y) + r("Zrange", z) + "     .Create\nEnd With\n"


def _cylinder(name, comp, mat, r, c, z, inner=0.0) -> str:
    return (f'With Cylinder\n     .Reset\n     .Name "{name}"\n     .Component "{comp}"\n     .Material "{mat}"\n     .OuterRadius "{r:.6g}"\n     .InnerRadius "{inner:.6g}"\n     .Axis "z"\n'
            f'     .Zrange "{z[0]:.6g}", "{z[1]:.6g}"\n     .Xcenter "{c[0]:.6g}"\n     .Ycenter "{c[1]:.6g}"\n     .Segments "0"\n     .Create\nEnd With\n')


def _material(name, eps, tan, f) -> str:
    return (f'With Material\n     .Reset\n     .Name "{name}"\n     .FrqType "all"\n     .Type "Normal"\n     .SetMaterialUnit "GHz", "mm"\n     .Epsilon "{eps:g}"\n     .Mue "1"\n'
            f'     .TanD "{tan:g}"\n     .TanDFreq "{f:g}"\n     .TanDGiven "{"True" if tan else "False"}"\n     .TanDModel "ConstTanD"\n     .Colour "0.7", "0.8", "0.6"\n     .Create\nEnd With\n')


def cst_steps(a: Reflectarray, per_step: int = 200) -> List[Tuple[str, str]]:
    """The model as (title, VBA text) for the history list of CST.  The metal lies between z = 0 and its thickness"""
    _need_sizes(a); s = a.s; t = s.copper_um / 1000 or 0.017; f = s.freq_ghz; B = board(a)
    out = [("units and frequency", 'With Units\n     .Geometry "mm"\n     .Frequency "GHz"\n     .Time "ns"\nEnd With\n' + f'Solver.FrequencyRange "{0.85 * f:.6g}", "{1.15 * f:.6g}"\n'),
           ("boundaries", 'With Boundary\n' + "".join(f'     .{q} "expanded open"\n' for q in ("Xmin", "Xmax", "Ymin", "Ymax", "Zmin", "Zmax")) + "End With\n"),
           ("materials", f'With Material\n     .Reset\n     .Name "{COPPER}"\n     .FrqType "all"\n     .Type "Lossy metal"\n     .SetMaterialUnit "GHz", "mm"\n     .Mue "1.0"\n     .Kappa "{s.sigma or 5.8e7:g}"\n     .Colour "1", "1", "0"\n     .Create\nEnd With\n'
            + _material("board", s.eps_r, s.tan_d, f) + (_material("foam", s.foam_eps, 0.0, f) if s.foam_mm > 0 else ""))]

    def plate(name, mat, z):
        if s.shape == "circle":
            return _cylinder(name, "board", mat, float(np.hypot(*B[0])), (0, 0), z)
        return _brick(name, "board", mat, (B[:, 0].min(), B[:, 0].max()), (B[:, 1].min(), B[:, 1].max()), z)
    z = -s.h_mm; code = plate("substrate", "board", (z, 0.0))
    if s.foam_mm > 0:
        code += plate("foam", "foam", (z - s.foam_mm, z)); z -= s.foam_mm
    out.append(("board and ground plane", code + plate("ground", COPPER, (z - t, z))))
    r = s.ratio or RATIO[s.element]; Z = (0.0, t); parts = []
    for i in range(len(a.x)):
        x, y, d, n = a.x[i], a.y[i], a.size[i], f"e{i + 1}"; h = d / 2; sq = lambda q, e: _brick(e, "elements", COPPER, (x - q, x + q), (y - q, y + q), Z)
        if s.element == "Square patch":
            c = sq(h, n)
        elif s.element == "Circular patch":
            c = _cylinder(n, "elements", COPPER, h, (x, y), Z)
        elif s.element == "Cross dipole":
            w = r * d / 2
            c = _brick(n, "elements", COPPER, (x - w, x + w), (y - h, y + h), Z) + _brick(n + "b", "elements", COPPER, (x - h, x + h), (y - w, y + w), Z) + f'Solid.Add "elements:{n}", "elements:{n}b"\n'
        else:
            w = r * d; c = sq(h, n) + sq(h - w, n + "h") + f'Solid.Subtract "elements:{n}", "elements:{n}h"\n'
            if s.element == "Ring and patch":
                c += sq(h - 2 * w, n + "p")
        parts.append(c)
    for i in range(0, len(parts), per_step):
        out.append((f"elements {i + 1} to {min(i + per_step, len(parts))}", "".join(parts[i:i + per_step])))
    return out


def write_cst_macro(path: str, a: Reflectarray) -> None:
    """Macro for the VBA editor of CST (new, empty project).  Every element is one short line; the macro turns them into history steps"""
    steps = cst_steps(a, 10 ** 9); q = lambda s: '"' + s.replace('"', '""') + '"'; s = a.s; t = s.copper_um / 1000 or 0.017; r = s.ratio or RATIO[s.element]
    L = ["' Reflectarray, written by reflectarray_tool.py", "' Open a new, empty Microwave Studio project, then open this file in the VBA macro editor and run it.", "Option Explicit", "Dim H As String, First As Long, Last As Long", ""]
    L += ["Sub Main"]
    for i, (title, code) in enumerate(steps[:-1]):
        L.append(f"  Step{i + 1}")
    n = len(a.x); block = 400; blocks = range(0, n, block)
    L += [f"  Elements{i // block + 1}" for i in blocks] + ["  Flush", "End Sub", ""]
    for i, (title, code) in enumerate(steps[:-1]):
        L += [f"Sub Step{i + 1}", "  Dim s As String", '  s = ""'] + [f"  s = s & {q(l)} & vbLf" for l in code.strip().split("\n")] + [f"  AddToHistory {q(title)}, s", "End Sub", ""]
    L += ["Sub Flush", "  If H <> \"\" Then AddToHistory \"elements \" & CStr(First) & \" to \" & CStr(Last), H", "  H = \"\"", "End Sub", "",
          "Function N(v As Double) As String", "  N = Chr(34) & Replace(Trim(Str(v)), \",\", \".\") & Chr(34)", "End Function", "",
          "Sub Bar(nm As String, x As Double, y As Double, a As Double, b As Double)",
          "  H = H & \"With Brick\" & vbLf & \".Reset\" & vbLf & \".Name \" & Chr(34) & nm & Chr(34) & vbLf & \".Component \" & Chr(34) & \"elements\" & Chr(34) & vbLf",
          f"  H = H & \".Material \" & Chr(34) & \"{COPPER}\" & Chr(34) & vbLf & \".Xrange \" & N(x - a) & \", \" & N(x + a) & vbLf & \".Yrange \" & N(y - b) & \", \" & N(y + b) & vbLf",
          f"  H = H & \".Zrange \" & N(0) & \", \" & N({t:g}) & vbLf & \".Create\" & vbLf & \"End With\" & vbLf", "End Sub", "",
          "Sub Two(cmd As String, a As String, b As String)", "  H = H & \"Solid.\" & cmd & \" \" & Chr(34) & \"elements:\" & a & Chr(34) & \", \" & Chr(34) & \"elements:\" & b & Chr(34) & vbLf", "End Sub", "",
          "' one element: number, position, size (mm)", "Sub E(i As Long, x As Double, y As Double, d As Double)", "  Dim nm As String, w As Double", "  nm = \"e\" & CStr(i)", "  If H = \"\" Then First = i", "  Last = i"]
    if s.element == "Square patch":
        L += ["  Bar nm, x, y, d / 2, d / 2"]
    elif s.element == "Circular patch":
        L += ["  H = H & \"With Cylinder\" & vbLf & \".Reset\" & vbLf & \".Name \" & Chr(34) & nm & Chr(34) & vbLf & \".Component \" & Chr(34) & \"elements\" & Chr(34) & vbLf",
              f"  H = H & \".Material \" & Chr(34) & \"{COPPER}\" & Chr(34) & vbLf & \".OuterRadius \" & N(d / 2) & vbLf & \".InnerRadius \" & N(0) & vbLf & \".Axis \" & Chr(34) & \"z\" & Chr(34) & vbLf",
              f"  H = H & \".Zrange \" & N(0) & \", \" & N({t:g}) & vbLf & \".Xcenter \" & N(x) & vbLf & \".Ycenter \" & N(y) & vbLf & \".Segments \" & N(0) & vbLf & \".Create\" & vbLf & \"End With\" & vbLf"]
    elif s.element == "Cross dipole":
        L += [f"  w = {r:g} * d", "  Bar nm, x, y, w / 2, d / 2", "  Bar nm & \"b\", x, y, d / 2, w / 2", "  Two \"Add\", nm, nm & \"b\""]
    else:
        L += [f"  w = {r:g} * d", "  Bar nm, x, y, d / 2, d / 2", "  Bar nm & \"h\", x, y, d / 2 - w, d / 2 - w", "  Two \"Subtract\", nm, nm & \"h\""]
        if s.element == "Ring and patch":
            L += ["  Bar nm & \"p\", x, y, d / 2 - 2 * w, d / 2 - 2 * w"]
    L += ["  If i Mod 200 = 0 Then Flush", "End Sub", ""]
    for i in blocks:
        L += [f"Sub Elements{i // block + 1}"] + [f"  E {j + 1}, {a.x[j]:.5g}, {a.y[j]:.5g}, {a.size[j]:.5g}" for j in range(i, min(i + block, n))] + ["End Sub", ""]
    with open(path, "w", newline="\r\n") as f:
        f.write("\n".join(L))


def construct_in_cst(a: Reflectarray, progress=None):
    """Opens a new project in CST Studio Suite (Windows) and builds the antenna"""
    steps = cst_steps(a)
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


def export_all(prefix: str, a: Reflectarray) -> List[str]:
    """Writes all files; returns their paths"""
    p = os.path.splitext(prefix)[0]; out = [p + e for e in ("_elements.csv", "_pattern.csv", ".dxf", "_top.gbr", "_outline.gbr", "_cst.bas", ".json")]
    _need_sizes(a)
    write_elements(out[0], a); write_pattern(out[1], a); write_dxf(out[2], a); write_gerber(out[3], out[4], a); write_cst_macro(out[5], a); a.s.save(out[6])
    return out
