// The engine behind every tool. It runs in the background so the page stays smooth:
// samples go in, spectra, sound, aircraft or picture strips come out.
(function (root) {
  'use strict';
  const inWorker = typeof importScripts === 'function';
  if (inWorker) importScripts('dsp.js', 'modes.js', 'lrpt.js', 'demo.js');
  const SDR = root.SDR;
  const db = (x) => 10 * Math.log10(x + 1e-14);

  // ---------- Spectrum ----------

  class SpectrumApp {
    constructor(cfg, post) { this.post = post; this.fps = 20; this.max = 24; this.cfg = {}; this.set(cfg); }
    set(cfg) {
      Object.assign(this.cfg, cfg);
      if (!this.spec || this.spec.size !== this.cfg.size) this.spec = new SDR.Spectrum(this.cfg.size || 2048);
      this.left = 0;
    }
    process(iq, meta, last) {
      const n = iq.length >> 1, size = this.spec.size;
      if (this.buf && size > n) {                      // long transforms need more than one block
        const j = new Float32Array(this.buf.length + iq.length);
        j.set(this.buf); j.set(iq, this.buf.length);
        this.buf = null;
        return this.process(j, meta, last);
      }
      if (n < size) { this.buf = iq; return; }
      const every = Math.max(size, Math.floor(meta.rate / this.fps / this.max));
      for (let at = 0; at + size <= n; at += every) this.spec.add(iq, at);
      this.left += n;
      if (last || this.left >= meta.rate / this.fps) {
        this.left = 0;
        const out = this.spec.take();
        this.post({ type: 'spectrum', db: out, frequency: meta.frequency, rate: meta.rate }, [out.buffer]);
      }
    }
  }

  // ---------- Radio ----------

  class RadioApp {
    constructor(cfg, post) {
      this.post = post; this.cfg = { offset: 0, mode: 'wfm', width: 0, squelch: -120, tau: 50 };
      this.spectrum = new SpectrumApp({ size: 2048 }, post);
      this.set(cfg);
    }
    set(cfg) {
      const old = this.cfg.mode + this.cfg.width + this.cfg.tau;
      Object.assign(this.cfg, cfg);
      if (this.ddc && cfg.offset !== undefined) this.ddc.setOffset(cfg.offset);
      if (old !== this.cfg.mode + this.cfg.width + this.cfg.tau) this.ddc = null;
    }
    build(rate) {
      const { mode, width, offset } = this.cfg, wide = mode === 'wfm';
      this.rate = rate;
      const d1 = Math.max(1, Math.floor(rate / 240000 + 0.01)), r1 = rate / d1;
      const d2 = Math.max(1, Math.floor(r1 / 48000 + 0.01));
      this.ddc = new SDR.Downconverter(rate, offset, d1, wide ? 105e3 : 30e3, d1 * 14 + 1);
      this.audioRate = r1 / d2;
      if (wide) {
        this.fmScale = r1 / (2 * Math.PI * 75e3);
        this.em = 1 - Math.exp(-1 / (this.cfg.tau * 1e-6 * r1));
        this.second = new SDR.RealDecimator(r1, d2, 14.5e3, 151);
      } else {
        const half = (width || { nfm: 12500, am: 8000, usb: 2700, lsb: 2700 }[mode]) / 2;
        this.second = new SDR.Downconverter(r1, 0, d2, mode === 'nfm' || mode === 'am' ? half + 800 : 6000, 241);
        this.fmScale = this.audioRate / (2 * Math.PI * (half > 7000 ? 5000 : 3000));
        this.audio = new SDR.RealDecimator(this.audioRate, 1, mode === 'am' ? 4500 : 3300, 121);
        this.side = mode === 'lsb' ? -1 : 1;
        this.ssbIn = new SDR.Downconverter(this.audioRate, this.side * (300 + half), 1, half, 241);
        this.sp = 0;
      }
      this.pr = 1; this.pi = 0; this.y = 0; this.dc = 0.001; this.peak = 0.001; this.open = 0;
    }
    process(iq, meta) {
      this.spectrum.process(iq, meta);
      if (!this.ddc || this.rate !== meta.rate) this.build(meta.rate);
      const { mode } = this.cfg;
      const z = this.ddc.process(iq);
      const c = mode === 'wfm' ? z : this.second.process(z);
      const n = c.length >> 1;
      if (!n) return;
      let p = 0;
      for (let i = 0; i < c.length; i++) p += c[i] * c[i];
      const level = db(p / n);
      let a = new Float32Array(n);
      if (mode === 'wfm' || mode === 'nfm') {
        let { pr, pi, y } = this;
        for (let i = 0; i < n; i++) {
          const r = c[2 * i], q = c[2 * i + 1];
          const v = Math.atan2(q * pr - r * pi, r * pr + q * pi) * this.fmScale;
          pr = r; pi = q;
          if (mode === 'wfm') { y += this.em * (v - y); a[i] = y; } else a[i] = v;
        }
        Object.assign(this, { pr, pi, y });
        if (mode === 'wfm') a = this.second.process(a);
        else a = this.audio.process(a);
      } else if (mode === 'am') {
        for (let i = 0; i < n; i++) {
          const m = Math.hypot(c[2 * i], c[2 * i + 1]);
          this.dc += 0.0004 * (m - this.dc);
          a[i] = 0.6 * (m / (this.dc + 1e-9) - 1);
        }
        a = this.audio.process(a);
      } else {
        const s = this.ssbIn.process(c), w = 2 * Math.PI * this.ssbIn.offset / this.audioRate;
        for (let i = 0; i < n; i++) {
          const v = s[2 * i] * Math.cos(this.sp) - s[2 * i + 1] * Math.sin(this.sp);
          this.sp = (this.sp + w) % (2 * Math.PI);
          const m = Math.abs(v);
          this.peak += (m > this.peak ? 0.02 : 0.00003) * (m - this.peak);
          a[i] = 0.4 * v / (this.peak + 1e-9);
        }
      }
      const want = level >= this.cfg.squelch ? 1 : 0;
      for (let i = 0; i < a.length; i++) {
        this.open += 0.005 * (want - this.open);
        const v = a[i] * this.open;
        a[i] = v > 1 ? 1 : v < -1 ? -1 : v;
      }
      this.post({ type: 'audio', pcm: a, rate: this.audioRate, level, open: !!want }, [a.buffer]);
    }
  }

  // ---------- Aircraft ----------

  class AircraftApp {
    constructor(cfg, post) {
      this.post = post; this.tracker = new SDR.AircraftTracker(); this.log = []; this.told = 0; this.rateT = 0; this.rateN = 0; this.perSec = 0;
      this.demod = new SDR.ModeSDemod((m) => {
        const info = this.tracker.add(m);
        let hex = '';
        for (const b of m.bytes) hex += b.toString(16).padStart(2, '0');
        this.log.push({ hex, type: info.type, icao: info.icao, fixed: m.fixed });
        if (this.log.length > 40) this.log.shift();
      });
      this.set(cfg);
    }
    set(cfg) { if (cfg.home !== undefined) this.tracker.home = cfg.home; if (cfg.keep) this.keep = cfg.keep; }
    process(iq, meta, last) {
      this.demod.process(iq);
      const now = this.demod.clock / 2e6;
      if (now - this.told < 0.5 && !last) return;
      if (now - this.rateT >= 2) { this.perSec = (this.tracker.total - this.rateN) / (now - this.rateT); this.rateT = now; this.rateN = this.tracker.total; }
      this.told = now;
      const planes = this.tracker.list(now, this.keep).map((p) => ({
        icao: p.icao, callsign: p.callsign, category: p.category, squawk: p.squawk, altitude: p.altitude, speed: p.speed, track: p.track,
        climb: p.climb, ground: p.ground, lat: p.lat, lon: p.lon, km: p.km, bearing: p.bearing, messages: p.messages, level: p.level, age: now - p.seen
      }));
      this.post({ type: 'aircraft', planes, log: this.log, total: this.tracker.total, perSecond: this.perSec, time: now });
      this.log = [];
    }
  }

  // ---------- Weather satellite ----------

  class SatelliteApp {
    constructor(cfg, post) { this.post = post; this.cfg = {}; this.set(cfg); this.told = 0; this.time = 0; }
    set(cfg) { Object.assign(this.cfg, cfg); if (cfg.mode) this.demod = null; }
    build(rate) {
      const rs = this.cfg.mode === '80k' ? 80000 : 72000, d = Math.max(1, Math.floor(rate / (rs * 3.4)));
      this.rate = rate;
      this.ddc = new SDR.Downconverter(rate, 0, d, Math.min(88e3, rate / 2 * 0.95), d * 24 + 1);
      this.demod = new SDR.LrptDemod(rate / d, rs);
      this.decoder = new SDR.LrptDecoder(this.cfg.mode, (s) => this.post({ type: 'strip', ...s }, [s.pixels.buffer]));
      this.spec = new SDR.Spectrum(1024);
    }
    process(iq, meta, last) {
      if (!this.demod || this.rate !== meta.rate) this.build(meta.rate);
      const z = this.ddc.process(iq);
      this.decoder.push(this.demod.process(z));
      const st = this.decoder.stats;
      if (this.demod.locked !== st.locked) this.demod.setLocked(st.locked);
      for (let at = 0; at + 1024 <= iq.length >> 1; at += 8192) this.spec.add(iq, at);
      this.time += (iq.length >> 1) / meta.rate;
      if (this.time - this.told < 0.2 && !last) return;
      this.told = this.time;
      this.post({
        type: 'satellite', stats: { ...st }, offset: this.demod.offset, snr: db(this.demod.quality), seen: this.demod.found, time: this.time,
        filled: this.decoder.interleave ? Math.min(1, this.decoder.interleave.fill / 2.58e6) : 1,
        points: this.demod.points.slice(), db: this.spec.take(), rate: meta.rate, frequency: meta.frequency
      });
    }
  }

  // ---------- Signal level, for the pattern recorder ----------

  class LevelApp {
    constructor(cfg, post) { this.post = post; this.cfg = { offset: 0, width: 12500 }; this.spec = new SDR.Spectrum(4096); this.n = 0; this.set(cfg); }
    set(cfg) { Object.assign(this.cfg, cfg); }
    process(iq, meta, last) {
      const n = iq.length >> 1;
      for (let at = 0; at + 4096 <= n; at += 4096) this.spec.add(iq, at);
      this.n += n;
      if (this.n < meta.rate / 10 && !last) return;
      this.n = 0;
      const out = this.spec.take(), bin = meta.rate / 4096;
      const mid = 2048 + this.cfg.offset / bin, half = Math.max(1, this.cfg.width / 2 / bin);
      let p = 0;
      for (let i = Math.max(0, Math.ceil(mid - half)); i <= Math.min(4095, Math.floor(mid + half)); i++) p += 10 ** (out[i] / 10);
      this.post({ type: 'level', level: db(p / 2.0044), db: out, rate: meta.rate, frequency: meta.frequency }, [out.buffer]);
    }
  }

  const APPS = { spectrum: SpectrumApp, radio: RadioApp, aircraft: AircraftApp, satellite: SatelliteApp, level: LevelApp };

  // ---------- Messages from the page ----------

  SDR.engine = function (post) {
    let app = null, demo = null, timer = 0;
    const stopDemo = () => { clearInterval(timer); timer = 0; demo = null; };
    const startDemo = (name, cfg) => {
      stopDemo();
      demo = new SDR.demos[name](cfg);
      const rate = cfg.rate || demo.rate, meta = { rate, frequency: cfg.frequency || 0 };
      let last = performance.now();
      const tick = () => {
        const now = performance.now(), due = Math.min(0.15, (now - last) / 1000);
        last = now;
        meta.frequency = demo.frequency !== undefined ? demo.frequency : meta.frequency;
        if (cfg.pace === 'frames') {                  // the display only needs a snapshot for each frame
          app.process(demo.block(Math.max(8192, app.cfg.size || 0)), meta, true);
        } else if (cfg.pace === 'fast') {             // faster than real time, as far as the computer keeps up
          while (performance.now() - now < 34 && !demo.done) app.process(demo.block(Math.floor(rate / 20)), meta);
          if (demo.done) { stopDemo(); post({ type: 'ended' }); }
        } else {
          const n = Math.floor(due * rate);
          if (n > 0) app.process(demo.block(n), meta);
        }
      };
      timer = setInterval(tick, 50);
    };
    return function (m) {
      if (m.type === 'open') { stopDemo(); app = new APPS[m.app](m.config || {}, post); }
      else if (m.type === 'set') { if (app) app.set(m.config); if (demo && demo.set) demo.set(m.config); }
      else if (m.type === 'demo') startDemo(m.name, m.config);
      else if (m.type === 'tune') { if (demo && demo.tune) demo.tune(m.frequency); }
      else if (m.type === 'stop') { stopDemo(); }
      else if (m.type === 'iq' && app) {
        const iq = SDR.toFloat(m.buffer, m.format);
        let hot = 0;
        for (let i = 0; i < iq.length; i += 16) if (iq[i] > 0.985 || iq[i] < -0.985) hot++;
        app.process(iq, m, m.last);
        post({ type: 'ack', hot: hot * 16 / iq.length });
      }
    };
  };

  if (inWorker) { const handle = SDR.engine((m, t) => root.postMessage(m, t || [])); root.onmessage = (e) => handle(e.data); }
})(self);
