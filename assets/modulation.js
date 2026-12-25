// Signals and formulas behind Modulation.html. This file does not touch the page; modulation-page.js draws the results.
//
// Every signal is made as complex baseband samples (i, q), the same way a software radio makes it. The waveform,
// the spectrum and the IQ plane on the page all come from those samples.
//
// Sources:
//   J. G. Proakis and M. Salehi, "Digital Communications", 5th ed.: PSK, FSK and OOK error rates, Shannon limit.
//   K. Cho and D. Yoon, "On the general BER expression of one- and two-dimensional amplitude modulations",
//     IEEE Trans. Commun., 2002: exact bit error rate of square QAM.
//   S. Haykin, "Communication Systems": AM, SSB, FM and PM signal-to-noise ratios, Carson's rule.
(function (root) {
  'use strict';

  var ROLLOFF = 0.25;        // root-raised-cosine filter used for every filtered scheme on the page
  var GMSK_BT = 0.3;         // Gaussian filter of GSM
  var GMSK_D2 = 1.78;        // squared minimum distance of GMSK with BT = 0.3 (MSK and BPSK have 2)

  // ---------- small helpers ----------

  function db(x) { return 10 * Math.log10(x); }
  function lin(x) { return Math.pow(10, x / 10); }

  // Repeatable random numbers, so the pictures stay still when a setting changes
  function randomizer(seed) {
    return function () {
      seed = seed + 0x6D2B79F5 | 0;
      var t = Math.imul(seed ^ seed >>> 15, 1 | seed);
      t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
      return ((t ^ t >>> 14) >>> 0) / 4294967296;
    };
  }
  function normals(n, seed) {
    var r = randomizer(seed), out = new Float64Array(n);
    for (var i = 0; i < n; i += 2) {
      var a = Math.sqrt(-2 * Math.log(1 - r())), b = 2 * Math.PI * r();
      out[i] = a * Math.cos(b);
      if (i + 1 < n) out[i + 1] = a * Math.sin(b);
    }
    return out;
  }
  function randomBits(n, seed) {
    var r = randomizer(seed), out = new Uint8Array(n);
    for (var i = 0; i < n; i++) out[i] = r() < 0.5 ? 0 : 1;
    return out;
  }

  // Complementary error function (W. J. Cody style rational fit, relative error below 1.2e-7)
  function erfc(x) {
    var z = Math.abs(x), t = 1 / (1 + 0.5 * z);
    var r = t * Math.exp(-z * z - 1.26551223 + t * (1.00002368 + t * (0.37409196 + t * (0.09678418 + t * (-0.18628806 +
      t * (0.27886807 + t * (-1.13520398 + t * (1.48851587 + t * (-0.82215223 + t * 0.17087277)))))))));
    return x >= 0 ? r : 2 - r;
  }
  function Q(x) { return 0.5 * erfc(x / Math.SQRT2); }

  // ---------- the schemes ----------

  // bits: bits per symbol. kind: 'linear' (points on the IQ plane) or 'frequency'.
  // width: band holding 99 % of the power, as a multiple of the bit rate, for the frequency schemes.
  // peak: level above the average that the transmitted signal passes 0.1 % of the time (dB).
  // width and peak were measured with occupied() and peak() below, on runs of 100,000 bits or more.
  var DIGITAL = {
    ook:     { name: 'OOK',      kind: 'linear',    bits: 1,  peak: 5.7 },
    fsk:     { name: '2-FSK',    kind: 'frequency', bits: 1,  peak: 0, h: 1,   bt: 0,       width: 2.14 },
    gmsk:    { name: 'GMSK',     kind: 'frequency', bits: 1,  peak: 0, h: 0.5, bt: GMSK_BT, width: 0.92 },
    bpsk:    { name: 'BPSK',     kind: 'linear',    bits: 1,  peak: 4.8 },
    qpsk:    { name: 'QPSK',     kind: 'linear',    bits: 2,  peak: 4.3 },
    psk8:    { name: '8-PSK',    kind: 'linear',    bits: 3,  peak: 4.1 },
    qam16:   { name: '16-QAM',   kind: 'linear',    bits: 4,  peak: 5.5 },
    qam64:   { name: '64-QAM',   kind: 'linear',    bits: 6,  peak: 5.8 },
    qam256:  { name: '256-QAM',  kind: 'linear',    bits: 8,  peak: 5.9 },
    qam4096: { name: '4096-QAM', kind: 'linear',    bits: 12, peak: 5.9 }
  };

  // The audio is a 3 kHz voice channel. dev: peak frequency deviation (kHz). index: deviation / 3 kHz, or peak phase in radians.
  var AUDIO = 3;
  var ANALOGUE = {
    am:   { name: 'AM' },
    dsb:  { name: 'DSB' },
    ssb:  { name: 'SSB' },
    nbfm: { name: 'Narrow FM', dev: 5,  index: 5 / 3 },
    wbfm: { name: 'Wide FM',   dev: 15, index: 5 },
    pm:   { name: 'PM', index: 1 }
  };

  // ---------- mapping bits to points on the IQ plane ----------

  function fromGray(g) { var b = 0; for (; g; g >>= 1) b ^= g; return b; }
  function number(bits, at, n) { var v = 0; for (var i = 0; i < n; i++) v = v * 2 + (bits[at + i] || 0); return v; }

  // Points with an average power of 1. Neighbouring points differ in one bit (Gray code).
  function point(id, value) {
    var k = DIGITAL[id].bits, a;
    if (id === 'ook') return [value ? Math.SQRT2 : 0, 0];
    if (id === 'bpsk') return [value ? 1 : -1, 0];
    if (id === 'psk8') { a = fromGray(value) * Math.PI / 4 + Math.PI / 8; return [Math.cos(a), Math.sin(a)]; }
    var half = k / 2, m = 1 << half, s = Math.sqrt(2 * (m * m - 1) / 3);
    return [(2 * fromGray(value >> half) - m + 1) / s, (2 * fromGray(value & m - 1) - m + 1) / s];
  }
  function points(id) {
    var out = [];
    for (var v = 0; v < 1 << DIGITAL[id].bits; v++) out.push(point(id, v));
    return out;
  }
  // Nearest point on the plane, as the value it stands for
  function decide(id, i, q) {
    if (id === 'ook') return i > Math.SQRT1_2 ? 1 : 0;
    if (id === 'bpsk') return i > 0 ? 1 : 0;
    if (id === 'psk8') { var n = (Math.floor(Math.atan2(q, i) / (Math.PI / 4)) + 8) % 8; return n ^ n >> 1; }
    var half = DIGITAL[id].bits / 2, m = 1 << half, s = Math.sqrt(2 * (m * m - 1) / 3);
    function axis(x) { var u = Math.max(0, Math.min(m - 1, Math.round((x * s + m - 1) / 2))); return u ^ u >> 1; }
    return axis(i) << half | axis(q);
  }

  // ---------- pulse shapes ----------

  // Root-raised-cosine pulse at t symbols from its centre
  function rrc(t, a) {
    var p = Math.PI;
    if (Math.abs(t) < 1e-9) return 1 - a + 4 * a / p;
    if (Math.abs(Math.abs(4 * a * t) - 1) < 1e-9) return a / Math.SQRT2 * ((1 + 2 / p) * Math.sin(p / (4 * a)) + (1 - 2 / p) * Math.cos(p / (4 * a)));
    return (Math.sin(p * t * (1 - a)) + 4 * a * t * Math.cos(p * t * (1 + a))) / (p * t * (1 - 16 * a * a * t * t));
  }
  // Raised cosine: what is left after the matching filter in the receiver
  function rc(t, a) {
    var p = Math.PI, d = 1 - 4 * a * a * t * t, s = Math.abs(t) < 1e-9 ? 1 : Math.sin(p * t) / (p * t);
    return Math.abs(d) < 1e-9 ? p / 4 * Math.sin(p / (2 * a)) * 2 * a / p : s * Math.cos(p * a * t) / d;
  }

  // Places one pulse per symbol and adds them up. n samples per symbol, pulses cut at +/- span symbols.
  function shape(syms, n, pulse, span) {
    var N = syms.length * n, i = new Float64Array(N), q = new Float64Array(N), L = span * n, taps = new Float64Array(2 * L + 1), t;
    for (t = -L; t <= L; t++) taps[t + L] = pulse(t / n, ROLLOFF);
    for (var s = 0; s < syms.length; s++) {
      for (t = -L; t <= L; t++) {
        var at = ((s * n + t) % N + N) % N;        // wraps round, so the ends match
        i[at] += syms[s][0] * taps[t + L];
        q[at] += syms[s][1] * taps[t + L];
      }
    }
    return { i: i, q: q };
  }

  // FSK and GMSK: the bits steer the frequency, the phase is the running sum.
  function frequencyKeyed(bits, n, h, bt) {
    var N = bits.length * n, f = new Float64Array(N), j, s;
    for (j = 0; j < N; j++) f[j] = bits[Math.floor(j / n)] ? 1 : -1;
    if (bt) {
      var sigma = Math.sqrt(Math.LN2) / (2 * Math.PI * bt) * n, L = Math.ceil(4 * sigma), g = [], sum = 0, out = new Float64Array(N);
      for (j = -L; j <= L; j++) { s = Math.exp(-j * j / (2 * sigma * sigma)); g.push(s); sum += s; }
      for (j = 0; j < N; j++) for (s = -L; s <= L; s++) out[j] += f[((j - s) % N + N) % N] * g[s + L] / sum;
      f = out;
    }
    var i = new Float64Array(N), q = new Float64Array(N), phase = 0;
    for (j = 0; j < N; j++) {
      i[j] = Math.cos(phase); q[j] = Math.sin(phase);
      phase += Math.PI * h / n * f[j];
    }
    return { i: i, q: q, f: f };
  }

  // ---------- analogue signals ----------

  // m: message between -1 and 1. mh: the same message with every tone shifted by 90 degrees (needed for SSB).
  // rate: samples per millisecond, so frequencies are in kHz.
  function analogue(id, m, mh, rate) {
    var s = ANALOGUE[id], N = m.length, i = new Float64Array(N), q = new Float64Array(N), phase = 0, j;
    for (j = 0; j < N; j++) {
      if (id === 'am') i[j] = 1 + m[j];
      else if (id === 'dsb') i[j] = m[j];
      else if (id === 'ssb') { i[j] = m[j]; q[j] = mh[j]; }
      else {
        var p = id === 'pm' ? s.index * m[j] : phase;
        i[j] = Math.cos(p); q[j] = Math.sin(p);
        phase += 2 * Math.PI * s.dev / rate * m[j];
      }
    }
    return { i: i, q: q };
  }

  // Something like speech: many tones with random phases between 0.3 and 3 kHz, stronger at the low end
  function speech(N, rate, seed) {
    var r = randomizer(seed), m = new Float64Array(N), mh = new Float64Array(N), step = rate / N, peak = 0, j;
    var lo = Math.ceil(0.3 / step), hi = Math.floor(AUDIO / step), every = Math.max(1, Math.floor((hi - lo) / 60));
    for (var k = lo; k <= hi; k += every) {
      var a = Math.pow(k * step / 0.3, -0.35) * (0.5 + r()), ph = 2 * Math.PI * r();
      for (j = 0; j < N; j++) {
        var w = 2 * Math.PI * (k * j % N) / N + ph;
        m[j] += a * Math.cos(w); mh[j] += a * Math.sin(w);
      }
    }
    for (j = 0; j < N; j++) peak = Math.max(peak, Math.abs(m[j]));
    for (j = 0; j < N; j++) { m[j] /= peak; mh[j] /= peak; }
    return { m: m, mh: mh };
  }

  // ---------- spectrum ----------

  function fft(re, im) {
    var n = re.length, i, j, k, t;
    for (i = 1, j = 0; i < n; i++) {
      for (k = n >> 1; j & k; k >>= 1) j ^= k;
      j ^= k;
      if (i < j) { t = re[i]; re[i] = re[j]; re[j] = t; t = im[i]; im[i] = im[j]; im[j] = t; }
    }
    for (var len = 2; len <= n; len <<= 1) {
      var a = -2 * Math.PI / len, half = len >> 1;
      for (k = 0; k < half; k++) {
        var c = Math.cos(a * k), s = Math.sin(a * k);
        for (i = k; i < n; i += len) {
          j = i + half;
          var x = re[j] * c - im[j] * s, y = re[j] * s + im[j] * c;
          re[j] = re[i] - x; im[j] = im[i] - y; re[i] += x; im[i] += y;
        }
      }
    }
  }

  // Averages many short pieces, like a spectrum analyser. Returns the power density with total power 1,
  // lowest frequency first. f is in the unit of rate.
  function spectrum(sig, rate, n) {
    var N = sig.i.length, win = new Float64Array(n), out = new Float64Array(n), f = new Float64Array(n), j, total = 0;
    for (j = 0; j < n; j++) {                      // Blackman-Harris window
      var a = 2 * Math.PI * j / n;
      win[j] = 0.35875 - 0.48829 * Math.cos(a) + 0.14128 * Math.cos(2 * a) - 0.01168 * Math.cos(3 * a);
    }
    for (var at = 0; at + n <= N; at += n >> 1) {
      var re = new Float64Array(n), im = new Float64Array(n);
      for (j = 0; j < n; j++) { re[j] = sig.i[at + j] * win[j]; im[j] = sig.q[at + j] * win[j]; }
      fft(re, im);
      for (j = 0; j < n; j++) out[(j + n / 2) % n] += re[j] * re[j] + im[j] * im[j];
    }
    for (j = 0; j < n; j++) total += out[j];
    for (j = 0; j < n; j++) { out[j] /= total * rate / n; f[j] = (j - n / 2) * rate / n; }
    return { f: f, p: out, bin: rate / n };
  }

  // Width of the band that leaves half a percent of the power on each side
  function occupied(sp, share) {
    var edge = (1 - (share || 0.99)) / 2, sum = 0, lo, hi, j, step = sp.bin;
    for (j = 0; j < sp.p.length; j++) { sum += sp.p[j] * step; if (sum >= edge) { lo = sp.f[j]; break; } }
    for (sum = 0, j = sp.p.length - 1; j >= 0; j--) { sum += sp.p[j] * step; if (sum >= edge) { hi = sp.f[j]; break; } }
    return hi - lo;
  }

  // Level above the average that the signal passes only 0.1 % of the time (dB)
  function peak(sig) {
    var N = sig.i.length, p = new Float64Array(N), sum = 0;
    for (var j = 0; j < N; j++) { p[j] = sig.i[j] * sig.i[j] + sig.q[j] * sig.q[j]; sum += p[j]; }
    p.sort();
    return db(p[Math.floor(N * 0.999)] / (sum / N));
  }

  // The transmitted signal at 1 Mbit/s. rate: samples per bit, so frequencies are in MHz.
  function transmit(id, nbits, rate, seed) {
    var s = DIGITAL[id], bits = randomBits(nbits - nbits % s.bits, seed), syms = [];
    if (s.kind === 'frequency') return frequencyKeyed(bits, rate, s.h, s.bt);
    for (var at = 0; at < bits.length; at += s.bits) syms.push(point(id, number(bits, at, s.bits)));
    return shape(syms, rate * s.bits, rrc, 14);
  }

  // OFDM: random QPSK on 64 subcarriers. Used for its peak level.
  function ofdm(symbols, seed) {
    var n = 256, used = 64, bits = randomBits(symbols * used * 2, seed), i = new Float64Array(symbols * n), q = new Float64Array(symbols * n), at = 0;
    for (var s = 0; s < symbols; s++) {
      var re = new Float64Array(n), im = new Float64Array(n);
      for (var k = 0; k < used; k++) { var bin = (k - used / 2 + n) % n; re[bin] = bits[at++] ? 1 : -1; im[bin] = bits[at++] ? 1 : -1; }
      fft(re, im);
      i.set(re, s * n); q.set(im, s * n);
    }
    return { i: i, q: q };
  }

  // ---------- error rates and bandwidth ----------

  // Bit error rate against Eb/N0 (a plain ratio, not dB), without error correction.
  // OOK and 2-FSK use the simple envelope receivers they are usually built with (for OOK, the usual approximation
  // with the threshold halfway between on and off). The others use a coherent receiver.
  function ber(id, g) {
    var k = DIGITAL[id].bits;
    if (id === 'ook' || id === 'fsk') return 0.5 * Math.exp(-g / 2);
    if (id === 'bpsk' || id === 'qpsk') return Q(Math.sqrt(2 * g));
    if (id === 'gmsk') return Q(Math.sqrt(GMSK_D2 * g));
    if (id === 'psk8') return 2 / 3 * (Q(Math.sqrt(6 * g) * Math.sin(Math.PI / 8)) + Q(Math.sqrt(6 * g) * Math.sin(3 * Math.PI / 8)));
    var m = 1 << k / 2, sum = 0;
    for (var b = 1; b <= k / 2; b++) {
      var half = 1 << b - 1;
      for (var i = 0; i < (1 - Math.pow(2, -b)) * m; i++) {
        var x = i * half / m;
        sum += (Math.floor(x) % 2 ? -1 : 1) * (half - Math.floor(x + 0.5)) * erfc((2 * i + 1) * Math.sqrt(3 * k * g / (2 * (m * m - 1))));
      }
    }
    return sum / m / (k / 2);
  }

  // Eb/N0 in dB that gives a chosen bit error rate
  function needed(id, rate) {
    var lo = -10, hi = 60;
    for (var i = 0; i < 60; i++) { var mid = (lo + hi) / 2; if (ber(id, lin(mid)) > rate) lo = mid; else hi = mid; }
    return (lo + hi) / 2;
  }

  // Occupied bandwidth as a multiple of the bit rate
  function width(id, rolloff) {
    var s = DIGITAL[id];
    return s.kind === 'frequency' ? s.width : (1 + (rolloff === undefined ? ROLLOFF : rolloff)) / s.bits;
  }

  // Lowest Eb/N0 (dB) that any code could work at, for a number of bits per second in each hertz
  function shannon(eta) { return db((Math.pow(2, eta) - 1) / eta); }

  // mbit: data rate (Mbit/s), code: share of the bits that carry data, gain: coding gain (dB), nf: noise figure (dB)
  function link(q) {
    var sent = q.mbit / q.code, w = sent * width(q.id, q.rolloff), need = needed(q.id, q.ber) - q.gain;
    return {
      symbols: sent / DIGITAL[q.id].bits, mhz: w, need: need, limit: shannon(q.mbit / w),
      snr: need + db(q.mbit / w),
      dbm: db(1.380649e-23 * 290 * q.mbit * 1e6 * 1000) + q.nf + need
    };
  }

  // ---------- analogue results ----------

  // width: channel width in kHz. gain: signal-to-noise ratio of the audio compared with sending it straight down a wire
  // with the same power and noise (dB), for a tone at full modulation. threshold: below this input the receiver breaks up (dB).
  function analogueFacts(id) {
    var s = ANALOGUE[id], b = s.index;
    if (id === 'am') return { width: 2 * AUDIO, gain: db(1 / 3), threshold: null };
    if (id === 'dsb') return { width: 2 * AUDIO, gain: 0, threshold: null };
    if (id === 'ssb') return { width: AUDIO, gain: 0, threshold: null };
    var w = 2 * (b + 1) * AUDIO;                   // Carson's rule
    return { width: w, gain: db(id === 'pm' ? b * b / 2 : 1.5 * b * b), threshold: 10 + db(w / AUDIO) };
  }

  var api = {
    ROLLOFF: ROLLOFF, AUDIO: AUDIO, DIGITAL: DIGITAL, ANALOGUE: ANALOGUE,
    db: db, lin: lin, normals: normals, randomBits: randomBits, number: number,
    point: point, points: points, decide: decide, rrc: rrc, rc: rc, shape: shape, frequencyKeyed: frequencyKeyed,
    analogue: analogue, speech: speech, spectrum: spectrum, occupied: occupied, peak: peak, transmit: transmit, ofdm: ofdm,
    ber: ber, needed: needed, width: width, shannon: shannon, link: link, analogueFacts: analogueFacts
  };
  root.Modulation = api;
  if (typeof module !== 'undefined') module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
