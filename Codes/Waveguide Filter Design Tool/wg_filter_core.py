"""
wg_filter_core.py
=================
GUI-independent engine for designing direct-coupled-cavity (inductive-iris)
rectangular waveguide bandpass filters.

Flow
----
 spec (passband, return loss, stopband points, waveguide, wall thickness)
   -> Chebyshev prototype (order from stopband spec)
   -> impedance-inverter synthesis (Matthaei/Young/Jones, ch. 8)
   -> iris openings d_i and cavity lengths L_j
   -> optional least-squares refinement against the spec using the
      full frequency-dependent iris/line model
   -> production table, tolerance (Monte-Carlo) analysis, CSV/JSON/DXF export

Model assumptions (read before manufacturing!)
----------------------------------------------
* TE10 mode only, symmetric thin inductive irises (first-order Marcuvitz
  susceptance).  Iris thickness is handled by taking the cavity length
  between iris FACES as (centre-to-centre length - t).  This is a good
  starting point but NOT a final design: verify/refine with a full-wave tool
  (mode matching, HFSS, CST, ...).  Replace `iris_susceptance()` with your own
  mode-matching result if you have one - everything else adapts automatically.
* Conductor loss is only estimated (Cohn formula with an unloaded-Q estimate).

References
----------
The methods are standard microwave-filter theory; no third-party code was copied.
Equation/page numbers are deliberately not quoted - check them in your own edition.

[1] G. L. Matthaei, L. Young, E. M. T. Jones, "Microwave Filters, Impedance-Matching
    Networks, and Coupling Structures", McGraw-Hill, 1964 (reprint Artech House, 1980).
    - Chebyshev low-pass prototype g-values (ch. 4)
    - Direct-coupled-cavity waveguide filters: guide-wavelength frequency mapping,
      impedance-inverter values K/Z0 and shunt-iris + negative-line equivalent (ch. 8)
[2] N. Marcuvitz (ed.), "Waveguide Handbook", MIT Rad. Lab. Series vol. 10, McGraw-Hill, 1951
    (reprint IET, 1986). Inductive iris (symmetrical window) shunt susceptance; the code
    uses the first-order thin-iris form.  See also R. E. Collin, "Foundations for Microwave
    Engineering", 2nd ed., Wiley/IEEE Press, 2001, for iris/window discontinuities.
[3] S. B. Cohn, "Direct-Coupled-Resonator Filters", Proc. IRE, vol. 45, no. 2, pp. 187-196,
    Feb. 1957. Direct-coupled resonator filter theory; the mid-band dissipation-loss
    estimate sum(g_i)/(FBW*Qu) is the classical result of this line of work.
[4] D. M. Pozar, "Microwave Engineering", 4th ed., Wiley, 2012.
    Rectangular-waveguide TE10 relations (cutoff, guide wavelength), the unloaded Q of a
    TE10l rectangular cavity, surface resistance, and the Chebyshev order/ripple relations.
[5] Standard rectangular waveguide inner dimensions (WR-xx table): EIA RS-261 / IEC 60153-2
    (and MIL-DTL-85); bulk conductivities are typical handbook values - use your supplier's data.

Third-party libraries used: numpy, scipy (least_squares), matplotlib, ezdxf (optional,
DXF export), (no GUI toolkit needed here).  Check their licences when you publish.

Disclaimer
----------
Design aid only: first-order thin-iris, TE10-only model.  Verify with a full-wave EM
solver and measurement before manufacturing.  Provided "as is" without warranty.
"""
from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass, field, asdict
from typing import List, Optional

import numpy as np
from scipy.optimize import least_squares

C0 = 299792458.0
MU0 = 4e-7 * math.pi
ETA0 = 376.730313668

# name: (a_mm, b_mm)  -- inner dimensions of standard rectangular waveguides
WR_TABLE = {
    "WR-650": (165.100, 82.550), "WR-430": (109.220, 54.610),
    "WR-340": (86.360, 43.180), "WR-284": (72.136, 34.036),
    "WR-229": (58.166, 29.083), "WR-187": (47.549, 22.149),
    "WR-159": (40.386, 20.193), "WR-137": (34.849, 15.799),
    "WR-112": (28.499, 12.624), "WR-90": (22.860, 10.160),
    "WR-75": (19.050, 9.525), "WR-62": (15.799, 7.899),
    "WR-51": (12.954, 6.477), "WR-42": (10.668, 4.318),
    "WR-34": (8.636, 4.318), "WR-28": (7.112, 3.556),
    "WR-22": (5.690, 2.845), "WR-19": (4.775, 2.388),
    "WR-15": (3.759, 1.880), "WR-12": (3.099, 1.549),
    "WR-10": (2.540, 1.270),
}

# bulk conductivity [S/m]
MATERIALS = {
    "Aluminium 6061": 2.5e7,
    "Aluminium (pure)": 3.5e7,
    "Copper": 5.8e7,
    "Brass": 1.5e7,
    "Silver": 6.1e7,
    "Invar (plated)": 1.0e7,
}


# --------------------------------------------------------------------------
# data classes
# --------------------------------------------------------------------------
@dataclass
class FilterSpec:
    f1_ghz: float                      # lower passband edge
    f2_ghz: float                      # upper passband edge
    rl_db: float = 20.0                # in-band return loss
    stop_lo_ghz: Optional[float] = None    # lower stopband edge (rejection applies below)
    stop_lo_rej_db: Optional[float] = None
    stop_hi_ghz: Optional[float] = None    # upper stopband edge (rejection applies above)
    stop_hi_rej_db: Optional[float] = None
    order: int = 0                     # 0 = automatic
    waveguide: str = "Auto"            # "Auto", "Custom" or a WR_TABLE key
    a_mm: float = 0.0                  # only for "Custom"
    b_mm: float = 0.0
    iris_t_mm: float = 1.0             # iris plate thickness
    sigma: float = 2.5e7               # wall conductivity [S/m]
    optimize: bool = True


@dataclass
class FilterDesign:
    spec: FilterSpec
    wg_name: str
    a_mm: float
    b_mm: float
    f0_ghz: float
    fc_ghz: float
    lam_g0_mm: float
    order: int
    g: List[float]
    k_inv: List[float]                 # K/Z0 of the n+1 inverters (initial synthesis)
    d_mm: List[float]                  # n+1 iris openings
    L_center_mm: List[float]           # n cavity lengths, iris-centre to iris-centre
    L_face_mm: List[float]             # n cavity lengths, iris-face to iris-face (machining)
    t_mm: float
    total_length_mm: float             # outer face of iris 0 to outer face of iris n
    fbw: float
    q_unloaded: float
    est_il_db: float
    optimized: bool = False
    warnings: List[str] = field(default_factory=list)
    check: dict = field(default_factory=dict)

    @property
    def a(self):
        return self.a_mm * 1e-3


# --------------------------------------------------------------------------
# waveguide helpers
# --------------------------------------------------------------------------
def guide_wavelength(f, a):
    """TE10 guide wavelength [m]; f in Hz, a in m."""
    f = np.asarray(f, float)
    fc = C0 / (2 * a)
    return C0 / (f * np.sqrt(1.0 - (fc / f) ** 2))


def pick_waveguide(f_lo, f_hi, f0):
    """Pick the standard guide whose single-mode window (1.25..1.9 fc) holds the band."""
    best, best_score = None, 1e9
    for name, (a, _b) in WR_TABLE.items():
        fc = C0 / (2 * a * 1e-3)
        ok = (f_lo >= 1.25 * fc) and (f_hi <= 1.9 * fc)
        if ok:
            score = abs(f0 / fc - 1.5)
        else:
            score = 10 + max(0, 1.15 - f_lo / fc) + max(0, f_hi / fc - 1.95)
        if score < best_score:
            best, best_score = name, score
    return best


def iris_susceptance(d, a, lam_g):
    """Normalised shunt susceptance B/Y0 (negative = inductive) of a symmetric
    thin inductive iris of opening d in a guide of width a (first-order, ref. [2]).
    Replace this function to plug in a mode-matching / EM-derived model."""
    return -(lam_g / a) / np.tan(np.pi * d / (2 * a)) ** 2


def iris_opening_from_b(b_abs, a, lam_g):
    """Invert iris_susceptance (first-order model)."""
    return (2 * a / np.pi) * math.atan(math.sqrt(lam_g / (a * b_abs)))


# --------------------------------------------------------------------------
# prototype
# --------------------------------------------------------------------------
def cheb_g(n, ripple_db):
    """Chebyshev lowpass prototype g0..g(n+1)  (ref. [1] ch.4, [4])."""
    beta = math.log(1.0 / math.tanh(ripple_db / 17.37))
    gamma = math.sinh(beta / (2 * n))
    A = [math.sin((2 * k - 1) * math.pi / (2 * n)) for k in range(1, n + 1)]
    B = [gamma ** 2 + math.sin(k * math.pi / n) ** 2 for k in range(1, n + 1)]
    g = [1.0, 2 * A[0] / gamma]
    for k in range(2, n + 1):
        g.append(4 * A[k - 2] * A[k - 1] / (B[k - 2] * g[k - 1]))
    g.append(1.0 if n % 2 else 1.0 / math.tanh(beta / 4) ** 2)
    return g


def ripple_from_rl(rl_db):
    return -10 * math.log10(1 - 10 ** (-rl_db / 10))


# --------------------------------------------------------------------------
# analysis (cascade of shunt susceptances and TE10 line sections)
# --------------------------------------------------------------------------
def sparams(freqs_hz, a_m, d_m, L_m):
    """S11, S21 of n+1 irises (openings d_m) separated by n lines (centre-to-centre L_m)."""
    f = np.asarray(freqs_hz, float)
    lg = guide_wavelength(f, a_m)
    beta = 2 * np.pi / lg
    N = f.size
    T = np.zeros((N, 2, 2), complex)
    T[:, 0, 0] = 1
    T[:, 1, 1] = 1
    for i in range(len(d_m)):
        S = np.zeros((N, 2, 2), complex)
        S[:, 0, 0] = 1
        S[:, 1, 1] = 1
        S[:, 1, 0] = 1j * iris_susceptance(d_m[i], a_m, lg)
        T = T @ S
        if i < len(L_m):
            th = beta * L_m[i]
            M = np.zeros((N, 2, 2), complex)
            M[:, 0, 0] = np.cos(th)
            M[:, 1, 1] = np.cos(th)
            M[:, 0, 1] = 1j * np.sin(th)
            M[:, 1, 0] = 1j * np.sin(th)
            T = T @ M
    A, B, C, D = T[:, 0, 0], T[:, 0, 1], T[:, 1, 0], T[:, 1, 1]
    den = A + B + C + D
    return (A + B - C - D) / den, 2.0 / den


def design_sparams(design: FilterDesign, freqs_hz):
    return sparams(freqs_hz, design.a, np.array(design.d_mm) * 1e-3,
                   np.array(design.L_center_mm) * 1e-3)


def _db(x):
    return 20 * np.log10(np.abs(x) + 1e-12)


# --------------------------------------------------------------------------
# synthesis
# --------------------------------------------------------------------------
def _analysis_range(spec, fc, bw):
    f1, f2 = spec.f1_ghz * 1e9, spec.f2_ghz * 1e9
    lo_ref = min(f1, (spec.stop_lo_ghz or spec.f1_ghz) * 1e9)
    hi_ref = max(f2, (spec.stop_hi_ghz or spec.f2_ghz) * 1e9)
    lo = max(1.03 * fc, lo_ref - bw)
    hi = min(1.98 * fc, hi_ref + bw)
    return lo, hi


def design_filter(spec: FilterSpec) -> FilterDesign:
    warn: List[str] = []
    f1, f2 = spec.f1_ghz * 1e9, spec.f2_ghz * 1e9
    if f2 <= f1:
        raise ValueError("Upper passband edge must be above the lower edge.")
    bw = f2 - f1

    # ---- waveguide -------------------------------------------------------
    f_lo_all = min(f1, (spec.stop_lo_ghz or spec.f1_ghz) * 1e9)
    f_hi_all = max(f2, (spec.stop_hi_ghz or spec.f2_ghz) * 1e9)
    if spec.waveguide == "Custom":
        if spec.a_mm <= 0 or spec.b_mm <= 0:
            raise ValueError("Custom waveguide needs a and b > 0.")
        a_mm, b_mm, wg_name = spec.a_mm, spec.b_mm, "Custom"
    else:
        wg_name = (pick_waveguide(f_lo_all, f_hi_all, 0.5 * (f1 + f2))
                   if spec.waveguide == "Auto" else spec.waveguide)
        a_mm, b_mm = WR_TABLE[wg_name]
    a = a_mm * 1e-3
    fc = C0 / (2 * a)
    if f_lo_all <= 1.05 * fc:
        raise ValueError(f"Band too close to {wg_name} cutoff ({fc/1e9:.3f} GHz). Use a larger guide.")
    if f_lo_all < 1.2 * fc:
        warn.append(f"Lowest frequency is only {f_lo_all/fc:.2f} x fc: strong dispersion, high loss.")
    if f_hi_all > 1.9 * fc:
        warn.append(f"Highest frequency is {f_hi_all/fc:.2f} x fc: close to / beyond TE20 cutoff "
                    f"(2 fc). The TE10-only model becomes unreliable. Use a smaller guide.")

    # ---- band centre / mapping ------------------------------------------
    lg1, lg2 = guide_wavelength(f1, a), guide_wavelength(f2, a)
    lg0 = math.sqrt(lg1 * lg2)
    lam0 = 1.0 / math.sqrt(1.0 / lg0 ** 2 + 1.0 / (2 * a) ** 2)
    f0 = C0 / lam0
    w = (lg1 - lg2) / lg0                      # = r - 1/r, so Omega = +-1 at the edges exactly

    def omega(f):
        lg = guide_wavelength(f, a)
        return abs((lg / lg0 - lg0 / lg) / w)

    # ---- order ----------------------------------------------------------
    lar = ripple_from_rl(spec.rl_db)
    n_req = 0
    stops = []
    if spec.stop_lo_ghz and spec.stop_lo_rej_db:
        stops.append(("low", spec.stop_lo_ghz * 1e9, spec.stop_lo_rej_db))
    if spec.stop_hi_ghz and spec.stop_hi_rej_db:
        stops.append(("high", spec.stop_hi_ghz * 1e9, spec.stop_hi_rej_db))
    for side, fs, rej in stops:
        if (side == "low" and fs >= f1) or (side == "high" and fs <= f2):
            raise ValueError(f"The {side} stopband frequency lies inside/behind the passband edge.")
        Om = omega(fs)
        n_side = math.ceil(math.acosh(math.sqrt((10 ** (rej / 10) - 1) / (10 ** (lar / 10) - 1)))
                           / math.acosh(Om))
        n_req = max(n_req, n_side)
    if spec.order and spec.order > 0:
        n = int(spec.order)
        if n_req > n:
            warn.append(f"Requested order {n} is below the {n_req} needed for the stopband spec.")
    else:
        n = n_req if n_req else 5
        if not n_req:
            warn.append("No stopband spec given: defaulted to order 5.")
    n = max(n, 3)
    if n % 2 == 0:
        n += 1
        warn.append("Even Chebyshev orders need unequal terminations; order raised to the next odd value.")
    if n > 15:
        raise ValueError(f"Required order {n} is impractical (>15). Relax the spec or widen the transition.")

    # ---- inverter synthesis (ref. [1] ch.8) -----------------------------
    g = cheb_g(n, lar)
    k = np.zeros(n + 1)
    k[0] = math.sqrt(math.pi * w / (2 * g[0] * g[1]))
    for j in range(1, n):
        k[j] = (math.pi * w / 2) / math.sqrt(g[j] * g[j + 1])
    k[n] = math.sqrt(math.pi * w / (2 * g[n] * g[n + 1]))
    if np.any(k >= 0.98):
        raise ValueError("Fractional bandwidth is too large for iris-coupled cavities "
                         "(inverter value >= 1). Reduce the bandwidth or use a different topology.")
    # shunt inductive iris + two -phi/2 lines == K inverter:  |b| = (1-K^2)/K,  phi/2 = 0.5*atan(2/|b|)
    b_abs = (1 - k ** 2) / k
    d = np.array([iris_opening_from_b(bb, a, lg0) for bb in b_abs])
    th = np.array([math.pi - 0.5 * (math.atan(2 / b_abs[j - 1]) + math.atan(2 / b_abs[j]))
                   for j in range(1, n + 1)])
    L = th * lg0 / (2 * math.pi)

    # ---- refinement ------------------------------------------------------
    optimized = False
    f_lo_an, f_hi_an = _analysis_range(spec, fc, bw)
    if spec.optimize:
        d, L, optimized = _refine(spec, a, d, L, f1, f2, f_lo_an, f_hi_an, stops, warn)

    # ---- production numbers ---------------------------------------------
    t = spec.iris_t_mm * 1e-3
    L_face = L - t
    if np.any(L_face <= 0.2e-3):
        warn.append("Some cavity lengths (face to face) are < 0.2 mm: reduce iris thickness or use another guide.")
    if np.any(d < 0.1 * a):
        warn.append("Some iris openings are < 0.1 a: very narrow slots, high sensitivity and weak model accuracy.")
    total = float(np.sum(L) + t)

    # ---- loss estimate (refs [3], [4]) ------------------------------------
    rs = math.sqrt(math.pi * f0 * MU0 / spec.sigma)
    kk = 2 * math.pi * f0 / C0
    dd = float(np.mean(L))
    b = b_mm * 1e-3
    qu = ((kk * a * dd) ** 3 * b * ETA0 / (2 * math.pi ** 2 * rs)) / (
        2 * a ** 3 * b + 2 * b * dd ** 3 + a ** 3 * dd + a * dd ** 3)
    fbw = bw / f0
    il = 4.343 * sum(g[1:n + 1]) / (fbw * qu)

    des = FilterDesign(
        spec=spec, wg_name=wg_name, a_mm=a_mm, b_mm=b_mm, f0_ghz=f0 / 1e9, fc_ghz=fc / 1e9,
        lam_g0_mm=lg0 * 1e3, order=n, g=list(g), k_inv=list(k),
        d_mm=list(d * 1e3), L_center_mm=list(L * 1e3), L_face_mm=list(L_face * 1e3),
        t_mm=spec.iris_t_mm, total_length_mm=total * 1e3, fbw=fbw, q_unloaded=qu,
        est_il_db=il, optimized=optimized, warnings=warn)
    des.check = check_spec(des, f_lo_an, f_hi_an)
    for msg in des.check.get("messages", []):
        des.warnings.append(msg)
    return des


def _refine(spec, a, d0, L0, f1, f2, f_lo_an, f_hi_an, stops, warn):
    """Least-squares tuning of irises/cavities against the spec masks using the full model."""
    rl_t = spec.rl_db + 0.8
    F_pb = np.linspace(f1, f2, 61)
    F_sb, rej_sb = [], []
    for side, fs, rej in stops:
        if side == "low":
            fr = np.linspace(f_lo_an, fs, 41)
        else:
            fr = np.linspace(fs, f_hi_an, 41)
        F_sb.append(fr)
        rej_sb.append(np.full(fr.size, rej + 0.5))
    F_sb = np.concatenate(F_sb) if F_sb else np.array([])
    rej_sb = np.concatenate(rej_sb) if rej_sb else np.array([])
    F_all = np.concatenate([F_pb, F_sb])
    npb = F_pb.size
    n1 = len(d0)
    x0 = np.concatenate([d0 / a, L0 / L0.mean()])

    def unpack(x):
        return x[:n1] * a, x[n1:] * L0.mean()

    def resid(x):
        d, L = unpack(x)
        s11, s21 = sparams(F_all, a, d, L)
        r_pb = np.maximum(0.0, _db(s11[:npb]) + rl_t)
        r_sb = np.maximum(0.0, _db(s21[npb:]) + rej_sb) if F_sb.size else np.array([])
        reg = 1e-5 * (x - x0)
        return np.concatenate([r_pb, r_sb, reg])

    lb = np.concatenate([np.full(n1, 0.04), np.full(n1 - 1, 0.6)]) * np.concatenate([np.ones(n1), np.ones(n1 - 1) * 1.0])
    ub = np.concatenate([np.full(n1, 0.96), np.full(n1 - 1, 1.4)])
    lb = np.minimum(lb, x0 - 1e-6)
    ub = np.maximum(ub, x0 + 1e-6)
    try:
        r0 = np.sum(resid(x0) ** 2)
        x, best = x0.copy(), r0
        xbest = x0.copy()
        for _ in range(4):                      # restarts: hinge residuals converge slowly near the mask
            sol = least_squares(resid, x, bounds=(lb, ub), x_scale=0.02, max_nfev=600,
                                ftol=1e-12, xtol=1e-12, gtol=1e-12, diff_step=1e-5)
            x = sol.x
            r = np.sum(sol.fun ** 2)
            if r < best:
                best, xbest = r, x.copy()
            if r < 1e-6:
                break
        if best <= r0:
            d, L = unpack(xbest)
            return d, L, True
    except Exception as exc:  # pragma: no cover
        warn.append(f"Refinement failed ({exc}); showing the analytic starting design.")
    return d0, L0, False


# --------------------------------------------------------------------------
# spec check / tolerance
# --------------------------------------------------------------------------
def check_spec(design: FilterDesign, f_lo_an=None, f_hi_an=None):
    spec = design.spec
    a = design.a
    d = np.array(design.d_mm) * 1e-3
    L = np.array(design.L_center_mm) * 1e-3
    f1, f2 = spec.f1_ghz * 1e9, spec.f2_ghz * 1e9
    fc = design.fc_ghz * 1e9
    if f_lo_an is None:
        f_lo_an, f_hi_an = _analysis_range(spec, fc, f2 - f1)
    msgs = []
    out = {}
    Fp = np.linspace(f1, f2, 401)
    s11, _ = sparams(Fp, a, d, L)
    out["worst_rl_db"] = float(-np.max(_db(s11)))
    if out["worst_rl_db"] < spec.rl_db - 0.05:
        msgs.append(f"In-band return loss {out['worst_rl_db']:.1f} dB is below the {spec.rl_db:.1f} dB spec.")
    if spec.stop_lo_ghz and spec.stop_lo_rej_db:
        F = np.linspace(f_lo_an, spec.stop_lo_ghz * 1e9, 201)
        _, s21 = sparams(F, a, d, L)
        out["lo_rej_db"] = float(-np.max(_db(s21)))
        if out["lo_rej_db"] < spec.stop_lo_rej_db - 0.05:
            msgs.append(f"Lower-stopband rejection {out['lo_rej_db']:.1f} dB misses the "
                        f"{spec.stop_lo_rej_db:.1f} dB spec.")
    if spec.stop_hi_ghz and spec.stop_hi_rej_db:
        F = np.linspace(spec.stop_hi_ghz * 1e9, f_hi_an, 201)
        _, s21 = sparams(F, a, d, L)
        out["hi_rej_db"] = float(-np.max(_db(s21)))
        if out["hi_rej_db"] < spec.stop_hi_rej_db - 0.05:
            msgs.append(f"Upper-stopband rejection {out['hi_rej_db']:.1f} dB misses the "
                        f"{spec.stop_hi_rej_db:.1f} dB spec.")
    out["messages"] = msgs
    return out


def tolerance_analysis(design: FilterDesign, tol_d_mm=0.02, tol_L_mm=0.02,
                       n_trials=300, seed=1, nkeep=40):
    """Monte-Carlo manufacturing tolerance study (uniform +-tol on every d and L)."""
    rng = np.random.default_rng(seed)
    a = design.a
    d0 = np.array(design.d_mm) * 1e-3
    L0 = np.array(design.L_center_mm) * 1e-3
    f1, f2 = design.spec.f1_ghz * 1e9, design.spec.f2_ghz * 1e9
    bw = f2 - f1
    F = np.linspace(f1 - 0.5 * bw, f2 + 0.5 * bw, 301)
    inb = (F >= f1) & (F <= f2)
    worst, keep = [], []
    for i in range(n_trials):
        d = d0 + rng.uniform(-1, 1, d0.size) * tol_d_mm * 1e-3
        L = L0 + rng.uniform(-1, 1, L0.size) * tol_L_mm * 1e-3
        s11, _ = sparams(F, a, d, L)
        s = _db(s11)
        worst.append(-np.max(s[inb]))
        if i < nkeep:
            keep.append(s)
    worst = np.array(worst)
    return {
        "freqs_ghz": F / 1e9, "curves_db": np.array(keep), "worst_rl": worst,
        "yield_spec": float(np.mean(worst >= design.spec.rl_db)),
        "yield_15dB": float(np.mean(worst >= 15.0)),
        "yield_10dB": float(np.mean(worst >= 10.0)),
        "p05_rl": float(np.percentile(worst, 5)),
        "median_rl": float(np.median(worst)),
    }


# --------------------------------------------------------------------------
# geometry + export
# --------------------------------------------------------------------------
def geometry(design: FilterDesign, stub_mm=None):
    """Iris centre positions x_i [mm] (iris 0 at x=0) and port stub length."""
    xs = np.concatenate([[0.0], np.cumsum(design.L_center_mm)])
    stub = design.a_mm if stub_mm is None else stub_mm
    return xs, stub


def production_rows(design: FilterDesign):
    xs, _ = geometry(design)
    rows = []
    n = design.order
    for i in range(n + 1):
        rows.append({"item": f"Iris {i}", "opening_d_mm": design.d_mm[i],
                     "web_width_mm": (design.a_mm - design.d_mm[i]) / 2,
                     "thickness_mm": design.t_mm, "centre_pos_mm": xs[i]})
        if i < n:
            rows.append({"item": f"Cavity {i + 1}", "length_face_to_face_mm": design.L_face_mm[i],
                         "length_centre_to_centre_mm": design.L_center_mm[i],
                         "inner_a_mm": design.a_mm, "inner_b_mm": design.b_mm})
    return rows


def to_csv(design: FilterDesign, path: str):
    keys = ["item", "opening_d_mm", "web_width_mm", "thickness_mm", "centre_pos_mm",
            "length_face_to_face_mm", "length_centre_to_centre_mm", "inner_a_mm", "inner_b_mm"]
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        for r in production_rows(design):
            w.writerow({k: (f"{v:.4f}" if isinstance(v, float) else v) for k, v in r.items()})


def to_json(design: FilterDesign, path: str):
    d = asdict(design)
    with open(path, "w") as fh:
        json.dump(d, fh, indent=2)


def to_dxf(design: FilterDesign, path: str):
    """H-plane (top-view) outline of the air void: polyline per half, in mm.  Needs `ezdxf`."""
    import ezdxf
    xs, stub = geometry(design)
    a, t = design.a_mm, design.t_mm
    top = [(-stub, a / 2)]
    for i, xc in enumerate(xs):
        dh = design.d_mm[i] / 2
        top += [(xc - t / 2, a / 2), (xc - t / 2, dh), (xc + t / 2, dh), (xc + t / 2, a / 2)]
    top.append((xs[-1] + stub, a / 2))
    bot = [(x, -y) for x, y in top]
    pts = top + bot[::-1]
    doc = ezdxf.new("R2010", setup=True)
    doc.units = ezdxf.units.MM
    msp = doc.modelspace()
    msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "VOID_HPLANE"})
    for i, xc in enumerate(xs):
        msp.add_text(f"d{i}={design.d_mm[i]:.3f}", dxfattribs={"height": max(a / 25, 0.3)}).set_placement(
            (xc, a / 2 + a / 10))
    doc.saveas(path)
