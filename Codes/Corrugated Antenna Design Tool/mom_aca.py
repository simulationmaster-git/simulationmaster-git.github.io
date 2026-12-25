"""
mom_aca.py - compressed impedance matrix for mom_rwg: cluster tree + ACA + GMRES.

Step 5 of the feed + reflector solver chain. The dense N x N matrix of mom_rwg
(16 N^2 bytes) is replaced by a hierarchical (H-) matrix:

  * geometric bisection tree over the RWG basis functions (edge midpoints), leaves
    of `leaf` functions; unknowns are renumbered so every cluster is a contiguous range
  * block partition: well-separated cluster pairs (admissible, min(diam) <= eta * dist)
    are stored as low-rank products U V from adaptive cross approximation (ACA with
    partial pivoting, Bebendorf): only O(r (m + n)) matrix entries are ever computed;
    neighbouring pairs are computed densely with the full singularity treatment of
    mom_rwg (self, shared-vertex and near-pair rules)
  * Z is complex symmetric, so only one block of every (t,s)/(s,t) pair is stored
  * solution by restarted GMRES with a sparse near-field ILU preconditioner

Typical use:
    op = HMatrix(mesh, k, eps=1e-4).build(progress=print)
    x = op.solve(b)            # b, x in the mesh's own basis numbering
"""
import time
from dataclasses import dataclass

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import LinearOperator, gmres, spilu

import mom_rwg as M


# --------------------------------------------------------------------------
# entry evaluator
# --------------------------------------------------------------------------
class Entries:
    """Z_mn for arbitrary sets of rows / columns (basis indices of the mesh)."""

    def __init__(self, mesh, k):
        self.m, self.k = mesh, k
        idx, coef = mesh.idx, mesh.coef
        t, i = np.nonzero(idx >= 0)
        n = idx[t, i]
        order = np.argsort(n, kind="stable")
        t, i, n = t[order], i[order], n[order]
        self.btri = t.reshape(-1, 2)            # (N,2) triangles of each basis function
        self.bloc = i.reshape(-1, 2)            # local free-vertex index in those triangles
        self.bcoef = coef[t, i].reshape(-1, 2)  # +-edge length
        self.bcent = mesh.verts[0:0]            # placeholder
        # basis centre: mid-point of the shared edge = mean of the two triangle centroids
        self.bcent = 0.5 * (mesh.cent[self.btri[:, 0]] + mesh.cent[self.btri[:, 1]])

    def _C(self, to, ts, accurate):
        """(3|to|, 3|ts|) matrix of local EFIE blocks for all triangle pairs."""
        m, k = self.m, self.k
        nt, ns = len(to), len(ts)
        a = np.repeat(to, ns)
        b = np.tile(ts, nt)
        out = np.empty((nt * ns, 3, 3), complex)
        step = 400000
        for s0 in range(0, len(a), step):
            sl = slice(s0, s0 + step)
            aa, bb = a[sl], b[sl]
            Psi, M0 = M._pair_C(m.V[aa], m.V[bb], k, 3)
            C = M._combine(Psi, M0, k)
            if accurate:
                share = (m.tris[aa][:, :, None] == m.tris[bb][:, None, :]).any(axis=(1, 2))
                dist = np.linalg.norm(m.cent[aa] - m.cent[bb], axis=1)
                near = (~share) & (dist < 2.0 * (m.rad[aa] + m.rad[bb]))
                if near.any():
                    Pn, Mn = M._pair_C(m.V[aa[near]], m.V[bb[near]], k, 7)
                    C[near] = M._combine(Pn, Mn, k)
                if share.any():
                    Ps, Ms = M._singular_C(m.V[aa[share]], m.V[bb[share]], m.area[aa[share]], m.area[bb[share]], k)
                    C[share] = M._combine(Ps, Ms, k)
            out[sl] = C
        return out.reshape(nt, ns, 3, 3).transpose(0, 2, 1, 3).reshape(3 * nt, 3 * ns)

    def block(self, rows, cols, accurate=False):
        rows, cols = np.asarray(rows), np.asarray(cols)
        to, inv_o = np.unique(self.btri[rows].ravel(), return_inverse=True)
        ts, inv_s = np.unique(self.btri[cols].ravel(), return_inverse=True)
        C = self._C(to, ts, accurate)
        po = inv_o.reshape(-1, 2)
        ps = inv_s.reshape(-1, 2)
        Z = np.zeros((len(rows), len(cols)), complex)
        for a in range(2):
            ro = 3 * po[:, a] + self.bloc[rows, a]
            co = self.bcoef[rows, a]
            for b in range(2):
                cs = 3 * ps[:, b] + self.bloc[cols, b]
                cc = self.bcoef[cols, b]
                Z += co[:, None] * cc[None, :] * C[ro[:, None], cs[None, :]]
        return Z


# --------------------------------------------------------------------------
# adaptive cross approximation (partial pivoting)
# --------------------------------------------------------------------------
def aca(row_fun, col_fun, m, n, eps, max_rank):
    U, V = [], []
    used_r = np.zeros(m, bool)
    used_c = np.zeros(n, bool)
    norm2 = 0.0
    i = 0
    n_eval = 0
    for _ in range(min(max_rank, m, n)):
        r = row_fun(i)
        n_eval += 1
        for u, v in zip(U, V):
            r = r - u[i] * v
        used_r[i] = True
        rr = np.abs(r)
        rr[used_c] = -1
        j = int(np.argmax(rr))
        if rr[j] <= 1e-300:
            rem = np.nonzero(~used_r)[0]
            if len(rem) == 0:
                break
            i = int(rem[0])
            continue
        v = r / r[j]
        c = col_fun(j)
        n_eval += 1
        for u2, v2 in zip(U, V):
            c = c - v2[j] * u2
        used_c[j] = True
        cross = 0.0
        for u2, v2 in zip(U, V):
            cross += (np.vdot(u2, c) * np.vdot(v2, v))
        norm2 += np.vdot(c, c).real * np.vdot(v, v).real + 2 * cross.real
        U.append(c)
        V.append(v)
        if np.linalg.norm(c) * np.linalg.norm(v) <= eps * np.sqrt(max(norm2, 1e-300)):
            break
        ca = np.abs(c)
        ca[used_r] = -1
        i = int(np.argmax(ca))
        if ca[i] < 0:
            break
    if not U:
        return np.zeros((m, 0), complex), np.zeros((0, n), complex), n_eval
    return np.stack(U, 1), np.stack(V, 0), n_eval


# --------------------------------------------------------------------------
# cluster tree and block partition
# --------------------------------------------------------------------------
@dataclass
class Node:
    lo: int
    hi: int
    bmin: np.ndarray
    bmax: np.ndarray
    kids: tuple = ()

    @property
    def leaf(self):
        return not self.kids

    @property
    def size(self):
        return self.hi - self.lo

    @property
    def diam(self):
        return float(np.linalg.norm(self.bmax - self.bmin))


def build_tree(pts, leaf, margin):
    order = []

    def rec(idx):
        lo = len(order)
        if len(idx) <= leaf:
            order.extend(idx.tolist())
            p = pts[idx]
            return Node(lo, len(order), p.min(0) - margin, p.max(0) + margin)
        p = pts[idx]
        ax = int(np.argmax(p.max(0) - p.min(0)))
        srt = idx[np.argsort(p[:, ax], kind="stable")]
        h = len(srt) // 2
        a, b = rec(srt[:h]), rec(srt[h:])
        return Node(a.lo, b.hi, np.minimum(a.bmin, b.bmin), np.maximum(a.bmax, b.bmax), (a, b))

    root = rec(np.arange(len(pts)))
    return root, np.array(order)


def _dist(a, b):
    return float(np.linalg.norm(np.maximum(0.0, np.maximum(a.bmin - b.bmax, b.bmin - a.bmax))))


class HMatrix:
    def __init__(self, mesh, k, eps=1e-4, leaf=64, eta=1.5, max_rank=150, prec_radius=None):
        self.mesh, self.k, self.eps = mesh, k, eps
        self.leaf, self.eta, self.max_rank = leaf, eta, max_rank
        self.ent = Entries(mesh, k)
        self.N = mesh.N
        h = float(np.max(mesh.rad))
        self.h = h
        self.prec_radius = prec_radius or 2.5 * float(np.median(mesh.rad))
        self.root, self.perm = build_tree(self.ent.bcent, leaf, margin=h)
        self.inv = np.empty_like(self.perm)
        self.inv[self.perm] = np.arange(self.N)
        self.far, self.near, self.diag = [], [], []
        self._partition(self.root, self.root)

    # ---- partition (Z symmetric: store each off-diagonal pair once) ----
    def _admissible(self, t, s):
        d = _dist(t, s)
        return d > 3.0 * self.h and min(t.diam, s.diam) <= self.eta * d

    def _partition(self, t, s):
        if t is s:
            if t.leaf:
                self.diag.append(t)
            else:
                a, b = t.kids
                self._partition(a, a)
                self._partition(b, b)
                self._partition(a, b)
            return
        if self._admissible(t, s):
            self.far.append((t, s))
        elif t.leaf and s.leaf:
            self.near.append((t, s))
        else:
            if (not t.leaf) and (s.leaf or t.size >= s.size):
                for c in t.kids:
                    self._partition(c, s)
            else:
                for c in s.kids:
                    self._partition(t, c)

    # ---- assembly (resumable) ----
    def build(self, progress=None, time_limit=None):
        """Fill the blocks. With `time_limit` (seconds) the call stops early and returns
        False; call build() again (or pickle the object and continue in another process)
        to resume where it stopped. Returns True when the matrix is complete."""
        say = progress or (lambda s: None)
        t0 = time.time()
        if not hasattr(self, "_state"):
            self._state = dict(phase=0, q=0, elapsed=0.0)
            self.lr, self.dense, self.dd = [], [], []
            self.n_evals = 0
            self._prec = None
        st, P = self._state, self.perm
        out_of_time = lambda: time_limit is not None and time.time() - t0 > time_limit
        if st["phase"] == 0:
            for q in range(st["q"], len(self.diag)):
                if out_of_time():
                    st["q"] = q; st["elapsed"] += time.time() - t0
                    return False
                t = self.diag[q]
                r = P[t.lo:t.hi]
                self.dd.append((t.lo, t.hi, self.ent.block(r, r, accurate=True)))
            st["phase"], st["q"] = 1, 0
        if st["phase"] == 1:
            for q in range(st["q"], len(self.near)):
                if out_of_time():
                    st["q"] = q; st["elapsed"] += time.time() - t0
                    say(f"  near blocks {q}/{len(self.near)} ({st['elapsed']:.0f} s) - paused")
                    return False
                t, s_ = self.near[q]
                self.dense.append((t.lo, t.hi, s_.lo, s_.hi,
                                   self.ent.block(P[t.lo:t.hi], P[s_.lo:s_.hi], accurate=True)))
            st["phase"], st["q"] = 2, 0
            say(f"  near blocks done ({len(self.diag)} diag + {len(self.near)} off-diag), "
                f"{st['elapsed'] + time.time() - t0:.0f} s")
        for q in range(st["q"], len(self.far)):
            if out_of_time():
                st["q"] = q; st["elapsed"] += time.time() - t0
                say(f"  far block {q}/{len(self.far)} ({st['elapsed']:.0f} s) - paused")
                return False
            t, s_ = self.far[q]
            r, c = P[t.lo:t.hi], P[s_.lo:s_.hi]
            m, n = len(r), len(c)
            if min(m, n) <= 6:
                self.dense.append((t.lo, t.hi, s_.lo, s_.hi, self.ent.block(r, c, accurate=False)))
                continue
            row_f = lambda i: self.ent.block(r[i:i + 1], c, False)[0]
            col_f = lambda j: self.ent.block(r, c[j:j + 1], False)[:, 0]
            Um, Vm, ne = aca(row_f, col_f, m, n, self.eps, self.max_rank)
            self.n_evals += ne
            if Um.shape[1] * (m + n) >= m * n:
                self.dense.append((t.lo, t.hi, s_.lo, s_.hi, self.ent.block(r, c, accurate=False)))
            else:
                self.lr.append((t.lo, t.hi, s_.lo, s_.hi, Um, Vm))
            if progress and q % 500 == 0:
                say(f"  far block {q}/{len(self.far)} ({st['elapsed'] + time.time() - t0:.0f} s)")
        st["phase"], st["q"] = 3, len(self.far)
        st["elapsed"] += time.time() - t0
        self.t_build = st["elapsed"]
        return True

    def save(self, path):
        import pickle
        with open(path, "wb") as fh:
            pickle.dump(self, fh, protocol=pickle.HIGHEST_PROTOCOL)

    @staticmethod
    def load(path):
        import pickle
        with open(path, "rb") as fh:
            return pickle.load(fh)

    # ---- statistics ----
    def memory_bytes(self):
        b = sum(d[2].nbytes for d in self.dd) + sum(d[4].nbytes for d in self.dense)
        b += sum(u.nbytes + v.nbytes for (_, _, _, _, u, v) in self.lr)
        return b

    def stats(self):
        ranks = [u.shape[1] for (_, _, _, _, u, _) in self.lr]
        return dict(N=self.N, far=len(self.far), lowrank=len(self.lr), near=len(self.near) + len(self.diag),
                    dense_far=len(self.far) - len(self.lr), mean_rank=float(np.mean(ranks)) if ranks else 0,
                    max_rank=max(ranks) if ranks else 0, memory_MB=self.memory_bytes() / 1e6,
                    dense_MB=16.0 * self.N ** 2 / 1e6, entry_evals=self.n_evals, build_s=self.t_build)

    # ---- operator (permuted ordering) ----
    def matvec_p(self, x):
        y = np.zeros(self.N, complex)
        for lo, hi, D in self.dd:
            y[lo:hi] += D @ x[lo:hi]
        for r0, r1, c0, c1, D in self.dense:
            y[r0:r1] += D @ x[c0:c1]
            y[c0:c1] += D.T @ x[r0:r1]
        for r0, r1, c0, c1, U, V in self.lr:
            y[r0:r1] += U @ (V @ x[c0:c1])
            y[c0:c1] += V.T @ (U.T @ x[r0:r1])
        return y

    def matvec(self, x):
        return self.matvec_p(np.asarray(x, complex)[self.perm])[self.inv]

    # ---- near-field sparse preconditioner ----
    def _build_prec(self, drop_tol=1e-3, fill=20):
        rows, cols, vals = [], [], []
        pc = self.ent.bcent[self.perm]
        R2 = self.prec_radius ** 2
        def add(r0, r1, c0, c1, D, sym):
            d2 = ((pc[r0:r1, None, :] - pc[None, c0:c1, :]) ** 2).sum(-1)
            ii, jj = np.nonzero(d2 < R2)
            rows.append(ii + r0); cols.append(jj + c0); vals.append(D[ii, jj])
            if sym:
                rows.append(jj + c0); cols.append(ii + r0); vals.append(D[ii, jj])
        for lo, hi, D in self.dd:
            add(lo, hi, lo, hi, D, False)
        for r0, r1, c0, c1, D in self.dense:
            add(r0, r1, c0, c1, D, True)
        A = coo_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                       shape=(self.N, self.N)).tocsc()
        self.prec_nnz = A.nnz
        ilu = spilu(A, drop_tol=drop_tol, fill_factor=fill, diag_pivot_thresh=1.0,
                    permc_spec="MMD_AT_PLUS_A")
        self._prec = LinearOperator((self.N, self.N), matvec=ilu.solve, dtype=complex)

    def solve(self, b, tol=1e-4, restart=200, maxiter=40, progress=None, time_limit=None, x0=None):
        """GMRES in the permuted ordering; b and the result in the mesh's numbering.
        With time_limit (s) a TimeoutError is raised carrying the current iterate in
        .x so the solve can be continued with x0=."""
        t0 = time.time()
        if self._prec is None:
            self._build_prec()
            if progress:
                progress(f"  preconditioner: {self.prec_nnz} near-field entries, built in {time.time()-t0:.0f} s")
        bp = np.asarray(b, complex)[self.perm]
        A = LinearOperator((self.N, self.N), matvec=self.matvec_p, dtype=complex)
        hist = []

        def cb(r):
            hist.append(r)
            if progress and len(hist) % 25 == 0:
                progress(f"  GMRES it {len(hist)}: rel. residual {r:.2e} ({time.time()-t0:.0f} s)")
            if time_limit is not None and time.time() - t0 > time_limit:
                raise TimeoutError

        x0p = None if x0 is None else np.asarray(x0, complex)[self.perm]
        try:
            xp, info = gmres(A, bp, x0=x0p, M=self._prec, rtol=tol, restart=restart, maxiter=maxiter,
                             callback=cb, callback_type="pr_norm", atol=0.0)
        except TimeoutError:
            raise
        res = np.linalg.norm(self.matvec_p(xp) - bp) / np.linalg.norm(bp)
        self.gmres_iters, self.gmres_info, self.gmres_res = len(hist), info, float(res)
        self.t_solve = time.time() - t0
        return xp[self.inv]
