// Where the samples come from: an RTL-SDR on USB, a recording, or a simulated signal.
// Also draws the bar with the Connect, Demo and Recording buttons that every tool shares.
(function () {
  'use strict';
  const SDR = window.SDR = window.SDR || {};
  const here = document.currentScript ? document.currentScript.src.replace(/[^/]*$/, '') : 'js/';
  const el = SDR.el = (tag, props, ...kids) => {
    const e = document.createElement(tag);
    for (const k in props || {}) { if (k === 'class') e.className = props[k]; else if (k in e && k !== 'list') e[k] = props[k]; else e.setAttribute(k, props[k]); }
    e.append(...kids.filter((k) => k !== null && k !== undefined));
    return e;
  };

  // Small settings that stay on this device.
  SDR.store = {
    get(key, fallback) { try { const v = localStorage.getItem('sdr-' + key); return v === null ? fallback : JSON.parse(v); } catch (e) { return fallback; } },
    set(key, value) { try { localStorage.setItem('sdr-' + key, JSON.stringify(value)); } catch (e) { /* private mode */ } }
  };
  SDR.save = function (blob, name) {
    const a = el('a', { href: URL.createObjectURL(blob), download: name });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 30000);
  };
  SDR.stamp = function (d) {
    d = d || new Date();
    const p = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}`;
  };
  SDR.mhz = (hz, digits) => (hz / 1e6).toLocaleString('en', { minimumFractionDigits: digits === undefined ? 3 : digits, maximumFractionDigits: digits === undefined ? 3 : digits, useGrouping: false });
  // Accepts 137.9 as well as 137,9
  SDR.number = (text) => { const t = String(text).trim().replace(',', '.'); return t === '' ? NaN : Number(t); };

  // ---------- The engine, in a worker where possible ----------

  SDR.startEngine = async function (onMessage) {
    try {
      const w = new Worker(here + 'worker.js');
      w.onmessage = (e) => onMessage(e.data);
      w.onerror = (e) => { console.error('Engine:', e.message, e.filename, e.lineno); onMessage({ type: 'broken', text: e.message }); };
      return { post: (m, t) => w.postMessage(m, t || []), end: () => w.terminate() };
    } catch (e) {
      // Pages opened straight from a folder may not start workers. Run on the page itself instead.
      if (!SDR.engine) for (const f of ['dsp', 'modes', 'lrpt', 'demo', 'worker']) await new Promise((ok, no) => { document.head.append(el('script', { src: here + f + '.js', onload: ok, onerror: no })); });
      const handle = SDR.engine((m) => setTimeout(() => onMessage(m)));
      return { post: (m) => setTimeout(() => handle(m)), end: () => handle({ type: 'stop' }) };
    }
  };

  // ---------- USB ----------

  const IDS = [0x2832, 0x2838];
  SDR.usbHelp = function (e) {
    const text = String(e && e.message || e), os = navigator.userAgent;
    if (/disconnected|lost|no longer/i.test(text)) return 'The receiver was unplugged. Plug it back in and press Connect.';
    if (e && e.name === 'NotFoundError' || /No device/i.test(text)) return 'No receiver was chosen. Plug it in, press Connect and pick the RTL2838 device from the list.';
    if (/unsupported tuner/i.test(text)) return 'This dongle has a tuner chip that this page cannot control. RTL-SDR Blog V3 and V4 both work.';
    let hint = 'Close any other program that uses it, such as SDR#, GQRX or dump1090, then try again.';
    if (/Windows/.test(os)) hint += ' On Windows it also needs the WinUSB driver.';
    else if (/Linux/.test(os) && !/Android/.test(os)) hint += ' On Linux the TV driver has to be blocked first.';
    return 'The receiver could not be opened. ' + hint;
  };
  SDR.openDongle = async function () {
    const known = (await navigator.usb.getDevices()).filter((d) => d.vendorId === 0x0bda && IDS.includes(d.productId));
    const usb = known[0] || await navigator.usb.requestDevice({ filters: IDS.map((productId) => ({ vendorId: 0x0bda, productId })) });
    if (usb.opened) await usb.close();
    const dev = await new WebRtlSdr.RTL2832U_Provider({ webusb: { requestDevice: async () => usb } }).get();
    await dev.setDirectSamplingMethod(WebRtlSdr.DirectSampling.Q);        // lets a V3 hear below 28 MHz
    return { dev, name: [usb.manufacturerName, usb.productName].filter(Boolean).join(' ') || 'RTL-SDR' };
  };

  // ---------- Recordings ----------

  // Returns { rate, format, from, to, frequency } for a WAV with I and Q channels, or a raw file.
  SDR.readRecording = async function (file, rawRate) {
    const info = { from: 0, to: file.size, format: 'u8', rate: rawRate, frequency: 0 };
    const f = /(\d{7,10})\s*hz/i.exec(file.name) || /[_-](\d{8,10})[_.-]/.exec(file.name);
    if (f) info.frequency = Number(f[1]);
    else { const m = /(\d{2,4}(?:\.\d+)?)\s*mhz/i.exec(file.name); if (m) info.frequency = Number(m[1]) * 1e6; }
    const ext = file.name.toLowerCase().split('.').pop();
    if (ext === 'wav') {
      const v = new DataView(await file.slice(0, 65536).arrayBuffer());
      const tag = (p) => String.fromCharCode(v.getUint8(p), v.getUint8(p + 1), v.getUint8(p + 2), v.getUint8(p + 3));
      if (v.byteLength < 44 || !['RIFF', 'RF64'].includes(tag(0))) throw new Error('This is not a WAV file.');
      let p = 12, ok = false;
      while (p + 8 <= v.byteLength) {
        const id = tag(p), len = v.getUint32(p + 4, true);
        if (id === 'fmt ') {
          const ch = v.getUint16(p + 10, true), bits = v.getUint16(p + 22, true);
          if (ch !== 2) throw new Error('This WAV has one channel. A radio recording needs two, I and Q.');
          info.rate = v.getUint32(p + 12, true);
          info.format = { 8: 'u8', 16: 's16', 32: 'f32' }[bits];
          if (!info.format) throw new Error(`This WAV uses ${bits}-bit samples. Use 8, 16 or 32 bits.`);
        } else if (id === 'data') { info.from = p + 8; info.to = Math.min(file.size, len && len !== 0xffffffff ? p + 8 + len : file.size); ok = true; break; }
        p += 8 + len + (len & 1);
      }
      if (!ok) throw new Error('No samples were found in this WAV file.');
    } else if (['cs16', 's16', 'sc16'].includes(ext)) info.format = 's16';
    else if (['cf32', 'fc32', 'cfile', 'f32'].includes(ext)) info.format = 'f32';
    return info;
  };

  // ---------- The receiver ----------

  SDR.Receiver = class {
    // app: engine to use. rate, frequency: starting values. config: engine settings.
    // demo: { name, config, note }. live: true plays recordings at normal speed.
    constructor(mount, opts) {
      this.o = opts; this.rate = opts.rate; this.frequency = opts.frequency; this.config = opts.config || {};
      this.source = null; this.handlers = {}; this.queue = 0; this.lock = Promise.resolve();
      const saved = SDR.store.get('rx-' + opts.app, {});
      this.gain = saved.gain !== undefined && !(opts.manualGain && saved.gain === null) ? saved.gain : opts.gain === undefined ? null : opts.gain;
      this.ppm = SDR.store.get('ppm', 0); this.bias = false;
      this.draw(mount);
      window.addEventListener('pagehide', () => { if (this.source === 'usb') this.stop(); });
      if (navigator.usb) navigator.usb.addEventListener('disconnect', () => { if (this.source === 'usb') this.stop('The receiver was unplugged. Plug it back in and press Connect.', true); });
    }
    on(type, fn) { (this.handlers[type] = this.handlers[type] || []).push(fn); return this; }
    emit(type, data) { for (const f of this.handlers[type] || []) f(data); }

    draw(mount) {
      const o = this.o;
      this.bConnect = el('button', { class: 'button', type: 'button', onclick: () => this.connect() }, 'Connect receiver');
      this.bDemo = o.demo ? el('button', { class: 'button plain', type: 'button', onclick: () => this.demo() }, 'Try the demo') : null;
      this.file = el('input', { type: 'file', class: 'sr', accept: '.wav,.cu8,.bin,.iq,.raw,.data,.cs16,.s16,.cf32,.fc32,.cfile', onchange: () => { if (this.file.files[0]) this.open(this.file.files[0]); this.file.value = ''; } });
      this.bFile = el('label', { class: 'button plain file' }, 'Open a recording', this.file);
      this.bStop = el('button', { class: 'button', type: 'button', hidden: true, onclick: () => this.stop() }, 'Stop');
      this.light = el('i', { class: 'light' });
      this.text = el('span', {}, 'Not connected');
      this.warn = el('p', { class: 'rx-warn', role: 'status' });
      const id = 'rx-' + o.app;
      this.gainBox = el('input', { type: 'range', id: id + '-gain', min: 0, max: 49, step: 3.5, value: this.gain === null ? 28 : this.gain });
      this.gainAuto = el('input', { type: 'checkbox', id: id + '-auto', checked: this.gain === null });
      this.gainOut = el('output', {});
      const gain = () => { this.gainBox.disabled = this.gainAuto.checked; this.gainOut.textContent = this.gainAuto.checked ? 'automatic' : this.gainBox.value + ' dB'; };
      const setGain = () => { gain(); this.setGain(this.gainAuto.checked ? null : Number(this.gainBox.value)); };
      this.gainBox.oninput = setGain; this.gainAuto.onchange = setGain; gain();
      this.ppmBox = el('input', { type: 'text', inputMode: 'decimal', id: id + '-ppm', value: this.ppm, onchange: () => { const v = SDR.number(this.ppmBox.value); if (Math.abs(v) <= 200) this.setPpm(v); else this.ppmBox.value = this.ppm; } });
      this.biasBox = el('input', { type: 'checkbox', id: id + '-bias', onchange: () => this.setBias(this.biasBox.checked) });
      this.rawBox = el('input', { type: 'text', inputMode: 'decimal', id: id + '-raw', value: o.rate / 1e6 });
      this.settings = el('details', { class: 'rx-more' }, el('summary', {}, 'Receiver settings'), el('div', { class: 'rx-grid' },
        el('div', { class: 'field' }, el('label', { htmlFor: id + '-gain' }, 'Gain: ', this.gainOut), this.gainBox, o.manualGain ? null : el('label', { class: 'check' }, this.gainAuto, 'Set it automatically')),
        el('div', { class: 'field' }, el('label', { htmlFor: id + '-ppm' }, 'Frequency correction (ppm)'), this.ppmBox, el('small', {}, 'A V3 is accurate to about 1 ppm, so 0 is fine.')),
        el('div', { class: 'field' }, el('label', { htmlFor: id + '-raw' }, 'Sample rate of raw recordings (MHz)'), this.rawBox, el('small', {}, 'WAV files already say theirs.')),
        el('div', { class: 'field' }, el('label', { class: 'check' }, this.biasBox, 'Power an amplifier through the antenna cable'), el('small', {}, 'Puts 4.5 V on the antenna socket. Leave it off unless your amplifier needs it: some antennas short it out.'))));
      mount.classList.add('rx');
      mount.append(el('div', { class: 'rx-main' }, this.bConnect, this.bDemo, this.bFile, this.bStop, el('p', { class: 'rx-state', role: 'status' }, this.light, this.text)), this.warn, this.settings);
      if (!navigator.usb) {
        this.bConnect.hidden = true;
        this.warn.textContent = 'This browser cannot talk to USB devices. To use a receiver, open this page in Chrome, Edge or Opera on a computer or an Android phone. ' + (o.demo ? 'The demo and recordings work here.' : 'Recordings work here.');
        if (this.bDemo) this.bDemo.classList.remove('plain');
      }
    }
    say(text, kind) { this.text.textContent = text; this.light.className = 'light ' + (kind || ''); }
    alert(text) { if (this.warn.textContent !== text) this.warn.textContent = text; }
    running(on) {
      if (navigator.usb) this.bConnect.hidden = on;
      if (this.bDemo) this.bDemo.hidden = on;
      this.bFile.hidden = on; this.bStop.hidden = !on;
    }

    async begin(source) {
      await this.stop();
      this.alert('');
      this.source = source; this.queue = 0; this.dropped = 0; this.hot = 0;
      if (this.engine) this.engine.end();
      this.engine = await SDR.startEngine((m) => this.message(m));
      this.engine.post({ type: 'open', app: this.o.app, config: this.config });
      this.running(true);
      if (navigator.wakeLock) navigator.wakeLock.request('screen').then((w) => { this.wake = w; }, () => {});
    }
    message(m) {
      if (!this.source) return;
      if (m.type === 'ack') {
        this.queue--;
        this.hot += 0.05 * (m.hot - this.hot);
        if (this.source === 'usb') {
          if (this.hot > 0.02) this.alert('The signal is too strong for the receiver. Lower the gain in Receiver settings.');
          else if (this.dropped > 5) this.alert('This device cannot keep up, so some of the signal is being skipped. Close other tabs or programs.');
          else this.alert('');
        }
        if (this.wakeFile) { const f = this.wakeFile; this.wakeFile = null; f(); }
      } else if (m.type === 'ended') { this.emit('ended'); this.stop('The demo has finished.'); }
      else if (m.type === 'broken') this.stop('Something went wrong while decoding. Reload the page and try again.', true);
      else this.emit(m.type, m);
    }
    set(config) { Object.assign(this.config, config); if (this.engine && this.source) this.engine.post({ type: 'set', config }); }
    feed(buffer, format, meta) {
      this.queue++;
      this.engine.post({ type: 'iq', buffer, format, rate: this.rate, frequency: this.frequency, ...meta }, [buffer]);
    }

    // Commands to the dongle go one at a time.
    command(fn) { const run = this.lock.then(() => this.dev && fn(this.dev)); this.lock = run.catch(() => {}); return run; }
    remember() { SDR.store.set('rx-' + this.o.app, { gain: this.gain }); }
    setGain(g) { this.gain = g; this.remember(); this.emit('gain', g); return this.command((d) => d.setGain(g)).catch((e) => this.fail(e)); }
    setPpm(v) { this.ppm = v; SDR.store.set('ppm', v); return this.command((d) => d.setFrequencyCorrection(v)).catch((e) => this.fail(e)); }
    setBias(on) { this.bias = on; return this.command((d) => d.enableBiasTee(on)).catch((e) => this.fail(e)); }
    async tune(hz) {
      if (this.source === 'usb') {
        this.wanted = hz;
        await this.command(async (d) => {
          if (this.wanted !== hz) return;                 // a newer request is already waiting
          await d.setCenterFrequency(hz);
          this.frequency = hz; this.skip = 2;
        }).catch((e) => this.fail(e));
      } else {
        this.frequency = hz;
        if (this.source === 'demo') this.engine.post({ type: 'tune', frequency: hz });
      }
    }
    fail(e) { console.error(e); if (this.source) this.stop(SDR.usbHelp(e), true); }

    async connect() {
      this.alert(''); this.say('Connecting', 'busy');
      let opened;
      try { opened = await SDR.openDongle(); } catch (e) { console.error(e); this.say('Not connected'); this.alert(SDR.usbHelp(e)); return false; }
      await this.begin('usb');
      const d = this.dev = opened.dev;
      this.rate = this.o.rate;
      try {
        await d.setSampleRate(this.rate);
        await d.setFrequencyCorrection(this.ppm);
        await d.setCenterFrequency(this.frequency);
        await d.setGain(this.gain);
        if (this.bias) await d.enableBiasTee(true);
        await d.resetBuffer();
      } catch (e) { this.fail(e); return false; }
      this.say('Receiving from ' + opened.name, 'on');
      this.emit('start', { source: 'usb', rate: this.rate, frequency: this.frequency });
      this.pumping = this.pump(d);
      return true;
    }
    // Keeps several USB reads queued, so nothing is lost while the page is busy.
    async pump(d) {
      const n = Math.max(2, Math.round(this.rate * 0.025 / 8192)) * 8192, waiting = [];
      this.skip = 1;
      try {
        while (this.dev === d) {
          if (this.hold) { while (waiting.length) await waiting.shift(); this.hold(); await this.free; continue; }
          while (waiting.length < 4) { const p = d.readSamples(n); p.catch(() => {}); waiting.push(p); }
          const b = await waiting.shift();
          if (this.dev !== d) break;
          if (this.skip > 0) { this.skip--; continue; }
          if (this.queue > 12) { this.dropped++; continue; }
          this.feed(b.data, 'u8');
        }
      } catch (e) { if (this.dev === d) this.fail(e); }
      await Promise.allSettled(waiting);
    }
    // Pauses the live stream so that sweep() can hop from frequency to frequency.
    async pause() {
      if (this.source !== 'usb' || this.free) return;
      this.free = new Promise((ok) => { this.go = ok; });
      await new Promise((ok) => { this.hold = () => { this.hold = null; ok(); }; });
    }
    async resume() {
      if (!this.free) return;
      if (this.dev) await this.command(async (d) => { await d.setCenterFrequency(this.frequency); await d.resetBuffer(); });
      this.free = null; this.go();
    }
    // One short burst of samples at a frequency, as floats. Use between pause() and resume().
    async burst(hz, n) {
      if (this.source !== 'usb') { this.sim = this.sim || new SDR.demos.band({ rate: this.rate, frequency: hz }); this.sim.tune(hz); return this.sim.block(n); }
      return this.command(async (d) => {
        await d.setCenterFrequency(hz);
        await d.resetBuffer();
        await d.readSamples(8192);                        // the tuner needs a moment to settle
        return SDR.toFloat((await d.readSamples(n)).data, 'u8');
      });
    }

    async demo() {
      await this.begin('demo');
      const c = this.o.demo.config ? this.o.demo.config(this) : {};
      this.rate = c.rate || this.o.rate;
      this.engine.post({ type: 'demo', name: this.o.demo.name, config: { rate: this.rate, frequency: this.frequency, ...c } });
      this.say(this.o.demo.note || 'Demo: a simulated signal', 'demo');
      this.emit('start', { source: 'demo', rate: this.rate, frequency: this.frequency });
    }

    async open(file) {
      const raw = SDR.number(this.rawBox.value) * 1e6;
      let info;
      try { info = await SDR.readRecording(file, raw > 1e5 && raw < 2e7 ? raw : this.o.rate); if (this.o.check) this.o.check(info); } catch (e) { this.alert(e.message); return; }
      await this.begin('file');
      this.rate = info.rate;
      if (info.frequency) this.frequency = info.frequency;
      this.emit('start', { source: 'file', rate: this.rate, frequency: this.frequency, name: file.name });
      const size = { u8: 2, s16: 4, f32: 8 }[info.format], n = Math.max(8192, Math.round(this.rate * 0.05 / 4096) * 4096), chunk = n * size;
      const total = info.to - info.from, engine = this.engine, t0 = performance.now();
      try {
        for (let at = 0; at < total && this.engine === engine && this.source === 'file'; at += chunk) {
          const buf = await file.slice(info.from + at, info.from + Math.min(total, at + chunk)).arrayBuffer();
          while (this.queue > 3 && this.source === 'file') await new Promise((ok) => { this.wakeFile = ok; setTimeout(ok, 500); });
          if (this.source !== 'file' || this.engine !== engine) return;
          this.feed(buf.byteLength % size ? buf.slice(0, buf.byteLength - buf.byteLength % size) : buf, info.format, { last: at + chunk >= total });
          this.say(`Playing ${file.name}, ${Math.round(100 * Math.min(1, (at + chunk) / total))}%`, 'on');
          if (this.o.live) { const wait = (at + chunk) / size / this.rate * 1000 - (performance.now() - t0) - 100; if (wait > 0) await new Promise((ok) => setTimeout(ok, wait)); }
        }
        while (this.queue > 0 && this.source === 'file' && this.engine === engine) await new Promise((ok) => setTimeout(ok, 30));
      } catch (e) { console.error(e); this.stop('The recording could not be read.', true); return; }
      if (this.engine === engine && this.source === 'file') { this.emit('ended'); this.stop(`Finished ${file.name}`); }
    }

    async stop(text, problem) {
      const was = this.source, d = this.dev;
      this.source = null; this.dev = null;
      if (this.go) { this.go(); this.free = null; }
      if (this.hold) this.hold();
      if (this.engine) this.engine.post({ type: 'stop' });
      this.sim = null;
      if (this.wake) { this.wake.release().catch(() => {}); this.wake = null; }
      if (d) {
        await Promise.race([Promise.allSettled([this.pumping, this.lock]), new Promise((ok) => setTimeout(ok, 1500))]);
        try { if (this.bias) await d.enableBiasTee(false); await d.close(); } catch (e) { /* already gone */ }
        this.bias = false; this.biasBox.checked = false;
      }
      this.running(false);
      this.say(problem ? 'Not connected' : text || 'Not connected');
      this.alert(problem ? text : '');
      if (was) this.emit('stop', { source: was });
    }
  };

  // Used on the start page: opens the dongle, listens for two seconds and reports how it went.
  SDR.checkReceiver = async function () {
    const { dev, name } = await SDR.openDongle();
    try {
      await dev.setSampleRate(2048000);
      await dev.setCenterFrequency(100e6);
      await dev.setGain(20);
      await dev.resetBuffer();
      await dev.readSamples(65536);
      const reads = [], n = 65536;
      let got = 0, sum = 0, count = 0;
      const t0 = performance.now();
      while (performance.now() - t0 < 2000) {
        while (reads.length < 4) { const p = dev.readSamples(n); p.catch(() => {}); reads.push(p); }
        const u = new Uint8Array((await reads.shift()).data);
        got += u.length / 2;
        for (let i = 0; i < u.length; i += 64) { sum += (u[i] - 127.5) ** 2; count++; }
      }
      const seconds = (performance.now() - t0) / 1000;
      await Promise.allSettled(reads);
      return { name, share: got / seconds / 2048000, alive: sum / count > 0.3 };
    } finally { await dev.close().catch(() => {}); }
  };
})();
