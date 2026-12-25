"""
mom_bor.py - body-of-revolution (BoR) method of moments for perfectly conducting surfaces of
revolution (reflectors, subreflectors, spheres ...) excited by fields with a single azimuthal
harmonic exp(j m phi) (for an x-polarised feed: m = +1 and m = -1).

Formulation (time dependence exp(+j w t))
-----------------------------------------
Surface current on a profile curve (rho(t), z(t)), arclength t, tangent (t_rho, t_z):
    J = [ J_t(t) t_hat + J_phi(t) phi_hat ] exp(j m phi)
Basis (Mautz & Harrington):  J_t = a_i T_i(t)/rho  (triangle T_i on the two segments around an interior
node i: the normal current rho J_t is continuous, the edge/axis nodes carry no unknown),
J_phi = b_j P_j(t)  (pulse on segment j).  Galerkin testing with the same functions
(with exp(-j m phi)); the EFIE matrix is

    Z = j w mu 2pi  int int rho rho' [ w . J ]  K  -  (j / w eps) 2pi int int rho rho' (div w)(div J) I0

where the azimuthal integrals over psi = phi' - phi of the Green's function are
    I0 = int cos(m psi) G dpsi,  Ic = int cos(m psi) cos(psi) G dpsi,  Is = int sin(m psi) sin(psi) G dpsi.
The 1/R part of G is integrated in closed form with toroidal (Legendre Q_{n-1/2}) functions from complete
elliptic integrals; the smooth remainder (e^{-jkR}-1)/R with Gauss quadrature. The logarithmic
singularity of the profile integrals is handled by hierarchical panel refinement toward the diagonal
and adjacent corners.

Any set of azimuthal orders can be solved (fill_many): the field of a horn that stands beside the axis or is tilted contains orders
-M ... M (BorMoM.orders finds M).  For |m| > 1 the static part is extracted with I0(m = 0) only, because (cos(m psi) - 1) / R is bounded.

Several disjoint pieces (e.g. main reflector + subreflector) are solved together, so multiple scattering
between them is included.
"""
import os
import time
from typing import Callable, List, Optional

import numpy as np
from scipy.special import ellipe, ellipk, gamma, hyp2f1, j0, j1, jv

C0 = 299792458.0
MU0 = 4e-7 * np.pi
EPS0 = 1.0 / (MU0 * C0 ** 2)
ETA0 = MU0 * C0


# --------------------------------------------------------------------------
# azimuthal integrals of the Green's function
# --------------------------------------------------------------------------
def _Q_half(n, x):
    """Toroidal Legendre function Q_{n-1/2}(x) for x >= 1, n = 0, 1, 2 (vectorised)."""
    x = np.asarray(x, float)
    k2 = 2.0 / (x + 1.0)
    K = ellipk(k2)
    q0 = np.sqrt(k2) * K                                     # Q_{-1/2}
    if n == 0:
        return q0
    E = ellipe(k2)
    q1_closed = x * np.sqrt(k2) * K - np.sqrt(2.0 * (x + 1.0)) * E     # Q_{1/2}
    nu = 0.5
    big = x > 20.0                                           # closed form cancels for large x: use the series
    xs = np.where(big, x, 21.0)
    q1_series = (np.sqrt(np.pi) * gamma(nu + 1) / (gamma(nu + 1.5) * (2 * xs) ** (nu + 1))
                 * hyp2f1((nu + 1) / 2, (nu + 2) / 2, nu + 1.5, 1.0 / xs ** 2))
    q1 = np.where(big, q1_series, q1_closed)
    if n == 1:
        return q1
    nu = 1.5
    q2_closed = (2 * x * q1 - 0.5 * q0) / 1.5                # recurrence (stable for moderate x)
    q2_series = (np.sqrt(np.pi) * gamma(nu + 1) / (gamma(nu + 1.5) * (2 * xs) ** (nu + 1))
                 * hyp2f1((nu + 1) / 2, (nu + 2) / 2, nu + 1.5, 1.0 / xs ** 2))
    return np.where(big, q2_series, q2_closed)


_PSI_CACHE = {}


def psi_rule(npsi):
    """Gauss-Legendre nodes/weights on [0, pi]."""
    if npsi not in _PSI_CACHE:
        x, w = np.polynomial.legendre.leggauss(npsi)
        _PSI_CACHE[npsi] = (0.5 * np.pi * (x + 1.0), 0.5 * np.pi * w)
    return _PSI_CACHE[npsi]


def npsi_needed(k, rho_max, rhop_max=None, minimum=20):
    """Gauss nodes on [0,pi] for the smooth part exp(-jkR): its phase varies by ~2 k sqrt(rho rho')
    over the half range, so about k sqrt(rho rho') + margin nodes are needed (rounded to a few sizes)."""
    rp = rho_max if rhop_max is None else rhop_max
    need = int(np.ceil(k * np.sqrt(max(rho_max * rp, 0.0)) * 1.0)) + 16
    for n in (20, 32, 48, 64, 96, 128, 192, 256, 384, 512, 768, 1024, 1536, 2048):
        if n >= max(need, minimum):
            return n
    return 3072


def azimuthal_kernels(rho, z, rhop, zp, m, k, npsi=None):
    """(I0, Ic, Is) for arrays of point pairs (all broadcastable). m integer (may be negative).
    npsi: Gauss nodes for the smooth remainder (default: adapted to k sqrt(rho rho'))."""
    if npsi is None:
        npsi = npsi_needed(k, float(np.max(rho)), float(np.max(rhop)))
    _PSI, _PSIW = psi_rule(npsi)
    rho, z, rhop, zp = np.broadcast_arrays(*(np.asarray(a, float) for a in (rho, z, rhop, zp)))
    d = 2.0 * rho * rhop
    dl2 = (rho - rhop) ** 2 + (z - zp) ** 2
    x = 1.0 + dl2 / np.maximum(d, 1e-300)
    pref = (2.0 * np.sqrt(2.0) / np.sqrt(np.maximum(d, 1e-300))) / (4 * np.pi)
    S = {n: pref * _Q_half(n, x) for n in (0, 1, 2)}
    am, ap = abs(m - 1), abs(m + 1)
    I0 = S[abs(m)].astype(complex)
    Ic = 0.5 * (S[ap] + S[am]).astype(complex)
    Is = 0.5 * (S[am] - S[ap]).astype(complex)
    # smooth remainder
    cp = np.cos(_PSI)
    R = np.sqrt(np.maximum(dl2[..., None] + d[..., None] * (1.0 - cp), 1e-24))
    kR = k * R
    fac = 1.0 / (4 * np.pi * R)
    w2 = 2.0 * _PSIW                                         # real arithmetic and one matrix product for the three weights
    W3 = np.stack([np.cos(m * _PSI) * w2, np.cos(m * _PSI) * cp * w2, np.sin(m * _PSI) * np.sin(_PSI) * w2], axis=1)
    Q = ((np.cos(kR) - 1.0) * fac) @ W3 - 1j * ((np.sin(kR) * fac) @ W3)
    return I0 + Q[..., 0], Ic + Q[..., 1], Is + Q[..., 2]


def azimuthal_kernels_many(rho, z, rhop, zp, ms, k, npsi):
    """[(I0, Ic, Is) for m in ms], ms >= 0.  exp(-jkR) is evaluated once for all orders."""
    psi, w = psi_rule(npsi)
    rho, z, rhop, zp = np.broadcast_arrays(*(np.asarray(a, float) for a in (rho, z, rhop, zp)))
    d = 2.0 * rho * rhop
    dl2 = (rho - rhop) ** 2 + (z - zp) ** 2
    dm = np.maximum(d, 1e-300)
    S0 = (2.0 * np.sqrt(2.0) / np.sqrt(dm)) / (4 * np.pi) * _Q_half(0, 1.0 + dl2 / dm)
    cp, sp = np.cos(psi), np.sin(psi)
    R = np.sqrt(np.maximum(dl2[..., None] + d[..., None] * (1.0 - cp), 1e-24))
    fac = 1.0 / (4 * np.pi * R)
    w2 = 2.0 * w
    W = np.stack([f * w2 for m in ms for f in (np.cos(m * psi), np.cos(m * psi) * cp, np.sin(m * psi) * sp)], axis=1)
    kR = k * R
    stat = S0 - fac @ w2                                      # exact minus numerical integral of the static part
    Q = (np.cos(kR) * fac) @ W - 1j * ((np.sin(kR) * fac) @ W)
    return [(stat + Q[..., 3 * i], stat + Q[..., 3 * i + 1], Q[..., 3 * i + 2]) for i in range(len(ms))]


def bessel_orders(x, nmax):
    """[J_0(x), ..., J_nmax(x)]: upward recurrence where it is stable (x > n), library function elsewhere."""
    out = [j0(x), j1(x)]
    low = x <= nmax + 2.0
    xl, xs = x[low], np.where(low, 1.0, x)
    for n in range(2, nmax + 1):
        J = 2 * (n - 1) / xs * out[-1] - out[-2]
        J[low] = jv(n, xl)
        out.append(J)
    return out[:nmax + 1]


# --------------------------------------------------------------------------
class BorMoM:
    """pieces: list of (n,2) arrays of (rho, z) nodes (each a surface of revolution about z)."""

    def __init__(self, pieces: List[np.ndarray], k: float, n_gauss: int = 6, depth: int = 4):
        self.k = float(k)
        self.pieces = [np.asarray(p, float) for p in pieces]
        self.ng, self.depth = n_gauss, depth
        r0, z0, r1, z1, piece, first, last = [], [], [], [], [], [], []
        for ip, p in enumerate(self.pieces):
            ns = len(p) - 1
            if ns < 2:
                raise ValueError("each piece needs at least 2 segments")
            for s in range(ns):
                r0.append(p[s, 0]); z0.append(p[s, 1]); r1.append(p[s + 1, 0]); z1.append(p[s + 1, 1])
                piece.append(ip); first.append(s == 0); last.append(s == ns - 1)
        self.r0, self.z0, self.r1, self.z1 = map(np.array, (r0, z0, r1, z1))
        self.piece, self.first, self.last = np.array(piece), np.array(first), np.array(last)
        self.L = np.hypot(self.r1 - self.r0, self.z1 - self.z0)
        if (self.L <= 0).any():
            raise ValueError("zero-length profile segment")
        self.tr, self.tz = (self.r1 - self.r0) / self.L, (self.z1 - self.z0) / self.L
        self.ns = len(self.L)
        # unknown numbering: node-unknowns (J_t) for interior nodes, then one phi pulse per segment
        self.nodeA = -np.ones(self.ns, int)      # unknown of the START node of each segment (-1: none)
        self.nodeB = -np.ones(self.ns, int)      # unknown of the END node
        n = 0
        for s in range(self.ns):
            if not self.first[s]:
                self.nodeA[s] = self.nodeB[s - 1]
            if not self.last[s]:
                self.nodeB[s] = n; n += 1
                # the start node of the next segment is the same unknown
        # fix the start-node link after all end nodes exist
        for s in range(1, self.ns):
            if not self.first[s]:
                self.nodeA[s] = self.nodeB[s - 1]
        self.n_t = n
        self.n_unk = n + self.ns
        self.phi_idx = n + np.arange(self.ns)
        self.gx, self.gw = np.polynomial.legendre.leggauss(n_gauss)
        self.gx, self.gw = 0.5 * (self.gx + 1.0), 0.5 * self.gw       # on [0,1]
        gx2, gw2 = np.polynomial.legendre.leggauss(n_gauss + 1)       # source rule with different nodes (no coincident points on the diagonal)
        self.gx2, self.gw2 = 0.5 * (gx2 + 1.0), 0.5 * gw2

    # ---- geometry helpers ----
    def point(self, s, u):
        return self.r0[s] + u * (self.r1[s] - self.r0[s]), self.z0[s] + u * (self.z1[s] - self.z0[s])

    # ---- local 3x3 blocks for lists of panel pairs ----
    def _panel_block(self, p, q, ua, ub, va, vb, m, ms=None):
        """Contribution of the panel pair (u in [ua,ub] of segment p, v in [va,vb] of segment q) to the
        3x3 local matrix (test b0,b1,pulse) x (source b0,b1,pulse). All panel arrays have equal length."""
        k = self.k
        n = self.ng
        u = ua[:, None] + (ub - ua)[:, None] * self.gx[None, :]                 # (np, n)
        v = va[:, None] + (vb - va)[:, None] * self.gx2[None, :]
        wu = (ub - ua)[:, None] * self.gw[None, :]
        wv = (vb - va)[:, None] * self.gw2[None, :]
        rho, z = self.point(p, u)
        rhop, zp = self.point(q, v)
        R_ = rho[:, :, None]; Z_ = z[:, :, None]; Rp = rhop[:, None, :]; Zp = zp[:, None, :]
        if ms is None:
            kern = [(m, azimuthal_kernels(R_, Z_, Rp, Zp, m, k))]                # (np, n, n)
        else:
            npsi = int(self._LEVELS[np.searchsorted(self._LEVELS, min(npsi_needed(k, float(rho.max()), float(rhop.max())) + max(ms), 3072))])
            kern = list(zip(ms, azimuthal_kernels_many(R_, Z_, Rp, Zp, ms, k, npsi)))
        W = wu[:, :, None] * wv[:, None, :]
        tr, tz = self.tr[p], self.tz[p]
        trp, tzp = self.tr[q], self.tz[q]
        Lp, Lq = self.L[p], self.L[q]
        f = lambda a, uu: (1.0 - uu) if a == 0 else uu                           # triangle values
        res = []
        wmu = 2 * np.pi * 1j * (self.k * C0) * MU0
        wsc = -2 * np.pi * 1j / ((self.k * C0) * EPS0)
        rr = R_ * Rp
        sg = (-1.0, 1.0)
        for m, (I0, Ic, Is) in kern:
          out = np.zeros((3, 3), complex)
          res.append(out)
          for a in range(3):
            for b in range(3):
                if a < 2 and b < 2:
                    fa, fb = f(a, u)[:, :, None], f(b, v)[:, None, :]
                    vec = fa * fb * (tr * trp * Ic + tz * tzp * I0)
                    sca = sg[a] * sg[b] * I0
                elif a < 2 and b == 2:
                    fa = f(a, u)[:, :, None]
                    vec = fa * Rp * (-1j * tr * Is)
                    sca = sg[a] * 1j * m * Lq * I0
                elif a == 2 and b < 2:
                    fb = f(b, v)[:, None, :]
                    vec = R_ * fb * (1j * trp * Is)
                    sca = -1j * m * sg[b] * Lp * I0
                else:
                    vec = rr * Ic
                    sca = (m * m) * Lp * Lq * I0
                out[a, b] = np.sum(W * (wmu * Lp * Lq * vec + wsc * sca))
        return res[0] if ms is None else np.array(res)

    def _pair_block(self, p, q, m, ms=None):
        """3x3 local matrix for segment pair (p,q) with hierarchical refinement near singular pairs."""
        panels = [(0.0, 1.0, 0.0, 1.0)]
        touch = lambda ua, ub, va, vb: self._touch(p, q, ua, ub, va, vb)
        final = []
        for _ in range(self.depth):
            nxt = []
            for pa in panels:
                if touch(*pa):
                    ua, ub, va, vb = pa
                    um, vm = 0.5 * (ua + ub), 0.5 * (va + vb)
                    nxt += [(ua, um, va, vm), (ua, um, vm, vb), (um, ub, va, vm), (um, ub, vm, vb)]
                else:
                    final.append(pa)
            panels = nxt
        final += panels                                       # smallest panels at the singularity
        arr = np.array(final)
        return self._panel_block(p, q, arr[:, 0], arr[:, 1], arr[:, 2], arr[:, 3], m, ms)

    def _touch(self, p, q, ua, ub, va, vb):
        eps = 1e-12
        if p == q:
            return ua <= vb + eps and va <= ub + eps
        if self.piece[p] != self.piece[q]:
            return False
        if q == p + 1:                    # end of p meets start of q
            return ub >= 1 - eps and va <= eps
        if p == q + 1:                    # start of p meets end of q
            return ua <= eps and vb >= 1 - eps
        return False

    # ---- matrix ----
    _LEVELS = np.array([20, 32, 48, 64, 96, 128, 192, 256, 384, 512, 768, 1024, 1536, 2048, 3072])

    def fill_many(self, ms, progress=None, mid_factor: float = 4.0, threads: Optional[int] = None):
        """EFIE matrices for several azimuthal orders m >= 0 at once, shape (len(ms), n_unk, n_unk).  The costly part, exp(-jkR), is
        shared, so ten orders take about twice as long as one."""
        return self.fill(0, progress, mid_factor, threads, [int(m) for m in ms])

    def fill(self, m: int, progress: Optional[Callable[[str], None]] = None, mid_factor: float = 4.0,
             threads: Optional[int] = None, ms=None):
        """Dense EFIE matrix for azimuthal order m.  Touching segment pairs use hierarchical refinement;
        the others are done in vectorised batches whose azimuthal quadrature is matched to k sqrt(rho rho')
        (3-point rules in the profile coordinates for well separated pairs, 6-point otherwise).
        Only one triangle of the matrix is integrated: Z_tt and Z_phiphi are symmetric and Z_phit = -Z_tphi^T.  The batches run in
        `threads` threads (default: all cores)."""
        from concurrent.futures import ThreadPoolExecutor, as_completed
        t0 = time.time()
        ns = self.ns
        Z = np.zeros((1 if ms is None else len(ms), self.n_unk, self.n_unk), complex)
        extra = 0 if ms is None else max(ms)
        idx = np.stack([self.nodeA, self.nodeB, self.phi_idx], axis=1)
        sym = np.array([[1, 1, -1], [1, 1, -1], [-1, -1, 1]])
        near = [(p, q) for p in range(ns) for q in (p, p + 1) if q < ns and self.piece[p] == self.piece[q]]
        pool = ThreadPoolExecutor(threads or os.cpu_count() or 1)
        for (p, q), blk in zip(near, pool.map(lambda pq: self._pair_block(pq[0], pq[1], m, ms), near)):
            for Zm, b1 in zip(Z, blk[None] if ms is None else blk):
                self._scatter(Zm, b1, idx[p], idx[q])
                if p != q:
                    self._scatter(Zm, (b1 * sym).T, idx[q], idx[p])
        P, Q = np.meshgrid(np.arange(ns), np.arange(ns), indexing="ij")
        P, Q = P.ravel(), Q.ravel()
        keep = (Q > P) & ~((self.piece[P] == self.piece[Q]) & (Q - P <= 1))
        P, Q = P[keep], Q[keep]
        rc, zc = 0.5 * (self.r0 + self.r1), 0.5 * (self.z0 + self.z1)
        dist = np.hypot(rc[P] - rc[Q], zc[P] - zc[Q])
        mid = dist < mid_factor * np.maximum(self.L[P], self.L[Q])
        rmax = np.maximum(self.r0, self.r1)
        need = np.ceil(self.k * np.sqrt(rmax[P] * rmax[Q])).astype(int) + 16 + extra
        lv = self._LEVELS[np.minimum(np.searchsorted(self._LEVELS, np.maximum(need, 20)), len(self._LEVELS) - 1)]
        g3x, g3w = np.polynomial.legendre.leggauss(3)
        rules = {True: (self.gx, self.gw), False: (0.5 * (g3x + 1.0), 0.5 * g3w)}
        done, total, jobs = 0, len(P), {}
        for is_mid in (True, False):
            gx, gw = rules[is_mid]
            n = len(gx)
            for nl in np.unique(lv):
                sel = np.nonzero((mid == is_mid) & (lv == nl))[0]
                csize = max(1, int(5e5 // (n * n * int(nl))))
                for c in range(0, len(sel), csize):
                    ii = sel[c:c + csize]
                    jobs[pool.submit(self._batch_blocks, P[ii], Q[ii], m, gx, gw, int(nl), ms)] = ii
        for j, fut in enumerate(as_completed(list(jobs))):
            ii, blks = jobs.pop(fut), fut.result()
            for a_ in range(3):
                rows = idx[P[ii], a_]
                for b_ in range(3):
                    cols = idx[Q[ii], b_]
                    ok = (rows >= 0) & (cols >= 0)
                    for Zm, b1 in zip(Z, blks[None] if ms is None else blks):
                        np.add.at(Zm, (rows[ok], cols[ok]), b1[ok, a_, b_])
                        np.add.at(Zm, (cols[ok], rows[ok]), sym[a_, b_] * b1[ok, a_, b_])
            done += len(ii)
            if progress and j % 100 == 0:
                progress(f"  BoR fill {f'm={m}' if ms is None else f'{len(ms)} azimuthal orders'}: {100 * done / total:.0f} % ({time.time() - t0:.0f} s)")
        pool.shutdown()
        return Z[0] if ms is None else Z

    def _batch_blocks(self, P, Q, m, gx, gw, npsi, ms=None):
        """Vectorised 3x3 blocks for many non-touching segment pairs (one panel each, rule gx/gw)."""
        k = self.k
        np_ = len(P)
        n = len(gx)
        u = gx[None, :] * np.ones((np_, 1)); v = u.copy()
        rho = self.r0[P][:, None] + u * (self.r1 - self.r0)[P][:, None]
        z = self.z0[P][:, None] + u * (self.z1 - self.z0)[P][:, None]
        rhop = self.r0[Q][:, None] + v * (self.r1 - self.r0)[Q][:, None]
        zp = self.z0[Q][:, None] + v * (self.z1 - self.z0)[Q][:, None]
        geo = (rho[:, :, None], z[:, :, None], rhop[:, None, :], zp[:, None, :])
        kern = ([(m, azimuthal_kernels(*geo, m, k, npsi))] if ms is None else list(zip(ms, azimuthal_kernels_many(*geo, ms, k, npsi))))
        W = gw[None, :, None] * gw[None, None, :]
        R_, Rp = rho[:, :, None], rhop[:, None, :]
        tr, tz, trp, tzp = (a[:, None, None] for a in (self.tr[P], self.tz[P], self.tr[Q], self.tz[Q]))
        Lp, Lq = self.L[P][:, None, None], self.L[Q][:, None, None]
        fu = [(1.0 - u)[:, :, None], u[:, :, None]]
        fv = [(1.0 - v)[:, None, :], v[:, None, :]]
        wmu = 2 * np.pi * 1j * (self.k * C0) * MU0
        wsc = -2 * np.pi * 1j / ((self.k * C0) * EPS0)
        sg = (-1.0, 1.0)
        res = []
        for m, (I0, Ic, Is) in kern:
          out = np.zeros((np_, 3, 3), complex)
          res.append(out)
          for a in range(3):
            for b in range(3):
                if a < 2 and b < 2:
                    vec = fu[a] * fv[b] * (tr * trp * Ic + tz * tzp * I0)
                    sca = sg[a] * sg[b] * I0
                elif a < 2:
                    vec = fu[a] * Rp * (-1j * tr * Is)
                    sca = sg[a] * 1j * m * Lq * I0
                elif b < 2:
                    vec = R_ * fv[b] * (1j * trp * Is)
                    sca = -1j * m * sg[b] * Lp * I0
                else:
                    vec = R_ * Rp * Ic
                    sca = (m * m) * Lp * Lq * I0
                out[:, a, b] = np.sum(W * (wmu * Lp * Lq * vec + wsc * sca), axis=(1, 2))
        return res[0] if ms is None else np.array(res)

    @staticmethod
    def _scatter(Z, blk, ia, ib):
        for a in range(3):
            if ia[a] < 0:
                continue
            for b in range(3):
                if ib[b] < 0:
                    continue
                Z[ia[a], ib[b]] += blk[a, b]

    # ---- excitation ----
    def excitation(self, Efun, m: int, n_phi: int = 16):
        """Right-hand side <w, E_inc> for the azimuthal harmonic m. Efun(points (M,3)) -> E (M,3)."""
        ph = 2 * np.pi * np.arange(n_phi) / n_phi
        V = np.zeros(self.n_unk, complex)
        ex = np.exp(-1j * m * ph)
        for s in range(self.ns):
            u = self.gx
            rho, z = self.point(s, u)
            pts = np.stack([rho[:, None] * np.cos(ph)[None, :], rho[:, None] * np.sin(ph)[None, :],
                            np.broadcast_to(z[:, None], (len(u), n_phi))], axis=-1).reshape(-1, 3)
            E = Efun(pts).reshape(len(u), n_phi, 3)
            rh = np.stack([np.cos(ph), np.sin(ph), np.zeros_like(ph)], -1)            # rho_hat(phi)
            phh = np.stack([-np.sin(ph), np.cos(ph), np.zeros_like(ph)], -1)
            Et = (E[:, :, 0:1] * 0 + 0)                                                # placeholder to keep shapes clear
            Et = np.einsum("ugd,gd->ug", E, rh) * self.tr[s] + E[:, :, 2] * self.tz[s]
            Ep = np.einsum("ugd,gd->ug", E, phh)
            Etm = (Et * ex[None, :]).mean(axis=1)                                      # harmonic m of E_t
            Epm = (Ep * ex[None, :]).mean(axis=1)
            L = self.L[s]
            w = self.gw
            # test functions: b0 = (1-u)/rho, b1 = u/rho (tangential), pulse (phi); integrals 2 pi int rho dt
            for a, fa in ((0, 1.0 - u), (1, u)):
                ia = (self.nodeA[s], self.nodeB[s])[a]
                if ia >= 0:
                    V[ia] += 2 * np.pi * L * np.sum(w * fa * Etm)                     # rho * (fa/rho) = fa
            V[self.phi_idx[s]] += 2 * np.pi * L * np.sum(w * rho * Epm)
        return V

    def orders(self, Efun, tol_db: float = -65.0, n_phi: int = 256, n_rings: int = 9):
        """Largest azimuthal order M that the incident field contains on the surfaces: the power in the orders |m| > M is below tol_db."""
        ph = 2 * np.pi * np.arange(n_phi) / n_phi
        pw = np.zeros(n_phi)
        for ip in np.unique(self.piece):
            seg = np.nonzero(self.piece == ip)[0]
            for s in seg[np.unique(np.linspace(0, len(seg) - 1, n_rings).astype(int))]:
                rho, z = self.r1[s], self.z1[s]
                E = Efun(np.stack([rho * np.cos(ph), rho * np.sin(ph), np.full(n_phi, z)], 1))
                Er, Ep = E[:, 0] * np.cos(ph) + E[:, 1] * np.sin(ph), E[:, 1] * np.cos(ph) - E[:, 0] * np.sin(ph)
                pw += rho * sum(np.abs(np.fft.fft(q)) ** 2 for q in (Er, Ep, E[:, 2]))
        half = n_phi // 2
        by = np.array([pw[0]] + [pw[m] + pw[-m] for m in range(1, half)])
        tail = np.cumsum(by[::-1])[::-1] / by.sum()                              # power in the orders >= m
        M = int(np.argmax(np.append(tail[1:], 0.0) < 10 ** (tol_db / 10)))
        if M >= half - 8:
            raise ValueError("the feed is too far from the axis for the full-wave model")
        return M

    def solve_orders(self, Efun, M: int, progress=None, max_bytes: float = 1.2e9):
        """solve() for all orders -M ... M"""
        sol, memo = {}, {}

        def Ecached(P):
            key = (P.shape, hash(P.tobytes()))
            if key not in memo:
                memo[key] = Efun(P)
            return memo[key]
        n_phi = max(16, 2 * M + 10)
        size = max(1, int(max_bytes // (16 * self.n_unk ** 2)))
        for c in range(0, M + 1, size):
            ms = list(range(c, min(c + size, M + 1)))
            if progress:
                progress(f"azimuthal orders {ms[0]} ... {ms[-1]} of {M}: filling {self.n_unk} x {self.n_unk} matrices ...")
            for m, Z in zip(ms, self.fill_many(ms, progress)):
                for q, A in ((m, Z), (-m, Z.T)) if m else ((0, Z),):
                    sol[q] = np.linalg.solve(A, self.excitation(Ecached, q, n_phi))
        self.sol = sol
        return sol

    def solve(self, Efun, ms=(1, -1), progress=None):
        """Solve all requested azimuthal orders; returns dict m -> unknown vector.
        Reciprocity: Z(-m) = Z(m)^T (verified to 2e-10), so +m and -m cost one matrix fill."""
        sol, Zc = {}, {}
        _memo = {}

        def Ecached(P):                              # the feed field is the same for every harmonic: evaluate it once
            key = (P.shape, hash(P.tobytes()))
            if key not in _memo:
                _memo[key] = Efun(P)
            return _memo[key]
        for m in ms:
            if -m in Zc:
                Z = Zc[-m].T
            else:
                if progress:
                    progress(f"azimuthal order m = {m}: filling {self.n_unk} x {self.n_unk} matrix ...")
                Z = self.fill(m, progress)
            Zc[m] = Z
            sol[m] = np.linalg.solve(Z, self.excitation(Ecached, m))
        self.sol = sol
        return sol

    # ---- currents and far field ----
    def segment_currents(self, x, nq=None):
        """(J_t, J_phi) coefficient arrays at the Gauss points of every segment: shapes (ns, ng)."""
        u = self.gx
        Jt = np.zeros((self.ns, len(u)), complex)
        Jp = np.zeros((self.ns, len(u)), complex)
        for s in range(self.ns):
            rho, _ = self.point(s, u)
            a0 = x[self.nodeA[s]] if self.nodeA[s] >= 0 else 0.0
            a1 = x[self.nodeB[s]] if self.nodeB[s] >= 0 else 0.0
            Jt[s] = (a0 * (1.0 - u) + a1 * u) / rho
            Jp[s] = x[self.phi_idx[s]]
        return Jt, Jp

    def far_field(self, theta, phi, sol=None, split: bool = False):
        """E_far (E = E_far e^{-jkr}/r) components (E_theta, E_phi) at arrays theta, phi (same shape).
        split: dict m -> array (len(theta), 2) of the azimuthal orders at phi = 0 instead of their sum."""
        sol = self.sol if sol is None else sol
        k = self.k
        th = np.asarray(theta, float).ravel(); ph = np.asarray(phi, float).ravel()
        Eth = np.zeros(len(th), complex); Eph = np.zeros(len(th), complex)
        C = -1j * k * ETA0 / (4 * np.pi)
        u = self.gx
        rho = (self.r0[:, None] + u * (self.r1 - self.r0)[:, None]).ravel()               # all segments at once
        z = (self.z0[:, None] + u * (self.z1 - self.z0)[:, None]).ravel()
        w = (self.gw * self.L[:, None]).ravel() * rho                                     # dt' rho'
        tr, tz = np.repeat(self.tr, len(u)), np.repeat(self.tz, len(u))
        cur = {}
        for m, x in sol.items():
            Jt, Jp = self.segment_currents(x)
            cur[m] = (Jt.ravel() * tr * w, Jt.ravel() * tz * w, Jp.ravel() * w)
        n = max(1, int(1.5e6 // len(rho)))
        parts = {m: np.zeros((len(th), 2), complex) for m in sol} if split else None
        for c in range(0, len(th), n):
            i = slice(c, c + n)
            st, ct = np.sin(th[i]), np.cos(th[i])
            arg = k * np.outer(st, rho)
            zph = np.exp(1j * k * np.outer(ct, z))
            if set(sol) <= {1, -1}:                                                       # J_0, J_1 and the recurrence
                J0, J1 = j0(arg), j1(arg)
                J2 = np.where(arg > 1e-3, 2 * J1 / np.maximum(arg, 1e-30) - J0, arg ** 2 / 8)
                bes = lambda q: {0: J0, 1: J1, 2: J2}[abs(q)] * (-1.0 if q == -1 else 1.0)
            else:
                B = bessel_orders(arg, max(abs(m) for m in sol) + 1)
                bes = lambda q: B[abs(q)] * (-1.0 if q < 0 and q % 2 else 1.0)
            for m, (jtr, jtz, jphi) in cur.items():
                Jp_, Jm_ = bes(m + 1), bes(m - 1)
                a = np.pi * 1j ** (m + 1)
                D, S = (Jp_ - Jm_) * zph, (Jp_ + Jm_) * zph               # c_int = a (J_m+1 - J_m-1), s_int = -j a (J_m+1 + J_m-1)
                eth = ct * (a * (D @ jtr)) - st * (2 * np.pi * 1j ** m * ((bes(m) * zph) @ jtz)) + ct * (1j * a * (S @ jphi))
                eph = -1j * a * (S @ jtr) + a * (D @ jphi)
                if split:
                    parts[m][i, 0], parts[m][i, 1] = C * eth, C * eph
                    continue
                e = C * np.exp(1j * m * ph[i])
                Eth[i] += e * eth
                Eph[i] += e * eph
        return parts if split else (Eth.reshape(np.shape(theta)), Eph.reshape(np.shape(theta)))
