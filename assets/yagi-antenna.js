// Yagi antenna for YAGI.html: finds the sizes, then solves the currents on the rods.
// Nothing here touches the page, so every function can be tested on its own. The Python tool on that page works in the same way.
// Sizes are in mm and frequencies in MHz. The solver works in wavelengths. The time factor is e^(jwt).
//
// Method: thin-wire method of moments with triangle functions on half of every rod, because both halves carry the same current.
// The rods run along z, the boom along x.
//
// Where the numbers come from:
//   DESIGNS was found by searching for the most gain with a 50 ohm input, strongest side lobe -15 dB, lobes behind -20 dB
//   and S11 below -16 dB within 1.5% of the frequency, for rods 0.006 wavelengths thick.
//   tip() and the boom were fitted to full-wave simulations of a single rod. See the page for how they compare with measurements.
(function (root) {
  'use strict';

  var ETA = 376.730313668, C0 = 299792.458, K = 2 * Math.PI, M = 7;

  // Places along the boom in 1/1000 of a wavelength, counted from the driven rod, and electrical lengths in 1/10000:
  // reflector, driven rod, directors
  var DESIGNS = {
    3: [[-254, 0, 168], [4952, 4697, 4191]],
    4: [[-240, 0, 167, 443], [4996, 4701, 4350, 3984]],
    5: [[-199, 0, 101, 335, 630], [4869, 4811, 4511, 4363, 4116]],
    6: [[-232, 0, 141, 396, 740, 1055], [4874, 4748, 4473, 4356, 4242, 4106]],
    7: [[-228, 0, 120, 362, 719, 1091, 1426], [4897, 4778, 4513, 4365, 4263, 4169, 4129]],
    8: [[-238, 0, 123, 372, 707, 1110, 1519, 1834], [4898, 4766, 4506, 4375, 4279, 4147, 4161, 4187]],
    9: [[-242, 0, 116, 356, 701, 1082, 1514, 1911, 2234], [4876, 4777, 4525, 4378, 4287, 4183, 4127, 4154, 4203]],
    10: [[-242, 0, 120, 360, 705, 1093, 1502, 1932, 2341, 2670], [4868, 4784, 4526, 4391, 4285, 4196, 4150, 4094, 4139, 4229]],
    11: [[-250, 0, 127, 370, 725, 1109, 1526, 1944, 2388, 2797, 3141], [4866, 4777, 4523, 4385, 4278, 4195, 4148, 4098, 4069, 4118, 4207]],
    12: [[-225, 0, 107, 339, 683, 1062, 1465, 1886, 2319, 2753, 3172, 3519], [4876, 4826, 4548, 4413, 4298, 4228, 4173, 4123, 4083, 4068, 4103, 4222]],
    13: [[-202, 0, 94, 315, 651, 1023, 1420, 1837, 2268, 2706, 3141, 3564, 3929], [4875, 4881, 4574, 4435, 4318, 4247, 4192, 4143, 4102, 4074, 4068, 4099, 4216]],
    14: [[-211, 0, 100, 322, 662, 1036, 1432, 1847, 2277, 2716, 3159, 3598, 4025, 4396], [4869, 4864, 4577, 4432, 4317, 4247, 4195, 4149, 4106, 4072, 4050, 4050, 4086, 4206]],
    15: [[-218, 0, 106, 329, 670, 1049, 1445, 1857, 2285, 2723, 3168, 3615, 4057, 4488, 4865], [4865, 4845, 4579, 4430, 4315, 4246, 4197, 4154, 4113, 4077, 4048, 4032, 4035, 4072, 4191]],
    16: [[-227, 0, 111, 336, 678, 1059, 1456, 1868, 2293, 2730, 3175, 3625, 4075, 4521, 4956, 5337], [4860, 4832, 4581, 4426, 4313, 4245, 4198, 4157, 4119, 4082, 4050, 4026, 4014, 4020, 4059, 4176]],
    17: [[-236, 0, 116, 346, 688, 1072, 1471, 1882, 2305, 2738, 3188, 3638, 4088, 4538, 4988, 5432, 5812], [4853, 4821, 4581, 4421, 4310, 4243, 4198, 4161, 4124, 4085, 4050, 4029, 4013, 4002, 4004, 4044, 4167]],
    18: [[-246, 0, 123, 359, 702, 1090, 1492, 1903, 2321, 2757, 3207, 3657, 4107, 4557, 5007, 5457, 5907, 6297], [4844, 4801, 4577, 4414, 4306, 4239, 4197, 4163, 4127, 4085, 4052, 4033, 4019, 4007, 3997, 3995, 4027, 4144]],
    19: [[-253, 0, 128, 371, 714, 1105, 1511, 1924, 2339, 2772, 3222, 3672, 4122, 4573, 5023, 5473, 5923, 6373, 6778], [4845, 4786, 4573, 4407, 4301, 4234, 4193, 4163, 4130, 4089, 4055, 4038, 4026, 4017, 4007, 3997, 3989, 4004, 4096]],
    20: [[-250, 0, 128, 371, 712, 1104, 1513, 1929, 2344, 2769, 3219, 3670, 4120, 4570, 5021, 5471, 5921, 6371, 6821, 7232], [4859, 4761, 4570, 4409, 4302, 4232, 4190, 4162, 4134, 4095, 4057, 4041, 4032, 4025, 4017, 4008, 3994, 3977, 3975, 4042]]
  };
  var REF = 0.003;                                     // radius of the rods in the table

  // Limits: MHz, rods, diameter of the rods in wavelengths
  var RANGE = { freq: [50, 3000], rods: [3, 20], rod: [0.001, 0.016] };

  // A solid rod with flat ends acts longer than the thin wire of this solver, by this much at each end. a: radius. All in wavelengths
  function tip(a) { var l = Math.log(a / 0.004); return 0.003748 - 0.001287 * a / 0.004 + 0.001961 * l + 0.000394 * l * l; }

  // ---------- solver ----------

  var X2 = [0.2113248654051871, 0.7886751345948129], W2 = [0.5, 0.5];
  var X4 = [0.06943184420297371, 0.33000947820757187, 0.6699905217924281, 0.9305681557970262], W4 = [0.17392742256872692, 0.3260725774312731, 0.3260725774312731, 0.17392742256872692];

  // Reaction of the functions of two rods, times 1/(j eta), into br and bi (M x M). d: distance, or the radius for a rod with itself
  function pair(hi, hj, d, self, br, bi) {
    var Li = hi / M, Lj = hj / M, fine = self || d < 0.12, X = fine ? X4 : X2, W = fine ? W4 : W2, n = X.length, d2 = d * d, reach = 2.6 * Math.max(Li, Lj), i, j, p, q, a, b, s;
    for (i = 0; i < M * M; i++) br[i] = bi[i] = 0;
    for (p = 0; p < M; p++) for (q = 0; q < M; q++) {
      // sums with G(z - z') + G(z + z') times 1, x', x, x x', and with the difference times 1
      var r00 = 0, i00 = 0, r01 = 0, i01 = 0, r10 = 0, i10 = 0, r11 = 0, i11 = 0, rd = 0, id = 0;
      for (a = 0; a < n; a++) {
        var z = Li * (p + X[a]);
        for (s = 1; s >= -1; s -= 2) {
          var u = s * z - Lj * q, near = self && Math.abs(u - Lj / 2) < reach, fr = 0, fi = 0, gr = 0, gi = 0;
          if (near) {                                  // 1/R exactly, the rest by points
            fr = Math.asinh((Lj - u) / d) + Math.asinh(u / d);
            gr = (Math.sqrt((Lj - u) * (Lj - u) + d2) - Math.sqrt(u * u + d2) + u * fr) / Lj;
          }
          for (b = 0; b < n; b++) {
            var v = Lj * X[b] - u, R = Math.sqrt(v * v + d2), w = W[b] * Lj / R, cr = (Math.cos(K * R) - (near ? 1 : 0)) * w, ci = -Math.sin(K * R) * w;
            fr += cr; fi += ci; gr += cr * X[b]; gi += ci * X[b];
          }
          var o = W[a] * Li / (4 * Math.PI), x = o * X[a];
          r00 += o * fr; i00 += o * fi; r01 += o * gr; i01 += o * gi; r10 += x * fr; i10 += x * fi; r11 += x * gr; i11 += x * gi; rd += s * o * fr; id += s * o * fi;
        }
      }
      var tr = [r00 - r01 - r10 + r11, r01 - r11, r10 - r11, r11], ti = [i00 - i01 - i10 + i11, i01 - i11, i10 - i11, i11];
      rd /= Li * Lj * K; id /= Li * Lj * K;
      for (i = 0; i < 2 && p + i < M; i++) for (j = 0; j < 2 && q + j < M; j++) {
        var k = (p + i) * M + q + j, e = i === j ? 1 : -1;
        br[k] += 2 * (K * tr[2 * i + j] - e * rd); bi[k] += 2 * (K * ti[2 * i + j] - e * id);
      }
    }
  }

  // Solves Z I = V for one V. Both are changed
  function solve(n, Ar, Ai, Br, Bi) {
    var i, j, k, p, t;
    for (k = 0; k < n; k++) {
      var best = -1;
      for (i = k; i < n; i++) { t = Ar[i * n + k] * Ar[i * n + k] + Ai[i * n + k] * Ai[i * n + k]; if (t > best) { best = t; p = i; } }
      if (p !== k) {
        for (j = k; j < n; j++) { t = Ar[k * n + j]; Ar[k * n + j] = Ar[p * n + j]; Ar[p * n + j] = t; t = Ai[k * n + j]; Ai[k * n + j] = Ai[p * n + j]; Ai[p * n + j] = t; }
        t = Br[k]; Br[k] = Br[p]; Br[p] = t; t = Bi[k]; Bi[k] = Bi[p]; Bi[p] = t;
      }
      var dr = Ar[k * n + k] / best, di = -Ai[k * n + k] / best, b = k * n;
      for (i = k + 1; i < n; i++) {
        var a = i * n, xr = Ar[a + k], xi = Ai[a + k], fr = xr * dr - xi * di, fi = xr * di + xi * dr;
        for (j = k + 1; j < n; j++) { var ur = Ar[b + j], ui = Ai[b + j]; Ar[a + j] -= fr * ur - fi * ui; Ai[a + j] -= fr * ui + fi * ur; }
        Br[i] -= fr * Br[k] - fi * Bi[k]; Bi[i] -= fr * Bi[k] + fi * Br[k];
      }
    }
    for (k = n - 1; k >= 0; k--) {
      var sr = Br[k], si = Bi[k];
      for (j = k + 1; j < n; j++) { sr -= Ar[k * n + j] * Br[j] - Ai[k * n + j] * Bi[j]; si -= Ar[k * n + j] * Bi[j] + Ai[k * n + j] * Br[j]; }
      var qr = Ar[k * n + k], qi = Ai[k * n + k], m = qr * qr + qi * qi;
      Br[k] = (sr * qr + si * qi) / m; Bi[k] = (si * qr - sr * qi) / m;
    }
  }

  // Currents for 1 V in the middle of rod 'fed'. x: places, h: electrical half-lengths, a: radius (wavelengths), loss: surface resistance (ohm)
  function currents(x, h, a, loss, fed) {
    var N = x.length, n = N * M, Ar = new Float64Array(n * n), Ai = new Float64Array(n * n), Br = new Float64Array(n), Bi = new Float64Array(n), br = new Float64Array(M * M), bi = new Float64Array(M * M), i, j, p, q;
    for (i = 0; i < N; i++) for (j = i; j < N; j++) {
      pair(h[i], h[j], i === j ? a : Math.abs(x[i] - x[j]), i === j, br, bi);
      for (p = 0; p < M; p++) for (q = 0; q < M; q++) {
        var k = p * M + q, re = -ETA * bi[k], im = ETA * br[k], s = (i * M + p) * n + j * M + q;       // times j eta
        Ar[s] = re; Ai[s] = im;
        if (i !== j) { s = (j * M + q) * n + i * M + p; Ar[s] = re; Ai[s] = im; }
      }
      if (i === j) for (p = 0; p < M; p++) {                                                           // loss in the metal
        var z = 2 * loss / (K * a) * h[i] / M / 6, c = (i * M + p) * (n + 1), own = p ? 4 * z : 2 * z;
        Ar[c] += own; Ai[c] += own;
        if (p + 1 < M) { Ar[c + 1] += z; Ai[c + 1] += z; Ar[c + n] += z; Ai[c + n] += z; }
      }
    }
    Br[fed * M] = 1; solve(n, Ar, Ai, Br, Bi);
    return { x: x, h: h, r: Br, i: Bi, y: [Br[fed * M], Bi[fed * M]] };
  }

  // Gain as a ratio at an angle (radians) from the direction of the directors, in the plane of the rods or across it
  function gain(s, t, across) {
    var sr = 0, si = 0, q = across ? 0 : K * Math.sin(t), c = Math.cos(t);
    for (var i = 0; i < s.x.length; i++) {
      var L = s.h[i] / M, w = q * L / 2, f = Math.abs(w) < 1e-9 ? 1 : Math.sin(w) / w, r = 0, m = 0;
      for (var n = 0; n < M; n++) { var g = L * f * f * Math.cos(L * n * q) * (n ? 2 : 1); r += s.r[i * M + n] * g; m += s.i[i * M + n] * g; }
      var ph = K * s.x[i] * c, a = Math.cos(ph), b = Math.sin(ph);
      sr += r * a - m * b; si += r * b + m * a;
    }
    return ETA * K * K / (4 * Math.PI) * (sr * sr + si * si) * (across ? 1 : c * c) / s.y[0];
  }

  // ---------- one rod alone ----------

  // Reactance in its middle. h: electrical half-length, a: radius (wavelengths)
  function reactance(h, a) { var y = currents([0], [h], a, 0, 0).y; return -y[1] / (y[0] * y[0] + y[1] * y[1]); }
  // Electrical half-length with this reactance
  function lengthFor(x, a) {
    var lo = 0.1, hi = 0.3;
    for (var i = 0; i < 40; i++) { var m = (lo + hi) / 2; if (reactance(m, a) < x) lo = m; else hi = m; }
    return (lo + hi) / 2;
  }

  // ---------- boom ----------

  // How the rods are fixed: 0 boom of wood or plastic, 1 metal boom with the rods above it, 2 through a metal boom and insulated, 3 through it and touching.
  // A metal boom makes a rod act shorter, like a negative reactance (ohm) in its middle. Fitted to finite element simulations with square tubes
  // 0.01 to 0.06 wavelengths wide. a: radius of the rod, boom: width, rise: middle of the rod above the top of the boom (wavelengths)
  function boomShift(mount, a, boom, rise) {
    var l = Math.log(2 * a / boom), s = rise / boom + 0.5;
    return mount ? -ETA * boom * (mount === 1 ? 0.72 / s + 0.083 / (s * s * s) - 3.77 * boom / s : mount === 2 ? 0.993 - 0.139 * l - 7.95 * boom : 1.215 - 0.666 * l - 10.82 * boom) : 0;
  }
  // Electrical half-length to cut, so that the rod on its boom acts like one of half-length h without
  function withBoom(h, a, mount, boom, rise) { return mount ? lengthFor(reactance(h, a) - boomShift(mount, a, boom, rise), a) : h; }

  // ---------- antenna ----------

  var SIGMA = 3.5e7;                                   // aluminium, S/m
  function short(v) { return Number(v.toPrecision(2)); }
  // Diameter of the rods that suits a frequency (mm)
  function usual(f) { var d = 0.006 * C0 / f; return d > 12 ? 12 : d > 3 ? Math.round(d) : Math.max(0.5, Math.round(2 * d) / 2); }

  function usualBoom(f) { return f < 100 ? 30 : f < 300 ? 20 : f < 1000 ? 15 : f < 1500 ? 10 : 6; }

  // o: { f, n (number of rods), rod (diameter), mount, boom (width) }. Returns the sizes:
  // x: places from the reflector, cut: lengths to cut, both in mm; e: electrical half-lengths in wavelengths
  function design(o) {
    var d = {}, lam = C0 / o.f, a = o.rod / 2 / lam, t = DESIGNS[o.n], k;
    for (k in o) d[k] = o[k];
    d.lam = lam; d.place = t[0].map(function (v) { return v / 1000; });
    d.e = t[1].map(function (v) { return lengthFor(reactance(v / 20000, REF), a); });
    // the driven rod: the length with the least reflection
    var q = (Math.sqrt(5) - 1) / 2, lo = d.e[1] * 0.93, hi = d.e[1] * 1.07, u = hi - q * (hi - lo), v = lo + q * (hi - lo);
    function miss(h) { d.e[1] = h; return reflection(impedance(currents(d.place, d.e, a, 0, 1).y)); }
    var fu = miss(u), fv = miss(v);
    for (k = 0; k < 24; k++) {
      if (fu < fv) { hi = v; v = u; fv = fu; u = hi - q * (hi - lo); fu = miss(u); } else { lo = u; u = v; fu = fv; v = lo + q * (hi - lo); fv = miss(v); }
    }
    d.e[1] = (lo + hi) / 2;
    d.rise = Math.max(o.boom / 2, o.rod / 2 + 1.2);       // middle of the rods above the boom, if they do not go through it
    d.cut = d.e.map(function (h, i) { return 2 * lam * ((i === 1 ? h : withBoom(h, a, o.mount, o.boom / lam, d.rise / lam)) - tip(a)); });
    d.x = d.place.map(function (p) { return (p - d.place[0]) * lam; });
    d.gap = Math.min(15, Math.max(2, Math.round(0.015 * lam)));          // between the halves of the driven rod
    d.end = Math.max(Math.round(0.02 * lam), Math.ceil(o.boom));         // boom beyond the outer rods
    d.length = d.x[d.x.length - 1] + 2 * d.end;
    return d;
  }

  function impedance(y) { var m = y[0] * y[0] + y[1] * y[1]; return [y[0] / m, -y[1] / m]; }
  function reflection(z) { var c = z[1] * z[1]; return Math.sqrt(((z[0] - 50) * (z[0] - 50) + c) / ((z[0] + 50) * (z[0] + 50) + c)); }
  function db(v) { return 10 * Math.log10(Math.max(v, 1e-9)); }

  function at(d, f) {
    var s = f / d.f, a = d.rod / 2 / d.lam, shift = tip(a * s) - tip(a) * s;
    return currents(d.place.map(function (p) { return p * s; }), d.e.map(function (h) { return h * s + shift; }), a * s, Math.sqrt(Math.PI * f * 4e-1 * Math.PI / SIGMA), 1);
  }

  // Gain (dBi), what goes straight back (dB below the gain) and S11 (dB) at one frequency
  function figures(d, f, s) {
    s = s || at(d, f);
    var z = impedance(s.y), g = db(gain(s, 0));
    return { f: f, gain: g, back: g - db(gain(s, Math.PI)), s11: 20 * Math.log10(Math.max(reflection(z), 1e-3)), z: z };
  }

  // Gain in dBi from 0 to 180 degrees in both planes
  function pattern(s, step) {
    var out = { x: [], along: [], across: [] };
    for (var t = 0; t <= 180; t += step) { out.x.push(t); out.along.push(db(gain(s, t * Math.PI / 180, false))); out.across.push(db(gain(s, t * Math.PI / 180, true))); }
    return out;
  }

  // Figures at the design frequency, with the beam widths, the strongest side lobe (first 90 degrees) and the strongest lobe behind
  function summary(d, s) {
    var out = figures(d, d.f, s), p = pattern(s, 0.5), side = -99, back = -99;
    ['along', 'across'].forEach(function (k) {
      var y = p[k], i = 1, w = 0;
      while (i < y.length && y[i] > y[0] - 3.0103) i++;
      w = p.x[i - 1] + 0.5 * (y[i - 1] - y[0] + 3.0103) / (y[i - 1] - y[i]);
      out[k] = 2 * w;
      while (i < y.length - 1 && !(y[i] <= y[i - 1] && y[i] < y[i + 1])) i++;                 // the first dip
      for (; i < y.length; i++) if (p.x[i] < 90) side = Math.max(side, y[i] >= y[i - 1] && y[i] >= y[i + 1] ? y[i] : -99); else back = Math.max(back, y[i]);
    });
    out.side = out.gain - side; out.behind = out.gain - back;
    return out;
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

  // The frequencies of the curves: 6% to both sides
  function sweep(d) { var f = []; for (var i = -12; i <= 12; i++) f.push(Number((d.f * (1 + 0.005 * i)).toPrecision(7))); return f; }

  var api = { C0: C0, M: M, DESIGNS: DESIGNS, RANGE: RANGE, tip: tip, usual: usual, usualBoom: usualBoom, currents: currents, gain: gain, reactance: reactance, lengthFor: lengthFor, boomShift: boomShift, withBoom: withBoom, design: design, at: at, figures: figures, pattern: pattern, summary: summary, band: band, sweep: sweep };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.YagiAntenna = api;
})(typeof self !== 'undefined' ? self : this);
