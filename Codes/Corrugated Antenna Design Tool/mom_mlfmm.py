"""
mom_mlfmm.py - multilevel fast multipole method (MLFMM) for the RWG EFIE of mom_rwg.

Step 6 of the feed + reflector solver chain.

Formulation (time dependence exp(+j w t))
-----------------------------------------
With the plane-wave (diagonalised) expansion of the Green's function,

    e^{-jkR}/(4 pi R) = (-jk / 16 pi^2) \\oint dk^  e^{-jk k^.d_o} T_L(k^.R^) e^{+jk k^.d_s},
    T_L(c) = sum_{l<=L} (-j)^l (2l+1) h_l^(2)(kR) P_l(c)

the far part of the EFIE matrix becomes (radiation patterns F_n of the RWG functions,
taken about the box centres; divergence terms follow from div -> -jk k^.)

    Z_mn = (w mu k / 16 pi^2) \\oint dk^  conj(F_m).(I - k^k^).[T_L F_n]

Patterns are stored as Cartesian vectors (3 scalar functions on the sphere), so
inter-level interpolation / anterpolation are scalar spherical-harmonic transforms.

Algorithm per matvec  y = Z_near x + Z_far x
  1. leaf aggregation        F_box(k^) = sum_n x_n F_n(k^)
  2. upward pass             interpolate child -> parent grid, shift to parent centre, sum
  3. translation             L_b(k^) += T(k^) F_s(k^)   for the interaction list of every box
  4. downward pass           shift to child centre, anterpolate (project) onto the child's band
  5. disaggregation          y_m += (w mu k/16 pi^2) sum w_k conj(F_m).(I - k^k^).L(k^)
Neighbouring leaf boxes (including self) are computed once with the full singularity treatment
of mom_rwg (sparse near-field matrix) which also provides an ILU preconditioner for GMRES.
"""
import time

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import LinearOperator, gmres, spilu
from scipy.special import eval_legendre, spherical_jn, spherical_yn, sph_harm_y

import mom_rwg as M
from mom_aca import Entries

C0, MU0 = M.C0, M.MU0


# --------------------------------------------------------------------------
# sphere grids and spherical-harmonic transfer matrices
# --------------------------------------------------------------------------
class SphereGrid:
    def __init__(self, L):
        self.L = L
        u, w = np.polynomial.legendre.leggauss(L + 1)
        th = np.arccos(u)
        nph = 2 * L + 2
        ph = 2 * np.pi * np.arange(nph) / nph
        self.TH, self.PH = np.meshgrid(th, ph, indexing="ij")
        self.TH, self.PH = self.TH.reshape(-1), self.PH.reshape(-1)
        self.khat = np.stack([np.sin(self.TH) * np.cos(self.PH), np.sin(self.TH) * np.sin(self.PH),
                              np.cos(self.TH)], 1)
        self.w = (w[:, None] * (2 * np.pi / nph) * np.ones((1, nph))).reshape(-1)
        self.K = len(self.w)

    def Y(self, lmax):
        l = np.concatenate([np.full(2 * n + 1, n) for n in range(lmax + 1)])
        m = np.concatenate([np.arange(-n, n + 1) for n in range(lmax + 1)])
        return sph_harm_y(l[None, :], m[None, :], self.TH[:, None], self.PH[:, None])


def transfer(gc, gp):
    """Interpolation child->parent grid and anterpolation (band projection) parent->child."""
    Ypc = gp.Y(gc.L)                  # parent points, degrees <= L_child
    Ycc = gc.Y(gc.L)
    interp = Ypc @ (np.conj(Ycc).T * gc.w[None, :])
    anterp = Ycc @ (np.conj(Ypc).T * gp.w[None, :])
    return interp, anterp



class FastTransfer:
    """Separable (phi-FFT + per-order Legendre matrices) interpolation child->parent grid
    and band projection (anterpolation) parent->child, equivalent to `transfer` but
    O(L^3) instead of O(L^4) per box."""

    def __init__(self, gc, gp, dtype):
        self.gc, self.gp, self.dtype = gc, gp, dtype
        Lc, Lp = gc.L, gp.L
        self.nthc, self.nphc = Lc + 1, 2 * Lc + 2
        self.nthp, self.nphp = Lp + 1, 2 * Lp + 2
        thc = gc.TH.reshape(self.nthc, self.nphc)[:, 0]
        thp = gp.TH.reshape(self.nthp, self.nphp)[:, 0]
        wc = gc.w.reshape(self.nthc, self.nphc)[:, 0] * self.nphc / (2 * np.pi)   # GL weights
        wp = gp.w.reshape(self.nthp, self.nphp)[:, 0] * self.nphp / (2 * np.pi)
        Si, Sa = [], []
        for m in range(0, Lc + 1):
            ls = np.arange(m, Lc + 1)
            Yc = sph_harm_y(ls[None, :], m, thc[:, None], 0.0).real       # (nthc, nl)
            Yp = sph_harm_y(ls[None, :], m, thp[:, None], 0.0).real
            Si.append((2 * np.pi) * (Yp @ (Yc * wc[:, None]).T))        # (nthp, nthc)
            Sa.append((2 * np.pi) * (Yc @ (Yp * wp[:, None]).T))        # (nthc, nthp)
        # index by |m| for m = -Lc..Lc
        ms = np.abs(np.arange(-Lc, Lc + 1))
        self.Si = np.stack([Si[m] for m in ms]).astype(dtype)            # (2Lc+1, nthp, nthc)
        self.Sa = np.stack([Sa[m] for m in ms]).astype(dtype)            # (2Lc+1, nthc, nthp)
        self.m = np.arange(-Lc, Lc + 1)

    def _modes(self, nph, ms):
        """FFT-axis indices of azimuthal orders ms on an nph-point grid."""
        return np.mod(ms, nph)

    def interp(self, F):
        nb = F.shape[0]
        F4 = F.reshape(nb, self.nthc, self.nphc, 3)
        f = np.fft.fft(F4, axis=2) / self.nphc                            # (nb, thc, phc, 3)
        fm = f[:, :, self._modes(self.nphc, self.m), :]                    # (nb, thc, nm, 3)
        g = np.einsum("mpc,bcmx->bpmx", self.Si, fm.astype(self.dtype))
        out = np.zeros((nb, self.nthp, self.nphp, 3), self.dtype)
        out[:, :, self._modes(self.nphp, self.m), :] = g
        return (np.fft.ifft(out, axis=2) * self.nphp).astype(self.dtype).reshape(nb, -1, 3)

    def anterp(self, G):
        nb = G.shape[0]
        G4 = G.reshape(nb, self.nthp, self.nphp, 3)
        f = np.fft.fft(G4, axis=2) / self.nphp
        fm = f[:, :, self._modes(self.nphp, self.m), :]
        g = np.einsum("mcp,bpmx->bcmx", self.Sa, fm.astype(self.dtype))
        out = np.zeros((nb, self.nthc, self.nphc, 3), self.dtype)
        out[:, :, self._modes(self.nphc, self.m), :] = g
        return (np.fft.ifft(out, axis=2) * self.nphc).astype(self.dtype).reshape(nb, -1, 3)


def translation_L(kR, kd, digits):
    x = kd
    return int(np.ceil(x + 1.8 * digits ** (2 / 3) * x ** (1 / 3))) + 1


# --------------------------------------------------------------------------
class MLFMM:
    def __init__(self, mesh, k, digits=3, leaf_lambda=0.3, levels=None, dtype=np.complex64):
        self.mesh, self.k = mesh, k
        self.ent = Entries(mesh, k)
        self.N = mesh.N
        self.digits = digits
        self.dtype = dtype
        lam = 2 * np.pi / k
        pts = self.ent.bcent
        self.rad = float(np.max(mesh.rad))
        lo, hi = pts.min(0) - self.rad, pts.max(0) + self.rad
        self.origin = 0.5 * (lo + hi)
        self.edge0 = float(np.max(hi - lo)) * 1.0001
        if levels is None:
            levels = max(2, int(np.floor(np.log2(self.edge0 / (leaf_lambda * lam)))))
        self.nlev = levels                         # leaf level index (root = 0)
        self._tree(pts)
        self._grids()

    # ---- octree ----
    def _tree(self, pts):
        nl = self.nlev
        corner = self.origin - 0.5 * self.edge0
        n = 2 ** nl
        ijk = np.clip(np.floor((pts - corner) / (self.edge0 / n)).astype(int), 0, n - 1)
        self.corner = corner
        self.keys, self.index, self.members = {}, {}, {}
        for l in range(2, nl + 1):
            kl = ijk >> (nl - l)
            uniq, inv = np.unique(kl, axis=0, return_inverse=True)
            inv = inv.reshape(-1)
            self.keys[l] = uniq
            self.index[l] = {tuple(u): i for i, u in enumerate(uniq)}
            if l == nl:
                order = np.argsort(inv, kind="stable")
                counts = np.bincount(inv, minlength=len(uniq))
                bounds = np.concatenate([[0], np.cumsum(counts)])
                self.members = [order[bounds[i]:bounds[i + 1]] for i in range(len(uniq))]
        self.edge = {l: self.edge0 / 2 ** l for l in range(0, nl + 1)}
        # parent index of every box
        self.parent = {}
        for l in range(3, nl + 1):
            pk = self.keys[l] >> 1
            self.parent[l] = np.array([self.index[l - 1][tuple(p)] for p in pk])
        self.nbox = {l: len(self.keys[l]) for l in self.keys}

    def center(self, l, key):
        return self.corner + (np.asarray(key) + 0.5) * self.edge[l]

    # ---- near field ----
    def _neighbour_pairs(self):
        l = self.nlev
        pairs = []
        for i, key in enumerate(self.keys[l]):
            for d in np.array(np.meshgrid([-1, 0, 1], [-1, 0, 1], [-1, 0, 1], indexing="ij")).reshape(3, -1).T:
                j = self.index[l].get(tuple(key + d))
                if j is not None and j >= i:
                    pairs.append((i, j))
        return pairs

    def build_near(self, progress=None, time_limit=None):
        """Sparse near-field matrix (neighbouring leaf boxes, singularity-corrected)."""
        t0 = time.time()
        if not hasattr(self, "_near_state"):
            self._near_state = 0
            self.near_pairs = self._neighbour_pairs()
            self._rows, self._cols, self._vals = [], [], []
        for q in range(self._near_state, len(self.near_pairs)):
            if time_limit is not None and time.time() - t0 > time_limit:
                self._near_state = q
                if progress:
                    progress(f"  near {q}/{len(self.near_pairs)} - paused")
                return False
            i, j = self.near_pairs[q]
            r, c = self.members[i], self.members[j]
            B = self.ent.block(r, c, accurate=True)
            ii, jj = np.meshgrid(r, c, indexing="ij")
            self._rows.append(ii.ravel()); self._cols.append(jj.ravel()); self._vals.append(B.ravel())
            if i != j:
                self._rows.append(jj.ravel()); self._cols.append(ii.ravel()); self._vals.append(B.ravel())
            if progress and q % 500 == 0:
                progress(f"  near {q}/{len(self.near_pairs)} ({time.time()-t0:.0f} s)")
        self.Znear = coo_matrix((np.concatenate(self._vals), (np.concatenate(self._rows), np.concatenate(self._cols))),
                                shape=(self.N, self.N)).tocsr()
        del self._rows, self._cols, self._vals
        self._near_state = len(self.near_pairs)
        return True

    # ---- far field setup ----
    def _grids(self):
        k = self.k
        self.L, self.grid = {}, {}
        for l in range(2, self.nlev + 1):
            kd = k * np.sqrt(3.0) * self.edge[l] + 2 * k * self.rad
            self.L[l] = translation_L(None, kd, self.digits)
        for l in range(self.nlev - 1, 1, -1):       # monotone: parent grid at least as fine as child
            self.L[l] = max(self.L[l], self.L[l + 1])
        for l in self.L:
            self.grid[l] = SphereGrid(self.L[l])
        self.xfer = {l: FastTransfer(self.grid[l], self.grid[l - 1], self.dtype)
                     for l in range(3, self.nlev + 1)}
        self.Tcache = {}
        self._lists()

    def _lists(self):
        """Interaction lists grouped by lattice offset: {l: {offset: (b_idx, s_idx)}}."""
        self.inter = {}
        for l in range(2, self.nlev + 1):
            groups = {}
            idx_p = self.index[l - 1] if l > 2 else None
            offs = np.array(np.meshgrid([-1, 0, 1], [-1, 0, 1], [-1, 0, 1], indexing="ij")).reshape(3, -1).T
            kids = np.array(np.meshgrid([0, 1], [0, 1], [0, 1], indexing="ij")).reshape(3, -1).T
            for b, key in enumerate(self.keys[l]):
                pk = key >> 1
                for d in offs:
                    pn = pk + d
                    if l == 2:
                        if np.any(pn < 0) or np.any(pn >= 2 ** (l - 1)):
                            continue
                    for kd in kids:
                        sk = 2 * pn + kd
                        if np.any(sk < 0) or np.any(sk >= 2 ** l):
                            continue
                        if np.all(np.abs(sk - key) <= 1):
                            continue
                        s = self.index[l].get(tuple(sk))
                        if s is None:
                            continue
                        groups.setdefault(tuple(key - sk), ([], []))
                        groups[tuple(key - sk)][0].append(b)
                        groups[tuple(key - sk)][1].append(s)
            self.inter[l] = {o: (np.array(v[0]), np.array(v[1])) for o, v in groups.items()}

    def _T(self, l, off):
        key = (l, off)
        if key not in self.Tcache:
            g = self.grid[l]
            R = np.asarray(off, float) * self.edge[l]
            Rm = np.linalg.norm(R)
            cs = np.clip(g.khat @ (R / Rm), -1, 1)
            x = self.k * Rm
            out = np.zeros(g.K, complex)
            for n in range(g.L + 1):
                h = spherical_jn(n, x) - 1j * spherical_yn(n, x)
                out += (-1j) ** n * (2 * n + 1) * h * eval_legendre(n, cs)
            self.Tcache[key] = out.astype(self.dtype)
        return self.Tcache[key]

    def build_patterns(self):
        """Leaf radiation-pattern matrices A_b (3K x n_b): F_n(k^) about the box centre."""
        k = self.k
        l = self.nlev
        g = self.grid[l]
        bq, wq = M.tri_rule(7)
        m = self.mesh
        self.A = []
        for b, mem in enumerate(self.members):
            c = self.center(l, self.keys[l][b])
            P = np.empty((len(mem), 2, 7, 3))
            Vv = np.empty((len(mem), 2, 7, 3))
            for a in range(2):
                tri = self.ent.btri[mem, a]
                loc = self.ent.bloc[mem, a]
                X = np.einsum("qk,tkd->tqd", bq, m.V[tri])               # (n,7,3)
                rfree = m.V[tri, loc]                                       # (n,3)
                cf = (self.ent.bcoef[mem, a] / (2 * m.area[tri]) * m.area[tri])[:, None, None]   # coef/(2A) * A
                P[:, a] = X - c
                Vv[:, a] = cf * wq[None, :, None] * (X - rfree[:, None, :])
            P = P.reshape(len(mem), 14, 3)
            Vv = Vv.reshape(len(mem), 14, 3)
            E = np.exp(1j * k * (g.khat @ P.reshape(-1, 3).T))              # (K, n*14)
            E = E.reshape(g.K, len(mem), 14)
            A = np.einsum("knq,nqc->kcn", E, Vv).reshape(3 * g.K, len(mem))
            self.A.append(A.astype(self.dtype))

    # ---- matvec ----
    def far(self, x):
        k, nl = self.k, self.nlev
        tm = self.timing = {}
        _t = [time.perf_counter()]
        def lap(name):
            t = time.perf_counter(); tm[name] = tm.get(name, 0.0) + t - _t[0]; _t[0] = t
        # w mu k / (16 pi^2), with w = k c0
        coef = (k * C0) * MU0 * k / (16 * np.pi ** 2)
        gl = self.grid[nl]
        xd = np.asarray(x).astype(self.dtype)
        F = {}
        nb = self.nbox[nl]
        F[nl] = np.empty((nb, gl.K, 3), self.dtype)
        for b, mem in enumerate(self.members):
            F[nl][b] = (self.A[b] @ xd[mem]).reshape(gl.K, 3)
        lap('aggregate')
        for l in range(nl - 1, 1, -1):                # upward
            gp, gc = self.grid[l], self.grid[l + 1]
            Fp = np.zeros((self.nbox[l], gp.K, 3), self.dtype)
            Fi = self.xfer[l + 1].interp(F[l + 1])
            cc = self.corner + (self.keys[l + 1] + 0.5) * self.edge[l + 1]
            cp = self.corner + (self.keys[l][self.parent[l + 1]] + 0.5) * self.edge[l]
            ph = np.exp(1j * k * (gp.khat @ (cc - cp).T).T).astype(self.dtype)       # (nbc,Kp)
            Fi *= ph[:, :, None]
            octant = ((self.keys[l + 1] & 1) * np.array([4, 2, 1])).sum(1)
            for o in range(8):
                sel = np.nonzero(octant == o)[0]
                if len(sel):
                    Fp[self.parent[l + 1][sel]] += Fi[sel]
            F[l] = Fp
        lap('upward')
        Lc = {}
        for l in range(2, nl + 1):                    # translation
            g = self.grid[l]
            Ll = np.zeros((self.nbox[l], g.K, 3), self.dtype)
            for off, (bi, si) in self.inter[l].items():
                Ll[bi] += self._T(l, off)[None, :, None] * F[l][si]
            Lc[l] = Ll
        lap('translate')
        for l in range(2, nl):                        # downward
            gp, gc = self.grid[l], self.grid[l + 1]
            par = self.parent[l + 1]
            cc = self.corner + (self.keys[l + 1] + 0.5) * self.edge[l + 1]
            cp = self.corner + (self.keys[l][par] + 0.5) * self.edge[l]
            ph = np.exp(-1j * k * (gp.khat @ (cc - cp).T).T).astype(self.dtype)
            G = Lc[l][par] * ph[:, :, None]
            Lc[l + 1] += self.xfer[l + 1].anterp(G)
        lap('downward')
        y = np.zeros(self.N, complex)
        kh = gl.khat
        for b, mem in enumerate(self.members):        # disaggregation
            Lb = Lc[nl][b].astype(complex)
            Lt = Lb - kh * np.sum(kh * Lb, axis=1)[:, None]
            v = (gl.w[:, None] * Lt).reshape(-1)
            y[mem] = coef * (np.conj(self.A[b]).T @ v)
        lap('disaggregate')
        return y

    def matvec(self, x):
        x = np.asarray(x, complex)
        return self.Znear @ x + self.far(x)

    # ---- preconditioner + GMRES ----
    def _build_prec(self, radius=None, drop_tol=1e-3, fill=20):
        radius = radius or 2.5 * float(np.median(self.mesh.rad))
        A = self.Znear.tocoo()
        pc = self.ent.bcent
        sel = np.linalg.norm(pc[A.row] - pc[A.col], axis=1) < radius
        S = coo_matrix((A.data[sel], (A.row[sel], A.col[sel])), shape=A.shape).tocsc()
        self.prec_nnz = S.nnz
        ilu = spilu(S, drop_tol=drop_tol, fill_factor=fill, diag_pivot_thresh=1.0, permc_spec="MMD_AT_PLUS_A")
        self._prec = LinearOperator(A.shape, matvec=ilu.solve, dtype=complex)

    def solve(self, b, tol=1e-4, restart=60, maxcycles=40, progress=None, time_limit=None, x0=None):
        """Restarted GMRES with the near-field ILU. With time_limit (s) it stops after the
        current cycle and returns the iterate (self.converged is False): call again with
        x0=that iterate to continue."""
        t0 = time.time()
        b = np.asarray(b, complex)
        if getattr(self, "_prec", None) is None:
            self._build_prec()
            if progress:
                progress(f"  preconditioner ({self.prec_nnz} entries) {time.time()-t0:.0f} s")
        A = LinearOperator((self.N, self.N), matvec=self.matvec, dtype=complex)
        x = np.zeros(self.N, complex) if x0 is None else np.asarray(x0, complex).copy()
        bn = np.linalg.norm(b)
        self.gmres_iters = 0
        self.converged = False
        for cyc in range(maxcycles):
            its = []
            x, info = gmres(A, b, x0=x, M=self._prec, rtol=tol, restart=restart, maxiter=1,
                            callback=lambda r: its.append(r), callback_type="pr_norm", atol=0.0)
            self.gmres_iters += len(its)
            res = np.linalg.norm(self.matvec(x) - b) / bn
            if progress:
                progress(f"  cycle {cyc+1}: {self.gmres_iters} its, true residual {res:.2e} ({time.time()-t0:.0f} s)")
            if res < tol:
                self.converged = True
                break
            if time_limit is not None and time.time() - t0 > time_limit:
                break
        self.gmres_res = float(res)
        self.t_solve = time.time() - t0
        return x

    def stats(self):
        mem_A = sum(a.nbytes for a in self.A) / 1e6
        return dict(N=self.N, levels=self.nlev, boxes={l: self.nbox[l] for l in self.nbox},
                    L={l: self.L[l] for l in self.L}, K={l: self.grid[l].K for l in self.grid},
                    near_nnz=self.Znear.nnz, near_MB=self.Znear.data.nbytes / 1e6 * 1.5,
                    patterns_MB=mem_A, dense_MB=16.0 * self.N ** 2 / 1e6)
