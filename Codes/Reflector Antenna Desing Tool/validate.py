"""
Checks of the solvers against independent references.   python validate.py   (about half a minute)

References used: closed-form aperture integrals, the exact Mie series of a conducting sphere [13], a
brute-force two-dimensional PO integration written separately below, Maxwell's equations by finite
differences, and PO against MoM.  Every line prints the measured value and the limit it must meet.
"""
from __future__ import annotations

import dataclasses
import sys
import time

import numpy as np
from scipy.special import spherical_jn, spherical_yn

import bor_po as B
import mom_reflector as M
from design import design_single, reflector_solids
from dual_reflector import (DualGeometry, DualParams, DualPO, RingFocusGeometry, RingFocusParams, case_labels,
                            run_dual)
from po_reflector import (FEED_TYPES, ZETA0, Currents, Geometry, ReflectorParams, analytic_peak_gain_dbi,
                          auto_converge, directions, make_grid, po_currents, po_far_field, run_po)

failed = 0


def check(name: str, value: float, limit: float, unit: str = "dB") -> None:
    global failed
    ok = bool(value <= limit)
    failed += not ok
    print(f"  {'ok  ' if ok else 'FAIL'}  {name:<78s} {value:10.4g} {unit:<4s} (limit {limit:g})", flush=True)


def diff_db(a, b) -> float:
    """Largest difference relative to the largest reference value b, in dB."""
    return float(20 * np.log10(max(np.max(np.abs(a - b)) / np.max(np.abs(b)), 1e-20)))


# --------------------------------------------------------------------------- #
# brute-force PO between two reflectors (no use of the symmetry)
# --------------------------------------------------------------------------- #
def sample(g, kind: str, n_rho: int, n_phi: int):
    main = kind == "main"
    r, ph, w = make_grid(n_rho, n_phi, g.R if main else g.sub_R, False, g.main_inner if main else 0.0)
    z, slope = (g.main_profile if main else g.sub_profile)(r)
    nm, s = np.sqrt(1 + slope ** 2), 1.0 if main else -1.0
    n = s * np.stack([-slope * np.cos(ph), -slope * np.sin(ph), np.ones_like(r)], 1) / nm[:, None]
    return np.stack([r * np.cos(ph), r * np.sin(ph), z], 1), n, w * nm


def near_H(cur: Currents, k: float, pts: np.ndarray) -> np.ndarray:
    out = np.empty((len(pts), 3), complex)
    for i, p in enumerate(pts):
        R = p - cur.pts
        d = np.linalg.norm(R, axis=1)
        out[i] = np.sum(((1 + 1j * k * d) * np.exp(-1j * k * d) / d ** 3)[:, None] * np.cross(cur.Jw, R), 0)
    return out / (4 * np.pi)


def brute_dual(p, th, n_sub, n_main):
    """Far field with one interaction (case 'accurate'), without the direct feed field."""
    g = DualGeometry(p) if type(p) is DualParams else RingFocusGeometry(p)
    ps, ns, ws = sample(g, "sub", *n_sub)
    pm, nm, wm = sample(g, "main", *n_main)
    current = lambda pts, n, w, H: Currents(pts, 2 * np.cross(n, H) * w[:, None])
    c_sub = current(ps, ns, ws, g.feed_H(ps))
    c_main = current(pm, nm, wm, near_H(c_sub, g.k, pm))
    c_sub1 = current(ps, ns, ws, near_H(c_main, g.k, ps))
    return g, sum(po_far_field(c, g.k, directions(th, p.phi_deg)) for c in (c_sub, c_main, c_sub1))


def mie_far(ka: float, k: float, theta_deg):
    """Far field amplitudes (E-plane theta component, H-plane phi component) of a conducting sphere in a unit
    x-polarised plane wave travelling along +z."""
    x, mu = ka, np.cos(np.radians(theta_deg))
    n_max = int(x + 4 * x ** (1 / 3) + 10)
    s1 = s2 = 0
    p0, p1 = np.zeros_like(mu), np.ones_like(mu)                             # pi_0, pi_1
    for n in range(1, n_max + 1):
        jn, yn = spherical_jn(n, x), spherical_yn(n, x)
        dj, dy = jn + x * spherical_jn(n, x, True), yn + x * spherical_yn(n, x, True)
        a, b = dj / (dj + 1j * dy), jn / (jn + 1j * yn)
        tau = n * mu * p1 - (n + 1) * p0
        c = (2 * n + 1) / (n * (n + 1))
        s1, s2 = s1 + c * (a * p1 + b * tau), s2 + c * (a * tau + b * p1)
        p0, p1 = p1, ((2 * n + 1) * mu * p1 - (n + 1) * p0) / n
    return np.conj(s2) / (1j * k), -np.conj(s1) / (1j * k)


def main() -> int:
    t0 = time.time()
    base = ReflectorParams()

    print("Feed models")
    g = Geometry(ReflectorParams(offset_rel=0.6, f_over_d=0.8, feed_type=FEED_TYPES[2]))
    u = np.random.default_rng(0).normal(size=(200, 3))
    u /= np.linalg.norm(u, axis=1)[:, None]
    u = u[u @ g.zf > -0.3]
    pts, h = g.feed_pos + 3 * g.lam * u, 1e-4 * g.lam

    def curl(f):
        d = [(f(pts + h * e) - f(pts - h * e)) / (2 * h) for e in np.eye(3)]
        return np.stack([d[1][:, 2] - d[2][:, 1], d[2][:, 0] - d[0][:, 2], d[0][:, 1] - d[1][:, 0]], 1)
    check("exact Gaussian beam, 3 wavelengths away: curl E = -j k zeta H", diff_db(curl(g.feed_E), -1j * g.k * ZETA0 * g.feed_H(pts)), -100)
    check("                                         curl H = +j k E / zeta", diff_db(curl(g.feed_H), 1j * g.k / ZETA0 * g.feed_E(pts)), -100)
    r = 1e5 * g.lam
    check("exact Gaussian beam: far field equals the stated pattern", diff_db(
        g.feed_E(g.feed_pos + r * u) * r * np.exp(1j * g.k * r), g.feed_vector(u)), -80)

    print("Single reflector, PO")
    for ft in FEED_TYPES:
        p = ReflectorParams(feed_type=ft)
        check(f"peak gain vs closed form, {ft}", abs(run_po(p).peak_dbi - analytic_peak_gain_dbi(p)), 0.01)
    for fd in (0.3, 0.25, 0.2):
        p = ReflectorParams(f_over_d=fd, add_feed_field=False)
        check(f"peak gain vs closed form, f/D = {fd} (rim angle {np.degrees(Geometry(p).half_angle):.0f} deg)",
              abs(run_po(p).peak_dbi - analytic_peak_gain_dbi(p)), 0.01)
    p = ReflectorParams(blockage_cm=8, add_feed_field=False)
    check("peak gain vs closed form, central blockage 0.16 D", abs(run_po(p).peak_dbi - analytic_peak_gain_dbi(p)), 0.01)
    p = ReflectorParams(diameter_cm=1000, n_points=721)
    check("peak gain vs closed form, D = 1000 wavelengths", abs(run_po(p).peak_dbi - analytic_peak_gain_dbi(p)), 0.01)
    p = ReflectorParams(phi_deg=30, blockage_cm=6, feed_dz_cm=0.7)
    g, th = Geometry(p), np.linspace(-180, 180, 181)
    rings = B.make_rings(g.main_profile, g.a_hole, g.R, 150)
    fast = B.far_field(B.po_current(rings, B.mode1_H(g.feed_H, rings)), g.k, th, 30.0)
    check("closed-form azimuth vs 2-D grid (defocused, blocked, phi = 30)",
          diff_db(fast, po_far_field(po_currents(g, 150, 420, False), g.k, directions(th, 30.0))), -120)
    p = ReflectorParams(offset_rel=0.6, f_over_d=0.8, feed_dx_cm=1, feed_dy_cm=1)
    g, d = Geometry(p), directions(np.linspace(-90, 90, 61), 20.0)
    nr, nphi, _ = auto_converge(g, d, -80, True)
    check("offset reflector: adaptive grid (-80 dB requested) vs fine grid", diff_db(
        po_far_field(po_currents(g, nr, nphi, True), g.k, d), po_far_field(po_currents(g, 200, 500, False), g.k, d)), -77)
    p = ReflectorParams(f_over_d=2.0, feed_dx_cm=2, theta_start_deg=-5, theta_stop_deg=5)
    check("beam scan at f/D = 2 vs displacement angle (beam deviation factor -> 1), relative",
          abs(run_po(p).peak_theta / -np.degrees(np.arctan(2 / 100)) - 1), 0.03, "")

    print("Dual reflectors, PO")
    th = np.linspace(-30, 30, 31)
    for p, name, ns, nm in ((DualParams(diameter_cm=25, phi_deg=30, feed_type=FEED_TYPES[2]), "Cassegrain", (40, 90), (60, 160)),
                            (RingFocusParams(diameter_cm=25, phi_deg=30), "ring focus", (50, 100), (60, 160))):
        g, ref = brute_dual(p, th, ns, nm)
        cur = DualPO(g, {"accurate"}, 1, 90, 60).cases["accurate"]
        check(f"{name}: m = 1 engine vs brute-force 2-D integration, one interaction",
              diff_db(sum(B.far_field(c, g.k, th, p.phi_deg) for c in cur), ref), -80)
    p = DualParams(cases=("go",))
    g = DualGeometry(p)
    F_eq = g.magnification * g.F                             # equivalent paraboloid
    eq = ReflectorParams(freq_ghz=p.freq_ghz, f_over_d=F_eq / g.D)
    check("Cassegrain: equivalent-paraboloid half-angle", abs(np.degrees(Geometry(eq).half_angle - g.half_angle)), 1e-9, "deg")
    check("Cassegrain: GO subreflector vs equivalent paraboloid, peak gain",
          abs(next(iter(run_dual(p).values())).peak_dbi - analytic_peak_gain_dbi(eq)), 0.01)

    g = RingFocusGeometry(RingFocusParams())
    P = {n: np.array(v) for n, v in g.P.items()}
    path = lambda n: np.linalg.norm(P[n] - P["P5"]) + np.linalg.norm(P[n] - P["P6"])
    u, v = P["P6"] - P["P3"], P["P2"] - P["P6"]
    check("ring focus: tip and rim on one ellipse with foci at feed and ring focus", abs(path("P3") / path("P4") - 1), 1e-9, "")
    check("ring focus: centre ray passes through the ring focus to the main rim",
          abs(u[0] * v[1] - u[1] * v[0]) / np.linalg.norm(u) / np.linalg.norm(v), 1e-9, "")

    print("Method of moments")
    for ka, ns in ((5.0, 60), (15.0, 180)):
        k, a = 2 * np.pi, ka / (2 * np.pi)
        mesh = M.sphere_mesh(a, ns)
        I = M.solve(mesh, k, lambda rho, z: (np.exp(-1j * k * z), -np.exp(-1j * k * z), 0 * z))
        th = np.linspace(0, 180, 181)
        e, h = mie_far(ka, k, th)
        Ee, Eh = M.far_field(mesh, I, k, th, 0.0), M.far_field(mesh, I, k, th, 90.0)
        t = np.radians(th)
        got = np.concatenate([Ee[:, 0] * np.cos(t) - Ee[:, 2] * np.sin(t), -Eh[:, 0]])
        check(f"conducting sphere ka = {ka:g} vs Mie series, E- and H-plane", diff_db(got, np.concatenate([e, h])), -45)
    a, b = run_po(base), M.run_mom(base)
    check("50-wavelength reflector: peak gain, MoM vs PO", abs(a.peak_dbi - b.peak_dbi), 0.01)
    lab = case_labels(DualParams())
    for ft in (FEED_TYPES[0], FEED_TYPES[2]):
        r = run_dual(DualParams(cases=("iter", "mom"), phi_deg=45, feed_type=ft))
        a, b = r[lab["iter"]], r[lab["mom"]]
        check(f"Cassegrain: peak gain, PO with iterations vs MoM, {ft}", abs(a.peak_dbi - b.peak_dbi), 0.05)
        if ft == FEED_TYPES[2]:
            check("Cassegrain: cross-polar peak (phi = 45), PO vs MoM", abs(a.cx_peak_dbi - b.cx_peak_dbi), 3)
    r = run_dual(RingFocusParams(cases=("iter", "mom")))
    a, b = r[lab["iter"]], r[lab["mom"]]
    check("ring focus: peak gain, PO with iterations vs MoM", abs(a.peak_dbi - b.peak_dbi), 0.07)

    print("Design")
    d = design_single(ReflectorParams(blockage_cm=5, surface_rms_mm=0.2), 45.0, -24.0)
    full = [run_po(dataclasses.replace(d.params, phi_deg=f, field_accuracy_db=-80)) for f in (0.0, 90.0)]
    check("sized reflector, full analysis: miss of the 45 dBi target", abs(full[0].net_gain_dbi - 45), 0.02)
    check("sized reflector, full analysis: highest sidelobe (limit asked: -24)", max(f.max_sll_db for f in full), -23.9)
    for g in (Geometry(ReflectorParams(offset_rel=0.6)), RingFocusGeometry(RingFocusParams())):
        for name, tri in reflector_solids(g).items():
            v = np.unique(np.round(tri.reshape(-1, 3) * 1e7).astype(np.int64), axis=0, return_inverse=True)[1].reshape(-1, 3)
            e = np.concatenate([v[:, [0, 1]], v[:, [1, 2]], v[:, [2, 0]]])
            key, back = e[:, 0] * (v.max() + 1) + e[:, 1], e[:, 1] * (v.max() + 1) + e[:, 0]
            bad = len(key) - len(np.unique(key)) + len(np.setdiff1d(key, back))
            check(f"STL of {type(g).__name__} {name}: open or doubled edges", bad, 0, "")

    print(f"\n{'all checks passed' if not failed else f'{failed} check(s) FAILED'}  ({time.time() - t0:.0f} s)")
    return failed


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
