"""
shaped_cassegrain.py - Cassegrain antenna with a free-form subreflector and / or a free-form main reflector, for shaped_optimizer.py.

    main  z = rho^2 / (4 Fm)          + sum c_i B_i(x, y)
    sub   z = hyperboloid of cassegrain.CassegrainGeometry + sum d_i B_i(x, y)
`shape` selects what the optimiser may change: 'sub', 'main' or 'both'.  Both surfaces start as the classical Cassegrain.

Analysis (the PO-PO chain of cassegrain.py): feed -> PO currents on the subreflector -> exact near field on the main reflector ->
PO currents -> far field; main currents inside the shadow of the subreflector and of the struts are removed.  The near field
of the subreflector currents is written as
    H(r_i) = sum_j g_ij J_j x (r_i - r_j),    g = (1 + jkR) exp(-jkR) / (4 pi R^3)
i.e. a few products with one matrix g, and its derivatives with a second matrix g'/R.  The adjoint runs the same chain backwards and
returns the gradient with respect to all coefficients of BOTH surfaces for about twice the cost of one analysis.

To the far field of the main reflector (all that cassegrain.py has) the direct radiation of the subreflector currents and of the feed is
added (ShapedProblem.add_feed_field): it improves the sidelobes by 2 - 7 dB for subreflectors below 10 wavelengths.  Edge interaction and
multiple reflections are never in PO.  Compared with the full-wave solution the gain is within about 0.4 dB for subreflectors of 4 to 10
wavelengths, sidelobes are reproduced down to about 30 - 39 dB below the peak.  Check designs with shaped_optimizer.verify_fullwave, which
solves both reflectors together (less than a minute for 'radial' surfaces on a 100-wavelength dish).

    python shaped_cassegrain.py -h        command line
"""
from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from typing import Optional

import numpy as np

import po_reflector as po
from feed_position import AIMS, FeedPosition, path_change, position_arrays, position_from
from cassegrain import CassegrainGeometry, _grid_sizes, _strut_mask, fields_from_currents
from po_reflector import C0, ZETA0
from shaped_reflector import Basis, Feed, Rim, ShapedReflector, ShapeError, _expj, _Table, directions_xy

SHAPES = ["sub", "main", "both"]


class SubSurface(ShapedReflector):
    """Hyperboloid + free-form deviation; reflecting side towards -z (the feed)."""
    FACING = -1.0

    def __init__(self, geo: CassegrainGeometry, rim: Rim, basis: Basis, coef=None):
        self.geo = geo
        super().__init__(1.0, rim, basis, coef)

    def _s(self, x, y):
        return np.sqrt(1 + (x * x + y * y) / self.geo.b ** 2)

    def base(self, x, y):
        return self.geo.z_centre + self.geo.a * self._s(x, y)

    def base_grad(self, x, y):
        q = self.geo.a / (self.geo.b ** 2 * self._s(x, y))
        return q * x, q * y

    def base_hess(self, x, y):
        s = self._s(x, y)
        q, r = self.geo.a / (self.geo.b ** 2 * s), self.geo.a / (self.geo.b ** 4 * s ** 3)
        return q - r * x * x, -r * x * y, q - r * y * y

    def copy(self):
        q = SubSurface(self.geo, dataclasses.replace(self.rim), self.basis, self.coef)
        q.error = self.error
        return q


class ShapedCassegrain:
    """The two surfaces behind the interface that shaped_optimizer expects of a reflector."""
    open_hub = True                                            # see hub_radius

    def __init__(self, geo: CassegrainGeometry, main: ShapedReflector, sub: SubSurface, shape="sub", blockage=True, struts=(0, 0.0, 45.0)):
        if shape not in SHAPES:
            raise ShapeError(f"unknown choice '{shape}' (use one of {SHAPES})")
        self.geo, self.main, self.sub, self.shape, self.blockage, self.struts = geo, main, sub, shape, bool(blockage), tuple(struts)
        self.n_main = main.basis.n if shape != "sub" else 0
        self.n_sub = sub.basis.n if shape != "main" else 0
        self.basis = SimpleNamespace(n=self.n_main + self.n_sub, kind=main.basis.kind)
        self.feed_position = FeedPosition()                    # where the horn stands in this design

    @classmethod
    def create(cls, diameter_m, main_f_over_d=0.35, feed_edge_deg=19.0, sub_d_over_d=0.1, shape="sub", basis="poly", order=8, sub_order=None,
               rim_kind="circle", aspect=1.0, exponent=4.0, rim_points=None, blockage=True, n_struts=0, strut_width_m=0.0, strut_angle_deg=45.0):
        geo = CassegrainGeometry(diameter_m, main_f_over_d, feed_edge_deg, sub_d_over_d)
        main = ShapedReflector.create(diameter_m, main_f_over_d, 0.0, rim_kind, aspect, exponent, rim_points, basis, order)
        main.F = geo.Fm
        rim = Rim("circle", 2 * geo.rho_s)
        ph = np.linspace(0, 2 * np.pi, 361)
        if np.min(main.rim.radius(ph)) <= 1.05 * geo.rho_s:
            raise ShapeError("the main reflector rim has to be larger than the subreflector on every side")
        sub = SubSurface(geo, rim, Basis(basis, int(sub_order or order), 0.0, 0.0, 1.0001 * rim.r_max))
        return cls(geo, main, sub, shape, blockage, (int(n_struts), float(strut_width_m), float(strut_angle_deg)))

    @property
    def hub_radius(self):
        """Opening in the centre of the main reflector in the full-wave model.  This part lies in the shadow of the subreflector and holds
        the feed (or a vertex plate) in a real antenna.  A closed centre would face the subreflector and set up a standing wave that
        changes the gain by up to +-1 dB with every fraction of a wavelength of the dimensions."""
        return self.sub.rim.r_max if self.open_hub else 0.0

    # ---- what the optimiser uses ----
    @property
    def rim(self):
        return self.main.rim

    @property
    def F(self):
        return self.geo.Fm

    @property
    def coef(self):
        return np.concatenate([self.main.coef[:self.n_main], self.sub.coef[:self.n_sub]])

    @coef.setter
    def coef(self, c):
        if self.n_main:
            self.main.coef = np.array(c[:self.n_main], float)
        if self.n_sub:
            self.sub.coef = np.array(c[self.n_main:], float)

    def copy(self):
        q = ShapedCassegrain(self.geo, self.main.copy(), self.sub.copy(), self.shape, self.blockage, self.struts)
        q.feed_position = self.feed_position
        return q

    def surfaces(self):
        return [("main reflector", self.main), ("subreflector", self.sub)]

    def _active(self):
        return ([self.main] if self.n_main else []) + ([self.sub] if self.n_sub else [])

    @staticmethod
    def _stack(blocks):
        out = np.zeros((sum(b.shape[0] for b in blocks), sum(b.shape[1] for b in blocks)))
        i = j = 0
        for b in blocks:
            out[i:i + b.shape[0], j:j + b.shape[1]] = b
            i += b.shape[0]; j += b.shape[1]
        return out

    def mech_matrices(self):
        p = [s.mech_matrices() for s in self._active()]
        return (self._stack([q[0] for q in p]), [self._stack([q[1][i] for q in p]) for i in range(3)],
                [np.concatenate([q[2][i] for q in p]) for i in range(3)])

    def whitening(self):
        p = [s.whitening() for s in self._active()]
        return self._stack([q[0] for q in p]), self._stack([q[1] for q in p])

    def curvature_limit(self, lam, limit=5.0):
        """The usual limit (wavelengths), or 60 % of the radius of the classical subreflector if that is smaller"""
        classical = SubSurface(self.geo, self.sub.rim, self.sub.basis)
        return min(limit, 0.6 * classical.min_curvature_radius() / lam)

    def warning(self, lam):
        n = 2 * self.sub.rim.r_max / lam
        return "" if n >= 3.95 else (f"the subreflector is only {n:.1f} wavelengths wide: check the design with the full-wave solver")

    def feed_in_aperture(self, clearance_m=0.0):
        return False                                             # the feed stands in the shadow of the subreflector

    @property
    def GRID0(self):
        return (14, 40, 14, 60)

    def feed(self, freq_ghz, swe=None, z_pc=0.0, pol="x", shift=(0.0, 0.0, 0.0), aim=AIMS[0], tilt_deg=(0.0, 0.0),
             **feed_kw) -> Feed:
        """Feed with its phase centre at the secondary focus F2, looking at the subreflector (+z).  The taper of an ideal feed
        applies at the edge of the subreflector.  aim 'reflector centre' is the vertex of the subreflector."""
        kw = dict(feed_type="Gaussian", taper_angle_deg=float(np.degrees(self.geo.theta_e))); kw.update(feed_kw)
        g = po.Geometry(po.ReflectorParams(freq_ghz=freq_ghz, diameter_cm=self.geo.D * 100, f_over_d=self.geo.Fm / self.geo.D, **kw))
        g.focus = self.geo.F2
        g.xf, g.yf, g.zf = np.array([1.0, 0, 0]), np.array([0, 1.0, 0]), np.array([0, 0, 1.0])
        return Feed(g, swe, z_pc, pol, shift, aim, tilt_deg, np.array([0.0, 0.0, self.geo.z_sub_vertex]))

    def operator(self, feed, tx, ty, *grid, fixed_rim=True, add_feed_field=False):
        if not fixed_rim:
            raise ShapeError("rim optimisation is not available for the Cassegrain")
        return CassOperator(self, feed, tx, ty, *grid, direct=add_feed_field)

    def go_start(self, prob, signs, scale):
        """Geometrical-optics start for a coverage region: the phase that spreads the main aperture over the region, produced by the main
        reflector if it may be shaped, else by the subreflector (each point of it feeds one point of the main reflector)."""
        from shaped_optimizer import go_target
        c, S = go_target(prob, self.main.rim, signs, scale)
        def path(X):                                              # the second part undoes the error of a displaced feed
            d = path_change(self, X[:, 0], X[:, 1], prob.feeds[0].shift)
            return -(X @ c + 0.5 * np.einsum("ni,ij,nj->n", X, S, X)) + d - d.mean()
        out = np.zeros(self.basis.n)
        r = self.main if self.n_main else self.sub
        x, y, w = r.rim.grid(24, 72)
        z = r.base(x, y)
        if self.n_main:
            dz = path(np.stack([x, y], 1)) / (1 - (z - self.F) / np.sqrt(x ** 2 + y ** 2 + (z - self.F) ** 2))
        else:
            rho = np.hypot(x, y)
            thm, thf = np.arctan2(rho, self.F - z), np.arctan2(rho, z - self.geo.F2[2])   # ray angles towards the main reflector / from the feed
            X = np.stack([x, y], 1) * (2 * self.F * np.tan(thm / 2) / np.maximum(rho, 1e-12))[:, None]
            dz = -path(X) / (np.cos(thm) + np.cos(thf))
        sw = np.sqrt(w)[:, None]
        q = np.linalg.lstsq(r.basis.eval(x, y)[0] * sw, dz * sw[:, 0], rcond=1e-8)[0]
        if self.n_main:
            out[:self.n_main] = q
        else:
            out[:] = q
        return out

    # ---- files, plots ----
    def save(self, path):
        g, m = self.geo, self.main
        np.savez(path, cassegrain=[g.D, g.Fm / g.D, np.degrees(g.theta_e), 2 * g.rho_s / g.D], shape=self.shape, blockage=self.blockage,
                 struts=self.struts, basis_kind=m.basis.kind, orders=[m.basis.order, self.sub.basis.order], rim_kind=m.rim.kind,
                 rim=[m.rim.aspect, m.rim.exponent], rim_points=np.zeros((0, 2)) if m.rim.points is None else m.rim.points,
                 main_coef=m.coef, sub_coef=self.sub.coef, **position_arrays(self.feed_position))

    @classmethod
    def load(cls, path):
        d = np.load(path)
        D, fd, te, sd = (float(v) for v in d["cassegrain"])
        n, sw, sa = d["struts"]
        r = cls.create(D, fd, te, sd, str(d["shape"]), str(d["basis_kind"]), int(d["orders"][0]), int(d["orders"][1]), str(d["rim_kind"]),
                       float(d["rim"][0]), float(d["rim"][1]), d["rim_points"] if len(d["rim_points"]) else None, bool(d["blockage"]), n, sw, sa)
        r.main.coef, r.sub.coef = d["main_coef"], d["sub_coef"]
        r.feed_position = position_from(d)
        return r

    def plot_section(self, ax, start=None):
        """x-z section of both reflectors, the feed and the main foci"""
        for r, col in ((start, "0.65"), (self, "k")):
            if r is None:
                continue
            for s in (r.main, r.sub):
                e = s.rim.radius(np.array([np.pi, 0.0]))
                x = np.linspace(-e[0], e[1], 201)
                ax.plot(s.z(x, 0 * x) * 100, x * 100, color=col, lw=1.6 if col == "k" else 1, ls="-" if col == "k" else "--",
                        label=("shaped" if col == "k" else "classical") if s is r.main else None)
        p = self.feed_position
        ax.plot([(self.geo.F2[2] + p.z) * 100], [p.x * 100], "g>", ms=6, label="feed")
        ax.set_aspect("equal", adjustable="datalim"); ax.grid(True, alpha=0.4); ax.legend(fontsize=6)
        ax.set_xlabel("z (cm)"); ax.set_ylabel("x (cm)"); ax.set_title("Section", fontsize=9)


# --------------------------------------------------------------------------- #
class _Surf:
    """Grid, basis and geometry of one surface inside the operator"""

    def __init__(self, s, x, y, w):
        self.x, self.y, self.w = x, y, w
        self.B = s.basis.eval(x, y)
        self.z0, (self.gx, self.gy) = s.surface0(x, y)

    def update(self, coef):
        self.z = self.z0 + self.B[0] @ coef
        self.N = np.stack([-(self.gx + self.B[1] @ coef), -(self.gy + self.B[2] @ coef), np.ones_like(self.z)], 1)
        self.P = np.stack([self.x, self.y, self.z], 1)

    def back(self, sg, A, Az, H, Hz):
        """gradient from dL = Re sum A . dM + Az dz with M = sg 2 w N x H"""
        w2 = sg * 2 * self.w
        gz = w2 * np.real(np.sum(np.cross(self.N, Hz) * A, 1)) + np.real(Az)
        HA = np.cross(H, A)
        return self.B[0].T @ gz - self.B[1].T @ (w2 * HA[:, 0].real) - self.B[2].T @ (w2 * HA[:, 1].real)

    def fwd(self, sg, T, H, Hz):
        """(dM/dy (n_points, 3, n), dz/dy) for coef = T y"""
        B, Bx, By = (b @ T for b in self.B)
        w2, NH = sg * 2 * self.w[:, None], np.cross(self.N, Hz)
        return np.stack([w2 * (-By * H[:, 2:3] + NH[:, 0:1] * B), w2 * (Bx * H[:, 2:3] + NH[:, 1:2] * B),
                         w2 * (-Bx * H[:, 1:2] + By * H[:, 0:1] + NH[:, 2:3] * B)], 1), B


ZH = np.array([0.0, 0.0, 1.0])


class CassOperator:
    """Same interface as shaped_reflector.POOperator."""

    def __init__(self, refl: ShapedCassegrain, feed: Feed, tx, ty, nr_m, nph_m, nr_s, nph_s, direct=True):
        self.feed, self.k = feed, feed.k
        self.dirs, self.eco, self.ecx = directions_xy(tx, ty, feed.pol)
        self.C = -1j * self.k * ZETA0 / (4 * np.pi)
        x, y, w = self._main_grid(refl, int(nr_m), int(nph_m))
        n, width, ang = refl.struts
        w = w * _strut_mask(x, y, SimpleNamespace(n_struts=int(n), strut_width_m=width, strut_angle_deg=ang))
        self.m = _Surf(refl.main, x, y, w)
        self.s = _Surf(refl.sub, *refl.sub.rim.grid(int(nr_s), int(nph_s)))
        self.n_main, self.n_sub = refl.n_main, refl.n_sub
        self.tab, self.direct = None, direct
        Ef = feed.far_field(self.dirs) if direct else np.zeros((len(self.dirs), 3))
        self.f_co, self.f_cx = np.sum(Ef * self.eco, 1), np.sum(Ef * self.ecx, 1)

    @staticmethod
    def _main_grid(refl, n_rho, n_phi, inner=False):
        """Annulus between the shadow of the subreflector and the main rim (inner=True: the shadow itself)."""
        from numpy.polynomial.legendre import leggauss
        xg, wg = leggauss(n_rho)
        out = []
        for t, w in zip((xg + 1) / 2, wg / 2):
            ph, wp = refl.main.rim.phi_rule(int(round((max(n_phi, 12) - 12) * np.sqrt(t))) + 12)
            R1 = refl.main.rim.radius(ph)
            R0 = refl.sub.rim.radius(ph) if refl.blockage or inner else 0 * ph
            if inner:
                R1, R0 = R0, 0 * ph
            r = R0 + t * (R1 - R0)
            out.append((r * np.cos(ph), r * np.sin(ph), w * (R1 - R0) * r * wp))
        return (np.concatenate(q) for q in zip(*out))

    def _incident(self):
        """Feed H and dH/dz on the subreflector"""
        s, lam = self.s, 2 * np.pi / self.k
        d = self.feed.distance(s.P)
        if d < self.feed.r_valid:
            raise ShapeError(f"the feed would be only {d * 100:.1f} cm from the subreflector; its field expansion is valid beyond "
                             f"{self.feed.r_valid * 100:.1f} cm (larger subreflector, smaller feed edge angle)")
        dev = np.max(np.abs(s.z - s.z0))
        if self.tab is None or dev > self.tab.span:
            span = max(0.5 * lam, 1.5 * dev)
            low = np.stack([s.x, s.y, s.z0 - span], 1)
            self.tab = _Table(self.feed, s.x, s.y, s.z0, span) if self.feed.distance(low) > self.feed.r_valid and low[:, 2].min() > self.feed.origin[2] else None
        if self.tab is not None:
            return self.tab(s.z)
        h = 1e-4 * lam
        up, dn = s.P + h * ZH, s.P - h * ZH
        Hu, Hd = self.feed.fields(up, False)[1], self.feed.fields(dn, False)[1]
        return 0.5 * (Hu + Hd), (Hu - Hd) / (2 * h)

    # ---- near-field matrices, main points x sub points ----
    def _blocks(self):
        n = max(1, int(3e6 // len(self.s.x)))
        return [slice(i, i + n) for i in range(0, len(self.m.x), n)]

    def _g(self, b, i=None):
        if i is not None and self.G is not None:
            return self.G[i]
        P, Q = self.m.P[b], self.s.P
        R2 = np.sum(P ** 2, 1)[:, None] + np.sum(Q ** 2, 1)[None, :] - 2 * P @ Q.T
        R = np.sqrt(R2)
        e = _expj(-self.k * R)
        u = 1 / (4 * np.pi * R2)
        jkr = 1 + 1j * self.k * R
        g = e * jkr * (u / R)
        q = e * (self.k ** 2 * R2 - 3 * jkr) * (u / (R2 * R))                 # g'(R) / R
        return g, q

    def forward(self, refl: ShapedCassegrain):
        m, s = self.m, self.s
        s.update(refl.sub.coef); m.update(refl.main.coef)
        if s.z.min() <= m.z.max() and np.min(s.z) <= self.feed.focus[2]:
            raise ShapeError("the subreflector would touch the feed")
        self.Hs, self.Hsz = self._incident()
        self.J = -2 * s.w[:, None] * np.cross(s.N, self.Hs)                 # the reflecting side faces -z
        JR = np.cross(self.J, s.P)
        K = np.concatenate([self.J, JR], 1)
        Kq = np.concatenate([K, K * s.z[:, None]], 1)
        a, c = np.empty((len(m.x), 6), complex), np.empty((len(m.x), 12), complex)
        self.G = [] if len(m.x) * len(s.x) < 1.2e7 else None
        for b in self._blocks():
            g, q = self._g(b)
            a[b], c[b] = g @ K, q @ Kq
            if self.G is not None:
                self.G.append((g, q))
        z = m.z[:, None]
        self.H = np.cross(a[:, :3], m.P) - a[:, 3:]
        self.Hz = z * (np.cross(c[:, :3], m.P) - c[:, 3:6]) - (np.cross(c[:, 6:9], m.P) - c[:, 9:]) + np.cross(a[:, :3], ZH)
        self.M = 2 * m.w[:, None] * np.cross(m.N, self.H)
        I = np.empty((len(self.dirs), 3), complex)
        self.Ph = [] if len(self.dirs) * len(m.x) < 1.2e7 else None
        for d in self._chunks():
            P = _expj(self.k * (self.dirs[d] @ m.P.T))
            I[d] = P @ self.M
            if self.Ph is not None:
                self.Ph.append(P)
        if self.direct:                                                       # subreflector currents + feed: spillover past the sub, its shadow
            self.Phs = _expj(self.k * (self.dirs @ s.P.T))
            I += self.Phs @ self.J
        return self.C * np.sum(I * self.eco, 1) + self.f_co, self.C * np.sum(I * self.ecx, 1) + self.f_cx

    def _chunks(self):
        n = max(1, int(3e6 // len(self.m.x)))
        return [slice(i, i + n) for i in range(0, len(self.dirs), n)]

    def _phase(self, i, d):
        return self.Ph[i] if self.Ph is not None else _expj(self.k * (self.dirs[d] @ self.m.P.T))

    def gradient(self, lco, lcx, rim_nc=0):
        """See POOperator.gradient; order of the coefficients: main reflector, subreflector (only those that may change)."""
        m, s = self.m, self.s
        S = self.C * (np.conj(lco)[:, None] * self.eco + np.conj(lcx)[:, None] * self.ecx)
        S = np.concatenate([S, S * self.dirs[:, 2:3]], 1)
        A = sum(self._phase(i, d).T @ S[d] for i, d in enumerate(self._chunks()))
        A, Az = A[:, :3], 1j * self.k * np.sum(A[:, 3:] * self.M, 1)
        out = []
        if self.n_main:
            out.append(m.back(1, A, Az, self.H, self.Hz))
        if self.n_sub:
            L = 2 * m.w[:, None] * np.cross(A, m.N)                          # dL = Re sum L . dH on the main reflector
            K = np.concatenate([L, np.cross(m.P, L)], 1)
            Kq = np.concatenate([K, K * m.z[:, None]], 1)
            a, c = np.zeros((len(s.x), 6), complex), np.zeros((len(s.x), 12), complex)
            for i, b in enumerate(self._blocks()):
                g, q = self._g(b, i)
                a += g.T @ K[b]; c += q.T @ Kq[b]
            Bj = a[:, 3:] - np.cross(s.P, a[:, :3])                          # dL = Re sum Bj . dJ + Cj dz on the subreflector
            zj = s.z[:, None]
            D0, D1 = c[:, 6:9] - zj * c[:, :3], c[:, 9:] - zj * c[:, 3:6]
            Cj = -np.sum(self.J * (D1 - np.cross(s.P, D0)), 1) - np.sum(a[:, :3] * np.cross(self.J, ZH), 1)
            if self.direct:
                As = self.Phs.T @ S
                Bj = Bj + As[:, :3]
                Cj = Cj + 1j * self.k * np.sum(As[:, 3:] * self.J, 1)
            out.append(s.back(-1, Bj, Cj, self.Hs, self.Hsz))
        return np.concatenate(out), None

    def jacobian(self, T, rim_nc=0):
        """d co / dy, d cx / dy for coef = T y (forward mode)."""
        m, s = self.m, self.s
        nd, ny = len(self.dirs), T.shape[1]
        dM = np.zeros((len(m.x), 3, ny), complex); dz = np.zeros((len(m.x), ny))
        if self.n_main:
            a, b = m.fwd(1, T[:self.n_main], self.H, self.Hz)
            dM += a; dz += b
        if self.n_sub:
            cols = np.nonzero(np.any(T[self.n_main:] != 0, 0))[0]
            dJ, zs = s.fwd(-1, T[self.n_main:][:, cols], self.Hs, self.Hsz)
            cr = lambda U, V: np.stack([U[:, 1] * V[:, 2:3] - U[:, 2] * V[:, 1:2], U[:, 2] * V[:, 0:1] - U[:, 0] * V[:, 2:3],
                                        U[:, 0] * V[:, 1:2] - U[:, 1] * V[:, 0:1]], 1)       # (n,3,ny) x (n,3)
            Jz, JP = np.cross(self.J, ZH), np.cross(self.J, s.P)
            n, nc = len(s.x), len(cols)
            U = np.concatenate([dJ.reshape(n, -1), (cr(dJ, s.P) + Jz[:, :, None] * zs[:, None, :]).reshape(n, -1)], 1)
            V0 = (np.concatenate([self.J, JP], 1)[:, :, None] * zs[:, None, :]).reshape(n, -1)
            V = np.concatenate([V0, V0 * s.z[:, None]], 1)
            for i, b in enumerate(self._blocks()):
                g, q = self._g(b, i)
                u, v = (g @ U).reshape(-1, 2, 3, nc), (q @ V).reshape(-1, 2, 2, 3, nc)
                e = v[:, 1] - m.z[b][:, None, None, None] * v[:, 0]                              # - sum q (z_i - z_j) ...
                dH = cr(u[:, 0] + e[:, 0], m.P[b]) - u[:, 1] - e[:, 1]
                dM[np.ix_(np.arange(b.start, b.start + len(dH)), range(3), cols)] += -2 * m.w[b][:, None, None] * cr(dH, m.N[b])
        K = np.concatenate([dM.reshape(len(m.x), -1), (1j * self.k * self.M[:, :, None] * dz[:, None, :]).reshape(len(m.x), -1)], 1)
        Q = np.empty((nd, 3, ny), complex)
        for i, d in enumerate(self._chunks()):
            U = (self._phase(i, d) @ K).reshape(-1, 2, 3, ny)
            Q[d] = U[:, 0] + self.dirs[d, 2][:, None, None] * U[:, 1]
        if self.n_sub and self.direct:
            K = np.concatenate([dJ.reshape(len(s.x), -1), (1j * self.k * self.J[:, :, None] * zs[:, None, :]).reshape(len(s.x), -1)], 1)
            U = (self.Phs @ K).reshape(-1, 2, 3, len(cols))
            Q[:, :, cols] += U[:, 0] + self.dirs[:, 2][:, None, None] * U[:, 1]
        return self.C * np.einsum("da,dan->dn", self.eco, Q), self.C * np.einsum("da,dan->dn", self.ecx, Q)

    # ---- power budget ----
    def power_budget(self):
        """W of the 1 W radiated by the feed: (on the subreflector, on the main reflector outside / inside the shadow)"""
        s, m = self.s, self.m
        flux = lambda E, H, N: np.clip(0.5 * np.real(np.sum(np.cross(E, np.conj(H)) * N, 1)), 0, None)
        E, H = self.feed.fields(s.P)
        ps = float(np.sum(s.w * flux(E, H, s.N)))
        E, H = fields_from_currents(m.P, s.P, self.J, self.k)
        return ps, float(np.sum(m.w * flux(E, H, -m.N)))

    def intercepted_power(self):
        return self.power_budget()[1]


# --------------------------------------------------------------------------- #
def make_cassegrain_problem(feeds, diameter_m, main_f_over_d=0.35, feed_edge_deg=19.0, sub_d_over_d=0.1, shape="sub", order=8, sub_order=None,
                            basis="poly", rim="circle", aspect=1.0, exponent=4.0, rim_points=None, blockage=True, n_struts=0,
                            strut_width_m=0.0, **goals):
    """ShapedProblem for shaped_optimizer.optimize_shape; `goals`: beam, center, half_widths, tilt_deg, polygon, sll_db, guard_deg,
    extent_deg, xpd_db, min_curvature_lam, max_deviation_m as in shaped_optimizer.make_problem."""
    from shaped_optimizer import make_problem
    r = ShapedCassegrain.create(diameter_m, main_f_over_d, feed_edge_deg, sub_d_over_d, shape, basis, order, sub_order, rim, aspect, exponent,
                                rim_points, blockage, n_struts, strut_width_m)
    lam = min(C0 / (f.freq_ghz * 1e9) for f in feeds)                  # a small subreflector is bent more than the usual 5 wavelengths
    if goals.get("min_curvature_lam", 5.0):
        goals["min_curvature_lam"] = r.curvature_limit(lam, goals.get("min_curvature_lam", 5.0))
    p = make_problem(feeds, diameter_m, main_f_over_d, refl=r, **goals)
    return p


def efficiency(refl, freq_ghz, gain_dbi):
    """Gain relative to 4 pi A / lambda^2 of the projected main aperture"""
    return 10 ** (gain_dbi / 10) / (4 * np.pi * refl.rim.area / (C0 / (freq_ghz * 1e9)) ** 2)


if __name__ == "__main__":
    from shaped_optimizer import main
    main(["--cassegrain", "sub"] + __import__("sys").argv[1:])
