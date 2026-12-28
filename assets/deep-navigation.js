// Runs Deep-Space-Navigation.html: the turning Earth at the top and the tools. The calculations are in deep-space-math.js.
(function () {
  'use strict';
  var D = window.DeepMath, K = window.DeepKit, $ = K.$, make = K.make, C = K.COLOUR, put = K.put, NB = '\u00a0';

  // ---------- the turning Earth ----------

  var DAY = 11, EDGE = 80;                                   // seconds for one turn, and degrees from the middle of a pass to its ends
  K.scene($('turning'), function (svg, w, h) {
    var R = Math.min(w * 0.17, h * 0.2), cx = Math.max(R + 34, w * 0.2), cy = h * 0.31, px = w - 58, i;

    // The signal: upright wavefronts, all at the same distance from each other
    var waves = [];
    for (i = 0; i < Math.ceil((px - cx) / 26); i++) waves.push(make('line', { y1: cy - R - 12, y2: cy + R + 12, stroke: C.brass, 'stroke-width': 1.5 }, svg));

    // Earth from above the North Pole
    make('circle', { cx: cx, cy: cy, r: R, fill: C.blue, stroke: C.white, 'stroke-opacity': 0.55, 'stroke-width': 1.5 }, svg);
    var globe = make('g', {}, svg);
    for (i = 0; i < 6; i++) make('line', { x1: 0, y1: 0, x2: R * Math.cos(i * Math.PI / 3), y2: R * Math.sin(i * Math.PI / 3), stroke: C.white, 'stroke-opacity': 0.22 }, globe);
    [0.4, 0.72].forEach(function (r) { make('circle', { cx: 0, cy: 0, r: R * r, fill: 'none', stroke: C.white, 'stroke-opacity': 0.22 }, globe); });
    make('circle', { cx: cx, cy: cy, r: 3, fill: C.white }, svg);
    var station = K.dish(svg, 0.62);

    K.craft(svg, 0.95).setAttribute('transform', 'translate(' + px + ' ' + cy + ')');

    // The pitch while the probe is in view. The curve starts to the right of the two labels
    var x0 = 14, x1 = w - 14, y0 = Math.round(h * 0.735), amp = h * 0.085;
    make('rect', { x: 0, y: y0 - amp - 24, width: w, height: 2 * amp + 48, fill: C.veil }, svg);
    make('line', { x1: x0, x2: x1, y1: y0, y2: y0, stroke: C.faint, 'stroke-dasharray': '4 6' }, svg);
    make('text', { x: x0, y: y0 - amp - 4, 'font-size': 15, fill: C.pale }, svg, 'Higher pitch');
    make('text', { x: x0, y: y0 + amp + 14, 'font-size': 15, fill: C.pale }, svg, 'Lower pitch');
    var curve = make('path', { fill: 'none', stroke: C.brass, 'stroke-width': 3, 'stroke-linecap': 'round' }, svg);
    var dot = make('circle', { r: 6.5, fill: C.brass, stroke: C.white, 'stroke-width': 2 }, svg);
    var say = make('text', { x: w / 2, y: h - 10, 'text-anchor': 'middle', 'font-size': 16, 'font-weight': 600, fill: C.white }, svg, '');
    return { cx: cx, cy: cy, R: R, px: px, waves: waves, globe: globe, station: station, y0: y0, amp: amp, from: 112, to: w - 24, curve: curve, dot: dot, say: say };
  }, function (p, clock) {
    var now = clock + DAY * 0.27, turn = now % DAY / DAY * 360 - 180, a = turn * Math.PI / 180, up = Math.abs(turn) <= EDGE;
    var x = function (deg) { return p.from + (p.to - p.from) * (deg + EDGE) / 2 / EDGE; }, y = function (deg) { return p.y0 + p.amp * Math.sin(deg * Math.PI / 180); };
    p.waves.forEach(function (line, i) {
      var from = p.px - 26, long = p.waves.length * 26, at = from - (now * 40 + i * 26) % long;
      line.setAttribute('x1', at.toFixed(1)); line.setAttribute('x2', at.toFixed(1));
      line.setAttribute('stroke-opacity', (at < p.cx ? 0 : 0.18 + 0.5 * Math.min(1, (at - p.cx) / 60) * Math.min(1, (from - at) / 40)).toFixed(2));
    });
    p.globe.setAttribute('transform', 'translate(' + p.cx + ' ' + p.cy + ') rotate(' + (-turn).toFixed(1) + ')');
    p.station.setAttribute('transform', 'translate(' + (p.cx + p.R * Math.cos(a)).toFixed(1) + ' ' + (p.cy - p.R * Math.sin(a)).toFixed(1) + ')');
    p.station.setAttribute('opacity', up ? 1 : 0.35);
    var end = up ? turn : EDGE, d = '', first = now < DAY && turn < -EDGE;
    for (var t = -EDGE; t < end; t += 4) d += (d ? 'L' : 'M') + x(t).toFixed(1) + ' ' + y(t).toFixed(1);
    p.curve.setAttribute('d', first ? '' : (d || 'M' + x(-EDGE) + ' ' + y(-EDGE)) + 'L' + x(end).toFixed(1) + ' ' + y(end).toFixed(1));
    p.curve.setAttribute('stroke-opacity', up ? 1 : 0.45);
    p.dot.setAttribute('opacity', up ? 1 : 0);
    p.dot.setAttribute('transform', 'translate(' + x(turn).toFixed(1) + ' ' + y(turn).toFixed(1) + ')');
    p.say.textContent = !up ? 'The probe is below the horizon' : turn < -8 ? 'The station moves towards the probe' : turn > 8 ? 'The station moves away again' : 'The station faces the probe';
  });

  // ---------- Doppler ----------

  function mhz(v) { return K.group(v.toFixed(6)) + NB + 'MHz'; }
  K.tool('d', { 'd-speed': ['a speed', -100, 100, 'km/s'] }, function (v) {
    var b = D.BANDS[$('d-band').value], ways = Number($('d-ways').value), part = D.stretch(v['d-speed'], ways), shift = b.down * 1e6 * part;
    put('d-base', mhz(b.down)); put('d-heard', mhz(b.down * (1 + part)));
    put('d-shift', shift ? K.big(shift, 6, 'Hz') : '0' + NB + 'Hz');
    put('d-fine', K.big(Math.abs(b.down * 1e6 * D.stretch(3e-8, ways)), 2, 'Hz'));
    put('d-note', ways === 2 ? 'The station sends ' + mhz(b.up) + ' and the probe multiplies it by ' + b.by + '. The shift counts twice, once on each leg.' :
      'The probe sends on its own clock. An error of that clock looks just like a speed.');
  });

  // ---------- distance and time ----------

  var PLACES = { Moon: 384400, Mars: 0, Jupiter: 0, Saturn: 0, Neptune: 0, 'Voyager 1': 0 };
  function pick() {
    var name = $('t-place').value;
    if (!name) return;
    $('t-far').value = String(K.sig((PLACES[name] || D.seen(name, Date.now()).km) / 1e6, 4));
  }
  $('t-place').addEventListener('input', pick);              // before the tool reads the fields, because the list hears it before the form
  $('t-far').addEventListener('input', function () { $('t-place').value = ''; });
  pick();
  K.tool('t', { 't-far': ['a distance', 0.001, 100000, 'million km'] }, function (v) {
    var km = v['t-far'] * 1e6, once = km / D.LIGHT, turned = 2 * once * D.TURN * 180 / Math.PI;
    put('t-au', K.group(K.sig(km / D.AU, 4)) + NB + 'AU'); put('t-once', K.wait(once)); put('t-echo', K.wait(2 * once));
    put('t-turn', turned < 720 ? K.group(K.sig(turned, 3)) + '°' : K.sig(turned / 360, 3) + ' turns');
    put('t-note', turned < 60 ? 'The station that sent the signal can wait for the answer.' : turned < 160 ? 'The station has turned a good part of the way. It can only wait if it sent the signal early in its pass.' :
      'The probe has set by then. Another station listens for the answer, or the same one on a later day.');
  });

  // ---------- a code for the distance ----------

  // The echo counts the way twice, so one chip of the code is worth half its length
  K.tool('g', { 'g-rate': ['a rate', 0.001, 100, 'million chips a second'], 'g-long': ['a length', 1, 1e10, 'chips'] }, function (v) {
    var chip = D.LIGHT * 1000 / (v['g-rate'] * 1e6) / 2, all = chip * v['g-long'];
    put('g-chip', K.big(chip, 3, 'm')); put('g-fine', K.group(K.sig(chip / 100, 2)) + NB + 'm');
    put('g-time', K.big(v['g-long'] / (v['g-rate'] * 1e6), 3, 's')); put('g-far', K.many(all / 1000, 3) + NB + 'km');
  });

  // ---------- two stations ----------

  K.tool('a', { 'a-time': ['a timing error', 0.001, 1000, 'ns'], 'a-far': ['a distance', 0.001, 300, 'AU'] }, function (v) {
    var pair = $('a-pair').value.split('|'), long = D.baseline(pair[0], pair[1]), angle = v['a-time'] * 1e-9 * D.LIGHT / long;
    put('a-long', K.group(Math.round(long)) + NB + 'km'); put('a-angle', K.big(angle, 3, 'rad'));
    put('a-miss', K.big(angle * v['a-far'] * D.AU * 1000, 3, 'm'));
  });

  // ---------- one day at one station ----------

  function own() { $('s-lat-field').hidden = $('s-place').value !== ''; }
  own();
  $('s-place').addEventListener('input', own);
  K.tool('s', { 's-lat': ['a latitude', -89, 89, '°'], 's-dec': ['a declination', -89, 89, '°'] }, function (v) {
    var lat = $('s-place').value ? D.STATIONS[$('s-place').value][0] : v['s-lat'], dec = v['s-dec'], MASK = 10;
    var half = D.half(lat, dec, MASK), top = D.height(lat, dec, 0), most = D.axis(lat) * D.TURN * Math.cos(dec * Math.PI / 180), hz = D.BANDS.X.down * 1e6 / D.LIGHT;
    var slope = Math.abs(D.axis(lat) * D.TURN * Math.sin(dec * Math.PI / 180)), miss = 1e-7 / slope;      // 0.1 mm/s in the size of the swing
    put('s-view', half ? K.wait(2 * half * 3600) : 'Never'); put('s-top', K.fix(top, 0) + '°');
    put('s-most', K.sig(most * 1000, 3) + NB + 'm/s, or ' + K.big(most * hz, 3, 'Hz'));
    put('s-miss', slope < 1e-6 || miss > 0.1 ? 'No answer' : K.big(miss, 2, 'rad')); put('s-far', slope < 1e-6 || miss > 0.1 ? '' : K.big(miss * D.AU * 1000, 2, 'm') + ' at the distance of the Sun');
    $('s-chart-box').hidden = !half; $('s-never').hidden = !!half;
    if (!half) return;
    var x = [], y = [], z = [], n = 120;
    for (var i = 0; i <= n; i++) {
      var t = half * (2 * i / n - 1);
      x.push(Math.round(t * 100) / 100); y.push(-D.swing(lat, dec, t) * hz / 1000);
      z.push(-D.swing(lat, 0, t) * hz / 1000);
    }
    var lim = Math.max(2, Math.ceil(D.axis(lat) * D.TURN * hz / 1000 / 2) * 2);
    window.AntennaChart($('s-chart'), { x: x, xLabel: 'Hours from the highest point', unit: 'kHz', yMin: -lim, yMax: lim, label: 'Doppler shift from the turning Earth', series: [{ name: 'At this declination', y: y }, { name: 'At declination 0', y: z, dash: true }] });
  });
})();
