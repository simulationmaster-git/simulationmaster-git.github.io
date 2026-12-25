// Radio page: tune in and listen.
(function () {
  'use strict';
  const { el, number, mhz, store } = SDR, $ = (id) => document.getElementById(id);
  const RATE = 1.2e6, minus = (t) => String(t).replace('-', '\u2212');
  const WIDTH = { wfm: 200e3, nfm: 12.5e3, am: 8e3, usb: 2.7e3, lsb: 2.7e3 }, STEP = { wfm: 100e3, nfm: 12.5e3, am: 25e3, usb: 500, lsb: 500 };
  const PRESETS = [
    ['FM broadcast', 98.5, 'wfm'], ['Aircraft voice', 124.85, 'am'], ['Aircraft emergency', 121.5, 'am'], ['Ships, channel 16', 156.8, 'nfm'],
    ['Amateur 2 m calling', 145.5, 'nfm'], ['Amateur 70 cm calling', 433.5, 'nfm'], ['PMR446 channel 1', 446.00625, 'nfm'], ['Shortwave, 31 m', 9.6, 'am'], ['Amateur 20 m', 14.2, 'usb']
  ];
  const saved = store.get('radio', {});
  let f = saved.f || 98.5e6, mode = saved.mode || 'wfm', centre, smooth = null, level = -120, player = null, tape = null;
  const hash = number(decodeURIComponent(location.hash.slice(1)));
  if (hash > 0.4 && hash < 1767) { f = hash * 1e6; mode = f > 87e6 && f < 108e6 ? 'wfm' : f > 108e6 && f < 137e6 ? 'am' : 'nfm'; if (mode === 'wfm') f = Math.round(f / 1e5) * 1e5; }
  // The tuner sits a little below the station, which keeps the centre of its band clear.
  const place = () => { centre = f - 200e3; };
  place();

  const config = { offset: f - centre, mode, width: 0, squelch: -120, tau: store.get('tau', 50) };
  const rx = new SDR.Receiver($('rx'), { app: 'radio', rate: RATE, frequency: centre, gain: null, live: true, config, demo: { name: 'band', note: 'Demo: made-up stations' } });
  const band = () => ({ hz: f, width: WIDTH[mode], low: mode === 'usb' ? 300 : mode === 'lsb' ? -3000 : undefined, high: mode === 'usb' ? 3000 : mode === 'lsb' ? -300 : undefined });
  const scope = new SDR.Scope($('scope'), { label: 'Spectrum around the station', tuned: band, onPick: (hz) => { const s = STEP[mode]; tune(Math.round(hz / s) * s); } });

  // ---------- Sound ----------

  class Player {
    constructor() {
      this.ctx = new AudioContext({ sampleRate: 48000 }); this.out = this.ctx.createGain(); this.out.connect(this.ctx.destination); this.at = 0; this.volume();
    }
    volume() { this.out.gain.value = (Number($('volume').value) / 100) ** 2; }
    push(pcm, rate) {
      const { ctx } = this;
      if (ctx.state === 'suspended') ctx.resume();
      const now = ctx.currentTime;
      if (this.at < now + 0.02) this.at = now + 0.18;             // start again with a little in reserve
      if (this.at > now + 0.7) return;                            // too far behind: skip a piece
      const b = ctx.createBuffer(1, pcm.length, rate), s = ctx.createBufferSource();
      b.copyToChannel(pcm, 0); s.buffer = b; s.connect(this.out); s.start(this.at);
      this.at += pcm.length / rate;
    }
    end() { this.ctx.close(); }
  }
  rx.on('audio', (m) => {
    level = m.level;
    if (tape) { tape.parts.push(m.pcm.slice()); tape.rate = m.rate; tape.n += m.pcm.length; }
    if (player) player.push(m.pcm, m.rate);
    $('open').textContent = m.open ? '' : 'Muted by the squelch';
  });
  rx.on('start', (m) => {
    if (player) player.end();
    player = new Player(); smooth = null; scope.clear();
    if (m.source === 'file') { centre = m.frequency; f = centre; rx.set({ offset: 0 }); show(); } else { place(); rx.set({ offset: f - centre }); rx.tune(centre); }
  });
  rx.on('stop', () => { if (player) { player.end(); player = null; } if (tape) record(); level = -120; });
  rx.on('spectrum', (m) => {
    const db = m.db;
    if (!smooth || smooth.length !== db.length || smooth.f !== m.frequency) { smooth = db.slice(); smooth.f = m.frequency; } else for (let i = 0; i < db.length; i++) smooth[i] += 0.35 * (db[i] - smooth[i]);
    scope.draw(smooth, m.frequency - m.rate / 2, m.rate / db.length, m.frequency - m.rate / 2, m.frequency + m.rate / 2);
  });
  setInterval(() => {
    const on = level > -119, k = Math.max(0, Math.min(1, (level + 100) / 100));
    $('meter').style.width = on ? 100 * k + '%' : '0'; $('level').textContent = on ? minus(level.toFixed(0)) + ' dB' : '';
  }, 100);

  // ---------- Tuning ----------

  function show() {
    $('freq').value = mhz(f, 5).replace(/0{1,3}$/, '');
    for (const b of $('mode').children) b.setAttribute('aria-pressed', b.value === mode);
    $('bandname').textContent = SDR.bandAt(f); scope.render();
    $('taubox').hidden = mode !== 'wfm';
  }
  function tune(hz) {
    f = Math.min(1766e6, Math.max(0.5e6, hz));
    const room = rx.rate * 0.42;
    if (rx.source === 'file') f = Math.min(centre + room, Math.max(centre - room, f));
    else if (Math.abs(f - centre) > room) { place(); rx.tune(centre); }
    rx.set({ offset: f - centre });
    store.set('radio', { f, mode }); show();
  }
  function setMode(m) { mode = m; rx.set({ mode, offset: f - centre }); store.set('radio', { f, mode }); show(); }
  $('freq').onchange = () => { const v = number($('freq').value) * 1e6; if (v >= 0.5e6 && v <= 1766e6) tune(v); else show(); };
  $('down').onclick = () => tune(Math.round(f / STEP[mode] - 1) * STEP[mode]);
  $('up').onclick = () => tune(Math.round(f / STEP[mode] + 1) * STEP[mode]);
  $('mode').onclick = (e) => { if (e.target.value) setMode(e.target.value); };
  $('volume').oninput = () => { store.set('volume', $('volume').value); if (player) player.volume(); };
  $('volume').value = store.get('volume', 70);
  $('squelch').oninput = () => { const v = Number($('squelch').value), off = v <= -100; $('squelchout').textContent = off ? 'off' : minus(v) + ' dB'; $('gate').style.left = Math.max(0, v + 100) + '%'; $('gate').hidden = off; rx.set({ squelch: off ? -200 : v }); };
  $('tau').value = String(config.tau); $('tau').onchange = () => { const v = Number($('tau').value); store.set('tau', v); rx.set({ tau: v }); };
  $('presets').append(...PRESETS.map((p) => el('option', { value: p[0] }, `${p[0]}, ${p[1]} MHz`)));
  $('presets').onchange = () => { const p = PRESETS.find((x) => x[0] === $('presets').value); if (p) { setMode(p[2]); tune(p[1] * 1e6); } $('presets').value = ''; };

  // ---------- Recording to a WAV file ----------

  function record() {
    if (!tape) { if (!rx.source) { $('open').textContent = 'Connect a receiver first.'; return; } tape = { parts: [], n: 0, rate: 48000, t: Date.now() }; $('record').textContent = 'Stop and save the sound'; return; }
    const t = tape; tape = null; $('record').textContent = 'Record the sound';
    if (!t.n) return;
    const h = new DataView(new ArrayBuffer(44)), str = (p, s) => { for (let i = 0; i < 4; i++) h.setUint8(p + i, s.charCodeAt(i)); }, rate = Math.round(t.rate);
    str(0, 'RIFF'); h.setUint32(4, 36 + t.n * 2, true); str(8, 'WAVE'); str(12, 'fmt '); h.setUint32(16, 16, true); h.setUint16(20, 1, true); h.setUint16(22, 1, true);
    h.setUint32(24, rate, true); h.setUint32(28, rate * 2, true); h.setUint16(32, 2, true); h.setUint16(34, 16, true); str(36, 'data'); h.setUint32(40, t.n * 2, true);
    SDR.save(new Blob([h, ...t.parts.map((p) => Int16Array.from(p, (v) => Math.max(-32768, Math.min(32767, Math.round(v * 32767)))))], { type: 'audio/wav' }), `radio_${mhz(f, 3)}MHz_${SDR.stamp()}.wav`);
  }
  $('record').onclick = record;
  show(); $('squelch').oninput();
  window.sdrPage = { rx, scope, tune, setMode };
})();
