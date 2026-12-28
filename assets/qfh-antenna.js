// Quadrifilar helix antenna (QFH) with half a turn for QFH.html: finds the sizes of its two loops, then works out gain, axial ratio and SWR. Needs wire-solver.js.
// Nothing here touches the page, so every function can be tested on its own. The page runs this file in a background thread (worker).
// The Python tool on that page works in the same way. Sizes are in mm and frequencies in MHz. The antenna stands upright along z, with the cable at the top, at z = 0.
//
// Two loops of wire stand in each other, a quarter of a turn apart. Each has an arm across the top, two sides that wind half a turn round the mast on their way down,
// and an arm across the bottom. The larger loop is a little too long for the frequency and the smaller one a little too short, so their currents are a quarter of a
// period apart, and the antenna sends circular polarisation. The search changes the heights of both loops until no wave with the wrong sense goes straight up.
(function (root) {
  'use strict';
  var W = typeof module !== 'undefined' && module.exports ? require('./wire-solver.js') : root.WireSolver;
  if (!W) { root.importScripts('wire-solver.js?v=1'); W = root.WireSolver; }
  var PI = Math.PI, SIGMA = 5.8e7, CURVE = 4 / 3 * Math.tan(PI / 8), CUT = 4 * (2 - PI / 2);      // copper (S/m); handle of a cubic curve that is a quarter of a circle; four round bends make a loop shorter by this many radii
  var RANGE = { freq: [50, 3000], wire: [0.0008, 0.01], coat: [3, 0.02], ratio: [0.25, 0.7] };
  var SIZES = [0.6, 0.8, 1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10, 12, 15, 18, 22];                       // usual thicknesses of wire and pipe
  // length of both loops in wavelengths, for ratio - 0.44, ln(radius / 0.0018 wavelengths) and bend radius in hundredths of a wavelength. Start of the search
  var TERMS = [[0, 0, 0], [0, 0, 1], [0, 1, 0], [0, 2, 0], [1, 0, 0], [1, 1, 0], [2, 0, 0], [0, 1, 1], [0, 0, 2], [1, 0, 1], [2, 1, 0], [1, 2, 0]];
  var FIT = [[1.0394, -0.01239, 0.00907, 0.00144, 0.0395, 0.0126, 0.0584, -0.00171, 0.00158, 0.00257, -0.00235, 0.00278], [1.09377, -0.01161, 0.02454, 0.00438, 0.12635, 0.03162, -0.10071, -0.00163, 0.00172, 0.00412, -0.05795, 0.00445]];

  function usualWire(f) { var best = SIZES[0], t = 0.0037 * W.C0 / f; SIZES.forEach(function (d) { if (Math.abs(Math.log(d / t)) < Math.abs(Math.log(best / t))) best = d; }); return best; }
  function usualBend(outer) { return Math.max(1, Math.floor(2 * outer + 0.5)); }
  // Smallest and largest radius of the corners
  function bends(lam, outer, ratio) { return [0.55 * outer, 0.06 * ratio * lam]; }
  function add(a, b, k) { return [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k]; }

  // ---------- one loop ----------

  // height: from the top arm to the bottom arm, width: from side to side, bend: radius of the corners, turn: +1 if the sides wind counter-clockwise on their way down
  // (seen from above), start: angle of the first arm
  function Loop(height, width, bend, turn, start) {
    this.H = height; this.R = width / 2; this.r = bend; this.turn = turn; this.start = start;
    this.S = Math.sqrt(height * height + Math.pow(PI * width / 2, 2)); this.f = bend / this.S;
  }
  // Point on the side, v from 0 (top) to 1 (bottom); direction of the side; direction away from the mast
  Loop.prototype.side = function (v) { var q = this.start + this.turn * PI * v; return [this.R * Math.cos(q), this.R * Math.sin(q), -this.H * v]; };
  Loop.prototype.way = function (v) { var q = this.start + this.turn * PI * v, w = this.turn * PI * this.R / this.S; return [-w * Math.sin(q), w * Math.cos(q), -this.H / this.S]; };
  Loop.prototype.out = function (v) { var q = this.start + this.turn * PI * v; return [Math.cos(q), Math.sin(q), 0]; };
  // Both round corners as cubic curves: four control points each
  Loop.prototype.corners = function () {
    var r = this.r, k = CURVE * r, f = this.f, a = this.out(0), b = this.out(1), A = add(this.side(0), a, -r), B = add(this.side(1), b, -r), E = this.side(f), F = this.side(1 - f);
    return [[A, add(A, a, k), add(E, this.way(f), -k), E], [F, add(F, this.way(1 - f), k), add(B, b, k), B]];
  };
  function curve(c, t) { var u = 1 - t, o = [0, 0, 0]; for (var i = 0; i < 3; i++) o[i] = u * u * u * c[0][i] + 3 * u * u * t * c[1][i] + 3 * u * t * t * c[2][i] + t * t * t * c[3][i]; return o; }
  // The closed loop in straight pieces, from the middle of the top arm. The corners lie a little outside the curve, so that the pieces are as long as the curve
  Loop.prototype.pieces = function (arm, bend, side) {
    var P = [[0, 0, 0]], both = this.corners(), self = this, i, q, n;
    function line(a, b) { for (i = 1; i <= arm; i++) P.push([a[0] + (b[0] - a[0]) * i / arm, a[1] + (b[1] - a[1]) * i / arm, a[2] + (b[2] - a[2]) * i / arm]); }
    function corner(c) {
      var M = [0, 1, 2].map(function (j) { return c[0][j] + c[3][j] - (c[0][j] + (c[1][j] - c[0][j]) / CURVE + c[3][j] - (c[3][j] - c[2][j]) / CURVE) / 2; }), g = PI / 4 / bend;
      for (i = 1; i <= bend; i++) { var p = curve(c, i / bend); P.push(i < bend ? add(M, add(p, M, -1), g / Math.sin(g)) : p); }
    }
    line([0, 0, 0], both[0][0]); corner(both[0]); q = PI * (1 - 2 * this.f) / side / 2; q = q / Math.sin(q);
    for (i = 1; i <= side; i++) { var h = self.side(this.f + (1 - 2 * this.f) * i / side); if (i < side) { h[0] *= q; h[1] *= q; } P.push(h); }
    corner(both[1]); line(both[1][3], [0, 0, -this.H]);
    n = P.length; for (i = n - 2; i > 0; i--) P.push([-P[i][0], -P[i][1], P[i][2]]);
    return P;
  };
  // Length of the wire, all the way round
  Loop.prototype.length = function () { return 4 * this.R + 2 * this.S - CUT * this.r; };

  // ---------- both loops ----------

  // x: heights in wavelengths, k: frequency over the design frequency
  function loops(d, x, k) { return x.map(function (h, i) { return new Loop(h * k, d.ratio * h * k, d.bend / d.lam * k, d.turn, i * d.turn * PI / 2); }); }
  function wires(d, x, k) {
    var net = { nodes: [], pieces: [], radius: [], covered: [] }, feed = [], r = d.bend / d.lam;
    loops(d, x, k).forEach(function (l) {
      function count(least, v, step) { return Math.max(least, Math.ceil(v / step - 1e-9)); }
      var p = l.pieces(count(1, l.R / k - r, 0.03), count(1, PI / 2 * r, 0.009), count(4, l.S / k - 2 * r, 0.03)), o = net.nodes.length;
      feed.push(o); p.forEach(function (q, j) { net.nodes.push(q); net.pieces.push([o + j, o + (j + 1) % p.length]); net.radius.push(d.a * k); net.covered.push(true); });
    });
    var w = new W.Wires(net, { coat: d.coat ? [d.coat / 2 / d.lam * k, d.eps] : null, loss: Math.sqrt(PI * d.f * k * 1e6 * 4e-7 * PI / SIGMA) }); w.drive(feed); return w;
  }
  // Wave with the wrong sense going straight up, over the right one
  function wrong(d, x) {
    var e = wires(d, x, 1).far(0, 0), s = d.hand ? -1 : 1, a = e[0], b = e[1];              // along theta and along phi, as real and imaginary part
    var n = [a[0] + s * b[1], a[1] - s * b[0]], m = [a[0] - s * b[1], a[1] + s * b[0]], q = m[0] * m[0] + m[1] * m[1];
    return [(n[0] * m[0] + n[1] * m[1]) / q, (n[1] * m[0] - n[0] * m[1]) / q];
  }

  // o: { f, wire, coat (diameter over the insulation or 0), eps, ratio (width over height), bend, hand (0 right-hand, 1 left-hand) }
  function design(o) {
    var d = {}, k, i, j;
    for (k in o) d[k] = o[k];
    d.lam = W.C0 / o.f; d.a = o.wire / 2 / d.lam; d.turn = o.hand ? -1 : 1;
    var r = d.bend / d.lam, u = [o.ratio - 0.44, Math.log(d.a / 0.0018), 100 * r], around = 2 * o.ratio + 2 * Math.sqrt(1 + Math.pow(PI * o.ratio / 2, 2)), slow = 1;
    if (o.coat) slow = 1 / Math.sqrt(1 + (1 - 1 / o.eps) * Math.log(o.coat / o.wire) / Math.log(0.044 / d.a));
    function size(v) { return Math.sqrt(v[0] * v[0] + v[1] * v[1]); }
    function most(v) { return Math.max(Math.abs(v[0]), Math.abs(v[1])); }
    var x = FIT.map(function (fit) { return (fit.reduce(function (s, q, n) { return s + q * Math.pow(u[0], TERMS[n][0]) * Math.pow(u[1], TERMS[n][1]) * Math.pow(u[2], TERMS[n][2]); }, 0) * slow + CUT * r) / around; }), e = wrong(d, x);
    for (i = 0; i < 30 && most(e) >= 1e-7; i++) {
      var h = 1e-5, p = wrong(d, [x[0] + h, x[1]]), q = wrong(d, [x[0], x[1] + h]), A = (p[0] - e[0]) / h, B = (q[0] - e[0]) / h, C = (p[1] - e[1]) / h, D = (q[1] - e[1]) / h, t = A * D - B * C, s = [-(D * e[0] - B * e[1]) / t, -(A * e[1] - C * e[0]) / t], y, n;
      k = Math.min(1, 0.01 / most(s));
      for (;;) { y = [x[0] + k * s[0], x[1] + k * s[1]]; n = wrong(d, y); if (size(n) < size(e) || k < 1e-3) break; k /= 2; }
      if (!(size(n) < size(e))) break;
      x = y; e = n;
    }
    var l = x.map(function (v) { return (v * around - CUT * r) / slow; });
    if (!(most(e) <= 1e-3 && l[0] > 0.95 && l[0] < l[1] && l[1] < 1.2)) { d.problem = 'No sizes found for these inputs. Try another thickness or another width.'; return d; }
    d.x = x; d.loops = x.map(function (v, n) { return { H: v * d.lam, W: o.ratio * v * d.lam, start: n * d.turn * PI / 2 }; });
    for (j = 0; j < 2; j++) { var q2 = loop(d, j); d.loops[j].side = q2.S; d.loops[j].length = q2.length(); }
    return d;
  }
  // A loop of a finished design, in mm
  function loop(d, i) { return new Loop(d.loops[i].H, d.loops[i].W, d.bend, d.turn, d.loops[i].start); }
  function at(d, f) { return wires(d, d.x, f / d.f); }

  // ---------- results ----------

  // Gain (ratio) with the right sense and with the wrong one
  function both(d, w, theta, phi) { var c = w.circular(theta, phi); return d.hand ? [c[1], c[0]] : c; }
  // The same for a height above the horizon in degrees, averaged all around
  function mean(d, w, height) { var a = 0, b = 0; for (var i = 0; i < 8; i++) { var c = both(d, w, (90 - height) * PI / 180, i * PI / 4 + 0.2); a += c[0]; b += c[1]; } return [a / 8, b / 8]; }
  // SWR and impedance, gain straight up and 10 degrees above the horizon (dBic), axial ratio straight up (dB)
  function figures(d, f, w) {
    w = w || at(d, f);
    var c = both(d, w, 0, 0), p = Math.sqrt(c[0]), q = Math.sqrt(c[1]);
    return { f: f, swr: W.swr(w.z), z: w.z, gain: W.decibel(c[0]), low: W.decibel(mean(d, w, 10)[0]), axial: 20 * Math.log((p + q) / Math.max(Math.abs(p - q), 1e-9)) / Math.LN10 };
  }
  // Heights above the horizon from -90 to 90 degrees, gain with the right and the wrong sense in dBic, average all around
  function pattern(d, w, step) { var o = { x: [], co: [], cross: [] }; for (var e = -90; e <= 90; e += step) { var c = mean(d, w, e); o.x.push(e); o.co.push(W.decibel(c[0])); o.cross.push(W.decibel(c[1])); } return o; }
  // Adds the beam width, the highest gain downwards and the gain at some heights
  function summary(d, w) {
    var o = figures(d, d.f, w), p = pattern(d, w, 1), i = 90, g = p.co;
    while (g[i] < g[180] - 3) i++;
    o.width = 2 * (180 - (i > 90 ? i - (g[i] - g[180] + 3) / (g[i] - g[i - 1]) : 90)); o.behind = W.decibel(Math.pow(10, g[0] / 10) + Math.pow(10, p.cross[0] / 10)); o.heights = {};
    [0, 10, 20, 30, 45, 60].forEach(function (h) { o.heights[h] = g[90 + h]; });
    return o;
  }
  function sweep(d) { var o = []; for (var i = -15; i <= 15; i++) o.push(d.f * (1 + 0.004 * i)); return o; }
  // Range around f where a value stays below a level. An end outside the calculated range is null
  function band(rows, f, key, level) {
    var i = 0, a, b;
    rows.forEach(function (r, n) { if (Math.abs(r.f - f) < Math.abs(rows[i].f - f)) i = n; });
    if (rows[i][key] > level) return null;
    function edge(p, q) { return p.f + (q.f - p.f) * (level - p[key]) / (q[key] - p[key]); }
    for (a = i; a > 0 && rows[a - 1][key] <= level;) a--;
    for (b = i; b < rows.length - 1 && rows[b + 1][key] <= level;) b++;
    return [a ? edge(rows[a - 1], rows[a]) : null, b < rows.length - 1 ? edge(rows[b], rows[b + 1]) : null];
  }

  // ---------- for the workshop ----------

  // From the middle of the antenna to the end of each top arm
  function gap(d) { return Math.max(0.8 * (d.coat || d.wire), 0.0016 * d.lam); }
  // Middle of the four bends, measured along the straight wire from one end, and the length of the wire
  function marks(d, i) {
    var l = loop(d, i), c = CUT / 4 * d.bend, g = gap(d);
    return { list: [l.R - g, l.R - g + l.S, 3 * l.R - g + l.S, 3 * l.R - g + 2 * l.S].map(function (v, n) { return v - c * (n + 0.5); }), wire: l.length() - 2 * g };
  }

  // Works in steps: post({ kind, ... }) for the sizes, the results and the curves. Returns a function that stops it
  function run(o, post) {
    var d, w, rows = [], stopped = false, steps = [
      function () { d = design(o); post({ kind: 'sizes', d: d }); if (d.problem) steps.length = 0; },
      function () { w = at(d, d.f); post({ kind: 'result', d: d, sum: summary(d, w), cut: pattern(d, w, 2) }); var f = sweep(d); f.forEach(function (v, i) { steps.push(function () { rows.push(figures(d, v)); if (i === f.length - 1) post({ kind: 'curves', d: d, rows: rows }); }); }); }
    ];
    (function next() { if (stopped || !steps.length) return; steps.shift()(); setTimeout(next, 0); })();
    return function () { stopped = true; };
  }

  var api = { C0: W.C0, RANGE: RANGE, usualWire: usualWire, usualBend: usualBend, bends: bends, design: design, loop: loop, curve: curve, at: at, figures: figures, summary: summary, pattern: pattern, sweep: sweep, band: band, gap: gap, marks: marks, run: run };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else if (typeof document === 'undefined') {                          // in the background thread
    var stop = function () {};
    root.onmessage = function (e) { stop(); stop = run(e.data.o, function (m) { m.id = e.data.id; root.postMessage(m); }); };
  } else root.QfhAntenna = api;
})(typeof self !== 'undefined' ? self : this);
