// Calculator for frequency selective surfaces on FSS.html. The solver is in fss-surface.js and the shapes are in fss-shape.js.
(function () {
  'use strict';
  var A = window.FssSurface, S = window.FssShape, $ = function (id) { return document.getElementById(id); }, RAD = Math.PI / 180;
  var USUAL = { 'RO4003C': [0.203, 0.305, 0.406, 0.508, 0.813, 1.524], 'RO4350B': [0.168, 0.254, 0.338, 0.508, 0.762, 1.524], 'RT/duroid 5880': [0.127, 0.254, 0.381, 0.508, 0.787, 1.575], 'RO3003': [0.13, 0.25, 0.5, 0.75, 1.52], 'Polyimide film': [0.05, 0.075, 0.125], 'FR-4': [0.2, 0.4, 0.8, 1, 1.6] };       // boards you can buy (mm)
  var EXAMPLES = {
    block: { freq: '10', kind: 'block', shape: 'loop', lattice: 'square', p: '', board: 'RO4003C', sides: 'back', layers: '1', theta: '30', other: '22' },
    radome: { freq: '10', kind: 'pass', shape: 'ring', lattice: 'triangle', p: '', board: 'RO4003C', sides: 'back', layers: '2', theta: '45', other: '5' },
    sub: { freq: '12', kind: 'block', shape: 'jerusalem', lattice: 'square', p: '8', board: 'Polyimide film', sides: 'back', layers: '1', theta: '20', other: '4' }
  };
  var own = { p: false, d: false, w: false, h: false, gap: false };             // sizes typed by the user are no longer worked out
  var design = null, viewer = null, timer = 0, job = 0;

  // ---------- waves ----------

  // Where a wave meets the surface (x, z), its angle, how long its ribbons are, wavelength, phase at the start, and what the surface does to it: the parts that are
  // reflected (r) and passed (t), as [size, phase]. Returns ribbons with an arrow at the end of those that leave. The electric field lies in the plane of the drawing (TM)
  function wave(o) {
    var s = Math.sin(o.angle * RAD), c = Math.cos(o.angle * RAD), K = 2 * Math.PI / o.length, out = [], x = o.angle < 12 ? 0.86 * o.wide : 0, turn = o.phase - K * o.path;         // near straight ahead, the wave comes and goes side by side
    out.push(S.ribbon({ a: [o.x - x - s * o.path, o.top + c * o.path, o.z], b: [o.x - x, o.top, o.z], e: [c, s, 0], size: o.size, length: o.length, turn: o.phase, wide: o.wide }));
    [[o.r, [s, c], o.top, [c, -s], x], [o.t, [s, -c], o.low, [c, s], -x]].forEach(function (q) {
      if (q[0][0] < 0.2) { out.push(null, null); return; }                       // less than 4% of the power: too weak to be drawn
      var wide = o.wide * (0.3 + 0.7 * q[0][0]), a = [o.x + q[4], q[2], o.z], end = o.leave, b = [a[0] + q[1][0] * end, a[1] + q[1][1] * end, o.z], f = [a[0] + q[1][0] * (end + 1.1 * wide), a[1] + q[1][1] * (end + 1.1 * wide), o.z];
      out.push(S.ribbon({ a: a, b: b, e: [q[3][0], q[3][1], 0], size: o.size * q[0][0], length: o.length, turn: turn + q[0][1], wide: wide }), S.tip(a, f, 0.42 * wide, 1.15 * wide));
    });
    return out;
  }
  var NOTHING = { pos: new Float32Array(0), normals: new Float32Array(0) };
  function part(m, material) { m = m || NOTHING; return { pos: m.pos, normals: m.normals, material: material }; }

  // ---------- the surface at the top of the page: 10 GHz comes back, 22 GHz passes ----------

  (function () {
    var el = $('fss'), v = window.AntennaViewer.create(el);
    if (!v) return;                                 // the picture stays in place
    var d = { shape: 'loop', holes: false, lattice: 'square', p: 7.083, d: 6.374, w: 0.51, front: [], back: [[3.55, 0.0027, 0.508]], layers: 1, gap: null, foam: 1 }, W = 12 * d.p, m = S.surface(A, d, W, W, 1), n = m.parts.length, tag = document.createElement('span'), clock = 0, before = 0, paused = false, seen = true, running = false;
    // frequency, place, and what the solver gives for it at 30 degrees (TM): reflected and passed, size and phase
    var WAVES = [{ f: 10, x: 19, r: [0.9985, 180 * RAD], t: [0.0087, 0], material: 'amber' }, { f: 22, x: -19, r: [0, 0], t: [0.994, -16 * RAD], material: 'light' }];
    function ribbons(w) { return wave({ x: w.x, z: 0, top: m.top + 0.3, low: m.low - 0.3, angle: 30, path: 80, leave: 66, length: A.C0 / w.f, phase: 2 * Math.PI * w.f / A.C0 * 19 * clock, size: 6.5, wide: 9, r: w.r, t: w.t }); }
    function all() { return WAVES.map(function (w) { return ribbons(w); }); }
    el.viewer = v;
    var side = W / 2;
    v.setParts(all().reduce(function (list, r, i) { return list.concat(r.map(function (q) { return part(q, WAVES[i].material); })); }, m.parts), [{ a: [-side, 0, side], b: [side, 0, side], o: [0, 0, 9], t: '85' }], [[-62, -64, -43], [62, 76, 43]]);
    function show() {
      all().forEach(function (r, i) { r.forEach(function (q, k) { if (q && (k === 0 || k % 2)) v.replace(n + 5 * i + k, q.pos, q.normals); }); });      // the arrows stay where they are
      v.draw();
    }
    function step(time) {
      if (paused || !seen) { running = false; before = 0; return; }
      requestAnimationFrame(step);
      if (before && time - before < 24) return;     // 30 to 40 pictures per second are enough
      if (before) clock += Math.min(100, time - before) / 1000;
      before = time;
      show();
    }
    function go() { if (!running && !paused && seen) { running = true; requestAnimationFrame(step); } }
    v.tap = function () {
      paused = !paused;
      tag.style.display = paused ? '' : 'none';
      v.canvas.title = paused ? 'Click to go on' : 'Click to pause';
      go();
    };
    tag.textContent = 'Paused. Click to go on.';
    tag.style.cssText = 'position:absolute;left:0;top:0;padding:0.2em 0.6em;background:#142d72;color:#fff;display:none;pointer-events:none';
    el.appendChild(tag);
    v.canvas.title = 'Click to pause';
    show();
    if (window.IntersectionObserver) new IntersectionObserver(function (e) { seen = e[e.length - 1].isIntersecting; go(); }).observe(el);
    go();                                           // it moves on every device, also on one that asks for less motion: a click stops it
  })();

  // ---------- solver ----------

  // The solver runs in a background thread and answers in two parts. A new question stops the one before. Where threads are not possible, it runs here
  var worker = null, busy = false;
  function ask(o, got) {
    var id = ++job;
    function receive(r) { if (id !== job) return; if (r.last) busy = false; got(r); }
    function here() { setTimeout(function () { if (id === job) A.work(o, receive); }, 30); }
    if (worker && busy) { worker.terminate(); worker = null; }
    if (worker === null) { try { worker = new Worker('assets/fss-surface.js?v=1'); } catch (e) { worker = false; } }
    if (!worker) { here(); return; }
    busy = true;
    worker.onmessage = function (e) { if (e.data.id === id) receive(e.data.result); };
    worker.onerror = function () { worker = false; here(); };
    worker.postMessage({ id: id, o: o });
  }

  // ---------- form ----------

  Object.keys(own).forEach(function (id) { $(id).addEventListener('input', function () { own[id] = $(id).value.trim() !== ''; later(); }); });
  ['freq', 'eps', 'tan', 'foam', 'other'].forEach(function (id) { $(id).addEventListener('input', later); });
  ['kind', 'shape', 'lattice', 'layers', 'sides'].forEach(function (id) { $(id).addEventListener('change', function () { if (id === 'shape' || id === 'lattice') own.p = own.d = own.w = false; update(); }); });
  $('board').addEventListener('change', function () {
    var b = A.BOARDS[$('board').value];
    if (b) { $('eps').value = b[0]; $('tan').value = b[1]; }
    own.h = false; update();
  });
  $('theta').addEventListener('input', function () { $('theta-out').textContent = $('theta').value + '°'; later(); });
  ['width', 'height'].forEach(function (id) { $(id).addEventListener('input', function () { if (design) panel(); }); });
  $('fss-form').addEventListener('submit', function (e) { e.preventDefault(); update(); });
  document.querySelectorAll('[data-example]').forEach(function (b) {
    b.addEventListener('click', function () {
      var x = EXAMPLES[b.getAttribute('data-example')], k;
      for (k in x) $(k).value = x[k];
      for (k in own) own[k] = k === 'p' && x.p !== '';
      $('eps').value = A.BOARDS[x.board][0]; $('tan').value = A.BOARDS[x.board][1]; $('foam').value = '1'; $('theta-out').textContent = x.theta + '°';
      update();
    });
  });
  $('dxf').addEventListener('click', function () { save(S.dxf(A, design, number('width'), number('height')), 'image/vnd.dxf', '.dxf'); });
  $('csv').addEventListener('click', function () { save(S.curves(design.straight, design.slant, design.angle), 'text/csv', '.csv'); });
  update();

  function number(id) { return parseFloat(String($(id).value).replace(',', '.')); }
  function later() { clearTimeout(timer); timer = setTimeout(update, 450); }
  function minus(v, k) { var t = v.toFixed(k); return (Number(t) === 0 ? t.replace('-', '') : t).replace('-', '\u2212'); }
  function mm(v) { return String(Number(v.toFixed(v < 10 ? 3 : 2))) + ' mm'; }
  function short(v) { return String(Number(v.toPrecision(3))); }

  function update() {
    clearTimeout(timer);
    var f = number('freq'), lam = A.C0 / f, name = $('board').value, none = $('sides').value === 'none', two = $('layers').value === '2', strips = !!A.STRIPS[$('shape').value], holes = $('kind').value === 'pass', problem = '', o = null;
    $('f-eps').hidden = $('f-tan').hidden = none || !!A.BOARDS[name];
    $('f-board').hidden = $('f-h').hidden = none;
    $('f-gap').hidden = $('f-foam').hidden = !two;
    $('f-w').hidden = !strips;
    $('w-name').textContent = holes ? 'Width of the slots (mm)' : 'Width of the strips (mm)';
    if (!(f >= 0.3 && f <= 110)) problem = 'Enter a frequency from 0.3 to 110 GHz.';
    else {
      var list = USUAL[name] || [];
      if (!own.h) $('h').value = list.length ? list.reduce(function (a, b) { return Math.abs(Math.log(b / 0.017 / lam)) < Math.abs(Math.log(a / 0.017 / lam)) ? b : a; }) : Number((0.017 * lam).toPrecision(2));
      $('h-help').textContent = list.length ? 'You can buy ' + list.join(', ') + ' mm.' : '';
      if (!own.gap) $('gap').value = Number((lam / Math.sqrt(number('foam') >= 1 ? number('foam') : 1) / 4).toFixed(2));
      var eps = number('eps'), tan = number('tan'), h = number('h'), foam = number('foam'), gap = number('gap'), other = $('other').value.trim() === '' ? null : number('other'), most = lam / Math.sqrt(eps >= 1 ? eps : 1), size = {};
      ['p', 'd', 'w'].forEach(function (id) { size[id] = own[id] && (id !== 'w' || strips) ? number(id) : null; });
      if (!none && !(eps >= 1 && eps <= 13)) problem = 'Enter a dielectric constant from 1 to 13.';
      else if (!none && !(tan >= 0 && tan <= 0.1)) problem = 'Enter a loss tangent from 0 to 0.1.';
      else if (!none && !(h > 0 && h <= most)) problem = 'Enter a board thickness up to ' + short(most) + ' mm at this frequency.';
      else if (two && !(foam >= 1 && foam <= 4)) problem = 'Enter a dielectric constant between the layers from 1 to 4.';
      else if (two && !(gap >= 0.02 * lam && gap <= 2 * lam)) problem = 'Enter a distance of the layers from ' + short(0.02 * lam) + ' to ' + short(2 * lam) + ' mm.';
      else if (other !== null && !(other >= 0.1 && other <= 200)) problem = 'Enter a second frequency from 0.1 to 200 GHz, or leave the field empty.';
      else if (['p', 'd', 'w'].some(function (id) { return size[id] !== null && !(size[id] > 0 && size[id] < 2 * lam); })) problem = 'Enter sizes up to ' + short(2 * lam) + ' mm at this frequency, or leave them empty.';
      else if (size.w !== null && size.w < 0.002 * lam) problem = 'The strips must be at least ' + short(0.002 * lam) + ' mm wide at this frequency.';
      var board = none ? [] : [[eps, tan, h]];
      o = { freq: f, shape: $('shape').value, holes: holes, lattice: $('lattice').value, p: size.p, d: size.d, w: size.w, back: board, front: $('sides').value === 'both' ? board : [], layers: two ? 2 : 1, gap: two ? gap : null, foam: foam, theta: number('theta'), other: other };
    }
    $('fss-problem').textContent = problem;
    if (problem) { job++; $('fss-out').hidden = true; $('o-state').textContent = ''; return; }
    var wait = setTimeout(function () { $('o-state').textContent = 'Working out the sizes…'; }, 120), first = true;
    $('fss-out').setAttribute('aria-busy', 'true'); $('fss-out').style.opacity = design ? 0.55 : 1;
    ask(o, function (r) {
      clearTimeout(wait);
      $('fss-out').style.opacity = 1; $('fss-out').removeAttribute('aria-busy');
      if (r.problem) { $('o-state').textContent = ''; $('fss-problem').textContent = r.problem; $('fss-out').hidden = true; return; }
      if (first) { first = false; $('o-state').textContent = 'Working out the other angles…'; show(o, r); late(0.3); } else { $('o-state').textContent = ''; more(o, r); late(1); }
    });
  }

  // ---------- results ----------

  // The parts that come second: faint while they still show the design before
  function late(v) { document.querySelectorAll('[data-late]').forEach(function (e) { e.style.opacity = v; }); }

  function low(v, lo, hi) { return Math.min(Math.max(v, lo - (hi - lo)), hi + (hi - lo)); }
  function chart(id, x, xName, yName, unit, lo, hi, series) {
    window.AntennaChart($(id), { x: x.map(function (v) { return Number(v.toFixed(3)); }), xLabel: xName, yLabel: yName, unit: unit, yMin: lo, yMax: hi, series: series.map(function (s) { return { name: s[0], y: s[1].map(function (v) { return low(v, lo, hi); }), dash: s[2] }; }) });
  }
  function two(id, te, tm) { $(id + '-te').textContent = minus(te, 2); $(id + '-tm').textContent = minus(tm, 2); }

  function show(o, r) {
    var piece = o.holes ? 'hole' : 'piece', at = o.theta ? ' at ' + o.theta + '°' : ' straight ahead', k = o.freq < 30 ? 2 : 1;
    design = { shape: o.shape, holes: o.holes, lattice: o.lattice, p: r.p, d: r.d, w: r.w, front: o.front, back: o.back, layers: o.layers, gap: r.gap, foam: o.foam, freq: o.freq, theta: o.theta, straight: r.straight, slant: r.slant, angle: r.angle };
    ['p', 'd', 'w'].forEach(function (id) { if (!own[id]) $(id).value = id === 'w' && !A.STRIPS[o.shape] ? '' : r[id]; });
    $('fss-out').hidden = false;
    $('s-p').textContent = mm(r.p) + ' (' + (r.p / r.lam).toFixed(2) + ' wavelengths)';
    $('s-d-name').textContent = o.shape === 'tripole' ? 'Circle through the ends' : 'Size of a ' + piece;
    $('s-d').textContent = mm(r.d);
    $('s-w-row').hidden = !A.STRIPS[o.shape];
    $('s-w-name').textContent = o.holes ? 'Width of the slots' : 'Width of the strips';
    $('s-w').textContent = mm(r.w);
    $('s-gap').textContent = mm(r.apart);
    $('s-board').textContent = !o.back.length ? 'none' : o.back[0][2] + ' mm, ' + (o.front.length ? 'on both sides' : 'behind the metal');
    $('s-layer-row').hidden = o.layers !== 2;
    if (o.layers === 2) $('s-layer').textContent = 'the same panel turned over, ' + mm(r.gap) + ' behind';
    $('s-metal').textContent = Math.round(100 * r.metal) + '%';
    var h = r.here;
    $('r-name').textContent = 'At ' + o.freq + ' GHz' + (o.theta ? ' and ' + o.theta + '°' : ', straight ahead');
    two('r-pass', h.te, h.tm); two('r-back', h.rte, h.rtm);
    $('r-lost').textContent = (100 * Math.max(0, h.lost)).toFixed(1) + '%';
    $('r-axial').textContent = (o.holes ? h.behind : h.after).toFixed(2) + ' dB ' + (o.holes ? 'behind the surface' : 'after the reflection');
    $('r-second').textContent = 'from ' + r.second.toFixed(1) + ' GHz on' + at;
    $('r-tolerance').textContent = '…';
    $('other-box').hidden = !r.other;
    if (r.other) {
      $('q-name').textContent = 'At ' + o.other + ' GHz' + (o.theta ? ' and ' + o.theta + '°' : ', straight ahead');
      two('q-pass', r.other.te, r.other.tm); two('q-back', r.other.rte, r.other.rtm);
      $('q-axial').textContent = (o.holes ? r.other.after : r.other.behind).toFixed(2) + ' dB ' + (o.holes ? 'after the reflection' : 'behind the surface');
      $('q-note').textContent = o.other >= r.second ? 'Above ' + r.second.toFixed(1) + ' GHz, a part of the wave also leaves in other directions.' : '';
    }
    $('c-slant').textContent = 'What passes at ' + r.angle + '°';
    if (r.slant) chart('fss-slant', r.slant.f, 'Frequency (GHz)', 'Passes', 'dB', -40, 0, [['TE', r.slant.te], ['TM', r.slant.tm, true]]); else $('fss-slant').textContent = 'At this angle, a second beam appears below ' + o.freq + ' GHz.';
    chart('fss-straight', r.straight.f, 'Frequency (GHz)', 'Power', 'dB', -40, 0, [['passes', r.straight.tm], ['is reflected', r.straight.rtm, true]]);
    scene(o, r);
    panel();
  }

  // The second part: all angles
  function more(o, r) {
    var k = o.freq < 30 ? 2 : 1, x = r.angles.map(function (a) { return a.theta; }), worst = Math.min.apply(null, r.angles.map(function (a) { return Math.min(a.te, a.tm); })), body = $('bands');
    function edge(b) { return !b ? 'none' : b.lo && b.hi ? b.lo.toFixed(k) + '\u2013' + b.hi.toFixed(k) : b.hi ? 'up to ' + b.hi.toFixed(k) : b.lo ? 'from ' + b.lo.toFixed(k) : 'all'; }
    body.textContent = '';
    $('b-note').textContent = o.holes ? 'Less than 3 dB more loss than at its best.' : 'Blocked by more than 10 dB.';
    r.rows.forEach(function (q) {
      var row = document.createElement('tr'), cells = [q.theta + '°'].concat(q.beam ? ['second beam'] : [edge(q.te), edge(q.tm)]);
      cells.forEach(function (t, i) { var c = document.createElement(i ? 'td' : 'th'); if (!i) c.scope = 'row'; if (q.beam && i) c.colSpan = 2; if (i) c.style.whiteSpace = 'nowrap'; c.textContent = t; row.appendChild(c); });
      body.appendChild(row);
    });
    $('r-tolerance').textContent = r.tolerance === null ? 'not known' : 'moves the band by ' + (r.tolerance >= 0.05 ? '+' : '') + minus(r.tolerance, 1) + '%';
    $('c-angle').textContent = 'What passes at ' + o.freq + ' GHz';
    chart('fss-angle', x, 'Angle from straight ahead (°)', 'Passes', 'dB', o.holes ? Math.min(-3, Math.max(-20, Math.floor(worst))) : -50, 0, [['TE', r.angles.map(function (a) { return a.te; })], ['TM', r.angles.map(function (a) { return a.tm; }), true]]);
    var one = [[o.freq + ' GHz, ' + (o.holes ? 'behind it' : 'reflected'), r.angles.map(function (a) { return o.holes ? a.behind : a.after; })]];
    if (r.far.length) one.push([o.other + ' GHz, ' + (o.holes ? 'reflected' : 'behind it'), r.far.slice(0, x.length).map(function (a) { return o.holes ? a.after : a.behind; }), true]);
    chart('fss-axial', x, 'Angle from straight ahead (°)', 'Axial ratio', 'dB', 0, 6, one);
  }

  // How many pieces fit on the panel for the drawing
  function panel() {
    var W = number('width'), H = number('height'), row = design.p * (design.lattice === 'square' ? 1 : Math.sqrt(3) / 2), ok = W > 0 && H > 0 && W <= 2000 && H <= 2000 && W * H / design.p / row <= S.LARGEST, n = ok ? S.places(A, design, W, H).length : 0;
    $('dxf').disabled = !n;
    $('panel-note').textContent = !ok ? 'Enter a smaller panel for the drawing.' : n ? n + (design.holes ? ' holes' : ' pieces') + ' fit on it.' : 'The panel is too small.';
  }

  // ---------- 3D view ----------

  function scene(o, r) {
    if (!viewer && $('fss-stage').style.display !== 'none') { viewer = window.AntennaViewer.create($('fss-view')); if (!viewer) $('fss-stage').style.display = 'none'; }
    if (!viewer) return;
    var row = design.lattice === 'square' ? 1 : Math.sqrt(3) / 2, W = 8.01 * design.p, k = 112 / W, m = S.surface(A, design, W, W, k), list = m.parts, side = 56, z = 0;
    function amp(db) { return Math.pow(10, db / 20); }
    function add(f, h, x, material) { list = list.concat(wave({ x: x, z: z, top: m.top * k + 0.6, low: m.low * k - 0.6, angle: o.theta, path: 96, leave: 72, length: A.C0 / f * k, phase: 0.6, size: 8, wide: 11, r: [amp(h.rtm), Math.PI], t: [amp(h.tm), 0] }).filter(function (q) { return q; }).map(function (q) { return part(q, material); })); }
    var both = r.other && o.other < r.second;
    add(o.freq, r.here, both ? 24 : 0, 'amber');
    if (both) add(o.other, r.other, -24, 'light');
    viewer.setParts(list, [{ a: [-side, 0, side], b: [side, 0, side], o: [0, 0, 12], t: String(Number(W.toFixed(W < 20 ? 1 : 0))) }], [[-72, Math.min(-78, m.low * k - 20), -58], [72, 96, 58]]);
    $('scene-note').textContent = 'A part of the surface, ' + Number(W.toFixed(W < 100 ? 1 : 0)) + ' mm wide, with the waves at the same scale. Gold: ' + o.freq + ' GHz' + (both ? '. White: ' + o.other + ' GHz' : '') + '.';
  }

  // ---------- files ----------

  function save(data, type, end) {
    var a = document.createElement('a'), url = URL.createObjectURL(new Blob([data], { type: type }));
    a.href = url;
    a.download = 'fss-' + design.shape + '-' + design.freq + 'ghz' + end;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
  }
})();
