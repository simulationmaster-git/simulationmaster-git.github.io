"""
Physical-optics (PO) analysis of a single paraboloidal reflector.

Method:
  * PO induced current on a perfect conductor        J = 2 n x H_inc            [1, 2]
  * far field of the surface currents (radiation integral)
        E_far = -(j k zeta / 4 pi) * integral (J - (J.r)r) exp(j k r'.r) ds'    [1, 17]
  * symmetric reflector with the feed on the axis: azimuthal integral in closed form (bor_po.py)
  * otherwise (offset reflector, laterally displaced feed, or a manual grid) a polar grid: trapezoid
    rule in phi (periodic integrand) and Gauss-Legendre in rho, with the number of azimuthal points
    reduced towards the centre in proportion to sqrt(rho) [7]
  * adaptive choice of the grid density: the radial and azimuthal point counts are increased until the
    field at a set of test points changes by less than a requested tolerance; a result that does not
    reach the tolerance carries a warning
  * peak gain, beamwidth and first sidelobe from a separate fine cut through the main beam, so they do
    not depend on the angular step of the plotted cut
  * spillover from the power intercepted by the reflector; closed-form spillover / taper efficiency
    used as a cross-check [3, 14]
  * gain loss due to random surface errors [21]
  * co- and cross-polar components according to Ludwig's third definition [6]

Geometry: a paraboloid z = (x^2+y^2)/(4F) with its vertex at the origin, axis +z towards the feed,
circular rim of diameter D whose centre is displaced `offset` along x (offset = 0: symmetric
reflector).  The feed sits at the focus (0,0,F), or displaced from it by (feed_dx, feed_dy, feed_dz);
its axis points along the bisector of the cone subtended by the reflector at the focus.  An optional
central disc of diameter `blockage_cm` carries no current (null-field model of a feed or subreflector
blocking a symmetric reflector).

Feed: ideal linearly polarised (Ludwig-3 x-polarised) source with a Gaussian [15] or cos^q [1]
amplitude pattern, or a Gaussian beam from a Huygens source at a complex position [22].  The first two are
far-field patterns used at any distance (field ~ 1/r); the third is an exact solution of Maxwell's equations and is
the one to use for low cross-polar levels when a reflector is only a few wavelengths from the feed.
All are normalised to radiate 1 W.  All gains are therefore referred to the power
radiated by the feed (spillover included).

NumPy / SciPy, no GUI.  Lengths in m; angles in degrees at the API level, radians inside.

References (numbering as in README.md):
  [1] C. A. Balanis, Antenna Theory: Analysis and Design, 4th ed., Wiley, 2016.
  [2] R. E. Collin and F. J. Zucker, Antenna Theory, Parts 1 and 2, McGraw-Hill, 1969.
  [3] S. Silver (ed.), Microwave Antenna Theory and Design, MIT Rad. Lab. Series vol. 12, McGraw-Hill, 1949.
  [6] A. C. Ludwig, "The definition of cross polarization," IEEE Trans. Antennas Propag., vol. AP-21, no. 1, pp. 116-119, 1973.
  [7] P. J. Davis and P. Rabinowitz, Methods of Numerical Integration, 2nd ed., Academic Press, 1984.
  [14] P.-S. Kildal, "Factorization of the feed efficiency of paraboloids and Cassegrain antennas," IEEE Trans. Antennas Propag., vol. AP-33, no. 8, pp. 903-908, 1985.
  [15] P. F. Goldsmith, Quasioptical Systems: Gaussian Beam Quasioptical Propagation and Applications, IEEE Press, 1998.
  [17] J. A. Stratton, Electromagnetic Theory, McGraw-Hill, 1941.
  [22] G. A. Deschamps, "Gaussian beam as a bundle of complex rays," Electron. Lett., vol. 7, no. 23, pp. 684-685, 1971.
  [21] J. Ruze, "Antenna tolerance theory - a review," Proc. IEEE, vol. 54, no. 4, pp. 633-640, 1966.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Optional, Tuple

import numpy as np
from numpy.polynomial.legendre import leggauss

import bor_po as B
from bor_po import C0, ZETA0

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
    blockage_cm: float = 0.0           # diameter of a central blocked disc (symmetric reflector only)
    surface_rms_mm: float = 0.0        # rms surface error (Ruze gain loss; the pattern is not changed)
    # feed
    feed_type: str = "Gaussian"        # one of FEED_TYPES
    taper_db: float = 12.0             # E-field edge taper (dB below peak)
    taper_angle_deg: float = 0.0       # angle at which the taper applies; 0 -> reflector edge angle
    feed_dx_cm: float = 0.0            # feed displacement from the focus: lateral (beam scan) ...
    feed_dy_cm: float = 0.0
    feed_dz_cm: float = 0.0            # ... and axial (defocus), + = away from the reflector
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


FEED_TYPES = ["Gaussian", "Cosine-q", "Gaussian beam (exact)"]


# --------------------------------------------------------------------------- #
# geometry + feed
# --------------------------------------------------------------------------- #
class Geometry:
    a_hole = 0.0                                             # radius of the blocked central disc

    def __init__(self, p: ReflectorParams):
        if min(p.freq_ghz, p.diameter_cm, p.f_over_d) <= 0:
            raise ValueError("Frequency, diameter and f/D must be positive")
        self.p = p
        self.lam = C0 / (p.freq_ghz * 1e9)
        self.k = 2 * np.pi / self.lam
        self.D = p.diameter_cm / 100.0
        self.R = self.D / 2
        self.F = p.f_over_d * self.D
        self.x0 = p.offset_rel * self.D
        self.focus = np.array([0.0, 0.0, self.F])
        shift = np.array([p.feed_dx_cm, p.feed_dy_cm, p.feed_dz_cm]) / 100.0
        self.feed_pos = self.focus + shift
        self.feed_shift = float(np.linalg.norm(shift))
        self.symmetric = abs(self.x0) < 1e-12 and np.hypot(shift[0], shift[1]) < 1e-12
        if np.min(np.linalg.norm(self.feed_pos - [[0, 0, 0], [self.x0, 0, self.x0 ** 2 / (4 * self.F)]],
                                 axis=1)) < 0.5 * self.lam:
            raise ValueError("The feed is displaced onto the reflector")
        self.a_hole = p.blockage_cm / 200.0
        if not 0 <= self.a_hole < self.R:
            raise ValueError("The blockage diameter must be between 0 and the reflector diameter")
        if self.a_hole > 0 and self.x0 != 0:
            raise ValueError("Central blockage applies to a symmetric reflector (offset = 0)")

        # angles (from -z, seen from the focus) of the two rim points in the xz-plane.  2 atan(x / 2F) also
        # holds for deep dishes (f/D < 0.25), whose rim lies above the focus
        psi1, psi2 = (2 * np.arctan((self.x0 + s * self.R) / (2 * self.F)) for s in (-1, 1))
        self.half_angle = float(psi2 - psi1) / 2                           # rad
        tilt = (psi1 + psi2) / 2
        self.zf = np.array([np.sin(tilt), 0.0, -np.cos(tilt)])             # feed axis (towards reflector)
        self.yf = np.array([0.0, -1.0, 0.0])
        self.xf = np.cross(self.yf, self.zf)                               # x_f = y_f x z_f
        self._setup_feed()

    def main_profile(self, rho):
        rho = np.asarray(rho)
        return rho * rho / (4 * self.F), rho / (2 * self.F)

    # ---- feed ---------------------------------------------------------------------------------
    def _setup_feed(self):
        """Taper angle, cos^q exponent and normalisation; needs p and half_angle."""
        p = self.p
        if p.feed_type not in FEED_TYPES:
            raise ValueError(f"Unknown feed type '{p.feed_type}'")
        if p.taper_db < 0:
            raise ValueError("Edge taper must not be negative (dB below peak)")
        self.taper_angle = np.radians(p.taper_angle_deg) if p.taper_angle_deg > 0 else self.half_angle
        self.q = self.kb = None
        if p.feed_type == FEED_TYPES[2]:
            c = np.cos(self.taper_angle)
            own = -20 * np.log10(max((1 + c) / 2, 1e-9))                    # taper of the Huygens source alone
            if p.taper_db < own:
                raise ValueError(f"The Gaussian beam feed needs an edge taper of at least {own:.1f} dB here")
            self.kb = (p.taper_db - own) * np.log(10) / 20 / (1 - c)        # k x confocal distance
        if p.feed_type == "Cosine-q":
            if self.taper_angle > np.radians(89.0):
                raise ValueError(f"A cos^q feed does not radiate beyond 90 deg, but the taper is specified at "
                                 f"{np.degrees(self.taper_angle):.1f} deg.  Use the Gaussian feed, a larger f/D, or "
                                 f"a smaller taper angle.")
            self.q = -p.taper_db / (20 * np.log10(np.cos(self.taper_angle)))
        self._normalise_feed()

    def feed_amp(self, theta):
        theta = np.asarray(theta, dtype=float)
        if self.p.feed_type == "Cosine-q":
            c = np.clip(np.cos(theta), 0, None)
            return np.where(theta < np.pi / 2, c ** self.q, 0.0)
        if self.kb is not None:
            c = np.cos(theta)
            return (1 + c) / 2 * np.exp(-self.kb * (1 - c))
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

    def feed_EH(self, pts):
        """Incident field of the feed at points (n,3)."""
        if self.kb is not None:
            return self._beam_EH(pts)
        rv = pts - self.feed_pos
        d = np.linalg.norm(rv, axis=1)
        rhat = rv / d[:, None]
        E = self.feed_vector(rhat) * (np.exp(-1j * self.k * d) / d)[:, None]
        return E, np.cross(rhat, E) / ZETA0                                # spherical wave from the feed

    def feed_E(self, pts):
        return self.feed_EH(pts)[0]

    def feed_H(self, pts):
        return self.feed_EH(pts)[1]

    def _beam_EH(self, pts):
        """Crossed electric (x_f) and magnetic (y_f) dipoles at the complex point feed - j b z_f [22]."""
        k = self.k
        rv = pts - self.feed_pos + 1j * self.kb / k * self.zf
        r = np.sqrt(np.sum(rv * rv, axis=1))
        r = np.where(r.real < 0, -r, r)
        n = rv / r[:, None]
        jkr = 1j * k * r
        G = 0.5 * self.E0 * np.exp(-jkr - self.kb) / r                      # far field -> E0 F(theta) exp(-jkr)/r
        c1, c2 = 1 + 1 / jkr + 1 / jkr ** 2, -1 - 3 / jkr - 3 / jkr ** 2

        def dipole(p):                                                     # E, zeta H of an electric dipole
            return ((G * c1)[:, None] * p + (G * c2 * (n @ p))[:, None] * n,
                    -(G * (1 + 1 / jkr))[:, None] * np.cross(p, n))

        (Ex, Hx), (Ey, Hy) = dipole(self.xf), dipole(self.yf)
        return Ex - Hy, (Hx + Ey) / ZETA0                                  # duality for the magnetic dipole

    def feed_far(self, theta_deg, phi_deg):
        """Direct feed field in the far-field convention E exp(-jkr)/r (origin at the vertex)."""
        dirs = directions(theta_deg, phi_deg)
        return self.feed_vector(dirs) * np.exp(1j * self.k * (dirs @ self.feed_pos))[:, None]

    def feed_gain_dbi(self, theta_deg):
        th = np.radians(theta_deg)
        return 10 * np.log10(np.maximum(self.feed_directivity_peak * self.feed_amp(th) ** 2, 1e-30))


# --------------------------------------------------------------------------- #
# PO integration grid and currents
# --------------------------------------------------------------------------- #
def make_grid(n_rho: int, n_phi: int, R: float, thinning: bool, a: float = 0.0):
    """Gauss-Legendre in rho (n_rho rings), trapezoid in phi with sqrt(r/R) thinning of the azimuthal points,
    for the annulus a <= r <= R (a = radius of a central blocking hole).  r = rho (R - a) + a, Jacobian
    (R - a) r.  Returns r, phi, weights (weights exclude the |N| factor)."""
    xg, wg = leggauss(int(n_rho))
    rho, wr = (xg + 1) / 2, wg / 2
    rr, pp, ww = [], [], []
    for r, w in zip(rho, wr):
        rad = a + r * (R - a)                        # thin by the true radius: rings at the edge of a hole are not small
        nphi = int(round((max(n_phi, 10) - 10) * np.sqrt(rad / R))) + 10 if thinning else int(n_phi)
        ph = 2 * np.pi * np.arange(nphi) / nphi
        rr.append(np.full(nphi, rad))
        pp.append(ph)
        ww.append(np.full(nphi, w * (R - a) * rad * (2 * np.pi / nphi)))
    return np.concatenate(rr), np.concatenate(pp), np.concatenate(ww)


@dataclass
class Currents:
    pts: np.ndarray          # (n,3) integration points
    Jw: np.ndarray           # (n,3) complex, J * integration weight


def _reflector_samples(g: Geometry, n_rho: int, n_phi: int, thinning: bool, a: float):
    r, ph, w = make_grid(n_rho, n_phi, g.R, thinning, a)
    x = g.x0 + r * np.cos(ph)
    y = r * np.sin(ph)
    pts = np.stack([x, y, (x * x + y * y) / (4 * g.F)], axis=1)
    N = np.stack([-x / (2 * g.F), -y / (2 * g.F), np.ones_like(x)], axis=1)
    Nm = np.linalg.norm(N, axis=1)
    return pts, N / Nm[:, None], w * Nm                                    # normal towards the feed side


def po_currents(g: Geometry, n_rho: int, n_phi: int, thinning: bool) -> Currents:
    pts, n, w = _reflector_samples(g, n_rho, n_phi, thinning, g.a_hole)
    return Currents(pts, 2 * np.cross(n, g.feed_H(pts)) * w[:, None])      # J = 2 n x H [1, 2]


def spillover_efficiency(g: Geometry) -> float:
    """Fraction of the feed power (1 W) that hits the reflector, blocked part included."""
    pts, n, w = _reflector_samples(g, 64, 128, False, 0.0)
    E, H = g.feed_EH(pts)
    S = 0.5 * np.real(np.cross(E, np.conj(H)))                             # Poynting vector
    return float(np.sum(w * np.clip(-np.sum(S * n, axis=1), 0, None)))


def directions(theta_deg, phi_deg):
    th, ph = np.radians(np.asarray(theta_deg, float)), np.radians(phi_deg)
    return np.stack([np.sin(th) * np.cos(ph), np.sin(th) * np.sin(ph), np.cos(th)], axis=1)


def po_far_field(cur: Currents, k: float, dirs: np.ndarray, max_block: float = 1.5e6) -> np.ndarray:
    """E_far (n_obs,3) of the PO currents, convention E = E_far exp(-jkr)/r  (SI)."""
    I = np.empty((dirs.shape[0], 3), dtype=complex)
    Jr, Ji, pts = cur.Jw.real.copy(), cur.Jw.imag.copy(), k * cur.pts.T

    def work(sl):
        a = dirs[sl] @ pts
        c, s = np.cos(a), np.sin(a)
        I[sl] = (c @ Jr - s @ Ji) + 1j * (c @ Ji + s @ Jr)

    B.parallel_blocks(work, len(dirs), max(1, int(max_block // len(cur.pts))))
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
                  progress: Optional[Callable[[str], None]] = None, max_po: Optional[int] = None):
    """Returns n_rho, n_phi, converged.  The limit on the point count follows the electrical size."""
    tol = 10 ** (acc_db / 20)
    max_po = max_po or int(max(1500, 8 * g.k * g.R))
    ok = True

    def err(Ea, Eb):
        return np.max(np.abs(Ea - Eb)) / max(np.max(np.abs(Eb)), 1e-300)

    def search(which: str) -> int:
        nonlocal ok

        def f(n):
            return _field_at(g, n if which == "n_rho" else 10, n if which == "n_phi" else 10,
                             thinning, test_dirs)

        n, lo, ref = 10, None, None
        E_n = f(n)
        while True:
            E_2n = f(2 * n)
            if progress:
                progress(f"convergence {which}: {n} vs {2 * n}")
            if err(E_n, E_2n) < tol:
                ref, hi = E_2n, n
                break
            if 2 * n >= max_po:                  # accuracy not reached: best grid, and say so
                ok = False
                return 2 * n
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
    return n_rho, n_phi, ok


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
    efficiency: float                 # peak gain / (pi D / lambda)^2, without surface errors
    spillover_loss_db: float          # -10 log10(fraction of the feed power intercepted)
    spillover_eff: float
    hpbw_deg: Optional[float]
    first_sll_db: Optional[float]     # first sidelobe relative to peak (co-polar)
    cx_peak_dbi: float                # in the cut, |theta| <= 90 deg (behind the dish the feed itself is "cross-polar")
    n_rho: int
    n_phi: int                        # 0: azimuthal integral in closed form
    n_po_points: int
    elapsed_s: float
    geom: Geometry = field(repr=False, default=None)
    method: str = "PO"
    n_unknowns: int = 0               # MoM unknowns (0 for PO)
    max_sll_db: Optional[float] = None  # highest sidelobe within the plotted cut and 6 lambda/D of the beam
    ruze_loss_db: float = 0.0         # gain loss due to the rms surface error [21]
    warnings: Tuple[str, ...] = ()

    @property
    def net_gain_dbi(self) -> float:
        """Peak gain including the surface-error loss."""
        return self.peak_dbi - self.ruze_loss_db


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


def _sidelobes(fine, f_db, ipk, theta, co_db):
    """First and highest sidelobe (dB relative to the peak).  The first one comes from the fine cut; the
    highest one from the fine and the plotted cut outside the first nulls of the main beam."""
    n, first, null = len(f_db), None, {}
    for step in (+1, -1):
        i = ipk
        while 0 <= i + step < n and f_db[i + step] > f_db[ipk] - 3:
            i += step                                   # half-power point: ignores ripple on top of the beam
        while 0 <= i + step < n and f_db[i + step] <= f_db[i]:
            i += step                                   # descend to the first null
        null[step] = fine[i]
        while 0 <= i + step < n and f_db[i + step] >= f_db[i]:
            i += step                                   # climb to the first sidelobe peak
        if i != ipk and 0 < i < n - 1:
            first = max(-np.inf if first is None else first, float(f_db[i] - f_db[ipk]))
    out = np.concatenate([d[(t < null[-1]) | (t > null[+1])] for t, d in ((fine, f_db), (theta, co_db))])
    return first, (float(np.max(out) - f_db[ipk]) if len(out) and first is not None else None)


def run_po(p: ReflectorParams, progress: Optional[Callable[[str], None]] = None) -> Result:
    t0 = time.time()
    g = Geometry(p)
    say = progress or (lambda s: None)
    warn = []
    test = convergence_angles(g, p)

    if g.symmetric and p.auto_converge:                 # rings only, azimuthal integral in closed form
        def current(n):
            rings = B.make_rings(g.main_profile, g.a_hole, g.R, n)
            return B.po_current(rings, B.mode1_H(g.feed_H, rings))

        n, _, err_db, ok = B.refine(lambda n: [B.far_field(current(n[0]), g.k, test, p.phi_deg)],
                                    10 + 0.12 * g.k * g.R, p.field_accuracy_db, say)
        cur, n_rho, n_phi, n_pts = current(n[0]), int(n[0]), 0, int(n[0])
        scattered = lambda th: B.far_field(cur, g.k, th, p.phi_deg)
    else:
        ok = True
        if p.auto_converge:
            n_rho, n_phi, ok = auto_converge(g, directions(test, p.phi_deg), p.field_accuracy_db, p.thinning, say)
        else:
            n_rho, n_phi = int(p.n_rho), int(p.n_phi)
        say(f"PO currents on {n_rho} x {n_phi} grid ...")
        cur = po_currents(g, n_rho, n_phi, p.thinning)
        n_pts = len(cur.pts)
        scattered = lambda th: po_far_field(cur, g.k, directions(th, p.phi_deg))
    if not ok:
        warn.append(f"PO grid not converged to {p.field_accuracy_db:g} dB")

    def far(th):
        E = scattered(th)
        return E + g.feed_far(th, p.phi_deg) if p.add_feed_field else E

    say("far field ...")
    return summarize_cut(g, p, far, spillover_efficiency(g), n_rho, n_phi, n_pts, t0, "PO", 0, warn)


def cut_angles(p: ReflectorParams) -> np.ndarray:
    if p.theta_stop_deg <= p.theta_start_deg or p.n_points < 2:
        raise ValueError("The far-field cut needs theta stop > theta start and at least 2 points")
    return np.linspace(p.theta_start_deg, p.theta_stop_deg, int(p.n_points))


def beam_window(g: Geometry) -> Tuple[float, float]:
    """lambda/D in degrees, and the half-width (deg) of the range around boresight that holds the main beam."""
    u = float(np.degrees(g.lam / g.D))
    scan = np.degrees(np.arctan(getattr(g, "feed_shift", 0.0) / g.F))
    return u, float(min(6 * u + 1.5 * scan, 180.0))


def convergence_angles(g: Geometry, p: ReflectorParams) -> np.ndarray:
    """Test angles of the convergence procedure: the cut, widened if it is narrower than the main-beam window."""
    cut_angles(p)
    _, win = beam_window(g)
    th = np.linspace(p.theta_start_deg, p.theta_stop_deg, max(int(p.n_test_points), 3))
    return th if np.max(np.abs(th)) >= win else np.append(th, [-win, -win / 2, win / 2, win])


def summarize_cut(g, p, far: Callable, spill_eff, n_rho, n_phi, n_pts, t0, method, n_unknowns,
                  warn=()) -> Result:
    """Far field far(theta_deg) -> E (n,3) in the plane phi -> Result.  The pattern is sampled on the
    requested cut; peak gain, beamwidth and first sidelobe come from a fine cut through the main beam."""
    to_dbi = lambda e: 10 * np.log10(np.maximum(4 * np.pi * np.abs(e) ** 2 / (2 * ZETA0), 1e-30))
    theta = cut_angles(p)
    E = far(theta)
    co, cx = ludwig3(E, theta, p.phi_deg)
    tot = np.sqrt(np.sum(np.abs(E) ** 2, axis=1))

    def co_cut(th):
        return to_dbi(ludwig3(far(th), th, p.phi_deg)[0])

    u, win = beam_window(g)
    coarse = np.linspace(-win, win, 2 * int(np.ceil(win / (0.3 * u))) + 1)
    half = min(6 * u, 180.0)
    fine = coarse[np.argmax(co_cut(coarse))] + np.linspace(-half, half, 601)
    f_db = co_cut(fine)
    ipk = int(np.argmax(f_db))
    pk, th_pk = float(f_db[ipk]), float(fine[ipk])
    if 0 < ipk < len(fine) - 1:                         # parabolic refinement of the peak
        y0, y1, y2 = f_db[ipk - 1:ipk + 2]
        den = y0 - 2 * y1 + y2
        if den < 0:
            off = 0.5 * (y0 - y2) / den
            pk = float(y1 - 0.25 * (y0 - y2) * off)
            th_pk = float(fine[ipk] + off * (fine[1] - fine[0]))
    hp = _hpbw(fine, f_db, ipk)
    sll, max_sll = _sidelobes(fine, f_db, ipk, theta, to_dbi(co))

    warn = list(warn)
    step = theta[1] - theta[0]
    if hp is not None and step > hp / 4 and theta[0] <= th_pk <= theta[-1]:
        warn.append(f"plotted cut is coarse: step {step:.3g} deg for a {hp:.3g} deg beam (the figures here "
                    f"use a finer cut)")
    cx_db = to_dbi(cx)
    front = np.abs(theta) <= 90
    ruze = 10 / np.log(10) * (4 * np.pi * p.surface_rms_mm * 1e-3 / g.lam) ** 2
    if ruze > 3:
        warn.append("surface error is large compared with the wavelength; the Ruze loss is only indicative")
    eff = 10 ** (pk / 10) / (np.pi * g.D / g.lam) ** 2
    return Result(theta, to_dbi(co), cx_db, to_dbi(tot), pk, th_pk, float(eff),
                  float(-10 * np.log10(spill_eff)), float(spill_eff), hp, sll, float(np.max(cx_db[front] if front.any() else cx_db)),
                  n_rho, n_phi, n_pts, time.time() - t0, g, method, n_unknowns, max_sll, float(ruze), tuple(warn))


# --------------------------------------------------------------------------- #
# closed-form cross-check (aperture efficiency of a symmetric paraboloid)
# --------------------------------------------------------------------------- #
def analytic_peak_gain_dbi(p: ReflectorParams) -> float:
    """Spillover x taper (x blockage) efficiency estimate for a symmetric reflector with a rotationally
    symmetric linearly polarised feed at the focus (no depolarisation, no feed-field term)."""
    g = Geometry(p)
    th = np.linspace(2 * np.arctan(g.a_hole / (2 * g.F)), g.half_angle, 20001)
    thf = np.linspace(0, np.pi, 20001)
    num = _trapz(g.feed_amp(th) * np.tan(th / 2), th) ** 2
    den = _trapz(g.feed_amp(thf) ** 2 * np.sin(thf), thf)
    eta = 2 / np.tan(g.half_angle / 2) ** 2 * num / den
    return float(10 * np.log10((np.pi * g.D / g.lam) ** 2 * eta))


if __name__ == "__main__":
    prm = ReflectorParams()
    res = run_po(prm, progress=print)
    print(f"peak {res.peak_dbi:.2f} dBi at {res.peak_theta:.3f} deg, efficiency {res.efficiency * 100:.1f} %, "
          f"spillover {res.spillover_loss_db:.2f} dB, n_rho/n_phi = {res.n_rho}/{res.n_phi}, "
          f"{res.n_po_points} PO points, {res.elapsed_s:.2f} s")
    print(f"closed-form estimate: {analytic_peak_gain_dbi(prm):.2f} dBi")
