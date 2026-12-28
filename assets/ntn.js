// 5G-NTN.html: the satellites at the top and the two charts of a satellite pass.
// Orbits are circles and Earth stands still, which is close enough to show how delay and Doppler behave.
// Distances are in km, times in seconds and frequencies in GHz. Angles are in radians and measured at the centre of Earth.
(function (root) {
  'use strict';

  // ---------- formulas ----------

  var EARTH = 6371, MU = 398600.4418, LIGHT = 299792.458, RAD = Math.PI / 180;

  function turnRate(h) { return Math.sqrt(MU / Math.pow(EARTH + h, 3)); }            // of the satellite, in radians per second
  // From a place on the ground to a satellite that is 'angle' away from straight overhead
  function range(h, angle) { return Math.sqrt(EARTH * EARTH + (EARTH + h) * (EARTH + h) - 2 * EARTH * (EARTH + h) * Math.cos(angle)); }
  function elevation(h, angle) { return Math.asin(((EARTH + h) * Math.cos(angle) - EARTH) / range(h, angle)); }
  // How far from overhead the satellite is when it stands this high above the horizon
  function reach(h, up) { return Math.acos(EARTH * Math.cos(up) / (EARTH + h)) - up; }
  // In kHz. Angles below zero mean that the satellite is still coming, which raises the frequency.
  function doppler(h, angle, ghz) {
    return -EARTH * (EARTH + h) * Math.sin(angle) * turnRate(h) / range(h, angle) / LIGHT * ghz * 1e6;
  }
  function roundTrip(first, second) { return 2 * (first + second) / LIGHT * 1000; }  // in ms, over both hops and back

  root.NTN = { turnRate: turnRate, range: range, elevation: elevation, reach: reach, doppler: doppler, roundTrip: roundTrip };
  if (typeof document === 'undefined') return;

  // ---------- charts ----------

  var H = 600, F = 2, edge = reach(H, 10 * RAD), last = edge / turnRate(H) / 60;
  var x = [], shift = [], delay = [];
  for (var i = 0; i <= 160; i++) {
    var t = -last + 2 * last * i / 160, angle = t * 60 * turnRate(H);
    x.push(Math.round(t * 100) / 100);
    shift.push(doppler(H, angle, F));
    delay.push(roundTrip(range(H, angle), range(H, angle)));
  }
  root.AntennaChart(document.getElementById('doppler-chart'), {
    x: x, xLabel: 'Time from the top of the pass (min)', unit: 'kHz', yMin: -50, yMax: 50, series: [{ name: 'Doppler shift', y: shift }]
  });
  root.AntennaChart(document.getElementById('delay-chart'), {
    x: x, xLabel: 'Time from the top of the pass (min)', unit: 'ms', yMin: 0, yMax: 30, series: [{ name: 'Round trip', y: delay }]
  });

  // ---------- satellites over a phone, at the top of the page ----------

  var NS = 'http://www.w3.org/2000/svg', box = document.getElementById('sky');
  var GAP = 24 * RAD, GATE = 4 * RAD, SPEED = 45;            // satellites 24 degrees apart, a gateway 445 km away, 45 times faster than life
  var drawn = 0, clock = 150, before = 0, paused = false, parts = null;

  function make(tag, attrs, parent, text) {
    var e = document.createElementNS(NS, tag);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    if (text !== undefined) e.textContent = text;
    parent.appendChild(e);
    return e;
  }

  function draw() {
    var w = box.clientWidth;
    if (!w || w === drawn) return;                           // only a new width needs a new drawing
    drawn = w;
    // The height and the colours are set here, so that the drawing does not depend on the stylesheet. The height is never measured
    var h = Math.round(Math.max(300, Math.min(400, window.innerWidth * 0.34)));
    box.style.cssText = 'overflow:hidden;cursor:pointer;-webkit-user-select:none;user-select:none;-webkit-tap-highlight-color:transparent;background:var(--blue-deep, #142d72);height:' + h + 'px';
    box.textContent = '';
    var pale = 'var(--on-blue-soft, #d3def8)', brass = 'var(--brass, #ecc66e)';
    var svg = make('svg', { viewBox: '0 0 ' + w + ' ' + h, width: w, height: h, 'aria-hidden': 'true', style: 'display:block' }, box);

    // Earth, the orbit and all distances are to scale. The things on them are not.
    var k = w / 3150, cx = w / 2, ground = Math.round(h * 0.77), cy = ground + EARTH * k;
    function at(angle, height) { var r = (EARTH + height) * k; return [cx + r * Math.sin(angle), cy - r * Math.cos(angle)]; }

    make('circle', { cx: cx, cy: cy, r: (EARTH + H) * k, fill: 'none', stroke: '#fff', 'stroke-opacity': 0.35, 'stroke-dasharray': '2 7' }, svg);
    make('circle', { cx: cx, cy: cy, r: EARTH * k, fill: 'var(--blue, #1c3d92)', stroke: '#fff', 'stroke-opacity': 0.4 }, svg);

    var phone = at(0, 0), gate = at(GATE, 0);
    var up = make('line', { stroke: brass, 'stroke-width': 3, x1: phone[0], y1: phone[1] - 26 }, svg);
    var down = make('line', { stroke: '#fff', 'stroke-width': 1.8, 'stroke-dasharray': '6 5', x1: gate[0], y1: gate[1] - 24 }, svg);

    var p = make('g', { transform: 'translate(' + phone[0] + ' ' + (phone[1] - 28) + ')' }, svg);
    make('rect', { x: -9, y: 0, width: 18, height: 32, rx: 4, fill: brass }, p);
    make('rect', { x: -5.5, y: 4, width: 11, height: 21, fill: 'var(--blue-deep, #142d72)' }, p);
    var g = make('g', { transform: 'translate(' + gate[0] + ' ' + (gate[1] - 26) + ')' }, svg);
    make('path', { d: 'M0 8V28M-11 28H11', stroke: '#fff', 'stroke-width': 2.5, fill: 'none' }, g);
    make('path', { d: 'M-16 -7Q-11 15 14 13Z', fill: '#fff' }, g);
    make('text', { x: phone[0] - 14, y: phone[1] + 26, 'text-anchor': 'end', 'font-size': 15, fill: '#fff' }, svg, 'Phone');
    make('text', { x: gate[0] - 12, y: gate[1] + 26, 'font-size': 15, fill: '#fff' }, svg, 'Gateway');

    var sats = [0, 1, 2].map(function () {
      var s = make('g', {}, svg);
      make('path', { d: 'M-24 0H24', stroke: '#fff', 'stroke-width': 2.5 }, s);
      [-29, 10].forEach(function (px) { make('rect', { x: px, y: -6.5, width: 19, height: 13, fill: 'var(--blue, #1c3d92)', stroke: '#fff', 'stroke-width': 1.6 }, s); });
      return { g: s, body: make('rect', { x: -6.5, y: -9, width: 13, height: 18, rx: 2, fill: '#fff' }, s) };
    });

    // The numbers
    var read = ['Round trip', 'Doppler', 'Elevation'].map(function (name, i) {
      var left = 14 + i * Math.min(w / 3, 170);
      make('text', { x: left, y: 26, 'font-size': 15, fill: pale }, svg, name);
      return make('text', { x: left, y: 49, 'font-size': 20, 'font-weight': 600, fill: '#fff' }, svg, '');
    });
    var tag = make('text', { x: w - 12, y: h - 12, 'text-anchor': 'end', 'font-size': 15, fill: pale }, svg, 'Paused');
    parts = { at: at, up: up, down: down, sats: sats, read: read, tag: tag };
    show();
  }

  function show() {
    var now = clock * turnRate(H) % GAP, best = null;
    parts.sats.forEach(function (s, i) {
      var angle = now + (i - 1.5) * GAP, xy = parts.at(angle, H);
      s.g.setAttribute('transform', 'translate(' + xy[0].toFixed(1) + ' ' + xy[1].toFixed(1) + ') rotate(' + (angle / RAD).toFixed(1) + ')');
      if (!best || Math.abs(angle) < Math.abs(best.angle)) best = { angle: angle, xy: xy, s: s };
    });
    parts.sats.forEach(function (s) { s.body.setAttribute('fill', s === best.s ? 'var(--brass, #ecc66e)' : '#fff'); });
    [parts.up, parts.down].forEach(function (line) { line.setAttribute('x2', best.xy[0].toFixed(1)); line.setAttribute('y2', best.xy[1].toFixed(1)); });
    var f = doppler(H, best.angle, F);
    parts.read[0].textContent = roundTrip(range(H, best.angle), range(H, best.angle - GATE)).toFixed(1) + ' ms';
    parts.read[1].textContent = (f < 0 ? '\u2212' : '+') + Math.abs(f).toFixed(0) + ' kHz';
    parts.read[2].textContent = (elevation(H, best.angle) / RAD).toFixed(0) + '°';
    parts.tag.style.display = paused ? '' : 'none';
  }

  function step(time) {
    if (paused) { before = 0; return; }
    if (before) clock += Math.min(100, time - before) / 1000 * SPEED;
    before = time;
    if (parts) show();
    requestAnimationFrame(step);
  }
  function toggle() {
    paused = !paused;
    box.title = paused ? 'Click to go on' : 'Click to pause';
    if (parts) show();
    if (!paused) requestAnimationFrame(step);
  }

  draw();
  new ResizeObserver(draw).observe(box);
  box.tabIndex = 0;
  box.setAttribute('role', 'button');
  box.title = 'Click to pause';
  box.addEventListener('click', toggle);
  box.addEventListener('keydown', function (e) { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); toggle(); } });
  requestAnimationFrame(step);                               // it moves on every device, also on one that asks for less motion: a click stops it
})(typeof window !== 'undefined' ? window : globalThis);
