"""
swe.py - Spherical wave expansion (SWE) of a feed's radiated field.

Step 2 of the feed + reflector solver chain: a feed (here the mode-matching horn)
is reduced to a small set of spherical-wave coefficients. The expansion can be
evaluated anywhere outside the sphere enclosing the feed (near field, on a
reflector surface) and saved/loaded as a file, which is how the feed is handed
to a PO / MoM reflector solver.

Conventions (time dependence exp(+j w t), outgoing waves h_n^(2)):
  Tangential vector harmonics on the unit sphere (orthonormal over 4 pi):
      Phi1_nm = (1/c) [ dY/dtheta theta_hat + (j m / sin t) Y phi_hat ]
      Phi2_nm = r_hat x Phi1_nm = (1/c) [ -(j m / sin t) Y theta_hat + dY/dtheta phi_hat ]
      c = sqrt(n (n+1))
  Outgoing partial waves, x = k r, psi_n(x) = x h_n(x):
      TE (coefficient T2):  E = h_n(x) Phi2
                            H = (j/eta) [ -c h_n/x Y r_hat - psi_n'/x Phi1 ]
      TM (coefficient T1):  E = j [ -c h_n/x Y r_hat - psi_n'/x Phi1 ]
                            H = -h_n(x) Phi2 / eta
  Far field:   G(theta,phi) = lim kr e^{jkr} E = sum j^{n+1} [ T2 Phi2 - T1 Phi1 ]
  Radiated power:  P = sum |T|^2 / (2 eta k^2)    (E peak-amplitude phasors)
"""
import numpy as np
from scipy.special import sph_harm_y, spherical_jn, spherical_yn

C0 = 299792458.0
MU0 = 4e-7 * np.pi
ETA0 = MU0 * C0


# --------------------------------------------------------------------------
# harmonics
# --------------------------------------------------------------------------
def _Y(n, m, th, ph):
    return sph_harm_y(n, m, th, ph)


def _dY(n, m, th, ph):
    """dY_nm/dtheta (Condon-Shortley phase, as scipy)."""
    out = m * np.cos(th) / np.sin(th) * _Y(n, m, th, ph)
    if m + 1 <= n:
        out = out + np.sqrt((n - m) * (n + m + 1)) * np.exp(-1j * ph) * _Y(n, m + 1, th, ph)
    return out


def _phis(n, m, th, ph):
    """(Phi1_theta, Phi1_phi, Phi2_theta, Phi2_phi, Y)"""
    c = np.sqrt(n * (n + 1.0))
    Y = _Y(n, m, th, ph)
    dY = _dY(n, m, th, ph)
    s = 1j * m * Y / np.sin(th)
    return dY / c, s / c, -s / c, dY / c, Y


# --------------------------------------------------------------------------
class SWE:
    def __init__(self, k, n_max, ms=(-1, 1)):
        self.k, self.n_max, self.ms = float(k), int(n_max), tuple(ms)
        self.T1 = np.zeros((len(ms), n_max), complex)   # TM
        self.T2 = np.zeros((len(ms), n_max), complex)   # TE

    # ---- analysis (far field -> coefficients) ---------------------------
    @classmethod
    def from_far_field(cls, k, Gfun, n_max, ms=(-1, 1), ntheta=None, nphi=32,
                       power_W=None):
        """Gfun(theta, phi) -> (G_theta, G_phi) on 2-D arrays (G = kr e^{jkr} E)."""
        ntheta = ntheta or 2 * n_max + 60
        u, w = np.polynomial.legendre.leggauss(ntheta)
        th1 = np.arccos(u)
        ph1 = 2 * np.pi * np.arange(nphi) / nphi
        TH, PH = np.meshgrid(th1, ph1, indexing="ij")
        W = (w[:, None] * (2 * np.pi / nphi)) * np.ones_like(PH)
        Gt, Gp = Gfun(TH, PH)
        obj = cls(k, n_max, ms)
        for im, m in enumerate(ms):
            for n in range(1, n_max + 1):
                p1t, p1p, p2t, p2p, _ = _phis(n, m, TH, PH)
                q1 = np.sum(W * (np.conj(p1t) * Gt + np.conj(p1p) * Gp))
                q2 = np.sum(W * (np.conj(p2t) * Gt + np.conj(p2p) * Gp))
                ph = (1j) ** (-(n + 1))
                obj.T2[im, n - 1] = ph * q2
                obj.T1[im, n - 1] = -ph * q1
        if power_W is not None:
            obj.scale_to_power(power_W)
        return obj

    # ---- bookkeeping -------------------------------------------------------
    def radiated_power(self):
        return (np.sum(abs(self.T1) ** 2) + np.sum(abs(self.T2) ** 2)) / (2 * ETA0 * self.k ** 2)

    def scale_to_power(self, power_W):
        s = np.sqrt(power_W / self.radiated_power())
        self.T1 *= s
        self.T2 *= s
        return s

    def save(self, path):
        np.savez(path, k=self.k, n_max=self.n_max, ms=np.array(self.ms), T1=self.T1, T2=self.T2)

    @classmethod
    def load(cls, path):
        d = np.load(path)
        obj = cls(float(d["k"]), int(d["n_max"]), tuple(int(m) for m in d["ms"]))
        obj.T1, obj.T2 = d["T1"], d["T2"]
        return obj

    # ---- synthesis -----------------------------------------------------------
    def far_field(self, theta, phi):
        """G_theta, G_phi on arrays theta, phi (same shape)."""
        th, ph = np.broadcast_arrays(np.asarray(theta, float), np.asarray(phi, float))
        th = np.clip(th, 1e-7, np.pi - 1e-7)
        Gt = np.zeros(th.shape, complex)
        Gp = np.zeros(th.shape, complex)
        for im, m in enumerate(self.ms):
            for n in range(1, self.n_max + 1):
                p1t, p1p, p2t, p2p, _ = _phis(n, m, th, ph)
                f = (1j) ** (n + 1)
                Gt += f * (self.T2[im, n - 1] * p2t - self.T1[im, n - 1] * p1t)
                Gp += f * (self.T2[im, n - 1] * p2p - self.T1[im, n - 1] * p1p)
        return Gt, Gp

    def fields(self, xyz, origin=(0.0, 0.0, 0.0)):
        """E and H phasors (Cartesian, shape (N,3)) at points xyz (N,3), metres.
        Valid outside the sphere that encloses the source."""
        p = np.asarray(xyz, float).reshape(-1, 3) - np.asarray(origin, float)
        r = np.linalg.norm(p, axis=1)
        th = np.clip(np.arccos(p[:, 2] / r), 1e-7, np.pi - 1e-7)
        ph = np.arctan2(p[:, 1], p[:, 0])
        x = self.k * r
        Er = np.zeros(len(r), complex); Et = Er.copy(); Ep = Er.copy()
        Hr = Er.copy(); Ht = Er.copy(); Hp = Er.copy()
        for n in range(1, self.n_max + 1):
            c = np.sqrt(n * (n + 1.0))
            jn, yn = spherical_jn(n, x), spherical_yn(n, x)
            djn, dyn = spherical_jn(n, x, derivative=True), spherical_yn(n, x, derivative=True)
            h = jn - 1j * yn
            dh = djn - 1j * dyn
            psi_p = h + x * dh
            for im, m in enumerate(self.ms):
                t1, t2 = self.T1[im, n - 1], self.T2[im, n - 1]
                if t1 == 0 and t2 == 0:
                    continue
                p1t, p1p, p2t, p2p, Y = _phis(n, m, th, ph)
                A = -c * h / x * Y                        # radial part
                Bt, Bp = -psi_p / x * p1t, -psi_p / x * p1p
                # E
                Er += t1 * 1j * A
                Et += t2 * h * p2t + t1 * 1j * Bt
                Ep += t2 * h * p2p + t1 * 1j * Bp
                # H
                Hr += t2 * (1j / ETA0) * A
                Ht += t2 * (1j / ETA0) * Bt - t1 * h * p2t / ETA0
                Hp += t2 * (1j / ETA0) * Bp - t1 * h * p2p / ETA0
        def cart(vr, vt, vp):
            return np.stack([vr * np.sin(th) * np.cos(ph) + vt * np.cos(th) * np.cos(ph) - vp * np.sin(ph),
                             vr * np.sin(th) * np.sin(ph) + vt * np.cos(th) * np.sin(ph) + vp * np.cos(ph),
                             vr * np.cos(th) - vt * np.sin(th)], axis=1)
        return cart(Er, Et, Ep), cart(Hr, Ht, Hp)


# --------------------------------------------------------------------------
def swe_from_horn(horn, f, power_W=1.0, model="huygens", n_max=None, margin=12):
    """SWE of an HornSolver (m = 1, x-polarised), referenced to the aperture centre."""
    k = 2 * np.pi * f / C0
    a = horn.sections[-1].radius
    if n_max is None:
        n_max = int(np.ceil(k * a)) + margin
    ntheta = 2 * n_max + 60
    u, _ = np.polynomial.legendre.leggauss(ntheta)
    th1 = np.arccos(u)
    I0, I2, W1, W2 = horn.far_field_amplitudes(f, th1, model=model)
    gt1 = 1j * k ** 2 * W1 * (I0 - I2)      # coefficient of cos(phi) theta_hat
    gp1 = -1j * k ** 2 * W2 * (I0 + I2)     # coefficient of sin(phi) phi_hat
    def Gfun(TH, PH):
        # TH rows are exactly the Gauss-Legendre nodes th1 used above
        return gt1[:, None] * np.cos(PH), gp1[:, None] * np.sin(PH)
    swe = SWE.from_far_field(k, Gfun, n_max, ms=(-1, 1), ntheta=ntheta)
    if power_W is not None:
        swe.scale_to_power(power_W)
    return swe
