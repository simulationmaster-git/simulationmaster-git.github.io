// Axial-mode helical antenna for HELIX.html: finds the sizes, then solves the currents on the wire and on the ground plane.
// Nothing here touches the page, so every function can be tested on its own. The page runs this file in a background thread (worker).
// The Python tool on that page works in the same way. Inside, lengths are in wavelengths. The time factor is e^(jwt).
//
// Method: thin-wire method of moments with triangle functions. The round ground plane (flat or a cup) carries ring currents,
// one Fourier term after the other around the axis. The foot of the wire feeds a small patch of the plane.
// The input impedance is worked out over an endless plane, where the narrow gap under the matching strip is exact.
//
// Sources:
//   J. D. Kraus, "Antennas", for the axial mode, and his "A 50-ohm input impedance for helical beam antennas", IEEE Trans. Antennas Propag. 25, 1977.
//   J. R. Mautz and R. F. Harrington for the ring currents on bodies of revolution.
//   Circumference for the highest gain, and the correction of the strip width: fitted to simulations with this method and with finite elements.
(function (root) {
  'use strict';

  var ETA = 376.730313668, C0 = 299.792458, K = 2 * Math.PI, PI = Math.PI;

  // Gauss-Legendre points on 0..1
  function gauss(n) {
    var x = [], w = [];
    for (var i = 1; i <= n; i++) {
      var z = Math.cos(PI * (i - 0.25) / (n + 0.5)), p, d;
      for (var it = 0; it < 50; it++) {
        var a = 1, b = 0;
        for (var j = 1; j <= n; j++) { var c = b; b = a; a = ((2 * j - 1) * z * b - (j - 1) * c) / j; }
        d = n * (z * a - b) / (z * z - 1); p = a / d; z -= p;
        if (Math.abs(p) < 1e-15) break;
      }
      x.push((1 - z) / 2); w.push(1 / ((1 - z * z) * d * d));
    }
    return { x: x, w: w };
  }
  var G2 = gauss(2), G4 = gauss(4), G16 = gauss(16);

  // ---------- shape ----------

  // t: turns, c: circumference, pitch: angle in degrees, h: height of the strip. flat: the first part of a turn runs level.
  // Corners of the wire, 12 for a turn, on a polygon with the same area as the circle
  var FLAT = 0.2, STEPS = 12;
  function path(t, c, pitch, h, hand) {
    var n = STEPS, r = c / 2 / PI * Math.sqrt((2 * PI / n) / Math.sin(2 * PI / n)), s = c * Math.tan(pitch * PI / 180), m = Math.max(1, Math.round(FLAT * n)), q = Math.round((t - FLAT) * n), P = [[r, 0, 0]], i, a;
    for (i = 0; i <= m + q; i++) {
      a = i < m ? i / m * FLAT : FLAT + (i - m) / q * (t - FLAT);
      P.push([r * Math.cos(2 * PI * a), hand * r * Math.sin(2 * PI * a), h + s * Math.max(0, a - FLAT)]);
    }
    return { P: P, strip: m };
  }

  // ---------- wire ----------

  // Reaction of every pair of pieces. image: 0 free space, 1 mirror image in the plane z = 0. Adds to Z (M x M, functions at corners 0..M-1)
  function wires(P, rad, image, Zr, Zi) {
    var M = P.length - 1, A = P, L = [], T = [], i, j, p, q, x, y;
    for (p = 0; p < M; p++) {
      var d = [P[p + 1][0] - P[p][0], P[p + 1][1] - P[p][1], P[p + 1][2] - P[p][2]], l = Math.sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]);
      L.push(l); T.push([d[0] / l, d[1] / l, d[2] / l]);
    }
    var sz = image ? -1 : 1, sign = image ? -1 : 1;
    for (p = 0; p < M; p++) for (q = p; q < M; q++) {
      var tq = T[q], tt = image ? -(T[p][0] * tq[0] + T[p][1] * tq[1]) + T[p][2] * tq[2] : T[p][0] * tq[0] + T[p][1] * tq[1] + T[p][2] * tq[2];
      var ax = A[q][0], ay = A[q][1], az = sz * A[q][2], ux = tq[0], uy = tq[1], uz = sz * tq[2], a2 = (rad[p] * rad[p] + rad[q] * rad[q]) / 2, Lp = L[p], Lq = L[q];
      var mx = A[p][0] + T[p][0] * Lp / 2 - ax - ux * Lq / 2, my = A[p][1] + T[p][1] * Lp / 2 - ay - uy * Lq / 2, mz = A[p][2] + T[p][2] * Lp / 2 - az - uz * Lq / 2;
      var near = mx * mx + my * my + mz * mz < 6 * (Lp > Lq ? Lp * Lp : Lq * Lq), g = near ? G4 : G2, ng = g.x.length;
      // sums of the kernel times 1, x', x and x x'
      var r00 = 0, i00 = 0, r01 = 0, i01 = 0, r10 = 0, i10 = 0, r11 = 0, i11 = 0;
      for (x = 0; x < ng; x++) {
        var s = g.x[x], ox = A[p][0] + T[p][0] * Lp * s - ax, oy = A[p][1] + T[p][1] * Lp * s - ay, oz = A[p][2] + T[p][2] * Lp * s - az, u0 = ox * ux + oy * uy + oz * uz, rho2 = Math.max(ox * ox + oy * oy + oz * oz - u0 * u0, 0) + a2, f0r = 0, f0i = 0, f1r = 0, f1i = 0;
        if (near) {                                     // 1/R exactly, the rest by points
          var rho = Math.sqrt(rho2), R1 = Math.sqrt((Lq - u0) * (Lq - u0) + rho2), R0 = Math.sqrt(u0 * u0 + rho2);
          f0r = Math.asinh((Lq - u0) / rho) + Math.asinh(u0 / rho); f1r = (R1 - R0 + u0 * f0r) / Lq;
        }
        for (y = 0; y < ng; y++) {
          var v = Lq * g.x[y] - u0, R = Math.sqrt(v * v + rho2), kr = K * R, w = g.w[y] * Lq / R, cr = Math.cos(kr) - (near ? 1 : 0), ci = -Math.sin(kr);
          f0r += cr * w; f0i += ci * w; f1r += cr * w * g.x[y]; f1i += ci * w * g.x[y];
        }
        var o = g.w[x] * Lp / (4 * PI);
        r00 += o * f0r; i00 += o * f0i; r01 += o * f1r; i01 += o * f1i; r10 += o * s * f0r; i10 += o * s * f0i; r11 += o * s * f1r; i11 += o * s * f1i;
      }
      // ends of the pieces: function 0 falls from 1 to 0, function 1 rises
      var ar = [r00 - r01 - r10 + r11, r01 - r11, r10 - r11, r11], ai = [i00 - i01 - i10 + i11, i01 - i11, i10 - i11, i11], br = sign * r00 / K / (Lp * Lq), bi = sign * i00 / K / (Lp * Lq);
      for (i = 0; i < 2; i++) for (j = 0; j < 2; j++) {
        var m = p + i, n = q + j;
        if (m >= M || n >= M) continue;
        var e = i === j ? 1 : -1, zr = K * tt * ar[2 * i + j] - e * br, zi = K * tt * ai[2 * i + j] - e * bi;
        Zr[m * M + n] -= ETA * zi; Zi[m * M + n] += ETA * zr;       // times j eta
        if (p !== q) { Zr[n * M + m] -= ETA * zi; Zi[n * M + m] += ETA * zr; }
      }
    }
  }

  // Solves A X = B in place, B with nb columns. Both row by row
  function lu(n, Ar, Ai, nb, Br, Bi) {
    var i, j, k, p, t;
    for (k = 0; k < n; k++) {
      var best = -1;
      for (i = k; i < n; i++) { t = Ar[i * n + k] * Ar[i * n + k] + Ai[i * n + k] * Ai[i * n + k]; if (t > best) { best = t; p = i; } }
      if (p !== k) {
        for (j = 0; j < n; j++) { t = Ar[k * n + j]; Ar[k * n + j] = Ar[p * n + j]; Ar[p * n + j] = t; t = Ai[k * n + j]; Ai[k * n + j] = Ai[p * n + j]; Ai[p * n + j] = t; }
        for (j = 0; j < nb; j++) { t = Br[k * nb + j]; Br[k * nb + j] = Br[p * nb + j]; Br[p * nb + j] = t; t = Bi[k * nb + j]; Bi[k * nb + j] = Bi[p * nb + j]; Bi[p * nb + j] = t; }
      }
      var dr = Ar[k * n + k] / best, di = -Ai[k * n + k] / best;
      for (i = k + 1; i < n; i++) {
        var xr = Ar[i * n + k], xi = Ai[i * n + k], fr = xr * dr - xi * di, fi = xr * di + xi * dr;
        if (fr === 0 && fi === 0) continue;
        var a = i * n, b = k * n;
        for (j = k + 1; j < n; j++) { var ur = Ar[b + j], ui = Ai[b + j]; Ar[a + j] -= fr * ur - fi * ui; Ai[a + j] -= fr * ui + fi * ur; }
        a = i * nb; b = k * nb;
        for (j = 0; j < nb; j++) { var vr = Br[b + j], vi = Bi[b + j]; Br[a + j] -= fr * vr - fi * vi; Bi[a + j] -= fr * vi + fi * vr; }
      }
    }
    for (k = n - 1; k >= 0; k--) {
      var q = Ar[k * n + k], r = Ai[k * n + k], m = q * q + r * r;
      for (j = 0; j < nb; j++) {
        var sr = Br[k * nb + j], si = Bi[k * nb + j], cr = (sr * q + si * r) / m, ci = (si * q - sr * r) / m;
        Br[k * nb + j] = cr; Bi[k * nb + j] = ci;
        for (i = 0; i < k; i++) { var er = Ar[i * n + k], ei = Ai[i * n + k]; Br[i * nb + j] -= er * cr - ei * ci; Bi[i * nb + j] -= er * ci + ei * cr; }
      }
    }
  }

  // ---------- ground plane ----------

  // Kernel of a ring current: integral of exp(-jkR)/(4 pi R) cos(n psi) for n = 0..count-1 into kr, ki
  function ring(rho, z, rs, zs, least, count, kr, ki) {
    var g = Math.sqrt(Math.max(rho * rs, 1e-12)), d2 = (rho - rs) * (rho - rs) + (z - zs) * (z - zs) + least * least, d = Math.sqrt(d2), um = Math.asinh(PI * g / d), n, i;
    for (n = 0; n < count; n++) kr[n] = ki[n] = 0;
    for (i = 0; i < 16; i++) {
      var e = Math.exp(um * G16.x[i]), sh = (e - 1 / e) / 2, ch = (e + 1 / e) / 2, psi = d / g * sh, si = Math.sin(psi / 2), R = Math.sqrt(d2 + 4 * g * g * si * si), w = um * G16.w[i] * d / g * ch * 2 / (4 * PI * R), a = w * Math.cos(K * R), b = -w * Math.sin(K * R);
      var c = 1 - 2 * si * si, c0 = 1, c1 = c, t;       // cos(n psi) one after the other
      for (n = 0; n < count; n++) { kr[n] += a * c0; ki[n] += b * c0; t = 2 * c * c1 - c0; c0 = c1; c1 = t; }
    }
  }

  var MODES = 6;

  // Round plate with an optional rim. Two points on every strip of it
  function plate(radius, cup) {
    var n = Math.max(5, Math.ceil(radius / 0.05 - 1e-9)), P = [], i, k;
    for (i = 0; i <= n; i++) P.push([radius * i / n, 0]);
    if (cup > 0) { var m = Math.max(2, Math.ceil(cup / 0.05 - 1e-9)); for (i = 1; i <= m; i++) P.push([radius, cup * i / m]); }
    var s = { M: P.length - 1, r: [], z: [], w: [], tr: [], tz: [], T: [], D: [], fn: [] };
    for (i = 0; i < s.M; i++) for (k = 0; k < 2; k++) {
      var a = P[i], b = P[i + 1], l = Math.hypot(b[0] - a[0], b[1] - a[1]), f = k ? 0.75 : 0.25;
      s.r.push(a[0] + (b[0] - a[0]) * f); s.z.push(a[1] + (b[1] - a[1]) * f); s.w.push(l / 2); s.tr.push((b[0] - a[0]) / l); s.tz.push((b[1] - a[1]) / l);
      s.T.push([1 - f, f]); s.D.push([-1 / l, 1 / l]);        // functions that fall and rise on this strip
    }
    // Unknowns: currents along the profile at corners 1..M-1 (triangles, radius times current) and ring currents, constant on every strip.
    // So a current that runs in closed loops has no charge at all, and the equations have no false resonances
    s.nt = s.M - 1; s.n = 2 * s.M - 1;
    return s;
  }

  // Reaction of a point of current (r, phi parts and z, and its charge dv) at (r, z) with the functions of term n on the strip of point i.
  // kr, ki hold the kernels. Adds the numbers, times er + j ei, to a row
  function react(s, i, n, kr, ki, Jr, Jp, Jz, dv, er, ei, row, ir, ii) {
    var a = n < 0 ? -n : n, lo = a ? a - 1 : 1, k0r = kr[a], k0i = ki[a], cr = (kr[lo] + kr[a + 1]) / 2, ci = (ki[lo] + ki[a + 1]) / 2, sg = n > 0 ? 1 : n < 0 ? -1 : 0, sr = sg * (kr[lo] - kr[a + 1]) / 2, si = sg * (ki[lo] - ki[a + 1]) / 2, w = s.w[i], seg = i >> 1, x, y, k;
    for (var e = 0; e < 2; e++) {
      var c = seg + e, T = s.T[i][e] * w, D = s.D[i][e] * w;
      if (c < 1 || c >= s.M) continue;
      // k ( Jr tr Kc + j Jp tr Ks + Jz tz K0 ) T - dv D K0 / k
      x = K * T * (s.tr[i] * (Jr * cr - Jp * si) + s.tz[i] * Jz * k0r) - dv * D * k0r / K; y = K * T * (s.tr[i] * (Jr * ci + Jp * sr) + s.tz[i] * Jz * k0i) - dv * D * k0i / K;
      k = row + c - 1; ir[k] += x * er - y * ei; ii[k] += x * ei + y * er;
    }
    // k ( -j Jr Ks + Jp Kc ) r - (j n / k) dv K0
    var F = K * s.r[i] * w, q = n * dv * w / K;
    x = F * (Jr * si + Jp * cr) + q * k0i; y = F * (-Jr * sr + Jp * ci) - q * k0r; k = row + s.nt + seg; ir[k] += x * er - y * ei; ii[k] += x * ei + y * er;
  }

  // Constants of the foot: a round patch that takes the current of the wire
  function footSelf(S) {
    var u = K * S, qr = (0.135095 - 0.072051 * u * u / 2 + 0.098812 * u * u * u * u / 24) / S, qi = (-0.079577 * u + 0.079577 * u * u * u / 6) / S;
    return [ETA * qi / K, ETA * (K * S * (0.034024 + u * u / 2 * 0.003906) - qr / K)];
  }

  // o: { P, rad, strip, plate radius, cup }. Unknown currents on the wire and on the plate for 1 V at the foot
  function solve(P, rad, radius, cup) {
    var M = P.length - 1, Zr = new Float64Array(M * M), Zi = new Float64Array(M * M), s = plate(radius, cup), base = P[0][0], S0 = Math.min(0.09, 0.8 * (radius - base), 0.8 * base), cnt = MODES + 2, kr = new Float64Array(cnt), ki = new Float64Array(cnt), cosn = [], sinn = [], nq = s.r.length, i, j, n, p, q, c, e;
    wires(P, rad, 0, Zr, Zi);
    // coupling between wire and plate: B[n] is M x s.n for e^(j n phi), n = -MODES..MODES
    var Br = [], Bi = [];
    for (n = 0; n <= 2 * MODES; n++) { Br.push(new Float64Array(M * s.n)); Bi.push(new Float64Array(M * s.n)); }
    var pts = [], amp = [];
    function couple(x, y, z, Jx, Jy, Jz, ends, least) {        // ends: [function, weight of its current, its charge]
      var r = Math.hypot(x, y), cs = x / r, sn = y / r, Jr = Jx * cs + Jy * sn, Jp = -Jx * sn + Jy * cs, ph = Math.atan2(y, x), i, n, k;
      for (n = -MODES; n <= MODES; n++) { cosn[n + MODES] = Math.cos(n * ph); sinn[n + MODES] = Math.sin(n * ph); }
      for (i = 0; i < nq; i++) {
        ring(r, z, s.r[i], s.z[i], least, cnt, kr, ki);
        for (k = 0; k < ends.length; k++) {
          var f = ends[k];
          if (f[0] < M) for (n = 0; n <= 2 * MODES; n++) react(s, i, n - MODES, kr, ki, Jr * f[1], Jp * f[1], Jz * f[1], f[2], cosn[n], sinn[n], f[0] * s.n, Br[n], Bi[n]);
        }
      }
    }
    var g = gauss(3);
    for (p = 0; p < M; p++) for (q = 0; q < 3; q++) {
      var f = g.x[q], w = g.w[q], A = P[p], Q = P[p + 1], dx = Q[0] - A[0], dy = Q[1] - A[1], dz = Q[2] - A[2], x = A[0] + dx * f, y = A[1] + dy * f, z = A[2] + dz * f;
      couple(x, y, z, dx, dy, dz, [[p, (1 - f) * w, -w], [p + 1, f * w, w]], rad[p]);
      pts.push([x, y, z]); amp.push([p, (1 - f) * w, f * w, dx, dy, dz]);
    }
    // the foot
    var fs = gauss(4), foot = [], na = 12;
    for (i = 0; i < 4; i++) for (j = 0; j < na; j++) {
      var S = fs.x[i] * S0, t = 2 * PI * (j + 0.5) / na, W = fs.w[i] * S0 * S * 2 * PI / na, J = -(1 - S * S / S0 / S0) / (2 * PI * S) * W, ch = W / (PI * S0 * S0);
      foot.push([base + S * Math.cos(t), S * Math.sin(t), J * Math.cos(t), J * Math.sin(t), ch]);
      couple(base + S * Math.cos(t), S * Math.sin(t), 0, J * Math.cos(t), J * Math.sin(t), 0, [[0, 1, ch]], 0.2231 * s.w[0]);
    }
    for (p = 0; p < pts.length; p++) {
      var X = pts[p], a = amp[p], r2 = rad[a[0]] * rad[a[0]], onAxis = Math.hypot(X[0] - base, X[1]) < 1e-9, vr = 0, vi = 0, qr = 0, qi = 0;
      for (i = 0; i < foot.length; i++) {
        var F = foot[i], R = Math.sqrt((X[0] - F[0]) * (X[0] - F[0]) + (X[1] - F[1]) * (X[1] - F[1]) + X[2] * X[2] + r2), gr = Math.cos(K * R) / (4 * PI * R), gi = -Math.sin(K * R) / (4 * PI * R), jj = F[2] * a[3] + F[3] * a[4];
        vr += gr * jj; vi += gi * jj; qr += gr * F[4]; qi += gi * F[4];
      }
      if (onAxis) {                                       // the wire above the middle of the patch
        var z0 = Math.sqrt(X[2] * X[2] + r2), z1 = Math.sqrt(S0 * S0 + z0 * z0), ur = Math.cos(K * z0) - Math.cos(K * z1), ui = -Math.sin(K * z0) + Math.sin(K * z1), m = 2 * K * PI * S0 * S0;
        qr = ui / m; qi = -ur / m;
      }
      for (e = 0; e < 2; e++) {
        c = a[0] + e; if (c >= M) continue;
        var wt = a[1 + e], dv = (e ? 1 : -1) * g.w[p % 3], zr = K * wt * vr - dv * qr / K, zi = K * wt * vi - dv * qi / K;
        Zr[c] -= ETA * zi; Zi[c] += ETA * zr; Zr[c * M] -= ETA * zi; Zi[c * M] += ETA * zr;
      }
    }
    var self = footSelf(S0); Zr[0] += self[0]; Zi[0] += self[1];

    // plate with itself
    var Ar = [], Ai = [], N = s.n;
    for (n = 0; n <= MODES; n++) { Ar.push(new Float64Array(N * N)); Ai.push(new Float64Array(N * N)); }
    for (i = 0; i < nq; i++) for (j = 0; j < nq; j++) {
      ring(s.r[i], s.z[i], s.r[j], s.z[j], i === j ? 0.2231 * s.w[i] : 0, cnt, kr, ki);
      for (n = 0; n <= MODES; n++) {
        for (e = 0; e < 2; e++) {
          c = (i >> 1) + e; var Tw = s.T[i][e] * s.w[i];
          if (c >= 1 && c < s.M) react(s, j, n, kr, ki, Tw * s.tr[i], 0, Tw * s.tz[i], s.D[i][e] * s.w[i], 1, 0, (c - 1) * N, Ar[n], Ai[n]);
        }
        c = (s.nt + (i >> 1)) * N; react(s, j, n, kr, ki, 0, s.r[i] * s.w[i], 0, 0, 1, 0, c, Ar[n], Ai[n]);
        if (n) react(s, j, n, kr, ki, 0, 0, 0, n * s.w[i], 0, -1, c, Ar[n], Ai[n]);        // the charge of a ring current is -j n times the current
      }
    }
    // take the plate out of the equations: reaction = j eta B, plate = 2 pi j eta A
    var X_ = [];
    for (n = 0; n <= MODES; n++) {
      var Rr = new Float64Array(N * M), Ri = new Float64Array(N * M), bm = Br[MODES - n], bi = Bi[MODES - n], bp = Br[MODES + n], bq = Bi[MODES + n], A1 = Ar[n].slice(), A2 = Ai[n].slice();
      for (i = 0; i < M; i++) for (j = 0; j < N; j++) { Rr[j * M + i] = bm[i * N + j] / (2 * PI); Ri[j * M + i] = bi[i * N + j] / (2 * PI); }
      lu(N, A1, A2, M, Rr, Ri);
      for (i = 0; i < M; i++) for (p = 0; p < N; p++) {
        var ur2 = bp[i * N + p], ui2 = bq[i * N + p];
        for (j = 0; j < M; j++) {
          var xr = ur2 * Rr[p * M + j] - ui2 * Ri[p * M + j], xi = ur2 * Ri[p * M + j] + ui2 * Rr[p * M + j];
          Zr[i * M + j] += ETA * xi; Zi[i * M + j] -= ETA * xr;
          if (n) { Zr[j * M + i] += ETA * xi; Zi[j * M + i] -= ETA * xr; }        // the term -n is the same, transposed
        }
      }
      X_.push([Rr, Ri]);
    }
    var Ir = new Float64Array(M), Ii = new Float64Array(M); Ir[0] = 1;
    lu(M, Zr, Zi, 1, Ir, Ii);

    // everything as points of current for the far field
    var out = { x: [], y: [], z: [], jr: [], ji: [], pin: Ir[0] / 2 };
    function add(x, y, z, a, b) { out.x.push(x); out.y.push(y); out.z.push(z); out.jr.push(a); out.ji.push(b); }
    for (p = 0; p < pts.length; p++) {
      a = amp[p]; var c1r = Ir[a[0]] * a[1] + (a[0] + 1 < M ? Ir[a[0] + 1] * a[2] : 0), c1i = Ii[a[0]] * a[1] + (a[0] + 1 < M ? Ii[a[0] + 1] * a[2] : 0);
      add(pts[p][0], pts[p][1], pts[p][2], [c1r * a[3], c1r * a[4], c1r * a[5]], [c1i * a[3], c1i * a[4], c1i * a[5]]);
    }
    foot.forEach(function (F) { add(F[0], F[1], 0, [Ir[0] * F[2], Ir[0] * F[3], 0], [Ii[0] * F[2], Ii[0] * F[3], 0]); });
    // coefficients of the plate: C(n) = -A(n)^-1 B(-n)^T I / 2 pi. For -n the matrix is the transpose, so it is solved again
    var na2 = 4 * MODES + 12, Kr = [], Ki = [];
    for (i = 0; i < nq; i++) { Kr.push(new Float64Array(2 * na2)); Ki.push(new Float64Array(2 * na2)); }
    for (n = -MODES; n <= MODES; n++) {
      var cr2 = new Float64Array(N), ci2 = new Float64Array(N), b1 = Br[MODES - n], b2 = Bi[MODES - n];
      for (j = 0; j < N; j++) for (i = 0; i < M; i++) { cr2[j] -= (b1[i * N + j] * Ir[i] - b2[i * N + j] * Ii[i]) / (2 * PI); ci2[j] -= (b1[i * N + j] * Ii[i] + b2[i * N + j] * Ir[i]) / (2 * PI); }
      var Mr = Ar[Math.abs(n)].slice(), Mi = Ai[Math.abs(n)].slice();
      if (n < 0) for (i = 0; i < N; i++) for (j = 0; j < i; j++) { var h = Mr[i * N + j]; Mr[i * N + j] = Mr[j * N + i]; Mr[j * N + i] = h; h = Mi[i * N + j]; Mi[i * N + j] = Mi[j * N + i]; Mi[j * N + i] = h; }
      lu(N, Mr, Mi, 1, cr2, ci2);
      for (i = 0; i < nq; i++) {
        var seg = i >> 1, tr2 = 0, ti2 = 0, fr2, fi2;
        for (e = 0; e < 2; e++) { c = seg + e; if (c >= 1 && c < s.M) { tr2 += cr2[c - 1] * s.T[i][e]; ti2 += ci2[c - 1] * s.T[i][e]; } }
        fr2 = cr2[s.nt + seg] * s.r[i]; fi2 = ci2[s.nt + seg] * s.r[i];
        for (j = 0; j < na2; j++) { var ang = 2 * PI * j / na2 * n, C = Math.cos(ang), Sn = Math.sin(ang); Kr[i][2 * j] += tr2 * C - ti2 * Sn; Ki[i][2 * j] += tr2 * Sn + ti2 * C; Kr[i][2 * j + 1] += fr2 * C - fi2 * Sn; Ki[i][2 * j + 1] += fr2 * Sn + fi2 * C; }
      }
    }
    for (i = 0; i < nq; i++) for (j = 0; j < na2; j++) {
      var an = 2 * PI * j / na2, co = Math.cos(an), si = Math.sin(an), wq = s.w[i] * 2 * PI / na2, t1 = Kr[i][2 * j], t2 = Ki[i][2 * j], f1 = Kr[i][2 * j + 1], f2 = Ki[i][2 * j + 1];
      add(s.r[i] * co, s.r[i] * si, s.z[i], [wq * (t1 * s.tr[i] * co - f1 * si), wq * (t1 * s.tr[i] * si + f1 * co), wq * t1 * s.tz[i]], [wq * (t2 * s.tr[i] * co - f2 * si), wq * (t2 * s.tr[i] * si + f2 * co), wq * t2 * s.tz[i]]);
    }
    return out;
  }

  // Gain (ratio) of the right-hand and left-hand circular parts in the direction theta, phi (radians)
  function gain(f, th, ph) {
    var st = Math.sin(th), ct = Math.cos(th), sp = Math.sin(ph), cp = Math.cos(ph), x = st * cp, y = st * sp, Nr = [0, 0, 0], Ni = [0, 0, 0];
    for (var i = 0; i < f.x.length; i++) {
      var p = K * (f.x[i] * x + f.y[i] * y + f.z[i] * ct), c = Math.cos(p), s = Math.sin(p), a = f.jr[i], b = f.ji[i];
      for (var j = 0; j < 3; j++) { Nr[j] += a[j] * c - b[j] * s; Ni[j] += a[j] * s + b[j] * c; }
    }
    var tr = Nr[0] * ct * cp + Nr[1] * ct * sp - Nr[2] * st, ti = Ni[0] * ct * cp + Ni[1] * ct * sp - Ni[2] * st, pr = -Nr[0] * sp + Nr[1] * cp, pi = -Ni[0] * sp + Ni[1] * cp;
    var q = ETA * K * K / (16 * PI) / f.pin;             // 4 pi U / P with U = (k eta / 4 pi)^2 |N|^2 / (2 eta), halved for one polarisation
    return [q * ((tr - pi) * (tr - pi) + (ti + pr) * (ti + pr)), q * ((tr + pi) * (tr + pi) + (ti - pr) * (ti - pr))];
  }

  // Input impedance over an endless plane
  function impedance(P, rad) {
    var M = P.length - 1, Zr = new Float64Array(M * M), Zi = new Float64Array(M * M), Ir = new Float64Array(M), Ii = new Float64Array(M);
    wires(P, rad, 0, Zr, Zi); wires(P, rad, 1, Zr, Zi); Ir[0] = 1; lu(M, Zr, Zi, 1, Ir, Ii);
    var m = Ir[0] * Ir[0] + Ii[0] * Ii[0]; return [Ir[0] / m, -Ii[0] / m];
  }

  // ---------- antenna ----------

  // Circumference in wavelengths where the gain is 0.3 dB below its peak, on the safe side of it. Above the peak the beam falls apart quickly.
  // Fitted to 2700 simulations with this method: 3 to 20 turns, 10 to 16 degrees, wire radius a 0.002 to 0.01 wavelengths
  function circumference(turns, pitch, a) {
    var n = 1 / turns, p = (pitch - 13) / 10, q = Math.log(Math.min(Math.max(a, 0.001), 0.012) / 0.005);
    return 0.9687 + 1.7587 * n - 2.6987 * n * n + 0.253 * p - 0.1579 * p * n - 0.0491 * q + 0.1157 * q * n;
  }

  // Width / height of a strip over a plane in air for this line impedance
  function stripRatio(z0) {
    function line(u) { return u <= 1 ? 60 * Math.log(8 / u + u / 4) : 120 * PI / (u + 1.393 + 0.667 * Math.log(u + 1.444)); }
    var lo = 0.05, hi = 20;
    for (var i = 0; i < 60; i++) { var m = (lo + hi) / 2; if (line(m) > z0) lo = m; else hi = m; }
    return lo;
  }

  // Limits in wavelengths, turns and degrees
  var RANGE = { freq: [0.05, 30], turns: [3, 20], pitch: [10, 16], wire: [0.002, 0.024], plate: [0.5, 1.5], cup: [0, 0.5] };

  // Sizes that suit a frequency
  function usual(f) { var lam = C0 / f; return { wire: Number((0.012 * lam).toPrecision(2)), plate: Number((0.8 * lam).toPrecision(2)) }; }

  // o: { f (GHz), turns, pitch (degrees), hand (0 right, 1 left), wire, plate, cup (mm) }. All sizes but the width of the strip
  function sizes(o) {
    var lam = C0 / o.f, c = circumference(o.turns, o.pitch, o.wire / 2 / lam) * lam, s = c * Math.tan(o.pitch * PI / 180), h = 0.02 * lam, d = {};
    for (var k in o) d[k] = o[k];
    d.lam = lam; d.diameter = c / PI; d.spacing = s; d.start = h; d.height = h + (o.turns - FLAT) * s; d.length = h + FLAT * c + (o.turns - FLAT) * Math.sqrt(c * c + s * s);
    d.sheet = [0.5, 1, 1.5, 2].reduce(function (a, b) { return Math.abs(b - 0.02 * o.plate) < Math.abs(a - 0.02 * o.plate) ? b : a; });       // thickness of the ground plane
    d.hole = o.wire * Math.exp(50 / 59.96);              // with the wire in it a 50 ohm line in air
    return d;
  }

  function wire(d, f) {
    var lam = C0 / f, g = path(d.turns, PI * d.diameter / lam, d.pitch, d.start / lam, d.hand ? -1 : 1), rad = [], i;
    for (i = 0; i < g.P.length - 1; i++) rad.push(i >= 1 && i < 1 + g.strip ? 2 * d.start / lam * Math.exp(-d.z0 / 60) : d.wire / 2 / lam);
    return { P: g.P, rad: rad };
  }
  function input(d, f) { var w = wire(d, f); return impedance(w.P, w.rad); }
  function reflection(z) { var a = z[0] - 50, b = z[0] + 50, c = z[1] * z[1]; return Math.sqrt((a * a + c) / (b * b + c)); }

  // Strip that brings the input closest to 50 ohm. As a wire it has the radius that gives the same line impedance z0
  function match(d) {
    function miss(z) { d.z0 = z; return reflection(input(d, d.f)); }
    var lo = 50, hi = 130, q = (Math.sqrt(5) - 1) / 2, a = hi - q * (hi - lo), b = lo + q * (hi - lo), fa = miss(a), fb = miss(b);
    for (var i = 0; i < 9; i++) {
      if (fa < fb) { hi = b; b = a; fb = fa; a = hi - q * (hi - lo); fa = miss(a); } else { lo = a; a = b; fa = fb; b = lo + q * (hi - lo); fb = miss(b); }
    }
    d.z0 = (lo + hi) / 2; d.strip = [FLAT * PI * d.diameter, 0.89 * stripRatio(d.z0) * d.start];         // length and width; 0.89 from finite elements
    return d;
  }

  function currents(d, f) { var w = wire(d, f), lam = C0 / f; return solve(w.P, w.rad, d.plate / 2 / lam, d.cup / lam); }
  function db(v) { return 10 * Math.log10(Math.max(v, 1e-9)); }

  // Gain on the axis in the wanted polarisation (dBic), axial ratio (dB), S11 (dB) and input impedance (ohm)
  function figures(d, f, s) {
    s = s || currents(d, f);
    var g = gain(s, 0, 0), p = Math.sqrt(g[0]), q = Math.sqrt(g[1]), z = input(d, f);
    return { f: f, gain: db(g[d.hand ? 1 : 0]), axial: 20 * Math.log10((p + q) / Math.max(Math.abs(p - q), 1e-9)), s11: 20 * Math.log10(Math.max(reflection(z), 1e-3)), z: z };
  }

  // Gain in dBic of the wanted and the other polarisation, from -180 to 180 degrees
  function pattern(d, s, phi, step) {
    var out = { x: [], co: [], cross: [] };
    for (var t = -180; t <= 180; t += step) { var g = gain(s, Math.abs(t) * PI / 180, phi + (t < 0 ? PI : 0)); out.x.push(t); out.co.push(db(g[d.hand ? 1 : 0])); out.cross.push(db(g[d.hand ? 0 : 1])); }
    return out;
  }

  // Figures at the design frequency, with the beam width and the largest gain more than 100 degrees from the axis
  function summary(d, s) {
    var out = figures(d, d.f, s), w = 0, back = 0, k, t, g, last, half;
    for (k = 0; k < 8; k++) {
      last = half = null;
      for (t = 0; t <= 180; t += 1.5) {
        g = gain(s, t * PI / 180, k * PI / 4);
        if (t > 99) back = Math.max(back, g[0] + g[1]);
        if (half !== null) continue;
        g = g[d.hand ? 1 : 0]; if (t === 0) var top = g;
        if (g < top / 2) half = t - 1.5 * (top / 2 - g) / (last - g);
        last = g;
      }
      w += half / 4;
    }
    out.beamwidth = w; out.back = db(back) - out.gain; return out;
  }

  // Range around f in which a figure stays above (or below) a level. A missing end, null, lies outside the calculated range
  function band(rows, f, key, level, above) {
    function good(r) { return above ? r[key] >= level : r[key] <= level; }
    function edge(a, b) { return a.f + (b.f - a.f) * (level - a[key]) / (b[key] - a[key]); }
    var i = 0, a, b;
    rows.forEach(function (r, k) { if (Math.abs(r.f - f) < Math.abs(rows[i].f - f)) i = k; });
    if (!good(rows[i])) return null;
    for (a = i; a > 0 && good(rows[a - 1]); a--);
    for (b = i; b < rows.length - 1 && good(rows[b + 1]); b++);
    return [a ? edge(rows[a - 1], rows[a]) : null, b < rows.length - 1 ? edge(rows[b], rows[b + 1]) : null];
  }

  // Works in steps, so that the page stays quick: post({ kind, ... }) for the sizes, the results and the curves. Returns a function that stops it
  function run(o, post) {
    var d = sizes(o), stopped = false, rows = [], order = [], i;
    for (i = 0; i < 19; i += 2) order.push(i);
    for (i = 1; i < 19; i += 2) order.push(i);
    var steps = [function () { match(d); post({ kind: 'sizes', d: d }); }, function () { var s = currents(d, d.f); post({ kind: 'result', d: d, sum: summary(d, s), cut: pattern(d, s, 0, 1) }); }];
    order.forEach(function (k, n) { steps.push(function () { rows[k] = figures(d, Number((d.f * (0.75 + 0.025 * k)).toPrecision(6))); if (n === 9 || n === 18) post({ kind: 'curves', d: d, rows: rows.filter(Boolean), done: n === 18 }); }); });
    (function next() { if (stopped || !steps.length) return; steps.shift()(); setTimeout(next, 0); })();
    return function () { stopped = true; };
  }

  var api = { C0: C0, FLAT: FLAT, RANGE: RANGE, usual: usual, sizes: sizes, match: match, currents: currents, gain: gain, figures: figures, summary: summary, pattern: pattern, input: input, circumference: circumference, band: band, path: path, solve: solve, impedance: impedance, run: run };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else if (typeof document === 'undefined') {                         // in the background thread
    var stop = function () {};
    root.onmessage = function (e) { stop(); stop = run(e.data.o, function (m) { m.id = e.data.id; root.postMessage(m); }); };
  } else root.HelixAntenna = api;
})(typeof self !== 'undefined' ? self : this);
