"""
mom_rwg.py - 3D method-of-moments (RWG / EFIE) solver for perfectly conducting
surfaces, with a waveguide-port excitation for horn feeds.

Step 4 of the feed + reflector solver chain.

Formulation
-----------
Time dependence exp(+j w t). Electric field integral equation on a triangulated PEC
surface (open or closed), Galerkin testing with Rao-Wilton-Glisson (RWG) functions:

    Z_mn = j w mu  int int f_m . f_n G  -  (j / w eps)  int int (div f_m)(div f_n) G,
    G = exp(-jkR) / (4 pi R),      Z I = V,   V_m = <f_m, E_inc>

Singularities: for triangle pairs that share a vertex (including self terms) the
1/R part of G is integrated analytically over the source triangle (Wilton et al.
1984 potential integrals); the smooth remainder uses Gauss quadrature. Near pairs use
a 7-point rule, far pairs a 3-point rule.

Waveguide port
--------------
The horn is meshed together with a straight circular waveguide section closed by a
back short. A magnetic-current sheet M = -z x e_TE11 placed inside the guide launches
the TE11 mode in both directions; the short and the horn walls are handled by the
EFIE. The reflection coefficient of the horn is extracted from the TE11 wall-current
pattern (forward and backward waves) in a window of the straight section.

Dense storage: N unknowns cost 16 N^2 bytes (4000 unknowns ~ 260 MB). Larger
structures (corrugated horns) need the ACA/MLFMM acceleration of the next step.
"""
import time

import numpy as np
from scipy.sparse import coo_matrix
from scipy.special import jn_zeros, jnp_zeros, jv, jvp

C0 = 299792458.0
MU0 = 4e-7 * np.pi
EPS0 = 1.0 / (MU0 * C0 ** 2)
ETA0 = MU0 * C0


# --------------------------------------------------------------------------
# quadrature on triangles (barycentric, weights sum to 1)
# --------------------------------------------------------------------------
def tri_rule(n):
    if n == 1:
        return np.array([[1 / 3, 1 / 3, 1 / 3]]), np.array([1.0])
    if n == 3:
        b = np.array([[1 / 6, 1 / 6, 2 / 3], [1 / 6, 2 / 3, 1 / 6], [2 / 3, 1 / 6, 1 / 6]])
        return b, np.full(3, 1 / 3)
    if n == 7:
        s15 = np.sqrt(15.0)
        a1, a2 = (6 - s15) / 21, (6 + s15) / 21
        w1, w2 = (155 - s15) / 1200, (155 + s15) / 1200
        pts = [[1 / 3, 1 / 3, 1 / 3]]
        w = [9 / 40]
        for a, ww in ((a1, w1), (a2, w2)):
            c = 1 - 2 * a
            pts += [[a, a, c], [a, c, a], [c, a, a]]
            w += [ww] * 3
        return np.array(pts), np.array(w)
    raise ValueError("rule must be 1, 3 or 7")


def tri_quadrature(n, level=0):
    """Rule `n` applied on each sub-triangle of `level` uniform 1->4 subdivisions."""
    b, w = tri_rule(n)
    if level == 0:
        return b, w
    subs = [np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1.0]])]
    for _ in range(level):
        new = []
        for s in subs:
            a, bb, c = s
            m_ab, m_bc, m_ca = (a + bb) / 2, (bb + c) / 2, (c + a) / 2
            new += [np.array([a, m_ab, m_ca]), np.array([m_ab, bb, m_bc]),
                    np.array([m_ca, m_bc, c]), np.array([m_ab, m_bc, m_ca])]
        subs = new
    B = np.concatenate([b @ s for s in subs])
    W = np.concatenate([w / len(subs)] * len(subs))
    return B, W


# --------------------------------------------------------------------------
# mesh of a body of revolution
# --------------------------------------------------------------------------
def _strip(a, b):
    """Triangulate between two vertex rings (lists of ids, azimuth j/n)."""
    na, nb = len(a), len(b)
    tris = []
    if na == 1:
        return [(a[0], b[j], b[(j + 1) % nb]) for j in range(nb)]
    if nb == 1:
        return [(b[0], a[(j + 1) % na], a[j]) for j in range(na)]
    i = j = 0
    for _ in range(na + nb):
        if (i + 1) / na <= (j + 1) / nb:
            tris.append((a[i % na], b[j % nb], a[(i + 1) % na]))
            i += 1
        else:
            tris.append((a[i % na], b[j % nb], b[(j + 1) % nb]))
            j += 1
    return tris


def revolve_mesh(profile, h, n_min=8):
    """Triangular mesh of the surface obtained by revolving the polyline
    `profile` = [(rho, z), ...] about the z axis (rho >= 0). Edge length ~ h.
    Returns verts (Nv,3), tris (Nt,3) and the list of ring z-values."""
    rings = []     # (rho, z)
    for (r0, z0), (r1, z1) in zip(profile[:-1], profile[1:]):
        m = max(1, int(np.ceil(np.hypot(r1 - r0, z1 - z0) / h - 1e-9)))
        for s in range(m):
            rings.append((r0 + (r1 - r0) * s / m, z0 + (z1 - z0) * s / m))
    rings.append(tuple(profile[-1]))
    verts, ring_ids = [], []
    for rho, z in rings:
        if rho < 1e-12:
            ring_ids.append([len(verts)])
            verts.append([0.0, 0.0, z])
            continue
        n = max(n_min, 4 * int(np.ceil(2 * np.pi * rho / h / 4)))
        ids = []
        for j in range(n):
            ph = 2 * np.pi * j / n
            ids.append(len(verts))
            verts.append([rho * np.cos(ph), rho * np.sin(ph), z])
        ring_ids.append(ids)
    tris = []
    for a, b in zip(ring_ids[:-1], ring_ids[1:]):
        tris += _strip(a, b)
    return np.array(verts), np.array(tris, dtype=int), [r[1] for r in rings]


# --------------------------------------------------------------------------
class MeshError(ValueError):
    """Raised for meshes that cannot be used for an RWG discretisation."""


class Mesh:
    """Triangle surface mesh with RWG basis functions.

    validate=True (default) checks, and raises MeshError for: non-finite coordinates,
    out-of-range or repeated vertex indices, degenerate (zero / sliver) triangles, duplicate
    (coincident) vertices, duplicate triangles and non-manifold edges (shared by more than
    two triangles). Free edges (open surfaces) are allowed and counted; unreferenced
    vertices only produce a warning. The findings are kept in `self.report`.

    Orientation: the EFIE with RWG functions does not need consistently oriented triangles
    (the RWG function is defined by the geometry of the two triangles, not by their
    normals; see test_mom_validation.py). The consistency of the orientation is still
    reported (`report['inconsistent_edges']`), and orient=True re-orients every connected
    component consistently (closed components outward) for use with normal-dependent
    operators (MFIE/CFIE, physical-optics hand-off) or for plotting."""

    def __init__(self, verts, tris, validate=True, orient=False, tol=1e-9):
        self.verts = np.asarray(verts, float)
        self.tris = np.asarray(tris, int)
        self.report = {}
        if validate:
            self.validate(tol)
        else:
            self.report = {}
        self.report["inconsistent_edges"] = self.orientation_defects()
        if orient:
            self.orient_consistently()
            self.report["inconsistent_edges_after_orient"] = self.orientation_defects()
        self._geometry()
        self.build_rwg()

    def _geometry(self):
        self.V = self.verts[self.tris]                     # (Nt,3,3)
        c = np.cross(self.V[:, 1] - self.V[:, 0], self.V[:, 2] - self.V[:, 0])
        self.area = 0.5 * np.linalg.norm(c, axis=1)
        self.normal = c / (2 * self.area[:, None])
        self.cent = self.V.mean(axis=1)
        self.rad = np.linalg.norm(self.V - self.cent[:, None, :], axis=2).max(axis=1)

    # ---- validation (R1) ----
    def validate(self, tol=1e-9):
        import warnings
        from scipy.spatial import cKDTree
        V, T = self.verts, self.tris
        errs, rep = [], {}
        if V.ndim != 2 or V.shape[1] != 3 or T.ndim != 2 or T.shape[1] != 3:
            raise MeshError("verts must be (Nv,3) and tris (Nt,3)")
        if not np.isfinite(V).all():
            raise MeshError("non-finite vertex coordinates")
        bad_idx = np.nonzero((T < 0).any(1) | (T >= len(V)).any(1))[0]
        rep["invalid_indices"] = len(bad_idx)
        if len(bad_idx):
            raise MeshError(f"{len(bad_idx)} triangles reference vertices outside 0..{len(V)-1} "
                            f"(first: {bad_idx[:5].tolist()})")
        rep_v = np.nonzero((T[:, 0] == T[:, 1]) | (T[:, 1] == T[:, 2]) | (T[:, 0] == T[:, 2]))[0]
        rep["repeated_vertex_in_triangle"] = len(rep_v)
        if len(rep_v):
            errs.append(f"{len(rep_v)} triangles use the same vertex twice (first: {rep_v[:5].tolist()})")
        P = V[T]
        e = np.stack([P[:, 1] - P[:, 0], P[:, 2] - P[:, 1], P[:, 0] - P[:, 2]], 1)
        l2 = (e ** 2).sum(-1).max(1)
        area = 0.5 * np.linalg.norm(np.cross(e[:, 0], -e[:, 2]), axis=1)
        degen = np.nonzero(area <= 1e-8 * np.maximum(l2, 1e-300))[0]      # sliver / zero area
        rep["degenerate_triangles"] = len(degen)
        if len(degen):
            errs.append(f"{len(degen)} degenerate (zero-area or sliver) triangles (first: {degen[:5].tolist()})")
        diag = np.linalg.norm(V.max(0) - V.min(0))
        pairs = cKDTree(V).query_pairs(tol * max(diag, 1e-300), output_type="ndarray")
        rep["duplicate_vertices"] = len(pairs)
        if len(pairs):
            errs.append(f"{len(pairs)} coincident vertex pairs, e.g. vertices {pairs[0].tolist()} "
                        f"(merge them: the connectivity would otherwise be wrong)")
        srt = np.sort(T, axis=1)
        _, cnt = np.unique(srt, axis=0, return_counts=True)
        rep["duplicate_triangles"] = int((cnt > 1).sum())
        if rep["duplicate_triangles"]:
            errs.append(f"{rep['duplicate_triangles']} duplicated triangles")
        ed = np.concatenate([np.sort(T[:, [0, 1]], 1), np.sort(T[:, [1, 2]], 1), np.sort(T[:, [2, 0]], 1)])
        ue, ecount = np.unique(ed, axis=0, return_counts=True)
        rep["non_manifold_edges"] = int((ecount > 2).sum())
        rep["free_edges"] = int((ecount == 1).sum())
        rep["interior_edges"] = int((ecount == 2).sum())
        if rep["non_manifold_edges"]:
            bad = ue[ecount > 2][:3].tolist()
            errs.append(f"{rep['non_manifold_edges']} non-manifold edges shared by more than two triangles "
                        f"(first: {bad}); RWG functions are undefined there")
        used = np.zeros(len(V), bool)
        used[T.ravel()] = True
        rep["unreferenced_vertices"] = int((~used).sum())
        if rep["unreferenced_vertices"]:
            warnings.warn(f"{rep['unreferenced_vertices']} vertices are not used by any triangle")
        self.report = rep
        if errs:
            raise MeshError("invalid mesh: " + "; ".join(errs))
        return rep

    # ---- orientation (R2) ----
    def _edge_table(self):
        T = self.tris
        a = np.concatenate([T[:, 0], T[:, 1], T[:, 2]])
        b = np.concatenate([T[:, 1], T[:, 2], T[:, 0]])
        tri = np.tile(np.arange(len(T)), 3)
        key = np.minimum(a, b).astype(np.int64) * len(self.verts) + np.maximum(a, b)
        return a, b, tri, key

    def orientation_defects(self):
        """Number of interior edges whose two triangles traverse the edge in the same direction
        (0 for a consistently oriented surface)."""
        a, b, tri, key = self._edge_table()
        order = np.argsort(key, kind="stable")
        _, start, counts = np.unique(key[order], return_index=True, return_counts=True)
        st = start[counts == 2]
        i, j = order[st], order[st + 1]
        return int(np.sum((a[i] == a[j]) & (b[i] == b[j])))

    def orient_consistently(self):
        """Flip triangles so every connected component is consistently oriented; closed
        components are made outward (positive enclosed volume). Returns number flipped."""
        from collections import deque
        T = self.tris.copy()
        nt = len(T)
        edge_tris = {}
        for t in range(nt):
            for i in range(3):
                a, b = T[t, i], T[t, (i + 1) % 3]
                edge_tris.setdefault((min(a, b), max(a, b)), []).append(t)
        seen = np.zeros(nt, bool)
        flips = 0
        for s0 in range(nt):
            if seen[s0]:
                continue
            comp = [s0]; seen[s0] = True; dq = deque([s0])
            while dq:
                t = dq.popleft()
                for i in range(3):
                    a, b = T[t, i], T[t, (i + 1) % 3]
                    lst = edge_tris[(min(a, b), max(a, b))]
                    if len(lst) != 2:
                        continue
                    u = lst[0] if lst[1] == t else lst[1]
                    if seen[u]:
                        continue
                    # neighbour must traverse the edge as (b, a)
                    ua = [(T[u, j], T[u, (j + 1) % 3]) for j in range(3)]
                    if (a, b) in ua:
                        T[u] = T[u][[0, 2, 1]]
                        flips += 1
                    seen[u] = True; comp.append(u); dq.append(u)
            # closed component -> outward
            comp = np.array(comp)
            sub = T[comp]
            ed = np.concatenate([np.sort(sub[:, [0, 1]], 1), np.sort(sub[:, [1, 2]], 1), np.sort(sub[:, [2, 0]], 1)])
            _, c = np.unique(ed, axis=0, return_counts=True)
            if (c == 2).all():
                P = self.verts[sub]
                vol = np.einsum("td,td->t", P[:, 0], np.cross(P[:, 1], P[:, 2])).sum() / 6
                if vol < 0:
                    T[comp] = T[comp][:, [0, 2, 1]]
                    flips += len(comp)
        self.tris = T
        return flips

    def build_rwg(self):
        edges = {}
        for t, tri in enumerate(self.tris):
            for i in range(3):
                a, b = tri[(i + 1) % 3], tri[(i + 2) % 3]
                edges.setdefault((min(a, b), max(a, b)), []).append((t, i))
        nt = len(self.tris)
        idx = -np.ones((nt, 3), int)
        coef = np.zeros((nt, 3))
        n = 0
        ev = []
        for (a, b), lst in edges.items():
            if len(lst) != 2:
                continue
            ev.append((a, b))
            l = np.linalg.norm(self.verts[a] - self.verts[b])
            (tp, ip), (tm, im) = lst
            idx[tp, ip], coef[tp, ip] = n, +l
            idx[tm, im], coef[tm, im] = n, -l
            n += 1
        self.N, self.idx, self.coef = n, idx, coef
        self.edge_verts = np.array(ev, int).reshape(-1, 2)    # (N,2) vertex ids of every RWG edge
        rows = np.arange(nt * 3)
        ok = idx.reshape(-1) >= 0
        self.T = coo_matrix((coef.reshape(-1)[ok], (rows[ok], idx.reshape(-1)[ok])),
                            shape=(nt * 3, n)).tocsr()

    # current coefficients per local function: c_{t,i} I_{idx}
    def local_coeffs(self, I):
        out = np.zeros(self.idx.shape, complex)
        ok = self.idx >= 0
        out[ok] = self.coef[ok] * I[self.idx[ok]]
        return out

    def current_at(self, I, bary, tri_ids=None):
        """J at barycentric points `bary` (Q,3) of every (selected) triangle -> (nt,Q,3), pts."""
        sel = slice(None) if tri_ids is None else tri_ids
        V = self.V[sel]
        X = np.einsum("qk,tkd->tqd", bary, V)
        lc = self.local_coeffs(I)[sel]
        A = self.area[sel]
        J = np.einsum("ti,tqid->tqd", lc / (2 * A[:, None]), X[:, :, None, :] - V[:, None, :, :])
        return J, X


# --------------------------------------------------------------------------
# analytic potential integrals over a flat triangle (Wilton, Rao, Glisson 1984)
# --------------------------------------------------------------------------
def potential_integrals(P, V):
    """For points P (M,3) and triangles V (M,3,3):
    I0 = int 1/R dS',  I1 = int r'/R dS'  (R = |P - r'|)."""
    n = np.cross(V[:, 1] - V[:, 0], V[:, 2] - V[:, 0])
    n /= np.linalg.norm(n, axis=1)[:, None]
    d = np.einsum("md,md->m", P - V[:, 0], n)
    Pp = P - d[:, None] * n
    ad = np.abs(d)
    I0 = np.zeros(len(P))
    Iv = np.zeros((len(P), 3))
    tiny = 1e-300
    for i in range(3):
        a, b = V[:, i], V[:, (i + 1) % 3]
        L = b - a
        lh = L / np.linalg.norm(L, axis=1)[:, None]
        u = np.cross(lh, n)
        P0 = np.einsum("md,md->m", u, a - Pp)
        lp = np.einsum("md,md->m", lh, b - Pp)
        lm = np.einsum("md,md->m", lh, a - Pp)
        R02 = P0 ** 2 + d ** 2
        Rp, Rm = np.sqrt(R02 + lp ** 2), np.sqrt(R02 + lm ** 2)
        with np.errstate(divide="ignore", invalid="ignore"):
            num = np.where(lp >= 0, Rp + lp, R02 / (Rp - lp))
            den = np.where(lm >= 0, Rm + lm, R02 / (Rm - lm))
            lg = np.where(R02 > 1e-30, np.log(num / den), 0.0)
        at = (np.arctan2(P0 * lp, R02 + ad * Rp + tiny) - np.arctan2(P0 * lm, R02 + ad * Rm + tiny))
        I0 += P0 * lg - ad * at
        Iv += u * (0.5 * (R02 * lg + lp * Rp - lm * Rm))[:, None]
    return I0, Iv + Pp * I0[:, None]


# --------------------------------------------------------------------------
# impedance matrix
# --------------------------------------------------------------------------
def _pair_C(Vo, Vs, k, rule, smooth_only=False, level=0):
    """Local 3x3 EFIE blocks C[pair,i,j] (areas cancelled; see module doc) from a
    pair-wise quadrature. smooth_only: kernel (e^{-jkR}-1)/(4 pi R) (singular part
    handled analytically elsewhere)."""
    b, w = tri_quadrature(rule, level)
    Xo = np.einsum("pk,nkd->npd", b, Vo)   # (n,P,3)
    Xs = np.einsum("pk,nkd->npd", b, Vs)
    D = Xo[:, :, None, :] - Xs[:, None, :, :]
    R = np.linalg.norm(D, axis=3)
    with np.errstate(divide="ignore", invalid="ignore"):
        if smooth_only:
            G = np.where(R > 1e-12, (np.exp(-1j * k * R) - 1) / (4 * np.pi * R), -1j * k / (4 * np.pi))
        else:
            G = np.exp(-1j * k * R) / (4 * np.pi * R)
    GW = G * (w[:, None] * w[None, :])
    M0 = GW.sum(axis=(1, 2))
    M1o = np.einsum("npq,npd->nd", GW, Xo)
    M1s = np.einsum("npq,nqd->nd", GW, Xs)
    T1 = np.einsum("npq,npd->nqd", GW, Xo)
    M2 = np.einsum("nqd,nqd->n", T1, Xs)
    M1o_rj = np.einsum("nd,njd->nj", M1o, Vs)
    M1s_ri = np.einsum("nd,nid->ni", M1s, Vo)
    rr = np.einsum("nid,njd->nij", Vo, Vs)
    Psi = (M2[:, None, None] - M1o_rj[:, None, :] - M1s_ri[:, :, None] + rr * M0[:, None, None])
    return Psi, M0


def _combine(Psi, M0, k):
    w = k * C0
    return 1j * w * MU0 / 4 * Psi - (1j / (w * EPS0)) * M0[:, None, None] * np.ones((1, 3, 3))


SING_OUTER_LEVEL = 3      # subdivisions of the outer rule for shared-vertex pairs (error ~1e-4 for the self term)
SING_SMOOTH_LEVEL = 1     # subdivisions for the smooth remainder (level 2 is 3x slower for <2x gain)


def _singular_C(Vo, Vs, Ao, As, k, level=None, smooth_level=None):
    """Pairs sharing a vertex: analytic 1/R part (outer rule subdivided `level` times,
    because the analytic inner integral is not smooth near shared edges/vertices)
    + remainder (e^{-jkR}-1)/(4 pi R). The remainder has a conical singularity in R, so it is
    integrated with a rule subdivided `smooth_level` times on both triangles (a plain
    7 x 7 rule leaves a ~1e-3 error in the self term, see test_mom_validation.py).
    Ao is not needed: the physical areas cancel in the normalised blocks (see _pair_C)."""
    level = SING_OUTER_LEVEL if level is None else level
    smooth_level = SING_SMOOTH_LEVEL if smooth_level is None else smooth_level
    Psi_s, M0_s = _pair_C(Vo, Vs, k, 7, smooth_only=True, level=smooth_level)
    b, wq = tri_quadrature(7, level)
    nq = len(wq)
    n = len(Vo)
    Xo = np.einsum("pk,nkd->npd", b, Vo)                              # (n,nq,3)
    Vrep = np.repeat(Vs, nq, axis=0)
    I0, I1 = potential_integrals(Xo.reshape(-1, 3), Vrep)
    I0, I1 = I0.reshape(n, nq), I1.reshape(n, nq, 3)
    d_i = Xo[:, :, None, :] - Vo[:, None, :, :]                       # (n,nq,3i,3)
    t1 = np.einsum("npid,npd->npi", d_i, I1)
    t2 = np.einsum("npid,njd->npij", d_i, Vs)
    Psi_sing = np.einsum("p,npij->nij", wq, t1[:, :, :, None] - t2 * I0[:, :, None, None]) / (4 * np.pi * As[:, None, None])
    M0_sing = np.einsum("p,np->n", wq, I0) / (4 * np.pi * As)
    return Psi_s + Psi_sing, M0_s + M0_sing


def fill_Z(mesh, k, chunk=40, near_factor=2.0, progress=None):
    Nt, N = len(mesh.tris), mesh.N
    Z = np.zeros((N, N), complex)
    tris, V, cent, rad, area = mesh.tris, mesh.V, mesh.cent, mesh.rad, mesh.area
    T = mesh.T
    for lo in range(0, Nt, chunk):
        hi = min(Nt, lo + chunk)
        B = hi - lo
        to = np.repeat(np.arange(lo, hi), Nt)
        ts = np.tile(np.arange(Nt), B)
        Psi, M0 = _pair_C(V[to], V[ts], k, 3)
        C = _combine(Psi, M0, k)
        share = (tris[to][:, :, None] == tris[ts][:, None, :]).any(axis=(1, 2))
        dist = np.linalg.norm(cent[to] - cent[ts], axis=1)
        near = (~share) & (dist < near_factor * (rad[to] + rad[ts]))
        if near.any():
            Pn, Mn = _pair_C(V[to[near]], V[ts[near]], k, 7)
            C[near] = _combine(Pn, Mn, k)
        if share.any():
            Ps, Ms = _singular_C(V[to[share]], V[ts[share]], area[to[share]], area[ts[share]], k)
            C[share] = _combine(Ps, Ms, k)
        C4 = C.reshape(B, Nt, 3, 3).transpose(0, 2, 1, 3).reshape(3 * B, 3 * Nt)
        X = (T.T @ C4.T).T                                            # (3B, N)
        Z += T[3 * lo:3 * hi].T @ X
        if progress and (lo // chunk) % 10 == 0:
            progress(f"Z fill {hi}/{Nt} triangles")
    return Z


# --------------------------------------------------------------------------
# excitation, fields, far field
# --------------------------------------------------------------------------
def excitation(mesh, Efun, near_mask=None, rule=7, level_near=2):
    """V_m = <f_m, E_inc>. Efun(points (M,3)) -> (M,3). Triangles in near_mask use a
    subdivided rule (for sources very close to the surface)."""
    Nt = len(mesh.tris)
    vloc = np.zeros((Nt, 3), complex)
    groups = [(np.ones(Nt, bool) if near_mask is None else ~near_mask, 0)]
    if near_mask is not None and near_mask.any():
        groups.append((near_mask, level_near))
    for mask, lvl in groups:
        ids = np.nonzero(mask)[0]
        if len(ids) == 0:
            continue
        b, w = tri_quadrature(rule, lvl)
        for s in range(0, len(ids), 200):
            sel = ids[s:s + 200]
            Vt = mesh.V[sel]
            X = np.einsum("qk,tkd->tqd", b, Vt)
            E = Efun(X.reshape(-1, 3)).reshape(len(sel), len(w), 3)
            d = X[:, :, None, :] - Vt[:, None, :, :]                   # (t,q,i,3)
            vloc[sel] = 0.5 * np.einsum("q,tqid,tqd->ti", w, d, E)
    return mesh.T.T @ vloc.reshape(-1)


def plane_wave(k, E0=(1.0, 0, 0), kdir=(0, 0, 1.0)):
    E0, kd = np.asarray(E0, complex), np.asarray(kdir, float)
    return lambda P: E0[None, :] * np.exp(-1j * k * (P @ kd))[:, None]


def far_field(mesh, I, k, dirs, origin=(0, 0, 0), M_sources=None, rule=7):
    """E_far (E = E_far e^{-jkr}/r) at unit directions dirs (n,3); optional magnetic
    current points M_sources = (pts (q,3), M (q,3) weighted by area)."""
    b, w = tri_rule(rule)
    J, X = mesh.current_at(I, b)
    Jw = (J * (w[None, :, None] * mesh.area[:, None, None])).reshape(-1, 3)
    Xq = X.reshape(-1, 3) - np.asarray(origin)
    F = np.empty((len(dirs), 3), complex)
    for s in range(0, len(dirs), 200):
        d = dirs[s:s + 200]
        F[s:s + 200] = np.exp(1j * k * (d @ Xq.T)) @ Jw
    E = -1j * k * ETA0 / (4 * np.pi) * (F - np.sum(F * dirs, axis=1)[:, None] * dirs)
    if M_sources is not None:
        Pm, Mw = M_sources
        Pm = Pm - np.asarray(origin)
        Fm = np.exp(1j * k * (dirs @ Pm.T)) @ Mw
        E = E + 1j * k / (4 * np.pi) * np.cross(dirs, Fm)
    return E


def sphere_dirs(ntheta=64, nphi=64):
    u, w = np.polynomial.legendre.leggauss(ntheta)
    th = np.arccos(u)
    ph = 2 * np.pi * np.arange(nphi) / nphi
    TH, PH = np.meshgrid(th, ph, indexing="ij")
    d = np.stack([np.sin(TH) * np.cos(PH), np.sin(TH) * np.sin(PH), np.cos(TH)], -1)
    W = (w[:, None] * (2 * np.pi / nphi)) * np.ones_like(PH)
    return d.reshape(-1, 3), W.reshape(-1), TH.reshape(-1), PH.reshape(-1)


def radiated_power(E, W):
    return float(np.sum(W * np.sum(np.abs(E) ** 2, axis=1)) / (2 * ETA0))


# --------------------------------------------------------------------------
# waveguide-fed horn
# --------------------------------------------------------------------------
class WaveguideHornMoM:
    """Circular-waveguide-fed PEC horn (any body-of-revolution profile).

    profile : [(rho, z), ...] starting on the axis at the back short (rho = 0) and
              running along the guide wall and the horn to the aperture.
    a_wg    : radius of the straight guide section (TE11 launched by a magnetic sheet)
    z_sheet : axial position of the sheet (default: 0.4 lambda_g from the short, placed
              midway between two mesh rings)
    The structure is x-polarised (E-plane phi = 0)."""

    def __init__(self, profile, freq, a_wg, h=None, z_sheet=None, progress=None):
        self.f, self.k = freq, 2 * np.pi * freq / C0
        self.lam = C0 / freq
        self.a = a_wg
        h = h or self.lam / 9
        say = progress or (lambda s: None)
        verts, tris, ring_z = revolve_mesh(profile, h)
        self.mesh = Mesh(verts, tris)
        self.profile = profile
        kc = jnp_zeros(1, 1)[0] / a_wg
        self.kc = kc
        self.beta = np.sqrt(self.k ** 2 - kc ** 2)
        rz = np.array(sorted(set(np.round(ring_z, 12))))
        if z_sheet is None:
            target = 0.4 * (2 * np.pi / self.beta)
            i = np.searchsorted(rz, target)
            z_sheet = 0.5 * (rz[i - 1] + rz[i])
        self.z_sheet = z_sheet
        self.h = h
        self.say = say
        self._build_sheet()
        say(f"mesh: {len(tris)} triangles, N = {self.mesh.N} unknowns; sheet at z = {z_sheet*1e3:.2f} mm")

    # ---- sheet magnetic current (TE11, class A, x-pol) ----
    def _build_sheet(self, nr=24, nphi=64):
        a = self.a
        x, w = np.polynomial.legendre.leggauss(nr)
        rho = 0.5 * a * (x + 1)
        wr = 0.5 * a * w * rho
        ph = 2 * np.pi * (np.arange(nphi) + 0.5) / nphi
        RHO, PH = np.meshgrid(rho, ph, indexing="ij")
        W = (wr[:, None] * (2 * np.pi / nphi)) * np.ones_like(PH)
        chi = jnp_zeros(1, 1)[0]
        kc = self.kc
        er = -(1 / RHO) * jv(1, kc * RHO) * np.cos(PH)
        ep = kc * jvp(1, kc * RHO) * np.sin(PH)
        nrm = chi * np.sqrt(np.pi / 2) * np.sqrt(1 - 1 / chi ** 2) * abs(jv(1, chi))
        er, ep = er / nrm, ep / nrm
        # M = -z x e = -e_rho phi_hat + e_phi rho_hat
        Mrho, Mphi = ep, -er
        Mx = Mrho * np.cos(PH) - Mphi * np.sin(PH)
        My = Mrho * np.sin(PH) + Mphi * np.cos(PH)
        self.sheet_pts = np.stack([RHO * np.cos(PH), RHO * np.sin(PH), np.full_like(RHO, self.z_sheet)], -1).reshape(-1, 3)
        self.sheet_M = np.stack([Mx, My, np.zeros_like(Mx)], -1).reshape(-1, 3)
        self.sheet_W = W.reshape(-1)

    def E_sheet(self, P):
        """E of the magnetic sheet (free space) at points P (M,3)."""
        k = self.k
        out = np.empty((len(P), 3), complex)
        Mw = self.sheet_M * self.sheet_W[:, None]
        for s in range(0, len(P), 400):
            Rv = P[s:s + 400, None, :] - self.sheet_pts[None, :, :]
            R = np.linalg.norm(Rv, axis=2)
            fac = (1 + 1j * k * R) * np.exp(-1j * k * R) / R ** 3
            out[s:s + 400] = np.einsum("mq,mqd->md", fac, np.cross(Rv, Mw[None, :, :])) / (4 * np.pi)
        return out

    # ---- solve ----
    def solve(self, progress=None, method="dense", eps=1e-4, leaf=64, eta=1.5, tol=1e-4):
        """method 'dense' (LU, O(N^2) memory), 'aca' (H-matrix + GMRES, mom_aca.py) or
        'mlfmm' (multilevel fast multipole + GMRES, mom_mlfmm.py). eps: ACA accuracy,
        tol: GMRES relative residual."""
        t0 = time.time()
        k = self.k
        near = np.abs(self.mesh.cent[:, 2] - self.z_sheet) < 2.5 * self.h
        if method == "dense":
            self.say("filling Z ...")
            Z = fill_Z(self.mesh, k, progress=progress)
            self.say(f"Z filled in {time.time()-t0:.0f} s; exciting ...")
            V = excitation(self.mesh, self.E_sheet, near_mask=near)
            self.say("solving ...")
            self.I = np.linalg.solve(Z, V)
        elif method == "aca":
            from mom_aca import HMatrix
            self.say("building compressed matrix ...")
            self.op = HMatrix(self.mesh, k, eps=eps, leaf=leaf, eta=eta)
            self.op.build(progress=self.say)
            self.say(f"built in {self.op.t_build:.0f} s; exciting ...")
            V = excitation(self.mesh, self.E_sheet, near_mask=near)
            self.say("GMRES ...")
            self.I = self.op.solve(V, tol=tol)
            self.say(f"GMRES: {self.op.gmres_iters} iterations, residual {self.op.gmres_res:.1e}")
        elif method == "mlfmm":
            from mom_mlfmm import MLFMM
            self.say("building MLFMM ...")
            self.op = MLFMM(self.mesh, k, digits=3)
            self.op.build_near(progress=self.say)
            self.op.build_patterns()
            self.say(f"built in {time.time()-t0:.0f} s; exciting ...")
            V = excitation(self.mesh, self.E_sheet, near_mask=near)
            self.say("GMRES ...")
            self.I = self.op.solve(V, tol=tol)
            self.say(f"GMRES: {self.op.gmres_iters} iterations, residual {self.op.gmres_res:.1e}")
        else:
            raise ValueError("method must be 'dense', 'aca' or 'mlfmm'")
        self.V = V
        self.t_solve = time.time() - t0
        self._extract()
        return self

    # ---- reflection coefficient from the TE11 wall-current pattern ----
    def _extract(self, window=None):
        m = self.mesh
        rho = np.hypot(m.cent[:, 0], m.cent[:, 1])
        L_guide = self.L_guide if hasattr(self, "L_guide") else None
        a = self.a
        zs = self.z_sheet
        # straight section: triangles with rho ~ a over the guide; locate the throat as the first
        # z where the profile starts to flare
        z_th = self._z_throat()
        lo, hi = zs + 0.35 * self.lam, z_th - 0.1 * self.lam
        if window:
            lo, hi = window
        sel = (np.abs(rho - a) < 0.08 * a) & (m.cent[:, 2] > lo) & (m.cent[:, 2] < hi)
        self.n_fit = int(sel.sum())
        bary = np.array([[1 / 3, 1 / 3, 1 / 3]])
        ids = np.nonzero(sel)[0]
        J, X = m.current_at(self.I, bary, ids)
        J, X = J[:, 0], X[:, 0]
        ph = np.arctan2(X[:, 1], X[:, 0])
        z = X[:, 2]
        Jz = J[:, 2]
        Jp = -np.sin(ph) * J[:, 0] + np.cos(ph) * J[:, 1]
        chi = jnp_zeros(1, 1)[0]
        beta, kc = self.beta, self.kc
        Cz = 1j * beta * jv(1, chi) / (kc ** 2 * a)
        Cp = jv(1, chi)
        u = np.exp(-1j * beta * z)
        # unknowns (A, B): Jz = Cz cos(ph) (A u - B/u), Jphi = Cp sin(ph) (A u + B/u)
        rows_z = np.stack([Cz * np.cos(ph) * u, -Cz * np.cos(ph) / u], 1)
        rows_p = np.stack([Cp * np.sin(ph) * u, Cp * np.sin(ph) / u], 1)
        Amat = np.concatenate([rows_z, rows_p])
        rhs = np.concatenate([Jz, Jp])
        sol = np.linalg.lstsq(Amat, rhs, rcond=None)[0]
        self.A, self.B = sol
        resid = np.linalg.norm(Amat @ sol - rhs) / np.linalg.norm(rhs)
        self.fit_residual = float(resid)
        self.gamma = self.B / self.A * np.exp(-2j * beta * 0.0)      # referred to z = 0 amplitudes
        # forward power of the extracted wave (H_z = A J1(kc rho) sin(phi))
        psi2 = np.pi * (a ** 2 / 2) * (1 - 1 / chi ** 2) * jv(1, chi) ** 2
        self.P_fwd = 0.5 * (2 * np.pi * self.f * MU0 * beta / kc ** 2) * abs(self.A) ** 2 * psi2

    def _z_throat(self):
        """z where the wall first leaves the straight guide radius."""
        prof = self.profile
        for (r0, z0), (r1, z1) in zip(prof[:-1], prof[1:]):
            if r1 > self.a * 1.0001:
                return z0
        return prof[-1][1]

    @property
    def s11_db(self):
        return 20 * np.log10(abs(self.gamma))

    # ---- radiation ----
    def far_field(self, dirs, origin=(0, 0, 0)):
        Mw = self.sheet_M * self.sheet_W[:, None]
        return far_field(self.mesh, self.I, self.k, dirs, origin, (self.sheet_pts, Mw))

    def radiation_summary(self, ntheta=72, nphi=48, origin=(0, 0, 0)):
        d, W, TH, PH = sphere_dirs(ntheta, nphi)
        E = self.far_field(d, origin)
        P = radiated_power(E, W)
        return d, W, TH, PH, E, P


# --------------------------------------------------------------------------
# hand-off to the reflector chain (step 2/3)
# --------------------------------------------------------------------------
def swe_from_mom(hm, power_W=1.0, origin=None, n_max=None, margin=12, ms=(-1, 1), nphi=16):
    """Spherical wave expansion (swe.SWE) of a solved WaveguideHornMoM.

    origin : expansion centre (default: centre of the structure's bounding sphere on the
             axis, which minimises the number of spherical orders). The expansion is valid
             outside the sphere around `origin` that encloses all currents.
    ms     : azimuthal orders kept; (-1, 1) is exact for the body-of-revolution, x-polarised
             structures built by WaveguideHornMoM."""
    from swe import SWE
    verts = hm.mesh.verts
    if origin is None:
        zc = 0.5 * (verts[:, 2].min() + verts[:, 2].max())
        origin = np.array([0.0, 0.0, zc])
    origin = np.asarray(origin, float)
    r_max = np.linalg.norm(verts - origin, axis=1).max()
    k = hm.k
    if n_max is None:
        n_max = int(np.ceil(k * r_max)) + margin

    def Gfun(TH, PH):
        sh = TH.shape
        d = np.stack([np.sin(TH) * np.cos(PH), np.sin(TH) * np.sin(PH), np.cos(TH)], -1).reshape(-1, 3)
        E = hm.far_field(d, origin=origin).reshape(sh + (3,))
        th_hat = np.stack([np.cos(TH) * np.cos(PH), np.cos(TH) * np.sin(PH), -np.sin(TH)], -1)
        ph_hat = np.stack([-np.sin(PH), np.cos(PH), np.zeros_like(PH)], -1)
        return k * np.sum(E * th_hat, -1), k * np.sum(E * ph_hat, -1)

    swe = SWE.from_far_field(k, Gfun, n_max, ms=ms, nphi=nphi, power_W=power_W)
    swe.origin = origin
    return swe
