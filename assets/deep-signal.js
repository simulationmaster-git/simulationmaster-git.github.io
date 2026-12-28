// Runs Deep-Space-Signal.html: the noise that evens out at the top, and the tools. The calculations are in deep-space-math.js.
(function () {
  'use strict';
  var D = window.DeepMath, K = window.DeepKit, $ = K.$, make = K.make, C = K.COLOUR, put = K.put, NB = '\u00a0';

  // ---------- listening for longer and longer ----------

  // Each point is one hertz of the spectrum. Noise power in one hertz jumps around its mean; the mean of n looks jumps sqrt(n) times
  // less. The carrier adds half of the mean noise to one point. The numbers are drawn at random, nothing is prepared.
  var GROW = 12, HOLD = 3.5, MOST = 1000, CARRIER = 0.5;
  K.scene($('listen'), function (svg, w, h) {
    var n = Math.round(w / 5), y0 = Math.round(h * 0.6), scale = h * 0.15, at = Math.round(n * 0.62);   // the lowest point of the line is 0.75 h
    for (var i = 1; i < 6; i++) make('line', { x1: w * i / 6, x2: w * i / 6, y1: 0, y2: h, stroke: C.white, 'stroke-opacity': 0.08 }, svg);
    make('line', { x1: 0, x2: w, y1: y0, y2: y0, stroke: C.faint, 'stroke-dasharray': '4 6' }, svg);
    make('line', { x1: 14, x2: 38, y1: h - 20, y2: h - 20, stroke: C.pale, 'stroke-dasharray': '4 6' }, svg);
    make('text', { x: 45, y: h - 15, 'font-size': 15, fill: C.pale }, svg, 'Mean noise');
    var line = make('path', { fill: 'none', stroke: C.brass, 'stroke-width': 2, 'stroke-linejoin': 'round' }, svg);
    var mark = make('g', {}, svg), x = at * w / (n - 1);
    make('path', { d: 'M' + x + ' ' + (y0 - scale * CARRIER - 40) + 'v22m-5 -7l5 7l5 -7', stroke: C.white, 'stroke-width': 2, fill: 'none', 'stroke-linecap': 'round' }, mark);
    make('text', { x: x, y: y0 - scale * CARRIER - 50, 'text-anchor': 'middle', 'font-size': 16, 'font-weight': 600, fill: C.white }, mark, 'The carrier');
    make('text', { x: w - 14, y: h - 39, 'text-anchor': 'end', 'font-size': 15, fill: C.pale }, svg, 'Listening time');
    var time = make('text', { x: w - 14, y: h - 15, 'text-anchor': 'end', 'font-size': 20, 'font-weight': 600, fill: C.white }, svg, '');
    return { w: w, n: n, y0: y0, scale: scale, at: at, line: line, mark: mark, time: time, sum: new Float64Array(n), looks: 0, round: -1 };
  }, function (p, clock) {
    var round = Math.floor(clock / (GROW + HOLD)), t = Math.min(1, clock % (GROW + HOLD) / GROW), goal = Math.max(1, Math.round(Math.pow(MOST, t))), i, k;
    if (round !== p.round || goal < p.looks) { p.sum.fill(0); p.looks = 0; p.round = round; }
    if (p.looks === goal && p.d) return;
    for (k = p.looks; k < goal; k++) for (i = 0; i < p.n; i++) p.sum[i] -= Math.log(1 - Math.random()) * (i === p.at ? 1 + CARRIER : 1);
    p.looks = goal;
    var d = '';
    for (i = 0; i < p.n; i++) d += (i ? 'L' : 'M') + (i * p.w / (p.n - 1)).toFixed(1) + ' ' + (p.y0 - Math.min(3.7, p.sum[i] / goal - 1) * p.scale).toFixed(1);
    p.d = d;
    p.line.setAttribute('d', d);
    p.mark.setAttribute('opacity', Math.max(0, Math.min(1, (goal - 60) / 140)).toFixed(2));
    p.time.textContent = goal < 60 ? goal + ' s' : Math.floor(goal / 60) + ' min' + (goal % 60 && goal < 300 ? ' ' + goal % 60 + ' s' : '');
  });

  // ---------- sharing the power ----------

  function per(v) { return v >= 0.9995 && v < 1 ? '99.9%' : K.sig(v * 100, v < 0.1 ? 2 : 3) + '%'; }
  var ANGLES = [], CARRIERS = [], DATAS = [];
  for (var a = 0; a <= 90; a += 1) { ANGLES.push(a); CARRIERS.push(D.split(a).carrier * 100); DATAS.push(D.split(a).data * 100); }
  window.AntennaChart($('p-chart'), { x: ANGLES, xLabel: 'Modulation index (°)', unit: '%', yMin: 0, yMax: 100, label: 'Share of the power', series: [{ name: 'Data', y: DATAS }, { name: 'Carrier', y: CARRIERS }] });
  K.tool('p', { 'p-index': ['a modulation index', 0, 90, '°'] }, function (v) {
    var s = D.split(v['p-index']);
    put('p-carrier', per(s.carrier)); put('p-carrier-db', s.carrier > 1e-9 ? K.fix(D.dB(s.carrier), 1) + NB + 'dB' : 'none');
    put('p-data', per(s.data)); put('p-data-db', s.data > 1e-9 ? K.fix(D.dB(s.data), s.data > 0.8 ? 2 : 1) + NB + 'dB' : 'none');
  });

  // ---------- locking on ----------

  K.tool('l', { 'l-over': ['a signal over noise', -20, 100, 'dBHz'], 'l-index': ['a modulation index', 0, 89.9, '°'], 'l-width': ['a loop bandwidth', 0.01, 1000, 'Hz'], 'l-drift': ['a drift', 0, 10000, 'Hz/s'] }, function (v) {
    var carrier = v['l-over'] + D.dB(D.split(v['l-index']).carrier), l = D.loop(carrier, v['l-width'], v['l-drift']), best = D.bestLoop(carrier, v['l-drift']), good = D.loop(carrier, best, v['l-drift']);
    var noisy = l.snr < 10, late = l.lag > 30, can = good.snr >= 10 && good.lag <= 30;
    put('l-verdict', noisy && late ? 'Too noisy, and too slow' : noisy ? 'Too much noise in the loop' : late ? 'The loop cannot keep up' : 'The loop locks');
    put('l-more', (noisy || late) ? (can ? 'Try ' + K.sig(best, 2) + NB + 'Hz.' : 'No loop of this kind holds it. It takes a bigger dish, more power in the carrier or a better prediction of the drift.') : 'The receiver follows the carrier and can read the data.');
    put('l-carrier', K.fix(carrier, 1) + NB + 'dBHz'); put('l-snr', K.fix(l.snr, 1) + NB + 'dB'); put('l-jitter', l.snr < 0 ? 'no lock' : K.sig(l.jitter, 2) + '°');
    put('l-lag', l.lag > 180 ? 'no lock' : K.sig(l.lag, 2) + '°'); put('l-best', K.sig(best, 2) + NB + 'Hz');
  });

  // ---------- dishes together ----------

  K.tool('w', { 'w-n1': ['a number of dishes', 1, 1000, ''], 'w-d1': ['a diameter', 0.1, 500, 'm'], 'w-n2': ['a number of dishes', 0, 1000, ''], 'w-d2': ['a diameter', 0.1, 500, 'm'] }, function (v) {
    var n1 = Math.round(v['w-n1']), n2 = Math.round(v['w-n2']), all = D.together([[n1, v['w-d1']], [n2, v['w-d2']]]), one = v['w-d1'];
    put('w-size', K.sig(all, 3) + NB + 'm'); put('w-gain', K.fix(2 * D.dB(all / one), 1) + NB + 'dB');
    put('w-big', K.fix(2 * D.dB(all / 70), 1) + NB + 'dB'); put('w-rate', K.sig(Math.pow(all / one, 2), 3) + ' times');
  });
})();
