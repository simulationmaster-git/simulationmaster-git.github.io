"""
Corrugated Antenna Design Tool - Python port of Corr_Antn_Desg_Tool.m / .fig (MATLAB GUIDE),
extended with electromagnetic analysis.

    python corr_antn_desg_tool.py                       # open the GUI
    python corr_antn_desg_tool.py --png horn.png        # headless: render the default design
    python corr_antn_desg_tool.py --analyze res.png     # headless: mode-matching analysis plot
    python corr_antn_desg_tool.py --analyze res.png --swe feed.npz   # ... and export the feed

Tabs
  Profile   the original Preview (and CST / MATLAB export buttons, unchanged)
  Analysis  mode matching of the designed horn (seconds): return loss, directivity, beamwidth,
            cross-polarisation vs frequency and the patterns; export of the feed as a spherical
            wave expansion; optional full-wave MoM check of the same geometry
  Reflector the horn as the feed of a paraboloid (physical optics): gain, efficiency, spillover
  Shaped reflector   optimises a reflector of arbitrary shape (free-form surface, any rim outline) fed by this horn for a
            pencil or contoured beam with sidelobe / cross-polar limits; full-wave check; STL / CSV export.
            Also shapes the subreflector and / or main reflector of the antenna on the Cassegrain tab

Requires: numpy, scipy, matplotlib (tkinter ships with Python); the solver modules horn_mm.py,
swe.py, feed_reflector.py, mom_*.py, horn_adapter.py and your po_reflector.py next to this file.
CST export additionally needs pywin32 + CST Studio (Windows), or MATLAB - see cst_export.py.
"""
from __future__ import annotations

import argparse
import dataclasses
import gc
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np

from corrugated_horn import (HORN_PROFILES, MC_TYPES, HornDesign, HornParams, band_frequencies,
                             design_horn)
import horn_adapter as ha

# (label, HornParams field, caster) in the order they appear in the GUIDE figure
FIELDS = [
    ("Minimum Frequency (GHz)", "fmin", float),
    ("Maximum Frequency (GHz)", "fmax", float),
    ("Output Radius Coefficient", "ao_coeff", float),
    ("Pitch", "pitch_div", float),
    ("Pitch to Width (p/w) Ratio", "delta", float),
    ("sigma", "sigma", float),
    ("Input Waveguide Length (mm)", "wgl", float),
    ("Number of Corrugations", "n_corr", int),
    ("Number of Mode Converters", "n_mc", int),
    ("Ring Loaded MC delta", "delta2", float),
    ("Variable p/w slot MC delta", "delta_min", float),
]

MOM_MAX_UNKNOWNS = 30000       # above this the GUI refuses to start the MoM check


def plot_profile(ax, design: HornDesign, params: HornParams) -> None:
    """Same plot as the MATLAB 'Preview' button."""
    ax.clear()
    ax.plot(design.lent, design.rad, linewidth=2)
    ax.set_xlim(-params.wgl - 10, params.n_corr * design.p + 10)
    ax.set_xlabel("Dimension in z Direction (mm)", fontsize=12)
    ax.set_ylabel("Dimension in y Direction (mm)", fontsize=12)
    ax.set_title("Complete Corrugated Horn Profile", fontsize=14)
    ax.grid(True)
    ax.set_aspect("equal", adjustable="datalim")


def plot_analysis(fig, res: ha.AnalysisResult, mom: dict | None = None) -> None:
    """Return loss, directivity / beamwidth vs frequency and the patterns at the analysis frequency."""
    fig.clear()
    gs = fig.add_gridspec(2, 2, height_ratios=[1, 1.25])
    a1, a2, a3 = fig.add_subplot(gs[0, 0]), fig.add_subplot(gs[0, 1]), fig.add_subplot(gs[1, :])
    a1.plot(res.freqs_ghz, res.s11_db, "o-", ms=3)
    a1.axvline(res.f0_ghz, color="grey", ls=":")
    a1.set_xlabel("Frequency (GHz)"); a1.set_ylabel("|S11| (dB)")
    a1.set_title("Return loss (aperture matched)"); a1.grid(True)
    a2.plot(res.freqs_ghz, res.d0_dbi, "C0o-", ms=3)
    a2.set_xlabel("Frequency (GHz)"); a2.set_ylabel("Directivity (dBi)", color="C0"); a2.grid(True)
    b = a2.twinx()
    b.plot(res.freqs_ghz, res.hpbw_e, "C1s--", ms=3, label="HPBW E")
    b.plot(res.freqs_ghz, res.hpbw_h, "C2^--", ms=3, label="HPBW H")
    b.set_ylabel("HPBW (deg)"); b.legend(fontsize=7, loc="upper right")
    a2.set_title("Directivity and beamwidth")
    th = res.theta_deg; m = th <= 90
    a3.plot(th[m], res.d_e[m], "C0", label="E-plane co (mode matching)")
    a3.plot(th[m], res.d_h[m], "C1", label="H-plane co")
    a3.plot(th[m], res.d_x45[m], "C2", label="45° cross-pol")
    if mom is not None:
        t2 = mom["theta_deg"]; m2 = t2 <= 90
        a3.plot(t2[m2], mom["d_e"][m2], "C0--", label="E-plane co (MoM)")
        a3.plot(t2[m2], mom["d_h"][m2], "C1--", label="H-plane co (MoM)")
        a3.plot(t2[m2], mom["d_x45"][m2], "C2--", label="45° cross (MoM)")
    top = float(np.max(res.d_e))
    a3.set_ylim(top - 60, top + 3); a3.set_xlim(0, 90)
    a3.set_xlabel("theta (deg)"); a3.set_ylabel("Directivity (dBi)")
    a3.set_title(f"Patterns at {res.f0_ghz:.2f} GHz"); a3.grid(True); a3.legend(fontsize=7, ncol=2)
    fig.tight_layout()


def analysis_summary(res: ha.AnalysisResult, mom: dict | None = None) -> str:
    i = int(np.argmin(np.abs(res.freqs_ghz - res.f0_ghz)))
    s = (f"Mode matching, {res.n_sections} sections, {res.seconds:.0f} s  |  {res.f0_ghz:.2f} GHz: "
         f"D0 {res.d0_dbi[i]:.2f} dBi, HPBW E/H {res.hpbw_e[i]:.1f}/{res.hpbw_h[i]:.1f} deg, "
         f"peak X-pol {res.xpol_db[i]:.1f} dB, |S11| {res.s11_db[i]:.1f} dB")
    if mom is not None:
        s += (f"\nMoM check ({mom['method']}, {mom['unknowns']} unknowns, {mom['seconds']:.0f} s, guide {mom['guide_mm']:.0f} mm): "
              f"D0 {mom['d0_dbi']:.2f} dBi, HPBW E/H {ha.pattern_hpbw(mom['theta_deg'], mom['d_e']):.1f}/"
              f"{ha.pattern_hpbw(mom['theta_deg'], mom['d_h']):.1f} deg, peak X-pol {mom['xpol_db']:.1f} dB, "
              f"|S11| {mom['s11_db']:.1f} dB (includes aperture reflection), energy balance {mom['energy_balance']:.3f}")
    return s


def suggest_f_over_d(res: ha.AnalysisResult, taper_db: float = 12.0) -> float:
    """f/D that puts the reflector edge where the horn pattern is `taper_db` below its peak
    (average of E and H plane)."""
    avg = 0.5 * (res.d_e + res.d_h)
    drop = avg[0] - avg
    i = int(np.argmax(drop >= taper_db))
    th = np.radians(res.theta_deg[max(i, 1)])
    return float(np.clip(1.0 / (4.0 * np.tan(th / 2.0)), 0.3, 2.0))


def run_reflector(res: ha.AnalysisResult, diameter_cm: float, f_over_d: float, offset_rel: float, progress=None,
                  method: str = "PO", seg_per_lambda: float = 8.0):
    """Horn (SWE at the analysis frequency) feeding a paraboloid. method 'PO' (your po_reflector.py) or
    'MoM (BoR)' (full wave, axisymmetric reflectors only)."""
    try:
        import po_reflector as po
        from feed_reflector import run_po_swe, phase_center
        from swe import swe_from_horn
    except ImportError as exc:
        raise ha.AdapterError(f"missing module for the reflector analysis: {exc}. Place po_reflector.py "
                              "(your PO code) and feed_reflector.py next to this file.") from None
    say = progress or (lambda s: None)
    f0 = res.f0_ghz
    say("spherical wave expansion of the horn ...")
    swe = swe_from_horn(res.solver, f0 * 1e9, power_W=1.0)
    lam_cm = 29.9792458 / f0
    th_max = float(np.clip(np.degrees(8.0 * lam_cm / diameter_cm), 4.0, 60.0))
    base = dict(freq_ghz=f0, diameter_cm=diameter_cm, f_over_d=f_over_d, offset_rel=offset_rel,
                theta_start_deg=-th_max, theta_stop_deg=th_max, n_points=361,
                auto_converge=True, field_accuracy_db=-60, n_test_points=21)
    g = po.Geometry(po.ReflectorParams(**base))
    zE, zH = phase_center(swe, np.degrees(g.half_angle))
    z_pc = 0.5 * (zE + zH)
    out = {}
    if method.startswith("MoM"):
        from reflector_mom import run_mom_reflector
        if abs(offset_rel) > 1e-12:
            raise ha.AdapterError("the BoR MoM needs an axisymmetric reflector: set the offset to 0")
        say("full-wave BoR MoM ...")
        cuts = run_mom_reflector(po.ReflectorParams(**{**base, "mom_seg_per_lambda": seg_per_lambda}), swe, z_pc,
                                 extra_phi_deg=(90.0, 45.0), progress=say)
        out = {"E": cuts[0.0], "H": cuts[90.0], "X": cuts[45.0]}
    else:
        for name, phi in (("E", 0.0), ("H", 90.0), ("X", 45.0)):
            say(f"PO, phi = {phi:.0f} deg ...")
            out[name] = run_po_swe(po.ReflectorParams(**base, phi_deg=phi), swe, z_pc=z_pc)
    out["edge_angle_deg"] = float(np.degrees(g.half_angle)); out["z_pc_mm"] = z_pc * 1e3
    return out


def displaced_feed(res: ha.AnalysisResult, position, method: str, seg_per_lambda: float, dish=None, cass=None, scan=None, progress=None):
    """Horn beside the focus or tilted (feed_position.FeedPosition) in front of a paraboloid, dish = (diameter in m, f/D, offset / D), or of a
    Cassegrain, cass = cassegrain.CassegrainParams.  scan = (axis, reach in m or None): the table of a feed scan instead of one position."""
    import feed_position as fp
    import po_reflector as po
    from feed_reflector import phase_center
    from shaped_cassegrain import ShapedCassegrain
    from shaped_optimizer import FeedSpec
    from shaped_reflector import ShapedReflector
    from swe import swe_from_horn
    say = progress or (lambda s: None)
    mom = method.startswith("MoM")
    if dish is not None:
        D, fd, off = dish
        if mom and abs(off) > 1e-12 and scan is None:
            raise ha.AdapterError("the BoR MoM needs an axisymmetric reflector: set the offset to 0")
        refl = ShapedReflector.create(D, fd, off, basis="radial" if abs(off) < 1e-12 else "poly", order=2)
        half = float(np.degrees(refl.geometry(res.f0_ghz).half_angle))
    else:
        refl = ShapedCassegrain.create(cass.diameter_m, cass.main_f_over_d, cass.feed_edge_deg, cass.sub_d_over_d, "both", "radial", 2,
                                       blockage=cass.blockage, n_struts=cass.n_struts, strut_width_m=cass.strut_width_m, strut_angle_deg=cass.strut_angle_deg)
        refl.open_hub = cass.blockage
        half = cass.feed_edge_deg
    say("spherical wave expansion of the horn ...")
    swe = swe_from_horn(res.solver, res.f0_ghz * 1e9, power_W=1.0)
    spec = FeedSpec(res.f0_ghz, swe, float(np.mean(phase_center(swe, half))))
    if scan is not None:
        return fp.feed_scan(refl, spec, position, scan[0], scan[1], progress=say)
    refl.feed_position = position
    out = fp.analyse_feed(refl, spec, position, fullwave=mom, seg_per_lambda=seg_per_lambda, progress=say)
    out["z_pc_mm"] = spec.z_pc * 1e3
    return out


def plot_reflector(ax, out) -> None:
    ax.clear()
    E, H, X = out["E"], out["H"], out["X"]
    ax.plot(E.theta, E.co_dbi, label="E-plane co"); ax.plot(H.theta, H.co_dbi, "--", label="H-plane co")
    ax.plot(X.theta, X.cx_dbi, ":", label="45° cross-pol")
    ax.set_ylim(E.peak_dbi - 60, E.peak_dbi + 3); ax.grid(True); ax.legend(fontsize=8)
    ax.set_xlabel("theta (deg)"); ax.set_ylabel("Gain (dBi)")
    ax.set_title("Horn + paraboloid (PO)")


def reflector_summary(out) -> str:
    E, H, X = out["E"], out["H"], out["X"]
    spill = "included in the gain (full wave)" if str(E.method).startswith("MoM") else f"{E.spillover_loss_db:.2f} dB"
    return (f"[{E.method}] Gain {E.peak_dbi:.2f} dBi, aperture efficiency {E.efficiency * 100:.1f} %, spillover {spill}, "
            f"HPBW E/H {E.hpbw_deg:.2f}/{H.hpbw_deg:.2f} deg, first SLL {E.first_sll_db:.1f}/{H.first_sll_db:.1f} dB, "
            f"peak X-pol {X.cx_peak_dbi - E.peak_dbi:.1f} dB  |  edge angle {out['edge_angle_deg']:.1f} deg, "
            f"feed phase centre {out['z_pc_mm']:.1f} mm from the aperture")


def suggest_edge_angle(res: ha.AnalysisResult, taper_db: float = 12.0) -> float:
    """Feed angle (deg) at which the horn pattern (E/H average) is `taper_db` below its peak."""
    avg = 0.5 * (res.d_e + res.d_h)
    i = int(np.argmax((avg[0] - avg) >= taper_db))
    return float(res.theta_deg[max(i, 1)])


def run_cass(res: ha.AnalysisResult, cp, progress=None, method: str = "PO-PO", seg_per_lambda: float = 8.0):
    """Horn (SWE at the analysis frequency, phase centre at the secondary focus) -> hyperboloid -> paraboloid,
    by PO-PO (fast) or full-wave BoR MoM (sub and main reflector solved together)."""
    try:
        import cassegrain as cg
        from feed_reflector import phase_center
        from swe import swe_from_horn
    except ImportError as exc:
        raise ha.AdapterError(f"missing module for the Cassegrain analysis: {exc}. Place po_reflector.py (your PO "
                              "code), feed_reflector.py and cassegrain.py next to this file.") from None
    say = progress or (lambda s: None)
    say("spherical wave expansion of the horn ...")
    swe = swe_from_horn(res.solver, cp.freq_ghz * 1e9, power_W=1.0)
    zE, zH = phase_center(swe, cp.feed_edge_deg)
    z_pc = 0.5 * (zE + zH)
    if method.startswith("MoM"):
        import time as _t
        from types import SimpleNamespace
        from reflector_mom import run_mom_cassegrain
        t0 = _t.time()
        cuts, geo = run_mom_cassegrain(cp, swe, z_pc, seg_per_lambda, extra_phi_deg=cp.extra_phi_deg, progress=say)
        r0 = cuts[cp.phi_deg]
        nan = float("nan")
        return SimpleNamespace(geometry=geo, cuts=cuts, result=r0, sub_spill_db=nan, main_spill_db=nan, hole_loss_db=nan,
                               gain_dbi=r0.peak_dbi, efficiency=r0.efficiency, n_sub_points=r0.n_unknowns, n_main_points=0,
                               seconds=_t.time() - t0, method="MoM (BoR)"), z_pc
    return cg.run_cassegrain(cp, swe, z_pc, say), z_pc


def plot_cassegrain(fig, out) -> None:
    import cassegrain as cg
    fig.clear()
    a1, a2 = fig.add_subplot(1, 2, 1), fig.add_subplot(1, 2, 2)
    cg.plot_geometry(a1, out.geometry)
    E, H, X = out.cuts[0.0], out.cuts.get(90.0), out.cuts.get(45.0)
    a2.plot(E.theta, E.co_dbi, label="E-plane co")
    if H is not None:
        a2.plot(H.theta, H.co_dbi, "--", label="H-plane co")
    if X is not None:
        a2.plot(X.theta, X.cx_dbi, ":", label="45° cross-pol")
    a2.set_ylim(E.peak_dbi - 60, E.peak_dbi + 3); a2.grid(True); a2.legend(fontsize=8)
    a2.set_xlabel("theta (deg)"); a2.set_ylabel("Gain (dBi)"); a2.set_title("Cassegrain far field (PO-PO)")
    fig.tight_layout()


def cass_summary(out, z_pc: float) -> str:
    g = out.geometry
    E, H, X = out.cuts[0.0], out.cuts.get(90.0), out.cuts.get(45.0)
    if np.isnan(out.sub_spill_db):
        losses = "full-wave: spillover, blockage and diffraction are all included in the gain"
    else:
        losses = (f"sub spillover {out.sub_spill_db:.2f} dB, main spillover {out.main_spill_db:.2f} dB, "
                  f"blocked centre {out.hole_loss_db:.2f} dB")
    s = (f"[{getattr(out, 'method', 'PO-PO')}] Gain {E.peak_dbi:.2f} dBi, efficiency {E.efficiency * 100:.1f} %  |  losses: {losses}  |  "
         f"HPBW {E.hpbw_deg:.3f} deg, first SLL {E.first_sll_db:.1f} dB")
    if X is not None:
        s += f", peak X-pol {X.cx_peak_dbi - E.peak_dbi:.1f} dB"
    s += (f"\nGeometry: magnification {g.M:.2f}, eccentricity {g.e:.3f}, equivalent f/D {g.f_equiv / g.D:.2f}, feed edge angle {np.degrees(g.theta_e):.1f} deg, sub diameter "
          f"{2 * g.rho_s * 100:.1f} cm, sub vertex {g.z_sub_vertex * 100:.1f} cm and feed phase centre {g.F2[2] * 100:.1f} cm above the main "
          f"vertex (horn phase centre {z_pc * 1e3:.1f} mm from its aperture)  |  "
          f"{(str(out.n_sub_points) + ' unknowns per harmonic') if getattr(out, 'method', '') == 'MoM (BoR)' else (str(out.n_sub_points) + ' + ' + str(out.n_main_points) + ' PO points')}, "
          f"{out.seconds:.0f} s")
    return s


def plot_optimization(fig, res, spec, ver: dict | None = None) -> None:
    """Cost history, return loss, cross-pol and the illumination pattern: start vs best (and the dense check)."""
    fig.clear()
    a1, a2, a3, a4 = (fig.add_subplot(2, 2, i) for i in range(1, 5))
    c = [h["cost"] for h in res.history]
    a1.semilogy(np.arange(1, len(c) + 1), np.maximum(c, 1e-4), "o-", ms=3)
    a1.set_xlabel("evaluation"); a1.set_ylabel("cost (0 = all specs met)"); a1.set_title("Optimisation history"); a1.grid(True)
    s0, b = res.start, res.best
    a2.plot(s0["f_s11"], s0["s11"], "C0", lw=1, label="start"); a2.plot(b["f_s11"], b["s11"], "C3", lw=1, label="optimised")
    if ver is not None:
        a2.plot(ver["f_s11"], ver["s11"], "k", lw=0.8, label="dense check (40 modes)")
        a2.plot(ver["f_s11"][ver["unreliable_s11"]], ver["s11"][ver["unreliable_s11"]], "kx", ms=5, label="unreliable")
    if spec.s11_max_db is not None:
        a2.axhline(spec.s11_max_db, color="k", ls=":")
    a2.set_xlabel("GHz"); a2.set_ylabel("|S11| (dB)"); a2.set_title("Return loss"); a2.grid(True); a2.legend(fontsize=7)
    a3.plot(s0["f_far"], s0["xp"], "C0o-", ms=3, label="start"); a3.plot(b["f_far"], b["xp"], "C3o-", ms=3, label="optimised")
    if ver is not None:
        a3.plot(ver["f_xp"], ver["xp"], "k", lw=0.8, label="dense check")
    if spec.xpol_max_db is not None:
        a3.axhline(spec.xpol_max_db, color="k", ls=":")
    a3.set_xlabel("GHz"); a3.set_ylabel("dB"); a3.set_title("Peak 45° cross-pol"); a3.grid(True); a3.legend(fontsize=7)
    for r, cc, name in ((s0, "C0", "start"), (b, "C3", "optimised")):
        t, de, dh, _ = r["pattern_f0"]
        a4.plot(t, 0.5 * (de + dh) - max(de[0], dh[0]), cc, label=name)
    if spec.taper_angle_deg is not None:
        a4.axvline(spec.taper_angle_deg, color="k", ls=":"); a4.axhline(-spec.taper_db, color="k", ls=":")
    a4.set_xlim(0, 60); a4.set_ylim(-40, 1); a4.set_xlabel("theta (deg)"); a4.set_title(f"Pattern at {b['f0']:.2f} GHz (E+H)/2 vs peak")
    a4.grid(True); a4.legend(fontsize=7)
    fig.tight_layout()


def optimization_text(res, spec, ver: dict | None = None) -> str:
    import horn_optimizer as ho
    s = (f"{res.n_eval} evaluations, {res.seconds:.0f} s{' (stopped)' if res.stopped else ''}: cost {res.start['cost']:.3f} -> {res.best['cost']:.3f}\n"
         f"start : {ho.meets_text(res.start, spec)}\nbest  : {ho.meets_text(res.best, spec)}\n"
         "parameters: " + ", ".join(f"{k}={getattr(res.params, k):.4g}" for k in ("ao_coeff", "pitch_div", "delta", "sigma", "delta_min")
                                      if hasattr(res.params, k)))
    if ver is not None:
        s += "\n" + ho.verify_text(ver)
    return s


def plot_ropt(fig, res, spec, sys_, ver: dict | None = None) -> None:
    import cassegrain as cg
    fig.clear()
    a1, a2, a3, a4 = (fig.add_subplot(2, 2, i) for i in range(1, 5))
    g = [h["gain"] if h["gain"] is not None else np.nan for h in res.history]
    a1.plot(np.arange(1, len(g) + 1), g, "o-", ms=3, label="each evaluation")
    a1.plot(np.arange(1, len(g) + 1), np.fmax.accumulate(np.nan_to_num(g, nan=-1e9)), "C3-", label="best so far")
    a1.set_xlabel("evaluation"); a1.set_ylabel("gain (dBi)"); a1.set_title("Optimisation history"); a1.grid(True); a1.legend(fontsize=7)
    ths, es, hs_, xs = res.start["pattern"]; thb, eb, hb, xb = res.best["pattern"]
    a2.plot(ths, es, "C0", label="start"); a2.plot(thb, eb, "C3", label="optimised")
    if ver is not None:
        tm, em, hm_, xm = ver["mom"]["pattern"]
        a2.plot(tm, em, "k--", label="optimised, full wave")
    a2.set_ylim(res.best["gain_dbi"] - 55, res.best["gain_dbi"] + 3); a2.set_xlabel("theta (deg)"); a2.set_ylabel("gain (dBi)")
    a2.set_title("E-plane co-pol"); a2.grid(True); a2.legend(fontsize=7)
    x = res.x_best
    if sys_.kind == "cassegrain":
        cg.plot_geometry(a3, cg.CassegrainGeometry(sys_.diameter_m, x["main_f_over_d"], x["feed_edge_deg"], x["sub_d_over_d"]))
    else:
        rr = np.linspace(0, sys_.diameter_m / 2, 100); Fm = x["main_f_over_d"] * sys_.diameter_m
        a3.plot(rr ** 2 / (4 * Fm), rr, "k", rr ** 2 / (4 * Fm), -rr, "k"); a3.plot([Fm], [0], "gs"); a3.set_aspect("equal", adjustable="datalim"); a3.grid(True)
        a3.set_title("Paraboloid and feed")
    a4.plot(thb, hb, "C1", label="H-plane co (PO)"); a4.plot(thb, xb, "C2", label="45° cross (PO)")
    if ver is not None:
        a4.plot(tm, hm_, "C1--", label="H-plane co (full wave)"); a4.plot(tm, xm, "C2--", label="45° cross (full wave)")
    a4.set_ylim(res.best["gain_dbi"] - 70, res.best["gain_dbi"] + 3); a4.set_xlabel("theta (deg)"); a4.set_title("Other cuts"); a4.grid(True); a4.legend(fontsize=7)
    fig.tight_layout()


def ropt_text(res, spec, sys_, ver: dict | None = None) -> str:
    def show(m):
        return (f"gain {m['gain_dbi']:.3f} dBi (eff {m['efficiency'] * 100:.1f} %), SLL {m['sll_db']:.1f} dB, X-pol {m['xpol_db']:.1f} dB"
                + (f", spill {m['spill_db']:.2f} dB" if m.get("spill_db") is not None else "")
                + (f", sub {m['sub_diameter_m'] * 100:.1f} cm" if "sub_diameter_m" in m else "")
                + f", feed {m['feed_height_m'] * 100:.1f} cm above the vertex")
    s = (f"{res.n_eval} evaluations, {res.seconds:.0f} s{' (stopped)' if res.stopped else ''}\nstart: {show(res.start)}\nbest : {show(res.best)}\n"
         f"parameters: " + ", ".join(f"{k}={v:.4g}" for k, v in res.x_best.items()) + f"  |  all specs met: {res.best['met']}")
    if ver is not None:
        s += (f"\nfull-wave check: {show(ver['mom'])}\n  full wave - PO: gain {ver['gain_diff_db']:+.3f} dB, first SLL "
              f"{ver['mom']['sll_db'] - ver['po']['sll_db']:+.1f} dB (PO sidelobe levels of the sub-shadow model are approximate)")
    return s


# --------------------------------------------------------------------------- #
class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Corr_Antn_Desg_Tool")
        self.geometry("1350x760")
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        from matplotlib.figure import Figure

        self.params = HornParams()
        self.design: HornDesign | None = None
        self.analysis: ha.AnalysisResult | None = None
        self.mom: dict | None = None
        self.busy = False
        self.btns_scan: list = []

        left = ttk.Frame(self, padding=10)
        left.pack(side=tk.LEFT, fill=tk.Y)

        self.vars: dict[str, tk.StringVar] = {}
        for row, (label, field, _) in enumerate(FIELDS):
            ttk.Label(left, text=label).grid(row=row, column=0, sticky="w", pady=2)
            var = tk.StringVar(value=str(getattr(self.params, field)))
            ttk.Entry(left, textvariable=var, width=10).grid(row=row, column=1, padx=6, pady=2)
            self.vars[field] = var

        r = len(FIELDS)
        ttk.Label(left, text="Horn Profile").grid(row=r, column=0, columnspan=2, sticky="w", pady=(12, 0))
        self.profile = ttk.Combobox(left, values=HORN_PROFILES, state="readonly", width=28)
        self.profile.current(0)
        self.profile.grid(row=r + 1, column=0, columnspan=2, sticky="we")

        ttk.Label(left, text="Mode Converter Type").grid(row=r + 2, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.mc = ttk.Combobox(left, values=MC_TYPES, state="readonly", width=28)
        self.mc.current(0)
        self.mc.grid(row=r + 3, column=0, columnspan=2, sticky="we")

        btns = ttk.Frame(left)
        btns.grid(row=r + 4, column=0, columnspan=2, pady=16, sticky="we")
        ttk.Button(btns, text="Preview", command=self.on_preview).pack(fill=tk.X, pady=2)
        ttk.Button(btns, text="Construct (CST)", command=self.on_construct).pack(fill=tk.X, pady=2)
        ttk.Button(btns, text="Export MATLAB script...", command=self.on_export_script).pack(fill=tk.X, pady=2)
        self.backend = ttk.Combobox(btns, values=["Native (pywin32)", "MATLAB API"], state="readonly")
        self.backend.current(0)
        self.backend.pack(fill=tk.X, pady=(8, 2))
        self.legacy = tk.BooleanVar(value=False)
        ttk.Checkbutton(btns, text="Round dimensions to whole mm\n(original MATLAB behaviour)",
                        variable=self.legacy).pack(anchor="w")

        self.status = tk.StringVar(value="Ready")
        ttk.Label(left, textvariable=self.status, wraplength=250, foreground="#444").grid(
            row=r + 5, column=0, columnspan=2, sticky="we", pady=(4, 0))

        # ---- tabs ----
        self.nb = ttk.Notebook(self)
        self.nb.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)
        t_prof, t_an, t_ref, t_cass, t_opt, t_ro, t_sh = (ttk.Frame(self.nb) for _ in range(7))
        self.nb.add(t_prof, text="Profile"); self.nb.add(t_an, text="Analysis"); self.nb.add(t_ref, text="Reflector")
        self.nb.add(t_cass, text="Cassegrain"); self.nb.add(t_opt, text="Optimize"); self.nb.add(t_ro, text="Reflector opt")
        self.nb.add(t_sh, text="Shaped reflector")

        self.fig = Figure(figsize=(8, 5), dpi=100)
        self.ax = self.fig.add_subplot(111)
        self.canvas = FigureCanvasTkAgg(self.fig, master=t_prof)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        # Analysis tab
        bar = ttk.Frame(t_an, padding=4); bar.pack(fill=tk.X)
        fc = band_frequencies(self.params.fmin, self.params.fmax)[0]
        self.v_f0 = tk.StringVar(value=f"{fc:.3f}"); self.v_nf = tk.StringVar(value="11"); self.v_nmax = tk.StringVar(value="20")
        for text, var, w in (("Analysis frequency (GHz)", self.v_f0, 8), ("Sweep points", self.v_nf, 4), ("Modes (n_max)", self.v_nmax, 4)):
            ttk.Label(bar, text=text).pack(side=tk.LEFT, padx=(6, 2))
            ttk.Entry(bar, textvariable=var, width=w).pack(side=tk.LEFT)
        self.btn_an = ttk.Button(bar, text="Analyze (mode matching)", command=self.on_analyze)
        self.btn_an.pack(side=tk.LEFT, padx=10)
        self.btn_swe = ttk.Button(bar, text="Export feed (.npz)...", command=self.on_export_swe)
        self.btn_swe.pack(side=tk.LEFT)
        self.btn_mom = ttk.Button(bar, text="MoM check...", command=self.on_mom)
        self.btn_mom.pack(side=tk.LEFT, padx=6)
        self.txt_an = tk.StringVar(value="Run the analysis to see results.")
        ttk.Label(t_an, textvariable=self.txt_an, wraplength=950, justify="left").pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=4)
        self.fig_an = Figure(figsize=(8, 5.5), dpi=100)
        self.canvas_an = FigureCanvasTkAgg(self.fig_an, master=t_an)
        self.canvas_an.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        # Reflector tab
        bar2 = ttk.Frame(t_ref, padding=4); bar2.pack(fill=tk.X)
        self.v_D = tk.StringVar(value="100"); self.v_fd = tk.StringVar(value="0.8"); self.v_off = tk.StringVar(value="0.0")
        for text, var in (("Diameter (cm)", self.v_D), ("f/D", self.v_fd), ("Offset / D", self.v_off)):
            ttk.Label(bar2, text=text).pack(side=tk.LEFT, padx=(6, 2))
            ttk.Entry(bar2, textvariable=var, width=7).pack(side=tk.LEFT)
        self.v_rmeth, self.v_rseg = tk.StringVar(value="PO"), tk.StringVar(value="8")
        ttk.Label(bar2, text="Method").pack(side=tk.LEFT, padx=(10, 2))
        ttk.Combobox(bar2, textvariable=self.v_rmeth, values=["PO", "MoM (BoR)"], state="readonly", width=10).pack(side=tk.LEFT)
        ttk.Label(bar2, text="MoM seg/λ").pack(side=tk.LEFT, padx=(6, 2)); ttk.Entry(bar2, textvariable=self.v_rseg, width=4).pack(side=tk.LEFT)
        self.btn_ref = ttk.Button(bar2, text="Run with this horn", command=self.on_reflector)
        self.btn_ref.pack(side=tk.LEFT, padx=10)
        self.v_rpos = self._feed_row(t_ref, None, lambda: self.on_feed_scan("reflector"))
        self.txt_ref = tk.StringVar(value="Run the analysis first; the horn at the analysis frequency is the feed.  Horn position: displacement of its phase centre "
                                          "from the focus (x: direction of the offset, y: across, z: along the beam).")
        ttk.Label(t_ref, textvariable=self.txt_ref, wraplength=1000, justify="left").pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=4)
        self.fig_ref = Figure(figsize=(8, 5), dpi=100)
        self.ax_ref = self.fig_ref.add_subplot(111)
        self.canvas_ref = FigureCanvasTkAgg(self.fig_ref, master=t_ref)
        self.canvas_ref.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        # Cassegrain tab
        bar3 = ttk.Frame(t_cass, padding=(4, 4, 4, 0)); bar3.pack(fill=tk.X)
        bar3b = ttk.Frame(t_cass, padding=4); bar3b.pack(fill=tk.X)
        self.v_cD, self.v_cfd, self.v_ce = tk.StringVar(value="2.4"), tk.StringVar(value="0.35"), tk.StringVar(value="auto")
        self.v_cs, self.v_cn, self.v_cw, self.v_cc = tk.StringVar(value="0.1"), tk.StringVar(value="0"), tk.StringVar(value="0"), tk.StringVar(value="auto")
        self.v_cb = tk.BooleanVar(value=True)
        for text, var, w in (("Diameter (m)", self.v_cD, 6), ("Main f/D", self.v_cfd, 6), ("Feed edge angle (deg)", self.v_ce, 7),
                             ("Sub d/D", self.v_cs, 6)):
            ttk.Label(bar3, text=text).pack(side=tk.LEFT, padx=(6, 2))
            ttk.Entry(bar3, textvariable=var, width=w).pack(side=tk.LEFT)
        for text, var, w in (("Struts", self.v_cn, 4), ("Strut width (mm)", self.v_cw, 6), ("Cut ± (deg)", self.v_cc, 7)):
            ttk.Label(bar3b, text=text).pack(side=tk.LEFT, padx=(6, 2))
            ttk.Entry(bar3b, textvariable=var, width=w).pack(side=tk.LEFT)
        ttk.Checkbutton(bar3b, text="Sub / strut blockage", variable=self.v_cb).pack(side=tk.LEFT, padx=4)
        self.v_cmeth, self.v_cseg = tk.StringVar(value="PO-PO"), tk.StringVar(value="8")
        ttk.Label(bar3b, text="Method").pack(side=tk.LEFT, padx=(4, 2))
        ttk.Combobox(bar3b, textvariable=self.v_cmeth, values=["PO-PO", "MoM (BoR)"], state="readonly", width=10).pack(side=tk.LEFT)
        ttk.Label(bar3b, text="MoM seg/λ").pack(side=tk.LEFT, padx=(6, 2)); ttk.Entry(bar3b, textvariable=self.v_cseg, width=4).pack(side=tk.LEFT)
        self.btn_cass = ttk.Button(bar3b, text="Run Cassegrain", command=self.on_cassegrain)
        self.btn_cass.pack(side=tk.LEFT, padx=4)
        self.v_cpos = self._feed_row(t_cass, bar3, lambda: self.on_feed_scan("cassegrain"))
        self.txt_cass = tk.StringVar(value="Run the analysis first; the horn at the analysis frequency is the feed (phase centre at the secondary focus, "
                                           "or displaced from it by the horn position).")
        ttk.Label(t_cass, textvariable=self.txt_cass, wraplength=1000, justify="left").pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=4)
        self.fig_cass = Figure(figsize=(9, 5), dpi=100)
        self.canvas_cass = FigureCanvasTkAgg(self.fig_cass, master=t_cass)
        self.canvas_cass.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        # Optimize tab
        self.opt_stop = threading.Event()
        self.opt_result = None
        self.opt_verify = None
        self.opt_spec = None
        o1 = ttk.Frame(t_opt, padding=(4, 4, 4, 0)); o1.pack(fill=tk.X)
        o1b = ttk.Frame(t_opt, padding=(4, 2, 4, 0)); o1b.pack(fill=tk.X)
        o2 = ttk.Frame(t_opt, padding=(4, 2, 4, 0)); o2.pack(fill=tk.X)
        o3 = ttk.Frame(t_opt, padding=4); o3.pack(fill=tk.X)
        self.o_vars = {k: tk.StringVar(value=v) for k, v in dict(s11="-30", xp="-38", mg="1.5", ta="20", td="12", tt="1", eh="0.5", lm="", rm="").items()}
        for row, items in ((o1, (("S11 max (dB)", "s11", 5), ("X-pol max (dB)", "xp", 5), ("Safety margin (dB)", "mg", 4),
                                 ("Length max (mm)", "lm", 5), ("Aperture radius max (mm)", "rm", 5))),
                           (o1b, (("Taper angle (deg; blank = no taper spec)", "ta", 5), ("Taper (dB)", "td", 4), ("± tol", "tt", 4),
                                  ("E/H diff max (dB)", "eh", 4)))):
            for text, key, w in items:
                ttk.Label(row, text=text).pack(side=tk.LEFT, padx=(6, 2))
                ttk.Entry(row, textvariable=self.o_vars[key], width=w).pack(side=tk.LEFT)
        self.o_use, self.o_lo, self.o_hi = {}, {}, {}
        import horn_optimizer as _ho
        for v in _ho.DEFAULT_VARS + [_ho.Var("delta_min", 0.05, 0.3)]:
            self.o_use[v.name] = tk.BooleanVar(value=v.name != "delta_min")
            self.o_lo[v.name], self.o_hi[v.name] = tk.StringVar(value=str(v.lo)), tk.StringVar(value=str(v.hi))
            ttk.Checkbutton(o2, text=v.name, variable=self.o_use[v.name]).pack(side=tk.LEFT, padx=(8, 0))
            ttk.Entry(o2, textvariable=self.o_lo[v.name], width=5).pack(side=tk.LEFT, padx=(2, 0))
            ttk.Label(o2, text="…").pack(side=tk.LEFT)
            ttk.Entry(o2, textvariable=self.o_hi[v.name], width=5).pack(side=tk.LEFT)
        self.o_method = ttk.Combobox(o3, values=["Nelder-Mead", "Powell", "differential_evolution"], state="readonly", width=20)
        self.o_method.current(0); self.o_method.pack(side=tk.LEFT, padx=(6, 4))
        self.o_sec = ttk.Combobox(o3, values=["none", "min_length", "min_s11", "max_directivity"], state="readonly", width=14)
        self.o_sec.current(0); self.o_sec.pack(side=tk.LEFT, padx=4)
        self.o_n = tk.StringVar(value="40")
        ttk.Label(o3, text="max evaluations").pack(side=tk.LEFT, padx=(8, 2)); ttk.Entry(o3, textvariable=self.o_n, width=5).pack(side=tk.LEFT)
        self.btn_opt = ttk.Button(o3, text="Optimize", command=self.on_optimize); self.btn_opt.pack(side=tk.LEFT, padx=(12, 2))
        self.btn_opt_stop = ttk.Button(o3, text="Stop", command=self.opt_stop.set); self.btn_opt_stop.pack(side=tk.LEFT, padx=2)
        self.btn_opt_apply = ttk.Button(o3, text="Apply best", command=self.on_opt_apply); self.btn_opt_apply.pack(side=tk.LEFT, padx=2)
        self.btn_opt_ver = ttk.Button(o3, text="Verify (dense)", command=self.on_opt_verify); self.btn_opt_ver.pack(side=tk.LEFT, padx=2)
        self.txt_opt = tk.StringVar(value="Set the specifications and the variables to tune, then Optimize (about 5 s per design evaluation).")
        ttk.Label(t_opt, textvariable=self.txt_opt, wraplength=1000, justify="left", font=("TkFixedFont", 9)).pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=4)
        self.fig_opt = Figure(figsize=(9, 5.5), dpi=100)
        self.canvas_opt = FigureCanvasTkAgg(self.fig_opt, master=t_opt)
        self.canvas_opt.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        # Reflector optimiser tab
        self.ro_stop = threading.Event()
        self.ro_result, self.ro_spec, self.ro_sys, self.ro_verify = None, None, None, None
        r1 = ttk.Frame(t_ro, padding=(4, 4, 4, 0)); r1.pack(fill=tk.X)
        r1b = ttk.Frame(t_ro, padding=(4, 2, 4, 0)); r1b.pack(fill=tk.X)
        r2 = ttk.Frame(t_ro, padding=(4, 2, 4, 0)); r2.pack(fill=tk.X)
        r3 = ttk.Frame(t_ro, padding=4); r3.pack(fill=tk.X)
        self.ro_kind = tk.StringVar(value="cassegrain")
        ttk.Label(r1, text="System").pack(side=tk.LEFT, padx=(6, 2))
        ttk.Combobox(r1, textvariable=self.ro_kind, values=["cassegrain", "single"], state="readonly", width=11).pack(side=tk.LEFT)
        self.ro_v = {k: tk.StringVar(value=v) for k, v in dict(sll="-22", xp="", sub="0.12", subw="8", fh="", fhm="", ev="40").items()}
        for row, items in ((r1, (("SLL max (dB)", "sll", 5), ("X-pol max (dB)", "xp", 5), ("Sub d/D max", "sub", 5))),
                           (r1b, (("Sub min size (λ)", "subw", 4), ("Feed height above vertex: min (m)", "fh", 5), ("max (m)", "fhm", 5)))):
            for text, key, w in items:
                ttk.Label(row, text=text).pack(side=tk.LEFT, padx=(6, 2)); ttk.Entry(row, textvariable=self.ro_v[key], width=w).pack(side=tk.LEFT)
        self.ro_use, self.ro_lo, self.ro_hi = {}, {}, {}
        import reflector_optimizer as _rop
        for name, lo, hi, on in (("main_f_over_d", 0.25, 0.6, True), ("feed_edge_deg", 8.0, 35.0, True), ("sub_d_over_d", 0.05, 0.15, True),
                                 ("feed_defocus_mm", -10.0, 10.0, False)):
            self.ro_use[name] = tk.BooleanVar(value=on); self.ro_lo[name] = tk.StringVar(value=str(lo)); self.ro_hi[name] = tk.StringVar(value=str(hi))
            ttk.Checkbutton(r2, text=name, variable=self.ro_use[name]).pack(side=tk.LEFT, padx=(8, 0))
            ttk.Entry(r2, textvariable=self.ro_lo[name], width=5).pack(side=tk.LEFT, padx=(2, 0)); ttk.Label(r2, text="…").pack(side=tk.LEFT)
            ttk.Entry(r2, textvariable=self.ro_hi[name], width=5).pack(side=tk.LEFT)
        self.ro_engine = ttk.Combobox(r3, values=["po", "mom"], state="readonly", width=6); self.ro_engine.current(0)
        ttk.Label(r3, text="Engine").pack(side=tk.LEFT, padx=(6, 2)); self.ro_engine.pack(side=tk.LEFT)
        ttk.Label(r3, text="max evaluations").pack(side=tk.LEFT, padx=(8, 2)); ttk.Entry(r3, textvariable=self.ro_v["ev"], width=5).pack(side=tk.LEFT)
        self.btn_ro = ttk.Button(r3, text="Optimize", command=self.on_ropt); self.btn_ro.pack(side=tk.LEFT, padx=(12, 2))
        ttk.Button(r3, text="Stop", command=self.ro_stop.set).pack(side=tk.LEFT, padx=2)
        self.btn_ro_apply = ttk.Button(r3, text="Apply best", command=self.on_ropt_apply); self.btn_ro_apply.pack(side=tk.LEFT, padx=2)
        self.btn_ro_ver = ttk.Button(r3, text="Verify (full wave)", command=self.on_ropt_verify); self.btn_ro_ver.pack(side=tk.LEFT, padx=2)
        self.txt_ro = tk.StringVar(value="Uses the Cassegrain tab (diameter, struts, blockage) and the current horn analysis. Specs: blank = off.")
        ttk.Label(t_ro, textvariable=self.txt_ro, wraplength=1000, justify="left", font=("TkFixedFont", 9)).pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=4)
        self.fig_ro = Figure(figsize=(9, 5.5), dpi=100)
        self.canvas_ro = FigureCanvasTkAgg(self.fig_ro, master=t_ro)
        self.canvas_ro.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        self._build_shaped_tab(t_sh)

    def _build_shaped_tab(self, tab) -> None:
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        from matplotlib.figure import Figure
        import shaped_optimizer as so
        from shaped_reflector import BASIS_KINDS, RIM_KINDS
        self.sh_stop = threading.Event()
        self.sh_result = self.sh_prob = self.sh_verify = self.sh_refl = None
        self.sh_rim_points = None
        self.sh_v = {k: tk.StringVar(value=v) for k, v in dict(sys="single reflector", start="automatic", pol="x", blk="", tols="0.2", tolf="0.5",
            D="100", fd="1.2", off="0.6", rim="superellipse", asp="1.0", ex="2.5", f="f0", beam="ellipse", xc="0", yc="0", a="3", b="1.5",
            tilt="0", poly="-3,-1; 2,-2; 3,1; -1,2", slm="off", sll="-20", guard="", ext="", xpd="", basis="poly", order="8", rmin="5", dev="",
            it="500").items()}
        self.sh_rimopt = tk.BooleanVar(value=False)
        rows = [ttk.Frame(tab, padding=(4, 3, 4, 0)) for _ in range(6)]
        for r in rows[:5]:
            r.pack(fill=tk.X)
        self.v_spos = self._feed_row(tab)
        rows[5].pack(fill=tk.X)

        def entry(row, text, key, w):
            ttk.Label(row, text=text).pack(side=tk.LEFT, padx=(6, 2)); ttk.Entry(row, textvariable=self.sh_v[key], width=w).pack(side=tk.LEFT)

        def combo(row, text, key, values, w):
            ttk.Label(row, text=text).pack(side=tk.LEFT, padx=(6, 2))
            ttk.Combobox(row, textvariable=self.sh_v[key], values=values, state="readonly", width=w).pack(side=tk.LEFT)
        combo(rows[4], "Antenna", "sys", ["single reflector", "Cassegrain: shape sub", "Cassegrain: shape main", "Cassegrain: shape both"], 19)
        combo(rows[4], "Start from", "start", ["automatic", "current design"], 12)
        entry(rows[4], "Feed blockage (cm)", "blk", 3)
        entry(rows[4], "Errors (mm): surface", "tols", 4); entry(rows[4], "feed", "tolf", 4)
        entry(rows[0], "Width (cm)", "D", 5); entry(rows[0], "f/D", "fd", 5); entry(rows[0], "Offset / D", "off", 5)
        combo(rows[0], "Rim", "rim", RIM_KINDS, 11); entry(rows[0], "Height / width", "asp", 4); entry(rows[0], "Exponent", "ex", 4)
        ttk.Button(rows[0], text="Rim file (x,y cm)...", command=self.on_shaped_rim).pack(side=tk.LEFT, padx=6)
        combo(rows[1], "Beam", "beam", so.BEAMS, 8); entry(rows[1], "Centre x (deg)", "xc", 5); entry(rows[1], "y", "yc", 5)
        entry(rows[1], "Half widths a (deg)", "a", 5); entry(rows[1], "b", "b", 5); entry(rows[1], "Tilt", "tilt", 4)
        entry(rows[1], "Polygon (deg)", "poly", 34)
        combo(rows[2], "Sidelobe limit", "slm", so.SIDELOBE_OPTIONS, 19); entry(rows[2], "Value", "sll", 6)
        entry(rows[2], "from (deg)", "guard", 4); entry(rows[2], "to", "ext", 4)
        entry(rows[2], "XPD min (dB)", "xpd", 4); entry(rows[2], "Min radius (λ)", "rmin", 3); entry(rows[2], "Max dev. (mm)", "dev", 4)
        combo(rows[3], "Surface", "basis", BASIS_KINDS, 7); entry(rows[3], "Order", "order", 3)
        ttk.Checkbutton(rows[3], text="Optimise the rim too", variable=self.sh_rimopt).pack(side=tk.LEFT, padx=8)
        entry(rows[3], "Frequencies (GHz)", "f", 18); entry(rows[3], "Iterations", "it", 5)
        combo(rows[3], "Polarisation", "pol", ["x", "y", "both"], 5)
        self.sh_robust, self.sh_fw = tk.BooleanVar(value=False), tk.BooleanVar(value=False)
        ttk.Checkbutton(rows[4], text="in optimiser", variable=self.sh_robust).pack(side=tk.LEFT, padx=6)
        self.btns_sh = []
        for text, cmd in (("Optimize shape", self.on_shaped), ("Stop", None), ("Verify (full wave)", self.on_shaped_verify),
                          ("Refine in full wave", self.on_shaped_refine), ("Tolerances", self.on_shaped_tolerance), ("Band sweep", self.on_shaped_sweep),
                          ("Load design...", self.on_shaped_load), ("Export...", self.on_shaped_export)):
            b = ttk.Button(rows[5], text=text, command=cmd or self.sh_stop.set); b.pack(side=tk.LEFT, padx=2)
            if cmd:
                self.btns_sh.append(b)
        b = ttk.Button(self.v_spos["row"], text="Analyze shape", command=lambda: self.on_shaped(True)); b.pack(side=tk.LEFT, padx=12)
        self.btns_sh.append(b)
        ttk.Checkbutton(rows[5], text="full wave", variable=self.sh_fw).pack(side=tk.LEFT, padx=6)
        self.txt_sh = tk.StringVar(value="Run the analysis first: the horn is the feed. Blank limits are off (blank 'from' / 'out to' = automatic). "
                                         "Frequencies: f0 = the analysis frequency, or a list such as 11.0, 11.7, 12.5.\n"
                                         "Antenna = Cassegrain takes diameter, f/D, feed edge angle, sub size, blockage and struts from the Cassegrain tab "
                                         "(Width, f/D and Offset here are then ignored).\n"
                                         "Sidelobe limit: 'Value' is dB below the coverage gain, dBi, or A, B for A - B log10(theta).  Build errors 'in optimiser': "
                                         "design for antennas with these errors.  'full wave' applies to Band sweep and Export.\n"
                                         "Horn position: displacement from the focus; the optimiser corrects the surface for it.  Analyze shape: no optimisation, "
                                         "the unshaped reflector (Start from: automatic) or the current design.")
        ttk.Label(tab, textvariable=self.txt_sh, wraplength=1000, justify="left", font=("TkFixedFont", 9)).pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=4)
        self.fig_sh = Figure(figsize=(9, 6), dpi=100)
        self.canvas_sh = FigureCanvasTkAgg(self.fig_sh, master=tab)
        self.canvas_sh.get_tk_widget().pack(fill=tk.BOTH, expand=True)

    def _feed_row(self, tab, scan_bar=None, on_scan=None) -> dict:
        """Row with the position and direction of the horn, and the controls of the feed scan (at the end of scan_bar, or in the same row); returns the variables"""
        from feed_position import AIMS
        row = ttk.Frame(tab, padding=(4, 3, 4, 5)); row.pack(fill=tk.X)
        v = {k: tk.StringVar(value=d) for k, d in dict(x="0", y="0", z="0", aim=AIMS[0], tx="0", ty="0", axis="x", reach="auto").items()}

        def entry(text, key, w):
            ttk.Label(row, text=text).pack(side=tk.LEFT, padx=(6, 2)); ttk.Entry(row, textvariable=v[key], width=w).pack(side=tk.LEFT)
        entry("Horn position (mm): x", "x", 5); entry("y", "y", 5); entry("z", "z", 5)
        ttk.Label(row, text="Aim").pack(side=tk.LEFT, padx=(6, 2))
        ttk.Combobox(row, textvariable=v["aim"], values=AIMS, state="readonly", width=13).pack(side=tk.LEFT)
        entry("Tilt (deg): x", "tx", 4); entry("y", "ty", 4)
        if on_scan is not None:
            scan_bar = scan_bar or row
            ttk.Label(scan_bar, text="Scan along").pack(side=tk.LEFT, padx=(8, 2))
            ttk.Combobox(scan_bar, textvariable=v["axis"], values=["x", "y", "z"], state="readonly", width=2).pack(side=tk.LEFT)
            ttk.Label(scan_bar, text="± (mm)").pack(side=tk.LEFT, padx=(4, 2)); ttk.Entry(scan_bar, textvariable=v["reach"], width=5).pack(side=tk.LEFT)
            b = ttk.Button(scan_bar, text="Feed scan", command=on_scan); b.pack(side=tk.LEFT, padx=4)
            self.btns_scan.append(b)
        v["row"] = row
        return v

    @staticmethod
    def _read_position(v):
        from feed_position import FeedPosition
        q = {}
        for key, name in (("x", "Horn position x"), ("y", "Horn position y"), ("z", "Horn position z"), ("tx", "Tilt x"), ("ty", "Tilt y")):
            t = v[key].get().strip() or "0"
            try:
                q[key] = float(t)
            except ValueError:
                raise ValueError(f"{name}: '{t}' is not a number") from None
        return FeedPosition(q["x"] * 1e-3, q["y"] * 1e-3, q["z"] * 1e-3, v["aim"].get(), q["tx"], q["ty"])

    # -- helpers ---------------------------------------------------------------
    def report_callback_exception(self, exc, val, tb):
        """Errors in a button handler (for example a field that is not a number) are shown instead of only going to the console."""
        import traceback
        traceback.print_exception(exc, val, tb)
        messagebox.showerror("Error", f"{val}")

    def _btns(self):
        return (self.btn_an, self.btn_swe, self.btn_mom, self.btn_ref, self.btn_cass, self.btn_opt, self.btn_opt_apply, self.btn_opt_ver,
                self.btn_ro, self.btn_ro_apply, self.btn_ro_ver, *self.btns_sh, *self.btns_scan)

    def read_params(self) -> HornParams:
        values = {}
        for label, field, cast in FIELDS:
            text = self.vars[field].get().strip()
            try:
                values[field] = cast(float(text)) if cast is int else cast(text)
            except ValueError:
                raise ValueError(f"'{label}': '{text}' is not a valid number") from None
        return HornParams(profile=self.profile.get(), mc_type=self.mc.get(), **values)

    def compute(self) -> bool:
        try:
            self.params = self.read_params()
            self.design = design_horn(self.params)
            return True
        except Exception as exc:  # show any input/geometry problem to the user
            messagebox.showerror("Invalid input", str(exc))
            return False

    def run_async(self, work, done, buttons=()) -> None:
        """Run work(progress) in a thread; done(result) runs in the GUI thread."""
        if self.busy:
            return
        self.busy = True
        gc.collect()                                          # delete unused Tk images here: Tk does not allow it in the worker thread
        for b in buttons:
            b.state(["disabled"])
        q: queue.Queue = queue.Queue()

        def target():
            try:
                q.put(("ok", work(lambda s: q.put(("msg", s)))))
            except Exception as exc:
                q.put(("err", exc))

        def poll():
            try:
                while True:
                    kind, val = q.get_nowait()
                    if kind == "msg":
                        self.status.set(str(val))
                        continue
                    self.busy = False
                    for b in buttons:
                        b.state(["!disabled"])
                    if kind == "err":
                        self.status.set("Failed")
                        messagebox.showerror("Error", str(val))
                    else:
                        self.status.set("Done")
                        done(val)
                    return
            except queue.Empty:
                self.after(150, poll)

        threading.Thread(target=target, daemon=True).start()
        self.after(150, poll)

    # -- callbacks (pushbutton1/2 in the MATLAB code) -----------------------------
    def on_preview(self) -> None:
        if self.compute():
            plot_profile(self.ax, self.design, self.params)
            self.canvas.draw()
            self.nb.select(0)

    def on_construct(self) -> None:
        if not self.compute():
            return
        try:
            from cst_export import construct_in_cst
            construct_in_cst(self.design, self.params,
                             backend="matlab" if self.backend.current() == 1 else "com",
                             legacy_int_rounding=self.legacy.get())
        except ModuleNotFoundError as exc:
            if exc.name != "cst_export":
                messagebox.showerror("CST", f"Could not build the model in CST:\n{exc}")
                return
            messagebox.showerror("CST", "cst_export.py was not found: place it next to this program to use the CST / MATLAB export.")
        except Exception as exc:
            messagebox.showerror("CST", f"Could not build the model in CST:\n{exc}")

    def on_export_script(self) -> None:
        if not self.compute():
            return
        try:
            from cst_export import write_matlab_script
        except ImportError:
            messagebox.showerror("Export", "cst_export.py was not found: place it next to this program to use the CST / MATLAB export.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".m", filetypes=[("MATLAB script", "*.m")])
        if path:
            try:
                write_matlab_script(self.design, self.params, path)
            except Exception as exc:
                messagebox.showerror("Export", str(exc))

    # -- analysis ---------------------------------------------------------------
    def on_analyze(self) -> None:
        if not self.compute():
            return
        try:
            f0 = float(self.v_f0.get()); nf = int(float(self.v_nf.get())); nmax = int(float(self.v_nmax.get()))
        except ValueError:
            messagebox.showerror("Invalid input", "Analysis frequency, sweep points and modes must be numbers")
            return
        d, p = self.design, self.params
        self.mom = None
        self.run_async(lambda say: ha.run_analysis(d, p, f0, nf, nmax, say), self._analysis_done,
                       self._btns())

    def _analysis_done(self, res: ha.AnalysisResult) -> None:
        self.analysis = res
        plot_analysis(self.fig_an, res)
        self.canvas_an.draw()
        self.txt_an.set(analysis_summary(res))
        self.v_fd.set(f"{suggest_f_over_d(res):.2f}")      # f/D that gives ~12 dB edge taper
        self.v_ce.set("auto")
        self.nb.select(1)

    def on_export_swe(self) -> None:
        if self.analysis is None:
            messagebox.showinfo("Export feed", "Run the analysis first.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".npz", filetypes=[("Spherical wave expansion", "*.npz")])
        if not path:
            return
        res = self.analysis
        self.run_async(lambda say: ha.export_swe(res, path), lambda swe: self.txt_an.set(
            analysis_summary(res, self.mom) + f"\nFeed exported: {path} ({swe.n_max} orders, 1 W radiated, "
            f"origin = aperture centre, {res.f0_ghz:.2f} GHz)"), self._btns())

    def on_mom(self) -> None:
        if self.analysis is None or not self.compute():
            messagebox.showinfo("MoM check", "Run the analysis first (and keep the horn parameters unchanged).")
            return
        f0 = self.analysis.f0_ghz
        try:
            info = ha.mom_check_info(self.design, self.params, f0, 7.0)
        except ha.AdapterError as exc:
            messagebox.showinfo("MoM check", str(exc))
            return
        n = info["unknowns"]
        if n > MOM_MAX_UNKNOWNS:
            messagebox.showinfo("MoM check", f"This horn needs about {n:,} unknowns at lambda/7 (dense matrix "
                                f"{info['dense_GB']:.0f} GB).\nThe GUI limit is {MOM_MAX_UNKNOWNS:,}. Reduce the number of "
                                "corrugations or the aperture, or run the staged MLFMM runner from the command line.")
            return
        if not messagebox.askyesno("MoM check", f"Full-wave MoM of this horn at {f0:.2f} GHz:\n{n:,} unknowns, "
                                   f"method: {info['method']}.\nThis can take many minutes. Continue?"):
            return
        d, p = self.design, self.params
        res = self.analysis

        def done(mom):
            self.mom = mom
            plot_analysis(self.fig_an, res, mom)
            self.canvas_an.draw()
            self.txt_an.set(analysis_summary(res, mom))

        self.run_async(lambda say: ha.run_mom_check(d, p, f0, 7.0, progress=say), done,
                       self._btns())

    # -- reflector ---------------------------------------------------------------
    def on_reflector(self) -> None:
        if self.analysis is None:
            messagebox.showinfo("Reflector", "Run the analysis first.")
            return
        try:
            D, fd, off = float(self.v_D.get()), float(self.v_fd.get()), float(self.v_off.get())
        except ValueError:
            messagebox.showerror("Invalid input", "Diameter, f/D and offset must be numbers")
            return
        try:
            pos = self._read_position(self.v_rpos)
        except ValueError as exc:
            messagebox.showerror("Invalid input", str(exc))
            return
        res = self.analysis
        meth, seg = self.v_rmeth.get(), float(self.v_rseg.get())
        if pos.active:
            self._run_displaced(pos, meth, seg, dict(dish=(D / 100, fd, off)), self.fig_ref, self.canvas_ref, self.txt_ref, 2)
            return

        def done(out):
            self.fig_ref.clear()                              # it may hold the plots of a displaced horn
            self.ax_ref = self.fig_ref.add_subplot(111)
            plot_reflector(self.ax_ref, out)
            self.fig_ref.tight_layout()
            self.canvas_ref.draw()
            self.txt_ref.set(reflector_summary(out))
            self.nb.select(2)

        self.run_async(lambda say: run_reflector(res, D, fd, off, say, meth, seg), done, self._btns())

    def _run_displaced(self, pos, meth, seg, antenna, fig, canvas, text, tab) -> None:
        import feed_position as fp
        res = self.analysis

        def done(out):
            self.displaced = out
            fp.plot_report(fig, out)
            canvas.draw()
            text.set(fp.report_text(out) + f"\nphase centre of the horn: {out['z_pc_mm']:.1f} mm from its aperture")
            self.nb.select(tab)
        self.run_async(lambda say: displaced_feed(res, pos, meth, seg, progress=say, **antenna), done, self._btns())

    def on_feed_scan(self, kind: str) -> None:
        """Table and plot of the beam while the horn moves (Reflector and Cassegrain tabs)"""
        import feed_position as fp
        if self.analysis is None:
            messagebox.showinfo("Feed scan", "Run the analysis first.")
            return
        v = self.v_rpos if kind == "reflector" else self.v_cpos
        try:
            pos = self._read_position(v)
            t = v["reach"].get().strip().lower()
            try:
                reach = None if t in ("", "auto") else abs(float(t)) * 1e-3
            except ValueError:
                raise ValueError(f"Scan ± (mm): enter auto or a number, not '{t}'") from None
            if reach == 0:
                raise ValueError("Scan ± (mm): enter auto or a number larger than 0")
            antenna = (dict(dish=(float(self.v_D.get()) / 100, float(self.v_fd.get()), float(self.v_off.get()))) if kind == "reflector"
                       else dict(cass=self._cass_params()))
        except Exception as exc:
            messagebox.showerror("Feed scan", str(exc))
            return
        res, axis = self.analysis, v["axis"].get()

        def done(rows):
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
            from matplotlib.figure import Figure
            top = tk.Toplevel(self); top.title("Feed scan")
            bar = ttk.Frame(top, padding=4); bar.pack(side=tk.BOTTOM, fill=tk.X)
            ttk.Button(bar, text="Save table (.csv)...", command=lambda: self._save_scan(rows)).pack(side=tk.RIGHT)
            tree = ttk.Treeview(top, columns=list(range(len(fp.SCAN_COLUMNS))), show="headings", height=min(len(rows), 11))
            for i, (_, head, _) in enumerate(fp.SCAN_COLUMNS):
                tree.heading(i, text=head); tree.column(i, width=74, anchor="e")
            for r in rows:
                tree.insert("", tk.END, values=fp.scan_cells(r))
            tree.pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=4)
            fig = Figure(figsize=(9, 5.2), dpi=100)
            FigureCanvasTkAgg(fig, master=top).get_tk_widget().pack(fill=tk.BOTH, expand=True)
            fp.plot_scan(fig, rows)
            self.scan_rows, self.scan_window = rows, top
        self.run_async(lambda say: displaced_feed(res, pos, "PO", 8.0, scan=(axis, reach), progress=say, **antenna), done, self._btns())

    def _save_scan(self, rows) -> None:
        import feed_position as fp
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("Table", "*.csv")], initialfile="feed_scan.csv")
        if path:
            fp.save_scan(path, rows)
            self.status.set("Written: " + path)

    # -- Cassegrain --------------------------------------------------------------
    def _cass_params(self):
        """cassegrain.CassegrainParams from the tab; checks the geometry"""
        import cassegrain as cg
        D, fd, sd = float(self.v_cD.get()), float(self.v_cfd.get()), float(self.v_cs.get())
        ns, sw = int(float(self.v_cn.get())), float(self.v_cw.get()) * 1e-3
        res = self.analysis
        edge = suggest_edge_angle(res) if self.v_ce.get().strip().lower() == "auto" else float(self.v_ce.get())
        lam = 0.299792458 / res.f0_ghz
        cut = min(max(5 * 70 * lam / D, 0.5), 30.0) if self.v_cc.get().strip().lower() == "auto" else float(self.v_cc.get())
        cg.CassegrainGeometry(D, fd, edge, sd)            # validate the geometry now, in the GUI thread
        return cg.CassegrainParams(freq_ghz=res.f0_ghz, diameter_m=D, main_f_over_d=fd, feed_edge_deg=edge, sub_d_over_d=sd,
                                   blockage=self.v_cb.get(), n_struts=ns, strut_width_m=sw, phi_deg=0.0,
                                   extra_phi_deg=(90.0, 45.0), theta_start_deg=-cut, theta_stop_deg=cut, n_points=361)

    def on_cassegrain(self) -> None:
        if self.analysis is None:
            messagebox.showinfo("Cassegrain", "Run the analysis first.")
            return
        try:
            cp, res = self._cass_params(), self.analysis
            pos = self._read_position(self.v_cpos)
        except Exception as exc:
            messagebox.showerror("Cassegrain", str(exc))
            return
        meth, seg = self.v_cmeth.get(), float(self.v_cseg.get())
        if pos.active:
            self._run_displaced(pos, meth, seg, dict(cass=cp), self.fig_cass, self.canvas_cass, self.txt_cass, 3)
            return

        def done(result):
            out, z_pc = result
            plot_cassegrain(self.fig_cass, out)
            self.canvas_cass.draw()
            self.txt_cass.set(cass_summary(out, z_pc))
            self.nb.select(3)

        self.run_async(lambda say: run_cass(res, cp, say, meth, seg), done, self._btns())

    # -- optimiser ----------------------------------------------------------------
    def _read_opt(self):
        import horn_optimizer as ho
        num = lambda key: (None if self.o_vars[key].get().strip() == "" else float(self.o_vars[key].get()))
        spec = ho.Spec(s11_max_db=num("s11"), xpol_max_db=num("xp"), taper_angle_deg=num("ta"), taper_db=float(self.o_vars["td"].get()),
                       taper_tol_db=float(self.o_vars["tt"].get()), eh_diff_max_db=num("eh"), length_max_mm=num("lm"),
                       aperture_radius_max_mm=num("rm"), secondary=self.o_sec.get(),
                       margin_db=float(self.o_vars["mg"].get()))
        vars_ = [ho.Var(n, float(self.o_lo[n].get()), float(self.o_hi[n].get())) for n in self.o_use
                 if self.o_use[n].get() and (n != "delta_min" or self.mc.get() == "Variable p/w Slot")]
        if not vars_:
            raise ValueError("select at least one design variable")
        for v in vars_:
            if not v.lo < v.hi:
                raise ValueError(f"{v.name}: lower bound must be below the upper bound")
        return spec, vars_

    def on_optimize(self) -> None:
        if not self.compute():
            return
        try:
            import horn_optimizer as ho
            spec, vars_ = self._read_opt()
            maxfev = int(float(self.o_n.get()))
        except Exception as exc:
            messagebox.showerror("Optimize", str(exc))
            return
        if self.params.mc_type == "Ring Loaded Slots":
            messagebox.showinfo("Optimize", "Ring-loaded slots cannot be analysed (the outline folds back); choose another mode converter type.")
            return
        self.opt_stop.clear()
        self.opt_spec, self.opt_verify = spec, None
        start, method = self.params, self.o_method.get()

        def work(say):
            return ho.optimize(start, spec, vars_, ho.EvalSettings(), method, maxfev, progress=say, stop=self.opt_stop.is_set)

        def done(res):
            self.opt_result = res
            plot_optimization(self.fig_opt, res, spec)
            self.canvas_opt.draw()
            self.txt_opt.set(optimization_text(res, spec))

        self.run_async(work, done, self._btns())

    def on_opt_apply(self) -> None:
        if self.opt_result is None:
            messagebox.showinfo("Optimize", "Run the optimiser first.")
            return
        p = self.opt_result.params
        for _, field, _c in FIELDS:
            self.vars[field].set(f"{getattr(p, field):.6g}")
        self.on_preview()
        self.status.set("Optimised parameters applied to the design")

    def on_opt_verify(self) -> None:
        if self.opt_result is None or self.opt_spec is None:
            messagebox.showinfo("Optimize", "Run the optimiser first.")
            return
        import horn_optimizer as ho
        res, spec = self.opt_result, self.opt_spec

        def done(v):
            self.opt_verify = v
            plot_optimization(self.fig_opt, res, spec, v)
            self.canvas_opt.draw()
            self.txt_opt.set(optimization_text(res, spec, v))

        self.run_async(lambda say: ho.verify(res.params, spec, progress=say), done, self._btns())

    # -- reflector optimiser --------------------------------------------------------
    def _ropt_setup(self):
        import cassegrain as cg
        import reflector_optimizer as rop
        from feed_reflector import phase_center
        from swe import swe_from_horn
        res = self.analysis
        num = lambda key: (None if self.ro_v[key].get().strip() == "" else float(self.ro_v[key].get()))
        spec = rop.ReflSpec(sll_max_db=num("sll"), xpol_max_db=num("xp"), sub_d_over_d_max=num("sub"), sub_min_wavelengths=num("subw"),
                            feed_height_min_m=num("fh"), feed_height_max_m=num("fhm"))
        kind = self.ro_kind.get()
        allowed = ["main_f_over_d", "feed_defocus_mm"] if kind == "single" else ["main_f_over_d", "feed_edge_deg", "sub_d_over_d", "feed_defocus_mm"]
        vars_ = [rop.ReflVar(n, float(self.ro_lo[n].get()), float(self.ro_hi[n].get())) for n in allowed if self.ro_use[n].get()]
        if not vars_:
            raise ValueError("select at least one variable")
        base = dict(main_f_over_d=float(self.v_cfd.get()), feed_edge_deg=(suggest_edge_angle(res) if self.v_ce.get().strip().lower() == "auto" else float(self.v_ce.get())),
                    sub_d_over_d=float(self.v_cs.get()), feed_defocus_mm=0.0)
        if kind == "single":
            base["main_f_over_d"] = float(self.v_fd.get())
        D = float(self.v_cD.get()) if kind == "cassegrain" else float(self.v_D.get()) / 100.0
        return rop, spec, vars_, base, D, kind

    def on_ropt(self) -> None:
        if self.analysis is None:
            messagebox.showinfo("Reflector optimiser", "Run the analysis first.")
            return
        try:
            rop, spec, vars_, base, D, kind = self._ropt_setup()
            maxfev = int(float(self.ro_v["ev"].get()))
            ns, sw = int(float(self.v_cn.get())), float(self.v_cw.get()) * 1e-3
        except Exception as exc:
            messagebox.showerror("Reflector optimiser", str(exc))
            return
        res, engine = self.analysis, self.ro_engine.get()
        blockage = self.v_cb.get()
        self.ro_stop.clear(); self.ro_verify = None

        def work(say):
            from feed_reflector import phase_center
            from swe import swe_from_horn
            swe = swe_from_horn(res.solver, res.f0_ghz * 1e9, power_W=1.0)
            edge = base["feed_edge_deg"] if kind == "cassegrain" else 2 * np.degrees(np.arctan(1 / (4 * base["main_f_over_d"])))
            zE, zH = phase_center(swe, edge)                 # over the angle that the feed illuminates
            sys_ = rop.ReflSystem(kind, res.f0_ghz, D, swe, 0.5 * (zE + zH), blockage, ns, sw, base=base)
            r = rop.optimize(sys_, spec, vars_, engine=engine, maxfev=maxfev, progress=say, stop=self.ro_stop.is_set)
            return r, sys_

        def done(result):
            r, sys_ = result
            self.ro_result, self.ro_spec, self.ro_sys = r, spec, sys_
            plot_ropt(self.fig_ro, r, spec, sys_)
            self.canvas_ro.draw()
            self.txt_ro.set(ropt_text(r, spec, sys_))

        self.run_async(work, done, self._btns())

    def on_ropt_apply(self) -> None:
        if self.ro_result is None:
            messagebox.showinfo("Reflector optimiser", "Run the optimiser first.")
            return
        x = self.ro_result.x_best
        if self.ro_sys.kind == "cassegrain":
            self.v_cfd.set(f"{x['main_f_over_d']:.4g}"); self.v_ce.set(f"{x['feed_edge_deg']:.4g}"); self.v_cs.set(f"{x['sub_d_over_d']:.4g}")
        else:
            self.v_fd.set(f"{x['main_f_over_d']:.4g}")
        cass = self.ro_sys.kind == "cassegrain"
        if "feed_defocus_mm" in x:                                 # a positive defocus moves the horn away from the reflector it looks at
            (self.v_cpos if cass else self.v_rpos)["z"].set(f"{-x['feed_defocus_mm'] if cass else x['feed_defocus_mm']:.4g}")
        self.status.set("Optimised geometry applied to the Cassegrain / Reflector tab")

    def on_ropt_verify(self) -> None:
        if self.ro_result is None:
            messagebox.showinfo("Reflector optimiser", "Run the optimiser first.")
            return
        import reflector_optimizer as rop
        r, spec, sys_ = self.ro_result, self.ro_spec, self.ro_sys
        seg = float(self.v_cseg.get())

        def done(v):
            self.ro_verify = v
            plot_ropt(self.fig_ro, r, spec, sys_, v)
            self.canvas_ro.draw()
            self.txt_ro.set(ropt_text(r, spec, sys_, v))

        self.run_async(lambda say: rop.verify_mom(sys_, r.x_best, spec, seg, say), done, self._btns())

    # -- shaped reflector (arbitrary surface and rim) --------------------------------
    def _sidelobe_inputs(self, t) -> dict:
        """Keyword arguments of make_problem for the sidelobe option of the tab"""
        from shaped_optimizer import load_mask, parse_envelope
        kind = t["slm"]
        out = dict(sidelobes=kind, sll_db=None, mask=None, envelope=None)
        if kind in ("below coverage (dB)", "absolute (dBi)"):
            try:
                out["sll_db"] = float(t["sll"])
            except ValueError:
                raise ValueError(f"Sidelobe limit: '{t['sll']}' is not a number") from None
        elif kind == "envelope A, B":
            out["envelope"] = parse_envelope(t["sll"])
        elif kind == "from file":
            path = filedialog.askopenfilename(title="Sidelobe limit: theta (deg), limit (dBi)", filetypes=[("Text / CSV", "*.csv *.txt *.dat"), ("All files", "*.*")])
            if not path:
                raise ValueError("no sidelobe mask file was chosen")
            out["mask"] = load_mask(path)
        return out

    def on_shaped_rim(self) -> None:
        from shaped_optimizer import load_outline
        path = filedialog.askopenfilename(filetypes=[("Outline x, y in cm", "*.csv *.txt *.dat"), ("All files", "*.*")])
        if not path:
            return
        try:
            self.sh_rim_points = load_outline(path)
        except Exception as exc:
            messagebox.showerror("Rim file", str(exc))
            return
        self.sh_v["rim"].set("polygon")
        self.status.set(f"Rim outline with {len(self.sh_rim_points)} points loaded")

    def _shaped_inputs(self):
        """(frequencies, keyword arguments of shaped_optimizer.make_problem, iterations) from the tab."""
        from shaped_optimizer import parse_points
        t = {k: v.get().strip() for k, v in self.sh_v.items()}

        def num(key, name, optional=False):
            if optional and t[key] == "":
                return None
            try:
                return float(t[key])
            except ValueError:
                raise ValueError(f"{name}: '{t[key]}' is not a number") from None
        if t["f"].lower() == "f0":
            freqs = [self.analysis.f0_ghz]
        else:
            try:
                freqs = [float(q) for q in t["f"].replace(";", ",").replace(",", " ").split()]
            except ValueError:
                freqs = []
            if not freqs:
                raise ValueError("Frequencies: enter f0 or a list of numbers in GHz")
        if t["rim"] == "polygon" and self.sh_rim_points is None:
            raise ValueError("load the rim outline first (Rim file...)")
        dev = num("dev", "Max deviation", True)
        kw = dict(diameter_m=num("D", "Width") / 100, f_over_d=num("fd", "f/D"), offset_rel=num("off", "Offset / D"), rim=t["rim"],
                  aspect=num("asp", "Height / width"), exponent=num("ex", "Exponent"), rim_points=self.sh_rim_points if t["rim"] == "polygon" else None, beam=t["beam"],
                  center=(num("xc", "Centre x"), num("yc", "Centre y")), half_widths=(num("a", "Half width"), num("b", "Half width")),
                  tilt_deg=num("tilt", "Tilt"), polygon=parse_points(t["poly"]) if t["beam"] == "polygon" else None,
                  **self._sidelobe_inputs(t), guard_deg=num("guard", "Sidelobes from", True), extent_deg=num("ext", "Sidelobes out to", True),
                  xpd_db=num("xpd", "XPD", True), basis=t["basis"], order=int(num("order", "Order")), optimize_rim=self.sh_rimopt.get(),
                  min_curvature_lam=num("rmin", "Min curvature radius", True), max_deviation_m=None if dev is None else dev * 1e-3, pol=t["pol"],
                  block_d=(num("blk", "Feed blockage", True) or 0.0) * 1e-2)
        if t["sys"].startswith("Cassegrain"):
            if kw.pop("optimize_rim"):
                raise ValueError("the rim cannot be optimised for the Cassegrain: untick 'Optimise the rim too'")
            for q in ("offset_rel", "f_over_d", "block_d"):
                del kw[q]
            try:
                edge = suggest_edge_angle(self.analysis) if self.v_ce.get().strip().lower() == "auto" else float(self.v_ce.get())
                kw.update(diameter_m=float(self.v_cD.get()), main_f_over_d=float(self.v_cfd.get()), feed_edge_deg=edge, sub_d_over_d=float(self.v_cs.get()),
                          blockage=self.v_cb.get(), n_struts=int(float(self.v_cn.get())), strut_width_m=float(self.v_cw.get()) * 1e-3,
                          shape=t["sys"].split()[-1])
            except ValueError:
                raise ValueError("check the numbers on the Cassegrain tab") from None
        kw["position"] = self._read_position(self.v_spos)
        return freqs, kw, int(num("it", "Iterations"))

    @staticmethod
    def _horn_feeds(res, freqs, half_angle_deg, say, z_pc=None):
        """FeedSpec of the analysed horn at every frequency; the horn stands in one place (mean phase centre at the focus)."""
        from feed_reflector import phase_center
        from shaped_optimizer import FeedSpec, common_position
        from swe import swe_from_horn
        feeds = []
        for f in freqs:
            say(f"spherical wave expansion of the horn at {f:.2f} GHz ...")
            swe = swe_from_horn(res.solver, f * 1e9, power_W=1.0)
            feeds.append(FeedSpec(f, swe, z_pc if z_pc is not None else float(np.mean(phase_center(swe, half_angle_deg)))))
        return common_position(feeds)

    def on_shaped(self, analyse: bool = False) -> None:
        """Optimize shape; analyse: only the goals of the unshaped reflector or the current design with the horn as placed"""
        if self.analysis is None:
            messagebox.showinfo("Shaped reflector", "Run the analysis first.")
            return
        import shaped_optimizer as so
        try:
            freqs, kw, maxiter = self._shaped_inputs()
        except Exception as exc:
            messagebox.showerror("Shaped reflector", str(exc))
            return
        errors = None
        if self.sh_robust.get() and not analyse:
            try:
                errors = so.BuildErrors(float(self.sh_v["tols"].get()) * 1e-3, float(self.sh_v["tolf"].get()) * 1e-3)
            except ValueError as exc:
                messagebox.showerror("Shaped reflector", f"Build errors (mm): {exc}")
                return
        begin = None
        if self.sh_v["start"].get() == "current design":
            begin = self.sh_refl
            if begin is None:
                messagebox.showinfo("Shaped reflector", "There is no current design yet: optimise one or load it.")
                return
            if (len(begin.surfaces()) > 1) != ("feed_edge_deg" in kw):
                messagebox.showerror("Shaped reflector", "The current design is a " + ("Cassegrain" if len(begin.surfaces()) > 1 else "single reflector")
                                     + ": choose the same antenna type.")
                return
        res = self.analysis
        self.sh_stop.clear()

        def work(say):
            half = kw.get("feed_edge_deg") or np.degrees(np.arctan(0.5 / kw["f_over_d"]))
            feeds = self._horn_feeds(res, freqs, half, say)
            if begin is not None:                                   # geometry of the current design, goals from the tab
                goal_keys = ("beam", "center", "half_widths", "tilt_deg", "polygon", "sidelobes", "sll_db", "mask", "envelope", "guard_deg", "extent_deg", "xpd_db", "min_curvature_lam",
                             "max_deviation_m", "pol", "position")
                g = {k: kw[k] for k in goal_keys}
                r0 = begin.copy()
                if "feed_edge_deg" in kw:
                    from shaped_cassegrain import ShapedCassegrain
                    r0 = ShapedCassegrain(r0.geo, r0.main, r0.sub, kw["shape"], r0.blockage, r0.struts)
                    if g["min_curvature_lam"]:
                        g["min_curvature_lam"] = r0.curvature_limit(0.299792458 / max(freqs), g["min_curvature_lam"])
                prob = so.make_problem(feeds, 1.0, 1.0, refl=r0, optimize_rim=kw.get("optimize_rim", False), **g)
            elif "feed_edge_deg" in kw:
                from shaped_cassegrain import make_cassegrain_problem
                prob = make_cassegrain_problem(feeds, **kw)
            else:
                prob = so.make_problem(feeds, **kw)
            r = so.analyse_shape(prob, progress=say) if analyse else so.optimize_shape(prob, maxiter, "auto" if begin is None else "current", progress=say, stop=self.sh_stop.is_set)
            if errors is not None and not self.sh_stop.is_set():
                r = so.optimize_robust(prob, r, errors, progress=say, stop=self.sh_stop.is_set, maxiter=max(40, maxiter // 3))
                prob.errors = errors                                   # a full-wave refinement keeps them
            say("beam summary ...")
            r.info["beam"] = [so.beam_text(so.beam_summary(prob, r.refl, i)) for i in range(len(prob.feeds))]
            return prob, r

        def done(result):
            self.sh_prob, self.sh_result = result
            self.sh_verify = None
            if not analyse:                                          # an analysis does not replace the current design
                self.sh_refl = self.sh_result.refl
            self._show_shaped()

        self.run_async(work, done, self._btns())

    def _show_shaped(self) -> None:
        import shaped_optimizer as so
        so.plot_result(self.fig_sh, self.sh_prob, self.sh_result, self.sh_verify)
        self.canvas_sh.draw()
        self.txt_sh.set("\n".join([so.result_text(self.sh_prob, self.sh_result)] + self.sh_result.info.get("beam", [])) + ("" if self.sh_verify is None else "\n" + so.verify_text(self.sh_verify)))

    def _shaped_fullwave_ok(self) -> bool:
        """Checks the size of the full-wave problem and asks before a long run."""
        if self.sh_result is None:
            messagebox.showinfo("Shaped reflector", "Run the optimiser first.")
            return False
        import shaped_optimizer as so
        info = so.fullwave_size(self.sh_prob, self.sh_result.refl, max(f.freq_ghz for f in self.sh_prob.feeds))
        if info["unknowns"] > MOM_MAX_UNKNOWNS:
            messagebox.showinfo("Shaped reflector", f"The 3D full-wave model of this antenna needs about {info['unknowns']:,} unknowns "
                                f"(limit {MOM_MAX_UNKNOWNS:,}). Verify a smaller reflector (up to about 14 wavelengths), or use the 'radial' surface "
                                "with a circular rim and no offset (single or Cassegrain), which has a fast full-wave solver at any size.")
            return False
        if info.get("off_axis") and info["unknowns"] > 1200:
            return messagebox.askokcancel("Shaped reflector", f"The horn stands beside the axis: about {info['unknowns']:,} unknowns for each of 10 to 30 azimuthal "
                                          "orders. This takes several minutes per solution. Continue?")
        return info["unknowns"] <= 5000 or messagebox.askokcancel(
            "Shaped reflector", f"{info['method']}, about {info['unknowns']:,} unknowns: this takes a minute or more per solution. Continue?")

    def on_shaped_verify(self) -> None:
        if not self._shaped_fullwave_ok():
            return
        import shaped_optimizer as so
        prob, r = self.sh_prob, self.sh_result

        def done(v):
            self.sh_verify = v
            self._show_shaped()

        self.run_async(lambda say: so.verify_fullwave(prob, r.refl, progress=say), done, self._btns())

    def on_shaped_refine(self) -> None:
        if not self._shaped_fullwave_ok():
            return
        import shaped_optimizer as so
        prob, r = self.sh_prob, self.sh_result
        self.sh_stop.clear()

        def done(result):
            self.sh_result, self.sh_verify = result
            self.sh_refl = self.sh_result.refl
            self.sh_result.info.pop("beam", None)
            self._show_shaped()

        self.run_async(lambda say: so.refine_fullwave(prob, r, progress=say, stop=self.sh_stop.is_set), done, self._btns())

    def on_shaped_tolerance(self) -> None:
        if self.sh_result is None:
            messagebox.showinfo("Shaped reflector", "Run the optimiser first.")
            return
        import shaped_optimizer as so
        try:
            rms, fe = float(self.sh_v["tols"].get()) * 1e-3, float(self.sh_v["tolf"].get()) * 1e-3
        except ValueError:
            messagebox.showerror("Shaped reflector", "Tolerances: enter the surface rms error and the feed position error in mm")
            return
        r = self.sh_result
        prob = dataclasses.replace(self.sh_prob, correction=r.info.get("correction"))
        self.sh_stop.clear()

        def done(t):
            self._show_shaped()
            self.txt_sh.set(self.txt_sh.get() + "\ntolerances " + so.tolerance_text(t))

        self.run_async(lambda say: so.tolerance_analysis(prob, r.refl, rms, None, fe, progress=say, stop=self.sh_stop.is_set), done, self._btns())

    def on_shaped_sweep(self) -> None:
        if self.sh_result is None or self.analysis is None:
            messagebox.showinfo("Shaped reflector", "Run the optimiser first.")
            return
        import shaped_optimizer as so
        prob, r, res = self.sh_prob, self.sh_result, self.analysis
        fw = self.sh_fw.get()
        if fw and not self._shaped_fullwave_ok():
            return
        lo, hi = float(res.freqs_ghz.min()), float(res.freqs_ghz.max())
        self.sh_stop.clear()

        def work(say):                                             # the horn keeps the position it had in the optimisation
            feeds = self._horn_feeds(res, np.linspace(lo, hi, 11), 20.0, say, prob.feeds[0].z_pc)
            a = so.band_sweep(prob, r.refl, feeds, say, self.sh_stop.is_set)
            return a, (so.band_sweep(prob, r.refl, feeds[::2], lambda q: say("full-wave " + q), self.sh_stop.is_set, fullwave=True) if fw else None)

        def done(result):
            sweep, full = result
            if not sweep:
                return
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
            from matplotlib.figure import Figure
            top = tk.Toplevel(self); top.title("Band sweep of the shaped reflector")
            fig = Figure(figsize=(8, 6), dpi=100)
            FigureCanvasTkAgg(fig, master=top).get_tk_widget().pack(fill=tk.BOTH, expand=True)
            so.plot_sweep(fig, prob, sweep, full)
            self.sh_sweep = sweep, full

        self.run_async(work, done, self._btns())

    def on_shaped_load(self) -> None:
        from shaped_optimizer import load_design
        path = filedialog.askopenfilename(filetypes=[("Shaped reflector design", "*.npz"), ("All files", "*.*")])
        if not path:
            return
        try:
            self.sh_refl = load_design(path)
        except Exception as exc:
            messagebox.showerror("Load design", str(exc))
            return
        cass = len(self.sh_refl.surfaces()) > 1
        self.sh_v["sys"].set(f"Cassegrain: shape {self.sh_refl.shape}" if cass else "single reflector")
        self.sh_v["start"].set("current design")
        p = self.sh_refl.feed_position
        for k, q in dict(x=p.x * 1e3, y=p.y * 1e3, z=p.z * 1e3, tx=p.tilt_x, ty=p.tilt_y).items():
            self.v_spos[k].set(f"{q:g}")
        self.v_spos["aim"].set(p.aim)
        self.status.set("Design loaded: set the beam and press Optimize shape to continue from it (its geometry is used, not the geometry fields)")

    def on_shaped_export(self) -> None:
        if self.sh_result is None:
            messagebox.showinfo("Shaped reflector", "Run the optimiser first.")
            return
        from shaped_optimizer import export_design
        fw = self.sh_fw.get()
        if fw and not self._shaped_fullwave_ok():
            return
        path = filedialog.asksaveasfilename(defaultextension=".step", filetypes=[("CAD model (STEP) and all other files", "*.step")],
                                            initialfile="shaped_reflector.step")
        if not path:
            return
        prefix = path[:-5] if path.lower().endswith(".step") else path
        prob, r = self.sh_prob, self.sh_result

        def done(files):
            self.sh_files = files
            self.status.set("Written: " + ", ".join(files))

        self.run_async(lambda say: export_design(r.refl, prefix, prob, fullwave=fw, progress=say), done, self._btns())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--png", help="render the default design to this PNG and exit (no GUI)")
    ap.add_argument("--analyze", metavar="PNG", help="mode-matching analysis of the design, saved as a PNG (no GUI)")
    ap.add_argument("--swe", metavar="NPZ", help="with --analyze: also export the feed as a spherical wave expansion")
    ap.add_argument("--freq", type=float, help="analysis frequency in GHz (default: band centre)")
    ap.add_argument("--profile", default="Linear", choices=HORN_PROFILES)
    ap.add_argument("--mc", default="Variable Slot Depth", choices=MC_TYPES)
    args = ap.parse_args()

    if args.png or args.analyze:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        prm = dataclasses.replace(HornParams(), profile=args.profile, mc_type=args.mc)
        des = design_horn(prm)
        if args.png:
            fig, ax = plt.subplots(figsize=(11, 5))
            plot_profile(ax, des, prm)
            fig.savefig(args.png, dpi=130, bbox_inches="tight")
        if args.analyze:
            res = ha.run_analysis(des, prm, args.freq, progress=print)
            fig = plt.figure(figsize=(10, 7))
            plot_analysis(fig, res)
            fig.savefig(args.analyze, dpi=130, bbox_inches="tight")
            print(analysis_summary(res))
            if args.swe:
                ha.export_swe(res, args.swe)
        return
    App().mainloop()


if __name__ == "__main__":
    main()
