// NOAA APT decoder: turns the sound of a NOAA weather satellite pass into a picture.
// The satellites went off the air in 2025, so this works from recordings.
(function (root) {
  'use strict';
  const SDR = root.SDR = root.SDR || {};
  const WORDS = 4160, LINE = 2080;            // pixels per second, pixels per line

  // Strength of the 2400 Hz tone at 4160 readings a second.
  function envelope(x, rate) {
    const taps = Math.round(rate / 2400 * 4) | 1, h = SDR.lowpass(2100 / rate, Math.max(taps, 15));
    const n = x.length, w = 2 * Math.PI * 2400 / rate;
    // Shift the tone down to zero, once for each axis.
    const re = new Float32Array(n), im = new Float32Array(n);
    let c = 1, s = 0;
    const cw = Math.cos(w), sw = -Math.sin(w);
    for (let i = 0; i < n; i++) {
      re[i] = x[i] * c; im[i] = x[i] * s;
      const t = c * cw - s * sw; s = c * sw + s * cw; c = t;
      if ((i & 1023) === 0) { const m = Math.hypot(c, s); c /= m; s /= m; }
    }
    const count = Math.floor((n - h.length - 2) * WORDS / rate), out = new Float32Array(Math.max(0, count));
    const at = (k) => {
      let a = 0, b = 0;
      for (let t = 0; t < h.length; t++) { a += re[k + t] * h[t]; b += im[k + t] * h[t]; }
      return Math.sqrt(a * a + b * b);
    };
    let last = -1, v0 = 0, v1 = 0;
    for (let k = 0; k < count; k++) {
      const p = k * rate / WORDS, i = Math.floor(p), f = p - i;
      if (i !== last) { v0 = i === last + 1 ? v1 : at(i); v1 = at(i + 1); last = i; }
      out[k] = v0 * (1 - f) + v1 * f;
    }
    return out;
  }

  // Every line opens with seven pulses, each 2 pixels on and 2 pixels off.
  const SYNC = [];
  for (let i = 0; i < 40; i++) SYNC.push(i >= 4 && i < 32 ? ((i - 4) % 4 < 2 ? 1 : -1) : -1);

  // samples: Float32Array of sound. Returns { width, height, px, quality } or null if there is no APT signal.
  SDR.decodeApt = function (samples, rate) {
    const e = envelope(samples, rate);
    if (e.length < LINE * 4) return null;
    // Score every position for the start-of-line pattern.
    const n = e.length - 40, score = new Float32Array(n);
    const mean = SYNC.reduce((a, b) => a + b, 0) / 40, pat = SYNC.map((v) => v - mean);
    const energy = Math.sqrt(pat.reduce((a, b) => a + b * b, 0));
    for (let i = 0; i < n; i++) {
      let s = 0, m = 0, q = 0;
      for (let k = 0; k < 40; k++) { const v = e[i + k]; s += v * pat[k]; m += v; q += v * v; }
      const d = q - m * m / 40;
      score[i] = d > 1e-12 ? s / (Math.sqrt(d) * energy) : 0;
    }
    // Follow the line starts through the recording. The spacing barely changes, because the sound card and the
    // satellite clock are both steady, so a path that moves at most one or two pixels a line is searched for.
    const lines = Math.floor(n / LINE), reach = 2;
    if (lines < 4) return null;
    const cost = [], from = [];
    for (let y = 0; y < lines; y++) {
      const c = new Float32Array(LINE), f = new Int8Array(LINE), prev = cost[y - 1];
      for (let x = 0; x < LINE; x++) {
        let best = 0, d = 0;
        if (prev) { best = -1e9; for (let k = -reach; k <= reach; k++) { const v = prev[(x + k + LINE) % LINE] - Math.abs(k) * 0.12; if (v > best) { best = v; d = k; } } }
        c[x] = best + Math.max(0, score[y * LINE + x]); f[x] = d;
      }
      cost.push(c); from.push(f);
    }
    let x = 0;
    for (let i = 1; i < LINE; i++) if (cost[lines - 1][i] > cost[lines - 1][x]) x = i;
    const start = new Int32Array(lines);
    for (let y = lines - 1; y >= 0; y--) { start[y] = x; x = (x + from[y][x] + LINE) % LINE; }
    let quality = 0;
    for (let y = 0; y < lines; y++) quality += score[y * LINE + start[y]];
    quality /= lines;
    if (quality < 0.2) return null;
    const raw = new Float32Array(lines * LINE);
    let carry = 0;
    for (let y = 0; y < lines; y++) {
      if (y && start[y] - start[y - 1] > LINE / 2) carry--; else if (y && start[y] - start[y - 1] < -LINE / 2) carry++;
      const at = (y + carry) * LINE + start[y];
      for (let k = 0; k < LINE; k++) raw[y * LINE + k] = at + k >= 0 && at + k < e.length ? e[at + k] : 0;
    }
    // Ignore the darkest and brightest half percent when setting black and white.
    const some = Float32Array.from({ length: 40000 }, (_, i) => raw[Math.floor(i * raw.length / 40000)]).sort();
    const lo = some[200], hi = some[39800], px = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) { const v = (raw[i] - lo) / (hi - lo) * 255; px[i] = v < 0 ? 0 : v > 255 ? 255 : v; }
    return { width: LINE, height: lines, px, quality };
  };
  // Where the two pictures sit within a line.
  SDR.aptParts = { a: [86, 909], b: [1126, 909], all: [0, 2080] };
})(self);
