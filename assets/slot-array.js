// Slotted waveguide antennas for SLOT.html: finds the slots, and estimates S11, gain and pattern.
// Nothing here touches the page, so every function can be tested on its own. The Python tool on that page uses the same formulas.
// Lengths are in millimetres, frequencies in GHz, angles in degrees, unless a comment says otherwise.
//
// The waveguide lies along z: x runs across its broad side and y across its narrow side. The open end is at z = 0, the closed end at z = length.
// A slot is { position, tilt, depth, width }. Position is measured from the outside of the closed end, depth from the outside of the narrow wall.
//
// Sources:
//   Slot in the narrow wall: A. F. Stevenson, "Theory of slots in rectangular wave-guides", J. Appl. Phys. 19, 1948.
//   Its correction and the length at resonance: fitted to about 100 full-wave simulations of a slot in an endless row.
//   Sidelobes: A. T. Villeneuve, "Taylor patterns for discrete arrays", IEEE Trans. Antennas Propag. 32, 1984.
(function (root) {
  'use strict';

  var C0 = 299.792458, RAD = Math.PI / 180;   // speed of light, mm x GHz

  // What the simulations covered, in wavelengths and degrees
  var RANGE = { a: [0.62, 0.955], ratio: [0.40, 0.505], wall: [0.012, 0.11], width: [0.02, 0.08], tilt: [0, 40] };
  /*FIT*/
  var LENGTH = [0.5276, 0.1684, -0.9096, 2.846, -1.375, 0.9087, 0.04129, 0.1208, 0.9629, -0.00388, -0.03219, -0.4885, 0.5492, -0.2139, -0.4668, -0.2911, 0.9901, -1.125, -0.1064];
  var G = [0.06777, 0.4843, 3.481, -6.522, -9.419, 1.68, 0.6951, -0.7684, 2.23, 0.9989, 16.15, 1.323, -2.968, -59.79, 3.677];
  var SHARP = [3.414, -2.115, 8.354, 7.82, -29.88, 0.09752, -0.8146, -0.1667, -0.4872, 3.841, -14.4, -2.587, 0.1549];
  var CUT = [0.004684, 0.1917, 0.008882, -0.04008, -0.02198];
  // Directivity across the waveguide (1, outside width and height in wavelengths), and power and directivity of the field across it.
  // From simulations of the cross-section and of twelve complete antennas
  var ACROSS = [1.70, -0.21, 4.59], CROSS = [1.67, 6.0, 2.05];
  /*END*/

  function clip(v, r) { return Math.min(Math.max(v, r[0]), r[1]); }
  function dot(c, v) { for (var s = 0, i = 0; i < c.length; i++) s += c[i] * v[i]; return s; }

  // One slot among equal neighbours. Sizes in wavelengths. length: slot length at resonance, along the inside faces.
  // g: conductance at resonance, relative to the waveguide. sharp: how fast it falls out of resonance. b: what every cut adds.
  function slotData(a, b, wall, width, tilt) {
    var x = clip(a, RANGE.a) - 0.75, r = Math.log(clip(b / a, [0.40, 0.50]) / 0.4444), t = clip(wall, RANGE.wall), w = clip(width, [0.02, 0.10]) - 0.05;
    var T = Math.pow(Math.sin(clip(Math.abs(tilt), RANGE.tilt) * RAD), 2), lw = Math.log((w + 0.05) / 0.05);
    var k = Math.exp(dot(G, [1, x, x * x, t, t * t, r, w, T, T * T, x * T, x * t, x * r, t * T, t * w, w * T]));
    var s = Math.sin(tilt * RAD), q = Math.sqrt(1 - 0.25 / (a * a));
    return {
      length: dot(LENGTH, [1, x, x * x, x * x * x, t, t * t, r, w, w * w, T, T * T, x * T, t * T, x * t, x * r, w * T, x * w, t * w, r * T]),
      g: k * 30 / (73 * Math.PI) / (q * a * a * a * b) * Math.pow(s * Math.cos(Math.PI / 2 * q * s) / (1 - q * q * s * s), 2),
      sharp: Math.exp(dot(SHARP, [1, x, x * x, t, t * t, r, lw, lw * lw, T, x * T, t * T, lw * t, lw * T])),
      b: dot(CUT, [1, w, w * w, x, t])
    };
  }

  // ---------- design ----------

  // Amplitude of every slot for sidelobes this many dB below the main beam. 0: all equal
  function taper(n, sidelobes) {
    var c = [1], i, p;
    if (!sidelobes || n < 3) { for (c = [], i = 0; i < n; i++) c.push(1); return c; }
    var R = Math.pow(10, sidelobes / 20), x0 = Math.cosh(Math.acosh(R) / (n - 1));
    function zero(p) { return 2 * Math.acos(Math.cos((2 * p - 1) * Math.PI / (2 * (n - 1))) / x0); }
    var near = n > 8 ? 4 : n, stretch = n > 8 ? 2 * Math.PI * near / n / zero(near) : 1;
    function times(q) {                       // product of two polynomials
      var o = [];
      for (var i = 0; i < c.length + q.length - 1; i++) { o.push(0); for (var j = 0; j < q.length; j++) if (i - j >= 0 && i - j < c.length) o[i] += c[i - j] * q[j]; }
      c = o;
    }
    for (p = 1; p <= Math.floor((n - 1) / 2); p++) times([1, -2 * Math.cos(p < near ? stretch * zero(p) : 2 * Math.PI * p / n), 1]);
    if (n % 2 === 0) times([1, 1]);
    var top = Math.max.apply(null, c);
    return c.map(function (v) { return v / top; });
  }

  function halve(lo, hi, below) {              // the border between where below() is true and where it is not
    for (var i = 0; i < 40; i++) { var m = (lo + hi) / 2; if (below(m)) lo = m; else hi = m; }
    return lo;
  }

  // Tilt and depth for these amplitudes, or null when a slot would have to be tilted too far
  function solve(f, amp, a, b, wall, width) {
    var lam = C0 / f, A = a / lam, B = b / lam, t = wall / lam, w = width / lam, hi = RANGE.tilt[1];
    function at(q) { return slotData(A, B, t, w, q); }
    function fits(q) { return at(q).length - B / Math.cos(q * RAD) >= 0.004; }   // a tilted slot is taller, but must not be longer than at resonance
    if (!fits(0.5)) return null;
    if (!fits(hi)) hi = halve(0.5, hi, fits);
    var top = at(hi).g, tilt = amp.map(function () { return 0; });
    for (var k = 0; k < 12; k++) {
      var g = amp.map(function (v, i) { return Math.pow(v / Math.cos(tilt[i] * RAD), 2); }), sum = g.reduce(function (s, v) { return s + v; }, 0);
      if (Math.max.apply(null, g) / sum > top) return null;
      tilt = g.map(function (v) { return halve(0.5, hi, function (q) { return at(q).g < v / sum; }); });
    }
    var d = tilt.map(at), num = 0, den = 0;
    d.forEach(function (q) { num += q.b; den += q.g * q.sharp; });
    return tilt.map(function (q, i) { return { tilt: q, depth: wall + Math.max((d[i].length + num / den) * lam - b / Math.cos(q * RAD), 0.004 * lam) / 2 }; });
  }

  // o: { f, a, b, wall, width, n, sidelobes }. Returns the antenna, or { problem } and, when more slots would help, { need }
  function design(o) {
    var lam = C0 / o.f, i, r = solve(o.f, taper(o.n, o.sidelobes), o.a, o.b, o.wall, o.width);
    if (!r) {
      for (i = o.n + 1; i <= 100; i++) if (solve(o.f, taper(i, o.sidelobes), o.a, o.b, o.wall, o.width)) return { need: i };
      return { need: 0 };
    }
    var lg = lam / Math.sqrt(1 - Math.pow(lam / 2 / o.a, 2));
    return {
      f: o.f, a: o.a, b: o.b, wall: o.wall, guideWavelength: lg, spacing: lg / 2, length: o.wall + lg / 4 + o.n * lg / 2,
      slots: r.map(function (q, i) { return { position: o.wall + lg / 4 + i * lg / 2, tilt: i % 2 ? -q.tilt : q.tilt, depth: q.depth, width: o.width }; })
    };
  }

  // ---------- S11, gain and pattern ----------

  // Every slot is an admittance across the waveguide, which ends in a short circuit. d is an antenna as design() returns it.
  // Returns the reflection (size), and the wave of every slot for an incoming wave of 1, as [real, imaginary]
  function excite(d, f) {
    var lam = C0 / f, beta = 2 * Math.PI / lam * Math.sqrt(1 - Math.pow(lam / 2 / d.a, 2)), V = [0, 0], I = [1, 0], at = 0, out = [];
    d.slots.forEach(function (s) {
      var p = beta * (s.position - d.wall - at), c = Math.cos(p), n = Math.sin(p), q = slotData(d.a / lam, d.b / lam, d.wall / lam, s.width / lam, s.tilt);
      at = s.position - d.wall;
      var v = [V[0] * c - I[1] * n, V[1] * c + I[0] * n];
      I = [I[0] * c - V[1] * n, I[1] * c + V[0] * n]; V = v;
      var x = q.sharp * ((d.b / Math.cos(s.tilt * RAD) + 2 * (s.depth - d.wall)) / lam - q.length), m = 1 + x * x, h = [1 / m, -x / m], y = [q.g * h[0], q.g * h[1] + q.b];
      var e = Math.sqrt(q.g) * (s.tilt < 0 ? -1 : 1);
      out.push([e * (V[0] * h[0] - V[1] * h[1]), e * (V[0] * h[1] + V[1] * h[0])]);
      I = [I[0] + V[0] * y[0] - V[1] * y[1], I[1] + V[0] * y[1] + V[1] * y[0]];
    });
    var w = [(V[0] + I[0]) / 2, (V[1] + I[1]) / 2], m = w[0] * w[0] + w[1] * w[1];
    return {
      s11: Math.sqrt((Math.pow(V[0] - I[0], 2) + Math.pow(V[1] - I[1], 2)) / 4 / m),
      waves: out.map(function (e) { return [(e[0] * w[0] + e[1] * w[1]) / m, (e[1] * w[0] - e[0] * w[1]) / m]; })
    };
  }

  // Gain as a ratio, reflection included, in the plane through the waveguide and the slots. angles from the front, positive towards the closed end.
  // co: the wanted part, with the field along the waveguide. cross: the part with the field across it
  function pattern(d, angles, f) {
    f = f || d.f;
    var lam = C0 / f, e = excite(d, f).waves, power = 0, pc = 0, px = 0, z = d.slots.map(function (s) { return -s.position / lam; });
    var fc = [], fx = [];
    e.forEach(function (v, i) {
      var c = Math.cos(d.slots[i].tilt * RAD), s = Math.sin(d.slots[i].tilt * RAD), m = v[0] * v[0] + v[1] * v[1];
      power += m; pc += m * c * c; px += m * s * s; fc.push([v[0] * c, v[1] * c]); fx.push([v[0] * s, v[1] * s]);
    });
    function wave(amp, u) {
      for (var re = 0, im = 0, i = 0; i < amp.length; i++) {
        var p = 2 * Math.PI * u * z[i], c = Math.cos(p), s = Math.sin(p);
        re += amp[i][0] * c - amp[i][1] * s; im += amp[i][0] * s + amp[i][1] * c;
      }
      return re * re + im * im;
    }
    var n = 2 * Math.max(150, Math.ceil(8 * Math.abs(z[z.length - 1] - z[0]))), sc = 0, sx = 0, h = 2 / n;
    for (var i = 0; i <= n; i++) {             // Simpson's rule over the sine of the angle
      var u = -1 + i * h, k = (i === 0 || i === n ? 1 : i % 2 ? 4 : 2) * h / 3;
      sc += k * wave(fc, u); sx += k * wave(fx, u) * (1 - u * u);
    }
    var other = px / pc * (CROSS[0] + CROSS[1] * (clip(d.b / d.a, [0.40, 0.50]) - 0.4444)), W = (d.a + 2 * d.wall) / lam, H = (d.b + 2 * d.wall) / lam;
    var kc = 2 * (ACROSS[0] + ACROSS[1] * W + ACROSS[2] * H) * power / (1 + other) / sc, kx = sx > 0 ? 2 * CROSS[2] * power * other / (1 + other) / sx : 0, co = [], cross = [];
    angles.forEach(function (q) { var u = Math.sin(q * RAD); co.push(kc * wave(fc, u)); cross.push(kx * wave(fx, u) * (1 - u * u)); });
    return { co: co, cross: cross };
  }

  // Lowest and highest frequency around the design frequency with S11 below -10 dB, or null
  function band(d) {
    var lim = Math.pow(10, -0.5);
    function ok(f) { return excite(d, f).s11 <= lim; }
    if (!ok(d.f)) return null;
    return [-1, 1].map(function (sign) {
      var end = sign < 0 ? Math.max(0.8 * d.f, 1.02 * C0 / 2 / d.a) : Math.min(1.2 * d.f, 0.99 * C0 / d.a), step = 0.0005 * d.f * sign, p = d.f;
      while ((p + step - end) * sign < 0 && ok(p + step)) p += step;
      return halve(p, p + step, ok);
    });
  }

  function db(v) { return 10 * Math.log10(Math.max(v, 1e-9)); }

  // Main figures at the design frequency
  function summary(d) {
    var x = [], i, j;
    for (i = 0; i <= 3600; i++) x.push(-90 + i * 0.05);
    var p = pattern(d, x), co = p.co, top = 0, side = 0, edge = [];
    co.forEach(function (v, k) { if (v > co[top]) top = k; });
    [-1, 1].forEach(function (s) {
      for (j = top; j > 0 && j < 3600 && co[j] > co[top] / 2; j += s);
      edge.push(x[j] - s * (co[top] / 2 - co[j]) / (co[j - s] - co[j]) * 0.05);
      while (j > 0 && j < 3600 && co[j + s] <= co[j]) j += s;
      for (; j >= 0 && j <= 3600; j += s) side = Math.max(side, co[j]);
    });
    var c = p.cross.indexOf(Math.max.apply(null, p.cross));
    return {
      s11: excite(d, d.f).s11, gain: db(co[top]), beamwidth: edge[1] - edge[0], across: 139 - 115 * (d.b + 2 * d.wall) * d.f / C0,
      sidelobes: db(side / co[top]), cross: db(p.cross[c] / co[top]), crossAngle: Math.abs(x[c])
    };
  }

  // ---------- files ----------

  function short(v, n) { return String(Number(v.toFixed(n))); }
  function slotText(slots) {
    return slots.map(function (s) { return [short(s.position, 3), short(s.tilt, 2), short(s.depth, 3), short(s.width, 3)].join(' ') + '\n'; }).join('');
  }

  // Closed surface of the metal as triangles that meet corner to corner. Every slot goes through the wall
  function mesh(d) {
    var A = d.a / 2, B = d.b / 2, t = d.wall, X = A + t, Y = B + t, L = d.length, E = L - t, out = [];
    var cuts = d.slots.map(function (s) {
      var k = Math.tan(s.tilt * RAD), h = s.width / 2 / Math.cos(s.tilt * RAD), z = L - s.position;
      return { lo: function (y) { return z + y * k - h; }, hi: function (y) { return z + y * k + h; }, x: X - s.depth };
    }).sort(function (p, q) { return p.lo(0) - q.lo(0); });
    // A flat face with its corners in order, anticlockwise as seen from outside, or clockwise with turn
    function face(p, turn) {
      for (var i = 1; i < p.length - 1; i++) { var q = turn ? [p[0], p[i + 1], p[i]] : [p[0], p[i], p[i + 1]]; out.push(q[0], q[1], q[2]); }
    }
    [[X, Y, L, false], [A, B, E, true]].forEach(function (s) {        // outside, then the hollow
      var x = s[0], y = s[1], end = s[2], turn = s[3], stops = [{ z: function () { return 0; }, x: x }];
      cuts.forEach(function (c) { stops.push({ z: c.lo, x: c.x }, { z: c.hi, x: c.x }); });
      stops.push({ z: function () { return end; }, x: x });
      for (var i = 0; i < stops.length - 1; i++) {
        var p = stops[i], q = stops[i + 1], slot = i % 2 === 1;
        face([[-x, -y, p.z(-y)], [-x, -y, q.z(-y)], [-x, y, q.z(y)], [-x, y, p.z(y)]], turn);               // back
        if (!slot) face([[x, -y, p.z(-y)], [x, y, p.z(y)], [x, y, q.z(y)], [x, -y, q.z(-y)]], turn);       // front, between the slots
        [1, -1].forEach(function (k) {                                                                         // the two broad sides
          var u = k * y, a = p.z(u), b = q.z(u), f = turn !== (k < 0);
          if (slot) { face([[-x, u, a], [-x, u, b], [p.x, u, b], [p.x, u, a]], f); return; }
          // The corners of the slots lie on the borders of this strip, so it is split there
          var m = Math.min(p.x, q.x, x), w = [[-x, u, a], [-x, u, b], [q.x, u, b], [p.x, u, a]];
          face(w, f);
          if (p.x < x && q.x < x) face([[p.x, u, a], [q.x, u, b], [x, u, b], [x, u, a]], f);
          else if (q.x < x) face([[x, u, a], [q.x, u, b], [x, u, b]], f);
          else if (p.x < x) face([[p.x, u, a], [x, u, b], [x, u, a]], f);
        });
      }
    });
    face([[-X, -Y, L], [X, -Y, L], [X, Y, L], [-X, Y, L]]); face([[-A, -B, E], [A, -B, E], [A, B, E], [-A, B, E]], true);       // closed end
    [[-1, -1], [1, -1], [1, 1], [-1, 1]].forEach(function (c, i, all) {                                                        // ring at the open end
      var n = all[(i + 1) % 4];
      face([[c[0] * X, c[1] * Y, 0], [c[0] * A, c[1] * B, 0], [n[0] * A, n[1] * B, 0], [n[0] * X, n[1] * Y, 0]]);
    });
    cuts.forEach(function (c) {                                                                                               // walls of the slots
      [c.lo, c.hi].forEach(function (z, k) {
        var P = [[c.x, -Y], [X, -Y], [X, Y], [c.x, Y], [c.x, B], [A, B], [A, -B], [c.x, -B]].map(function (q) { return [q[0], q[1], z(q[1])]; });
        [[0, 1, 6], [0, 6, 7], [1, 2, 5], [1, 5, 6], [2, 3, 4], [2, 4, 5]].forEach(function (q) { face(q.map(function (i) { return P[i]; }), k === 1); });
      });
      [[B, Y], [-Y, -B]].forEach(function (y) { face([[c.x, y[0], c.lo(y[0])], [c.x, y[1], c.lo(y[1])], [c.x, y[1], c.hi(y[1])], [c.x, y[0], c.hi(y[0])]]); });
    });
    var pos = new Float32Array(out.length * 3);
    out.forEach(function (p, i) { pos[i * 3] = p[0]; pos[i * 3 + 1] = p[1]; pos[i * 3 + 2] = p[2]; });
    return pos;
  }

  var api = { C0: C0, RANGE: RANGE, slotData: slotData, taper: taper, design: design, excite: excite, pattern: pattern, band: band, summary: summary, slotText: slotText, mesh: mesh, db: db };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.SlotArray = api;
})(this);
