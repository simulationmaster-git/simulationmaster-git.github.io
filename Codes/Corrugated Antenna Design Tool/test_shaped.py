"""
test_shaped.py - checks of shaped_reflector.py / shaped_optimizer.py.   python test_shaped.py   (about 5 minutes; --quick skips the 3D MoM)
"""
import os
import sys
import tempfile

import numpy as np

import po_reflector as po
from feed_reflector import run_po_swe
from shaped_optimizer import (BuildErrors, Ellipse, FeedSpec, Mask, Goal, Outside, Points, ShapedProblem, _Objective, analyse_shape, band_sweep, beam_summary, evaluate,
                              export_pattern, load_design, make_problem, optimize_robust, optimize_shape, refine_fullwave, standard_mask, tolerance_analysis, verify_fullwave)
from shaped_reflector import C0, FastSwe, Feed, POOperator, Rim, ShapedReflector, ShapeError, far_field_dbi, to_dbi
from shaped_cassegrain import ShapedCassegrain, make_cassegrain_problem
from swe import SWE

F0 = 12.0
LAM = C0 / (F0 * 1e9)
GAUSS = dict(feed_type="Gaussian", taper_db=12.0)
RESULTS = []


def check(name, value, limit, unit=""):
    ok = bool(value <= limit)
    RESULTS.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {value:.3g} {unit} (limit {limit:g})", flush=True)


def example_swe():
    """A feed-like SWE (Huygens-type source, n_max = 20) with both polarisations of m = +-1."""
    k = 2 * np.pi / LAM

    def G(TH, PH):
        a = np.exp(-(TH / 0.45) ** 2) * np.exp(1j * 1.5 * np.cos(TH))
        return a * np.cos(PH), -a * np.sin(PH)
    s = SWE.from_far_field(k, G, 20, power_W=1.0)
    return s


def random_shape(kind, order, rim, rng, **kw):
    r = ShapedReflector.create(20 * LAM, 0.9, 0.6, rim, 0.8, 3.0, basis=kind, order=order, rim_growth=1.3, **kw)
    r.coef = rng.normal(size=r.basis.n) * 0.03 * LAM
    r.rim.fourier = rng.normal(size=6) * 0.03
    return r


def displaced_feed_checks(swe, quick=False):
    """feed_position.py: horn beside the focus, tilted, or moved along the axis"""
    import feed_position as fp
    from mom_bor import BorMoM
    P = fp.FeedPosition
    spec = FeedSpec(F0, feed_kw=GAUSS)

    r = ShapedReflector.create(40 * LAM, 0.9, 0.6)                              # placing and turning
    f0, f1 = r.feed(F0), r.feed(F0, shift=(0.03, -0.05, 0.02), aim="reflector centre")
    t = 2 * r.F / (1 - f0.g.zf[2])
    c = f0.focus + t * f0.g.zf
    check("aim 'reflector centre': distance of the axis from the reflector centre", np.linalg.norm(np.cross(c - f1.focus, f1.g.zf)) / t, 1e-12)
    M = np.stack([f1.g.xf, f1.g.yf, f1.g.zf])
    check("    axes stay orthonormal", np.abs(M @ M.T - np.eye(3)).max(), 1e-12)
    f2 = r.feed(F0, tilt_deg=(7.0, 0.0))
    check("tilt: angle between the axes (deg)", abs(np.degrees(np.arccos(f2.g.zf @ f0.g.zf)) - 7.0), 1e-9)
    check("    positive tilt points towards +x", f0.g.zf[0] - f2.g.zf[0], 0.0)

    q = po.ReflectorParams(freq_ghz=F0, diameter_cm=40 * LAM * 100, f_over_d=0.9, offset_rel=0.6, theta_start_deg=-6, theta_stop_deg=6, n_points=601, field_accuracy_db=-65)
    old, o = run_po_swe(q, swe, 1.5 * LAM), fp.analyse_feed(r, FeedSpec(F0, swe, 1.5 * LAM), P(x=1e-9))
    check("horn at the focus: gain = original PO module", abs(o["on"]["gain_dbi"] - old.peak_dbi), 2e-3, "dB")
    check("    half-power width", abs(o["on"]["hpbw_deg"][0] - old.hpbw_deg), 5e-3, "deg")
    check("    first sidelobe", abs(o["on"]["sll_db"][0] - old.first_sll_db), 0.05, "dB")

    for fd in (0.35, 0.5, 0.8):                                                 # Lo, IRE Trans. AP-8 (1960): (1 + k u) / (1 + u), u = (D / 4F)^2, k about 0.36
        s = ShapedReflector.create(60 * LAM, fd, basis="radial", order=2)
        o, u = fp.analyse_feed(s, spec, P(x=0.06 * s.F)), (1 / (4 * fd)) ** 2
        check(f"beam deviation factor, f/D {fd} ({o['bdf']:.3f})", abs(o["bdf"] - (1 + 0.36 * u) / (1 + u)), 0.012)
        check("    the beam turns away from the horn", o["turn"][0], -1.0, "deg")
        check("    direction predicted from the path lengths", abs(o["predicted_deg"] - o["turn_deg"]), 0.12, "deg")
    a, b = fp.analyse_feed(s, spec, P(x=0.05)), fp.analyse_feed(s, spec, P(x=-0.05))
    check("mirrored displacement: gain, turn", max(abs(a["off"]["gain_dbi"] - b["off"]["gain_dbi"]), abs(a["turn"][0] + b["turn"][0])), 2e-3)
    rows = fp.feed_scan(s, spec, P(), "z", 0.04, 5)
    check("defocus scan: best gain in the middle", abs(int(np.argmax([v["gain_dbi"] for v in rows])) - 2), 0)
    rows = fp.feed_scan(s, spec, P(), "x", 0.1, 5)
    check("lateral scan: sidelobe rises with the displacement (coma)", rows[2]["sll_scan"] - min(rows[0]["sll_scan"], rows[4]["sll_scan"]), -3.0, "dB")

    k = 2 * np.pi                                                               # BoR MoM with all orders: a sphere lit obliquely is the rotated axial case
    t = np.linspace(0, np.pi, 40); prof = np.stack([np.sin(t), -np.cos(t)], 1); prof[0, 0] = prof[-1, 0] = 0
    B = BorMoM([prof], k)

    def wave(al):
        T = np.array([[np.cos(al), 0, np.sin(al)], [0, 1, 0], [-np.sin(al), 0, np.cos(al)]])
        return (lambda X: np.exp(1j * k * (X @ T[:, 2]))[:, None] * T[:, 0].astype(complex)), T

    def far(d):
        t, p = np.arccos(np.clip(d[:, 2], -1, 1)), np.arctan2(d[:, 1], d[:, 0]); e, f = B.far_field(t, p)
        return (e[:, None] * np.stack([np.cos(t) * np.cos(p), np.cos(t) * np.sin(p), -np.sin(t)], 1) + f[:, None] * np.stack([-np.sin(p), np.cos(p), 0 * p], 1))
    d = np.random.default_rng(0).normal(size=(100, 3)); d /= np.linalg.norm(d, axis=1)[:, None]
    B.solve(wave(0.0)[0]); a = far(d)
    E, T = wave(0.8); m = B.orders(E); B.solve_orders(E, m)
    check(f"BoR MoM with {2 * m + 1} orders: sphere lit from 46 deg", np.abs(far(d @ T.T) - a @ T.T).max() / np.abs(a).max(), 1e-3)

    s = ShapedReflector.create(24 * LAM, 0.8, basis="radial", order=2)
    o = fp.analyse_feed(s, FeedSpec(F0, swe, 1.5 * LAM), P(x=1.2 * LAM, y=-0.8 * LAM, tilt_x=4), fullwave=True)
    check("dish, horn beside the axis: PO - BoR MoM, gain", abs(o["off"]["gain_dbi"] - o["po_off"]["gain_dbi"]), 0.1, "dB")
    check("    beam direction", np.abs(o["off"]["peak"] - o["po_off"]["peak"]).max(), 0.03, "deg")
    check("    radiated / feed power", abs(o["power"] - 1), 0.01)
    c = ShapedCassegrain.create(60 * LAM, 0.35, 19.0, 0.14, "both", "radial", 2)
    o = fp.analyse_feed(c, spec, P(x=1.5 * LAM, aim="reflector centre"), fullwave=not quick)
    check(f"Cassegrain: beam deviation factor ({o['bdf']:.3f})", abs(o["bdf"] - 0.97), 0.04)
    if not quick:
        check("    PO - BoR MoM, gain", abs(o["off"]["gain_dbi"] - o["po_off"]["gain_dbi"]), 0.5, "dB")
        check("    beam direction", np.abs(o["off"]["peak"] - o["po_off"]["peak"]).max(), 0.05, "deg")

    pos = P(0.03, -0.05, 0.0, "reflector centre")                               # the optimiser makes up for the displacement
    kw = dict(diameter_m=30 * LAM, f_over_d=1.0, offset_rel=0.6, beam="ellipse", half_widths=(4, 2), sll_db=-15, guard_deg=3.5)
    a = make_problem([spec], position=pos, **kw)
    u = analyse_shape(a)
    x, y = optimize_shape(make_problem([spec], **kw), 300), optimize_shape(a, 300)
    print(f"      weakest gain: {x.metrics['worst_gain']:.2f} dBi with the horn at the focus, {y.metrics['worst_gain']:.2f} dBi beside it, {u.metrics['worst_gain']:.2f} dBi unshaped")
    check("shaping corrects for a horn beside the focus", x.metrics["worst_gain"] - y.metrics["worst_gain"], 0.25, "dB")
    check("    all limits met", 0 if y.metrics["met"] else 1, 0)
    e = 1e-6 * LAM * np.random.default_rng(3).normal(size=y.refl.basis.n)
    op = a.operator(0, y.refl, np.array([0.5, 2.0]), np.array([1.0, -1.0]), 24, 70)
    G = []
    for sg in (1, -1):
        z = y.refl.copy(); z.coef = y.refl.coef + sg * e; G.append(op.forward(z)[0])
    op.forward(y.refl)
    l = np.array([1 + 1j, 2 - 1j])
    check("    adjoint gradient with a displaced horn (relative)", abs(np.real(np.sum(np.conj(l) * (G[0] - G[1]) / 2)) / (op.gradient(l, 0 * l)[0] @ e) - 1), 1e-3)
    with tempfile.TemporaryDirectory() as t:
        y.refl.save(os.path.join(t, "a.npz")); z = load_design(os.path.join(t, "a.npz"))
        check("    position stored with the design", 0 if z.feed_position == pos else 1, 0)
        c.feed_position = pos; c.save(os.path.join(t, "c.npz"))
        check("    also for a Cassegrain", 0 if load_design(os.path.join(t, "c.npz")).feed_position == pos else 1, 0)
        fp.save_scan(os.path.join(t, "s.csv"), rows)
        check("    scan table: rows", abs(len(open(os.path.join(t, "s.csv")).readlines()) - 6), 0)
    sw = band_sweep(a, y.refl, [FeedSpec(F0, feed_kw=GAUSS)])                    # the horn keeps its place in the sweep
    check("    band sweep uses the horn position", abs(sw[0]["worst_gain"] - y.metrics["worst_gain"]), 0.02, "dB")


def main(quick=False):
    rng = np.random.default_rng(1)
    swe = example_swe()
    displaced_feed_checks(swe, quick)

    th, ph = rng.uniform(0, np.pi, 300), rng.uniform(0, 6, 300)
    a, b = swe.far_field(th, ph), FastSwe(swe).far_field(th, ph)
    check("fast SWE far field = SWE.far_field (relative)", max(np.abs(u - v).max() for u, v in zip(a, b)) / np.abs(a[0]).max(), 1e-11)
    P = rng.normal(size=(500, 3)); P *= (12 * LAM / np.linalg.norm(P, axis=1))[:, None]
    a, b = swe.fields(P), FastSwe(swe).fields(P)
    check("fast SWE fields = SWE.fields (relative)", max(np.abs(u - v).max() / np.abs(u).max() for u, v in zip(a, b)), 1e-11)

    for off in (0.0, 0.6):                                        # an unshaped circular reflector is the original PO code
        q = po.ReflectorParams(freq_ghz=F0, diameter_cm=40 * LAM * 100, f_over_d=0.9, offset_rel=off, theta_start_deg=-6, theta_stop_deg=6,
                               n_points=61, auto_converge=False, n_rho=40, n_phi=100)
        r = ShapedReflector.create(40 * LAM, 0.9, off)
        for name, s in (("ideal feed", None), ("SWE feed", swe)):
            R = po.run_po(q) if s is None else run_po_swe(q, s)
            co, _ = far_field_dbi(r, Feed(r.geometry(F0), s), R.theta, 0 * R.theta, 40, 110)
            e = np.abs(10 ** (co / 20) - 10 ** (R.co_dbi / 20)).max() / 10 ** (R.peak_dbi / 20)
            check(f"unshaped = original PO, {name}, offset {off}", e, 1e-5, "of the peak field")

    pent = LAM * np.array([[10, -8], [12, 6], [0, 11], [-11, 5], [-7, -10]])
    x, y = pent.T                                                 # areas of the rims
    check("polygon area", abs(Rim("polygon", points=pent).area / (0.5 * abs(x @ np.roll(y, -1) - y @ np.roll(x, -1))) - 1), 1e-10)
    X, Y, W = Rim("rectangle", 2.0, 0.5).grid(10, 40)
    check("rectangle quadrature (int x^2 y^2)", abs(np.sum(W * X ** 2 * Y ** 2) / (4 / 9 * 0.125) - 1), 1e-8)

    for kind, order in (("poly", 6), ("bspline", 8), ("radial", 4)):     # adjoint and Jacobian against finite differences
        for rim, kw in (("superellipse", {}), ("polygon", dict(rim_points=pent))):
            r = random_shape(kind, order, rim, rng, **kw)
            tx, ty = rng.uniform(-4, 4, (2, 25)); u, v = rng.normal(size=(2, 25)) + 1j * rng.normal(size=(2, 25))
            op = POOperator(r, Feed(r.geometry(F0), swe), tx, ty, 26, 80, False)
            L = lambda q: (lambda c: np.real(np.vdot(u, c[0]) + np.vdot(v, c[1])))(op.forward(q))
            L(r); g, gr = op.gradient(u, v, 6)
            J = op.jacobian(np.eye(r.basis.n), 6)
            jac = np.real(np.conj(u) @ J[0] + np.conj(v) @ J[1])
            d, dr = rng.normal(size=r.basis.n), rng.normal(size=6)
            p, m = r.copy(), r.copy(); h = 1e-5 * LAM
            p.coef, m.coef = r.coef + h * d, r.coef - h * d
            e1 = abs((L(p) - L(m)) / (2 * h) / (g @ d) - 1)
            p, m = r.copy(), r.copy(); h = 1e-5
            p.rim.fourier, m.rim.fourier = r.rim.fourier + h * dr, r.rim.fourier - h * dr
            e2 = abs((L(p) - L(m)) / (2 * h) / (gr @ dr) - 1)
            check(f"gradient, {kind} surface, {rim} rim", e1, 1e-5); check("    rim gradient", e2, 1e-3)
            check("    Jacobian = adjoint", np.abs(jac - np.r_[g, gr]).max() / np.abs(jac).max(), 1e-11)

    cover = Ellipse(1.0, 0.0, 3.0, 2.0, 20.0)                       # complete objective including every goal and penalty
    r = ShapedReflector.create(20 * LAM, 0.9, 0.6, "superellipse", 0.9, 2.5, basis="poly", order=5, rim_growth=1.1)
    prob = ShapedProblem(r, [FeedSpec(F0, feed_kw=GAUSS), FeedSpec(F0 * 1.05, feed_kw=GAUSS)],
                         [Goal("maximize", cover), Goal("max", Outside(cover, 3, 10), -20, True), Goal("xpd", cover, 40.0),
                          Goal("min", Points([0, 1], [0, 1]), 35.0), Goal("max", Points([6], [6]), 0.0)],
                         min_curvature_lam=40.0, max_deviation_m=0.1 * LAM, optimize_rim=True, rim_harmonics=3, rim_max_growth=1.02)
    r0 = r.copy(); r0.rim.fourier = np.zeros(6)
    obj = _Objective(prob, r0, (20, 60), np.eye(r.basis.n), LAM / 20, 6)
    obj.beta, obj.mu = 3.0, 4.0
    y0, d = rng.normal(size=r.basis.n + 6), rng.normal(size=r.basis.n + 6)
    g = obj(y0)[1]; h = 1e-5
    check("gradient of the complete objective", abs((obj(y0 + h * d)[0] - obj(y0 - h * d)[0]) / (2 * h) / (g @ d) - 1), 1e-3)

    # a dish with a badly defocused feed is re-focused by the shaping
    r = ShapedReflector.create(30 * LAM, 0.9, 0.6, basis="poly", order=5)
    ideal = far_field_dbi(r, Feed(r.geometry(F0), swe), [0.0], [0.0], 30, 90)[0][0]
    prob = ShapedProblem(r, [FeedSpec(F0, swe, 1.5 * LAM)], [Goal("maximize", Points(0, 0))])
    res = optimize_shape(prob, 100, n_tracks=1)
    print(f"      defocused {res.start_metrics['worst_gain']:.2f} -> {res.metrics['worst_gain']:.2f} dBi, ideal focus {ideal:.2f} dBi")
    check("re-focusing recovers the gain", ideal - res.metrics["worst_gain"], 0.05, "dB")

    # contoured beam; the independent check (3x denser directions, converged PO grid) has to confirm the limits
    prob = make_problem([FeedSpec(F0, feed_kw=GAUSS)], 30 * LAM, 1.0, 0.6, "superellipse", 0.9, 2.6, beam="ellipse", half_widths=(4, 2), tilt_deg=25,
                        sll_db=-18, guard_deg=3.0, extent_deg=10.0, order=7)
    res = optimize_shape(prob, 300)
    m = res.metrics
    print(f"      worst coverage gain {res.start_metrics['worst_gain']:.2f} -> {m['worst_gain']:.2f} dBi")
    check("contoured beam: remaining violation", m["penalty"], 0.3, "dB")
    check("contoured beam: curvature limit", 5.0 * LAM / m["min_curvature_radius_m"], 1.02)
    fine = evaluate(prob, res.refl, 4.0, (50, 160))
    check("contoured beam: worst gain on an even finer set", abs(fine["worst_gain"] - m["worst_gain"]), 0.05, "dB")

    with tempfile.TemporaryDirectory() as t:
        f = os.path.join(t, "d.npz"); res.refl.save(f); q = ShapedReflector.load(f)
        x, y, _ = res.refl.rim.grid(5, 20)
        check("save / load", np.abs(q.z(x, y) - res.refl.z(x, y)).max(), 1e-15, "m")
        f = os.path.join(t, "d.csv"); res.refl.export_csv(f)
        D = np.loadtxt(f, delimiter=",", skiprows=1) * 1e-3
        q = res.refl.copy(); q.coef[:] = 0
        check("surface points -> basis fit", q.fit_points(D[:, :3]), 1e-8, "m")
        f = os.path.join(t, "d.stl"); res.refl.export_stl(f)
        n = np.fromfile(f, "<u4", 1, offset=80)[0]
        v = np.fromfile(f, np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), offset=84)
        A = 0.5 * np.sum(np.cross(v["v"][:, 1] - v["v"][:, 0], v["v"][:, 2] - v["v"][:, 0])[:, 2]) * 1e-6
        check("STL: projected area and count", abs(A / res.refl.rim.area - 1) + abs(len(v) - n), 2e-3)

    for bad, txt in ((lambda: Rim("polygon", points=[(1, 0), (2, 0), (2, 1)]), "rim that does not surround its centre"),
                     (lambda: POOperator(q2 := ShapedReflector.create(20 * LAM, 0.05), Feed(q2.geometry(F0), swe), [0], [0], 10, 20).forward(q2),
                      "feed too close to the surface"),
                     (lambda: evaluate(ShapedProblem(q3 := ShapedReflector.create(8 * LAM, 0.9, 0.6), [FeedSpec(F0, swe, -7 * LAM)],
                                                     [Goal("maximize", Points(0, 0))]), q3), "feed pushed into the surface by its defocus")):
        try:
            bad(); RESULTS.append(False); print("FAIL  not rejected: " + txt)
        except ShapeError:
            RESULTS.append(True); print("PASS  rejected: " + txt)

    # polarisation, blockage, tolerances, beam summary
    r = ShapedReflector.create(30 * LAM, 0.7)
    tx, ty = rng.uniform(-6, 6, (2, 40))
    a = POOperator(r, r.feed(F0, swe), tx, ty, 30, 90).forward(r)
    b = POOperator(r, r.feed(F0, swe, pol="y"), -ty, tx, 30, 90).forward(r)      # everything turned by 90 degrees
    check("y polarisation = x polarisation turned by 90 deg", max(np.abs(np.abs(u) - np.abs(v)).max() for u, v in zip(a, b)) / np.abs(a[0]).max(), 1e-4, "of the peak field")
    q = ShapedReflector.create(30 * LAM, 0.7, block_d=6 * LAM)
    c = POOperator(q, q.feed(F0, swe), tx, ty, 30, 90, add_feed_field=False).forward(q)[0]
    hole = ShapedReflector.create(6 * LAM, 3.5)                                   # the blocked centre: same focal length
    f = hole.feed(F0); g0 = r.feed(F0, swe)
    a = POOperator(r, g0, tx, ty, 30, 90, add_feed_field=False).forward(r)[0]; b = POOperator(hole, g0, tx, ty, 20, 60, add_feed_field=False).forward(hole)[0]
    check("feed blockage = full dish - blocked centre", np.abs(a - b - c).max() / np.abs(a).max(), 1e-6, "of the peak field")
    prob = make_problem([FeedSpec(F0, swe)], 40 * LAM, 0.9, beam="pencil")
    bs = beam_summary(prob, prob.refl)
    R = run_po_swe(po.ReflectorParams(freq_ghz=F0, diameter_cm=40 * LAM * 100, f_over_d=0.9, theta_start_deg=-6, theta_stop_deg=6, n_points=801), swe)
    check("beam summary: gain, efficiency, beamwidth, sidelobe", max(abs(bs["gain_dbi"] - R.peak_dbi), abs(bs["efficiency"] - R.efficiency) * 10,
                                                                     abs(bs["hpbw_deg"][0] - R.hpbw_deg), abs(bs["sll_db"] - R.first_sll_db) / 10), 0.02)
    t = tolerance_analysis(prob, prob.refl, LAM / 40, 4 * LAM, 0.0, n=20)
    loss = t["nominal"]["worst_gain"] - t["worst_gain"].mean()
    print(f"      surface error lambda / 40 rms: mean loss {loss:.2f} dB, Ruze {-t['ruze_db']:.2f} dB")
    check("tolerance analysis against Ruze (relative)", abs(loss / -t["ruze_db"] - 1), 0.35)
    sw = band_sweep(prob, prob.refl, [FeedSpec(F0, swe)])
    check("band sweep at the design frequency", abs(sw[0]["worst_gain"] - t["nominal"]["worst_gain"]), 1e-3, "dB")

    # sidelobe masks
    m = standard_mask("ITU-R S.580-6", 125.0)
    check("mask ITU-R S.580-6 at 1, 10, 23, 30, 90 deg", np.abs(m.at([1, 10, 23, 30, 90]) - [29, 4, -3.5, 32 - 25 * np.log10(30), -10]).max(), 1e-9, "dB")
    m = standard_mask("FCC 25.209 Ku-band", 60.0)
    check("mask FCC 25.209 at 2, 8, 15, 100 deg", np.abs(m.at([2, 8, 15, 100]) - [29 - 25 * np.log10(2), 8, 32 - 25 * np.log10(15), 0]).max(), 1e-9, "dB")
    check("mask from points, no limit outside", np.abs(Mask("x", points=[(1, 20), (3, 10)]).at([0.5, 2, 4]) - [200, 15, 200]).max(), 1e-9, "dB")
    prob = make_problem([FeedSpec(F0, swe)], 40 * LAM, 0.9, 0.6, beam="pencil", sidelobes="envelope A, B", envelope=(29, 25), order=6)
    res = optimize_shape(prob, 100, n_tracks=1)
    check("envelope 29 - 25 log(theta): violation", res.metrics["penalty"], 0.1, "dB")

    # build errors inside the optimisation
    prob = make_problem([FeedSpec(F0, feed_kw=GAUSS)], 30 * LAM, 1.0, 0.6, "superellipse", 0.9, 2.6, beam="ellipse", half_widths=(4, 2), tilt_deg=25,
                        sll_db=-14, guard_deg=3.0, extent_deg=10.0, order=6)
    prob.errors = BuildErrors(LAM / 200, LAM / 80, n=5)
    r0 = prob.refl.copy(); r0.coef = rng.normal(size=r0.basis.n) * 0.02 * LAM
    obj = _Objective(prob, r0, (20, 60), np.eye(r0.basis.n), LAM / 20, 0)
    obj.beta, obj.mu = 3.0, 4.0
    y0, d = r0.coef / (LAM / 20), rng.normal(size=r0.basis.n)
    g = obj(y0)[1]; h = 1e-5
    check("gradient of the objective with build errors", abs((obj(y0 + h * d)[0] - obj(y0 - h * d)[0]) / (2 * h) / (g @ d) - 1), 1e-4)
    prob.errors = None
    res = optimize_shape(prob, 250)
    rob = optimize_robust(prob, res, BuildErrors(LAM / 250, LAM / 85), rounds=2, maxiter=100)
    a, b = (np.percentile(t["penalty"], 50) for t in rob.info["robust"])
    print(f"      build errors: median violation {a:.2f} -> {b:.2f} dB; {rob.info['allowable'][0]} -> {rob.info['allowable'][1]}")
    check("robust optimisation: violation of a typical antenna, new / old", b / max(a, 1e-9), 0.5)

    # STEP
    from step_export import write_step
    with tempfile.TemporaryDirectory() as t:
        f = os.path.join(t, "a.step")
        rep = write_step(f, rob.refl.surfaces())
        txt = open(f).read()
        check("STEP file: deviation from the design", max(rep.values()), 0.0021, "mm")
        check("STEP file: one trimmed B-spline face", abs(txt.count("ADVANCED_FACE(") - 1) + abs(txt.count("B_SPLINE_SURFACE_WITH_KNOTS(") - 1), 0)
        try:
            from OCP.BRepCheck import BRepCheck_Analyzer
            from OCP.STEPControl import STEPControl_Reader
            q = STEPControl_Reader(); q.ReadFile(f); q.TransferRoots()
            check("STEP file: valid in OpenCascade (0 = yes)", 0 if BRepCheck_Analyzer(q.OneShape()).IsValid() else 1, 0)
        except ImportError:
            print("      (OpenCascade not installed: validity of the STEP file not checked)")

    # Cassegrain: unshaped = cassegrain.py, exact gradients of both surfaces, shaping raises the gain
    import cassegrain as cg
    c = ShapedCassegrain.create(50 * LAM, 0.35, 19.0, 0.16); fd = c.feed(F0, swe)
    th = np.linspace(-3, 3, 61)
    R = cg.run_cassegrain(cg.CassegrainParams(freq_ghz=F0, diameter_m=50 * LAM, main_f_over_d=0.35, feed_edge_deg=19, sub_d_over_d=0.16,
                                              theta_start_deg=-3, theta_stop_deg=3, n_points=61, ppw=1.5), swe)
    co = to_dbi(c.operator(fd, th, 0 * th, 30, 90, 30, 140).forward(c)[0])
    check("classical Cassegrain = cassegrain.py", np.abs(10 ** (co / 20) - 10 ** (R.result.co_dbi / 20)).max() / 10 ** (R.gain_dbi / 20), 1e-4, "of the peak field")
    for shape in ("sub", "main", "both"):
        for direct in (False, True):
            c = ShapedCassegrain.create(42 * LAM, 0.35, 19.0, 0.18, shape, "poly", 5, rim_kind="superellipse", aspect=0.9, exponent=2.5,
                                        n_struts=3, strut_width_m=0.02)
            c0, d = rng.normal(size=(2, c.basis.n)); c0 = 0.02 * LAM * c0; h = 1e-5 * LAM
            tx, ty = rng.uniform(-3, 3, (2, 25)); u, v = rng.normal(size=(2, 25)) + 1j * rng.normal(size=(2, 25))
            op = c.operator(c.feed(F0, swe), tx, ty, 20, 70, 16, 70, add_feed_field=direct)

            def L(q):
                c.coef = q; e = op.forward(c); return np.real(np.vdot(u, e[0]) + np.vdot(v, e[1]))
            e1 = L(c0 + h * d) - L(c0 - h * d); L(c0)
            g = op.gradient(u, v)[0]; J = op.jacobian(np.eye(c.basis.n))
            check(f"Cassegrain gradient, shape {shape}, direct fields {direct}", abs(e1 / (2 * h) / (g @ d) - 1), 1e-5)
            check("    Jacobian = adjoint", np.abs(np.real(np.conj(u) @ J[0] + np.conj(v) @ J[1]) - g).max() / np.abs(g).max(), 1e-11)
    prob = make_cassegrain_problem([FeedSpec(F0, feed_kw=GAUSS)], 80 * LAM, 0.35, 19.0, 0.1, "both", 6, basis="radial", beam="pencil")
    res = optimize_shape(prob, 150)
    v = verify_fullwave(prob, res.refl, seg_per_lambda=8)
    print(f"      Cassegrain: PO {res.start_metrics['worst_gain']:.2f} -> {res.metrics['worst_gain']:.2f} dBi, full wave of the shaped antenna {v['mom']['worst_gain']:.2f} dBi")
    check("Cassegrain: gain from shaping (negative = improvement)", res.start_metrics["worst_gain"] - res.metrics["worst_gain"], -0.2, "dB")
    check("shaped Cassegrain: PO - BoR MoM", abs(v["mom"]["worst_gain"] - res.metrics["worst_gain"]), 0.5, "dB")
    with tempfile.TemporaryDirectory() as t:
        f = os.path.join(t, "c.npz"); res.refl.save(f); q = ShapedCassegrain.load(f)
        x, y, _ = res.refl.sub.rim.grid(5, 20)
        check("Cassegrain save / load", max(np.abs(a.z(x, y) - b.z(x, y)).max() for (_, a), (_, b) in zip(q.surfaces(), res.refl.surfaces())), 1e-14, "m")

    # correction of a shaped Cassegrain beam with the full-wave solution (PO alone misses the sidelobe limit)
    prob = make_cassegrain_problem([FeedSpec(F0, feed_kw=GAUSS)], 60 * LAM, 0.35, 19.0, 0.14, "both", 6, basis="radial", beam="ellipse",
                                   half_widths=(1.7, 1.7), sll_db=-15, guard_deg=1.6)
    res = optimize_shape(prob, 200)
    out, v = refine_fullwave(prob, res, 6, seg_per_lambda=8)
    b, a = out.info["fullwave_before"], out.info["fullwave"]
    print(f"      full wave: worst gain {b['worst_gain']:.2f}, limits missed by {b['penalty']:.2f} dB -> {a['worst_gain']:.2f}, {a['penalty']:.2f} dB")
    check("full-wave refinement: remaining violation", a["penalty"], 0.3, "dB")
    import dataclasses
    t = tolerance_analysis(dataclasses.replace(prob, correction=out.info["correction"]), out.refl, 0.0, None, 0.0, n=1)
    check("tolerance analysis of a refined design starts from the full-wave result", abs(t["nominal"]["worst_gain"] - a["worst_gain"]), 0.05, "dB")
    with tempfile.TemporaryDirectory() as t:
        out.refl.save(os.path.join(t, "c.npz")); q = load_design(os.path.join(t, "c.npz"))
        check("reloaded design has the same metrics", abs(evaluate(prob, q)["worst_gain"] - out.metrics["worst_gain"]), 1e-9, "dB")
        export_pattern(prob, q, os.path.join(t, "p.csv"), 21)
        D = np.loadtxt(os.path.join(t, "p.csv"), delimiter=",", skiprows=1)
        check("pattern file: rows", abs(len(D) - 441), 0)
        files = export_pattern(prob, q, os.path.join(t, "w.csv"), 21, fullwave=True)
        C = np.loadtxt(files[1], delimiter=",", skiprows=1)
        w = verify_fullwave(prob, q)
        check("full-wave cuts: boresight gain", abs(C[np.argmin(np.abs(C[:, 3])), 4] - float(w["field_dbi"](np.array([0.0]), np.array([0.0]))[0][0])), 1e-3, "dB")
        k = C[:, 2] == 0                                      # power in the sphere from the cuts phi = 0, 45, 90 deg (axisymmetric antenna)
        th, U = np.radians(C[k, 3]), [10 ** (C[C[:, 2] == p, 4] / 10) + 10 ** (C[C[:, 2] == p, 5] / 10) for p in (0, 90)]
        P = 0.5 * np.sum((U[0] + U[1]) * np.abs(np.sin(th))) * (th[1] - th[0]) / 4
        check("full-wave cuts: radiated / feed power", abs(P - 1), 0.1); check("    the same in the verification", abs(P - w["power"]), 2e-3)
        sw = band_sweep(prob, q, prob.feeds, fullwave=True)
        check("full-wave band sweep = verification", abs(sw[0]["worst_gain"] - w["mom"]["worst_gain"]), 1e-6, "dB")

    # full wave: axisymmetric flat-top beam (BoR MoM)
    prob = make_problem([FeedSpec(F0, feed_kw=GAUSS)], 30 * LAM, 0.8, 0.0, beam="ellipse", half_widths=(6, 6), sll_db=-15, guard_deg=4, basis="radial", order=8)
    res = optimize_shape(prob, 300)
    v = verify_fullwave(prob, res.refl)
    print(f"      flat top: PO worst {v['po']['worst_gain']:.2f}, full wave ({v['method']}) {v['mom']['worst_gain']:.2f} dBi")
    check("flat top: curvature limit", 5.0 * LAM / res.metrics["min_curvature_radius_m"], 1.03)
    check("PO - BoR MoM, worst gain of the shaped dish", abs(v["po"]["worst_gain"] - v["mom"]["worst_gain"]), 0.3, "dB")
    if not quick:                                                 # full wave: small asymmetric contoured beam (3D RWG MoM)
        prob = make_problem([FeedSpec(F0, feed_kw=GAUSS)], 5.2 * LAM, 0.9, 0.62, "superellipse", 0.9, 3.0, beam="ellipse", half_widths=(11, 7), tilt_deg=20, order=5)
        res = optimize_shape(prob, 200)
        v = verify_fullwave(prob, res.refl)
        x, y = prob.goals[0].region.sample(1.5)
        d = v["field_dbi"](x, y)[0] - v["po_dbi"](x, y)[0]
        print(f"      contoured beam, 5 wavelengths: PO worst {v['po']['worst_gain']:.2f}, full wave ({v['method']}, {v['unknowns']}) {v['mom']['worst_gain']:.2f} dBi")
        check("PO - RWG MoM over the coverage, rms", np.sqrt(np.mean(d ** 2)), 0.4, "dB")
    print(f"\n{sum(RESULTS)} of {len(RESULTS)} checks passed")
    return all(RESULTS)


if __name__ == "__main__":
    sys.exit(0 if main("--quick" in sys.argv) else 1)
