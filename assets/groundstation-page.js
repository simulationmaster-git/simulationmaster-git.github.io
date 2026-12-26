// Runs the tools on Ground-Station.html. The calculations are in groundstation.js, satellite-link.js and carrier.js, the
// line chart in charts.js.
(function () {
  'use strict';
  var G = window.GroundStation, L = window.SatelliteLink, C = window.Carrier, NS = 'http://www.w3.org/2000/svg', DAY = 86400000, MINUTE = 60000;
  var PAGE = 'https://simulationmaster-git.github.io/Ground-Station.html';
  var $ = function (id) { return document.getElementById(id); };

  // ---------- helpers ----------

  // Every drawing sets its own size, and starts out as plain lines. styles.css then adds the finish. A browser that
  // still holds an older stylesheet would otherwise fill the shapes with solid black.
  var PLAIN = {
    path: { fill: 'none', stroke: 'currentColor' }, circle: { fill: 'none', stroke: 'currentColor' },
    line: { stroke: 'currentColor' }, rect: { fill: 'currentColor' }, text: { fill: 'currentColor' }
  };
  var BLUE = 'var(--line-1, #2148a8)', GOLD = 'var(--line-2, #b5791a)', GRID = 'var(--rule, #cbd4e9)';
  var SOFT = 'var(--soft, #465272)', INK = 'var(--ink, #101b3b)', PAPER = 'var(--paper, #ffffff)', MIST = 'var(--mist, #ecf0fa)';

  function make(tag, attrs, parent, text) {
    var e = document.createElementNS(NS, tag), plain = PLAIN[tag];
    for (var p in plain) e.setAttribute(p, plain[p]);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    if (text !== undefined) e.textContent = text;
    if (parent) parent.appendChild(e);
    return e;
  }
  function html(tag, cls, parent, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    if (parent) parent.appendChild(e);
    return e;
  }
  function put(id, text) { $(id).textContent = text; }
  function say(id, text) { $(id).textContent = text; $(id).hidden = !text; }
  function minus(s) { return String(s).replace('-', '\u2212'); }
  function fix(v, n) { var s = v.toFixed(n); return minus(Number(s) === 0 ? s.replace('-', '') : s); }
  function comma(v) { return String(v).replace(/\B(?=(\d{3})+$)/g, ','); }
  function sig(v, n) { return String(Number(v.toPrecision(n))); }
  function dB(x) { return 10 * Math.log10(x); }
  function ratio(d) { return Math.pow(10, d / 10); }
  function tie(s) { return s.replace(/(\d) (dB|W|kW|mW|\u00b5W|nW|Msym)/g, '$1\u00a0$2'); }                                 // keeps a unit on the line of its number
  function gap(a, b) { return Math.round(a * 10) / 10 - Math.round(b * 10) / 10; }                   // fits the rounded figures beside it
  function wrap(v, size) { return ((v % size) + size) % size; }
  function count(n, one) { return n + ' ' + one + (n === 1 ? '' : 's'); }
  function compass(az) { return ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'][Math.round(az / 22.5) % 16]; }
  function side(v, plus, less) { return sig(Math.abs(v), 7) + '° ' + (v < 0 ? less : plus); }          // -58 -> "58° W"

  function typed(id) { return parseFloat($(id).value.replace(/\s/g, '').replace(',', '.').replace('\u2212', '-')); }
  // Reads the numbers of one tool and marks the wrong ones. Fields that are hidden do not count.
  // fields: { inputId: ['a frequency', min, max, 'GHz', may be empty] }
  function numbers(fields) {
    var v = {}, problem = '';
    for (var id in fields) {
      if ($(id).closest('[hidden]')) continue;
      var f = fields[id], empty = f[4] && !$(id).value.trim();
      v[id] = empty ? null : typed(id);
      var bad = !empty && !(v[id] >= f[1] && v[id] <= f[2]);
      $(id).setAttribute('aria-invalid', bad);
      if (bad && !problem) problem = 'Enter ' + f[0] + ' from ' + minus(f[1]) + ' to ' + comma(f[2]) + (f[3] ? ' ' + f[3] : '') + '.';
    }
    return { v: v, problem: problem };
  }
  function show(name, problem) {
    put(name + '-problem', problem);
    $(name + '-out').hidden = !!problem;
    return !problem;
  }

  // The numbers stay in this browser. Nothing here depends on that working.
  var KEEP = ['g-lat', 'g-ns', 'g-lon', 'g-ew', 'g-sat', 'g-satew', 'g-f', 'g-dish', 'g-temp', 'g-width', 't-tilt', 'o-margin', 'o-zone', 's-y', 's-el',
    'l-way', 'l-lat', 'l-ns', 'l-lon', 'l-ew', 'l-dish', 'l-temp', 'l-f', 'l-power', 'l-control', 'l-gt', 'l-eirp', 'l-rate', 'l-keep', 'l-mode', 'l-need', 'l-other', 'l-ci', 'l-rain', 'l-height',
    'c-kind', 'c-top', 'c-floor', 'c-rbw', 'c-how', 'c-own', 'c-rate', 'c-modem', 'c-eirp', 'a-type', 'a-rated', 'a-im', 'a-at', 'a-n', 'a-want', 'a-loss', 'a-control'];
  L.MODES.forEach(function (m) { html('option', '', $('l-mode'), m[0]).value = m[0]; });
  html('option', '', $('l-mode'), 'Something else').value = '';
  $('l-mode').value = '8-PSK 3/4';
  function save() {
    var all = {};
    KEEP.forEach(function (id) { all[id] = $(id).value; });
    try { localStorage.setItem('ground-station', JSON.stringify(all)); } catch (e) { /* private mode */ }
  }
  try {
    var kept = JSON.parse(localStorage.getItem('ground-station')) || {};
    KEEP.forEach(function (id) { if (typeof kept[id] === 'string') $(id).value = kept[id]; if ($(id).selectedIndex === -1) $(id).selectedIndex = 0; });
  } catch (e) { /* nothing kept yet */ }

  // ---------- the Sun behind the satellite, at the top of the page ----------

  (function () {
    // A device can ask for less motion. The drawing then waits for the Play button, and the browser remembers it.
    var less = window.matchMedia('(prefers-reduced-motion: reduce)');
    function mayMove() { try { return !less.matches || localStorage.getItem('motion') === 'play'; } catch (e) { return false; } }
    var box = $('transit'), drawn = 0, moves = [], paused = !mayMove();
    var s = { dish: 2.4, f: 12, beam: G.beamwidth(2.4, 12), sfu: G.flux(12), temp: 150, margin: 3 };   // the scene is to scale
    var most = G.drop(s, 0), limit = G.reach(s);

    function layer(w, h) {
      return make('svg', { width: w, height: h, viewBox: '0 0 ' + w + ' ' + h, style: 'position:absolute;left:0;top:0;max-width:none', 'aria-hidden': 'true' }, box);
    }

    function draw() {
      var w = box.clientWidth;
      if (!w || w === drawn) return;               // only a new width needs a new drawing
      drawn = w;
      // The height is set here and never measured. A box that takes its height from its own drawing grows with every redraw.
      var h = Math.round(Math.max(300, Math.min(400, window.innerWidth * 0.34)));
      box.style.cssText = 'position:relative;overflow:hidden;background:var(--blue-deep, #142d72);height:' + h + 'px';
      box.textContent = '';

      var mid = w / 2, sky = Math.round(h * 0.28), beam = Math.min(w * 0.083, h * 0.135), k = beam / (s.beam / 2);   // k: pixels per degree
      var top = Math.round(h * 0.61), deep = Math.round(h * 0.885), sun = G.sunWidth(12) / 2 * k, out = limit * k, i, x, d = '';
      function level(px) { return top + (deep - top) * G.drop(s, Math.abs(px - mid) / k) / most; }
      var white = 'rgb(255 255 255 / 0.3)', pale = 'var(--on-blue-soft, #d3def8)', brass = 'var(--brass, #ecc66e)';

      // What stays: the beam, the path of the Sun and the signal
      var back = layer(w, h);
      make('rect', { x: mid - out, y: top - 26, width: 2 * out, height: h - top + 26, fill: 'rgb(255 255 255 / 0.1)' }, back);
      make('line', { x1: 0, x2: w, y1: sky, y2: sky, stroke: brass, 'stroke-opacity': 0.55, 'stroke-dasharray': '2 7' }, back);
      make('circle', { cx: mid, cy: sky, r: beam, fill: 'rgb(255 255 255 / 0.1)', stroke: 'none' }, back);
      make('line', { x1: 0, x2: w, y1: h * 0.52, y2: h * 0.52, stroke: white }, back);
      make('line', { x1: 0, x2: w, y1: top + (deep - top) * s.margin / most, y2: top + (deep - top) * s.margin / most, stroke: '#fff', 'stroke-opacity': 0.6, 'stroke-dasharray': '4 6' }, back);
      for (i = 0; i <= 200; i++) { x = w * i / 200; d += (i ? 'L' : 'M') + x.toFixed(1) + ' ' + level(x).toFixed(1); }
      make('path', { d: d, stroke: '#fff', 'stroke-width': 2.5, 'stroke-linejoin': 'round' }, back);
      make('text', { x: mid, y: sky - beam - 10, 'text-anchor': 'middle', 'font-size': 15, fill: pale }, back, 'Satellite');
      make('text', { x: mid, y: sky + beam + 20, 'text-anchor': 'middle', 'font-size': 15, fill: pale }, back, 'Dish beam');
      make('text', { x: 10, y: top - 9, 'font-size': 15, fill: pale }, back, mid - out > 135 ? 'Signal over noise' : 'Signal');
      make('text', { x: 10, y: top + (deep - top) * s.margin / most + 18, 'font-size': 15, fill: pale }, back, mid - out > 135 ? 'Link fails below' : 'Link fails');
      make('text', { x: mid, y: h - 9, 'text-anchor': 'middle', 'font-size': 15, fill: pale }, back, 'Outage');

      // What moves: the Sun with a line down to the signal, and a dot that follows the signal
      var side = Math.ceil(sun) + 1, moving = layer(2 * side, h), dot = layer(18, 18);
      make('line', { x1: side, x2: side, y1: top - 26, y2: h, stroke: brass, 'stroke-opacity': 0.8 }, moving);
      make('circle', { cx: side, cy: sky, r: sun, fill: brass, stroke: 'none' }, moving);
      make('text', { x: side, y: sky + 5, 'text-anchor': 'middle', 'font-size': 14, fill: 'var(--brass-ink, #23190a)' }, moving, 'Sun');
      make('circle', { cx: 9, cy: 9, r: 6.5, fill: brass, stroke: 'var(--blue-deep, #142d72)', 'stroke-width': 2 }, dot);

      // The edge of the beam and the satellite, always in front
      var front = layer(w, h);
      make('circle', { cx: mid, cy: sky, r: beam, stroke: '#fff', 'stroke-width': 1.5, 'stroke-dasharray': '6 5' }, front);
      var size = beam / 48, sat = make('g', { transform: 'translate(' + mid + ' ' + sky + ') scale(' + size.toFixed(3) + ')' }, front);
      make('path', { d: 'M-34 0H34', stroke: '#fff', 'stroke-width': 3 }, sat);
      [-38, 14].forEach(function (px) {
        make('rect', { x: px, y: -8, width: 24, height: 16, fill: 'var(--blue, #1c3d92)', stroke: '#fff', 'stroke-width': 1.8 }, sat);
        make('path', { d: 'M' + (px + 8) + ' -8V8M' + (px + 16) + ' -8V8', stroke: '#fff', 'stroke-width': 1 }, sat);
      });
      make('rect', { x: -8, y: -11, width: 16, height: 22, rx: 2, fill: '#fff', stroke: 'var(--blue-deep, #142d72)', 'stroke-width': 1.5 }, sat);

      function sunAt(px) { return 'translateX(' + (px - side).toFixed(1) + 'px)'; }
      function dotAt(px) { return 'translate(' + (px - 9).toFixed(1) + 'px, ' + (level(px) - 9).toFixed(1) + 'px)'; }
      var from = -side, to = w + side, rest = mid - beam - 16, frames = [];      // rest: where the Sun waits for Play, with its name clear of the beam
      if (!box.animate) { moving.style.transform = sunAt(rest); dot.style.transform = dotAt(rest); return; }
      for (i = 0; i <= 120; i++) frames.push({ transform: dotAt(from + (to - from) * i / 120) });
      var time = { duration: 16000, iterations: Infinity };
      var at = moves.length ? moves[0].currentTime : paused ? 16000 * (rest - from) / (to - from) : 5200;      // carry on after a resize
      moves.forEach(function (m) { m.cancel(); });
      moves = [moving.animate([{ transform: sunAt(from) }, { transform: sunAt(to) }], time), dot.animate(frames, time)];
      moves.forEach(function (m) { m.currentTime = at; if (paused) m.pause(); });
    }

    function go(on) {
      paused = !on;
      moves.forEach(function (m) { if (on) m.play(); else m.pause(); });
      $('transit-pause').textContent = on ? 'Pause' : 'Play';
    }

    draw();
    new ResizeObserver(draw).observe(box);
    if (box.animate) {
      go(!paused);
      $('transit-controls').hidden = false;
      $('transit-pause').addEventListener('click', function () {
        go(paused);
        if (less.matches) try { localStorage.setItem('motion', paused ? 'pause' : 'play'); } catch (e) { /* private mode */ }
      });
      if (less.addEventListener) less.addEventListener('change', function () { go(mayMove()); });
    }
  })();

  // ---------- station and satellite ----------

  var station = null;       // the checked numbers of the first form, null while one of them is wrong
  var noaa = null;          // flux readings, once fetched

  function update() {
    var r = numbers({
      'g-lat': ['a latitude', 0, 90, 'degrees'], 'g-lon': ['a longitude', 0, 180, 'degrees'], 'g-sat': ['a satellite longitude', 0, 360, 'degrees'],
      'g-f': ['a frequency', 0.3, 45, 'GHz'], 'g-dish': ['a dish diameter', 0.3, 100, 'm'], 'g-temp': ['a noise temperature', 10, 10000, 'K'],
      'g-width': ['a beamwidth', 0.01, 40, 'degrees', true]
    }), v = r.v, problem = r.problem;
    var width = v['g-width'] || G.beamwidth(v['g-dish'], v['g-f']);
    if (!problem && width > 40) problem = 'This dish is less than two wavelengths across, so it has no real beam. Enter a larger dish or a higher frequency.';
    station = problem ? null : {
      lat: v['g-lat'] * $('g-ns').value, lon: v['g-lon'] * $('g-ew').value, satLon: wrap(v['g-sat'] * $('g-satew').value + 180, 360) - 180,
      f: v['g-f'], dish: v['g-dish'], temp: v['g-temp'], beam: width, sfu: G.flux(v['g-f'], noaa && noaa.list)
    };
    $('g-width').placeholder = v['g-dish'] > 0 && v['g-f'] > 0 ? sig(G.beamwidth(v['g-dish'], v['g-f']), 3) : '';
    if (station) station.look = G.pointing(station.lat, station.lon, station.satLon);
    if (show('station', problem)) pointing();
    [].forEach.call(document.querySelectorAll('.setup'), function (p) {
      p.hidden = !station;
      if (station) p.firstChild.textContent = 'Worked out for ' + (p.id === 's-setup' ? '' : side(station.lat, 'N', 'S') + ' ' + side(station.lon, 'E', 'W') + ', the satellite at ' + side(station.satLon, 'E', 'W') + ' and ') +
        (/^(8|1[18](\D|$))/.test(station.dish) ? 'an ' : 'a ') + station.dish + ' m dish at ' + station.f + ' GHz. ';
    });
    tracking(); outages(); noise(); plan(); save();
  }

  // Why the tools for one satellite cannot run, or nothing
  function away() {
    return !station ? 'Check the numbers under Point the dish first.' : station.look.el < 0 ? 'The satellite is below the horizon from this station.' : '';
  }

  function pointing() {
    var s = station, v = s.look, up = v.el >= 0, far = Math.abs(s.lat) > 81.3, way = wrap(s.satLon - s.lon, 360) < 180 ? 'east' : 'west', lean = Math.abs(v.tilt);
    put('g-verdict', up ? 'Azimuth\u00a0' + fix(v.az, 1) + '°\u00a0(' + compass(v.az) + '), elevation\u00a0' + fix(v.el, 1) + '°' : 'This satellite is below the horizon.');
    say('g-more', !up ? (far ? 'No geostationary satellite can be seen from this close to the pole.' : 'It sits ' + fix(-v.el, 1) + '° too low. Stations further ' + way + ' can see it.')
      : v.el < 5 ? 'That is very low. Expect noise from the ground and deep fading, and check for anything in the way.'
      : v.el < 10 ? 'That is low. Check for hills and buildings in the way.' : '');
    put('g-az', fix(v.az, 2) + '°');
    put('g-el', fix(v.el, 2) + '°' + (up && v.el < 20 ? '. The air makes it ' + fix(v.el + G.bend(v.el), 2) + '°' : ''));
    put('g-tilt', lean < 0.05 ? '0°' : fix(lean, 1) + '° ' + (v.tilt > 0 ? 'clockwise' : 'anticlockwise'));
    put('g-km', comma(Math.round(v.km)) + ' km');
    put('g-ms', fix(v.ms, 1) + ' ms');
    put('g-loss', fix(G.pathLoss(v.km, s.f), 1) + ' dB');
    put('g-beam', sig(s.beam, 3) + '°');
    sky();
  }

  function sunNow() { return G.look(G.place(station.lat, station.lon), G.sun(Date.now())); }

  // The sky from below the dish: north at the top, east on the right, straight up in the middle
  function sky() {
    var svg = $('g-sky'), v = station.look, sun = sunNow(), c = 150, R = 128, d = '';
    function xy(p) { var r = R * (90 - Math.max(0, p.el)) / 90, a = p.az * Math.PI / 180; return [c + r * Math.sin(a), c - r * Math.cos(a)]; }
    svg.textContent = '';
    [0, 30, 60].forEach(function (e) {
      make('circle', { cx: c, cy: c, r: R * (90 - e) / 90, stroke: GRID, 'stroke-width': e ? 1 : 1.5 }, svg);
      if (e) make('text', { x: c + 4, y: c - R * (90 - e) / 90 + 14, 'font-size': 12, fill: SOFT }, svg, e + '°');
    });
    [['N', c, 14], ['E', 291, 155], ['S', c, 297], ['W', 9, 155]].forEach(function (t) { make('text', { x: t[1], y: t[2], 'text-anchor': 'middle', 'font-size': 14, fill: SOFT }, svg, t[0]); });
    G.arc(station.lat, station.lon).forEach(function (p, i) { var q = xy(p); d += (i ? 'L' : 'M') + q[0].toFixed(1) + ' ' + q[1].toFixed(1); });
    if (d) make('path', { d: d, stroke: SOFT, 'stroke-width': 1.5 }, svg);
    if (sun.el >= 0) dot(sun, GOLD, 11);        // larger, so that it still shows behind the satellite
    if (v.el >= 0) dot(v, BLUE, 6.5);
    function dot(p, color, r) { var q = xy(p); make('circle', { cx: q[0].toFixed(1), cy: q[1].toFixed(1), r: r, fill: color, stroke: PAPER, 'stroke-width': 2 }, svg); }
    svg.setAttribute('aria-label', 'Sky plot. ' + (v.el >= 0 ? 'The satellite is in the ' + compass(v.az) + ', ' + Math.round(v.el) + ' degrees up. ' : 'The satellite is below the horizon. ') +
      (sun.el >= 0 ? 'The Sun is in the ' + compass(sun.az) + ', ' + Math.round(sun.el) + ' degrees up.' : 'The Sun has set.'));
    put('g-sun-key', sun.el >= 0 ? 'Sun now' : 'Sun, below the horizon now');
  }

  // ---------- tracking ----------

  function tracking() {
    var r = numbers({ 't-tilt': ['an inclination', 0, 20, 'degrees'] }), s = station;
    if (!show('track', r.problem || away())) return;
    var t = G.track(s.lat, s.lon, s.satLon, r.v['t-tilt'], s.beam), m = t.minutes;
    var step = m === Infinity ? '' : m < 2 ? Math.max(1, Math.floor(m * 60)) + ' seconds' : m < 120 ? Math.floor(m) + ' minutes' : fix(Math.floor(m / 6) / 10, 1) + ' hours';
    var hours = t.hours < 0.95 ? 'less than an hour' : t.hours < 10 ? count(Math.floor(t.hours + 0.05), 'hour') : Math.floor(t.hours) + ' hours';
    put('t-verdict', t.loss <= 0.5 ? 'No, a fixed dish will do.' : t.loss <= 3 ? 'Only if you cannot spare ' + fix(t.loss, 1) + ' dB.' : 'Yes. A fixed dish would lose the satellite.');
    put('t-more', t.loss <= 0.5 ? 'It loses ' + (t.loss < 0.05 ? 'less than 0.1' : 'at most ' + fix(t.loss, 1)) + ' dB over the day.'
      : 'Without tracking it stays within 1 dB for ' + hours + ' a day.' + (step ? ' To stay within 0.5 dB, move it at least every ' + step + '.' : ''));
    put('t-most', fix(t.most, 2) + '°, with a beam of ' + sig(s.beam, 3) + '°');
    put('t-loss', t.loss > 10 ? 'More than 10 dB' : fix(t.loss, t.loss < 1 ? 2 : 1) + ' dB');
    put('t-az', t.az[1] - t.az[0] > 180 ? 'All round, it passes overhead' : fix(wrap(t.az[0], 360), 2) + '° to ' + fix(wrap(t.az[1], 360), 2) + '°');
    put('t-el', fix(t.el[0], 2) + '° to ' + fix(t.el[1], 2) + '°');
    put('t-step', step ? step.charAt(0).toUpperCase() + step.slice(1) + ', for 0.5 dB' : 'No steps needed');
    eight(t, s.beam);
  }

  function eight(t, beam) {
    var svg = $('t-plot'), c = 150, reach = Math.max(t.most, beam / 2) * 1.12, k = 132 / reach, d = '';
    var ten = Math.pow(10, Math.floor(Math.log10(reach * 0.85))), tick = ten;                      // a round step that fits: 1, 2 or 5
    [2, 5].forEach(function (v) { if (v * ten < reach * 0.85) tick = v * ten; });
    svg.textContent = '';
    make('circle', { cx: c, cy: c, r: (beam / 2 * k).toFixed(1), fill: MIST, stroke: SOFT, 'stroke-width': 1.5, 'stroke-dasharray': '5 4' }, svg);
    make('line', { x1: 14, x2: 286, y1: c, y2: c, stroke: GRID }, svg);
    make('line', { x1: c, x2: c, y1: 14, y2: 286, stroke: GRID }, svg);
    [[c + tick * k, c, 0, 5], [c, c - tick * k, 5, 0]].forEach(function (p, i) {
      make('line', { x1: p[0] - p[2], x2: p[0] + p[2], y1: p[1] - p[3], y2: p[1] + p[3], stroke: SOFT, 'stroke-width': 1.5 }, svg);
      make('text', { x: p[0] + (i ? 9 : 0), y: p[1] + (i ? 5 : 20), 'text-anchor': i ? 'start' : 'middle', 'font-size': 13, fill: SOFT }, svg, sig(tick, 1) + '°' + (i ? ' up' : ' right'));
    });
    t.path.forEach(function (p, i) { if (i % 3 === 0) d += (i ? 'L' : 'M') + (c + p.x * k).toFixed(1) + ' ' + (c - p.y * k).toFixed(1); });
    make('path', { d: d + 'Z', stroke: BLUE, 'stroke-width': 2.5, 'stroke-linejoin': 'round' }, svg);
    if (t.most * k < 4) make('circle', { cx: c, cy: c, r: 4, fill: BLUE, stroke: PAPER }, svg);
    svg.setAttribute('aria-label', 'The satellite moves up to ' + fix(t.most, 2) + ' degrees from the middle of a beam that is ' + sig(beam, 3) + ' degrees wide.');
  }

  // ---------- Sun outages ----------

  var seasons = [], season = null, picked = 0, wanted = 0, sums = null, time = null;

  function clocks() {
    var utc = $('o-zone').value === 'utc', zone = utc ? 'UTC' : undefined;
    function format(o) { o.timeZone = zone; var f = new Intl.DateTimeFormat('en-GB', o); return function (ms) { return f.format(ms); }; }
    var hm = format({ hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
    return {
      name: utc ? 'UTC' : 'your time', at: hm, day: format({ day: 'numeric', month: 'long' }), short: format({ day: 'numeric', month: 'short' }),
      year: format({ year: 'numeric' }), minutes: function (ms) { var p = hm(ms).split(':'); return p[0] * 60 + +p[1] + (ms % MINUTE) / MINUTE; }
    };
  }
  // Outages start on the minute before and end on the minute after
  function begin(d) { return Math.floor(d.start / MINUTE) * MINUTE; }
  function finish(d) { return Math.ceil(d.end / MINUTE) * MINUTE; }
  function worst(d) { return Math.round(d.worst / MINUTE) * MINUTE; }
  function length(d) { var m = (d.end - d.start) / MINUTE; return m < 9.95 ? fix(m, 1) : fix(m, 0); }

  function outages() {
    var r = numbers({ 'o-margin': ['a link margin', 0.1, 60, 'dB'] }), ok = show('outage', r.problem || away()), s = station, now = Date.now(), select = $('o-season'), deepest, wide;
    season = null; seasons = []; time = clocks();
    if (ok) {
      s = sums = { lat: s.lat, lon: s.lon, satLon: s.satLon, f: s.f, dish: s.dish, temp: s.temp, beam: s.beam, sfu: s.sfu, margin: r.v['o-margin'] };
      deepest = G.drop(s, 0); wide = G.reach(s) > 20;
      if (!wide) seasons = G.seasons(s, now - 40 * DAY, now + 750 * DAY).filter(function (q) { return q.days[q.days.length - 1].end > now; });
    }
    select.textContent = '';
    seasons.forEach(function (q, i) {
      var o = html('option', '', select, range(q.days, true)), near = Math.abs(q.days[q.best].worst - wanted);
      o.value = i;
      if (!season || near < Math.abs(season.days[season.best].worst - wanted)) { season = q; select.value = i; }
    });
    select.disabled = !seasons.length;
    if (!seasons.length) html('option', '', select, 'None');
    $('o-table').hidden = $('o-views').hidden = $('o-ics').hidden = $('o-csv').hidden = !season;
    if (!ok) return;
    if (!season) {
      put('o-verdict', wide ? 'This beam is too wide for separate outages.' : 'No outages.');
      put('o-more', wide ? 'The Sun is in it for much of the year. Enter a larger dish or a larger margin.'
        : 'Even right behind the satellite, the Sun lowers C/N by only ' + fix(deepest, 1) + ' dB, and your margin covers that.');
      return;
    }
    picked = season.best;
    list();
  }

  function range(days, brief) {
    var a = days[0].worst, b = days[days.length - 1].worst, form = brief ? time.short : time.day;
    return (days.length > 1 ? form(a) + ' to ' : '') + form(b) + ' ' + time.year(b);
  }

  function list() {
    var days = season.days, best = days[season.best], body = $('o-rows'), longest = 0;
    days.forEach(function (d) { longest = Math.max(longest, d.end - d.start); });
    longest = Math.ceil(longest / MINUTE);
    put('o-verdict', days.length === 1 ? 'One outage of ' + count(longest, 'minute') : days.length + ' outages, up to ' + count(longest, 'minute') + ' each');
    put('o-more', (days.length > 1 ? 'From ' : 'On ') + range(days) + '. ' + (days.length > 1 ? 'The worst is on ' + time.day(best.worst) + ' around ' : 'It is worst at ') +
      time.at(worst(best)) + ' ' + time.name + ', when C/N falls by ' + fix(best.drop, 1) + ' dB.');
    body.textContent = '';
    days.forEach(function (d, i) {
      var tr = html('tr', '', body), day = html('button', 'pick', html('td', '', tr), time.short(d.worst));
      day.type = 'button';
      html('td', '', tr, time.at(begin(d))); html('td', 'roomy', tr, time.at(worst(d))); html('td', '', tr, time.at(finish(d)));
      html('td', '', tr, length(d) + ' min'); html('td', '', tr, fix(-d.drop, 1) + ' dB');
      tr.addEventListener('click', function () { pick(i); });
    });
    pick(picked);
  }

  function pick(i) {
    picked = i;
    [].forEach.call($('o-rows').children, function (tr, k) { tr.className = k === i ? 'on' : ''; tr.querySelector('button').setAttribute('aria-pressed', k === i); });
    bars();
    oneDay();
  }

  // One bar for each outage, from its start to its end
  function bars() {
    var box = $('o-chart'), w = box.clientWidth, days = season && season.days;
    if (!w || !days) return;
    box.className = 'chart';
    box.textContent = '';
    var h = 290, m = { l: 48, r: 6, t: 30, b: 30 }, n = days.length, slot = (w - m.l - m.r) / n, base = time.minutes(days[season.best].worst), lo = Infinity, hi = -Infinity, step = 240, v;
    function at(ms) { return base + wrap(time.minutes(ms) - base + 720, 1440) - 720; }        // also right for outages around midnight
    days.forEach(function (d) { lo = Math.min(lo, at(d.start)); hi = Math.max(hi, at(d.end)); });
    v = Math.max(1, (hi - lo) * 0.12); lo -= v; hi += v;
    [120, 60, 30, 20, 10, 5, 2, 1].forEach(function (q) { if ((hi - lo) / q <= 6) step = q; });
    var svg = make('svg', { width: w, height: h, viewBox: '0 0 ' + w + ' ' + h, style: 'height:' + h + 'px', role: 'img' }, box);
    function Y(q) { return m.t + (hi - q) / (hi - lo) * (h - m.t - m.b); }
    make('text', { x: 0, y: 14, 'font-size': 14, fill: SOFT }, svg, time.name === 'UTC' ? 'UTC' : 'Your time');
    for (v = Math.ceil(lo / step) * step; v <= hi; v += step) {
      make('line', { x1: m.l, x2: w - m.r, y1: Y(v), y2: Y(v), stroke: GRID }, svg);
      make('text', { x: m.l - 8, y: Y(v) + 5, 'text-anchor': 'end', 'font-size': 14, fill: SOFT }, svg,
        String(Math.floor(wrap(v, 1440) / 60)).padStart(2, '0') + ':' + String(wrap(v, 60)).padStart(2, '0'));
    }
    var every = Math.ceil(52 / slot), wide = Math.max(2, Math.min(34, slot * 0.6));
    days.forEach(function (d, i) {
      var x = m.l + slot * (i + 0.5), a = Y(at(d.end)), b = Y(at(d.start));
      [[PAPER, 1], [GOLD, i === picked ? 1 : 0.45]].forEach(function (c) {      // the first one hides the grid
        make('rect', { x: (x - wide / 2).toFixed(1), y: a.toFixed(1), width: wide.toFixed(1), height: Math.max(3, b - a).toFixed(1), rx: Math.min(4, wide / 2), fill: c[0], 'fill-opacity': c[1] }, svg);
      });
      if ((i - season.best) % every === 0) make('text', { x: x, y: h - 8, 'text-anchor': x < 40 + m.l ? 'middle' : x > w - 24 ? 'end' : 'middle', 'font-size': 14, fill: SOFT }, svg, time.short(d.worst));
      if (i === picked) make('text', { x: Math.max(m.l + 22, Math.min(w - 26, x)), y: a - 8, 'text-anchor': 'middle', 'font-size': 14, fill: INK, style: 'fill:' + INK + ';font-weight:600;stroke:' + PAPER + ';stroke-width:5px;paint-order:stroke' }, svg, length(d) + ' min');
    });
    svg.setAttribute('aria-label', 'Outage times by day. The same times are in the table.');
    function nearest(e) { return Math.max(0, Math.min(n - 1, Math.floor((e.clientX - box.getBoundingClientRect().left - m.l) / slot))); }
    var tip = null;
    function clear() { if (tip) tip.remove(); tip = null; }
    svg.addEventListener('click', function (e) { pick(nearest(e)); });
    svg.addEventListener('pointerleave', clear);
    svg.addEventListener('pointermove', function (e) {
      if (e.pointerType !== 'mouse') return;
      var i = nearest(e), d = days[i], x = m.l + slot * (i + 0.5);
      clear();
      tip = html('div', 'tip', box);
      html('b', '', tip, time.day(d.worst));
      html('div', '', tip, time.at(begin(d)) + ' to ' + time.at(finish(d)) + ', ' + length(d) + ' min');
      html('div', '', tip, 'C/N ' + fix(-d.drop, 1) + ' dB');
      tip.style.top = '0px';
      tip.style.left = Math.max(0, x + 14 + tip.offsetWidth > w ? x - 14 - tip.offsetWidth : x + 14) + 'px';
    });
  }

  // C/N through the day that is picked
  function oneDay() {
    var d = season.days[picked], s = sums, p = G.place(s.lat, s.lon), dir = station.look.dir, x = [], cn = [], line = [], i;
    var span = Math.max(3, Math.ceil(Math.max(d.worst - d.start, d.end - d.worst) / MINUTE * 1.7)), deep = 5 * Math.ceil(Math.max(d.drop, s.margin) * 1.06 / 5);
    for (i = -80; i <= 80; i++) {
      x.push(Math.round(span * i / 80 * 100) / 100);
      cn.push(-G.drop(s, G.apart(p, dir, worst(d) + span * i / 80 * MINUTE)));
      line.push(-s.margin);
    }
    put('o-day-title', time.day(d.worst) + ', minute by minute');
    window.AntennaChart($('o-day'), {
      x: x, xLabel: 'Time from ' + time.at(worst(d)) + ' ' + time.name + ' (min)', unit: 'dB', yMin: -deep, yMax: 0, label: 'Change in C/N',
      series: [{ name: 'C/N', y: cn }, { name: 'Your margin', y: line, dash: true }]
    });
  }

  function file(name, type, text) {
    var a = html('a', '', document.body);
    a.href = URL.createObjectURL(new Blob([text], { type: type }));
    a.download = name;
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 20000);
  }
  function named() { return 'sun-outages-' + new Date(season.days[season.best].worst).toISOString().slice(0, 7); }
  $('o-csv').addEventListener('click', function () { file(named() + '.csv', 'text/csv;charset=utf-8', G.table(season.days)); });
  $('o-ics').addEventListener('click', function () {
    file(named() + '.ics', 'text/calendar;charset=utf-8', G.calendar(season.days, 'Sun outage, satellite at ' + side(sums.satLon, 'E', 'W'), function (d) {
      return 'C/N falls by up to ' + d.drop.toFixed(1) + ' dB, at ' + new Date(worst(d)).toISOString().slice(11, 16) + ' UTC. The link margin is ' + sums.margin + ' dB. ' + PAGE;
    }, Date.now()));
  });

  // ---------- G/T ----------

  function noise() {
    var r = numbers({ 's-y': ['a noise step', 0.01, 60, 'dB'], 's-el': ['a dish elevation', 5, 90, 'degrees'], 's-flux': ['a solar flux', 1, 1000000, 'sfu', true] }), s = station;
    if (s) {
      $('s-flux').placeholder = sig(s.sfu, 3);
      put('s-flux-help', 'Leave empty for ' + sig(s.sfu, 3) + (noaa ? ', from NOAA on ' + when(noaa.time) : ', the normal level in December 2026') + '.' + (s.f > 15.4 ? ' Above 15.4 GHz this is an estimate.' : ''));
    }
    if (!show('gt', r.problem || (s ? '' : away()))) return;
    var y = r.v['s-y'], sfu = r.v['s-flux'] || s.sfu, air = G.airLoss(s.f, r.v['s-el']), got = G.gOverT(y, sfu, s.f, s.beam, air), gain = G.gain(s.dish, s.f);
    var due = dB(gain / s.temp), wide = dB(G.beamCorrection(G.sunWidth(s.f), s.beam)), off = got - due;
    var against = fix(due, 1) + ' dB/K that the dish size and noise temperature above should give.';
    put('s-verdict', 'G/T is ' + fix(got, 1) + ' dB/K');
    put('s-more', (Math.abs(off) <= 1.5 ? 'That fits the ' : 'That is ' + fix(Math.abs(off), 1) + ' dB ' + (off < 0 ? 'below' : 'above') + ' the ') + against +
      (y < 1 ? ' A step under 1 dB is too small to measure well.' : '') +
      (wide > 3 ? ' The Sun is much wider than this beam, so ' + fix(wide, 1) + ' dB of the result is a correction. Use a radio star or a satellite beacon instead.' : ''));
    put('s-temp', comma(Math.round(gain / Math.pow(10, got / 10))) + ' K, if the dish is ' + Math.round(G.EFFICIENCY * 100) + '% efficient');
    put('s-expect', fix(G.yFactor(due, sfu, s.f, s.beam, air), 1) + ' dB');
    put('s-wide', fix(wide, 2) + ' dB');
    put('s-air', fix(air, 2) + ' dB');
    sunText();
  }
  function when(ms) { return new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', timeZone: 'UTC' }).format(ms); }
  function sunText() { var v = sunNow(); put('s-sun', v.el < 0 ? 'Below the horizon' : 'Azimuth ' + fix(v.az, 1) + '°, elevation ' + fix(v.el, 1) + '°'); }

  $('s-fetch').addEventListener('click', function () {
    var button = this, stop = new AbortController(), timer = setTimeout(function () { stop.abort(); }, 12000);
    button.disabled = true;
    put('s-note', 'Asking NOAA');
    fetch('https://services.swpc.noaa.gov/json/solar-radio-flux.json', { signal: stop.signal }).then(function (a) {
      if (!a.ok) throw new Error('refused');
      return a.json();
    }).then(function (all) {
      var got = G.readings(all);
      if (!got) throw new Error('empty');
      noaa = got;
      $('s-flux').value = '';
      update();
      put('s-note', 'Reading of ' + when(got.time) + ', ' + new Date(got.time).toISOString().slice(11, 16) + ' UTC');
    }).catch(function () {
      put('s-note', 'NOAA could not be reached. The normal level still works.');
    }).then(function () { clearTimeout(timer); button.disabled = false; });
  });

  // ---------- link budget ----------

  var linked = null;                                                       // the budget on show, for the chart and the two tools below it

  function plan() { link(); carrier(); amplifier(); }

  function link() {
    var way = $('l-way').value, loop = way === 'loop', far = $('l-far'), s = station, auto = s && L.rainRate(s.lat, s.lon);
    far.hidden = loop; $('l-hot').hidden = way === 'in'; $('l-type').hidden = !!$('l-mode').value;
    if (s) {
      $('l-rain').placeholder = Math.round(auto);
      put('l-rain-help', 'Passed 0.01% of the year. Leave empty for ' + Math.round(auto) + ', from the ITU map.');
    }
    var r = numbers({
      'l-lat': ['a latitude', 0, 90, 'degrees'], 'l-lon': ['a longitude', 0, 180, 'degrees'], 'l-dish': ['a dish diameter', 0.1, 100, 'm'], 'l-temp': ['a noise temperature', 10, 10000, 'K'],
      'l-f': ['an uplink frequency', 0.3, 45, 'GHz'], 'l-power': ['a transmit power', 0.001, 20000, 'W'], 'l-control': ['a power control range', 0, 40, 'dB'],
      'l-gt': ['a satellite G/T', -60, 60, 'dB/K'], 'l-eirp': ['a satellite EIRP', -30, 90, 'dBW'], 'l-rate': ['a symbol rate', 0.0001, 5000, 'Msym/s'], 'l-keep': ['a margin', 0, 20, 'dB'],
      'l-need': ['a C/N', -30, 60, 'dB'], 'l-other': ['a value for other losses', 0, 40, 'dB'], 'l-ci': ['a C/I', -10, 90, 'dB'],
      'l-rain': ['a rain rate', 0, 250, 'mm/h', true], 'l-height': ['a station height', 0, 6000, 'm']
    }), v = r.v, here, there, problem = r.problem || away();
    if (!problem) {
      here = L.end(s.lat, s.lon, s.satLon, 0, v['l-height'] / 1000);
      if (v['l-rain'] !== null) here.rate = v['l-rain'];
      there = loop ? here : L.end(v['l-lat'] * $('l-ns').value, v['l-lon'] * $('l-ew').value, s.satLon);
      if (there.el < 0) problem = 'The satellite is below the horizon from the other station.';
    }
    linked = null;
    $('l-views').hidden = !!problem;
    if (!show('link', problem)) return;

    var mode = L.MODES.filter(function (m) { return m[0] === $('l-mode').value; })[0], sent = way === 'in' ? v['l-dish'] : s.dish, heard = way === 'out' ? v['l-dish'] : s.dish;
    var need = (mode ? mode[2] : v['l-need']) + v['l-keep'], power = dB(v['l-power']) + dB(G.gain(sent, v['l-f']));
    var b = L.budget({
      up: way === 'in' ? there : here, down: way === 'out' ? there : here, same: loop, fUp: v['l-f'], fDown: s.f, eirpUp: power, eirpDown: v['l-eirp'], satellite: v['l-gt'],
      gain: dB(G.gain(heard, s.f)), temp: way === 'out' ? v['l-temp'] : s.temp, rate: v['l-rate'], other: v['l-other'], ci: v['l-ci'], control: v['l-control']
    });
    var parts = b.below(need), lost = parts.reduce(function (x, y) { return x + y; }, 0), spare = b.clear - need, most = b.noise.up >= b.noise.down && b.noise.up >= b.noise.other ? 'up' : b.noise.down >= b.noise.other ? 'down' : 'other';
    linked = {
      b: b, need: need, lost: lost, ci: v['l-ci'],
      quiet: -dB(ratio(-b.up.cn) + ratio(-b.down.cn)) + dB(v['l-rate'] * 1e6),                       // C/N0 without the interference, which an analyser cannot show
      gain: dB(G.gain(sent, v['l-f'])), power: v['l-power'], where: way === 'out' ? 'at the other station ' : ''
    };

    var fits = L.best(b.clear - v['l-keep']), source = { up: 'The uplink', down: 'The downlink', other: 'Interference' }[most];
    put('l-verdict', spare < 0 ? 'The link falls short by ' + fix(-spare, 1) + ' dB, even in clear sky.' : lost === Infinity ? 'Works for less than 95% of the year' : 'Works for ' + yearly(lost) + ' of the year');
    put('l-more', (spare < 0 ? 'It reaches a C/N of ' + fix(b.clear, 1) + ' dB and needs ' + fix(need, 1) + ' dB.' + (fits ? ' ' + fits[0] + ' would work.' : '')
      : (lost === Infinity ? 'Rain often takes it down.' : lost >= 0.001 ? 'Rain takes it down for ' + spell(lost) + ' a year' + (parts.length > 1 ? shareOut(parts, way) : '') + '.' : 'Rain takes it down for less than 5 minutes a year.') + ' In clear sky it has ' + fix(spare, 1) + ' dB to spare.') +
      ' ' + source + ' adds the most noise (' + Math.round(b.noise[most] * 100) + '%).' + (Math.min(here.el, there.el) < 5 ? ' At such a low angle, expect more fading than these figures show.' : ''));

    var rows = [
      ['Frequency', sig(b.up.f, 5) + ' GHz', sig(b.down.f, 5) + ' GHz'], ['Elevation', fix(b.up.el, 1) + '°', fix(b.down.el, 1) + '°'],
      ['EIRP', fix(b.up.eirp, 1) + ' dBW', fix(b.down.eirp, 1) + ' dBW'], ['Free-space loss', fix(b.up.path, 1) + ' dB', fix(b.down.path, 1) + ' dB'],
      ['Air and other losses', fix(b.up.air + v['l-other'], 1) + ' dB', fix(b.down.air + v['l-other'], 1) + ' dB'], ['G/T of the receiver', fix(b.up.gt, 1) + ' dB/K', fix(b.down.gt, 1) + ' dB/K'],
      ['C/N0', fix(b.up.n0, 1) + ' dBHz', fix(b.down.n0, 1) + ' dBHz'], ['C/N', fix(b.up.cn, 1) + ' dB', fix(b.down.cn, 1) + ' dB'],
      ['C/N of the whole link', fix(b.clear, 1) + ' dB'], ['C/N needed', fix(need, 1) + ' dB'], ['Flux at the satellite', fix(b.flux, 1) + ' dBW/m²']
    ];
    if (!loop) rows.unshift(['Station', way === 'out' ? 'Yours' : 'The other', way === 'out' ? 'The other' : 'Yours']);
    if (mode) rows.push(['Data rate', speed(mode[1] * v['l-rate'])]);
    rows.push(['Rain rate, 0.01% of the year', Math.round(b.up.rate) + ' mm/h', Math.round(b.down.rate) + ' mm/h']);
    fill($('l-rows'), rows, 3);
    linked.rows = rows;
    linked.other = loop ? '' : 'The other station: ' + side(there.lat, 'N', 'S') + ' ' + side(there.lon, 'E', 'W') + ', ' + v['l-dish'] + ' m dish';

    fill($('l-year'), [1, 0.5, 0.1, 0.05, 0.01].map(function (p) {
      var cn = b.holds(p), m = L.best(cn - v['l-keep']);
      return [String(100 - p) + '%', rain(b.up.rain(p)), rain(b.down.rain(p)), cn < -20 ? 'Lost' : fix(cn, 1), m ? m[0] : 'None'];
    }), 5);
    var room = way !== 'out' && spare >= 0 ? Math.floor(b.slack(need) * 10) / 10 : 0;
    $('l-sun').hidden = room < 0.1;
    $('l-sun').firstChild.textContent = 'The downlink alone can lose ' + fix(room, 1) + ' dB before the link fails.';
    $('l-use').dataset.room = room;
    put('l-copied', '');
    year();
  }

  // One table row for each list. A row with a single value spans the rest.
  function fill(body, rows, width) {
    body.textContent = '';
    rows.forEach(function (r) {
      var tr = html('tr', '', body);
      html('th', '', tr, r[0]).scope = 'row';
      if (r.length > 2) r.slice(1).forEach(function (t) { html('td', '', tr, t); });
      else { var td = html('td', '', tr); td.colSpan = width - 1; html('strong', '', td, r[1]); }
    });
  }
  // The same for a table of names and values
  function pairs(id, rows) {
    $(id).textContent = '';
    rows.forEach(function (r) { var tr = html('tr', '', $(id)); html('th', '', tr, r[0]).scope = 'row'; html('td', '', tr, r[1]); });
  }
  function rain(a) { return a < 0.05 ? '0' : a > 60 ? '60+' : fix(a, 1); }
  // Rounded down, so that it never promises too much
  function yearly(lost) { var n = lost >= 1 ? 10 : lost >= 0.01 ? 100 : 1000; return lost < 0.001 ? '99.999%' : String(Math.floor((100 - lost) * n + 1e-6) / n) + '%'; }
  function spell(p) {
    var h = p / 100 * 8766;
    return h < 0.92 ? 'about ' + Math.max(5, 5 * Math.round(h * 12)) + ' minutes' : h < 47.5 ? 'about ' + count(Math.round(h), 'hour') : 'about ' + Math.round(h / 24) + ' days';
  }
  // Which of the two stations gets the harmful rain. A share, because two rounded times may not add up to the total.
  function shareOut(parts, way) {
    var most = parts[0] >= parts[1] ? 0 : 1, share = Math.round(parts[most] / (parts[0] + parts[1]) * 100);
    return ', ' + (share < 100 ? share + '%' : parts[1 - most] ? 'nearly all' : 'all') + ' of it from rain at ' + (most === (way === 'out' ? 0 : 1) ? 'your station' : 'the other station');
  }
  function speed(m) { return m >= 1000 ? sig(m / 1000, 3) + ' Gbit/s' : m >= 1 ? sig(m, 3) + ' Mbit/s' : sig(m * 1000, 3) + ' kbit/s'; }

  // C/N against the share of the year, on a scale that gives every further nine the same room
  function year() {
    var box = $('l-chart'), w = box.clientWidth, q = linked;
    if (!w || !q) return;
    box.className = 'chart';
    box.textContent = '';
    var keys = html('div', 'legend', box), a = html('span', '', keys), c = html('span', '', keys);
    html('span', 'key', a); a.appendChild(document.createTextNode('C/N'));
    html('span', 'key k2 dash', c); c.appendChild(document.createTextNode('C/N needed'));
    var h = 280, m = { l: 40, r: 8, t: 26, b: 48 }, hi = Math.ceil(Math.max(q.b.clear, q.need) + 1), lo = Math.floor(Math.min(q.need - 8, q.b.clear - 3)), step = hi - lo > 24 ? 10 : hi - lo > 12 ? 5 : 2, wide = Math.log(5 / 0.001), fails = q.lost >= 0.001 && q.lost !== Infinity, v, i, d = '', points = [];
    var svg = make('svg', { width: w, height: h, viewBox: '0 0 ' + w + ' ' + h, style: 'height:' + h + 'px', role: 'img' }, box);
    function X(p) { return m.l + Math.log(5 / p) / wide * (w - m.l - m.r); }
    function Y(cn) { return m.t + (hi - cn) / (hi - lo) * (h - m.t - m.b); }
    make('text', { x: 0, y: 13, 'font-size': 14, fill: SOFT }, svg, 'dB');
    if (fails) {
      make('rect', { x: X(q.lost).toFixed(1), y: m.t, width: (w - m.r - X(q.lost)).toFixed(1), height: h - m.t - m.b, fill: GOLD, 'fill-opacity': 0.13 }, svg);
    }
    for (v = Math.ceil(lo / step) * step; v <= hi; v += step) {
      make('line', { x1: m.l, x2: w - m.r, y1: Y(v), y2: Y(v), stroke: GRID }, svg);
      make('text', { x: m.l - 7, y: Y(v) + 5, 'text-anchor': 'end', 'font-size': 14, fill: SOFT }, svg, minus(v));
    }
    if (fails && w - m.r - X(q.lost) > 74) {                       // in the gap below the first grid line
      v = Y(Math.floor(hi / step) * step);
      make('text', { x: ((X(q.lost) + w - m.r) / 2).toFixed(1), y: (v - m.t > 24 ? m.t : v) + 18, 'text-anchor': 'middle', 'font-size': 14, fill: SOFT }, svg, 'Link down');
    }
    [[5, '95%'], [1, '99%'], [0.1, '99.9%'], [0.01, '99.99%'], [0.001, '99.999%']].forEach(function (t, k) {
      make('line', { x1: X(t[0]), x2: X(t[0]), y1: h - m.b, y2: h - m.b + 5, stroke: SOFT }, svg);
      make('text', { x: X(t[0]), y: h - m.b + 20, 'text-anchor': k === 4 ? 'end' : k ? 'middle' : 'start', 'font-size': 14, fill: SOFT, style: w < 420 ? 'font-size:13px' : '' }, svg, t[1]);
    });
    make('text', { x: (m.l + w - m.r) / 2, y: h - 6, 'text-anchor': 'middle', 'font-size': 14, fill: SOFT }, svg, 'Share of the year');

    // The curve, level by level: for each C/N, how much of the year is worse
    points.push([5, q.b.holds(5)]);
    for (i = 1; i <= 90; i++) { v = q.b.clear - (q.b.clear - lo) * i / 90; var p = q.b.share(v); if (p < 5 && p > 0.001) points.push([p, v]); }
    v = q.b.holds(0.001); if (v >= lo) points.push([0.001, v]);
    points.filter(function (t) { return t[1] >= lo; }).forEach(function (t, k) { d += (k ? 'L' : 'M') + X(t[0]).toFixed(1) + ' ' + Y(t[1]).toFixed(1); });
    make('line', { x1: m.l, x2: w - m.r, y1: Y(q.need), y2: Y(q.need), stroke: GOLD, 'stroke-width': 2, 'stroke-dasharray': '5 5' }, svg);
    if (d) make('path', { d: d, stroke: BLUE, 'stroke-width': 2.5, 'stroke-linejoin': 'round' }, svg);
    if (fails) {
      make('circle', { cx: X(q.lost).toFixed(1), cy: Y(q.need).toFixed(1), r: 5, fill: INK, stroke: PAPER, 'stroke-width': 2 }, svg);
      make('text', { x: X(q.lost) - 9, y: Y(q.need) + 20, 'text-anchor': 'end', 'font-size': 14, fill: INK, style: 'fill:' + INK + ';font-weight:600;stroke:' + PAPER + ';stroke-width:5px;paint-order:stroke' }, svg, yearly(q.lost));
    }
    svg.setAttribute('aria-label', 'C/N against the share of the year. The same figures are in the table.');

    var tip = null, cross = null;
    function clear() { if (tip) { tip.remove(); cross.remove(); } tip = cross = null; }
    function read(e) {
      var x = Math.max(m.l, Math.min(w - m.r, e.clientX - box.getBoundingClientRect().left)), p = 5 * Math.exp(-(x - m.l) / (w - m.l - m.r) * wide), cn = q.b.holds(p);
      clear();
      cross = make('line', { x1: x, x2: x, y1: m.t, y2: h - m.b, stroke: SOFT }, svg);
      tip = html('div', 'tip', box);
      html('b', '', tip, yearly(p) + ' of the year');
      html('div', '', tip, cn < -20 ? 'Link lost' : 'C/N ' + fix(cn, 1) + ' dB');
      html('div', '', tip, 'Rain ' + rain(q.b.up.rain(p)) + ' dB up, ' + rain(q.b.down.rain(p)) + ' dB down');
      tip.style.top = keys.offsetHeight + m.t + 6 + 'px';
      tip.style.left = Math.max(0, x + 12 + tip.offsetWidth > w ? x - 12 - tip.offsetWidth : x + 12) + 'px';
    }
    svg.addEventListener('pointermove', read);
    svg.addEventListener('pointerdown', read);
    svg.addEventListener('pointerleave', clear);
  }

  $('l-use').addEventListener('click', function () {
    $('o-margin').value = this.dataset.room;
    outages(); save();
    location.hash = '';
    location.hash = 'outages';
  });
  // A button that copies what write() returns
  function copies(button, note, write) {
    $(button).addEventListener('click', function () {
      function done() { put(note, 'Copied'); }
      function failed() { put(note, 'Copying is blocked in this browser.'); }
      if (navigator.clipboard) navigator.clipboard.writeText(write()).then(done, failed); else failed();
    });
  }
  function lines(rows) { return rows.map(function (r) { return r[0] + ': ' + (r.length > 2 ? r[1] + ' up, ' + r[2] + ' down' : r[1]); }); }
  copies('l-copy', 'l-copied', function () {
    return ['Satellite link budget, ' + $('l-setup').firstChild.textContent.replace(/^Worked out for /, '').replace(/\. $/, ''), linked.other, $('l-verdict').textContent, ''].filter(function (t, i) { return t || i === 3; })
      .concat(lines(linked.rows), '', PAGE).join('\n');
  });

  // ---------- C/N from a spectrum analyser ----------

  var reading = null;                                                      // the reading on show, for the drawing

  function carrier() {
    var bare = $('c-kind').value === 'tone', how = bare ? $('c-how').value : 'rms', unit = how === 'density' ? 'dBm/Hz' : 'dBm';
    var mode = L.MODES.filter(function (m) { return m[0] === $('l-mode').value; })[0], usual = typed('l-rate'), s = station;
    [].forEach.call(document.querySelectorAll('#carrier-form .tone, #carrier-form .hump'), function (f) { f.hidden = f.classList.contains('tone') !== bare; });
    put('c-floor-name', how === 'density' ? 'Noise (dBm/Hz)' : 'Noise beside it (dBm)');
    put('c-own-name', 'Noise with the cable off (' + unit + ')');
    if (!(usual >= 0.0001 && usual <= 5000)) usual = null;
    $('c-rate').placeholder = usual ? sig(usual, 5) : '';
    put('c-rate-help', usual ? 'Leave empty for ' + sig(usual, 5) + ', from the link budget.' : 'The link budget has none.');
    put('c-modem-help', mode ? tie('If it shows Eb/N0, add ' + fix(dB(mode[1]), 1) + ' dB.') : 'The same as Es/N0.');

    var r = numbers({
      'c-top': ['a level', -200, 60, 'dBm'], 'c-floor': ['a noise level', -230, 60, unit], 'c-rbw': ['a resolution bandwidth', 0.001, 100000, 'kHz'], 'c-own': ['a noise level', -250, 60, unit, true],
      'c-rate': ['a symbol rate', 0.0001, 5000, 'Msym/s', !!usual], 'c-modem': ['a C/N', -30, 60, 'dB', true], 'c-eirp': ['a beacon EIRP', -60, 90, 'dBW', true]
    }), v = r.v, problem = r.problem, own = v['c-own'], q = null;
    if (!problem && own !== null && own >= v['c-floor']) problem = 'With the cable off, the noise has to be lower than beside the carrier.';
    if (!problem) {
      q = bare ? C.tone(v['c-top'], v['c-floor'], own, v['c-rbw'], how) : C.hump(v['c-top'], v['c-floor'], own);
      if (!isFinite(q.carrier) || (bare && q.above <= 0)) problem = bare ? 'The carrier has to stand above the noise in the filter. Check the resolution bandwidth and the units.' : 'The top of the carrier has to be above the noise.';
    }
    reading = null;
    if (!show('carrier', problem)) return;
    var rate = v['c-rate'] || usual, hz = dB(rate * 1e6), rows, say = [];
    if (bare) {
      var under = q.cn0 - hz, wide = dB(v['c-rbw'] * 1000 * C.FILTER);
      put('c-verdict', 'C/N0 is ' + fix(q.cn0, 1) + ' dBHz');
      say.push('A carrier of ' + sig(rate, 5) + ' Msym/s with the same power would have a C/N of ' + fix(under, 1) + ' dB.');
      if (q.above < 10) say.push('This one stands only ' + fix(q.above, 1) + ' dB above the noise. A narrower filter gives a steadier reading.');
      rows = [['C/N0', fix(q.cn0, 1) + ' dBHz'], ['C/N at ' + sig(rate, 5) + ' Msym/s', fix(under, 1) + ' dB'], ['Carrier', fix(q.carrier, 1) + ' dBm'], ['Noise density', fix(q.density, 1) + ' dBm/Hz']];
      if (v['c-eirp'] !== null && s && s.look.el >= 0) {
        var got = C.gOverT(q.cn0, v['c-eirp'], G.pathLoss(s.look.km, s.f) + G.airLoss(s.f, Math.max(5, s.look.el))), due = dB(G.gain(s.dish, s.f) / s.temp);
        say.push('That makes your G/T ' + fix(got, 1) + ' dB/K. The dish size and noise temperature above should give ' + fix(due, 1) + '.');
        rows.push(['G/T from the beacon', fix(got, 1) + ' dB/K'], ['G/T to expect', fix(due, 1) + ' dB/K']);
      }
      reading = { bare: true, top: v['c-top'], floor: v['c-floor'] + (how === 'density' ? wide : 0), own: own === null ? null : own + (how === 'density' ? wide : 0), carrier: q.carrier, label: fix(q.above, 1) + ' dB', width: sig(v['c-rbw'], 4) + ' kHz filter' };
    } else {
      var need = mode ? mode[2] : typed('l-need'), hope = linked ? linked.quiet - hz : null, off, hidden;
      put('c-verdict', 'C/N is ' + fix(q.cn, 1) + ' dB');
      rows = [['C/N', fix(q.cn, 1) + ' dB'], ['C/N0', fix(q.cn + hz, 1) + ' dBHz']];
      if (mode) rows.push(['Eb/N0', fix(q.cn - dB(mode[1]), 1) + ' dB']);
      if (need >= -30 && need <= 60) {
        off = gap(q.cn, need);
        say.push((mode ? mode[0] : 'Your mode') + ' needs ' + fix(need, 1) + ' dB, ' + (off < 0 ? fix(-off, 1) + ' dB more than this.' : 'so there is ' + fix(off, 1) + ' dB to spare.'));
        rows.push(['C/N needed', fix(need, 1) + ' dB' + (mode ? ', for ' + mode[0] : '')]);
      }
      if (hope !== null) {
        off = gap(q.cn, hope);
        say.push('The link budget expects ' + fix(hope, 1) + ' dB ' + linked.where + 'in clear sky' + (Math.abs(off) <= 1 ? ', so this fits.' : off < 0 ? ', ' + fix(-off, 1) + ' dB more. Check for rain, the pointing, the polarisation and the uplink power.' : ', ' + fix(off, 1) + ' dB less. Check its numbers and the uplink power.'));
        rows.push(['C/N to expect', fix(hope, 1) + ' dB, without interference']);
      }
      if (v['c-modem'] !== null) {
        off = gap(q.cn, v['c-modem']);
        if (off > 0.5) {
          hidden = -dB(ratio(-v['c-modem']) - ratio(-q.cn));
          say.push('The modem reads ' + fix(off, 1) + ' dB less. Interference under the carrier with a C/I of ' + fix(hidden, 1) + ' dB would explain that.' + (linked && hidden < linked.ci - 1.5 ? ' The link budget counts on ' + sig(linked.ci, 3) + ' dB.' : ''));
          rows.push(['Hidden interference, C/I', fix(hidden, 1) + ' dB']);
        } else say.push(off < -0.5 ? 'The modem reads ' + fix(-off, 1) + ' dB more, so check where you took the noise.' : 'The modem agrees.');
      }
      if (own !== null) say.push('The analyser added ' + fix(v['c-floor'] - q.noise, 1) + ' dB of noise of its own. That is taken out.');
      if (q.swing > 1.5) say.push('This close to the noise, an error of 0.5 dB in a reading moves C/N by ' + fix(q.swing / 2, 1) + ' dB.');
      reading = { bare: false, top: v['c-top'], floor: v['c-floor'], own: own, carrier: q.carrier, noise: q.noise, label: 'C/N ' + fix(q.cn, 1) + ' dB', width: band(rate) + ', one symbol rate' };
    }
    reading.rows = rows;
    reading.note = (bare ? 'Peak ' : 'Top ') + fix(v['c-top'], 1) + ' dBm, noise ' + fix(v['c-floor'], 1) + ' ' + unit + (own === null ? '' : ', cable off ' + fix(own, 1) + ' ' + unit) + (bare ? ', resolution bandwidth ' + sig(v['c-rbw'], 4) + ' kHz' : ', ' + sig(rate, 5) + ' Msym/s');
    put('c-more', tie(say.join(' ')));
    pairs('c-rows', rows);
    put('c-copied', '');
    screen();
  }
  // A noise marker shows dBm/Hz. Changing to it or back turns the noise levels into the other unit.
  function perHertz() { return $('c-kind').value === 'tone' && $('c-how').value === 'density'; }
  var density = perHertz();
  ['c-kind', 'c-how'].forEach(function (id) {
    $(id).addEventListener('input', function () {
      var now = perHertz(), width = dB(typed('c-rbw') * 1000 * C.FILTER);
      if (now !== density && isFinite(width)) ['c-floor', 'c-own'].forEach(function (f) { var v = typed(f); if (isFinite(v)) $(f).value = (v + (now ? -width : width)).toFixed(1); });
      density = now;
    });
  });
  function band(msym) { return msym >= 1 ? sig(msym, 4) + ' MHz' : sig(msym * 1000, 4) + ' kHz'; }

  copies('c-copy', 'c-copied', function () {
    return ['Carrier reading, ' + new Date().toISOString().slice(0, 16).replace('T', ' ') + ' UTC', reading.note, ''].concat(lines(reading.rows), '', PAGE).join('\n');
  });

  // An empty drawing in its box, with a legend on top. Its height is given here and never measured.
  function blank(box, h, keys) {
    box.className = 'chart';
    box.textContent = '';
    var top = html('div', 'legend', box);
    keys.forEach(function (k) { var a = html('span', '', top); html('span', 'key' + k[0], a); a.appendChild(document.createTextNode(k[1])); });
    return make('svg', { width: box.clientWidth, height: h, viewBox: '0 0 ' + box.clientWidth + ' ' + h, style: 'height:' + h + 'px', role: 'img' }, box);
  }
  function label(svg, x, y, text, more) {
    var a = { x: x, y: y, 'font-size': 14, fill: INK, style: 'fill:' + INK + ';font-weight:600;stroke:' + PAPER + ';stroke-width:5px;paint-order:stroke' };
    for (var k in more) a[k] = more[k];
    return make('text', a, svg, text);
  }

  // The screen as it should look with these readings
  function screen() {
    var box = $('c-screen'), w = box.clientWidth, q = reading, i, x, v, d = '', e = '';
    if (!w || !q) return;
    var h = 270, m = { l: 44, r: 6, t: 20, b: 44 }, noise = q.bare ? q.floor : q.noise, span = q.bare ? Math.max(3, Math.sqrt((q.top - q.floor + 10) / 12.04) + 0.9) : 1.2, low = q.own === null ? q.floor : Math.max(q.own, q.floor - 25);
    var hi = Math.ceil((q.top + 4) / 5) * 5, lo = Math.floor((Math.min(noise, low, Math.max(q.carrier, q.top - 20)) - 4) / 5) * 5, step = hi - lo > 60 ? 20 : hi - lo > 25 ? 10 : 5;
    var svg = blank(box, h, [['', 'On the screen'], [' k2 dash', 'Without the noise']]);
    function X(f) { return m.l + (f + span) / (2 * span) * (w - m.l - m.r); }
    function Y(p) { return m.t + (hi - Math.max(lo, p)) / (hi - lo) * (h - m.t - m.b); }
    function shape(f) {                                                    // power through the filter, or the spectrum of a carrier with a roll-off of 0.2
      f = Math.abs(f);
      return q.bare ? Math.pow(2, -4 * f * f) : f <= 0.4 ? 1 : f >= 0.6 ? 0 : 0.5 * (1 + Math.cos(Math.PI * (f - 0.4) / 0.2));
    }
    make('text', { x: 0, y: 12, 'font-size': 14, fill: SOFT }, svg, 'dBm');
    for (v = Math.ceil(lo / step) * step; v <= hi; v += step) {
      make('line', { x1: m.l, x2: w - m.r, y1: Y(v), y2: Y(v), stroke: GRID }, svg);
      if (Y(v) > 24) make('text', { x: m.l - 7, y: Y(v) + 5, 'text-anchor': 'end', 'font-size': 14, fill: SOFT }, svg, minus(v));
    }
    make('line', { x1: m.l, x2: w - m.r, y1: Y(noise), y2: Y(noise), stroke: SOFT, 'stroke-dasharray': '2 5' }, svg);
    for (i = 0; i <= 240; i++) {
      x = -span + 2 * span * i / 240;
      d += (i ? 'L' : 'M') + X(x).toFixed(1) + ' ' + Y(dB(ratio(q.floor) + (ratio(q.top) - ratio(q.floor)) * shape(x))).toFixed(1);
      v = shape(x) > 0 ? q.carrier + dB(shape(x)) : -Infinity;
      if (v > lo) e += (e ? 'L' : 'M') + X(x).toFixed(1) + ' ' + Y(v).toFixed(1);
    }
    if (e) make('path', { d: e, stroke: GOLD, 'stroke-width': 2, 'stroke-dasharray': '5 5' }, svg);
    make('path', { d: d, stroke: BLUE, 'stroke-width': 2.5, 'stroke-linejoin': 'round' }, svg);
    if (q.own !== null && q.own > lo) {
      make('line', { x1: m.l, x2: w - m.r, y1: Y(q.own), y2: Y(q.own), stroke: SOFT, 'stroke-width': 1.5 }, svg);
      if (Y(q.own) - Y(q.floor) > 20) label(svg, w - m.r, Y(q.own) - 5, 'Cable off', { 'text-anchor': 'end', style: 'fill:' + SOFT + ';stroke:' + PAPER + ';stroke-width:5px;paint-order:stroke' });
    }
    // How far the carrier stands above the noise
    var from = Y(noise), to = Y(q.carrier), at = X(q.bare ? 0 : -0.4), side = X(Math.sqrt(Math.max(0, q.carrier - noise) / 2 / 12.04)) - at, beside = !q.bare || side > 66 ? at + 9 : Math.min(at + side + 18, w - 56);
    if (from - to > 30) {
      make('path', { d: 'M' + at + ' ' + from.toFixed(1) + 'V' + to.toFixed(1) + 'M' + (at - 5) + ' ' + (to + 7).toFixed(1) + 'L' + at + ' ' + to.toFixed(1) + 'L' + (at + 5) + ' ' + (to + 7).toFixed(1) + 'M' + (at - 5) + ' ' + (from - 7).toFixed(1) + 'L' + at + ' ' + from.toFixed(1) + 'L' + (at + 5) + ' ' + (from - 7).toFixed(1), stroke: INK, 'stroke-width': 1.5 }, svg);
      label(svg, beside, (from + to) / 2 + 5, q.label);
    }
    // Where the markers go
    [[q.bare ? 0 : 0.25, q.top, q.bare ? 'Peak' : 'Top'], [q.bare ? 0.6 - span : -0.95, q.floor, 'Noise']].forEach(function (t) {
      make('circle', { cx: X(t[0]).toFixed(1), cy: Y(t[1]).toFixed(1), r: 5, fill: INK, stroke: PAPER, 'stroke-width': 2 }, svg);
      make('text', { x: X(t[0]).toFixed(1), y: (Y(t[1]) - 10).toFixed(1), 'text-anchor': 'middle', 'font-size': 14, fill: SOFT }, svg, t[2]);
    });
    make('path', { d: 'M' + X(-0.5) + ' ' + (h - m.b + 4) + 'v8H' + X(0.5) + 'v-8', stroke: SOFT }, svg);
    make('text', { x: X(0), y: h - 12, 'text-anchor': 'middle', 'font-size': 14, fill: SOFT }, svg, q.width);
    svg.setAttribute('aria-label', 'Sketch of the analyser screen. The carrier stands ' + q.label.replace('C/N ', '') + ' above the noise.');
  }

  // ---------- carriers that share an amplifier ----------

  var shared = null;                                                       // the amplifier on show, for the drawing

  function watts(p) {
    var step = p >= 1000 ? [1e-3, ' kW'] : p >= 1 ? [1, ' W'] : p >= 1e-3 ? [1e3, ' mW'] : p >= 1e-6 ? [1e6, ' \u00b5W'] : [1e9, ' nW'];
    return sig(p * step[0], 3) + step[1];
  }

  function amplifier() {
    var kind = C.AMPLIFIERS.filter(function (a) { return a.id === $('a-type').value; })[0], reserve = typed('l-control');
    if (!(reserve >= 0 && reserve <= 40)) reserve = 0;
    $('a-im').placeholder = minus(-kind.im);
    $('a-at').placeholder = kind.at;
    $('a-control').placeholder = sig(reserve, 3);
    put('a-control-help', 'Leave empty for ' + sig(reserve, 3) + ', the power control in the link budget.');
    var r = numbers({
      'a-rated': ['a power', 0.1, 20000, 'W'], 'a-im': ['an intermodulation level', -90, 90, 'dBc', true], 'a-at': ['a back-off', 0, 25, 'dB', true], 'a-n': ['a number of carriers', 1, 200, ''],
      'a-want': ['a C/IM', 15, 45, 'dB'], 'a-loss': ['a loss', 0, 20, 'dB'], 'a-control': ['a reserve', 0, 40, 'dB', true]
    }), v = r.v, problem = r.problem, im = v['a-im'] === null ? kind.im : Math.abs(v['a-im']), n = Math.round(v['a-n']);
    if (!problem && im < 10) { problem = 'Enter a two-carrier test of 10 dBc or more below the carriers.'; $('a-im').setAttribute('aria-invalid', true); }
    shared = null;
    $('a-views').hidden = !!problem;
    if (!show('amplifier', problem)) return;

    var set = { rated: v['a-rated'], n: n, want: v['a-want'], loss: v['a-loss'], control: v['a-control'] === null ? reserve : v['a-control'], im: im, at: v['a-at'] === null ? kind.at : v['a-at'] };
    var o = C.share(set), say = [], over, back, cost;
    shared = o; o.n = n;
    put('a-verdict', (n > 1 ? 'Each carrier' : 'The carrier') + ' can have ' + watts(o.dish) + ' at the dish');
    say.push('Back the amplifier off by ' + fix(o.back, 1) + ' dB' + (n > 1 ? ', to ' + watts(o.total) + ' for all ' + n + ' carriers together.' : ', to ' + watts(o.total) + '.') + (set.control > 0 ? ' That keeps ' + sig(set.control, 3) + ' dB in hand for rain.' : ''));
    if (n === 1) say.push('A single carrier mixes with itself, and its spectrum spreads at the edges.');
    if (linked) {
      over = gap(dB(o.dish), dB(linked.power));
      if (over >= 0) say.push('The link budget asks for ' + watts(linked.power) + ', so it ' + (over < 0.1 ? 'just fits.' : 'fits with ' + fix(over, 1) + ' dB to spare.'));
      else {
        back = o.back - set.control + over;
        say.push('The link budget asks for ' + watts(linked.power) + ', ' + fix(-over, 1) + ' dB more. ' + (back < 0.5 ? 'This amplifier cannot give that.' : 'That would leave a C/IM of ' + fix(C.ratioAt(back, n, set), 1) + ' dB' + (set.control > 0 ? ' in rain.' : '.')));
      }
      cost = linked.b.clear + dB(ratio(-linked.b.clear) + ratio(-o.im));
    }
    var rows = [
      ['Total back-off', fix(o.back, 1) + ' dB'], ['Total power', watts(o.total) + ', ' + fix(dB(o.total), 1) + ' dBW'],
      [n > 1 ? 'Each, at the amplifier' : 'At the amplifier', watts(o.each) + ', ' + fix(dB(o.each) + 30, 1) + ' dBm'], [n > 1 ? 'Each, at the dish' : 'At the dish', watts(o.dish) + ', ' + fix(dB(o.dish) + 30, 1) + ' dBm']
    ];
    if (linked) rows.push([n > 1 ? 'EIRP of each' : 'EIRP', fix(dB(o.dish) + linked.gain, 1) + ' dBW']);
    rows.push([n > 1 ? 'C/IM, worst carrier' : 'C/IM', fix(o.im, 1) + ' dB' + (set.control > 0 ? ', ' + fix(o.rain, 1) + ' dB in rain' : '')]);
    if (linked) rows.push(['Cost to the link budget', (cost < 0.05 ? 'Less than 0.1' : fix(cost, 1)) + ' dB of C/N']);
    o.rows = rows;
    o.note = $('a-type').options[$('a-type').selectedIndex].text + ', ' + watts(set.rated) + ' saturated, two-carrier test ' + minus(-im) + ' dBc at ' + sig(set.at, 3) + ' dB back-off, ' + count(n, 'carrier') + ', ' + sig(set.loss, 3) + ' dB loss to the dish';
    put('a-more', tie(say.join(' ')));
    pairs('a-rows', rows);
    put('a-use', 'Use ' + watts(o.dish) + ' in the link budget');
    $('a-use').dataset.power = sig(o.dish, 3);
    put('a-copied', '');

    var body = $('a-table'), sizes = [1, 2, 4, 8, 16, 32];
    if (sizes.indexOf(n) < 0) sizes.push(n);
    body.textContent = '';
    sizes.sort(function (x, y) { return x - y; }).forEach(function (k) {
      var t = C.share({ rated: set.rated, n: k, want: set.want, loss: set.loss, control: set.control, im: im, at: set.at }), tr = html('tr', '', body), here = k === n ? 'strong' : 'span';
      html(here, '', html('th', '', tr), String(k)).parentNode.scope = 'row';
      [fix(t.back, 1) + ' dB', watts(t.dish), linked ? fix(dB(t.dish) + linked.gain, 1) + ' dBW' : '\u2013'].forEach(function (c) { html(here, '', html('td', '', tr), c); });
    });
    mixing();
  }

  // The spectrum behind the amplifier: equal carriers, and the products of their mixing
  function mixing() {
    var box = $('a-mix'), w = box.clientWidth, o = shared, i, x, v, d;
    if (!w || !o) return;
    var h = 270, m = { l: 40, r: 6, t: 20, b: 30 }, n = o.n, half = 1.5 * n + 0.8, mid = (n - 1) / 2, mix = C.mix(n), two = o.im + mix.worst;
    var lo = -Math.max(40, Math.min(80, Math.ceil((o.im + 16) / 10) * 10)), hi = 5, step = lo < -60 ? 20 : 10;
    var svg = blank(box, h, [['', n > 1 ? 'Carriers' : 'Carrier'], [' k2', 'Intermodulation']]);
    function X(k) { return m.l + (k - mid + half) / (2 * half) * (w - m.l - m.r); }
    function Y(p) { return m.t + (hi - Math.max(lo, p)) / (hi - lo) * (h - m.t - m.b); }
    make('text', { x: 0, y: 12, 'font-size': 14, fill: SOFT }, svg, 'dB');
    for (v = 0; v >= lo; v -= step) {
      make('line', { x1: m.l, x2: w - m.r, y1: Y(v), y2: Y(v), stroke: GRID }, svg);
      make('text', { x: m.l - 7, y: Y(v) + 5, 'text-anchor': 'end', 'font-size': 14, fill: SOFT }, svg, minus(v));
    }
    d = '';
    for (i = 0; i < n; i++) d += 'M' + X(i - 0.5).toFixed(1) + ' ' + Y(lo).toFixed(1) + 'L' + X(i - 0.38).toFixed(1) + ' ' + Y(0).toFixed(1) + 'H' + X(i + 0.38).toFixed(1) + 'L' + X(i + 0.5).toFixed(1) + ' ' + Y(lo).toFixed(1) + 'Z';
    make('path', { d: d, fill: BLUE, stroke: 'none' }, svg);
    d = '';
    for (i = 0; i <= 260; i++) { x = mid - half + 2 * half * i / 260; d += 'L' + X(x).toFixed(1) + ' ' + Y(mix.at(x) - two).toFixed(1); }
    make('path', { d: 'M' + X(mid - half).toFixed(1) + ' ' + Y(lo).toFixed(1) + d + 'V' + Y(lo).toFixed(1) + 'Z', fill: GOLD, stroke: PAPER, 'stroke-width': 1 }, svg);
    make('line', { x1: m.l, x2: w - m.r, y1: Y(-o.im), y2: Y(-o.im), stroke: INK, 'stroke-dasharray': '5 5' }, svg);
    label(svg, w - m.r, Y(-o.im) - 8, 'C/IM ' + fix(o.im, 1) + ' dB', { 'text-anchor': 'end' });
    make('text', { x: (m.l + w - m.r) / 2, y: h - 8, 'text-anchor': 'middle', 'font-size': 14, fill: SOFT }, svg, 'Frequency');
    svg.setAttribute('aria-label', count(n, 'carrier') + ' side by side, with intermodulation under and beside them. On the worst carrier it is ' + fix(o.im, 1) + ' dB down.');

    var tip = null;
    function clear() { if (tip) tip.remove(); tip = null; }
    function read(e) {
      var px = e.clientX - box.getBoundingClientRect().left, k = Math.round((px - m.l) / (w - m.l - m.r) * 2 * half - half + mid), on = mix.on[k];
      clear();
      if (on === undefined) return;
      tip = html('div', 'tip', box);
      html('b', '', tip, n > 1 ? 'Carrier ' + (k + 1) + ' of ' + n : 'The carrier');
      html('div', '', tip, 'C/IM ' + fix(two - on, 1) + ' dB');
      tip.style.top = svg.previousSibling.offsetHeight + m.t + 6 + 'px';
      tip.style.left = Math.max(0, px + 12 + tip.offsetWidth > w ? px - 12 - tip.offsetWidth : px + 12) + 'px';
    }
    svg.addEventListener('pointermove', read);
    svg.addEventListener('pointerdown', read);
    svg.addEventListener('pointerleave', clear);
  }

  $('a-use').addEventListener('click', function () {
    $('l-power').value = this.dataset.power;
    plan(); save();
    location.hash = '';
    location.hash = 'link';
  });
  copies('a-copy', 'a-copied', function () { return ['Amplifier plan', shared.note, ''].concat(lines(shared.rows), '', PAGE).join('\n'); });

  // ---------- inputs ----------

  // A minus sign means south or west. It moves to the list beside the number.
  [['g-lat', 'g-ns'], ['g-lon', 'g-ew'], ['g-sat', 'g-satew'], ['l-lat', 'l-ns'], ['l-lon', 'l-ew']].forEach(function (p) {
    $(p[0]).addEventListener('input', function () {
      if (/^\s*[-\u2212]\s*[\d.,]/.test(this.value)) { this.value = this.value.replace(/[-\u2212]\s*/, ''); $(p[1]).value = '-1'; }
    });
  });

  $('g-locate').addEventListener('click', function () {
    if (!navigator.geolocation) { put('g-where', 'This browser cannot tell where you are. Type the coordinates instead.'); return; }
    put('g-where', 'Finding your location');
    navigator.geolocation.getCurrentPosition(function (p) {
      function set(id, side, v) { $(id).value = Math.abs(Math.round(v * 1e4) / 1e4); $(side).value = v < 0 ? '-1' : '1'; }
      put('g-where', '');
      set('g-lat', 'g-ns', p.coords.latitude);
      set('g-lon', 'g-ew', p.coords.longitude);
      update();
    }, function (e) {
      put('g-where', e.code === 1 ? 'Location is blocked for this page. Allow it in the browser, or type the coordinates.' : 'Your location could not be found. Type the coordinates instead.');
    }, { timeout: 15000, maximumAge: 600000 });
  });

  [['station', update], ['track', tracking], ['outage', outages], ['gt', noise], ['link', plan], ['carrier', carrier], ['amplifier', amplifier]].forEach(function (f) {
    var form = $(f[0] + '-form');
    form.addEventListener('submit', function (e) { e.preventDefault(); });
    form.addEventListener('input', function (e) {
      if (e.target.id === 'o-season') { season = seasons[e.target.value]; wanted = season.days[season.best].worst; picked = season.best; list(); return; }
      f[1](); save();
    });
  });

  try {
    var here = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (here) $('o-zone').options[1].textContent = 'This device (' + here.replace(/_/g, ' ') + ')';
  } catch (e) { /* the plain name will do */ }

  update();
  // The drawings follow the width of the page. Only a new width needs a new drawing.
  [['o-chart', bars], ['l-chart', year], ['c-screen', screen], ['a-mix', mixing]].forEach(function (c) {
    var seen = 0;
    new ResizeObserver(function () { var w = $(c[0]).clientWidth; if (w && w !== seen) { seen = w; c[1](); } }).observe($(c[0]));
  });
  setInterval(function () { if (station && !document.hidden) { sky(); sunText(); } }, 15000);
})();
