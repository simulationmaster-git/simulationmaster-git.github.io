"""
Method of Moments (MoM) for a rotationally symmetric reflector - body-of-revolution (BoR) EFIE.

Formulation:
  * PEC electric-field integral equation (EFIE) in mixed-potential form [8, 11], with the gradient
    moved onto the testing function so that only the free-space Green's function appears
  * Galerkin testing: testing functions = basis functions [8]
  * body-of-revolution (BoR) formulation: a generatrix curve rotated about the z-axis with an
    azimuthal mode expansion [9, 10]
  * direct (LU) solution of Z I = V

Why BoR: a dense 3-D MoM of a 50-wavelength dish needs ~60 000 unknowns (tens of GB).  With a
symmetric reflector and the feed on the axis, the x-polarised field has pure azimuthal dependence
cos(phi) / sin(phi) (m = 1), so only the generatrix is meshed: ~1 000 unknowns for 50 lambda.

Unknowns (m = 1, "even" parity for x-polarised excitation):
    J = (f(l)/rho) cos(phi) t_hat  +  g(l) sin(phi) phi_hat
f and g are piecewise-linear (hat) functions of arc length l along the generatrix.  f = 0 at the two
ends (no current across the free edge / through the axis), g is free at the ends.

Ring (azimuthal) integrals of the Green's function are evaluated with the 1/R part in closed form
(complete elliptic integrals) and the smooth remainder (exp(-jkR)-1)/R by the periodic trapezoid rule.
Weak (logarithmic) singularities in the arc-length integrals use graded Gauss quadrature.

Everything is SI; the e^{+j w t} convention of po_reflector.py is used.

References (numbering as in README.md):
  [8] R. F. Harrington, Field Computation by Moment Methods, Macmillan, 1968.
  [9] J. R. Mautz and R. F. Harrington, "Radiation and scattering from bodies of revolution," Appl. Sci. Res., vol. 20, pp. 405-435, 1969.
  [10] M. G. Andreasen, "Scattering from bodies of revolution," IEEE Trans. Antennas Propag., vol. AP-13, no. 2, pp. 303-310, 1965.
  [11] S. M. Rao, D. R. Wilton and A. W. Glisson, "Electromagnetic scattering by surfaces of arbitrary shape," IEEE Trans. Antennas Propag., vol. AP-30, no. 3, pp. 409-418, 1982.
  [12] M. Abramowitz and I. A. Stegun, Handbook of Mathematical Functions, National Bureau of Standards, 1964 (ch. 17, elliptic integrals).
  [13] C. F. Bohren and D. R. Huffman, Absorption and Scattering of Light by Small Particles, Wiley, 1983.
  [20] E. Jorgensen, J. L. Volakis, P. Meincke and O. Breinbjerg, "Higher order hierarchical Legendre basis functions for electromagnetic modeling," IEEE Trans. Antennas Propag., vol. 52, no. 11, pp. 2985-2995, 2004.
Basis functions are low-order (piecewise-linear); higher-order hierarchical bases [20] would need fewer unknowns.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np
from numpy.polynomial.legendre import leggauss
from scipy.special import ellipe, ellipkm1, jv

from po_reflector import (ZETA0, Geometry, ReflectorParams, Result, directions, ludwig3,
                          summarize_cut)

PI = np.pi


# --------------------------------------------------------------------------- #
# generatrix meshes
# --------------------------------------------------------------------------- #
@dataclass
class BoRMesh:
    """Generatrix polyline.  Several bodies can be chained in one mesh: the segment joining two bodies
    is flagged in `skip` and carries no current (no unknowns, no quadrature)."""
    rho: np.ndarray        # node radii  (Ns+1)
    z: np.ndarray          # node z      (Ns+1)
    skip: Optional[np.ndarray] = None

    def __post_init__(self):
        d_rho, d_z = np.diff(self.rho), np.diff(self.z)
        self.h = np.hypot(d_rho, d_z)          # segment lengths
        self.rl = d_rho / self.h               # tangent components (rho, z)
        self.zl = d_z / self.h
        self.Ns = len(self.h)
        self.skip = np.zeros(self.Ns, bool) if self.skip is None else np.asarray(self.skip, bool)
        ok = np.zeros(self.Ns + 1, bool)                      # f-hat valid at interior nodes of a body
        ok[1:-1] = ~self.skip[:-1] & ~self.skip[1:]
        self.fidx = np.where(ok, np.cumsum(ok) - 1, -1)
        self.nf = int(ok.sum())
        self.n_unknowns = self.nf + (self.Ns + 1)


def parabola_mesh(F: float, R: float, lam: float, seg_per_lambda: float) -> BoRMesh:
    """Equal-arc-length nodes on z = rho^2/(4F), 0 <= rho <= R."""
    x = np.linspace(0.0, R, 20001)
    q = x / (2 * F)
    s = 0.5 * x * np.sqrt(1 + q * q) + F * np.log(q + np.sqrt(1 + q * q))
    ns = max(8, int(np.ceil(s[-1] / lam * seg_per_lambda)))
    xn = np.interp(np.linspace(0.0, s[-1], ns + 1), s, x)
    return BoRMesh(xn, xn * xn / (4 * F))


def sphere_mesh(a: float, ns: int) -> BoRMesh:
    th = np.linspace(0.0, PI, ns + 1)
    return BoRMesh(a * np.sin(th), a * np.cos(th))


# --------------------------------------------------------------------------- #
# ring integrals of the Green's function
# --------------------------------------------------------------------------- #
_C = {0: 2 * PI, 2: PI, 4: 3 * PI / 4, 6: 5 * PI / 8, 8: 35 * PI / 64, 10: 63 * PI / 128, 12: 231 * PI / 512}
_BIN = [1.0, 0.5, 0.375, 0.3125, 0.2734375, 0.24609375, 0.2255859375]   # binom(2j,j)/4^j


def _cpow(j):                                   # integral of cos^j over one period
    return _C.get(j, 0.0)


def _static_series(A, eps):
    """J_n = int_0^{2pi} cos(n phi)/R dphi for n = 0,1,2 by series in eps = B/A (small eps)."""
    J0 = J1 = J2 = 0.0
    for j, c in enumerate(_BIN):
        e = eps ** j * c
        J0 = J0 + e * _cpow(j)
        J1 = J1 + e * _cpow(j + 1)
        J2 = J2 + e * (2 * _cpow(j + 2) - _cpow(j))
    s = 1 / np.sqrt(A)
    return J0 * s, J1 * s, J2 * s


def ring_integrals(rho, rhop, dz, k, nh):
    """P_c, P_cc, P_ss = int_0^{2pi} {cos D, cos^2 D, sin^2 D} exp(-jkR)/(4 pi R) dD,
    R^2 = rho^2 + rho'^2 - 2 rho rho' cos D + dz^2.  Arrays of equal shape in, same shape out."""
    A = rho ** 2 + rhop ** 2 + dz ** 2
    B = 2 * rho * rhop
    S = (rho + rhop) ** 2 + dz ** 2
    m1 = ((rho - rhop) ** 2 + dz ** 2) / S                       # 1 - kappa^2, no cancellation
    K = ellipkm1(m1)
    E = ellipe(1 - m1)
    sq = np.sqrt(S)
    eps = B / A
    small = eps < 2e-2
    Bs = np.where(small, 1.0, B)
    J0 = 4 * K / sq
    J1 = 4 / (Bs * sq) * (A * K - S * E)
    J2 = (4 * A * J1 - Bs * J0) / (3 * Bs)
    if np.any(small):
        s0, s1, s2 = _static_series(A, np.where(small, eps, 0.0))
        J0 = np.where(small, s0, J0)
        J1 = np.where(small, s1, J1)
        J2 = np.where(small, s2, J2)
    Pc_s = J1 / (4 * PI)
    Pcc_s = (J0 + J2) / (8 * PI)
    P0_s = J0 / (4 * PI)

    # smooth remainder (exp(-jkR) - 1)/R, trapezoid in phi on [0, pi] (even integrand) x 2
    ph = np.linspace(0.0, PI, nh + 1)
    w = np.full(nh + 1, PI / nh)
    w[0] *= 0.5
    w[-1] *= 0.5
    cp = np.cos(ph)
    R = np.sqrt(np.maximum(A[..., None] - B[..., None] * cp, 1e-300))
    g = (np.exp(-1j * k * R) - 1.0) / R / (4 * PI)
    wg = 2 * w * g
    D0 = wg.sum(-1)
    Dc = (wg * cp).sum(-1)
    Dcc = (wg * cp * cp).sum(-1)
    Pc, Pcc, P0 = Pc_s + Dc, Pcc_s + Dcc, P0_s + D0
    return Pc, Pcc, P0 - Pcc


# --------------------------------------------------------------------------- #
# quadrature rules on a pair of segments (local coordinates u in [0,1])
# --------------------------------------------------------------------------- #
def _gauss01(n):
    x, w = leggauss(n)
    return (x + 1) / 2, w / 2


def _tensor_rule(n):
    x, w = _gauss01(n)
    return np.repeat(x, n), np.tile(x, n), np.repeat(w, n) * np.tile(w, n)


def _self_rule(no=8, ni=8, p=4):
    t, wt = _gauss01(no)
    s = t * t * (3 - 2 * t)                                   # grade towards both ends
    ws = wt * 6 * t * (1 - t)
    xi, wi = _gauss01(ni)
    U, U2, W = [], [], []
    for sv, wo in zip(s, ws):
        for L, sg in ((sv, -1.0), (1 - sv, +1.0)):
            d = L * xi ** p
            U.append(np.full(ni, sv))
            U2.append(sv + sg * d)
            W.append(wo * wi * L * p * xi ** (p - 1))
    return np.concatenate(U), np.concatenate(U2), np.concatenate(W)


def _adjacent_rule(n=8, p=3):
    x, w = _gauss01(n)
    u = 1 - x ** p                                            # towards u = 1 on segment a
    wu = w * p * x ** (p - 1)
    u2 = x ** p                                               # towards u' = 0 on segment a+1
    wu2 = w * p * x ** (p - 1)
    return np.repeat(u, n), np.tile(u2, n), np.repeat(wu, n) * np.tile(wu2, n)


# --------------------------------------------------------------------------- #
# system matrix
# --------------------------------------------------------------------------- #
def assemble(mesh: BoRMesh, k: float, progress: Optional[Callable[[str], None]] = None,
             nphi_near: Optional[float] = None, nphi_far: Optional[float] = None) -> np.ndarray:
    """System matrix.  nphi_near/nphi_far: azimuthal samples per (k*rho) for near (|a-b|<=3 segments) and
    far segment pairs.  The (exp(-jkR)-1)/R remainder has a cusp at zero azimuth separation, so the
    trapezoid needs several times the Nyquist-style count; the defaults grow with the mesh density."""
    spl = 2 * PI / (k * float(np.mean(mesh.h)))                 # segments per wavelength
    nphi_near = nphi_near or max(10.0, 0.7 * spl)
    nphi_far = nphi_far or max(3.0, 0.2 * spl)
    Ns, nf = mesh.Ns, mesh.nf
    nu = mesh.n_unknowns
    Z = np.zeros((nu, nu), dtype=complex)
    rho, zc, h, rl, zl = mesh.rho, mesh.z, mesh.h, mesh.rl, mesh.zl
    coef = 1j * k * ZETA0 * PI
    ik2 = 1.0 / k ** 2

    def fi(node):                                    # f-hat index (-1 where no f-hat exists)
        return mesh.fidx[np.asarray(node)]

    def gi(node):
        return nf + np.asarray(node)

    def add(rows, cols, vals):
        rows = np.broadcast_to(np.asarray(rows), vals.shape)
        cols = np.broadcast_to(np.asarray(cols), vals.shape)
        m = (rows >= 0) & (cols >= 0)
        np.add.at(Z, (rows[m], cols[m]), vals[m])

    far_u, far_u2, far_w = _tensor_rule(3)
    mid_u, mid_u2, mid_w = _tensor_rule(5)
    adj = _adjacent_rule()
    slf = _self_rule()

    skip = mesh.skip
    for a in range(Ns):
        if progress and a % 20 == 0:
            progress(f"MoM matrix fill {a}/{Ns}")
        if skip[a]:
            continue
        krho = k * max(rho[a], rho[a + 1])
        nh_near = int(nphi_near * krho) // 2 + 16
        nh_far = int(nphi_far * krho) // 2 + 16
        ha, rla, zla = h[a], rl[a], zl[a]
        groups = [(np.array([a]), slf)]
        if a + 1 < Ns and not skip[a + 1]:
            groups.append((np.array([a + 1]), adj))
        for dl in (2, 3):
            if a + dl < Ns and not skip[a + dl]:
                groups.append((np.array([a + dl]), (mid_u, mid_u2, mid_w)))
        if a + 4 < Ns:
            far_b = np.arange(a + 4, Ns)
            far_b = far_b[~skip[far_b]]
            if len(far_b):
                groups.append((far_b, (far_u, far_u2, far_w)))

        for bs, (u, u2, wq) in groups:
            nb = len(bs)
            U = np.broadcast_to(u, (nb, len(u)))
            U2 = np.broadcast_to(u2, (nb, len(u2)))
            Wq = np.broadcast_to(wq, (nb, len(wq)))
            hb, rlb, zlb = h[bs], rl[bs], zl[bs]
            rp = rho[a] + U * (rho[a + 1] - rho[a])
            zp = zc[a] + U * (zc[a + 1] - zc[a])
            rq = rho[bs][:, None] + U2 * (rho[bs + 1] - rho[bs])[:, None]
            zq = zc[bs][:, None] + U2 * (zc[bs + 1] - zc[bs])[:, None]
            Pc, Pcc, Pss = ring_integrals(rp, rq, zp - zq, k, nh_far if nb > 1 else nh_near)
            hA = (1 - U, U)
            hB = (1 - U2, U2)
            dA = (-1 / ha, 1 / ha)
            dB = (-1 / hb, 1 / hb)
            sumWPc = (Wq * Pc).sum(1)
            pref = coef * ha * hb
            mirror = not (nb == 1 and bs[0] == a)
            for al in (0, 1):
                for be in (0, 1):
                    hh = Wq * hA[al] * hB[be]
                    ff = pref * ((hh * (rla * rlb[:, None] * Pcc + zla * zlb[:, None] * Pc)).sum(1)
                                 - ik2 * dA[al] * dB[be] * sumWPc)
                    fg = pref * (-rla * (hh * rq * Pss).sum(1)
                                 - ik2 * dA[al] * (Wq * hB[be] * Pc).sum(1))
                    gf = pref * (-rlb * (hh * rp * Pss).sum(1)
                                 - ik2 * dB[be] * (Wq * hA[al] * Pc).sum(1))
                    gg = pref * (hh * (rp * rq * Pcc - ik2 * Pc)).sum(1)
                    ia_f, ia_g = int(fi(a + al)), int(gi(a + al))
                    jb_f, jb_g = fi(bs + be), gi(bs + be)
                    add(ia_f, jb_f, ff)
                    add(ia_f, jb_g, fg)
                    add(ia_g, jb_f, gf)
                    add(ia_g, jb_g, gg)
                    if mirror:
                        add(jb_f, ia_f, ff)
                        add(jb_g, ia_f, fg)
                        add(jb_f, ia_g, gf)
                        add(jb_g, ia_g, gg)
    return Z


def excitation(mesh: BoRMesh, incident: Callable, ng: int = 3) -> np.ndarray:
    """V = <T, E_inc>.  `incident(rho, z)` returns the m=1 mode amplitudes (E_rho_c, E_phi_s, E_z_c)
    with E = E_rho_c cos(phi) rho_hat + E_phi_s sin(phi) phi_hat + E_z_c cos(phi) z_hat."""
    Ns, nf = mesh.Ns, mesh.nf
    V = np.zeros(mesh.n_unknowns, dtype=complex)
    x, w = _gauss01(ng)
    for a in range(Ns):
        if mesh.skip[a]:
            continue
        r = mesh.rho[a] + x * (mesh.rho[a + 1] - mesh.rho[a])
        z = mesh.z[a] + x * (mesh.z[a + 1] - mesh.z[a])
        Er, Ep, Ez = incident(r, z)
        tf = mesh.rl[a] * Er + mesh.zl[a] * Ez
        tg = r * Ep
        for al, hat in ((0, 1 - x), (1, x)):
            node = a + al
            if mesh.fidx[node] >= 0:
                V[mesh.fidx[node]] += PI * mesh.h[a] * np.sum(w * hat * tf)
            V[nf + node] += PI * mesh.h[a] * np.sum(w * hat * tg)
    return V


# --------------------------------------------------------------------------- #
# far field of the solved currents
# --------------------------------------------------------------------------- #
def far_field(mesh: BoRMesh, I: np.ndarray, k: float, theta_deg, phi_deg: float, ng: int = 4) -> np.ndarray:
    """E_far (n,3) at directions (theta, phi) [signed theta allowed], E = E_far exp(-jkr)/r."""
    Ns, nf = mesh.Ns, mesh.nf
    If = np.where(mesh.fidx >= 0, I[np.maximum(mesh.fidx, 0)], 0.0)   # f at nodes 0..Ns
    Ig = I[nf:]
    x, w = _gauss01(ng)
    segs = np.arange(Ns)
    rho = (mesh.rho[segs][:, None] + x * (mesh.rho[segs + 1] - mesh.rho[segs])[:, None]).ravel()
    zz = (mesh.z[segs][:, None] + x * (mesh.z[segs + 1] - mesh.z[segs])[:, None]).ravel()
    f = (If[segs][:, None] * (1 - x) + If[segs + 1][:, None] * x).ravel()
    g = (Ig[segs][:, None] * (1 - x) + Ig[segs + 1][:, None] * x).ravel()
    wt = (np.where(mesh.skip, 0.0, mesh.h)[:, None] * w).ravel()
    rl = np.repeat(mesh.rl, ng)
    zl = np.repeat(mesh.zl, ng)

    th = np.radians(np.asarray(theta_deg, float))
    ph = np.radians(phi_deg)
    c2, s2, cph = np.cos(2 * ph), np.sin(2 * ph), np.cos(ph)
    out = np.empty((len(th), 3), dtype=complex)
    block = max(1, int(3e6 // len(rho)))
    for i in range(0, len(th), block):
        t = th[i:i + block][:, None]
        arg = k * rho[None, :] * np.sin(t)
        J0, J1, J2 = jv(0, arg), jv(1, arg), jv(2, arg)
        ph_z = np.exp(1j * k * zz[None, :] * np.cos(t)) * wt[None, :]
        Ix = (PI * (f * rl * (J0 - J2 * c2) - rho * g * (J0 + J2 * c2)) * ph_z).sum(1)
        Iy = (-PI * s2 * (f * rl + rho * g) * J2 * ph_z).sum(1)
        Iz = (2j * PI * cph * f * zl * J1 * ph_z).sum(1)
        out[i:i + block] = np.stack([Ix, Iy, Iz], axis=1)
    d = directions(theta_deg, phi_deg)
    Ip = out - np.sum(out * d, axis=1)[:, None] * d
    return -1j * k * ZETA0 / (4 * PI) * Ip


# --------------------------------------------------------------------------- #
# feed excitation of the reflector
# --------------------------------------------------------------------------- #
def feed_incident(g: Geometry, n_az: int = 8) -> Callable:
    k = g.k

    def incident(rho, z):
        Er = np.zeros(len(rho), complex)
        Ep = np.zeros(len(rho), complex)
        Ez = np.zeros(len(rho), complex)
        for m in range(n_az):
            ph = 2 * PI * m / n_az
            c, s = np.cos(ph), np.sin(ph)
            pts = np.stack([rho * c, rho * s, z], axis=1)
            rv = pts - g.focus
            dist = np.linalg.norm(rv, axis=1)
            E = g.feed_vector(rv / dist[:, None]) * (np.exp(-1j * k * dist) / dist)[:, None]
            e_rho = E[:, 0] * c + E[:, 1] * s
            e_phi = -E[:, 0] * s + E[:, 1] * c
            Er += e_rho * c
            Ep += e_phi * s
            Ez += E[:, 2] * c
        f = 2.0 / n_az
        return f * Er, f * Ep, f * Ez

    return incident


def solve(mesh: BoRMesh, k: float, incident: Callable, progress=None, nphi_near: Optional[float] = None,
          nphi_far: Optional[float] = None) -> np.ndarray:
    Z = assemble(mesh, k, progress, nphi_near, nphi_far)
    V = excitation(mesh, incident)
    if progress:
        progress(f"MoM solve ({mesh.n_unknowns} unknowns)")
    return np.linalg.solve(Z, V)


# --------------------------------------------------------------------------- #
# complete run for the reflector (same Result as the PO run)
# --------------------------------------------------------------------------- #
def run_mom(p: ReflectorParams, seg_per_lambda: Optional[float] = None, progress=None) -> Result:
    if abs(p.offset_rel) > 1e-12:
        raise ValueError("The BoR MoM needs a rotationally symmetric reflector (offset = 0).")
    t0 = time.time()
    say = progress or (lambda s: None)
    g = Geometry(p)
    seg_per_lambda = seg_per_lambda or p.mom_seg_per_lambda
    mesh = parabola_mesh(g.F, g.R, g.lam, seg_per_lambda)
    I = solve(mesh, g.k, feed_incident(g), say)

    theta = np.linspace(p.theta_start_deg, p.theta_stop_deg, int(p.n_points))
    say("MoM far field ...")
    E = far_field(mesh, I, g.k, theta, p.phi_deg)
    dirs = directions(theta, p.phi_deg)
    if p.add_feed_field:
        E = E + g.feed_vector(dirs) * np.exp(1j * g.k * (dirs @ g.focus))[:, None]

    # power hitting the reflector = feed power inside the cone subtended by the reflector
    th = np.linspace(0, np.pi, 20001)
    th_in = np.linspace(0, g.half_angle, 20001)
    spill = _trapz(g.feed_amp(th_in) ** 2 * np.sin(th_in), th_in) / _trapz(g.feed_amp(th) ** 2 * np.sin(th), th)
    return summarize_cut(g, p, theta, E, float(spill), 0, 0, mesh.n_unknowns, t0, "MoM", mesh.n_unknowns)


_trapz = getattr(np, "trapezoid", None) or np.trapz
