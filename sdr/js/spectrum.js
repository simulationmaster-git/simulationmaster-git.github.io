// Spectrum analyser page.
(function () {
  'use strict';
  const { el, number, mhz, store } = SDR, $ = (id) => document.getElementById(id);
  const RATE = 2.4e6, MIN = 0.5e6, MAX = 1766e6, minus = (t) => String(t).replace('-', '\u2212');
  const saved = store.get('spectrum', {});
  let centre = saved.centre || 100e6, span = saved.span || 2.4e6, start = saved.start || 88e6, stop = saved.stop || 108e6, mode = 'live';
  let smooth = null, sweeping = false, last = null;

  const rx = new SDR.Receiver($('rx'), {
    app: 'spectrum', rate: RATE, frequency: centre, gain: 28, live: true, config: { size: sizeFor() },
    demo: { name: 'band', note: 'Demo: made-up stations', config: () => ({ pace: 'frames' }) }
  });
  const scope = new SDR.Scope($('scope'), { label: 'Spectrum. The strongest signals are also listed in the table below.', onPick: mark });

  function sizeFor() { return Math.min(32768, Math.max(1024, 2 ** Math.ceil(Math.log2(RATE / span * 1024)))); }
  function remember() { store.set('spectrum', { centre, span, start, stop }); }
  function show() {
    $('centre').value = mhz(centre, 3).replace(/\.?0+$/, ''); $('span').value = String(span);
    $('start').value = mhz(start, 3).replace(/\.?0+$/, ''); $('stop').value = mhz(stop, 3).replace(/\.?0+$/, '');
    for (const e of document.querySelectorAll('[data-mode]')) e.hidden = e.dataset.mode !== mode;
    for (const b of $('mode').children) b.setAttribute('aria-pressed', b.value === mode);
  }
  function tune(hz) {
    centre = Math.min(MAX, Math.max(MIN, hz)); smooth = null; remember(); show();
    if (mode === 'live') rx.tune(centre); else setMode('live');
  }

  // ---------- Live ----------

  const alpha = () => Number($('average').value);
  function average(db) {
    const a = alpha();
    if (!smooth || smooth.length !== db.length || a === 1) { smooth = db.slice(); return smooth; }
    for (let i = 0; i < db.length; i++) {
      if (Number.isNaN(smooth[i])) smooth[i] = db[i];
      else if (!Number.isNaN(db[i])) smooth[i] = 10 * Math.log10((1 - a) * 10 ** (smooth[i] / 10) + a * 10 ** (db[i] / 10));
    }
    return smooth;
  }
  rx.on('spectrum', (m) => {
    if (sweeping || mode !== 'live') return;
    if (last !== m.frequency) { smooth = null; last = m.frequency; }
    const step = m.rate / m.db.length, view = Math.min(span, m.rate);
    scope.draw(average(m.db), m.frequency - m.rate / 2, step, m.frequency - view / 2, m.frequency + view / 2);
    detail(step);
  });
  const detail = (step) => { const w = step * 2; $('rbw').textContent = `Signals closer together than ${w < 1000 ? Math.round(w) + ' Hz' : (w / 1000).toFixed(1) + ' kHz'} blend into one.`; };

  // ---------- Sweep: hop across a range wider than the receiver can see at once ----------

  async function sweep() {
    if (sweeping || !rx.source) return;
    if (rx.source === 'file') { $('read').textContent = 'A recording covers one frequency only, so there is nothing to sweep.'; return; }
    sweeping = true;
    await rx.pause();
    let key = '', size, step, use, hops, data, spec, t0, note = '';
    while (sweeping && mode === 'sweep' && rx.source) {
      if (key !== start + '-' + stop) {
        key = start + '-' + stop; smooth = null;
        size = Math.min(4096, Math.max(256, 2 ** Math.round(Math.log2(RATE / ((stop - start) / 3000)))));
        step = RATE / size; use = Math.floor(size * 0.8 / 2) * 2; hops = Math.ceil((stop - start) / step / use);
        data = new Float32Array(hops * use).fill(NaN); spec = new SDR.Spectrum(size); detail(step); scope.settled = false; note = '';
      }
      t0 = performance.now();
      const mine = key;
      for (let h = 0; h < hops && sweeping && mine === start + '-' + stop; h++) {
        const mid = start + (h * use + use / 2) * step, n = Math.max(8192, size * 8);
        let iq;
        try { iq = await rx.burst(mid, n); } catch (e) { rx.fail(e); break; }
        if (!iq) break;
        for (let at = 0; at + size <= n; at += size) spec.add(iq, at);
        data.set(spec.take().subarray((size - use) / 2, (size + use) / 2), h * use);
        if (h % 4 === 3 || hops < 8) { scope.draw(smooth ? merge(data, smooth, (h + 1) * use) : data, start, step, start, stop, true); await new Promise(requestAnimationFrame); }
        if (!note && hops > 40) $('read').textContent = `First sweep, ${Math.round(100 * (h + 1) / hops)}%`;
      }
      if (mine !== start + '-' + stop || !sweeping) continue;
      scope.draw(average(data), start, step, start, stop);
      note = rx.source === 'usb' ? `One sweep takes ${((performance.now() - t0) / 1000).toFixed(1)} s.` : ' ';
      $('sweeptime').textContent = note;
      if (hops > 40) $('read').textContent = '';
      await new Promise((ok) => setTimeout(ok, 0));
    }
    sweeping = false;
    await rx.resume();
  }
  const merge = (now, old, upTo) => { const o = old.slice(); o.set(now.subarray(0, upTo)); return o; };
  function setMode(m) {
    mode = m; smooth = null; scope.marks = []; scope.settled = false; scope.peaks = null; $('read').textContent = '';
    if (m === 'live') { sweeping = false; rx.tune(centre); } else sweep();
    show();
  }

  // ---------- Markers and the list of signals ----------

  function mark(hz) {
    if (!scope.data) return;
    // Snap to the nearest peak within a few pixels.
    const reach = (scope.to - scope.from) / scope.w * 8;
    let best = hz, top = -Infinity;
    for (let i = Math.max(0, Math.ceil((hz - reach - scope.f0) / scope.step)); i <= Math.min(scope.data.length - 1, (hz + reach - scope.f0) / scope.step); i++) if (scope.data[i] > top) { top = scope.data[i]; best = scope.f0 + i * scope.step; }
    scope.marks = scope.marks.length === 1 ? [scope.marks[0], best] : [best];
    scope.render(); marks();
  }
  function marks() {
    const m = scope.marks.filter((f) => f >= scope.from && f <= scope.to);
    if (m.length !== scope.marks.length) { scope.marks = []; $('read').textContent = ''; return; }
    if (!m.length) return;
    const one = (f, n) => `${n} is ${mhz(f, 4)} MHz at ${minus(scope.at(f).toFixed(1))} dB`;
    let t = one(m[0], 'A');
    if (m[1]) { const d = m[1] - m[0]; t += `, ${one(m[1], 'B')}. From A to B: ${minus((d / 1000).toFixed(1))} kHz and ${minus((scope.at(m[1]) - scope.at(m[0])).toFixed(1))} dB.`; } else t += '. Click again to place B.';
    $('read').textContent = t;
  }
  setInterval(() => {
    if (!scope.data || !rx.source) return;
    marks();
    const fm = scope.to > 87.5e6 && scope.from < 108e6;       // a broadcast station is 200 kHz wide
    const list = scope.strongest(8, Math.max(fm ? 120e3 : 20e3, (scope.to - scope.from) / 150)), body = $('signals');
    if (body.contains(document.activeElement)) return;
    body.replaceChildren(...list.map((s) => el('tr', {},
      el('td', {}, el('a', { href: '#', onclick: (e) => { e.preventDefault(); tune(s.hz); } }, mhz(s.hz, 3) + ' MHz')),
      el('td', { class: 'num' }, minus(s.db.toFixed(1)) + ' dB'), el('td', { class: 'num' }, s.above.toFixed(0) + ' dB'),
      el('td', {}, SDR.bandAt(s.hz)), el('td', {}, el('a', { href: 'radio.html#' + mhz(s.hz, 3) }, 'Listen')))));
    $('nosignals').hidden = list.length > 0; $('nosignals').textContent = 'Nothing stands out from the noise here.';
  }, 1000);

  // ---------- Controls ----------

  const step = (dir) => tune(centre + dir * span / 2);
  $('down').onclick = () => step(-1); $('up').onclick = () => step(1);
  $('centre').onchange = () => { const v = number($('centre').value) * 1e6; if (v >= MIN && v <= MAX) tune(v); else { show(); $('read').textContent = 'Enter a frequency from 0.5 to 1766 MHz.'; } };
  $('span').onchange = () => { span = Number($('span').value); smooth = null; scope.settled = false; rx.set({ size: sizeFor() }); remember(); };
  const range = () => {
    const a = number($('start').value) * 1e6, b = number($('stop').value) * 1e6;
    if (a >= MIN && b <= MAX && b - a >= 1e6) { start = a; stop = b; $('read').textContent = ''; remember(); } else { $('read').textContent = 'Enter a range inside 0.5 to 1766 MHz that is at least 1 MHz wide.'; show(); }
  };
  $('start').onchange = range; $('stop').onchange = range;
  $('mode').onclick = (e) => { if (e.target.value && e.target.value !== mode) setMode(e.target.value); };
  $('hold').onchange = () => { scope.holding = $('hold').checked; scope.peaks = null; };
  $('band').append(...SDR.BANDS.map((b, i) => el('option', { value: i }, `${b[2]} (${b[0]} to ${b[1]} MHz)`)));
  $('band').onchange = () => {
    const b = SDR.BANDS[$('band').value]; if (!b) return;
    $('band').value = '';
    const a = b[0] * 1e6, z = b[1] * 1e6;
    if (z - a > 2.2e6) { start = a; stop = z; remember(); show(); if (mode !== 'sweep') setMode('sweep'); }
    else { span = [0.05e6, 0.1e6, 0.25e6, 0.5e6, 1e6, 2e6, 2.4e6].find((s) => s >= (z - a) * 1.05) || 2.4e6; rx.set({ size: sizeFor() }); tune((a + z) / 2); }
  };
  $('csv').onclick = () => {
    if (!scope.data) return;
    const rows = ['frequency_hz,level_db' + (scope.peaks ? ',peak_db' : '')];
    for (let i = 0; i < scope.data.length; i++) { const f = scope.f0 + i * scope.step; if (f >= scope.from && f <= scope.to && !Number.isNaN(scope.data[i])) rows.push(`${Math.round(f)},${scope.data[i].toFixed(2)}${scope.peaks ? ',' + scope.peaks[i].toFixed(2) : ''}`); }
    SDR.save(new Blob([rows.join('\n') + '\n'], { type: 'text/csv' }), `spectrum_${SDR.stamp()}.csv`);
  };
  $('png').onclick = () => {
    if (!scope.data) return;
    const a = scope.line, b = scope.fall, c = el('canvas', { width: a.width, height: a.height + b.height }), g = c.getContext('2d');
    g.fillStyle = '#0b1538'; g.fillRect(0, 0, c.width, c.height); g.drawImage(a, 0, 0); g.drawImage(b, a.width - b.width, a.height);
    c.toBlob((x) => SDR.save(x, `spectrum_${SDR.stamp()}.png`));
  };
  rx.on('start', (m) => { smooth = null; scope.clear(); if (m.source === 'file') { centre = m.frequency; mode = 'live'; show(); } if (mode === 'sweep') sweep(); });
  rx.on('stop', () => { sweeping = false; });
  show();
  window.sdrPage = { rx, scope };
})();
