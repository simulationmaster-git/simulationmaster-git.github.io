// Runs Deep-Space-Laser.html: the pulses at the top and the tools. The calculations are in deep-space-math.js.
(function () {
  'use strict';
  var D = window.DeepMath, K = window.DeepKit, $ = K.$, make = K.make, C = K.COLOUR, put = K.put, NB = '\u00a0';

  // ---------- one flash, four bits ----------

  // A real message in 16 slots: every letter is a number of eight bits (ASCII), sent as two flashes of four bits
  var TEXT = 'HELLO EARTH', SWEEP = 0.95, FRAME = 1.35, HOLD = 3.5, MONO = 'ui-monospace, Menlo, Consolas, monospace';
  var FLASHES = [];
  TEXT.split('').forEach(function (c) { var n = c.charCodeAt(0); FLASHES.push(n >> 4, n & 15); });
  function bits(n) { return ('000' + n.toString(2)).slice(-4); }

  K.scene($('pulses'), function (svg, w, h) {
    var wide = (w - 28) / 16, top = Math.round(h * 0.47), tall = Math.round(h * 0.25), slots = [], i, big = Math.min(34, w * 0.071), high = Math.max(47, h * 0.15);
    make('text', { x: 14, y: high, 'font-size': 15, fill: C.pale }, svg, 'Received');
    var text = make('text', { x: 14, y: high + big + 6, 'font-size': big, 'font-weight': 600, fill: C.white, 'letter-spacing': w < 460 ? 1 : 2, style: 'white-space:pre' }, svg, '');
    var code = make('text', { x: w - 14, y: high + big + 4, 'text-anchor': 'end', 'font-size': Math.min(22, w * 0.049), fill: C.pale, 'font-family': MONO }, svg);
    var first = make('tspan', {}, code, ''), second = make('tspan', { dx: 9 }, code, '');
    make('text', { x: w - 14, y: high, 'text-anchor': 'end', 'font-size': 15, fill: C.pale }, svg, 'Bits of this letter');
    for (i = 0; i < 16; i++) {
      slots.push(make('rect', { x: 14 + i * wide + 1.5, y: top, width: wide - 3, height: tall, fill: C.brass, 'fill-opacity': 0, stroke: C.white, 'stroke-opacity': 0.35 }, svg));
      make('text', { x: 14 + (i + 0.5) * wide, y: top + tall + 17, 'text-anchor': 'middle', 'font-size': 12.5, fill: C.pale }, svg, String(i));
    }
    var hand = make('line', { y1: top - 9, y2: top + tall + 3, stroke: C.white, 'stroke-width': 2 }, svg);
    var say = make('text', { x: w / 2, y: h - 13, 'text-anchor': 'middle', 'font-size': 16, 'font-weight': 600, fill: C.white }, svg, '');
    return { w: w, wide: wide, slots: slots, text: text, first: first, second: second, hand: hand, say: say };
  }, function (p, clock) {
    var t = clock % (FLASHES.length * FRAME + HOLD), frame = Math.min(FLASHES.length - 1, Math.floor(t / FRAME)), part = Math.min(1.5, (t - frame * FRAME) / SWEEP);
    var n = FLASHES[frame], hit = (n + 0.5) / 16, got = part >= hit, letter = frame >> 1, low = frame % 2, done = got && low ? letter + 1 : letter;
    p.slots.forEach(function (s, i) { s.setAttribute('fill-opacity', i === n && got ? Math.max(0.3, 1 - (part - hit) * 1.1).toFixed(2) : 0); });
    var x = (14 + Math.min(1, part) * p.wide * 16).toFixed(1);
    p.hand.setAttribute('x1', x); p.hand.setAttribute('x2', x); p.hand.setAttribute('stroke-opacity', part < 1 ? 0.9 : 0);
    p.text.textContent = TEXT.slice(0, done);
    p.first.textContent = low || got ? bits(FLASHES[letter * 2]) : '····'; p.first.setAttribute('fill', low ? C.pale : C.brass);
    p.second.textContent = low && got ? bits(n) : '····'; p.second.setAttribute('fill', low ? C.brass : C.pale);
    p.say.textContent = got ? 'Light in slot ' + n + ': the bits are ' + bits(n) : 'Waiting for the light';
  });

  // ---------- laser against radio ----------

  function rate(v) { return v < 1 ? 'less than 1' + NB + 'bit/s' : K.big(v, 2, 'bit/s'); }
  function wide(km) { return K.many(km, 2) + NB + 'km'; }
  function pick() {
    var name = $('r-place').value;
    if (name) $('r-far').value = String(K.sig(isNaN(name) ? D.seen(name, Date.now()).km / 1e6 : Number(name), 4));
  }
  $('r-place').addEventListener('input', pick);              // before the tool reads the fields, because the list hears it before the form
  $('r-far').addEventListener('input', function () { $('r-place').value = ''; });
  pick();
  K.tool('r', { 'r-far': ['a distance', 0.05, 30000, 'million km'], 'r-watts': ['a laser power', 0.01, 1000, 'W'], 'r-craft': ['a telescope', 1, 200, 'cm'], 'r-ground': ['a telescope', 0.1, 50, 'm'], 'r-losses': ['losses', 0, 60, 'dB'],
    'r-bits': ['a number of bits', 0.01, 10, ''], 'r-rf': ['a transmitter power', 0.1, 10000, 'W'], 'r-dish': ['a dish', 0.1, 30, 'm'], 'r-station': ['a dish', 1, 100, 'm'] }, function (v) {
    var km = v['r-far'] * 1e6, l = D.laser({ watts: v['r-watts'], craft: v['r-craft'] / 100, km: km, metres: v['r-ground'], nm: 1550, losses: v['r-losses'], bits: v['r-bits'] });
    var ka = $('r-band').value === 'Ka', f = D.BANDS[ka ? 'Ka' : 'X'].down, need = 1, eirp = D.dB(v['r-rf']) + D.dish(v['r-dish'], f, 0.6);
    var over = D.radio({ eirp: eirp, km: km, mhz: f, metres: v['r-station'], efficiency: ka ? 0.55 : 0.7, kelvin: ka ? 50 : 30, losses: 3 }), radio = D.ratio(over - need), times = l.bits / radio;
    var beam = D.beam(v['r-dish'], f) * Math.PI / 180, got = D.ratio(eirp - D.pathLoss(km, f) + D.dish(v['r-station'], f, ka ? 0.55 : 0.7) - 3);
    put('r-verdict', times >= 1.05 ? 'The laser carries ' + K.group(K.sig(times, 2)) + ' times as much' : times <= 0.95 ? 'The radio carries ' + K.group(K.sig(1 / times, 2)) + ' times as much' : 'Both carry the same');
    put('r-l-beam', K.big(l.spread, 2, 'rad')); put('r-r-beam', K.big(beam, 2, 'rad'));
    put('r-l-spot', wide(l.spot)); put('r-r-spot', wide(beam * km));
    put('r-l-got', K.big(l.watts * D.ratio(-v['r-losses']), 2, 'W')); put('r-r-got', K.big(got, 2, 'W'));
    put('r-l-photons', K.many(l.counted, 2)); put('r-r-photons', K.many(got / (6.62607015e-34 * f * 1e6), 2));
    put('r-l-rate', rate(l.bits)); put('r-r-rate', rate(radio));
    $('r-note').hidden = Math.max(l.bits, radio) < 1e9;
  });

  // ---------- aim ahead ----------

  K.tool('h', { 'h-speed': ['a speed', 0, 100, 'km/s'], 'h-far': ['a distance', 0.001, 300, 'AU'], 'h-craft': ['a telescope', 1, 200, 'cm'] }, function (v) {
    var angle = 2 * v['h-speed'] / D.LIGHT, spread = D.laser({ watts: 1, craft: v['h-craft'] / 100, km: 1, metres: 1, nm: 1550, losses: 0, bits: 1 }).spread;
    put('h-angle', angle ? K.big(angle, 3, 'rad') : '0'); put('h-beams', K.sig(angle / spread, 2) + ' times the beam');
    put('h-ahead', wide(angle * v['h-far'] * D.AU)); put('h-size', wide(spread * v['h-far'] * D.AU));
  });

  // ---------- clouds ----------

  K.tool('k', { 'k-clear': ['a chance', 1, 99, '%'], 'k-sites': ['a number of stations', 1, 12, ''] }, function (v) {
    var n = Math.round(v['k-sites']), all = 1 - Math.pow(1 - v['k-clear'] / 100, n), days = (1 - all) * 365;
    put('k-any', (all > 0.9995 ? '99.9' : K.sig(all * 100, 3)) + '%'); put('k-lost', days < 1 ? K.sig(days * 24, 2) + NB + 'hours a year' : K.sig(days, 2) + ' days a year');
  });
})();
