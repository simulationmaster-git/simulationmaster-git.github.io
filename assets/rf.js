// Calculators on Calculators.html. The formulas are in calculators.js.
(function () {
  'use strict';
  var rf = window.AntennaCalc, $ = function (id) { return document.getElementById(id); };

  // ---------- helpers ----------

  function read(id) { return parseFloat($(id).value.replace(/\s/g, '').replace(',', '.').replace('\u2212', '-')); }
  function minus(s) { return String(s).replace('-', '\u2212'); }
  function fix(v, n) { var s = v.toFixed(n); return minus(Number(s) === 0 ? s.replace('-', '') : s); }
  function comma(v) {
    var p = String(v).split('.');
    if (v >= 10000) p[0] = p[0].replace(/\B(?=(\d{3})+$)/g, ',');
    return p.join('.');
  }
  function sig(v, n) { return minus(comma(Number(v.toPrecision(n || 3)))); }

  // 0.00123, 'W' -> "1.23 mW"
  function si(v, unit) {
    var p = [[1e9, 'G'], [1e6, 'M'], [1e3, 'k'], [1, ''], [1e-3, 'm'], [1e-6, 'µ'], [1e-9, 'n'], [1e-12, 'p'], [0, 'f']];
    for (var i = 0; i < p.length; i++) if (v >= p[i][0] * 0.9995) break;
    return sig(v / (p[i][0] || 1e-15)) + ' ' + p[i][1] + unit;
  }
  function length(mm) { return mm >= 1e6 ? sig(mm / 1e6) + ' km' : mm >= 1000 ? sig(mm / 1000) + ' m' : sig(mm, mm < 1 ? 3 : 4) + ' mm'; }

  // Checks the inputs of one calculator every time something changes, then runs it.
  // fields: { inputId: ['a frequency', min, max, 'GHz'] }
  // run gets the numbers by input id. It may return a sentence that explains a problem.
  function calculator(name, fields, run) {
    var form = $(name + '-form');
    function update() {
      var v = {}, problem = '';
      for (var id in fields) {
        if ($(id).closest('[hidden]')) continue;      // belongs to a choice that is not selected
        var f = fields[id];
        v[id] = read(id);
        var bad = !(v[id] >= f[1] && v[id] <= f[2]);
        $(id).setAttribute('aria-invalid', bad);
        if (bad && !problem) problem = 'Enter ' + f[0] + ' from ' + minus(f[1]) + ' to ' + comma(f[2]) + (f[3] ? ' ' + f[3] : '') + '.';
      }
      if (!problem) problem = run(v) || '';
      $(name + '-problem').textContent = problem;
      $(name + '-out').hidden = !!problem;
    }
    form.addEventListener('input', update);
    form.addEventListener('submit', function (e) { e.preventDefault(); });
    update();
    return update;
  }

  // Fields that show the same value in different units: edit one and the others follow.
  // units: { inputId: [toBase, fromBase] }
  function linked(name, units, message, show) {
    var ids = Object.keys(units), source = ids[0];
    function update(e) {
      if (e && units[e.target.id]) source = e.target.id;
      var base = units[source][0](read(source)), ok = isFinite(base) && show(base) !== false;
      $(name + '-problem').textContent = ok ? '' : message;
      $(name + '-out').hidden = !ok;
      if (ok) ids.forEach(function (id) { if (id !== source) $(id).value = Number(units[id][1](base).toPrecision(5)); });
    }
    $(name + '-form').addEventListener('input', update);
    $(name + '-form').addEventListener('submit', function (e) { e.preventDefault(); });
    update();
  }

  // ---------- link budget ----------

  var budget = [];

  calculator('link', {
    'l-f': ['a frequency', 0.001, 1000, 'GHz'], 'l-km': ['a distance', 0.0001, 1e9, 'km'],
    'l-power': ['a transmit power', -100, 120, 'dBm'], 'l-txloss': ['a transmit cable loss', 0, 100, 'dB'],
    'l-txgain': ['a transmit antenna gain', -50, 100, 'dBi'], 'l-other': ['a value for other losses', 0, 200, 'dB'],
    'l-rxgain': ['a receive antenna gain', -50, 100, 'dBi'], 'l-rxloss': ['a receive cable loss', 0, 100, 'dB'],
    'l-mhz': ['a bandwidth', 0.000001, 100000, 'MHz'], 'l-nf': ['a noise figure', 0, 60, 'dB'],
    'l-snr': ['a signal-to-noise ratio', -60, 100, 'dB']
  }, function (v) {
    var b = rf.linkBudget({
      f: v['l-f'], km: v['l-km'], power: v['l-power'], txLoss: v['l-txloss'], txGain: v['l-txgain'], other: v['l-other'],
      rxGain: v['l-rxgain'], rxLoss: v['l-rxloss'], mhz: v['l-mhz'], nf: v['l-nf'], snr: v['l-snr']
    });
    $('l-verdict').textContent = b.margin >= 0
      ? 'The link works, with ' + fix(b.margin, 1) + ' dB to spare.'
      : 'The link falls short by ' + fix(-b.margin, 1) + ' dB.';
    $('l-range').textContent = 'In free space, these settings reach ' + length(b.maxKm * 1e6) + ' before the margin runs out.';

    var p = v['l-power'], rows = [{ n: 'Transmit power', at: p, unit: 'dBm' }], level = p;
    function step(name, change) { rows.push({ n: name, from: level, to: level + change }); level += change; }
    step('Transmit cable', -v['l-txloss']);
    step('Transmit antenna', v['l-txgain']);
    var distance = v['l-km'] >= 1 ? comma(v['l-km']) + ' km' : length(v['l-km'] * 1e6);
    step('Path, ' + distance, -b.path);
    if (v['l-other']) step('Other losses', -v['l-other']);
    step('Receive antenna', v['l-rxgain']);
    step('Receive cable', -v['l-rxloss']);
    rows.push({ n: 'Received power', at: b.received, unit: 'dBm', strong: true });
    rows.push({ n: 'Noise floor', at: b.floor, unit: 'dBm' });
    rows.push({ n: 'Needed signal', at: b.needed, unit: 'dBm' });
    rows.push({ n: 'Margin', from: b.needed, to: b.received, strong: true });
    draw($('l-chart'), rows);

    budget = rows.map(function (r) { return r.n + ': ' + r.text; });
    budget.unshift('Link budget at ' + v['l-f'] + ' GHz over ' + distance);
    budget.splice(4, 0, 'EIRP: ' + fix(b.eirp, 1) + ' dBm');
    $('l-eirp').textContent = fix(b.eirp, 1) + ' dBm (' + si(Math.pow(10, b.eirp / 10) / 1000, 'W') + ')';
    $('l-path').textContent = fix(b.path, 1) + ' dB';
    $('l-got').textContent = fix(b.snr, 1) + ' dB, and you need ' + fix(v['l-snr'], 1) + ' dB';
    $('copied').textContent = '';
  });

  // One row per step. Dots are power levels, bars are what each step adds or takes away.
  function draw(box, rows) {
    var all = [];
    rows.forEach(function (r) { if (r.at !== undefined) all.push(r.at); else all.push(r.from, r.to); });
    var lo = Math.min.apply(null, all), hi = Math.max.apply(null, all), span = (hi - lo) || 1;
    function x(v) { return 3 + (v - lo) / span * 94; }
    box.textContent = '';
    rows.forEach(function (r) {
      var row = document.createElement('div'), name = document.createElement('span'), track = document.createElement('span');
      var mark = document.createElement('i'), value = document.createElement('span');
      row.className = 'step' + (r.strong ? ' strong' : '');
      track.className = 'track'; value.className = 'value'; name.textContent = r.n;
      if (r.at !== undefined) {
        mark.className = 'dot'; mark.style.left = x(r.at) + '%';
        r.text = fix(r.at, 1) + ' ' + r.unit;
      } else {
        var d = r.to - r.from;
        mark.className = d < 0 ? 'loss' : 'gain';
        mark.style.left = x(Math.min(r.from, r.to)) + '%';
        mark.style.width = Math.abs(d) / span * 94 + '%';
        mark.hidden = d === 0;
        r.text = (d > 0.05 ? '+' : '') + fix(d, 1) + ' dB';
      }
      value.textContent = r.text;
      track.appendChild(mark); row.appendChild(name); row.appendChild(track); row.appendChild(value); box.appendChild(row);
    });
  }

  $('copy').addEventListener('click', function () {
    var done = function () { $('copied').textContent = 'Copied'; };
    var failed = function () { $('copied').textContent = 'Copying is blocked in this browser.'; };
    try { navigator.clipboard.writeText(budget.join('\n')).then(done, failed); } catch (e) { failed(); }
  });

  // ---------- receiver noise ----------

  var stages = [['Low-noise amplifier', 20, 1], ['Filter', -2, 2], ['Mixer', -7, 7], ['IF amplifier', 30, 4]];
  var count = 0, total = null;

  function addStage(name, gain, nf) {
    var row = document.createElement('div'), n = ++count;
    row.className = 'stage-row';
    [['Stage name', name], ['Gain in dB', gain], ['Noise figure in dB', nf]].forEach(function (c, i) {
      var e = document.createElement('input');
      if (i === 2) e.inputMode = 'decimal';        // not for the gain: phone number pads have no minus sign
      e.type = 'text'; e.value = c[1]; e.autocomplete = 'off';
      e.id = 'n-' + n + '-' + i;
      e.setAttribute('aria-label', c[0] + ', stage ' + n);
      row.appendChild(e);
    });
    var b = document.createElement('button');
    b.type = 'button'; b.textContent = '×'; b.setAttribute('aria-label', 'Remove stage ' + n);
    b.addEventListener('click', function () { row.remove(); noise(); $('n-add').focus(); });
    row.appendChild(b);
    $('stages').appendChild(row);
  }

  function noise() {
    var rows = Array.prototype.slice.call($('stages').children), list = [], problem = '';
    rows.forEach(function (r) {
      var i = r.querySelectorAll('input'), s = { name: i[0].value.trim() || 'Unnamed stage', gain: read(i[1].id), nf: read(i[2].id) };
      var g = !(s.gain >= -100 && s.gain <= 100), f = !(s.nf >= 0 && s.nf <= 60);
      i[1].setAttribute('aria-invalid', g); i[2].setAttribute('aria-invalid', f);
      if (g && !problem) problem = 'Enter a gain from \u2212100 to 100 dB for ' + s.name + '.';
      if (f && !problem) problem = 'Enter a noise figure from 0 to 60 dB for ' + s.name + '.';
      list.push(s);
    });
    if (!list.length) problem = 'Add a stage to start.';
    $('noise-problem').textContent = problem;
    $('noise-out').hidden = !!problem;
    $('n-sent').textContent = '';
    if (problem) return;
    total = rf.cascade(list);
    $('n-nf').textContent = fix(total.nf, 2) + ' dB';
    $('n-temp').textContent = sig(total.temp) + ' K';
    $('n-gain').textContent = fix(total.gain, 1) + ' dB';
    var most = total.parts.indexOf(Math.max.apply(null, total.parts));
    $('n-most').textContent = total.temp > 0 ? list[most].name + ', ' + Math.round(total.parts[most] / total.temp * 100) + '%' : 'None';
  }

  stages.forEach(function (s) { addStage(s[0], s[1], s[2]); });
  $('noise-form').addEventListener('input', noise);
  $('noise-form').addEventListener('submit', function (e) { e.preventDefault(); });
  $('n-add').addEventListener('click', function () { addStage('New stage', 0, 0); noise(); $('stages').lastChild.querySelector('input').select(); });
  $('n-send').addEventListener('click', function () {
    $('l-nf').value = total.nf.toFixed(2);
    $('l-nf').dispatchEvent(new Event('input', { bubbles: true }));
    $('n-sent').textContent = 'The link budget now uses ' + fix(total.nf, 2) + ' dB.';
  });
  noise();

  // ---------- radiated power, dish ----------

  calculator('density', {
    'd-power': ['a transmit power', -100, 120, 'dBm'], 'd-gain': ['an antenna gain', -50, 100, 'dBi'], 'd-m': ['a distance', 0.001, 1e9, 'm']
  }, function (v) {
    var r = rf.powerDensity(v['d-power'], v['d-gain'], v['d-m']);
    $('d-eirp').textContent = fix(v['d-power'] + v['d-gain'], 1) + ' dBm (' + si(r.eirp, 'W') + ')';
    $('d-s').textContent = si(r.density, 'W/m²');
    $('d-e').textContent = si(r.field, 'V/m');
  });

  calculator('dish', {
    'a-m': ['a diameter', 0.01, 500, 'm'], 'a-f': ['a frequency', 0.01, 1000, 'GHz'],
    'a-eff': ['an efficiency', 1, 100, '%'], 'a-rms': ['a surface error', 0, 100, 'mm']
  }, function (v) {
    if (v['a-m'] * 1000 < 3 * rf.C0 / v['a-f']) return 'This dish is less than three wavelengths across, too small for this method.';
    if (v['a-rms'] > rf.C0 / v['a-f'] / 8) return 'This surface error is too large for the method. Keep it below one eighth of a wavelength.';
    var r = rf.dish(v['a-f'], v['a-m'], v['a-eff'] / 100, v['a-rms']);
    $('a-gain').textContent = fix(r.gain, 1) + ' dBi';
    $('a-surface').textContent = fix(r.surface, 2) + ' dB';
    $('a-beam').textContent = sig(r.beam) + '°';
    $('a-far').textContent = length(r.far * 1000);
  });

  // ---------- lines and matching ----------

  linked('mismatch', {
    'm-vswr': [function (v) { return v >= 1 ? (v - 1) / (v + 1) : NaN; }, function (g) { return rf.mismatch(g).vswr; }],
    'm-rl': [function (v) { return v > 0 ? Math.pow(10, -v / 20) : NaN; }, function (g) { return rf.mismatch(g).returnLoss; }],
    'm-gamma': [function (v) { return v >= 0 && v < 1 ? v : NaN; }, function (g) { return g; }]
  }, 'Enter a VSWR above 1, a return loss above 0 dB, or a reflection coefficient between 0 and 1.', function (g) {
    if (!(g > 0 && g < 1)) return false;
    var r = rf.mismatch(g);
    $('m-refl').textContent = sig(r.reflected) + '%';
    $('m-loss').textContent = r.loss < 0.01 ? 'Less than 0.01 dB' : fix(r.loss, 2) + ' dB';
  });

  var microstrip = calculator('micro', {
    's-x': ['a value', 0.01, 1000, ''], 's-er': ['a dielectric constant', 1, 20, ''],
    's-h': ['a board thickness', 0.01, 20, 'mm'], 's-f': ['a frequency', 0.001, 300, 'GHz']
  }, function (v) {
    var byWidth = $('s-mode').value === 'width', w = v['s-x'];
    if (!byWidth) {
      if (w < 15 || w > 200) return 'Enter an impedance from 15 to 200 Ω.';
      w = rf.lineWidth(w, v['s-er'], v['s-h']);
    } else if (w / v['s-h'] < 0.02 || w / v['s-h'] > 50) return 'This width is outside the range of the method for that board.';
    var r = rf.microstrip(w, v['s-er'], v['s-h']), lam = rf.C0 / v['s-f'] / Math.sqrt(r.ereff);
    $('s-name').textContent = byWidth ? 'Impedance' : 'Line width';
    $('s-main').textContent = byWidth ? fix(r.z0, 1) + ' Ω' : length(w);
    $('s-ereff').textContent = fix(r.ereff, 2);
    $('s-lam').textContent = length(lam);
    $('s-quarter').textContent = length(lam / 4);
  });
  $('s-mode').addEventListener('change', function () {
    var byWidth = $('s-mode').value === 'width';
    $('s-label').textContent = byWidth ? 'Line width (mm)' : 'Impedance (Ω)';
    $('s-x').value = byWidth ? 3 : 50;
    microstrip();
  });

  var guides = $('w-guide');
  rf.WAVEGUIDES.forEach(function (w, i) {
    var o = document.createElement('option');
    o.value = i; o.textContent = w.name; o.selected = w.name === 'WR-90';
    guides.insertBefore(o, guides.lastElementChild);
  });
  var waveguide = calculator('wave', {
    'w-a': ['a width', 0.1, 1000, 'mm'], 'w-b': ['a height', 0.05, 1000, 'mm'], 'w-f': ['a frequency', 0.01, 1000, 'GHz']
  }, function (v) {
    if (v['w-b'] > v['w-a']) return 'Enter the longer side as the width.';
    var r = rf.waveguide(v['w-a'], v['w-b'], v['w-f']), none = 'None, below cutoff';
    $('w-cut').textContent = sig(r.cutoff, 4) + ' GHz';
    $('w-next').textContent = sig(r.next, 4) + ' GHz';
    $('w-lam').textContent = r.lambda ? length(r.lambda) : none;
    $('w-loss').textContent = r.lambda ? sig(r.loss) + ' dB/m' : none;
  });
  guides.addEventListener('change', function () {
    var w = rf.WAVEGUIDES[guides.value];
    if (!w) { $('w-a').focus(); return; }
    $('w-a').value = w.a; $('w-b').value = w.b; $('w-f').value = Number(((w.f1 + w.f2) / 2).toPrecision(3));
    waveguide();
  });
  ['w-a', 'w-b'].forEach(function (id) { $(id).addEventListener('input', function () { guides.value = ''; }); });

  // ---------- waveguide modes ----------

  var sizes = $('g-size');
  rf.WAVEGUIDES.forEach(function (w, i) {
    var o = document.createElement('option');
    o.value = i; o.textContent = w.name; o.selected = w.name === 'WR-90';
    sizes.insertBefore(o, sizes.lastElementChild);
  });
  // These run before the calculator itself, which listens on the whole form
  $('g-shape').addEventListener('input', function () {
    var round = $('g-shape').value === 'circular';
    document.querySelectorAll('.if-rect').forEach(function (e) { e.hidden = round; });
    document.querySelectorAll('.if-round').forEach(function (e) { e.hidden = !round; });
  });
  sizes.addEventListener('input', function () {
    var w = rf.WAVEGUIDES[sizes.value];
    if (w) { $('g-a').value = w.a; $('g-b').value = w.b; $('g-f').value = Number(((w.f1 + w.f2) / 2).toPrecision(3)); }
  });
  ['g-a', 'g-b'].forEach(function (id) { $(id).addEventListener('input', function () { sizes.value = ''; }); });

  // Writes TE and TM names with their numbers as subscripts
  function modeNames(el, modes, joiner) {
    modes.forEach(function (m, i) {
      if (i) el.appendChild(document.createTextNode(i === modes.length - 1 ? joiner : ', '));
      var s = document.createElement('span'), sub = document.createElement('sub');
      s.className = 'mode'; s.textContent = m.type;
      sub.textContent = m.m > 9 || m.n > 9 ? m.m + ',' + m.n : '' + m.m + m.n;
      s.appendChild(sub); el.appendChild(s);
    });
  }
  // say(el, 'Only ', modes, ' travels.')
  function say(el) {
    el.textContent = '';
    for (var i = 1; i < arguments.length; i++) {
      if (typeof arguments[i] === 'string') el.appendChild(document.createTextNode(arguments[i]));
      else modeNames(el, arguments[i], ' and ');
    }
  }

  calculator('modes', {
    'g-a': ['a width', 0.05, 5000, 'mm'], 'g-b': ['a height', 0.05, 5000, 'mm'], 'g-d': ['a diameter', 0.05, 5000, 'mm'],
    'g-f': ['a frequency', 0.001, 10000, 'GHz'], 'g-er': ['a dielectric constant', 1, 100, '']
  }, function (v) {
    var er = v['g-er'], f = v['g-f'];
    var list = $('g-shape').value === 'circular' ? rf.circularModes(v['g-d'], er) : rf.rectangularModes(v['g-a'], v['g-b'], er);
    var first = list[0], second = list[1], top = first.fc * rf.MODE_RANGE;
    if (f > top) return 'Too many modes travel at this frequency to list. For this size, enter up to ' + sig(Math.floor(top * 10) / 10, 4) + ' GHz.';

    var travelling = 0;
    list.forEach(function (g) { if (g.fc < f) travelling += g.modes.length; });
    if (!travelling) say($('g-verdict'), 'Nothing travels at ' + comma(f) + ' GHz.');
    else if (travelling === 1) say($('g-verdict'), 'Only ', first.modes, ' travels at ' + comma(f) + ' GHz.');
    else say($('g-verdict'), travelling + ' modes travel at ' + comma(f) + ' GHz.');
    var ghz = function (x) { return x >= 1000 ? comma(Math.round(x)) : x.toPrecision(4); };
    if (first.modes.length > 1) say($('g-single'), first.modes, ' share the lowest cutoff, ' + ghz(first.fc) + ' GHz, so this waveguide has no single-mode range.');
    else say($('g-single'), 'This waveguide carries only ', first.modes, ' from ' + ghz(first.fc) + ' to ' + ghz(second.fc) + ' GHz.');

    var shown = list.slice(0, Number($('g-count').value)), max = Math.max(f, shown[shown.length - 1].fc) * 1.06;
    var body = $('g-rows');
    body.textContent = '';
    shown.forEach(function (g) {
      var tr = body.insertRow(), th = document.createElement('th'), on = g.fc < f, lam = rf.guideWavelength(f, g.fc, er);
      th.scope = 'row'; modeNames(th, g.modes, ', '); tr.appendChild(th);
      var cell = tr.insertCell(), bar = document.createElement('i'), line = document.createElement('b');
      cell.className = 'range';
      bar.className = on ? 'on' : 'off'; bar.style.left = g.fc / max * 100 + '%';
      line.style.left = f / max * 100 + '%';
      cell.appendChild(bar); cell.appendChild(line);
      tr.insertCell().textContent = ghz(g.fc);
      tr.insertCell().textContent = lam ? ghz(lam) : 'None';
    });
    $('g-key').textContent = comma(f) + ' GHz';
  });

  calculator('coax', {
    'c-d': ['an inner conductor diameter', 0.01, 500, 'mm'], 'c-o': ['an outer conductor diameter', 0.02, 1000, 'mm'],
    'c-er': ['a dielectric constant', 1, 20, '']
  }, function (v) {
    if (v['c-o'] <= v['c-d']) return 'The outer conductor must be larger than the inner one.';
    var r = rf.coax(v['c-d'], v['c-o'], v['c-er']);
    $('c-z').textContent = fix(r.z0, 1) + ' Ω';
    $('c-cut').textContent = sig(r.cutoff) + ' GHz';
    $('c-speed').textContent = fix(r.speed, 0) + '% of the speed of light';
  });

  calculator('match', {
    'x-z': ['a source impedance', 0.1, 10000, 'Ω'], 'x-r': ['a load resistance', 0.1, 10000, 'Ω'],
    'x-x': ['a load reactance', -10000, 10000, 'Ω'], 'x-f': ['a frequency', 0.0001, 300, 'GHz']
  }, function (v) {
    var w = 2 * Math.PI * v['x-f'] * 1e9, list = rf.matchL(v['x-z'], v['x-r'], v['x-x']);
    if (!list.length) return 'This load already matches the source. It needs no network.';
    [0, 1].forEach(function (i) {
      var m = list[i];
      $('x-row' + (i + 1)).hidden = !m;
      if (!m) return;
      var parts = [];
      if (Math.abs(m.series) > 1e-9) parts.push((m.series > 0 ? si(m.series / w, 'H') : si(-1 / (w * m.series), 'F')) + ' in series');
      if (Math.abs(m.shunt) > 1e-15) parts.push((m.shunt > 0 ? si(m.shunt / w, 'F') : si(-1 / (w * m.shunt), 'H')) + ' across the ' + (m.atLoad ? 'load' : 'source'));
      $('x-' + (i + 1)).textContent = parts.join(', ');
    });
  });

  calculator('pad', {
    'p-db': ['an attenuation', 0.1, 80, 'dB'], 'p-z': ['an impedance', 1, 1000, 'Ω']
  }, function (v) {
    var r = rf.attenuator(v['p-db'], v['p-z']), ohm = function (x) { return si(x, 'Ω'); };
    $('p-pi-series').textContent = ohm(r.piSeries);
    $('p-pi-shunt').textContent = ohm(r.piShunt) + ' each';
    $('p-tee-1').textContent = $('p-tee-2').textContent = ohm(r.teeSeries);
    $('p-tee-shunt').textContent = ohm(r.teeShunt);
  });

  // ---------- conversions ----------

  function ohms() { return read('u-z'); }
  linked('power', {
    'u-dbm': [function (v) { return Math.pow(10, v / 10) / 1000; }, function (w) { return 10 * Math.log10(w * 1000); }],
    'u-mw': [function (v) { return v / 1000; }, function (w) { return w * 1000; }],
    'u-v': [function (v) { return v * v / ohms(); }, function (w) { return Math.sqrt(w * ohms()); }],
    'u-dbuv': [function (v) { return Math.pow(10, v / 10) * 1e-12 / ohms(); }, function (w) { return 10 * Math.log10(w * ohms() * 1e12); }]
  }, 'Enter a power or voltage above zero, and an impedance above zero.', function (w) {
    if (!(w > 0 && ohms() > 0)) return false;
    $('u-w').textContent = si(w, 'W');
    $('u-peak').textContent = si(Math.sqrt(2 * w * ohms()), 'V');
  });

  linked('wavelength', {
    'f-ghz': [function (v) { return v; }, function (f) { return f; }],
    'f-mm': [function (v) { return rf.C0 / v / Math.sqrt(read('f-er')); }, function (f) { return rf.C0 / f / Math.sqrt(read('f-er')); }]
  }, 'Enter a frequency or wavelength above zero, and a dielectric constant of 1 or more.', function (f) {
    if (!(f > 0 && read('f-er') >= 1)) return false;
    var lam = rf.C0 / f / Math.sqrt(read('f-er'));
    $('f-half').textContent = length(lam / 2);
    $('f-quarter').textContent = length(lam / 4);
  });
})();
