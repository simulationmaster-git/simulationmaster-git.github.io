// Deep-Space.html: the drawing at the top and the chart of bit rate against distance.
// The link budget at the top of the script is the same one that the page shows as a table.
(function (root) {
  'use strict';

  // ---------- formulas ----------

  var LIGHT = 299792.458, K = -228.6;                        // km/s and dBW/K/Hz
  var VOYAGER = { watts: 18, gain: 48, ghz: 8.42, kelvin: 20, efficiency: 0.7, need: 2.5, spare: 3 };

  function dB(x) { return 10 * Math.log(x) / Math.LN10; }
  function pathLoss(km, ghz) { return 2 * dB(4 * Math.PI * km * ghz * 1e9 / LIGHT); }
  function dishGain(metres, ghz, efficiency) { return dB(efficiency * Math.pow(Math.PI * metres * ghz / (LIGHT / 1e6), 2)); }
  // Signal over noise in 1 Hz, in dBHz, for a dish of this size on Earth
  function overNoise(km, metres, s) {
    return dB(s.watts) + s.gain - pathLoss(km, s.ghz) + dishGain(metres, s.ghz, s.efficiency) - K - dB(s.kelvin);
  }
  function bitRate(km, metres, s) { return Math.pow(10, (overNoise(km, metres, s) - s.need - s.spare) / 10); }

  root.DeepSpace = { VOYAGER: VOYAGER, pathLoss: pathLoss, dishGain: dishGain, overNoise: overNoise, bitRate: bitRate };
  if (typeof document === 'undefined') return;

  // ---------- chart ----------

  function rate(v, exact) {
    var n = Math.pow(10, v), unit = n >= 999500 ? 'M' : n >= 999.5 ? 'k' : '';
    if (unit) n /= unit === 'M' ? 1e6 : 1e3;
    var text = String(Number(n.toPrecision(2)));
    return exact ? text + ' ' + unit + 'bit/s' : text + (unit ? ' ' + unit : '');
  }
  var x = [], big = [], small = [];
  for (var i = 0; i <= 180; i++) {
    var d = 0.7 + (26 - 0.7) * i / 180;                      // billions of kilometres
    x.push(Math.round(d * 100) / 100);
    big.push(Math.log(bitRate(d * 1e9, 70, VOYAGER)) / Math.LN10);
    small.push(Math.log(bitRate(d * 1e9, 34, VOYAGER)) / Math.LN10);
  }
  root.AntennaChart(document.getElementById('rate-chart'), {
    x: x, xLabel: 'Distance (billion km)', unit: 'bit/s', yMin: 1, yMax: 6, yText: rate, label: 'Bit rate',
    series: [{ name: 'One 70 m dish', y: big }, { name: 'One 34 m dish', y: small }]
  });

  // ---------- the way home, at the top of the page ----------

  // A signal leaves Voyager and travels to Earth, over and over. The clock shows how long it still needs.
  var NS = 'http://www.w3.org/2000/svg', box = document.getElementById('way'), drawn = 0;
  var TRIP = 14, REST = 1.6, WAVES = 5;                      // seconds on the way, seconds of rest on Earth, wavefronts behind the signal
  var clock = 0, before = 0, paused = false, parts = null;
  // Where the places are on the line, from Earth (0) to Voyager (1), and the seconds to Earth from there
  var STOPS = [[0.2, 1.3], [0.375, 750], [0.55, 2600], [0.725, 14950], [1, 86400]];

  function secondsLeft(t) {
    if (t <= STOPS[0][0]) return STOPS[0][1] * Math.max(0, t) / STOPS[0][0];
    for (var i = 1; i < STOPS.length - 1 && t > STOPS[i][0]; i++) { /* find the two places around it */ }
    var a = STOPS[i - 1], b = STOPS[i], part = Math.min(1, (t - a[0]) / (b[0] - a[0]));
    return a[1] * Math.pow(b[1] / a[1], part);
  }
  function wait(s) {
    if (s >= 36000) return Math.round(s / 3600) + ' h';
    if (s >= 3570) { var m = Math.round(s / 600) * 10; return Math.floor(m / 60) + ' h' + (m % 60 ? ' ' + m % 60 + ' min' : ''); }
    return s >= 59.5 ? Math.round(s / 60) + ' min' : s >= 9.95 ? Math.round(s) + ' s' : s.toFixed(1) + ' s';
  }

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
    var a = { x: 62, y: h - 78 }, b = { x: w - 66, y: 62 };  // the dish on Earth and the spacecraft

    // The ground
    make('path', { d: 'M0 ' + (h - 22) + 'Q' + w * 0.2 + ' ' + (h - 40) + ' ' + w * 0.55 + ' ' + h + 'H0Z', fill: 'var(--blue, #1c3d92)' }, svg);

    // The beam
    var slope = Math.atan2(b.y - a.y, b.x - a.x), nx = -Math.sin(slope), ny = Math.cos(slope);
    make('path', { d: 'M' + b.x + ' ' + b.y + 'L' + (a.x + nx * 27) + ' ' + (a.y + ny * 27) + 'L' + (a.x - nx * 27) + ' ' + (a.y - ny * 27) + 'Z', fill: 'rgb(255 255 255 / 0.1)' }, svg);
    make('line', { x1: a.x, y1: a.y, x2: b.x, y2: b.y, stroke: brass, 'stroke-width': 1.5, 'stroke-dasharray': '2 6' }, svg);

    // Wavefronts, which widen with the beam
    var waves = [];
    for (var i = 0; i < WAVES; i++) waves.push(make('path', { stroke: '#fff', 'stroke-width': 2, 'stroke-linecap': 'round', fill: 'none' }, svg));

    // Places on the way, evenly spaced and not to scale
    [['Moon', '1.3 s'], ['Mars', '3 to 22 min'], ['Jupiter', '33 to 54 min'], ['Neptune', '4 h']].forEach(function (p, i) {
      var t = 0.2 + 0.175 * i, px = a.x + (b.x - a.x) * t, py = a.y + (b.y - a.y) * t;
      make('circle', { cx: px, cy: py, r: 5.5, fill: '#fff', stroke: 'var(--blue-deep, #142d72)', 'stroke-width': 2 }, svg);
      var name = make('text', { x: px + 13, y: py + 15, 'font-size': 15, fill: pale }, svg);
      make('tspan', { fill: '#fff', 'font-weight': 600 }, name, p[0]);
      make('tspan', { dx: 6 }, name, p[1]);
    });

    // The dish on Earth
    var turn = slope * 180 / Math.PI + 90, dish = make('g', {}, svg);
    make('path', { d: 'M' + a.x + ' ' + (a.y + 6) + 'L' + (a.x - 17) + ' ' + (h - 27) + 'M' + a.x + ' ' + (a.y + 6) + 'L' + (a.x + 17) + ' ' + (h - 27), stroke: '#fff', 'stroke-width': 3, 'stroke-linecap': 'round', fill: 'none' }, dish);
    var face = make('g', { transform: 'translate(' + a.x + ' ' + a.y + ') rotate(' + turn.toFixed(1) + ')' }, dish);
    make('path', { d: 'M-30 -6Q0 26 30 -6Z', fill: brass, stroke: 'var(--blue-deep, #142d72)', 'stroke-width': 1.5 }, face);
    make('path', { d: 'M-22 -5L0 -27L22 -5', stroke: '#fff', 'stroke-width': 1.8, fill: 'none' }, face);
    make('circle', { cx: 0, cy: -27, r: 3.5, fill: '#fff' }, face);

    // The spacecraft: a dish, a body and two booms, looking at Earth
    var craft = make('g', { transform: 'translate(' + b.x + ' ' + b.y + ') rotate(' + (turn + 180).toFixed(1) + ')' }, svg);
    make('path', { d: 'M-7 15L-38 34M7 15L34 40', stroke: '#fff', 'stroke-width': 2, fill: 'none' }, craft);
    make('rect', { x: -43, y: 28, width: 10, height: 13, fill: '#fff' }, craft);
    make('circle', { cx: 35, cy: 41, r: 4, fill: '#fff' }, craft);
    make('rect', { x: -10, y: 9, width: 20, height: 10, fill: brass }, craft);
    make('path', { d: 'M-21 -5Q0 18 21 -5Z', fill: '#fff', stroke: 'var(--blue-deep, #142d72)', 'stroke-width': 1.5 }, craft);
    make('path', { d: 'M-14 -4L0 -17L14 -4', stroke: '#fff', 'stroke-width': 1.5, fill: 'none' }, craft);

    var tag = make('text', { x: b.x - 52, y: 32, 'text-anchor': 'end', 'font-size': 15, fill: pale }, svg);
    make('tspan', { fill: '#fff', 'font-weight': 600 }, tag, 'Voyager 1');
    make('tspan', { dx: 6 }, tag, '24 h');
    make('text', { x: a.x + 34, y: h - 12, 'font-size': 15, fill: pale }, svg, 'Earth');

    // What moves: the signal, and the clock in the corner
    var dot = make('circle', { r: 7, fill: brass, stroke: '#fff', 'stroke-width': 2 }, svg);
    var head = make('text', { x: w - 14, y: h - 41, 'text-anchor': 'end', 'font-size': 15, fill: pale }, svg, '');
    var left = make('text', { x: w - 14, y: h - 17, 'text-anchor': 'end', 'font-size': 20, 'font-weight': 600, fill: '#fff' }, svg, '');
    var stop = make('text', { x: 14, y: 26, 'font-size': 15, fill: pale }, svg, 'Paused');
    var long = Math.sqrt((b.x - a.x) * (b.x - a.x) + (b.y - a.y) * (b.y - a.y));
    parts = { a: a, b: b, nx: nx, ny: ny, from: 1 - 18 / long, to: 27 / long, waves: waves, dot: dot, head: head, left: left, stop: stop };
    show();
  }

  function show() {
    var p = parts, now = clock % (TRIP + REST), there = now >= TRIP, t = p.from + (p.to - p.from) * Math.min(1, now / TRIP);
    function at(u, side) { return (p.a.x + (p.b.x - p.a.x) * u + p.nx * side).toFixed(1) + ' ' + (p.a.y + (p.b.y - p.a.y) * u + p.ny * side).toFixed(1); }
    p.dot.setAttribute('transform', 'translate(' + at(t, 0) + ')');
    p.waves.forEach(function (wave, i) {
      var u = t + 0.035 * (i + 1), half = 27 * (1 - u) + 2;  // behind the signal, as wide as the beam is there
      wave.setAttribute('d', 'M' + at(u + 0.012, half) + 'Q' + at(u - 0.012, 0) + ' ' + at(u + 0.012, -half));
      wave.setAttribute('stroke-opacity', there || u > p.from ? 0 : (0.75 * (1 - i / WAVES)).toFixed(2));
    });
    p.head.textContent = there ? 'Signal' : 'Time to Earth';
    p.left.textContent = there ? 'Received' : wait(secondsLeft((t - p.to) / (p.from - p.to)));
    p.stop.style.display = paused ? '' : 'none';
  }

  function step(time) {
    if (paused) { before = 0; return; }
    if (before) clock += Math.min(100, time - before) / 1000;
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
