"""
cassegrain.py - axisymmetric Cassegrain antenna: geometry design and physical-optics analysis,
fed by a spherical wave expansion (swe.SWE) such as the corrugated horn of horn_mm / mom_rwg.

Geometry (z = axis, beam towards +z)
    main reflector  paraboloid  z = rho^2 / (4 Fm), vertex at the origin, focus F1 = (0,0,Fm)
    subreflector    convex hyperboloid with foci F1 (virtual) and F2 = (0,0,Fm - 2c)
    feed            phase centre at F2, axis +z, looking at the subreflector
Design rule (Rusch/Baars): the feed edge angle theta_e and the main-reflector rim angle theta_0
(tan(theta_0/2) = D/(4 Fm)) fix the magnification  M = tan(theta_0/2) / tan(theta_e/2) = (e+1)/(e-1);
the subreflector diameter then fixes the scale a of the hyperboloid. The Cassegrain behaves like a
front-fed paraboloid of focal length M Fm and the same aperture D.

Analysis (this module):
    1. incident field of the feed on the subreflector  (SWE, exact near field)
    2. PO currents on the subreflector                  J = 2 n x H
    3. field of those currents on the main reflector    (exact dyadic near-field integral)
    4. PO currents on the main reflector, blocked by the subreflector shadow / struts
    5. far field of the main-reflector currents         (radiation integral of po_reflector)
It reuses po_reflector.py (grids, radiation integral, Ludwig-3, efficiency) unchanged.

Blockage is geometric: main-reflector currents whose reflected rays would pass through the
subreflector shadow (radius ds/2) or struts are removed from the radiation integral (first-order
model; the secondary scattering by the subreflector back side and struts is not included).
"""
import time
from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np

from po_reflector import (Currents, Geometry, ReflectorParams, ZETA0, C0, directions, make_grid,
                          po_far_field, summarize_cut)
from feed_reflector import SweFeed


# --------------------------------------------------------------------------- #
# geometry
# --------------------------------------------------------------------------- #
class CassegrainError(ValueError):
    pass


class CassegrainGeometry:
    def __init__(self, diameter_m: float, main_f_over_d: float, feed_edge_deg: float, sub_d_over_d: float):
        self.D = float(diameter_m)
        self.Fm = main_f_over_d * self.D
        self.theta_e = np.radians(feed_edge_deg)
        self.theta_0 = 2 * np.arctan(self.D / (4 * self.Fm))          # main rim half-angle seen from F1
        if not 0 < self.theta_e < self.theta_0:
            raise CassegrainError(f"feed edge angle {feed_edge_deg:.1f} deg must be smaller than the main reflector "
                                  f"rim angle {np.degrees(self.theta_0):.1f} deg (a Cassegrain magnifies: M > 1)")
        self.M = np.tan(self.theta_0 / 2) / np.tan(self.theta_e / 2)
        self.e = (self.M + 1) / (self.M - 1)
        self.rho_s = 0.5 * sub_d_over_d * self.D                          # subreflector radius
        if self.e * np.cos(self.theta_e) <= 1:
            raise CassegrainError("feed edge angle is outside the asymptote cone of the hyperboloid; "
                                  "reduce the angle or the magnification")
        self.a = self.rho_s * (self.e * np.cos(self.theta_e) - 1) / ((self.e ** 2 - 1) * np.sin(self.theta_e))
        self.c = self.e * self.a
        self.b = np.sqrt(self.c ** 2 - self.a ** 2)
        self.F1 = np.array([0.0, 0.0, self.Fm])
        self.F2 = np.array([0.0, 0.0, self.Fm - 2 * self.c])               # feed phase centre
        self.z_centre = self.Fm - self.c
        self.z_sub_vertex = self.z_centre + self.a
        self.f_equiv = self.M * self.Fm
        self.z_rim = self.D ** 2 / (16 * self.Fm)

    @property
    def summary(self) -> dict:
        return dict(magnification=self.M, eccentricity=self.e, equivalent_f_over_d=self.f_equiv / self.D,
                    feed_edge_deg=np.degrees(self.theta_e), main_rim_deg=np.degrees(self.theta_0),
                    sub_diameter_m=2 * self.rho_s, focal_separation_m=2 * self.c,
                    feed_height_above_vertex_m=self.F2[2], sub_vertex_height_m=self.z_sub_vertex,
                    sub_to_vertex_m=self.z_sub_vertex)

    # subreflector surface
    def sub_z(self, rho):
        return self.z_centre + self.a * np.sqrt(1 + (np.asarray(rho) / self.b) ** 2)

    def sub_dzdrho(self, rho):
        rho = np.asarray(rho)
        return self.a * rho / (self.b ** 2 * np.sqrt(1 + (rho / self.b) ** 2))

    def trace(self, theta):
        """Ray from the feed at angle theta (rad): subreflector hit, main-reflector hit, final direction
        and total optical path to the plane z = z_rim + 1 (for validation)."""
        d0 = np.array([np.sin(theta), 0.0, np.cos(theta)])
        r2 = (self.c ** 2 - self.a ** 2) / (self.c * np.cos(theta) - self.a)
        P = self.F2 + r2 * d0
        n = np.array([P[0] / self.b ** 2, P[1] / self.b ** 2, -(P[2] - self.z_centre) / self.a ** 2])
        n /= np.linalg.norm(n)                                            # towards the feed
        d1 = d0 - 2 * (d0 @ n) * n
        # intersection of P + t d1 with z = rho^2 / (4 Fm)
        A = d1[0] ** 2 + d1[1] ** 2
        B = 2 * (P[0] * d1[0] + P[1] * d1[1]) - 4 * self.Fm * d1[2]
        C = P[0] ** 2 + P[1] ** 2 - 4 * self.Fm * P[2]
        disc = np.sqrt(B * B - 4 * A * C)
        ts = [(-B + disc) / (2 * A), (-B - disc) / (2 * A)] if A > 1e-14 else [-C / B]
        t = min(x for x in ts if x > 1e-12)
        Q = P + t * d1
        nq = np.array([-Q[0] / (2 * self.Fm), -Q[1] / (2 * self.Fm), 1.0]); nq /= np.linalg.norm(nq)
        d2 = d1 - 2 * (d1 @ nq) * nq
        zp = self.z_rim + 1.0
        path = r2 + t + (zp - Q[2]) / d2[2]
        return dict(P=P, Q=Q, d_final=d2, path=path)

    def outline(self, n=200):
        """Profiles (z, rho) for plotting: main reflector, subreflector."""
        r = np.linspace(0, self.D / 2, n)
        rs = np.linspace(0, self.rho_s, n)
        return (r ** 2 / (4 * self.Fm), r), (self.sub_z(rs), rs)


# --------------------------------------------------------------------------- #
# near-field radiation of surface currents (exact dyadic kernel)
# --------------------------------------------------------------------------- #
def fields_from_currents(obs: np.ndarray, src: np.ndarray, Jw: np.ndarray, k: float, max_block: float = 2.0e6):
    """E and H (SI phasors) at obs (M,3) of electric surface currents with area-weighted amplitude
    Jw (N,3) located at src (N,3).  e^{+jwt}, E = -jw mu (I + grad grad / k^2) int G J,  H = int grad G x J."""
    w = k * C0
    mu = ZETA0 / C0
    nobs, nsrc = len(obs), len(src)
    E = np.empty((nobs, 3), complex)
    H = np.empty((nobs, 3), complex)
    chunk = max(1, int(max_block // nsrc))
    for i in range(0, nobs, chunk):
        R = obs[i:i + chunk, None, :] - src[None, :, :]
        Rm = np.linalg.norm(R, axis=2)
        Rh = R / Rm[..., None]
        ph = np.exp(-1j * k * Rm)
        a = 1.0 / (1j * k * Rm)
        A = ph / (4 * np.pi * Rm)
        JR = np.einsum("mnd,nd->mn", Rh, Jw)
        c1 = A * (1 + a + a * a)
        c2 = A * (1 + 3 * a + 3 * a * a) * JR
        E[i:i + chunk] = -1j * w * mu * (np.einsum("mn,nd->md", c1, Jw) - np.einsum("mn,mnd->md", c2, Rh))
        ch = (1 + 1j * k * Rm) * ph / (4 * np.pi * Rm ** 2)
        H[i:i + chunk] = np.einsum("mn,mnd->md", ch, np.cross(Jw[None, :, :], Rh))
    return E, H


# --------------------------------------------------------------------------- #
# analysis
# --------------------------------------------------------------------------- #
@dataclass
class CassegrainParams:
    freq_ghz: float = 8.0
    diameter_m: float = 7.3
    main_f_over_d: float = 0.35
    feed_edge_deg: float = 14.0
    sub_d_over_d: float = 0.1
    blockage: bool = True
    n_struts: int = 0
    strut_width_m: float = 0.0
    strut_angle_deg: float = 45.0
    phi_deg: float = 0.0
    extra_phi_deg: tuple = ()        # more cuts from the same currents (e.g. (90, 45))
    theta_start_deg: float = -3.0
    theta_stop_deg: float = 3.0
    n_points: int = 241
    ppw: float = 1.0                 # PO sampling density multiplier (1 = default, 1.5 = finer)


@dataclass
class CassegrainResult:
    result: object                    # po_reflector.Result (co/cx patterns, gain, efficiency, ...)
    geometry: CassegrainGeometry
    sub_spill_db: float               # feed power missing the subreflector
    main_spill_db: float              # subreflector-scattered power missing the main reflector rim
    hole_loss_db: float               # scattered power landing on the blocked central region
    gain_dbi: float
    efficiency: float
    n_sub_points: int
    n_main_points: int
    seconds: float
    cuts: dict = None                 # phi (deg) -> po_reflector.Result for every requested cut


def _grid_sizes(p: CassegrainParams, lam: float, R: float, theta_max_deg: float):
    k = 2 * np.pi / lam
    n_rho = int(np.ceil(p.ppw * (1.2 * R / lam + 14)))
    n_phi = int(np.ceil(p.ppw * (1.6 * k * R * np.sin(np.radians(max(theta_max_deg, 1.0))) + 44)))
    return n_rho, n_phi


def _strut_mask(x, y, p: CassegrainParams):
    keep = np.ones(len(x), bool)
    if p.n_struts > 0 and p.strut_width_m > 0:
        for s in range(p.n_struts):
            ang = np.radians(p.strut_angle_deg) + 2 * np.pi * s / p.n_struts
            along = x * np.cos(ang) + y * np.sin(ang)
            across = -x * np.sin(ang) + y * np.cos(ang)
            keep &= ~((along > 0) & (np.abs(across) < 0.5 * p.strut_width_m))
    return keep


def run_cassegrain(p: CassegrainParams, swe, z_pc: float = 0.0,
                   progress: Optional[Callable[[str], None]] = None) -> CassegrainResult:
    """Far-field cut of the Cassegrain antenna fed by `swe` (phase centre z_pc from its origin)."""
    t0 = time.time()
    say = progress or (lambda s: None)
    cg = CassegrainGeometry(p.diameter_m, p.main_f_over_d, p.feed_edge_deg, p.sub_d_over_d)
    prm = ReflectorParams(freq_ghz=p.freq_ghz, diameter_cm=p.diameter_m * 100, f_over_d=p.main_f_over_d,
                          phi_deg=p.phi_deg, theta_start_deg=p.theta_start_deg, theta_stop_deg=p.theta_stop_deg,
                          n_points=p.n_points)
    gm = Geometry(prm)                                   # po_reflector geometry of the main paraboloid
    k, lam = gm.k, gm.lam
    if abs(swe.k - k) > 1e-6 * k:
        raise CassegrainError(f"the feed SWE was computed at k = {swe.k:.3f}, the analysis frequency needs {k:.3f}")

    class Frame:                                         # what SweFeed needs from a Geometry
        pass
    fr = Frame()
    fr.k, fr.focus = k, cg.F2
    fr.xf, fr.yf, fr.zf = np.array([1.0, 0, 0]), np.array([0, 1.0, 0]), np.array([0, 0, 1.0])
    feed = SweFeed(swe, fr, z_pc)

    theta_max = max(abs(p.theta_start_deg), abs(p.theta_stop_deg))
    # ---- 1-2. subreflector ----
    nr_s, nphi_s = _grid_sizes(p, lam, cg.rho_s, 40.0)
    nphi_s = max(nphi_s, int(np.ceil(p.ppw * (1.6 * k * cg.rho_s + 44))))   # sub field seen from the whole dish
    r, ph, w = make_grid(nr_s, nphi_s, cg.rho_s, True)
    xs, ys = r * np.cos(ph), r * np.sin(ph)
    zs = cg.sub_z(r)
    zr = cg.sub_dzdrho(r)
    Nv = np.stack([-zr * np.cos(ph), -zr * np.sin(ph), np.ones_like(r)], 1)
    Nm = np.linalg.norm(Nv, axis=1)
    n_sub = -Nv / Nm[:, None]                                                  # towards the feed
    pts_s = np.stack([xs, ys, zs], 1)
    w_s = w * Nm
    say(f"subreflector: {len(r)} PO points")
    Es, Hs = feed.fields(pts_s)
    Js = 2 * np.cross(n_sub, Hs)
    flux_s = -0.5 * np.real(np.sum(np.cross(Es, np.conj(Hs)) * n_sub, axis=1))
    P_sub = float(np.sum(w_s * np.clip(flux_s, 0, None)))                      # W, feed radiates 1 W
    Jw_s = Js * w_s[:, None]

    # ---- 3-4. main reflector (annulus outside the blocked centre) ----
    a_hole = cg.rho_s if p.blockage else 0.0
    nr_m, nphi_m = _grid_sizes(p, lam, cg.D / 2, theta_max)
    rm, phm, wm = make_grid(nr_m, nphi_m, cg.D / 2, True, a=a_hole)
    xm, ym = rm * np.cos(phm), rm * np.sin(phm)
    zm = (xm ** 2 + ym ** 2) / (4 * cg.Fm)
    pts_m = np.stack([xm, ym, zm], 1)
    Nmv = np.stack([-xm / (2 * cg.Fm), -ym / (2 * cg.Fm), np.ones_like(xm)], 1)
    Nmm = np.linalg.norm(Nmv, axis=1)
    n_main = Nmv / Nmm[:, None]
    w_m = wm * Nmm
    say(f"main reflector: {len(rm)} PO points; sub -> main near-field integrals ...")
    Em, Hm = fields_from_currents(pts_m, pts_s, Jw_s, k)
    Jm = 2 * np.cross(n_main, Hm)
    flux_m = -0.5 * np.real(np.sum(np.cross(Em, np.conj(Hm)) * n_main, axis=1))
    P_ann = float(np.sum(w_m * np.clip(flux_m, 0, None)))
    P_hole = 0.0
    if a_hole > 0:                                                              # power landing in the blocked centre
        rh, phh, wh = make_grid(10, 30, a_hole, True)
        xh, yh = rh * np.cos(phh), rh * np.sin(phh)
        ph_pts = np.stack([xh, yh, (xh ** 2 + yh ** 2) / (4 * cg.Fm)], 1)
        Nh = np.stack([-xh / (2 * cg.Fm), -yh / (2 * cg.Fm), np.ones_like(xh)], 1)
        Nhm = np.linalg.norm(Nh, axis=1)
        Eh, Hh = fields_from_currents(ph_pts, pts_s, Jw_s, k)
        fl = -0.5 * np.real(np.sum(np.cross(Eh, np.conj(Hh)) * (Nh / Nhm[:, None]), axis=1))
        P_hole = float(np.sum(wh * Nhm * np.clip(fl, 0, None)))
    keep = _strut_mask(xm, ym, p)
    Jw_m = Jm * (w_m * keep)[:, None]

    # ---- 5. far field ----
    theta = np.linspace(p.theta_start_deg, p.theta_stop_deg, int(p.n_points))
    cur = Currents(pts_m, Jw_m, 0.0)
    intercept = max(P_ann + P_hole, 1e-30)                       # W of the 1 W radiated by the feed reaching the main reflector
    cuts = {}
    for phi in [p.phi_deg] + [q for q in p.extra_phi_deg if q != p.phi_deg]:
        say(f"far field, phi = {phi:.0f} deg ...")
        dirs = directions(theta, phi)
        E = np.empty((len(theta), 3), complex)
        block = max(1, int(4e6 // len(pts_m)))
        for i in range(0, len(theta), block):
            E[i:i + block] = po_far_field(cur, k, dirs[i:i + block])
        prm_phi = ReflectorParams(freq_ghz=p.freq_ghz, diameter_cm=p.diameter_m * 100, f_over_d=p.main_f_over_d,
                                  phi_deg=phi, theta_start_deg=p.theta_start_deg, theta_stop_deg=p.theta_stop_deg,
                                  n_points=p.n_points)
        cuts[phi] = summarize_cut(gm, prm_phi, theta, E, intercept, nr_m, nphi_m, len(pts_m), t0, "PO-PO Cassegrain", 0)
    res = cuts[p.phi_deg]
    db = lambda x: -10 * np.log10(max(x, 1e-30))
    return CassegrainResult(
        res, cg, db(P_sub), db((P_ann + P_hole) / max(P_sub, 1e-30)), db(1 - P_hole / max(P_ann + P_hole, 1e-30)),
        res.peak_dbi, res.efficiency, len(r), len(rm), time.time() - t0, cuts)


def plot_geometry(ax, cg: CassegrainGeometry, rays=(0.35, 0.7, 1.0)) -> None:
    """Cross-section (z along the horizontal axis): reflectors, feed, foci and a few rays."""
    (zm, rm), (zs, rs) = cg.outline()
    ax.clear()
    for sgn in (1, -1):
        ax.plot(zm, sgn * rm, "k", lw=2)
        ax.plot(zs, sgn * rs, "C3", lw=2)
    ax.plot([cg.F2[2]], [0], "gs", label="feed phase centre (F2)")
    ax.plot([cg.F1[2]], [0], "b^", label="virtual focus (F1 = main focus)")
    for f in rays:
        th = f * cg.theta_e
        tr = cg.trace(th)
        for sg in (1, -1):
            ax.plot([cg.F2[2], tr["P"][2], tr["Q"][2], cg.z_rim + 0.3 * cg.D],
                    [0, sg * tr["P"][0], sg * tr["Q"][0], sg * tr["Q"][0]], "C0", lw=0.8)
    ax.set_aspect("equal", adjustable="datalim"); ax.grid(True); ax.legend(fontsize=7, loc="upper left")
    ax.set_xlabel("z (m)"); ax.set_ylabel("rho (m)"); ax.set_title("Cassegrain geometry")
