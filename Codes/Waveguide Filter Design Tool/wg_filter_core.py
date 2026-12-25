"""
wg_filter_core.py
=================
GUI-independent engine for designing direct-coupled-cavity (inductive-iris)
rectangular waveguide bandpass filters.

Quick use
---------
    import wg_filter_core as wg
    spec = wg.FilterSpec(f1_ghz=9.5, f2_ghz=10.5, rl_db=20,
                         stop_lo_ghz=8.8, stop_lo_rej_db=40,
                         stop_hi_ghz=11.2, stop_hi_rej_db=40,
                         iris_t_mm=1.0, corner_r_mm=1.5)
    design = wg.design_filter(spec)
    print(wg.report(design))
    wg.to_dxf(design, "filter.dxf")

Flow
----
 spec (passband, return loss, stopband points, waveguide, iris thickness, cutter radius)
   -> Chebyshev prototype (order from the stopband spec, odd or even)
   -> impedance-inverter values (Matthaei/Young/Jones, ch. 8)
   -> iris openings and cavity lengths from the full-wave iris model (wg_mode_matching.py)
   -> least-squares refinement of the whole filter against the spec
   -> rounding to workshop dimensions, then a final check of the rounded filter
   -> loss, spurious passband, thermal drift, tolerance (Monte-Carlo) study, exports

What the model covers
---------------------
* Full-wave (mode matching) for this shape: iris thickness, milled corner radius and the interaction
  of neighbouring irises.  It was compared with a separate finite-element solution of whole filters;
  the two agreed to within about 1 MHz at 10 GHz.
* Wall loss is an estimate: the theoretical Q of the cavities times `q_factor`, because real
  surfaces, joints and plating always lose more than the theory says.
* Not covered: tuning screws, flanges and joints, misalignment between the two halves, irises that
  are off centre.  Check anything of that kind in a general EM solver.

References
----------
The methods are standard microwave-filter theory; no third-party code was copied.
Equation/page numbers are deliberately not quoted - check them in your own edition.

[1] G. L. Matthaei, L. Young, E. M. T. Jones, "Microwave Filters, Impedance-Matching
    Networks, and Coupling Structures", McGraw-Hill, 1964 (reprint Artech House, 1980).
    - Chebyshev low-pass prototype g-values (ch. 4)
    - Direct-coupled-cavity waveguide filters: guide-wavelength frequency mapping and
      impedance-inverter values K/Z0 (ch. 8)
[2] J. Uher, J. Bornemann, U. Rosenberg, "Waveguide Components for Antenna Feed Systems:
    Theory and CAD", Artech House, 1993.  Mode matching for waveguide irises and steps.
[3] S. B. Cohn, "Direct-Coupled-Resonator Filters", Proc. IRE, vol. 45, no. 2, pp. 187-196,
    Feb. 1957. Direct-coupled resonator filter theory.
[4] D. M. Pozar, "Microwave Engineering", 4th ed., Wiley, 2012.
    Rectangular-waveguide TE10 relations (cutoff, guide wavelength), the unloaded Q of a
    TE10l rectangular cavity, surface resistance, and the Chebyshev order/ripple relations.
[5] Standard rectangular waveguide inner dimensions (WR-xx table): EIA RS-261 / IEC 60153-2
    (and MIL-DTL-85); conductivities and expansion coefficients are typical handbook values -
    use your supplier's data.

Third-party libraries used: numpy, scipy, ezdxf (optional, DXF export).
Check their licences when you publish.

Disclaimer
----------
Design aid only.  Verify with a general EM solver and measurement before manufacturing.
Provided "as is" without warranty.
"""
from __future__ import annotations

import csv
import json
import math
import struct
from dataclasses import asdict, dataclass, field, fields
from functools import lru_cache
from typing import List, Optional

import numpy as np
from scipy.optimize import least_squares, linprog

import wg_mode_matching as mm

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

# thermal expansion [ppm/K]
EXPANSION = {
    "Aluminium 6061": 23.6,
    "Aluminium (pure)": 23.1,
    "Copper": 16.5,
    "Brass": 20.0,
    "Silver": 18.9,
    "Invar (plated)": 1.3,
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
    iris_t_mm: float = 1.0             # iris thickness
    sigma: float = 2.5e7               # wall conductivity [S/m]
    optimize: bool = True
    corner_r_mm: float = 0.0           # radius the milling cutter leaves in the cavity corners
    round_mm: float = 0.0              # round openings and lengths to this step, 0 = do not round
    q_factor: float = 0.7              # achieved Q / theoretical Q (surface finish, joints)
    expansion_ppm: float = 23.6        # thermal expansion of the body [ppm/K]
    margin_db: float = 0.5             # aim this much above rl_db, to leave room for tolerances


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
    k_inv: List[float]                 # K/Z0 of the n+1 inverters
    d_mm: List[float]                  # n+1 iris openings
    L_center_mm: List[float]           # n cavity lengths, iris-centre to iris-centre
    L_face_mm: List[float]             # n cavity lengths, iris-face to iris-face (machining)
    t_mm: float
    total_length_mm: float             # outer face of iris 0 to outer face of iris n
    fbw: float
    q_unloaded: float                  # theoretical Q of the cavities
    est_il_db: float                   # insertion loss at band centre
    optimized: bool = False
    warnings: List[str] = field(default_factory=list)
    check: dict = field(default_factory=dict)
    r_mm: float = 0.0
    q_used: float = 0.0                # Q used for the loss estimate
    il_max_db: float = 0.0             # highest insertion loss inside the passband
    spurious_ghz: Optional[float] = None   # start of the next passband (None: none found)
    spurious_searched_ghz: float = 0.0     # the search went up to this frequency
    drift_mhz_per_k: float = 0.0
    stop_hi_holds_ghz: Optional[float] = None  # the upper rejection is kept up to here (None: to the end)

    @property
    def a(self):
        return self.a_mm * 1e-3

    @property
    def ok(self):
        return not self.check.get("messages")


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
# analysis
# --------------------------------------------------------------------------
@lru_cache(maxsize=16)
def _table(a_um, t_um, r_um):
    return mm.IrisTable(a_um * 1e-6, t_um * 1e-6, r_um * 1e-6)


def iris_table(a_m, t_m, r_m):
    """Full-wave iris data for one guide width, thickness and corner radius (cached)."""
    return _table(round(a_m * 1e6, 3), round(t_m * 1e6, 3), round(r_m * 1e6, 3))


def sparams(freqs_hz, a_m, d_m, L_face_m, t_m, r_m=0.0, q=None):
    """S11, S21 of n+1 irises (openings d_m) separated by n cavities (face-to-face lengths)."""
    return iris_table(a_m, t_m, r_m).filter(np.asarray(freqs_hz, float), d_m, L_face_m, q)


def design_sparams(design: FilterDesign, freqs_hz, lossy=False):
    """Response of a design.  Reference planes are the outer faces of the first and last iris."""
    return sparams(freqs_hz, design.a, np.array(design.d_mm) * 1e-3, np.array(design.L_face_mm) * 1e-3,
                   design.t_mm * 1e-3, design.r_mm * 1e-3, design.q_used if lossy else None)


def group_delay_ns(design: FilterDesign, freqs_hz):
    """Delay between the outer iris faces."""
    f = np.asarray(freqs_hz, float)
    df = 1e-6 * f
    s21 = design_sparams(design, np.concatenate([f - df, f + df]))[1]
    return -np.angle(s21[f.size:] / s21[:f.size]) / (4 * np.pi * df) * 1e9


def usable_range_ghz(design: FilterDesign):
    """Frequencies the analysis can handle: from just above TE10 cutoff to just below TE30 cutoff."""
    lo, hi = mm.IrisTable.band(design.a)
    return lo / 1e9, hi / 1e9


def _db(x):
    return 20 * np.log10(np.abs(x) + 1e-12)


# --------------------------------------------------------------------------
# synthesis
# --------------------------------------------------------------------------
def _analysis_range(spec, fc, bw):
    f1, f2 = spec.f1_ghz * 1e9, spec.f2_ghz * 1e9
    lo_ref = min(f1, (spec.stop_lo_ghz or spec.f1_ghz) * 1e9)
    hi_ref = max(f2, (spec.stop_hi_ghz or spec.f2_ghz) * 1e9)
    return max(1.06 * fc, lo_ref - bw), min(2.8 * fc, hi_ref + bw)


def _stops(spec):
    out = []
    if spec.stop_lo_ghz and spec.stop_lo_rej_db:
        out.append(("lower", spec.stop_lo_ghz * 1e9, spec.stop_lo_rej_db))
    if spec.stop_hi_ghz and spec.stop_hi_rej_db:
        out.append(("upper", spec.stop_hi_ghz * 1e9, spec.stop_hi_rej_db))
    return out


def _validate(spec):
    if not spec.f1_ghz > 0:
        raise ValueError("The passband edges must be above 0 GHz.")
    if spec.f2_ghz <= spec.f1_ghz:
        raise ValueError("The upper passband edge must be above the lower edge.")
    if not 5 <= spec.rl_db <= 40:
        raise ValueError("Enter a return loss from 5 to 40 dB.")
    if spec.iris_t_mm <= 0:
        raise ValueError("The iris thickness must be above 0 mm.")
    if spec.corner_r_mm < 0 or spec.round_mm < 0:
        raise ValueError("The corner radius and the rounding step cannot be negative.")
    if not 0 < spec.q_factor <= 1:
        raise ValueError("The achieved Q must be above 0 and at most 100 % of the theoretical Q.")
    if not 0 <= spec.margin_db <= 10:
        raise ValueError("Enter a design margin from 0 to 10 dB.")
    if spec.order < 0 or spec.order == 1 or spec.order > 15:
        raise ValueError("Enter an order from 2 to 15, or 0 to choose it automatically.")
    for side, fs, rej in _stops(spec):
        inside = fs >= spec.f1_ghz * 1e9 if side == "lower" else fs <= spec.f2_ghz * 1e9
        if inside:
            raise ValueError(f"The {side} stopband must start outside the passband.")
        if not 0 < rej <= 120:
            raise ValueError(f"Enter a rejection from 0 to 120 dB for the {side} stopband.")


def design_filter(spec: FilterSpec) -> FilterDesign:
    """Design a filter.  With an automatic order, cavities are added if the first try misses the spec."""
    _validate(spec)
    if spec.order or not _stops(spec) or not spec.optimize:
        return _cross_check(_design_once(spec, 0, False))
    best, n, last = None, _theory_order(spec), None
    for extra in range(4):
        if n + extra > 15:
            break
        des = _design_once(spec, n + extra, extra < 3)
        if des is None:
            continue
        if des.ok:
            return _cross_check(des)
        miss = _shortfall(des)
        if best is None or miss < best[0] - 0.05:
            best = miss, des
        elif last is not None and miss >= last:
            break                                # more cavities no longer help
        last = miss
    return _cross_check(best[1] if best else _design_once(spec, n, False))


def _cross_check(design):
    """The design uses tabulated iris data.  Solve the final filter once more without the table."""
    s = design.spec
    f = np.linspace(s.f1_ghz, s.f2_ghz, 41) * 1e9
    direct = mm.filter_sparams(f, design.a, np.array(design.d_mm) * 1e-3, np.array(design.L_face_mm) * 1e-3,
                               design.t_mm * 1e-3, design.r_mm * 1e-3)
    if np.abs(direct[0] - design_sparams(design, f)[0]).max() > 0.02:
        design.warnings.append("A second calculation gives a slightly different response. "
                               "Check this design in a general EM solver.")
    return design


def _shortfall(design):
    """Largest number of dB by which a design misses its spec."""
    s, c = design.spec, design.check
    out = [s.rl_db - c["worst_rl_db"]]
    if "lo_rej_db" in c:
        out.append(s.stop_lo_rej_db - c["lo_rej_db"])
    if "hi_rej_db" in c:
        out.append(s.stop_hi_rej_db - c["hi_rej_db"])
    return max(out)


def _guide(spec):
    """Waveguide name, inside size [mm], and the lowest and highest frequency of the spec [Hz]."""
    f_lo = min(spec.f1_ghz, spec.stop_lo_ghz or spec.f1_ghz) * 1e9
    f_hi = max(spec.f2_ghz, spec.stop_hi_ghz or spec.f2_ghz) * 1e9
    if spec.waveguide == "Custom":
        if spec.a_mm <= 0 or spec.b_mm <= 0:
            raise ValueError("A custom waveguide needs a width and a height above 0 mm.")
        return "Custom", spec.a_mm, spec.b_mm, f_lo, f_hi
    name = spec.waveguide
    if name == "Auto":
        name = pick_waveguide(f_lo, f_hi, 0.5e9 * (spec.f1_ghz + spec.f2_ghz))
    return (name, *WR_TABLE[name], f_lo, f_hi)


def _theory_order(spec):
    """Order an ideal Chebyshev filter needs for the stopband spec."""
    _, a_mm, _, f_lo, _ = _guide(spec)
    a = a_mm * 1e-3
    fc = C0 / (2 * a)
    if min(f_lo, spec.f1_ghz * 1e9) <= 1.08 * fc:
        return 2                                 # refused later, with a clear message
    lg1, lg2 = guide_wavelength(spec.f1_ghz * 1e9, a), guide_wavelength(spec.f2_ghz * 1e9, a)
    lg0, lar = math.sqrt(lg1 * lg2), ripple_from_rl(spec.rl_db + spec.margin_db)
    w, need = (lg1 - lg2) / lg0, 2
    for _, fs, rej in _stops(spec):
        lg = guide_wavelength(fs, a)
        om = abs((lg / lg0 - lg0 / lg) / w)
        x = math.sqrt(max(1.0, (10 ** (rej / 10) - 1) / (10 ** (lar / 10) - 1)))
        need = max(need, math.ceil(math.acosh(x) / math.acosh(om) - 0.02))
    return need


def _design_once(spec, n_try, grow):
    warn: List[str] = []
    f1, f2 = spec.f1_ghz * 1e9, spec.f2_ghz * 1e9
    bw = f2 - f1
    stops = _stops(spec)

    # ---- waveguide -------------------------------------------------------
    wg_name, a_mm, b_mm, f_lo_all, f_hi_all = _guide(spec)
    a = a_mm * 1e-3
    fc = C0 / (2 * a)
    if f_lo_all <= 1.08 * fc:
        raise ValueError(f"The band is too close to the {wg_name} cutoff ({fc/1e9:.3f} GHz). Use a larger waveguide.")
    if f2 >= 1.95 * fc:
        raise ValueError(f"The passband reaches the second mode of {wg_name} ({2*fc/1e9:.3f} GHz). "
                         f"Use a smaller waveguide.")
    if f_lo_all < 1.2 * fc:
        warn.append(f"The lowest frequency is only {f_lo_all/fc:.2f} times the cutoff: strong dispersion, high loss.")
    if f_hi_all > 1.9 * fc:
        warn.append(f"The upper stopband goes above the TE20 cutoff ({2*fc/1e9:.2f} GHz). The result holds only "
                    f"while everything is centred; a bend or an off-centre joint can let TE20 through.")

    # ---- band centre / mapping ------------------------------------------
    lg1, lg2 = guide_wavelength(f1, a), guide_wavelength(f2, a)
    lg0 = math.sqrt(lg1 * lg2)
    f0 = C0 * math.sqrt(1.0 / lg0 ** 2 + 1.0 / (2 * a) ** 2)
    w = (lg1 - lg2) / lg0                      # = r - 1/r, so Omega = +-1 at the edges exactly

    # ---- order ----------------------------------------------------------
    lar = ripple_from_rl(spec.rl_db + spec.margin_db)
    if spec.order:
        n = int(spec.order)
        n_req = _theory_order(spec) if stops else 0
        if n_req > n:
            warn.append(f"Order {n} is below the {n_req} that theory asks for with this spec.")
    elif stops:
        n = n_try or _theory_order(spec)
    else:
        n = 5
        warn.append("No stopband spec given, so order 5 was used.")
    if n > 15:
        raise ValueError(f"This spec needs order {n}, which is impractical (more than 15). "
                         f"Relax the rejection or move the stopband edges outwards.")

    # ---- inverters (ref. [1] ch. 8); valid for odd and even orders ---------
    g = cheb_g(n, lar)
    k = np.zeros(n + 1)
    k[0] = math.sqrt(math.pi * w / (2 * g[0] * g[1]))
    for j in range(1, n):
        k[j] = (math.pi * w / 2) / math.sqrt(g[j] * g[j + 1])
    k[n] = math.sqrt(math.pi * w / (2 * g[n] * g[n + 1]))
    if np.any(k >= 0.98):
        raise ValueError("The bandwidth is too large for iris-coupled cavities. "
                         "Reduce it or use a different type of filter.")

    # ---- dimensions from the full-wave iris model -------------------------
    t, r = spec.iris_t_mm * 1e-3, spec.corner_r_mm * 1e-3
    if t > 0.5 * lg0 / 2:
        raise ValueError("The irises are thicker than half a cavity. Use thinner irises.")
    if r > 0.25 * a:
        raise ValueError(f"The corner radius is too large for {wg_name}. Keep it below {a_mm/4:.1f} mm.")
    table = iris_table(a, t, r)
    d, phase = table.openings_for(k, f0)
    L = (math.pi + (phase[:-1] - math.pi) / 2 + (phase[1:] - math.pi) / 2) * lg0 / (2 * math.pi)

    f_lo_an, f_hi_an = _analysis_range(spec, fc, bw)
    tuner = _Tuner(spec, table, a, n, f1, f2, f_lo_an, f_hi_an, stops, lg0, w, L.mean())
    x = tuner.pack(d, L)
    if spec.optimize:
        fit = tuner.chebyshev_fit(x)
        x = min((x, fit), key=tuner.worst)
        if grow and tuner.misses(x)[tuner.F_pb.size:].max(initial=-1) > 6:
            return None                          # far from the rejection asked for: try a higher order
        x = tuner.minimax(x)
    if spec.round_mm > 0:
        x = tuner.rounded(x, spec.round_mm * 1e-3)
    d, L = tuner.unpack(x)

    # ---- workshop checks -------------------------------------------------
    if np.any(L < 0.2e-3):
        raise ValueError("Some cavities come out shorter than 0.2 mm. Use thinner irises or another waveguide.")
    if r > 0 and np.any(L < 2 * r):
        warn.append(f"The shortest cavity ({L.min()*1e3:.2f} mm) is too short for a {2*r*1e3:.1f} mm cutter.")
    if r > 0 and np.any(d < 2 * r):
        warn.append(f"The narrowest opening ({d.min()*1e3:.2f} mm) is too narrow for a {2*r*1e3:.1f} mm cutter.")
    if np.any(d <= 1.01 * table.d_lo) or np.any(d >= 0.995 * table.d_hi):
        warn.append("An iris opening is at the limit of what the tool covers (10 to 92 % of the width).")

    # ---- loss (refs [3], [4]) ---------------------------------------------
    rs = math.sqrt(math.pi * f0 * MU0 / spec.sigma)
    kk = 2 * math.pi * f0 / C0
    dd = float(np.mean(L)) + t
    b = b_mm * 1e-3
    qu = ((kk * a * dd) ** 3 * b * ETA0 / (2 * math.pi ** 2 * rs)) / (
        2 * a ** 3 * b + 2 * b * dd ** 3 + a ** 3 * dd + a * dd ** 3)

    des = FilterDesign(
        spec=spec, wg_name=wg_name, a_mm=a_mm, b_mm=b_mm, f0_ghz=f0 / 1e9, fc_ghz=fc / 1e9,
        lam_g0_mm=lg0 * 1e3, order=n, g=[float(x) for x in g], k_inv=[float(x) for x in k],
        d_mm=_mm(d), L_center_mm=_mm(L + t), L_face_mm=_mm(L),
        t_mm=spec.iris_t_mm, total_length_mm=float(np.sum(L) + (n + 1) * t) * 1e3, fbw=bw / f0,
        q_unloaded=qu, est_il_db=0.0, optimized=spec.optimize, warnings=warn, r_mm=spec.corner_r_mm,
        q_used=qu * spec.q_factor, drift_mhz_per_k=-spec.expansion_ppm * f0 * 1e-12)
    F = np.concatenate([[f0], np.linspace(f1, f2, 201)])
    il = -_db(design_sparams(des, F, lossy=True)[1])
    des.est_il_db, des.il_max_db = float(il[0]), float(il[1:].max())
    des.spurious_ghz, des.spurious_searched_ghz = _find_spurious(des)
    if spec.stop_hi_ghz and spec.stop_hi_rej_db:
        wide = np.linspace(spec.stop_hi_ghz, des.spurious_searched_ghz, 1200) * 1e9
        over = np.where(_db(design_sparams(des, wide)[1]) > -spec.stop_hi_rej_db)[0]
        des.stop_hi_holds_ghz = float(wide[over[0]] / 1e9) if over.size else None
    des.check = check_spec(des, f_lo_an, f_hi_an)
    return des


def _mm(x):
    return [float(round(v * 1e3, 6)) for v in x]


class _Tuner:
    """Fits a symmetric filter to the spec.  Only half of the irises and cavities are free."""

    def __init__(self, spec, table, a, n, f1, f2, f_lo, f_hi, stops, lg0, w, scale):
        self.spec, self.table, self.a, self.n, self.scale = spec, table, a, n, scale
        self.ni, self.nc = (n + 2) // 2, (n + 1) // 2
        self.goal = spec.rl_db + spec.margin_db
        self.F_pb = np.linspace(f1, f2, 12 * n + 1)
        bands = [np.linspace(f_lo, fs, 31) if side == "lower" else np.linspace(fs, f_hi, 31) for side, fs, _ in stops]
        self.F = np.concatenate([self.F_pb] + bands)
        self.rej = np.concatenate([np.full(31, r) for _, _, r in stops]) if stops else np.array([])
        # where an ideal Chebyshev filter has perfect match, and its two band edges
        om = np.cos((2 * np.arange(1, n + 1) - 1) * math.pi / (2 * n)) * w
        ratio = (om + np.sqrt(om ** 2 + 4)) / 2
        self.F_zero = C0 * np.sqrt((ratio / lg0) ** 2 + 1 / (2 * a) ** 2)
        self.F_fit = np.concatenate([self.F_zero, [f1, f2]])
        self.lb = np.concatenate([np.full(self.ni, table.d_lo / a), np.full(self.nc, 0.4)])
        self.ub = np.concatenate([np.full(self.ni, table.d_hi / a), np.full(self.nc, 1.6)])

    def pack(self, d, L):
        x = np.concatenate([d[:self.ni] / self.a, L[:self.nc] / self.scale])
        return np.clip(x, self.lb + 1e-6, self.ub - 1e-6)

    def unpack(self, x):
        d, L = x[:self.ni] * self.a, x[self.ni:] * self.scale
        return (np.concatenate([d, d[:self.n + 1 - self.ni][::-1]]),
                np.concatenate([L, L[:self.n - self.nc][::-1]]))

    def misses(self, x):
        """By how many dB each frequency misses its goal (negative: better than needed)."""
        s11, s21 = self.table.filter(self.F, *self.unpack(x))
        npb = self.F_pb.size
        return np.concatenate([_db(s11[:npb]) + self.goal, _db(s21[npb:]) + self.rej + 0.3])

    def worst(self, x):
        return float(self.misses(x).max())

    def chebyshev_fit(self, x):
        """Put the points of perfect match and the band edges where an ideal filter has them."""
        edge = 10 ** (-self.goal / 20)

        def resid(y):
            s11, _ = self.table.filter(self.F_fit, *self.unpack(y))
            z, e = s11[:-2], np.abs(s11[-2:])
            return np.concatenate([z.real, z.imag, e - edge])
        sol = least_squares(resid, x, bounds=(self.lb, self.ub), x_scale=0.02, diff_step=1e-6,
                            max_nfev=40, ftol=1e-10, xtol=1e-9)
        return sol.x

    def minimax(self, x, rounds=25):
        """Lower the largest miss step by step: linearise, solve a small linear program, repeat."""
        m = self.misses(x)
        reach = 0.01
        for _ in range(rounds):
            if m.max() <= 0 or reach < 1e-5:
                break
            jac = np.empty((m.size, x.size))
            for i in range(x.size):
                y = x.copy()
                y[i] += 1e-6
                jac[:, i] = (self.misses(y) - m) / 1e-6
            use = m > m.max() - 12               # deep nulls are not linear and do not matter
            res = linprog(np.append(np.zeros(x.size), 1.0),
                          A_ub=np.column_stack([jac[use], -np.ones(use.sum())]), b_ub=-m[use],
                          bounds=[(max(l - v, -reach), min(u - v, reach)) for v, l, u in zip(x, self.lb, self.ub)]
                          + [(None, None)], method="highs")
            if res.x is None:
                break
            y = x + res.x[:-1]
            new = self.misses(y)
            if new.max() < m.max() - 1e-4:
                x, m, reach = y, new, min(reach * 1.6, 0.05)
            else:
                reach *= 0.3
        return x

    def rounded(self, x, step):
        """Round to the workshop grid, then try neighbouring grid points that work better."""
        unit = np.concatenate([np.full(self.ni, step / self.a), np.full(self.nc, step / self.scale)])
        k = np.round(x / unit)
        best = self.worst(k * unit)
        for _ in range(6):
            before = best
            for i in range(k.size):
                for move in (1, -1):
                    while best > 0:
                        k[i] += move
                        now = self.worst(k * unit)
                        if now < best - 1e-6:
                            best = now
                        else:
                            k[i] -= move
                            break
            if best <= 0 or before - best < 1e-3:
                break
        return k * unit


def _find_spurious(design, level_db=20.0):
    """First frequency above the passband where the filter lets signals through again."""
    lo, hi = usable_range_ghz(design)
    f = np.linspace(design.spec.f2_ghz, hi, 1500) * 1e9
    s21 = _db(design_sparams(design, f)[1])
    below = np.where(s21 < -level_db - 3)[0]
    if below.size:
        again = np.where(s21[below[0]:] > -level_db)[0]
        if again.size:
            return float(f[below[0] + again[0]] / 1e9), hi
    return None, hi


# --------------------------------------------------------------------------
# spec check / tolerance
# --------------------------------------------------------------------------
def check_spec(design: FilterDesign, f_lo_an=None, f_hi_an=None):
    """Compare the final (rounded) filter with the spec."""
    spec = design.spec
    f1, f2 = spec.f1_ghz * 1e9, spec.f2_ghz * 1e9
    if f_lo_an is None:
        f_lo_an, f_hi_an = _analysis_range(spec, design.fc_ghz * 1e9, f2 - f1)
    stops = _stops(spec)
    parts = [np.linspace(f1, f2, max(121, 20 * design.order + 1))]
    parts += [np.linspace(f_lo_an, fs, 41) if side == "lower" else np.linspace(fs, f_hi_an, 41)
              for side, fs, _ in stops]
    s11, s21 = design_sparams(design, np.concatenate(parts))
    msgs, out, pos = [], {}, parts[0].size
    out["worst_rl_db"] = float(-np.max(_db(s11[:pos])))
    if out["worst_rl_db"] < spec.rl_db - 0.05:
        msgs.append(f"Return loss in the passband is {out['worst_rl_db']:.1f} dB, below the {spec.rl_db:g} dB asked for.")
    for (side, _, rej), part in zip(stops, parts[1:]):
        got = float(-np.max(_db(s21[pos:pos + part.size])))
        pos += part.size
        out["lo_rej_db" if side == "lower" else "hi_rej_db"] = got
        if got < rej - 0.05:
            msgs.append(f"Rejection in the {side} stopband is {got:.1f} dB, below the {rej:g} dB asked for.")
    out["messages"] = msgs
    return out


def tolerance_analysis(design: FilterDesign, tol_d_mm=0.02, tol_L_mm=0.02,
                       n_trials=300, seed=1, nkeep=40):
    """Monte-Carlo manufacturing tolerance study (uniform +-tol on every opening and length)."""
    if tol_d_mm < 0 or tol_L_mm < 0:
        raise ValueError("Tolerances cannot be negative.")
    rng = np.random.default_rng(seed)
    d0, L0 = np.array(design.d_mm) * 1e-3, np.array(design.L_face_mm) * 1e-3
    f1, f2 = design.spec.f1_ghz * 1e9, design.spec.f2_ghz * 1e9
    bw = f2 - f1
    lo, hi = (x * 1e9 for x in usable_range_ghz(design))
    F = np.linspace(max(lo, f1 - 0.5 * bw), min(hi, f2 + 0.5 * bw), 241)
    inb = (F >= f1) & (F <= f2)
    table = iris_table(design.a, design.t_mm * 1e-3, design.r_mm * 1e-3)
    worst, keep = [], []
    for i in range(n_trials):
        d = np.clip(d0 + rng.uniform(-1, 1, d0.size) * tol_d_mm * 1e-3, table.d_lo, table.d_hi)
        L = L0 + rng.uniform(-1, 1, L0.size) * tol_L_mm * 1e-3
        s = _db(table.filter(F, d, L)[0])
        worst.append(-np.max(s[inb]))
        if i < nkeep:
            keep.append(s)
    worst = np.array(worst)
    return {
        "freqs_ghz": F / 1e9, "curves_db": np.array(keep), "worst_rl": worst,
        "yield_spec": float(np.mean(worst >= design.spec.rl_db - 0.05)),
        "yield_15dB": float(np.mean(worst >= 15.0)),
        "yield_10dB": float(np.mean(worst >= 10.0)),
        "p05_rl": float(np.percentile(worst, 5)),
        "median_rl": float(np.median(worst)),
    }


# --------------------------------------------------------------------------
# geometry
# --------------------------------------------------------------------------
def geometry(design: FilterDesign, stub_mm=None):
    """Iris centre positions x_i [mm] (iris 0 at x=0) and port stub length."""
    xs = np.concatenate([[0.0], np.cumsum(design.L_center_mm)])
    stub = design.a_mm if stub_mm is None else stub_mm
    return xs, stub


def half_outline(design: FilterDesign, stub_mm=None):
    """Upper half of the air region seen from above: [(x, y, bulge), ...] in mm, left to right.
    `bulge` describes the edge that starts at the point, as in DXF: 0 is a straight line,
    otherwise tan(angle / 4) of an arc (negative = clockwise)."""
    xs, stub = geometry(design, stub_mm)
    top, t, r = design.a_mm / 2, design.t_mm, design.r_mm
    out = [(-stub - t / 2, top, 0.0)]
    for xc, d in zip(xs, design.d_mm):
        left, right, h = xc - t / 2, xc + t / 2, top - d / 2
        m = min(h, r)
        if m > 0:
            start = math.asin(min(1.0, (r - m) / r))
            reach, bulge = r * math.cos(start), -math.tan((math.pi / 2 - start) / 4)
            out.append((left - reach, top, bulge))
            out.append((left, top - m, 0.0))
            if h - m > 1e-9:
                out.append((left, d / 2, 0.0))
            if h - m > 1e-9:
                out.append((right, d / 2, 0.0))
            out.append((right, top - m, bulge))
            out.append((right + reach, top, 0.0))
        else:
            out += [(left, top, 0.0), (left, d / 2, 0.0), (right, d / 2, 0.0), (right, top, 0.0)]
    out.append((xs[-1] + stub + t / 2, top, 0.0))
    return out


def half_outline_points(design: FilterDesign, stub_mm=None, arc_steps=8):
    """`half_outline` with every arc replaced by short straight lines: [(x, y), ...]."""
    src, out = half_outline(design, stub_mm), []
    for (x0, y0, b), nxt in zip(src, src[1:] + [None]):
        out.append((x0, y0))
        if b and nxt:
            x1, y1 = nxt[0], nxt[1]
            angle = 4 * math.atan(b)
            cx = (x0 + x1) / 2 - (y1 - y0) / 2 / math.tan(angle / 2)
            cy = (y0 + y1) / 2 + (x1 - x0) / 2 / math.tan(angle / 2)
            for i in range(1, arc_steps):
                c, s = math.cos(angle * i / arc_steps), math.sin(angle * i / arc_steps)
                out.append((cx + (x0 - cx) * c - (y0 - cy) * s, cy + (x0 - cx) * s + (y0 - cy) * c))
    return out


def production_rows(design: FilterDesign):
    xs, _ = geometry(design)
    rows = []
    n = design.order
    for i in range(n + 1):
        rows.append({"item": f"Iris {i}", "opening_d_mm": design.d_mm[i],
                     "web_width_mm": (design.a_mm - design.d_mm[i]) / 2,
                     "thickness_mm": design.t_mm, "centre_pos_mm": float(xs[i])})
        if i < n:
            rows.append({"item": f"Cavity {i + 1}", "length_face_to_face_mm": design.L_face_mm[i],
                         "length_centre_to_centre_mm": design.L_center_mm[i],
                         "inner_a_mm": design.a_mm, "inner_b_mm": design.b_mm})
    return rows


# --------------------------------------------------------------------------
# export
# --------------------------------------------------------------------------
def rejection_note(design: FilterDesign) -> str:
    """How far up the upper stopband reaches.  Every filter of this type has further passbands."""
    s = design.spec
    end = design.stop_hi_holds_ghz
    return (f"{s.stop_hi_rej_db:g} dB holds up to {end:.2f} GHz" if end
            else f"{s.stop_hi_rej_db:g} dB holds up to at least {design.spurious_searched_ghz:.1f} GHz")


def report(design: FilterDesign) -> str:
    """The whole design as plain text."""
    d, s, c = design, design.spec, design.check
    out = ["WAVEGUIDE BANDPASS FILTER", "",
           "Result: " + ("meets the spec" if d.ok else "does not meet the spec")]
    out += ["  " + m for m in c.get("messages", [])]
    out += ["", "Asked for"]
    out.append(f"  Passband            {s.f1_ghz:g} to {s.f2_ghz:g} GHz, return loss {s.rl_db:g} dB")
    if s.stop_lo_ghz and s.stop_lo_rej_db:
        out.append(f"  Lower stopband      {s.stop_lo_rej_db:g} dB below {s.stop_lo_ghz:g} GHz")
    if s.stop_hi_ghz and s.stop_hi_rej_db:
        out.append(f"  Upper stopband      {s.stop_hi_rej_db:g} dB above {s.stop_hi_ghz:g} GHz")
    out += ["", "Calculated"]
    out.append(f"  Return loss         {c['worst_rl_db']:.1f} dB or better in the passband")
    if "lo_rej_db" in c:
        out.append(f"  Lower rejection     {c['lo_rej_db']:.1f} dB")
    if "hi_rej_db" in c:
        out.append(f"  Upper rejection     {c['hi_rej_db']:.1f} dB near the passband; {rejection_note(d)}")
    out.append(f"  Insertion loss      {d.est_il_db:.2f} dB at band centre, up to {d.il_max_db:.2f} dB in the passband")
    out.append(f"                      (Q {d.q_used:.0f}, {100*s.q_factor:.0f} % of the theoretical {d.q_unloaded:.0f})")
    out.append(f"  Next passband       " + (f"from about {d.spurious_ghz:.2f} GHz (20 dB level)" if d.spurious_ghz
                                            else f"none up to {d.spurious_searched_ghz:.1f} GHz"))
    out.append(f"  Thermal drift       {d.drift_mhz_per_k:.3f} MHz per degree C")
    out += ["", "Construction"]
    out.append(f"  Waveguide           {d.wg_name}, {d.a_mm:g} x {d.b_mm:g} mm inside, cutoff {d.fc_ghz:.3f} GHz")
    out.append(f"  Order               {d.order} cavities, {d.order + 1} irises")
    out.append(f"  Iris thickness      {d.t_mm:g} mm")
    out.append(f"  Corner radius       {d.r_mm:g} mm" if d.r_mm else "  Corners             sharp")
    out.append(f"  Length              {d.total_length_mm:.2f} mm between the outer iris faces")
    out += ["", "Dimensions in mm", "  Iris     Opening    Web each side   Centre position"]
    xs, _ = geometry(d)
    for i, x in enumerate(xs):
        out.append(f"  {i:<6}{d.d_mm[i]:>10.3f}{(d.a_mm - d.d_mm[i]) / 2:>15.3f}{x:>18.3f}")
    out += ["", "  Cavity   Length between iris faces"]
    out += [f"  {i + 1:<6}{v:>10.3f}" for i, v in enumerate(d.L_face_mm)]
    if d.warnings:
        out += ["", "Please note"] + ["  - " + m for m in d.warnings]
    out += ["", "The model leaves out tuning screws, joints and misalignment. Loss is an estimate.",
            "Check the design in a general EM solver before you machine it."]
    return "\n".join(out)


def to_text(design: FilterDesign, path: str):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(report(design) + "\n")


def to_csv(design: FilterDesign, path: str):
    keys = ["item", "opening_d_mm", "web_width_mm", "thickness_mm", "centre_pos_mm",
            "length_face_to_face_mm", "length_centre_to_centre_mm", "inner_a_mm", "inner_b_mm"]
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        for r in production_rows(design):
            w.writerow({k: (f"{v:.4f}" if isinstance(v, float) else v) for k, v in r.items()})


def to_json(design: FilterDesign, path: str):
    with open(path, "w") as fh:
        json.dump(asdict(design), fh, indent=2)


def load_spec(path: str) -> FilterSpec:
    """Read the spec back from a file written by `to_json`."""
    with open(path) as fh:
        data = json.load(fh)
    data = data.get("spec", data)
    known = {f.name for f in fields(FilterSpec)}
    if not isinstance(data, dict) or not {"f1_ghz", "f2_ghz"} <= set(data):
        raise ValueError("This file does not contain a filter design.")
    return FilterSpec(**{k: v for k, v in data.items() if k in known})


def to_touchstone(design: FilterDesign, path: str, points=1001):
    """Two-port S-parameters with estimated loss (.s2p), over the spec range and a little beyond."""
    s = design.spec
    lo, hi = _analysis_range(s, design.fc_ghz * 1e9, (s.f2_ghz - s.f1_ghz) * 1e9)
    f = np.linspace(lo, hi, points)
    s11, s21 = design_sparams(design, f, lossy=True)
    d = FilterDesign(**{**design.__dict__, "d_mm": design.d_mm[::-1], "L_face_mm": design.L_face_mm[::-1]})
    s22 = design_sparams(d, f, lossy=True)[0]
    with open(path, "w") as fh:
        fh.write("! Waveguide bandpass filter, calculated with wg_filter_core.py, estimated wall loss included\n"
                 "! Reference planes: outer faces of the first and last iris. Impedance: TE10 wave impedance\n"
                 "! (shown as 50 ohm, because a waveguide has no single impedance)\n# GHZ S RI R 50\n")
        for x, p, q, v in zip(f / 1e9, s11, s21, s22):
            fh.write(f"{x:.6f} {p.real:.8f} {p.imag:.8f} {q.real:.8f} {q.imag:.8f} "
                     f"{q.real:.8f} {q.imag:.8f} {v.real:.8f} {v.imag:.8f}\n")


def to_dxf(design: FilterDesign, path: str):
    """Outline of the air region seen from above, in mm, with true arcs.  Needs `ezdxf`."""
    import ezdxf
    top = half_outline(design)
    # the lower half runs back from right to left: mirrored points, each arc now starts at its other end
    bottom = [(x, -y, (top[i - 1][2] if i else 0.0)) for i, (x, y, _) in reversed(list(enumerate(top)))]
    doc = ezdxf.new("R2010", setup=True)
    doc.units = ezdxf.units.MM
    doc.layers.add("VOID_HPLANE", color=5)
    doc.layers.add("NOTES", color=8)
    msp = doc.modelspace()
    msp.add_lwpolyline(top + bottom, format="xyb", close=True, dxfattribs={"layer": "VOID_HPLANE"})
    xs, _ = geometry(design)
    size = max(design.a_mm / 25, 0.3)
    for i, xc in enumerate(xs):
        msp.add_text(f"d{i}={design.d_mm[i]:.3f}", dxfattribs={"height": size, "layer": "NOTES"}).set_placement(
            (xc, design.a_mm * 0.6))
    msp.add_text(f"Air region, height b={design.b_mm:g} mm", dxfattribs={"height": size, "layer": "NOTES"}).set_placement(
        (xs[0], -design.a_mm * 0.65))
    doc.saveas(path)


def to_stl(design: FilterDesign, path: str):
    """Air region as a closed 3-D body in mm (binary STL), for EM solvers and CAD."""
    pts = half_outline_points(design)
    b = design.b_mm
    columns = []                                 # group points with the same x: [x, [y, ...]]
    for x, y in pts:
        if columns and abs(columns[-1][0] - x) < 1e-9:
            columns[-1][1].append(y)
        else:
            columns.append([x, [y]])
    tri = []

    def cap(p, q, s):                            # one triangle on the floor and one on the lid
        tri.append([(*p, 0.0), (*s, 0.0), (*q, 0.0)])
        tri.append([(*p, b), (*q, b), (*s, b)])

    for i in range(len(columns) - 1):
        (xl, yl), (xr, yr) = columns[i], columns[i + 1]
        hl, hr = yl[-1], yr[0]                   # half height of the strip at its two ends
        left = sorted({v for y in yl if y <= hl + 1e-9 for v in (y, -y)})
        right = sorted({v for y in yr if y <= hr + 1e-9 for v in (y, -y)})
        p = q = 0
        while p < len(left) - 1 or q < len(right) - 1:
            go_left = q == len(right) - 1 or (p < len(left) - 1 and left[p + 1] / hl <= right[q + 1] / hr)
            if go_left:
                cap((xl, left[p]), (xr, right[q]), (xl, left[p + 1]))
                p += 1
            else:
                cap((xl, left[p]), (xr, right[q]), (xr, right[q + 1]))
                q += 1
    ring = [(x, -y) for x, y in pts] + [(x, y) for x, y in reversed(pts)]     # counter-clockwise
    end_l, end_r = pts[0], pts[-1]
    assert abs(end_l[1] - end_r[1]) < 1e-9
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        tri.append([(x0, y0, 0.0), (x1, y1, 0.0), (x1, y1, b)])
        tri.append([(x0, y0, 0.0), (x1, y1, b), (x0, y0, b)])
    with open(path, "wb") as fh:
        fh.write(b"waveguide filter, air region, mm".ljust(80, b" ") + struct.pack("<I", len(tri)))
        for v in tri:
            fh.write(struct.pack("<12fH", 0, 0, 0, *[c for p in v for c in p], 0))


def to_cst_macro(design: FilterDesign, path: str):
    """VBA macro (.bas) that builds the filter in CST Studio Suite with named parameters.

    Written from the CST macro language and not yet tried in a CST installation: check the model
    before you rely on it."""
    s = design.spec
    n = design.order
    f_lo, f_hi = _analysis_range(s, design.fc_ghz * 1e9, (s.f2_ghz - s.f1_ghz) * 1e9)
    params = [("wg_a", design.a_mm), ("wg_b", design.b_mm), ("iris_t", design.t_mm), ("stub", round(design.a_mm, 3))]
    params += [("corner_r", design.r_mm)] if design.r_mm else []
    params += [(f"d{i}", v) for i, v in enumerate(design.d_mm)]
    params += [(f"L{i + 1}", v) for i, v in enumerate(design.L_face_mm)]

    # outline as expressions: x0 is the left face of iris 0, and so on
    face = ["0"]
    for i in range(n):
        face.append(f"{face[-1]}+iris_t+L{i + 1}" if i else "iris_t+L1")
    top = [("-stub", "wg_a/2")]
    for i in range(n + 1):
        xl, xr = face[i], face[i] + "+iris_t"
        h = (design.a_mm - design.d_mm[i]) / 2
        if design.r_mm and h >= design.r_mm:
            arc = [(math.sin(math.radians(v)), 1 - math.cos(math.radians(v))) for v in range(0, 91, 15)]
            top += [(f"{xl}-corner_r+{u:.6f}*corner_r", f"wg_a/2-{v:.6f}*corner_r") for u, v in arc]
            top += [(xl, f"d{i}/2"), (xr, f"d{i}/2")]
            top += [(f"{xr}+corner_r-{u:.6f}*corner_r", f"wg_a/2-{v:.6f}*corner_r") for u, v in reversed(arc)]
        else:
            top += [(xl, "wg_a/2"), (xl, f"d{i}/2"), (xr, f"d{i}/2"), (xr, "wg_a/2")]
    top.append((face[n] + "+iris_t+stub", "wg_a/2"))
    ring = top + [(x, f"-({y})") for x, y in reversed(top)]

    def block(title, lines):
        out = ["  c = \"\""]
        for ln in lines:
            out.append('  c = c + "' + ln.replace('"', '""') + '" + vbLf')
        return out + [f'  AddToHistory "{title}", c', ""]

    v = ["' Waveguide bandpass filter, written by wg_filter_core.py",
         "' In CST Studio Suite: open an empty project, then run this file as a macro.",
         "' The solid is the air inside the filter; everything around it is a perfect conductor.",
         "Option Explicit", "", "Sub Main ()", "  Dim c As String", ""]
    v += [f'  StoreParameter "{k}", {val:.6g}' for k, val in params] + [""]
    v += block("define units", ["With Units", '  .Geometry "mm"', '  .Frequency "GHz"', '  .Time "ns"', "End With"])
    v += block("define background", ["With Material", "  .Reset", '  .FrqType "all"', '  .Type "Pec"',
                                     "  .ChangeBackgroundMaterial", "End With"])
    v += block("define boundaries", ["With Boundary"] + [f'  .{e} "electric"' for e in
                                                         ("Xmin", "Xmax", "Ymin", "Ymax", "Zmin", "Zmax")] + ["End With"])
    v += block("define frequency range", [f'Solver.FrequencyRange "{f_lo/1e9:.4f}", "{f_hi/1e9:.4f}"'])
    v += block("define extrude: filter:air", [
        "With Extrude", "  .Reset", '  .Name "air"', '  .Component "filter"', '  .Material "Vacuum"',
        '  .Mode "Pointlist"', '  .Height "wg_b"', '  .Twist "0.0"', '  .Taper "0.0"', '  .Origin "0.0", "0.0", "0.0"',
        '  .Uvector "1.0", "0.0", "0.0"', '  .Vvector "0.0", "1.0", "0.0"',
        f'  .Point "{ring[0][0]}", "{ring[0][1]}"'] + [f'  .LineTo "{x}", "{y}"' for x, y in ring[1:]] +
        ["  .Create", "End With"])
    for num, side, x in ((1, "xmin", "-stub"), (2, "xmax", face[n] + "+iris_t+stub")):
        v += block(f"define port: {num}", [
            "With Port", "  .Reset", f'  .PortNumber "{num}"', '  .NumberOfModes "1"', '  .AdjustPolarization "False"',
            '  .PolarizationAngle "0.0"', '  .ReferencePlaneDistance "0"',
            '  .Coordinates "Free"', f'  .Orientation "{side}"', '  .PortOnBound "False"', '  .ClipPickedPortToBound "False"',
            f'  .Xrange "{x}", "{x}"', '  .Yrange "-wg_a/2", "wg_a/2"', '  .Zrange "0", "wg_b"', "  .Create", "End With"])
    v += ["End Sub", ""]
    with open(path, "w", newline="\r\n") as fh:
        fh.write("\n".join(v))
