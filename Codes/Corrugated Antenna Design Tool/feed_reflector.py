"""
feed_reflector.py - step 3: a spherical-wave-expansion (SWE) feed illuminating the
physical-optics reflector of po_reflector.py.

It reuses your PO code unchanged (Geometry, make_grid, po_far_field, summarize_cut)
and only swaps the *incident field*:

    ideal feed (po_reflector.po_currents):  E from F(theta) / r,  H = r_hat x E / zeta
    SWE feed   (po_currents_swe, here):     E and H from the SWE, exact near field

Everything else (grid, radiation integral, Ludwig-3, efficiency, adaptive grid) is
identical, so results are directly comparable.

Frames
------
The SWE is defined in the feed frame (x_f, y_f, z_f) of Geometry: z_f = feed axis
(towards the reflector), x_f = E-plane polarisation (Ludwig-3 x-pol), as in the
horn solver. `z_pc` is the position of the feed's phase centre along z_f relative
to the SWE origin (the horn aperture centre); the feed is placed so that its phase
centre sits at the reflector focus.

Change `from po_reflector import ...` below if your module has another file name.
"""
import time
from typing import Callable, Optional

import numpy as np

from po_reflector import (Geometry, ReflectorParams, make_grid, po_far_field, directions,
                          summarize_cut, Currents, ZETA0, C0)
from swe import SWE

_trapz = getattr(np, "trapezoid", None) or np.trapz              # numpy < 2


# --------------------------------------------------------------------------- #
class SweFeed:
    """A SWE placed in a reflector Geometry."""

    def __init__(self, swe: SWE, geom: Geometry, z_pc: float = 0.0):
        s = swe.radiated_power()
        self.swe = SWE(swe.k, swe.n_max, swe.ms)       # private copy, scaled to 1 W
        self.swe.T1 = swe.T1 / np.sqrt(s)
        self.swe.T2 = swe.T2 / np.sqrt(s)
        self.g = geom
        self.z_pc = z_pc
        # SWE origin (horn aperture centre) in reflector coordinates
        self.origin = geom.focus - z_pc * geom.zf
        if abs(swe.k - geom.k) > 1e-6 * geom.k:
            raise ValueError(f"SWE frequency (k={swe.k:.4f}) differs from the reflector's (k={geom.k:.4f})")

    def _to_local(self, v):
        g = self.g
        return np.stack([v @ g.xf, v @ g.yf, v @ g.zf], axis=1)

    def _to_global(self, v):
        g = self.g
        return v[:, 0:1] * g.xf + v[:, 1:2] * g.yf + v[:, 2:3] * g.zf

    def fields(self, pts):
        """E, H phasors (global Cartesian) at reflector-coordinate points."""
        El, Hl = self.swe.fields(self._to_local(pts - self.origin))
        return self._to_global(El), self._to_global(Hl)

    def far_field_vec(self, dirs):
        """E_far (E = E_far e^{-jkr}/r) of the feed alone, referenced to the reflector origin."""
        dl = self._to_local(dirs)
        th = np.arccos(np.clip(dl[:, 2], -1, 1))
        ph = np.arctan2(dl[:, 1], dl[:, 0])
        Gt, Gp = self.swe.far_field(th, ph)
        ct, st, cp, sp = np.cos(th), np.sin(th), np.cos(ph), np.sin(ph)
        El = (Gt[:, None] * np.stack([ct * cp, ct * sp, -st], 1)
              + Gp[:, None] * np.stack([-sp, cp, np.zeros_like(sp)], 1))
        Ef = self._to_global(El) / self.swe.k
        return Ef * np.exp(1j * self.swe.k * (dirs @ self.origin))[:, None]


# --------------------------------------------------------------------------- #
def po_currents_swe(g: Geometry, feed: SweFeed, n_rho: int, n_phi: int, thinning: bool) -> Currents:
    r, ph, w = make_grid(n_rho, n_phi, g.R, thinning)
    x = g.x0 + r * np.cos(ph)
    y = r * np.sin(ph)
    z = (x * x + y * y) / (4 * g.F)
    pts = np.stack([x, y, z], axis=1)
    N = np.stack([-x / (2 * g.F), -y / (2 * g.F), np.ones_like(x)], axis=1)
    Nm = np.linalg.norm(N, axis=1)
    n = N / Nm[:, None]
    w = w * Nm

    E, H = feed.fields(pts)
    J = 2 * np.cross(n, H)                                         # PO current
    flux = -0.5 * np.real(np.sum(np.cross(E, np.conj(H)) * n, axis=1))   # Poynting flux into the surface
    spill = float(np.sum(w * np.clip(flux, 0, None)))              # W intercepted (feed radiates 1 W)
    return Currents(pts, J * w[:, None], spill)


def _auto_converge(builder, k, test_dirs, acc_db, progress=None, max_po=1500):
    """Same algorithm as po_reflector.auto_converge, for an arbitrary current builder."""
    tol = 10 ** (acc_db / 20)
    err = lambda a, b: np.max(np.abs(a - b)) / max(np.max(np.abs(b)), 1e-300)

    def search(which):
        f = lambda n: po_far_field(builder(n if which == "n_rho" else 10,
                                           n if which == "n_phi" else 10), k, test_dirs)
        n, lo = 10, None
        E_n = f(n)
        while True:
            E_2n = f(2 * n)
            if progress:
                progress(f"convergence {which}: {n} vs {2 * n}")
            if err(E_n, E_2n) < tol or 2 * n >= max_po:
                ref, hi = E_2n, n
                break
            lo, n, E_n = n, 2 * n, E_2n
        if lo is None:
            return 10
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if err(f(mid), ref) < tol:
                hi = mid
            else:
                lo = mid
        return hi

    n_rho = search("n_rho")
    n_phi = search("n_phi")
    return n_rho, n_phi


def run_po_swe(p: ReflectorParams, swe: SWE, z_pc: float = 0.0,
               progress: Optional[Callable[[str], None]] = None):
    """Far-field cut of reflector + SWE feed. Returns a po_reflector.Result."""
    t0 = time.time()
    g = Geometry(p)
    say = progress or (lambda s: None)
    feed = SweFeed(swe, g, z_pc)
    theta = np.linspace(p.theta_start_deg, p.theta_stop_deg, int(p.n_points))
    dirs = directions(theta, p.phi_deg)
    builder = lambda nr, nphi: po_currents_swe(g, feed, nr, nphi, p.thinning)

    if p.auto_converge:
        n_test = int(min(max(p.n_test_points, 3), len(theta)))
        idx = np.unique(np.round(np.linspace(0, len(theta) - 1, n_test)).astype(int))
        n_rho, n_phi = _auto_converge(builder, g.k, dirs[idx], p.field_accuracy_db, say)
    else:
        n_rho, n_phi = int(p.n_rho), int(p.n_phi)

    say(f"PO currents on {n_rho} x {n_phi} grid ...")
    cur = builder(n_rho, n_phi)
    n_pts = cur.pts.shape[0]
    E = np.empty((len(theta), 3), dtype=complex)
    block = max(1, int(4e6 // n_pts))
    for i in range(0, len(theta), block):
        E[i:i + block] = po_far_field(cur, g.k, dirs[i:i + block])
    if p.add_feed_field:
        E = E + feed.far_field_vec(dirs)
    return summarize_cut(g, p, theta, E, cur.spill_power, n_rho, n_phi, n_pts, t0, "PO+SWE", 0)


# --------------------------------------------------------------------------- #
def phase_center(swe: SWE, theta_max_deg: float, n=201):
    """Phase centre z (m, along the feed axis from the SWE origin) fitted over
    |theta| <= theta_max, separately for the E and H planes. Returns (z_E, z_H).
    Model: arg G(theta) = c + k z cos(theta), amplitude-weighted least squares."""
    th = np.radians(np.linspace(0, theta_max_deg, n))
    out = []
    for phi, comp in ((0.0, 0), (np.pi / 2, 1)):
        G = swe.far_field(th, np.full_like(th, phi))[comp]
        psi = np.unwrap(np.angle(G))
        w = np.abs(G) ** 2
        A = np.stack([np.ones_like(th), swe.k * np.cos(th)], 1)
        coef = np.linalg.lstsq(A * np.sqrt(w)[:, None], psi * np.sqrt(w), rcond=None)[0]
        out.append(float(coef[1]))
    return tuple(out)


def cone_power_fraction(swe: SWE, theta_edge_rad: float, n=2001):
    """Fraction of the radiated power inside the cone theta <= theta_edge (axisymmetric
    feed axis = z of the SWE). Independent cross-check of the intercepted-power spillover."""
    th = np.linspace(0, np.pi, n)
    phis = 2 * np.pi * np.arange(16) / 16
    TH, PH = np.meshgrid(th, phis, indexing="ij")
    Gt, Gp = swe.far_field(TH, PH)
    U = (np.abs(Gt) ** 2 + np.abs(Gp) ** 2).mean(axis=1) * 2 * np.pi * np.sin(th)
    tot = _trapz(U, th)
    m = th <= theta_edge_rad
    return float(_trapz(U[m], th[m]) / tot)
