"""
reflector_mom.py - full-wave (BoR MoM) analysis of an axisymmetric paraboloidal reflector or a Cassegrain
antenna fed by a spherical wave expansion (the horn of horn_mm / mom_rwg).

It returns the same po_reflector.Result as the PO analysis (co/cx patterns, gain, efficiency, HPBW, SLL),
so the two methods can be compared on one plot. Compared with PO it includes edge diffraction, the
mutual coupling between sub and main reflector, the real shadow of the subreflector and the direct feed
radiation. The feed is an impressed source (its own body is not modelled).

Cost: two azimuthal harmonics (m = +1, -1 for the x-polarised feed), 2 unknowns per profile segment:
a 2.4 m dish at 12.5 GHz needs ~1500 unknowns (seconds to minutes), where a 3D MoM would need ~10^6.
"""
import time
from typing import Callable, Optional

import numpy as np

from mom_bor import BorMoM, ETA0
from po_reflector import Geometry, ReflectorParams, directions, summarize_cut
from feed_reflector import SweFeed


def arc_profile(rho_of_s, rho0, rho1, seg_len, z_of_rho, n_grade=3):
    """Profile nodes (rho, z) from rho0 to rho1 for a curve z(rho): uniform arclength segments of ~seg_len,
    with the last `n_grade` segments shortened geometrically toward the (rim) edge, where the current is singular."""
    rr = np.linspace(rho0, rho1, 20001)
    zz = z_of_rho(rr)
    s = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(rr), np.diff(zz)))])
    total = s[-1]
    n = max(3, int(np.ceil(total / seg_len)))
    marks = list(np.linspace(0.0, total, n + 1))
    for g in range(n_grade):                                  # halve the last segments toward the edge
        last = marks[-2]
        marks.insert(-1, 0.5 * (last + marks[-1]))
    marks = np.unique(np.array(marks))
    rho = np.interp(marks, s, rr)
    return np.stack([rho, z_of_rho(rho)], axis=1)


class _Frame:
    """Minimal Geometry stand-in for SweFeed."""
    def __init__(self, k, focus, xf, yf, zf):
        self.k, self.focus, self.xf, self.yf, self.zf = k, np.asarray(focus, float), xf, yf, zf


def _cartesian_field(body, dirs, feed: SweFeed, sol=None):
    """Total far field (global Cartesian, E = E_far e^{-jkr}/r): BoR scattered + direct feed."""
    th = np.arccos(np.clip(dirs[:, 2], -1, 1))
    ph = np.arctan2(dirs[:, 1], dirs[:, 0])
    Eth, Eph = body.far_field(th, ph, sol)
    th_h = np.stack([np.cos(th) * np.cos(ph), np.cos(th) * np.sin(ph), -np.sin(th)], 1)
    ph_h = np.stack([-np.sin(ph), np.cos(ph), np.zeros_like(ph)], 1)
    E = Eth[:, None] * th_h + Eph[:, None] * ph_h
    return E + feed.far_field_vec(dirs)


def _solve_cut(body, feed, p: ReflectorParams, geom: Geometry, t0, phis, n_unk, say):
    Efun = lambda P: feed.fields(P)[0]
    say("solving the azimuthal harmonics ...")
    body.solve(Efun, ms=(1, -1), progress=say)
    theta = np.linspace(p.theta_start_deg, p.theta_stop_deg, int(p.n_points))
    out = {}
    for phi in phis:
        dirs = directions(theta, phi)
        E = _cartesian_field(body, dirs, feed)
        prm = ReflectorParams(**{**p.__dict__, "phi_deg": phi})
        out[phi] = summarize_cut(geom, prm, theta, E, 1.0, 0, 0, body.ns, t0, "MoM (BoR)", n_unk)
    return out


def run_mom_reflector(p: ReflectorParams, swe, z_pc: float = 0.0, extra_phi_deg=(), edge_grading: int = 3, depth: int = 4,
                      progress: Optional[Callable[[str], None]] = None):
    """Symmetric paraboloid (offset_rel = 0) fed by `swe` placed at the focus with its phase centre z_pc.
    Returns {phi: po_reflector.Result}; the first entry is p.phi_deg."""
    if abs(p.offset_rel) > 1e-12:
        raise ValueError("the BoR analysis needs an axisymmetric (non-offset) reflector")
    t0 = time.time()
    say = progress or (lambda s: None)
    g = Geometry(p)
    seg = g.lam / p.mom_seg_per_lambda
    prof = arc_profile(None, 0.0, g.R, seg, lambda r: r ** 2 / (4 * g.F), n_grade=edge_grading)
    body = BorMoM([prof], g.k, depth=depth)
    say(f"BoR MoM: {body.ns} segments, {body.n_unk} unknowns per harmonic")
    feed = SweFeed(swe, g, z_pc)
    phis = [p.phi_deg] + [q for q in extra_phi_deg if q != p.phi_deg]
    return _solve_cut(body, feed, p, g, t0, phis, body.n_unk, say)


def run_mom_cassegrain(cp, swe, z_pc: float = 0.0, seg_per_lambda: float = 12.0, extra_phi_deg=(), edge_grading: int = 3, depth: int = 4,
                       progress: Optional[Callable[[str], None]] = None, open_hub: bool = True):
    """Cassegrain (cassegrain.CassegrainParams) fed by `swe`: main paraboloid + hyperboloid solved together.
    open_hub: the centre of the main reflector in the shadow of the subreflector (feed opening / vertex plate of a real antenna) is left
    out; a closed centre reflects back to the subreflector and makes the gain swing by up to +-1 dB with small changes of the dimensions.
    Returns ({phi: Result}, CassegrainGeometry)."""
    from cassegrain import CassegrainGeometry
    t0 = time.time()
    say = progress or (lambda s: None)
    cg = CassegrainGeometry(cp.diameter_m, cp.main_f_over_d, cp.feed_edge_deg, cp.sub_d_over_d)
    prm = ReflectorParams(freq_ghz=cp.freq_ghz, diameter_cm=cp.diameter_m * 100, f_over_d=cp.main_f_over_d,
                          phi_deg=cp.phi_deg, theta_start_deg=cp.theta_start_deg, theta_stop_deg=cp.theta_stop_deg,
                          n_points=cp.n_points, mom_seg_per_lambda=seg_per_lambda)
    g = Geometry(prm)
    seg = g.lam / seg_per_lambda
    main = arc_profile(None, cg.rho_s if open_hub and cp.blockage else 0.0, cg.D / 2, seg, lambda r: r ** 2 / (4 * cg.Fm), n_grade=edge_grading)
    sub = arc_profile(None, 0.0, cg.rho_s, seg, lambda r: cg.sub_z(r), n_grade=edge_grading)
    body = BorMoM([main, sub], g.k, depth=depth)
    say(f"BoR MoM Cassegrain: {len(main) - 1} + {len(sub) - 1} segments, {body.n_unk} unknowns per harmonic")
    fr = _Frame(g.k, cg.F2, np.array([1.0, 0, 0]), np.array([0, 1.0, 0]), np.array([0, 0, 1.0]))
    feed = SweFeed(swe, fr, z_pc)
    phis = [cp.phi_deg] + [q for q in extra_phi_deg if q != cp.phi_deg]
    return _solve_cut(body, feed, prm, g, t0, phis, body.n_unk, say), cg
