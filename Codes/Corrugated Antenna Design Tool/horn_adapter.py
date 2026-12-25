"""
horn_adapter.py - connects corrugated_horn.design_horn (your geometry tool) to the solvers.

    HornDesign  --mm_sections-->   horn_mm.HornSolver          (mode matching, seconds)
    HornDesign  --mom_profile-->   mom_rwg.WaveguideHornMoM    (full-wave MoM check, minutes-hours)
    HornSolver  --swe_from_horn--> swe.SWE --> feed_reflector.run_po_swe  (reflector gain)

Units: HornDesign is in mm / GHz; the solvers use metres / Hz. The inner wall of the horn is the
first part of design.lent / design.rad (the remainder is the CST closing outline: aperture face,
outer surface and the waveguide input), recovered here without changing corrugated_horn.py.
"""
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

import numpy as np

from corrugated_horn import HornDesign, HornParams, band_frequencies
from horn_mm import C0, HornSolver, Section


class AdapterError(ValueError):
    pass


def inner_profile(d: HornDesign, params: HornParams) -> Tuple[np.ndarray, np.ndarray]:
    """Inner wall polyline (z, r) in mm from the throat (z = 0) to the aperture."""
    n_inner = len(d.lent) - (int(params.n_corr) + 5)
    z, r = np.asarray(d.lent[:n_inner], float), np.asarray(d.rad[:n_inner], float)
    if abs(z[0]) > 1e-9 or abs(r[0] - d.ai) > 1e-9:
        raise AdapterError("unexpected horn outline layout (first point is not the throat)")
    return z, r


def mm_sections(d: HornDesign, params: HornParams) -> List[Section]:
    """Staircase of circular-waveguide sections (metres) for mode matching:
    input guide, then every horizontal outline segment (ridge top / slot bottom)."""
    z, r = inner_profile(d, params)
    if np.any(np.diff(z) < -1e-9):
        raise AdapterError(
            "this outline folds back in z (ring-loaded slots): mode matching needs z to increase "
            "monotonically. Ring-loaded slots are only supported by the CST/MATLAB export; use another "
            "mode converter type for the electromagnetic analysis.")
    secs = [Section(d.ai * 1e-3, params.wgl * 1e-3)]
    for (z0, r0), (z1, r1) in zip(zip(z[:-1], r[:-1]), zip(z[1:], r[1:])):
        if abs(r1 - r0) < 1e-9 and z1 - z0 > 1e-9:
            secs.append(Section(r0 * 1e-3, (z1 - z0) * 1e-3))
        elif abs(z1 - z0) > 1e-9 and abs(r1 - r0) > 1e-9:
            raise AdapterError("sloped wall segment found; only stepped (corrugated) outlines are supported")
    return secs


def guide_length_needed(a_wg_m: float, f_hz: float) -> float:
    """Straight guide length (m) the MoM needs: sheet 0.4 lambda_g from the short plus a
    fitting window of 0.5 lambda_g, and margins."""
    k = 2 * np.pi * f_hz / C0
    kc = 1.8412 / a_wg_m
    if k <= kc:
        raise AdapterError("frequency is below the TE11 cutoff of the input guide")
    lam_g = 2 * np.pi / np.sqrt(k ** 2 - kc ** 2)
    lam = 2 * np.pi / k
    return 0.4 * lam_g + 0.35 * lam + 0.5 * lam_g + 0.1 * lam


def mom_profile(d: HornDesign, params: HornParams, f_ghz: float):
    """(rho, z) polyline in metres for WaveguideHornMoM: back short at z = 0, straight guide
    (at least the user's waveguide length, extended if the MoM needs more), then the horn."""
    z, r = inner_profile(d, params)
    a = d.ai * 1e-3
    L = max(params.wgl * 1e-3, guide_length_needed(a, f_ghz * 1e9))
    pts = [(0.0, 0.0), (a, 0.0), (a, L)]
    for zi, ri in zip(z * 1e-3, r * 1e-3):
        q = (ri, L + zi)
        if np.hypot(q[0] - pts[-1][0], q[1] - pts[-1][1]) > 1e-9:
            pts.append(q)
    return pts, L


def count_mesh(profile, h: float):
    """(triangles, RWG unknowns) of revolve_mesh(profile, h) without building it."""
    rings = []
    for (r0, z0), (r1, z1) in zip(profile[:-1], profile[1:]):
        m = max(1, int(np.ceil(np.hypot(r1 - r0, z1 - z0) / h - 1e-9)))
        for s in range(m):
            rings.append(r0 + (r1 - r0) * s / m)
    rings.append(profile[-1][0])
    n = [1 if r < 1e-12 else max(8, 4 * int(np.ceil(2 * np.pi * r / h / 4))) for r in rings]
    tris = sum(max(a, b) if min(a, b) == 1 else a + b for a, b in zip(n[:-1], n[1:]))
    free = n[-1] if n[-1] > 1 else 0                     # open aperture rim: free edges carry no RWG function
    return tris, (3 * tris - free) // 2


# --------------------------------------------------------------------------- #
@dataclass
class AnalysisResult:
    f0_ghz: float
    freqs_ghz: np.ndarray
    s11_db: np.ndarray                  # TE11 reflection at the throat (aperture assumed matched)
    d0_dbi: np.ndarray
    hpbw_e: np.ndarray
    hpbw_h: np.ndarray
    xpol_db: np.ndarray                 # peak 45-degree cross-pol relative to the co-pol peak
    theta_deg: np.ndarray               # patterns at f0
    d_e: np.ndarray
    d_h: np.ndarray
    d_x45: np.ndarray
    solver: HornSolver = field(repr=False, default=None)
    n_sections: int = 0
    seconds: float = 0.0


def run_analysis(d: HornDesign, params: HornParams, f0_ghz: Optional[float] = None, n_freq: int = 11,
                 n_max: int = 20, progress: Optional[Callable[[str], None]] = None) -> AnalysisResult:
    import time
    t0 = time.time()
    say = progress or (lambda s: None)
    if f0_ghz is None:
        f0_ghz = band_frequencies(params.fmin, params.fmax)[0]
    secs = mm_sections(d, params)
    say(f"mode matching: {len(secs)} sections")
    hs = HornSolver(secs, m=1, n_max=n_max)
    freqs = np.unique(np.concatenate([np.linspace(params.fmin, params.fmax, max(2, n_freq)), [f0_ghz]]))
    s11, d0, hpe, hph, xp = [], [], [], [], []
    for i, fg in enumerate(freqs):
        say(f"frequency {i + 1}/{len(freqs)}: {fg:.2f} GHz")
        f = fg * 1e9
        r = hs.far_field(f)
        s11.append(20 * np.log10(max(abs(hs.s11(f)), 1e-12)))
        d0.append(r["D0_dBi"]); hpe.append(r["hpbw_E_deg"]); hph.append(r["hpbw_H_deg"]); xp.append(r["xpol_peak_dB"])
        if abs(fg - f0_ghz) < 1e-9:
            at_f0 = r
    return AnalysisResult(f0_ghz, freqs, np.array(s11), np.array(d0), np.array(hpe), np.array(hph), np.array(xp),
                          np.degrees(at_f0["theta"]), at_f0["D_E"], at_f0["D_H"], at_f0["D_cx45"],
                          hs, len(secs), time.time() - t0)


def export_swe(res: AnalysisResult, path: str, power_W: float = 1.0):
    """Spherical-wave-expansion file of the horn at the analysis frequency (feed for reflector tools)."""
    from swe import swe_from_horn
    swe = swe_from_horn(res.solver, res.f0_ghz * 1e9, power_W=power_W)
    swe.save(path)
    return swe


# --------------------------------------------------------------------------- #
# full-wave MoM check
# --------------------------------------------------------------------------- #
def mom_method_for(n_unknowns: int) -> str:
    """Dense LU up to ~4.5k unknowns, ACA/GMRES up to ~25k, MLFMM beyond."""
    return "dense" if n_unknowns <= 4500 else ("aca" if n_unknowns <= 25000 else "mlfmm")


def mom_check_info(d: HornDesign, params: HornParams, f_ghz: float, h_div: float = 7.0) -> dict:
    """Size of the MoM problem before running it."""
    if params.mc_type == "Ring Loaded Slots":
        raise AdapterError("the MoM check does not support ring-loaded slots (the outline folds back "
                           "under neighbouring ridges, so the thin-shell mesh would self-intersect)")
    prof, L = mom_profile(d, params, f_ghz)
    h = C0 / (f_ghz * 1e9) / h_div
    tris, n = count_mesh(prof, h)
    return dict(profile=prof, guide_m=L, h=h, triangles=tris, unknowns=n, method=mom_method_for(n),
                dense_GB=16.0 * n ** 2 / 1e9)


def run_mom_check(d: HornDesign, params: HornParams, f_ghz: float, h_div: float = 7.0,
                  method: Optional[str] = None, progress: Optional[Callable[[str], None]] = None) -> dict:
    """Thin-shell full-wave MoM of the horn (circular guide + horn, TE11 magnetic-sheet port).
    Returns S11 (aperture reflection included), directivity patterns and an energy-balance check."""
    import time
    from mom_rwg import WaveguideHornMoM, ETA0
    t0 = time.time()
    info = mom_check_info(d, params, f_ghz, h_div)
    method = method or info["method"]
    hm = WaveguideHornMoM(info["profile"], f_ghz * 1e9, d.ai * 1e-3, h=info["h"], progress=progress)
    hm.solve(method=method, tol=1e-3, progress=progress) if method == "dense" else hm.solve(method=method, tol=1e-3)
    dirs, W, TH, PH, E, P = hm.radiation_summary(ntheta=72, nphi=48)
    th = np.radians(np.linspace(0, 180, 361))

    def cut(phi, comp):
        dd = np.stack([np.sin(th) * np.cos(phi), np.sin(th) * np.sin(phi), np.cos(th)], 1)
        Ec = hm.far_field(dd)
        th_h = np.stack([np.cos(th) * np.cos(phi), np.cos(th) * np.sin(phi), -np.sin(th)], 1)
        ph_h = np.array([-np.sin(phi), np.cos(phi), 0.0])
        Et, Ep = np.sum(Ec * th_h, 1), Ec @ ph_h
        v = (Et * np.cos(phi) - Ep * np.sin(phi)) if comp == "co" else (Et * np.sin(phi) + Ep * np.cos(phi))
        return 10 * np.log10(np.maximum(4 * np.pi * np.abs(v) ** 2 / (2 * ETA0) / P, 1e-12))

    d_e, d_h, d_x = cut(0.0, "co"), cut(np.pi / 2, "co"), cut(np.pi / 4, "cx")
    acc = hm.P_fwd * (1 - abs(hm.gamma) ** 2)
    return dict(f_ghz=f_ghz, unknowns=hm.mesh.N, method=method, seconds=time.time() - t0, s11_db=hm.s11_db,
                d0_dbi=float(d_e[0]), theta_deg=np.degrees(th), d_e=d_e, d_h=d_h, d_x45=d_x,
                xpol_db=float(d_x.max() - d_e[0]), energy_balance=float(P / acc), guide_mm=info["guide_m"] * 1e3, hm=hm)


def pattern_hpbw(theta_deg, d_db) -> float:
    d = 10 ** (np.asarray(d_db) / 10)
    i = int(np.argmax(d < d[0] / 2))
    if i == 0:
        return float("nan")
    return float(2 * np.interp(d[0] / 2, [d[i], d[i - 1]], [theta_deg[i], theta_deg[i - 1]]))
