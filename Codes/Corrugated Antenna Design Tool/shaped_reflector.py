"""
shaped_reflector.py - physical-optics analysis of a reflector with ARBITRARY SURFACE and ARBITRARY RIM, with exact
(adjoint) derivatives of the far field with respect to every shape parameter.  Used by shaped_optimizer.py.

Surface   z(x,y) = base(x,y) + sum_i c_i B_i(x,y)
            base    paraboloid (x^2+y^2)/(4F), vertex at the origin, as in po_reflector.Geometry (offset allowed)
            B_i     'poly'     all polynomials of total degree <= order (the space spanned by the Zernike polynomials
                               up to that order, valid on any rim)
                    'bspline'  tensor-product cubic B-splines on a uniform mesh (local, free-form control)
                    'radial'   even polynomials of the distance from the rim centre (axisymmetric shaping)
Rim       any outline that is star-shaped about its centre, given by its polar radius R(phi): circle, ellipse, superellipse,
          rectangle, polygon / point list, optionally modulated by a Fourier series exp(sum a_n cos n phi + b_n sin n phi)
          at constant area (this is what the rim optimisation varies).
Feed      spherical wave expansion of the horn (SWE, exact near field) or the ideal Gaussian / cos^q feed of po_reflector.

Method    PO current J = 2 n x H on a (Gauss in r) x (trapezoid, or Gauss panels between corners, in phi) grid mapped onto the
          rim.  Because  n ds = N dx dy  with N = (-z_x, -z_y, 1), the radiated field is
              E.e = C int  exp(jk d.r') (2 N x H).e  dx dy ,       C = -j k zeta / 4 pi
          which is linear in N and smooth in z: its derivative with respect to any c_i is exact, and the adjoint form
          gives the gradient with respect to ALL coefficients for about twice the cost of one analysis.

Same conventions as po_reflector.py: e^{+jwt}, feed radiates 1 W, gains include spillover, Ludwig-3 x-polarised reference.
Limits of PO: no edge diffraction beyond PO, no feed blockage, needs surface curvature radii of several wavelengths
(shaped_optimizer verifies designs with the MoM solvers of this package).
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import List, Optional, Sequence

import numpy as np
from numpy.polynomial import chebyshev as Ch
from functools import lru_cache
from numpy.polynomial.legendre import leggauss as _leggauss

import po_reflector as po
from feed_position import AIMS, FeedPosition, place, position_arrays, position_from
from feed_reflector import SweFeed
from po_reflector import C0, ZETA0
from swe import ETA0, SWE


class ShapeError(ValueError):
    pass


leggauss = lru_cache(maxsize=4096)(_leggauss)                 # the same few rules are needed over and over


# --------------------------------------------------------------------------- #
# rim
# --------------------------------------------------------------------------- #
RIM_KINDS = ["circle", "ellipse", "superellipse", "rectangle", "polygon"]


@dataclass
class Rim:
    """Outline R(phi) about the centre (x0, y0).  size_x = full width along x (the `diameter`); aspect = height / width."""
    kind: str = "circle"
    size_x: float = 1.0
    aspect: float = 1.0
    exponent: float = 4.0                         # superellipse |x/a|^n + |y/b|^n = 1  (2 = ellipse)
    points: Optional[np.ndarray] = None           # polygon vertices relative to the centre (m)
    x0: float = 0.0
    y0: float = 0.0
    fourier: Optional[np.ndarray] = None          # [a_1 b_1 a_2 b_2 ...] of the constant-area modulation

    def __post_init__(self):
        if self.kind not in RIM_KINDS:
            raise ShapeError(f"unknown rim '{self.kind}' (use one of {RIM_KINDS})")
        a, b = self.size_x / 2, self.size_x * self.aspect / 2
        if not (a > 0 and b > 0):
            raise ShapeError("rim size and aspect ratio must be positive")
        if self.kind == "superellipse" and self.exponent < 1:
            raise ShapeError("the superellipse exponent must be >= 1")
        if self.kind == "rectangle":
            self._poly = np.array([[a, -b], [a, b], [-a, b], [-a, -b]], float)
        elif self.kind == "polygon":
            P = np.asarray(self.points, float)
            if P.ndim != 2 or P.shape[1] != 2 or len(P) < 3 or not np.isfinite(P).all():
                raise ShapeError("a polygon rim needs at least 3 (x, y) vertices")
            if np.hypot(*(P[0] - P[-1])) < 1e-9 * np.ptp(P):
                P = P[:-1]
            if 0.5 * np.sum(P[:, 0] * np.roll(P[:, 1], -1) - np.roll(P[:, 0], -1) * P[:, 1]) < 0:
                P = P[::-1]                                                     # counter-clockwise
            Q = np.roll(P, -1, 0)
            if np.any(P[:, 0] * Q[:, 1] - P[:, 1] * Q[:, 0] <= 1e-12 * np.ptp(P) ** 2):
                raise ShapeError("the polygon must be star-shaped about the rim centre: every edge has to be visible from "
                                 "(0, 0) and the vertices listed in order around it")
            self._poly = P
        else:
            self._poly = None
        self._area0 = None

    # ---- base outline ----
    def _corners(self):
        if self._poly is None:
            return None
        return np.sort(np.mod(np.arctan2(self._poly[:, 1], self._poly[:, 0]), 2 * np.pi))

    def _base(self, phi):
        phi = np.asarray(phi, float)
        c, s = np.cos(phi), np.sin(phi)
        a, b = self.size_x / 2, self.size_x * self.aspect / 2
        if self._poly is None:
            n = self.exponent if self.kind == "superellipse" else 2.0
            if self.kind == "circle":
                return np.full(phi.shape, a)
            return (np.abs(c / a) ** n + np.abs(s / b) ** n) ** (-1.0 / n)
        P, Q = self._poly, np.roll(self._poly, -1, 0)
        ang = np.mod(np.arctan2(P[:, 1], P[:, 0]), 2 * np.pi)
        o = np.argsort(ang)
        P, Q, ang = P[o], Q[o], ang[o]
        i = np.searchsorted(ang, np.mod(phi, 2 * np.pi), side="right") - 1      # -1 -> last edge (wraps round)
        P, Q = P[i], Q[i]
        num = P[..., 0] * Q[..., 1] - P[..., 1] * Q[..., 0]
        return num / (c * (Q[..., 1] - P[..., 1]) - s * (Q[..., 0] - P[..., 0]))

    # ---- azimuthal quadrature ----
    def phi_rule(self, n):
        """n nodes / weights on [0, 2 pi): trapezoid (smooth rim) or Gauss panels between the corners."""
        cor = self._corners()
        if cor is None:
            return 2 * np.pi * np.arange(n) / n, np.full(n, 2 * np.pi / n)
        ends = np.concatenate([cor, [cor[0] + 2 * np.pi]])
        ph, w = [], []
        for a, b in zip(ends[:-1], ends[1:]):
            if b - a < 1e-9:
                continue
            xg, wg = leggauss(max(3, int(np.ceil(n * (b - a) / (2 * np.pi))) + 2))
            ph.append(a + (b - a) * (xg + 1) / 2); w.append(wg * (b - a) / 2)
        return np.concatenate(ph), np.concatenate(w)

    # ---- modulation at constant area ----
    @staticmethod
    def _modes(phi, nc):
        n = np.arange(1, nc // 2 + 1)
        M = np.empty(np.shape(phi) + (nc,))
        M[..., 0::2] = np.cos(np.multiply.outer(phi, n)); M[..., 1::2] = np.sin(np.multiply.outer(phi, n))
        return M

    def radius(self, phi):
        R = self._base(phi)
        if self.fourier is None or len(self.fourier) == 0:
            return R
        ph, w = self.phi_rule(256)
        f = np.asarray(self.fourier, float)
        R0 = self._base(ph)
        Rq = R0 * np.exp(self._modes(ph, len(f)) @ f)
        s = np.sqrt(np.sum(w * R0 ** 2) / np.sum(w * Rq ** 2))
        return s * R * np.exp(self._modes(phi, len(f)) @ f)

    def d_radius(self, phi, nc=None):
        """dR/d(fourier coefficients) at constant area, shape (len(phi), nc)."""
        nc = nc or len(self.fourier)
        ph, w = self.phi_rule(256)
        Rq, Mq = self.radius(ph), self._modes(ph, nc)
        mean = (w * Rq ** 2) @ Mq / np.sum(w * Rq ** 2)
        return self.radius(phi)[:, None] * (self._modes(phi, nc) - mean)

    @property
    def area(self):
        ph, w = self.phi_rule(512)
        return float(0.5 * np.sum(w * self.radius(ph) ** 2))

    @property
    def r_max(self):
        ph = np.linspace(0, 2 * np.pi, 2049)
        cor = self._corners()
        return float(self.radius(ph if cor is None else np.concatenate([ph, cor])).max())

    def outline(self, n=361):
        ph = np.linspace(0, 2 * np.pi, n)
        cor = self._corners()
        if cor is not None:
            ph = np.sort(np.concatenate([ph, cor]))
        R = self.radius(ph)
        return self.x0 + R * np.cos(ph), self.y0 + R * np.sin(ph)

    def contains(self, x, y, scale=1.0):
        dx, dy = np.asarray(x) - self.x0, np.asarray(y) - self.y0
        return np.hypot(dx, dy) <= scale * self.radius(np.arctan2(dy, dx))

    def grid(self, n_rho, n_phi, hole=0.0):
        """Integration points and weights (dx dy) over the outline; fewer azimuthal points towards the centre.  hole: radius of a central
        circle that is left out."""
        xg, wg = leggauss(int(n_rho))
        xs, ys, ws = [], [], []
        for r, w in zip((xg + 1) / 2, wg / 2):
            nph = int(round((max(n_phi, 12) - 12) * np.sqrt(r))) + 12
            ph, wp = self.phi_rule(nph)
            R = self.radius(ph)
            rad = hole + r * (R - hole)
            xs.append(self.x0 + rad * np.cos(ph)); ys.append(self.y0 + rad * np.sin(ph))
            ws.append(w * (R - hole) * rad * wp)
        return np.concatenate(xs), np.concatenate(ys), np.concatenate(ws)


# --------------------------------------------------------------------------- #
# surface basis
# --------------------------------------------------------------------------- #
BASIS_KINDS = ["poly", "bspline", "radial"]


@dataclass
class Basis:
    kind: str
    order: int                      # poly: total degree; bspline: functions per axis; radial: number of terms
    xc: float
    yc: float
    a: float                        # half width of the square the basis is defined on (must contain the rim)

    def __post_init__(self):
        if self.kind not in BASIS_KINDS:
            raise ShapeError(f"unknown basis '{self.kind}' (use one of {BASIS_KINDS})")
        lo = {"poly": 1, "bspline": 4, "radial": 1}[self.kind]
        if self.order < lo:
            raise ShapeError(f"basis '{self.kind}' needs an order >= {lo}")
        if self.kind == "poly":
            self.ij = [(i, j) for s in range(self.order + 1) for i in range(s, -1, -1) for j in [s - i]]
            self.n = len(self.ij)
        elif self.kind == "bspline":
            self.n = self.order ** 2
        else:
            self.n = self.order + 1

    def _axis(self, t):
        """values, 1st and 2nd derivatives of the 1-D functions at t in [-1, 1]"""
        if self.kind == "poly":
            I = np.eye(self.order + 1)
            return [Ch.chebval(t, Ch.chebder(I, d) if d else I).T.reshape(len(t), -1) for d in range(3)]
        from scipy.interpolate import BSpline
        m = self.order
        kn = np.concatenate([[-1.0] * 3, np.linspace(-1, 1, m - 2), [1.0] * 3])
        sp = BSpline(kn, np.eye(m), 3, extrapolate=True)
        return [sp(t), sp(t, 1), sp(t, 2)]

    def eval(self, x, y, second=False):
        """[B, Bx, By] (+ [Bxx, Bxy, Byy]) at the points, each (n_points, n)."""
        tx, ty, a = (np.asarray(x) - self.xc) / self.a, (np.asarray(y) - self.yc) / self.a, self.a
        if self.kind == "radial":
            q = tx ** 2 + ty ** 2                                       # functions T_j(2 q - 1)
            I = np.eye(self.order + 1)
            f = [Ch.chebval(2 * q - 1, Ch.chebder(I, d) if d else I).T.reshape(len(q), -1) * 2.0 ** d for d in range(3)]
            X, Y = tx[:, None], ty[:, None]
            out = [f[0], f[1] * 2 * X / a, f[1] * 2 * Y / a]
            if second:
                out += [(f[2] * 4 * X * X + 2 * f[1]) / a ** 2, f[2] * 4 * X * Y / a ** 2, (f[2] * 4 * Y * Y + 2 * f[1]) / a ** 2]
            return out
        X, Y = self._axis(tx), self._axis(ty)
        combos = [(0, 0), (1, 0), (0, 1)] + ([(2, 0), (1, 1), (0, 2)] if second else [])
        out = []
        for dx, dy in combos:
            if self.kind == "poly":
                i, j = np.array(self.ij).T
                v = X[dx][:, i] * Y[dy][:, j]
            else:
                v = (X[dx][:, :, None] * Y[dy][:, None, :]).reshape(len(tx), -1)
            out.append(v / a ** (dx + dy))
        return out


# --------------------------------------------------------------------------- #
# feeds
# --------------------------------------------------------------------------- #
class FastSwe:
    """H field (and E) of a SWE with azimuthal orders m = +1, -1 by recurrence: same numbers as SWE.fields, ~20x faster."""

    def __init__(self, swe: SWE):
        self.swe = swe
        self.ok = set(swe.ms) <= {-1, 1}

    def fields(self, P, want_E=True):
        if not self.ok:
            return self.swe.fields(P)
        s = self.swe
        r = np.linalg.norm(P, axis=1)
        ct = np.clip(P[:, 2] / r, -1, 1); st = np.sqrt(np.maximum(1 - ct ** 2, 1e-14))
        ph = np.arctan2(P[:, 1], P[:, 0]); cp, sp = np.cos(ph), np.sin(ph)
        x = s.k * r
        h0 = 1j * np.exp(-1j * x) / x                                  # h_0^(2)
        hm, h = h0, h0 * (1 / x + 1j)                                  # h_1^(2) = h_0 (1/x + j)
        pm, p = np.zeros_like(x), np.ones_like(x)                      # pi_0, pi_1
        S = {m: np.zeros((6, len(x)), complex) for m in s.ms}          # Er Et Ep Hr Ht Hp without e^{jm phi}
        for n in range(1, s.n_max + 1):
            c = np.sqrt(n * (n + 1.0)); N = np.sqrt((2 * n + 1) / (4 * np.pi)) / c
            tau = n * ct * p - (n + 1) * pm
            psi = x * hm - n * h
            rad, tan = -c * N * h / x * st * p, -psi / x
            for im, m in enumerate(s.ms):
                t1, t2 = s.T1[im, n - 1], s.T2[im, n - 1]
                if t1 == 0 and t2 == 0:
                    continue
                sg = -1.0 if m == 1 else 1.0                           # Condon-Shortley sign
                dY, sY = sg * N / c * tau, -1j * N / c * p             # (1/c) dY/dtheta, (1/c) j m Y / sin(theta)
                A = sg * rad
                O = S[m]
                if want_E:
                    O[0] += t1 * 1j * A
                    O[1] += -t2 * h * sY + t1 * 1j * tan * dY
                    O[2] += t2 * h * dY + t1 * 1j * tan * sY
                O[3] += t2 * 1j / ETA0 * A
                O[4] += t2 * 1j / ETA0 * tan * dY + t1 * h * sY / ETA0
                O[5] += t2 * 1j / ETA0 * tan * sY - t1 * h * dY / ETA0
            hm, h = h, (2 * n + 1) / x * h - hm
            pm, p = p, ((2 * n + 1) * ct * p - (n + 1) * pm) / n
        T = sum(S[m] * np.exp(1j * m * ph) for m in s.ms)

        def cart(a, b, d):
            u = a * st + b * ct
            return np.stack([u * cp - d * sp, u * sp + d * cp, a * ct - b * st], 1)
        return (cart(*T[:3]) if want_E else None), cart(*T[3:])


    def far_field(self, theta, phi):
        """G_theta, G_phi as SWE.far_field"""
        th, ph = np.broadcast_arrays(np.asarray(theta, float), np.asarray(phi, float))
        s, ct = self.swe, np.cos(th)
        out = {m: [np.zeros(th.shape, complex), np.zeros(th.shape, complex)] for m in s.ms}
        pm, p = np.zeros(th.shape), np.ones(th.shape)
        for n in range(1, s.n_max + 1):
            c = np.sqrt(n * (n + 1.0)); N = np.sqrt((2 * n + 1) / (4 * np.pi)) / c
            tau = n * ct * p - (n + 1) * pm
            f = 1j ** (n + 1)
            for im, m in enumerate(s.ms):
                dY, sY = (-1.0 if m == 1 else 1.0) * N / c * tau, -1j * N / c * p
                t1, t2 = s.T1[im, n - 1], s.T2[im, n - 1]
                out[m][0] += f * (-t2 * sY - t1 * dY)
                out[m][1] += f * (t2 * dY - t1 * sY)
            pm, p = p, ((2 * n + 1) * ct * p - (n + 1) * pm) / n
        return tuple(sum(out[m][q] * np.exp(1j * m * ph) for m in s.ms) for q in (0, 1))


class Feed:
    """Feed placed with its phase centre at the focus and its axis towards the reflector.  `swe` = None uses the ideal
    Gaussian / cos^q feed described by the ReflectorParams of the geometry."""

    def __init__(self, geom: po.Geometry, swe: Optional[SWE] = None, z_pc: float = 0.0, pol: str = "x", shift=(0.0, 0.0, 0.0),
                 aim: str = AIMS[0], tilt_deg=(0.0, 0.0), aim_point=None):
        """pol 'y': the feed is turned by 90 degrees about its axis and co / cross-polar refer to y.  shift: displacement of the
        feed from the focus (m).  aim, tilt_deg: where its axis points, see feed_position.py (aim_point: the reflector centre)."""
        if pol not in ("x", "y"):
            raise ShapeError("the polarisation has to be 'x' or 'y'")
        if pol == "y":
            geom.xf, geom.yf = geom.yf, -geom.xf
        place(geom, shift, aim, tilt_deg, aim_point)
        self.g, self.k, self.swe, self.pol = geom, geom.k, swe, pol
        self.focus = self.origin = geom.focus
        self.r_valid = 2.0 * geom.lam
        if swe is not None:
            self.sf = SweFeed(swe, geom, z_pc)
            self.fast = FastSwe(self.sf.swe)
            if self.fast.ok:
                self.sf.swe.far_field = self.fast.far_field           # private copy of the SWE: same numbers, much faster
            self.origin = self.sf.origin                              # the expansion diverges near ITS origin, not near the focus
            self.r_valid = max(1.1 * swe.n_max / swe.k, self.r_valid)

    def fields(self, pts, want_E=True):
        if self.swe is not None:
            E, H = self.fast.fields(self.sf._to_local(pts - self.sf.origin), want_E)
            return (self.sf._to_global(E) if want_E else None), self.sf._to_global(H)
        rv = pts - self.focus
        d = np.linalg.norm(rv, axis=1)
        rh = rv / d[:, None]
        E = self.g.feed_vector(rh) * (np.exp(-1j * self.k * d) / d)[:, None]
        return E, np.cross(rh, E) / ZETA0

    def distance(self, pts):
        return float(np.min(np.linalg.norm(pts - self.origin, axis=1)))

    def far_field(self, dirs):
        if self.swe is not None:
            return self.sf.far_field_vec(dirs)
        return self.g.feed_vector(dirs) * np.exp(1j * self.k * (dirs @ self.focus))[:, None]


# --------------------------------------------------------------------------- #
# directions
# --------------------------------------------------------------------------- #
def directions_xy(tx_deg, ty_deg, pol="x"):
    """Unit vectors and Ludwig-3 co / cross unit vectors (reference polarisation x or y) for beam coordinates
    (theta cos phi, theta sin phi) in degrees."""
    tx, ty = np.radians(np.ravel(tx_deg).astype(float)), np.radians(np.ravel(ty_deg).astype(float))
    th, ph = np.hypot(tx, ty), np.arctan2(ty, tx)
    ct, st, cp, sp = np.cos(th), np.sin(th), np.cos(ph), np.sin(ph)
    d = np.stack([st * cp, st * sp, ct], 1)
    t = np.stack([ct * cp, ct * sp, -st], 1)
    p = np.stack([-sp, cp, 0 * sp], 1)
    ex, ey = t * cp[:, None] - p * sp[:, None], t * sp[:, None] + p * cp[:, None]
    return (d, ex, ey) if pol == "x" else (d, ey, ex)


def to_dbi(e):
    return 10 * np.log10(np.maximum(4 * np.pi * np.abs(e) ** 2 / (2 * ZETA0), 1e-30))


class RandomField:
    """Smooth random surface error with zero mean, rms value `rms` (m) and Gaussian correlation exp(-(d / corr)^2)."""

    def __init__(self, rms, corr, rng, n=200):
        self.k = rng.normal(size=(n, 2)) * np.sqrt(2) / corr
        self.p, self.a = rng.uniform(0, 2 * np.pi, n), rms * np.sqrt(2 / n)

    def eval(self, x, y):
        t = np.outer(x, self.k[:, 0]) + np.outer(y, self.k[:, 1]) + self.p
        s = -np.sin(t)
        return self.a * np.cos(t).sum(1), self.a * (s @ self.k[:, 0]), self.a * (s @ self.k[:, 1])


# --------------------------------------------------------------------------- #
# reflector
# --------------------------------------------------------------------------- #
class ShapedReflector:
    """Rim + surface + base-paraboloid geometry.  coef are the surface coefficients c_i (m)."""

    def __init__(self, f_over_d: float, rim: Rim, basis: Basis, coef=None):
        self.f_over_d, self.rim, self.basis = float(f_over_d), rim, basis
        self.F = self.f_over_d * rim.size_x
        self.block_d = 0.0                                    # diameter of the shadow of the feed
        self.feed_position = FeedPosition()                   # where the horn stands in this design; its shadow moves with it
        self.error = None                                     # RandomField added to the surface (tolerance analysis)
        self.coef = np.zeros(basis.n) if coef is None else np.asarray(coef, float).copy()

    @classmethod
    def create(cls, diameter_m, f_over_d, offset_rel=0.0, rim_kind="circle", aspect=1.0, exponent=4.0, rim_points=None,
               basis="poly", order=8, rim_growth=1.0, block_d=0.0):
        """rim_growth > 1 leaves room in the basis domain for a rim that will be optimised."""
        size_x = diameter_m
        if rim_kind == "polygon":
            rim_points = np.asarray(rim_points, float)
            size_x = float(np.ptp(rim_points[:, 0]))
        rim = Rim(rim_kind, size_x, aspect, exponent, rim_points, x0=offset_rel * size_x)
        r = cls(f_over_d, rim, Basis(basis, int(order), rim.x0, rim.y0, 1.0001 * rim.r_max * rim_growth))
        r.block_d = float(block_d)
        return r

    def po_grid(self, n_rho, n_phi):
        """Integration points and weights of the illuminated aperture (without the shadow of the feed)."""
        a = self.block_d / 2
        if a <= 0:
            return self.rim.grid(n_rho, n_phi)
        fx, fy = self.feed_position.x, self.feed_position.y
        if np.hypot(self.rim.x0 - fx, self.rim.y0 - fy) < 1e-9 * self.rim.size_x:     # centred: exact annulus
            if a >= 0.9 * self.rim.r_max:
                raise ShapeError("the feed blockage covers the reflector")
            return self.rim.grid(n_rho, n_phi, a)
        x, y, w = self.rim.grid(n_rho, n_phi)                                     # offset: the points in the shadow are dropped
        return x, y, w * (np.hypot(x - fx, y - fy) > a)

    def geometry(self, freq_ghz, **feed_kw) -> po.Geometry:
        """po_reflector.Geometry with the same focus and feed axis (bisector of the rim's x extent)."""
        return po.Geometry(po.ReflectorParams(freq_ghz=freq_ghz, diameter_cm=self.rim.size_x * 100, f_over_d=self.f_over_d,
                                              offset_rel=self.rim.x0 / self.rim.size_x, **feed_kw))

    def base(self, x, y):
        return (x * x + y * y) / (4 * self.F)

    def base_grad(self, x, y):
        return x / (2 * self.F), y / (2 * self.F)

    def surface0(self, x, y):
        """Height and slopes of the part of the surface that is not optimised: base + surface error (tolerance analysis)"""
        z, (gx, gy) = self.base(x, y), self.base_grad(x, y)
        if self.error is not None:
            e = self.error.eval(x, y)
            z, gx, gy = z + e[0], gx + e[1], gy + e[2]
        return z, (gx, gy)

    def base_hess(self, x, y):
        """z_xx, z_xy, z_yy of the base surface"""
        c = np.full(np.shape(x), 1 / (2 * self.F))
        return c, 0 * c, c

    # ---- interface used by shaped_optimizer (shaped_cassegrain.ShapedCassegrain implements the same) ----
    GRID0 = (10, 24)                                          # coarsest PO grid (radial, azimuthal points)

    def operator(self, feed, tx, ty, *grid, fixed_rim=True, add_feed_field=True):
        return POOperator(self, feed, tx, ty, *grid, fixed_rim, add_feed_field)

    def feed(self, freq_ghz, swe=None, z_pc=0.0, pol="x", shift=(0.0, 0.0, 0.0), aim=AIMS[0], tilt_deg=(0.0, 0.0), **feed_kw):
        g = self.geometry(freq_ghz, **feed_kw)
        return Feed(g, swe, z_pc, pol, shift, aim, tilt_deg, g.focus + 2 * self.F / (1 - g.zf[2]) * g.zf)   # its axis meets the paraboloid here

    def mech_matrices(self):
        """B, (B_xx, B_xy, B_yy) and the base Hessian at the points where curvature and deviation are limited"""
        x, y = self.check_points()
        b = self.basis.eval(x, y, second=True)
        return b[0], b[3:], self.base_hess(x, y)

    def whitening(self):
        """T, T^-1: coef = T u with basis functions orthonormal over the aperture (weakly determined combinations dropped)"""
        x, y, w = self.rim.grid(40, 120)
        B = self.basis.eval(x, y)[0]
        ev, V = np.linalg.eigh((B * w[:, None]).T @ B / w.sum())
        keep = ev > 1e-7 * ev.max()
        return V[:, keep] / np.sqrt(ev[keep]), (V[:, keep] * np.sqrt(ev[keep])).T

    def surfaces(self):
        return [("reflector", self)]

    def z(self, x, y):
        x, y = np.ravel(x), np.ravel(y)
        return self.surface0(x, y)[0] + self.basis.eval(x, y)[0] @ self.coef

    def deviation(self, x, y):
        return self.basis.eval(np.ravel(x), np.ravel(y))[0] @ self.coef

    def check_points(self, n_rho=48, n_phi=48):
        """Points for the mechanical checks: the interior, the centre and the edge itself (where free-form surfaces bend most)."""
        x, y, _ = self.rim.grid(n_rho, n_phi)
        xo, yo = self.rim.outline(2 * n_phi + 1)
        return np.concatenate([x, [self.rim.x0], xo[:-1]]), np.concatenate([y, [self.rim.y0], yo[:-1]])

    def shaping(self, x, y, w=None):
        """(deviation with the best-fit rigid motion removed, mean displacement): a uniform displacement only moves the dish along
        its axis and is not a change of shape."""
        d, w = self.deviation(x, y), (1.0 if w is None else np.sqrt(np.ravel(w)))
        A = np.stack([np.ones(d.size), np.ravel(x) - self.rim.x0, np.ravel(y) - self.rim.y0], 1)
        c = np.linalg.lstsq(A * np.reshape(w, (-1, 1)), d * w, rcond=None)[0]
        return d - A @ c, float(c[0])

    def min_curvature_radius(self, n=140):
        """Smallest principal radius of curvature over the aperture (m)."""
        x, y = self.check_points(n // 2, n)
        B = self.basis.eval(x, y, second=True)
        zx, zy = (g + b @ self.coef for g, b in zip(self.base_grad(x, y), B[1:3]))
        xx, xy, yy = (h + b @ self.coef for h, b in zip(self.base_hess(x, y), B[3:]))
        E, F, G, W = 1 + zx ** 2, zx * zy, 1 + zy ** 2, np.sqrt(1 + zx ** 2 + zy ** 2)
        K = (xx * yy - xy ** 2) / W ** 4
        Hm = (E * yy - 2 * F * xy + G * xx) / (2 * W ** 3)
        kmax = np.abs(Hm) + np.sqrt(np.maximum(Hm ** 2 - K, 0))
        return float(1 / kmax.max())

    def feed_in_aperture(self, clearance_m=0.0):
        """True if the feed stands in front of the aperture and would block part of the beam."""
        if self.block_d > 0:
            return False                                      # already taken into account
        dx, dy = self.feed_position.x - self.rim.x0, self.feed_position.y - self.rim.y0
        d = np.hypot(dx, dy)
        ang = np.arctan2(dy, dx) if d > 0 else 0.0
        return bool(d < self.rim.radius(np.array([ang]))[0] + clearance_m)

    # ---- triangulation (MoM check, STL) ----
    def mesh(self, h, hole=0.0):
        """(vertices, triangles) with edges of about h.  hole: radius of an opening in the centre."""
        from mom_rwg import revolve_mesh
        n = max(3, int(np.ceil(self.rim.r_max / h)))
        t0 = hole / self.rim.r_max
        V, T = revolve_mesh([(t0, 0.0), (1.0, 0.0)], 1.0 / n)[:2]
        ph, r = np.arctan2(V[:, 1], V[:, 0]), np.hypot(V[:, 0], V[:, 1])
        cor = self.rim._corners()
        if cor is not None:                                              # put an edge vertex on every corner of the rim
            edge = np.nonzero(r > 1 - 1e-9)[0]
            for c in cor:
                ph[edge[np.argmin(np.abs(np.angle(np.exp(1j * (ph[edge] - c)))))]] = c
        R = self.rim.radius(ph)
        r = (hole + (r - t0) / (1 - t0) * (R - hole)) if hole > 0 else r * R
        x, y = self.rim.x0 + r * np.cos(ph), self.rim.y0 + r * np.sin(ph)
        return np.stack([x, y, self.z(x, y)], 1), np.asarray(T)

    FACING = 1.0                                              # z direction of the reflecting side

    def export_stl(self, path, h=None, scale=1000.0):
        """Binary STL of the reflecting surface (default in mm), normals on the reflecting side."""
        V, T = self.mesh(h or self.rim.r_max / 80)
        P = V[T] * scale
        n = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
        flip = n[:, 2] * self.FACING < 0
        P[flip] = P[flip][:, ::-1]; n[flip] *= -1
        n /= np.linalg.norm(n, axis=1)[:, None]
        rec = np.zeros(len(P), np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
        rec["n"], rec["v"] = n, P
        with open(path, "wb") as fh:
            fh.write(b"shaped reflector surface".ljust(80)); fh.write(np.uint32(len(P)).tobytes()); fh.write(rec.tobytes())

    def export_csv(self, path, n=101):
        """Regular x, y, z grid inside the rim (mm) with the deviation from the base paraboloid."""
        xo, yo = self.rim.outline()
        X, Y = np.meshgrid(np.linspace(xo.min(), xo.max(), n), np.linspace(yo.min(), yo.max(), n))
        m = self.rim.contains(X, Y)
        x, y = np.concatenate([X[m], xo[:-1]]), np.concatenate([Y[m], yo[:-1]])
        np.savetxt(path, np.stack([x, y, self.z(x, y), self.deviation(x, y)], 1) * 1e3, delimiter=",", fmt="%.6f",
                   header="x_mm,y_mm,z_mm,deviation_from_base_mm", comments="")

    def save(self, path):
        r, b = self.rim, self.basis
        np.savez(path, f_over_d=self.f_over_d, coef=self.coef, rim_kind=r.kind, rim=[r.size_x, r.aspect, r.exponent, r.x0, r.y0],
                 rim_points=np.zeros((0, 2)) if r.points is None else r.points, rim_fourier=np.zeros(0) if r.fourier is None else r.fourier,
                 basis_kind=b.kind, basis=[b.order, b.xc, b.yc, b.a], block_d=self.block_d, **position_arrays(self.feed_position))

    @classmethod
    def load(cls, path):
        d = np.load(path)
        sx, asp, ex, x0, y0 = (float(v) for v in d["rim"])
        rim = Rim(str(d["rim_kind"]), sx, asp, ex, d["rim_points"] if len(d["rim_points"]) else None, x0, y0,
                  d["rim_fourier"] if len(d["rim_fourier"]) else None)
        o, xc, yc, a = (float(v) for v in d["basis"])
        q = cls(float(d["f_over_d"]), rim, Basis(str(d["basis_kind"]), int(o), xc, yc, a), d["coef"])
        q.block_d = float(d["block_d"]) if "block_d" in d else 0.0
        q.feed_position = position_from(d)
        return q

    def fit_points(self, xyz):
        """Set the coefficients to the least-squares fit of measured / imported surface points (N,3); returns the rms error (m)."""
        P = np.asarray(xyz, float)
        B = self.basis.eval(P[:, 0], P[:, 1])[0]
        rhs = P[:, 2] - self.base(P[:, 0], P[:, 1])
        self.coef = np.linalg.lstsq(B, rhs, rcond=1e-10)[0]
        return float(np.sqrt(np.mean((B @ self.coef - rhs) ** 2)))

    def copy(self):
        r = dataclasses.replace(self.rim, fourier=None if self.rim.fourier is None else np.array(self.rim.fourier))
        q = ShapedReflector(self.f_over_d, r, self.basis, self.coef)
        q.F, q.block_d, q.error, q.feed_position = self.F, self.block_d, self.error, self.feed_position
        return q


# --------------------------------------------------------------------------- #
# PO operator at one frequency
# --------------------------------------------------------------------------- #
def _expj(a):
    """exp(j a) for a real array; 3-4 times faster than np.exp of a complex array"""
    o = np.empty(a.shape, complex)
    np.cos(a, out=o.real); np.sin(a, out=o.imag)
    return o


class _Table:
    """Incident H on a fixed (x, y) grid as a function of the surface displacement: Chebyshev interpolation in z of the field
    with its spherical phase removed.  The optimiser then moves the surface without re-evaluating the feed."""
    K = 9

    def __init__(self, feed: Feed, x, y, z0, span):
        self.feed, self.x, self.y, self.z0, self.span = feed, x, y, z0, span
        t = np.cos(np.pi * (np.arange(self.K) + 0.5) / self.K)
        S = []
        for tt in t:
            P = np.stack([x, y, z0 + span * tt], 1)
            d = np.linalg.norm(P - feed.focus, axis=1)
            S.append(feed.fields(P, False)[1] * (d * np.exp(1j * feed.k * d))[:, None])
        W = np.linalg.inv(Ch.chebvander(t, self.K - 1))
        self.c = np.einsum("ab,bpd->apd", W, np.array(S))

    def __call__(self, z):
        t = (z - self.z0) / self.span
        V = Ch.chebvander(t, self.K - 1)
        dV = np.stack([Ch.chebval(t, Ch.chebder(e)) for e in np.eye(self.K)], 1) / self.span
        g, dg = np.einsum("pa,apd->pd", V, self.c), np.einsum("pa,apd->pd", dV, self.c)
        dz = z - self.feed.focus[2]
        d = np.sqrt((self.x - self.feed.focus[0]) ** 2 + (self.y - self.feed.focus[1]) ** 2 + dz ** 2)
        k = self.feed.k
        q = (np.exp(-1j * k * d) / d)[:, None]
        return g * q, (dg - g * (dz / d * (1j * k + 1 / d))[:, None]) * q


class POOperator:
    """Co / cross-polar far field at fixed directions as a function of the shape, and its adjoint."""

    def __init__(self, refl: ShapedReflector, feed: Feed, tx, ty, n_rho, n_phi, fixed_rim=True, add_feed_field=True):
        self.feed, self.k, self.basis = feed, feed.k, refl.basis
        self.dirs, self.eco, self.ecx = directions_xy(tx, ty, feed.pol)
        self.n_rho, self.n_phi, self.fixed_rim = int(n_rho), int(n_phi), fixed_rim
        Ef = feed.far_field(self.dirs) if add_feed_field else np.zeros((len(self.dirs), 3))
        self.f_co, self.f_cx = np.sum(Ef * self.eco, 1), np.sum(Ef * self.ecx, 1)
        self.C = -1j * self.k * ZETA0 / (4 * np.pi)
        self.tab = None
        self._set_grid(refl)

    def _set_grid(self, refl):
        self.x, self.y, self.w = refl.po_grid(self.n_rho, self.n_phi)
        self.B = self.basis.eval(self.x, self.y)
        self.z0, (self.zx0, self.zy0) = refl.surface0(self.x, self.y)

    def _incident(self, pts):
        """H and dH/dz"""
        lam = 2 * np.pi / self.k
        if self.fixed_rim:
            dev = np.max(np.abs(pts[:, 2] - self.z0))
            if self.tab is None or dev > self.tab.span:
                span = max(1.0 * lam, 1.5 * dev)
                top = np.stack([self.x, self.y, np.minimum(self.z0 + span, np.maximum(self.feed.origin[2], self.z0))], 1)
                self.tab = _Table(self.feed, self.x, self.y, self.z0, span) if self.feed.distance(top) > self.feed.r_valid else None
            if self.tab is not None:
                return self.tab(pts[:, 2])
        h = 1e-4 * lam
        up, dn = pts.copy(), pts.copy()
        up[:, 2] += h; dn[:, 2] -= h
        Hu, Hd = self.feed.fields(up, False)[1], self.feed.fields(dn, False)[1]
        return 0.5 * (Hu + Hd), (Hu - Hd) / (2 * h)

    def forward(self, refl: ShapedReflector):
        """co, cx complex far-field amplitudes (V, E = E_far e^{-jkr}/r) at the directions."""
        if not self.fixed_rim:
            self._set_grid(refl)
        c = refl.coef
        z = self.z0 + self.B[0] @ c
        self.N = np.stack([-(self.zx0 + self.B[1] @ c), -(self.zy0 + self.B[2] @ c), np.ones_like(z)], 1)
        self.pts = np.stack([self.x, self.y, z], 1)
        dmin = self.feed.distance(self.pts)
        if dmin < self.feed.r_valid:
            raise ShapeError(f"the feed would be only {dmin * 100:.1f} cm from the surface; its field expansion is valid beyond "
                             f"{self.feed.r_valid * 100:.1f} cm (increase f/D or the size)")
        self.H, self.Hz = self._incident(self.pts)
        self.M = 2 * self.w[:, None] * np.cross(self.N, self.H)
        self.refl = refl
        I = np.empty((len(self.dirs), 3), complex)
        self.Ph = [] if self.dirs.shape[0] * len(z) < 1.2e7 else None          # keep the phase matrix for the adjoint if it is small
        for s in self._chunks():
            P = _expj(self.k * (self.dirs[s] @ self.pts.T))
            I[s] = P @ self.M
            if self.Ph is not None:
                self.Ph.append(P)
        return self.C * np.sum(I * self.eco, 1) + self.f_co, self.C * np.sum(I * self.ecx, 1) + self.f_cx

    def _chunks(self):
        n = max(1, int(3e6 // len(self.x)))
        return [slice(i, i + n) for i in range(0, len(self.dirs), n)]

    def _adjoint_fields(self, lco, lcx):
        S = self.C * (np.conj(lco)[:, None] * self.eco + np.conj(lcx)[:, None] * self.ecx)
        return np.concatenate([S, S * self.dirs[:, 2:3]], 1)

    def gradient(self, lco, lcx, rim_nc=0):
        """Gradient of a real function L of the last forward() result, given lco = 2 dL/d(co*) and lcx = 2 dL/d(cx*), i.e.
        dL = Re sum conj(lco) d co + conj(lcx) d cx.  Returns dL/dcoef and dL/d(rim Fourier coefficients) (or None)."""
        S = self._adjoint_fields(lco, lcx)
        A = np.zeros((len(self.x), 6), complex)
        for i, s in enumerate(self._chunks()):
            P = self.Ph[i] if self.Ph is not None else _expj(self.k * (self.dirs[s] @ self.pts.T))
            A += P.T @ S[s]
        A, Az = A[:, :3], A[:, 3:]
        w2 = 2 * self.w
        gz = w2 * np.real(np.sum(np.cross(self.N, self.Hz) * A, 1)) + np.real(1j * self.k * np.sum(Az * self.M, 1))
        HA = np.cross(self.H, A)
        g = self.B[0].T @ gz - self.B[1].T @ (w2 * HA[:, 0].real) - self.B[2].T @ (w2 * HA[:, 1].real)
        if not rim_nc:
            return g, None
        ph, wR, pts, Mr = self._rim_strip()
        Ar = _expj(self.k * (self.dirs @ pts.T)).T @ S[:, :3]
        return g, (np.real(np.sum(Ar * Mr, 1)) * wR) @ self.refl.rim.d_radius(ph, rim_nc)

    def _rim_strip(self):
        """Integrand 2 N x H at the rim: moving the edge by dR adds the strip R dR dphi of it to the radiation integral."""
        refl, rim = self.refl, self.refl.rim
        ph, wp = rim.phi_rule(max(2 * self.n_phi, 96))
        R = rim.radius(ph)
        x, y = rim.x0 + R * np.cos(ph), rim.y0 + R * np.sin(ph)
        B = self.basis.eval(x, y)
        N = np.stack([-(x / (2 * refl.F) + B[1] @ refl.coef), -(y / (2 * refl.F) + B[2] @ refl.coef), np.ones_like(x)], 1)
        pts = np.stack([x, y, refl.base(x, y) + B[0] @ refl.coef], 1)
        return ph, wp * R, pts, 2 * np.cross(N, self.feed.fields(pts, False)[1])

    def jacobian(self, T, rim_nc=0):
        """d co / d y and d cx / d y, (n_dir, n_y [+ rim_nc]) complex, of the last forward(), for coef = T y (forward mode)."""
        B, Bx, By = (b @ T for b in self.B)
        n, w2, H = T.shape[1], 2 * self.w[:, None], self.H
        dM = np.zeros((len(self.x), 3, n), complex)                       # d(2 w N x H)/dy, N x H differentiated term by term
        NH = np.cross(self.N, self.Hz)
        X, Y = -Bx, -By                                                   # d N = (X, Y, 0)
        dM[:, 0] = w2 * (Y * H[:, 2:3] + NH[:, 0:1] * B)
        dM[:, 1] = w2 * (-X * H[:, 2:3] + NH[:, 1:2] * B)
        dM[:, 2] = w2 * (X * H[:, 1:2] - Y * H[:, 0:1] + NH[:, 2:3] * B)
        MB = 1j * self.k * self.M[:, :, None] * B[:, None, :]
        K = np.concatenate([dM.reshape(len(B), -1), MB.reshape(len(B), -1)], 1)
        nd = len(self.dirs)
        Q = np.empty((nd, 3, n), complex)
        for i, s in enumerate(self._chunks()):
            P = self.Ph[i] if self.Ph is not None else _expj(self.k * (self.dirs[s] @ self.pts.T))
            U = (P @ K).reshape(-1, 2, 3, n)
            Q[s] = U[:, 0] + self.dirs[s, 2][:, None, None] * U[:, 1]
        if rim_nc:
            ph, wR, pts, Mr = self._rim_strip()
            Kr = Mr[:, :, None] * (wR[:, None] * self.refl.rim.d_radius(ph, rim_nc))[:, None, :]
            Qr = (_expj(self.k * (self.dirs @ pts.T)) @ Kr.reshape(len(ph), -1)).reshape(nd, 3, rim_nc)
            Q = np.concatenate([Q, Qr], 2)
        return self.C * np.einsum("da,dan->dn", self.eco, Q), self.C * np.einsum("da,dan->dn", self.ecx, Q)

    def intercepted_power(self):
        """W of the 1 W radiated by the feed that reach the reflector (last forward())."""
        E, H = self.feed.fields(self.pts)
        fl = -0.5 * np.real(np.sum(np.cross(E, np.conj(H)) * self.N, 1))
        return float(np.sum(self.w * np.clip(fl, 0, None)))


def far_field_dbi(refl: ShapedReflector, feed: Feed, tx, ty, n_rho, n_phi, add_feed_field=True):
    """(co, cross) gain in dBi at beam coordinates tx, ty (deg)."""
    co, cx = POOperator(refl, feed, tx, ty, n_rho, n_phi, True, add_feed_field).forward(refl)
    return to_dbi(co).reshape(np.shape(tx)), to_dbi(cx).reshape(np.shape(tx))


def converged_grid(refl, feed: Feed, tx, ty, tol_db=-50.0, start=None, n_max=1200, max_dirs=60):
    """Smallest grid of a growing sequence (every direction of integration separately) whose far field changes by less than
    tol_db (relative to the largest field) when it is refined."""
    tx, ty = np.ravel(tx), np.ravel(ty)
    if len(tx) > max_dirs:                                          # keep the extreme directions, thin out the rest
        r = np.hypot(tx - tx.mean(), ty - ty.mean())
        o = np.argsort(-r)
        i = np.concatenate([o[:max_dirs // 2], o[max_dirs // 2::max(1, len(o) // (max_dirs // 2))]])
        tx, ty = tx[i], ty[i]
    tol = 10 ** (tol_db / 20)
    f = lambda q: np.concatenate(refl.operator(feed, tx, ty, *q).forward(refl))
    g = tuple(start or refl.GRID0)
    while True:
        ref = f(g)
        m = np.max(np.abs(ref))
        finer = [int(np.ceil(1.4 * n)) for n in g]
        bad = [np.max(np.abs(f(g[:i] + (finer[i],) + g[i + 1:]) - ref)) > tol * m for i in range(len(g))]
        if not any(bad) or max(g) >= n_max:
            return g
        g = tuple(q if b else n for n, q, b in zip(g, finer, bad))
