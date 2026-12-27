// Frequency selective surfaces for FSS.html: finds the sizes for a band, then works out what passes and what is reflected, at all angles.
// Nothing here touches the page, so every function can be tested on its own. The page runs this file in a background thread (worker).
// The Python tool on that page works in the same way. Sizes are in mm and frequencies in GHz. The time factor is e^(jwt).
//
// The wave comes from the front, tilted towards the rows of the pattern (x). TE: electric field parallel to the surface, TM: magnetic field parallel to it.
//
// Method: spectral method of moments (Galerkin) for one cell of an endless surface. The current on a metal piece, or the field in a hole, is made of functions that
// have the right behaviour at the edges. The waves far beyond the visible range are summed once for every surface. The pattern is its own mirror image, which splits
// TE from TM and most shapes once more. Two layers are solved as two halves with a magnetic and an electric wall in the middle.
//
// Sources:
//   R. Mittra, C. H. Chan and T. Cwik, "Techniques for analyzing frequency selective surfaces - a review", Proc. IEEE 76, 1988, for the method.
//   B. A. Munk, "Frequency Selective Surfaces: Theory and Design", Wiley, 2000, for the shapes and for what to expect of them.
(function (root) {
  'use strict';

  var C0 = 299.792458, PI = Math.PI, RAD = PI / 180, ROOT3 = Math.sqrt(3);
  var MODES = 8, NODES = 9;                            // waves in every direction for every frequency and angle, frequencies that are worked out in full for a curve
  var WIDTH = 0.08, CLOSE = 0.1;                       // without sizes: strip width / size, gap between neighbours / their distance
  var START = { loop: 0.37, ring: 0.43, cross: 0.57, jerusalem: 0.375, tripole: 0.46, patch: 0.6, disc: 0.6 };       // first guess of the distance in wavelengths of the board
  var GAP = 0.02, THIN = 0.02, THICK = 0.25;           // limits: gap and strip width / distance, strip width / size
  var STEER = 75;                                      // largest angle
  var SHAPES = { loop: 'Square loop', ring: 'Ring', cross: 'Cross', jerusalem: 'Jerusalem cross', tripole: 'Tripole', patch: 'Square', disc: 'Round' };
  var STRIPS = { loop: true, ring: true, cross: true, jerusalem: true, tripole: true };                    // shapes with a strip width
  var BOARDS = { 'RO4003C': [3.55, 0.0027], 'RO4350B': [3.66, 0.0037], 'RT/duroid 5880': [2.2, 0.0009], 'RO3003': [3, 0.001], 'Polyimide film': [3.4, 0.005], 'FR-4': [4.3, 0.02] };

  // ---------- numbers ----------

  // J_0 ... J_top for x of any sign into out
  function bessel(x, top, out) {
    var v = Math.abs(x), n, k;
    if (v < 0.1) {
      var q = v / 2, f = 1, p = 1;
      for (n = 0; n <= top; n++) { if (n) { f *= n; p *= q; } out[n] = p / f * (1 - q * q / (n + 1) * (1 - q * q / (2 * (n + 2)) * (1 - q * q / (3 * (n + 3))))); }
    } else if (v < 25) {                                // backwards from a high order
      var a = 0, b = 1e-200, s = 0, t;
      for (n = 26 + Math.ceil(v); n > 0; n--) { t = 2 * n / v * b - a; a = b; b = t; if (n - 1 <= top) out[n - 1] = b; if (n % 2 && n > 1) s += 2 * b; }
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

  // Spherical Bessel functions j_0 ... j_top for x >= 0 into out
  function spherical(x, top, out) {
    var v = Math.max(x, 1e-9), j0 = Math.sin(v) / v, j1 = v < 0.05 ? v / 3 * (1 - v * v / 10) : j0 / v - Math.cos(v) / v, n;
    if (x < top + 2) {                                  // backwards, set right with j_0 or j_1
      var a = 0, b = 1e-150, t;
      for (n = top + 24; n > 0; n--) {
        t = (2 * n + 1) / v * b - a; a = b; b = t;
        if (n - 1 <= top) out[n - 1] = b;
        if (Math.abs(b) > 1e100) { a *= 1e-100; b *= 1e-100; for (t = n - 1; t <= top; t++) out[t] *= 1e-100; }
      }
      var s = Math.abs(j0) > Math.abs(j1) ? j0 / out[0] : j1 / out[1];
      for (n = 0; n <= top; n++) out[n] *= s;
    } else {
      out[0] = j0; out[1] = j1;
      for (n = 1; n < top; n++) out[n + 1] = (2 * n + 1) / v * out[n] - out[n - 1];
    }
    return out;
  }

  // Complex numbers as [real, imaginary]
  function mul(a, b) { return [a[0] * b[0] - a[1] * b[1], a[0] * b[1] + a[1] * b[0]]; }
  function div(a, b) { var m = b[0] * b[0] + b[1] * b[1]; return [(a[0] * b[0] + a[1] * b[1]) / m, (a[1] * b[0] - a[0] * b[1]) / m]; }
  function add(a, b) { return [a[0] + b[0], a[1] + b[1]]; }
  function sub(a, b) { return [a[0] - b[0], a[1] - b[1]]; }
  function abs(a) { return Math.sqrt(a[0] * a[0] + a[1] * a[1]); }
  function decibel(v) { return 20 * Math.log(Math.max(v, 1e-6)) / Math.LN10; }
  // Square root of a wave number: outgoing or decaying
  function rootOf(re, im) {
    if (im === 0) return re >= 0 ? [Math.sqrt(re), 0] : [0, -Math.sqrt(-re)];
    var r = Math.sqrt(re * re + im * im), a = Math.sqrt(Math.max(0, (r + re) / 2)), b = Math.sqrt(Math.max(0, (r - re) / 2));
    if (re > 0) b = Math.abs(im) / (2 * a); else if (b > 0) a = Math.abs(im) / (2 * b);
    return im > 0 ? [-a, -b] : [a, -b];                 // the imaginary part is never above 0
  }

  // Solves A x = b in place: n unknowns, one right side
  function lu(n, Ar, Ai, Br, Bi) {
    var i, j, k, p, t;
    for (k = 0; k < n; k++) {
      var best = -1;
      for (i = k; i < n; i++) { t = Ar[i * n + k] * Ar[i * n + k] + Ai[i * n + k] * Ai[i * n + k]; if (t > best) { best = t; p = i; } }
      if (p !== k) {
        for (j = k; j < n; j++) { t = Ar[k * n + j]; Ar[k * n + j] = Ar[p * n + j]; Ar[p * n + j] = t; t = Ai[k * n + j]; Ai[k * n + j] = Ai[p * n + j]; Ai[p * n + j] = t; }
        t = Br[k]; Br[k] = Br[p]; Br[p] = t; t = Bi[k]; Bi[k] = Bi[p]; Bi[p] = t;
      }
      var dr = Ar[k * n + k] / best, di = -Ai[k * n + k] / best;
      for (i = k + 1; i < n; i++) {
        var a = i * n, b = k * n, xr = Ar[a + k], xi = Ai[a + k], fr = xr * dr - xi * di, fi = xr * di + xi * dr;
        if (fr === 0 && fi === 0) continue;
        for (j = k + 1; j < n; j++) { var ur = Ar[b + j], ui = Ai[b + j]; Ar[a + j] -= fr * ur - fi * ui; Ai[a + j] -= fr * ui + fi * ur; }
        Br[i] -= fr * Br[k] - fi * Bi[k]; Bi[i] -= fr * Bi[k] + fi * Br[k];
      }
    }
    for (k = n - 1; k >= 0; k--) {
      var q = Ar[k * n + k], r = Ai[k * n + k], m = q * q + r * r, cr = (Br[k] * q + Bi[k] * r) / m, ci = (Bi[k] * q - Br[k] * r) / m;
      Br[k] = cr; Bi[k] = ci;
      for (i = 0; i < k; i++) { var er = Ar[i * n + k], ei = Ai[i * n + k]; Br[i] -= er * cr - ei * ci; Bi[i] -= er * ci + ei * cr; }
    }
  }

  // ---------- functions for the current on a metal piece ----------
  // Each part has a number of functions (count) and fill(n, W, R, at): their transforms for n waves W = { x, y, c, s } (wave number and its direction) into the rows of R
  // from number at on. R[0], R[1]: along the direction of the wave, real and imaginary part. R[2], R[3]: across it

  function put(R, row, q, re, im, m, e) { R[0][row][q] = re * m; R[1][row][q] = im * m; R[2][row][q] = re * e; R[3][row][q] = im * e; }

  // Straight strip. Along it, the current is a chain of triangles between the nodes, with T_n(s) / sqrt(1 - s^2) from edge to edge. Across it, it is constant from node to
  // node, with sqrt(1 - s^2) U_n(s) from edge to edge. Strips may lie on top of each other, as in the corners of a loop
  function Strip(x, y, angle, w, nodes) { this.x = x; this.y = y; this.c = Math.cos(angle * RAD); this.s = Math.sin(angle * RAD); this.w = w; this.nodes = nodes; this.count = 4 * nodes.length - 6; }
  Strip.prototype.fill = function (n, W, R, at) {
    var N = this.nodes, m = N.length, c = this.c, s = this.s, J = new Float64Array(4), er = new Float64Array(m), ei = new Float64Array(m), i, q;
    for (q = 0; q < n; q++) {
      var u = W.x[q] * c + W.y[q] * s, v = W.y[q] * c - W.x[q] * s, z = (Math.abs(v) < 1e-9 ? 1e-9 : v) * this.w / 2, o = W.x[q] * this.x + W.y[q] * this.y, pr = Math.cos(o), pi = Math.sin(o), a = W.c[q] * c + W.s[q] * s, b = W.c[q] * s - W.s[q] * c, row = at, hr, hi;
      bessel(z, 3, J);
      for (i = 0; i < m; i++) { o = u * N[i]; er[i] = Math.cos(o); ei[i] = Math.sin(o); }
      for (i = 0; i < m - 2; i++) {
        var A = N[i], B = N[i + 1], C = N[i + 2];
        if (Math.abs(u) * (C - A) < 0.08) {
          var m1 = (A + B + C) / 3, m2 = (A * A + B * B + C * C + A * B + B * C + C * A) / 6, m3 = (A * A * A + B * B * B + C * C * C + A * A * (B + C) + B * B * (A + C) + C * C * (A + B) + A * B * C) / 10;
          hr = (C - A) / 2 * (1 - u * u * m2 / 2); hi = (C - A) / 2 * (u * m1 - u * u * u * m3 / 6);
        } else {
          var p = 1 / (B - A), g = 1 / (C - B), k = -1 / (u * u);
          hr = k * (p * er[i] - (p + g) * er[i + 1] + g * er[i + 2]); hi = k * (p * ei[i] - (p + g) * ei[i + 1] + g * ei[i + 2]);
        }
        var fr = hr * pr - hi * pi, fi = hr * pi + hi * pr;
        put(R, row++, q, fr * J[0], fi * J[0], a, b); put(R, row++, q, -fi * J[1], fr * J[1], a, b);
      }
      for (i = 0; i < m - 1; i++) {
        var d = N[i + 1] - N[i], h = u * d / 2;
        if (Math.abs(h) < 1e-3) { o = u * (N[i] + N[i + 1]) / 2; k = d * (1 - h * h / 6); hr = k * Math.cos(o); hi = k * Math.sin(o); } else { hr = (ei[i + 1] - ei[i]) / u; hi = (er[i] - er[i + 1]) / u; }
        fr = (hr * pr - hi * pi) / z; fi = (hr * pi + hi * pr) / z;
        put(R, row++, q, fr * J[1], fi * J[1], -b, a); put(R, row++, q, -fi * 2 * J[2], fr * 2 * J[2], -b, a);
      }
    }
  };

  // Powers of j: [real, imaginary]
  var TURN = [[1, 0], [0, 1], [-1, 0], [0, -1]];

  // Square piece of side d: polynomials in both directions with the right behaviour at the edges
  function Plate(d) { this.d = d; this.count = 40; }
  Plate.prototype.fill = function (n, W, R, at) {
    var ja = new Float64Array(6), jb = new Float64Array(6);
    for (var q = 0; q < n; q++) {
      var a = (Math.abs(W.x[q]) < 1e-9 ? 1e-9 : W.x[q]) * this.d / 2, b = (Math.abs(W.y[q]) < 1e-9 ? 1e-9 : W.y[q]) * this.d / 2, row = at;
      bessel(a, 5, ja); bessel(b, 5, jb);
      for (var m = 0; m < 4; m++) for (var i = 0; i < 5; i++) {
        var t = TURN[(m + i) % 4], x = (m + 1) * ja[m + 1] / a * jb[i], y = (m + 1) * jb[m + 1] / b * ja[i];
        put(R, row++, q, x * t[0], x * t[1], W.c[q], -W.s[q]); put(R, row++, q, y * t[0], y * t[1], W.s[q], W.c[q]);
      }
    }
  };

  // Round piece of diameter d: closed current loops that are strongest at the edge, and smooth currents that end at the edge
  function Disc(d) { this.a = d / 2; this.count = 29; }
  Disc.prototype.fill = function (n, W, R, at) {
    var j = new Float64Array(6);
    for (var q = 0; q < n; q++) {
      var x = Math.max(Math.sqrt(W.x[q] * W.x[q] + W.y[q] * W.y[q]) * this.a, 1e-9), al = Math.atan2(W.s[q], W.c[q]), row = at;
      spherical(x, 5, j);
      for (var m = 0; m < 5; m++) for (var k = 0; k < (m ? 2 : 1); k++) {
        var g = k ? Math.sin(m * al) : Math.cos(m * al), t = TURN[(m + 3) % 4], v = j[m + 1] * g;
        put(R, row++, q, v * t[0], v * t[1], 0, 1);
        for (var i = 0; i <= Math.floor((3 - m) / 2); i++) {
          v = (2 * i + 1) * j[m + i + 1] / Math.pow(x, i + 1) * g; t = TURN[m];
          put(R, row++, q, v * t[0], v * t[1], W.c[q], -W.s[q]); put(R, row++, q, v * t[0], v * t[1], W.s[q], W.c[q]);
        }
      }
    }
  };

  // Ring of outer diameter d and strip width w: waves around it, with the same behaviour from edge to edge as on a straight strip
  function Ring(d, w) { this.r = (d - w) / 2; this.w = w; this.count = 44; this.known = {}; }
  // Integrals across the strip for one wave number: [order around][around even, around odd, across even, across odd] of J_n' and of n J_n / (k r)
  Ring.prototype.radial = function (k) {
    var name = Math.round(k * 1e9), old = this.known[name];
    if (old) return old;
    var q = Math.ceil(k * this.w / 4) + 10, D = new Float64Array(24), Q = new Float64Array(24), J = new Float64Array(7), i, n, kind;
    for (kind = 0; kind < 2; kind++) for (i = 0; i < q; i++) {
      var t = kind ? (i + 1) / (q + 1) * PI : (i + 0.5) / q * PI, r = this.r + Math.cos(t) * this.w / 2, a = kind ? Math.sin(t) * Math.sin(t) / (q + 1) * r : r / q, b = kind ? Math.sin(2 * t) * Math.sin(t) / (q + 1) * r : Math.cos(t) / q * r;
      bessel(Math.max(k * r, 1e-9), 6, J);
      for (n = 0; n < 6; n++) {
        var g = n ? (J[n - 1] - J[n + 1]) / 2 : -J[1], h = n ? (J[n - 1] + J[n + 1]) / 2 : 0, o = 4 * n + 2 * kind;
        D[o] += g * a; D[o + 1] += g * b; Q[o] += h * a; Q[o + 1] += h * b;
      }
    }
    return (this.known[name] = [D, Q]);
  };
  Ring.prototype.fill = function (n, W, R, at) {
    for (var q = 0; q < n; q++) {
      var z = this.radial(Math.sqrt(W.x[q] * W.x[q] + W.y[q] * W.y[q])), D = z[0], Q = z[1], al = Math.atan2(W.s[q], W.c[q]), row = at;
      for (var m = 0; m < 6; m++) {
        var t = TURN[(m + 3) % 4], c = Math.cos(m * al), s = Math.sin(m * al), o = 4 * m;
        for (var i = 0; i < 2; i++) {
          put(R, row++, q, t[0], t[1], s * Q[o + i], c * D[o + i]);
          if (m) put(R, row++, q, t[0], t[1], -c * Q[o + i], s * D[o + i]);
          put(R, row++, q, t[0], t[1], c * D[o + 2 + i], -s * Q[o + 2 + i]);
          if (m) put(R, row++, q, t[0], t[1], s * D[o + 2 + i], c * Q[o + 2 + i]);
        }
      }
    }
  };

  // n + 1 nodes from a to b, close together at both ends
  function spread(a, b, n) { var out = []; for (var i = 0; i <= n; i++) out.push(a + (b - a) * (1 - Math.cos(i / n * PI)) / 2); return out; }
  // n + 1 nodes from a to b, close together at b
  function ending(a, b, n) { var out = []; for (var i = 0; i <= n; i++) out.push(a + (b - a) * Math.sin(i / n * PI / 2)); return out; }
  function minus(a) { return a.slice().reverse().map(function (v) { return -v; }); }

  // ---------- the metal piece, or the hole ----------

  // d: outer size, w: width of the strips. Tripole: d is the circle through the ends of its arms. Jerusalem cross: its end strips are half as long as d
  function partsOf(name, d, w) {
    var h = d / 2, c = (d - w) / 2, n, e;
    if (name === 'patch') return [new Plate(d)];
    if (name === 'disc') return [new Disc(d)];
    if (name === 'ring') return [new Ring(d, w)];
    if (name === 'loop') { n = [-h].concat(spread(w - h, h - w, 5), [h]); return [new Strip(0, -c, 0, w, n), new Strip(0, c, 0, w, n), new Strip(-c, 0, 90, w, n), new Strip(c, 0, 90, w, n)]; }
    if (name === 'tripole') {
      n = []; for (e = 0; e < 6; e++) n.push(-w / ROOT3 + (w / 2 + w / ROOT3) * e / 6);
      n = n.concat(ending(w / 2, h, 5)); return [0, 120, 240].map(function (a) { return new Strip(0, 0, a, w, n); });
    }
    if (name === 'cross') { e = ending(w / 2, h, 5); n = minus(e).concat(e); return [new Strip(0, 0, 0, w, n), new Strip(0, 0, 90, w, n)]; }
    var a = spread(w / 2, h - w, 4), q;
    n = [-h, -h + w / 2].concat(minus(a), [0], a, [h - w / 2, h]); e = ending(w / 2, d / 4, 3); q = minus(e).concat([0], e);
    return [new Strip(0, 0, 0, w, n), new Strip(0, 0, 90, w, n), new Strip(-c, 0, 90, w, q), new Strip(c, 0, 90, w, q), new Strip(0, -c, 0, w, q), new Strip(0, c, 0, w, q)];
  }

  // The outer edge and, for a loop or a ring, the inner one: a list of corners (counter-clockwise), or the diameter of a circle
  function outline(name, d, w) {
    var h = d / 2, b = w / 2;
    function box(a) { return [[-a, -a], [a, -a], [a, a], [-a, a]]; }
    function around(arm, times) { var out = []; for (var t = 0; t < times; t++) arm.forEach(function (q) { var c = Math.cos(2 * PI * t / times), s = Math.sin(2 * PI * t / times); out.push([q[0] * c - q[1] * s, q[0] * s + q[1] * c]); }); return [out]; }
    if (name === 'disc') return [d];
    if (name === 'ring') return [d, d - 2 * w];
    if (name === 'patch') return [box(h)];
    if (name === 'loop') return [box(h), box(h - w)];
    if (name === 'tripole') return around([[h, -b], [h, b], [b / ROOT3, b]], 3);
    if (name === 'cross') return around([[h, -b], [h, b], [b, b]], 4);
    return around([[h - w, -b], [h - w, -d / 4], [h, -d / 4], [h, d / 4], [h - w, d / 4], [h - w, b], [b, b]], 4);
  }
  function area(name, d, w) {
    var q = outline(name, d, w).map(function (o) { return typeof o === 'number' ? PI * o * o / 4 : o.reduce(function (s, b, i) { var a = o[(i + o.length - 1) % o.length]; return s + a[0] * b[1] - b[0] * a[1]; }, 0) / 2; });
    return q[0] - (q[1] || 0);
  }

  // Smallest distance between two neighbours, 0 if they touch
  function apart(name, d, w, p, lattice) {
    var o = outline(name, d, w)[0], best = 1e9, touch = false;
    if (typeof o === 'number') return Math.max(0, p - o);
    function near(P, a, b) { var ex = b[0] - a[0], ey = b[1] - a[1], t = Math.min(1, Math.max(0, ((P[0] - a[0]) * ex + (P[1] - a[1]) * ey) / (ex * ex + ey * ey))), x = P[0] - a[0] - t * ex, y = P[1] - a[1] - t * ey; return Math.sqrt(x * x + y * y); }
    function turn(ax, ay, bx, by) { return ax * by - ay * bx; }
    (lattice === 'square' ? [[p, 0], [0, p], [p, p], [p, -p]] : [[p, 0], [p / 2, p * ROOT3 / 2], [-p / 2, p * ROOT3 / 2]]).forEach(function (s) {
      var B = o.map(function (q) { return [q[0] + s[0], q[1] + s[1]]; }), n = o.length;
      for (var i = 0; i < n; i++) for (var j = 0; j < n; j++) {
        var a = o[i], b = o[(i + 1) % n], c = B[j], e = B[(j + 1) % n], ux = b[0] - a[0], uy = b[1] - a[1], vx = e[0] - c[0], vy = e[1] - c[1];
        if (Math.abs(turn(ux, uy, vx, vy)) > 1e-12 && turn(ux, uy, c[0] - a[0], c[1] - a[1]) * turn(ux, uy, e[0] - a[0], e[1] - a[1]) <= 0 && turn(vx, vy, a[0] - c[0], a[1] - c[1]) * turn(vx, vy, b[0] - c[0], b[1] - c[1]) <= 0) touch = true;
        best = Math.min(best, near(a, c, e), near(c, a, b));
      }
    });
    return touch ? 0 : best;
  }

  // Size over distance that leaves the gap CLOSE
  var usualRatio = {};
  function usual(name, lattice) {
    var key = name + lattice, lo = 0.2, hi = 1.7;
    if (!usualRatio[key]) {
      for (var i = 0; i < 40; i++) { var m = (lo + hi) / 2; if (apart(name, m, m * WIDTH, 1, lattice) >= CLOSE) lo = m; else hi = m; }
      usualRatio[key] = lo;
    }
    return usualRatio[key];
  }

  // ---------- mirror images ----------

  function rows(count, n) { var out = []; for (var i = 0; i < count; i++) out.push(new Float64Array(n)); return out; }
  function waves(n) { return { x: new Float64Array(n), y: new Float64Array(n), c: new Float64Array(n), s: new Float64Array(n) }; }
  function setWave(W, q, x, y) { var k = Math.sqrt(x * x + y * y); W.x[q] = x; W.y[q] = y; W.c[q] = k < 1e-12 ? 1 : x / k; W.s[q] = k < 1e-12 ? 0 : y / k; }
  function fillAll(parts, n, W, R) { var at = 0; parts.forEach(function (p) { p.fill(n, W, R, at); at += p.count; }); }

  // Sorts the functions of a shape into groups that do not act on each other: each is even or odd (1 or -1) for a mirror along x (first number) and, if the shape has
  // that mirror too, along y (second number, otherwise 0). A group is a list of functions, each a list of [number, factor]
  var groupsOf = {};
  function groups(name) {
    if (groupsOf[name]) return groupsOf[name];
    var parts = partsOf(name, 8, 0.8), count = parts.reduce(function (s, p) { return s + p.count; }, 0), T = 3, W = waves(3 * T), R = [rows(count, 3 * T), rows(count, 3 * T), rows(count, 3 * T), rows(count, 3 * T)], out = {}, both = name !== 'tripole', i, q;
    [[0.61, 0.37], [1.13, 0.72], [0.29, 1.41]].forEach(function (k, t) { setWave(W, t, k[0], k[1]); setWave(W, T + t, k[0], -k[1]); setWave(W, 2 * T + t, -k[0], k[1]); });
    fillAll(parts, 3 * T, W, R);
    function partner(i, at) {                           // which function, and with which sign, is the mirror image of number i?
      for (var j = 0; j < count; j++) for (var s = 1; s > -2; s -= 2) {
        var off = 0, size = 0;
        for (var t = 0; t < T; t++) for (var c = 0; c < 4; c++) { var a = R[c][i][at + t] * (c > 1 ? -1 : 1), b = s * R[c][j][t]; off += Math.abs(a - b); size += Math.abs(a) + Math.abs(b); }
        if (off < 1e-8 * size) return [j, s];
      }
      throw new Error('no mirror image');
    }
    var my = [], mx = [];
    for (i = 0; i < count; i++) { my.push(partner(i, T)); if (both) mx.push(partner(i, 2 * T)); }
    [1, -1].forEach(function (e) {
      (both ? [1, -1] : [0]).forEach(function (g) {
        var list = [];
        for (i = 0; i < count; i++) {
          var c = {}, first = true, orbit = [[i, 1]], j;
          orbit.push([my[i][0], e * my[i][1]]);
          if (both) { orbit.push([mx[i][0], g * mx[i][1]]); q = my[mx[i][0]]; orbit.push([q[0], e * g * mx[i][1] * q[1]]); }
          orbit.forEach(function (o) { if (o[0] < i) first = false; c[o[0]] = (c[o[0]] || 0) + o[1]; });
          if (!first) continue;
          j = Object.keys(c).filter(function (k) { return c[k] !== 0; }).map(function (k) { return [Number(k), c[k]]; });
          if (j.length) list.push(j);
        }
        out[e + ',' + g] = list;
      });
    });
    out.count = count; out.both = both;
    return (groupsOf[name] = out);
  }

  // ---------- boards. Admittances are relative to that of free space ----------

  // Admittance of a stack of boards as the screen sees it (out[0], out[1]) and the voltage behind the stack over that at the screen (out[2], out[3]). boards: [eps, loss
  // tangent, thickness] from the screen outwards. end: what comes after them: 'air', a magnetic wall ('open'), an electric one ('short'), or an admittance [re, im]
  function look(k0, kt2, boards, tm, end, out) {
    var z = rootOf(k0 * k0 - kt2, 0), m, Yr, Yi, gr = 1, gi = 0, wall = end === 'open' || end === 'short';
    if (typeof end === 'string') { if (tm) { m = k0 / (z[0] * z[0] + z[1] * z[1]); Yr = z[0] * m; Yi = -z[1] * m; } else { Yr = z[0] / k0; Yi = z[1] / k0; } } else { Yr = end[0]; Yi = end[1]; }
    for (var i = boards.length - 1; i >= 0; i--) {
      var b = boards[i], er = b[0], ei = -b[0] * b[1], k = rootOf(k0 * k0 * er - kt2, k0 * k0 * ei), cr, ci;
      if (tm) { m = k0 / (k[0] * k[0] + k[1] * k[1]); cr = (er * k[0] + ei * k[1]) * m; ci = (ei * k[0] - er * k[1]) * m; } else { cr = k[0] / k0; ci = k[1] / k0; }
      var g = Math.exp(k[1] * b[2]), a = k[0] * b[2], qr = g * Math.cos(a), qi = -g * Math.sin(a), Er = qr * qr - qi * qi, Ei = 2 * qr * qi;       // e^(-j k h) and its square
      var nr = 1 - Er, ni = -Ei, dr = 1 + Er, di = Ei, M = dr * dr + di * di, tr = (ni * dr - nr * di) / M, ti = -(nr * dr + ni * di) / M;            // t = -j (1 - E) / (1 + E)
      if (wall && i === boards.length - 1) {
        if (end === 'open') { Yr = -(cr * ti + ci * tr); Yi = cr * tr - ci * ti; } else { M = tr * tr + ti * ti; Yr = (ci * tr - cr * ti) / M; Yi = -(cr * tr + ci * ti) / M; }
        gr = gi = 0; continue;
      }
      // voltage: 2 e^(-j k h) / ((1 + E) + Y / Yc (1 - E))
      M = cr * cr + ci * ci; var rr = (Yr * cr + Yi * ci) / M, ri = (Yi * cr - Yr * ci) / M, vr = dr + rr * nr - ri * ni, vi = di + rr * ni + ri * nr, ar = 2 * (gr * qr - gi * qi), ai = 2 * (gr * qi + gi * qr);
      M = vr * vr + vi * vi; gr = (ar * vr + ai * vi) / M; gi = (ai * vr - ar * vi) / M;
      // admittance: Yc (Y + j Yc t) / (Yc + j Y t)
      var pr = Yr - (cr * ti + ci * tr), pi = Yi + (cr * tr - ci * ti), sr = cr - (Yr * ti + Yi * tr), si = ci + (Yr * tr - Yi * ti), hr = cr * pr - ci * pi, hi = cr * pi + ci * pr;
      M = sr * sr + si * si; Yr = (hr * sr + hi * si) / M; Yi = (hi * sr - hr * si) / M;
    }
    out[0] = Yr; out[1] = Yi; out[2] = gr; out[3] = gi;
    return out;
  }

  // ---------- the endless surface ----------

  // o: { shape, d, w, holes, p, lattice, front, back (boards from the metal outwards), gap: [eps, loss tangent, thickness] or null, f0: frequency for the far sums }
  function Surface(o) {
    for (var k in o) this[k] = o[k];
    var q = this.q = 2 * PI / o.p, half = o.gap ? o.back.concat([[o.gap[0], o.gap[1], o.gap[2] / 2]]) : o.back, low = [], self = this;
    this.parts = partsOf(o.shape, o.d, o.w); this.g = groups(o.shape); this.k0 = 2 * PI * o.f0 / C0;
    this.stepY = o.lattice === 'square' ? q : q / ROOT3; this.A = o.p * o.p * (o.lattice === 'square' ? 1 : ROOT3 / 2);
    this.ends = o.gap ? [['open', half], ['short', half]] : [['air', o.back]];
    this.small = o.w || o.d / 3; this.far = {};
    this.lattice2(-1, MODES * q * 1.000001, function (x, y) { low.push([x, y]); if (x > 0) low.push([-x, y]); });
    low.sort(function (a, b) { return a[0] * a[0] + a[1] * a[1] - b[0] * b[0] - b[1] * b[1]; });
    this.low = low; this.W = waves(low.length); this.R = [0, 0, 0, 0].map(function () { return rows(self.g.count, low.length); });
    this.F = {};
  }

  // Calls back for the waves of the lattice with x and y from 0 on whose wave number lies between two limits
  Surface.prototype.lattice2 = function (lo, hi, back) {
    var skip = this.lattice === 'square' ? 1 : 2, X = Math.floor(hi / this.q);
    for (var m = 0; m <= X; m++) for (var n = skip === 2 ? m % 2 : 0; ; n += skip) {
      var x = m * this.q, y = n * this.stepY, r = Math.sqrt(x * x + y * y);
      if (r > hi) break;
      if (r > lo) back(x, y, r);
    }
  };

  // The groups that a wave acts on. In holes, the functions stand for the field, turned by 90 degrees
  Surface.prototype.groupNames = function (pol, ahead) {
    var e = (pol === 'TM') === !this.holes ? 1 : -1;
    return !this.g.both ? [e + ',0'] : ahead ? [e + ',' + (this.holes ? 1 : -1) * (pol === 'TM' ? 1 : -1)] : [e + ',1', e + ',-1'];
  };

  // Sums over the waves beyond MODES, for f0 and straight ahead: { m, e }: parts of the waves with the magnetic and the electric field across, for every end
  Surface.prototype.sums = function (names) {
    var self = this, todo = names.filter(function (n) { return !self.far[n]; }), CH = 512, K = Math.max(28, Math.min(2.6 * this.p / this.small, 120)) * this.q * (1 + 1e-9), count = 0, W = waves(CH), mult = new Float64Array(CH);
    if (!todo.length) return;
    if (!this.RC) this.RC = [0, 0, 0, 0].map(function () { return rows(self.g.count, CH); });
    var R = this.RC, V = new Float64Array(4), D = new Float64Array(4), ends = this.ends, Kr = ends.map(function () { return [new Float64Array(CH), new Float64Array(CH)]; }), Ki = ends.map(function () { return [new Float64Array(CH), new Float64Array(CH)]; }), T = [new Float64Array(CH), new Float64Array(CH)];
    todo.forEach(function (n) { var N = self.g[n].length; self.far[n] = ends.map(function () { return [0, 1].map(function () { return [new Float64Array(N * N), new Float64Array(N * N)]; }); }); });
    function flush() {
      var q, i, a, b;
      if (!count) return;
      fillAll(self.parts, count, W, R);
      for (q = 0; q < count; q++) {
        var k2 = W.x[q] * W.x[q] + W.y[q] * W.y[q];
        for (i = 0; i < ends.length; i++) for (a = 0; a < 2; a++) {
          self.kernel(self.k0, k2, a === 0, ends[i], V, D);
          Kr[i][a][q] = V[0] * mult[q]; Ki[i][a][q] = V[1] * mult[q];
        }
      }
      todo.forEach(function (n) {
        var G = self.g[n], N = G.length, turned = self.holes ? 1 : 0, sign = n.split(','), only = self.g.both ? [Number(sign[0]) * Number(sign[1]) > 0 ? 1 : 0] : [0, 1];
        only.forEach(function (c) {                    // a function with two mirrors has a real or an imaginary transform, never both
          [0, 1].forEach(function (part) {             // along the wave, across it
            var S = G.map(function (f) { return mix(f, R[2 * (part ^ turned) + c], count); });
            for (var i = 0; i < ends.length; i++) {
              var kr = Kr[i][part], ki = Ki[i][part], Z = self.far[n][i][part], Zr = Z[0], Zi = Z[1], tr = T[0], ti = T[1];
              for (var a = 0; a < N; a++) {
                var A = S[a], q;
                for (q = 0; q < count; q++) { tr[q] = A[q] * kr[q]; ti[q] = A[q] * ki[q]; }
                for (var b = 0; b <= a; b++) {
                  var B = S[b], sr = 0, si = 0;
                  for (q = 0; q < count; q++) { sr += tr[q] * B[q]; si += ti[q] * B[q]; }
                  Zr[a * N + b] += sr; Zi[a * N + b] += si;
                }
              }
            }
          });
        });
      });
      count = 0;
    }
    this.lattice2(MODES * this.q * 1.000001, 2 * K, function (x, y, r) {
      setWave(W, count, x, y); mult[count] = (r <= K ? 1 : 2) * (x > 1e-9 && y > 1e-9 ? 4 : 2) / self.A;
      if (++count === CH) flush();
    });
    flush();
    todo.forEach(function (n) { var N = self.g[n].length; self.far[n].forEach(function (e) { e.forEach(function (Z) { Z.forEach(function (z) { for (var a = 0; a < N; a++) for (var b = 0; b < a; b++) z[b * N + a] = z[a * N + b]; }); }); }); });
  };
  function mix(f, R, n) {                              // one function of a group from the rows of R
    var out = new Float64Array(n);
    f.forEach(function (t) { var r = R[t[0]], c = t[1]; for (var q = 0; q < n; q++) out[q] += c * r[q]; });
    return out;
  }

  // What a wave of the lattice adds: 1 / (admittance of both sides) for metal, the admittance for holes. Into V[0], V[1]
  Surface.prototype.kernel = function (k0, k2, tm, end, V, D) {
    look(k0, k2, this.front, tm, 'air', V); look(k0, k2, end[1], tm, end[0], D);
    var r = V[0] + D[0], i = V[1] + D[1];
    if (this.holes) { V[0] = r; V[1] = i; } else { var m = r * r + i * i; V[0] = r / m; V[1] = -i / m; }
  };

  // The functions of a wave's groups at the waves up to MODES: rows [part along][part across], each [real, imaginary or null]
  Surface.prototype.near = function (f, theta, pol) {
    var u = 2 * PI * f / C0 * Math.sin(theta * RAD), n = this.low.length, self = this, key = u.toFixed(12), names = this.groupNames(pol, theta === 0), out = [[], []];
    if (this.at !== key) { this.low.forEach(function (w, q) { setWave(self.W, q, w[0] + u, w[1]); }); fillAll(this.parts, n, this.W, this.R); this.at = key; }
    names.forEach(function (name) {
      var sign = name.split(','), c = self.g.both && Number(sign[0]) * Number(sign[1]) > 0 ? 1 : 0;
      [0, 1].forEach(function (part) { self.g[name].forEach(function (g) { var r = 2 * (self.holes ? 1 - part : part), s = self.holes && part === 0 ? -1 : 1, a = mix(g, self.R[r + c], n), b = self.g.both ? null : mix(g, self.R[r + 1], n); if (s < 0) { flip(a); if (b) flip(b); } out[part].push([a, b]); }); });
    });
    return out;
  };
  function flip(a) { for (var i = 0; i < a.length; i++) a[i] = -a[i]; }

  // The far sums of a wave's groups in one matrix for every end: [[Zr, Zi] of the part along, [Zr, Zi] of the part across]
  Surface.prototype.tail = function (pol, ahead) {
    var names = this.groupNames(pol, ahead), self = this, key = names.join(';'), sizes = names.map(function (n) { return self.g[n].length; }), N = sizes.reduce(function (a, b) { return a + b; }, 0);
    if (this.F[key]) return this.F[key];
    this.sums(ahead ? names : this.groupNames('TE', false).concat(this.groupNames('TM', false)));                      // from the side, both are needed
    return (this.F[key] = this.ends.map(function (_, i) {
      return [0, 1].map(function (part) { return [0, 1].map(function (c) { var out = new Float64Array(N * N), at = 0; names.forEach(function (n, k) { var Z = self.far[n][i][part][c], m = sizes[k]; for (var a = 0; a < m; a++) for (var b = 0; b < m; b++) out[(at + a) * N + at + b] = Z[a * m + b]; at += m; }); return out; }); });
    }));
  };

  // Adds conj(F) K F, summed over the waves of a list, to a matrix. scale: factors for the part along the wave and the part across it
  Surface.prototype.assemble = function (k0, u, end, F, low, scale, Ar, Ai) {
    var n = low.length, N = F[0].length, V = new Float64Array(4), D = new Float64Array(4), tr = new Float64Array(n), ti = new Float64Array(n), kr = new Float64Array(n), ki = new Float64Array(n), q, x, y;
    for (var part = 0; part < 2; part++) {
      for (q = 0; q < n; q++) {
        var kx = low[q][0] + u, ky = low[q][1], w = (ky > 1e-9 ? 2 : 1) / this.A * scale[part];
        this.kernel(k0, kx * kx + ky * ky, part === 0, end, V, D); kr[q] = V[0] * w; ki[q] = V[1] * w;
      }
      for (x = 0; x < N; x++) {
        var pr = F[part][x][0], pi = F[part][x][1];
        for (q = 0; q < n; q++) { tr[q] = pr[q] * kr[q]; ti[q] = pr[q] * ki[q]; }
        if (pi) for (q = 0; q < n; q++) { tr[q] += pi[q] * ki[q]; ti[q] -= pi[q] * kr[q]; }
        for (y = pi ? 0 : x; y < N; y++) {
          var qr = F[part][y][0], qi = F[part][y][1], sr = 0, si = 0;
          for (q = 0; q < n; q++) { sr += tr[q] * qr[q]; si += ti[q] * qr[q]; }
          if (qi) for (q = 0; q < n; q++) { sr -= ti[q] * qi[q]; si += tr[q] * qi[q]; }
          Ar[x * N + y] += sr; Ai[x * N + y] += si;
          if (!pi && y > x) { Ar[y * N + x] += sr; Ai[y * N + x] += si; }
        }
      }
    }
  };

  // Transmission and reflection [T, R] at one frequency. few: for every end { F, low, Z }, a small set of functions at a few waves, and what all others add. keep:
  // collects the currents of every end. known: the functions of near(), if they are at hand
  Surface.prototype.solve = function (f, theta, pol, few, keep, known) {
    var k0 = 2 * PI * f / C0, u = k0 * Math.sin(theta * RAD), tm = pol === 'TM', a = this.holes ? k0 / this.k0 : this.k0 / k0, self = this, V = new Float64Array(4), D = new Float64Array(4), Y0 = tm ? 1 / Math.cos(theta * RAD) : Math.cos(theta * RAD);
    var full = few ? null : known || this.near(f, theta, pol), far = few ? null : this.tail(pol, theta === 0), res = this.ends.map(function (end, i) {
      var F = few ? few[i].F : full, low = few ? few[i].low : self.low, N = F[0].length, A = few ? few[i].Z : [new Float64Array(N * N), new Float64Array(N * N)], Ar = A[0], Ai = A[1], Br = new Float64Array(N), Bi = new Float64Array(N), x, q, part;
      self.assemble(k0, u, end, F, low, [1, 1], Ar, Ai);
      if (!few) for (part = 0; part < 2; part++) { var s = part ? 1 / a : a, Z = far[i][part]; for (q = 0; q < N * N; q++) { Ar[q] += Z[0][q] * s; Ai[q] += Z[1][q] * s; } }
      // the wave itself: admittances and voltages without the pattern
      look(k0, u * u, self.front, tm, 'air', V); look(k0, u * u, end[1], tm, end[0], D);
      var Y = [V[0] + D[0], V[1] + D[1]], up = [V[2], V[3]], go = [D[2], D[3]], V0 = div([2 * Y0 * up[0], 2 * Y0 * up[1]], Y), rhs = self.holes ? mul(V0, Y) : V0, Yd = [D[0], D[1]];
      look(k0, u * u, self.front.slice().reverse(), tm, Yd, V);
      var R0 = sub(div([2 * Y0, 0], [Y0 + V[0], V[1]]), [1, 0]), own = F[tm ? 0 : 1];
      for (x = 0; x < N; x++) { var c = [own[x][0][0], own[x][1] ? -own[x][1][0] : 0], g = mul(c, rhs); Br[x] = g[0]; Bi[x] = g[1]; }
      lu(N, Ar, Ai, Br, Bi);
      if (keep) keep[i].push([Br, Bi]);
      var S = [0, 0];
      for (x = 0; x < N; x++) S = add(S, mul([own[x][0][0], own[x][1] ? own[x][1][0] : 0], [Br[x], Bi[x]]));
      S = [S[0] / self.A, S[1] / self.A];
      var v = self.holes ? S : sub(V0, div(S, Y));
      return [mul(v, go), add(R0, mul(sub(v, V0), up))];
    });
    if (res.length === 1) return res[0];
    return [[(res[0][1][0] - res[1][1][0]) / 2, (res[0][1][1] - res[1][1][1]) / 2], [(res[0][1][0] + res[1][1][0]) / 2, (res[0][1][1] + res[1][1][1]) / 2]];
  };

  // [T, R] for many frequencies below the second beam. The currents at nine of them, mixed, give those at all others. Only the waves that run in a board or in the air are
  // worked out for every frequency. What the others add changes slowly, and follows from the nine frequencies too
  Surface.prototype.curve = function (F, theta, pol) {
    var self = this, lo = F[0], hi = F[F.length - 1], at = [], wt = [], i, j, keep = this.ends.map(function () { return []; }), full = [], sin = Math.sin(theta * RAD);
    for (i = 0; i < NODES; i++) { var t = (i + 0.5) / NODES * PI; at.push((lo + hi) / 2 - (hi - lo) / 2 * Math.cos(t)); wt.push(Math.sin(t) * (i % 2 ? -1 : 1)); }
    var far = this.tail(pol, theta === 0), one = theta === 0, n = this.low.length, most = this.front.concat(this.back, this.gap ? [this.gap] : []).reduce(function (m, b) { return Math.max(m, b[0]); }, 1), limit = 2 * PI * hi / C0 * (sin + 1.4 * Math.sqrt(most)), split = 0;
    while (split < n && Math.sqrt(this.low[split][0] * this.low[split][0] + this.low[split][1] * this.low[split][1]) < limit) split++;             // the waves are sorted by their wave number
    var fast = this.low.slice(0, split), slow = this.low.slice(split);
    at.forEach(function (f, k) { if (!one || !k) full.push(self.near(f, theta, pol)); self.solve(f, theta, pol, null, keep, one ? full[0] : full[k]); });
    function scale(f) { var r = 2 * PI * f / C0 / self.k0; return self.holes ? r : 1 / r; }
    var small = keep.map(function (X, i) {             // for every end: a basis Q, the functions at the nine frequencies in it, and what the slow waves add
      var Q = basis(X), m = Q.length, N = Q[0][0].length, G = full.map(function (G) {
        return [0, 1].map(function (part) {
          return Q.map(function (v) {
            var r = new Float64Array(n), s = new Float64Array(n);
            for (var b = 0; b < N; b++) { var g = G[part][b], x = v[0][b], y = v[1][b], q; for (q = 0; q < n; q++) { r[q] += x * g[0][q]; s[q] += y * g[0][q]; } if (g[1]) for (q = 0; q < n; q++) { r[q] -= y * g[1][q]; s[q] += x * g[1][q]; } }
            return [r, s];
          });
        });
      });
      var Z = far[i].map(function (P) {                // conj(Q) Z Q
        var out = [new Float64Array(m * m), new Float64Array(m * m)];
        Q.forEach(function (v, y) {
          var tr = new Float64Array(N), ti = new Float64Array(N);
          for (var a = 0; a < N; a++) { var r = 0, s = 0; for (var b = 0; b < N; b++) { var zr = P[0][a * N + b], zi = P[1][a * N + b]; r += zr * v[0][b] - zi * v[1][b]; s += zr * v[1][b] + zi * v[0][b]; } tr[a] = r; ti[a] = s; }
          Q.forEach(function (c, x) { var r = 0, s = 0; for (var a = 0; a < N; a++) { r += c[0][a] * tr[a] + c[1][a] * ti[a]; s += c[0][a] * ti[a] - c[1][a] * tr[a]; } out[0][x * m + y] = r; out[1][x * m + y] = s; });
        });
        return out;
      });
      function cut(G, a, b) { return G.map(function (P) { return P.map(function (r) { return [r[0].subarray(a, b), r[1].subarray(a, b)]; }); }); }
      var add = at.map(function (f, k) {
        var a = scale(f), k0 = 2 * PI * f / C0, g = cut(one ? G[0] : G[k], split, n);
        return [0, 1].map(function (part) { var M = [Float64Array.from(Z[part][0]), Float64Array.from(Z[part][1])]; self.assemble(k0, k0 * sin, self.ends[i], g, slow, part ? [0, a] : [1 / a, 0], M[0], M[1]); return M; });
      });
      return { m: m, F: G.map(function (g) { return cut(g, 0, split); }), add: add };
    });
    return F.map(function (f) {
      var c = [], s = 0, hit = -1, a = scale(f);
      for (j = 0; j < at.length; j++) { var d = f - at[j]; if (Math.abs(d) < 1e-9) hit = j; c.push(wt[j] / d); s += c[j]; }
      c = c.map(function (v, j) { return hit < 0 ? v / s : j === hit ? 1 : 0; });
      return self.solve(f, theta, pol, small.map(function (e) {
        var Z = [new Float64Array(e.m * e.m), new Float64Array(e.m * e.m)], G = one ? e.F[0] : [0, 1].map(function (part) { return e.F[0][part].map(function (_, x) { return [0, 1].map(function (k) { return blend(e.F.map(function (g) { return g[part][x][k]; }), c, split); }); }); });
        for (var j = 0; j < c.length; j++) for (var k = 0; k < 2; k++) { var P = e.add[j][0][k], R = e.add[j][1][k], to = Z[k], v = c[j] * a, w = c[j] / a; for (var q = 0; q < to.length; q++) to[q] += v * P[q] + w * R[q]; }
        return { F: G, low: fast, Z: Z };
      }));
    });
  };
  function blend(list, c, n) { var out = new Float64Array(n); for (var j = 0; j < c.length; j++) { var g = list[j], w = c[j]; for (var q = 0; q < n; q++) out[q] += w * g[q]; } return out; }

  // Orthonormal set of vectors that span the given ones
  function basis(X) {
    var out = [];
    X.forEach(function (v) {
      var r = Float64Array.from(v[0]), s = Float64Array.from(v[1]), n = r.length, i, t;
      function size() { for (var m = 0, i = 0; i < n; i++) m += r[i] * r[i] + s[i] * s[i]; return Math.sqrt(m); }
      function scale(m) { for (var i = 0; i < n; i++) { r[i] /= m; s[i] /= m; } }
      scale(size());
      for (t = 0; t < 2; t++) out.forEach(function (q) { var a = 0, b = 0; for (i = 0; i < n; i++) { a += q[0][i] * r[i] + q[1][i] * s[i]; b += q[0][i] * s[i] - q[1][i] * r[i]; } for (i = 0; i < n; i++) { r[i] -= a * q[0][i] - b * q[1][i]; s[i] -= a * q[1][i] + b * q[0][i]; } });
      t = size();
      if (t > 1e-8) { scale(t); out.push([r, s]); }
    });
    return out;
  }

  // ---------- bands ----------

  // All bands in a curve of the transmission t (complex) over the frequencies f: below -10 dB for metal pieces, down to 3 dB below the top for holes.
  // mid: where metal blocks best or holes pass best (two layers: the middle of the deepest part, or of the band). lo, hi: edges, null beyond the range that was looked at.
  // best: transmission at mid in dB
  function bands(f, t, holes, layers) {
    var a = t.map(function (v) { return decibel(abs(v)); }), q = t.map(function (v) { return v[0] * v[0] + v[1] * v[1]; }), s = a.map(function (v) { return holes ? v : -v; }), n = f.length, tops = [], out = [];
    function edges(k, e) {                              // from the top number k down to the level e on both sides
      var i = k, j = k;
      while (i >= 0 && s[i] >= e) i--;
      while (j < n && s[j] >= e) j++;
      return { i: i, j: j, lo: i >= 0 ? f[i] + (f[i + 1] - f[i]) * (e - s[i]) / (s[i + 1] - s[i]) : null, hi: j < n ? f[j - 1] + (f[j] - f[j - 1]) * (e - s[j - 1]) / (s[j] - s[j - 1]) : null };
    }
    for (var i = 1; i < n - 1; i++) if (s[i] >= s[i - 1] && s[i] > s[i + 1]) tops.push(i);
    tops.sort(function (x, y) { return s[y] - s[x] || x - y; });
    tops.forEach(function (k) {
      var e = holes ? s[k] - 3 : 10;
      if (s[k] < (holes ? -3 : e) || out.some(function (b) { return b.i < k && k < b.j; })) return;
      var b = edges(k, e), c = q[k - 1] - 2 * q[k] + q[k + 1], deep = layers !== 2 ? null : holes ? b : edges(k, 5 + Math.min(s[k], 60) / 2);
      b.mid = deep && deep.lo && deep.hi ? (deep.lo + deep.hi) / 2 : c ? f[k] + (f[k + 1] - f[k - 1]) / 4 * (q[k - 1] - q[k + 1]) / c : f[k];
      b.best = between(f, a, b.mid);
      out.push(b);
    });
    return out.sort(function (x, y) { return x.mid - y.mid; });
  }
  function between(f, a, x) { var i = 0; while (i < f.length - 2 && f[i + 1] < x) i++; return a[i] + (a[i + 1] - a[i]) * (x - f[i]) / (f[i + 1] - f[i]); }

  // The lowest band that is not much narrower than the widest one
  function first(found, f) {
    function width(b) { return Math.log((b.hi || f[f.length - 1]) / (b.lo || f[0])); }
    var most = Math.max.apply(null, found.map(width));
    return found.filter(function (b) { return width(b) > 0.3 * most; })[0] || null;
  }

  function range(a, b, n) { var out = []; for (var i = 0; i < n; i++) out.push(a + (b - a) * i / (n - 1)); return out; }

  // ---------- design ----------

  // Frequency from which on a part of the wave goes into other directions, for waves from this angle, whatever their direction along the surface
  function secondBeam(p, lattice, theta) { return C0 / (p * (lattice === 'square' ? 1 : ROOT3 / 2) * (1 + Math.sin(theta * RAD))); }
  // Do TE and TM differ?
  function differ(o, theta) { return theta > 0 || ((o.lattice === 'square') === (o.shape === 'tripole') && o.shape !== 'ring' && o.shape !== 'disc'); }

  function build(o, p, d, w) { return new Surface({ shape: o.shape, d: d, w: o.strips ? w : 0, holes: o.holes, p: p, lattice: o.lattice, front: o.front, back: o.back, gap: o.layers === 2 ? [o.foam, 0, o.gap] : null, f0: o.freq }); }

  // The band for TE and TM at an angle: [TE, TM]
  function foundAt(o, s, theta) {
    var top = secondBeam(s.p, o.lattice, theta) * 0.998, f = range(0.12 * top, top, 260);
    function one(pol) { return first(bands(f, s.curve(f, theta, pol).map(function (r) { return r[0]; }), o.holes, o.layers), f); }
    var tm = one('TM');
    return [differ(o, theta) ? one('TE') : tm, tm];
  }
  // Middle of the band at the angle of the design, between TE and TM
  function middle(o, s) { var m = foundAt(o, s, o.theta); return m[0] && m[1] ? (m[0].mid + m[1].mid) / 2 : null; }

  function neat(v) { return Number(v.toFixed(v >= 10 ? 2 : 3)); }
  function fig(v, n) { return String(Number(v.toPrecision(n))); }

  // What is wrong with these sizes
  function limits(o, p, d, w) {
    if (o.strips) {
      if (w < THIN * p * 0.9999) return 'The strips must be at least ' + fig(THIN * p, 2) + ' mm wide.';
      if (w > THICK * d * 1.0001) return 'The strips can be up to ' + fig(THICK * d, 3) + ' mm wide.';
    }
    return apart(o.shape, d, w, p, o.lattice) < GAP * p * 0.9999 ? 'The ' + (o.holes ? 'holes' : 'pieces') + ' do not fit next to each other. Make them smaller or their distance larger.' : '';
  }

  // Finds the sizes. o: { freq, shape, holes, lattice, p, d, w (null: worked out), back, front (boards), layers, gap (null: a quarter of a wave), foam, theta }.
  // Returns { problem } or { o, p, d, w, s (the surface) }
  function design(input) {
    var o = {}, k, lam = C0 / input.freq, all = input.back.concat(input.front), i;
    for (k in input) o[k] = input[k];
    o.strips = !!STRIPS[o.shape]; o.lam = lam;
    if (o.layers === 2 && o.gap === null) o.gap = Number((lam / Math.sqrt(o.foam) / 4).toFixed(2));
    function width(d) { return !o.strips ? 0 : o.w !== null ? o.w : d * WIDTH; }
    function done(p, d, w) { var bad = limits(o, p, d, w); return bad ? { problem: bad } : { o: o, p: p, d: d, w: w, s: build(o, p, d, w) }; }
    var ratio = usual(o.shape, o.lattice), at = o.theta ? ' at ' + o.theta + '°' : '', none = { problem: 'This pattern has no band of its own below the frequency at which a second beam appears' + at + '. Choose another shape, a smaller angle or another board.' };
    if (o.d !== null) return done(o.p !== null ? o.p : neat(o.d / ratio), o.d, !o.strips ? 0 : o.w !== null ? o.w : neat(width(o.d)));            // nothing to look for
    var fixed = o.p !== null, lo, hi;
    if (fixed) {
      if (secondBeam(o.p, o.lattice, o.theta) <= o.freq * 1.01) return { problem: 'With ' + o.p + ' mm from piece to piece a second beam appears from ' + fig(secondBeam(o.p, o.lattice, o.theta), 4) + ' GHz on' + at + '. Make the distance smaller.' };
      var ok = range(0.25 * o.p, 1.6 * o.p, 136).filter(function (d) { return !limits(o, o.p, d, width(d)); });
      if (!ok.length) return { problem: limits(o, o.p, ratio * o.p, width(ratio * o.p)) || 'No size fits.' };
      lo = Math.log(ok[0]); hi = Math.log(ok[ok.length - 1]);
    }
    var thick = all.reduce(function (s, b) { return s + b[2]; }, 0), e = all.length ? all.reduce(function (s, b) { return s + b[0] * b[2]; }, 0) / thick : 1, x = Math.log(fixed ? ratio * o.p : START[o.shape] * lam / Math.sqrt(o.back.length ? (1 + e) / 2 : 1)), old = null, small = null, large = null, p, d;
    if (fixed) x = Math.min(Math.max(x, lo), hi);
    for (i = 0; i < 41; i++) {
      var size = Math.exp(x); p = fixed ? o.p : size; d = fixed ? size : ratio * p;
      var m = middle(o, build(o, p, d, width(d)));
      if (m === null && !fixed) return none;
      var y = m === null ? 0.35 : Math.log(m / o.freq);                    // above 0: the band lies too high, the size is too small
      if (Math.abs(y) < 2e-4) break;
      if (y > 0) small = x; else large = x;
      var slope = old === null || m === null || Math.abs(x - old[0]) < 1e-9 ? -1 : Math.min(Math.max((y - old[1]) / (x - old[0]), -4), -0.4), next = x - y / slope;
      old = m === null ? null : [x, y];
      if (small !== null && large !== null) {
        if (Math.abs(large - small) < 2e-4 || i === 40) return { problem: 'No size puts the band at ' + o.freq + ' GHz with these boards. Choose a thinner board, another shape or another distance.' };       // the band jumps over the frequency
        if (!(next > Math.min(small, large) && next < Math.max(small, large))) next = (small + large) / 2;
      }
      if (fixed) {
        next = Math.min(Math.max(next, lo), hi);
        if (Math.abs(next - x) < 1e-9) return { problem: 'With ' + o.p + ' mm from piece to piece the band lies ' + (y > 0 ? 'above' : 'below') + ' ' + o.freq + ' GHz, whatever the size. Make the distance ' + (y > 0 ? 'larger' : 'smaller') + '.' };
      }
      x = next;
    }
    return done(fixed ? p : neat(p), neat(d), !o.strips ? 0 : o.w !== null ? o.w : neat(width(d)));
  }

  // Axial ratio in dB of a circular wave whose TE and TM parts are changed by these factors, at most 40 dB
  function axial(te, tm) {
    var a = abs(add(te, tm)), b = abs(sub(te, tm));
    return Math.abs(a - b) < 0.0099 * (a + b) ? 40 : 20 * Math.log((a + b) / Math.abs(a - b)) / Math.LN10;
  }

  // TE and TM at one frequency and angle: { te, tm, rte, rtm (dB, passed and reflected), lost (share), behind, after (axial ratios of the passed and the reflected wave) }
  function point(q, f, theta) {
    var tm = q.s.solve(f, theta, 'TM'), te = differ(q.o, theta) ? q.s.solve(f, theta, 'TE') : tm;
    function lost(r) { return 1 - Math.pow(abs(r[0]), 2) - Math.pow(abs(r[1]), 2); }
    return { theta: theta, te: decibel(abs(te[0])), tm: decibel(abs(tm[0])), rte: decibel(abs(te[1])), rtm: decibel(abs(tm[1])), lost: Math.max(lost(te), lost(tm)), behind: axial(te[0], tm[0]), after: axial(te[1], tm[1]) };
  }

  // Transmission and reflection over the frequency, up to twice the frequency or to the second beam
  function sweep(q, theta, n) {
    var o = q.o, f = range(0.3 * o.freq, Math.min(2 * o.freq, 0.998 * secondBeam(q.p, o.lattice, theta)), n), tm = q.s.curve(f, theta, 'TM'), te = differ(o, theta) ? q.s.curve(f, theta, 'TE') : tm;
    function part(r, i) { return r.map(function (v) { return decibel(abs(v[i])); }); }
    return { f: f, te: part(te, 0), tm: part(tm, 0), rte: part(te, 1), rtm: part(tm, 1) };
  }

  // How far the band moves, in percent, when every edge of the copper lies further out by this much (mm)
  function tolerance(q, edge) {
    var o = q.o, g = 2 * edge * (o.holes ? -1 : 1), a = middle(o, q.s), b = middle(o, build(o, q.p, q.d + g, q.w + g));
    return a && b ? 100 * (b / a - 1) : null;
  }

  // Everything for the page, in two parts: the sizes and curves first, the rest after them
  function work(input, send) {
    var q = design(input), o = q.o, second, angles = [], t, slant;
    if (q.problem) { send({ problem: q.problem, last: true }); return; }
    second = function (a) { return secondBeam(q.p, o.lattice, a); };
    slant = o.theta || 45;
    send({
      p: q.p, d: q.d, w: q.w, gap: o.gap, apart: apart(o.shape, q.d, q.w, q.p, o.lattice), metal: Math.abs((o.holes ? 1 : 0) - area(o.shape, q.d, q.w) / q.s.A), lam: o.lam, second: second(o.theta), ahead: second(0),
      straight: sweep(q, 0, 181), slant: second(slant) > o.freq ? sweep(q, slant, 181) : null, angle: slant, here: point(q, o.freq, o.theta), other: input.other ? point(q, input.other, o.theta) : null, differ: differ(o, o.theta), last: false
    });
    for (t = 0; t <= STEER; t += 2.5) if (second(t) > o.freq) angles.push(point(q, o.freq, t));
    var far = [];
    if (input.other) for (t = 0; t <= STEER; t += 2.5) far.push(point(q, input.other, t));
    send({
      rows: [0, 30, 45, 60].concat([0, 30, 45, 60].indexOf(o.theta) < 0 ? [o.theta] : []).sort(function (a, b) { return a - b; }).map(function (a) { var b = second(a) > o.freq ? foundAt(o, q.s, a) : null; return { theta: a, te: b && b[0], tm: b && b[1], beam: !b }; }),
      angles: angles, far: far, tolerance: tolerance(q, 0.02), last: true
    });
  }

  var api = {
    C0: C0, SHAPES: SHAPES, STRIPS: STRIPS, BOARDS: BOARDS, STEER: STEER, bessel: bessel, spherical: spherical, groups: groups, look: look, Surface: Surface, outline: outline, area: area, apart: apart, usual: usual,
    bands: bands, first: first, secondBeam: secondBeam, differ: differ, design: design, middle: middle, foundAt: foundAt, axial: axial, point: point, sweep: sweep, tolerance: tolerance, work: work
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else if (typeof document === 'undefined') root.onmessage = function (m) { work(m.data.o, function (r) { root.postMessage({ id: m.data.id, result: r }); }); };             // in the background thread
  else root.FssSurface = api;
})(typeof self !== 'undefined' ? self : this);
