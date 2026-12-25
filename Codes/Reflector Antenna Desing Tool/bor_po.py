"""
Physical optics for rotationally symmetric reflectors (body of revolution, BoR).

A symmetric reflector with an x-polarised feed on its axis carries currents with a pure m = 1 azimuthal
dependence,

    J = J_rho(rho) cos(phi) rho_hat + J_phi(rho) sin(phi) phi_hat + J_z(rho) cos(phi) z_hat ,

so only the generatrix has to be sampled:
  * far field: the azimuthal part of the radiation integral is a Bessel function (exact, no phi grid);
  * reflector-to-reflector near field: H is needed at one point per ring only, and the azimuthal integral
    reduces to three scalar ring integrals.  They form a matrix that depends on the geometry alone, so
    every further PO iteration between two reflectors is a matrix product.

The cost grows with D/lambda squared instead of its fourth power (or third, for one reflector), with the
same result as the two-dimensional grid of po_reflector.py (compared in validate.py).

NumPy / SciPy only; SI units; e^{+j w t}.  This module knows nothing about the geometry classes.
"""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, Tuple

import numpy as np
from numpy.polynomial.legendre import leggauss
from scipy.special import j0, j1

C0 = 299_792_458.0
ZETA0 = 376.730313668  # free-space impedance (ohm)


def parallel_blocks(fn: Callable[[slice], None], n: int, block: int) -> None:
    """Call fn(slice) over range(n) in blocks, on all cores (NumPy releases the GIL in the heavy parts)."""
    parts = [slice(i, min(i + block, n)) for i in range(0, n, block)]
    if len(parts) == 1:
        fn(parts[0])
        return
    with ThreadPoolExecutor(os.cpu_count() or 1) as ex:
        list(ex.map(fn, parts))


# --------------------------------------------------------------------------- #
# generatrix samples and m = 1 vectors
# --------------------------------------------------------------------------- #
@dataclass
class Rings:
    """Gauss-Legendre rings on a generatrix z(rho), a <= rho <= R."""
    rho: np.ndarray
    z: np.ndarray
    n_rho: np.ndarray        # unit normal on the illuminated side
    n_z: np.ndarray
    w: np.ndarray            # quadrature weight of dS / dphi


def make_rings(profile: Callable, a: float, R: float, n: int, side: float = 1.0) -> Rings:
    """profile(rho) -> z, dz/drho.  side = +1: normal towards +z, -1: towards -z."""
    x, w = leggauss(int(n))
    rho = a + (x + 1) / 2 * (R - a)
    z, slope = profile(rho)
    nm = np.sqrt(1 + slope ** 2)
    return Rings(rho, z, -side * slope / nm, side / nm, w / 2 * (R - a) * rho * nm)


@dataclass
class RingCurrent:
    """m = 1 surface current times the quadrature weight."""
    rho: np.ndarray
    z: np.ndarray
    Jr: np.ndarray           # cos(phi) part
    Jp: np.ndarray           # sin(phi) part
    Jz: np.ndarray           # cos(phi) part


def mode1_H(H_fn: Callable, rings: Rings) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Amplitudes (H_rho ~ sin, H_phi ~ cos, H_z ~ sin) of an m = 1 field given as a function H(points)."""
    o = np.zeros_like(rings.rho)
    hx = H_fn(np.stack([rings.rho, o, rings.z], 1))         # phi = 0:  phi_hat = +y
    hy = H_fn(np.stack([o, rings.rho, rings.z], 1))         # phi = 90: rho_hat = +y
    return hy[:, 1], hx[:, 1], hy[:, 2]


def po_current(rings: Rings, H) -> RingCurrent:
    """J = 2 n x H for the m = 1 amplitudes H = (H_rho, H_phi, H_z)."""
    hr, hp, hz = H
    w2 = 2 * rings.w
    return RingCurrent(rings.rho, rings.z, -w2 * rings.n_z * hp,
                       w2 * (rings.n_z * hr - rings.n_rho * hz), w2 * rings.n_rho * hp)


# --------------------------------------------------------------------------- #
# far field
# --------------------------------------------------------------------------- #
def far_field(cur: RingCurrent, k: float, theta_deg, phi_deg: float) -> np.ndarray:
    """E_far (n,3), convention E = E_far exp(-jkr)/r.  Signed theta allowed."""
    th, ph = np.radians(np.asarray(theta_deg, float)), np.radians(phi_deg)
    st, ct = np.sin(th), np.cos(th)
    c1, c2, s2 = np.cos(ph), np.cos(2 * ph), np.sin(2 * ph)
    dif, add = np.pi * (cur.Jr - cur.Jp), np.pi * (cur.Jr + cur.Jp)
    jz = 2j * np.pi * cur.Jz
    out = np.empty((len(th), 3), dtype=complex)

    def work(sl):
        u = k * st[sl, None] * cur.rho
        b0, b1 = j0(u), j1(u)
        safe = np.where(np.abs(u) < 1e-3, 1.0, u)
        b2 = np.where(np.abs(u) < 1e-3, u * u / 8, 2 * b1 / safe - b0)
        e = np.exp(1j * k * ct[sl, None] * cur.z)
        t2 = (b2 * e) @ add
        out[sl, 0] = (b0 * e) @ dif - c2 * t2
        out[sl, 1] = -s2 * t2
        out[sl, 2] = c1 * ((b1 * e) @ jz)

    parallel_blocks(work, len(th), max(1, int(1e6 // len(cur.rho))))
    d = np.stack([st * np.cos(ph), st * np.sin(ph), ct], 1)
    out -= np.sum(out * d, 1)[:, None] * d                                  # J - (J.r) r
    return -1j * k * ZETA0 / (4 * np.pi) * out


# --------------------------------------------------------------------------- #
# near field from one surface of revolution on another
# --------------------------------------------------------------------------- #
class Transfer:
    """H (m = 1 amplitudes) at the rings `obs` due to an m = 1 current on the rings `src`.

    Magnetic field of an electric surface current: H = 1/(4 pi) int (1 + jkR) exp(-jkR)/R^3  J x R dS'.
    With D = phi' - phi the integrals over D of the kernel times 1, cos D and cos^2 D are all that is
    needed.  The periodic trapezoid rule converges exponentially once the number of points exceeds the
    azimuthal bandwidth k min(rho, rho') and resolves the closest approach of the two rings."""

    def __init__(self, src: Rings, obs: Rings, k: float, density: float = 1.0):
        no, ns = len(obs.rho), len(src.rho)
        nh = int(np.ceil(density * self.half_points(src, obs, k)))
        D = np.linspace(0.0, np.pi, nh + 1)
        w = np.full(nh + 1, 2 * np.pi / nh)
        w[[0, -1]] *= 0.5
        cD = np.cos(D)
        W = np.stack([w, w * cD, w * cD * cD], 1) / (4 * np.pi)
        G = np.empty((3, no, ns), dtype=complex)

        def work(sl):
            ro, zo = obs.rho[sl, None], obs.z[sl, None]
            A = ro ** 2 + src.rho ** 2 + (zo - src.z) ** 2
            B = 2 * ro * src.rho
            R2 = A[..., None] - B[..., None] * cD
            R = np.sqrt(R2)
            kR = k * R
            c, s = np.cos(kR), np.sin(kR)
            i3 = 1 / (R2 * R)
            g = ((c + kR * s) * i3) @ W + 1j * (((kR * c - s) * i3) @ W)
            G[:, sl] = np.moveaxis(g, -1, 0)

        parallel_blocks(work, no, max(1, int(1.5e6 // (ns * (nh + 1)))))
        G0, G1, G2 = G
        Rz = obs.z[:, None] - src.z
        ro, rs = obs.rho[:, None], src.rho
        S = G0 - G2                                                         # sin^2 D
        self.n_phi = 2 * nh
        self.rr, self.rp, self.rz = -S * Rz, G2 * Rz, -rs * S
        self.pr, self.pp, self.pz = -G2 * Rz, S * Rz, ro * G1 - rs * G2
        self.zr, self.zp = ro * S, rs * G1 - ro * G2

    @staticmethod
    def half_points(src: Rings, obs: Rings, k: float) -> float:
        kr = k * min(src.rho.max(), obs.rho.max())
        ro, zo = obs.rho[::max(1, len(obs.rho) // 60)], obs.z[::max(1, len(obs.rho) // 60)]
        d2 = (ro[:, None] - src.rho) ** 2 + (zo[:, None] - src.z) ** 2
        eta = np.sqrt(np.min(d2 / (ro[:, None] * src.rho)))                 # closest approach / radius
        return 0.5 * (kr + 8 * kr ** (1 / 3) + 14 / max(min(eta, 2.0), 1e-3)) + 8

    def __call__(self, c: RingCurrent):
        return (self.rr @ c.Jr + self.rp @ c.Jp + self.rz @ c.Jz,
                self.pr @ c.Jr + self.pp @ c.Jp + self.pz @ c.Jz,
                self.zr @ c.Jr + self.zp @ c.Jp)


# --------------------------------------------------------------------------- #
# adaptive choice of the number of rings
# --------------------------------------------------------------------------- #
def refine(field_fn: Callable, n0, acc_db: float, say: Callable = lambda s: None, factor: float = 1.4,
           max_steps: int = 12):
    """Increase the ring count(s) n0 by `factor` until all fields returned by field_fn(n) change by less
    than acc_db (relative to the largest field of each).  Returns n, fields, achieved change in dB, ok."""
    tol = 10 ** (acc_db / 20)
    n = np.atleast_1d(np.asarray(n0, float))
    old = field_fn(np.ceil(n).astype(int))
    for _ in range(max_steps):
        n = n * factor
        ni = np.ceil(n).astype(int)
        new = field_fn(ni)
        err = max(np.max(np.abs(a - b)) / max(np.max(np.abs(b)), 1e-300) for a, b in zip(old, new))
        err_db = 20 * np.log10(max(err, 1e-20))
        say(f"rings {'/'.join(map(str, ni))}: change {err_db:.0f} dB")
        if err < tol:
            return ni, new, err_db, True
        old = new
    return ni, new, err_db, False
