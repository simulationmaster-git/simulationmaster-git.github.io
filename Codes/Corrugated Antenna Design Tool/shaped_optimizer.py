"""
shaped_optimizer.py - optimise a reflector antenna of ARBITRARY SHAPE: free-form surface and (optionally) free-form rim.

reflector_optimizer.py tunes one to four scalars of an ideal paraboloid / Cassegrain with a derivative-free search.  Here the
unknowns are all the coefficients of the surface expansion (typically 20-200) plus the Fourier coefficients of the rim, and the
search is a quasi-Newton method (L-BFGS) driven by the exact adjoint gradient of shaped_reflector.POOperator.

What to optimise is a list of goals, each on a region of the far field (beam coordinates theta cos phi, theta sin phi in deg):
    Goal('maximize', region)               raise the worst co-polar gain over the region (one point: pencil beam; an area:
                                           contoured beam).  `level` may be a template (dB) for the shape of the beam:
                                           the worst value of gain - level is maximised
    Goal('min', region, level)             co-polar gain >= level (dBi)
    Goal('max', region, level)             co-polar gain <= level (dBi), or with relative=True, dB relative to the worst gain
                                           of the 'maximize' region  (sidelobe / isolation mask)
    Goal('xpd', region, level)             co - cross >= level (dB) at every point of the region
All goals hold at every frequency of the feeds list.  Mechanical constraints: minimum radius of curvature, maximum deviation
from the paraboloid, rim area (kept constant) and rim extent.

Algorithm
    1. starting shapes by geometrical optics: quadratic phase that spreads the aperture over the coverage region (four sign
       combinations: converging / diverging in each plane) and the unshaped paraboloid; the weakest are dropped on the way
    2. smooth worst case (log-sum-exp) of the gains with increasing sharpness, violations as quadratic penalties with
       increasing weight; the PO grid is re-converged between the stages
    3. minimax polishing by sequential linear programming: the exact Jacobian of every gain with respect to every variable gives
       a linear program (maximise the worst gain, limits as constraints) solved inside a trust region.  This is what makes the
       limits hold sharply; the smooth objective alone converges slowly once many directions are active
       directions that violate a limit between the sampled ones are added after each round (constraint exchange)
    4. final check on a converged PO grid and an independent, three times denser set of directions
    5. verify_fullwave(): MoM of the optimised shape (BoR for axisymmetric designs, 3D RWG otherwise)

Command line, for example (ideal feed, tilted elliptical coverage; python shaped_optimizer.py -h lists everything):
    python shaped_optimizer.py --rim superellipse --aspect 0.9 --ellipse 0 0 3 1.5 25 --sll 20 --guard 2 --png res.png --out dish
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Union

import numpy as np

from po_reflector import C0, ZETA0
from feed_position import AIMS, FeedPosition, beam_report, path_change, po_field, predicted_turn
from shaped_reflector import (Feed, Rim, ShapedReflector, ShapeError, converged_grid, directions_xy, to_dbi)

GOAL_KINDS = ["maximize", "min", "max", "xpd"]


# --------------------------------------------------------------------------- #
# far-field regions (beam coordinates in degrees)
# --------------------------------------------------------------------------- #
class Region:
    def sample(self, step):
        raise NotImplementedError

    @staticmethod
    def _lattice(x0, x1, y0, y1, step):
        nx, ny = (max(1, int(np.ceil(d / step - 1e-9))) for d in (x1 - x0, y1 - y0))
        X, Y = np.meshgrid(np.linspace(x0, x1, nx + 1), np.linspace(y0, y1, ny + 1))
        return X.ravel(), Y.ravel()


@dataclass
class Points(Region):
    x: Sequence[float]
    y: Sequence[float]

    def sample(self, step):
        x, y = np.broadcast_arrays(np.atleast_1d(np.asarray(self.x, float)), np.atleast_1d(np.asarray(self.y, float)))
        return x.copy(), y.copy()


@dataclass
class Ellipse(Region):
    xc: float
    yc: float
    a: float                       # half widths (deg)
    b: float
    tilt_deg: float = 0.0

    def sample(self, step):
        x, y = self._lattice(-self.a, self.a, -self.b, self.b, step)
        m = (x / self.a) ** 2 + (y / self.b) ** 2 < 0.97
        t = np.linspace(0, 2 * np.pi, max(8, int(np.ceil(2 * np.pi * max(self.a, self.b) / step))), endpoint=False)
        x, y = np.concatenate([x[m], self.a * np.cos(t)]), np.concatenate([y[m], self.b * np.sin(t)])
        c, s = np.cos(np.radians(self.tilt_deg)), np.sin(np.radians(self.tilt_deg))
        return self.xc + c * x - s * y, self.yc + s * x + c * y


@dataclass
class Polygon(Region):
    vertices: Sequence[Sequence[float]]

    def sample(self, step):
        from matplotlib.path import Path
        V = np.asarray(self.vertices, float)
        if V.ndim != 2 or V.shape[1] != 2 or len(V) < 3:
            raise ShapeError("a coverage polygon needs at least 3 (x, y) vertices")
        x, y = self._lattice(V[:, 0].min(), V[:, 0].max(), V[:, 1].min(), V[:, 1].max(), step)
        m = Path(V).contains_points(np.stack([x, y], 1))
        ex, ey = [], []
        for p, q in zip(V, np.roll(V, -1, 0)):
            t = np.arange(n := max(1, int(np.ceil(np.hypot(*(q - p)) / step)))) / n
            ex.append(p[0] + t * (q[0] - p[0])); ey.append(p[1] + t * (q[1] - p[1]))
        return np.concatenate([x[m]] + ex), np.concatenate([y[m]] + ey)


@dataclass
class Outside(Region):
    """Everything farther than `guard` from the inner region, out to `extent` from its centre."""
    inner: Region
    guard: float
    extent: float

    def _setup(self):
        """Distance to the inner region on a fine lattice and the guard contour (cached): the beam skirt makes the guard contour
        the most critical place, so it has to be sampled explicitly."""
        if getattr(self, "_cache", None) is None:
            from contourpy import contour_generator
            from scipy.spatial import cKDTree
            xi, yi = self.inner.sample(np.inf)
            size = max(np.ptp(xi), np.ptp(yi))
            xi, yi = self.inner.sample(max(self.guard / 12, size / 150))
            tree = cKDTree(np.stack([xi, yi], 1))
            xc, yc = 0.5 * (xi.min() + xi.max()), 0.5 * (yi.min() + yi.max())
            h = 0.5 * size + 1.3 * self.guard
            gx, gy = np.linspace(xc - h, xc + h, 201), np.linspace(yc - h, yc + h, 201)
            X, Y = np.meshgrid(gx, gy)
            d = tree.query(np.stack([X.ravel(), Y.ravel()], 1))[0].reshape(X.shape)
            self._cache = tree, (xc, yc), contour_generator(gx, gy, d).lines(self.guard)
        return self._cache

    def contains(self, x, y):
        tree, (xc, yc), _ = self._setup()
        x, y = np.asarray(x, float), np.asarray(y, float)
        return (tree.query(np.stack([x, y], -1))[0] >= self.guard) & (np.hypot(x - xc, y - yc) <= self.extent)

    def sample(self, step):
        if self.guard <= 0:
            raise ShapeError("the guard distance must be positive")
        tree, (xc, yc), lines = self._setup()
        x, y = self._lattice(xc - self.extent, xc + self.extent, yc - self.extent, yc + self.extent, step)
        far = tree.query(np.stack([x, y], 1))[0] >= self.guard
        xs, ys = [x[far]], [y[far]]
        for ln in lines:
            s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(ln, axis=0).T))])
            t = np.linspace(0, s[-1], max(8, int(np.ceil(s[-1] / step))), endpoint=False)
            xs.append(np.interp(t, s, ln[:, 0])); ys.append(np.interp(t, s, ln[:, 1]))
        x, y = np.concatenate(xs), np.concatenate(ys)
        m = np.hypot(x - xc, y - yc) <= self.extent
        if not m.any():
            raise ShapeError("the sidelobe region is empty: increase its extent or reduce the guard distance")
        return x[m], y[m]


# --------------------------------------------------------------------------- #
# sidelobe limits
# --------------------------------------------------------------------------- #
NO_LIMIT = 200.0                                 # dBi


@dataclass
class Mask:
    """Upper limit of the gain (dBi) as a function of the angle theta (deg) from the beam centre, usable as Goal.level.
    segments [(theta_1, theta_2, A, B)]:  A - B log10(theta)  for theta_1 <= theta < theta_2;  or points [(theta, dBi)], interpolated."""
    name: str
    segments: Sequence = ()
    points: Optional[Sequence] = None
    center: tuple = (0.0, 0.0)

    def __call__(self, tx, ty):
        return self.at(np.hypot(np.asarray(tx, float) - self.center[0], np.asarray(ty, float) - self.center[1]))

    def at(self, theta):
        th = np.asarray(theta, float)
        out = np.full(th.shape, NO_LIMIT)
        if self.points is not None:
            P = np.asarray(self.points, float)
            m = (th >= P[0, 0]) & (th <= P[-1, 0])
            return np.where(m, np.interp(th, P[:, 0], P[:, 1]), out)
        for a, b, A, B in self.segments:
            m = (th >= a) & (th < b)
            out[m] = A - B * np.log10(np.maximum(th[m], 1e-9))
        return out

    @property
    def start(self):
        return float(self.points[0][0] if self.points is not None else min(s[0] for s in self.segments))


STANDARD_MASKS = ["ITU-R S.465-6", "ITU-R S.580-6", "FCC 25.209 Ku-band", "FCC 25.209 Ka-band", "FCC 25.209 other bands"]


def standard_mask(name: str, d_over_lambda: float) -> Mask:
    """Published envelopes (co-polar; the FCC ones in the plane of the geostationary arc).  They are applied to every direction and every
    sidelobe, which is stricter than the texts: S.580 asks for 90 % of the peaks, and 25.209 allows some excess beyond 7 deg."""
    r = d_over_lambda
    if name == "ITU-R S.465-6":
        t = max(1.0, 100 / r) if r >= 50 else max(2.0, 114 * r ** -1.09)
        return Mask(name, [(t, 48, 32, 25), (48, 180.1, -10, 0)])
    if name == "ITU-R S.580-6":
        if r < 50:
            raise ShapeError(f"ITU-R S.580-6 is for antennas of at least 50 wavelengths (this one: {r:.0f}); use ITU-R S.465-6")
        return Mask(name, [(max(1.0, 100 / r), 20, 29, 25), (20, 26.3, -3.5, 0), (26.3, 48, 32, 25), (48, 180.1, -10, 0)])
    if name.startswith("FCC 25.209"):
        t = 2.0 if "Ka" in name else 1.5
        end = [(9.2, 48, 32, 25), (48, 180.1, -10, 0)] if "other" in name else [(9.2, 19.1, 32, 25), (19.1, 180.1, 0, 0)]
        return Mask(name, [(t, 7, 29, 25), (7, 9.2, 8, 0)] + end)
    raise ShapeError(f"unknown mask '{name}' (use one of {STANDARD_MASKS})")


SIDELOBE_OPTIONS = ["off", "below coverage (dB)", "absolute (dBi)", "envelope A, B", "from file"] + STANDARD_MASKS


def load_mask(path: str) -> Mask:
    """Text / CSV file with columns theta (deg from the beam centre), limit (dBi)"""
    P = _read_columns(path)
    P = P[np.argsort(P[:, 0], kind="stable")]
    if len(P) < 2 or P[0, 0] < 0:
        raise ShapeError("the mask file needs at least 2 lines with theta (deg, not negative) and limit (dBi)")
    return Mask("mask file", points=P.tolist())


def _read_columns(path: str) -> np.ndarray:
    rows = []
    with open(path) as fh:
        for ln in fh:
            try:
                rows.append([float(v) for v in ln.replace(",", " ").replace(";", " ").split()[:2]])
            except ValueError:
                continue
    return np.array([r for r in rows if len(r) == 2]).reshape(-1, 2)


@dataclass
class Goal:
    kind: str
    region: Region
    level: Union[float, Callable] = 0.0          # dB; or f(tx, ty) -> dB
    relative: bool = False                       # 'max' only: level relative to the worst 'maximize' gain
    weight: float = 1.0
    name: str = ""

    def __post_init__(self):
        if self.kind not in GOAL_KINDS:
            raise ShapeError(f"unknown goal '{self.kind}' (use one of {GOAL_KINDS})")
        self.name = self.name or self.kind


# --------------------------------------------------------------------------- #
# problem
# --------------------------------------------------------------------------- #
@dataclass
class FeedSpec:
    freq_ghz: float
    swe: object = None                            # swe.SWE at this frequency, or None for the ideal feed of feed_kw
    z_pc: float = 0.0
    pol: str = "x"                                # polarisation of the feed and reference polarisation of co / cross-polar
    shift: tuple = (0.0, 0.0, 0.0)                # displacement of the feed from the focus (m), aim and tilt: see feed_position.py
    aim: str = AIMS[0]
    tilt_deg: tuple = (0.0, 0.0)
    feed_kw: dict = field(default_factory=dict)   # feed_type, taper_db, taper_angle_deg (po_reflector.ReflectorParams)

    def place(self, refl, extra=(0.0, 0.0, 0.0)) -> Feed:
        """The feed in front of refl; extra: further displacement (position error)"""
        return refl.feed(self.freq_ghz, self.swe, self.z_pc, self.pol, tuple(np.add(self.shift, extra)), self.aim, self.tilt_deg, **self.feed_kw)

    @property
    def position(self) -> FeedPosition:
        return FeedPosition(*self.shift, self.aim, *self.tilt_deg)

    def at(self, p: FeedPosition) -> "FeedSpec":
        import dataclasses
        return dataclasses.replace(self, shift=p.shift, aim=p.aim, tilt_deg=p.tilt)


@dataclass
class BuildErrors:
    """Simulated manufacturing errors that the design has to tolerate: n samples of smooth random surface errors (rms, correlation length;
    default 1/6 of the reflector) on every reflector together with feed displacements (standard deviation per axis)."""
    surface_rms_m: float = 0.0
    feed_error_m: float = 0.0
    corr_length_m: Optional[float] = None
    n: int = 20
    seed: int = 1

    def __post_init__(self):
        if self.surface_rms_m < 0 or self.feed_error_m < 0:
            raise ShapeError("build errors cannot be negative")

    def apply(self, refl, j):
        """(copy of refl with the surface errors of sample j, displacement of the feed)"""
        from shaped_reflector import RandomField
        rng = np.random.default_rng([self.seed, j])
        r = refl.copy()
        for _, s in r.surfaces():
            if self.surface_rms_m > 0:
                s.error = RandomField(self.surface_rms_m, self.corr_length_m or s.rim.size_x / 6, rng)
        return r, rng.normal(size=3) * self.feed_error_m


@dataclass
class ShapedProblem:
    refl: ShapedReflector                         # starting reflector (rim, base paraboloid, basis)
    feeds: List[FeedSpec]
    goals: List[Goal]
    min_curvature_lam: Optional[float] = 5.0      # smallest radius of curvature allowed (wavelengths): PO validity and tooling
    max_deviation_m: Optional[float] = None       # largest |z - paraboloid|
    optimize_rim: bool = False
    rim_harmonics: int = 4                        # Fourier harmonics of the rim that may change (area kept constant)
    rim_max_growth: float = 1.2                   # largest rim radius relative to the starting rim
    add_feed_field: bool = True
    step_lam_over_d: float = 0.40                 # far-field sampling in units of lambda / size
    margin_db: float = 0.15                       # limits are tightened by this inside the optimiser (soft penalties)
    errors: Optional[BuildErrors] = None          # all goals have to hold for the design and for every error sample (optimize_robust)
    correction: Optional[list] = None             # full-wave correction of the PO model per frequency, see refine_fullwave
    max_directions: int = 1500                    # per goal

    def __post_init__(self):
        if not self.feeds:
            raise ShapeError("at least one feed / frequency is needed")
        if not self.goals:
            raise ShapeError("at least one goal is needed")
        self.lam = min(C0 / (f.freq_ghz * 1e9) for f in self.feeds)

    def feed(self, i, refl=None) -> Feed:
        return self.feeds[i].place(refl or self.refl)

    def operator(self, i, refl, tx, ty, *grid, fixed_rim=True, feed=None):
        """PO operator at frequency i.  With a correction the field is  alpha PO(shape) + [full wave - alpha PO](reference shape); the complex
        factor alpha takes out the overall phase and amplitude difference, which would otherwise falsify the gradient."""
        fd = feed or self.feed(i)
        op = refl.operator(fd, tx, ty, *grid, fixed_rim=fixed_rim, add_feed_field=self.add_feed_field)
        if self.correction is not None:
            fw, ref, alpha, s = self.correction[i]                        # s: undisplaced feed of the reference
            a = ref.operator(s.place(ref), tx, ty, *grid,
                             add_feed_field=self.add_feed_field).forward(ref)
            b = fw(tx, ty)
            op.C = alpha * op.C
            op.f_co, op.f_cx = alpha * op.f_co + b[0] - alpha * a[0], alpha * op.f_cx + b[1] - alpha * a[1]
        return op

    def perturbations(self, i, refl, tx, ty, grid):
        """Change of the far field at frequency i caused by every error sample: (d co, d cx), shape (n + 1, directions); row 0 is the
        design itself.  It depends only weakly on the shape, so it is computed once for a reference shape."""
        f = self.feeds[i]
        g = tuple(int(np.ceil(1.3 * q)) for q in grid)
        kw = dict(fixed_rim=len(refl.surfaces()) > 1, add_feed_field=self.add_feed_field)

        def run(r, shift):
            fd = f.place(r, shift)
            return np.stack(r.operator(fd, tx, ty, *g, **kw).forward(r))
        a = run(refl, np.zeros(3))
        d = np.stack([np.zeros_like(a)] + [run(*self.errors.apply(refl, j)) - a for j in range(self.errors.n)], 1)
        return d[0], d[1]

    def with_errors(self, i, refl, tx, ty, grid, co, cx):
        """[(co, cx)] in dBi: of the design, and of every error sample if there are any"""
        if self.errors is None:
            return [(to_dbi(co), to_dbi(cx))]
        a, b = self.perturbations(i, refl, tx, ty, grid)
        return [(to_dbi(co + u), to_dbi(cx + v)) for u, v in zip(a, b)]

    def step_deg(self):
        return float(np.degrees(self.step_lam_over_d * self.lam / (2 * self.refl.rim.r_max)))

    def sample(self, refine=1.0):
        """[(tx, ty, level)] per goal"""
        out = []
        for g in self.goals:
            step = self.step_deg() / refine
            x, y = g.region.sample(step)
            while len(x) > self.max_directions * refine ** 2:
                step *= 1.15
                x, y = g.region.sample(step)
            lv = np.broadcast_to(np.asarray(g.level(x, y) if callable(g.level) else g.level, float), x.shape)
            out.append((x, y, lv))
        return out


# --------------------------------------------------------------------------- #
# metrics (hard worst case) - shared by PO and MoM
# --------------------------------------------------------------------------- #
def goal_metrics(goals, samples, gains) -> dict:
    """gains: per frequency a list over goals of (co_dbi, cx_dbi).  Worst values over directions and frequencies."""
    ref = None
    for i, g in enumerate(goals):
        if g.kind == "maximize":
            v = min(float(np.min(f[i][0] - samples[i][2])) for f in gains)
            ref = v if ref is None else min(ref, v)
    rows, penalty = [], 0.0
    for i, g in enumerate(goals):
        lv = samples[i][2]
        if g.kind == "maximize":
            rows.append(dict(name=g.name, kind=g.kind, value=min(float(np.min(f[i][0] - lv)) for f in gains), violation=0.0,
                             peak=max(float(np.max(f[i][0])) for f in gains)))
            continue
        if g.kind == "min":
            v = min(float(np.min(f[i][0] - lv)) for f in gains); val, viol = v, -v
        elif g.kind == "xpd":
            v = min(float(np.min(f[i][0] - f[i][1] - lv)) for f in gains)
            val, viol = min(float(np.min(f[i][0] - f[i][1])) for f in gains), -v
        else:
            off = ref if g.relative else 0.0
            viol = max(float(np.max(f[i][0] - lv)) for f in gains) - off
            val = viol if callable(g.level) else max(float(np.max(f[i][0])) for f in gains) - off
        rows.append(dict(name=g.name, kind=g.kind, value=val, violation=max(0.0, viol), mask=callable(g.level)))
        penalty += g.weight * max(0.0, viol)
    return dict(rows=rows, worst_gain=ref, penalty=penalty, merit=(ref or 0.0) - penalty, met=penalty < 0.1)


def metrics_text(m) -> str:
    out = []
    for r in m["rows"]:
        v, bad = r["value"], ("" if r["violation"] < 0.1 else f"  (violated by {r['violation']:.1f} dB)")
        out.append({"maximize": f"{r['name']}: worst {v:.2f}, peak {r.get('peak', 0):.2f} dBi", "min": f"{r['name']}: margin {v:+.2f} dB",
                    "max": f"{r['name']}: " + (f"{abs(v):.1f} dB {'above' if v > 0 else 'below'} the limit" if r.get("mask") else f"worst {v:.1f} dB"), "xpd": f"{r['name']}: worst {v:.1f} dB"}[r["kind"]] + bad)
    return "; ".join(out)


# --------------------------------------------------------------------------- #
# smooth objective
# --------------------------------------------------------------------------- #
DB = 10 / np.log(10)
TIE = 1e-5                                                       # costs 0.1 dB for an rms displacement of 5 wavelengths
_FLOOR = 10 ** (-40 / 10) * 2 * ZETA0 / (4 * np.pi)              # -40 dBi: keeps the dB derivative finite in pattern nulls


def _db(e):
    p = np.abs(e) ** 2 + _FLOOR
    return DB * np.log(4 * np.pi * p / (2 * ZETA0)), 2 * DB * e / p   # value and 2 dG/d(e*)


def _softmax(v, beta):
    m = np.max(v)
    e = np.exp(beta * (v - m))
    return m + np.log(np.mean(e)) / beta, e / e.sum()


class _Objective:
    def __init__(self, prob: ShapedProblem, refl: ShapedReflector, grid, T, y_scale, rim_nc):
        self.p, self.T, self.ys, self.rim_nc = prob, T, y_scale, rim_nc
        self._samples(prob.sample())
        self.template = refl.copy()
        self.rmax0 = prob.rim_max_growth * prob.refl.rim.r_max
        self.beta, self.mu = 1.0, 1.0
        self.ref = refl.copy()                                                 # shape at which the effect of build errors is computed
        self.box, self.y_tie = None, 0.0                                       # trust region (lower, upper) and centre of the tie-breaker
        self.set_grid(grid)

    def _samples(self, samples):
        self.samples = samples
        self.tx = np.concatenate([s[0] for s in samples]); self.ty = np.concatenate([s[1] for s in samples])
        self.cut = np.cumsum([0] + [len(s[0]) for s in samples])

    def exchange(self, y, n_add=40):
        """Add the worst directions of a twice as dense set to the constraints (semi-infinite programming by exchange).
        Returns the largest violation / shortfall found between the current directions (dB)."""
        p, r = self.p, self.refl(y).copy()
        S = p.sample(2.0)
        cut = np.cumsum([0] + [len(s[0]) for s in S])
        tx, ty = np.concatenate([s[0] for s in S]), np.concatenate([s[1] for s in S])
        G = []
        for i, op in enumerate(self.ops):
            G += p.with_errors(i, self.ref, tx, ty, self.grid, *p.operator(i, r, tx, ty, *self.grid, feed=op.feed).forward(r))
        self(y)
        ref = self.metrics()["worst_gain"] or 0.0
        new, worst = [], 0.0
        for i, g in enumerate(p.goals):
            x, yy, lv = S[i]
            a = slice(cut[i], cut[i + 1])
            v = np.max([{"maximize": ref - c[a] + lv, "min": lv - c[a], "max": c[a] - lv - (ref if g.relative else 0.0), "xpd": lv - c[a] + q[a]}[g.kind]
                        for c, q in G], axis=0)
            pick, gap = [], 0.6 * p.step_deg()
            for j in np.argsort(-v):
                if v[j] < 0.03 or len(pick) >= n_add:
                    break
                if all(np.hypot(x[j] - x[q], yy[j] - yy[q]) > gap for q in pick):
                    pick.append(j)
            worst = max(worst, float(v.max()))
            o = self.samples[i]
            new.append(tuple(np.concatenate([o[q], S[i][q][pick]]) for q in range(3)))
        self._samples(new)
        self.set_grid(self.grid)
        return worst

    def set_grid(self, grid):
        self.grid = grid
        fixed = self.rim_nc == 0
        self.ops = [self.p.operator(i, self.template, self.tx, self.ty, *grid, fixed_rim=fixed)
                    for i in range(len(self.p.feeds))]
        self.mech = None
        self.pert = None if self.p.errors is None else [self.p.perturbations(i, self.ref, self.tx, self.ty, grid) for i in range(len(self.ops))]

    def fields(self, r):
        """co, cx (rows, directions): one row per frequency and, with build errors, per error sample; self.row_op: operator of every row"""
        F = [op.forward(r) for op in self.ops]
        if self.pert is None:
            self.row_op = np.arange(len(F))
            return np.array([f[0] for f in F]), np.array([f[1] for f in F])
        self.row_op = np.repeat(np.arange(len(F)), len(self.pert[0][0]))
        return tuple(np.concatenate([f[j][None] + d[j] for f, d in zip(F, self.pert)]) for j in (0, 1))

    def mech_basis(self, r):
        """B, second derivatives and base Hessian at the points of the mechanical checks.  With a variable rim the points stay where they are during a
        stage (otherwise the gradient would have to include their motion) and are renewed by refresh()."""
        if self.mech is None:
            self.mech = r.mech_matrices()
        return self.mech

    def refresh(self, y):
        if self.rim_nc:
            self.mech = None
            self.mech_basis(self.refl(y))

    # ---- variables ----
    def refl(self, y) -> ShapedReflector:
        r = self.template
        nb = self.T.shape[1]
        r.coef = self.T @ y[:nb] * self.ys
        if self.rim_nc:
            r.rim.fourier = 0.05 * y[nb:]
        return r

    def __call__(self, y):
        p, r = self.p, self.refl(y)
        nb = self.T.shape[1]
        co, cx = self.fields(r)
        Gc, dGc = _db(co); Gx, dGx = _db(cx)
        lco, lcx = np.zeros_like(co), np.zeros_like(cx)
        L = 0.0
        seg = [slice(a, b) for a, b in zip(self.cut[:-1], self.cut[1:])]
        # worst coverage gain
        parts = [i for i, g in enumerate(p.goals) if g.kind == "maximize"]
        ref, dref = 0.0, None
        if parts:
            v = np.concatenate([(self.samples[i][2] - Gc[:, seg[i]]).ravel() for i in parts])
            s, w = _softmax(v, self.beta)
            ref, dref, o = -s, np.zeros_like(Gc), 0                              # d ref / d Gc
            for i in parts:
                n = Gc[:, seg[i]].size
                dref[:, seg[i]] = w[o:o + n].reshape(Gc[:, seg[i]].shape); o += n
        dLref, dLc, dLx = -1.0 if parts else 0.0, np.zeros_like(Gc), np.zeros_like(Gx)
        L -= ref
        for i, g in enumerate(p.goals):
            if g.kind == "maximize":
                continue
            lv, G, X = self.samples[i][2], Gc[:, seg[i]], Gx[:, seg[i]]
            rel = g.kind == "max" and g.relative and bool(parts)
            v = {"min": lv - G, "max": G - lv - (ref if rel else 0.0), "xpd": lv - G + X}[g.kind] + p.margin_db
            h = np.maximum(v, 0)                                              # mean + worst-case violation
            sm, w = _softmax(v, self.beta)
            hs = max(sm, 0.0)
            L += self.mu * g.weight * (np.mean(h ** 2) + 0.2 * hs ** 2)
            dv = self.mu * g.weight * (2 * h / h.size + 0.4 * hs * w)
            if g.kind == "max":
                dLc[:, seg[i]] += dv
                if rel:
                    dLref -= dv.sum()
            else:
                dLc[:, seg[i]] -= dv
                if g.kind == "xpd":
                    dLx[:, seg[i]] += dv
        if parts:
            dLc += dLref * dref
        lco, lcx = dLc * dGc, dLx * dGx
        gc, gr = np.zeros(p.refl.basis.n), np.zeros(self.rim_nc)
        for f, op in enumerate(self.ops):
            a, b = op.gradient(lco[self.row_op == f].sum(0), lcx[self.row_op == f].sum(0), self.rim_nc)
            gc += a
            if b is not None:
                gr += b
        Lm, gm, grm = self._mechanical(r)
        g = np.concatenate([self.T.T @ (gc + gm) * self.ys, 0.05 * (gr + grm)]) if self.rim_nc else self.T.T @ (gc + gm) * self.ys
        self.last = (Gc, Gx)
        yb = np.concatenate([(y - self.y_tie)[:nb], np.zeros(self.rim_nc)])                   # tie-breaker: stay near the base paraboloid
        return L + Lm + TIE * (yb @ yb), g + 2 * TIE * yb

    def _mechanical(self, r):
        """Penalties: curvature, deviation, rim extent."""
        p = self.p
        L, g, gr = 0.0, np.zeros(p.refl.basis.n), np.zeros(self.rim_nc)
        B0, B2, h0 = self.mech_basis(r) if (p.min_curvature_lam or p.max_deviation_m) else (None, None, None)
        n = 0 if B0 is None else len(B0)
        if p.min_curvature_lam:
            H = [h + b @ r.coef for h, b in zip(h0, B2)]
            fro = np.sqrt(H[0] ** 2 + 2 * H[1] ** 2 + H[2] ** 2)                  # >= largest principal curvature
            q = p.min_curvature_lam * p.lam
            h = np.maximum(fro * q - 1.0, 0)
            L += 10 * self.mu * (np.sum(h ** 2) / n + 0.1 * np.sum(h ** 4))
            d = 10 * self.mu * (2 * h / n + 0.4 * h ** 3) * q / fro
            g += B2[0].T @ (d * H[0]) + 2 * B2[1].T @ (d * H[1]) + B2[2].T @ (d * H[2])
        if p.max_deviation_m:
            dz = B0 @ r.coef
            h = np.maximum(np.abs(dz) - 0.98 * p.max_deviation_m, 0) / (0.02 * p.lam)
            L += self.mu * (np.sum(h ** 2) / n)
            g += B0.T @ (self.mu * 2 * h / n * np.sign(dz) / (0.02 * p.lam))
        if self.rim_nc:
            ph = np.linspace(0, 2 * np.pi, 181)[:-1]
            R = r.rim.radius(ph)
            h = np.maximum(R / self.rmax0 - 0.99, 0) / 0.01
            L += self.mu * np.mean(h ** 2)
            gr += (self.mu * 2 * h / len(ph) / (0.01 * self.rmax0)) @ r.rim.d_radius(ph, self.rim_nc)
        return L, g, gr

    def metrics(self):
        Gc, Gx = self.last
        return goal_metrics(self.p.goals, self.samples,
                            [[(Gc[f, a:b], Gx[f, a:b]) for a, b in zip(self.cut[:-1], self.cut[1:])] for f in range(len(Gc))])


# --------------------------------------------------------------------------- #
# minimax polishing (sequential linear programming)
# --------------------------------------------------------------------------- #
RHO = 5.0                                            # exact-penalty weight: dB of worst gain given up per dB of violation


def _slp_merit(obj: _Objective, y):
    """Exact minimax merit (worst gain - RHO * worst violation of every limit) and the data for the linear model."""
    p, r = obj.p, obj.refl(y)
    co, cx = obj.fields(r)
    (Gc, dc), (Gx, dx) = _db(co), _db(cx)
    obj.last = (Gc, Gx)
    seg = [slice(a, b) for a, b in zip(obj.cut[:-1], obj.cut[1:])]
    cov = [np.min(Gc[:, seg[i]] - obj.samples[i][2]) for i, g in enumerate(p.goals) if g.kind == "maximize"]
    ref = min(cov) if cov else 0.0
    viol = []
    for i, g in enumerate(p.goals):
        if g.kind == "maximize":
            continue
        lv, G, X = obj.samples[i][2], Gc[:, seg[i]], Gx[:, seg[i]]
        v = {"min": lv - G, "max": G - lv - (ref if g.relative and cov else 0.0), "xpd": lv - G + X}[g.kind] + p.margin_db
        viol.append((i, v))
    mech = _mech_rows(obj, r)
    m = ref - RHO * sum(p.goals[i].weight * max(0.0, float(v.max())) for i, v in viol) - 50.0 * sum(max(0.0, float(v.max())) for v, _ in mech)
    return m, dict(co=co, cx=cx, Gc=Gc, Gx=Gx, dc=dc, dx=dx, seg=seg, ref=ref, viol=viol, mech=mech, cov=bool(cov))


def _mech_rows(obj, r):
    """[(value, d value / d y)], every value has to be <= 0"""
    p, rows, nr = obj.p, [], obj.rim_nc
    B0, B2, h0 = obj.mech_basis(r) if (p.min_curvature_lam or p.max_deviation_m) else (None, None, None)
    pad = lambda J: np.hstack([J, np.zeros((len(J), nr))])
    if p.min_curvature_lam:
        q = p.min_curvature_lam * p.lam
        H = [h + b @ r.coef for h, b in zip(h0, B2)]
        fro = np.sqrt(H[0] ** 2 + 2 * H[1] ** 2 + H[2] ** 2)
        a = np.nonzero(fro * q > 0.6)[0]
        if len(a):
            J = sum(f * h[a, None] * b[a] for f, h, b in zip((1, 2, 1), H, B2)) * (q / fro[a])[:, None]
            rows.append((fro[a] * q - 1, pad(J @ obj.T * obj.ys)))
    if p.max_deviation_m:
        dz = B0 @ r.coef / p.max_deviation_m
        a = np.nonzero(np.abs(dz) > 0.7)[0]
        if len(a):
            rows.append((np.abs(dz[a]) - 1, pad(np.sign(dz[a])[:, None] * (B0[a] @ obj.T) * obj.ys / p.max_deviation_m)))
    if nr:
        ph = np.linspace(0, 2 * np.pi, 181)[:-1]
        R = r.rim.radius(ph) / obj.rmax0
        J = np.zeros((len(ph), obj.T.shape[1] + nr)); J[:, -nr:] = 0.05 * r.rim.d_radius(ph, nr) / obj.rmax0
        rows.append((R - 1, J))
    return rows


def _slp_step(obj: _Objective, q, y, delta):
    """Solve the linear program around the current point; returns (step, predicted merit) or None."""
    from scipy.optimize import linprog
    p, ngoal, ny = obj.p, len(q["viol"]), len(y)
    A, b = [], []                                                              # unknowns: d (ny), t, slack per goal, mechanical slack
    ncol = ny + 2 + ngoal
    jac = q["jac"]

    def add(J, rhs, t=0.0, islack=None):
        R = np.zeros((len(J), ncol)); R[:, :ny] = J; R[:, ny] = t
        if islack is not None:
            R[:, ny + 1 + islack] = -1.0
        A.append(R); b.append(rhs)
    near = (5.0, 7.0) if obj.pert is None else (2.5, 3.0)                       # directions this close to the limit enter the program (dB)
    for f in range(len(q["Gc"])):
        dG, dX = (np.real(np.conj(q[k][f])[:, None] * J) for k, J in zip(("dc", "dx"), jac[obj.row_op[f]]))
        for i, g in enumerate(p.goals):
            if g.kind == "maximize":
                sl = q["seg"][i]
                v = q["Gc"][f, sl] - obj.samples[i][2]
                a = np.nonzero(v < q["ref"] + near[0])[0]
                add(-dG[sl][a], v[a], 1.0)                                    # t <= v + J d
        for s, (i, v) in enumerate(q["viol"]):
            g, sl = p.goals[i], q["seg"][i]
            a = np.nonzero(v[f] > -near[1])[0]
            if not len(a):
                continue
            J = dG[sl][a] if g.kind == "max" else (-dG[sl][a] if g.kind == "min" else dX[sl][a] - dG[sl][a])
            rel = g.kind == "max" and g.relative and q["cov"]
            add(J, -v[f][a] - (q["ref"] if rel else 0.0), -1.0 if rel else 0.0, s)
    for v, J in q["mech"]:
        add(J, -v, 0.0, ngoal)
    c = np.zeros(ncol)
    c[ny] = -1.0 if q["cov"] else 0.0
    c[ny + 1:ny + 1 + ngoal] = [RHO * p.goals[i].weight for i, _ in q["viol"]]
    c[-1] = 50.0
    lo, hi = np.full(ny, -delta), np.full(ny, delta)
    if obj.box is not None:
        lo, hi = np.minimum(np.maximum(lo, obj.box[0] - y), 0), np.maximum(np.minimum(hi, obj.box[1] - y), 0)
    bounds = list(zip(lo, hi)) + [(None, None) if q["cov"] else (0, 0)] + [(0, None)] * (ngoal + 1)
    if not A:
        return None
    res = linprog(c, A_ub=np.vstack(A), b_ub=np.concatenate(b), bounds=bounds, method="highs")
    return None if res.x is None else (res.x[:ny], -res.fun)


def _polish(obj: _Objective, y, maxiter, tick, delta=0.3, tol=2e-3):
    """Trust-region sequential linear programming from y; tick(merit) is called for every design evaluated."""
    m, q = _slp_merit(obj, y)
    tick(y)
    small = 0
    for _ in range(maxiter):
        if "jac" not in q:
            q["jac"] = []
            for f, op in enumerate(obj.ops):
                Jc, Jx = op.jacobian(obj.T * obj.ys, obj.rim_nc)
                if obj.rim_nc:
                    Jc[:, -obj.rim_nc:] *= 0.05; Jx[:, -obj.rim_nc:] *= 0.05
                q["jac"].append((Jc, Jx))
        st = _slp_step(obj, q, y, delta)
        if st is None:
            break
        pred = st[1] - m
        if pred < tol:
            break
        m2, q2 = _slp_merit(obj, y + st[0])
        ratio = (m2 - m) / pred
        if m2 > m:
            small = small + 1 if m2 - m < tol * 2 else 0
            y, m, q = y + st[0], m2, q2
            tick(y)
        else:
            tick(None)
        delta = delta * (2.0 if ratio > 0.7 else (1.0 if ratio > 0.25 else 0.35))
        if delta < 1e-4 or small >= 4:
            break
    return y


# --------------------------------------------------------------------------- #
# geometrical-optics starting shapes
# --------------------------------------------------------------------------- #
def go_target(prob: ShapedProblem, rim: Rim, signs=(1, 1), scale=1.0):
    """(c, S): aperture position X -> beam direction c + S X (rad) that spreads the rays linearly over the 'maximize' region."""
    kinds = [g.kind for g in prob.goals]
    use = "maximize" if "maximize" in kinds else "min"
    pts = [s[:2] for g, s in zip(prob.goals, prob.sample()) if g.kind == use]
    if not pts:
        return np.zeros(2), np.zeros((2, 2))
    P = np.radians(np.stack([np.concatenate([q[0] for q in pts]), np.concatenate([q[1] for q in pts])], 1))
    c = 0.5 * (P.min(0) + P.max(0))
    C = np.cov((P - c).T) if len(P) > 2 else np.zeros((2, 2))
    ev, V = np.linalg.eigh(C)
    half = 2 * np.sqrt(np.maximum(ev, 0))                                  # half widths of the equivalent ellipse
    x, y, w = rim.grid(24, 72)
    dX, dY = x - rim.x0, y - rim.y0
    a = 2 * np.sqrt([np.sum(w * dX ** 2) / w.sum(), np.sum(w * dY ** 2) / w.sum()])   # aperture half widths
    bw = 0.5 * prob.lam / (2 * a.mean())                                 # beam that the aperture has anyway
    half = scale * np.sqrt(np.maximum(half ** 2 - bw ** 2, 0)) * np.asarray(signs, float)
    M = (V * half) @ V.T
    return c, 0.5 * (M / a[None, :] + (M / a[None, :]).T)


def go_start(prob: ShapedProblem, signs=(1, 1), scale=1.0) -> np.ndarray:
    """Coefficients of the shape whose reflected rays spread linearly over the 'maximize' region (the 'min' regions if there is
    none): aperture position (X, Y) -> direction centre + S (X, Y), S from the second moments of the region."""
    r = prob.refl
    if hasattr(r, "go_start"):
        return r.go_start(prob, signs, scale)
    c, S = go_target(prob, r.rim, signs, scale)
    x, y, w = r.rim.grid(24, 72)
    X = np.stack([x - r.rim.x0, y - r.rim.y0], 1)
    late = path_change(r, x, y, prob.feeds[0].shift)                       # a displaced feed: undo its phase error
    path = -(X @ c + 0.5 * np.einsum("ni,ij,nj->n", X, S, X)) + late - late.mean()   # required phase / k
    z = r.base(x, y)
    d = np.sqrt(x ** 2 + y ** 2 + (z - r.F) ** 2)
    dz = path / (1 - (z - r.F) / d)                                        # raising the surface by dz advances the phase by k dz (1 - rz)
    sw = np.sqrt(w)[:, None]
    return np.linalg.lstsq(r.basis.eval(x, y)[0] * sw, dz * sw[:, 0], rcond=1e-8)[0]


# --------------------------------------------------------------------------- #
# optimiser
# --------------------------------------------------------------------------- #
class _Stop(Exception):
    pass


@dataclass
class ShapedResult:
    refl: ShapedReflector
    start: ShapedReflector
    metrics: dict                    # optimised, checked on the refined grid / directions
    start_metrics: dict
    history: List[dict]
    grid: tuple
    n_eval: int
    n_var: int
    seconds: float
    start_name: str = ""
    stopped: bool = False
    info: dict = field(default_factory=dict)


def evaluate(prob: ShapedProblem, refl: ShapedReflector, refine=3.0, grid=None) -> dict:
    """Hard worst-case metrics of a reflector on a refined set of directions; `grid` None: converge the PO grid first."""
    S = prob.sample(refine)
    tx, ty = np.concatenate([s[0] for s in S]), np.concatenate([s[1] for s in S])
    cut = np.cumsum([0] + [len(s[0]) for s in S])
    gains, spill, grids = [], [], []
    for i in range(len(prob.feeds)):
        fd = prob.feed(i)
        g = grid or converged_grid(refl, fd, tx, ty, -55.0)
        op = prob.operator(i, refl, tx, ty, *g, feed=fd)
        for co, cx in prob.with_errors(i, refl, tx, ty, g, *op.forward(refl)):
            gains.append([(co[a:b], cx[a:b]) for a, b in zip(cut[:-1], cut[1:])])
        spill.append(op.intercepted_power()); grids.append(g)
        if spill[-1] > 1.02:
            raise ShapeError(f"unphysical result: the reflector intercepts {spill[-1]:.2f} times the feed power (feed too close to the surface)")
    m = goal_metrics(prob.goals, S, gains)
    m.update(spill_db=[-10 * np.log10(s) for s in spill], grid=grids, surfaces=[])
    for name, r in refl.surfaces():
        x, y, w = r.rim.grid(20, 90)
        d, shift = r.shaping(x, y, w)
        m["surfaces"].append(dict(name=name, shift_m=shift, shaping_pp_m=float(np.ptp(d)), min_curvature_radius_m=r.min_curvature_radius(),
                                  max_deviation_m=float(np.abs(r.deviation(*r.check_points(30, 100))).max())))
    m["min_curvature_radius_m"] = min(q["min_curvature_radius_m"] for q in m["surfaces"])
    m["max_deviation_m"] = max(q["max_deviation_m"] for q in m["surfaces"])
    m["shift_m"], m["shaping_pp_m"] = m["surfaces"][0]["shift_m"], m["surfaces"][0]["shaping_pp_m"]
    return m


def optimize_shape(prob: ShapedProblem, maxiter: int = 500, start: str = "auto", time_limit: Optional[float] = None,
                   progress: Optional[Callable[[str], None]] = None, stop: Optional[Callable[[], bool]] = None,
                   stages=((0.5, 0.05, 0.2), (1.0, 0.2, 0.2), (2.0, 0.8, 0.2), (4.0, 3.0, 0.2), (8.0, 12.0, 0.2)),
                   n_tracks: int = 2, polish_iter: int = 40, polish_rounds: int = 6, trust: Optional[float] = None) -> ShapedResult:
    """start      'auto' (geometrical-optics shapes and the paraboloid) or 'current' (the coefficients in prob.refl)
    maxiter    total quasi-Newton iterations of one track, divided over the stages (sharpness 1/dB, penalty weight, fraction)
    n_tracks   starting shapes followed through all stages; the worst one is dropped after each stage until this many are left
               (the problem has several local optima)
    polish_*   iterations per round and (at most) rounds of the minimax stage; every round adds the worst directions found in between
    trust      with start = 'current': every variable may change by at most this many units of lambda / 20 (rms displacement)"""
    from scipy.optimize import minimize
    say = progress or (lambda s: None)
    t0 = time.time()
    r0 = prob.refl.copy()
    rim_nc = 2 * prob.rim_harmonics if prob.optimize_rim else 0
    if rim_nc and prob.refl.basis.a < 0.999 * prob.rim_max_growth * r0.rim.r_max:
        raise ShapeError("the surface basis does not cover the largest rim: create the reflector with rim_growth = rim_max_growth")
    if rim_nc:
        f = np.zeros(rim_nc)
        if r0.rim.fourier is not None:
            f[:min(rim_nc, len(r0.rim.fourier))] = r0.rim.fourier[:rim_nc]
        r0.rim.fourier = f
    # variables: basis orthonormalised over the aperture; one unit = lambda / 20 rms displacement
    T, Tinv = r0.whitening()
    ys = prob.lam / 20
    y_of = lambda coef: np.concatenate([Tinv @ coef / ys, (r0.rim.fourier if rim_nc else np.zeros(0)) / 0.05])

    S = prob.sample()
    tx, ty = np.concatenate([s[0] for s in S]), np.concatenate([s[1] for s in S])

    def grid_for(refl, prev=None):
        g = prev
        for i in range(len(prob.feeds)):
            g = converged_grid(refl, prob.feed(i), tx, ty, -50.0, g)
        return g

    cand = {}
    if start == "current":
        cand["current shape"] = r0.coef
    else:
        cand["unshaped"] = np.zeros(r0.basis.n)
        for sg in ((1, 1), (-1, -1), (1, -1), (-1, 1)):
            c = go_start(prob, sg)
            if all(np.linalg.norm(c - q) > 1e-3 * prob.lam for q in cand.values()):
                cand["GO start " + "".join("+" if s > 0 else "-" for s in sg)] = c
    widest = max(cand, key=lambda n: np.linalg.norm(Tinv @ cand[n]))
    rg = r0.copy(); rg.coef = cand[widest]
    say("choosing the PO grid ...")
    grid = grid_for(rg)
    obj = _Objective(prob, r0, grid, T, ys, rim_nc)
    say(f"{T.shape[1]} surface + {rim_nc} rim variables, {len(tx)} directions x {len(prob.feeds)} frequencies, PO grid {' x '.join(map(str, grid))}")
    hist: List[dict] = []
    best = dict(merit=-np.inf, y=None)

    def fun(yv):
        if (stop is not None and stop()) or (time_limit is not None and time.time() - t0 > time_limit):
            raise _Stop
        L, g = obj(yv)
        m = obj.metrics()
        merit = m["merit"] - min(obj._mechanical(obj.template)[0] / obj.mu, 1e3)
        hist.append(dict(loss=L, merit=merit, worst_gain=m["worst_gain"], penalty=m["penalty"], stage=obj.stage))
        if merit > best["merit"]:
            best.update(merit=merit, y=yv.copy())
        if len(hist) % 10 == 0:
            say(f"eval {len(hist)} [{obj.stage}]: {metrics_text(m)}")
        return L, g

    stopped, others = False, []
    start_name = ""
    try:
        tracks = [(0.0, name, y_of(c)) for name, c in cand.items()]
        if trust is not None:
            y0 = tracks[0][2]
            obj.box, obj.y_tie = (y0 - trust, y0 + trust), y0
        for n, (beta, mu, frac) in enumerate(stages):                      # successive elimination of the starting shapes
            nxt = []
            for _, name, yv in tracks:
                obj.stage, obj.beta, obj.mu = f"{name}, stage {n + 1}/{len(stages)}", beta, mu
                g2 = grid_for(obj.refl(yv).copy(), obj.grid)
                if g2 != obj.grid:
                    say(f"PO grid refined to {' x '.join(map(str, g2))}")
                    obj.set_grid(g2)
                obj.refresh(yv)
                best.update(merit=-np.inf, y=yv)
                res = minimize(fun, yv, jac=True, method="L-BFGS-B", bounds=None if obj.box is None else list(zip(*obj.box)),
                               options=dict(maxiter=max(5, int(frac * maxiter)), maxcor=30, ftol=1e-8, gtol=1e-6))
                nxt.append((best["merit"], name, res.x if n < len(stages) - 1 else best["y"]))
            nxt.sort(key=lambda q: -q[0])
            tracks = nxt[:max(n_tracks, len(cand) - 1 - n)] if n < len(stages) - 1 else nxt
            say(f"stage {n + 1}: " + ", ".join(f"{q[1]} {q[0]:.2f}" for q in nxt) + " dB")
        m, start_name, yv = max(tracks, key=lambda q: q[0])
        if start != "current":                                                 # equally good designs: refine_fullwave picks the best one
            others = [(q[1], obj.refl(q[2]).copy()) for q in tracks if q[1] != start_name and q[0] > m - 0.4]
        best.update(merit=m, y=yv)

        def tick(yy):
            if (stop is not None and stop()) or (time_limit is not None and time.time() - t0 > time_limit):
                raise _Stop
            m = obj.metrics()
            hist.append(dict(loss=np.nan, merit=m["merit"], worst_gain=m["worst_gain"], penalty=m["penalty"], stage=obj.stage))
            if yy is not None:
                best.update(merit=m["merit"], y=yy.copy())
            if len(hist) % 5 == 0:
                say(f"eval {len(hist)} [{obj.stage}]: {metrics_text(m)}")
        for rnd in range(polish_rounds if polish_iter else 0):
            obj.stage = f"minimax {rnd + 1}"
            g2 = grid_for(obj.refl(yv).copy(), obj.grid)
            if g2 != obj.grid:
                obj.set_grid(g2)
            gap = obj.exchange(yv)
            say(f"minimax round {rnd + 1}: worst excess between the sampled directions {gap:.2f} dB")
            if rnd and gap < 0.05:
                break
            obj.refresh(yv)
            yv = _polish(obj, yv, polish_iter, tick)
    except _Stop:
        stopped = True
    if best["y"] is None:
        raise ShapeError("stopped before the first design was evaluated")
    final = obj.refl(best["y"]).copy()
    say("final check on a refined grid ...")
    r_start = prob.refl.copy()
    m1, m0 = evaluate(prob, final), evaluate(prob, r_start)
    info = dict(step=float(np.abs(best["y"] - y_of(cand["current shape"])).max())) if start == "current" else dict(alternatives=others)
    return ShapedResult(final, r_start, m1, m0, hist, obj.grid, len(hist), T.shape[1] + rim_nc, time.time() - t0, start_name, stopped, info)


def analyse_shape(prob: ShapedProblem, refl=None, progress=None) -> ShapedResult:
    """The goals of `prob` for a given shape (default: prob.refl), without optimisation, next to the same reflector with the horn at the focus.
    Everything that works on an optimised design (verify, refine, tolerances, sweep, export) also works on the result."""
    import dataclasses
    t0 = time.time()
    r = (refl or prob.refl).copy()
    if progress:
        progress("analysing the present shape ...")
    m = evaluate(prob, r)
    r0 = r.copy(); r0.feed_position = FeedPosition()
    ref = dataclasses.replace(prob, refl=r0, feeds=[f.at(FeedPosition()) for f in prob.feeds])
    m0 = evaluate(ref, r0) if prob.feeds[0].position.active else m
    return ShapedResult(r, r.copy(), m, m0, [], tuple(max(g[i] for g in m["grid"]) for i in range(len(m["grid"][0]))), 0, 0, time.time() - t0, "present shape",
                        info=dict(analysis=True))


def feed_text(prob: ShapedProblem, refl) -> str:
    """Where the horn stands, if not at the focus"""
    q = prob.feeds[0].position
    if not q.active:
        return ""
    fd = prob.feed(0, refl)
    P, z = np.round(fd.focus * 1e3, 1) + 0.0, np.round(fd.g.zf, 4) + 0.0
    return (f"\n{q.text()}: phase centre at ({P[0]:.1f}, {P[1]:.1f}, {P[2]:.1f}) mm from the vertex of the main reflector, axis along "
            f"({z[0]:.4f}, {z[1]:.4f}, {z[2]:.4f})")


def result_text(prob: ShapedProblem, res: ShapedResult) -> str:
    m = res.metrics
    lam = prob.lam
    only = "analysis" in res.info
    names = ("horn at the focus", "horn as placed   " if prob.feeds[0].position.active else "present shape    ") if only else ("start    ", "optimised")
    def lim(q):
        return f"  |  all limits met: {'yes' if q['met'] else 'no'}" if any(g.kind != "maximize" for g in prob.goals) else ""

    s = (("analysis of the present shape" + (", refined in full wave" if "fullwave" in res.info else ", no optimisation") if only else
          f"{res.n_var} variables, {res.n_eval} evaluations, {res.seconds:.0f} s{' (stopped)' if res.stopped else ''}, best start: {res.start_name}") + "\n"
         + (f"{names[0]}: {metrics_text(res.start_metrics)}\n" if not only or prob.feeds[0].position.active else "") +
         f"{names[1] if 'fullwave' not in res.info else 'PO only  '}: {metrics_text(m)}{lim(m)}\n"
         + (f"full wave before the refinement: {metrics_text(res.info['fullwave_before'])}\n"
            f"FULL WAVE: {metrics_text(res.info['fullwave'])}{lim(res.info['fullwave'])}  "
            f"({len(res.info['fullwave_rounds'])} MoM solutions per frequency)\n" if "fullwave" in res.info else "") +
         f"spillover {', '.join(f'{v:.2f}' for v in m['spill_db'])} dB")
    for q in m["surfaces"]:
        s += (f"\n{q['name']}: shifted {q['shift_m'] * 1e3:+.1f} mm along the axis, shaping {q['shaping_pp_m'] * 1e3:.1f} mm peak to peak "
              f"({q['shaping_pp_m'] / lam:.2f} lambda), smallest curvature radius {q['min_curvature_radius_m'] / lam:.1f} lambda")
    s += feed_text(prob, res.refl)
    if getattr(prob.refl, "warning", None) and prob.refl.warning(lam):
        s += "\nwarning: " + prob.refl.warning(lam)
    if len(m["surfaces"]) > 1 and "fullwave" not in res.info and any(not isinstance(g.region, Points) for g in prob.goals if g.kind == "maximize"):
        s += ("\nnote: for shaped beams of a Cassegrain PO can be off by about 2 dB in the coverage and 5 dB in the sidelobes; "
              "refine in full wave ('radial' surfaces)")
    if "robust" in res.info:
        for tag, t, a in zip(("before", "now   "), res.info["robust"], res.info["allowable"]):
            s += f"\n{tag}, with build errors: {tolerance_text(t)}\n        {a}"
    if "fullwave_errors" in res.info:
        s += f"\nfull wave, worst of the design and {prob.errors.n if prob.errors else ''} build-error samples: {metrics_text(res.info['fullwave_errors'])}"
    if not prob.feeds[0].position.on_axis and not only and prob.refl.basis.kind == "radial":
        s += "\nnote: a rotationally symmetric surface cannot correct for a horn beside the axis; use the 'poly' surface"
    from feed_position import position_warning
    if position_warning(res.refl, prob.feeds[0].position):
        s += "\nnote: " + position_warning(res.refl, prob.feeds[0].position)
    if prob.refl.feed_in_aperture():
        s += "\nnote: the feed stands in front of the aperture; enter its diameter as blockage, or use an offset to clear it"
    return s


# --------------------------------------------------------------------------- #
# full-wave verification
# --------------------------------------------------------------------------- #
def is_axisymmetric(refl: ShapedReflector) -> bool:
    r = refl.rim
    return (refl.basis.kind == "radial" and r.kind == "circle" and r.fourier is None and abs(r.x0) + abs(r.y0) < 1e-12)


def fullwave_size(prob: ShapedProblem, refl: ShapedReflector, freq_ghz: float, h_div: float = 7.0) -> dict:
    lam = C0 / (freq_ghz * 1e9)
    if all(is_axisymmetric(r) for _, r in refl.surfaces()):
        return dict(method="BoR", unknowns=int(sum(2 * 10 * r.rim.r_max / lam * 1.1 for _, r in refl.surfaces())), off_axis=not prob.feeds[0].position.on_axis)
    A = 0.0
    for _, r in refl.surfaces():
        x, y, w = r.rim.grid(20, 72)
        g, B = r.base_grad(x, y), r.basis.eval(x, y)
        A += np.sum(w * np.sqrt(1 + (g[0] + B[1] @ r.coef) ** 2 + (g[1] + B[2] @ r.coef) ** 2))
    n = int(1.5 * 2.4 * A / (lam / h_div) ** 2)
    from horn_adapter import mom_method_for
    return dict(method="RWG " + mom_method_for(n), unknowns=n)


def verify_fullwave(prob: ShapedProblem, refl: ShapedReflector, ifreq: int = 0, h_div: float = 7.0, seg_per_lambda: float = 10.0,
                    method: Optional[str] = None, progress=None) -> dict:
    """MoM of the reflector illuminated by the same feed.  Returns the field function, goal metrics by MoM and by PO at that
    frequency.  Axisymmetric designs use the BoR solver (large dishes in seconds to minutes); other shapes the 3D RWG solver:
    dense up to ~4500 unknowns (about 25 square wavelengths of surface), ACA / MLFMM beyond (slow)."""
    say = progress or (lambda s: None)
    t0 = time.time()
    fs = prob.feeds[ifreq]
    feed = prob.feed(ifreq)
    k = feed.k
    info = fullwave_size(prob, refl, fs.freq_ghz, h_div)
    if all(is_axisymmetric(r) for _, r in refl.surfaces()):
        from mom_bor import BorMoM
        from reflector_mom import arc_profile
        hub = getattr(refl, "hub_radius", 0.0)                                # opening in the main reflector of a Cassegrain
        body = BorMoM([arc_profile(None, hub if j == 0 else 0.0, r.rim.size_x / 2, 2 * np.pi / k / seg_per_lambda, lambda q, r=r: r.z(q, 0 * q))
                       for j, (_, r) in enumerate(refl.surfaces())], k)
        say(f"BoR MoM: {body.n_unk} unknowns")
        Ein = lambda P: feed.fields(P)[0]
        m_max = 1
        if fs.position.on_axis:
            body.solve(Ein, ms=(1, -1), progress=say)
        else:                                                                 # a horn beside the axis: more azimuthal orders
            m_max = max(1, body.orders(Ein))
            body.solve_orders(Ein, m_max, progress=say)
            info["orders"] = m_max
        info["unknowns"] = body.n_unk

        from scipy.interpolate import CubicSpline
        tab = {}

        def pattern(th, ph):                                  # few cuts of each azimuthal order, interpolated in theta
            step = 0.1 / (k * max(r.rim.r_max for _, r in refl.surfaces()))
            top = float(th.max()) + 4 * step
            if top / step > 0.7 * len(th):
                return body.far_field(th, ph)
            if "top" not in tab or tab["top"] < top:
                t = np.linspace(0, top, int(top / step) + 5)
                tab.update({m: CubicSpline(t, e) for m, e in body.far_field(np.maximum(t, 1e-9), 0 * t, split=True).items()}, top=top)
            E = sum(tab[m](th) * np.exp(1j * m * ph)[:, None] for m in body.sol)
            return E[:, 0], E[:, 1]

        def scat(d):
            th, ph = np.arccos(np.clip(d[:, 2], -1, 1)), np.arctan2(d[:, 1], d[:, 0])
            Et, Ep = pattern(th, ph)
            return (Et[:, None] * np.stack([np.cos(th) * np.cos(ph), np.cos(th) * np.sin(ph), -np.sin(th)], 1)
                    + Ep[:, None] * np.stack([-np.sin(ph), np.cos(ph), 0 * ph], 1))
    else:
        import mom_rwg as M
        from horn_adapter import mom_method_for
        hub = getattr(refl, "hub_radius", 0.0)
        parts, off = [r.mesh(2 * np.pi / k / h_div, hub if j == 0 else 0.0) for j, (_, r) in enumerate(refl.surfaces())], 0
        for i, (vv, tt) in enumerate(parts):
            parts[i] = (vv, tt + off); off += len(vv)
        mesh = M.Mesh(np.concatenate([q[0] for q in parts]), np.concatenate([q[1] for q in parts]))
        meth = method or mom_method_for(mesh.N)
        info.update(unknowns=mesh.N, method="RWG " + meth)
        say(f"RWG MoM ({meth}): {mesh.N} unknowns")
        V = M.excitation(mesh, lambda P: feed.fields(P)[0])
        if meth == "dense":
            I = np.linalg.solve(M.fill_Z(mesh, k, progress=progress), V)
        elif meth == "aca":
            from mom_aca import HMatrix
            H = HMatrix(mesh, k); H.build(progress=progress)
            I = H.solve(V, tol=1e-3, progress=progress)
        else:
            from mom_mlfmm import MLFMM
            H = MLFMM(mesh, k); H.build_near(progress=progress); H.build_patterns()
            I = H.solve(V, tol=1e-3, progress=progress)
        scat = lambda d: M.far_field(mesh, I, k, d)

    def field(tx, ty):
        d, eco, ecx = directions_xy(tx, ty, feed.pol)
        E = scat(d) + feed.far_field(d)
        return np.sum(E * eco, 1), np.sum(E * ecx, 1)
    field_dbi = lambda tx, ty: tuple(to_dbi(v).reshape(np.shape(tx)) for v in field(tx, ty))
    if info["method"] == "BoR":                                              # power of the whole sphere: check of the solution
        t = np.linspace(0, 180, max(1801, int(360 * refl.rim.r_max * k)))
        n = 4 if fs.position.on_axis else 2 * m_max + 8 + int(3 * k * np.hypot(*fs.shift[:2]))        # cuts that average the azimuthal orders exactly
        phi = [0.0, 0.5 * np.pi] if n == 4 else 2 * np.pi * np.arange(n) / n
        U = sum(np.abs(e) ** 2 for p in phi for e in field(t * np.cos(p), t * np.sin(p))) * 4 * np.pi / (2 * ZETA0) / len(phi)
        info["power"] = float(0.5 * np.sum(U * np.sin(np.radians(t))) * np.radians(t[1] - t[0]))

    S = prob.sample(1.5)
    grid = converged_grid(refl, feed, np.concatenate([s[0] for s in S]), np.concatenate([s[1] for s in S]), -55.0)
    po_field = lambda tx, ty: refl.operator(feed, tx, ty, *grid, add_feed_field=prob.add_feed_field).forward(refl)
    po_dbi = lambda tx, ty: tuple(to_dbi(v).reshape(np.shape(tx)) for v in
                                  refl.operator(feed, tx, ty, *grid, add_feed_field=prob.add_feed_field).forward(refl))
    mm = goal_metrics(prob.goals, S, [[field_dbi(s[0], s[1]) for s in S]])
    mp = goal_metrics(prob.goals, S, [[po_dbi(s[0], s[1]) for s in S]])
    return dict(field=field, po_field=po_field, field_dbi=field_dbi, po_dbi=po_dbi, mom=mm, po=mp, seconds=time.time() - t0, freq_ghz=fs.freq_ghz, **info)


def refine_fullwave(prob: ShapedProblem, res: ShapedResult, rounds: int = 8, trust: float = 1.0, progress=None, stop=None, **verify_kw):
    """Make the design meet its goals in FULL WAVE.  Solve the current shape with the MoM, add the difference full wave - PO of the far
    field to the PO model and re-optimise inside a trust region (the correction is only valid near the shape it was computed for); a step
    is accepted if the full-wave result improves, otherwise the region shrinks.  One MoM solution per frequency and round.
    Returns (ShapedResult, verification of it at the first frequency); info['fullwave'] holds the full-wave metrics."""
    import dataclasses
    say = progress or (lambda s: None)
    t0 = time.time()
    p = dataclasses.replace(prob, correction=None)
    S = p.sample(1.5)
    score = lambda m: (m["worst_gain"] or 0.0) - RHO * max(0.0, m["penalty"] - 0.05)

    def check(refl):
        v = [verify_fullwave(p, refl, i, progress=progress, **verify_kw) for i in range(len(p.feeds))]
        m = goal_metrics(p.goals, S, [[q["field_dbi"](s[0], s[1]) for s in S] for q in v])
        if p.errors is None:
            return v, m, m
        tx, ty = np.concatenate([s[0] for s in S]), np.concatenate([s[1] for s in S])
        cut, gains = np.cumsum([0] + [len(s[0]) for s in S]), []
        for i, q in enumerate(v):
            grid = converged_grid(refl, p.feed(i), tx, ty, -50.0)
            for co, cx in p.with_errors(i, refl, tx, ty, grid, *q["field"](tx, ty)):
                gains.append([(co[a:b], cx[a:b]) for a, b in zip(cut[:-1], cut[1:])])
        return v, goal_metrics(p.goals, S, gains), m
    def correction(refl, v):
        out = []
        for i, w in enumerate(v):
            x, y = (np.concatenate([s[j] for s, g in zip(S, p.goals) if g.kind != "max"] or [s[j] for s in S]) for j in (0, 1))
            a, b = w["po_field"](x, y)[0], w["field"](x, y)[0]
            out.append((w["field"], refl, np.vdot(a, b) / np.vdot(a, a), p.feeds[i]))
        return out
    cur = res.refl
    v, m, nom = check(cur)
    for name, r in res.info.get("alternatives", []):                          # designs that PO rates (nearly) the same
        if stop is not None and stop():
            break
        same = [np.ptp((a.deviation(*a.check_points(12, 24)) - b.deviation(*a.check_points(12, 24)))) < 0.01 * p.lam
                for (_, a), (_, b) in zip(r.surfaces(), cur.surfaces())]
        if all(same):
            continue
        w = check(r)
        say(f"full wave, design from '{name}': {metrics_text(w[1])}")
        if score(w[1]) > score(m) + 0.02:
            cur, (v, m, nom) = r, w
    first, n_eval, history = nom, res.n_eval, list(res.history)
    log = [dict(worst_gain=m["worst_gain"], penalty=m["penalty"], accepted=True)]
    say(f"full wave, before: {metrics_text(m)}")
    small = 0
    for n in range(rounds):
        if (stop is not None and stop()) or trust < 0.04 or small >= 2:
            break
        q = dataclasses.replace(p, refl=cur.copy(), correction=correction(cur, v))
        out = optimize_shape(q, start="current", stages=(), polish_iter=25, polish_rounds=2, trust=trust, progress=progress, stop=stop)
        n_eval, history = n_eval + out.n_eval, history + out.history
        predicted = score(out.metrics) - score(m)
        v2, m2, nom2 = check(out.refl)
        gain = score(m2) - score(m)
        ok = gain > 0
        log.append(dict(worst_gain=m2["worst_gain"], penalty=m2["penalty"], accepted=ok))
        say(f"full wave, round {n + 1} (trust {trust:.2f}): {metrics_text(m2)}  {'accepted' if ok else 'rejected'}")
        small = small + 1 if ok and gain < 0.03 else 0
        if ok:
            cur, v, m, nom = out.refl, v2, m2, nom2
        trust = min(trust, 1.5 * out.info["step"])
        trust *= 2.0 if gain > 0.6 * predicted else (1.0 if gain > 0.25 * predicted else 0.35)
    final = dataclasses.replace(res, refl=cur, metrics=evaluate(dataclasses.replace(p, errors=None), cur), history=history, n_eval=n_eval, seconds=res.seconds + time.time() - t0)
    final.info = dict(res.info, fullwave=nom, fullwave_before=first, fullwave_rounds=log, correction=correction(cur, v))
    if p.errors is not None:
        final.info["fullwave_errors"] = m
    return final, v[0]


# --------------------------------------------------------------------------- #
# beam summary, tolerances, band sweep
# --------------------------------------------------------------------------- #
def common_position(feeds: List[FeedSpec]) -> List[FeedSpec]:
    """The horn stands in one place for all frequencies: put its mean phase centre at the focus."""
    z = float(np.mean([f.z_pc for f in feeds]))
    for f in feeds:
        f.z_pc = z
    return feeds


def beam_summary(prob: ShapedProblem, refl, ifreq: int = 0) -> dict:
    """Peak gain and direction, aperture efficiency, half-power beamwidths and first sidelobes of the cuts through the peak."""
    import po_reflector as po
    lam = C0 / (prob.feeds[ifreq].freq_ghz * 1e9)
    bw = np.degrees(lam / (2 * refl.rim.r_max))
    S = [s for s, g in zip(prob.sample(), prob.goals) if g.kind != "max"] or prob.sample()
    x, y = np.concatenate([s[0] for s in S]), np.concatenate([s[1] for s in S])
    fd = prob.feed(ifreq)
    half = 0.6 * max(np.ptp(x), np.ptp(y)) + 6 * bw + float(np.hypot(*predicted_turn(refl, prob.feeds[ifreq].shift)))   # a displaced beam may lie outside
    c = np.array([0.5 * (x.min() + x.max()), 0.5 * (y.min() + y.max())])
    ext = (c[0] + half * np.array([-1, 1, 0, 0, 0]), c[1] + half * np.array([0, 0, -1, 1, 0]))
    grid = converged_grid(refl, fd, *ext, -45.0)
    co = lambda tx, ty: to_dbi(prob.operator(ifreq, refl, tx, ty, *grid, feed=fd).forward(refl)[0])
    t = np.linspace(-half, half, int(max(41, 2 * np.ceil(half / (0.4 * bw)) + 1)))
    X, Y = (c[i] + q.ravel() for i, q in enumerate(np.meshgrid(t, t)))
    step = t[1] - t[0]
    for _ in range(4):                                                      # refine the position of the peak
        G = co(X, Y); i = int(np.argmax(G)); p = (X[i], Y[i])
        q = np.linspace(-step, step, 7); step /= 3
        X, Y = (p[j] + v.ravel() for j, v in enumerate(np.meshgrid(q, q)))
    t = np.linspace(-half, half, 601)
    cuts = [co(p[0] + t, p[1] + 0 * t), co(p[0] + 0 * t, p[1] + t)]
    gain = float(max(q.max() for q in cuts))
    k = [int(np.argmax(np.where(np.abs(t) < 0.3 * bw, q, -999))) for q in cuts]
    sll = [po._first_sll(q, j) for q, j in zip(cuts, k)]
    if len(x) > 1:
        sll = []                                                        # the ripple of a shaped beam is not a sidelobe
    return dict(freq_ghz=prob.feeds[ifreq].freq_ghz, pol=prob.feeds[ifreq].pol, gain_dbi=gain, peak=p, efficiency=10 ** (gain / 10) / (4 * np.pi * refl.rim.area / lam ** 2),
                hpbw_deg=[po._hpbw(t, q, j) for q, j in zip(cuts, k)], sll_db=max([s for s in sll if s is not None], default=None))


def beam_text(b: dict) -> str:
    h = ["?" if v is None else f"{v:.2f}" for v in b["hpbw_deg"]]
    return (f"{b['freq_ghz']:.2f} GHz, {b['pol']} polarisation: peak {b['gain_dbi']:.2f} dBi at ({b['peak'][0]:.2f}, {b['peak'][1]:.2f}) deg, aperture efficiency "
            f"{b['efficiency'] * 100:.1f} %, half-power width x / y {h[0]} / {h[1]} deg"
            + (f", first sidelobe {b['sll_db']:.1f} dB" if b["sll_db"] is not None else ""))


def tolerance_analysis(prob: ShapedProblem, refl, surface_rms_m: float = 0.0, corr_length_m: Optional[float] = None, feed_error_m: float = 0.0,
                       n: int = 25, seed: int = 0, progress=None, stop=None) -> dict:
    """Monte Carlo over manufacturing errors: smooth random surface errors (independent on every reflector, rms and correlation length;
    default 1/6 of the size) and feed displacements (standard deviation per axis).  Worst-case metrics of every sample.  For a design from
    refine_fullwave pass dataclasses.replace(prob, correction=res.info['correction'])."""
    import dataclasses
    say = progress or (lambda s: None)
    err = BuildErrors(surface_rms_m, feed_error_m, corr_length_m, n, seed)
    p = dataclasses.replace(prob, errors=None)
    nom = evaluate(p, refl, 1.5)
    grid = tuple(int(np.ceil(1.3 * max(g[i] for g in nom["grid"]))) for i in range(len(nom["grid"][0])))
    rows = []
    for j in range(n):
        if stop is not None and stop():
            break
        r, d = err.apply(refl, j)
        q = dataclasses.replace(p, refl=r, feeds=[dataclasses.replace(f, shift=tuple(np.add(f.shift, d))) for f in p.feeds])
        m = evaluate(q, r, 1.5, grid)
        rows.append((m["worst_gain"] if m["worst_gain"] is not None else 0.0, m["penalty"]))
        say(f"tolerance sample {j + 1}/{n}")
    if not rows:
        raise ShapeError("stopped before the first tolerance sample")
    R = np.array(rows)
    ruze = [10 * np.log10(np.exp(-(4 * np.pi * surface_rms_m / (C0 / (f.freq_ghz * 1e9))) ** 2 * len(refl.surfaces()))) for f in p.feeds]
    return dict(nominal=nom, worst_gain=R[:, 0], penalty=R[:, 1], surface_rms_m=surface_rms_m, feed_error_m=feed_error_m, ruze_db=min(ruze))


def allowable_errors(prob: ShapedProblem, refl, errors: BuildErrors, n: int = 40, share: float = 0.9, slack_db: float = 0.25) -> Optional[float]:
    """Largest factor by which the build errors may be scaled so that `share` of the antennas still meet every limit within slack_db
    (the change of the far field is proportional to small errors).  None if the problem has no limits; 0 if the design itself fails."""
    import dataclasses
    if all(g.kind == "maximize" for g in prob.goals):
        return None
    p = dataclasses.replace(prob, errors=dataclasses.replace(errors, n=n, seed=errors.seed + 1000))
    S = p.sample(1.5)
    tx, ty = np.concatenate([s[0] for s in S]), np.concatenate([s[1] for s in S])
    cut = np.cumsum([0] + [len(s[0]) for s in S])
    F = []
    for i in range(len(p.feeds)):
        fd = p.feed(i)
        grid = converged_grid(refl, fd, tx, ty, -50.0)
        F.append((p.operator(i, refl, tx, ty, *grid, feed=fd).forward(refl), p.perturbations(i, refl, tx, ty, grid)))

    def passed(scale):
        ok = 0
        for j in range(1, n + 1):
            G = [(to_dbi(f[0] + scale * d[0][j]), to_dbi(f[1] + scale * d[1][j])) for f, d in F]
            m = goal_metrics(p.goals, S, [[(c[a:b], x[a:b]) for a, b in zip(cut[:-1], cut[1:])] for c, x in G])
            ok += max(r["violation"] for r in m["rows"]) <= slack_db
        return ok / n
    if passed(0.0) < share:
        return 0.0
    lo, hi = 0.0, 0.25
    while passed(hi) >= share and hi < 16:
        lo, hi = hi, 2 * hi
    for _ in range(7):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if passed(mid) >= share else (lo, mid)
    return lo


def allowable_text(scale: Optional[float], e: BuildErrors) -> str:
    if scale is None:
        return "no limits to check"
    if scale == 0:
        return "the design exceeds a limit even without errors"
    return (f"90 % of the antennas meet all limits with errors up to {scale * e.surface_rms_m * 1e3:.2f} mm surface rms and "
            f"{scale * e.feed_error_m * 1e3:.2f} mm feed position" + ("" if scale < 16 else " or more"))


def optimize_robust(prob: ShapedProblem, res: ShapedResult, errors: BuildErrors, rounds: int = 3, maxiter: int = 150, n_check: int = 40,
                    progress=None, stop=None) -> ShapedResult:
    """Re-optimise a finished design so that the goals hold WITH build errors: the worst coverage gain and every limit are taken over the
    design and `errors.n` simulated antennas at the same time.  If that is impossible (the errors alone fill the sidelobes) it is
    repeated for half the errors, so the result always meets the limits when it is built perfectly.  The benefit is judged with n_check other random samples; the better of the
    two designs is returned, info['robust'] = (tolerance analysis before, after)."""
    import dataclasses
    say = progress or (lambda s: None)
    t0 = time.time()
    base = dataclasses.replace(prob, errors=None, correction=prob.correction or res.info.get("correction"))

    def check(refl):
        return tolerance_analysis(base, refl, errors.surface_rms_m, errors.corr_length_m, errors.feed_error_m, n_check, errors.seed + 1000,
                                  progress, stop)
    score = lambda t: float(np.percentile(t["worst_gain"], 10) - RHO * np.percentile(t["penalty"], 90))
    if errors.surface_rms_m + errors.feed_error_m <= 0:
        raise ShapeError("build errors: enter a surface rms error and / or a feed position error")
    say("build errors: checking the present design ...")
    first = check(res.refl)
    best, cur, n_eval, history = (score(first), res.refl, first), res.refl, res.n_eval, list(res.history)
    size, nominal_ok = 1.15, max(0.25, first["nominal"]["penalty"] + 0.05)                       # 15 % reserve: only a few samples are optimised
    for n in range(rounds):
        if stop is not None and stop():
            break
        e = dataclasses.replace(errors, surface_rms_m=size * errors.surface_rms_m, feed_error_m=size * errors.feed_error_m)
        q = dataclasses.replace(base, refl=cur.copy(), errors=e)
        out = optimize_shape(q, maxiter, start="current", stages=((4.0, 3.0, 0.4), (8.0, 12.0, 0.4)), polish_iter=20, polish_rounds=3,
                             trust=1.0 if base.correction is not None else None, progress=progress, stop=stop)
        cur, n_eval, history = out.refl, n_eval + out.n_eval, history + out.history
        t = check(cur)
        say(f"build errors, round {n + 1}: " + tolerance_text(t))
        if t["nominal"]["penalty"] > nominal_ok:
            size, cur = 0.5 * size, best[1]
            say(f"build errors: too large for the limits, trying again for {size:.2f} times these errors")
        elif score(t) > best[0] + 0.05:
            done = score(t) < best[0] + 1.0
            best = (score(t), cur, t)
            if done:                                                          # little left to gain
                break
        else:
            break
    final = dataclasses.replace(res, refl=best[1], metrics=evaluate(dataclasses.replace(base, correction=None), best[1]), history=history, n_eval=n_eval,
                                seconds=res.seconds + time.time() - t0)
    final.info = {k: v for k, v in res.info.items() if not k.startswith("fullwave") and k != "correction"} if best[1] is not res.refl else dict(res.info)
    final.info.pop("alternatives", None)                                       # they were not made robust
    final.info["robust"] = (first, best[2])
    say("build errors: largest errors that the designs tolerate ...")
    final.info["allowable"] = tuple(allowable_text(allowable_errors(base, r, errors, n_check), errors) for r in (res.refl, best[1]))
    return final


def tolerance_text(t: dict) -> str:
    g, v, g0, v0 = t["worst_gain"], t["penalty"], t["nominal"]["worst_gain"], t["nominal"]["penalty"]
    q = lambda a, p: float(np.percentile(a, p))
    return (f"({len(g)} samples, surface rms {t['surface_rms_m'] * 1e3:.2f} mm, feed position {t['feed_error_m'] * 1e3:.2f} mm): worst gain "
            f"{g0:.2f} dBi nominal, {q(g, 50):.2f} median, {q(g, 5):.2f} dBi in the worst 5 %; limits exceeded by {v0:.1f} dB nominal, "
            f"{q(v, 50):.1f} median, {q(v, 95):.1f} dB in the worst 5 %")


def band_sweep(prob: ShapedProblem, refl, feeds: List[FeedSpec], progress=None, stop=None, fullwave: bool = False) -> List[dict]:
    """Goal metrics of a finished design at other frequencies: one entry per feed (its SWE has to be computed at that frequency).
    fullwave: MoM instead of PO (one solution per frequency)."""
    import dataclasses
    out = []
    for f in feeds:
        if stop is not None and stop():
            break
        if progress:
            progress(f"band sweep: {f.freq_ghz:.2f} GHz")
        q = dataclasses.replace(prob, feeds=[f.at(prob.feeds[0].position)], correction=None, errors=None)   # the horn does not move
        m = verify_fullwave(q, refl)["mom"] if fullwave else evaluate(q, refl, 1.5)
        out.append(dict(freq_ghz=f.freq_ghz, pol=f.pol, worst_gain=m["worst_gain"], penalty=m["penalty"], rows=m["rows"],
                        method="full wave" if fullwave else "PO"))
    return out


def plot_sweep(fig, prob: ShapedProblem, sweep: List[dict], fullwave: Optional[List[dict]] = None) -> None:
    fig.clear()
    names = [r["name"] for r in sweep[0]["rows"]]
    f = [s["freq_ghz"] for s in sweep]
    for i, n in enumerate(names):
        a = fig.add_subplot(len(names), 1, i + 1)
        a.plot(f, [s["rows"][i]["value"] for s in sweep], "o-", ms=4, color="#1f6f8b", label=sweep[0]["method"])
        if fullwave:
            a.plot([s["freq_ghz"] for s in fullwave], [s["rows"][i]["value"] for s in fullwave], "s--", ms=4, color="k", label="full wave")
            a.legend(fontsize=7)
        g = prob.goals[i]
        if g.kind != "maximize":
            a.axhline(0.0 if g.kind == "min" or callable(g.level) else g.level, color="#d1495b", ls="--", lw=1)
        for q in prob.feeds:
            a.axvline(q.freq_ghz, color="0.7", ls=":", lw=1)
        a.set_ylabel(f"{n}: worst\n({'dBi' if g.kind == 'maximize' else 'dB'})"); a.grid(True, alpha=0.4)
    a.set_xlabel("frequency (GHz)   (dotted: frequencies used in the optimisation, dashed: limit)")
    fig.tight_layout()


# --------------------------------------------------------------------------- #
# plots
# --------------------------------------------------------------------------- #
def plot_result(fig, prob: ShapedProblem, res: ShapedResult, ver: Optional[dict] = None, ifreq: int = 0, n: int = 81) -> None:
    """Gain contours with the goal region, surface deviation inside the rim, principal cuts and the convergence history."""
    fig.clear()
    surf = res.refl.surfaces()
    nc = 2 if len(surf) == 1 else 3
    ax = [fig.add_subplot(2, nc, i) for i in range(1, 2 * nc + 1)]
    main = [i for i, g in enumerate(prob.goals) if g.kind in ("maximize", "min")]
    S = prob.sample()
    cx = np.concatenate([S[i][0] for i in (main or range(len(S)))]); cy = np.concatenate([S[i][1] for i in (main or range(len(S)))])
    x0, y0 = 0.5 * (cx.min() + cx.max()), 0.5 * (cy.min() + cy.max())
    half = 1.35 * max(np.ptp(cx) / 2, np.ptp(cy) / 2) + 2.5 * np.degrees(prob.lam / prob.refl.rim.size_x)
    only, pos = "analysis" in res.info, prob.feeds[ifreq].position
    if only:                                                                # the beam of a displaced horn may lie outside the coverage
        half += float(np.abs(predicted_turn(res.refl, pos.shift)).max())
    X, Y = np.meshgrid(np.linspace(x0 - half, x0 + half, n), np.linspace(y0 - half, y0 + half, n))
    feed = prob.feed(ifreq)
    corner = (np.array([X.min(), X.max(), X.min(), X.max(), x0]), np.array([Y.min(), Y.min(), Y.max(), Y.max(), y0]))
    grid = converged_grid(res.refl, feed, *corner, -45.0, res.grid)
    pat = lambda r, tx, ty, fd=feed: tuple(to_dbi(v).reshape(np.shape(tx)) for v in
                                           r.operator(fd, tx, ty, *grid, add_feed_field=prob.add_feed_field).forward(r))
    feed0 = prob.feeds[ifreq].at(FeedPosition()).place(res.start) if only else feed        # comparison: horn at the focus / shape before
    fw = ver is not None and abs(ver["freq_ghz"] - prob.feeds[ifreq].freq_ghz) < 1e-9
    G = ver["field_dbi"](X, Y)[0] if fw else pat(res.refl, X, Y)[0]
    top = float(G.max())
    wg = (ver["mom"] if fw else res.metrics)["worst_gain"]
    lv = sorted({round(top - d, 1) for d in (1, 3, 6, 10, 15, 20, 25, 30)})
    a = ax[0]
    im = a.contourf(X, Y, np.maximum(G, top - 35), levels=np.linspace(top - 35, top, 29), cmap="Blues")
    c = a.contour(X, Y, G, levels=lv, colors="#334", linewidths=0.6)
    a.clabel(c, fontsize=6, fmt="%.0f")
    fig.colorbar(im, ax=a, label="co-polar gain (dBi)", format="%.0f")
    for i in main:
        reg = prob.goals[i].region
        if isinstance(reg, Polygon):
            V = np.vstack([reg.vertices, reg.vertices[0]]); a.plot(V[:, 0], V[:, 1], color="#d1495b", lw=1.8)
        elif isinstance(reg, Ellipse):
            t = np.linspace(0, 2 * np.pi, 121); co, si = np.cos(np.radians(reg.tilt_deg)), np.sin(np.radians(reg.tilt_deg))
            u, v = reg.a * np.cos(t), reg.b * np.sin(t)
            a.plot(reg.xc + co * u - si * v, reg.yc + si * u + co * v, color="#d1495b", lw=1.8)
        else:
            a.plot(S[i][0], S[i][1], ".", color="#d1495b", ms=4)
    a.set_aspect("equal"); a.set_xlabel("theta cos phi (deg)"); a.set_ylabel("theta sin phi (deg)")
    a.set_title(("Full wave, " if fw else "Beam, " if only else "Optimised beam, ") + f"{prob.feeds[ifreq].freq_ghz:.2f} GHz" + (f" (worst {wg:.1f} dBi)" if wg is not None else ""), fontsize=9)

    for a, (name, r), (_, r_st) in zip(ax[1:], surf, res.start.surfaces()):
        ph = np.linspace(0, 2 * np.pi, 181); rr = np.linspace(0, 1, 50)
        R = r.rim.radius(ph)
        XX, YY = r.rim.x0 + np.outer(rr, R * np.cos(ph)), r.rim.y0 + np.outer(rr, R * np.sin(ph))
        D, shift = r.shaping(XX, YY, np.outer(rr, R ** 2) + 1e-12)
        D = D.reshape(XX.shape) * 1e3
        m = float(np.abs(D).max())
        same = m < 1e-3
        m = 1.0 if same else m
        im = a.pcolormesh(XX * 100, YY * 100, D, cmap="RdBu_r", vmin=-m, vmax=m, shading="gouraud")
        fig.colorbar(im, ax=a, label="shaping (mm)")
        xo, yo = r.rim.outline(); a.plot(xo * 100, yo * 100, "k", lw=1.2, label="optimised rim" if prob.optimize_rim else "rim")
        if prob.optimize_rim:
            xo, yo = r_st.rim.outline(); a.plot(xo * 100, yo * 100, "k--", lw=0.8, label="starting rim")
        if nc == 2:
            a.plot([pos.x * 100], [pos.y * 100], "g^", ms=5, label="feed")
            a.legend(fontsize=6, loc="best")
        a.set_aspect("equal"); a.set_xlabel("x (cm)"); a.set_ylabel("y (cm)")
        a.set_title("Change from the paraboloid" + f" (rigid shift {shift * 1e3:+.1f} mm removed)" if nc == 2 else
                    name[0].upper() + name[1:] + (": not changed" if same else f": change\n(rigid shift {shift * 1e3:+.1f} mm removed)"), fontsize=9)

    a = ax[nc]
    t = np.linspace(-half, half, 241)
    for lab, tx, ty, col in (("x cut", x0 + t, y0 + 0 * t, "#1f6f8b"), ("y cut", x0 + 0 * t, y0 + t, "#e07a1f")):
        g, x_ = pat(res.refl, tx, ty)
        first = lab == "x cut"
        a.plot(t, g, color=col, label=lab + (" (PO)" if ver is not None else "")); a.plot(t, x_, color=col, lw=0.8, ls=":", label="cross-polar" if first else None)
        if not only or pos.active:
            a.plot(t, pat(res.start, tx, ty, feed0)[0], color=col, lw=0.8, alpha=0.45, label=("horn at the focus" if only else "before shaping") if first else None)
        if ver is not None:
            a.plot(t, ver["field_dbi"](tx, ty)[0], color="k", lw=1, ls="--", label="full wave" if lab == "x cut" else None)
    for i, g in enumerate(prob.goals):
        if g.kind == "max" and isinstance(g.region, Outside):
            for tx, ty in ((x0 + t, y0 + 0 * t), (x0 + 0 * t, y0 + t)):
                lv = g.level(tx, ty) if callable(g.level) else np.full(t.shape, float(g.level))
                lv = np.where(g.region.contains(tx, ty) & (lv < NO_LIMIT - 1), lv + ((wg or 0.0) if g.relative else 0.0), np.nan)
                a.plot(t, lv, color="#d1495b", lw=1, ls="--", label="sidelobe limit" if ty[0] == ty[-1] else None)
    a.set_ylim(top - 50, max(float(a.get_ylim()[1]), top) + 6); a.grid(True, alpha=0.4); a.legend(fontsize=6, ncol=3, loc="upper center"); a.set_xlabel("offset from the beam centre (deg)")
    a.set_ylabel("gain (dBi)"); a.set_title("Cuts through the beam centre", fontsize=9)

    if nc == 3:
        res.refl.plot_section(ax[4], res.start)
    a = ax[-1]
    if not res.history:
        from feed_position import draw_section
        draw_section(a, res.refl, prob.feeds[ifreq], pos)
        fig.tight_layout()
        return
    h = [q["merit"] for q in res.history]
    a.plot(np.arange(1, len(h) + 1), h, color="#1f6f8b", lw=1)
    a.set_ylim(np.percentile(h, 15) - 1, max(h) + 1); a.grid(True, alpha=0.4)
    a.set_xlabel("evaluation"); a.set_ylabel("worst gain - violations (dB)"); a.set_title("Optimisation history", fontsize=9)
    fig.tight_layout()


# --------------------------------------------------------------------------- #
# plain inputs -> problem (GUI and command line)
# --------------------------------------------------------------------------- #
BEAMS = ["pencil", "ellipse", "polygon"]


def parse_points(text: str) -> np.ndarray:
    """'x1,y1; x2,y2; ...' -> (N,2)"""
    try:
        P = np.array([[float(v) for v in q.replace(",", " ").split()] for q in text.replace("\n", ";").split(";") if q.strip()])
        if P.ndim == 2 and P.shape[1] == 2:
            return P
    except ValueError:
        pass
    raise ShapeError("enter the vertices as  x1,y1; x2,y2; x3,y3; ...")


def parse_envelope(text: str):
    """'A, B' -> (A, B)"""
    try:
        v = [float(q) for q in text.replace(",", " ").replace(";", " ").split()]
        if len(v) == 2:
            return tuple(v)
    except ValueError:
        pass
    raise ShapeError("the sidelobe envelope A - B log10(theta) needs two numbers, for example  29, 25")


def load_outline(path: str) -> np.ndarray:
    """Rim outline from a text / CSV file with columns x, y in cm (a header line is allowed) -> metres."""
    P = _read_columns(path)
    if len(P) < 3:
        raise ShapeError("the rim file needs at least 3 lines with x, y in cm")
    return P * 1e-2


def make_problem(feeds: List[FeedSpec], diameter_m: float, f_over_d: float, offset_rel: float = 0.0, rim: str = "circle", aspect: float = 1.0,
                 exponent: float = 4.0, rim_points=None, beam: str = "pencil", center=(0.0, 0.0), half_widths=(2.0, 1.0), tilt_deg: float = 0.0,
                 polygon=None, sll_db: Optional[float] = None, guard_deg: Optional[float] = None, extent_deg: Optional[float] = None,
                 sidelobes: str = "below coverage (dB)", mask: Optional[Mask] = None, envelope=None, xpd_db: Optional[float] = None, basis: str = "poly", order: int = 8, optimize_rim: bool = False, rim_max_growth: float = 1.2,
                 min_curvature_lam: Optional[float] = 5.0, max_deviation_m: Optional[float] = None, block_d: float = 0.0, pol: str = "x", refl=None,
                 position: Optional[FeedPosition] = None) -> ShapedProblem:
    """sidelobes: one of SIDELOBE_OPTIONS.  'below coverage (dB)' and 'absolute (dBi)' use sll_db (None: no limit), 'envelope A, B' uses
    envelope = (A, B) for  A - B log10(theta) dBi, 'from file' uses mask (load_mask), the published masks need nothing else.  guard_deg /
    extent_deg: angles from the edge of the coverage between which the limit holds (default: automatic).
    pol: 'x', 'y' or 'both' (every goal has to hold for both polarisations of the feed); block_d: diameter of the shadow of the feed (m);
    refl: use this reflector (e.g. from load_design) instead of a new one; position: where the horn stands (default: at the focus, or where
    it stood in the design `refl`)."""
    import dataclasses
    if pol not in ("x", "y", "both"):
        raise ShapeError("the polarisation has to be x, y or both")
    feeds = [dataclasses.replace(f, pol=q) for f in feeds for q in ("xy" if pol == "both" else pol)]
    refl = refl or ShapedReflector.create(diameter_m, f_over_d, offset_rel, rim, aspect, exponent, rim_points, basis, order,
                                          rim_max_growth if optimize_rim else 1.0, block_d)
    if position is None:
        position = refl.feed_position if refl.feed_position.active else feeds[0].position
    refl.feed_position = position
    feeds = [f.at(position) for f in feeds]
    if beam == "pencil":
        region = Points([center[0]], [center[1]])
    elif beam == "ellipse":
        if min(half_widths) <= 0:
            raise ShapeError("the half widths of the coverage ellipse must be positive")
        region = Ellipse(center[0], center[1], half_widths[0], half_widths[1], tilt_deg)
    elif beam == "polygon":
        region = Polygon([tuple(p) for p in polygon])
    else:
        raise ShapeError(f"unknown beam '{beam}' (use one of {BEAMS})")
    goals = [Goal("maximize", region, name="gain" if beam == "pencil" else "coverage")]
    lam_d = np.degrees(C0 / (min(f.freq_ghz for f in feeds) * 1e9) / (2 * refl.rim.r_max))
    x, y = region.sample(lam_d)
    c, half = (0.5 * (x.min() + x.max()), 0.5 * (y.min() + y.max())), 0.5 * max(np.ptp(x), np.ptp(y))
    if sidelobes not in SIDELOBE_OPTIONS:
        raise ShapeError(f"unknown sidelobe option '{sidelobes}' (use one of {SIDELOBE_OPTIONS})")
    if sidelobes in ("below coverage (dB)", "absolute (dBi)") and sll_db is not None:
        guard = guard_deg or 1.6 * lam_d
        ext = extent_deg or half + guard + 5 * lam_d
        rel = sidelobes.startswith("below")
        goals.append(Goal("max", Outside(region, guard, ext), -abs(sll_db) if rel else float(sll_db), relative=rel, name="sidelobes"))
    elif sidelobes not in ("off", "below coverage (dB)", "absolute (dBi)"):
        if sidelobes == "envelope A, B":
            if envelope is None or len(envelope) != 2:
                raise ShapeError("the sidelobe envelope A - B log10(theta) needs two numbers: A, B")
            mask = Mask(f"{envelope[0]:g} - {envelope[1]:g} log(theta)", [(guard_deg or max(1.6 * lam_d, 1e-3), 180.1, float(envelope[0]), float(envelope[1]))])
        elif sidelobes == "from file":
            if mask is None:
                raise ShapeError("load the sidelobe mask file first")
        else:
            mask = standard_mask(sidelobes, 1 / np.radians(lam_d))
        mask = dataclasses.replace(mask, center=c)
        guard = guard_deg or (max(mask.start - half, 0.8 * lam_d) if beam != "pencil" else max(mask.start, 1e-3))
        ext = extent_deg or half + guard + 10 * lam_d
        goals.append(Goal("max", Outside(region, guard, ext), mask, name="sidelobes"))
    if xpd_db is not None:
        goals.append(Goal("xpd", region, abs(xpd_db), name="XPD"))
    return ShapedProblem(refl, feeds, goals, min_curvature_lam=min_curvature_lam, max_deviation_m=max_deviation_m, optimize_rim=optimize_rim,
                         rim_max_growth=rim_max_growth)


def load_design(path: str):
    """ShapedReflector or ShapedCassegrain written by export_design / save"""
    try:
        with np.load(path) as d:
            keys = set(d.files)
    except Exception as exc:
        raise ShapeError(f"cannot read the design file: {exc}") from None
    if "cassegrain" in keys:
        from shaped_cassegrain import ShapedCassegrain
        return ShapedCassegrain.load(path)
    if not {"f_over_d", "coef", "rim_kind"} <= keys:
        raise ShapeError("this .npz file is not a shaped reflector design")
    return ShapedReflector.load(path)


def export_pattern(prob: ShapedProblem, refl, path: str, n: int = 81, fullwave: bool = False, progress=None) -> List[str]:
    """CSV of the far field on a square grid that contains all goal regions, for every frequency / polarisation: PO, or with fullwave the
    MoM solution, and then also a second file *_cuts.csv with complete cuts (theta -180 ... 180 deg, phi = 0, 45, 90 deg)."""
    S = prob.sample()
    x, y = np.concatenate([s[0] for s in S]), np.concatenate([s[1] for s in S])
    m = 2 * np.degrees(prob.lam / (2 * refl.rim.r_max))
    X, Y = (q.ravel() for q in np.meshgrid(np.linspace(x.min() - m, x.max() + m, n), np.linspace(y.min() - m, y.max() + m, n)))
    rows, cuts, files = [], [], [path]
    for i, f in enumerate(prob.feeds):
        if fullwave:
            v = verify_fullwave(prob, refl, i, progress=progress)
            co, cx = v["field"](X, Y)
            lam_d = np.degrees(C0 / (f.freq_ghz * 1e9) / (2 * refl.rim.r_max))
            t = np.linspace(-180, 180, 2 * int(np.ceil(180 / min(0.1 * lam_d, 0.5))) + 1)
            for ph in (0.0, 45.0, 90.0):
                a, b = v["field"](t * np.cos(np.radians(ph)), t * np.sin(np.radians(ph)))
                cuts.append(np.stack([np.full(t.size, f.freq_ghz), np.full(t.size, 0 if f.pol == "x" else 1), np.full(t.size, ph), t, to_dbi(a), to_dbi(b)], 1))
        else:
            fd = prob.feed(i)
            g = converged_grid(refl, fd, X, Y, -50.0)
            co, cx = refl.operator(fd, X, Y, *g, add_feed_field=prob.add_feed_field).forward(refl)
        rows.append(np.stack([np.full(X.size, f.freq_ghz), np.full(X.size, 0 if f.pol == "x" else 1), X, Y, to_dbi(co), to_dbi(cx),
                              np.degrees(np.angle(co))], 1))
    np.savetxt(path, np.concatenate(rows), delimiter=",", fmt="%.5f", comments="",
               header="freq_GHz,feed_pol(0=x 1=y),theta_cos_phi_deg,theta_sin_phi_deg,co_dBi,cross_dBi,co_phase_deg")
    if cuts:
        files.append((path[:-4] if path.lower().endswith(".csv") else path) + "_cuts.csv")
        np.savetxt(files[-1], np.concatenate(cuts), delimiter=",", fmt="%.5f", comments="",
                   header="freq_GHz,feed_pol(0=x 1=y),phi_deg,theta_deg,co_dBi,cross_dBi")
    return files


def export_design(refl, prefix: str, prob: Optional[ShapedProblem] = None, fullwave: bool = False, progress=None) -> List[str]:
    """prefix.stl (mm), prefix.csv (x, y, z grid in mm), prefix.npz (ShapedReflector.load)"""
    if prob is not None:
        name = prefix + ("_pattern_fullwave.csv" if fullwave else "_pattern.csv")
        return export_design(refl, prefix) + export_pattern(prob, refl, name, fullwave=fullwave, progress=progress)
    from step_export import write_step
    write_step(prefix + ".step", refl.surfaces())
    if len(refl.surfaces()) > 1:                                             # prefix_main.stl, prefix_sub.stl, ... + prefix.npz
        out = []
        for name, r in refl.surfaces():
            p = f"{prefix}_{name.split()[0]}"
            r.export_stl(p + ".stl"); r.export_csv(p + ".csv"); out += [p + ".stl", p + ".csv"]
        refl.save(prefix + ".npz")
        return [prefix + ".step"] + out + [prefix + ".npz"]
    refl.export_stl(prefix + ".stl"); refl.export_csv(prefix + ".csv"); refl.save(prefix + ".npz")
    return [prefix + e for e in (".step", ".stl", ".csv", ".npz")]


def main(argv=None):
    import argparse
    import dataclasses
    ap = argparse.ArgumentParser(description="Optimise a reflector of arbitrary surface and rim. Without --feed an ideal Gaussian feed is used.")
    ap.add_argument("--feed", nargs="+", metavar="NPZ", help="spherical wave expansion(s) exported by corr_antn_desg_tool.py, one per frequency")
    ap.add_argument("--freq", type=float, nargs="+", default=[12.0], help="frequencies in GHz for the ideal feed")
    ap.add_argument("--taper", type=float, default=12.0, help="edge taper of the ideal feed (dB)")
    ap.add_argument("--diameter", type=float, default=1.0, help="rim width along x (m)")
    ap.add_argument("--fd", type=float, help="f/D (default 1.0; 0.35 for a Cassegrain main reflector)"); ap.add_argument("--offset", type=float, default=0.6, help="rim centre offset / diameter")
    ap.add_argument("--rim", default="circle", choices=["circle", "ellipse", "superellipse", "rectangle", "polygon"])
    ap.add_argument("--aspect", type=float, default=1.0); ap.add_argument("--exponent", type=float, default=4.0)
    ap.add_argument("--rim-file", help="outline x,y in cm relative to the rim centre (sets --rim polygon)")
    ap.add_argument("--ellipse", type=float, nargs=5, metavar=("XC", "YC", "A", "B", "TILT"), help="coverage ellipse: centre, half widths, tilt (deg)")
    ap.add_argument("--polygon", help="coverage polygon in deg: 'x1,y1; x2,y2; ...'")
    ap.add_argument("--point", type=float, nargs=2, default=[0.0, 0.0], help="pencil beam direction (deg)")
    ap.add_argument("--sll", type=float, help="sidelobe limit in dB below the worst coverage gain"); ap.add_argument("--guard", type=float)
    ap.add_argument("--extent", type=float); ap.add_argument("--xpd", type=float)
    ap.add_argument("--sidelobes", default="below", help="kind of sidelobe limit: off; below (--sll dB below the worst coverage gain); absolute "
                    "(--sll dBi); 'A,B' (envelope A - B log10(theta) dBi); a file with theta (deg), limit (dBi); or one of: " + "; ".join(STANDARD_MASKS))
    ap.add_argument("--robust", type=float, nargs=2, metavar=("SURFACE_RMS_MM", "FEED_MM"), help="optimise for antennas with these build errors")
    ap.add_argument("--fullwave-pattern", action="store_true", help="with --out: export the pattern and complete cuts from the MoM solution")
    ap.add_argument("--basis", default="poly", choices=["poly", "bspline", "radial"]); ap.add_argument("--order", type=int, default=8)
    ap.add_argument("--optimize-rim", action="store_true"); ap.add_argument("--max-deviation-mm", type=float)
    ap.add_argument("--cassegrain", choices=["sub", "main", "both"], help="Cassegrain antenna: which reflector(s) to shape (--diameter, --fd = main f/D; --offset is ignored)")
    ap.add_argument("--feed-edge", type=float, default=19.0, help="Cassegrain: angle of the subreflector edge seen from the feed (deg)")
    ap.add_argument("--sub-d", type=float, default=0.1, help="Cassegrain: subreflector / main diameter")
    ap.add_argument("--pol", default="x", choices=["x", "y", "both"], help="feed polarisation; both = dual-polarised antenna")
    ap.add_argument("--feed-blockage-cm", type=float, default=0.0, help="diameter of the feed shadow (single reflector)")
    ap.add_argument("--feed-shift-mm", type=float, nargs=3, metavar=("X", "Y", "Z"), help="horn displaced from the focus (x: direction of the dish offset, z: along the beam)")
    ap.add_argument("--feed-aim", choices=["axis", "centre"], help="displaced horn: axis = moved without turning it (default), centre = turned towards the reflector centre")
    ap.add_argument("--feed-tilt", type=float, nargs=2, metavar=("TX", "TY"), help="additional turn of the horn in degrees")
    ap.add_argument("--analyze", action="store_true", help="no optimisation: analyse the unshaped reflector, or the design of --start, with the horn as placed")
    ap.add_argument("--feed-scan", nargs="+", metavar=("AXIS", "REACH_MM"), help="like --analyze, with a table of beam direction, gain and sidelobes while the horn moves along x, y or z")
    ap.add_argument("--start", metavar="NPZ", help="continue from a design written with --out (its geometry replaces the geometry options)")
    ap.add_argument("--tolerance", type=float, nargs=2, metavar=("SURFACE_RMS_MM", "FEED_MM"), help="Monte Carlo tolerance analysis of the result")
    ap.add_argument("--no-blockage", action="store_true"); ap.add_argument("--struts", type=int, default=0)
    ap.add_argument("--strut-width-mm", type=float, default=0.0)
    ap.add_argument("--iter", type=int, default=500); ap.add_argument("--time-limit", type=float)
    ap.add_argument("--png"); ap.add_argument("--out", metavar="PREFIX", help="write PREFIX.stl / .csv / .npz")
    ap.add_argument("--refine", type=int, metavar="N", help="correct the design with N rounds of full-wave MoM (axisymmetric or small reflectors)")
    ap.add_argument("--verify", action="store_true", help="full-wave MoM of the result (small or axisymmetric reflectors)")
    a = ap.parse_args(argv)
    if a.feed:
        from feed_reflector import phase_center
        from swe import SWE
        feeds = []
        for f in a.feed:
            s = SWE.load(f)
            feeds.append(FeedSpec(s.k * C0 / (2 * np.pi * 1e9), s, float(np.mean(phase_center(s, 25.0)))))
        common_position(feeds)
    else:
        feeds = [FeedSpec(f, feed_kw=dict(feed_type="Gaussian", taper_db=a.taper)) for f in a.freq]
    beam = "polygon" if a.polygon else ("ellipse" if a.ellipse else "pencil")
    e = a.ellipse or [*a.point, 1.0, 1.0, 0.0]
    try:
        lim = dict(sidelobes="below coverage (dB)", sll_db=a.sll)
        t = a.sidelobes
        if t == "off":
            lim = dict(sidelobes="off")
        elif t == "absolute":
            if a.sll is None:
                raise ShapeError("--sidelobes absolute needs the limit in dBi: --sll")
            lim = dict(sidelobes="absolute (dBi)", sll_db=a.sll)
        elif t in STANDARD_MASKS:
            lim = dict(sidelobes=t)
        elif t != "below":
            import os
            if os.path.exists(t):
                lim = dict(sidelobes="from file", mask=load_mask(t))
            else:
                try:
                    lim = dict(sidelobes="envelope A, B", envelope=parse_envelope(t))
                except ShapeError:
                    raise ShapeError(f"--sidelobes '{t}' is neither an option, nor two numbers A,B, nor an existing file") from None
        kw = dict(rim="polygon" if a.rim_file else a.rim, aspect=a.aspect, exponent=a.exponent,
                  rim_points=load_outline(a.rim_file) if a.rim_file else None, beam=beam, center=e[:2], half_widths=e[2:4], tilt_deg=e[4],
                  polygon=parse_points(a.polygon) if a.polygon else None, guard_deg=a.guard, extent_deg=a.extent, xpd_db=a.xpd, **lim,
                  basis=a.basis, order=a.order, max_deviation_m=a.max_deviation_mm * 1e-3 if a.max_deviation_mm else None, pol=a.pol)
        begin = load_design(a.start) if a.start else None
        if a.feed_shift_mm or a.feed_tilt or a.feed_aim:
            old = begin.feed_position if begin is not None else FeedPosition()                 # options that are not given keep the value of the design
            sh = tuple(v * 1e-3 for v in a.feed_shift_mm) if a.feed_shift_mm else old.shift
            kw["position"] = FeedPosition(*sh, AIMS[["axis", "centre"].index(a.feed_aim)] if a.feed_aim else old.aim, *(a.feed_tilt or old.tilt))
        if begin is not None:
            prob = make_problem(feeds, a.diameter, 1.0, optimize_rim=a.optimize_rim, refl=begin, **kw)
            if len(begin.surfaces()) > 1:
                prob.min_curvature_lam = begin.curvature_limit(prob.lam)
        elif a.cassegrain:
            from shaped_cassegrain import make_cassegrain_problem
            if a.optimize_rim:
                raise ShapeError("rim optimisation is not available for the Cassegrain")
            prob = make_cassegrain_problem(feeds, a.diameter, a.fd or 0.35, a.feed_edge, a.sub_d, a.cassegrain, blockage=not a.no_blockage,
                                           n_struts=a.struts, strut_width_m=a.strut_width_mm * 1e-3, **kw)
        else:
            prob = make_problem(feeds, a.diameter, a.fd or 1.0, a.offset, optimize_rim=a.optimize_rim, block_d=a.feed_blockage_cm * 1e-2, **kw)
        if a.feed_scan:
            a.analyze = True
            from feed_position import feed_scan, save_scan, scan_text
            axis, reach = a.feed_scan[0], float(a.feed_scan[1]) * 1e-3 if len(a.feed_scan) > 1 else None
            rows = feed_scan(prob.refl, prob.feeds[0], prob.feeds[0].position, axis, reach, progress=print)
            print("\n" + scan_text(rows) + "\n")
            if a.out:
                save_scan(a.out + "_feed_scan.csv", rows)
                print(f"written: {a.out}_feed_scan.csv")
        if a.analyze:
            res = analyse_shape(prob, progress=print)
        else:
            res = optimize_shape(prob, a.iter, "current" if begin is not None else "auto", time_limit=a.time_limit, progress=print)
        rver = None
        if a.robust:
            err = BuildErrors(a.robust[0] * 1e-3, a.robust[1] * 1e-3)
            res = optimize_robust(prob, res, err, progress=print, maxiter=max(40, a.iter // 3))
            if a.refine:
                prob = dataclasses.replace(prob, errors=err)                      # keep the build errors in the full-wave refinement
        if a.refine:
            res, rver = refine_fullwave(prob, res, a.refine, progress=print)
    except ValueError as exc:                                         # ShapeError, CassegrainError
        ap.exit(1, f"error: {exc}\n")
    print("\n" + result_text(prob, res))
    for i in range(len(prob.feeds)):
        print(beam_text(beam_summary(prob, res.refl, i)))
    if a.tolerance:
        print("tolerances " + tolerance_text(tolerance_analysis(dataclasses.replace(prob, correction=res.info.get("correction")), res.refl, a.tolerance[0] * 1e-3, None, a.tolerance[1] * 1e-3)))
    ver = rver
    if a.verify and ver is None:
        ver = verify_fullwave(prob, res.refl, progress=print)
        print(verify_text(ver))
    if a.out:
        print("written: " + ", ".join(export_design(res.refl, a.out, prob, fullwave=a.fullwave_pattern, progress=None)))
    if a.png:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig = plt.figure(figsize=(12, 9) if len(res.refl.surfaces()) == 1 else (16, 9))
        plot_result(fig, prob, res, ver)
        fig.savefig(a.png, dpi=130)
        print("written: " + a.png)


def verify_text(v: dict) -> str:
    return (f"full wave ({v['method']}, {v['unknowns']} unknowns, {v['seconds']:.0f} s, {v['freq_ghz']:.2f} GHz"
            + (f", radiated / feed power {v['power']:.2f}" if "power" in v else "") + f"): {metrics_text(v['mom'])}\n"
            f"PO at the same directions: {metrics_text(v['po'])}")


if __name__ == "__main__":
    from shaped_optimizer import main as run              # one copy of the classes, also for shaped_cassegrain.py
    run()
