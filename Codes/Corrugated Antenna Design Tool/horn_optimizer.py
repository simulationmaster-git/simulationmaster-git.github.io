"""
horn_optimizer.py - optimise the parameters of corrugated_horn.HornParams against electrical
specifications, using the mode-matching solver (horn_mm) through horn_adapter.

Design variables: any continuous HornParams fields (default ao_coeff, pitch_div, delta, sigma);
integers (n_corr, n_mc) can be scanned with `discrete`.

Specifications (Spec): return loss, cross-polarisation, illumination taper (+ E/H symmetry) at a
given angle, minimum directivity, maximum length / aperture radius.

IMPORTANT - robust band statistics.  The stepped (staircase) mode-matching model resonates
numerically at isolated frequencies where a mode sits almost exactly at cutoff in one of the many
steps: for the default 60-corrugation horn about 8-10 % of the frequencies of a dense sweep show
S11 changes > 1 dB or cross-pol changes > 3 dB between 32 and 40 modes, while the rest agree to
0.05 dB / 0.16 dB (median). Scoring a design by its worst frequency would make an optimiser chase
those spikes, so S11 and cross-pol are scored by a percentile (default the 85th) over a dense
frequency grid: "S11 below spec at 85 % of the band frequencies".

cost = sum of squared hinge violations of every specification (0 = all specs met; the S11 and
cross-pol thresholds are tightened by Spec.margin_db so the result survives the dense verification) plus an
optional small secondary term (shorter horn, lower S11 or higher directivity).
"""
import dataclasses
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

import numpy as np

from corrugated_horn import HornParams, band_frequencies, design_horn
from horn_adapter import AdapterError, mm_sections
from horn_mm import HornSolver


@dataclass
class Spec:
    s11_max_db: Optional[float] = -30.0        # return loss spec (dB, negative)
    xpol_max_db: Optional[float] = -35.0       # peak 45-degree cross-pol relative to co-pol peak
    taper_angle_deg: Optional[float] = None    # illumination spec: pattern angle ...
    taper_db: float = 12.0                     # ... at which the (E+H)/2 pattern is this far below the peak
    taper_tol_db: float = 1.0
    eh_diff_max_db: Optional[float] = 0.5      # |E - H| pattern difference at that angle (needs taper_angle)
    d0_min_dbi: Optional[float] = None
    length_max_mm: Optional[float] = None      # horn length N p
    aperture_radius_max_mm: Optional[float] = None
    secondary: str = "none"                    # 'none' | 'min_length' | 'min_s11' | 'max_directivity'
    margin_db: float = 1.5                     # safety margin on the S11 / cross-pol specs (the cheap evaluation has ~1-2 dB noise)


@dataclass
class Var:
    name: str
    lo: float
    hi: float


DEFAULT_VARS = [Var("ao_coeff", 1.0, 3.0), Var("pitch_div", 5.0, 10.0), Var("delta", 0.5, 0.9), Var("sigma", 0.35, 0.55)]


@dataclass
class EvalSettings:
    n_max: int = 28               # modes per type in the largest section (see module note on convergence)
    nq: int = 160                 # quadrature of the junction integrals
    n_s11: int = 41               # frequencies for the return-loss statistic (cheap)
    n_far: int = 11               # frequencies for cross-pol / directivity / taper (band centre always added)
    percentile: float = 85.0      # S11 / cross-pol are scored at this percentile of the band
    far_nq: int = 200
    far_n_int: int = 401


class _Stop(Exception):
    pass


def evaluate(params: HornParams, spec: Spec, st: EvalSettings = EvalSettings()) -> dict:
    """Metrics and cost of one design."""
    d = design_horn(params)
    length = float(d.z[-1])
    out = dict(params=params, length_mm=length, aperture_radius_mm=float(d.ao))
    secs = mm_sections(d, params)
    hs = HornSolver(secs, n_max=st.n_max, nq=st.nq)
    fc = band_frequencies(params.fmin, params.fmax)[0]
    f_s11 = np.linspace(params.fmin, params.fmax, st.n_s11)
    f_far = np.unique(np.round(np.concatenate([np.linspace(params.fmin, params.fmax, st.n_far), [fc]]), 6))
    s11 = np.array([20 * np.log10(max(abs(hs.s11(f * 1e9)), 1e-12)) for f in f_s11])
    th = np.radians(np.linspace(0, 90, 181))
    xp, d0, taper_e, taper_h = [], [], [], []
    for f in f_far:
        r = hs.far_field(f * 1e9, theta=th, nq=st.far_nq, n_int=st.far_n_int)
        xp.append(r["xpol_peak_dB"]); d0.append(r["D0_dBi"])
        if spec.taper_angle_deg is not None:
            tdeg = np.degrees(r["theta"])
            taper_e.append(r["D0_dBi"] - float(np.interp(spec.taper_angle_deg, tdeg, r["D_E"])))
            taper_h.append(r["D0_dBi"] - float(np.interp(spec.taper_angle_deg, tdeg, r["D_H"])))
        if abs(f - fc) < 1e-6:
            out["pattern_f0"] = (np.degrees(r["theta"]), r["D_E"], r["D_H"], r["D_cx45"])
    xp, d0 = np.array(xp), np.array(d0)
    i0 = int(np.argmin(np.abs(f_far - fc)))
    out.update(f_s11=f_s11, s11=s11, f_far=f_far, xp=xp, d0=d0, f0=float(fc))
    out["s11_pct"] = float(np.percentile(s11, st.percentile))
    out["xp_pct"] = float(np.percentile(xp, st.percentile))
    out["d0_f0"] = float(d0[i0])
    if spec.taper_angle_deg is not None:
        out["taper_e"], out["taper_h"] = np.array(taper_e), np.array(taper_h)
        out["taper_f0"] = float(0.5 * (taper_e[i0] + taper_h[i0]))
        out["eh_f0"] = float(abs(taper_e[i0] - taper_h[i0]))

    hinge = lambda x: max(0.0, float(x)) ** 2
    terms = {}
    if spec.s11_max_db is not None:
        terms["s11"] = hinge(out["s11_pct"] - (spec.s11_max_db - spec.margin_db)) / 3.0 ** 2
    if spec.xpol_max_db is not None:
        terms["xpol"] = hinge(out["xp_pct"] - (spec.xpol_max_db - spec.margin_db)) / 5.0 ** 2
    if spec.taper_angle_deg is not None:
        terms["taper"] = hinge(abs(out["taper_f0"] - spec.taper_db) - spec.taper_tol_db) / 1.0 ** 2
        if spec.eh_diff_max_db is not None:
            terms["eh"] = hinge(out["eh_f0"] - spec.eh_diff_max_db) / 0.5 ** 2
    if spec.d0_min_dbi is not None:
        terms["d0"] = hinge(spec.d0_min_dbi - out["d0_f0"]) / 1.0 ** 2
    if spec.length_max_mm is not None:
        terms["length"] = hinge(length - spec.length_max_mm) / 20.0 ** 2
    if spec.aperture_radius_max_mm is not None:
        terms["aperture"] = hinge(d.ao - spec.aperture_radius_max_mm) / 5.0 ** 2
    sec = 0.0
    if spec.secondary == "min_length":
        sec = 0.01 * length / 100.0
    elif spec.secondary == "min_s11":
        sec = 0.02 * (out["s11_pct"] + 40.0) / 10.0
    elif spec.secondary == "max_directivity":
        sec = -0.01 * out["d0_f0"]
    out["terms"] = terms
    out["cost"] = float(sum(terms.values()) + sec)
    out["met"] = all(v <= 1e-9 for v in terms.values())
    return out


def meets_text(m: dict, spec: Spec, st: EvalSettings = EvalSettings()) -> str:
    s = f"S11 ({st.percentile:.0f}th pct) {m['s11_pct']:.1f} dB, X-pol {m['xp_pct']:.1f} dB, D0 {m['d0_f0']:.2f} dBi"
    if spec.taper_angle_deg is not None:
        s += f", taper@{spec.taper_angle_deg:.0f}deg {m['taper_f0']:.1f} dB (E/H diff {m['eh_f0']:.2f})"
    return s + f", length {m['length_mm']:.0f} mm, aperture radius {m['aperture_radius_mm']:.1f} mm"


# --------------------------------------------------------------------------- #
@dataclass
class OptResult:
    best: dict
    start: dict
    params: HornParams
    history: List[dict] = field(default_factory=list)       # one entry per evaluation
    n_eval: int = 0
    seconds: float = 0.0
    stopped: bool = False


def _apply(base: HornParams, vars_: Sequence[Var], x01: np.ndarray) -> HornParams:
    kw = {}
    for v, u in zip(vars_, x01):
        val = v.lo + float(np.clip(u, 0.0, 1.0)) * (v.hi - v.lo)
        kw[v.name] = val
    return dataclasses.replace(base, **kw)


def _to01(base: HornParams, vars_: Sequence[Var]) -> np.ndarray:
    return np.array([(float(getattr(base, v.name)) - v.lo) / (v.hi - v.lo) for v in vars_])


def optimize(start: HornParams, spec: Spec, vars_: Sequence[Var] = DEFAULT_VARS, st: EvalSettings = EvalSettings(),
             method: str = "Nelder-Mead", maxfev: int = 60, time_limit: Optional[float] = None,
             progress: Optional[Callable[[str], None]] = None, stop: Optional[Callable[[], bool]] = None,
             seed: int = 0) -> OptResult:
    """Minimise the specification cost over `vars_` starting from `start`.
    method: 'Nelder-Mead' (default), 'Powell' or 'differential_evolution' (global, needs many evaluations)."""
    from scipy.optimize import differential_evolution, minimize
    say = progress or (lambda s: None)
    t0 = time.time()
    cache: Dict[tuple, dict] = {}
    hist: List[dict] = []
    best = {"cost": np.inf}

    def f(x):
        x = np.clip(np.asarray(x, float), 0.0, 1.0)
        key = tuple(np.round(x, 5))
        if key in cache:
            return cache[key]["cost"]
        if (stop is not None and stop()) or (time_limit is not None and time.time() - t0 > time_limit) or len(hist) >= maxfev:
            raise _Stop
        p = _apply(start, vars_, x)
        try:
            m = evaluate(p, spec, st)
        except (AdapterError, ValueError, RuntimeError, np.linalg.LinAlgError) as exc:
            m = dict(cost=1e3, params=p, error=str(exc), met=False)
        cache[key] = m
        hist.append(dict(cost=m["cost"], params=p, met=m.get("met", False)))
        if m["cost"] < best["cost"]:
            best.clear(); best.update(m)
        say(f"eval {len(hist)}: cost {m['cost']:.3f} (best {best['cost']:.3f})  "
            + ", ".join(f"{v.name}={getattr(p, v.name):.3f}" for v in vars_))
        return m["cost"]

    x0 = _to01(start, vars_)
    first = evaluate(start, spec, st)
    start_metrics = first
    cache[tuple(np.round(np.clip(x0, 0, 1), 5))] = first
    hist.append(dict(cost=first["cost"], params=start, met=first["met"])); best.update(first)
    say(f"start: cost {first['cost']:.3f}  [{meets_text(first, spec, st)}]")
    stopped = False
    try:
        if first["cost"] > 0 or spec.secondary != "none":
            if method == "differential_evolution":
                differential_evolution(f, [(0.0, 1.0)] * len(vars_), maxiter=max(1, maxfev // (6 * len(vars_))), popsize=6,
                                       seed=seed, polish=False, tol=1e-3, x0=x0)
            else:
                step = 0.12
                sim = np.vstack([x0] + [np.clip(x0 + step * np.eye(len(x0))[i] * (1 if x0[i] < 0.85 else -1), 0, 1)
                                        for i in range(len(x0))])
                minimize(f, x0, method=method, bounds=[(0.0, 1.0)] * len(x0),
                         options=dict(maxfev=maxfev, xatol=2e-3, fatol=1e-4, **({"initial_simplex": sim} if method == "Nelder-Mead" else {})))
    except _Stop:
        stopped = True
    p_best = best["params"]
    return OptResult(best=dict(best), start=start_metrics, params=p_best, history=hist, n_eval=len(hist),
                     seconds=time.time() - t0, stopped=stopped)


def optimize_discrete(start: HornParams, spec: Spec, discrete: Dict[str, Sequence[int]], vars_: Sequence[Var] = DEFAULT_VARS,
                      st: EvalSettings = EvalSettings(), method: str = "Nelder-Mead", maxfev_each: int = 40,
                      progress=None, stop=None) -> OptResult:
    """Optimise the continuous variables for every combination of the integer parameters in
    `discrete` (e.g. {'n_corr': [40, 50, 60]}) and return the best."""
    import itertools
    best: Optional[OptResult] = None
    names = list(discrete)
    for combo in itertools.product(*[discrete[n] for n in names]):
        s0 = dataclasses.replace(start, **{n: int(v) for n, v in zip(names, combo)})
        if progress:
            progress("discrete: " + ", ".join(f"{n}={v}" for n, v in zip(names, combo)))
        r = optimize(s0, spec, vars_, st, method, maxfev_each, progress=progress, stop=stop)
        if best is None or r.best["cost"] < best.best["cost"]:
            best = r
        if stop is not None and stop():
            break
    return best


# --------------------------------------------------------------------------- #
def verify(params: HornParams, spec: Spec, n_s11: int = 61, n_far: int = 21, n_hi: int = 40, n_lo: int = 32,
           tol_s11_db: float = 1.0, tol_xp_db: float = 3.0, progress=None) -> dict:
    """Dense check of a design: n_hi modes on a dense frequency grid, plus a reliability map from the
    difference with n_lo modes (frequencies where S11 differs by > tol_s11_db or cross-pol by
    > tol_xp_db are flagged: the staircase model is resonating there and the numbers can't be trusted).
    Reports the specs on all frequencies and on the reliable ones only."""
    say = progress or (lambda s: None)
    d = design_horn(params)
    secs = mm_sections(d, params)
    fc = band_frequencies(params.fmin, params.fmax)[0]
    f_s = np.linspace(params.fmin, params.fmax, n_s11) + 0.0123 * (params.fmax - params.fmin) / 3.8   # off the optimiser's grid
    f_s = f_s[f_s <= params.fmax]
    f_x = np.linspace(params.fmin, params.fmax, n_far)
    th = np.radians(np.linspace(0, 90, 181))
    out = {}
    for tag, nm in (("hi", n_hi), ("lo", n_lo)):
        say(f"verification with {nm} modes ...")
        hs = HornSolver(secs, n_max=nm, nq=300)
        s11 = np.array([20 * np.log10(max(abs(hs.s11(f * 1e9)), 1e-12)) for f in f_s])
        xp = np.array([hs.far_field(f * 1e9, theta=th, nq=250, n_int=601)["xpol_peak_dB"] for f in f_x])
        out[tag] = (s11, xp)
        if tag == "hi":
            r = hs.far_field(fc * 1e9, theta=th, nq=400, n_int=1201)
            out["pattern_f0"] = (np.degrees(r["theta"]), r["D_E"], r["D_H"], r["D_cx45"], r["D0_dBi"])
    s11, xp = out["hi"]
    bad_s = np.abs(s11 - out["lo"][0]) > tol_s11_db
    bad_x = np.abs(xp - out["lo"][1]) > tol_xp_db
    res = dict(f_s11=f_s, s11=s11, f_xp=f_x, xp=xp, unreliable_s11=bad_s, unreliable_xp=bad_x, params=params, d0_f0=out["pattern_f0"][4],
               pattern_f0=out["pattern_f0"][:4], length_mm=float(d.z[-1]), aperture_radius_mm=float(d.ao), f0=float(fc))
    pct = 85.0
    res["s11_pct_all"], res["xp_pct_all"] = float(np.percentile(s11, pct)), float(np.percentile(xp, pct))
    res["s11_pct_reliable"] = float(np.percentile(s11[~bad_s], pct)) if (~bad_s).any() else float("nan")
    res["xp_pct_reliable"] = float(np.percentile(xp[~bad_x], pct)) if (~bad_x).any() else float("nan")
    res["unreliable_fraction_s11"], res["unreliable_fraction_xp"] = float(bad_s.mean()), float(bad_x.mean())
    if spec.taper_angle_deg is not None:
        tdeg, de, dh, _, d0 = out["pattern_f0"]
        res["taper_f0"] = float(d0 - 0.5 * (np.interp(spec.taper_angle_deg, tdeg, de) + np.interp(spec.taper_angle_deg, tdeg, dh)))
        res["eh_f0"] = float(abs(np.interp(spec.taper_angle_deg, tdeg, de) - np.interp(spec.taper_angle_deg, tdeg, dh)))
    checks = []
    if spec.s11_max_db is not None:
        checks.append(("S11 (85th pct, all freqs)", res["s11_pct_all"], f"<= {spec.s11_max_db:.1f} dB", res["s11_pct_all"] <= spec.s11_max_db))
        checks.append(("S11 (85th pct, reliable freqs)", res["s11_pct_reliable"], f"<= {spec.s11_max_db:.1f} dB", res["s11_pct_reliable"] <= spec.s11_max_db))
    if spec.xpol_max_db is not None:
        checks.append(("X-pol (85th pct, all freqs)", res["xp_pct_all"], f"<= {spec.xpol_max_db:.1f} dB", res["xp_pct_all"] <= spec.xpol_max_db))
        checks.append(("X-pol (85th pct, reliable freqs)", res["xp_pct_reliable"], f"<= {spec.xpol_max_db:.1f} dB", res["xp_pct_reliable"] <= spec.xpol_max_db))
    if spec.taper_angle_deg is not None:
        checks.append(("taper at angle", res["taper_f0"], f"{spec.taper_db:.1f} +/- {spec.taper_tol_db:.1f} dB", abs(res["taper_f0"] - spec.taper_db) <= spec.taper_tol_db))
        if spec.eh_diff_max_db is not None:
            checks.append(("E/H difference", res["eh_f0"], f"<= {spec.eh_diff_max_db:.2f} dB", res["eh_f0"] <= spec.eh_diff_max_db))
    if spec.length_max_mm is not None:
        checks.append(("length", res["length_mm"], f"<= {spec.length_max_mm:.0f} mm", res["length_mm"] <= spec.length_max_mm))
    if spec.aperture_radius_max_mm is not None:
        checks.append(("aperture radius", res["aperture_radius_mm"], f"<= {spec.aperture_radius_max_mm:.1f} mm", res["aperture_radius_mm"] <= spec.aperture_radius_max_mm))
    res["checks"] = checks
    return res


def verify_text(v: dict) -> str:
    lines = [f"Verification ({len(v['f_s11'])} S11 / {len(v['f_xp'])} far-field frequencies; unreliable = S11 or X-pol changing with "
             f"mode count): {v['unreliable_fraction_s11'] * 100:.0f} % of S11 and {v['unreliable_fraction_xp'] * 100:.0f} % of X-pol points flagged"]
    for name, val, spec, ok in v["checks"]:
        lines.append(f"  {'PASS' if ok else 'FAIL'}  {name}: {val:.2f}  (spec {spec})")
    return "\n".join(lines)
