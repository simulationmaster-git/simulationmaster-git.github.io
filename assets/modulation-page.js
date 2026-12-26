// Draws Modulation.html. The signals and formulas are in modulation.js, the line charts in charts.js.
(function () {
  'use strict';
  var M = window.Modulation, NS = 'http://www.w3.org/2000/svg';
  var $ = function (id) { return document.getElementById(id); };

  // ---------- helpers ----------

  // Every drawing sets its own size, and starts out as plain lines. styles.css then adds the finish. A browser that
  // still holds an older stylesheet would otherwise fill the shapes with solid black.
  var PLAIN = {
    path: { fill: 'none', stroke: 'currentColor' }, circle: { fill: 'none', stroke: 'currentColor' },
    line: { stroke: 'currentColor' }, rect: { fill: 'currentColor' }, text: { fill: 'currentColor' }
  };
  var LINE = [null, 'var(--line-1, #2148a8)', 'var(--line-2, #b5791a)'], GRID = 'var(--rule, #cbd4e9)';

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
  function minus(s) { return String(s).replace('-', '\u2212'); }
  function fix(v, n) { var s = v.toFixed(n); return minus(Number(s) === 0 ? s.replace('-', '') : s); }
  function sig(v, n) {
    var p = String(Number(v.toPrecision(n || 3))).split('.');
    if (v >= 10000) p[0] = p[0].replace(/\B(?=(\d{3})+$)/g, ',');
    return p.join('.');
  }
  function signed(v) { return (v > 0.05 ? '+' : '') + fix(v, 1); }
  function hertz(mhz) { return mhz >= 1000 ? sig(mhz / 1000) + ' GHz' : mhz >= 0.9995 ? sig(mhz) + ' MHz' : mhz >= 0.0009995 ? sig(mhz * 1000) + ' kHz' : sig(mhz * 1e6) + ' Hz'; }
  function odds(ber) {
    if (ber < 1e-12) return 'practically no wrong bits';
    var n = 1 / ber;
    return '1 wrong bit in ' + (n < 10 ? fix(n, 1) : n < 1e6 ? sig(n, 2).replace(/\B(?=(\d{3})+$)/g, ',').replace(',,', ',') : n < 1e9 ? sig(n / 1e6, 2) + ' million' : sig(n / 1e9, 2).replace(/\B(?=(\d{3})+$)/g, ',') + ' billion');
  }

  // ---------- traces at the top of the page ----------

  // They move on every device, also on one that asks for less motion: they are slow and small, and a click stops them.
  (function () {
    var box = $('traces'), bits = [1, 0, 1, 1, 0, 0, 1, 0], SHOWN = 6, drawn = 0, roll = null, tag = null, paused = false;

    function draw() {
      var w = box.clientWidth;
      if (!w || w === drawn) return;               // only a new width needs a new drawing
      drawn = w;
      // The height is set here and never measured. A box that takes its height from its own drawing grows with every redraw.
      var h = Math.round(Math.max(300, Math.min(400, window.innerWidth * 0.34)));
      box.style.cssText = 'position:relative;overflow:hidden;cursor:pointer;-webkit-user-select:none;user-select:none;-webkit-tap-highlight-color:transparent;background:var(--blue-deep, #142d72);height:' + h + 'px';
      box.textContent = '';

      // Two layers: the waves, which move, and the names, which stay
      var count = bits.length + SHOWN + 1, bw = w / SHOWN, period = bits.length * bw;
      var waves = layer(count * bw, h), names = layer(w, h);
      var first = 58, rowH = (h - first) / 3, amp = rowH * 0.28, n = 40, paths = ['', '', ''], phase = 0, r, b, j;
      for (b = 0; b < count; b++) {
        var bit = bits[b % bits.length];
        make('line', { class: 'edge', stroke: 'rgb(255 255 255 / 0.16)', x1: b * bw, x2: b * bw, y1: 0, y2: h }, waves);
        make('text', { x: (b + 0.5) * bw, y: first - 12, 'text-anchor': 'middle', 'font-size': 20 }, waves, bit);
        for (j = 0; j < n; j++) {
          var t = 2 * Math.PI * 2 * j / n, y = [(bit ? 1 : 0.25) * Math.sin(t), Math.sin(phase), (bit ? 1 : -1) * Math.sin(t)];
          for (r = 0; r < 3; r++) paths[r] += (paths[r] ? 'L' : 'M') + ((b + j / n) * bw).toFixed(1) + ' ' + (first + rowH * (r + 0.63) - amp * y[r]).toFixed(1);
          phase += 2 * Math.PI * (bit ? 3 : 1.5) / n;
        }
      }
      paths.forEach(function (d) { make('path', { d: d, stroke: 'var(--brass, #ecc66e)', 'stroke-width': 2 }, waves); });
      ['Bits', 'Amplitude', 'Frequency', 'Phase'].forEach(function (name, k) {
        var top = k ? first + (k - 1) * rowH : 0;
        if (k) make('line', { class: 'split', stroke: 'rgb(255 255 255 / 0.3)', x1: 0, x2: w, y1: top, y2: top }, names);
        make('text', { class: 'name', x: 10, y: top + 19, 'font-size': 15 }, names, name);
      });

      if (!waves.animate) return;
      tag = make('text', { class: 'name', x: w - 10, y: 19, 'text-anchor': 'end', 'font-size': 15 }, names, 'Paused');
      var at = roll ? roll.currentTime : 0;        // carry on from the same place after a resize
      if (roll) roll.cancel();
      roll = waves.animate([{ transform: 'translateX(0)' }, { transform: 'translateX(' + -period + 'px)' }], { duration: 24000, iterations: Infinity });
      roll.currentTime = at;
      go();
    }
    function go() {
      if (paused) roll.pause(); else roll.play();
      tag.style.display = paused ? '' : 'none';
      box.title = paused ? 'Click to go on' : 'Click to pause';
    }
    function layer(w, h) {
      return make('svg', { width: w, height: h, viewBox: '0 0 ' + w + ' ' + h, style: 'position:absolute;left:0;top:0;max-width:none', 'aria-hidden': 'true' }, box);
    }

    draw();
    new ResizeObserver(draw).observe(box);
    if (box.animate) {
      box.tabIndex = 0;                            // the keyboard can stop it too, with the space bar or Enter
      box.setAttribute('role', 'button');
      box.addEventListener('click', function () { paused = !paused; if (roll) go(); });
      box.addEventListener('keydown', function (e) { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); box.click(); } });
    }
  })();

  // ---------- time and frequency drawings ----------

  (function () {
    var x0 = 30, y0 = 12, w = 282, h = 128, c, r;
    for (c = 0; c < 5; c++) for (r = 0; r < 8; r++) make('rect', { class: (c * 3 + r * 5) % 4 ? 'on' : 'mid', x: x0 + c * 57, y: y0 + r * 16, width: 48, height: 13 }, $('tf-ofdm'));
    [4, 1, 6, 3, 7, 0, 5, 2].forEach(function (row, k) { make('rect', { class: 'on', x: x0 + k * 35, y: y0 + row * 16, width: 33, height: 14 }, $('tf-hop')); });
    [0, 0.55, 0.2, 0.8, 0.4].forEach(function (from, k) {
      var x = x0 + k * 56, wrap = x + 56 * (1 - from), y = function (v) { return y0 + h * (1 - v); };
      make('path', { class: 'sweep', d: 'M' + x + ' ' + y(from) + 'L' + wrap + ' ' + y(1) + (from ? 'M' + wrap + ' ' + y(0) + 'L' + (x + 56) + ' ' + y(from) : '') }, $('tf-chirp'));
      if (k) make('path', { class: 'mark', d: 'M' + x + ' ' + y0 + 'V' + (y0 + h) }, $('tf-chirp'));
    });
  })();

  // ---------- compare two ----------

  var TEXT = {
    ook: { what: 'Amplitude, on or off', rx: 'Envelope detector', best: 'Lowest cost and power', iq: 'Two points: off in the middle, on at the right.' },
    fsk: { what: 'Frequency', rx: 'Two filters or a discriminator', best: 'Simple, sturdy low-rate links', iq: 'No fixed points. The signal circles, and the direction it turns is the bit.' },
    gmsk: { what: 'Frequency, smoothed', rx: 'Coherent for best results', best: 'Efficient handheld transmitters', iq: 'Circles by about a quarter turn for each bit, in a direction set by the bit.' },
    bpsk: { what: 'Phase', rx: 'Coherent', best: 'Weak signals', iq: 'Two points, as far apart as they can be.' },
    qpsk: { what: 'Phase', rx: 'Coherent', best: 'All-round links', iq: 'Four points, two bits each.' },
    psk8: { what: 'Phase', rx: 'Coherent', best: 'Satellites with little bandwidth', iq: 'Eight points on a ring, three bits each.' },
    qam16: { what: 'Amplitude and phase', rx: 'Coherent, needs level control', best: 'Good signal, limited bandwidth', iq: 'A grid of 16 points, four bits each.' },
    qam64: { what: 'Amplitude and phase', rx: 'Coherent, linear', best: 'Strong signals', iq: 'A grid of 64 points, six bits each.' },
    qam256: { what: 'Amplitude and phase', rx: 'Coherent, very linear', best: 'Strong, steady signals', iq: 'A grid of 256 points, eight bits each.' },
    qam4096: { what: 'Amplitude and phase', rx: 'Coherent, extremely linear', best: 'Short or cabled links', iq: 'A grid of 4096 points, twelve bits each.' },
    am: { what: 'Amplitude', rx: 'A single diode will do', level: 'Varies', best: 'Simple receivers', iq: 'Slides along a line on one side of the centre. The carrier keeps it from crossing over.' },
    dsb: { what: 'Amplitude, no carrier', rx: 'Needs the carrier rebuilt', level: 'Varies', best: 'Inside other systems', iq: 'Slides along the same line, but passes through the centre and flips over.' },
    ssb: { what: 'Amplitude, one sideband', rx: 'Needs a stable oscillator', level: 'Varies', best: 'Weak signals, crowded bands', iq: 'Roams the whole plane, because amplitude and phase both follow the audio.' },
    nbfm: { what: 'Frequency', rx: 'Limiter and discriminator', level: 'Constant', best: 'Two-way radio', iq: 'Stays on a circle. The speed along it is the audio.' },
    wbfm: { what: 'Frequency', rx: 'Limiter and discriminator', level: 'Constant', best: 'Clean audio', iq: 'Stays on a circle and runs round it many times.' },
    pm: { what: 'Phase', rx: 'Phase detector', level: 'Constant', best: 'A step towards PSK', iq: 'Stays on an arc, one radian either side of the carrier.' }
  };
  var chosen = { digital: ['qpsk', 'qam16'], analogue: ['am', 'nbfm'] }, kind = 'digital', cache = {};
  var COUNT = 720, noise = M.normals(COUNT * 2, 11), speech = null;

  function list(k) { return k === 'digital' ? M.DIGITAL : M.ANALOGUE; }
  function options(select, items, value) {
    select.textContent = '';
    for (var id in items) { var o = html('option', '', select, items[id].name); o.value = id; }
    select.value = value;
  }

  // Runs each simulation once and keeps the result
  function signalOf(id) {
    if (cache[id]) return cache[id];
    var out = cache[id] = {};
    if (M.DIGITAL[id]) {
      out.spectrum = M.spectrum(M.transmit(id, 16384, 8, 1), 8, 2048);
    } else {
      if (!speech) speech = M.speech(32768, 128, 2);
      out.signal = M.analogue(id, speech.m, speech.mh, 128);
      out.spectrum = M.spectrum(out.signal, 128, 2048);
    }
    return out;
  }

  // "half the", "a third of the", "41 % of the"
  function share(r) {
    var names = [[1 / 2, 'half the'], [1 / 3, 'a third of the'], [1 / 4, 'a quarter of the'], [1 / 6, 'a sixth of the'], [2 / 3, 'two thirds of the'], [3 / 4, 'three quarters of the']];
    for (var i = 0; i < names.length; i++) if (Math.abs(r / names[i][0] - 1) < 0.012) return names[i][1];
    return Math.round(r * 100) + ' % of the';
  }

  function facts(id) {
    if (M.DIGITAL[id]) return { name: M.DIGITAL[id].name, width: M.width(id), need: M.needed(id, 1e-6), peak: M.DIGITAL[id].peak };
    var f = M.analogueFacts(id);
    return { name: M.ANALOGUE[id].name, width: f.width, need: -f.gain, gain: f.gain, threshold: f.threshold, level: TEXT[id].level };
  }

  function verdict(ida, idb) {
    var a = facts(ida), b = facts(idb), digital = kind === 'digital', more = [];
    if (ida === idb) return ['Pick two different types to compare them.', ''];
    var n = a.width <= b.width ? a : b, w = n === a ? b : a, r = n.width / w.width, d = n.need - w.need, line;
    var amount = fix(Math.abs(d), 1) + ' dB', even = Math.abs(d) < 0.05;
    if (r > 0.985) {
      var s = d <= 0 ? n : w, t = s === n ? w : n;
      line = even ? a.name + ' and ' + b.name + ' tie on bandwidth and signal.'
        : digital ? s.name + ' needs ' + amount + ' less signal than ' + t.name + ', in the same bandwidth.'
        : s.name + ' gives audio ' + amount + ' cleaner than ' + t.name + ', in the same bandwidth.';
    } else {
      line = n.name + ' uses ' + share(r) + ' bandwidth of ' + w.name;
      if (digital) line += even ? ', for the same signal.' : d > 0 ? ', but needs ' + amount + ' more signal.' : ', and needs ' + amount + ' less signal.';
      else line += even ? ', with equally clean audio.' : d > 0 ? ', but its audio is ' + amount + ' noisier.' : ', and its audio is ' + amount + ' cleaner.';
    }
    if (digital) {
      var far = a.need <= b.need ? a : b, near = far === a ? b : a, gap = near.need - far.need;
      if (gap > 0.3) more.push('With the same transmitter and data rate, ' + far.name + ' reaches ' + sig(Math.pow(10, gap / 20), 2) + ' times as far in free space.');
      if (Math.min(a.peak, b.peak) === 0 && a.peak !== b.peak) more.push((a.peak ? b.name : a.name) + ' keeps a constant level, so its amplifier can run at full output.');
      else if (a.peak === 0) more.push('Both keep a constant level, so the amplifier can run at full output.');
    } else {
      if (a.level !== b.level) more.push((a.level === 'Constant' ? a : b).name + ' keeps a constant level, so its amplifier can run at full output.');
      var th = [a, b].filter(function (x) { return x.threshold; });
      if (th.length) more.push(th.map(function (x) { return x.name; }).join(' and ') + (th.length > 1 ? ' break up' : ' breaks up') + ' when the signal gets too weak.');
    }
    return [line, more.join(' ')];
  }

  function rows(ida, idb) {
    var body = $('v-rows'), a = facts(ida), b = facts(idb), ta = TEXT[ida], tb = TEXT[idb], table;
    if (kind === 'digital') {
      table = [
        ['Bits per symbol', M.DIGITAL[ida].bits, M.DIGITAL[idb].bits],
        ['Bandwidth at 1 Mbit/s', hertz(a.width), hertz(b.width)],
        ['Signal needed (Eb/\u2060N0)', fix(a.need, 1) + ' dB', fix(b.need, 1) + ' dB'],
        ['Peaks above average', fix(a.peak, 1) + ' dB', fix(b.peak, 1) + ' dB'],
        ['What changes', ta.what, tb.what], ['Receiver', ta.rx, tb.rx], ['Good for', ta.best, tb.best]
      ];
    } else {
      table = [
        ['Channel for 3 kHz voice', sig(a.width) + ' kHz', sig(b.width) + ' kHz'],
        ['Audio quality', signed(a.gain) + ' dB', signed(b.gain) + ' dB'],
        ['Signal level', ta.level, tb.level],
        ['What changes', ta.what, tb.what], ['Receiver', ta.rx, tb.rx], ['Good for', ta.best, tb.best]
      ];
    }
    body.textContent = '';
    table.forEach(function (r) {
      var tr = html('tr', '', body);
      html('th', '', tr, r[0]).scope = 'row';
      html('td', '', tr, r[1]); html('td', '', tr, r[2]);
    });
  }

  // ---------- waveforms ----------

  function letterBits() {
    var s = ($('v-text').value + '   ').slice(0, 3), out = [];
    for (var i = 0; i < 3; i++) { var c = s.charCodeAt(i); if (c > 255) c = 63; for (var b = 7; b >= 0; b--) out.push(c >> b & 1); }
    return out;
  }

  function strip(box, name, which, w, h) {
    var head = html('p', 'strip-name', box);
    if (which) html('span', 'key' + (which === 2 ? ' k2' : ''), head);
    head.appendChild(document.createTextNode(name));
    return make('svg', { width: w, height: h, viewBox: '0 0 ' + w + ' ' + h, role: 'img', class: 'strip', style: 'display:block', 'aria-label': name + ' waveform' }, box);
  }

  function waves() {
    var box = $('wave'), w = box.clientWidth, ids = chosen[kind], n = 40, bits, i, j;
    if (!w) return;
    box.textContent = '';
    if (kind === 'digital') {
      bits = letterBits();
      var sigs = ids.map(function (id) {
        var s = M.DIGITAL[id], N = 24 * n, out = { i: new Float64Array(N), q: new Float64Array(N) };
        if (s.kind === 'frequency') return M.frequencyKeyed(bits, n, s.h, s.bt);
        for (var at = 0; at < 24; at += s.bits) {
          var p = M.point(id, M.number(bits, at, s.bits));
          for (var t = at * n; t < (at + s.bits) * n; t++) { out.i[t] = p[0]; out.q[t] = p[1]; }
        }
        return out;
      });
      var top = 1;
      sigs.forEach(function (s) { for (j = 0; j < s.i.length; j++) top = Math.max(top, Math.hypot(s.i[j], s.q[j])); });
      ids.forEach(function (id, k) {
        var step = M.DIGITAL[id].bits, h = 104, count = 24 / step;
        var svg = strip(box, M.DIGITAL[id].name + ': ' + count + ' symbols', k + 1, w, h);
        for (i = 0; i <= 24; i += step) make('line', { class: 'grid', stroke: GRID, x1: i / 24 * w, x2: i / 24 * w, y1: 0, y2: h }, svg);
        for (i = 0; i < 24; i += step) make('text', { x: (i + step / 2) / 24 * w, y: 15, 'text-anchor': 'middle', 'font-size': 14 }, svg, bits.slice(i, i + step).join(''));
        trace(svg, sigs[k], 1.5 / n, w, 62, 38 / top, k + 1);
      });
      return;
    }
    // Analogue: one millisecond of a 1 kHz and a 3 kHz tone on a 36 kHz carrier
    var N = 1600, m = new Float64Array(N), mh = new Float64Array(N);
    for (j = 0; j < N; j++) {
      var a = 2 * Math.PI * j / N;
      m[j] = 0.5 * Math.cos(a - 1) + 0.5 * Math.cos(3 * a);
      mh[j] = 0.5 * Math.sin(a - 1) + 0.5 * Math.sin(3 * a);
    }
    var audio = strip(box, 'Audio', 0, w, 64);
    make('line', { class: 'grid', stroke: GRID, x1: 0, x2: w, y1: 32, y2: 32 }, audio);
    var d = '';
    for (j = 0; j < N; j += 4) d += (j ? 'L' : 'M') + (j / (N - 1) * w).toFixed(1) + ' ' + (32 - 26 * m[j]).toFixed(1);
    make('path', { class: 'audio', d: d }, audio);
    ids.forEach(function (id, k) {
      var s = M.analogue(id, m, mh, N), big = 0;
      for (j = 0; j < N; j++) big = Math.max(big, Math.hypot(s.i[j], s.q[j]));
      trace(strip(box, M.ANALOGUE[id].name, k + 1, w, 88), s, 36 / N, w, 44, 38 / big, k + 1);
    });
  }

  // Mixes the baseband samples up to a carrier and draws the result. cycles: carrier cycles per sample.
  function trace(svg, s, cycles, w, mid, scale, which) {
    var N = s.i.length, d = '';
    for (var j = 0; j < N; j++) {
      var a = 2 * Math.PI * cycles * j;
      d += (j ? 'L' : 'M') + (j / (N - 1) * w).toFixed(1) + ' ' + (mid - scale * (s.i[j] * Math.cos(a) - s.q[j] * Math.sin(a))).toFixed(1);
    }
    make('path', { class: 's' + which, stroke: LINE[which], d: d }, svg);
  }

  // ---------- spectrum and error-rate charts ----------

  function charts() {
    var ids = chosen[kind], digital = kind === 'digital', sp = ids.map(function (id) { return signalOf(id).spectrum; });
    var names = ids.map(function (id) { return list(kind)[id].name; });
    var widest = Math.max(facts(ids[0]).width, facts(ids[1]).width) * 0.85;
    var spans = digital ? [0.1, 0.2, 0.3, 0.6, 1.2, 2] : [5, 10, 15, 30], span = spans[spans.length - 1], i;
    for (i = spans.length - 1; i >= 0; i--) if (spans[i] >= widest) span = spans[i];
    var top = 0, x = [], y = [[], []], every = digital && span > 1 ? 2 : 1;
    sp.forEach(function (s) { s.p.forEach(function (v) { if (v > top) top = v; }); });
    for (i = 0; i + every <= sp[0].f.length; i += every) {
      if (Math.abs(sp[0].f[i]) > span + 1e-9) continue;
      x.push(Number(sp[0].f[i].toFixed(4)));
      for (var k = 0; k < 2; k++) {
        var v = 0;
        for (var e = 0; e < every; e++) v = Math.max(v, sp[k].p[i + e]);
        y[k].push(Math.max(-90, M.db(v / top + 1e-12)));
      }
    }
    window.AntennaChart($('spectrum'), {
      x: x, xLabel: digital ? 'Distance from the carrier (MHz)' : 'Distance from the carrier (kHz)', unit: 'dB', yMin: -60, yMax: 0,
      label: 'Spectrum of ' + names.join(' and '), series: names.map(function (n, k) { return { name: n, y: y[k] }; })
    });

    if (digital) {
      var g = [], curves = [[], []];
      for (i = 0; i <= 72; i++) { g.push(i / 2); ids.forEach(function (id, k) { curves[k].push(Math.max(-14, Math.log(M.ber(id, M.lin(i / 2)) + 1e-300) / Math.LN10)); }); }
      window.AntennaChart($('curve'), {
        x: g, xLabel: 'Signal strength, Eb/N0 (dB)', unit: 'Share of bits received wrong', yMin: -7, yMax: 0,
        yText: function (v, tip) { return tip ? odds(Math.pow(10, v)) + ',' : v === 0 ? '1' : '1e' + minus(Math.round(v)); },
        label: 'Bit error rate of ' + names.join(' and '), series: names.map(function (n, k) { return { name: n, y: curves[k] }; })
      });
    } else {
      var inp = [], out = [[], []];
      for (i = 0; i <= 80; i++) { inp.push(i / 2); ids.forEach(function (id, k) { var f = M.analogueFacts(id); out[k].push(f.threshold && i / 2 < f.threshold ? -99 : i / 2 + f.gain); }); }
      window.AntennaChart($('curve'), {
        x: inp, xLabel: 'Received signal against noise (dB)', unit: 'Audio signal-to-noise ratio (dB)', yMin: 0, yMax: 60,
        yText: function (v, tip) { return !tip ? minus(v) : v < -90 ? 'Breaks up,' : fix(v, 1) + ' dB'; },
        label: 'Audio signal-to-noise ratio of ' + names.join(' and '), series: names.map(function (n, k) { return { name: n, y: out[k] }; })
      });
    }
  }

  // ---------- IQ plane ----------

  function dots(list) { return list.map(function (p) { return 'M' + p[0].toFixed(1) + ' ' + p[1].toFixed(1) + 'h0'; }).join(''); }

  function plane(id, which) {
    var svg = $(which === 1 ? 'iq-a' : 'iq-b'), text = $(which === 1 ? 'iq-a-text' : 'iq-b-text'), d = '', j;
    var scale = chosen.digital.indexOf('ook') < 0 ? 54 : 46;       // the same for both plots. OOK sits off centre and needs more room
    svg.textContent = ''; text.textContent = '';
    svg.setAttribute('width', 416); svg.setAttribute('height', 416);
    svg.style.cssText = 'display:block;max-width:100%;height:auto';
    make('path', { class: 'grid', stroke: GRID, d: 'M-98 0H98M0 -98V98' }, svg);
    make('text', { x: 97, y: -5, 'text-anchor': 'end', 'font-size': 9 }, svg, 'I');
    make('text', { x: 6, y: -87, 'font-size': 9 }, svg, 'Q');
    html('b', '', text, list(kind)[id].name).insertBefore(html('span', 'key' + (which === 2 ? ' k2' : '')), null);
    text.firstChild.insertBefore(text.firstChild.lastChild, text.firstChild.firstChild);
    svg.setAttribute('aria-label', list(kind)[id].name + ' on the IQ plane. ' + TEXT[id].iq);

    if (kind === 'analogue') {
      var s = signalOf(id).signal, big = 0;
      for (j = 0; j < 4000; j++) big = Math.max(big, Math.hypot(s.i[j], s.q[j]));
      for (j = 0; j < 4000; j++) d += (j ? 'L' : 'M') + (s.i[j] / big * 82).toFixed(1) + ' ' + (-s.q[j] / big * 82).toFixed(1);
      if (M.ANALOGUE[id].dev) make('circle', { class: 'path bold p' + which, stroke: LINE[which], r: 82 }, svg);      // FM goes all the way round
      else make('path', { class: 'path ' + (id === 'ssb' ? 'strong' : 'bold') + ' p' + which, stroke: LINE[which], d: d }, svg);
      make('path', { class: 'dots origin', 'stroke-width': 3, 'stroke-linecap': 'round', d: dots([[0, 0]]) }, svg);
      html('span', '', text, TEXT[id].iq);
      return;
    }

    var scheme = M.DIGITAL[id], ratio = M.lin(Number($('v-snr').value)), good = [], bad = [], sigma, bits, x, y;
    if (scheme.kind === 'frequency') {
      // Noise as seen through a filter one bit rate wide
      sigma = Math.sqrt(1 / ratio / 2); bits = M.randomBits(COUNT / 4, 21);
      var f = M.frequencyKeyed(bits, 40, scheme.h, scheme.bt);
      make('circle', { class: 'path strong p' + which, stroke: LINE[which], r: scale }, svg);
      for (j = 0; j < COUNT; j++) {                 // every ninth sample falls at a different moment in the bit, so the dots spread along the circle
        x = f.i[9 * j] + sigma * noise[2 * j]; y = f.q[9 * j] + sigma * noise[2 * j + 1];
        good.push([scale * x, -scale * y]);
      }
    } else {
      sigma = Math.sqrt(1 / ratio / scheme.bits / 2); bits = M.randomBits(COUNT * scheme.bits, 21);
      var syms = [];
      for (j = 0; j < COUNT; j++) syms.push(M.point(id, M.number(bits, j * scheme.bits, scheme.bits)));
      if (scheme.bits <= 4) {                       // the way from point to point, after the receive filter
        var way = M.shape(syms.slice(0, 90), 20, M.rc, 6);
        for (j = 0; j < way.i.length; j++) d += (j ? 'L' : 'M') + (scale * way.i[j]).toFixed(1) + ' ' + (-scale * way.q[j]).toFixed(1);
        make('path', { class: 'path p' + which, stroke: LINE[which], 'stroke-width': 0.5, d: d }, svg);
      }
      for (j = 0; j < COUNT; j++) {
        x = syms[j][0] + sigma * noise[2 * j]; y = syms[j][1] + sigma * noise[2 * j + 1];
        (M.decide(id, x, y) === M.number(bits, j * scheme.bits, scheme.bits) ? good : bad).push([scale * x, -scale * y]);
      }
    }
    make('path', { class: 'dots p' + which + (scheme.bits > 6 ? ' small' : ''), stroke: LINE[which], 'stroke-width': scheme.bits > 6 ? 1.7 : 3, 'stroke-linecap': 'round', d: dots(good) }, svg);
    if (bad.length) make('path', { class: 'wrong' + (scheme.bits > 6 ? ' small' : ''), d: bad.map(function (p) { return 'M' + (p[0] - 2.2).toFixed(1) + ' ' + (p[1] - 2.2).toFixed(1) + 'l4.4 4.4m0 -4.4l-4.4 4.4'; }).join('') }, svg);
    if (scheme.kind === 'linear' && scheme.bits <= 6) make('path', { class: 'ideal', 'stroke-width': 2.6, 'stroke-linecap': 'round', d: dots(M.points(id).map(function (p) { return [scale * p[0], -scale * p[1]]; })) }, svg);
    var said = odds(M.ber(id, ratio));
    html('strong', '', text, said.charAt(0).toUpperCase() + said.slice(1) + '.');
    html('span', '', text, TEXT[id].iq);
  }

  function planes() {
    $('v-snr-out').textContent = fix(Number($('v-snr').value), 1).replace('.0', '') + ' dB';
    plane(chosen[kind][0], 1); plane(chosen[kind][1], 2);
  }

  function compare() {
    var ids = chosen[kind], digital = kind === 'digital', v = verdict(ids[0], ids[1]);
    $('v-verdict').textContent = v[0]; $('v-more').textContent = v[1];
    $('v-name-a').textContent = list(kind)[ids[0]].name; $('v-name-b').textContent = list(kind)[ids[1]].name;
    rows(ids[0], ids[1]);
    $('letters').hidden = $('strength').hidden = !digital;
    $('v-terms').textContent = digital
      ? 'Both send the same data at the same rate, with the same power and no error correction. Signal needed is for one wrong bit in a million.'
      : 'Both carry the same voice, with audio up to 3 kHz and the same power. Audio quality is against sending the voice straight down a wire.';
    $('wave-text').textContent = digital
      ? 'The same 24 bits, over the same time. Lines mark where one symbol ends and the next begins. The edges are drawn sharp to make the changes easy to see. Real transmitters round them off.'
      : 'One millisecond of audio, and the wave that carries it.';
    $('spectrum-text').textContent = digital
      ? 'Both at 1 Mbit/s with the same total power. A narrower hump leaves room for more channels.'
      : 'Speech-like audio with the same total power. A spike in the middle is a carrier, which holds no information.';
    $('curve-title').textContent = digital ? 'Bit errors' : 'Audio quality';
    $('curve-text').textContent = digital
      ? 'Further left is better: the same error rate with a weaker signal.'
      : 'Higher is better. FM lines start at their threshold, below which reception breaks up.';
    $('iq-text').textContent = digital
      ? 'Distance from the centre is amplitude, and the angle is phase. Weaken the signal and the points spread until the receiver mistakes one for its neighbour. Crosses mark symbols it got wrong.'
      : 'Distance from the centre is amplitude, and the angle is phase.';
    waves(); charts(); planes();
  }

  function fill() {
    options($('v-a'), list(kind), chosen[kind][0]);
    options($('v-b'), list(kind), chosen[kind][1]);
  }

  fill();
  $('pick-form').addEventListener('submit', function (e) { e.preventDefault(); });
  $('pick-form').addEventListener('change', function (e) {
    if (e.target.id === 'v-kind') { kind = e.target.value; fill(); }
    chosen[kind] = [$('v-a').value, $('v-b').value];
    compare();
  });
  $('v-text').addEventListener('input', waves);
  $('v-snr').addEventListener('input', planes);
  compare();
  var last = $('wave').clientWidth;
  new ResizeObserver(function () { if ($('wave').clientWidth !== last) { last = $('wave').clientWidth; waves(); } }).observe($('wave'));

  // ---------- bandwidth and signal calculator ----------

  options($('c-id'), M.DIGITAL, 'qpsk');
  var fields = {
    'c-mbit': ['a data rate', 0.000001, 100000, 'Mbit/s'], 'c-nf': ['a noise figure', 0, 60, 'dB'],
    'c-gain': ['a coding gain', 0, 40, 'dB'], 'c-roll': ['a roll-off', 0, 1, '']
  };
  function size() {
    var id = $('c-id').value, linear = M.DIGITAL[id].kind === 'linear', v = {}, problem = '';
    $('roll-field').hidden = !linear;
    for (var k in fields) {
      if (k === 'c-roll' && !linear) { v[k] = 0; continue; }
      var f = fields[k], x = v[k] = Number($(k).value.replace(/\s/g, '').replace(',', '.').replace('\u2212', '-') || NaN), bad = !(x >= f[1] && x <= f[2]);
      $(k).setAttribute('aria-invalid', bad);
      if (bad && !problem) problem = 'Enter ' + f[0] + ' from ' + (f[1] || 0) + ' to ' + (f[2] >= 10000 ? '100,000' : f[2]) + (f[3] ? ' ' + f[3] : '') + '.';
    }
    if (!problem) {
      var r = M.link({ id: id, mbit: v['c-mbit'], ber: Number($('c-ber').value), code: Number($('c-code').value), gain: v['c-gain'], nf: v['c-nf'], rolloff: v['c-roll'] });
      if (r.need < r.limit) problem = 'No code can do that. At this data rate and bandwidth, the Shannon limit allows a coding gain of up to ' + fix(Math.floor((r.need + v['c-gain'] - r.limit) * 10) / 10, 1) + ' dB.';
      else {
        $('c-verdict').textContent = 'A ' + hertz(r.mhz) + ' channel, and at least ' + fix(r.dbm, 1) + ' dBm at the receiver.';
        $('c-bw').textContent = hertz(r.mhz);
        var s = r.symbols * 1e6;
        $('c-sym').textContent = (s >= 1e9 ? sig(s / 1e9) + ' billion' : s >= 1e6 ? sig(s / 1e6) + ' million' : sig(s)) + ' a second';
        $('c-snr').textContent = fix(r.snr, 1) + ' dB, in that bandwidth';
        $('c-ebn0').textContent = fix(r.need, 1) + ' dB';
        $('c-dbm').textContent = fix(r.dbm, 1) + ' dBm';
        $('c-gap').textContent = fix(r.need - r.limit, 1) + ' dB';
      }
    }
    $('size-problem').textContent = problem;
    $('size-out').hidden = !!problem;
  }
  $('size-form').addEventListener('input', size);
  $('size-form').addEventListener('submit', function (e) { e.preventDefault(); });
  size();
})();
