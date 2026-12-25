"""
Design helpers built on the PO engine: size a reflector for a gain, sweep a parameter, export the shape.

  design_single(p, gain, max_sll)   smallest single reflector that reaches the gain, with the edge taper
                                    chosen for the highest efficiency that keeps the sidelobes below a limit
  sweep(p, field, values)           gain, efficiency, sidelobes, beamwidth, spillover against one parameter
  export_stl(g, path, thickness)    reflector surface(s) as closed solids for CAD / full-wave solvers

Everything is computed by PO, not by rules of thumb: the closed-form azimuthal integral makes one
evaluation of a symmetric reflector take milliseconds.
"""
from __future__ import annotations

import dataclasses
import os
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence

import numpy as np

from dual_reflector import DualParams, run_dual
from po_reflector import C0, ReflectorParams, Result, run_po

Progress = Optional[Callable[[str], None]]

# parameters that can be swept: field -> label
SWEEP_SINGLE = {"taper_db": "Edge taper (dB)", "f_over_d": "f/D", "diameter_cm": "Diameter (cm)",
                "freq_ghz": "Frequency (GHz)", "blockage_cm": "Central blockage diameter (cm)",
                "surface_rms_mm": "Surface error, rms (mm)", "offset_rel": "Offset / diameter",
                "feed_dx_cm": "Feed displacement dx (cm)", "feed_dz_cm": "Feed displacement dz (cm)"}
_COMMON = ("taper_db", "f_over_d", "diameter_cm", "freq_ghz", "surface_rms_mm")
SWEEP_DUAL = {**{f: SWEEP_SINGLE[f] for f in _COMMON},
              "ecc": "Subreflector eccentricity", "foci_rel": "Foci distance / focal length"}
SWEEP_RING = {**{f: SWEEP_SINGLE[f] for f in _COMMON},
              "sub_diameter_cm": "Subreflector diameter (cm)", "sub_half_angle_deg": "Sub half-angle (deg)"}


def _fast(p, phi: float):
    """Same antenna, evaluated around the main beam only."""
    w = float(np.degrees(3 * C0 / (p.freq_ghz * 1e9) / (p.diameter_cm / 100)))
    return dataclasses.replace(p, phi_deg=phi, theta_start_deg=-min(w, 90.0), theta_stop_deg=min(w, 90.0), n_points=3,
                               field_accuracy_db=max(p.field_accuracy_db, -60.0), auto_converge=True)


def evaluate(p) -> List[Result]:
    """PO results in the planes phi = 0 and 90 deg.  Dual reflectors: PO with the reflector interaction."""
    if isinstance(p, DualParams):
        return [next(iter(run_dual(dataclasses.replace(_fast(p, phi), cases=("iter",))).values()))
                for phi in (0.0, 90.0)]
    return [run_po(_fast(p, phi)) for phi in (0.0, 90.0)]


def _through_beam(res: Sequence[Result]) -> List[bool]:
    """Planes that contain the beam peak (the beam of a displaced feed lies in one plane only)."""
    top = max(r.peak_dbi for r in res)
    return [r.peak_dbi > top - 0.05 for r in res]


def _worst_sll(res: Sequence[Result]) -> float:
    v = [r.max_sll_db for r, use in zip(res, _through_beam(res)) if use and r.max_sll_db is not None]
    return max(v) if v else np.nan


# --------------------------------------------------------------------------- #
# parameter sweep
# --------------------------------------------------------------------------- #
def sweep(p, field: str, values, progress: Progress = None) -> Dict[str, np.ndarray]:
    """Columns: value, gain_dbi (surface error included), efficiency, sll_db (highest, both planes),
    hpbw0_deg, hpbw90_deg, spillover_db.  Values that give an impossible geometry become NaN."""
    rows = []
    for i, v in enumerate(values):
        if progress:
            progress(f"sweep {field} = {v:g}  ({i + 1}/{len(values)})")
        try:
            a, b = evaluate(dataclasses.replace(p, **{field: float(v)}))
            best = max(a, b, key=lambda r: r.peak_dbi)
            width = [r.hpbw_deg if use and r.hpbw_deg else np.nan for r, use in zip((a, b), _through_beam([a, b]))]
            rows.append([v, best.net_gain_dbi, best.efficiency * 10 ** (-best.ruze_loss_db / 10), _worst_sll([a, b]),
                         *width, a.spillover_loss_db])
        except ValueError:
            rows.append([v] + [np.nan] * 6)
    names = ("value", "gain_dbi", "efficiency", "sll_db", "hpbw0_deg", "hpbw90_deg", "spillover_db")
    return dict(zip(names, np.array(rows, float).T))


# --------------------------------------------------------------------------- #
# sizing of a single reflector
# --------------------------------------------------------------------------- #
@dataclass
class Design:
    params: ReflectorParams          # input parameters with diameter and edge taper filled in
    gain_dbi: float                  # surface error included
    efficiency: float                # surface error included
    sll_db: float                    # highest sidelobe near the main beam, planes phi = 0 and 90 deg
    hpbw_deg: float
    met: bool                        # both targets reached
    message: str
    curve: Dict[str, np.ndarray]     # sweep of the edge taper at the final diameter


def design_single(p: ReflectorParams, gain_dbi: float, max_sll_db: Optional[float] = None,
                  progress: Progress = None) -> Design:
    """Diameter and edge taper of the smallest reflector with the given gain.  Frequency, f/D, offset, feed
    type, blockage and surface error are taken from p.  max_sll_db: e.g. -25 (highest sidelobe within
    6 lambda/D of the beam); None = no limit."""
    if isinstance(p, DualParams):
        raise ValueError("Sizing is available for the single reflector")
    if max_sll_db is not None and max_sll_db >= 0:
        raise ValueError("The sidelobe limit is relative to the peak and must be negative")
    lam_cm = C0 / (p.freq_ghz * 1e9) * 100
    p = dataclasses.replace(p, feed_dx_cm=0.0, feed_dy_cm=0.0, feed_dz_cm=0.0, field_accuracy_db=-60.0)
    D = max(lam_cm / np.pi * 10 ** (gain_dbi / 20) / np.sqrt(0.7), 3 * p.blockage_cm, 3 * lam_cm)
    ok = lambda c: np.isfinite(c["efficiency"]) & ((max_sll_db is None) | (c["sll_db"] <= (max_sll_db or 0) + 1e-3))

    def best_taper(q):
        """Highest efficiency within the sidelobe limit; the lowest sidelobes if the limit is out of reach."""
        grid = sweep(q, "taper_db", np.arange(2.0, 25.01, 1.0), progress)
        fine = sweep(q, "taper_db", grid["value"][pick(grid)] + np.r_[-9:0, 1:10] * 0.1, progress)
        grid = {k: np.concatenate([grid[k], fine[k]]) for k in grid}
        o = np.argsort(grid["value"])
        grid = {k: v[o] for k, v in grid.items()}
        return grid, pick(grid)

    def pick(c):
        if not np.any(np.isfinite(c["efficiency"])):
            raise ValueError("No usable feed taper for this geometry (check f/D and the feed type)")
        good = ok(c)
        return int(np.nanargmax(np.where(good, c["efficiency"], np.nan)) if good.any() else np.nanargmin(c["sll_db"]))

    for _ in range(5):
        q = dataclasses.replace(p, diameter_cm=D)
        curve, i = best_taper(q)
        q = dataclasses.replace(q, taper_db=float(curve["value"][i]))
        D0 = D
        for _ in range(30):                                      # gain -> diameter at this taper
            miss = gain_dbi - max(r.net_gain_dbi for r in evaluate(dataclasses.replace(q, diameter_cm=D)))
            D *= 10 ** (np.clip(miss, -6, 6) / 20)
            if abs(miss) < 1e-3:
                break
        if abs(D / D0 - 1) < 2e-3:
            break
    q = dataclasses.replace(q, diameter_cm=float(D))
    res = evaluate(q)
    best = max(res, key=lambda r: r.peak_dbi)
    sll = _worst_sll(res)
    gain_ok = abs(best.net_gain_dbi - gain_dbi) < 0.02
    sll_ok = max_sll_db is None or sll <= max_sll_db + 0.1
    notes = []
    if not gain_ok:
        notes.append("the gain was not reached")
    if not sll_ok:
        notes.append(f"the sidelobe limit is out of reach for this geometry; lowest value {sll:.1f} dB")
    if D / lam_cm < 10:
        notes.append("below 10 wavelengths PO is only approximate; check with the MoM")
    out = dataclasses.replace(q, feed_dx_cm=0.0, feed_dy_cm=0.0, feed_dz_cm=0.0)
    return Design(out, best.net_gain_dbi, best.efficiency * 10 ** (-best.ruze_loss_db / 10), sll, best.hpbw_deg or np.nan, gain_ok and sll_ok,
                  "; ".join(notes) or "all targets met", curve)


# --------------------------------------------------------------------------- #
# geometry export
# --------------------------------------------------------------------------- #
def _solid(front: Callable, a: float, R: float, x0: float, shift: float, lam: float) -> np.ndarray:
    """Triangles (n,3,3) of a closed body between a surface z = front(x, y) and its copy moved by `shift`."""
    nr = int(np.clip(np.ceil((R - a) / (lam / 2)), 24, 160))
    nt = int(np.clip(np.ceil(2 * np.pi * R / (lam / 2)), 72, 720))
    t = 2 * np.pi * np.arange(nt) / nt
    r = np.linspace(a, R, nr + 1)
    x, y = x0 + r[:, None] * np.cos(t), r[:, None] * np.sin(t)
    if a == 0:
        x[0], y[0] = x0, 0.0
    top = np.stack([x, y, front(x, y)], -1)
    bot = top + [0, 0, shift]
    j, j1 = np.arange(nt), (np.arange(nt) + 1) % nt
    tri = []

    def quads(p00, p10, p11, p01):                                # counter-clockwise seen from outside
        tri.append(np.stack([p00, p10, p11], 1))
        tri.append(np.stack([p00, p11, p01], 1))

    for i in range(nr):
        if i == 0 and a == 0:                                     # fan around the centre
            tri.append(np.stack([top[0], top[1][j], top[1][j1]], 1))
            tri.append(np.stack([bot[0], bot[1][j1], bot[1][j]], 1))
            continue
        quads(top[i][j], top[i + 1][j], top[i + 1][j1], top[i][j1])
        quads(bot[i][j], bot[i][j1], bot[i + 1][j1], bot[i + 1][j])
    quads(bot[-1][j], bot[-1][j1], top[-1][j1], top[-1][j])       # outer rim
    if a > 0:
        quads(bot[0][j], top[0][j], top[0][j1], bot[0][j1])       # edge of the hole
    out = np.concatenate(tri)
    return out if shift < 0 else out[:, ::-1]                     # keep the normals outward


def reflector_solids(g, thickness_mm: float = 2.0) -> Dict[str, np.ndarray]:
    """Triangles (m) of each reflector; the material lies behind the reflecting surface."""
    if thickness_mm <= 0:
        raise ValueError("The thickness must be positive")
    t = thickness_mm / 1000
    dual = hasattr(g, "sub_profile")
    a = g.main_inner if dual else g.a_hole
    out = {"main": _solid(lambda x, y: g.main_profile(np.hypot(x, y))[0], a, g.R, g.x0, -t, g.lam)}
    if dual:
        out["sub"] = _solid(lambda x, y: g.sub_profile(np.hypot(x, y))[0], 0.0, g.sub_R, 0.0, +t, g.lam)
    return out


def export_stl(g, path: str, thickness_mm: float = 2.0) -> List[str]:
    """Binary STL in millimetres.  A dual system gives two files, <name>_main.stl and <name>_sub.stl."""
    solids = reflector_solids(g, thickness_mm)
    base, ext = os.path.splitext(path)
    files = []
    for name, tri in solids.items():
        fn = path if len(solids) == 1 else f"{base}_{name}{ext or '.stl'}"
        rec = np.zeros(len(tri), np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
        nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        rec["n"] = nrm / np.maximum(np.linalg.norm(nrm, axis=1), 1e-300)[:, None]
        rec["v"] = tri * 1000
        with open(fn, "wb") as fh:
            fh.write(f"{name} reflector, units mm".encode().ljust(80))
            fh.write(np.uint32(len(tri)).tobytes())
            fh.write(rec.tobytes())
        files.append(fn)
    return files


if __name__ == "__main__":
    d = design_single(ReflectorParams(freq_ghz=30, f_over_d=0.5, blockage_cm=5, surface_rms_mm=0.1), 45.0, -22.0)
    print(f"D = {d.params.diameter_cm:.2f} cm, edge taper {d.params.taper_db:.1f} dB -> {d.gain_dbi:.2f} dBi, "
          f"highest sidelobe {d.sll_db:.1f} dB, beamwidth {d.hpbw_deg:.2f} deg ({d.message})")
