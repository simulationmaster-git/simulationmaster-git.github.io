"""
cassegrain_antenna_export.py - files and CST model of a Cassegrain antenna.

    name.step            dish and subreflector as solids (STEP AP214, mm), with the exact paraboloid and hyperboloid
    name.stl             the same as triangles
    name_profile.csv     radius and height of both reflecting surfaces, for a template or for measuring
    name_profile.dxf     the same two curves as lines
    name_cst.bas         macro that builds the model in CST Studio Suite
    name_feed.ffs        pattern of the feed as a CST far-field source
    name_pattern.csv, name_sidelobes.csv   main beam and near sidelobes, and all sidelobe peaks with the ITU line

construct_in_cst() sends the model to CST on Windows directly (needs CST and pywin32).

!! The macro, the feed file and the direct link follow the CST documentation and the CST-MATLAB-API.  They have not been run in a CST installation.
"""
from __future__ import annotations

import math
import os
from typing import Dict, List, Sequence, Tuple

import numpy as np

import cassegrain_antenna as ca
from cassegrain_antenna import ETA, Cassegrain

COPPER = "Copper (annealed)"


# --------------------------------------------------------------------------- #
# shape
# --------------------------------------------------------------------------- #
def thickness(c: Cassegrain) -> Tuple[float, float]:
    """Sheet of the dish and rim of the subreflector: about 1/400 of the diameter, 2 to 20 mm"""
    q = lambda d: min((2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 15.0, 20.0), key=lambda t: abs(t - d / 400)); return q(c.D), q(4 * c.sub)


def hole(c: Cassegrain) -> float:
    """Diameter of the hole in the dish for the feed: a little more than the horn, in the shadow of the subreflector"""
    return float(f"{min(1.2 * c.horn, 0.9 * c.sub):.3g}")


def outline(c: Cassegrain, steps: int = 200) -> Dict[str, np.ndarray]:
    """Cross-sections (r, z) of the two bodies, counter-clockwise.  The dish has the same shape on its back, the subreflector is flat there"""
    t, s = thickness(c); r = np.linspace(hole(c) / 2, c.D / 2, steps + 1); z = c.dish_profile(r)[0]; q = np.linspace(0, c.sub / 2, steps // 2 + 1); y = c.sub_profile(q)[0]
    return {"dish": np.concatenate([np.stack([r, z - t], 1), np.stack([r, z], 1)[::-1]]), "subreflector": np.concatenate([np.stack([q, y], 1), [[c.sub / 2, y[-1] + s], [0, y[-1] + s]]])}


def solids(c: Cassegrain, sides: int = 120, steps: int = 40) -> Dict[str, np.ndarray]:
    """Triangles (n, 3, 3) of the two bodies"""
    out = {}; a = np.arange(sides + 1) % sides / sides * 2 * math.pi; cs, sn = np.cos(a), np.sin(a)
    for name, P in outline(c, steps).items():
        T = []; n = len(P)
        for i in range(n):
            (r0, z0), (r1, z1) = P[i], P[(i + 1) % n]; A, B = (np.stack([r * cs, r * sn, np.full(sides + 1, z)], 1) for r, z in ((r0, z0), (r1, z1)))
            if r0 > 0:
                T.append(np.stack([A[:-1], A[1:], B[1:] if r1 > 0 else B[:-1]], 1))
            if r1 > 0:
                T.append(np.stack([A[:-1], B[1:], B[:-1]], 1))
        out[name] = np.concatenate(T)
    return out


def write_stl(path: str, T: np.ndarray, text: str = "cassegrain antenna, mm") -> None:
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); n /= np.maximum(np.linalg.norm(n, axis=1), 1e-30)[:, None]; rec = np.zeros(len(T), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]); rec["n"], rec["v"] = n, T
    with open(path, "wb") as f:
        f.write(text.encode("ascii").ljust(80)); f.write(np.uint32(len(T)).tobytes()); f.write(rec.tobytes())


# --------------------------------------------------------------------------- #
# STEP
# --------------------------------------------------------------------------- #
class Step:
    """Writes bodies of revolution about the z axis.  Opens in CAD programs and in CST, HFSS and FEKO"""

    def __init__(self, name: str):
        self.lines: List[str] = []; self.name, self.items = name, []; self.shell: List[str] = []; add = self.add
        app = add("APPLICATION_CONTEXT('automotive design')"); add(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,{app})"); ctx = add(f"PRODUCT_CONTEXT('',{app},'mechanical')"); prod = add(f"PRODUCT('{name}','{name}','',({ctx}))"); add(f"PRODUCT_RELATED_PRODUCT_CATEGORY('part','',({prod}))")
        form = add(f"PRODUCT_DEFINITION_FORMATION('','',{prod})"); dc = add(f"PRODUCT_DEFINITION_CONTEXT('part definition',{app},'design')"); pd = add(f"PRODUCT_DEFINITION('design','',{form},{dc})"); self.shape = add(f"PRODUCT_DEFINITION_SHAPE('','',{pd})")
        mm = add("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))"); rad = add("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))"); sr = add("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())"); tol = add(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-5),{mm},'distance_accuracy_value','')")
        self.space = add(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT(({tol}))GLOBAL_UNIT_ASSIGNED_CONTEXT(({mm},{rad},{sr}))REPRESENTATION_CONTEXT('',''))")
        self.axis = add(f"AXIS1_PLACEMENT('',{self.point((0, 0, 0))},{self.way((0, 0, 1))})")

    def add(self, text: str) -> str:
        self.lines.append(f"#{len(self.lines) + 1}={text};"); return f"#{len(self.lines)}"

    @staticmethod
    def num(v) -> str:
        t = f"{float(v) + 0.0:.12g}"; t = "0" if t == "-0" else t; return t.replace("e", ".E") if "e" in t and "." not in t else t.replace("e", "E") if "." in t else t + "."

    def vec(self, v) -> str:
        return "(" + ",".join(self.num(round(float(q), 10)) for q in v) + ")"

    def point(self, p) -> str:
        return self.add(f"CARTESIAN_POINT('',{self.vec(p)})")

    def way(self, d) -> str:
        return self.add(f"DIRECTION('',{self.vec(d)})")

    def axes(self, z: float, n: float = 1) -> str:
        return self.add(f"AXIS2_PLACEMENT_3D('',{self.point((0, 0, z))},{self.way((0, 0, n))},{self.way((1, 0, 0))})")

    def solid(self, name: str, corners: Sequence[Tuple[float, float]], arcs: Dict[int, Tuple[Tuple[float, float], float]]) -> None:
        """Body with this outline (r, z), counter-clockwise.  arcs: for a side that is not straight the middle control point of its conic and the weight of it"""
        n = len(corners); vertex, ring = {}, {}
        for i, (r, z) in enumerate(corners):                                  # corners at x > 0 and x < 0, joined by two half circles
            for k in (0, 1) if r > 0 else (0,):
                p = self.point((r if k == 0 else -r, 0, z)); vertex[i, k] = (p, self.add(f"VERTEX_POINT('',{p})"))
            if r > 0:
                c = self.add(f"CIRCLE('',{self.axes(z)},{self.num(r)})"); ring[i] = [self.add(f"EDGE_CURVE('',{vertex[i, k][1]},{vertex[i, 1 - k][1]},{c},.T.)") for k in (0, 1)]
            else:
                vertex[i, 1] = vertex[i, 0]
        for i in range(n):
            j = (i + 1) % n; (r0, z0), (r1, z1) = corners[i], corners[j]
            if r0 == r1 == 0:                                                 # on the axis
                continue
            curve = []
            for k, s in ((0, 1), (1, -1)):
                if i in arcs:
                    (rm, zm), w = arcs[i]; pts = f"({vertex[i, k][0]},{self.point((s * rm, 0, zm))},{vertex[j, k][0]})"
                    curve.append(self.add(f"(BOUNDED_CURVE()B_SPLINE_CURVE(2,{pts},.UNSPECIFIED.,.F.,.F.)B_SPLINE_CURVE_WITH_KNOTS((3,3),(0.,1.),.UNSPECIFIED.)CURVE()GEOMETRIC_REPRESENTATION_ITEM()RATIONAL_B_SPLINE_CURVE((1.,{self.num(w)},1.))REPRESENTATION_ITEM(''))"))
                else:
                    d = np.array([s * (r1 - r0), 0, z1 - z0]); d /= np.linalg.norm(d); curve.append(self.add(f"LINE('',{vertex[i, k][0]},{self.add('VECTOR(' + chr(39) * 2 + ',' + self.way(d) + ',1.)')})"))
            if i in arcs:
                surface, same = self.add(f"SURFACE_OF_REVOLUTION('',{curve[0]},{self.axis})"), True              # its own normal, angle x curve, points away from a body that runs counter-clockwise
            elif z0 == z1:
                up = r1 < r0; surface, same = self.add(f"PLANE('',{self.axes(z0, 1 if up else -1)})"), True
            else:
                surface, same = self.add(f"CYLINDRICAL_SURFACE('',{self.axes(z0)},{self.num(r0)})"), z1 > z0
            if z0 == z1 and i not in arcs:                                    # flat ring or disc: whole circles
                hi, lo = (i, j) if r0 > r1 else (j, i); up = r1 < r0; loops = [[("+" if up else "-", ring[hi][k]) for k in ((0, 1) if up else (1, 0))]] + ([[("-" if up else "+", ring[lo][k]) for k in ((1, 0) if up else (0, 1))]] if corners[lo][0] > 0 else []); self._face(surface, loops, True); continue
            seam = [self.add(f"EDGE_CURVE('',{vertex[i, k][1]},{vertex[j, k][1]},{curve[k]},.T.)") for k in (0, 1)]
            for k in (0, 1):                                                  # half around: along the ring of corner i, up the far seam, back along the ring of corner j, down the near seam
                self._face(surface, [([("+", ring[i][k])] if r0 > 0 else []) + [("+", seam[1 - k])] + ([("-", ring[j][k])] if r1 > 0 else []) + [("-", seam[k])]], same)
        self.items.append(self.add(f"MANIFOLD_SOLID_BREP('{name}',{self.add('CLOSED_SHELL(' + chr(39) * 2 + ',(' + ','.join(self.shell) + '))')})")); self.shell = []

    def _face(self, surface: str, loops, same: bool) -> None:
        b = []
        for i, q in enumerate(loops):
            e = ",".join(self.add(f"ORIENTED_EDGE('',*,*,{v},{'.T.' if s == '+' else '.F.'})") for s, v in q); b.append(self.add(f"{'FACE_BOUND' if i else 'FACE_OUTER_BOUND'}('',{self.add('EDGE_LOOP(' + chr(39) * 2 + ',(' + e + '))')},.T.)"))
        self.shell.append(self.add(f"ADVANCED_FACE('',({','.join(b)}),{surface},{'.T.' if same else '.F.'})"))

    def write(self, path: str) -> None:
        rep = self.add(f"ADVANCED_BREP_SHAPE_REPRESENTATION('',({self.axes(0)},{','.join(self.items)}),{self.space})"); self.add(f"SHAPE_DEFINITION_REPRESENTATION({self.shape},{rep})")
        write_text(path, f"ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('{self.name}, millimetres'),'2;1');\nFILE_NAME('" + os.path.basename(path).replace("'", "") + "','2026-01-01T00:00:00',(''),(''),'cassegrain_antenna_tool.py','','');\nFILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n" + "\n".join(self.lines) + "\nENDSEC;\nEND-ISO-10303-21;\n")


def write_step(path: str, c: Cassegrain) -> None:
    s = Step("cassegrain antenna"); t, u = thickness(c); a, R, q = hole(c) / 2, c.D / 2, c.sub / 2; z = lambda r: r * r / 4 / c.F; m = lambda h: ((a + R) / 2, a * R / 4 / c.F + h)            # a parabola is a conic with the weight 1
    s.solid("dish", [(a, z(a) - t), (R, z(R) - t), (R, z(R)), (a, z(a))], {0: (m(-t), 1.0), 2: (m(0), 1.0)})
    top, slope = (float(v) for v in c.sub_profile(q)); w = math.cosh(math.asinh(q / math.sqrt(c.b2)) / 2); s.solid("subreflector", [(0.0, c.sub_z), (q, top), (q, top + u), (0.0, top + u)], {0: ((q - (top - c.sub_z) / slope, c.sub_z), w)}); s.write(path)


# --------------------------------------------------------------------------- #
# CST Studio Suite
# --------------------------------------------------------------------------- #
def _with(name: str, rows) -> str:
    return f"With {name}\n" + "".join(f"     .{r[0]}" + (" " + ", ".join(f'"{v + 0.0:.8g}"' if isinstance(v, float) else f'"{v}"' for v in r[1:]) if len(r) > 1 else "") + "\n" for r in rows) + "End With\n"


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


def cst_steps(c: Cassegrain, fmin: float, fmax: float) -> List[Tuple[str, str]]:
    """The model as (title, VBA text) for the history list: each body is its outline turned about the axis, with enough points to stay within 1/1000 of a wavelength"""
    sag = c.lam / 1000; steps = min(400, max(60, math.ceil(c.D / 2 / math.sqrt(16 * c.F * sag)))); steps += steps % 2; body = lambda name, P: _with("Rotate", [("Reset",), ("Name", name), ("Component", "antenna"), ("Material", COPPER), ("Mode", "Pointlist"), ("StartAngle", "0.0"), ("Angle", "360"), ("Height", "0.0"), ("RadiusRatio", "1.0"), ("NSteps", "0"),
                         ("Origin", "0.0", "0.0", "0.0"), ("Rvector", "1.0", "0.0", "0.0"), ("Zvector", "0.0", "0.0", "1.0"), ("Point", *map(float, P[0]))] + [("LineTo", *map(float, p)) for p in P[1:]] + [("Create",)])
    return setup_steps(fmin, fmax) + [(name, body(name, P)) for name, P in outline(c, steps).items()] + [("far field", _with("Monitor", [("Reset",), ("Name", f"farfield (f={c.freq:g})"), ("Domain", "Frequency"), ("FieldType", "Farfield"), ("Frequency", float(c.freq)), ("UseSubvolume", "False"), ("ExportFarfieldSource", "False"), ("Create",)]))]


def write_cst_macro(path: str, c: Cassegrain, fmin: float, fmax: float) -> None:
    """Macro for the VBA editor of CST (new, empty project).  Long steps are split, because a VBA procedure has a limited size"""
    q = lambda s: '"' + s.replace('"', '""') + '"'; M = ["' Cassegrain antenna, written by cassegrain_antenna_tool.py", "' Open a new, empty Microwave Studio project, then open this file in the VBA macro editor and run it.", f"' Then import the feed as a far-field source at 0, 0, {c.feed_z:.3f} mm. It looks along +z.", "Option Explicit", "Dim H As String", "", "Sub Main"]; subs: List[str] = []; k = 0
    for title, code in cst_steps(c, fmin, fmax):
        rows = code.strip().split("\n"); M.append('  H = ""')
        for i in range(0, len(rows), 150):
            k += 1; M.append(f"  Part{k}"); subs += [f"Sub Part{k}"] + [f"  L {q(r)}" for r in rows[i:i + 150]] + ["End Sub", ""]
        M.append(f"  AddToHistory {q(title)}, H")
    with open(path, "w", newline="\r\n") as f:
        f.write("\n".join(M + ["End Sub", ""] + subs + ["Sub L(s As String)", "  H = H & s & vbLf", "End Sub", ""]))


def write_ffs(path: str, c: Cassegrain, step: float = 1.0) -> None:
    """Pattern of the feed, cos(angle)^n, x-polarised, 1 W, as a far-field source file of CST (version 3.0)"""
    th, ph = np.arange(0, 180.01, step), np.arange(0, 360.01, 10.0); peak = math.sqrt(2 * ETA * 2 * (2 * c.n + 1) / 4 / math.pi); g = peak * np.maximum(np.cos(np.radians(th)), 0) ** c.n
    head = ["// CST Farfield Source File", "", "// Version:", "3.0", "", "// Data Type", "Farfield", "", "// #Frequencies", "1", "", "// Position", "0.000000e+00 0.000000e+00 0.000000e+00", "", "// zAxis", "0.000000e+00 0.000000e+00 1.000000e+00", "", "// xAxis", "1.000000e+00 0.000000e+00 0.000000e+00", "",
            "// Radiated/Accepted/Stimulated Power , Frequency", "1.000000e+00", "1.000000e+00", "1.000000e+00", f"{c.freq * 1e9:.6e}", "", "// >> Total #phi samples, total #theta samples", f"{len(ph)} {len(th)}", "", "// >> Phi, Theta, Re(E_Theta), Im(E_Theta), Re(E_Phi), Im(E_Phi):"]
    write_text(path, "\n".join(head + [f"{p:8.3f} {t:8.3f} {v * math.cos(math.radians(p)) + 0.0:15.6e} {0.0:15.6e} {-v * math.sin(math.radians(p)) + 0.0:15.6e} {0.0:15.6e}" for p in ph for t, v in zip(th, g)]) + "\n")


def construct_in_cst(c: Cassegrain, fmin: float, fmax: float, progress=None):
    """Opens a new project in CST Studio Suite (Windows) and builds the antenna"""
    steps = cst_steps(c, fmin, fmax)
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
    write_text(path, ",".join(head) + "\n" + "".join(",".join("" if v is None else f"{v:.7g}" for v in r) + "\n" for r in rows))


def write_dxf(path: str, lines: Sequence[np.ndarray]) -> None:
    """Open lines in the oldest and simplest form of DXF (R12), in mm"""
    out = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009", "9", "$INSUNITS", "70", "4", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for q in lines:
        out += ["0", "POLYLINE", "8", "PROFILE", "66", "1", "70", "0", "10", "0.0", "20", "0.0", "30", "0.0"]
        for a, b in q:
            out += ["0", "VERTEX", "8", "PROFILE", "10", f"{a:.5f}", "20", f"{b:.5f}", "30", "0.0"]
        out += ["0", "SEQEND", "8", "PROFILE"]
    write_text(path, "\n".join(out + ["0", "ENDSEC", "0", "EOF"]) + "\n")


def export_all(base: str, c: Cassegrain) -> List[str]:
    """All files.  Returns their names"""
    base = os.path.splitext(base)[0] if os.path.splitext(base)[1].lower() in (".step", ".stl", ".bas", ".csv", ".ffs", ".dxf") else base; os.makedirs(os.path.dirname(base) or ".", exist_ok=True); out = []; r, q = np.linspace(0, c.D / 2, 401), np.linspace(0, c.sub / 2, 401); z, y = c.dish_profile(r)[0], c.sub_profile(q)[0]

    def add(end, write):
        write(base + end); out.append(base + end)

    def pattern(p):
        t = np.linspace(0, min(12 * 57.3 / (c.D / c.lam), ca.WIDE), 1201); f = c._pattern(t); d = lambda v: 10 * np.log10(np.maximum(abs(v) ** 2, 1e-9)); write_csv(p, ("angle_deg", "copolar_dbi", "crosspolar_dbi"), zip(t, d(f[0]), d(f[1])))
    add(".step", lambda p: write_step(p, c)); add(".stl", lambda p: write_stl(p, np.concatenate(list(solids(c).values())))); add("_profile.csv", lambda p: write_csv(p, ("dish_radius_mm", "dish_height_mm", "subreflector_radius_mm", "subreflector_height_mm"), zip(r, z, q, y)))
    add("_profile.dxf", lambda p: write_dxf(p, [np.stack([r, z], 1), np.stack([q, y], 1)])); add("_cst.bas", lambda p: write_cst_macro(p, c, 0.95 * c.freq, 1.05 * c.freq)); add("_feed.ffs", lambda p: write_ffs(p, c))
    add("_pattern.csv", pattern); s = c.sidelobes(); add("_sidelobes.csv", lambda p: write_csv(p, ("angle_deg", "peak_dbi", "itu_line_dbi"), zip(s["angle"], s["gain"], s["line"]))); return out
