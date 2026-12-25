// Antenna pattern page: records the level of a signal while the antenna turns.
(function () {
  'use strict';
  const { el, number, mhz, store } = SDR, $ = (id) => document.getElementById(id), minus = (t) => String(t).replace('-', '\u2212');
  const RATE = 1.024e6, NS = 'http://www.w3.org/2000/svg';
  let f = store.get('pattern-f', 433.92e6), width = store.get('pattern-w', 25e3), points = [], angle = 0, recent = [], turning = null, busy = false;

  const rx = new SDR.Receiver($('rx'), {
    app: 'level', rate: RATE, frequency: f, gain: 21, manualGain: true, live: true, config: { offset: 0, width },
    demo: { name: 'pattern', note: 'Demo: a made-up five-element beam that turns with you', config: () => ({ pace: 'live' }) }
  });
  const scope = new SDR.Scope($('scope'), { label: 'Spectrum around the test signal', waterfall: false, tuned: () => ({ hz: f, width }), onPick: (hz) => tune(hz) });

  // ---------- Level ----------

  const mean = (a) => 10 * Math.log10(a.reduce((s, v) => s + 10 ** (v / 10), 0) / a.length);
  let floor = null;
  rx.on('level', (m) => {
    const now = performance.now();
    recent.push([now, m.level]); while (recent.length && now - recent[0][0] > 1500) recent.shift();
    const lvl = mean(recent.filter((r) => now - r[0] < 500).map((r) => r[1]));
    $('level').textContent = minus(lvl.toFixed(1));
    $('meter').style.width = Math.max(0, Math.min(100, lvl + 100)) + '%';
    scope.draw(m.db, m.frequency - m.rate / 2, m.rate / m.db.length, m.frequency - 250e3, m.frequency + 250e3);
    // Noise in the same bandwidth, judged from the quiet part of the display.
    if (scope.floor !== undefined) floor = scope.floor + 1.6 + 10 * Math.log10(Math.max(1, width / (m.rate / 4096)) / 2.0044);
    const above = lvl - floor;
    $('above').textContent = above < 10 ? 'The test signal is weak: less than 10 dB above the noise. Move the source closer or raise the gain.' : `${above.toFixed(0)} dB above the noise, so that is how deep a null this can show.`;
    if (turning) {
      const t = (now - turning.t0) / 1000 / turning.seconds;
      if (t >= 1) { turning = null; $('spin').textContent = 'Start the turn'; $('note').textContent = 'The turn is complete.'; rx.set({ angle: 0 }); draw(); return; }
      points.push({ a: t * 360, db: m.level }); angle = t * 360; rx.set({ angle }); $('note').textContent = `${Math.round(angle)}°`; draw();
    }
  });
  rx.on('start', (m) => { recent = []; scope.clear(); if (m.source === 'file') f = m.frequency; rx.set({ angle }); });
  rx.on('stop', () => { $('level').textContent = '\u2013'; $('meter').style.width = 0; $('above').textContent = ''; if (turning) { turning = null; $('spin').textContent = 'Start the turn'; } });

  // ---------- Recording ----------

  const stepSize = () => Number($('step').value);
  async function record() {
    if (busy) return;
    if (!rx.source) { $('note').textContent = 'Connect a receiver or start the demo first.'; return; }
    busy = true; $('take').disabled = true; $('note').textContent = 'Measuring. Hold still.';
    await new Promise((ok) => setTimeout(ok, 1100));
    const now = performance.now(), v = recent.filter((r) => now - r[0] < 1000).map((r) => r[1]);
    busy = false; $('take').disabled = false;
    if (!v.length) { $('note').textContent = 'No reading arrived. Try again.'; return; }
    const a = angle, spread = Math.max(...v) - Math.min(...v);
    points = points.filter((p) => Math.abs(p.a - a) > 0.05); points.push({ a, db: mean(v) }); points.sort((x, y) => x.a - y.a);
    $('note').textContent = `${a}° recorded.` + (spread > 6 ? ` The level moved by ${spread.toFixed(0)} dB during the reading, so the signal is not steady.` : '');
    angle = (angle + stepSize()) % 360; rx.set({ angle }); draw(); $('take').focus();
    if (angle === 0 && points.length >= 360 / stepSize()) $('note').textContent = 'Full circle done.';
  }
  $('take').onclick = record;
  $('angle').onchange = () => { const v = number($('angle').value); if (Number.isFinite(v)) { angle = ((v % 360) + 360) % 360; rx.set({ angle }); } draw(); };
  $('spin').onclick = () => {
    if (turning) { turning = null; $('spin').textContent = 'Start the turn'; return; }
    if (!rx.source) { $('note').textContent = 'Connect a receiver or start the demo first.'; return; }
    const s = number($('seconds').value); if (!(s >= 5 && s <= 3600)) { $('note').textContent = 'Enter a time from 5 to 3600 seconds.'; return; }
    points = []; angle = 0; turning = { t0: performance.now(), seconds: s }; $('spin').textContent = 'Stop';
  };
  $('way').onclick = (e) => { const v = e.target.value; if (!v) return; for (const b of $('way').children) b.setAttribute('aria-pressed', b === e.target); $('bystep').hidden = v !== 'step'; $('byturn').hidden = v !== 'turn'; };
  $('clear').onclick = () => { points = []; angle = 0; rx.set({ angle }); $('note').textContent = ''; draw(); };

  // ---------- Results ----------

  function at(a) {                                       // level at any angle, between neighbouring readings
    const p = points, n = p.length; a = ((a % 360) + 360) % 360;
    let i = p.findIndex((q) => q.a >= a); if (i < 0) i = n;
    const hi = p[i % n], lo = p[(i - 1 + n) % n], ha = i === n ? hi.a + 360 : hi.a, la = i === 0 ? lo.a - 360 : lo.a;
    return ha === la ? hi.db : lo.db + (hi.db - lo.db) * (a - la) / (ha - la);
  }
  function results() {
    if (points.length < 8) return null;
    const top = points.reduce((m, p) => p.db > m.db ? p : m), side = (dir) => { for (let d = 0.5; d < 180; d += 0.5) if (at(top.a + dir * d) < top.db - 3) return d; return null; };
    const gap = Math.max(...points.map((p, i) => ((points[(i + 1) % points.length].a - p.a + 360) % 360) || 360));
    const l = side(-1), r = side(1);
    return { top, width: l && r ? l + r : null, back: gap <= 45 ? top.db - at(top.a + 180) : null, gap };
  }
  function draw() {
    $('take').textContent = `Record ${Number(angle.toFixed(1))}°`; if (document.activeElement !== $('angle')) $('angle').value = Number(angle.toFixed(1));
    const mk = (t, a, txt) => { const e = document.createElementNS(NS, t); for (const k in a) e.setAttribute(k, a[k]); if (txt) e.textContent = txt; return e; };
    const depth = Number($('depth').value), R = 165, C = 200, kids = [], xy = (a, db) => { const r = R * Math.max(0, 1 + db / depth), t = a * Math.PI / 180; return [C + r * Math.sin(t), C - r * Math.cos(t)]; };
    for (let d = 0; d < depth; d += 10) { kids.push(mk('circle', { class: 'ring', cx: C, cy: C, r: R * (1 - d / depth) })); kids.push(mk('text', { x: C + 4, y: C - R * (1 - d / depth) + 14 }, d ? '\u2212' + d + ' dB' : '0 dB')); }
    for (let a = 0; a < 360; a += 30) { const p = xy(a, 0), t = [C + (R + 18) * Math.sin(a * Math.PI / 180), C - (R + 18) * Math.cos(a * Math.PI / 180) + 4]; kids.push(mk('line', { class: 'ring', x1: C, y1: C, x2: p[0], y2: p[1] }), mk('text', { x: t[0], y: t[1], 'text-anchor': 'middle' }, a + '°')); }
    const h = xy(angle, 0); kids.push(mk('line', { class: 'hand', x1: C, y1: C, x2: h[0], y2: h[1] }));
    const top = points.length ? Math.max(...points.map((p) => p.db)) : 0;
    if (points.length > 1) {
      const pts = points.map((p) => xy(p.a, p.db - top).map((v) => v.toFixed(1)).join()).join(' '), whole = results() && results().gap <= 45;
      kids.push(mk(whole ? 'polygon' : 'polyline', { class: whole ? 'area' : 'path', points: pts }));
    }
    if (points.length <= 80) for (const p of points) { const q = xy(p.a, p.db - top), c = mk('circle', { class: 'dot', cx: q[0], cy: q[1], r: 4.5 }); c.append(mk('title', {}, `${p.a}°, ${minus((p.db - top).toFixed(1))} dB`)); kids.push(c); }
    $('polar').replaceChildren(...kids);
    const r = results();
    $('peak').textContent = r ? Math.round(r.top.a) + '°' : ''; $('beam').textContent = r ? r.width ? r.width.toFixed(r.width < 20 ? 1 : 0) + '°' : 'All round' : ''; $('back').textContent = r && r.back !== null ? r.back.toFixed(1) + ' dB' : '';
    $('count').textContent = points.length;
    $('polar').setAttribute('aria-label', r ? `Pattern with ${points.length} readings. Strongest at ${Math.round(r.top.a)} degrees.` : 'Empty polar chart');
    $('readings').replaceChildren(...points.slice(0, 200).map((p) => el('tr', {}, el('td', {}, Number(p.a.toFixed(1)) + '°'), el('td', { class: 'num' }, minus(p.db.toFixed(1)) + ' dB'), el('td', { class: 'num' }, minus((p.db - top).toFixed(1)) + ' dB'))));
  }
  $('depth').onchange = draw;
  $('csv').onclick = () => {
    if (!points.length) { $('note').textContent = 'There are no readings to save yet.'; return; }
    const top = Math.max(...points.map((p) => p.db));
    SDR.save(new Blob(['angle_deg,level_db,relative_db\n' + points.map((p) => `${p.a.toFixed(2)},${p.db.toFixed(2)},${(p.db - top).toFixed(2)}`).join('\n') + '\n'], { type: 'text/csv' }), `pattern_${mhz(f, 3)}MHz_${SDR.stamp()}.csv`);
  };

  // ---------- Tuning ----------

  function tune(hz) { f = Math.min(1766e6, Math.max(0.5e6, hz)); store.set('pattern-f', f); $('freq').value = mhz(f, 4).replace(/\.?0+$/, ''); rx.tune(f); }
  $('freq').value = mhz(f, 4).replace(/\.?0+$/, ''); $('width').value = String(width);
  $('freq').onchange = () => { const v = number($('freq').value) * 1e6; if (v >= 0.5e6 && v <= 1766e6) tune(v); else $('freq').value = mhz(f, 4); };
  $('width').onchange = () => { width = Number($('width').value); store.set('pattern-w', width); rx.set({ width }); };
  rx.on('gain', () => { if (points.length) $('note').textContent = 'The gain changed, so earlier readings no longer compare. Clear them and start again.'; });
  draw();
  window.sdrPage = { rx, get points() { return points; }, results };
})();
