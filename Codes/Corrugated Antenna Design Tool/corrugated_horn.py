"""
Corrugated horn geometry - Python port of Corr_Antn_Desg_Tool.m (MATLAB GUIDE app).

Pure computation, no GUI and no CST dependency.  Everything the MATLAB
"Preview" and "Construct" callbacks computed lives here, once, instead of being
copy-pasted into both callbacks.

All lengths are in mm, frequencies in GHz.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Tuple

import numpy as np

C0 = 299_792_458.0  # m/s (physconst('LightSpeed'))

HORN_PROFILES = [
    "Linear",
    "Sinusoidal",
    "Asymmetric Sine-Squared",
    "Tangential",
    "x.rho",
    "Exponential",
    "Hyperbolic",
    "Polynomial",  # spelled 'Poynomial' in the MATLAB popup menu
]

MC_TYPES = [
    "Variable Slot Depth",
    "Ring Loaded Slots",
    "Variable p/w Slot",
]


@dataclass
class HornParams:
    """Inputs of the GUI. Defaults are the values stored in the .fig file."""
    fmin: float = 10.7          # edit1  Minimum Frequency (GHz)
    fmax: float = 14.5          # edit2  Maximum Frequency (GHz)
    ao_coeff: float = 1.95      # edit3  Output Radius Coefficient (ao = coeff * lambda_c)
    pitch_div: float = 8.0      # edit4  Pitch (p = lambda_c / pitch_div), 5 narrowband .. 10 broadband
    delta: float = 0.8          # edit5  Pitch-to-width ratio (affects XPD)
    sigma: float = 0.42         # edit6  sigma, 0.4 - 0.5
    wgl: float = 30.0           # edit7  Input waveguide length (mm)
    n_corr: int = 60            # edit8  Number of corrugations (N)
    n_mc: int = 5               # edit9  Number of mode converters
    delta2: float = 0.1         # edit10 Ring loaded MC delta (only MC type 2)
    delta_min: float = 0.125    # edit11 Variable p/w slot MC delta (only MC type 3)
    profile: str = "Linear"     # popupmenu1
    mc_type: str = "Variable Slot Depth"  # popupmenu2


@dataclass
class Cylinder:
    """One hollow cylinder (axis = z) as created with Cstcylinder in the MATLAB code."""
    name: str
    outer: float
    inner: float
    zmin: float
    zmax: float


@dataclass
class HornDesign:
    lam_c_mm: float
    lam_o_mm: float
    ai: float
    ao: float
    p: float
    z: np.ndarray               # axial positions of corrugation starts, len N+1
    a: np.ndarray               # inner radius profile, len N+1
    d: np.ndarray               # slot depths, len N+1
    lent: np.ndarray            # closed outline, z coordinates
    rad: np.ndarray             # closed outline, radial coordinates
    cylinders: List[Cylinder] = field(default_factory=list)
    subtractions: List[Tuple[str, str]] = field(default_factory=list)  # (component1:from, component1:tool)
    outer_radius: float = 0.0   # ao + lam_c/2 + 2  (outer radius used for CST cylinders)


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _slot_depth_factor(k: float, r):
    """exp(1 / (2.114 (k r)^1.134)) - quarter-wave slot depth correction."""
    return np.exp(1.0 / (2.114 * (k * np.asarray(r, dtype=float)) ** 1.134))


def _frac(i0: int, n: int) -> float:
    """(idx-1)/(n-1) from the MATLAB code; MATLAB gives NaN for n == 1, we use 0."""
    return i0 / (n - 1) if n > 1 else 0.0


def band_frequencies(fmin: float, fmax: float) -> Tuple[float, float]:
    """Centre frequency fc and output frequency fo (GHz)."""
    if fmax / fmin < 1.4:
        fc = np.sqrt(fmin * fmax)
        fo = 1.02 * fc
    else:
        fc = 1.2 * fmin
        fo = 1.1 * fc
    return float(fc), float(fo)


def horn_profile(name: str, z: np.ndarray, length: float, ai: float, ao: float) -> Tuple[np.ndarray, np.ndarray]:
    """Return (z, a). z is returned too because the asymmetric sine-squared case rebuilds it."""
    if name == "Linear":
        a = ai + (ao - ai) * z / length

    elif name == "Sinusoidal":
        A, rho = 1.0, 2.0   # A in [0,1], rho in [0.5,5]
        a = ai + (ao - ai) * ((1 - A) * (z / length) + A * np.sin(np.pi * z / (2 * length)) ** rho)

    elif name == "Asymmetric Sine-Squared":
        L1 = length / 3.0
        L2 = length - L1
        gamma = L2 / L1
        m = int(np.count_nonzero(z <= L1))      # MATLAB: max(find(z <= L1))
        za, zb = z[:m], z[m:]
        k = 2 * (ao - ai) / (1 + gamma)
        aa = ai + k * np.sin(np.pi * za / (4 * L1)) ** 2
        ab = ai + k * (gamma * np.sin(np.pi * (zb + L2 - L1) / (4 * L2)) ** 2 + (1 - gamma) / 2)
        a = np.concatenate([aa, ab])
        z = np.concatenate([za, zb])

    elif name == "Tangential":
        A, rho = 1.0, 2.0
        a = ai + (ao - ai) * ((1 - A) * (z / length) + A * np.tan(np.pi * z / (4 * length)) ** rho)

    elif name == "x.rho":
        A, rho = 1.0, 2.0
        a = ai + (ao - ai) * ((1 - A) * (z / length) + A * (z / length) ** rho)

    elif name == "Exponential":
        a = ai * np.exp(np.log(ao / ai) * (z / length))

    elif name == "Hyperbolic":
        a = np.sqrt(ai ** 2 + z ** 2 * (ao ** 2 - ai ** 2) / length ** 2)

    elif name in ("Polynomial", "Poynomial"):
        rho = 3.0
        a = ai + (rho + 1) * (ao - ai) * (1 - (rho * z) / ((rho + 1) * length)) * (z / length) ** rho

    else:
        raise ValueError(f"Unknown horn profile: {name!r}")
    return z, a


# --------------------------------------------------------------------------- #
# main entry point
# --------------------------------------------------------------------------- #
def design_horn(prm: HornParams) -> HornDesign:
    N = int(prm.n_corr)
    n_mc = int(prm.n_mc)
    if prm.mc_type not in MC_TYPES:
        raise ValueError(f"Unknown mode converter type: {prm.mc_type!r}")
    if not 1 <= n_mc < N - 1:
        raise ValueError("Need 1 <= number of mode converters < number of corrugations - 1")
    if prm.fmin <= 0 or prm.fmax <= 0:
        raise ValueError("Frequencies must be positive")

    fc, fo = band_frequencies(prm.fmin, prm.fmax)
    lam_c = C0 / (fc * 1e9) * 1000.0
    lam_o = C0 / (fo * 1e9) * 1000.0

    ai = 3 * lam_c / (2 * np.pi)
    ao = prm.ao_coeff * lam_c
    p = lam_c / prm.pitch_div
    delta, sigma, wgl = prm.delta, prm.sigma, prm.wgl
    kc = 2 * np.pi / lam_c
    ko = 2 * np.pi / lam_o

    length = N * p
    z = np.arange(N + 1) * p            # MATLAB: z = 0:p:len  (N+1 points)

    z, a = horn_profile(prm.profile, z, length, ai, ao)
    if len(a) != N + 1:
        raise RuntimeError("profile length mismatch")

    # ---- slot depths d[0..N] ------------------------------------------------
    idx = np.arange(1, N + 2)                         # MATLAB 1-based index 1..N+1
    imc = idx[:n_mc]
    ajmc = a[:n_mc]
    aj = a[n_mc:]
    irest = idx[n_mc:]

    if prm.mc_type == "Variable Slot Depth":
        djmc = (sigma - ((imc - 1) / n_mc) * (sigma - 0.25 * _slot_depth_factor(kc, ajmc))) * lam_c
    elif prm.mc_type == "Ring Loaded Slots":
        djmc = (lam_c / 4) * _slot_depth_factor(kc, ajmc)
    else:  # Variable p/w Slot
        fr = np.array([_frac(i - 1, n_mc) for i in imc])
        djmc = (sigma * (lam_c / 1.15) + fr * (lam_c / 4 - sigma * lam_c / 1.15)) * _slot_depth_factor(kc, ajmc)

    d_c = (lam_c / 4) * _slot_depth_factor(kc, aj)
    d_o = (lam_o / 4) * _slot_depth_factor(ko, ao)
    dj = d_c - ((irest - n_mc - 1) / (N - n_mc - 1)) * (d_c - d_o)
    d = np.concatenate([djmc, dj])

    off = lam_c / 2 + 2                   # wall thickness offset used by the MATLAB code
    OR = ao + off                         # constant outer radius used for CST cylinders
    cyl: List[Cylinder] = []
    subs: List[Tuple[str, str]] = []

    # ---- corrugation outline (lent = z, rad = radius) --------------------------
    if prm.mc_type in ("Variable Slot Depth", "Variable p/w Slot"):
        # delta per corrugation (constant for MC type 1, ramped over the MCs for type 3)
        deltas = np.full(N, delta, dtype=float)
        if prm.mc_type == "Variable p/w Slot":
            for i0 in range(n_mc):
                deltas[i0] = prm.delta_min + _frac(i0, n_mc) * (delta - prm.delta_min)

        lent = [0.0]
        rad = [a[0]]
        zc = 0.0
        for i0 in range(N):
            dl = deltas[i0]
            z_slot_end = zc + dl * p
            z_next = z_slot_end + (1 - dl) * p
            rad += [a[i0] + d[i0], a[i0] + d[i0], a[i0 + 1], a[i0 + 1]]
            lent += [zc, z_slot_end, z_slot_end, z_next]
            cyl.append(Cylinder(f"Coor{i0 + 1}b", OR, a[i0] + d[i0], zc, z_slot_end))
            cyl.append(Cylinder(f"Coor{i0 + 1}a", OR, a[i0 + 1], z_slot_end, z_next))
            zc = z_next

    else:  # Ring Loaded Slots
        bj = (0.1 + np.arange(n_mc) * ((prm.delta2 - 0.1) / n_mc)) * p   # slot widths
        hj = (2.0 / 3.0) * djmc                                           # ring heights

        # first mode converter (explicit in the MATLAB code)
        b0 = bj[0]
        lent = [0.0, 0.0, -delta * p + b0, -delta * p + b0, b0, b0]
        rad = [a[0], a[0] + d[0] - hj[0], a[0] + d[0] - hj[0], a[0] + d[0], a[0] + d[0], a[1]]
        cyl.append(Cylinder("Coor1c", rad[1], rad[0], lent[1], lent[2]))
        cyl.append(Cylinder("Coor1d", OR, rad[3], lent[3], lent[4]))
        cyl.append(Cylinder("Coor1e", OR, rad[5], lent[4], lent[4] + p - delta * p))
        cyl.append(Cylinder("Coor1f", rad[3], rad[1], lent[1], lent[2]))
        subs.append(("component1:Waveguide", "component1:Coor1f"))

        # remaining mode converters i = 2..n_mc (1-based)
        for i in range(2, n_mc + 1):
            i0 = i - 1
            zi = i * p - p
            b = bj[i0]
            l3 = zi - delta * p + b
            l5 = l3 + delta * p + b
            lent += [zi, zi, l3, l3, l5, l5]
            rad += [a[i0], a[i0] + d[i0] - hj[i0], a[i0] + d[i0] - hj[i0],
                    a[i0] + d[i0], a[i0] + d[i0], a[i0 + 1]]
            cyl.append(Cylinder(f"Coor{i}c", a[i0] + d[i0] - hj[i0], a[i0], zi, l3))
            cyl.append(Cylinder(f"Coor{i}d", OR, a[i0] + d[i0], l3, l5))
            cyl.append(Cylinder(f"Coor{i}e", OR, a[i0 + 1], l5, l5 + (1 - delta) * p))

        # NOTE: the MATLAB code writes this point at index n_mc*(n_mc+1)+1, which equals
        # 6*n_mc+1 only for n_mc = 5 (the default).  6*n_mc+1 is the intended index.
        zc = lent[-1] + (1 - delta) * p
        lent.append(zc)
        rad.append(a[n_mc])

        # remaining plain corrugations i = n_mc+1..N
        for i0 in range(n_mc, N):
            z_slot_end = zc + delta * p
            z_next = z_slot_end + (1 - delta) * p
            rad += [a[i0] + d[i0], a[i0] + d[i0], a[i0 + 1], a[i0 + 1]]
            lent += [zc, z_slot_end, z_slot_end, z_next]
            cyl.append(Cylinder(f"Coor{i0 + 1}b", OR, a[i0] + d[i0], zc, z_slot_end))
            cyl.append(Cylinder(f"Coor{i0 + 1}a", OR, a[i0 + 1], z_slot_end, z_next))
            zc = z_next

    lent = np.array(lent)
    rad = np.array(rad)

    # ---- close the outline ---------------------------------------------------------
    a_offset = a + off
    lent = np.append(lent, lent[-1])            # vertical face at the aperture
    rad = np.append(rad, a_offset[N - 1])       # MATLAB a_offset(N) (kept as in the original)
    z_flip = z[::-1].copy()
    z_flip[0] = lent[-1]                        # make the aperture planar
    outer_surface = a_offset[::-1]
    lent = np.concatenate([lent, z_flip, [-wgl, -wgl, 0.0]])
    rad = np.concatenate([rad, outer_surface, [ai + off, ai, ai]])

    # input waveguide is the first cylinder in the CST model
    cyl.insert(0, Cylinder("Waveguide", OR, ai, -wgl, 0.0))

    return HornDesign(lam_c, lam_o, ai, ao, p, z, a, d, lent, rad, cyl, subs, OR)
