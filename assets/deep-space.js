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

  var NS = 'http://www.w3.org/2000/svg', box = document.getElementById('way'), drawn = 0;

  function make(tag, attrs, parent, text) {
    var e = document.createElementNS(NS, tag);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    if (text !== undefined) e.textContent = text;
    parent.appendChild(e);
    return e;
  }

  function draw() {
    var w = box.clientWidth, h = box.clientHeight;
    if (!w || w === drawn) return;
    drawn = w;
    box.textContent = '';
    var pale = 'var(--on-blue-soft)', brass = 'var(--brass)';
    var svg = make('svg', { viewBox: '0 0 ' + w + ' ' + h, width: w, height: h, 'aria-hidden': 'true', style: 'display:block' }, box);
    var a = { x: 62, y: h - 78 }, b = { x: w - 66, y: 62 };  // the dish on Earth and the spacecraft

    // The ground
    make('path', { d: 'M0 ' + (h - 22) + 'Q' + w * 0.2 + ' ' + (h - 40) + ' ' + w * 0.55 + ' ' + h + 'H0Z', fill: 'var(--blue)' }, svg);

    // The beam
    var slope = Math.atan2(b.y - a.y, b.x - a.x), nx = -Math.sin(slope), ny = Math.cos(slope);
    make('path', { d: 'M' + b.x + ' ' + b.y + 'L' + (a.x + nx * 27) + ' ' + (a.y + ny * 27) + 'L' + (a.x - nx * 27) + ' ' + (a.y - ny * 27) + 'Z', fill: 'rgb(255 255 255 / 0.1)' }, svg);
    make('line', { x1: a.x, y1: a.y, x2: b.x, y2: b.y, stroke: brass, 'stroke-width': 1.5, 'stroke-dasharray': '2 6' }, svg);

    // Places on the way, evenly spaced and not to scale
    [['Moon', '1.3 s'], ['Mars', '3 to 22 min'], ['Jupiter', '33 to 54 min'], ['Neptune', '4 h']].forEach(function (p, i) {
      var t = 0.2 + 0.175 * i, px = a.x + (b.x - a.x) * t, py = a.y + (b.y - a.y) * t;
      make('circle', { cx: px, cy: py, r: 5.5, fill: '#fff', stroke: 'var(--blue-deep)', 'stroke-width': 2 }, svg);
      var name = make('text', { x: px + 13, y: py + 15, 'font-size': 15, fill: pale }, svg);
      make('tspan', { fill: '#fff', 'font-weight': 600 }, name, p[0]);
      make('tspan', { dx: 6 }, name, p[1]);
    });

    // The dish on Earth
    var turn = slope * 180 / Math.PI + 90, dish = make('g', {}, svg);
    make('path', { d: 'M' + a.x + ' ' + (a.y + 6) + 'L' + (a.x - 17) + ' ' + (h - 27) + 'M' + a.x + ' ' + (a.y + 6) + 'L' + (a.x + 17) + ' ' + (h - 27), stroke: '#fff', 'stroke-width': 3, 'stroke-linecap': 'round', fill: 'none' }, dish);
    var face = make('g', { transform: 'translate(' + a.x + ' ' + a.y + ') rotate(' + turn.toFixed(1) + ')' }, dish);
    make('path', { d: 'M-30 -6Q0 26 30 -6Z', fill: brass, stroke: 'var(--blue-deep)', 'stroke-width': 1.5 }, face);
    make('path', { d: 'M-22 -5L0 -27L22 -5', stroke: '#fff', 'stroke-width': 1.8, fill: 'none' }, face);
    make('circle', { cx: 0, cy: -27, r: 3.5, fill: '#fff' }, face);

    // The spacecraft: a dish, a body and two booms, looking at Earth
    var craft = make('g', { transform: 'translate(' + b.x + ' ' + b.y + ') rotate(' + (turn + 180).toFixed(1) + ')' }, svg);
    make('path', { d: 'M-7 15L-38 34M7 15L34 40', stroke: '#fff', 'stroke-width': 2, fill: 'none' }, craft);
    make('rect', { x: -43, y: 28, width: 10, height: 13, fill: '#fff' }, craft);
    make('circle', { cx: 35, cy: 41, r: 4, fill: '#fff' }, craft);
    make('rect', { x: -10, y: 9, width: 20, height: 10, fill: brass }, craft);
    make('path', { d: 'M-21 -5Q0 18 21 -5Z', fill: '#fff', stroke: 'var(--blue-deep)', 'stroke-width': 1.5 }, craft);
    make('path', { d: 'M-14 -4L0 -17L14 -4', stroke: '#fff', 'stroke-width': 1.5, fill: 'none' }, craft);

    var tag = make('text', { x: b.x - 52, y: 32, 'text-anchor': 'end', 'font-size': 15, fill: pale }, svg);
    make('tspan', { fill: '#fff', 'font-weight': 600 }, tag, 'Voyager 1');
    make('tspan', { dx: 6 }, tag, '24 h');
    make('text', { x: a.x + 34, y: h - 12, 'font-size': 15, fill: pale }, svg, 'Earth');
  }
  draw();
  new ResizeObserver(draw).observe(box);
})(typeof window !== 'undefined' ? window : globalThis);
