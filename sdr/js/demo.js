// Simulated signals, so every tool can be tried without a receiver.
// They go through exactly the same decoding steps as the real thing.
(function (root) {
  'use strict';
  const SDR = root.SDR = root.SDR || {};
  SDR.demos = {};

  // ---------- A band full of stations, for the spectrum analyser and the radio ----------

  const SINE = new Float32Array(4096);
  for (let i = 0; i < 4096; i++) SINE[i] = Math.sin(2 * Math.PI * i / 4096);
  const sin = (cycles) => SINE[((cycles - Math.floor(cycles)) * 4096) & 4095];

  // Made-up stations: frequency in MHz, kind and level in dB relative to full scale.
  const STATIONS = [
    [88.4, 'fm', -34], [89.3, 'fm', -52], [90.7, 'fm', -29], [92.1, 'fm', -45], [93.4, 'fm', -38], [94.8, 'fm', -55],
    [96.3, 'fm', -31], [97.2, 'fm', -48], [98.5, 'fm', -27], [99.2, 'fm', -44], [99.8, 'fm', -36], [100.7, 'fm', -41], [101.6, 'fm', -30],
    [103.1, 'fm', -50], [104.4, 'fm', -33], [105.9, 'fm', -42], [107.2, 'fm', -37],
    [118.3, 'am', -48], [121.5, 'am', -58], [124.85, 'am', -44], [127.65, 'am', -50], [131.725, 'am', -47],
    [137.9, 'digital', -52], [144.8, 'nfm', -50], [145.5, 'nfm', -46], [145.65, 'nfm', -40], [156.8, 'nfm', -49], [162.0, 'nfm', -55],
    [433.92, 'burst', -38], [434.5, 'nfm', -49], [446.1, 'nfm', -45], [868.3, 'burst', -42], [1090, 'burst', -45], [1575.42, 'cw', -70]
  ];

  SDR.demos.band = class {
    constructor(cfg) {
      this.rate = cfg.rate; this.frequency = cfg.frequency; this.t = 0;
      this.state = STATIONS.map((s, i) => ({ hz: s[0] * 1e6, kind: s[1], amp: 10 ** (s[2] / 20), seed: i + 1, car: Math.random(), mod: 0 }));
    }
    tune(hz) { this.frequency = hz; }
    // A slow tune, different for every station.
    audio(seed, t) {
      const notes = [0, 4, 7, 12, 7, 4, 2, 5, 9, 5, 2, -1], k = Math.floor(t * 2.5 + seed * 3);
      const f = 220 * 2 ** ((notes[(k * (seed % 5 + 1)) % notes.length] + seed % 7) / 12);
      const env = Math.exp(-3 * ((t * 2.5 + seed * 3) % 1));
      return env * (0.6 * sin(f * t) + 0.25 * sin(2 * f * t) + 0.15 * sin(3 * f * t));
    }
    block(n) {
      const iq = new Float32Array(n * 2), { rate, frequency } = this, dt = 1 / rate;
      for (const s of this.state) {
        const off = s.hz - frequency;
        if (Math.abs(off) > rate / 2 + 80e3) continue;
        const step = off * dt;
        let car = s.car, held = 0;
        const dev = (s.kind === 'fm' ? 60e3 : 3500) * dt;
        for (let i = 0, j = 0; i < n; i++, j += 2) {
          const t = this.t + i * dt;
          if ((i & 15) === 0) held = this.audio(s.seed, t);
          let a = s.amp;
          if (s.kind === 'fm') { car += step + dev * (held + 0.12 * sin(19000 * t)); }
          else if (s.kind === 'nfm') { car += step + dev * held; if ((t + s.seed) % 9 > 6) a = 0; }
          else if (s.kind === 'am') { car += step; a *= 1 + 0.7 * held; if ((t + s.seed * 1.7) % 7 > 4.5) a = 0; }
          else if (s.kind === 'burst') { car += step + (((t * 2400) | 0) * 7919 % 13 > 6 ? 18e3 : -18e3) * dt; if ((t * 1.3 + s.seed) % 2 > 0.35) a = 0; }
          else if (s.kind === 'digital') { if ((i & 15) === 0) s.mod = (Math.random() - 0.5) * 80e3 * dt; car += step + s.mod; }
          else car += step;
          iq[j] += a * sin(car + 0.25); iq[j + 1] += a * sin(car);
        }
        s.car = car - Math.floor(car);
      }
      this.t += n * dt;
      return SDR.addNoise(iq, 0.0035);
    }
  };

  // ---------- A slowly turning antenna, for the pattern recorder ----------

  SDR.demos.pattern = class {
    constructor(cfg) { this.rate = cfg.rate; this.angle = 0; this.ph = 0; this.offset = 0; }
    set(cfg) { if (cfg.angle !== undefined) this.angle = cfg.angle; }
    // Five-element beam: one main lobe, small side lobes, a back lobe.
    static gain(deg) {
      const a = deg * Math.PI / 180, front = Math.cos(a), k = 2 * Math.PI * 0.8;
      const u = k * (front - 1) - 1.1, n = 5;
      const array = Math.abs(Math.sin(u * n / 4) / (n * Math.sin(u / 4) || 1e-6));
      return Math.max(-32, 20 * Math.log10(array * (0.55 + 0.45 * front) + 0.012 + 0.03 * Math.max(0, -front)));
    }
    block(n) {
      const iq = new Float32Array(n * 2), a = 0.25 * 10 ** (SDR.demos.pattern.gain(this.angle) / 20), w = 1500 / this.rate;
      for (let i = 0; i < n; i++) { this.ph += w; iq[2 * i] = a * sin(this.ph + 0.25); iq[2 * i + 1] = a * sin(this.ph); }
      this.ph %= 1;
      return SDR.addNoise(iq, 0.003);
    }
  };

  // ---------- Simulated aircraft ----------

  function setBits(m, from, count, v) {
    for (let i = count - 1; i >= 0; i--) { const p = from - 1 + i; if (v % 2) m[p >> 3] |= 0x80 >> (p & 7); v = Math.floor(v / 2); }
  }
  function seal(m) {
    const n = m.length;
    m[n - 3] = m[n - 2] = m[n - 1] = 0;
    const c = SDR.modesCrc(m, n);
    m[n - 3] = c >> 16; m[n - 2] = c >> 8 & 255; m[n - 1] = c & 255;
    return m;
  }
  function extended(icao) { const m = new Uint8Array(14); setBits(m, 1, 5, 17); setBits(m, 6, 3, 5); setBits(m, 9, 24, icao); return m; }
  const NL = (lat) => Math.abs(lat) > 87 ? 1 : Math.floor(2 * Math.PI / Math.acos(1 - (1 - Math.cos(Math.PI / 30)) / Math.cos(Math.PI / 180 * lat) ** 2));
  const mod = (a, b) => ((a % b) + b) % b;
  function cprEncode(lat, lon, odd) {
    const dLat = 360 / (60 - odd), y = Math.floor(131072 * mod(lat, dLat) / dLat + 0.5);
    const r = dLat * (y / 131072 + Math.floor(lat / dLat)), dLon = 360 / Math.max(1, NL(r) - odd);
    return [y & 131071, Math.floor(131072 * mod(lon, dLon) / dLon + 0.5) & 131071];
  }

  SDR.demos.aircraft = class {
    constructor(cfg) {
      this.rate = 2e6; this.t = 0; this.queue = [];
      const home = cfg.home || { lat: 50, lon: 10 };
      this.planes = [];
      for (let i = 0; i < 9; i++) {
        const b = i * 2.4, d = 0.25 + (i * 37 % 10) / 7;
        this.planes.push({
          icao: 0xf00001 + i, name: 'DEMO' + String(i + 1).padStart(2, '0'),
          lat: home.lat + d * Math.cos(b), lon: home.lon + d * Math.sin(b) / Math.cos(home.lat * Math.PI / 180),
          track: (i * 73 + 20) % 360, speed: 180 + i * 37 % 300, altitude: 4000 + i * 4300 % 35000, climb: [0, 1216, 0, -896, 0, 0, 640, 0, -1536][i],
          level: 0.55 / (1 + d * 2.2), turn: i % 3 === 1 ? 0.6 : 0, next: Math.random(), odd: 0, k: i
        });
      }
    }
    message(p) {
      const m = extended(p.icao), kind = p.k++ % 5;
      if (kind === 4) {
        setBits(m, 33, 5, 4); setBits(m, 38, 3, 3);
        for (let i = 0; i < 8; i++) { const c = p.name[i] || ' '; setBits(m, 41 + 6 * i, 6, c === ' ' ? 32 : c >= 'A' ? c.charCodeAt(0) - 64 : c.charCodeAt(0)); }
      } else if (kind === 1 || kind === 3) {
        const vx = Math.round(p.speed * Math.sin(p.track * Math.PI / 180)), vy = Math.round(p.speed * Math.cos(p.track * Math.PI / 180));
        setBits(m, 33, 5, 19); setBits(m, 38, 3, 1);
        setBits(m, 46, 1, vx < 0 ? 1 : 0); setBits(m, 47, 10, Math.abs(vx) + 1); setBits(m, 57, 1, vy < 0 ? 1 : 0); setBits(m, 58, 10, Math.abs(vy) + 1);
        setBits(m, 69, 1, p.climb < 0 ? 1 : 0); setBits(m, 70, 9, Math.round(Math.abs(p.climb) / 64) + 1);
      } else {
        const n = Math.round((p.altitude + 1000) / 25), [y, x] = cprEncode(p.lat, p.lon, p.odd);
        setBits(m, 33, 5, 11); setBits(m, 41, 12, (n >> 4) << 5 | 16 | n & 15);
        setBits(m, 54, 1, p.odd); setBits(m, 55, 17, y); setBits(m, 72, 17, x);
        p.odd ^= 1;
      }
      return seal(m);
    }
    block(n) {
      const iq = new Float32Array(n * 2), dur = n / this.rate;
      for (const p of this.planes) {
        const km = p.speed * 1.852 / 3600 * dur, r = p.track * Math.PI / 180;
        p.lat += km * Math.cos(r) / 111.2; p.lon += km * Math.sin(r) / 111.2 / Math.cos(p.lat * Math.PI / 180);
        p.track = (p.track + p.turn * dur + 360) % 360;
        p.altitude = Math.max(1500, Math.min(39000, p.altitude + p.climb / 60 * dur));
        p.next -= dur;
        if (p.next < 0) { p.next = 0.12 + Math.random() * 0.16; this.queue.push({ at: Math.random() * n, m: this.message(p), a: p.level * (0.8 + 0.4 * Math.random()), ph: Math.random() * 6.28 }); }
      }
      const later = [];
      for (const q of this.queue) if (!this.send(iq, q, n)) later.push(q);
      this.queue = later;
      this.t += dur;
      return SDR.addNoise(iq, 0.012);
    }
    send(iq, q, n) {
      if (q.at + 242 > n) { q.at = Math.max(0, q.at - n); return q.at + 242 > n; }
      const c = q.a * Math.cos(q.ph), s = q.a * Math.sin(q.ph);
      const pulse = (t) => {                         // half a microsecond, spread over the samples it falls on
        const k = Math.floor(t), f = t - k;
        iq[2 * k] += c * (1 - f); iq[2 * k + 1] += s * (1 - f);
        iq[2 * k + 2] += c * f; iq[2 * k + 3] += s * f;
      };
      for (const t of [0, 2, 7, 9]) pulse(q.at + t);
      for (let b = 0; b < q.m.length * 8; b++) pulse(q.at + 16 + 2 * b + (q.m[b >> 3] >> (7 - (b & 7)) & 1 ? 0 : 1));
      return true;
    }
  };

  // ---------- A simulated Meteor-M pass ----------

  // Smooth random texture for clouds and coastlines.
  function texture(seed) {
    const g = new Float32Array(65536);
    let s = seed;
    for (let i = 0; i < 65536; i++) { s = (s * 1103515245 + 12345) & 0x7fffffff; g[i] = s / 0x7fffffff; }
    const at = (x, y) => g[((y & 255) << 8) | (x & 255)];
    const one = (x, y) => {
      const i = Math.floor(x), j = Math.floor(y); let u = x - i, v = y - j;
      u = u * u * (3 - 2 * u); v = v * v * (3 - 2 * v);
      return (at(i, j) * (1 - u) + at(i + 1, j) * u) * (1 - v) + (at(i, j + 1) * (1 - u) + at(i + 1, j + 1) * u) * v;
    };
    return (x, y, octaves) => { let v = 0, a = 0.5, n = 0; for (let o = 0; o < octaves; o++) { v += a * one(x, y); n += a; x *= 2.03; y *= 2.03; a *= 0.5; } return v / n; };
  }
  SDR.demoEarth = function () {
    const land = texture(77), cloud = texture(9);
    // Brightness of the visible, near-infrared and short-wave infrared channels at a pixel.
    return function (x, y) {
      const l = land(x / 330 + 3, y / 330 + 8, 5), swirl = land(x / 500, y / 500 + 40, 2) * 3;
      const c = Math.max(0, Math.min(1, (cloud(x / 170 + swirl, y / 120 + swirl, 6) - 0.5) * 5));
      const isLand = l > 0.52, rough = cloud(x / 24, y / 24, 3) - 0.5;
      const g = isLand ? [62 + 40 * rough, 118 + 50 * rough, 96 + 45 * rough] : [34, 16, 12];
      const edge = 1 - 0.35 * ((x - 784) / 784) ** 2;
      return [(g[0] + (235 - g[0]) * c) * edge, (g[1] + (230 - g[1]) * c) * edge, (g[2] + (190 - g[2]) * c) * edge];
    };
  };

  // Turns pictures into the bit stream a Meteor satellite sends.
  SDR.LrptEncoder = class {
    constructor(pixel, mode, quality) {
      this.pixel = pixel; this.q = quality || 70; this.row = 0; this.seq = 16370; this.vcdu = 100;
      this.bytes = []; this.starts = []; this.nrz = 0; this.reg = 0;
      this.inter = mode === '80k' ? { ring: new Int8Array(36 * 36 * 2048), at: 0, buf: [] } : null;
    }
    strip(px) {                                        // 112 x 8 pixels -> JPEG bits
      const { ZIGZAG, DC, AC } = SDR.lrptJpeg, C = SDR.lrptCos, quant = SDR.lrptQuant(this.q);
      const out = []; let acc = 0, n = 0, dc = 0;
      const put = (v, len) => { for (let i = len - 1; i >= 0; i--) { acc = acc << 1 | (v >> i & 1); if (++n === 8) { out.push(acc); acc = 0; n = 0; } } };
      const code = (v) => { const len = 32 - Math.clz32(Math.abs(v)); return [len, v < 0 ? v + (1 << len) - 1 : v]; };
      const t = new Float32Array(64), f = new Float32Array(64);
      for (let b = 0; b < 14; b++) {
        for (let y = 0; y < 8; y++) for (let u = 0; u < 8; u++) { let v = 0; for (let x = 0; x < 8; x++) v += (px[y * 112 + b * 8 + x] - 128) * C[x * 8 + u]; t[y * 8 + u] = v; }
        for (let u = 0; u < 8; u++) for (let w = 0; w < 8; w++) { let v = 0; for (let y = 0; y < 8; y++) v += t[y * 8 + u] * C[y * 8 + w]; f[w * 8 + u] = v; }
        const z = ZIGZAG.map((k) => Math.round(f[k] / quant[k]));
        let [len, v] = code(z[0] - dc); dc = z[0];
        put(...DC.codes.get(len)); put(v, len);
        let run = 0;
        for (let k = 1; k < 64; k++) {
          if (!z[k]) { run++; continue; }
          while (run > 15) { put(...AC.codes.get(240)); run -= 16; }
          [len, v] = code(z[k]);
          put(...AC.codes.get(run << 4 | len)); put(v, len); run = 0;
        }
        if (run) put(...AC.codes.get(0));
      }
      while (n) put(1, 1);
      return out;
    }
    packet(apid, body) {
      const len = body.length - 1, s = this.seq;
      this.seq = (this.seq + 1) & 16383;
      this.starts.push(this.bytes.length);
      this.bytes.push(8 | apid >> 8, apid & 255, 0xc0 | s >> 8, s & 255, len >> 8, len & 255, ...body);
    }
    addRow() {                                         // eight image lines in three channels
      const y0 = this.row * 8, ms = Math.round(36e6 + this.row * 1231), time = [0, 0, ms >>> 24, ms >> 16 & 255, ms >> 8 & 255, ms & 255, 0, 0];
      const lines = new Float32Array(1568 * 8 * 3);
      for (let y = 0; y < 8; y++) for (let x = 0; x < 1568; x++) { const v = this.pixel(x, y0 + y), k = (y * 1568 + x) * 3; lines[k] = v[0]; lines[k + 1] = v[1]; lines[k + 2] = v[2]; }
      for (let c = 0; c < 3; c++) for (let s = 0; s < 14; s++) {
        const px = new Float32Array(112 * 8);
        for (let y = 0; y < 8; y++) for (let x = 0; x < 112; x++) px[y * 112 + x] = lines[(y * 1568 + s * 112 + x) * 3 + c];
        this.packet(64 + c, [...time, s * 14, 0, 0, 0xff, 0xf0, this.q, ...this.strip(px)]);
      }
      this.packet(70, [...time, ...new Array(114).fill(0)]);
      this.row++;
    }
    frame() {                                          // 1024 bytes, scrambled and with check bytes
      while (this.bytes.length < 882) this.addRow();
      const f = new Uint8Array(1024), v = this.vcdu++;
      f.set([0x1a, 0xcf, 0xfc, 0x1d, 0x40, 0x05, v >> 16 & 255, v >> 8 & 255, v & 255, 0, 0, 0]);
      const first = this.starts.length && this.starts[0] < 882 ? this.starts[0] : 0x7ff;
      f[12] = first >> 8; f[13] = first & 255;
      f.set(this.bytes.slice(0, 882), 14);
      this.bytes = this.bytes.slice(882);
      this.starts = this.starts.map((s) => s - 882).filter((s) => s >= 0);
      for (let c = 0; c < 4; c++) {
        const d = new Uint8Array(223);
        for (let i = 0; i < 223; i++) d[i] = f[4 + i * 4 + c];
        const p = SDR.rsEncode(d);
        for (let i = 0; i < 32; i++) f[4 + (223 + i) * 4 + c] = p[i];
      }
      for (let i = 0; i < 1020; i++) f[4 + i] ^= SDR.lrptPN[i];
      return f;
    }
    // One frame as +1/-1 values, two for every data bit.
    symbols() {
      const f = this.frame(), out = new Int8Array(16384);
      for (let i = 0; i < 8192; i++) {
        this.nrz ^= f[i >> 3] >> (7 - (i & 7)) & 1;
        this.reg = this.reg >> 1 | this.nrz << 6;
        const p = (m) => { let v = this.reg & m; v ^= v >> 4; v ^= v >> 2; v ^= v >> 1; return v & 1 ? -1 : 1; };
        out[2 * i] = p(0x79); out[2 * i + 1] = p(0x5b);
      }
      if (!this.inter) return out;
      const t = this.inter, D = 2048 * 36, R = t.ring.length, res = [];
      for (const s of out) t.buf.push(s);
      let k = 0;
      for (; t.buf.length - k >= 72; k += 72) {
        res.push(1, 1, -1, 1, 1, -1, -1, -1);
        for (let i = 0; i < 72; i++) {
          t.ring[t.at] = t.buf[k + i];
          res.push(t.ring[(t.at - (i % 36) * D + R) % R] || (Math.random() < 0.5 ? 1 : -1));
          t.at = (t.at + 1) % R;
        }
      }
      t.buf = t.buf.slice(k);
      return Int8Array.from(res);
    }
  };

  SDR.demos.lrpt = class {
    // cfg: rate, mode, quality; ebn0 fixes the signal quality, otherwise it rises and falls like a real pass
    constructor(cfg) {
      this.rate = cfg.rate; this.rs = cfg.mode === '80k' ? 80000 : 72000; this.sps = this.rate / this.rs;
      this.enc = new SDR.LrptEncoder(cfg.pixel || SDR.demoEarth(), cfg.mode, cfg.quality);
      this.ebn0 = cfg.ebn0; this.length = cfg.length || 150; this.offset = cfg.offset; this.amp = cfg.amp || 0.1;
      this.I = new Float32Array(16).fill(0); this.Q = new Float32Array(16).fill(0);
      this.pending = new Int8Array(0); this.pp = 0; this.mu = 0; this.ph = 0; this.t = 0;
      this.PH = 256; this.pulse = new Float32Array(16 * this.PH + 1);
      for (let i = 0; i < this.pulse.length; i++) { const x = i / this.PH - 8; this.pulse[i] = SDR.rrc(x, 0.6) * (0.5 + 0.5 * Math.cos(Math.PI * x / 8)); }
    }
    next() {
      if (this.pp >= this.pending.length) { this.pending = this.enc.symbols(); this.pp = 0; }
      return this.pending[this.pp++];
    }
    block(n) {
      const iq = new Float32Array(n * 2), step = 1 / this.sps, P = this.pulse, PH = this.PH, a = this.amp;
      const where = this.t / this.length;              // 0 to 1 through the pass
      const hz = this.offset !== undefined ? this.offset : -3000 * Math.tanh((where - 0.5) * 5);
      const w = 2 * Math.PI * hz / this.rate;
      let mu = this.mu, ph = this.ph;
      for (let s = 0; s < n; s++) {
        if (mu >= 1) { mu -= 1; this.I.copyWithin(1, 0); this.Q.copyWithin(1, 0); this.I[0] = this.next(); this.Q[0] = this.next(); }
        let i = 0, q = 0;
        const m2 = mu - 0.5;
        for (let k = 0; k < 16; k++) {
          i += this.I[k] * P[((mu + k) * PH) | 0];
          const y = m2 + k; if (y >= 0) q += this.Q[k] * P[(y * PH) | 0];
        }
        // The Q bit starts half a symbol after I; the pulse edges are zero there, so nothing is cut off.
        const c = Math.cos(ph) * a, d = Math.sin(ph) * a;
        iq[2 * s] = i * c - q * d; iq[2 * s + 1] = i * d + q * c;
        ph += w; mu += step;
      }
      this.mu = mu; this.ph = ph % (2 * Math.PI); this.t += n / this.rate;
      const e = this.ebn0 !== undefined ? this.ebn0 : 13 * Math.sin(Math.PI * Math.min(1, Math.max(0, where))) ** 0.7 - 2.5;
      // Eb is the energy of one data bit; one symbol carries one data bit at rate 1/2. Pulse energy is 1 symbol.
      const sigma = a * Math.sqrt(2 * this.sps / (2 * 10 ** (e / 10)));
      return SDR.addNoise(iq, sigma);
    }
    get done() { return this.t > this.length; }
  };

  // ---------- A NOAA APT recording ----------

  // Sound of an automatic picture transmission: 2400 Hz tone, two lines a second.
  SDR.demoApt = function (seconds, rate, pixel) {
    pixel = pixel || SDR.demoEarth();
    const n = Math.floor(seconds * rate), out = new Float32Array(n), lines = Math.ceil(seconds * 2) + 1, img = [];
    for (let y = 0; y < lines; y++) {
      const l = new Uint8Array(2080).fill(11);
      for (let k = 0; k < 7; k++) { for (let i = 0; i < 2; i++) l[4 + k * 4 + i] = 244; for (let i = 0; i < 3; i++) l[1040 + 4 + k * 5 + i] = 244; }
      const wedge = [31, 63, 95, 127, 159, 191, 224, 255, 0, 90, 100, 110, 120, 105, 60, 30][(y >> 3) % 16];
      for (let x = 0; x < 909; x++) {
        const v = pixel(784 + (x - 454) * 1.7, y * 1.7);
        l[86 + x] = v[0]; l[1040 + 86 + x] = 255 - 0.75 * v[2] * 0.6 - 60;
      }
      for (let x = 39; x < 86; x++) { l[x] = 0; l[1040 + x] = 255; }
      for (let x = 995; x < 1040; x++) { l[x] = wedge; l[1040 + x] = wedge; }
      img.push(l);
    }
    for (let i = 0; i < n; i++) {
      const p = i / rate * 4160, y = Math.floor(p / 2080);
      out[i] = (0.05 + 0.87 * img[y][Math.floor(p) % 2080] / 255) * Math.sin(2 * Math.PI * 2400 * i / rate) * 0.8;
    }
    return SDR.addNoise(out, 0.04);
  };
})(self);
