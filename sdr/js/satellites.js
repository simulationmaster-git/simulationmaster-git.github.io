// Weather satellite page: pass times, live Meteor-M pictures, and NOAA pictures from recordings.
(function () {
  'use strict';
  const { el, number, store } = SDR, $ = (id) => document.getElementById(id), minus = (t) => String(t).replace('-', '\u2212');
  let home = store.get('home', null), sats = [], list = [], picked = null;

  // ---------- Orbits ----------

  function useOrbits(fresh) {
    sats = SDR.ORBITS.map((o) => {
      let rec = null, epoch = null;
      const f = fresh && fresh[o.id];
      try { rec = f && f.omm ? satellite.json2satrec(f.omm) : f && f.line1 ? satellite.twoline2satrec(f.line1, f.line2) : null; if (rec && rec.error) rec = null; } catch (e) { rec = null; }
      if (!rec) rec = satellite.twoline2satrec(o.line1, o.line2);
      epoch = Date.UTC(rec.epochyr < 57 ? 2000 + rec.epochyr : rec.epochyr > 1900 ? rec.epochyr : 1900 + rec.epochyr, 0, 1) + (rec.epochdays - 1) * 864e5;
      return { ...o, rec, epoch };
    });
    const old = Math.min(...sats.map((s) => s.epoch)), days = (Date.now() - old) / 864e5;
    $('orbits').textContent = `Orbit data from ${new Date(old).toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' })}.` + (days > 21 ? ' That is old, so pass times may be off by a minute or more. Paste newer data below.' : '');
    $('orbitbox').open = days > 21;
    plan();
  }
  async function loadOrbits() {
    const kept = store.get('orbits', null);
    useOrbits(kept && kept.data);
    if (kept && Date.now() - kept.t < 12 * 3600e3) return;
    const data = { ...(kept && kept.data) };
    let any = false;
    for (const o of SDR.ORBITS) {
      try {
        const r = await fetch(`https://celestrak.org/NORAD/elements/gp.php?CATNR=${o.id}&FORMAT=json`, { signal: AbortSignal.timeout(15000) });
        if (!r.ok) continue;
        const j = await r.json();
        if (j[0] && Number(j[0].NORAD_CAT_ID) === o.id) { data[o.id] = { omm: j[0] }; any = true; }
      } catch (e) { /* offline, or blocked: keep what we have */ }
    }
    if (any) { store.set('orbits', { t: Date.now(), data }); useOrbits(data); }
  }
  $('usetle').onclick = () => {
    const lines = $('tle').value.split('\n').map((l) => l.trim()).filter((l) => /^[12] /.test(l)), data = { ...(store.get('orbits', {}).data) };
    let n = 0;
    for (let i = 0; i + 1 < lines.length; i++) {
      const id = Number(lines[i].slice(2, 7));
      if (lines[i][0] === '1' && lines[i + 1][0] === '2' && SDR.ORBITS.some((o) => o.id === id)) { data[id] = { line1: lines[i], line2: lines[i + 1] }; n++; }
    }
    if (!n) { $('tlenote').textContent = 'No data for Meteor-M N2-3 or N2-4 was found in that text. Paste both lines for a satellite, starting with 1 and 2.'; return; }
    store.set('orbits', { t: Date.now(), data }); useOrbits(data); $('tlenote').textContent = n === 1 ? 'One orbit updated.' : 'Both orbits updated.'; $('tle').value = '';
  };

  // ---------- Passes ----------

  const clock = (t) => new Date(t).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
  const day = (t) => { const d = new Date(t), n = new Date(), k = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()) - new Date(n.getFullYear(), n.getMonth(), n.getDate())) / 864e5); return k === 0 ? 'Today' : k === 1 ? 'Tomorrow' : d.toLocaleDateString(undefined, { weekday: 'long' }); };
  const grade = (e) => e >= 50 ? 'Very good' : e >= 25 ? 'Good' : 'Low, noisy';
  function plan() {
    if (!home) { $('needhome').hidden = false; $('passbox').hidden = true; return; }
    $('needhome').hidden = true; $('passbox').hidden = false;
    list = sats.flatMap((s) => SDR.passes(s.rec, home, new Date(), 36, 12).map((p) => ({ ...p, sat: s }))).sort((a, b) => a.rise - b.rise);
    if (!picked || !list.some((p) => same(p, picked))) picked = list.find((p) => p.top.el >= 25) || list[0] || null;
    $('passes').replaceChildren(...list.map((p) => el('tr', { onclick: () => pick(p) },
      el('td', {}, el('button', { type: 'button' }, `${day(p.rise)}, ${clock(p.rise)}`)), el('td', { class: 'tight' }, p.sat.name), el('td', { class: 'num' }, Math.round(p.top.el) + '°'),
      el('td', { class: 'extra' }, `${SDR.compass(p.track[0].az)} to ${SDR.compass(p.track[p.track.length - 1].az)}`), el('td', { class: 'num extra' }, Math.round((p.set - p.rise) / 60000) + ' min'), el('td', {}, grade(p.top.el)))));
    pick(list.find((p) => picked && same(p, picked)) || null);
  }
  const same = (a, b) => a.sat.id === b.sat.id && Math.abs(a.rise - b.rise) < 120e3;
  function pick(p) {
    picked = p;
    [...$('passes').children].forEach((tr, i) => tr.setAttribute('aria-selected', list[i] === p));
    sky();
  }
  function sky() {
    const svg = $('sky'), NS = 'http://www.w3.org/2000/svg', mk = (t, a, txt) => { const e = document.createElementNS(NS, t); for (const k in a) e.setAttribute(k, a[k]); if (txt) e.textContent = txt; return e; };
    const xy = (az, e) => { const r = 130 * (90 - Math.max(0, e)) / 90, a = az * Math.PI / 180; return [150 + r * Math.sin(a), 150 - r * Math.cos(a)]; };
    const kids = [0, 30, 60].map((e) => mk('circle', { class: 'ring', cx: 150, cy: 150, r: 130 * (90 - e) / 90 }));
    for (const [t, x, y] of [['N', 150, 14], ['E', 291, 155], ['S', 150, 296], ['W', 9, 155]]) kids.push(mk('text', { x, y, 'text-anchor': 'middle' }, t));
    kids.push(mk('text', { x: 154, y: 150 - 130 / 3 + 14 }, '60°'), mk('text', { x: 154, y: 150 - 260 / 3 + 14 }, '30°'));
    if (picked) {
      const pts = picked.track.map((k) => xy(k.az, k.el));
      kids.push(mk('polyline', { class: 'path', points: pts.map((q) => q.map((v) => v.toFixed(1)).join()).join(' ') }));
      const a = pts[0], z = pts[pts.length - 1];
      kids.push(mk('circle', { class: 'dot', cx: a[0], cy: a[1], r: 6 }));
      const dx = z[0] - pts[pts.length - 4][0], dy = z[1] - pts[pts.length - 4][1], g = Math.atan2(dy, dx) * 180 / Math.PI;
      kids.push(mk('path', { class: 'dot', d: 'M7 0L-6 -6L-6 6z', transform: `translate(${z[0].toFixed(1)} ${z[1].toFixed(1)}) rotate(${g.toFixed(0)})` }));
      const now = Date.now();
      if (now > picked.rise && now < picked.set) { const l = SDR.look(picked.sat.rec, home, new Date()); if (l) { const q = xy(l.az, l.el); kids.push(mk('circle', { class: 'now', cx: q[0], cy: q[1], r: 7 })); } }
      svg.setAttribute('aria-label', `${picked.sat.name} rises in the ${SDR.compass(picked.track[0].az)}, climbs to ${Math.round(picked.top.el)} degrees and sets in the ${SDR.compass(picked.track[picked.track.length - 1].az)}.`);
    }
    svg.replaceChildren(...kids);
    $('skytext').textContent = picked ? `${picked.sat.name}, ${day(picked.rise).toLowerCase()} from ${clock(picked.rise)} to ${clock(picked.set)}. Highest at ${clock(picked.top.t)}, ${Math.round(picked.top.el)}° up in the ${SDR.compass(picked.top.az)}.` : 'No passes in the next day and a half.';
  }
  function setHome(h) { home = h; store.set('home', h); $('lat').value = h.lat; $('lon').value = h.lon; plan(); }
  if (home) { $('lat').value = home.lat; $('lon').value = home.lon; }
  const typed = () => { const lat = number($('lat').value), lon = number($('lon').value); if (Math.abs(lat) <= 90 && Math.abs(lon) <= 180) { $('where').textContent = ''; setHome({ lat, lon }); } };
  $('lat').onchange = typed; $('lon').onchange = typed; $('locate').onclick = () => SDR.locate($('where'), setHome);

  // ---------- Receiving ----------

  let hz = store.get('sat-hz', 137.9e6), mode = store.get('sat-mode', '72k'), image = new SDR.LrptImage(), dirty = new Set(), full = false, finished = true;
  const rx = new SDR.Receiver($('rx'), {
    app: 'satellite', rate: 1.152e6, frequency: hz, gain: 38.5, config: { mode },
    demo: { name: 'lrpt', note: 'Demo: a made-up pass, played faster than real time', config: () => ({ rate: 288000, mode, pace: 'fast', length: mode === '80k' ? 200 : 150 }) }
  });
  const scope = new SDR.Scope($('scope'), { label: 'Spectrum around the satellite signal', tuned: () => ({ hz: rx.frequency, width: 120e3 }), empty: 'No signal yet' });
  $('hz').value = String(hz); $('mode').value = mode;
  $('hz').onchange = () => { hz = Number($('hz').value); store.set('sat-hz', hz); rx.tune(hz); };
  $('mode').onchange = () => { mode = $('mode').value; store.set('sat-mode', mode); rx.set({ mode }); };

  let smooth = null;
  rx.on('satellite', (m) => {
    const s = m.stats, ok = s.locked, total = s.frames + s.failed;
    if (!smooth || smooth.length !== m.db.length) smooth = m.db.slice(); else for (let i = 0; i < smooth.length; i++) smooth[i] += 0.3 * (m.db[i] - smooth[i]);
    scope.draw(smooth, m.frequency - m.rate / 2, m.rate / smooth.length, m.frequency - Math.min(250e3, m.rate / 2), m.frequency + Math.min(250e3, m.rate / 2));
    $('state').textContent = ok ? 'Receiving' : m.seen > 5 ? 'Locking on' : 'Waiting for signal'; $('state').className = ok ? 'good' : '';
    $('snr').textContent = m.seen > 5 || ok ? Math.max(0, m.snr).toFixed(1) + ' dB' : '';
    $('shift').textContent = m.seen > 5 || ok ? minus((m.offset / 1000).toFixed(1)) + ' kHz' : '';
    $('frames').textContent = total ? `${s.frames} of ${total}` : '0'; $('lines').textContent = image.height;
    $('fill').textContent = m.filled < 1 && ok === false && mode === '80k' && m.seen > 5 ? `This mode spreads the data over 18 seconds. Collecting: ${Math.round(m.filled * 100)}%` : '';
    stars(m.points, ok);
  });
  function stars(p, ok) {
    const c = $('stars'), r = Math.min(2, devicePixelRatio || 1), w = c.clientWidth, g = c.getContext('2d');
    if (c.width !== Math.round(w * r)) c.width = c.height = Math.round(w * r);
    if (c.clientWidth !== w) c.style.width = c.style.height = w + 'px';      // only without the stylesheet
    g.setTransform(r, 0, 0, r, 0, 0); g.fillStyle = '#0b1538'; g.fillRect(0, 0, w, w);
    g.strokeStyle = 'rgba(159,176,222,0.25)'; g.beginPath(); g.moveTo(w / 2, 0); g.lineTo(w / 2, w); g.moveTo(0, w / 2); g.lineTo(w, w / 2); g.stroke();
    g.fillStyle = ok ? '#ecc66e' : '#9fb0de';
    for (let i = 0; i < p.length; i += 2) g.fillRect(w / 2 + p[i] * w / 4.6 - 1, w / 2 - p[i + 1] * w / 4.6 - 1, 2, 2);
  }

  // ---------- The picture ----------

  // Which channel carries what (MSU-MR camera), by packet number.
  const KIND = { 64: 'Channel 1, visible', 65: 'Channel 2, near infrared', 66: 'Channel 3, short-wave infrared', 67: 'Channel 4, mid infrared', 68: 'Channel 5, thermal', 69: 'Channel 6, thermal' };
  const W = 1568, store2 = new Map(), limits = new Map(), raw = el('canvas', { width: W, height: 8 });
  let base = 0, chosen = false;                         // chosen: someone picked a view, so leave it alone
  function put(s) {
    let m = store2.get(s.apid); if (!m) { m = new Map(); store2.set(s.apid, m); views(); }
    let r = m.get(s.row); if (!r) { r = { px: new Uint8Array(W * 8), mask: 0 }; m.set(s.row, r); }
    for (let y = 0; y < 8; y++) r.px.set(s.pixels.subarray(y * 112, y * 112 + 112), y * W + s.column * 112);
    r.mask |= 1 << s.column; dirty.add(s.row);
  }
  rx.on('strip', (m) => {
    const top = image.top, { strip, moved } = image.add(m);
    if (moved) { store2.clear(); image.strips.forEach(put); full = true; } else put(strip);
    if (image.top !== top) full = true;
  });
  function views() {
    const has = (n) => store2.has(n), v = $('view'), keep = v.value, opts = [];
    if (has(64) && has(65) && has(66)) opts.push(['66,65,64', 'Colour: snow and high cloud in blue']);
    if (has(64) && has(65)) opts.push(['65,65,64', 'Colour: land in green']);
    for (const a of [...store2.keys()].sort()) opts.push([String(a), KIND[a]]);
    for (const a of [68, 69]) if (has(a)) opts.push(['-' + a, `Channel ${a - 63}, cold cloud in white`]);
    v.replaceChildren(...opts.map(([value, t]) => el('option', { value }, t)));
    v.value = chosen && opts.some((o) => o[0] === keep) ? keep : opts.length ? opts[0][0] : '';
    full = true;
  }
  // Black and white points: skip the darkest and brightest 1% of what was received.
  function measure() {
    for (const [apid, m] of store2) {
      const h = new Uint32Array(256); let n = 0;
      for (const r of m.values()) for (let c = 0; c < 14; c++) if (r.mask >> c & 1) for (let y = 0; y < 8; y += 2) for (let x = 0; x < 112; x += 3) { h[r.px[y * W + c * 112 + x]]++; n++; }
      let lo = 0, hi = 255, k = 0;
      while (lo < 254 && (k += h[lo]) < n * 0.01) lo++;
      k = 0; while (hi > lo + 1 && (k += h[hi]) < n * 0.01) hi--;
      limits.set(apid, $('stretch').checked ? [lo, hi] : [0, 255]);
    }
  }
  let measured = 0;
  function paint() {
    const rows = image.rows; if (!rows) return;
    if (full || base !== image.top || rows - measured > 24 || (rows < 24 && rows > measured)) { measure(); measured = rows; full = true; }
    const need = rows * 8;
    if (raw.height < need) {
      const c = el('canvas', { width: W, height: need + 400 }); c.getContext('2d').drawImage(raw, 0, 0); raw.width = W; raw.height = c.height; raw.getContext('2d').drawImage(c, 0, 0);
    }
    base = image.top;
    const spec = $('view').value || String(image.apids[0]), inv = spec[0] === '-', ch = spec.replace('-', '').split(',').map(Number);
    const g = raw.getContext('2d'), img = g.createImageData(W, 8), d = img.data;
    const what = full ? Array.from({ length: rows }, (_, i) => i + image.top) : [...dirty];
    const lut = ch.map((a) => { const [lo, hi] = limits.get(a) || [0, 255], t = new Uint8Array(256); for (let i = 0; i < 256; i++) { const v = Math.max(0, Math.min(1, (i - lo) / (hi - lo))); t[i] = 255 * (inv ? 1 - v : v); } return t; });
    let a = Infinity, z = 0;
    for (const row of what) {
      const src = ch.map((n) => store2.get(n) && store2.get(n).get(row)), y0 = (row - image.top) * 8;
      const get = (k) => src[Math.min(k, src.length - 1)], L = (k) => lut[Math.min(k, lut.length - 1)];
      const s = [get(0), get(1), get(2)], t = [L(0), L(1), L(2)];
      for (let c = 0; c < 14; c++) {
        const none = s.some((q) => !q || !(q.mask >> c & 1));       // colour needs all of its channels
        for (let y = 0; y < 8; y++) for (let x = c * 112, i = (y * W + x) * 4, e = x + 112; x < e; x++, i += 4) {
          if (none) { d[i] = 11; d[i + 1] = 21; d[i + 2] = 56; d[i + 3] = 255; continue; }
          for (let k = 0; k < 3; k++) d[i + k] = t[k][s[k].px[y * W + x]];
          d[i + 3] = 255;
        }
      }
      g.putImageData(img, 0, y0); a = Math.min(a, y0); z = Math.max(z, y0 + 8);
    }
    dirty.clear(); full = false;
    show(a, z);
  }
  // The scanner sees the edges at a slant, so ground there is squeezed together. This spreads it out again.
  const EDGE = (() => {
    const R = 6371, H = 825, max = 55 * Math.PI / 180, ground = (t) => R * (Math.asin((R + H) / R * Math.sin(t)) - t), half = ground(max), w = Math.round(half * 2), out = new Float32Array(w + 1);
    for (let x = 0; x <= w; x++) { const g = Math.abs(x - half); let a = 0, b = max; for (let i = 0; i < 30; i++) { const m = (a + b) / 2; if (ground(m) < g) a = m; else b = m; } out[x] = W / 2 * (1 + Math.sign(x - half) * a / max); }
    return { w, at: out };
  })();
  function show(a, z) {
    const c = $('photo'), wide = $('edges').checked, w = wide ? EDGE.w : W, h = image.rows * 8;
    if (c.width !== w || c.height !== h) { const k = c.width === w && c.height > 1 ? c.getContext('2d').getImageData(0, 0, w, Math.min(h, c.height)) : null; c.width = w; c.height = h; if (k && a > 0) c.getContext('2d').putImageData(k, 0, 0); else { a = 0; z = h; } }
    const g = c.getContext('2d');
    if (!wide) g.drawImage(raw, 0, a, W, z - a, 0, a, W, z - a);
    else for (let x = 0; x < w; x++) g.drawImage(raw, EDGE.at[x], a, Math.max(0.05, EDGE.at[x + 1] - EDGE.at[x]), z - a, x, a, 1, z - a);
    c.hidden = false; $('nophoto').hidden = true;
    c.style.transform = $('flip').checked ? 'rotate(180deg)' : '';
  }
  setInterval(() => { if (full || dirty.size) paint(); }, 400);
  $('view').addEventListener('change', () => { chosen = true; });
  $('view').onchange = $('stretch').onchange = $('edges').onchange = () => { full = true; if (image.rows) paint(); };
  $('flip').onchange = () => { $('photo').style.transform = $('flip').checked ? 'rotate(180deg)' : ''; };
  function turned(c, flip) { if (!flip) return c; const o = el('canvas', { width: c.width, height: c.height }), g = o.getContext('2d'); g.translate(c.width, c.height); g.rotate(Math.PI); g.drawImage(c, 0, 0); return o; }
  const png = (c, name) => new Promise((ok) => c.toBlob((b) => { SDR.save(b, name); ok(); }, 'image/png'));
  let passName = '';
  const name = (what) => `${source === 'demo' ? 'demo' : passName || 'meteor'}_${SDR.stamp(began)}_${what}.png`;
  async function save() { if (!image.rows) { $('saved').textContent = 'There is no picture to save yet.'; return; } paint(); await png(turned($('photo'), $('flip').checked), name($('view').value.includes(',') ? 'colour' : 'channel' + (Math.abs(Number($('view').value)) - 63))); $('saved').textContent = 'Saved to your downloads.'; }
  async function saveAll() {
    if (!image.rows) return;
    const keep = $('view').value;
    for (const o of [...$('view').options].map((x) => x.value).filter((v) => v[0] !== '-')) { $('view').value = o; full = true; paint(); await png(turned($('photo'), $('flip').checked), name(o.includes(',') ? 'colour' + o.replace(/\D/g, '').replace(/6(\d)/g, (_, d) => Number(d) - 3) : 'channel' + (Number(o) - 63))); await new Promise((ok) => setTimeout(ok, 400)); }
    $('view').value = keep; full = true; paint(); $('saved').textContent = 'All pictures were saved to your downloads.';
  }
  $('save').onclick = save; $('saveall').onclick = saveAll;

  let source = null, began = new Date();
  rx.on('start', (m) => {
    source = m.source; began = new Date(); image = new SDR.LrptImage(); store2.clear(); limits.clear(); dirty.clear(); measured = 0; finished = false; smooth = null; chosen = false; scope.clear(); views();
    $('photo').hidden = true; $('nophoto').hidden = false; $('saved').textContent = ''; $('photo').height = 1;
    const now = Date.now(), p = list.find((x) => now > x.rise - 60e3 && now < x.set + 60e3);
    passName = m.source === 'usb' && p ? p.sat.name.replace(/ /g, '-') : '';
  });
  rx.on('stop', () => { if (!finished) { finished = true; full = true; paint(); $('state').textContent = 'Stopped'; $('state').className = ''; } });

  // ---------- Start by itself ----------

  let armed = null, byItself = false;
  $('auto').onchange = async () => {
    armed = null;
    if (!$('auto').checked) { tick(); return; }
    if (!navigator.usb) { $('auto').checked = false; $('next').textContent = 'This browser cannot use a receiver, so it cannot start by itself.'; return; }
    if (!home) { $('auto').checked = false; $('next').textContent = 'Set your location first, so the pass times are known.'; return; }
    if (!rx.source) {                                  // the browser only lets a click choose the receiver, so do it now
      try { const { dev } = await SDR.openDongle(); await dev.close(); } catch (e) { $('auto').checked = false; $('next').textContent = SDR.usbHelp(e); return; }
    }
    if (navigator.wakeLock) navigator.wakeLock.request('screen').catch(() => {});
    tick();
  };
  const left = (ms) => { const s = Math.max(0, Math.round(ms / 1000)), h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60); return h ? `${h} h ${m} min` : m ? `${m} min ${s % 60} s` : `${s} s`; };
  async function tick() {
    const now = Date.now();
    if (list.length && list[0].set < now) plan();
    const least = Number($('least').value), next = list.find((p) => p.set > now && p.top.el >= least);
    if (!home) return;
    if (next) $('next').textContent = now < next.rise ? `${next.sat.name} rises in ${left(next.rise - now)}.` + ($('auto').checked ? ' Reception will start by itself. Keep this page in front and the computer awake.' : '') : `${next.sat.name} is overhead now and sets in ${left(next.set - now)}.`;
    else $('next').textContent = 'No pass that high in the next day and a half.';
    if (picked && now > picked.rise && now < picked.set) sky();
    if ($('auto').checked && next && now > next.rise + 15e3 && now < next.set - 60e3 && !rx.source && armed !== next.rise) { armed = next.rise; byItself = await rx.connect(); }
    if (byItself && rx.source === 'usb') {
      const cur = list.find((p) => p.rise === armed);
      if (!cur || now > cur.set + 5e3) { byItself = false; await rx.stop('The pass is over.'); if (image.rows) await saveAll(); }
    }
  }
  setInterval(tick, 1000);
  $('least').onchange = tick;

  // ---------- NOAA recordings ----------

  let apt = null;
  async function decode(samples, rate, label) {
    $('aptnote').textContent = 'Decoding'; await new Promise((ok) => setTimeout(ok, 30));
    apt = SDR.decodeApt(samples, rate);
    if (!apt) { $('aptnote').textContent = 'No NOAA picture was found in this recording. It should be the plain sound of the pass, with its steady ticking.'; $('aptphoto').hidden = true; $('noapt').hidden = false; return; }
    apt.label = label; $('aptnote').textContent = `${apt.height} lines, ${Math.round(apt.height / 2 / 60)} minutes of the pass.`; drawApt();
  }
  function drawApt() {
    if (!apt) return;
    const [x0, w] = SDR.aptParts[$('aptpart').value], c = $('aptphoto'); c.width = w; c.height = apt.height;
    const g = c.getContext('2d'), img = g.createImageData(w, apt.height), d = new Uint32Array(img.data.buffer);
    for (let y = 0; y < apt.height; y++) for (let x = 0; x < w; x++) { const v = apt.px[y * apt.width + x0 + x]; d[y * w + x] = 0xff000000 | v << 16 | v << 8 | v; }
    g.putImageData(img, 0, 0);
    const t = turned(c, $('aptflip').checked); if (t !== c) g.drawImage(t, 0, 0);
    c.hidden = false; $('noapt').hidden = true;
  }
  $('aptfile').onchange = async () => {
    const f = $('aptfile').files[0]; $('aptfile').value = ''; if (!f) return;
    $('aptnote').textContent = 'Reading ' + f.name;
    try {
      const a = await new OfflineAudioContext(1, 1, 20800).decodeAudioData(await f.arrayBuffer());
      let s = a.getChannelData(0);
      if (a.numberOfChannels > 1) { const b = a.getChannelData(1), pow = (q) => { let e = 0; for (let i = 0; i < q.length; i += 97) e += q[i] * q[i]; return e; }; if (pow(b) > pow(s) * 2) s = b; }
      await decode(s, a.sampleRate, f.name.replace(/\.[^.]*$/, ''));
    } catch (e) { console.error(e); $('aptnote').textContent = 'This file could not be read as sound. Use a WAV, MP3, OGG or FLAC recording.'; }
  };
  $('aptdemo').onclick = () => decode(SDR.demoApt(240, 11025), 11025, 'demo');
  $('aptpart').onchange = $('aptflip').onchange = drawApt;
  $('aptsave').onclick = () => { if (apt) png($('aptphoto'), `${apt.label}_${$('aptpart').value === 'all' ? 'both' : $('aptpart').value === 'a' ? 'left' : 'right'}.png`); else $('aptnote').textContent = 'Open a recording first.'; };

  loadOrbits(); tick(); sky();
  window.sdrPage = { rx, get image() { return image; }, get list() { return list; }, get apt() { return apt; } };
})();
