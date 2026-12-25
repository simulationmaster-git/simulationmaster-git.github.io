// Aircraft page: map, table and message log.
(function () {
  'use strict';
  const { el, number, store } = SDR, $ = (id) => document.getElementById(id), minus = (t) => String(t).replace('-', '\u2212');
  let home = store.get('home', null), planes = [], chosen = null, sort = store.get('planes-sort', 'km'), metric = store.get('metric', false), source = null;
  const trails = new Map(), marks = new Map(), history = new Map();
  const reach = new Array(36).fill(0);

  const rx = new SDR.Receiver($('rx'), {
    app: 'aircraft', rate: 2e6, frequency: 1090e6, gain: 49, config: { home },
    demo: { name: 'aircraft', note: 'Demo: nine made-up aircraft', config: () => ({ home: home || { lat: 50, lon: 10 }, pace: 'live' }) },
    check: (i) => { if (Math.abs(i.rate - 2e6) > 1000) throw new Error(`This recording was made at ${i.rate / 1e6} MHz. The aircraft decoder needs exactly 2 MHz.`); }
  });

  // ---------- Map ----------

  const map = L.map('map', { zoomControl: true, worldCopyJump: true }).setView(home ? [home.lat, home.lon] : [48, 10], home ? 8 : 5);
  map.attributionControl.setPrefix('<a href="https://leafletjs.com">Leaflet</a>');
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 18, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' }).addTo(map);
  const dark = matchMedia('(prefers-color-scheme: dark)').matches, shade = dark ? '#8fb0ff' : '#2148a8';
  const rings = L.layerGroup().addTo(map), cover = L.polygon([], { color: shade, weight: 1.5, fillColor: shade, fillOpacity: dark ? 0.14 : 0.08, interactive: false }).addTo(map);
  function drawHome() {
    rings.clearLayers();
    if (!home) return;
    for (const km of [50, 100, 200, 300, 400]) rings.addLayer(L.circle([home.lat, home.lon], { radius: km * 1000, color: dark ? '#9fb0de' : '#465272', weight: 1, dashArray: '4 6', fill: false, interactive: false }));
    rings.addLayer(L.marker([home.lat, home.lon], { icon: L.divIcon({ className: '', html: '<div class="home-dot"></div>', iconSize: [14, 14] }), title: 'Your antenna', keyboard: false, interactive: false }));
  }
  const SHAPE = 'M15 1c1.3 0 2 1.6 2 3.6v6.2l11 6.6v2.8l-11-3.3v6l3.6 2.8v2.2L15 26.3l-5.6 1.6v-2.2l3.6-2.8v-6L2 20.2v-2.8l11-6.6V4.6C13 2.6 13.7 1 15 1z';
  const label = (p) => p.callsign || hex(p.icao);
  const hex = (n) => n.toString(16).toUpperCase().padStart(6, '0');
  function drawPlanes() {
    const live = new Set();
    for (const p of planes) {
      if (p.lat === undefined) continue;
      live.add(p.icao);
      let m = marks.get(p.icao);
      const at = [p.lat, p.lon], on = p.icao === chosen, look = `${Math.round(p.track || 0)}|${label(p)}|${on}`;
      if (!m) { m = { marker: L.marker(at, { keyboard: false }).addTo(map).on('click', () => choose(p.icao)), line: L.polyline([], { color: '#b5791a', weight: 2, interactive: false }).addTo(map) }; marks.set(p.icao, m); }
      if (m.look !== look) {
        m.look = look;
        const tag = el('span', {}, label(p)).outerHTML;
        m.marker.setIcon(L.divIcon({ className: 'plane' + (on ? ' on' : ''), iconSize: [30, 30], iconAnchor: [15, 15], html: `<svg viewBox="0 0 30 30" style="transform:rotate(${Math.round(p.track || 0)}deg)"><path d="${SHAPE}"/></svg>${tag}` }));
        m.marker.setZIndexOffset(on ? 1000 : 0);
      }
      m.marker.setLatLng(at);
      const t = trails.get(p.icao) || [], end = t[t.length - 1];
      if (!end || Math.abs(end[0] - p.lat) + Math.abs(end[1] - p.lon) > 0.002) { t.push(at); if (t.length > 600) t.shift(); trails.set(p.icao, t); m.line.setLatLngs(t); }
      m.line.setStyle({ opacity: on ? 1 : 0.45, weight: on ? 3 : 2 });
      if (home && p.km && !p.ground) {
        const k = Math.floor(p.bearing / 10) % 36;
        if (p.km > reach[k]) { reach[k] = p.km; drawCover(); }
      }
    }
    for (const [id, m] of marks) if (!live.has(id)) { m.marker.remove(); m.line.remove(); marks.delete(id); trails.delete(id); }
  }
  function drawCover() {
    const pts = [];
    reach.forEach((km, k) => { if (km) for (const b of [k * 10 + 0.5, k * 10 + 9.5]) pts.push(offset(home, km, b)); else pts.push([home.lat, home.lon]); });
    cover.setLatLngs(reach.some((v) => v) ? pts : []);
  }
  function offset(p, km, bearing) {
    const r = Math.PI / 180, d = km / 6371, a = p.lat * r, b = bearing * r, lat = Math.asin(Math.sin(a) * Math.cos(d) + Math.cos(a) * Math.sin(d) * Math.cos(b));
    return [lat / r, p.lon + Math.atan2(Math.sin(b) * Math.sin(d) * Math.cos(a), Math.cos(d) - Math.sin(a) * Math.sin(lat)) / r];
  }

  // ---------- Table ----------

  const n0 = (v) => Math.round(v).toLocaleString('en').replace(/,/g, '\u2009');
  const COLS = [
    ['callsign', 'Aircraft', (p) => null], ['altitude', 'Altitude', (p) => p.ground ? 'On the ground' : p.altitude === undefined ? '' : metric ? n0(p.altitude * 0.3048) + ' m' : n0(p.altitude) + ' ft', 1],
    ['climb', 'Climb', (p) => p.climb === undefined || p.ground ? '' : minus((p.climb > 0 ? '+' : '') + (metric ? (p.climb * 0.00508).toFixed(1) + ' m/s' : p.climb + ' ft/min')), 1],
    ['speed', 'Speed', (p) => p.speed === undefined ? '' : metric ? n0(p.speed * 1.852) + ' km/h' : n0(p.speed) + ' kt', 1], ['track', 'Heading', (p) => p.track === undefined ? '' : Math.round(p.track) + '°', 1],
    ['km', 'Distance', (p) => p.km === undefined ? '' : metric ? p.km.toFixed(0) + ' km' : (p.km / 1.852).toFixed(0) + ' NM', 1], ['squawk', 'Squawk', (p) => p.squawk ? p.squawk + (ALARM[p.squawk] ? ', ' + ALARM[p.squawk] : '') : ''],
    ['level', 'Signal', (p) => minus(p.level.toFixed(0)) + ' dB', 1], ['messages', 'Messages', (p) => n0(p.messages), 1], ['age', 'Last heard', (p) => p.age < 1.5 ? 'now' : Math.round(p.age) + ' s ago', 1]
  ];
  const ALARM = { 7500: 'hijack', 7600: 'radio failure', 7700: 'emergency' };
  function head() {
    $('head').replaceChildren(...COLS.map(([k, name, , num]) => {
      const th = el('th', { scope: 'col', class: num ? 'num' : '' }, el('button', { type: 'button', onclick: () => { sort = k; store.set('planes-sort', k); head(); table(); } }, name));
      if (sort === k) th.setAttribute('aria-sort', ['altitude', 'speed', 'climb', 'messages', 'level'].includes(k) ? 'descending' : 'ascending');
      return th;
    }));
  }
  const rows = new Map();
  function table() {
    const down = ['altitude', 'speed', 'climb', 'messages', 'level'].includes(sort), key = (p) => sort === 'callsign' ? label(p) : p[sort];
    const list = planes.slice().sort((a, b) => {
      const x = key(a), y = key(b);
      if (x === undefined || y === undefined) return x === y ? a.icao - b.icao : x === undefined ? 1 : -1;
      return (x < y ? -1 : x > y ? 1 : 0) * (down ? -1 : 1);
    });
    const seen = new Set();
    list.forEach((p, i) => {
      seen.add(p.icao);
      let r = rows.get(p.icao);
      if (!r) {
        const b = el('button', { type: 'button' });
        r = { tr: el('tr', { onclick: () => choose(p.icao) }, el('td', {}, b), ...COLS.slice(1).map((c) => el('td', { class: c[3] ? 'num' : '' }))), b }; rows.set(p.icao, r);
      }
      const name = p.callsign ? `${p.callsign}` : hex(p.icao);
      if (r.b.textContent !== name) r.b.textContent = name;
      r.b.title = 'Address ' + hex(p.icao);
      COLS.slice(1).forEach((c, k) => { const t = c[2](p), td = r.tr.children[k + 1]; if (td.textContent !== t) td.textContent = t; });
      r.tr.setAttribute('aria-selected', p.icao === chosen);
      if ($('rows').children[i] !== r.tr) $('rows').insertBefore(r.tr, $('rows').children[i] || null);
    });
    for (const [id, r] of rows) if (!seen.has(id)) { r.tr.remove(); rows.delete(id); }
    $('none').hidden = planes.length > 0;
  }
  function choose(id) {
    chosen = chosen === id ? null : id; drawPlanes(); table();
    const p = planes.find((x) => x.icao === chosen);
    if (p && p.lat !== undefined && !map.getBounds().contains([p.lat, p.lon])) map.panTo([p.lat, p.lon]);
  }

  // ---------- Incoming ----------

  let fitted = false;
  rx.on('aircraft', (m) => {
    planes = m.planes;
    for (const p of planes) history.set(p.icao, { ...history.get(p.icao), ...JSON.parse(JSON.stringify(p)), at: Date.now() - p.age * 1000 });
    drawPlanes(); table();
    $('count').textContent = planes.length; $('placed').textContent = planes.filter((p) => p.lat !== undefined).length;
    $('persec').textContent = m.perSecond.toFixed(m.perSecond < 10 ? 1 : 0); $('total').textContent = n0(m.total);
    const far = Math.max(0, ...reach); $('far').textContent = far ? (metric ? far.toFixed(0) + ' km' : (far / 1.852).toFixed(0) + ' NM') : home ? '0' : 'Set your location';
    const log = $('log');
    if (m.log.length && $('logbox').open) {
      const end = log.scrollHeight - log.scrollTop - log.clientHeight < 30;
      log.append(m.log.map((l) => `${hex(l.icao)}  ${l.type.padEnd(16)} ${l.hex}${l.fixed ? '  repaired' : ''}`).join('\n') + '\n');
      if (log.textContent.length > 40000) log.textContent = log.textContent.slice(-20000);
      if (end) log.scrollTop = log.scrollHeight;
    }
    const pts = planes.filter((p) => p.lat !== undefined).map((p) => [p.lat, p.lon]);
    if (!fitted && pts.length > (source === 'demo' ? 6 : 0)) { fitted = true; if (home) pts.push([home.lat, home.lon]); map.fitBounds(L.latLngBounds(pts).pad(0.15), { maxZoom: 9 }); }
    $('none').textContent = 'Listening. No aircraft heard yet.';
  });
  rx.on('start', (m) => { source = m.source; fitted = false; planes = []; chosen = null; history.clear(); reach.fill(0); cover.setLatLngs([]); $('log').textContent = ''; drawPlanes(); table(); });
  rx.on('stop', () => { $('none').textContent = 'Not listening.'; });

  // ---------- Settings ----------

  function showHome() { $('lat').value = home ? home.lat.toFixed(4) : ''; $('lon').value = home ? home.lon.toFixed(4) : ''; }
  function setHome(h) {
    home = h; store.set('home', h); rx.set({ home }); showHome(); drawHome(); reach.fill(0); cover.setLatLngs([]);
    if (h) map.setView([h.lat, h.lon], Math.max(map.getZoom(), 7));
  }
  const typed = () => {
    const lat = number($('lat').value), lon = number($('lon').value);
    if ($('lat').value.trim() === '' && $('lon').value.trim() === '') { setHome(null); $('where').textContent = ''; } else if (Math.abs(lat) <= 90 && Math.abs(lon) <= 180) { setHome({ lat, lon }); $('where').textContent = ''; }
  };
  $('lat').onchange = typed; $('lon').onchange = typed;
  $('locate').onclick = () => SDR.locate($('where'), setHome);
  for (const b of $('units').children) b.onclick = () => { metric = b.value === 'metric'; store.set('metric', metric); units(); table(); };
  function units() { for (const b of $('units').children) b.setAttribute('aria-pressed', (b.value === 'metric') === metric); }
  $('csv').onclick = () => {
    const cols = ['address', 'callsign', 'altitude_ft', 'speed_kt', 'heading_deg', 'climb_ft_min', 'squawk', 'latitude', 'longitude', 'distance_km', 'messages', 'signal_db', 'last_heard'];
    const v = (x, d) => x === undefined || x === null ? '' : d === undefined ? x : Number(x).toFixed(d);
    const out = [...history.values()].map((p) => [hex(p.icao), v(p.callsign), v(p.altitude), v(p.speed, 0), v(p.track, 0), v(p.climb), v(p.squawk), v(p.lat, 5), v(p.lon, 5), v(p.km, 1), p.messages, v(p.level, 1), new Date(p.at).toISOString()].join(','));
    if (!out.length) { $('where').textContent = 'There are no aircraft to save yet.'; return; }
    SDR.save(new Blob([cols.join(',') + '\n' + out.join('\n') + '\n'], { type: 'text/csv' }), `aircraft_${SDR.stamp()}.csv`);
  };
  showHome(); drawHome(); units(); head(); table();
  window.sdrPage = { rx, map, get planes() { return planes; } };
})();
