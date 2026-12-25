// Runs the tools on Ground-Station.html. The calculations are in groundstation.js, the line chart in charts.js.
(function () {
  'use strict';
  var G = window.GroundStation, NS = 'http://www.w3.org/2000/svg', DAY = 86400000, MINUTE = 60000;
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
  function wrap(v, size) { return ((v % size) + size) % size; }
  function count(n, one) { return n + ' ' + one + (n === 1 ? '' : 's'); }
  function compass(az) { return ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'][Math.round(az / 22.5) % 16]; }
  function side(v, plus, less) { return sig(Math.abs(v), 7) + '° ' + (v < 0 ? less : plus); }          // -58 -> "58° W"

  // Reads the numbers of one tool and marks the wrong ones.
  // fields: { inputId: ['a frequency', min, max, 'GHz', may be empty] }
  function numbers(fields) {
    var v = {}, problem = '';
    for (var id in fields) {
      var f = fields[id], text = $(id).value.replace(/\s/g, '').replace(',', '.').replace('\u2212', '-'), empty = f[4] && !text;
      v[id] = empty ? null : parseFloat(text);
      var bad = !empty && !(v[id] >= f[1] && v[id] <= f[2]);
      $(id).setAttribute('aria-invalid', bad);
      if (bad && !problem) problem = 'Enter ' + f[0] + ' from ' + f[1] + ' to ' + comma(f[2]) + ' ' + f[3] + '.';
    }
    return { v: v, problem: problem };
  }
  function show(name, problem) {
    put(name + '-problem', problem);
    $(name + '-out').hidden = !!problem;
    return !problem;
  }

  // The numbers stay in this browser. Nothing here depends on that working.
  var KEEP = ['g-lat', 'g-ns', 'g-lon', 'g-ew', 'g-sat', 'g-satew', 'g-f', 'g-dish', 'g-temp', 'g-width', 't-tilt', 'o-margin', 'o-zone', 's-y', 's-el'];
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
    var box = $('transit'), drawn = 0, moves = [], paused = false;
    var still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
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
      var from = -side, to = w + side, frames = [];
      if (still || !box.animate) { moving.style.transform = sunAt(mid - beam * 0.8); dot.style.transform = dotAt(mid - beam * 0.8); return; }
      for (i = 0; i <= 120; i++) frames.push({ transform: dotAt(from + (to - from) * i / 120) });
      var at = moves.length ? moves[0].currentTime : 5200, time = { duration: 16000, iterations: Infinity };   // carry on after a resize
      moves.forEach(function (m) { m.cancel(); });
      moves = [moving.animate([{ transform: sunAt(from) }, { transform: sunAt(to) }], time), dot.animate(frames, time)];
      moves.forEach(function (m) { m.currentTime = at; if (paused) m.pause(); });
    }

    draw();
    new ResizeObserver(draw).observe(box);
    if (moves.length) {
      $('transit-controls').hidden = false;
      $('transit-pause').addEventListener('click', function () {
        paused = !paused;
        moves.forEach(function (m) { if (paused) m.pause(); else m.play(); });
        this.textContent = paused ? 'Play' : 'Pause';
      });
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
    tracking(); outages(); noise(); save();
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

  // ---------- inputs ----------

  // A minus sign means south or west. It moves to the list beside the number.
  [['g-lat', 'g-ns'], ['g-lon', 'g-ew'], ['g-sat', 'g-satew']].forEach(function (p) {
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

  [['station', update], ['track', tracking], ['outage', outages], ['gt', noise]].forEach(function (f) {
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
  var seen = 0;
  new ResizeObserver(function () { var w = $('o-chart').clientWidth; if (w && w !== seen) { seen = w; bars(); } }).observe($('o-chart'));
  setInterval(function () { if (station && !document.hidden) { sky(); sunText(); } }, 15000);
})();
