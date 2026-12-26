// Cassegrain dish for CASSEGRAIN.html: finds the geometry, then the currents on subreflector and dish, the gain and the pattern.
// Nothing here touches the page, so every function can be tested on its own. The page runs this file in a background thread (worker).
// The Python tool on that page works in the same way. Sizes are in mm (the dish diameter is entered in m), frequencies in GHz, angles in degrees.
//
// Method: physical optics on bodies of revolution. The feed drives currents on the subreflector, and their near field drives currents on the dish.
// All fields vary with cos(phi) or sin(phi), so only the profiles are cut into rings. The far field is the sum of the feed, of both currents
// and of the currents that the finished beam drives on the subreflector. The last ones are the blockage. The time factor is e^(jwt).
//
// Sources:
//   P. W. Hannan, "Microwave antennas derived from the Cassegrain telescope", IRE Trans. Antennas Propag. 9, 1961, for the geometry.
//   P.-S. Kildal, "The effects of subreflector diffraction on the aperture efficiency of a conventional Cassegrain antenna", IEEE Trans. Antennas Propag. 31, 1983, for the best subreflector.
//   Recommendations ITU-R S.580-6 and S.465-6 for the line that sidelobes should stay below.
(function (root) {
  'use strict';
  var C0 = 299.792458, ETA = 376.730313668, PI = Math.PI, K = 2 * PI, WIDE = 30;

  // ---------- mathematics, lengths in wavelengths ----------

  // Gauss-Legendre points on 0..1
  function nodes(n) {
    var x = new Float64Array(n), w = new Float64Array(n);
    for (var i = 1; i <= n; i++) {
      var z = Math.cos(PI * (i - 0.25) / (n + 0.5)), p, d;
      for (var it = 0; it < 60; it++) {
        var a = 1, b = 0;
        for (var j = 1; j <= n; j++) { var c = b; b = a; a = ((2 * j - 1) * z * b - (j - 1) * c) / j; }
        d = n * (z * a - b) / (z * z - 1); p = a / d; z -= p;
        if (Math.abs(p) < 1e-15) break;
      }
      x[i - 1] = (1 - z) / 2; w[i - 1] = 1 / ((1 - z * z) * d * d);
    }
    return { x: x, w: w };
  }

  // J0, J1 and J2 into J: power series up to 8, Hankel's series beyond
  var J = [0, 0, 0];
  function bessel(x) {
    var v, k, s;
    if (x < 8) {
      var u = x * x / 4;
      for (v = 0; v < 3; v++) { for (s = 1, k = 26; k > 0; k--) s = 1 - u / (k * (k + v)) * s; J[v] = v === 0 ? s : v === 1 ? s * x / 2 : s * u / 2; }
      return;
    }
    for (v = 0; v < 2; v++) {
      var m = 4 * v * v, t = 1, P = 1, Q = 0, z = 8 * x;
      for (k = 1; k < 10; k++) { t *= (m - (2 * k - 1) * (2 * k - 1)) / (k * z); if (k % 2) Q += k % 4 === 1 ? t : -t; else P += k % 4 === 0 ? t : -t; }
      var c = x - v * PI / 2 - PI / 4; J[v] = Math.sqrt(2 / PI / x) * (P * Math.cos(c) - Q * Math.sin(c));
    }
    J[2] = 2 * J[1] / x - J[0];
  }

  function field(n) { return { ar: new Float64Array(n), ai: new Float64Array(n), br: new Float64Array(n), bi: new Float64Array(n), cr: new Float64Array(n), ci: new Float64Array(n) }; }

  // Profile cut into rings: radius, height, slope, weight (with the length of the profile and the radius)
  function rings(R, n, profile) {
    var g = nodes(n), s = { n: n, r: new Float64Array(n), z: new Float64Array(n), d: new Float64Array(n), w: new Float64Array(n) };
    for (var i = 0; i < n; i++) { var r = g.x[i] * R, p = profile(r); s.r[i] = r; s.z[i] = p[0]; s.d[i] = p[1]; s.w[i] = g.w[i] * R * Math.sqrt(1 + p[1] * p[1]) * r; }
    return s;
  }

  // J = 2 n x H as (rho cos, phi sin, z cos) from H as (rho sin, phi cos, z sin). up: the lit side looks towards +z
  function current(H, s, up) {
    var o = field(s.n);
    for (var i = 0; i < s.n; i++) {
      var n = Math.sqrt(1 + s.d[i] * s.d[i]), nr = (up ? -1 : 1) * s.d[i] / n, nz = (up ? 1 : -1) / n;
      o.ar[i] = -2 * nz * H.br[i]; o.ai[i] = -2 * nz * H.bi[i]; o.cr[i] = 2 * nr * H.br[i]; o.ci[i] = 2 * nr * H.bi[i];
      o.br[i] = 2 * (nz * H.ar[i] - nr * H.cr[i]); o.bi[i] = 2 * (nz * H.ai[i] - nr * H.ci[i]);
    }
    return o;
  }

  // Magnetic field of the currents at the rings (r, z), written to H from place i on
  function nearRing(s, I, r, z, H, i) {
    var far = 0, j, q;
    for (j = 0; j < s.n; j++) { var h = z - s.z[j]; far = Math.max(far, K * s.r[j] * r / Math.sqrt(h * h + r * r + s.r[j] * s.r[j])); }
    var n = Math.floor((2 * far + 6 * Math.cbrt(2 * far) + 16) / 2 / 2) + 9, c = [], w = [], Ar = 0, Ai = 0, Br = 0, Bi = 0, Cr = 0, Ci = 0;
    for (q = 0; q <= n; q++) { c.push(Math.cos(q * PI / n)); w.push((q === 0 || q === n ? 1 : 2) * PI / n / (4 * PI)); }
    for (j = 0; j < s.n; j++) {
      var p = s.r[j], dz = z - s.z[j], base = (r - p) * (r - p) + dz * dz, t2 = 2 * r * p, r0 = 0, i0 = 0, r1 = 0, i1 = 0, r2 = 0, i2 = 0, r3 = 0, i3 = 0;
      for (q = 0; q <= n; q++) {
        var x = c[q], R2 = base + t2 * (1 - x), kr = K * Math.sqrt(R2), a = Math.cos(kr), b = Math.sin(kr), f = w[q] * K / (kr * R2), u = f * (a + kr * b), v = f * (kr * a - b);       // (1 + jkR) exp(-jkR) / R^3
        r0 += u; i0 += v; u *= x; v *= x; r1 += u; i1 += v; u *= x; v *= x; r2 += u; i2 += v; r3 += u * x; i3 += v * x;
      }
      var W = s.w[j], ar = I.ar[j] * W, ai = I.ai[j] * W, br = I.br[j] * W, bi = I.bi[j] * W, cr = I.cr[j] * W, ci = I.ci[j] * W, tr = r0 - r2, ti = i0 - i2;
      var er = br * r2 - bi * i2 - ar * tr + ai * ti, ei = br * i2 + bi * r2 - ar * ti - ai * tr, gr = ar * r2 - ai * i2 - br * tr + bi * ti, gi = ar * i2 + ai * r2 - br * ti - bi * tr;
      Ar += dz * er - p * (cr * tr - ci * ti); Ai += dz * ei - p * (cr * ti + ci * tr);
      var mr = r * r1 - p * r2, mi = r * i1 - p * i2; Br += cr * mr - ci * mi - dz * gr; Bi += cr * mi + ci * mr - dz * gi;
      var dr = r1 - r3, di = i1 - i3, sr = ar + br, si = ai + bi;
      Cr += p * (sr * dr - si * di) - r * er + p * (br * r3 - bi * i3 - ar * dr + ai * di); Ci += p * (sr * di + si * dr) - r * ei + p * (br * i3 + bi * r3 - ar * di - ai * dr);
    }
    H.ar[i] = Ar; H.ai[i] = Ai; H.br[i] = Br; H.bi[i] = Bi; H.cr[i] = Cr; H.ci[i] = Ci;
  }

  // Far field of the currents, E_theta / cos(phi) and E_phi / sin(phi), added to out[0..3]
  function far(s, I, th, out) {
    var st = Math.sin(th), ct = Math.cos(th), Ar = 0, Ai = 0, Br = 0, Bi = 0, f = K * ETA / 4;
    for (var j = 0; j < s.n; j++) {
      bessel(K * s.r[j] * st);
      var W = s.w[j], p = (J[0] - J[2]) * W, m = (J[0] + J[2]) * W, o = 2 * st * J[1] * W, a = K * s.z[j] * ct, qr = Math.cos(a), qi = Math.sin(a);
      var xr = ct * (I.ar[j] * p - I.br[j] * m) + o * I.ci[j], xi = ct * (I.ai[j] * p - I.bi[j] * m) - o * I.cr[j], yr = I.br[j] * p - I.ar[j] * m, yi = I.bi[j] * p - I.ai[j] * m;
      Ar += xr * qr - xi * qi; Ai += xr * qi + xi * qr; Br += yr * qr - yi * qi; Bi += yr * qi + yi * qr;
    }
    out[0] += f * Ai; out[1] -= f * Ar; out[2] += f * Bi; out[3] -= f * Br;                  // times -j k eta / 4
  }

  // ---------- geometry ----------

  // Limits. size and the ends of sub are in wavelengths, the middle one of sub is a share of the dish, rms is in wavelengths
  var RANGE = { freq: [0.5, 100], size: [50, 1500], fd: [0.25, 0.6], angle: [8, 40], taper: [6, 25], sub: [4, 0.25, 150], rms: 1 / 15, struts: [0, 15] };

  // Diameter for the highest efficiency: diffraction against blockage. size: diameter of the dish in wavelengths
  function bestSub(size, fd, angle, taper) {
    var rim = 2 * Math.atan(1 / 4 / fd);
    return size * Math.pow(Math.pow(Math.cos(angle * PI / 360), 4) / (16 * PI * PI * Math.sin(rim)) * Math.pow(10, -taper / 10) / size, 0.2);
  }

  // Gain in dBi that sidelobe peaks should stay below: S.580 up to 20 degrees, then level until it meets S.465
  function line(a) { return a <= 20 ? 29 - 25 * Math.log10(a) : Math.min(-3.5, a < 48 ? 32 - 25 * Math.log10(a) : -10); }

  // o: { f, D (m), fd, angle, taper, sub (mm, 0: the best one), rms (mm), struts (%) }
  function geometry(o) {
    var d = {}, k, te = o.angle * PI / 180, i, lo = 0.5, hi = 5.4, u;
    for (k in o) d[k] = o[k];
    d.lam = C0 / o.f; d.dish = 1000 * o.D; d.size = d.dish / d.lam; d.best = Math.max(5, bestSub(d.size, o.fd, o.angle, o.taper)) * d.lam; d.sub = o.sub || d.best;
    d.F = o.fd * d.dish; d.rim = 2 * Math.atan(d.dish / 4 / d.F); d.M = Math.tan(d.rim / 2) / Math.tan(te / 2); d.ecc = (d.M + 1) / (d.M - 1);
    d.a = d.sub / 2 * (d.ecc * Math.cos(te) - 1) / ((d.ecc * d.ecc - 1) * Math.sin(te)); d.c = d.ecc * d.a; d.b2 = d.c * d.c - d.a * d.a;
    d.depth = d.dish * d.dish / 16 / d.F; d.feedZ = d.F - 2 * d.c; d.subZ = d.F - d.c + d.a; d.subDepth = subProfile(d, d.sub / 2)[0] - d.subZ; d.n = o.taper / -20 / Math.log10(Math.cos(te));
    // the smallest horn with this taper: the main mode of a corrugated horn, J0(2.405 r / radius) across its opening
    for (i = 0; i < 50; i++) { u = (lo + hi) / 2; bessel(u); if (J[0] / (1 - u * u / 5.783186) > Math.pow(10, -o.taper / 20)) lo = u; else hi = u; }
    d.horn = lo / PI / Math.sin(te) * d.lam; d.hornShadow = 4 * d.F * Math.tan(Math.atan(d.horn / 2 / (d.F - d.feedZ)) / 2);
    return d;
  }
  function dishProfile(d, r) { return [r * r / 4 / d.F, r / 2 / d.F]; }
  function subProfile(d, r) { var s = Math.sqrt(1 + r * r / d.b2); return [d.F - d.c + d.a * s, d.a * r / d.b2 / s]; }

  // Points (r, z) of the ray that leaves the feed under this angle: feed, subreflector, dish, height of the rim
  function ray(d, angle) {
    var t = angle * PI / 180, p = d.b2 / (d.c * Math.cos(t) - d.a), s = [p * Math.sin(t), d.feedZ + p * Math.cos(t)], r = 2 * d.F * d.M * Math.tan(t / 2);
    return [[0, d.feedZ], s, [r, dishProfile(d, r)[0]], [r, Math.max(d.depth, s[1])]];
  }

  // ---------- fields ----------

  // Currents. In steps, so that the page can stay quick: every call of the returned function does a part, and returns true when it is done
  function prepare(d) {
    var L = d.lam, F = d.F / L, small = d.sub / L, fz = d.feedZ / L, size = d.size, i, k;
    var dish = rings(size / 2, Math.ceil(0.62 * PI * size / 2 + 0.02 * size) + 24, function (r) { return [r * r / 4 / F, r / 2 / F]; }), sub = rings(small / 2, Math.ceil(1.35 * PI * small) + 16, function (r) { var p = subProfile(d, r * L); return [p[0] / L, p[1]]; });
    var H = field(sub.n);
    for (i = 0; i < sub.n; i++) {                          // field of the feed, cos(angle)^n, the same in all planes
      var dz = sub.z[i] - fz, R = Math.sqrt(sub.r[i] * sub.r[i] + dz * dz), c = dz / R, s = sub.r[i] / R, h = Math.pow(c, d.n) / R / ETA, x = h * Math.cos(K * R), y = -h * Math.sin(K * R);
      H.ar[i] = x * c; H.ai[i] = y * c; H.br[i] = x; H.bi[i] = y; H.cr[i] = -x * s; H.ci[i] = -y * s;
    }
    var J1 = current(H, sub, false), m = Math.min(dish.n, Math.ceil(4.2 * small) + 24), g = nodes(m), G = field(m), E = field(sub.n), at = 0;
    function way(r, z) { return K * Math.sqrt(r * r + (F - z) * (F - z)); }
    function turn(A, i, a) { var c = Math.cos(a), s = Math.sin(a); ['a', 'b', 'c'].forEach(function (k) { var x = A[k + 'r'][i], y = A[k + 'i'][i]; A[k + 'r'][i] = x * c - y * s; A[k + 'i'][i] = x * s + y * c; }); }

    function finish() {
      // Without the phase of the way from F1 the field on the dish is smooth: it is known at a few points and drawn through them
      var D = field(dish.n), v = [], names = ['ar', 'ai', 'br', 'bi', 'cr', 'ci'];
      for (k = 0; k < m; k++) v.push((k % 2 ? -1 : 1) * Math.sqrt(g.x[k] * (1 - g.x[k]) * g.w[k]));
      for (i = 0; i < dish.n; i++) {
        var x = dish.r[i] / (size / 2), sum = 0, o = [0, 0, 0, 0, 0, 0], hit = -1;
        for (k = 0; k < m; k++) { var e = x - g.x[k]; if (e === 0) { hit = k; break; } var q = v[k] / e; sum += q; o[0] += q * G.ar[k]; o[1] += q * G.ai[k]; o[2] += q * G.br[k]; o[3] += q * G.bi[k]; o[4] += q * G.cr[k]; o[5] += q * G.ci[k]; }
        for (k = 0; k < 6; k++) D[names[k]][i] = hit < 0 ? o[k] / sum : G[names[k]][hit];
        turn(D, i, -way(dish.r[i], dish.z[i]));
      }
      // The finished beam meets the subreflector on its way out: the field on the dish at the same radius, reflected and carried up as a plane wave
      for (i = 0; i < sub.n; i++) {
        var s = sub.r[i] / 2 / F, n = Math.sqrt(1 + s * s), nr = -s / n, nz = 1 / n, hr = nr * E.ar[i] + nz * E.cr[i], hi = nr * E.ai[i] + nz * E.ci[i];
        E.ar[i] -= 2 * hr * nr; E.ai[i] -= 2 * hi * nr; E.cr[i] -= 2 * hr * nz; E.ci[i] -= 2 * hi * nz; turn(E, i, -K * (sub.z[i] - sub.r[i] * sub.r[i] / 4 / F));
      }
      var J3 = current(E, sub, false);
      names.forEach(function (k) { for (var i = 0; i < sub.n; i++) J3[k][i] += J1[k][i]; });
      d.fields = { dish: dish, sub: sub, H: D, Jd: current(D, dish, true), Js: J3 };
    }
    return function (ms) {
      var end = Date.now() + (ms || 1e9);
      for (; at < m + sub.n; at++) {
        if (Date.now() > end) return false;
        if (at < m) { var r = g.x[at] * size / 2, z = r * r / 4 / F; nearRing(sub, J1, r, z, G, at); turn(G, at, way(r, z)); }
        else { i = at - m; nearRing(sub, J1, sub.r[i], sub.r[i] * sub.r[i] / 4 / F, E, i); }
      }
      finish(); return true;
    };
  }

  // Co-polar field for circular polarisation at an angle, as gain (ratio). Without surface errors and supports
  function gainAt(d, deg, onlyDish) {
    var th = deg * PI / 180, o = [0, 0, 0, 0], A = d.fields;
    far(A.dish, A.Jd, th, o);
    if (!onlyDish) {
      far(A.sub, A.Js, th, o);
      var g = Math.pow(Math.max(Math.cos(th), 0), d.n), a = K * d.feedZ / d.lam * Math.cos(th); o[0] += g * Math.cos(a); o[1] += g * Math.sin(a); o[2] -= g * Math.cos(a); o[3] -= g * Math.sin(a);
    }
    var x = o[0] - o[2], y = o[1] - o[3];
    return (2 * d.n + 1) / 2 * (x * x + y * y);
  }
  function db(v) { return 10 * Math.log10(Math.max(v, 1e-9)); }

  // Gain and efficiencies (ratios), beam width, first sidelobe and the main beam as a curve
  function solve(d) {
    var A = d.fields, s = A.dish, H = A.H, F = d.F / d.lam, got = 0, full = Math.pow(PI * d.size, 2), i, k;
    for (i = 0; i < s.n; i++) { var r1 = Math.sqrt(s.r[i] * s.r[i] + (F - s.z[i]) * (F - s.z[i])), slant = (F - s.z[i] + s.d[i] * s.r[i]) / r1 / Math.sqrt(1 + s.d[i] * s.d[i]); got += (H.ar[i] * H.ar[i] + H.ai[i] * H.ai[i] + H.br[i] * H.br[i] + H.bi[i] * H.bi[i] + H.cr[i] * H.cr[i] + H.ci[i] * H.ci[i]) * slant * s.w[i]; }
    got *= ETA * ETA / 2 * (2 * d.n + 1);
    var e = { pastSub: 1 - Math.pow(Math.cos(d.angle * PI / 180), 2 * d.n + 1) }, alone = gainAt(d, 0, true), x = [], y = [];
    e.pastDish = got / e.pastSub; e.illumination = alone / full / got; e.blockage = gainAt(d, 0) / alone; e.supports = Math.pow(1 - d.struts / 100, 2); e.surface = Math.exp(-Math.pow(4 * PI * d.rms / d.lam, 2));
    e.total = e.pastSub * e.pastDish * e.illumination * e.blockage * e.supports * e.surface; e.gain = db(e.total * full);
    for (i = 0; i <= 450; i++) { x.push(4.5 * 57.3 / d.size * i / 450); y.push(db(gainAt(d, x[i]))); }
    for (i = 0; y[i] >= y[0] - 3.0103; i++);
    e.beamwidth = 2 * (x[i - 1] + (x[i] - x[i - 1]) * (y[i - 1] - y[0] + 3.0103) / (y[i - 1] - y[i]));
    for (k = i; k < 449 && !(y[k] > y[k - 1] && y[k] >= y[k + 1]); k++);
    e.sidelobe = y[k] - y[0]; e.sidelobeAngle = x[k]; e.x = x; e.y = y; return e;
  }

  // Peaks of the sidelobes from 1 degree (or 100 wavelengths / diameter) to 30 degrees, and the share of the peaks up to 20 degrees that lies below the line. In steps, like prepare
  function sidelobes(d) {
    var first = Math.max(1, 100 / d.size), step = 57.3 / d.size / 6, n = Math.ceil((WIDE + 3 * step - first) / step), i = 0, a = -999, b = -999, out = { x: [], y: [], line: [], first: first, share: 1, worst: -99, worstAngle: 0 }, all = 0, good = 0;
    return function (ms) {
      var end = Date.now() + (ms || 1e9);
      for (; i < n; i++) {
        if (Date.now() > end) return null;
        var t = first - step + i * step, c = db(gainAt(d, t));
        if (i > 1 && b > a && b >= c) {
          var p = (a - c) / 2 / (a - 2 * b + c), x = t - step + p * step, y = b - (a - c) * p / 4;
          if (x >= first && x <= WIDE) { out.x.push(x); out.y.push(y); out.line.push(line(x)); if (x <= 20) { all++; if (y <= line(x)) good++; if (y - line(x) > out.worst) { out.worst = y - line(x); out.worstAngle = x; } } }
        }
        a = b; b = c;
      }
      if (all) out.share = good / all;
      return out;
    };
  }

  // Works in steps: post({ kind, ... }) for the gain and for the sidelobes. Returns a function that stops it
  function run(o, post) {
    var d = geometry(o), stopped = false, job = prepare(d), stage = 0;
    (function next() {
      if (stopped) return;
      if (stage === 0) { if (job(60)) { stage = 1; var e = solve(d); post({ kind: 'result', e: e }); job = sidelobes(d); } }
      else { var s = job(60); if (s) { post({ kind: 'sidelobes', s: s }); return; } }
      setTimeout(next, 0);
    })();
    return function () { stopped = true; };
  }

  var api = { C0: C0, WIDE: WIDE, RANGE: RANGE, bestSub: bestSub, line: line, geometry: geometry, dishProfile: dishProfile, subProfile: subProfile, ray: ray, prepare: prepare, gainAt: gainAt, solve: solve, sidelobes: sidelobes, run: run, bessel: function (x) { bessel(x); return J.slice(); } };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else if (typeof document === 'undefined') {                         // in the background thread
    var stop = function () {};
    root.onmessage = function (e) { stop(); stop = run(e.data.o, function (m) { m.id = e.data.id; root.postMessage(m); }); };
  } else root.CassegrainAntenna = api;
})(typeof self !== 'undefined' ? self : this);
