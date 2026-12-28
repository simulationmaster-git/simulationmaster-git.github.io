// Runs Deep-Space-Reception.html: the waterfall at the top and the tool. The calculations are in deep-space-math.js.
(function () {
  'use strict';
  var D = window.DeepMath, K = window.DeepKit, $ = K.$, make = K.make, C = K.COLOUR, put = K.put, NB = '\u00a0';

  // ---------- a waterfall display ----------

  // Colours from weak to strong. v: power in one bin, as a multiple of the mean noise
  var STOPS = [[14, 28, 78], [28, 61, 146], [74, 118, 214], [236, 198, 110], [255, 255, 255]];
  function shade(v, out, at) {
    var t = Math.max(0, Math.min(3.999, (10 * Math.log10(v + 1e-9) + 7) / 17 * 4)), i = Math.floor(t), f = t - i, a = STOPS[i], b = STOPS[i + 1];
    for (var k = 0; k < 3; k++) out[at + k] = a[k] + (b[k] - a[k]) * f;
    out[at + 3] = 255;
  }
  // One bin of one spectrum: noise that is drawn at random, plus a steady signal that is "ratio" times as strong as the mean noise
  function bin(ratio) {
    var r = Math.sqrt(-Math.log(1 - Math.random())), a = 2 * Math.PI * Math.random(), x = r * Math.cos(a) + Math.sqrt(ratio), y = r * Math.sin(a);
    return x * x + y * y;
  }
  // A canvas whose size on the page is set here, so that it cannot grow with its own content
  function screen(cols, rows, style) {
    var c = document.createElement('canvas');
    c.width = cols; c.height = rows;
    c.style.cssText = style + ';image-rendering:pixelated';
    c.setAttribute('aria-hidden', 'true');
    return c;
  }

  // ---------- at the top of the page ----------

  // A probe in orbit around Mars: its line swings from side to side once per orbit
  K.scene($('fall'), function (svg, w, h, box) {
    var cols = Math.round(w / 4), rows = Math.round(h / 4);
    var c = screen(cols, rows, 'position:absolute;left:0;top:0;width:' + w + 'px;height:' + h + 'px');
    box.insertBefore(c, svg);
    svg.style.position = 'absolute'; svg.style.left = 0; svg.style.top = 0;
    var g = c.getContext('2d'), p = { g: g, image: g.createImageData(cols, rows), cols: cols, rows: rows, line: 0 };
    function label(x, y, text, end) {
      var long = text.length * 7.4 + 14;
      make('rect', { x: end ? x - long : x, y: y - 17, width: long, height: 24, fill: C.deep, 'fill-opacity': 0.9 }, svg);
      make('text', { x: end ? x - 7 : x + 7, y: y, 'text-anchor': end ? 'end' : 'start', 'font-size': 15, fill: C.white }, svg, text);
    }
    label(w - 10, h - 14, 'Frequency \u2192', true);
    label(10, h - 14, 'Time \u2193');
    for (var y = rows - 1; y >= 0; y--) row(p, -y);          // the picture is full from the start
    g.putImageData(p.image, 0, 0);
    return p;
  }, function (p, clock) {
    var goal = Math.floor(clock * 11);
    if (goal <= p.line) return;
    if (goal - p.line > p.rows) p.line = goal - p.rows;      // after a new width: only the lines that will still be seen
    for (; p.line < goal; p.line++) { p.image.data.copyWithin(p.cols * 4, 0, p.cols * 4 * (p.rows - 1)); row(p, p.line + 1, true); }
    p.g.putImageData(p.image, 0, 0);
  });
  function row(p, n, top) {
    var at = p.cols * (0.55 + 0.24 * Math.sin(n / 38)), i0 = Math.floor(at), y = top ? 0 : -n, i;
    for (i = 0; i < p.cols; i++) shade(bin(i === i0 ? 3.2 : i === i0 + 1 ? 1 : 0), p.image.data, (y * p.cols + i) * 4);
  }

  // ---------- channels ----------

  function mhz(v) { return K.group(v.toFixed(6)) + NB + 'MHz'; }
  // Channel 14 is the middle of the band. From one channel to the next it is 110/81 MHz in X-band down. S-band has room up to channel 27
  K.tool('c', { 'c-n': ['a channel', 3, 37, ''] }, function (v) {
    var n = Math.round(v['c-n']), xd = 8415 + (n - 14) * 110 / 81, none = 'outside the band';
    put('c-xd', mhz(xd)); put('c-xu', mhz(xd * 749 / 880)); put('c-sd', n > 27 ? none : mhz(xd * 3 / 11)); put('c-su', n > 27 ? none : mhz(xd * 221 / 880));
  });

  // ---------- Mars from now on ----------

  (function () {
    var now = Date.now(), here = D.seen('Mars', now), time = D.closest('Mars', now), near = D.seen('Mars', time), away = D.hidden('Mars', now, 3);
    var gain = 20 * Math.log(here.km / near.km) / Math.LN10;
    put('m-day', K.day(now)); put('m-far', K.many(here.km, 3) + NB + 'km'); put('m-time', K.day(time)); put('m-near', K.many(near.km, 3) + NB + 'km');
    put('m-gain', K.fix(Math.max(0, gain), 1) + NB + 'dB'); put('m-hidden', (away.now ? 'now' : K.day(away.first)) + ' to ' + K.day(away.last));
  })();

  // ---------- will I see it ----------

  // eirp (dBW), MHz, distance (a name, or millions of kilometres), share of the power in the carrier (%), drift (Hz/s)
  var PROBES = {
    mro: [66.2, 8439.444, 'Mars', 5, 88], voyager: [60.6, 8420.432, 'Voyager 1', 15, 0.5], moon: [7, 2280, 0.3844, 30, 11]
  };
  function pick() {
    var p = PROBES[$('v-probe').value];
    if (!p) return;
    $('v-eirp').value = p[0]; $('v-mhz').value = p[1]; $('v-share').value = p[3]; $('v-drift').value = p[4];
    $('v-far').value = K.sig(typeof p[2] === 'number' ? p[2] : D.seen(p[2], Date.now()).km / 1e6, 4);
  }
  $('v-probe').addEventListener('input', pick);              // before the tool reads the fields, because the list hears it before the form
  ['v-eirp', 'v-mhz', 'v-far', 'v-share', 'v-drift'].forEach(function (id) { $(id).addEventListener('input', function () { $('v-probe').value = ''; }); });
  pick();

  var COLS = 200, ROWS = 100, CLEAR = 25, FAINT = 8, view = screen(COLS, ROWS, 'display:block;width:100%;height:240px');
  $('v-picture').appendChild(view);
  function picture(ratio) {
    var g = view.getContext('2d'), image = g.createImageData(COLS, ROWS);
    for (var y = 0; y < ROWS; y++) for (var x = 0; x < COLS; x++) shade(bin(x === 50 + ROWS - 1 - y ? ratio : 0), image.data, (y * COLS + x) * 4);
    g.putImageData(image, 0, 0);
  }

  K.tool('v', { 'v-eirp': ['a radiated power', -60, 120, 'dBW'], 'v-mhz': ['a frequency', 100, 40000, 'MHz'], 'v-far': ['a distance', 0.0001, 100000, 'million km'], 'v-share': ['a share', 0.01, 100, '%'], 'v-drift': ['a drift', 0.001, 100000, 'Hz/s'],
    'v-dish': ['a dish', 0.1, 100, 'm'], 'v-temp': ['a noise temperature', 10, 5000, 'K'], 'v-loss': ['losses', 0, 40, 'dB'] }, function (v) {
    var s = { eirp: v['v-eirp'] + D.dB(v['v-share'] / 100), km: v['v-far'] * 1e6, mhz: v['v-mhz'], metres: v['v-dish'], efficiency: 0.6, kelvin: v['v-temp'], losses: v['v-loss'] };
    var over = D.radio(s), width = Math.sqrt(v['v-drift']), l = D.line(over, width, ROWS / width);          // one spectrum per row, 100 rows
    var got = D.ratio(s.eirp - D.pathLoss(s.km, s.mhz) + D.dish(s.metres, s.mhz, 0.6) - s.losses), size = s.metres * Math.sqrt(CLEAR / l.sigma);
    put('v-verdict', l.sigma >= CLEAR ? 'You will see it' : l.sigma >= FAINT ? 'A faint line, if you know where to look' : 'Lost in the noise');
    put('v-got', K.big(got, 2, 'W')); put('v-over', K.fix(over, 1) + NB + 'dBHz'); put('v-bin', K.big(width, 2, 'Hz')); put('v-rise', K.fix(l.rise, 1) + NB + 'dB');
    put('v-beam', K.sig(D.beam(s.metres, s.mhz), 2) + '°'); put('v-size', K.sig(size, 2) + NB + 'm');
    picture(l.ratio);
  });
})();
