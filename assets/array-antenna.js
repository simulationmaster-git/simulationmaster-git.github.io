// Flat panel phased array for ARRAY.html: finds the patch, then works out what the panel does when its beam is steered.
// Nothing here touches the page, so every function can be tested on its own. The page runs the slow part of this file in a background thread (worker).
// The Python tool on that page works in the same way. Sizes are in mm and frequencies in GHz. The time factor is e^(jwt).
//
// The patch currents run along x, the rows too. A direction is given by theta, the angle from straight ahead, and phi, counted from x to y (degrees).
//
// Method for the patch: spectral method of moments for an endless panel on a grounded board, with 13 currents on the patch that have the right behaviour
// at its edges. The pin is a thin tube with the same current all along, which spreads into the patch over a round disc, so that all sums converge.
// Surface waves in the board and couplings between all patches are included. The panel: gain of one patch inside the endless panel, times the sum over all patches.
//
// Sources:
//   D. M. Pozar and D. H. Schaubert, "Analysis of an infinite array of rectangular microstrip patches with idealized probe feeds", IEEE Trans. Antennas Propag. 32, 1984.
//   T. T. Taylor, "Design of line-source antennas for narrow beamwidth and low side lobes", IRE Trans. Antennas Propag. 3, 1955, for the amplitudes.
//   The capacitance of the opening in the ground plane was fitted to finite element simulations.
(function (root) {
  'use strict';

  var C0 = 299.792458, ETA = 376.730313668, PI = Math.PI, RAD = PI / 180, SIGMA = 5.8e7;
  var HOLE = 3.35;                                     // opening in the ground plane / pin: a 50 ohm coaxial line with PTFE
  var MODES = 6, TAIL = 40;                            // Floquet waves in every sum, and in the part that is the same for all angles
  var USUAL = [3, 3, 2, 2], MANY = [7, 7, 7, 7];       // number of currents: along x in x and y, along y in x and y

  var BOARDS = {
    'RO4003C': { eps: 3.55, tan: 0.0027, h: [0.203, 0.305, 0.406, 0.508, 0.813, 1.524] },
    'RT/duroid 5880': { eps: 2.2, tan: 0.0009, h: [0.127, 0.254, 0.381, 0.508, 0.787, 1.575, 3.175] },
    'FR-4': { eps: 4.3, tan: 0.02, h: [0.2, 0.4, 0.8, 1.0, 1.6, 2.4, 3.2] }
  };
  var RANGE = { freq: [1, 40], n: [2, 64], step: [0.4, 0.9], eps: [1.5, 10.5], tan: [0, 0.05], h: [0.008, 0.11] };     // step and h in wavelengths, h also divided by the root of eps
  var STEER = 75;                                      // largest steering angle

  // ---------- numbers ----------

  // J_0 ... J_top for x of any sign into out
  function bessel(x, top, out) {
    var v = Math.abs(x), n, k;
    if (v < 0.1) {
      var q = v / 2, f = 1, p = 1;
      for (n = 0; n <= top; n++) { if (n) { f *= n; p *= q; } out[n] = p / f * (1 - q * q / (n + 1) * (1 - q * q / (2 * (n + 2)) * (1 - q * q / (3 * (n + 3))))); }
    } else if (v < 25) {                                // backwards from a high order
      var a = 0, b = 1e-200, s = 0, t;
      for (n = 60; n > 0; n--) { t = 2 * n / v * b - a; a = b; b = t; if (n - 1 <= top) out[n - 1] = b; if (n % 2 && n > 1) s += 2 * b; }
      s += b;
      for (n = 0; n <= top; n++) out[n] /= s;
    } else {                                            // far out: Hankel's series for J_0 and J_1, then upwards
      for (n = 0; n < 2; n++) {
        var m = 4 * n * n, P = 1, Q = 0, w = 1;
        for (k = 1; k < 13; k++) { w *= (m - (2 * k - 1) * (2 * k - 1)) / (k * 8 * v); var g = k % 4 < 2 ? w : -w; if (k % 2) Q += g; else P += g; }
        var c = v - (n / 2 + 0.25) * PI, y = Math.sqrt(2 / (PI * v)) * (P * Math.cos(c) - Q * Math.sin(c));
        if (n <= top) out[n] = y;
      }
      for (n = 1; n < top; n++) out[n + 1] = 2 * n / v * out[n] - out[n - 1];
    }
    if (x < 0) for (n = 1; n <= top; n += 2) out[n] = -out[n];
    return out;
  }

  // Complex numbers as [real, imaginary]
  function mul(a, b) { return [a[0] * b[0] - a[1] * b[1], a[0] * b[1] + a[1] * b[0]]; }
  function div(a, b) { var m = b[0] * b[0] + b[1] * b[1]; return [(a[0] * b[0] + a[1] * b[1]) / m, (a[1] * b[0] - a[0] * b[1]) / m]; }
  function inv(a) { var m = a[0] * a[0] + a[1] * a[1]; return [a[0] / m, -a[1] / m]; }
  function abs2(a) { return a[0] * a[0] + a[1] * a[1]; }
  function exp(re, im) { var e = Math.exp(re); return [e * Math.cos(im), e * Math.sin(im)]; }
  // Square root of a wave number: outgoing or decaying
  function rootOf(re, im) {
    var r = Math.sqrt(re * re + im * im), a = Math.sqrt(Math.max(0, (r + re) / 2)), b = Math.sqrt(Math.max(0, (r - re) / 2));
    if (re > 0) b = Math.abs(im) / (2 * a); else if (b > 0) a = Math.abs(im) / (2 * b);
    return im > 0 ? [-a, -b] : [a, -b];                 // the imaginary part is never above 0
  }
  function cot(a) {                                     // of a complex number with an imaginary part of 0 or below
    var e = exp(2 * a[1], -2 * a[0]), n = [1 + e[0], e[1]], d = [1 - e[0], -e[1]], q = div(n, d);          // e^(-2ja)
    return [-q[1], q[0]];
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

  // ---------- one patch in an endless panel ----------

  // s: { dx, dy, L (side), x (place of the pin), r (its radius), h, eps }. tails: lengths of the sums that are the same for all angles
  function Cell(s, orders, tails) {
    for (var k in s) this[k] = s[k];
    this.disc = this.L / 2 - Math.abs(this.x); this.A = this.dx * this.dy;
    var f = this.f = [], i, j;                         // [direction of the current, m, n, m + n]
    for (i = 0; i < orders[0]; i++) for (j = 0; j < orders[1]; j++) f.push([0, i, j]);
    for (i = 0; i < orders[2]; i++) for (j = 0; j < orders[3]; j++) f.push([1, i, j]);
    this.n = f.length; this.top = Math.max.apply(null, f.map(function (q) { return Math.max(q[1], q[2]); })) + 1;
    if (!s.sums) this.sums = tails.map(function (t) { return this.tail(t); }, this).reduce(function (a, b) { return a.map(function (v, q) { return v.map(function (w, n) { return 2 * b[q][n] - w; }); }); });
  }

  // Real part of the transforms for one wave: along its direction into a, across it into b. The factor j^(m + n) is put in later
  Cell.prototype.shape = function (ja, jb, a, b, cx, cy, u, w) {
    var q = this.L * this.L / 4 * PI * PI;
    for (var i = 0; i < this.n; i++) {
      var f = this.f[i], g = f[0] ? q * ja[f[1]] * (f[2] + 1) * jb[f[2] + 1] / b : q * (f[1] + 1) * ja[f[1] + 1] / a * jb[f[2]];
      u[i] = f[0] ? g * cy : g * cx; w[i] = f[0] ? g * cx : -g * cy;
    }
  };

  // High terms: static form. Returns [E, H, real and imaginary part of the coupling to the pin (two parts), the pin itself (two parts)]
  Cell.prototype.tail = function (t) {
    var n = this.n, E = new Float64Array(n * n), H = new Float64Array(n * n), Cr = new Float64Array(n), Ci = new Float64Array(n), Dr = new Float64Array(n), Di = new Float64Array(n), S = new Float64Array(2), u = new Float64Array(n), w = new Float64Array(n), jy = [], jx = new Float64Array(this.top + 1), z = [0, 0], i, j, p, q, even = this.f.map(function (f) { return (f[2] + f[0]) % 2 === 0; });
    for (q = 0; q <= t; q++) jy.push(bessel(Math.max(2 * PI / this.dy * q, 1e-9) * this.L / 2, this.top, new Float64Array(this.top + 1)));
    for (p = -t; p <= t; p++) {
      var kx = 2 * PI / this.dx * p, a = (Math.abs(kx) < 1e-9 ? 1e-9 : kx) * this.L / 2, er = Math.cos(kx * this.x), ei = Math.sin(kx * this.x);
      bessel(a, this.top, jx);
      for (q = 0; q <= t; q++) {
        if (Math.abs(p) <= MODES && q <= MODES) continue;
        var ky = 2 * PI / this.dy * q, b = Math.max(ky, 1e-9) * this.L / 2, B = Math.sqrt(kx * kx + ky * ky), twice = q ? 2 : 1;
        this.shape(jx, jy[q], a, b, kx / B, ky / B, u, w);
        bessel(B * this.disc, 1, z);
        var T = -2 * z[1] / (B * B * this.disc), W = twice * ETA * B / (1 + this.eps) / this.A, V = twice * ETA / 2 / B / this.A, T2 = -bessel(B * this.r, 0, z)[0] / (B * B * B) * this.eps;
        for (i = 0; i < n; i++) {
          var ui = u[i] * W, wi = w[i] * V;
          for (j = i; j < n; j++) if (even[i] === even[j]) { E[i * n + j] += ui * u[j]; H[i * n + j] += wi * w[j]; }
          if (even[i]) { Cr[i] -= ui * T * ei; Ci[i] += ui * T * er; Dr[i] -= ui * T2 * ei; Di[i] += ui * T2 * er; }        // times j e^(j kx x)
        }
        S[0] += W * T * T; S[1] += 2 * W * T * T2;
      }
    }
    return [E, H, Cr, Ci, Dr, Di, S];
  };

  // Impedance at the pin and power that leaves, for a current of 1. u, v: direction. tan: loss tangent
  Cell.prototype.solve = function (u, v, f, tan) {
    var n = this.n, k = 2 * PI * f / C0, h = this.h, eps = [this.eps, -this.eps * tan], k2 = [eps[0] * k * k, eps[1] * k * k], T = this.sums, i, j, p, q, m = 2 * MODES + 1, Sr = new Float64Array(n * n), Si = new Float64Array(n * n), Gr = new Float64Array(n), Gi = new Float64Array(n), Qr = new Float64Array(n), Qi = new Float64Array(n), own = [0, 0], late = [0, 0], a = new Float64Array(n), b = new Float64Array(n), jx = [], jy = [], ax = [], ay = [], KX = [], KY = [], z = [0, 0], mid = null;
    for (p = 0; p < m; p++) {
      KX.push(k * u + 2 * PI / this.dx * (p - MODES)); KY.push(k * v + 2 * PI / this.dy * (p - MODES));
      ax.push((Math.abs(KX[p]) < 1e-9 ? 1e-9 : KX[p]) * this.L / 2); ay.push((Math.abs(KY[p]) < 1e-9 ? 1e-9 : KY[p]) * this.L / 2);
      jx.push(bessel(ax[p], this.top, new Float64Array(this.top + 1))); jy.push(bessel(ay[p], this.top, new Float64Array(this.top + 1)));
    }
    for (p = 0; p < m; p++) for (q = 0; q < m; q++) {
      var B = Math.sqrt(KX[p] * KX[p] + KY[q] * KY[q]), still = B < 1e-9; if (still) B = 1e-9;
      var b2 = B * B, z0 = rootOf(k * k - b2, 0), z1 = rootOf(k2[0] - b2, k2[1]), z12 = [k2[0] - b2, k2[1]], c = cot([z1[0] * h, z1[1] * h]);
      var y1 = mul([0, -k], div(mul(eps, c), z1)), y0 = div([k, 0], z0), Zm = div([ETA, 0], [y0[0] + y1[0], y0[1] + y1[1]]);
      var x1 = mul([0, -1 / k], mul(z1, c)), Ze = div([ETA, 0], [z0[0] / k + x1[0], z0[1] / k + x1[1]]);
      this.shape(jx[p], jy[q], ax[p], ay[q], still ? 1 : KX[p] / B, still ? 0 : KY[q] / B, a, b);
      var j0 = bessel(B * this.r, 0, z)[0], t = [0, 0], er = Math.cos(KX[p] * this.x), ei = Math.sin(KX[p] * this.x);
      if (!still) { t = div(k2, [B * z12[0], B * z12[1]]); t = [j0 * t[0] - 2 * bessel(B * this.disc, 1, z)[1] / (b2 * this.disc), j0 * t[1]]; }
      var tz = mul(t, Zm), g = mul(tz, [-ei, er]), l = mul(tz, [-ei, -er]);        // times j e and -j e*
      for (i = 0; i < n; i++) {
        var ar = a[i] * Zm[0], ai = a[i] * Zm[1], br = b[i] * Ze[0], bi = b[i] * Ze[1], row = i * n;
        for (j = i; j < n; j++) { Sr[row + j] += ar * a[j] + br * b[j]; Si[row + j] += ai * a[j] + bi * b[j]; }
        Gr[i] += a[i] * g[0]; Gi[i] += a[i] * g[1]; Qr[i] += a[i] * l[0]; Qi[i] += a[i] * l[1];
      }
      var d = mul(tz, t); own[0] += d[0]; own[1] += d[1];
      d = div([j0 * j0 - Math.cos(KY[q] * this.r), 0], [b2 - k2[0], -k2[1]]); late[0] += d[0]; late[1] += d[1];
      if (p === MODES && q === MODES) mid = { a: a.slice(), b: b.slice(), t: mul(t, [-ei, er]), Zm: Zm, Ze: Ze, c: z0[0] / k };
    }
    // the complete matrix: real functions, so j^(m + n) is put in here. Static part: E / (jk) + H jk
    var A = this.A, Mr = new Float64Array(n * n), Mi = new Float64Array(n * n), Ir = new Float64Array(n), Ii = new Float64Array(n), turn = this.f.map(function (f) { return (f[1] + f[2]) % 4; }), JR = [1, 0, -1, 0], JI = [0, 1, 0, -1];
    for (i = 0; i < n; i++) for (j = i; j < n; j++) {
      var re = Sr[i * n + j] / A, im = Si[i * n + j] / A - T[0][i * n + j] / k + T[1][i * n + j] * k, s = (turn[j] - turn[i] + 4) % 4;
      Mr[i * n + j] = re * JR[s] - im * JI[s]; Mi[i * n + j] = re * JI[s] + im * JR[s]; s = (4 - s) % 4;
      Mr[j * n + i] = re * JR[s] - im * JI[s]; Mi[j * n + i] = re * JI[s] + im * JR[s];
    }
    for (i = 0; i < n; i++) {                          // column of the pin, moved to the right-hand side; row of the pin, kept in Q
      var cr = T[2][i] + k * k * T[4][i], ci = T[3][i] + k * k * T[5][i];
      re = Gr[i] / A + ci / k; im = Gi[i] / A - cr / k; s = (4 - turn[i]) % 4;
      Ir[i] = -(re * JR[s] - im * JI[s]); Ii[i] = -(re * JI[s] + im * JR[s]);
      re = Qr[i] / A - ci / k; im = Qi[i] / A - cr / k; s = turn[i];
      Qr[i] = re * JR[s] - im * JI[s]; Qi[i] = re * JI[s] + im * JR[s];
    }
    lu(n, Mr, Mi, 1, Ir, Ii);
    var Z = [own[0] / A, own[1] / A - (T[6][0] + k * k * T[6][1]) / k], o = [0, 0], e = [0, 0];
    for (i = 0; i < n; i++) { Z[0] += Qr[i] * Ir[i] - Qi[i] * Ii[i]; Z[1] += Qr[i] * Ii[i] + Qi[i] * Ir[i]; }
    // pins between two plates without gaps, summed in closed form
    var dy = this.dy, r = this.r, sum = [0, 0];
    for (p = -60; p <= 60; p++) {
      var kx = k * u + 2 * PI / this.dx * p, w = rootOf(k2[0] - kx * kx, k2[1]), G = [-w[1], w[0]], e1 = exp(-G[0] * r, -G[1] * r), s1 = [0, 0];
      for (var way = -1; way < 2; way += 2) {
        var ph = way * k * v * dy, wave = exp(-G[0] * dy, ph - G[1] * dy), e2 = exp(-G[0] * (dy - r), ph - G[1] * (dy - r)), s2 = div([e1[0] + e2[0], e1[1] + e2[1]], [1 - wave[0], -wave[1]]);
        s1[0] += s2[0]; s1[1] += s2[1];
      }
      var s3 = div(s1, [4 * G[0] * this.dx, 4 * G[1] * this.dx]);
      sum[0] += s3[0]; sum[1] += s3[1];
    }
    sum[0] += late[0] / A; sum[1] += late[1] / A;
    Z[0] -= k * ETA * h * sum[1]; Z[1] += k * ETA * h * sum[0];
    // the wave that leaves
    for (i = 0; i < n; i++) { var x = mul([JR[turn[i]], JI[turn[i]]], [Ir[i], Ii[i]]); o[0] += mid.a[i] * x[0]; o[1] += mid.a[i] * x[1]; e[0] += mid.b[i] * x[0]; e[1] += mid.b[i] * x[1]; }
    o[0] += mid.t[0]; o[1] += mid.t[1];
    return { z: Z, out: mid.c > 1e-9 ? 0.5 / A * (abs2(mul(mid.Zm, o)) / mid.c + abs2(mul(mid.Ze, e)) * mid.c) / ETA : 0 };
  };

  // ---------- the patch ----------

  function usualBoard(f, name) { var s = (BOARDS[name] || BOARDS.RO4003C).h, top = s[0]; s.forEach(function (v) { if (v <= 0.052 * C0 / f) top = v; }); return top; }
  function usualPin(f) { return Math.min(1.3, Math.max(0.2, Math.floor(0.2 * C0 / f + 0.5) / 10)); }
  // Loss tangent with the loss in the copper: skin depth over the height of the board
  function lossOf(e, f) { return e.tan + 1e3 / (e.h * Math.sqrt(PI * f * 1e9 * 4e-7 * PI * SIGMA)); }

  function reflect(e, z, f) {
    var y = inv([z[0], z[1] + e.extra]), b = 2 * PI * f * 1e-3 * e.shunt;
    return div([1 - 50 * y[0], -50 * (y[1] + b)], [1 + 50 * y[0], 50 * (y[1] + b)]);
  }
  function cellOf(e, L, x, orders, tails) { return new Cell({ dx: e.step, dy: e.step, L: L, x: x, r: e.pin / 2, h: e.h, eps: e.eps, sums: null }, orders, tails); }

  // What more currents on the patch add to the impedance (ohm): a reactance that hardly changes with angle and frequency
  function rest(e, L, x) { return cellOf(e, L, x, MANY, [TAIL]).solve(0, 0, e.f, 0).z[1] - cellOf(e, L, x, USUAL, [TAIL]).solve(0, 0, e.f, 0).z[1]; }

  // Side of the patch and place of the pin with the least reflection straight ahead
  function search(e, L, x, steps) {
    var L0 = L, top = 0.94 * e.step, tan = lossOf(e, e.f), lam = 1e-3, d = 2e-3 * L0;
    function miss(q) { return reflect(e, cellOf(e, q[0], q[1], USUAL, [TAIL, 2 * TAIL]).solve(0, 0, e.f, tan).z, e.f); }
    function inside(q) { var a = Math.min(Math.max(q[0], 0.7 * L0), 1.2 * L0, top); return [a, Math.min(Math.max(q[1], 0.06 * a, e.pin / 2), 0.42 * a)]; }
    var q = inside([L, x]), r = miss(q);
    for (var i = 0; i < steps && abs2(r) >= 1e-6; i++) {
      var a = miss([q[0] + d, q[1]]), b = miss([q[0], q[1] + d]), J = [[(a[0] - r[0]) / d, (b[0] - r[0]) / d], [(a[1] - r[1]) / d, (b[1] - r[1]) / d]];
      var A = J[0][0] * J[0][0] + J[1][0] * J[1][0], B = J[0][0] * J[0][1] + J[1][0] * J[1][1], D = J[0][1] * J[0][1] + J[1][1] * J[1][1], g = -(J[0][0] * r[0] + J[1][0] * r[1]), h = -(J[0][1] * r[0] + J[1][1] * r[1]), better = false;
      for (var t = 0; t < 6 && !better; t++) {
        var a1 = A * (1 + lam), d1 = D * (1 + lam), det = a1 * d1 - B * B, s = [(g * d1 - B * h) / det, (a1 * h - B * g) / det], k = Math.min(1, 0.06 * L0 / Math.max(Math.abs(s[0]), Math.abs(s[1]), 1e-12)), p = inside([q[0] + s[0] * k, q[1] + s[1] * k]), m = miss(p);
        if (abs2(m) < abs2(r)) { q = p; r = m; lam = Math.max(lam / 10, 1e-6); better = true; } else lam = Math.min(lam * 10, 1e6);
      }
      if (!better) break;
    }
    return q;
  }

  // o: { f, step, eps, tan, h }. The patch that is matched to 50 ohm straight ahead. post is called between the parts of the work
  function patch(o) {
    var e = { f: o.f, step: o.step, eps: o.eps, tan: o.tan, h: o.h, pin: usualPin(o.f), extra: 0 }, lam = C0 / o.f, L = 0.4 * lam / Math.sqrt(o.eps), i;
    e.shunt = 8.8541878e-3 * e.eps * Math.max(0, 1.45 * e.h - 1.525 * e.pin);              // pF, at the opening in the ground plane
    for (i = 0; i < 20; i++) {                         // a single patch, as a line that is open at both ends
      var w = L / e.h, ee = (e.eps + 1) / 2 + (e.eps - 1) / 2 / Math.sqrt(1 + 12 / w);
      L = lam / 2 / Math.sqrt(ee) - 0.824 * e.h * (ee + 0.3) * (w + 0.264) / ((ee - 0.258) * (w + 0.8));
    }
    var q = search(e, L, 0.25 * L, 3); e.extra = rest(e, q[0], q[1]); q = search(e, q[0], q[1], 12); e.extra = rest(e, q[0], q[1]); q = search(e, q[0], q[1], 12);
    e.side = q[0]; e.feed = q[1]; e.hole = HOLE * e.pin; e.sums = cellOf(e, q[0], q[1], USUAL, [TAIL, 2 * TAIL]).sums;
    return e;
  }

  // Reflection at the pin with all patches fed for a direction, and the gain of one patch there with the others on 50 ohm (ratio)
  function port(e, theta, phi, f) {
    f = f || e.f;
    if (!e.cell) Object.defineProperty(e, 'cell', { value: new Cell({ dx: e.step, dy: e.step, L: e.side, x: e.feed, r: e.pin / 2, h: e.h, eps: e.eps, sums: e.sums }, USUAL) });        // not sent to the other thread
    var t = theta * RAD, p = phi * RAD, s = e.cell.solve(Math.sin(t) * Math.cos(p), Math.sin(t) * Math.sin(p), f, lossOf(e, f)), g = reflect(e, s.z, f), i = ((1 + g[0]) * (1 + g[0]) + g[1] * g[1]) / abs2([s.z[0], s.z[1] + e.extra]);
    return { g: g, gain: 4 * PI * e.step * e.step * Math.cos(t) * (f / C0) * (f / C0) * s.out * i * 100 };           // power that can be had from a wave of 1 V in 50 ohm: 1/100 W
  }

  // Gain of one patch: 19 angles from 0 to 90 degrees, 7 directions from 0 to 90 degrees. The other quarters are the same
  function table(e) { var out = []; for (var i = 0; i < 19; i++) { out.push([]); for (var j = 0; j < 7; j++) out[i].push(i < 18 ? port(e, 5 * i, 15 * j).gain : 0); } return out; }

  // ---------- the panel ----------

  // Amplitudes for side lobes of so many dB, the largest is 1
  function taylor(n, side) {
    var a = [], i, k, m;
    for (i = 0; i < n; i++) a.push(1);
    if (!side || n < 3) return a;
    var A = Math.acosh(Math.pow(10, side / 20)) / PI, M = Math.ceil(2 * A * A + 0.5) + 1, s = M * M / (A * A + (M - 0.5) * (M - 0.5));
    for (m = 1; m < M; m++) {
      var u = 1, v = 1;
      for (k = 1; k < M; k++) { u *= 1 - m * m / (s * (A * A + (k - 0.5) * (k - 0.5))); if (k !== m) v *= 1 - m * m / (k * k); }
      for (i = 0; i < n; i++) a[i] += (m % 2 ? 1 : -1) * u / v * Math.cos(m * PI * (2 * i - n + 1) / n);
    }
    var top = Math.max.apply(null, a);
    return a.map(function (q) { return q / top; });
  }

  function direction(theta, phi) { var t = theta * RAD, p = phi * RAD; return [Math.sin(t) * Math.cos(p), Math.sin(t) * Math.sin(p)]; }

  // The panel with its beam. d: { f, nx, ny, step, side (dB), bits, grid (table of the patch), e (patch), noise, power, sky }
  function panel(d, theta, phi) {
    var p = { d: d, lam: C0 / d.f, theta: theta, phi: phi, x: [], y: [], ax: taylor(d.nx, d.side), ay: taylor(d.ny, d.side), re: [], im: [], phase: [] }, i, j, dir = direction(theta, phi), k = 360 / p.lam, s = d.bits ? 360 / Math.pow(2, d.bits) : 0, sum = 0, sq = 0;
    for (i = 0; i < d.nx; i++) p.x.push((i - (d.nx - 1) / 2) * d.step);
    for (j = 0; j < d.ny; j++) p.y.push((j - (d.ny - 1) / 2) * d.step);
    for (i = 0; i < d.nx; i++) {
      p.re.push([]); p.im.push([]); p.phase.push([]);
      for (j = 0; j < d.ny; j++) {
        var q = -k * (dir[0] * p.x[i] + dir[1] * p.y[j]), a = p.ax[i] * p.ay[j];
        if (s) q = Math.floor(q / s + 0.5) * s;
        q -= 360 * Math.floor(q / 360);
        p.phase[i].push(q); p.re[i].push(a * Math.cos(q * RAD)); p.im[i].push(a * Math.sin(q * RAD)); sum += a; sq += a * a;
      }
    }
    p.sum = sum; p.sq = sq;
    return p;
  }

  // Gain of one patch in the panel, between the points of the table
  function patchGain(g, theta, phi) {
    var t = Math.min(Math.max(theta / 5, 0), 18), q = phi + 90, p = Math.abs(q - 180 * Math.floor(q / 180) - 90) / 15, i = Math.min(Math.floor(t), 17), j = Math.min(Math.floor(p), 5), a = t - i, b = p - j;
    return (1 - a) * ((1 - b) * g[i][j] + b * g[i][j + 1]) + a * ((1 - b) * g[i + 1][j] + b * g[i + 1][j + 1]);
  }

  // Gain (ratio) in a direction given by its parts along x and y
  function gain(p, u, v) {
    var r = Math.sqrt(u * u + v * v), k = 2 * PI / p.lam, Fr = 0, Fi = 0, i, j;
    if (r >= 1) return 0;
    var cy = p.y.map(function (y) { return Math.cos(k * v * y); }), sy = p.y.map(function (y) { return Math.sin(k * v * y); });
    for (i = 0; i < p.x.length; i++) {
      var c = Math.cos(k * u * p.x[i]), s = Math.sin(k * u * p.x[i]), a = 0, b = 0, re = p.re[i], im = p.im[i];
      for (j = 0; j < cy.length; j++) { a += re[j] * cy[j] - im[j] * sy[j]; b += re[j] * sy[j] + im[j] * cy[j]; }
      Fr += a * c - b * s; Fi += a * s + b * c;
    }
    return patchGain(p.d.grid, Math.asin(r) / RAD, Math.atan2(v, u) / RAD) * (Fr * Fr + Fi * Fi) / p.sq;
  }

  // Gain on a line over the sky through the beam: in the plane in which it is steered (angle from straight ahead), or across it (angle from the beam)
  function cut(p, angle, across) {
    var a = angle * RAD, t = p.theta * RAD, q = p.phi * RAD;
    if (!across) return Math.abs(angle) < 90 ? gain(p, Math.sin(a) * Math.cos(q), Math.sin(a) * Math.sin(q)) : 0;
    return Math.cos(a) * Math.cos(t) > 0 ? gain(p, Math.cos(a) * Math.sin(t) * Math.cos(q) - Math.sin(a) * Math.sin(q), Math.cos(a) * Math.sin(t) * Math.sin(q) + Math.sin(a) * Math.cos(q)) : 0;
  }

  // Width 3 dB below the beam (degrees), null if it does not fall that far before the horizon
  function beamWidth(p, across) {
    var s = across ? 0 : p.theta, top = cut(p, s, across), out = 0, h = 0.02 * p.lam / (p.d.step * Math.max(p.d.nx, p.d.ny)) / RAD;
    for (var d = 1; d >= -1; d -= 2) {
      var a = 0, last = top;
      for (;;) {
        a += h; var g = cut(p, s + d * a, across);
        if (Math.abs(s + d * a) >= 90) return null;
        if (g < top / 2) { out += a - h * (top / 2 - g) / (last - g); break; }
        last = g;
      }
    }
    return out;
  }

  // Gain over the whole sky: n x n points of u (rows) and v from -1 to 1
  function skyMap(p, n) {
    var k = 2 * PI / p.lam, nx = p.x.length, ny = p.y.length, Gr = new Float64Array(nx * n), Gi = new Float64Array(nx * n), out = new Float64Array(n * n), i, j, q, c, s;
    for (q = 0; q < n; q++) {
      var v = -1 + 2 * q / (n - 1), cs = p.y.map(function (y) { return [Math.cos(k * v * y), Math.sin(k * v * y)]; });
      for (i = 0; i < nx; i++) { var a = 0, b = 0, re = p.re[i], im = p.im[i]; for (j = 0; j < ny; j++) { a += re[j] * cs[j][0] - im[j] * cs[j][1]; b += re[j] * cs[j][1] + im[j] * cs[j][0]; } Gr[i * n + q] = a; Gi[i * n + q] = b; }
    }
    var Fr = new Float64Array(n), Fi = new Float64Array(n);
    for (var m = 0; m < n; m++) {
      var u = -1 + 2 * m / (n - 1);
      Fr.fill(0); Fi.fill(0);
      for (i = 0; i < nx; i++) { c = Math.cos(k * u * p.x[i]); s = Math.sin(k * u * p.x[i]); for (q = 0; q < n; q++) { Fr[q] += c * Gr[i * n + q] - s * Gi[i * n + q]; Fi[q] += c * Gi[i * n + q] + s * Gr[i * n + q]; } }
      for (q = 0; q < n; q++) { var w = -1 + 2 * q / (n - 1), r = Math.sqrt(u * u + w * w); if (r < 1) out[m * n + q] = patchGain(p.d.grid, Math.asin(r) / RAD, Math.atan2(w, u) / RAD) * (Fr[q] * Fr[q] + Fi[q] * Fi[q]) / p.sq; }
    }
    return out;
  }

  // Points of the map in each direction: enough to see the narrow lobes of a large panel
  function points(d) { return Math.max(d.nx, d.ny) > 24 ? 361 : 181; }

  // Strongest lobe besides the beam: { db: below it, theta, phi }, or null. G: result of skyMap
  function sideLobe(p, G, n) {
    var dir = direction(p.theta, p.phi), i = Math.round((dir[0] + 1) / 2 * (n - 1)), j = Math.round((dir[1] + 1) / 2 * (n - 1)), a, b, seen = new Uint8Array(n * n), todo, best = -1, k;
    for (;;) {                                         // to the top of the beam, then downhill on all sides
      var t = i * n + j;
      for (a = Math.max(0, i - 1); a <= Math.min(n - 1, i + 1); a++) for (b = Math.max(0, j - 1); b <= Math.min(n - 1, j + 1); b++) if (G[a * n + b] > G[t]) t = a * n + b;
      if (t === i * n + j) break;
      i = Math.floor(t / n); j = t % n;
    }
    var s = i * n + j; seen[s] = 1; todo = [s];
    while (todo.length) {
      k = todo.pop(); a = Math.floor(k / n); b = k % n;
      [[a + 1, b], [a - 1, b], [a, b + 1], [a, b - 1]].forEach(function (q) { var m = q[0] * n + q[1]; if (q[0] >= 0 && q[0] < n && q[1] >= 0 && q[1] < n && !seen[m] && G[m] <= G[k]) { seen[m] = 1; todo.push(m); } });
    }
    for (k = 0; k < n * n; k++) if (!seen[k] && (best < 0 || G[k] > G[best])) best = k;
    if (best < 0 || G[best] <= 1e-6 * G[s]) return null;
    a = 2 * Math.floor(best / n) / (n - 1) - 1; b = 2 * (best % n) / (n - 1) - 1;
    return { db: 10 * Math.log10(G[s] / G[best]), theta: Math.asin(Math.min(1, Math.sqrt(a * a + b * b))) / RAD, phi: Math.atan2(b, a) / RAD };
  }

  // Largest steering angle in a direction without a second main beam (degrees)
  function grating(d, phi) {
    var q = C0 / d.f / d.step;
    for (var t = 0; t <= 90; t += 0.5) {
      var c = direction(t, phi);
      for (var m = -1; m <= 1; m++) for (var n = -1; n <= 1; n++) if ((m || n) && Math.hypot(c[0] - m * q, c[1] - n * q) < 1) return Math.max(0, t - 0.5);
    }
    return 90;
  }

  function db(v) { return 10 * Math.log10(Math.max(v, 1e-12)); }
  function s11(g) { return 20 * Math.log10(Math.max(Math.sqrt(abs2(g)), 1e-3)); }

  // Figures of the panel for its beam. G: result of skyMap with n x n points
  function summary(p, G, n) {
    var d = p.d, dir = direction(p.theta, p.phi), top = gain(p, dir[0], dir[1]), q = port(d.e, p.theta, p.phi), e = d.e.eff, T = e * d.sky + (1 - e) * 290 + 290 * (Math.pow(10, d.noise / 10) - 1), k = 360 / p.lam * d.step;
    return { gain: db(top), ahead: db(d.grid[0][0] * p.sum * p.sum / p.sq), width: beamWidth(p, false), across: beamWidth(p, true), side: sideLobe(p, G, n), s11: s11(q.g), grating: grating(d, p.phi), gt: db(top) - db(T), eirp: d.power - 30 + db(top * p.sq), dish: p.lam / PI * Math.sqrt(top / 0.65), stepX: -k * dir[0], stepY: -k * dir[1] };
  }

  // Power that leaves, over the power that the patches accept
  function efficiency(e) { var q = port(e, 0, 0), l = C0 / e.f; return q.gain / (4 * PI * e.step * e.step / l / l * (1 - abs2(q.g))); }

  // For steering angles from 0 to 75 degrees: gain relative to straight ahead (dB) and S11 (dB) of a patch, along the rows and across them
  function scan(e) {
    var out = [], g0 = port(e, 0, 0).gain;
    for (var t = 0; t <= STEER; t += 2.5) { var a = port(e, t, 0), b = port(e, t, 90); out.push({ theta: t, along: db(a.gain / g0), across: db(b.gain / g0), s11: [s11(a.g), s11(b.g)] }); }
    return out;
  }
  // S11 of a patch straight ahead from 10% below to 10% above the design frequency
  function sweep(e) { var out = []; for (var i = -10; i <= 10; i++) { var f = e.f * (1 + 0.01 * i); out.push({ f: f, s11: s11(port(e, 0, 0, f).g) }); } return out; }

  // Range around f in which S11 stays below a level. A missing end, null, lies outside the calculated range
  function band(rows, f, level) {
    function edge(a, b) { return a.f + (b.f - a.f) * (level - a.s11) / (b.s11 - a.s11); }
    var i = 0, a, b;
    rows.forEach(function (r, k) { if (Math.abs(r.f - f) < Math.abs(rows[i].f - f)) i = k; });
    if (rows[i].s11 > level) return null;
    for (a = i; a > 0 && rows[a - 1].s11 <= level; a--);
    for (b = i; b < rows.length - 1 && rows[b + 1].s11 <= level; b++);
    return [a ? edge(rows[a - 1], rows[a]) : null, b < rows.length - 1 ? edge(rows[b], rows[b + 1]) : null];
  }

  // The slow part: the patch and what it does at all angles
  function work(o) { var e = patch(o), out = { e: e, grid: table(e), scan: scan(e), sweep: sweep(e) }; e.eff = efficiency(e); return out; }

  var api = { C0: C0, HOLE: HOLE, BOARDS: BOARDS, RANGE: RANGE, STEER: STEER, bessel: bessel, usualBoard: usualBoard, patch: patch, port: port, table: table, taylor: taylor, direction: direction, panel: panel, patchGain: patchGain, gain: gain, cut: cut, beamWidth: beamWidth, skyMap: skyMap, points: points, sideLobe: sideLobe, grating: grating, summary: summary, scan: scan, sweep: sweep, band: band, work: work, db: db };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else if (typeof document === 'undefined') root.onmessage = function (m) { root.postMessage({ id: m.data.id, result: work(m.data.o) }); };             // in the background thread
  else root.ArrayAntenna = api;
})(typeof self !== 'undefined' ? self : this);
