// Ground plane, dipole, J-pole and collinear antenna for SIMPLE.html: finds the lengths, then works out SWR and gain. Needs wire-solver.js.
// Nothing here touches the page, so every function can be tested on its own. The page runs this file in a background thread (worker).
// The Python tool on that page works in the same way. Sizes are in mm and frequencies in MHz. The antennas stand upright along z.
//
// Ground plane: one wire up and 3 to 8 wires down at a slope, all of the same length, with the length that takes the reactance out of the input.
// Dipole:       the same for a straight wire that is fed in its middle.
// J-pole:       half a wave that is fed at its lower end by a quarter wave of two wires, closed at the bottom. The place of the cable gives 50 ohm.
// Collinear:    2 to 4 straight parts of 0.53 wavelengths on a J. Hairpins between them turn the phase round, so that all parts work together.
(function (root) {
  'use strict';
  var W = typeof module !== 'undefined' && module.exports ? require('./wire-solver.js') : root.WireSolver;
  if (!W) { root.importScripts('wire-solver.js?v=1'); W = root.WireSolver; }
  var PI = Math.PI, SIGMA = 5.8e7, PART = 0.53, LEAD = 0.5;            // copper (S/m), straight parts of the collinear antenna (wavelengths), radius of the cable ends (mm)
  var RANGE = { freq: [50, 3000], wire: [0.0006, 0.014], coat: [3, 0.024], radials: [3, 8], slope: [0, 60], parts: [2, 4] };

  function round(v) { return Math.floor(v + 0.5); }
  function usualWire(f) { return f < 100 ? 6 : f < 300 ? 4 : f < 1500 ? 2 : f < 2500 ? 1.5 : 1; }
  // Smallest and largest distance of the two wires of a J, from middle to middle. Thin wires far apart cannot match a collinear antenna
  function gaps(lam, d, outer, kind) { return [Math.max(2.2 * d, 1.3 * outer), kind === 2 ? 0.05 * lam : Math.min(0.05 * lam, 8 * d)]; }
  function usualGap(lam, d, outer) { var g = Math.max(Math.min(5 * d, 0.035 * lam), 2.5 * d, 1.6 * outer); return g >= 5 ? round(g) : round(2 * g) / 2; }

  // ---------- the wires. k: frequency over the design frequency ----------

  function options(d, k) { return { coat: d.coat ? [d.coat / 2 / d.lam * k, d.eps] : null, loss: Math.sqrt(PI * d.f * k * 1e6 * 4e-7 * PI / SIGMA) }; }

  // Ground plane (kind 0) or dipole (kind 1) with the electrical length l
  function plain(d, kind, l, k) {
    var n = new W.Network(), a = d.a * k, i;
    if (kind === 1) { n.line([0, 0, -l * k], [0, 0, l * k], 14, a); }
    else {
      var q = d.slope * PI / 180, c = l * k * Math.cos(q), s = l * k * Math.sin(q);
      n.line([0, 0, 0], [0, 0, l * k], 7, a);
      for (i = 0; i < d.radials; i++) { var p = 2 * PI * i / d.radials; n.line([0, 0, 0], [c * Math.cos(p), c * Math.sin(p), -s], 7, a); }
    }
    var w = new W.Wires(n, options(d, k)); w.drive([n.node([0, 0, 0])]); return w;
  }

  // J with the straight parts `up` and hairpins between them
  function jay(d, up, pins, stub, tap, k) {
    var n = new W.Network(), a = d.a * k, g = d.gap / d.lam * k, s = stub * k, t = tap * k, low = d.kind === 2 ? 1 : d.coat ? 2 : 3, z = s;
    n.line([0, 0, t], [0, 0, s], 7, a);
    up.forEach(function (l, i) {
      n.line([0, 0, z], [0, 0, z + l * k], W.count(l), a); z += l * k;
      if (i < pins.length) { var h = pins[i] * k; n.line([0, 0, z], [0, h, z], 6, a); n.line([0, h, z], [0, h, z + g], 1, a); n.line([0, h, z + g], [0, 0, z + g], 6, a); z += g; }
    });
    n.line([0, 0, t], [0, 0, 0], low, a); n.line([0, 0, 0], [g, 0, 0], 1, a); n.line([g, 0, 0], [g, 0, t], low, a); n.line([g, 0, t], [g, 0, s], 7, a); n.line([0, 0, t], [g, 0, t], 2, d.lead / d.lam * k, false);
    var w = new W.Wires(n, options(d, k)); w.drive([n.node([g / 2, 0, t])]); return w;
  }

  // First place where f changes from minus to plus (steps, then regula falsi, Illinois variant)
  function zero(f) {
    var q = 0.16, b = f(q), p = q, a = b, side = 0, m = q;
    while (b < 0 && q < 0.3) { p = q; a = b; q += 0.02; b = f(q); }
    for (var i = 0; i < 60; i++) {
      m = (p * b - q * a) / (b - a);
      var c = f(m);
      if (Math.abs(c) < 1e-8) break;
      if (c < 0) { p = m; a = c; if (side < 0) b /= 2; side = -1; } else { q = m; b = c; if (side > 0) a /= 2; side = 1; }
    }
    return m;
  }

  // Gain at an angle from the vertical, averaged all around
  function mean(w, theta) { var s = 0; for (var i = 0; i < 8; i++) s += w.gain(theta, i * PI / 4); return s / 8; }

  // ---------- the lengths ----------

  // o: { kind (0 ground plane, 1 dipole, 2 J-pole, 3 collinear), f, wire, coat (diameter over the insulation or 0), eps, radials, slope, gap, parts }
  function design(o) {
    var d = {}, k;
    for (k in o) d[k] = o[k];
    d.lam = W.C0 / o.f; d.a = o.wire / 2 / d.lam; d.lead = Math.min(LEAD, o.wire / 2); d.stub = d.tap = d.hairpin = d.top = 0; d.pins = []; d.up = [];
    if (o.kind < 2) {
      d.gap = o.kind ? Math.min(15, Math.max(2, round(0.015 * d.lam))) : 0;                                 // dipole: between the two halves
      d.length = (zero(function (l) { return plain(d, o.kind, l, 1).z[1]; }) - W.tip(d.a)) * d.lam;
      return d;
    }
    var start = [], up = [], pins = [], i;
    if (o.kind === 2) {                                 // half a wave: as long as a dipole without reactance
      up = [2 * zero(function (l) { return plain(d, 1, l, 1).z[1]; })];
      [0.18, 0.195, 0.21, 0.225, 0.24, 0.255, 0.27].forEach(function (s) { [0.018, 0.035].forEach(function (t) { start.push([s, t]); }); });
    } else {
      for (i = 0; i < o.parts; i++) up.push(PART);
      var lo = 0.10, hi = 0.29, q = (Math.sqrt(5) - 1) / 2, gain = function (h) { return mean(jay(d, up, up.slice(1).map(function () { return h; }), 0.27, 0.04, 1), PI / 2); }, u = hi - q * (hi - lo), v = lo + q * (hi - lo), gu = gain(u), gv = gain(v);
      for (i = 0; i < 9; i++) {                         // the hairpins that give the most gain towards the horizon
        if (gu > gv) { hi = v; v = u; gv = gu; u = hi - q * (hi - lo); gu = gain(u); } else { lo = u; u = v; gu = gv; v = lo + q * (hi - lo); gv = gain(v); }
      }
      pins = up.slice(1).map(function () { return (lo + hi) / 2; });
      [0.235, 0.26, 0.285, 0.315, 0.35, 0.39].forEach(function (s) { [0, 0.035].forEach(function (t) { start.push([s, Math.max(0.02, s - 0.225) + t]); }); });
    }
    d.up = up; d.pins = pins;
    function miss(s, t) { return W.reflection(jay(d, up, pins, s, t, 1).z); }
    function size(m) { return Math.sqrt(m[0] * m[0] + m[1] * m[1]); }
    var order = start.map(function (s) { return [size(miss(s[0], s[1])), s]; }).sort(function (a, b) { return a[0] - b[0]; }), best = null;
    for (i = 0; i < 5; i++) { best = newton(order[i][1]); if (size(best[1]) < 0.02) break; }
    if (!(size(best[1]) < 0.02)) { d.problem = 'No good match for these sizes. Try another distance of the two wires or another thickness.'; return d; }

    function newton(x) {
      var m = miss(x[0], x[1]), e = 1e-5;
      for (var n = 0; n < 40 && size(m) >= 1e-6; n++) {
        var p = miss(x[0] + e, x[1]), r = miss(x[0], x[1] + e), a = (p[0] - m[0]) / e, b = (r[0] - m[0]) / e, c = (p[1] - m[1]) / e, f = (r[1] - m[1]) / e, D = a * f - b * c, s = [-(f * m[0] - b * m[1]) / D, -(a * m[1] - c * m[0]) / D], t = Math.min(1, 0.03 / Math.max(Math.abs(s[0]), Math.abs(s[1]))), y, w;
        for (;;) {
          y = [x[0] + t * s[0], x[1] + t * s[1]];
          w = y[0] > 0.12 && y[0] < 0.48 && y[1] > 0.004 && y[1] < y[0] - 0.05 ? miss(y[0], y[1]) : [9, 0];
          if (size(w) < size(m) || t < 1e-3) break;
          t /= 2;
        }
        if (!(size(w) < size(m))) break;
        x = y; m = w;
      }
      return [x, m];
    }
    d.stub = best[0][0] * d.lam; d.tap = best[0][1] * d.lam; d.hairpin = (pins[0] || 0) * d.lam; d.top = (up[up.length - 1] - W.tip(d.a)) * d.lam;
    d.length = up.reduce(function (s, l) { return s + l * d.lam; }, 0) - W.tip(d.a) * d.lam + pins.length * d.gap + d.stub;
    return d;
  }

  // Currents at a frequency
  function at(d, f) {
    var k = f / d.f, shift = W.tip(d.a * k) / k - W.tip(d.a);           // the ends act a little different at other frequencies
    if (d.kind < 2) return plain(d, d.kind, d.length / d.lam + W.tip(d.a) + shift, k);
    var up = d.up.slice(); up[up.length - 1] += shift; return jay(d, up, d.pins, d.stub / d.lam, d.tap / d.lam, k);
  }

  // ---------- results ----------

  // SWR, impedance and gain towards the horizon (dBi, average all around)
  function figures(d, f, w) { w = w || at(d, f); return { f: f, swr: W.swr(w.z), z: w.z, gain: W.decibel(mean(w, PI / 2)) }; }
  // Heights above the horizon from -90 to 90 degrees, gain in dBi, average all around
  function pattern(w, step) { var o = { x: [], gain: [] }; for (var e = -90; e <= 90; e += step) { o.x.push(e); o.gain.push(W.decibel(mean(w, (90 - e) * PI / 180))); } return o; }
  function summary(d, w) {
    var o = figures(d, d.f, w), lo = 1e9, hi = 0, p = pattern(w, 1), i, g;
    for (i = 0; i < 24; i++) { g = w.gain(PI / 2, i * PI / 12); lo = Math.min(lo, g); hi = Math.max(hi, g); }
    o.uneven = W.decibel(hi) - W.decibel(lo); o.best = -99;
    p.x.forEach(function (e, n) { if (p.gain[n] > o.best) { o.best = p.gain[n]; o.at = e; } });
    return o;
  }
  // Frequencies around the design frequency: 15 % to both sides, 7.5 % for J-pole and collinear
  function sweep(d) { var o = []; for (var i = -15; i <= 15; i++) o.push(d.f * (1 + (d.kind < 2 ? 0.01 : 0.005) * i)); return o; }

  // Highest SWR between two frequencies
  function worst(d, band) { var m = 1; for (var i = 0; i <= 8; i++) m = Math.max(m, W.swr(at(d, band[0] + (band[1] - band[0]) * i / 8).z)); return m; }

  // ---------- for the workshop ----------

  function height(d) { return d.kind === 0 ? d.length * (1 + Math.sin(d.slope * PI / 180)) : d.kind === 1 ? 2 * d.length : d.length; }
  function bend(d) { return Math.min(1.5 * (d.coat || d.wire), d.gap / 2); }          // radius to the middle of the wire
  // J-pole and collinear: corners of the wire, from the end of the short wire to the top
  function corners(d) {
    var P = [[d.gap, 0, d.stub], [d.gap, 0, 0], [0, 0, 0]], z = d.stub;
    for (var i = 0; i < d.pins.length; i++) { z += d.up[i] * d.lam; P.push([0, 0, z], [0, d.hairpin, z], [0, d.hairpin, z + d.gap], [0, 0, z + d.gap]); z += d.gap; }
    P.push([0, 0, z + d.top]); return P;
  }
  // Marks for the middle of every bend, measured along the straight wire from the end of the short part, and the length of the wire
  function bends(d) {
    var P = corners(d), s = 0, out = [], c = (2 - PI / 2) * bend(d), say = ['90° to the side', '90° up'], i;
    function far(p, q) { return Math.sqrt(Math.pow(p[0] - q[0], 2) + Math.pow(p[1] - q[1], 2) + Math.pow(p[2] - q[2], 2)); }
    d.pins.forEach(function () { say.push('90° out, square to the two lower wires', '90° up', '90° back', '90° up'); });
    for (i = 1; i < P.length - 1; i++) { s += far(P[i - 1], P[i]); out.push([s - c * (i - 0.5), say[i - 1]]); }
    return { list: out, wire: s + far(P[P.length - 2], P[P.length - 1]) - c * (P.length - 2) };
  }

  // Works in steps: post({ kind, ... }) for the sizes, the results and the curves. Returns a function that stops it
  function run(o, post) {
    var d, w, rows = [], stopped = false, steps = [
      function () { d = design(o); post({ kind: 'sizes', d: d }); if (d.problem) steps.length = 0; },
      function () { w = at(d, d.f); post({ kind: 'result', d: d, sum: summary(d, w), cut: pattern(w, 2) }); var f = sweep(d); f.forEach(function (v, i) { steps.push(function () { rows.push(figures(d, v)); if (i === f.length - 1) post({ kind: 'curves', d: d, rows: rows, worst: o.band ? worst(d, o.band) : 0 }); }); }); }
    ];
    (function next() { if (stopped || !steps.length) return; steps.shift()(); setTimeout(next, 0); })();
    return function () { stopped = true; };
  }

  var api = { C0: W.C0, RANGE: RANGE, usualWire: usualWire, usualGap: usualGap, gaps: gaps, design: design, at: at, figures: figures, summary: summary, pattern: pattern, sweep: sweep, worst: worst, band: W.band, height: height, bend: bend, corners: corners, bends: bends, run: run };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else if (typeof document === 'undefined') {                          // in the background thread
    var stop = function () {};
    root.onmessage = function (e) { stop(); stop = run(e.data.o, function (m) { m.id = e.data.id; root.postMessage(m); }); };
  } else root.SimpleAntennas = api;
})(typeof self !== 'undefined' ? self : this);
