// Signal processing building blocks shared by every tool: FFT, filters, mixers.
// Samples are "interleaved": I0, Q0, I1, Q1, ... as 32-bit floats between -1 and 1.
(function (root) {
  'use strict';
  const SDR = root.SDR = root.SDR || {};

  // ---------- Sample formats ----------

  const U8 = new Float32Array(256);
  for (let i = 0; i < 256; i++) U8[i] = (i - 127.5) / 127.5;

  // format: 'u8' (what the dongle sends), 's16' or 'f32'
  SDR.toFloat = function (buffer, format) {
    if (format === 'f32') return new Float32Array(buffer, 0, buffer.byteLength >> 2);
    if (format === 's16') {
      const s = new Int16Array(buffer, 0, buffer.byteLength >> 1);
      const o = new Float32Array(s.length);
      for (let i = 0; i < s.length; i++) o[i] = s[i] / 32768;
      return o;
    }
    const u = new Uint8Array(buffer);
    const o = new Float32Array(u.length);
    for (let i = 0; i < u.length; i++) o[i] = U8[u[i]];
    return o;
  };

  // ---------- FFT (radix 2, in place) ----------

  SDR.FFT = class {
    constructor(n) {
      this.n = n;
      this.cos = new Float64Array(n / 2);
      this.sin = new Float64Array(n / 2);
      for (let i = 0; i < n / 2; i++) {
        this.cos[i] = Math.cos(2 * Math.PI * i / n);
        this.sin[i] = Math.sin(2 * Math.PI * i / n);
      }
      const bits = Math.log2(n);
      this.rev = new Uint32Array(n);
      for (let i = 0; i < n; i++) {
        let r = 0;
        for (let b = 0; b < bits; b++) if (i & (1 << b)) r |= 1 << (bits - 1 - b);
        this.rev[i] = r;
      }
    }
    run(re, im) {
      const { n, cos, sin, rev } = this;
      for (let i = 0; i < n; i++) {
        const j = rev[i];
        if (j > i) {
          let t = re[i]; re[i] = re[j]; re[j] = t;
          t = im[i]; im[i] = im[j]; im[j] = t;
        }
      }
      for (let size = 2; size <= n; size *= 2) {
        const half = size / 2, step = n / size;
        for (let s = 0; s < n; s += size) {
          for (let k = 0, t = 0; k < half; k++, t += step) {
            const a = s + k, b = a + half;
            const wr = cos[t], wi = -sin[t];
            const xr = re[b] * wr - im[b] * wi;
            const xi = re[b] * wi + im[b] * wr;
            re[b] = re[a] - xr; im[b] = im[a] - xi;
            re[a] += xr; im[a] += xi;
          }
        }
      }
    }
  };

  // Four-term Blackman-Harris window: strong signals do not hide weak neighbours.
  SDR.blackmanHarris = function (n) {
    const w = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const p = 2 * Math.PI * i / n;
      w[i] = 0.35875 - 0.48829 * Math.cos(p) + 0.14128 * Math.cos(2 * p) - 0.01168 * Math.cos(3 * p);
    }
    return w;
  };

  // Average power spectrum in dB relative to a full-scale carrier, lowest frequency first.
  SDR.Spectrum = class {
    constructor(size) {
      this.size = size;
      this.fft = new SDR.FFT(size);
      this.win = SDR.blackmanHarris(size);
      this.gain = this.win.reduce((a, b) => a + b, 0);
      this.re = new Float64Array(size);
      this.im = new Float64Array(size);
      this.sum = new Float64Array(size);
      this.count = 0;
    }
    // Adds one block of `size` samples starting at sample `at`.
    add(iq, at) {
      const { size, win, re, im, sum } = this;
      for (let i = 0, j = at * 2; i < size; i++, j += 2) { re[i] = iq[j] * win[i]; im[i] = iq[j + 1] * win[i]; }
      this.fft.run(re, im);
      for (let i = 0; i < size; i++) sum[i] += re[i] * re[i] + im[i] * im[i];
      this.count++;
    }
    take() {
      const { size, sum } = this;
      const out = new Float32Array(size);
      const k = 1 / (Math.max(1, this.count) * this.gain * this.gain);
      const half = size / 2;
      for (let i = 0; i < size; i++) out[i] = 10 * Math.log10(sum[(i + half) % size] * k + 1e-14);
      sum.fill(0);
      this.count = 0;
      return out;
    }
  };

  // ---------- Filters ----------

  // Low-pass FIR. cutoff is a fraction of the sample rate (0 to 0.5), gain 1 at DC.
  SDR.lowpass = function (cutoff, taps) {
    taps |= 1;
    const h = new Float32Array(taps), mid = (taps - 1) / 2;
    let sum = 0;
    for (let i = 0; i < taps; i++) {
      const x = i - mid;
      const sinc = x === 0 ? 2 * cutoff : Math.sin(2 * Math.PI * cutoff * x) / (Math.PI * x);
      const w = 0.42 - 0.5 * Math.cos(2 * Math.PI * i / (taps - 1)) + 0.08 * Math.cos(4 * Math.PI * i / (taps - 1));
      h[i] = sinc * w;
      sum += h[i];
    }
    for (let i = 0; i < taps; i++) h[i] /= sum;
    return h;
  };

  // Shifts a signal to zero frequency, filters it and lowers the sample rate by a whole number.
  SDR.Downconverter = class {
    constructor(rate, offset, decim, cutoffHz, taps) {
      this.rate = rate;
      this.decim = decim;
      this.h = SDR.lowpass(cutoffHz / rate, taps || Math.max(31, decim * 10 + 1));
      this.tail = new Float32Array((this.h.length - 1) * 2);
      this.skip = 0;
      this.pr = 1; this.pi = 0;
      this.setOffset(offset || 0);
    }
    setOffset(hz) {
      this.offset = hz;
      const w = -2 * Math.PI * hz / this.rate;
      this.wr = Math.cos(w); this.wi = Math.sin(w);
    }
    process(iq) {
      const { h, decim, tail } = this;
      const n = iq.length >> 1, hl = h.length, hist = hl - 1;
      const x = new Float32Array((hist + n) * 2);
      x.set(tail);
      if (this.offset) {
        let { pr, pi } = this;
        const { wr, wi } = this;
        for (let i = 0, j = hist * 2; i < n; i++, j += 2) {
          const a = iq[2 * i], b = iq[2 * i + 1];
          x[j] = a * pr - b * pi;
          x[j + 1] = a * pi + b * pr;
          const t = pr * wr - pi * wi;
          pi = pr * wi + pi * wr;
          pr = t;
        }
        const m = 1 / Math.hypot(pr, pi);
        this.pr = pr * m; this.pi = pi * m;
      } else {
        x.set(iq.subarray(0, n * 2), hist * 2);
      }
      const count = Math.max(0, Math.ceil((n - this.skip) / decim));
      const out = new Float32Array(count * 2);
      let at = this.skip;
      for (let k = 0; k < count; k++, at += decim) {
        let r = 0, q = 0;
        for (let t = 0, j = at * 2; t < hl; t++, j += 2) { r += x[j] * h[t]; q += x[j + 1] * h[t]; }
        out[2 * k] = r; out[2 * k + 1] = q;
      }
      this.skip = at - n;
      tail.set(x.subarray(n * 2));
      return out;
    }
  };

  // The same filter and rate change for ordinary (real) samples such as audio.
  SDR.RealDecimator = class {
    constructor(rate, decim, cutoffHz, taps) {
      this.decim = decim;
      this.h = SDR.lowpass(cutoffHz / rate, taps || Math.max(31, decim * 10 + 1));
      this.tail = new Float32Array(this.h.length - 1);
      this.skip = 0;
    }
    process(input) {
      const { h, decim, tail } = this;
      const n = input.length, hl = h.length;
      const x = new Float32Array(hl - 1 + n);
      x.set(tail); x.set(input, hl - 1);
      const count = Math.max(0, Math.ceil((n - this.skip) / decim));
      const out = new Float32Array(count);
      let at = this.skip;
      for (let k = 0; k < count; k++, at += decim) {
        let s = 0;
        for (let t = 0; t < hl; t++) s += x[at + t] * h[t];
        out[k] = s;
      }
      this.skip = at - n;
      tail.set(x.subarray(n));
      return out;
    }
  };

  // Root-raised-cosine pulse, the filter shape Meteor satellites use. t is in symbols.
  SDR.rrc = function (t, a) {
    if (Math.abs(t) < 1e-9) return 1 - a + 4 * a / Math.PI;
    const x = 4 * a * t;
    if (Math.abs(Math.abs(x) - 1) < 1e-6) {
      return a / Math.SQRT2 * ((1 + 2 / Math.PI) * Math.sin(Math.PI / (4 * a)) + (1 - 2 / Math.PI) * Math.cos(Math.PI / (4 * a)));
    }
    return (Math.sin(Math.PI * t * (1 - a)) + x * Math.cos(Math.PI * t * (1 + a))) / (Math.PI * t * (1 - x * x));
  };

  // A long table of Gaussian noise. Reading it from random places is much faster than making new noise.
  let noise = null;
  SDR.noiseTable = function () {
    if (noise) return noise;
    noise = new Float32Array(1 << 18);
    for (let i = 0; i < noise.length; i += 2) {
      const r = Math.sqrt(-2 * Math.log(1 - Math.random())), a = 2 * Math.PI * Math.random();
      noise[i] = r * Math.cos(a); noise[i + 1] = r * Math.sin(a);
    }
    return noise;
  };
  SDR.addNoise = function (iq, sigma) {
    const t = SDR.noiseTable(), mask = t.length - 1;
    // Short pieces, so that no stretch long enough to look like a message ever comes back.
    for (let i = 0; i < iq.length; i += 256) {
      const start = (Math.random() * t.length) | 0, end = Math.min(iq.length, i + 256);
      for (let k = i, j = start; k < end; k++, j++) iq[k] += sigma * t[j & mask];
    }
    return iq;
  };
})(self);
