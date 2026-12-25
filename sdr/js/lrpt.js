// Meteor-M weather satellite decoder (LRPT, 137 MHz): radio signal in, picture strips out.
//
//   samples -> OQPSK demodulator -> Viterbi -> frames -> Reed-Solomon -> packets -> JPEG-like strips
//
// Packet layout and the interleaver follow the CCSDS standards and the MIT-licensed
// meteor_demod and meteor_decode by dbdexter-dev, which were also used to check the results.
(function (root) {
  'use strict';
  const SDR = root.SDR = root.SDR || {};

  // ---------- Demodulator ----------

  // OQPSK: the I and Q bits are half a symbol apart, so the signal is sampled twice per symbol.
  SDR.LrptDemod = class {
    constructor(rate, symbolRate) {
      this.rate = rate;
      this.symbolRate = symbolRate;
      this.sps = rate / symbolRate;
      this.PH = 32;
      this.order = Math.ceil(this.sps * 6);
      this.taps = this.order * 2 + 1;
      this.h = [];
      let energy = 0;
      for (let p = 0; p < this.PH; p++) {
        const h = new Float32Array(this.taps);
        for (let k = 0; k < this.taps; k++) {
          const t = (k - this.order + p / this.PH) / this.sps;
          const w = 0.5 + 0.5 * Math.cos(Math.PI * Math.min(1, Math.abs(t) / 6.2));
          h[k] = SDR.rrc(t, 0.6) * w;
          if (!p) energy += h[k] * h[k];
        }
        this.h.push(h);
      }
      for (const h of this.h) for (let k = 0; k < h.length; k++) h[k] /= Math.sqrt(energy);
      this.tail = new Float32Array((this.taps - 1) * 2);
      this.mu = 0;                       // samples until the next reading
      this.half = 0;                     // 0: reading I, 1: reading Q
      this.phase = 0; this.freq = 0;     // carrier, radians per half symbol
      this.gain = 1;
      this.drift = 0;                    // symbol clock error, as a fraction
      this.i = 0; this.pi = 0; this.pq = 0;
      this.quality = 0;                  // smoothed signal to noise ratio, linear
      this.mean = 1; this.square = 1;
      this.points = new Float32Array(512); this.pointAt = 0;
      this.setLocked(false);

      // Carrier search
      this.fft = new SDR.FFT(8192);
      this.sr = new Float64Array(8192); this.si = new Float64Array(8192); this.sn = 0;
      this.pow = new Float64Array(8192); this.passes = 0;
      this.found = 0;                    // how clearly the carrier search sees a Meteor signal
    }
    setBandwidth(carrier, clock) {       // as fractions of the symbol rate
      const loop = (bw) => { const t = bw / 0.53, d = 1 + 1.414 * t + t * t; return [2.828 * t / d, 4 * t * t / d]; };
      [this.ka, this.kb] = loop(carrier);
      [this.ta, this.tb] = loop(clock);
    }
    // Wide loops find the signal quickly, narrow ones hold on to a weak one.
    setLocked(on) {
      this.locked = on;
      if (on) this.setBandwidth(0.0012, 0.0003); else this.setBandwidth(0.003, 0.0008);
    }
    get offset() { return this.freq * 2 * this.symbolRate / (2 * Math.PI); }

    // Squaring an OQPSK signal leaves two lines, one symbol rate above and below twice its carrier.
    search(iq) {
      const n = 8192, { sr, si, pow } = this;
      for (let k = 0; k + 1 < iq.length; k += 2) {
        const a = iq[k], b = iq[k + 1];
        sr[this.sn] = a * a - b * b; si[this.sn] = 2 * a * b;
        if (++this.sn < n) continue;
        this.sn = 0;
        this.fft.run(sr, si);
        for (let i = 0; i < n; i++) pow[i] += sr[i] * sr[i] + si[i] * si[i];
        if (++this.passes < 6) continue;
        this.passes = 0;
        const bin = this.rate / n, line = this.symbolRate / bin, reach = Math.round(2 * 9000 / bin);
        const at = (x) => pow[((Math.round(x) % n) + n) % n];
        let best = 0, where = 0, sum = 0, count = 0;
        for (let d = -reach; d <= reach; d++) {
          const v = Math.sqrt(at(d + line) * at(d - line));
          sum += v; count++;
          if (v > best) { best = v; where = d; }
        }
        pow.fill(0);
        this.found = best / (sum / count);
        if (!this.locked && this.found > 5) {
          this.freq = Math.PI * (where * bin / 2) / this.symbolRate;
        }
      }
    }
    process(iq) {
      if (!this.locked) this.search(iq);
      const n = iq.length >> 1, { taps, tail, PH } = this;
      const x = new Float32Array((taps - 1 + n) * 2);
      x.set(tail); x.set(iq.subarray(0, n * 2), (taps - 1) * 2);
      const out = new Float32Array(2 * Math.ceil(n / this.sps + 4));
      let o = 0, { mu, half, phase, freq, gain, drift, i: I, pi, pq } = this;
      const step = this.sps / 2, lim = 0.001, fmax = Math.PI * 9500 / this.symbolRate;
      const TWO = 2 * Math.PI;
      for (let s = 0; s < n; s++) {
        while (mu < 1) {
          let p = Math.round(mu * PH);
          let newest = (s + taps - 1) * 2;
          if (p >= PH) { if (s + 1 >= n) p = PH - 1; else { p = 0; newest += 2; } }
          const h = this.h[p];
          let r = 0, q = 0;
          for (let k = 0, j = newest; k < taps; k++, j -= 2) { r += x[j] * h[k]; q += x[j + 1] * h[k]; }
          const c = Math.cos(phase), sn = Math.sin(phase);
          const re = (r * c + q * sn) * gain, im = (q * c - r * sn) * gain;
          phase += freq;
          mu += step * (1 + drift);
          if (half === 0) { I = re; half = 1; continue; }
          half = 0;
          const Q = im;
          if (o < out.length) { out[o++] = I; out[o++] = Q; }
          // Carrier
          const err = Math.tanh(I * 1.5) * Q - Math.tanh(Q * 1.5) * I;
          const e = err > 1 ? 1 : err < -1 ? -1 : err;
          phase += this.ka * e;
          freq += this.kb * e / 2;
          if (freq > fmax) freq = fmax; else if (freq < -fmax) freq = -fmax;
          if (phase > TWO) phase -= TWO; else if (phase < -TWO) phase += TWO;
          // Symbol clock
          let te = (pq > 0 ? Q : -Q) - (Q > 0 ? pq : -pq) + (pi > 0 ? I : -I) - (I > 0 ? pi : -pi);
          te = te > 2 ? 2 : te < -2 ? -2 : te;
          pi = I; pq = Q;
          mu += this.ta * te * this.sps * 0.25;
          drift += this.tb * te * 0.25;
          if (drift > lim) drift = lim; else if (drift < -lim) drift = -lim;
          // Level and quality
          const mag = (Math.abs(I) + Math.abs(Q)) / 2;
          gain *= 1 + 0.002 * (1 - Math.min(4, mag));
          this.mean += 0.0005 * (mag - this.mean);
          this.square += 0.0005 * ((I * I + Q * Q) / 2 - this.square);
          const pt = this.points;
          pt[this.pointAt] = I; pt[this.pointAt + 1] = Q;
          this.pointAt = (this.pointAt + 2) % pt.length;
        }
        mu -= 1;
      }
      if (!Number.isFinite(gain) || gain > 1e6) gain = 1;
      Object.assign(this, { mu, half, phase, freq, gain, drift, i: I, pi, pq });
      tail.set(x.subarray(n * 2));
      const spread = Math.max(1e-6, this.square - this.mean * this.mean);
      this.quality = this.mean * this.mean / spread;
      return out.subarray(0, o);
    }
  };

  // ---------- Interleaver (only in the 80k mode) ----------

  const BRANCHES = 36, DELAY = 2048 * BRANCHES, RING = BRANCHES * DELAY;
  // Every 72 bits are preceded by the marker 00100111. A quarter-turn error in the carrier flips every other bit.
  const MARKER = [1, 1, -1, 1, 1, -1, -1, -1];

  SDR.Deinterleaver = class {
    constructor() {
      this.ring = new Int8Array(RING);
      this.at = 0; this.buf = []; this.sync = null; this.fill = 0; this.bad = 0;
    }
    push(soft) {
      const old = this.buf, s = new Float32Array(old.length + soft.length);
      s.set(old); s.set(soft, old.length);
      const out = [];
      const block = 80 * 32;
      let p = 0;
      while (s.length - p >= block + 80) {
        let best = 0, phase = 0, kind = 0, here = 0, total = 0;
        for (let k = 0; k < block; k++) total += Math.abs(s[p + k]);
        for (let ph = 0; ph < 80; ph++) {
          let even = 0, odd = 0;
          for (let b = 0; b < 32; b++) {
            const a = p + ph + b * 80;
            for (let i = 0; i < 8; i += 2) { even += s[a + i] * MARKER[i]; odd += s[a + i + 1] * MARKER[i + 1]; }
          }
          const same = Math.abs(even + odd), flip = Math.abs(even - odd);
          const v = Math.max(same, flip), kd = same >= flip ? (even + odd > 0 ? 0 : 1) : (even - odd > 0 ? 2 : 3);
          if (ph === 0) here = v;
          if (v > best) { best = v; phase = ph; kind = kd; if (ph === 0) this.kind0 = kd; }
          if (ph === 0) this.kind0 = kd;
        }
        const strength = best / (total / 10);
        if (this.sync === null) {
          if (strength < 0.4) { p += block; continue; }
          p += phase; this.sync = kind; this.bad = 0;
        } else if (phase !== 0 && here < best * 0.6) {
          // The marker moved: a bit slip. Wait for it to repeat before moving with it.
          if (++this.bad >= 2 && strength > 0.4) { p += phase; this.sync = kind; this.bad = 0; }
        } else { this.bad = 0; if (strength > 0.4) this.sync = this.kind0; }
        const g0 = this.sync & 1 ? -1 : 1, g1 = this.sync & 2 ? -g0 : g0;
        const chunk = new Float32Array(32 * 72);
        let c = 0;
        for (let b = 0; b < 32 && p + b * 80 + 80 <= s.length; b++) {
          const a = p + b * 80 + 8;
          for (let i = 0; i < 72; i++) {
            const v = s[a + i] * (i & 1 ? g1 : g0) * 48;
            const w = (this.at - (i % BRANCHES) * DELAY + RING) % RING;
            this.ring[w] = v > 127 ? 127 : v < -127 ? -127 : v;
            chunk[c++] = this.ring[(this.at + DELAY) % RING] / 48;
            this.at = (this.at + 1) % RING;
            this.fill++;
          }
        }
        // The first bits only come out complete once the whole memory has been filled.
        if (this.fill > RING - DELAY) out.push(chunk.subarray(0, c));
        p += block;
      }
      this.buf = s.slice(p);
      return out;
    }
  };

  // ---------- Viterbi decoder, rate 1/2, constraint length 7 ----------

  const G1 = 0x79, G2 = 0x5b;
  const parity = (v) => { v ^= v >> 4; v ^= v >> 2; v ^= v >> 1; return v & 1; };
  const OUT = new Uint8Array(128);
  for (let r = 0; r < 128; r++) OUT[r] = parity(r & G1) << 1 | parity(r & G2);
  const DEPTH = 96;

  SDR.Viterbi = class {
    constructor() {
      this.m = new Float32Array(64); this.next = new Float32Array(64);
      this.dec = new Uint8Array(0); this.held = 0; this.enc = 0;
    }
    // a and b hold the two soft bits of each step. Returns the decoded bits, DEPTH steps late.
    decode(a, b, n) {
      const total = this.held + n, dec = new Uint8Array(total * 64);
      dec.set(this.dec);
      let m = this.m, next = this.next;
      for (let k = 0, d = this.held * 64; k < n; k++, d += 64) {
        const x = a[k], y = b[k];
        const bm = [x + y, x - y, y - x, -x - y];
        for (let i = 0; i < 32; i++) {
          const v = bm[OUT[2 * i]], m0 = m[2 * i], m1 = m[2 * i + 1];
          const p = m0 + v, q = m1 - v;
          if (p >= q) next[i] = p; else { next[i] = q; dec[d + i] = 1; }
          const r = m0 - v, s = m1 + v;
          if (r >= s) next[i + 32] = r; else { next[i + 32] = s; dec[d + i + 32] = 1; }
        }
        const t = m; m = next; next = t;
        if ((k & 255) === 255) { const z = m[0]; for (let i = 0; i < 64; i++) m[i] -= z; }
      }
      this.m = m; this.next = next;
      let st = 0;
      for (let i = 1; i < 64; i++) if (m[i] > m[st]) st = i;
      const count = Math.max(0, total - DEPTH), bits = new Uint8Array(count);
      for (let k = total - 1; k >= 0; k--) {
        if (k < count) bits[k] = st >> 5;
        st = ((st << 1) | dec[k * 64 + st]) & 63;
      }
      this.held = total - count;
      this.dec = dec.slice(count * 64);
      return bits;
    }
  };
  // Encodes the bits again and counts how many received bits disagree: the raw error rate of the link.
  function errorRate(bits, a, b, from) {
    let reg = 0, bad = 0, n = 0;
    for (let k = 0; k < bits.length; k++) {
      reg = (reg >> 1) | (bits[k] << 6);
      if (k < 7) continue;
      const o = OUT[reg];
      if ((a[from + k] < 0 ? 1 : 0) !== o >> 1) bad++;
      if ((b[from + k] < 0 ? 1 : 0) !== (o & 1)) bad++;
      n += 2;
    }
    return n ? bad / n : 1;
  }

  // ---------- Reed-Solomon (255,223), four codewords per frame ----------

  const EXP = new Uint8Array(512), LOG = new Int16Array(256);
  for (let i = 0, x = 1; i < 255; i++) { EXP[i] = EXP[i + 255] = x; LOG[x] = i; x <<= 1; if (x & 256) x ^= 0x187; }
  const mul = (a, b) => a && b ? EXP[LOG[a] + LOG[b]] : 0;
  const inv = (a) => EXP[255 - LOG[a]];
  const beta = (p) => EXP[(((11 * p) % 255) + 255) % 255];

  SDR.rsDecode = function (r) {               // corrects 255 bytes in place, returns the count or -1
    const S = new Uint8Array(32);
    let any = 0;
    for (let i = 0; i < 32; i++) {
      const x = LOG[beta(112 + i)];
      let v = 0;
      for (let k = 0; k < 255; k++) v = (v ? EXP[LOG[v] + x] : 0) ^ r[k];
      S[i] = v; any |= v;
    }
    if (!any) return 0;
    let L = 0, m = 1, b = 1, C = new Uint8Array(33), B = new Uint8Array(33);
    C[0] = B[0] = 1;
    for (let n = 0; n < 32; n++) {
      let d = S[n];
      for (let i = 1; i <= L; i++) d ^= mul(C[i], S[n - i]);
      if (!d) { m++; continue; }
      const T = C.slice(), f = mul(d, inv(b));
      for (let i = m; i < 33; i++) C[i] ^= mul(f, B[i - m]);
      if (2 * L <= n) { L = n + 1 - L; B = T; b = d; m = 1; } else m++;
    }
    if (L > 16) return -1;
    const O = new Uint8Array(32);
    for (let i = 0; i < 32; i++) for (let j = 0; j <= Math.min(i, L); j++) O[i] ^= mul(C[j], S[i - j]);
    const at = [], fix = [];
    for (let p = 0; p < 255; p++) {
      const xi = beta(-p);
      let v = 0;
      for (let i = L; i >= 0; i--) v = mul(v, xi) ^ C[i];
      if (v) continue;
      let num = 0, den = 0;
      for (let i = 31; i >= 0; i--) num = mul(num, xi) ^ O[i];
      const x2 = mul(xi, xi);
      for (let i = (L & 1 ? L : L - 1); i > 0; i -= 2) den = mul(den, x2) ^ C[i];
      if (!den) return -1;
      at.push(254 - p);
      fix.push(mul(mul(num, inv(den)), beta(-111 * p)));
    }
    if (at.length !== L) return -1;
    for (let i = 0; i < L; i++) r[at[i]] ^= fix[i];
    return L;
  };
  // Generator polynomial and encoder, used by the demo signal.
  let GEN = null;
  SDR.rsEncode = function (data) {            // 223 bytes in, 32 check bytes out
    if (!GEN) {
      GEN = [1];
      for (let i = 0; i < 32; i++) {
        const x = beta(112 + i), g = new Array(GEN.length + 1).fill(0);
        for (let k = 0; k < GEN.length; k++) { g[k] ^= GEN[k]; g[k + 1] ^= mul(GEN[k], x); }
        GEN = g;
      }
    }
    const p = new Uint8Array(32);
    for (let i = 0; i < 223; i++) {
      const f = data[i] ^ p[0];
      p.copyWithin(0, 1); p[31] = 0;
      if (f) for (let k = 0; k < 32; k++) p[k] ^= mul(GEN[k + 1], f);
    }
    return p;
  };

  // Scrambling pattern that keeps the transmitted bits lively.
  const PN = new Uint8Array(1020);
  for (let i = 0, st = 0xff; i < 1020; i++) {
    for (let b = 0; b < 8; b++) {
      PN[i] = PN[i] << 1 | (st & 1);
      const nb = (st >> 7 ^ st >> 5 ^ st >> 3 ^ st) & 1;
      st = st >> 1 | nb << 7;
    }
  }
  SDR.lrptPN = PN;

  // ---------- Pictures: a fixed-table JPEG variant ----------

  const ZIGZAG = [0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
    35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63];
  const QUANT = [16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57, 69, 56, 14, 17, 22, 29, 51, 87, 80, 62,
    18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92, 49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99];
  const DC_LEN = [0, 1, 5, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0];
  const DC_VAL = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11];
  const AC_LEN = [0, 2, 1, 3, 3, 2, 4, 3, 5, 5, 4, 4, 0, 0, 1, 125];
  const AC_VAL = [1, 2, 3, 0, 4, 17, 5, 18, 33, 49, 65, 6, 19, 81, 97, 7, 34, 113, 20, 50, 129, 145, 161, 8, 35, 66, 177, 193, 21, 82, 209, 240,
    36, 51, 98, 114, 130, 9, 10, 22, 23, 24, 25, 26, 37, 38, 39, 40, 41, 42, 52, 53, 54, 55, 56, 57, 58, 67, 68, 69, 70, 71, 72, 73, 74, 83, 84,
    85, 86, 87, 88, 89, 90, 99, 100, 101, 102, 103, 104, 105, 106, 115, 116, 117, 118, 119, 120, 121, 122, 131, 132, 133, 134, 135, 136, 137, 138,
    146, 147, 148, 149, 150, 151, 152, 153, 154, 162, 163, 164, 165, 166, 167, 168, 169, 170, 178, 179, 180, 181, 182, 183, 184, 185, 186, 194,
    195, 196, 197, 198, 199, 200, 201, 202, 210, 211, 212, 213, 214, 215, 216, 217, 218, 225, 226, 227, 228, 229, 230, 231, 232, 233, 234, 241,
    242, 243, 244, 245, 246, 247, 248, 249, 250];
  function huffman(lengths, values) {
    const map = new Map(), codes = new Map();
    let code = 0, k = 0;
    lengths.forEach((n, i) => {
      for (let j = 0; j < n; j++) { map.set((i + 1) << 16 | code, values[k]); codes.set(values[k], [code, i + 1]); code++; k++; }
      code <<= 1;
    });
    return { map, codes };
  }
  const DC = huffman(DC_LEN, DC_VAL), AC = huffman(AC_LEN, AC_VAL);
  SDR.lrptJpeg = { ZIGZAG, DC, AC };
  SDR.lrptQuant = function (q) {
    const f = q < 50 ? 5000 / q : 200 - 2 * q;
    return QUANT.map((v) => Math.max(1, Math.floor((Math.floor(v * Math.floor(f) / 50) + 1) / 2)));
  };
  const COS = new Float32Array(64);
  for (let x = 0; x < 8; x++) for (let u = 0; u < 8; u++) COS[x * 8 + u] = Math.cos((2 * x + 1) * u * Math.PI / 16) * (u ? 0.5 : Math.SQRT1_2 / 2);
  SDR.lrptCos = COS;

  // One packet holds 14 blocks of 8 by 8 pixels. Returns 112 x 8 pixels, or null if the data is damaged.
  SDR.decodeStrip = function (data, from, q) {
    const out = new Uint8Array(112 * 8), quant = SDR.lrptQuant(q);
    let byte = from, bit = 7;
    const read = () => {
      if (byte >= data.length) throw 0;
      const v = data[byte] >> bit & 1;
      if (--bit < 0) { bit = 7; byte++; }
      return v;
    };
    const symbol = (map) => {
      let code = 0;
      for (let l = 1; l <= 16; l++) { code = code << 1 | read(); const v = map.get(l << 16 | code); if (v !== undefined) return v; }
      throw 0;
    };
    const value = (n) => { let v = 0; for (let i = 0; i < n; i++) v = v << 1 | read(); return n && v < 1 << (n - 1) ? v - (1 << n) + 1 : v; };
    const c = new Float32Array(64), t = new Float32Array(64);
    let dc = 0, good = 0;
    try {
      for (let b = 0; b < 14; b++) {
        c.fill(0);
        dc += value(symbol(DC.map));
        c[0] = dc * quant[0];
        for (let k = 1; k < 64; k++) {
          const s = symbol(AC.map);
          if (s === 0) break;
          k += s >> 4;
          if (k > 63) throw 0;
          const z = ZIGZAG[k];
          c[z] = value(s & 15) * quant[z];
        }
        for (let y = 0; y < 8; y++) for (let x = 0; x < 8; x++) {
          let v = 0;
          for (let u = 0; u < 8; u++) v += c[y * 8 + u] * COS[x * 8 + u];
          t[y * 8 + x] = v;
        }
        for (let x = 0; x < 8; x++) for (let y = 0; y < 8; y++) {
          let v = 128;
          for (let u = 0; u < 8; u++) v += t[u * 8 + x] * COS[y * 8 + u];
          out[y * 112 + b * 8 + x] = v < 0 ? 0 : v > 255 ? 255 : v + 0.5;
        }
        good++;
      }
    } catch (e) { if (e !== 0) throw e; }
    return good > 0 ? out : null;
  };

  // ---------- From soft bits to picture strips ----------

  const popcount = (v) => { v -= v >>> 1 & 0x55555555; v = (v & 0x33333333) + (v >>> 2 & 0x33333333); return ((v + (v >>> 4) & 0x0f0f0f0f) * 0x01010101) >>> 24; };
  const SYNC = 0x1acffc1d;
  const STEP = 1024;

  SDR.LrptDecoder = class {
    // onStrip receives { apid, seq, column, pixels }
    constructor(mode, onStrip) {
      this.interleave = mode === '80k' ? new SDR.Deinterleaver() : null;
      this.onStrip = onStrip;
      this.soft = new Float32Array(0);
      this.way = null;                   // which of the eight possible bit arrangements fits
      this.vit = null; this.bad = 0; this.idle = 0;
      this.last = 0; this.reg = 0; this.need = -1; this.frame = new Uint8Array(1024); this.synced = 0;
      this.streams = new Map();
      this.stats = { ber: 0.5, frames: 0, failed: 0, corrected: 0, strips: 0, locked: false, craft: null };
    }
    push(soft) {
      if (this.interleave) for (const c of this.interleave.push(soft)) this.bitsIn(c);
      else this.bitsIn(soft);
    }
    bitsIn(add) {
      const s = new Float32Array(this.soft.length + add.length);
      s.set(this.soft); s.set(add, this.soft.length);
      let p = 0;
      while (s.length - p >= 2 * STEP + 2) {
        if (this.way === null && !this.findWay(s, p)) { p += 2 * STEP; continue; }
        const [a, b] = this.pair(s, p, this.way);
        const hist = this.hist;
        const bits = this.vit.decode(a, b, STEP);
        // Compare against the received bits of the same moment, which are DEPTH steps old.
        const A = new Float32Array(hist.a.length + STEP), B = new Float32Array(hist.b.length + STEP);
        A.set(hist.a); A.set(a, hist.a.length); B.set(hist.b); B.set(b, hist.b.length);
        const ber = errorRate(bits, A, B, 0);
        hist.a = A.slice(bits.length); hist.b = B.slice(bits.length);
        this.stats.ber += 0.2 * (ber - this.stats.ber);
        this.bad = ber > 0.155 ? this.bad + 1 : 0;
        this.takeBits(bits);
        // No good frame for a while means the arrangement is wrong or the signal has gone.
        if (this.bad > 10 || ++this.idle > 40) { this.way = null; this.stats.locked = false; this.need = -1; }
        p += 2 * STEP;
      }
      this.soft = s.slice(p);
    }
    pair(s, p, w) {
      const a = new Float32Array(STEP), b = new Float32Array(STEP), sign = w & 2 ? -1 : 1, off = w & 1;
      for (let k = 0, j = p + off; k < STEP; k++, j += 2) { a[k] = s[j]; b[k] = s[j + 1] * sign; }
      return w & 4 ? [b, a] : [a, b];
    }
    findWay(s, p) {
      let best = 1, way = 0;
      for (let w = 0; w < 8; w++) {
        const [a, b] = this.pair(s, p, w);
        const bits = new SDR.Viterbi().decode(a, b, STEP);
        const e = errorRate(bits, a, b, 0);
        if (e < best) { best = e; way = w; }
      }
      this.stats.ber += 0.2 * (best - this.stats.ber);
      if (best > 0.145) return false;
      this.way = way; this.vit = new SDR.Viterbi(); this.hist = { a: new Float32Array(0), b: new Float32Array(0) };
      this.bad = 0; this.idle = 0;
      return true;
    }
    takeBits(bits) {
      for (let k = 0; k < bits.length; k++) {
        const bit = bits[k] ^ this.last;          // each bit is sent as a change from the one before
        this.last = bits[k];
        if (this.need < 0) {
          this.reg = (this.reg << 1 | bit) >>> 0;
          if (popcount(this.reg ^ SYNC) <= 3) this.need = 0;
          continue;
        }
        const n = this.need++;
        if (n < 8160) { this.frame[n >> 3] = this.frame[n >> 3] << 1 | bit; if (n === 8159) this.endFrame(); continue; }
        this.reg = (this.reg << 1 | bit) >>> 0;   // the next marker should follow directly
        if (n === 8191) {
          const e = popcount(this.reg ^ SYNC);
          if (e <= 3 || (this.synced > 0 && e <= 10)) this.need = 0;
          else { this.need = -1; this.synced = 0; }
        }
      }
    }
    endFrame() {
      const f = new Uint8Array(1020), word = new Uint8Array(255);
      let fixed = 0, lost = false;
      for (let i = 0; i < 1020; i++) f[i] = this.frame[i] ^ PN[i];
      for (let c = 0; c < 4; c++) {
        for (let i = 0; i < 255; i++) word[i] = f[i * 4 + c];
        const e = SDR.rsDecode(word);
        if (e < 0) { lost = true; continue; }
        fixed += e;
        for (let i = 0; i < 255; i++) f[i * 4 + c] = word[i];
      }
      const st = this.stats;
      if (lost) { st.failed++; if (this.synced > 0) this.synced--; return; }
      st.frames++; st.corrected += fixed; st.locked = true;
      this.synced = 4; this.idle = 0;
      this.frameData(f);
    }
    frameData(f) {
      if (f[0] >> 6 !== 1) return;
      const channel = f[1] & 63, counter = f[2] << 16 | f[3] << 8 | f[4];
      this.stats.craft = (f[0] & 63) << 2 | f[1] >> 6;
      if (channel === 63) return;                 // filler
      let s = this.streams.get(channel);
      if (!s) { s = { next: -1, buf: null }; this.streams.set(channel, s); }
      if (counter !== s.next) s.buf = null;       // a frame is missing, so the packet it cut in half is lost
      s.next = (counter + 1) & 0xffffff;
      const first = (f[8] & 7) << 8 | f[9], data = f.subarray(10, 892);
      if (first === 0x7ff) { if (s.buf) { s.buf = join(s.buf, data); this.packets(s); } return; }
      if (first > 881) { s.buf = null; return; }
      if (s.buf) { s.buf = join(s.buf, data.subarray(0, first)); this.packets(s); }
      s.buf = data.slice(first);
      this.packets(s);
    }
    packets(s) {
      let b = s.buf, p = 0;
      while (b.length - p >= 6) {
        const len = (b[p + 4] << 8 | b[p + 5]) + 7;
        if (len > 4096) { s.buf = null; return; }
        if (b.length - p < len) break;
        this.packet(b.subarray(p, p + len));
        p += len;
      }
      s.buf = b.slice(p);
    }
    packet(k) {
      const apid = (k[0] & 7) << 8 | k[1], seq = (k[2] & 63) << 8 | k[3];
      if (apid < 64 || apid > 69 || k.length < 24) return;
      const column = k[14], q = k[19];
      if (column > 182 || column % 14 || !q) return;
      const pixels = SDR.decodeStrip(k, 20, q);
      if (!pixels) return;
      this.stats.strips++;
      this.onStrip({ apid, seq, column: column / 14, pixels });
    }
  };
  function join(a, b) { const o = new Uint8Array(a.length + b.length); o.set(a); o.set(b, a.length); return o; }

  // ---------- Putting strips together ----------

  // Every 8 image lines take 43 packets: 14 for each of three channels, lowest channel first, then telemetry.
  SDR.LrptImage = class {
    constructor() { this.strips = []; this.seq = null; this.apids = []; this.base = 0; this.top = Infinity; this.bottom = -Infinity; }
    add(s) {
      if (this.seq === null) this.seq = s.seq + 16384;
      else this.seq += ((s.seq - this.seq % 16384 + 8192 + 16384) % 16384) - 8192;
      const strip = { apid: s.apid, start: this.seq - s.column, column: s.column, pixels: s.pixels };
      this.strips.push(strip);
      let moved = false;
      if (!this.apids.includes(s.apid)) {
        this.apids.push(s.apid); this.apids.sort((a, b) => a - b);
        if (s.apid === this.apids[0]) { this.base = strip.start % 43; moved = true; }
      }
      strip.row = Math.floor((strip.start - this.base + 1) / 43);
      if (moved) {
        this.top = Infinity; this.bottom = -Infinity;
        for (const t of this.strips) { t.row = Math.floor((t.start - this.base + 1) / 43); this.grow(t.row); }
      } else this.grow(strip.row);
      return { strip, moved };
    }
    grow(r) { if (r < this.top) this.top = r; if (r > this.bottom) this.bottom = r; }
    get rows() { return this.strips.length ? this.bottom - this.top + 1 : 0; }
    get width() { return 1568; }
    get height() { return this.rows * 8; }
    // One channel as grey pixels, with a mask of what was received.
    channel(apid) {
      const w = 1568, h = this.height, px = new Uint8Array(w * h), got = new Uint8Array(w * h);
      for (const s of this.strips) {
        if (s.apid !== apid) continue;
        for (let y = 0; y < 8; y++) {
          const at = ((s.row - this.top) * 8 + y) * w + s.column * 112;
          px.set(s.pixels.subarray(y * 112, y * 112 + 112), at);
          got.fill(1, at, at + 112);
        }
      }
      return { px, got, w, h };
    }
  };
})(self);
