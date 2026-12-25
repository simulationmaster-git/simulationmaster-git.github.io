"""
feed_position.py - a feed that does not stand at the focus or does not point along the usual axis.

FeedPosition describes where the horn stands:
    x, y, z     displacement of its phase centre from the focus, in metres and in the coordinates of the reflector: x is the direction of
                the dish offset, y is across, z is along the beam.  For a Cassegrain the focus is the secondary focus in front of the horn.
    aim         "keep axis": the horn is moved without turning it;  "reflector centre": it is turned so that its axis still meets the
                reflector (Cassegrain: the subreflector) in the same point.
    tilt_x/_y   additional turn in degrees; a positive angle moves the point where the axis meets the reflector towards +x / +y.

A lateral displacement turns the beam to the opposite side by a little less than the angle of the displacement (the beam deviation factor)
and costs gain; the sidelobe next to the axis rises (coma).  This module finds the displaced beam, measures it and compares it with the beam
of the feed at the focus:

    beam_report()    direction, gain, widths, sidelobes and cross-polarisation of the main beam
    analyse_feed()   the beam of the displaced feed next to that of the feed at the focus, with PO or in full wave
    feed_scan()      the same numbers while the horn moves along x, y or z
"""
import dataclasses
from dataclasses import dataclass
from typing import Optional

import numpy as np

AIMS = ["keep axis", "reflector centre"]
C0 = 299_792_458.0


@dataclass(frozen=True)
class FeedPosition:
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    aim: str = AIMS[0]
    tilt_x: float = 0.0
    tilt_y: float = 0.0

    def __post_init__(self):
        if self.aim not in AIMS:
            raise ValueError(f"unknown aim '{self.aim}' of the feed (use one of {AIMS})")
        if not np.all(np.isfinite([self.x, self.y, self.z, self.tilt_x, self.tilt_y])):
            raise ValueError("the position of the feed has to be given in numbers")
        if max(abs(self.tilt_x), abs(self.tilt_y)) > 80:
            raise ValueError("the feed cannot be tilted by more than 80 degrees")

    @property
    def shift(self):
        return (self.x, self.y, self.z)

    @property
    def tilt(self):
        return (self.tilt_x, self.tilt_y)

    @property
    def active(self) -> bool:
        return any(v != 0 for v in (*self.shift, *self.tilt))

    @property
    def on_axis(self) -> bool:
        """The feed is still rotationally symmetric about the axis of a centred reflector (at most moved along it)."""
        return self.x == 0 and self.y == 0 and self.tilt == (0, 0)

    def text(self) -> str:
        s = f"horn at x {self.x * 1e3:+.1f}, y {self.y * 1e3:+.1f}, z {self.z * 1e3:+.1f} mm from the focus"
        s += ", aimed at the reflector centre" if self.aim == AIMS[1] and self.active else ""
        return s + (f", tilted by {self.tilt_x:+.2f} / {self.tilt_y:+.2f} deg in x / y" if self.tilt != (0, 0) else "")


def position_arrays(p: FeedPosition) -> dict:
    """Entries for a design file"""
    return dict(feed_position=[*p.shift, *p.tilt], feed_aim=p.aim)


def position_from(d) -> FeedPosition:
    """From a design file; files of older versions have the feed at the focus"""
    if "feed_position" not in d:
        return FeedPosition()
    x, y, z, tx, ty = (float(v) for v in d["feed_position"])
    return FeedPosition(x, y, z, str(d["feed_aim"]), tx, ty)


def place(geom, shift, aim: str = AIMS[0], tilt=(0.0, 0.0), aim_point=None) -> None:
    """Move the feed of a po_reflector.Geometry (focus = phase centre, axes xf, yf, zf) and turn it by the smallest rotation."""
    shift = np.asarray(shift, float)
    old = np.asarray(geom.zf, float)
    geom.focus = geom.focus + shift
    z = old
    if aim == AIMS[1] and aim_point is not None and np.any(shift):
        z = np.asarray(aim_point, float) - geom.focus
        z = z / np.linalg.norm(z)
    elif aim not in AIMS:
        raise ValueError(f"unknown aim '{aim}' of the feed (use one of {AIMS})")
    if tilt[0] or tilt[1]:
        e = np.eye(3)[:2]
        e = [u - (u @ z) * z for u in e]
        z = z + sum(np.tan(np.radians(t)) * u / np.linalg.norm(u) for t, u in zip(tilt, e))
        z = z / np.linalg.norm(z)
    v, c = np.cross(old, z), float(old @ z)
    if np.linalg.norm(v) > 1e-15:
        K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
        T = np.eye(3) + K + K @ K / (1 + c)
        geom.xf, geom.yf, geom.zf = T @ geom.xf, T @ geom.yf, T @ geom.zf


# --------------------------------------------------------------------------- #
# the displaced beam
# --------------------------------------------------------------------------- #
def path_change(refl, x, y, shift):
    """Change of the path length feed - aperture point (x, y) of the main reflector when the feed moves by `shift` (classical surfaces)"""
    s = np.asarray(shift, float)
    geo = getattr(refl, "geo", None)
    if geo is None:
        z = (x * x + y * y) / (4 * refl.F)
        return np.sqrt((x - s[0]) ** 2 + (y - s[1]) ** 2 + (z - refl.F - s[2]) ** 2) - np.sqrt(x * x + y * y + (z - refl.F) ** 2)
    rho = np.hypot(x, y)                                                       # Cassegrain: direction of the ray at the horn
    thf = 2 * np.arctan(rho / (2 * geo.Fm) / geo.M)
    u = np.stack([np.sin(thf) * x / np.maximum(rho, 1e-12), np.sin(thf) * y / np.maximum(rho, 1e-12), np.cos(thf)], 1)
    r = (geo.c ** 2 - geo.a ** 2) / (geo.c * np.cos(thf) - geo.a)              # horn - subreflector
    return np.linalg.norm(r[:, None] * u - s, axis=1) - r


def predicted_turn(refl, shift) -> np.ndarray:
    """(theta cos phi, theta sin phi) in degrees by which the beam turns: slope of the path change over the (tapered) aperture"""
    if not np.any(shift):
        return np.zeros(2)
    x, y, w = refl.rim.grid(16, 48)
    X, Y = x - refl.rim.x0, y - refl.rim.y0
    w = np.sqrt(w * (1 - 0.7 * (np.hypot(X, Y) / refl.rim.r_max) ** 2))
    L = path_change(refl, x, y, shift)
    z = (x * x + y * y) / (4 * refl.F)
    d = np.zeros(2)
    for _ in range(4):
        rhs = L - (np.sqrt(max(0.0, 1 - d @ d)) - 1) * z
        d = np.linalg.lstsq(np.stack([X, Y, np.ones_like(X)], 1) * w[:, None], rhs * w, rcond=None)[0][:2]
        d *= min(1.0, 0.95 / max(np.linalg.norm(d), 1e-12))
    s = np.linalg.norm(d)
    return np.degrees(d * (np.arcsin(s) / s if s > 0 else 1.0))


def _dbi(e):
    from shaped_reflector import to_dbi
    return to_dbi(e)


def _peak(field, centre, half, bw):
    """Direction (deg) of the largest co-polar gain near `centre`; the search window follows the beam if it lies outside."""
    c = np.asarray(centre, float)
    for _ in range(6):
        n = int(np.clip(2 * np.ceil(half / (0.4 * bw)) + 1, 15, 91))
        t = np.linspace(-half, half, n)
        X, Y = (c[i] + q.ravel() for i, q in enumerate(np.meshgrid(t, t)))
        G = _dbi(field(X, Y)[0])
        i = int(np.argmax(G))
        p = np.array([X[i], Y[i]])
        if np.max(np.abs(p - c)) < half - 1.5 * (t[1] - t[0]):
            break
        c = p
    step = t[1] - t[0]
    for _ in range(4):
        q = np.linspace(-step, step, 7)
        X, Y = (p[j] + v.ravel() for j, v in enumerate(np.meshgrid(q, q)))
        i = int(np.argmax(_dbi(field(X, Y)[0])))
        p, step = np.array([X[i], Y[i]]), step / 3
    return p


def _lobes(t, g):
    """(half-power width, highest sidelobe relative to the peak) of a cut with the beam at t = 0"""
    import po_reflector as po
    j = int(np.argmax(np.where(np.abs(t) < 0.15 * t[-1], g, -1e9)))
    a, b = j, j
    while a > 0 and g[a - 1] <= g[a]:
        a -= 1
    while b < len(g) - 1 and g[b + 1] >= g[b] - 1e-12 and b == j or b < len(g) - 1 and g[b + 1] <= g[b]:
        b += 1
    out = np.concatenate([g[:a], g[b + 1:]])
    return po._hpbw(t, g, j), (float(out.max() - g[j]) if len(out) else None)


def beam_report(field, refl, lam: float, centre=(0.0, 0.0), plane=None, spill: Optional[float] = None, n_map: int = 61) -> dict:
    """Measures the main beam of field(tx, ty) -> (co, cross) amplitudes near the direction `centre` (deg).  plane: unit vector of the first
    cut, the second one is at right angles to it."""
    bw = np.degrees(lam / (2 * refl.rim.r_max))
    p = _peak(field, centre, 4 * bw + 0.3 * float(np.hypot(*centre)), bw)
    u = np.array([1.0, 0.0]) if plane is None else np.asarray(plane, float)
    v = np.array([-u[1], u[0]])
    t = np.linspace(-9 * bw, 9 * bw, 541)
    cuts = []
    for q in (u, v):
        co, cx = field(p[0] + t * q[0], p[1] + t * q[1])
        cuts.append((_dbi(co), _dbi(cx)))
    gain = float(max(c[0].max() for c in cuts))
    L = [_lobes(t, c[0]) for c in cuts]
    s = np.linspace(-1.5 * bw, 1.5 * bw, 21)
    X, Y = np.meshgrid(p[0] + s, p[1] + s)
    xp = float(_dbi(field(X.ravel(), Y.ravel())[1]).max() - gain)
    eff = 10 ** (gain / 10) / (4 * np.pi * refl.rim.area / lam ** 2)
    p = np.where(np.abs(p) < 0.002 * bw, 0.0, p)
    return dict(peak=p, gain_dbi=gain, efficiency=float(eff), hpbw_deg=[q[0] for q in L], sll_db=[q[1] for q in L], xpol_db=xp,
                spill_db=None if spill is None else float(-10 * np.log10(max(spill, 1e-30))), t=t, cuts=cuts, plane=u, bw=bw, field=field)


def po_field(refl, feed, centre, lam, add_feed_field=True):
    """(field(tx, ty), intercepted power) by physical optics, on a grid that is converged around the displaced beam"""
    from shaped_reflector import converged_grid
    bw = np.degrees(lam / (2 * refl.rim.r_max))
    h = 9.5 * bw + 0.4 * float(np.hypot(*centre))
    c = np.asarray(centre, float)
    ext = (c[0] + h * np.array([0, -1, 1, 0, 0]), c[1] + h * np.array([0, 0, 0, -1, 1]))
    grid = converged_grid(refl, feed, *ext, -50.0)
    op = refl.operator(feed, *ext, *grid, add_feed_field=add_feed_field)
    op.forward(refl)
    return (lambda tx, ty: refl.operator(feed, np.ravel(tx), np.ravel(ty), *grid, add_feed_field=add_feed_field).forward(refl)), op.intercepted_power()


def analyse_feed(refl, spec, position: FeedPosition, fullwave: bool = False, seg_per_lambda: float = 10.0, progress=None) -> dict:
    """Beam of `refl` (ShapedReflector or ShapedCassegrain) with the feed `spec` (shaped_optimizer.FeedSpec) at `position`, next to the beam of
    the feed at the focus.  Returns dict(on=beam_report, off=beam_report, turn_deg, loss_db, ...); with fullwave also 'po' = the PO report."""
    say = progress or (lambda s: None)
    lam = C0 / (spec.freq_ghz * 1e9)
    out = dict(position=position, freq_ghz=spec.freq_ghz, method="PO" if len(refl.surfaces()) == 1 else "PO-PO", refl=refl, spec=spec)
    at = lambda q: dataclasses.replace(spec, shift=q.shift, aim=q.aim, tilt_deg=q.tilt)
    turn = predicted_turn(refl, position.shift)

    def one(q, centre, plane):
        s = at(q)
        fd = s.place(refl)
        f, spill = po_field(refl, fd, centre, lam)
        r = beam_report(f, refl, lam, centre, plane, spill)
        if not fullwave:
            return r, r
        from shaped_optimizer import Goal, Points, ShapedProblem, verify_fullwave
        v = verify_fullwave(ShapedProblem(refl, [s], [Goal("maximize", Points(*r["peak"]))]), refl, seg_per_lambda=seg_per_lambda, progress=say)
        out["method"], out["unknowns"], out["power"], out["orders"] = f"full wave, {v['method']}", v["unknowns"], v.get("power"), v.get("orders")
        w = beam_report(v["field"], refl, lam, r["peak"], plane)
        w["spill_db"] = r["spill_db"]
        return w, r
    n = np.linalg.norm(turn)
    plane = turn / n if n > 1e-6 else np.array([1.0, 0.0])
    say("feed at the focus ...")
    out["on"], on_po = one(FeedPosition(), (0.0, 0.0), plane)
    say("displaced feed ...")
    out["off"], off_po = one(position, turn, plane)
    if fullwave:
        out["po_on"], out["po_off"] = on_po, off_po
    d = out["off"]["peak"] - out["on"]["peak"]
    out.update(turn=d, turn_deg=float(np.hypot(*d)), loss_db=out["on"]["gain_dbi"] - out["off"]["gain_dbi"], predicted_deg=float(n))
    out["bdf"] = beam_deviation_factor(refl, position, out["turn_deg"])
    fd = at(position).place(refl)
    out["feed_point"], out["feed_axis"] = fd.focus, fd.g.zf
    return out


def beam_deviation_factor(refl, position: FeedPosition, turn_deg: float) -> Optional[float]:
    """Turn of the beam / angle of the lateral feed displacement seen from the reflector centre.  Only for centred antennas."""
    lat = float(np.hypot(position.x, position.y))
    if lat == 0 or abs(refl.rim.x0) + abs(refl.rim.y0) > 1e-9:
        return None
    geo = getattr(refl, "geo", None)
    f = refl.F if geo is None else geo.f_equiv
    return float(np.radians(turn_deg) / np.arctan(lat / f))


def auto_scan_range(refl, lam: float, axis: str) -> float:
    """Feed travel (m) that turns the beam by about 4 beamwidths, or for z changes the path by half a wavelength between centre and rim.
    The horn of a Cassegrain stays in the shadow of the subreflector and well in front of it."""
    geo = getattr(refl, "geo", None)
    if axis != "z":
        f = 5 * lam / (2 * refl.rim.r_max)
        return f * refl.F if geo is None else min(f * geo.f_equiv, 0.8 * geo.rho_s)
    x, y, _ = refl.rim.grid(8, 24)
    z = 0.5 * lam / max(np.ptp(path_change(refl, x, y, (0, 0, 1e-3 * lam))) / (1e-3 * lam), 0.02)
    return z if geo is None else min(z, 0.3 * (geo.z_sub_vertex - geo.F2[2]))


def feed_scan(refl, spec, position: FeedPosition, axis: str = "x", reach: Optional[float] = None, n: int = 11, progress=None, stop=None) -> list:
    """Moves the horn along x, y or z from -reach to +reach (m) around `position` (PO).  One dict per position;
    positions too close to a reflector are left out."""
    from shaped_reflector import ShapeError
    if axis not in "xyz" or len(axis) != 1:
        raise ValueError("the feed scan goes along x, y or z")
    lam = C0 / (spec.freq_ghz * 1e9)
    reach = reach or auto_scan_range(refl, lam, axis)
    rows, error = [], None
    for i, v in enumerate(np.linspace(-reach, reach, n)):
        if stop is not None and stop():
            break
        q = dataclasses.replace(position, **{axis: getattr(position, axis) + v})
        if progress:
            progress(f"feed scan {i + 1}/{n}: {axis} = {getattr(q, axis) * 1e3:+.1f} mm")
        s = dataclasses.replace(spec, shift=q.shift, aim=q.aim, tilt_deg=q.tilt)
        turn = predicted_turn(refl, q.shift)
        m = np.linalg.norm(turn)
        try:
            f, spill = po_field(refl, s.place(refl), turn, lam)
        except ShapeError as exc:
            error = exc
            continue
        r = beam_report(f, refl, lam, turn, turn / m if m > 1e-6 else ([0.0, 1.0] if axis == "y" else None), spill)
        rows.append(dict(axis=axis, x_mm=q.x * 1e3, y_mm=q.y * 1e3, z_mm=q.z * 1e3, value_mm=getattr(q, axis) * 1e3, tx_deg=float(r["peak"][0]),
                         ty_deg=float(r["peak"][1]), gain_dbi=r["gain_dbi"], hpbw_scan=r["hpbw_deg"][0], hpbw_cross=r["hpbw_deg"][1],
                         sll_scan=r["sll_db"][0], sll_cross=r["sll_db"][1], xpol_db=r["xpol_db"], spill_db=r["spill_db"]))
    if not rows:
        raise error or ValueError("stopped before the first position")
    return rows


# --------------------------------------------------------------------------- #
# text, plots, files
# --------------------------------------------------------------------------- #
def report_text(o: dict) -> str:
    a, b = o["on"], o["off"]
    f = lambda v, s=".2f": "?" if v is None else format(v, s)
    line = lambda r: (f"{r['gain_dbi']:.2f} dBi, eff. {r['efficiency'] * 100:.1f} %, beam ({r['peak'][0]:.2f}, {r['peak'][1]:.2f}) deg, width {f(r['hpbw_deg'][0])} / "
                      f"{f(r['hpbw_deg'][1])} deg, sidelobe {f(r['sll_db'][0], '.1f')} / {f(r['sll_db'][1], '.1f')} dB, X-pol {r['xpol_db']:.1f} dB"
                      + (f", spill {r['spill_db']:.2f} dB" if r["spill_db"] is not None else ""))
    P, z = np.round(o["feed_point"] * 1e3, 1) + 0.0, np.round(o["feed_axis"], 4) + 0.0                      # + 0.0: no '-0.0'
    s = (f"[{o['method']}, {o['freq_ghz']:.2f} GHz] {o['position'].text()}\n"
         f"horn at the focus: {line(a)}\n"
         f"horn as placed   : {line(b)}\n"
         f"beam turned by {o['turn_deg']:.2f} deg ({o['turn_deg'] / (a['hpbw_deg'][0] or a['bw']):.1f} beamwidths)"
         + (f", beam deviation factor {o['bdf']:.2f}" if o["bdf"] is not None else "") + f", gain change {-o['loss_db']:+.2f} dB   "
         f"(first number: along the turn, second: across)\n"
         f"mounting: phase centre at ({P[0]:.1f}, {P[1]:.1f}, {P[2]:.1f}) mm, axis along ({z[0]:.4f}, {z[1]:.4f}, {z[2]:.4f}); origin at the vertex of the main reflector")
    if "po_off" in o:
        s += (f"\nPO for comparison: at the focus {o['po_on']['gain_dbi']:.2f} dBi, as placed {o['po_off']['gain_dbi']:.2f} dBi at "
              f"({o['po_off']['peak'][0]:.2f}, {o['po_off']['peak'][1]:.2f}) deg"
              + (f"; radiated / feed power {o['power']:.2f}" if o.get("power") else ""))
    w = position_warning(o["refl"], o["position"])
    return s + (f"\nnote: {w}" if w else "")


def position_warning(refl, position: FeedPosition) -> str:
    lat = float(np.hypot(position.x, position.y))
    geo = getattr(refl, "geo", None)
    if geo is not None and lat > geo.rho_s:
        return "the horn stands outside the shadow of the subreflector and would block part of the beam; this is not included"
    if geo is not None and lat > 0.6 * geo.rho_s:
        return "the horn may stick out of the shadow of the subreflector, depending on its size; this is not included"
    return ""


def plot_report(fig, o: dict) -> None:
    """Section with the horn, beam contours of both feed positions, cuts through both beams"""
    fig.clear()
    gs = fig.add_gridspec(2, 2, height_ratios=[1.15, 1])
    a1, a2, a3 = fig.add_subplot(gs[0, 0]), fig.add_subplot(gs[0, 1]), fig.add_subplot(gs[1, :])
    draw_section(a1, o["refl"], o["spec"], o["position"])
    on, off = o["on"], o["off"]
    c = 0.5 * (on["peak"] + off["peak"])
    h = 0.5 * max(np.abs(on["peak"] - off["peak"]).max(), 0) + 4 * on["bw"]
    X, Y = np.meshgrid(np.linspace(c[0] - h, c[0] + h, 71), np.linspace(c[1] - h, c[1] + h, 71))
    g = lambda r: _dbi(r["field"](X.ravel(), Y.ravel())[0]).reshape(X.shape)
    G = g(off)
    top = off["gain_dbi"]
    im = a2.contourf(X, Y, np.maximum(G, top - 35), levels=np.linspace(top - 35, top + 0.01, 29), cmap="Blues")
    a2.contour(X, Y, G, levels=[top - 20, top - 10, top - 3], colors="#334", linewidths=0.7)
    a2.contour(X, Y, g(on), levels=[on["gain_dbi"] - 3], colors="0.55", linewidths=1.2, linestyles="--")
    a2.plot(*on["peak"], "+", color="0.45", ms=9, label="horn at the focus (3 dB contour)"); a2.plot(*off["peak"], "+", color="#d1495b", ms=9, label="horn as placed")
    fig.colorbar(im, ax=a2, label="co-polar gain (dBi)", format="%.0f")
    a2.set_aspect("equal"); a2.set_xlabel("theta cos phi (deg)"); a2.set_ylabel("theta sin phi (deg)"); a2.legend(fontsize=6.5, loc="best")
    a2.set_title(f"Beam, horn as placed ({o['method']}, {o['freq_ghz']:.2f} GHz)", fontsize=9)
    u = off["plane"]
    s0, s1 = float(on["peak"] @ u), float(off["peak"] @ u)
    a3.plot(on["t"] + s0, on["cuts"][0][0], color="0.6", lw=1.2, label="horn at the focus")
    a3.plot(off["t"] + s1, off["cuts"][0][0], color="#1f6f8b", label="horn as placed, cut along the turn")
    a3.plot(off["t"] + s1, off["cuts"][1][0], color="#e07a1f", lw=1.1, label="horn as placed, cut across")
    a3.plot(off["t"] + s1, off["cuts"][0][1], color="#1f6f8b", lw=0.8, ls=":", label="cross-polar")
    if "po_off" in o:
        q = o["po_off"]; a3.plot(q["t"] + float(q["peak"] @ u), q["cuts"][0][0], "k--", lw=0.8, label="PO, cut along the turn")
    a3.set_ylim(on["gain_dbi"] - 50, on["gain_dbi"] + 14); a3.grid(True, alpha=0.4); a3.legend(fontsize=7, ncol=3, loc="upper right")
    a3.set_xlabel("angle in the direction of the turn (deg)"); a3.set_ylabel("gain (dBi)"); a3.set_title("Cuts through the beams", fontsize=9)
    fig.tight_layout()


def draw_section(ax, refl, spec, position: FeedPosition) -> None:
    """Section through the reflector(s) with the horn at the focus (grey) and where it stands, and its rays.  Cassegrain: the region
    of the horn and the subreflector"""
    j = 1 if (abs(refl.rim.x0) < 1e-9 and abs(position.y) + abs(position.tilt_y) * 1e-3 > abs(position.x) + abs(position.tilt_x) * 1e-3) else 0
    name = "xy"[j]
    P = lambda t: (t, 0 * t) if j == 0 else (0 * t, t)
    surf = refl.surfaces()
    for i, (_, r) in enumerate(surf):
        e = r.rim.radius(np.array([np.pi, 0.0]) if j == 0 else np.array([-np.pi / 2, np.pi / 2]))
        c = (r.rim.x0, r.rim.y0)[j]
        t = np.linspace(c - e[0], c + e[1], 201)
        ax.plot(r.z(*P(t)) * 100, t * 100, "k", lw=2)
    size = (0.09 * 2 * refl.rim.r_max if len(surf) == 1 else 0.6 * refl.geo.rho_s) * 100
    first = surf[-1][1]                                                          # the reflector that the horn looks at
    for q, col in ((FeedPosition(), "0.7"), (position, "#d1495b")):
        fd = dataclasses.replace(spec, shift=q.shift, aim=q.aim, tilt_deg=q.tilt).place(refl)
        o = np.array([fd.focus[2], fd.focus[j]]) * 100
        d = np.array([fd.g.zf[2], fd.g.zf[j]]); d = d / max(np.linalg.norm(d), 1e-9)
        n = np.array([-d[1], d[0]])
        tri = np.array([o + 0.32 * size * n, o - 0.32 * size * n, o - size * d - 0.1 * size * n, o - size * d + 0.1 * size * n])
        ax.fill(tri[:, 0], tri[:, 1], color=col, zorder=4, label="horn at the focus" if col == "0.7" else "horn as placed")
    e = first.rim.radius(np.array([np.pi, 0.0]) if j == 0 else np.array([-np.pi / 2, np.pi / 2]))
    c = (first.rim.x0, first.rim.y0)[j]
    for t in (c - e[0], c, c + e[1]):
        ax.plot([o[0], float(first.z(*P(np.array([t])))[0]) * 100], [o[1], t * 100], color="#1f6f8b", lw=0.8)
    if len(surf) == 1:
        b = np.radians(predicted_turn(refl, position.shift)[j]); L = 0.45 * 200 * refl.rim.r_max
        for t in (c - e[0], c, c + e[1]):
            z = float(first.z(*P(np.array([t])))[0]) * 100
            ax.annotate("", (z + L * np.cos(b), t * 100 + L * np.sin(b)), (z, t * 100), arrowprops=dict(arrowstyle="->", color="#1f6f8b", lw=0.8))
    ax.grid(True, alpha=0.4); ax.legend(fontsize=6.5, loc="best")
    if len(surf) == 2:
        g = refl.geo
        ax.set_xlim((min(g.F2[2], g.F2[2] + position.z) - 0.45 * g.rho_s) * 100 - size * 0.6, (g.z_sub_vertex + 0.7 * g.rho_s) * 100)
        ax.set_ylim(-150 * g.rho_s, 150 * g.rho_s)
    ax.set_aspect("equal", adjustable="datalim")
    out = (position.y, position.x)[j]
    ax.set_xlabel("z (cm)"); ax.set_ylabel(f"{name} (cm)")
    ax.set_title(("Section" if len(surf) == 1 else "Horn and subreflector") + (f" (the horn is {out * 1e3:+.0f} mm out of this plane)" if abs(out) > 1e-9 else ""), fontsize=9)


def plot_scan(fig, rows: list) -> None:
    fig.clear()
    ax = [fig.add_subplot(2, 2, i) for i in range(1, 5)]
    v = [r["value_mm"] for r in rows]
    col = lambda k: [np.nan if r[k] is None else r[k] for r in rows]
    ax[0].plot(v, col("tx_deg"), "o-", ms=4, color="#1f6f8b", label="x"); ax[0].plot(v, col("ty_deg"), "s-", ms=4, color="#e07a1f", label="y")
    ax[0].set_ylabel("beam direction (deg)")
    ax[1].plot(v, col("gain_dbi"), "o-", ms=4, color="#1f6f8b"); ax[1].set_ylabel("gain (dBi)")
    ax[2].plot(v, col("sll_scan"), "o-", ms=4, color="#1f6f8b", label="along the turn"); ax[2].plot(v, col("sll_cross"), "s-", ms=4, color="#e07a1f", label="across")
    ax[2].plot(v, col("xpol_db"), "^:", ms=4, color="0.5", label="cross-polar"); ax[2].set_ylabel("highest sidelobe (dB)")
    ax[3].plot(v, col("hpbw_scan"), "o-", ms=4, color="#1f6f8b", label="along the turn"); ax[3].plot(v, col("hpbw_cross"), "s-", ms=4, color="#e07a1f", label="across")
    ax[3].set_ylabel("half-power width (deg)")
    for i, a in enumerate(ax):
        a.grid(True, alpha=0.4); a.set_xlabel(f"horn position {rows[0]['axis']} (mm)")
        if i != 1:
            a.legend(fontsize=7)
    fig.tight_layout()


def save_scan(path: str, rows: list) -> None:
    keys = [k for k in rows[0] if k not in ("axis", "value_mm")]
    with open(path, "w") as f:
        f.write(",".join(keys) + "\n")
        for r in rows:
            f.write(",".join("" if r[k] is None else f"{r[k]:.5f}" for k in keys) + "\n")


SCAN_COLUMNS = [("x_mm", "x mm", 1), ("y_mm", "y mm", 1), ("z_mm", "z mm", 1), ("tx_deg", "beam x °", 3), ("ty_deg", "beam y °", 3), ("gain_dbi", "gain dBi", 2),
                ("sll_scan", "SLL dB", 1), ("sll_cross", "across", 1), ("hpbw_scan", "width °", 3), ("hpbw_cross", "across °", 3), ("xpol_db", "X-pol dB", 1),
                ("spill_db", "spill dB", 2)]


def scan_cells(row: dict) -> list:
    return ["?" if row[k] is None else f"{row[k]:.{d}f}" for k, _, d in SCAN_COLUMNS]


def scan_text(rows: list) -> str:
    return "\n".join("".join(f"{v:>11}" for v in line) for line in [[h for _, h, _ in SCAN_COLUMNS]] + [scan_cells(r) for r in rows])
