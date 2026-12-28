"""
wire_solver.py - currents on thin wires of any shape in free space.

    w = Wires(nodes, pieces, radius)      nodes: places (n, 3), pieces: pairs of nodes, radius: one for all pieces or one for each.  All in wavelengths
    z = w.drive(node)                     1 V in the wire at a node (or at several nodes at once), returns the impedance
    w.far(theta, phi), w.gain(...), w.circular(...)

Method: thin-wire method of moments (reduced kernel) with triangle functions.  Where more than two pieces meet, the first one shares a function with each of the others.
Losses in the metal and a plastic coat are included.  The time factor is exp(+j w t).
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

ETA, C0, K = 376.730313668, 299792.458, 2 * math.pi                         # ohm, mm MHz


def _gauss(n: int) -> Tuple[np.ndarray, np.ndarray]:
    x, w = np.polynomial.legendre.leggauss(n); return (x + 1) / 2, w / 2


GAUSS = {n: _gauss(n) for n in (2, 4)}


def tip(a: float) -> float:
    """A solid wire with flat ends acts longer than the thin wire of this solver, by this much at each open end (wavelengths).  a: radius.
    From a full-wave solution of a solid rod.  Meant for pieces of about 1/29 wavelength"""
    l = math.log(a / 0.004); return 0.003748 - 0.001287 * a / 0.004 + 0.001961 * l + 0.000394 * l * l


class Wires:
    """coat: None or (outer radius in wavelengths, dielectric constant), on all pieces or on the ones marked in `covered`.  loss: surface resistance of the metal (ohm)"""

    def __init__(self, nodes, pieces, radius, coat: Optional[Tuple[float, complex]] = None, loss: float = 0.0, covered=True):
        self.nodes, self.pieces = np.asarray(nodes, float), np.asarray(pieces, int); n = len(self.pieces); self.a = np.broadcast_to(np.asarray(radius, float), (n,)); self.coat, self.loss, self.covered = coat, loss, np.broadcast_to(np.asarray(covered, bool), (n,))
        self.A = self.nodes[self.pieces[:, 0]]; d = self.nodes[self.pieces[:, 1]] - self.A; self.L = np.linalg.norm(d, axis=1); self.T = d / self.L[:, None]; at: Dict[int, List[Tuple[int, int]]] = {}
        for i, (p, q) in enumerate(self.pieces):
            at.setdefault(int(p), []).append((i, 0)); at.setdefault(int(q), []).append((i, 1))
        self.f = [(node, legs[0], g) for node, legs in sorted(at.items()) for g in legs[1:]]                # node, piece and end that the current comes from, piece and end that it leaves through
        self.Z = self._matrix()

    def _pairs(self) -> List[List[np.ndarray]]:
        """Kernel times the two ramps of every pair of pieces, and without them"""
        n = len(self.pieces); A, T, L = self.A, self.T, self.L; M = A + T * L[:, None] / 2; D2 = ((M[:, None] - M[None]) ** 2).sum(-1); limit = 6 * np.maximum(L[:, None], L[None]) ** 2; out = np.zeros((4, n, n), complex)
        touch = (self.pieces[:, None, :, None] == self.pieces[None, :, None, :]).any((-1, -2)); a2 = (self.a[:, None] ** 2 + self.a[None] ** 2) / 2
        for chosen, m, exact in ((D2 >= limit, 2, False), (D2 < limit, 4, True)):
            p, q = np.nonzero(np.triu(chosen))                              # every pair once
            if not len(p):
                continue
            X, W = GAUSS[m]; o = A[p][:, None] + T[p][:, None] * (L[p][:, None] * X)[..., None] - A[q][:, None]; u = (o * T[q][:, None]).sum(-1); r2 = np.maximum((o * o).sum(-1) - u * u, 0); Lq = L[q][:, None]; s = a2[p, q][:, None]
            side = ~touch[p, q] & (abs((T[p] * T[q]).sum(-1)) > 0.9); r2 = r2 + np.where(side[:, None] & (r2 > 9 * s), -2 * s, s)     # wires side by side: their currents crowd on the sides that face each other
            f0 = f1 = 0.0
            if exact:                                                       # 1/R exactly, only the rest by points
                rho = np.sqrt(r2); f0 = np.arcsinh((Lq - u) / rho) + np.arcsinh(u / rho); f1 = (np.sqrt((Lq - u) ** 2 + r2) - np.sqrt(u * u + r2) + u * f0) / Lq
            v = Lq[..., None] * X - u[..., None]; R = np.sqrt(v * v + r2[..., None]); g = (np.exp(-1j * K * R) - (1.0 if exact else 0.0)) * W * Lq[..., None] / R; f0 = f0 + g.sum(-1); f1 = f1 + (g * X).sum(-1); w = W * L[p][:, None] / (4 * math.pi)
            sums = (w * f0).sum(-1), (w * f1).sum(-1), (w * X * f0).sum(-1), (w * X * f1).sum(-1)
            for k, mirror in ((0, 0), (1, 2), (2, 1), (3, 3)):
                out[mirror][q, p] = sums[k]; out[k][p, q] = sums[k]
        one, y, x, xy = out; return [[one - y - x + xy, y - xy], [x - xy, xy]], one

    def _matrix(self) -> np.ndarray:
        ramps, one = self._pairs(); n = len(self.pieces); N = len(self.f); L = self.L; tt = self.T @ self.T.T; charge = one / (L[:, None] * L[None]) / K; i = np.arange(n); Z = np.zeros((N, N), complex)
        skin = self.loss * (1 + 1j) / (2 * math.pi * self.a) * L / 6; coat = 0.0 if not self.coat else np.where(self.covered, 1j * ETA / K * (1 - 1 / self.coat[1]) * np.log(self.coat[0] / self.a) / (2 * math.pi) / L, 0)
        E = [[1j * ETA * (K * tt * ramps[p][q] - (1 if p == q else -1) * charge) for q in (0, 1)] for p in (0, 1)]
        for p in (0, 1):
            for q in (0, 1):
                E[p][q][i, i] += (2 if p == q else 1) * skin + (1 if p == q else -1) * coat
        leg = [(np.array([f[k][0] for f in self.f]), np.array([f[k][1] for f in self.f])) for k in (1, 2)]; sign = [np.where(leg[0][1] == 1, 1.0, -1.0), np.where(leg[1][1] == 1, -1.0, 1.0)]      # along the piece or against it
        for a in (0, 1):
            for b in (0, 1):
                (pa, ea), (pb, eb) = leg[a], leg[b]
                for p in (0, 1):
                    for q in (0, 1):
                        Z += np.outer(sign[a] * (ea == p), sign[b] * (eb == q)) * E[p][q][np.ix_(pa, pb)]
        return Z

    def drive(self, node) -> complex:
        """1 V in the wire at these nodes.  Where wires branch, it lies between the first piece and all others"""
        nodes = set(np.atleast_1d(node).tolist()); v = np.array([1.0 if f[0] in nodes else 0.0 for f in self.f]); self.I = np.linalg.solve(self.Z, v); self.y = complex(self.I[v > 0].sum()); self.fed = np.nonzero(v)[0]; return 1 / self.y

    def ends(self) -> np.ndarray:
        """Current at both ends of every piece, counted along the piece"""
        J = np.zeros((len(self.pieces), 2), complex)
        for (_, (p, i), (q, j)), c in zip(self.f, self.I):
            J[p, i] += c if i else -c; J[q, j] += -c if j else c
        return J

    def far(self, theta, phi) -> Tuple[np.ndarray, np.ndarray]:
        """Far field for angles in radians, along theta and phi.  The sum of the squares is the gain"""
        th, ph = np.broadcast_arrays(np.atleast_1d(np.asarray(theta, float)), np.atleast_1d(np.asarray(phi, float))); st, ct, sp, cp = np.sin(th), np.cos(th), np.sin(ph), np.cos(ph)
        r, et, ep = np.stack([st * cp, st * sp, ct], -1), np.stack([ct * cp, ct * sp, -st], -1), np.stack([-sp, cp, 0 * sp], -1); J = self.ends(); M = self.A + self.T * self.L[:, None] / 2; x = K * (r @ self.T.T) * self.L / 2; small = abs(x) < 1e-3; s = np.where(small, 1, x)
        even, odd = np.sinc(x / math.pi), np.where(small, 1j * x / 3, 1j * (np.sin(s) - s * np.cos(s)) / (s * s)); F = (np.exp(1j * K * (r @ M.T)) * self.L * (even * (J[:, 0] + J[:, 1]) / 2 + odd * (J[:, 1] - J[:, 0]) / 2)) @ self.T; c = math.sqrt(ETA * K * K / (4 * math.pi) / self.y.real); return (F * et).sum(-1) * c, (F * ep).sum(-1) * c

    def gain(self, theta, phi) -> np.ndarray:
        """Gain as a ratio, both polarisations together"""
        a, b = self.far(theta, phi); return abs(a) ** 2 + abs(b) ** 2

    def circular(self, theta, phi) -> Tuple[np.ndarray, np.ndarray]:
        """Gain as a ratio for right-hand and for left-hand circular polarisation"""
        a, b = self.far(theta, phi); return abs(a + 1j * b) ** 2 / 2, abs(a - 1j * b) ** 2 / 2


class Network:
    """Collects wires.  Points at the same place become one node"""

    def __init__(self):
        self.nodes: List[np.ndarray] = []; self.pieces: List[Tuple[int, int]] = []; self.radius: List[float] = []; self.covered: List[bool] = []; self._seen: Dict[Tuple[float, ...], int] = {}

    def node(self, p) -> int:
        k = tuple(np.round(np.asarray(p, float), 7) + 0.0)
        if k not in self._seen:
            self._seen[k] = len(self.nodes); self.nodes.append(np.asarray(p, float))
        return self._seen[k]

    def line(self, p, q, n: int, a: float, covered: bool = True) -> None:
        """Straight wire in n pieces"""
        p, q = np.asarray(p, float), np.asarray(q, float); self.path([p + (q - p) * i / n for i in range(n + 1)], a, covered)

    def path(self, points, a: float, covered: bool = True) -> None:
        i = [self.node(p) for p in points]; self.pieces += list(zip(i, i[1:])); self.radius += [a] * (len(i) - 1); self.covered += [covered] * (len(i) - 1)

    def wires(self, **kw) -> Wires:
        return Wires(self.nodes, self.pieces, self.radius, covered=self.covered, **kw)


def count(length: float, step: float = 0.0345) -> int:
    """Number of pieces for a wire of this length (wavelengths)"""
    return max(1, int(math.ceil(length / step - 1e-9)))


def swr(z: complex, z0: float = 50.0) -> float:
    g = abs((z - z0) / (z + z0)); return (1 + g) / max(1 - g, 1e-6)


def decibel(v) -> np.ndarray:
    return 10 * np.log10(np.maximum(v, 1e-12))
