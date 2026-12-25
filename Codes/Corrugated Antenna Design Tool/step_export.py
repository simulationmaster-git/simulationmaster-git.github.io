"""
step_export.py - STEP (ISO 10303-21, AP214) export of shaped reflectors without a CAD library.

Every reflector becomes one bicubic B-spline surface z(x, y), trimmed by its rim: an exact CAD face, not triangles.  The surface is
interpolated on a square grid that is refined until it agrees with the design to `tol_mm` everywhere inside the rim; outside the
rim (needed only to carry the trimming curve) it is continued smoothly.  All reflectors of an antenna go into one file in the antenna's
coordinates: z = beam axis, vertex of the unshaped main reflector at the origin, millimetres.
"""
from __future__ import annotations

import time
from typing import List, Tuple

import numpy as np
from scipy.interpolate import make_interp_spline


# --------------------------------------------------------------------------- #
# geometry
# --------------------------------------------------------------------------- #
def _extended_z(s, x, y):
    """Height (m) of surface s; outside the rim the second-order Taylor continuation along the radius."""
    x, y = np.ravel(x).astype(float), np.ravel(y).astype(float)
    dx, dy = x - s.rim.x0, y - s.rim.y0
    r, ph = np.hypot(dx, dy), np.arctan2(dy, dx)
    R = s.rim.radius(ph)
    d = np.maximum(r - R, 0.0)
    q = np.where(d > 0, R / np.maximum(r, 1e-30), 1.0)
    xs, ys = s.rim.x0 + q * dx, s.rim.y0 + q * dy
    B = s.basis.eval(xs, ys, second=True)
    z, (gx, gy) = s.surface0(xs, ys)
    hxx, hxy, hyy = s.base_hess(xs, ys)
    c, sn = np.cos(ph), np.sin(ph)
    zr = (gx + B[1] @ s.coef) * c + (gy + B[2] @ s.coef) * sn
    zrr = (hxx + B[3] @ s.coef) * c * c + 2 * (hxy + B[4] @ s.coef) * c * sn + (hyy + B[5] @ s.coef) * sn * sn
    return z + B[0] @ s.coef + zr * d + 0.5 * zrr * d * d


def fit_surface(s, tol_mm: float = 0.002, n_max: int = 240):
    """(knots, x control values, y control values, z control net [i, j], largest error inside the rim), all in mm"""
    a = 1.02 * s.rim.r_max
    x, y = s.check_points(40, 120)
    want = s.z(x, y) * 1e3
    n = 24
    while True:
        gx, gy = s.rim.x0 + a * np.linspace(-1, 1, n), s.rim.y0 + a * np.linspace(-1, 1, n)
        X, Y = np.meshgrid(gx, gy, indexing="ij")
        Z = _extended_z(s, X, Y).reshape(X.shape) * 1e3
        u = np.linspace(0.0, 1.0, n)
        sx = make_interp_spline(u, Z, k=3, axis=0)
        net = make_interp_spline(u, sx.c.T, k=3, axis=0).c.T                  # [i (x), j (y)]
        t = sx.t
        U, V = (x - gx[0]) / (gx[-1] - gx[0]), (y - gy[0]) / (gy[-1] - gy[0])
        err = float(np.abs(_eval(t, net, U, V) - want).max())
        if err <= tol_mm or n >= n_max:
            break
        n = min(n_max, int(1.4 * n) + 1)
    grev = np.array([t[i + 1:i + 4].mean() for i in range(n)])             # x and y are linear in the parameters
    return t, (gx[0] + grev * (gx[-1] - gx[0])) * 1e3, (gy[0] + grev * (gy[-1] - gy[0])) * 1e3, net, err


def _eval(t, net, U, V):
    from scipy.interpolate import BSpline
    Bu, Bv = (BSpline.design_matrix(np.clip(q, 0, 1), t, 3).toarray() for q in (U, V))
    return np.einsum("pi,ij,pj->p", Bu, net, Bv, optimize=True)


def rim_edges(s, tol_mm: float = 0.002) -> List[Tuple[np.ndarray, np.ndarray, float]]:
    """[(knots, control points (n, 3) in mm, largest error)]: edges between the corners of the rim, or four edges of a smooth rim"""
    cor = s.rim._corners()
    ends = np.linspace(0, 2 * np.pi, 5) if cor is None else np.append(cor, cor[0] + 2 * np.pi)
    out = []

    def pts(ph):
        R = s.rim.radius(ph)
        x, y = s.rim.x0 + R * np.cos(ph), s.rim.y0 + R * np.sin(ph)
        return np.stack([x, y, s.z(x, y)], 1) * 1e3
    for a, b in zip(ends[:-1], ends[1:]):
        if b - a < 1e-9:
            continue
        eps = 1e-9 * (b - a)                                             # stay on this side of a corner
        f = lambda u: pts(a + eps + (b - a - 2 * eps) * np.asarray(u))
        n, w = 12, np.linspace(0, 1, 501)
        while True:
            u = np.linspace(0, 1, n)
            c = make_interp_spline(u, f(u), k=3, axis=0)
            err = float(np.linalg.norm(c(w) - f(w), axis=1).max())
            if err <= tol_mm or n >= 400:
                break
            n = int(1.5 * n)
        out.append((c.t, c.c.copy(), err))
    for i in range(len(out)):                                            # identical end points of neighbouring edges
        j = (i + 1) % len(out)
        p = 0.5 * (out[i][1][-1] + out[j][1][0])
        out[i][1][-1] = p; out[j][1][0] = p
    return out


# --------------------------------------------------------------------------- #
# STEP file
# --------------------------------------------------------------------------- #
class _Writer:
    def __init__(self):
        self.lines, self.n = [], 0

    def add(self, text):
        self.n += 1
        self.lines.append(f"#{self.n}={text};")
        return f"#{self.n}"


def _r(v):
    s = f"{float(v):.9G}"
    if "E" in s:
        m, e = s.split("E")
        return (m if "." in m else m + ".") + "E" + str(int(e))
    return s if "." in s else s + "."


def _knots(t):
    v, m = np.unique(np.round(t, 14), return_counts=True)
    return "(" + ",".join(str(int(q)) for q in m) + ")", "(" + ",".join(_r(q) for q in v) + ")"


def write_step(path: str, surfaces, name: str = "shaped reflector", tol_mm: float = 0.002) -> dict:
    """surfaces: [(name, surface)] as from refl.surfaces().  Returns {name: largest deviation from the design in mm}."""
    w = _Writer()
    pt = lambda p: w.add("CARTESIAN_POINT('',(" + ",".join(_r(v) for v in p) + "))")
    dr = lambda p: w.add("DIRECTION('',(" + ",".join(_r(v) for v in p) + "))")
    app = w.add("APPLICATION_CONTEXT('core data for automotive mechanical design processes')")
    w.add(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,{app})")
    pc = w.add(f"PRODUCT_CONTEXT('',{app},'mechanical')")
    prod = w.add(f"PRODUCT('{name}','{name}','',({pc}))")
    w.add(f"PRODUCT_RELATED_PRODUCT_CATEGORY('part','',({prod}))")
    form = w.add(f"PRODUCT_DEFINITION_FORMATION('','',{prod})")
    pdc = w.add(f"PRODUCT_DEFINITION_CONTEXT('part definition',{app},'design')")
    pdef = w.add(f"PRODUCT_DEFINITION('design','',{form},{pdc})")
    shape = w.add(f"PRODUCT_DEFINITION_SHAPE('','',{pdef})")
    mm = w.add("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
    rad = w.add("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    sr = w.add("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    models, report = [], {}
    fits = []
    for nm, s in surfaces:
        fits.append((nm, s, fit_surface(s, tol_mm), rim_edges(s, tol_mm)))
    worst = max(max(f[4], *(e[2] for e in ed)) for _, _, f, ed in fits)
    unc = w.add(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE({_r(max(3 * worst, 1e-3))}),{mm},'distance_accuracy_value','maximum gap')")
    ctx = w.add(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT(({unc}))"
                f"GLOBAL_UNIT_ASSIGNED_CONTEXT(({mm},{rad},{sr}))REPRESENTATION_CONTEXT('',''))")
    axis = w.add(f"AXIS2_PLACEMENT_3D('',{pt((0, 0, 0))},{dr((0, 0, 1))},{dr((1, 0, 0))})")
    for nm, s, (t, cx, cy, net, err), edges in fits:
        rows = []
        for i in range(len(cx)):
            rows.append("(" + ",".join(pt((cx[i], cy[j], net[i, j])) for j in range(len(cy))) + ")")
        m, k = _knots(t)
        surf = w.add(f"B_SPLINE_SURFACE_WITH_KNOTS('{nm}',3,3,({','.join(rows)}),.UNSPECIFIED.,.F.,.F.,.F.,{m},{m},{k},{k},.UNSPECIFIED.)")
        vert = [w.add(f"VERTEX_POINT('',{pt(c[0])})") for _, c, _ in edges]
        orient = []
        for i, (te, c, _) in enumerate(edges):
            m, k = _knots(te)
            cur = w.add(f"B_SPLINE_CURVE_WITH_KNOTS('',3,({','.join(pt(p) for p in c)}),.UNSPECIFIED.,.F.,.F.,{m},{k},.UNSPECIFIED.)")
            ed = w.add(f"EDGE_CURVE('',{vert[i]},{vert[(i + 1) % len(vert)]},{cur},.T.)")
            orient.append(w.add(f"ORIENTED_EDGE('',*,*,{ed},.T.)"))
        loop = w.add(f"EDGE_LOOP('',({','.join(orient)}))")
        bound = w.add(f"FACE_OUTER_BOUND('',{loop},.T.)")
        face = w.add(f"ADVANCED_FACE('{nm}',({bound}),{surf},.T.)")
        shell = w.add(f"OPEN_SHELL('{nm}',({face}))")
        models.append(w.add(f"SHELL_BASED_SURFACE_MODEL('{nm}',({shell}))"))
        report[nm] = max(err, max(e[2] for e in edges))
    rep = w.add(f"MANIFOLD_SURFACE_SHAPE_REPRESENTATION('{name}',({','.join([axis] + models)}),{ctx})")
    w.add(f"SHAPE_DEFINITION_REPRESENTATION({shape},{rep})")
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
    with open(path, "w", encoding="ascii") as fh:
        fh.write("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('" + name + "'),'2;1');\n"
                 f"FILE_NAME('{name}','{stamp}',(''),(''),'step_export.py','antenna design tool','');\n"
                 "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n")
        fh.write("\n".join(w.lines))
        fh.write("\nENDSEC;\nEND-ISO-10303-21;\n")
    return report
