"""
Two-reflector systems: Cassegrain (hyperboloid subreflector) and ring-focus (Gregorian) antennas.

Cassegrain geometry (rotationally symmetric) [1, 4, 5, 16]:
  * main reflector: paraboloid z = rho^2/(4F), vertex at the origin, diameter D, F = (f/D) D
  * subreflector: convex hyperboloid (eccentricity e > 1) with foci F1 = (0,0,F) (the paraboloid
    focus) and F2 = F1 - 2c along the axis; 2c = (foci distance relative to F) * F.  The
    equivalent-paraboloid focal length is M F with M = (e+1)/(e-1) [1, 5, 14]
  * feed at F2 pointing along +z, i.e. at the subreflector.  The subreflector rim is the point
    where the ray from F1 to the main-reflector rim meets the hyperboloid, so the whole main
    reflector is illuminated.

Analyses ("cases"):
  main      main reflector field only: PO currents on the subreflector from the feed, PO currents on
            the main reflector from the subreflector currents (fields = near field of PO currents)
  spill     + direct feed field + subreflector field
  hole      + blockage by a central hole in the main reflector (null-field assumption)
  accurate  + blockage by accurate analysis: subreflector currents induced by the main reflector
            field, added to the far field (PO, 1 iteration)
  iter      + further PO iterations between the two reflectors until the field is stable
  go        main reflector illuminated by the geometrical-optics field of the subreflector
            (reflected rays only; diffraction from the subreflector edge [18, 19] is not included)
  mom       rigorous BoR-MoM of both bodies, with the feed excitation

Ring-focus (Gregorian) antennas use the same engine with RingFocusParams.  The 'hole' case does not
apply to them (the main reflector already has its hole); 'go' uses a meridian-plane ray trace.

Uses the PO and MoM machinery of po_reflector.py and mom_reflector.py.

References (numbering as in README.md):
  [1] C. A. Balanis, Antenna Theory: Analysis and Design, 4th ed., Wiley, 2016.
  [4] W. V. T. Rusch and P. D. Potter, Analysis of Reflector Antennas, Academic Press, 1970.
  [5] A. W. Love (ed.), Reflector Antennas, IEEE Press, 1978.
  [14] P.-S. Kildal, "Factorization of the feed efficiency of paraboloids and Cassegrain antennas," IEEE Trans. Antennas Propag., vol. AP-33, no. 8, pp. 903-908, 1985.
  [16] C. Granet, "Designing axially symmetric Cassegrain or Gregorian dual-reflector antennas from combinations of prescribed geometric parameters," IEEE Antennas Propag. Mag., vol. 40, no. 2, pp. 76-82, 1998.
  [18] J. B. Keller, "Geometrical theory of diffraction," J. Opt. Soc. Am., vol. 52, no. 2, pp. 116-130, 1962.
  [19] R. G. Kouyoumjian and P. H. Pathak, "A uniform geometrical theory of diffraction for an edge in a perfectly conducting surface," Proc. IEEE, vol. 62, no. 11, pp. 1448-1461, 1974.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Dict, Optional, Tuple

import numpy as np

import mom_reflector as M
from po_reflector import (C0, ZETA0, Currents, Geometry, ReflectorParams, Result, directions,
                          make_grid, po_far_field, summarize_cut)

CASES = ("main", "spill", "hole", "accurate", "iter", "go", "mom")


@dataclass
class DualParams(ReflectorParams):
    freq_ghz: float = 29.9792458              # lambda = 0.01 m
    ecc: float = 3.0                          # subreflector eccentricity (> 1: hyperboloid)
    foci_rel: float = 0.6                     # distance between subreflector foci / main focal length
    po_iterations: int = 5
    theta_start_deg: float = 0.0
    theta_stop_deg: float = 45.0
    n_points: int = 451
    cases: Tuple[str, ...] = CASES
    n_test_points: int = 21


class DualGeometry(Geometry):
    """Geometry + feed of the Cassegrain system (reuses the feed model of `Geometry`)."""

    def __init__(self, p: DualParams):
        if p.ecc <= 1:
            raise ValueError("Eccentricity must be > 1 (Cassegrain / hyperboloid subreflector)")
        self.p = p
        self.lam = C0 / (p.freq_ghz * 1e9)
        self.k = 2 * np.pi / self.lam
        self.D = p.diameter_cm / 100.0
        self.R = self.D / 2
        self.F = p.f_over_d * self.D
        self.x0 = 0.0
        self.c = 0.5 * p.foci_rel * self.F
        self.e = p.ecc
        self.a = self.c / self.e
        self.b2 = self.c ** 2 - self.a ** 2
        self.zc = self.F - self.c                              # hyperboloid centre
        self.F1 = np.array([0.0, 0.0, self.F])                 # paraboloid focus (virtual source)
        self.focus = np.array([0.0, 0.0, self.F - 2 * self.c])  # F2 = feed phase centre
        # subreflector rim: the ray from F1 to the main-reflector rim meets the hyperboloid
        z_rim = self.R ** 2 / (4 * self.F)
        self.phi1_rim = float(np.arctan2(self.R, self.F - z_rim))
        r1 = self.b2 / (self.a + self.c * np.cos(self.phi1_rim))
        self.sub_R = float(r1 * np.sin(self.phi1_rim))
        z_p = self.F - r1 * np.cos(self.phi1_rim)
        self.half_angle = float(np.arctan2(self.sub_R, z_p - self.focus[2]))   # seen from the feed
        if not (0 < self.half_angle < np.pi / 2) or self.sub_R <= 0:
            raise ValueError("Inconsistent dual-reflector geometry")
        # feed frame: axis +z, x-polarised
        self.zf = np.array([0.0, 0.0, 1.0])
        self.xf = np.array([1.0, 0.0, 0.0])
        self.yf = np.array([0.0, 1.0, 0.0])
        self.taper_angle = np.radians(p.taper_angle_deg) if p.taper_angle_deg > 0 else self.half_angle
        self.q = (-p.taper_db / (20 * np.log10(np.cos(self.taper_angle)))
                  if p.feed_type == "Cosine-q" else None)
        self._normalise_feed()

    def sub_profile(self, rho):
        s = np.sqrt(1 + np.asarray(rho) ** 2 / self.b2)
        return self.zc + self.a * s, self.a * np.asarray(rho) / (self.b2 * s)   # z, dz/drho

    main_inner = 0.0                                        # radius of a central hole in the main reflector

    def main_profile(self, rho):
        rho = np.asarray(rho)
        return rho * rho / (4 * self.F), rho / (2 * self.F)

    def main_curve(self, n=4001):
        r = np.linspace(0, self.R, n)
        return r, self.main_profile(r)[0]

    def sub_curve(self, n=4001):
        r = np.linspace(0, self.sub_R, n)
        return r, self.sub_profile(r)[0]

    @property
    def magnification(self):
        return (self.e + 1) / (self.e - 1)


# --------------------------------------------------------------------------- #
# surfaces, currents, near fields
# --------------------------------------------------------------------------- #
class Surface:
    """PO integration surface: 'main' paraboloid (normal towards the subreflector) or 'sub' hyperboloid
    (normal towards the feed / main reflector)."""

    def __init__(self, g, kind: str, a_hole: float = 0.0):
        self.g, self.kind = g, kind
        self.R = g.R if kind == "main" else g.sub_R
        self.a = max(a_hole, g.main_inner) if kind == "main" else 0.0

    def height(self, r):
        return self.g.main_profile(r) if self.kind == "main" else self.g.sub_profile(r)

    def sample(self, n_rho, n_phi, thinning):
        rr, ph, w = make_grid(n_rho, n_phi, self.R, thinning, self.a)
        z, gr = self.height(rr)
        Nm = np.sqrt(1 + gr ** 2)
        c, s = np.cos(ph), np.sin(ph)
        n = np.stack([-gr * c, -gr * s, np.ones_like(rr)], axis=1) / Nm[:, None]
        if self.kind == "sub":
            n = -n
        return np.stack([rr * c, rr * s, z], axis=1), n, w * Nm


def surface_currents(surf: Surface, n_rho, n_phi, thinning, H_fn: Callable) -> Currents:
    pts, n, w = surf.sample(n_rho, n_phi, thinning)
    J = 2 * np.cross(n, H_fn(pts))                                  # J = 2 n x H [1, 2]
    return Currents(pts, J * w[:, None], 0.0)


def feed_H(g: DualGeometry) -> Callable:
    def H(pts):
        rv = pts - g.focus
        d = np.linalg.norm(rv, axis=1)
        rhat = rv / d[:, None]
        E = g.feed_vector(rhat) * (np.exp(-1j * g.k * d) / d)[:, None]
        return np.cross(rhat, E) / ZETA0
    return H


def near_H(cur: Currents, k: float, pts: np.ndarray, max_block: float = 3e6) -> np.ndarray:
    """Magnetic field of electric surface currents (Stratton-Chu [17]), chunked over observation points."""
    sx, sy, sz = cur.pts.T
    Jx, Jy, Jz = cur.Jw.T
    out = np.empty((len(pts), 3), dtype=complex)
    step = max(1, int(max_block // len(sx)))
    for i in range(0, len(pts), step):
        P = pts[i:i + step]
        Rx, Ry, Rz = P[:, 0:1] - sx, P[:, 1:2] - sy, P[:, 2:3] - sz
        R = np.sqrt(Rx * Rx + Ry * Ry + Rz * Rz)
        coef = (1 + 1j * k * R) * np.exp(-1j * k * R) / R ** 3
        out[i:i + step, 0] = (coef * Rz) @ Jy - (coef * Ry) @ Jz
        out[i:i + step, 1] = (coef * Rx) @ Jz - (coef * Rz) @ Jx
        out[i:i + step, 2] = (coef * Ry) @ Jx - (coef * Rx) @ Jy
    return out / (4 * np.pi)


def go_H(g: DualGeometry) -> Callable:
    """Geometrical-optics field of the subreflector at points of the main reflector: the feed's
    spherical wave from F2 reflects into a spherical wave from F1 (hyperboloid property)."""
    def H(pts):
        d = pts - g.F1
        dist = np.linalg.norm(d, axis=1)
        u = d / dist[:, None]
        r1 = g.b2 / (g.a + g.c * np.clip(-u[:, 2], -1, 1))        # |F1 P| along the ray
        P = g.F1 + r1[:, None] * u
        rf = P - g.focus
        r = np.linalg.norm(rf, axis=1)
        Ei = g.feed_vector(rf / r[:, None]) * (np.exp(-1j * g.k * r) / r)[:, None]
        rho = np.hypot(P[:, 0], P[:, 1])
        rs = np.maximum(rho, 1e-12)
        _, gr = g.sub_profile(rho)
        n = np.stack([gr * P[:, 0] / rs, gr * P[:, 1] / rs, -np.ones_like(rho)], 1) / np.sqrt(1 + gr ** 2)[:, None]
        Er = -Ei + 2 * np.sum(Ei * n, axis=1)[:, None] * n         # PEC reflection
        Eq = Er * (r1 / dist * np.exp(-1j * g.k * (dist - r1)))[:, None]
        Hq = np.cross(u, Eq) / ZETA0
        Hq[rho > g.sub_R] = 0.0                                    # no reflected rays beyond the rim
        return Hq
    return H


# --------------------------------------------------------------------------- #
# adaptive grid refinement for an arbitrary field function
# --------------------------------------------------------------------------- #
def auto_converge_generic(field_fn: Callable, acc_db: float, say: Callable, label: str, max_po: int = 600):
    tol = 10 ** (acc_db / 20)
    err = lambda a, b: np.max(np.abs(a - b)) / max(np.max(np.abs(b)), 1e-300)

    def search(which):
        f = lambda n: field_fn(n if which == "n_rho" else 10, n if which == "n_phi" else 10)
        n, lo = 10, None
        En = f(n)
        while True:
            E2 = f(2 * n)
            say(f"convergence {label} {which}: {n} vs {2 * n}")
            if err(En, E2) < tol or 2 * n >= max_po:
                ref, hi = E2, n
                break
            lo, n, En = n, 2 * n, E2
        if lo is None:
            return 10
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if err(f(mid), ref) < tol:
                hi = mid
            else:
                lo = mid
        return hi

    return search("n_rho"), search("n_phi")


# --------------------------------------------------------------------------- #
# ring focus (Gregorian) antenna
# --------------------------------------------------------------------------- #
@dataclass
class RingFocusParams(DualParams):
    diameter_cm: float = 40.0                 # outer diameter D of the main reflector
    f_over_d: float = 0.3                     # focal length f of the main parabola section / D
    sub_diameter_cm: float = 5.0              # d: subreflector diameter (= diameter of the hole in the main)
    sub_half_angle_deg: float = 30.0          # v: half-angle subtended by the subreflector at the feed
    theta_stop_deg: float = 20.0
    n_points: int = 401
    cases: Tuple[str, ...] = ("main", "spill", "accurate", "iter", "mom")


class RingFocusGeometry(Geometry):
    """Ring-focus Gregorian antenna.  The main reflector is a section of a parabola (focal length f) whose
    focus is a ring of radius r, the radius of the central hole; the subreflector is a surface of
    revolution of an ellipse arc with foci at the feed P5 and at the ring focus P6, ending in a sharp tip
    on the axis.  Inputs: outer diameter D, focal length f, subreflector diameter d = 2r and the
    half-angle v subtended by the subreflector at the feed.

    Design conditions: the subreflector-rim ray (feed -> P4) is reflected parallel to the axis through the
    ring focus onto the hole edge P1, the centre ray (feed -> tip P3) is reflected through P6 onto the
    main rim P2, and P3, P4 lie on the ellipse with foci P5, P6.  The closed-form coordinates P1..P6 used
    below satisfy these conditions (verified numerically in validate_ring.py).  Valid ordering of the
    points: feed < ring focus < tip <= subreflector rim along the axis."""

    main_inner_attr = None

    def __init__(self, p: RingFocusParams):
        self.p = p
        self.lam = C0 / (p.freq_ghz * 1e9)
        self.k = 2 * np.pi / self.lam
        self.D = p.diameter_cm / 100.0
        self.R = self.D / 2
        self.F = p.f_over_d * self.D                      # focal length f of the parabola section
        r = p.sub_diameter_cm / 200.0
        v = np.radians(p.sub_half_angle_deg)
        if not (0 < v < np.pi / 2) or r <= 0 or r >= self.R:
            raise ValueError("Need 0 < sub half-angle < 90 deg and 0 < sub diameter < main diameter")
        Rm = self.R - r
        zm = Rm ** 2 / (4 * self.F)
        f = self.F
        z1 = (r / np.tan(v / 2) - 2 * f * r / Rm) / 2 - f
        self.r_hole, self.z1, self.Rm = r, z1, Rm
        self.P = {"P1": (r, z1), "P2": (self.R, z1 + zm), "P3": (0.0, z1 + f + (f - zm) * r / Rm),
                  "P4": (r, r / np.tan(v)), "P5": (0.0, 0.0), "P6": (r, z1 + f)}
        z6 = z1 + f
        z4 = r / np.tan(v)
        z3 = self.P["P3"][1]
        if not (0 < z6 < z3 <= z4):
            raise ValueError("Inconsistent ring-focus geometry: the ring focus must lie above the feed and below the "
                             "subreflector tip, and the tip below the subreflector rim (adjust the focal "
                             "length, sub diameter or half-angle)")
        # ellipse with foci P5 = origin and P6: |P-P5| + |P-P6| = 2A, passing through P4
        two_a = r / np.sin(v) + (z4 - z6)
        L2 = r * r + z6 * z6
        psi = np.linspace(0, v, 20001)
        s = (two_a ** 2 - L2) / (2 * two_a - 2 * (r * np.sin(psi) + z6 * np.cos(psi)))
        self._psi = psi
        self._sub_rho, self._sub_z = s * np.sin(psi), s * np.cos(psi)
        if np.any(np.diff(self._sub_rho) <= 0):
            raise ValueError("Subreflector generatrix is not monotonic for these parameters")
        self._sub_slope = np.gradient(self._sub_z, self._sub_rho)
        self.sub_R = float(self._sub_rho[-1])
        self.sub_tip_z = float(self._sub_z[0])
        self.half_angle = float(v)
        self.x0 = 0.0
        self.focus = np.array([0.0, 0.0, 0.0])             # feed at P5, pointing +z
        self.zf, self.xf, self.yf = np.array([0, 0, 1.0]), np.array([1.0, 0, 0]), np.array([0, 1.0, 0])
        self.taper_angle = np.radians(p.taper_angle_deg) if p.taper_angle_deg > 0 else self.half_angle
        self.q = (-p.taper_db / (20 * np.log10(np.cos(self.taper_angle)))
                  if p.feed_type == "Cosine-q" else None)
        self._normalise_feed()

    @property
    def main_inner(self):
        return self.r_hole

    def main_profile(self, rho):
        rho = np.asarray(rho)
        return self.z1 + (rho - self.r_hole) ** 2 / (4 * self.F), (rho - self.r_hole) / (2 * self.F)

    def sub_profile(self, rho):
        rho = np.asarray(rho)
        return np.interp(rho, self._sub_rho, self._sub_z), np.interp(rho, self._sub_rho, self._sub_slope)

    def main_curve(self, n=4001):
        r = np.linspace(self.r_hole, self.R, n)
        return r, self.main_profile(r)[0]

    def sub_curve(self, n=4001):
        return self._sub_rho.copy(), self._sub_z.copy()


def ring_go_H(g: "RingFocusGeometry") -> Callable:
    """GO field of the ring-focus subreflector on the main reflector.  Rays are traced in the meridian
    plane (feed -> ellipse -> main parabola); the amplitude follows from conservation of power in the
    axisymmetric ray tube, the polarisation from the PEC reflection E_r = -E_i + 2 (E_i.n) n."""
    psi = g._psi[1:-1]                                   # skip the singular ends
    rs, zs = g._sub_rho[1:-1], g._sub_z[1:-1]
    slope = g._sub_slope[1:-1]
    nrm = np.stack([slope, -np.ones_like(slope)], 1) / np.sqrt(1 + slope ** 2)[:, None]
    di = np.stack([np.sin(psi), np.cos(psi)], 1)
    d1 = di - 2 * np.sum(di * nrm, 1)[:, None] * nrm      # reflected ray direction (rho, z)
    f, r0, z1 = g.F, g.r_hole, g.z1
    u = rs - r0
    A = d1[:, 0] ** 2
    B = 2 * u * d1[:, 0] - 4 * f * d1[:, 1]
    C = u ** 2 - 4 * f * (zs - z1)
    disc = np.sqrt(np.maximum(B * B - 4 * A * C, 0))
    t1, t2 = (-B - disc) / (2 * A + 1e-300), (-B + disc) / (2 * A + 1e-300)
    t = np.where((t1 > 0) & (rs + t1 * d1[:, 0] >= r0 - 1e-9), t1, t2)
    rq, zq = rs + t * d1[:, 0], zs + t * d1[:, 1]
    ok = (t > 0) & (rq >= r0 - 1e-6) & (rq <= g.R + 1e-6)
    psi, rs, zs, nrm, d1, t, rq, zq = (a[ok] for a in (psi, rs, zs, nrm, d1, t, rq, zq))
    s_feed = np.hypot(rs, zs)
    drq, dzq = np.gradient(rq, psi), np.gradient(zq, psi)
    cross = np.abs(drq * d1[:, 1] - dzq * d1[:, 0])        # |dQ/dpsi x d1|
    gain = np.sqrt(np.sin(psi) / (np.maximum(rq, 1e-9) * np.maximum(cross, 1e-12)))
    order = np.argsort(rq)
    rq_s = rq[order]

    def H(pts):
        rho = np.hypot(pts[:, 0], pts[:, 1])
        cph, sph = pts[:, 0] / np.maximum(rho, 1e-12), pts[:, 1] / np.maximum(rho, 1e-12)
        ip = lambda arr: np.interp(rho, rq_s, arr[order])
        ps = ip(psi)
        rho_s, z_s = ip(rs), ip(zs)
        nr, nz = ip(nrm[:, 0]), ip(nrm[:, 1])
        dr, dz = ip(d1[:, 0]), ip(d1[:, 1])
        nn = np.hypot(nr, nz)
        nr, nz = nr / nn, nz / nn
        u_i = np.stack([np.sin(ps) * cph, np.sin(ps) * sph, np.cos(ps)], 1)
        Ei = g.feed_vector(u_i)                              # E0 F(theta) * polarisation vector
        n = np.stack([nr * cph, nr * sph, nz], 1)
        Er = -Ei + 2 * np.sum(Ei * n, 1)[:, None] * n
        dn = np.hypot(dr, dz)
        d = np.stack([dr / dn * cph, dr / dn * sph, dz / dn], 1)
        path = np.hypot(rho_s, z_s) + np.hypot(rho - rho_s, pts[:, 2] - z_s)
        Eq = Er * (ip(gain) * np.exp(-1j * g.k * path))[:, None]
        Hq = np.cross(d, Eq) / ZETA0
        Hq[(rho < rq_s[0]) | (rho > rq_s[-1])] = 0.0
        return Hq
    return H


def make_geometry(p):
    return RingFocusGeometry(p) if isinstance(p, RingFocusParams) else DualGeometry(p)


# --------------------------------------------------------------------------- #
# complete analysis
# --------------------------------------------------------------------------- #
def case_labels(p: DualParams) -> Dict[str, str]:
    return {"main": "Main reflector field", "spill": "+ feed & sub spillover",
            "hole": "+ blockage: hole in main", "accurate": "+ blockage: PO 1 iteration",
            "iter": f"+ blockage: PO {p.po_iterations} iterations",
            "go": "Main reflector, sub by GO", "mom": "BoR-MoM"}


def _resample(rr, zz, lam, spl):
    """Equal-arc-length nodes on a dense generatrix polyline."""
    arc = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(rr), np.diff(zz)))])
    ns = max(6, int(np.ceil(arc[-1] / lam * spl)))
    t = np.linspace(0, arc[-1], ns + 1)
    return np.interp(t, arc, rr), np.interp(t, arc, zz)


def dual_mesh(g, spl: float) -> M.BoRMesh:
    """BoR mesh of main + sub generatrices (one mesh; the joining segment carries no current)."""
    mr, mz = _resample(*g.main_curve(), g.lam, spl)
    sr, sz = _resample(*g.sub_curve(), g.lam, spl)
    skip = np.zeros(len(mr) + len(sr) - 1, bool)
    skip[len(mr) - 1] = True
    return M.BoRMesh(np.concatenate([mr, sr]), np.concatenate([mz, sz]), skip)


def run_dual(p: DualParams, progress: Optional[Callable[[str], None]] = None) -> Dict[str, Result]:
    t0 = time.time()
    say = progress or (lambda s: None)
    g = make_geometry(p)
    labels = case_labels(p)
    want = set(p.cases)
    if isinstance(g, RingFocusGeometry):
        want -= {"hole"}                       # the ring-focus main reflector already has its real hole
    theta = np.linspace(p.theta_start_deg, p.theta_stop_deg, int(p.n_points))
    dirs = directions(theta, p.phi_deg)
    k = g.k

    # fraction of the feed power intercepted by the subreflector (spillover efficiency)
    th_all = np.linspace(0, np.pi, 20001)
    th_in = np.linspace(0, g.half_angle, 20001)
    trapz = getattr(np, "trapezoid", None) or np.trapz
    spill_eff = float(trapz(g.feed_amp(th_in) ** 2 * np.sin(th_in), th_in)
                      / trapz(g.feed_amp(th_all) ** 2 * np.sin(th_all), th_all))

    results: Dict[str, Result] = {}

    def finish(key, E, po=(0, 0), unk=0):
        results[labels[key]] = summarize_cut(g, p, theta, E, spill_eff, po[0], po[1], 0, t0, labels[key], unk)

    far = lambda cur: po_far_field(cur, k, dirs)
    E_feed = g.feed_vector(dirs) * np.exp(1j * k * (dirs @ g.focus))[:, None]
    main_s, sub_s = Surface(g, "main"), Surface(g, "sub")
    need_po = want & {"main", "spill", "hole", "accurate", "iter"}

    if need_po:
        # ---- subreflector currents from the feed (convergence on main-reflector points)
        mp, _, _ = main_s.sample(15, 48, False)
        test_main = mp[:: max(1, len(mp) // 60)]
        Hf = feed_H(g)
        if p.auto_converge:
            s1, s2 = auto_converge_generic(
                lambda a, b: near_H(surface_currents(sub_s, a, b, p.thinning, Hf), k, test_main),
                p.field_accuracy_db, say, "sub")
        else:
            s1, s2 = int(p.n_rho), int(p.n_phi)
        say(f"subreflector currents ({s1} x {s2})")
        cur_sub0 = surface_currents(sub_s, s1, s2, p.thinning, Hf)
        H_sub0 = lambda pts: near_H(cur_sub0, k, pts)

        # ---- main reflector currents from the subreflector currents (convergence on far-field points)
        idx = np.unique(np.round(np.linspace(0, len(theta) - 1, min(p.n_test_points, len(theta)))).astype(int))
        if p.auto_converge:
            m1, m2 = auto_converge_generic(
                lambda a, b: po_far_field(surface_currents(main_s, a, b, p.thinning, H_sub0), k, dirs[idx]),
                p.field_accuracy_db, say, "main")
        else:
            m1, m2 = int(p.n_rho), int(p.n_phi)
        # blockage / iterations: the main-reflector currents must also be converged on the SUBREFLECTOR
        # (the near field at the subreflector is a stricter test than the far field)
        need_block = bool(want & {"accurate", "iter"})
        if need_block and p.auto_converge:
            sp, _, _ = sub_s.sample(12, 36, False)
            test_sub = sp[:: max(1, len(sp) // 60)]
            b1, b2 = auto_converge_generic(
                lambda a, b: near_H(surface_currents(main_s, a, b, p.thinning, H_sub0), k, test_sub),
                p.field_accuracy_db, say, "main on sub")
            m1, m2 = max(m1, b1), max(m2, b2)
        say(f"main reflector currents ({m1} x {m2})")
        cur_main = surface_currents(main_s, m1, m2, p.thinning, H_sub0)
        E_main = far(cur_main)
        E_sub0 = far(cur_sub0)
        po = (m1, m2)
        if "main" in want:
            finish("main", E_main, po)
        E_total = E_main + E_feed + E_sub0
        if "spill" in want:
            finish("spill", E_total, po)
        if "hole" in want:
            say("blockage: hole in main reflector")
            hole = Surface(g, "main", a_hole=g.sub_R)
            finish("hole", far(surface_currents(hole, m1, m2, p.thinning, H_sub0)) + E_feed + E_sub0, po)

        # ---- accurate blockage = PO iterations between the two reflectors
        if want & {"accurate", "iter"}:
            n_it = max(1, int(p.po_iterations)) if "iter" in want else 1
            inc_main = cur_main
            if p.auto_converge:                    # grid of the subreflector currents induced by the main field
                H_m0 = lambda pts: near_H(cur_main, k, pts)
                c1, c2 = auto_converge_generic(
                    lambda a, b: po_far_field(surface_currents(sub_s, a, b, p.thinning, H_m0), k, dirs[idx]),
                    p.field_accuracy_db, say, "induced sub (far field)")
                d1, d2 = auto_converge_generic(
                    lambda a, b: near_H(surface_currents(sub_s, a, b, p.thinning, H_m0), k, test_main),
                    p.field_accuracy_db, say, "induced sub (on main)")
                s1, s2 = max(s1, c1, d1), max(s2, c2, d2)
            for it in range(1, n_it + 1):
                say(f"PO iteration {it}/{n_it}")
                H_m = lambda pts, c=inc_main: near_H(c, k, pts)
                cur_sub_i = surface_currents(sub_s, s1, s2, p.thinning, H_m)
                E_total = E_total + far(cur_sub_i)
                if it == 1 and "accurate" in want:
                    finish("accurate", E_total, po)
                if it == n_it:
                    break
                H_s = lambda pts, c=cur_sub_i: near_H(c, k, pts)
                inc_main = surface_currents(main_s, m1, m2, p.thinning, H_s)
                E_total = E_total + far(inc_main)
            if "iter" in want:
                finish("iter", E_total, po)

    if "go" in want:
        say("GO illumination of the main reflector")
        Hg = ring_go_H(g) if isinstance(g, RingFocusGeometry) else go_H(g)
        if p.auto_converge:
            idx = np.unique(np.round(np.linspace(0, len(theta) - 1, min(p.n_test_points, len(theta)))).astype(int))
            g1, g2 = auto_converge_generic(
                lambda a, b: po_far_field(surface_currents(main_s, a, b, p.thinning, Hg), k, dirs[idx]),
                p.field_accuracy_db, say, "GO")
        else:
            g1, g2 = int(p.n_rho), int(p.n_phi)
        finish("go", far(surface_currents(main_s, g1, g2, p.thinning, Hg)), (g1, g2))

    if "mom" in want:
        say("BoR-MoM of both reflectors")
        mesh = dual_mesh(g, p.mom_seg_per_lambda)
        I = M.solve(mesh, k, M.feed_incident(g), say)
        Em = M.far_field(mesh, I, k, theta, p.phi_deg) + E_feed
        finish("mom", Em, (0, 0), mesh.n_unknowns)
    return results
