"""
Physical-optics (PO) analysis of a single paraboloidal reflector.

Method:
  * PO induced current on a perfect conductor        J = 2 n x H_inc            [1, 2]
  * far field of the surface currents (radiation integral)
        E_far = -(j k zeta / 4 pi) * integral (J - (J.r)r) exp(j k r'.r) ds'    [1, 17]
  * polar integration grid: trapezoid rule in phi (periodic integrand) and Gauss-Legendre in rho,
    with the number of azimuthal points reduced towards the centre in proportion to sqrt(rho) [7]
  * adaptive choice of the grid density: the radial and azimuthal point counts are doubled until the
    field at a set of test points changes by less than a requested tolerance, then refined by
    bisection (radial count first, azimuthal count second)
  * spillover from the power intercepted by the reflector; closed-form spillover / taper efficiency
    used as a cross-check [3, 14]
  * co- and cross-polar components according to Ludwig's third definition [6]

Geometry: a paraboloid z = (x^2+y^2)/(4F) with its vertex at the origin, axis +z towards the feed,
circular rim of diameter D whose centre is displaced `offset` along x (offset = 0: symmetric
reflector).  The feed sits at the focus (0,0,F); its axis points along the bisector of the cone
subtended by the reflector.

Feed: ideal linearly polarised (Ludwig-3 x-polarised) source with a Gaussian [15] or cos^q [1]
amplitude pattern, normalised to radiate 1 W.  All gains are therefore referred to the power
radiated by the feed (spillover included).

Pure NumPy, no GUI.  Lengths in m; angles in degrees at the API level, radians inside.

References (numbering as in README.md):
  [1] C. A. Balanis, Antenna Theory: Analysis and Design, 4th ed., Wiley, 2016.
  [2] R. E. Collin and F. J. Zucker, Antenna Theory, Parts 1 and 2, McGraw-Hill, 1969.
  [3] S. Silver (ed.), Microwave Antenna Theory and Design, MIT Rad. Lab. Series vol. 12, McGraw-Hill, 1949.
  [6] A. C. Ludwig, "The definition of cross polarization," IEEE Trans. Antennas Propag., vol. AP-21, no. 1, pp. 116-119, 1973.
  [7] P. J. Davis and P. Rabinowitz, Methods of Numerical Integration, 2nd ed., Academic Press, 1984.
  [14] P.-S. Kildal, "Factorization of the feed efficiency of paraboloids and Cassegrain antennas," IEEE Trans. Antennas Propag., vol. AP-33, no. 8, pp. 903-908, 1985.
  [15] P. F. Goldsmith, Quasioptical Systems: Gaussian Beam Quasioptical Propagation and Applications, IEEE Press, 1998.
  [17] J. A. Stratton, Electromagnetic Theory, McGraw-Hill, 1941.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np
from numpy.polynomial.legendre import leggauss

C0 = 299_792_458.0
ZETA0 = 376.730313668  # free-space impedance (ohm)
_trapz = getattr(np, "trapezoid", None) or np.trapz


# --------------------------------------------------------------------------- #
# inputs
# --------------------------------------------------------------------------- #
@dataclass
class ReflectorParams:
    # reflector
    freq_ghz: float = 30.0
    diameter_cm: float = 50.0
    f_over_d: float = 0.5
    offset_rel: float = 0.0            # rim-centre offset along x, relative to the diameter
    # feed
    feed_type: str = "Gaussian"        # "Gaussian" | "Cosine-q"
    taper_db: float = 12.0             # E-field edge taper (dB below peak)
    taper_angle_deg: float = 0.0       # angle at which the taper applies; 0 -> reflector edge angle
    add_feed_field: bool = True        # add the direct feed field to the far field ("single_po + single_feed")
    # far-field cut
    phi_deg: float = 0.0
    theta_start_deg: float = -180.0
    theta_stop_deg: float = 180.0
    n_points: int = 3601
    # PO integration
    auto_converge: bool = True
    field_accuracy_db: float = -80.0
    n_test_points: int = 41            # test points of the convergence procedure
    n_rho: int = 40                      # radial (Gauss) points, used when auto_converge is off
    n_phi: int = 100                     # azimuthal (trapezoid) points
    thinning: bool = True
    # MoM (BoR) mesh density
    mom_seg_per_lambda: float = 12.0


FEED_TYPES = ["Gaussian", "Cosine-q"]


# --------------------------------------------------------------------------- #
# geometry + feed
# --------------------------------------------------------------------------- #
class Geometry:
    def __init__(self, p: ReflectorParams):
        self.p = p
        self.lam = C0 / (p.freq_ghz * 1e9)
        self.k = 2 * np.pi / self.lam
        self.D = p.diameter_cm / 100.0
        self.R = self.D / 2
        self.F = p.f_over_d * self.D
        self.x0 = p.offset_rel * self.D
        self.focus = np.array([0.0, 0.0, self.F])

        # directions from the focus to the two rim points in the xz-plane
        def rim_dir(x):
            v = np.array([x, 0.0, x * x / (4 * self.F) - self.F])
            return v / np.linalg.norm(v)

        d1, d2 = rim_dir(self.x0 - self.R), rim_dir(self.x0 + self.R)
        self.half_angle = 0.5 * np.arccos(np.clip(d1 @ d2, -1, 1))        # rad
        axis = d1 + d2
        self.zf = axis / np.linalg.norm(axis)                              # feed axis (towards reflector)
        self.yf = np.array([0.0, -1.0, 0.0])
        self.xf = np.cross(self.yf, self.zf)                               # x_f = y_f x z_f

        te = np.radians(p.taper_angle_deg) if p.taper_angle_deg > 0 else self.half_angle
        self.taper_angle = te
        if p.feed_type == "Cosine-q":
            self.q = -p.taper_db / (20 * np.log10(np.cos(te)))
        else:
            self.q = None
        self._normalise_feed()

    # ---- feed ---------------------------------------------------------------------------------
    def feed_amp(self, theta):
        theta = np.asarray(theta, dtype=float)
        if self.p.feed_type == "Cosine-q":
            c = np.clip(np.cos(theta), 0, None)
            return np.where(theta < np.pi / 2, c ** self.q, 0.0)
        a = self.p.taper_db * np.log(10) / 20
        return np.exp(-a * (theta / self.taper_angle) ** 2)

    def _normalise_feed(self):
        th = np.linspace(0, np.pi, 20001)
        i_f = _trapz(self.feed_amp(th) ** 2 * np.sin(th), th)
        self.feed_directivity_peak = 4 * np.pi * 1.0 / (2 * np.pi * i_f)   # F(0)=1 -> D0 = 2/I_F
        self.E0 = np.sqrt(2 * ZETA0 * 1.0 / (2 * np.pi * i_f))             # V/m * m ; P_rad = 1 W

    def feed_vector(self, rhat):
        """Feed far-field vector E0*F(theta)*(cos(phi) th_hat - sin(phi) ph_hat) (Ludwig-3 x-pol)
        for unit directions rhat (n,3) in reflector coordinates."""
        cz = np.clip(rhat @ self.zf, -1, 1)
        theta = np.arccos(cz)
        phi = np.arctan2(rhat @ self.yf, rhat @ self.xf)
        ct, st, cp, sp = cz, np.sin(theta), np.cos(phi), np.sin(phi)
        # x_f, y_f, z_f components of cos(phi) th_hat - sin(phi) ph_hat
        ex = ct * cp * cp + sp * sp
        ey = cp * sp * (ct - 1.0)
        ez = -cp * st
        amp = self.E0 * self.feed_amp(theta)
        return amp[:, None] * (ex[:, None] * self.xf + ey[:, None] * self.yf + ez[:, None] * self.zf)

    def feed_gain_dbi(self, theta_deg):
        th = np.radians(theta_deg)
        return 10 * np.log10(np.maximum(self.feed_directivity_peak * self.feed_amp(th) ** 2, 1e-30))


# --------------------------------------------------------------------------- #
# PO integration grid and currents
# --------------------------------------------------------------------------- #
def make_grid(n_rho: int, n_phi: int, R: float, thinning: bool, a: float = 0.0):
    """Gauss-Legendre in rho (n_rho rings), trapezoid in phi with sqrt(rho) thinning of the azimuthal points, for the annulus
    a <= r <= R (a = radius of a central blocking hole).  r = rho (R - a) + a, Jacobian (R - a) r.
    Returns r, phi, weights (weights exclude the |N| factor)."""
    xg, wg = leggauss(int(n_rho))
    rho, wr = (xg + 1) / 2, wg / 2
    rr, pp, ww = [], [], []
    for r, w in zip(rho, wr):
        nphi = int(round((max(n_phi, 10) - 10) * np.sqrt(r))) + 10 if thinning else int(n_phi)
        ph = 2 * np.pi * np.arange(nphi) / nphi
        rad = a + r * (R - a)
        rr.append(np.full(nphi, rad))
        pp.append(ph)
        ww.append(np.full(nphi, w * (R - a) * rad * (2 * np.pi / nphi)))
    return np.concatenate(rr), np.concatenate(pp), np.concatenate(ww)


@dataclass
class Currents:
    pts: np.ndarray          # (n,3) integration points
    Jw: np.ndarray           # (n,3) complex, J * integration weight
    spill_power: float       # W, power intercepted by the reflector


def po_currents(g: Geometry, n_rho: int, n_phi: int, thinning: bool) -> Currents:
    r, ph, w = make_grid(n_rho, n_phi, g.R, thinning)
    x = g.x0 + r * np.cos(ph)
    y = r * np.sin(ph)
    z = (x * x + y * y) / (4 * g.F)
    pts = np.stack([x, y, z], axis=1)

    N = np.stack([-x / (2 * g.F), -y / (2 * g.F), np.ones_like(x)], axis=1)
    Nm = np.linalg.norm(N, axis=1)
    n = N / Nm[:, None]                                   # normal towards the feed side
    w = w * Nm

    rv = pts - g.focus
    dist = np.linalg.norm(rv, axis=1)
    rhat = rv / dist[:, None]
    E = g.feed_vector(rhat) * (np.exp(-1j * g.k * dist) / dist)[:, None]
    H = np.cross(rhat, E) / ZETA0                         # spherical wave from the feed
    J = 2 * np.cross(n, H)                                # J = 2 n x H [1, 2]

    cos_inc = np.clip(-np.sum(rhat * n, axis=1), 0, None)
    P = 0.5 * np.sum(np.abs(E) ** 2, axis=1) / ZETA0
    spill = float(np.sum(w * P * cos_inc))                # integral of the Poynting flux
    return Currents(pts, J * w[:, None], spill)


def directions(theta_deg, phi_deg):
    th, ph = np.radians(np.asarray(theta_deg, float)), np.radians(phi_deg)
    return np.stack([np.sin(th) * np.cos(ph), np.sin(th) * np.sin(ph), np.cos(th)], axis=1)


def po_far_field(cur: Currents, k: float, dirs: np.ndarray, max_block: float = 4e6) -> np.ndarray:
    """E_far (n_obs,3) of the PO currents, convention E = E_far exp(-jkr)/r  (SI)."""
    n_src = cur.pts.shape[0]
    chunk = max(1, int(max_block // n_src))
    I = np.empty((dirs.shape[0], 3), dtype=complex)
    for i in range(0, dirs.shape[0], chunk):
        d = dirs[i:i + chunk]
        I[i:i + chunk] = np.exp(1j * k * (d @ cur.pts.T)) @ cur.Jw
    Ip = I - np.sum(I * dirs, axis=1)[:, None] * dirs                   # J - (J.r) r
    return -1j * k * ZETA0 / (4 * np.pi) * Ip


def ludwig3(E, theta_deg, phi_deg):
    """Co/cross-polar components (Ludwig 3, x-polarised reference) of far fields E (n,3).
    Signed theta is used so that a phi cut with theta in [-180,180] is continuous at boresight."""
    th, ph = np.radians(np.asarray(theta_deg, float)), np.radians(phi_deg)
    th_hat = np.stack([np.cos(th) * np.cos(ph), np.cos(th) * np.sin(ph), -np.sin(th)], axis=1)
    ph_hat = np.array([-np.sin(ph), np.cos(ph), 0.0])
    Et = np.sum(E * th_hat, axis=1)
    Ep = E @ ph_hat
    return Et * np.cos(ph) - Ep * np.sin(ph), Et * np.sin(ph) + Ep * np.cos(ph)


# --------------------------------------------------------------------------- #
# adaptive grid refinement
# --------------------------------------------------------------------------- #
def _field_at(g, n_rho, n_phi, thinning, dirs):
    return po_far_field(po_currents(g, n_rho, n_phi, thinning), g.k, dirs)


def auto_converge(g: Geometry, test_dirs: np.ndarray, acc_db: float, thinning: bool,
                  progress: Optional[Callable[[str], None]] = None, max_po: int = 1500):
    tol = 10 ** (acc_db / 20)

    def err(Ea, Eb):
        return np.max(np.abs(Ea - Eb)) / max(np.max(np.abs(Eb)), 1e-300)

    def search(which: str) -> int:
        def f(n):
            return _field_at(g, n if which == "n_rho" else 10, n if which == "n_phi" else 10,
                             thinning, test_dirs)

        n, lo, ref = 10, None, None
        E_n = f(n)
        while True:
            E_2n = f(2 * n)
            if progress:
                progress(f"convergence {which}: {n} vs {2 * n}")
            if err(E_n, E_2n) < tol or 2 * n >= max_po:
                ref, hi = E_2n, n
                break
            lo, n, E_n = n, 2 * n, E_2n
        if lo is None:                       # already converged at the minimum value
            return 10
        while hi - lo > 1:                   # bisection between lo (fails) and hi (passes)
            mid = (lo + hi) // 2
            if err(f(mid), ref) < tol:
                hi = mid
            else:
                lo = mid
            if progress:
                progress(f"convergence {which}: bisect [{lo},{hi}]")
        return hi

    n_rho = search("n_rho")
    n_phi = search("n_phi")
    return n_rho, n_phi


# --------------------------------------------------------------------------- #
# complete run
# --------------------------------------------------------------------------- #
@dataclass
class Result:
    theta: np.ndarray
    co_dbi: np.ndarray
    cx_dbi: np.ndarray
    total_dbi: np.ndarray
    peak_dbi: float
    peak_theta: float
    efficiency: float                 # peak gain / (pi D / lambda)^2
    spillover_loss_db: float          # -10 log10(fraction of the feed power intercepted)
    spillover_eff: float
    hpbw_deg: Optional[float]
    first_sll_db: Optional[float]     # first sidelobe relative to peak
    cx_peak_dbi: float
    n_rho: int
    n_phi: int
    n_po_points: int
    elapsed_s: float
    geom: Geometry = field(repr=False, default=None)
    method: str = "PO"
    n_unknowns: int = 0               # MoM unknowns (0 for PO)


def _hpbw(theta, g_db, ipk):
    level = g_db[ipk] - 3.0
    def crossing(step):
        i = ipk
        while 0 <= i + step < len(g_db) and g_db[i + step] > level:
            i += step
        j = i + step
        if not (0 <= j < len(g_db)):
            return None
        t = (level - g_db[i]) / (g_db[j] - g_db[i])
        return theta[i] + t * (theta[j] - theta[i])
    a, b = crossing(-1), crossing(+1)
    if a is None and b is not None and abs(theta[ipk]) < 1e-9:      # one-sided cut starting at boresight
        return float(2 * b)
    return None if a is None or b is None else float(b - a)


def _first_sll(g_db, ipk):
    best = None
    for step in (+1, -1):
        i = ipk
        n = len(g_db)
        while 0 <= i + step < n and g_db[i + step] <= g_db[i]:
            i += step                                   # descend to the first null
        while 0 <= i + step < n and g_db[i + step] >= g_db[i]:
            i += step                                   # climb to the first sidelobe peak
        if 0 <= i < n and i != ipk and 0 < i < n - 1:
            val = g_db[i] - g_db[ipk]
            best = val if best is None else max(best, val)
    return best


def run_po(p: ReflectorParams, progress: Optional[Callable[[str], None]] = None) -> Result:
    t0 = time.time()
    g = Geometry(p)
    say = progress or (lambda s: None)

    theta = np.linspace(p.theta_start_deg, p.theta_stop_deg, int(p.n_points))
    dirs = directions(theta, p.phi_deg)

    if p.auto_converge:
        n_test = int(min(max(p.n_test_points, 3), len(theta)))
        idx = np.unique(np.round(np.linspace(0, len(theta) - 1, n_test)).astype(int))
        n_rho, n_phi = auto_converge(g, dirs[idx], p.field_accuracy_db, p.thinning, say)
    else:
        n_rho, n_phi = int(p.n_rho), int(p.n_phi)

    say(f"PO currents on {n_rho} x {n_phi} grid ...")
    cur = po_currents(g, n_rho, n_phi, p.thinning)
    n_pts = cur.pts.shape[0]

    E = np.empty((len(theta), 3), dtype=complex)
    block = max(1, int(4e6 // n_pts))
    for i in range(0, len(theta), block):
        say(f"far field {i}/{len(theta)}")
        E[i:i + block] = po_far_field(cur, g.k, dirs[i:i + block])
    if p.add_feed_field:
        E = E + g.feed_vector(dirs) * np.exp(1j * g.k * (dirs @ g.focus))[:, None]

    return summarize_cut(g, p, theta, E, cur.spill_power / 1.0, n_rho, n_phi, n_pts, t0, "PO", 0)


def summarize_cut(g, p, theta, E, spill_eff, n_rho, n_phi, n_pts, t0, method, n_unknowns):
    """Far-field vectors E (n,3) on a cut -> Result (co/cx patterns, peak gain, efficiency, ...)."""
    co, cx = ludwig3(E, theta, p.phi_deg)
    to_dbi = lambda e: 10 * np.log10(np.maximum(4 * np.pi * np.abs(e) ** 2 / (2 * ZETA0), 1e-30))
    co_db, cx_db = to_dbi(co), to_dbi(cx)
    tot_db = to_dbi(np.sqrt(np.sum(np.abs(E) ** 2, axis=1)))

    ipk = int(np.argmax(co_db))
    pk, th_pk = float(co_db[ipk]), float(theta[ipk])
    if 0 < ipk < len(theta) - 1:                        # parabolic refinement of the peak
        y0, y1, y2 = co_db[ipk - 1], co_db[ipk], co_db[ipk + 1]
        den = y0 - 2 * y1 + y2
        if den < 0:
            off = 0.5 * (y0 - y2) / den
            pk = float(y1 - 0.25 * (y0 - y2) * off)
            th_pk = float(theta[ipk] + off * (theta[1] - theta[0]))

    d_over_lam = g.D / g.lam
    eff = 10 ** (pk / 10) / (np.pi * d_over_lam) ** 2
    hp = _hpbw(theta, co_db, ipk)
    sll = _first_sll(co_db, ipk)

    return Result(theta, co_db, cx_db, tot_db, pk, th_pk, float(eff),
                  float(-10 * np.log10(spill_eff)), float(spill_eff), hp, sll,
                  float(np.max(cx_db)), n_rho, n_phi, n_pts, time.time() - t0, g, method, n_unknowns)


# --------------------------------------------------------------------------- #
# closed-form cross-check (aperture efficiency of a symmetric paraboloid)
# --------------------------------------------------------------------------- #
def analytic_peak_gain_dbi(p: ReflectorParams) -> float:
    """Spillover x taper efficiency estimate for a symmetric reflector with a rotationally
    symmetric linearly polarised feed (no blockage, no depolarisation, no feed-field term)."""
    g = Geometry(p)
    th0 = g.half_angle
    th = np.linspace(0, th0, 20001)
    F = g.feed_amp(th)
    num = _trapz(F * np.tan(th / 2), th) ** 2
    den_in = _trapz(F ** 2 * np.sin(th), th)
    eta_t = 2 / np.tan(th0 / 2) ** 2 * num / den_in
    thf = np.linspace(0, np.pi, 20001)
    eta_s = den_in / _trapz(g.feed_amp(thf) ** 2 * np.sin(thf), thf)
    return float(10 * np.log10((np.pi * g.D / g.lam) ** 2 * eta_s * eta_t))


if __name__ == "__main__":
    prm = ReflectorParams()
    res = run_po(prm, progress=print)
    print(f"peak {res.peak_dbi:.2f} dBi at {res.peak_theta:.3f} deg, efficiency {res.efficiency * 100:.1f} %, "
          f"spillover {res.spillover_loss_db:.2f} dB, n_rho/n_phi = {res.n_rho}/{res.n_phi}, "
          f"{res.n_po_points} PO points, {res.elapsed_s:.1f} s")
    print(f"closed-form estimate: {analytic_peak_gain_dbi(prm):.2f} dBi")
