// Antenna and RF formulas used by the calculators on Calculators.html, SGH.html and PATCH.html.
// Lengths are in millimetres, frequencies in GHz, gains in dBi, unless a comment says otherwise.
//
// Source: C. A. Balanis, "Antenna Theory: Analysis and Design", 4th ed., Wiley, 2016:
// pyramidal horn design and directivity (chapter 13), rectangular patch (chapter 14).
// Waveguide, coaxial line, attenuators, noise and link equations: D. M. Pozar, "Microwave Engineering".
// 50-ohm line width: standard microstrip synthesis equations (same book / Pozar, "Microwave Engineering").
(function (root) {
  'use strict';

  var C0 = 299.792458;   // speed of light, mm x GHz

  // Standard waveguides: inside width a and height b (mm), recommended band (GHz)
  var WAVEGUIDES = [
    { name: 'WR-284', a: 72.14, b: 34.04, f1: 2.6, f2: 3.95 },
    { name: 'WR-187', a: 47.55, b: 22.15, f1: 3.95, f2: 5.85 },
    { name: 'WR-137', a: 34.85, b: 15.80, f1: 5.85, f2: 8.2 },
    { name: 'WR-112', a: 28.50, b: 12.62, f1: 7.05, f2: 10 },
    { name: 'WR-90', a: 22.86, b: 10.16, f1: 8.2, f2: 12.4 },
    { name: 'WR-62', a: 15.80, b: 7.90, f1: 12.4, f2: 18 },
    { name: 'WR-42', a: 10.67, b: 4.32, f1: 18, f2: 26.5 },
    { name: 'WR-28', a: 7.11, b: 3.56, f1: 26.5, f2: 40 },
    { name: 'WR-22', a: 5.69, b: 2.84, f1: 33, f2: 50 },
    { name: 'WR-15', a: 3.76, b: 1.88, f1: 50, f2: 75 },
    { name: 'WR-10', a: 2.54, b: 1.27, f1: 75, f2: 110 }
  ];

  // Simpson's rule
  function integrate(fn, a, b, n) {
    var h = (b - a) / n, s = fn(a) + fn(b);
    for (var i = 1; i < n; i++) s += fn(a + i * h) * (i % 2 ? 4 : 2);
    return s * h / 3;
  }

  function fresnel(x) {
    var n = Math.max(40, Math.ceil(x * x * 12) * 2);
    return {
      c: integrate(function (t) { return Math.cos(Math.PI / 2 * t * t); }, 0, x, n),
      s: integrate(function (t) { return Math.sin(Math.PI / 2 * t * t); }, 0, x, n)
    };
  }

  // Directivity of a pyramidal horn from its aperture (a1 x b1) and slant radii rho1 (E-plane), rho2 (H-plane)
  function hornGain(f, a1, b1, rho1, rho2) {
    var lam = C0 / f;
    var u = (Math.sqrt(lam * rho2) / a1 + a1 / Math.sqrt(lam * rho2)) / Math.SQRT2;
    var v = (Math.sqrt(lam * rho2) / a1 - a1 / Math.sqrt(lam * rho2)) / Math.SQRT2;
    var w = b1 / Math.sqrt(2 * lam * rho1);
    function F(x) { var r = fresnel(Math.abs(x)); return x < 0 ? { c: -r.c, s: -r.s } : r; }
    var U = F(u), V = F(v), W = F(w);
    var d = 8 * Math.PI * rho1 * rho2 / (a1 * b1) *
      (Math.pow(U.c - V.c, 2) + Math.pow(U.s - V.s, 2)) * (W.c * W.c + W.s * W.s);
    return 10 * Math.log10(d);
  }

  // Slant radii of a horn with a given flare length (waveguide end to aperture)
  function hornRadii(a, b, a1, b1, length) {
    return { rho1: length * b1 / (b1 - b), rho2: length * a1 / (a1 - a) };
  }

  // Optimum-gain pyramidal horn. Returns null when no such horn exists for these inputs.
  function designHorn(f, gainDb, a, b) {
    var lam = C0 / f, G = Math.pow(10, gainDb / 10), pi = Math.PI, A = a / lam, B = b / lam;
    function err(x) {
      return Math.pow(Math.sqrt(2 * x) - B, 2) * (2 * x - 1) -
        Math.pow(G / (2 * pi) * Math.sqrt(3 / (2 * pi)) / Math.sqrt(x) - A, 2) * (G * G / (6 * pi * pi * pi) / x - 1);
    }
    var guess = G / (2 * pi * Math.sqrt(2 * pi)), lo = null, hi = null, x, prev = null;
    for (var i = 0; i <= 400; i++) {
      x = guess * (0.4 + i * 0.006);
      if (x < 0.5) continue;
      var e = err(x);
      if (prev !== null && prev.e < 0 && e >= 0) { lo = prev.x; hi = x; break; }
      prev = { x: x, e: e };
    }
    if (lo === null) return null;
    for (i = 0; i < 60; i++) { x = (lo + hi) / 2; if (err(x) < 0) lo = x; else hi = x; }

    var rhoE = x * lam, rhoH = G * G / (8 * pi * pi * pi) / x * lam;
    var a1 = G / (2 * pi) * Math.sqrt(3 / (2 * pi * x)) * lam, b1 = Math.sqrt(2 * x) * lam;
    if (a1 <= a * 1.05 || b1 <= b * 1.05) return null;
    var pe = (b1 - b) * Math.sqrt(Math.pow(rhoE / b1, 2) - 0.25);
    var ph = (a1 - a) * Math.sqrt(Math.pow(rhoH / a1, 2) - 0.25);
    if (!(pe > 0) || !(ph > 0) || Math.abs(pe - ph) / pe > 0.02) return null;
    return { a1: a1, b1: b1, length: pe, rhoE: rhoE, rhoH: rhoH };
  }

  // The textbook method assumes a fixed 50 % aperture efficiency, which is off by several dB for short horns.
  // This repeats it until the directivity of the resulting horn equals the gain that was asked for.
  function designHornForGain(f, gainDb, a, b) {
    var ask = gainDb, h = null;
    for (var i = 0; i < 40; i++) {
      h = designHorn(f, ask, a, b);
      if (!h) { ask += 0.5; continue; }
      var r = hornRadii(a, b, h.a1, h.b1, h.length);
      h.rho1 = r.rho1; h.rho2 = r.rho2;
      h.gain = hornGain(f, h.a1, h.b1, r.rho1, r.rho2);
      if (Math.abs(h.gain - gainDb) < 0.005) return h;
      ask += (gainDb - h.gain) * 0.6;
    }
    return null;
  }

  // Bessel function J0, from its integral form
  function j0(x) {
    return integrate(function (t) { return Math.cos(x * Math.sin(t)); }, 0, Math.PI, 60) / Math.PI;
  }

  // 50-ohm (or other) microstrip line width on a substrate of height h
  function lineWidth(z0, er, h) {
    var A = z0 / 60 * Math.sqrt((er + 1) / 2) + (er - 1) / (er + 1) * (0.23 + 0.11 / er);
    var e = Math.exp(2 * A);
    var r = e > 2 ? 8 * Math.exp(A) / (e - 2) : Infinity;   // this formula is for narrow lines only
    if (r > 2) {
      var B = 377 * Math.PI / (2 * z0 * Math.sqrt(er));
      r = 2 / Math.PI * (B - 1 - Math.log(2 * B - 1) + (er - 1) / (2 * er) * (Math.log(B - 1) + 0.39 - 0.61 / er));
    }
    return r * h;
  }

  // Inset-fed rectangular patch, transmission-line model
  function designPatch(f, er, h, z0) {
    var lam = C0 / f, k = 2 * Math.PI / lam;
    var W = lam / 2 * Math.sqrt(2 / (er + 1));
    var ereff = (er + 1) / 2 + (er - 1) / 2 / Math.sqrt(1 + 12 * h / W);
    var dL = 0.412 * h * (ereff + 0.3) * (W / h + 0.264) / ((ereff - 0.258) * (W / h + 0.8));
    var L = lam / (2 * Math.sqrt(ereff)) - 2 * dL;
    function slot(t) {
      var c = Math.cos(t), x = k * W / 2 * c;
      var s = Math.abs(c) < 1e-9 ? k * W / 2 : Math.sin(x) / c;
      return s * s * Math.pow(Math.sin(t), 3);
    }
    var G1 = integrate(slot, 0, Math.PI, 200) / (120 * Math.PI * Math.PI);
    var G12 = integrate(function (t) { return slot(t) * j0(k * L * Math.sin(t)); }, 0, Math.PI, 200) / (120 * Math.PI * Math.PI);
    var Rin = 1 / (2 * (G1 + G12));
    return {
      W: W, L: L, ereff: ereff, dL: dL, Rin: Rin,
      inset: Rin > z0 ? L / Math.PI * Math.acos(Math.sqrt(z0 / Rin)) : 0,
      line: lineWidth(z0, er, h)
    };
  }

  // ---------- links and receivers ----------

  var BOLTZMANN = 1.380649e-23, T0 = 290;

  function db(x) { return 10 * Math.log10(x); }
  function lin(x) { return Math.pow(10, x / 10); }

  // Free-space path loss in dB. Distance in km.
  function pathLoss(f, km) { return 20 * Math.log10(4 * Math.PI * km * 1e6 * f / C0); }

  // Thermal noise power in dBm. Bandwidth in MHz.
  function noiseFloor(mhz, nf) { return db(BOLTZMANN * T0 * mhz * 1e6 * 1000) + nf; }

  // Powers in dBm, gains in dBi, losses in dB, distance in km, bandwidth in MHz
  function linkBudget(q) {
    var eirp = q.power - q.txLoss + q.txGain, path = pathLoss(q.f, q.km);
    var received = eirp - path - q.other + q.rxGain - q.rxLoss;
    var floor = noiseFloor(q.mhz, q.nf), needed = floor + q.snr;
    return {
      eirp: eirp, path: path, received: received, floor: floor, needed: needed,
      snr: received - floor, margin: received - needed,
      maxKm: q.km * Math.pow(10, (received - needed) / 20)
    };
  }

  // Friis formula for stages in a row. stages: [{ gain: dB, nf: dB }]
  function cascade(stages) {
    var gain = 1, parts = stages.map(function (s) {
      var t = T0 * (lin(s.nf) - 1) / gain;       // noise temperature this stage adds, seen at the input
      gain *= lin(s.gain);
      return t;
    });
    var temp = parts.reduce(function (a, b) { return a + b; }, 0);
    return { gain: db(gain), temp: temp, nf: db(1 + temp / T0), parts: parts };
  }

  // Power density (W/m2) and field strength (V/m) in the far field. Power in dBm, distance in m.
  function powerDensity(dbm, gain, m) {
    var eirp = lin(dbm + gain) / 1000;
    return { eirp: eirp, density: eirp / (4 * Math.PI * m * m), field: Math.sqrt(30 * eirp) / m };
  }

  // Parabolic dish. Diameter in m, efficiency 0 to 1, surface error (rms) in mm.
  function dish(f, m, eff, rms) {
    var lam = C0 / f, d = m * 1000, surface = 685.81 * Math.pow(rms / lam, 2);
    return {
      gain: db(eff * Math.pow(Math.PI * d / lam, 2)) - surface, surface: surface,
      beam: 70 * lam / d, far: 2 * d * d / lam / 1000
    };
  }

  // ---------- lines and matching ----------

  function mismatch(gamma) {
    return {
      vswr: (1 + gamma) / (1 - gamma), returnLoss: -20 * Math.log10(gamma),
      loss: -db(1 - gamma * gamma), reflected: gamma * gamma * 100
    };
  }

  // Microstrip line of width w on a board of height h, thin copper
  function microstrip(w, er, h) {
    var u = w / h, e = (er + 1) / 2 + (er - 1) / 2 / Math.sqrt(1 + 12 / u);
    if (u < 1) e += (er - 1) / 2 * 0.04 * Math.pow(1 - u, 2);
    var z = u <= 1 ? 60 / Math.sqrt(e) * Math.log(8 / u + u / 4)
      : 120 * Math.PI / (Math.sqrt(e) * (u + 1.393 + 0.667 * Math.log(u + 1.444)));
    return { z0: z, ereff: e };
  }

  // Air-filled rectangular waveguide, TE10 mode. Loss in dB/m for smooth copper.
  function waveguide(a, b, f) {
    var fc = C0 / (2 * a), next = Math.min(C0 / a, C0 / (2 * b)), out = { cutoff: fc, next: next };
    if (f <= fc) return out;
    var am = a / 1000, bm = b / 1000, k = 2 * Math.PI * f * 1e9 / (C0 * 1e6), kc = Math.PI / am;
    var beta = Math.sqrt(k * k - kc * kc), rs = Math.sqrt(Math.PI * f * 1e9 * 4e-7 * Math.PI / 5.8e7);
    out.lambda = 2 * Math.PI / beta * 1000;
    out.loss = 8.685889638 * rs / (Math.pow(am, 3) * bm * beta * k * 376.730313) *
      (2 * bm * Math.PI * Math.PI + Math.pow(am, 3) * k * k);
    return out;
  }

  // ---------- waveguide modes ----------

  // Bessel function of the first kind, order n
  function besselJ(n, x) {
    var s = (1 + Math.cos(n * Math.PI)) / 2, N = 100;
    for (var i = 1; i < N; i++) { var t = Math.PI * i / N; s += Math.cos(n * t - x * Math.sin(t)); }
    return s / N;
  }
  function besselSlope(n, x) { return n ? (besselJ(n - 1, x) - besselJ(n + 1, x)) / 2 : -besselJ(1, x); }

  // Zeros up to 29: those of J give the TM modes of a round waveguide, those of its slope the TE modes
  var zeros = null;
  function besselZeros() {
    if (zeros) return zeros;
    zeros = [];
    [['TM', besselJ], ['TE', besselSlope]].forEach(function (k) {
      for (var n = 0; n < 29; n++) {
        var x0 = Math.max(n, 1), f0 = k[1](n, x0), count = 0;
        for (var x1 = x0 + 0.1; x1 <= 29; x1 += 0.1) {
          var f1 = k[1](n, x1);
          if (f0 * f1 < 0) {
            var lo = x0, hi = x1;
            for (var i = 0; i < 40; i++) { var mid = (lo + hi) / 2; if (k[1](n, mid) * f0 > 0) lo = mid; else hi = mid; }
            zeros.push({ type: k[0], m: n, n: ++count, x: (lo + hi) / 2 });
          }
          x0 = x1; f0 = f1;
        }
      }
    });
    return zeros;
  }

  // Highest frequency the mode lists cover, as a multiple of the lowest cutoff
  var MODE_RANGE = 15;

  // Sorts modes by cutoff and puts modes with the same cutoff in one entry
  function group(list) {
    var out = [];
    list.sort(function (p, q) { return p.fc - q.fc || (p.type < q.type ? -1 : 1); });
    list.forEach(function (m) {
      var last = out[out.length - 1];
      if (last && Math.abs(m.fc - last.fc) < 1e-6 * m.fc) last.modes.push(m);
      else out.push({ fc: m.fc, modes: [m] });
    });
    return out;
  }

  // Inside sizes in mm, er is the dielectric constant of the filling. Cutoffs are in GHz.
  function rectangularModes(a, b, er) {
    var v = C0 / Math.sqrt(er), top = v / (2 * Math.max(a, b)) * MODE_RANGE * 1.001, list = [];
    for (var m = 0; v * m / (2 * a) <= top; m++) {
      for (var n = 0; v * n / (2 * b) <= top; n++) {
        var fc = v / 2 * Math.sqrt(Math.pow(m / a, 2) + Math.pow(n / b, 2));
        if (fc > top || m + n === 0) continue;
        list.push({ type: 'TE', m: m, n: n, fc: fc });
        if (m && n) list.push({ type: 'TM', m: m, n: n, fc: fc });
      }
    }
    return group(list);
  }

  function circularModes(d, er) {
    return group(besselZeros().map(function (z) {
      return { type: z.type, m: z.m, n: z.n, fc: z.x * C0 / (Math.PI * d * Math.sqrt(er)) };
    }).filter(function (m) { return m.fc <= 1.8412 * MODE_RANGE * 1.001 * C0 / (Math.PI * d * Math.sqrt(er)); }));
  }

  // Wavelength inside the guide in mm, or null below cutoff
  function guideWavelength(f, fc, er) { return f > fc ? C0 / Math.sqrt(er * (f * f - fc * fc)) : null; }

  // Coaxial line: d is the inner conductor, D the inside of the outer conductor
  function coax(d, D, er) {
    return {
      z0: 59.9585 / Math.sqrt(er) * Math.log(D / d), speed: 100 / Math.sqrt(er),
      cutoff: 2 * C0 / (Math.PI * (D + d) * Math.sqrt(er))
    };
  }

  // Two-part matching networks between a resistance z0 and a load r + jx.
  // Returns up to two answers. series: reactance in ohms, shunt: susceptance in siemens.
  // atLoad says where the shunt part goes: true for across the load, false for across the source.
  function matchL(z0, r, x) {
    var out = [];
    [1, -1].forEach(function (sign) {
      var b, s;
      if (r > z0) {
        b = (x + sign * Math.sqrt(r / z0) * Math.sqrt(r * r + x * x - z0 * r)) / (r * r + x * x);
        s = 1 / b + x * z0 / r - z0 / (b * r);
        out.push({ series: s, shunt: b, atLoad: true });
      } else if (r < z0) {
        out.push({ series: sign * Math.sqrt(r * (z0 - r)) - x, shunt: sign * Math.sqrt((z0 - r) / r) / z0, atLoad: false });
      } else if (sign === 1 && x !== 0) out.push({ series: -x, shunt: 0, atLoad: true });
    });
    return out;
  }

  // Matched resistive attenuators
  function attenuator(a, z0) {
    var k = Math.pow(10, a / 20);
    return {
      piShunt: z0 * (k + 1) / (k - 1), piSeries: z0 * (k * k - 1) / (2 * k),
      teeSeries: z0 * (k - 1) / (k + 1), teeShunt: 2 * z0 * k / (k * k - 1)
    };
  }

  var api = {
    C0: C0, WAVEGUIDES: WAVEGUIDES, hornGain: hornGain, hornRadii: hornRadii,
    designHorn: designHorn, designHornForGain: designHornForGain, designPatch: designPatch, lineWidth: lineWidth,
    pathLoss: pathLoss, noiseFloor: noiseFloor, linkBudget: linkBudget, cascade: cascade, powerDensity: powerDensity, dish: dish,
    mismatch: mismatch, microstrip: microstrip, waveguide: waveguide, MODE_RANGE: MODE_RANGE, rectangularModes: rectangularModes, circularModes: circularModes,
    guideWavelength: guideWavelength, coax: coax, matchL: matchL, attenuator: attenuator
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.AntennaCalc = api;
})(this);
