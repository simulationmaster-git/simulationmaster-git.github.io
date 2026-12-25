"""
wg_mode_matching.py
===================
Full-wave model of a symmetric inductive iris in a rectangular waveguide, by mode matching.

The filter has the same height everywhere, so a TE10 wave only excites TEm0 modes, and because
the irises are centred only the odd ones (TE10, TE30, TE50, ...) take part.  Matching these modes
at every change of width gives the full-wave answer for this shape, including

* the real thickness of the iris,
* the rounded corners that a milling cutter leaves in the cavities,
* the interaction of neighbouring irises through higher-order modes.

Wall loss is not part of the field solution; `filter_sparams` adds it to the TE10 line sections.

How it works: the iris is symmetric, so it is solved twice as a one-port, with a magnetic wall
("even") and an electric wall ("odd") in its middle.  Then S11 = (even + odd) / 2 and
S21 = (even - odd) / 2.  All reference planes are at the iris faces.

Reference: J. Uher, J. Bornemann, U. Rosenberg, "Waveguide Components for Antenna Feed Systems:
Theory and CAD", Artech House, 1993, describes the method.  The code here was written from the
field equations; nothing was copied.
"""
from __future__ import annotations

import math

import numpy as np
from scipy.interpolate import RectBivariateSpline

C0 = 299792458.0


def _gamma(k, w, n):
    """Propagation constants of the first n odd modes: shape (len(k), n)."""
    kc = (2 * np.arange(n) + 1) * math.pi / w
    return np.sqrt((kc[None, :] ** 2 - k[:, None] ** 2).astype(complex))


def _coupling(w1, n1, w2, n2):
    """Overlap of the odd modes of a guide of width w1 with those of a narrower guide w2."""
    u = ((2 * np.arange(n1) + 1) * math.pi / w1)[:, None]
    v = ((2 * np.arange(n2) + 1) * math.pi / w2)[None, :]
    c = w2 / 2

    def s(x):                                   # sin(x c) / x, safe at x = 0
        return c * np.sinc(x * c / math.pi)
    return 2 / math.sqrt(w1 * w2) * (s(u - v) + s(u + v))


def corner_profile(a, d, r, steps=6):
    """Stair-step copy of the cavity corners next to an iris: [(width, length), ...] from the iris
    outwards.  The cutter touches the side wall and the iris face (or, for a low web, its edge)."""
    h = min((a - d) / 2, r)
    if r <= 0 or h <= 0:
        return []
    top = math.asin(min(1.0, (r - h) / r))       # the arc runs from this angle to 90 degrees
    ang = np.linspace(top, math.pi / 2, steps + 1)
    x = r * (math.cos(top) - np.cos(ang))        # distance from the iris face
    out = []
    for i in range(steps):
        mid = 0.5 * (ang[i] + ang[i + 1])
        out.append((a - 2 * r * (1 - math.sin(mid)), x[i + 1] - x[i]))
    return out


def _solve_iris(freqs_hz, a, d, t, r, access, n_ap, steps):
    """One solution with n_ap modes in the opening; see `iris_modes`."""
    k = 2 * math.pi * np.atleast_1d(np.asarray(freqs_hz, float)) / C0
    nf = k.size
    sections = corner_profile(a, d, r, steps)
    g2 = _gamma(k, d, n_ap)
    half = g2 * t / 2
    depth = sum(l for _, l in sections)
    out = []
    for even in (True, False):
        y = g2 * (np.tanh(half) if even else 1 / np.tanh(half))
        w, n = d, n_ap
        if sections:
            z = np.zeros((nf, n, n), complex)
            z[:, range(n), range(n)] = 1 / y
            for w1, length in sections:
                n1 = int(math.ceil(3 * n_ap * w1 / d))
                c = _coupling(w1, n1, w, n)
                z = c @ z @ c.T
                g1 = _gamma(k, w1, n1)
                eye = np.eye(n1)
                zy = z * g1[:, None, :]
                refl = np.linalg.solve(zy + eye, zy - eye)
                e = np.exp(-g1 * length)
                refl = e[:, :, None] * refl * e[:, None, :]
                z = np.linalg.solve(np.swapaxes(eye - refl, 1, 2), np.swapaxes(eye + refl, 1, 2))
                z = np.swapaxes(z, 1, 2) / g1[:, None, :]
                w, n = w1, n1
            ymat = np.linalg.inv(z)
        else:
            ymat = np.zeros((nf, n, n), complex)
            ymat[:, range(n), range(n)] = y
        n1 = max(access + 2, int(math.ceil(3 * n_ap * a / d)))
        c = _coupling(a, n1, w, n)
        g1 = _gamma(k, a, n1)
        lhs = ymat + c.T @ (g1[:, :, None] * c)
        rhs = 2 * np.swapaxes(c[:access] * 1.0, 0, 1)[None] * g1[:, None, :access]
        b = c[:access] @ np.linalg.solve(lhs, rhs) - np.eye(access)
        if depth:                                # move the reference plane back to the iris face
            e = np.exp(g1[:, :access] * depth)
            b = e[:, :, None] * b * e[:, None, :]
        out.append(b)
    return out[0], out[1]


def iris_modes(freqs_hz, a, d, t, r=0.0, access=1, n_ap=12, n_corner=4, steps=16):
    """Even- and odd-symmetry reflection matrices of one iris, for the first `access` modes.

    a: guide width, d: opening, t: iris thickness, r: corner radius, all in metres.
    Returns two arrays of shape (len(freqs), access, access), referred to the iris faces.

    The field is singular at the sharp edges of the iris, so the error falls only as n**(-4/3) with
    the number of modes n.  Solving with n and 2n modes and extrapolating removes that term.
    The effect of rounded corners converges quickly and is added as a difference."""
    one = _solve_iris(freqs_hz, a, d, t, 0.0, access, n_ap, 0)
    two = _solve_iris(freqs_hz, a, d, t, 0.0, access, 2 * n_ap, 0)
    w = 1 / (2 ** (4 / 3) - 1)
    out = [y + w * (y - x) for x, y in zip(one, two)]
    if r > 0:
        plain = _solve_iris(freqs_hz, a, d, t, 0.0, access, n_corner, 0)
        round_ = _solve_iris(freqs_hz, a, d, t, r, access, n_corner, steps)
        out = [o + q - p for o, p, q in zip(out, plain, round_)]
    return out[0], out[1]


class IrisTable:
    """Iris data tabulated over opening and frequency, for fast analysis of whole filters.

    Holds the even and odd reflection of TE10 and TE30 for one guide width, thickness and corner
    radius.  The values vary smoothly, so interpolation keeps the full-wave accuracy, and one filter
    takes about a millisecond per hundred frequencies."""

    MODES = ((0, 0), (0, 1), (1, 1))             # TE10-TE10, TE10-TE30, TE30-TE30

    @staticmethod
    def band(a):
        """Usable frequencies: from just above the TE10 cutoff to just below the TE30 cutoff."""
        fc = C0 / (2 * a)
        return 1.05 * fc, 2.85 * fc

    def __init__(self, a, t, r):
        self.a, self.t, self.r = a, t, r
        self.d_lo, self.d_hi = 0.10 * a, 0.92 * a
        lo, hi = self._scale(np.array(self.band(a)))
        us = np.linspace(lo, hi, 25)
        fs = self._unscale(us)
        ds = np.linspace(self.d_lo, self.d_hi, 49)
        self._base = self._splines(ds, us, lambda d: iris_modes(fs, a, d, t, 0.0, 2))
        self._corner = None
        if r > 0:                                # small and smooth, so a coarser grid is enough
            ur, dr = us[::3], np.linspace(self.d_lo, self.d_hi, 17)

            fr = self._unscale(ur)

            def change(d):
                p = _solve_iris(fr, a, d, t, r, 2, 4, 16)
                q = _solve_iris(fr, a, d, t, 0.0, 2, 4, 0)
                return p[0] - q[0], p[1] - q[1]
            self._corner = self._splines(dr, ur, change)

    # The fields change like a square root next to a mode's cutoff.  On this frequency scale, which
    # starts at the TE10 cutoff and ends at the TE30 cutoff, they are smooth everywhere.
    def _scale(self, f):
        return np.arccos(np.clip(2 - f * 2 * self.a / C0, -1, 1))

    def _unscale(self, u):
        return (2 - np.cos(u)) * C0 / (2 * self.a)

    def _splines(self, ds, us, solve):
        data = np.array([solve(d) for d in ds])  # (openings, even/odd, freqs, 2, 2)
        out = []
        for sym in (0, 1):
            for m, n in self.MODES:
                v = data[:, sym, :, m, n]
                out.append((RectBivariateSpline(ds, us, v.real), RectBivariateSpline(ds, us, v.imag)))
        return out

    def _values(self, d, u):
        v = [re(d, u)[0] + 1j * im(d, u)[0] for re, im in self._base]
        if self._corner:
            v = [x + re(d, u)[0] + 1j * im(d, u)[0] for x, (re, im) in zip(v, self._corner)]
        return v

    def iris(self, d, f):
        """2 x 2 mode matrices S11 and S21 of one iris at the (rising) frequencies f."""
        v = self._values(d, self._scale(f))
        g = _gamma(2 * math.pi * f / C0, self.a, 2)
        ratio = g[:, 0] / g[:, 1]
        out = []
        for sign in (1, -1):
            m = np.empty((f.size, 2, 2), complex)
            m[:, 0, 0], m[:, 1, 1] = (v[0] + sign * v[3]) / 2, (v[2] + sign * v[5]) / 2
            m[:, 0, 1] = (v[1] + sign * v[4]) / 2
            m[:, 1, 0] = m[:, 0, 1] * ratio       # reciprocity
            out.append(m)
        return out

    def filter(self, f, d, lengths, q=None):
        """S11 and S21 of a filter with openings d and face-to-face cavity lengths [m]."""
        f, back = np.unique(np.asarray(f, float), return_inverse=True)
        g = _gamma(2 * math.pi * f / C0, self.a, 2)
        g[:, 0] = _te10(f, self.a, q)
        cache = {}

        def iris(x):
            if x not in cache:
                cache[x] = self.iris(x, f)
            return cache[x]
        s11, s21 = _cascade(iris, g, d, lengths)
        return s11[back], s21[back]

    def openings_for(self, k_values, f0):
        """Openings that act as the impedance inverters K/Z0 at f0, and the phase of S11 there."""
        ds = np.linspace(self.d_lo, self.d_hi, 400)
        u = self._scale(np.array([f0]))
        s = np.array([[(v[0] + v[3])[0] / 2, (v[0] - v[3])[0] / 2] for v in (self._values(d, u) for d in ds)])
        k = np.tan(np.arcsin(np.clip(np.abs(s[:, 1]), 0, 1)) / 2)
        phase = np.unwrap(np.angle(s[:, 0]))
        phase += 2 * math.pi * round((math.pi - phase[0]) / (2 * math.pi))
        d = np.interp(k_values, k, ds)
        return d, np.interp(d, ds, phase)


def _inv2(m):
    """Inverse of a stack of 2 x 2 matrices (much faster than numpy.linalg for this size)."""
    out = np.empty_like(m)
    det = m[:, 0, 0] * m[:, 1, 1] - m[:, 0, 1] * m[:, 1, 0]
    out[:, 0, 0], out[:, 1, 1] = m[:, 1, 1] / det, m[:, 0, 0] / det
    out[:, 0, 1], out[:, 1, 0] = -m[:, 0, 1] / det, -m[:, 1, 0] / det
    return out


def _cascade(iris, g, d, lengths):
    """Join irises and cavities one after the other.  iris(opening) returns S11 and S21 matrices."""
    s11, s21 = iris(d[0])
    s22 = s11
    s12 = s21
    eye = np.eye(s11.shape[1])
    inv = _inv2 if s11.shape[1] == 2 else np.linalg.inv
    s11, s12, s21 = s11[:, :1, :1], s12[:, :1, :], s21[:, :, :1]      # outside, only TE10 matters
    for x, length in zip(d[1:], lengths):
        r2, t2 = iris(x)
        e = np.exp(-g * length)
        ea, eb = e[:, :, None], e[:, None, :]
        s12, s22, s21 = s12 * eb, ea * s22 * eb, ea * s21
        m1, m2 = inv(eye - s22 @ r2), inv(eye - r2 @ s22)
        s11, s12, s21, s22 = (s11 + s12 @ (m2 @ (r2 @ s21)), s12 @ (m2 @ t2),
                              t2 @ (m1 @ s21), r2 + t2 @ (m1 @ (s22 @ t2)))
    return s11[:, 0, 0], s21[:, 0, 0]


def _te10(f, a, q=None):
    """TE10 propagation constant.  q: unloaded Q of a resonator made from this guide."""
    k = 2 * np.pi * f / C0
    beta = np.sqrt(k ** 2 - (math.pi / a) ** 2)
    return 1j * beta + (0 if not q else k ** 2 / (2 * beta * q))


def filter_sparams(f, a, d, lengths, t, r=0.0, access=3, q=None):
    """S11 and S21 of a filter, solved directly without a table.  `access` is the number of modes
    that interact between neighbouring irises."""
    f = np.asarray(f, float)
    g = _gamma(2 * math.pi * f / C0, a, access)
    g[:, 0] = _te10(f, a, q)
    cache = {}

    def iris(x):
        key = round(x * 1e9)
        if key not in cache:
            e, o = iris_modes(f, a, x, t, r, access)
            cache[key] = (e + o) / 2, (e - o) / 2
        return cache[key]
    return _cascade(iris, g, d, lengths)
