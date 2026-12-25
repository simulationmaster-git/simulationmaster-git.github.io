"""
horn_mm.py - Mode-matching (MM) solver for axisymmetric corrugated horns.

Step 1 of the feed + reflector solver chain.

Method
------
The horn is modelled as a cascade of circular waveguide sections of constant
radius (ridge sections with radius a_k, slot sections with radius b_k = a_k + d_k).
At every radius step the transverse fields are matched on the smaller cross
section (E continuous on the aperture, H continuous on the aperture, E = 0 on
the metal step). Because the geometry is a body of revolution, azimuthal order m
is conserved; for m = 1 (the HE11 family) TE_1n and TM_1n modes are coupled at
every step, so the basis is the hybrid set {TE_1n, TM_1n}.

    - junction scattering matrices from mode coupling integrals P_ij
    - sections as diagonal propagation matrices
    - cascade by the Redheffer star product
    - aperture modes radiate into free space (matched-load termination,
      aperture reflection neglected) and the far field follows from the
      aperture field via Bessel-function (Hankel) transforms.

Conventions
-----------
Time dependence exp(+j w t). Modes are power normalised. For m >= 1 the
"class A" hybrid family is used:
    TM_mn : psi = J_m(kc rho) cos(m phi)
    TE_mn : psi = J_m(kc rho) sin(m phi)
so that E_rho ~ cos(m phi), E_phi ~ sin(m phi). For m = 1 this is an
x-polarised field (E-plane = phi 0, H-plane = phi 90 deg).

Limitations (v0.1)
------------------
 * perfect conductor (no ohmic loss)
 * matched aperture termination (S11 excludes aperture reflection)
 * far field only for m = 1
"""
from dataclasses import dataclass

import numpy as np

_trapz = getattr(np, "trapezoid", None) or np.trapz              # numpy < 2
from scipy.special import jv, jvp, jn_zeros, jnp_zeros

C0 = 299792458.0
MU0 = 4e-7 * np.pi
EPS0 = 1.0 / (MU0 * C0 ** 2)


# --------------------------------------------------------------------------
# Modes of a circular waveguide
# --------------------------------------------------------------------------
class ModeSet:
    """Hybrid mode set {TE_mn (n=1..N), TM_mn (n=1..N)} of a circular guide."""

    def __init__(self, a, m=1, n_modes=10):
        if m < 1:
            raise ValueError("m must be >= 1 (m = 0 modes do not couple/hybridise)")
        self.a, self.m, self.n = float(a), int(m), int(n_modes)
        chi_te = jnp_zeros(m, n_modes)
        chi_tm = jn_zeros(m, n_modes)
        self.kc = np.concatenate([chi_te, chi_tm]) / a
        self.is_te = np.r_[np.ones(n_modes, bool), np.zeros(n_modes, bool)]
        n_te = chi_te * np.sqrt(np.pi / 2) * np.sqrt(1 - m ** 2 / chi_te ** 2) * np.abs(jv(m, chi_te))
        n_tm = chi_tm * np.sqrt(np.pi / 2) * np.abs(jvp(m, chi_tm))
        self.norm = np.concatenate([n_te, n_tm])

    @property
    def size(self):
        return 2 * self.n

    def profiles(self, rho):
        """Normalised radial profiles (f_rho, f_phi), shape (nmodes, len(rho)).
        E_rho = f_rho cos(m phi), E_phi = f_phi sin(m phi)."""
        m, n = self.m, self.n
        rho = np.asarray(rho, float)
        kc = self.kc[:, None]
        x = kc * rho[None, :]
        J, Jp = jv(m, x), jvp(m, x)
        fr = np.empty_like(x)
        fp = np.empty_like(x)
        te, tm = slice(0, n), slice(n, 2 * n)
        fr[te] = -(m / rho) * J[te]
        fp[te] = kc[te] * Jp[te]
        fr[tm] = -kc[tm] * Jp[tm]
        fp[tm] = (m / rho) * J[tm]
        nrm = self.norm[:, None]
        return fr / nrm, fp / nrm

    def propagation(self, f, loss=0.0):
        """Return (beta, gamma, sqrtZ) at frequency f. Evanescent: beta = -j alpha.
        loss > 0 adds a small dielectric-like loss (k0^2 -> k0^2 (1 - j loss)); it regularises modes
        that sit almost exactly at cutoff (stepped approximations of smooth walls hit that often)."""
        w = 2 * np.pi * f
        k0 = w / C0
        if loss > 0:
            beta = np.sqrt(k0 ** 2 * (1 - 1j * loss) - self.kc ** 2 + 0j)     # principal root: Im(beta) < 0
            z = np.where(self.is_te, w * MU0 / beta, beta / (w * EPS0))
            return beta, 1j * beta, np.sqrt(z + 0j)
        d = k0 ** 2 - self.kc ** 2
        root = np.sqrt(np.abs(d))
        beta = np.where(d > 0, root + 0j, -1j * root)
        z = np.where(self.is_te, w * MU0 / beta, beta / (w * EPS0))
        return beta, 1j * beta, np.sqrt(z + 0j)


# --------------------------------------------------------------------------
# Scattering-matrix utilities
# --------------------------------------------------------------------------
def coupling_matrix(ms1, ms2, nq=400):
    """P_ij = integral over the smaller cross-section of e1_i . e2_j dS."""
    a_s = min(ms1.a, ms2.a)
    x, w = np.polynomial.legendre.leggauss(nq)
    rho = 0.5 * a_s * (x + 1.0)
    wq = 0.5 * a_s * w * rho
    r1, p1 = ms1.profiles(rho)
    r2, p2 = ms2.profiles(rho)
    return np.pi * ((r1 * wq) @ r2.T + (p1 * wq) @ p2.T)


def junction_S(P, left_smaller, d1, d2):
    """S-matrix of a radius step. Left guide 1 (sqrtZ d1), right guide 2 (d2).
    P is P_{s,l} (smaller x larger). Waves: V = D(a+b), I = (a-b)/D."""
    n1, n2 = len(d1), len(d2)
    if left_smaller:  # V2 = P^T V1 ; I1 = P I2 ;  P: (n1, n2)
        M = np.block([[-P.T * d1[None, :], np.diag(d2)],
                      [-np.diag(1 / d1), -(P / d2[None, :])]])
        R = np.block([[P.T * d1[None, :], -np.diag(d2)],
                      [-np.diag(1 / d1), -(P / d2[None, :])]])
    else:             # V1 = P^T V2 ; I2 = P I1 ;  P: (n2, n1)
        M = np.block([[np.diag(d1), -(P.T * d2[None, :])],
                      [P / d1[None, :], np.diag(1 / d2)]])
        R = np.block([[-np.diag(d1), P.T * d2[None, :]],
                      [P / d1[None, :], np.diag(1 / d2)]])
    S = np.linalg.solve(M, R)
    return S[:n1, :n1], S[:n1, n1:], S[n1:, :n1], S[n1:, n1:]


def star(A, B):
    """Redheffer star product of two 2-port block S-matrices."""
    A11, A12, A21, A22 = A
    B11, B12, B21, B22 = B
    I = np.eye(A22.shape[0])
    X = np.linalg.solve(I - A22 @ B11, np.column_stack([A21, A22 @ B12]))
    k = A21.shape[1]
    Y1, Y2 = X[:, :k], X[:, k:]
    S11 = A11 + A12 @ B11 @ Y1
    S21 = B21 @ Y1
    S12 = A12 @ (B11 @ Y2 + B12)
    S22 = B22 + B21 @ Y2
    return S11, S12, S21, S22


# --------------------------------------------------------------------------
# Horn geometry
# --------------------------------------------------------------------------
@dataclass
class Section:
    radius: float
    length: float


def corrugated_horn_profile(f0, a_in, a_aper, length, n_slots,
                            depth_first=0.50, depth_last=0.27,
                            n_converter=3, ridge_frac=0.2, l_in=None):
    """Conical-flare corrugated horn.

    Depths are given in wavelengths at f0. Slot depth goes linearly from
    depth_first to depth_last over the first n_converter slots (mode
    converter), then stays constant. The ridge-tip radius grows linearly from
    a_in to a_aper; the last ridge ends exactly at a_aper.
    Returns a list of Section (input guide first, aperture last).
    """
    lam = C0 / f0
    p = length / n_slots
    t = ridge_frac * p
    w = p - t
    secs = [Section(a_in, l_in if l_in is not None else 0.5 * lam)]
    for k in range(n_slots):
        a_k = a_in + (a_aper - a_in) * (k + 1) / n_slots
        if k < n_converter:
            d = depth_first + (depth_last - depth_first) * k / max(n_converter - 1, 1)
        else:
            d = depth_last
        secs.append(Section(a_k + d * lam, w))   # slot
        secs.append(Section(a_k, t))             # ridge
    return secs


# --------------------------------------------------------------------------
# Solver
# --------------------------------------------------------------------------
class HornSolver:
    def __init__(self, sections, m=1, n_max=20, n_min=4, nq=400, loss=0.0):
        self.sections = list(sections)
        self.m, self.nq, self.loss = m, nq, float(loss)
        r_max = max(s.radius for s in self.sections)
        cache = {}
        self.modes = []
        for s in self.sections:  # relative convergence: modes proportional to radius
            if s.radius not in cache:
                n = max(n_min, int(np.ceil(n_max * s.radius / r_max)))
                cache[s.radius] = ModeSet(s.radius, m, n)
            self.modes.append(cache[s.radius])
        self.P = [coupling_matrix(self.modes[i], self.modes[i + 1], nq)
                  for i in range(len(self.sections) - 1)]

    def solve(self, f):
        """Cascade S-matrix (port 1 = throat, port 2 = aperture plane). The result of the
        last frequency is memoised (s11, far_field and aperture_field share one solve)."""
        last = getattr(self, "_last", None)
        if last is not None and last[0] == f:
            return last[1]
        S = self._solve(f)
        self._last = (f, S)
        return S

    def _solve(self, f):
        props = {}
        def prop(ms):
            if id(ms) not in props:
                props[id(ms)] = ms.propagation(f, self.loss)
            return props[id(ms)]

        def section_S(i):
            _, g, _ = prop(self.modes[i])
            T = np.diag(np.exp(-g * self.sections[i].length))
            Z = np.zeros_like(T)
            return Z, T, T, Z

        S = section_S(0)
        for i in range(len(self.sections) - 1):
            ms1, ms2 = self.modes[i], self.modes[i + 1]
            d1, d2 = prop(ms1)[2], prop(ms2)[2]
            left_smaller = ms1.a <= ms2.a
            P = self.P[i] if left_smaller else self.P[i].T
            S = star(S, junction_S(P, left_smaller, d1, d2))
            S = star(S, section_S(i + 1))
        return S

    # ---- derived quantities ------------------------------------------------
    def s11(self, f):
        """Reflection of the TE11 input mode (matched aperture)."""
        return self.solve(f)[0][0, 0]

    def power_balance(self, f):
        """(reflected, radiated, sum) for unit TE11 power: should sum to 1."""
        S11, _, S21, _ = self.solve(f)
        k0 = 2 * np.pi * f / C0
        pin, pout = self.modes[0], self.modes[-1]
        r = np.sum(np.abs(S11[pin.kc < k0, 0]) ** 2)
        t = np.sum(np.abs(S21[pout.kc < k0, 0]) ** 2)
        return r, t, r + t

    def aperture_field(self, f, rho):
        """Aperture field profile (F_rho, F_phi) of the TE11-excited horn."""
        _, _, S21, _ = self.solve(f)
        ms = self.modes[-1]
        V = ms.propagation(f, self.loss)[2] * S21[:, 0]
        fr, fp = ms.profiles(rho)
        return V @ fr, V @ fp

    def far_field_amplitudes(self, f, theta, model="huygens", nq=600):
        """Complex far-field amplitudes for the exported SWE (m = 1 only).

        Returns (I0, I2, W1, W2) so that, with k = 2 pi f / c,
            G = lim kr e^{jkr} E = j k^2 [ W1 (I0 - I2) cos(phi) theta_hat
                                          - W2 (I0 + I2) sin(phi) phi_hat ]
        in the same field units as the modal amplitudes (unit TE11 input wave).
        """
        if self.m != 1:
            raise NotImplementedError("far field implemented for m = 1")
        theta = np.asarray(theta, float)
        k0 = 2 * np.pi * f / C0
        a = self.sections[-1].radius
        x, w = np.polynomial.legendre.leggauss(nq)
        rho = 0.5 * a * (x + 1)
        wq = 0.5 * a * w * rho
        Fr, Fp = self.aperture_field(f, rho)
        I0, I2 = _bessel_transforms(Fr, Fp, rho, wq, k0, theta)
        W1, W2 = _weights(theta, model)
        return I0, I2, W1, W2

    def far_field(self, f, theta=None, model="huygens", nq=600, n_int=4001):
        """Far field of the radiating aperture (m = 1 only).

        model: 'huygens' -> weights (1+cos t)/2 on both components (free space)
               'ground'  -> 1 on E_theta, cos t on E_phi (aperture in ground plane)
        Returns dict: theta, D_co(phi=0), D_co(phi=90), D_cx(phi=45) in dBi (Ludwig-3),
        plus summary numbers.
        """
        if self.m != 1:
            raise NotImplementedError("far field implemented for m = 1")
        if theta is None:
            theta = np.radians(np.linspace(0, 180 if model == "huygens" else 90,
                                           721 if model == "huygens" else 361))
        theta = np.asarray(theta, float)
        k0 = 2 * np.pi * f / C0
        a = self.sections[-1].radius
        x, w = np.polynomial.legendre.leggauss(nq)
        rho = 0.5 * a * (x + 1)
        wq = 0.5 * a * w * rho
        Fr, Fp = self.aperture_field(f, rho)
        I0, I2 = _bessel_transforms(Fr, Fp, rho, wq, k0, theta)
        W1, W2 = _weights(theta, model)
        U_E = W1 * (I0 - I2)          # E_theta at phi = 0
        U_H = W2 * (I0 + I2)          # -E_phi at phi = 90
        # radiated power from a fine grid (full pattern integral, phi analytic)
        t_int = np.linspace(0, np.pi if model == "huygens" else np.pi / 2, n_int)
        J0, J2 = _bessel_transforms(Fr, Fp, rho, wq, k0, t_int)
        w1, w2 = _weights(t_int, model)
        integrand = (np.abs(w1 * (J0 - J2)) ** 2 + np.abs(w2 * (J0 + J2)) ** 2) * np.sin(t_int)
        p_rad = np.pi * _trapz(integrand, t_int)
        def dens(c):  # directivity numerator 4 pi U / P
            return 4 * np.pi * c / p_rad
        phi = np.pi / 4
        cx45 = np.sin(phi) * np.cos(phi) * (W1 * (I0 - I2) - W2 * (I0 + I2))
        # E_theta/E_phi powers -> directivity
        D_E = dens(np.abs(U_E) ** 2)
        D_H = dens(np.abs(U_H) ** 2)
        D_cx = dens(np.abs(cx45) ** 2)
        db = lambda v: 10 * np.log10(np.maximum(v, 1e-12))
        out = dict(theta=theta, D_E=db(D_E), D_H=db(D_H), D_cx45=db(D_cx))
        out["D0_dBi"] = float(db(D_E[0]))
        out["xpol_peak_dB"] = float(out["D_cx45"].max() - out["D0_dBi"])
        out["hpbw_E_deg"] = _hpbw(theta, D_E)
        out["hpbw_H_deg"] = _hpbw(theta, D_H)
        return out


def prop_d(ms, f):
    return ms.propagation(f)[2]


def _weights(theta, model):
    if model == "huygens":
        w = 0.5 * (1 + np.cos(theta))
        return w, w
    if model == "ground":
        return np.ones_like(theta), np.cos(theta)
    raise ValueError("model must be 'huygens' or 'ground'")


def _bessel_transforms(Fr, Fp, rho, wq, k0, theta):
    """I0 = int (Fr-Fp)/2 J0 rho drho,  I2 = int (Fr+Fp)/2 J2 rho drho."""
    arg = k0 * np.sin(theta)[:, None] * rho[None, :]
    I0 = (jv(0, arg) * (0.5 * (Fr - Fp) * wq)).sum(axis=1)
    I2 = (jv(2, arg) * (0.5 * (Fr + Fp) * wq)).sum(axis=1)
    return I0, I2


def _hpbw(theta, D):
    """Full half-power beamwidth in degrees from a boresight-peaked cut."""
    D = np.asarray(D)
    half = D[0] / 2
    idx = np.nonzero(D < half)[0]
    if len(idx) == 0:
        return float("nan")
    i = idx[0]
    t = np.interp(half, [D[i], D[i - 1]], [theta[i], theta[i - 1]])
    return float(2 * np.degrees(t))
