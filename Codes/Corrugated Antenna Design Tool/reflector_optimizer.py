"""
reflector_optimizer.py - optimise a reflector antenna fed by a given feed (spherical wave expansion):

    system 'cassegrain' : variables main_f_over_d, feed_edge_deg (-> magnification), sub_d_over_d,
                          feed_defocus_mm (axial offset of the phase centre from the secondary focus)
    system 'single'     : variables f_over_d, feed_defocus_mm      (front-fed paraboloid)

Objective: maximise the boresight gain subject to specifications (first sidelobe, cross-polarisation,
sub diameter, feed height above the vertex, spillover).  The feed pattern is fixed (the horn), so the
optimiser finds the geometry that illuminates the dish best - for a symmetric feed the optimum edge taper is
near 10-12 dB, and with a subreflector it trades spillover against blockage.

Engines
    'po'   physical optics (PO-PO for the Cassegrain): ~1 s per design for a 50-100 wavelength dish
    'mom'  full-wave BoR MoM (reflector_mom): minutes per design, needed when the subreflector is only a few
           wavelengths across (PO underestimates the gain by ~0.5 dB at 5 wavelengths)
`verify_mom` re-evaluates the optimum with the full-wave solver and reports the PO error.
"""
import dataclasses
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

import numpy as np

import po_reflector as po
from feed_reflector import run_po_swe


@dataclass
class ReflSpec:
    sll_max_db: Optional[float] = -20.0        # first sidelobe relative to the peak, worst of E/H cuts
    xpol_max_db: Optional[float] = None        # peak 45-degree cross-pol relative to the peak
    sub_d_over_d_max: Optional[float] = 0.15   # blockage limit (Cassegrain)
    sub_min_wavelengths: Optional[float] = 8.0 # PO is unreliable for subreflectors smaller than ~8 wavelengths (use engine='mom')
    feed_height_min_m: Optional[float] = None  # phase centre above the main vertex (mechanical room for the horn)
    feed_height_max_m: Optional[float] = None
    spill_max_db: Optional[float] = None       # total spillover (sub + main)
    margin_db: float = 0.0


@dataclass
class ReflVar:
    name: str
    lo: float
    hi: float


CASS_VARS = [ReflVar("main_f_over_d", 0.25, 0.6), ReflVar("feed_edge_deg", 8.0, 35.0), ReflVar("sub_d_over_d", 0.05, 0.15)]
SINGLE_VARS = [ReflVar("main_f_over_d", 0.3, 1.5)]


@dataclass
class ReflSystem:
    """Fixed data of the problem."""
    kind: str                       # 'cassegrain' | 'single'
    freq_ghz: float
    diameter_m: float
    swe: object                     # feed spherical wave expansion at freq_ghz
    z_pc: float = 0.0               # feed phase centre relative to the SWE origin (m)
    blockage: bool = True
    n_struts: int = 0
    strut_width_m: float = 0.0
    cut_deg: Optional[float] = None
    n_points: int = 161
    base: Dict[str, float] = field(default_factory=lambda: dict(main_f_over_d=0.35, feed_edge_deg=19.0, sub_d_over_d=0.1,
                                                                 feed_defocus_mm=0.0))


def _check_feed_distance(sys_, lam, d_min, what):
    """The feed's spherical wave expansion is only valid beyond ~n_max / k from its origin (and the PO/near-field
    integrals need at least a couple of wavelengths): designs that put the surface closer are rejected."""
    r_valid = max(1.1 * sys_.swe.n_max / sys_.swe.k, 2.0 * lam)
    if d_min < r_valid:
        raise ValueError(f"the feed would be only {d_min * 100:.1f} cm from the {what}; its field expansion is valid beyond "
                         f"{r_valid * 100:.1f} cm")


def _first_sll(r):
    return r.first_sll_db if r.first_sll_db is not None else -60.0


def evaluate(sys_: ReflSystem, x: Dict[str, float], spec: ReflSpec, engine: str = "po", seg_per_lambda: float = 8.0) -> dict:
    """Metrics and cost of one design (x = values of all geometric parameters)."""
    lam = 0.299792458 / sys_.freq_ghz
    D = sys_.diameter_m
    cut = sys_.cut_deg or float(np.clip(5.0 * 70.0 * lam / D, 0.6, 20.0))
    z_pc = sys_.z_pc + x.get("feed_defocus_mm", 0.0) * 1e-3
    out = dict(x=dict(x))
    if sys_.kind == "cassegrain":
        import cassegrain as cg
        cp = cg.CassegrainParams(freq_ghz=sys_.freq_ghz, diameter_m=D, main_f_over_d=x["main_f_over_d"],
                                 feed_edge_deg=x["feed_edge_deg"], sub_d_over_d=x["sub_d_over_d"], blockage=sys_.blockage,
                                 n_struts=sys_.n_struts, strut_width_m=sys_.strut_width_m, phi_deg=0.0,
                                 extra_phi_deg=(90.0, 45.0), theta_start_deg=-cut, theta_stop_deg=cut, n_points=sys_.n_points)
        geo = cg.CassegrainGeometry(D, x["main_f_over_d"], x["feed_edge_deg"], x["sub_d_over_d"])
        _check_feed_distance(sys_, lam, geo.a + geo.c, "subreflector")
        if engine == "mom":
            import reflector_mom as rm
            cuts, _ = rm.run_mom_cassegrain(cp, sys_.swe, z_pc, seg_per_lambda, extra_phi_deg=(90.0, 45.0))
            spill = None
        else:
            r = cg.run_cassegrain(cp, sys_.swe, z_pc)
            cuts = r.cuts
            spill = r.sub_spill_db + r.main_spill_db
        out["feed_height_m"] = float(geo.F2[2]); out["magnification"] = float(geo.M)
        out["sub_diameter_m"] = float(2 * geo.rho_s)
    else:
        _check_feed_distance(sys_, lam, x["main_f_over_d"] * D, "reflector vertex")
        p = po.ReflectorParams(freq_ghz=sys_.freq_ghz, diameter_cm=D * 100, f_over_d=x["main_f_over_d"], phi_deg=0.0,
                               theta_start_deg=-cut, theta_stop_deg=cut, n_points=sys_.n_points, auto_converge=True,
                               field_accuracy_db=-60, n_test_points=21)
        if engine == "mom":
            import reflector_mom as rm
            p.mom_seg_per_lambda = seg_per_lambda
            cuts = rm.run_mom_reflector(p, sys_.swe, z_pc, extra_phi_deg=(90.0, 45.0))
            spill = None
        else:
            cuts = {}
            for phi in (0.0, 90.0, 45.0):
                cuts[phi] = run_po_swe(dataclasses.replace(p, phi_deg=phi), sys_.swe, z_pc=z_pc)
            spill = cuts[0.0].spillover_loss_db
        out["feed_height_m"] = float(po.Geometry(p).F)
    E, H, X = cuts[0.0], cuts[90.0], cuts[45.0]
    if not np.isfinite(E.peak_dbi) or E.efficiency > 1.0:
        raise ValueError(f"unphysical result (aperture efficiency {E.efficiency:.2f}): the model is outside its validity range")
    out["gain_dbi"] = float(E.peak_dbi)
    out["efficiency"] = float(E.efficiency)
    out["sll_db"] = float(max(_first_sll(E), _first_sll(H)))
    out["xpol_db"] = float(X.cx_peak_dbi - E.peak_dbi)
    out["hpbw_deg"] = (float(E.hpbw_deg) if E.hpbw_deg is not None else None)
    out["spill_db"] = spill
    out["pattern"] = (E.theta, E.co_dbi, H.co_dbi, X.cx_dbi)
    hinge = lambda v: max(0.0, float(v)) ** 2
    terms = {}
    m = spec.margin_db
    if spec.sll_max_db is not None:
        terms["sll"] = hinge(out["sll_db"] - (spec.sll_max_db - m)) / 1.0
    if spec.xpol_max_db is not None:
        terms["xpol"] = hinge(out["xpol_db"] - (spec.xpol_max_db - m)) / 4.0
    if spec.sub_d_over_d_max is not None and "sub_d_over_d" in x:
        terms["sub"] = hinge((x["sub_d_over_d"] - spec.sub_d_over_d_max) / 0.01)
    if spec.sub_min_wavelengths is not None and "sub_diameter_m" in out:
        terms["sub_small"] = hinge((spec.sub_min_wavelengths * lam - out["sub_diameter_m"]) / lam) / 1.0
    if spec.feed_height_min_m is not None:
        terms["feed_low"] = hinge((spec.feed_height_min_m - out["feed_height_m"]) / 0.01)
    if spec.feed_height_max_m is not None:
        terms["feed_high"] = hinge((out["feed_height_m"] - spec.feed_height_max_m) / 0.01)
    if spec.spill_max_db is not None and spill is not None:
        terms["spill"] = hinge(spill - spec.spill_max_db) / 0.25
    out["terms"] = terms
    out["cost"] = float(-out["gain_dbi"] + 10.0 * sum(terms.values()))
    out["met"] = all(v <= 0.01 for v in terms.values())          # soft constraints: ~0.1 dB tolerance
    return out


class _Stop(Exception):
    pass


@dataclass
class ReflOptResult:
    best: dict
    start: dict
    x_best: Dict[str, float]
    history: List[dict]
    n_eval: int
    seconds: float
    stopped: bool = False


def optimize(sys_: ReflSystem, spec: ReflSpec, vars_: Sequence[ReflVar], engine: str = "po", method: str = "Nelder-Mead",
             maxfev: int = 60, time_limit: Optional[float] = None, progress: Optional[Callable[[str], None]] = None,
             stop: Optional[Callable[[], bool]] = None, seg_per_lambda: float = 8.0) -> ReflOptResult:
    from scipy.optimize import minimize
    say = progress or (lambda s: None)
    t0 = time.time()
    hist: List[dict] = []
    cache: Dict[tuple, dict] = {}
    best = {"cost": np.inf}
    names = [v.name for v in vars_]
    lo, hi = np.array([v.lo for v in vars_]), np.array([v.hi for v in vars_])
    full0 = dict(sys_.base)

    def xdict(u):
        d = dict(full0)
        for n, val in zip(names, lo + np.clip(u, 0, 1) * (hi - lo)):
            d[n] = float(val)
        return d

    def run(u):
        u = np.clip(np.asarray(u, float), 0.0, 1.0)
        key = tuple(np.round(u, 5))
        if key in cache:
            return cache[key]
        if (stop is not None and stop()) or (time_limit is not None and time.time() - t0 > time_limit) or len(hist) >= maxfev:
            raise _Stop
        x = xdict(u)
        try:
            m = evaluate(sys_, x, spec, engine, seg_per_lambda)
        except Exception as exc:                              # invalid geometry etc.
            m = dict(cost=1e3, x=x, error=str(exc), met=False, gain_dbi=float("nan"))
        cache[key] = m
        hist.append(dict(cost=m["cost"], x=x, gain=m.get("gain_dbi"), met=m.get("met", False)))
        if m["cost"] < best["cost"]:
            best.clear(); best.update(m)
        say(f"eval {len(hist)}: gain {m.get('gain_dbi', float('nan')):.3f} dBi, cost {m['cost']:.3f} (best {best['cost']:.3f})  "
            + ", ".join(f"{n}={x[n]:.3f}" for n in names))
        return m

    u0 = np.clip((np.array([full0[n] for n in names]) - lo) / (hi - lo), 0, 1)
    start = run(u0)
    if "error" in start:
        raise ValueError(f"the starting design is not valid: {start['error']}")
    stopped = False
    try:
        step = 0.12
        sim = np.vstack([u0] + [np.clip(u0 + step * np.eye(len(u0))[i] * (1 if u0[i] < 0.85 else -1), 0, 1) for i in range(len(u0))])
        minimize(lambda u: run(u)["cost"], u0, method=method, bounds=[(0, 1)] * len(u0),
                 options=dict(maxfev=maxfev, xatol=2e-3, fatol=2e-3, **({"initial_simplex": sim} if method == "Nelder-Mead" else {})))
    except _Stop:
        stopped = True
    return ReflOptResult(dict(best), start, dict(best["x"]), hist, len(hist), time.time() - t0, stopped)


def verify_mom(sys_: ReflSystem, x: Dict[str, float], spec: ReflSpec, seg_per_lambda: float = 8.0, progress=None) -> dict:
    """Full-wave check of a design: gain/sidelobes by BoR MoM next to the PO values."""
    po_m = evaluate(sys_, x, spec, "po")
    mom_m = evaluate(sys_, x, spec, "mom", seg_per_lambda)
    return dict(po=po_m, mom=mom_m, gain_diff_db=mom_m["gain_dbi"] - po_m["gain_dbi"])
