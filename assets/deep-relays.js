// Runs Deep-Space-Relays.html: the orbiter at the top, the tools and the table with the Sun. The calculations are in deep-space-math.js.
(function () {
  'use strict';
  var D = window.DeepMath, K = window.DeepKit, $ = K.$, make = K.make, C = K.COLOUR, put = K.put, NB = '\u00a0';

  // ---------- the orbiter carries the mail ----------

  // One turn around Mars. The angle is 0 on the side of Earth and grows against the clock: the rover stands at 90 degrees, and from 155
  // to 205 degrees Mars hides Earth. Six packets go up while the orbiter passes the rover and leave for Earth once it is in view again
  var TURN = 17, FROM = 50, PACKS = 6, HOP = 6, WAY = 40;
  function up(i) { return 66 + i * 8; }
  function down(i) { return 218 + i * 19; }

  K.scene($('mail'), function (svg, w, h) {
    var R = Math.min(w * 0.1, h * 0.115), r = R + Math.max(48, h * 0.145), cx = Math.max(r + 20, w * 0.27), cy = h * 0.4, ex = w - 46, i, k;
    make('circle', { cx: cx, cy: cy, r: r, fill: 'none', stroke: C.faint, 'stroke-dasharray': '4 6' }, svg);
    var link = make('line', { stroke: C.brass, 'stroke-width': 1.5, 'stroke-dasharray': '2 6' }, svg);

    // Mars and its rover
    make('circle', { cx: cx, cy: cy, r: R, fill: C.blue, stroke: C.white, 'stroke-opacity': 0.55, 'stroke-width': 1.5 }, svg);
    make('text', { x: cx, y: cy + 6, 'text-anchor': 'middle', 'font-size': 16, 'font-weight': 600, fill: C.white }, svg, 'Mars');
    var rover = make('g', { transform: 'translate(' + cx + ' ' + (cy - R) + ')' }, svg);
    make('path', { d: 'M4 -10V-19M1 -19H8', stroke: C.white, 'stroke-width': 2, fill: 'none' }, rover);
    make('rect', { x: -10, y: -11, width: 20, height: 7, fill: C.brass }, rover);
    [-8, 0, 8].forEach(function (x) { make('circle', { cx: x, cy: -2, r: 3, fill: C.white }, rover); });

    // The dish on Earth
    make('path', { d: 'M' + ex + ' ' + cy + 'L' + (ex - 13) + ' ' + (cy + 36) + 'M' + ex + ' ' + cy + 'L' + (ex + 13) + ' ' + (cy + 36), stroke: C.white, 'stroke-width': 3, 'stroke-linecap': 'round', fill: 'none' }, svg);
    K.dish(svg, 0.85).setAttribute('transform', 'translate(' + ex + ' ' + cy + ') rotate(180)');
    make('text', { x: ex, y: cy + 57, 'text-anchor': 'middle', 'font-size': 16, 'font-weight': 600, fill: C.white }, svg, 'Earth');

    var packs = [];
    for (i = 0; i < 2 * PACKS; i++) packs.push(make('rect', { x: -4, y: -4, width: 8, height: 8, fill: C.brass, stroke: C.white, 'stroke-width': 1.2 }, svg));
    var orbiter = K.craft(svg, 0.42);

    // How much each of them holds
    var stores = [], wide = (w - 28 - 2 * 18) / 3, cell = wide / PACKS;
    ['Rover', 'Orbiter', 'Earth'].forEach(function (name, n) {
      var x = 14 + n * (wide + 18), cells = [];
      make('text', { x: x, y: h - 63, 'font-size': 15, fill: C.pale }, svg, name);
      for (k = 0; k < PACKS; k++) cells.push(make('rect', { x: x + k * cell + 0.8, y: h - 55, width: cell - 2.6, height: 13, fill: C.brass, stroke: C.white, 'stroke-opacity': 0.45 }, svg));
      stores.push(cells);
    });
    var say = make('text', { x: w / 2, y: h - 14, 'text-anchor': 'middle', 'font-size': 16, 'font-weight': 600, fill: C.white }, svg, '');
    return { cx: cx, cy: cy, R: R, r: r, ex: ex - 24, link: link, packs: packs, orbiter: orbiter, stores: stores, say: say };
  }, function (p, clock) {
    var at = FROM + clock % TURN / TURN * 360, i, held = [PACKS, 0, 0];
    function spot(deg) { var a = deg * Math.PI / 180; return [p.cx + p.r * Math.cos(a), p.cy - p.r * Math.sin(a)]; }
    var o = spot(at), ground = [p.cx + 4, p.cy - p.R - 20];
    p.orbiter.setAttribute('transform', 'translate(' + o[0].toFixed(1) + ' ' + o[1].toFixed(1) + ') rotate(180)');
    p.packs.forEach(function (pack, n) {
      i = n % PACKS;
      var rise = n < PACKS, t = rise ? (at - up(i)) / HOP : (at - down(i)) / WAY, a = rise ? ground : spot(down(i)), b = rise ? o : [p.ex, p.cy];
      pack.setAttribute('opacity', t > 0 && t < 1 ? 1 : 0);
      if (t > 0 && t < 1) pack.setAttribute('transform', 'translate(' + (a[0] + (b[0] - a[0]) * t).toFixed(1) + ' ' + (a[1] + (b[1] - a[1]) * t).toFixed(1) + ')');
      if (rise) { held[0] -= at > up(i); held[1] += at > up(i) + HOP; } else { held[1] -= at > down(i); held[2] += at > down(i) + WAY; }
    });
    for (i = 0; i < PACKS; i++) held[0] += at > 180 + i * 35;       // meanwhile the rover works on
    p.stores.forEach(function (cells, n) { cells.forEach(function (c, k) { c.setAttribute('fill-opacity', k < held[n] ? 1 : 0); }); });
    var rising = at > up(0) - 4 && at < up(PACKS - 1) + HOP, sending = at > down(0) && at < down(PACKS - 1) + WAY, a = rising ? ground : [p.ex, p.cy];
    p.link.setAttribute('stroke-opacity', rising || sending ? 0.9 : 0);
    p.link.setAttribute('x1', a[0].toFixed(1)); p.link.setAttribute('y1', a[1].toFixed(1)); p.link.setAttribute('x2', o[0].toFixed(1)); p.link.setAttribute('y2', o[1].toFixed(1));
    p.say.textContent = at < up(0) - 4 ? 'The orbiter rises over the rover' : rising ? 'The rover sends to the orbiter' : at < 155 ? 'The orbiter keeps the data' : at < 205 ? 'Mars is in the way, so it waits' :
      at < down(PACKS - 1) + WAY ? 'It passes the data on to Earth' : 'Everything has arrived';
  });

  // ---------- what a relay brings ----------

  K.tool('q', { 'q-passes': ['a number of passes', 0.1, 50, ''], 'q-minutes': ['a length', 0.5, 60, 'min'], 'q-rate': ['a bit rate', 0.001, 100, 'Mbit/s'], 'q-down': ['a bit rate', 0.001, 100, 'Mbit/s'],
    'q-alone': ['a bit rate', 0.001, 10000, 'kbit/s'], 'q-hours': ['a time', 0.1, 24, 'h'] }, function (v) {
    var relay = v['q-passes'] * v['q-minutes'] * 60 * v['q-rate'] * 1e6, alone = v['q-hours'] * 3600 * v['q-alone'] * 1e3, days = relay / alone;
    put('q-verdict', days >= 1.05 ? K.many(days, 2) + ' times as much with a relay' : 'The relay brings nothing here');
    put('q-day', K.big(relay, 3, 'bit')); put('q-own', K.big(alone, 3, 'bit')); put('q-long', K.wait(relay / (v['q-down'] * 1e6)));
    put('q-days', days < 1 ? 'less than a day' : days < 700 ? K.sig(days, days < 10 ? 2 : 3) + ' days' : K.sig(days / 365.25, 2) + ' years');
  });

  // ---------- a web page from far away ----------

  K.tool('b', {}, function () {
    var name = $('b-place').value, once = (name === 'Moon' ? 384400 : D.seen(name, Date.now()).km) / D.LIGHT;
    put('b-trip', K.wait(2 * once)); put('b-web', K.wait(6 * once)); put('b-bundle', K.wait(2 * once));
    put('b-note', 2 * once < 120 ? 'Slow, but an ordinary computer could still do it.' : 'It never gets that far. Without an answer, an ordinary computer gives up after two minutes at most.');
  });

  // ---------- the planets and the Sun ----------

  (function () {
    var now = Date.now(), rows = $('sun-rows').rows;
    put('sun-day', K.day(now));
    for (var i = 0; i < rows.length; i++) {
      var name = rows[i].cells[0].textContent, s = D.seen(name, now), b = D.hidden(name, now, 3), days = b ? (b.last - b.first) / 86400000 : 0;
      rows[i].cells[1].textContent = K.wait(s.seconds);
      rows[i].cells[2].textContent = b ? b.now ? 'now' : K.day(b.time) : '';
      rows[i].cells[3].textContent = b ? Math.round(days) + ' days' : '';
    }
  })();
})();
