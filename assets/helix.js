// Helical antenna calculator on HELIX.html. The solver is in helix-antenna.js and the shapes are in helix-shape.js.
(function () {
  'use strict';
  var H = window.HelixAntenna, S = window.HelixShape, $ = function (id) { return document.getElementById(id); };
  var viewer = null, scale = 1, antenna = null, job = 0, timer = 0, worker = null, stop = function () {}, last = null;
  var own = { wire: false, plate: false };         // sizes typed by the user do not follow the frequency any more

  // ---------- the model at the top of the page ----------

  (function () {
    var d = H.sizes({ f: 2.4, turns: 8, pitch: 13, hand: 0, wire: 1.5, plate: 100, cup: 0 }), v = window.AntennaViewer.create($('helix'));
    if (!v) return;                                 // the picture stays in place
    d.strip = [28.5, 5.3];
    v.setParts(parts(d, 1, 24), [
      { a: [50, 0, 0], b: [50, 0, d.height], o: [9, 0, 0], t: d.height.toFixed(0) },
      { a: [0, -50, 0], b: [0, 50, 0], o: [0, 0, -14], t: '100' },
      { a: [0, -d.diameter / 2, d.height], b: [0, d.diameter / 2, d.height], o: [0, 0, 14], t: d.diameter.toFixed(1) }
    ]);
    new ResizeObserver(function () { fit(v, d, 1); }).observe($('helix'));
  })();

  // ---------- calculator ----------

  ['freq', 'turns', 'wire', 'plate', 'cup', 'pitch'].forEach(function (id) { $(id).addEventListener('input', function () { if (id in own) own[id] = $(id).value.trim() !== ''; later(); }); });
  $('hand').addEventListener('change', later);
  $('helix-form').addEventListener('submit', function (e) { e.preventDefault(); update(); });
  $('stl').addEventListener('click', function () { save(join(parts(antenna, 1, 32).map(function (p) { return p.pos; })), ''); });
  $('holder').addEventListener('click', function () { save(S.holder(antenna).mesh, '-holder'); });
  update();

  function number(id) { return parseFloat(String($(id).value).replace(',', '.')); }
  function later() { clearTimeout(timer); timer = setTimeout(update, 250); }

  // Limits with two figures, rounded inwards
  function limits(range, lam) {
    return range.map(function (v, i) { v *= lam; if (!v) return 0; var p = Math.pow(10, Math.floor(Math.log(v) / Math.LN10) - 1); return Number(((i ? Math.floor(v / p + 1e-9) : Math.ceil(v / p - 1e-9)) * p).toPrecision(2)); });
  }

  function update() {
    clearTimeout(timer);
    var R = H.RANGE, f = number('freq'), o = { f: f, hand: Number($('hand').value) }, problem = '', lam = H.C0 / f;
    if (!(f >= R.freq[0] && f <= R.freq[1])) problem = 'Enter a frequency from ' + R.freq[0] + ' to ' + R.freq[1] + ' GHz.';
    else {
      var u = H.usual(f);
      ['wire', 'plate'].forEach(function (id) { if (!own[id]) $(id).value = u[id]; });
      ['turns', 'pitch', 'wire', 'plate', 'cup'].forEach(function (id) { o[id] = number(id); });
      var w = limits(R.wire, lam), p = limits(R.plate, lam), c = limits(R.cup, lam);
      if (!(o.turns >= R.turns[0] && o.turns <= R.turns[1] && o.turns === Math.round(o.turns))) problem = 'Enter ' + R.turns[0] + ' to ' + R.turns[1] + ' turns.';
      else if (!(o.wire >= w[0] && o.wire <= w[1])) problem = 'Enter a wire diameter from ' + w[0] + ' to ' + w[1] + ' mm at this frequency.';
      else if (!(o.plate >= p[0] && o.plate <= p[1])) problem = 'Enter a ground plane diameter from ' + p[0] + ' to ' + p[1] + ' mm at this frequency.';
      else if (!(o.cup >= c[0] && o.cup <= c[1])) problem = 'Enter a rim height from 0 to ' + c[1] + ' mm at this frequency.';
      else if (!(o.pitch >= R.pitch[0] && o.pitch <= R.pitch[1])) problem = 'Enter a pitch angle from ' + R.pitch[0] + ' to ' + R.pitch[1] + '°.';
    }
    $('helix-problem').textContent = problem;
    job++; stop();
    if (problem) { $('helix-out').hidden = true; if (worker) { worker.terminate(); worker = null; } return; }
    start(o);
  }

  // The solver runs in a background thread. Where that is not possible, it runs here in small steps
  function start(o) {
    var id = job;
    last = o;
    $('o-state').textContent = 'Working out the currents on the antenna…';
    if (worker === null) {
      try {
        worker = new Worker('assets/helix-antenna.js?v=1');
        worker.onmessage = function (e) { receive(e.data); };
        worker.onerror = function () { worker = false; if (last) here(last, job); };
      } catch (e) { worker = false; }
    }
    if (worker) worker.postMessage({ id: id, o: o }); else here(o, id);
  }
  function here(o, id) { stop(); stop = H.run(o, function (m) { m.id = id; receive(m); }); }

  function receive(m) {
    if (m.id !== job) return;
    if (m.kind === 'sizes') sizes(m.d);
    else if (m.kind === 'result') result(m.d, m.sum, m.cut);
    else curves(m.d, m.rows, m.done);
  }

  function mm(v) { return v >= 1000 ? (v / 1000).toFixed(2) + ' m' : v.toFixed(v < 20 ? 2 : v < 200 ? 1 : 0) + ' mm'; }
  function minus(v, k) { return v.toFixed(k).replace('-', '\u2212'); }

  function sizes(d) {
    var r = d.diameter / 2;
    antenna = d;
    $('helix-out').hidden = false;
    $('s-d').textContent = mm(d.diameter);
    $('s-t').textContent = mm(d.diameter - d.wire);
    $('s-s').textContent = mm(d.spacing);
    $('s-l').textContent = mm(d.length);
    $('s-h').textContent = mm(d.height);
    $('s-r').textContent = mm(r) + ' from the middle, ' + mm(d.hole) + ' wide';
    $('s-m').textContent = mm(d.strip[0]).replace(' mm', '') + ' × ' + mm(d.strip[1]);
    $('s-e').textContent = mm(d.start);
    ['r-g', 'r-b', 'r-a', 'r-k', 'r-s', 'r-1', 'r-3', 'r-10'].forEach(function (id) { $(id).textContent = '…'; });

    var can = d.diameter >= S.SMALLEST, holder = can ? S.holder(d) : null;
    $('holder').style.display = can ? '' : 'none';
    $('s-note').textContent = 'The helix diameter is measured to the middle of the wire. ' + (can ? 'The holder is ' + mm(holder.height) + ' long and lies flat for printing.' + (holder.height > 250 ? ' If that is too long for your printer, split it, or cut it from plastic sheet with the DXF file of the Python tool.' : '') + (holder.foot ? '' : ' At this size it has no foot, so glue it to the ground plane.') : 'Below ' + S.SMALLEST + ' mm diameter the holder would be too fine to print.');
    if (!viewer) {
      viewer = window.AntennaViewer.create($('helix-view'));
      if (viewer) new ResizeObserver(function () { fit(viewer, antenna, scale); }).observe($('helix-view'));
    }
    if (!viewer) { $('helix-stage').hidden = true; return; }
    // Drawn in a size that suits the viewer, whatever the frequency
    var k = scale = 200 / Math.max(d.height, d.plate), P = d.plate / 2 * k, L = d.height * k;
    viewer.setParts(parts(d, k, d.turns > 10 ? 20 : 26), [{ a: [P, 0, 0], b: [P, 0, L], o: [12, 0, 0], t: mm(d.height).replace(' mm', '') }, { a: [0, -P, 0], b: [0, P, 0], o: [0, 0, -14], t: String(d.plate) }]);
    fit(viewer, d, k);
  }

  function result(d, s, cut) {
    $('r-g').textContent = s.gain.toFixed(1) + ' dBic';
    $('r-b').textContent = Math.round(s.beamwidth) + '°';
    $('r-a').textContent = s.axial.toFixed(1) + ' dB';
    $('r-k').textContent = Math.round(-s.back) + ' dB below the main beam';
    $('r-s').textContent = minus(s.s11, 0) + ' dB';
    $('o-state').textContent = 'Working out the curves over frequency…';
    var top = Math.ceil((s.gain + 1) / 5) * 5, names = ['right-hand circular', 'left-hand circular'];
    window.AntennaChart($('helix-pattern'), { x: cut.x, xLabel: 'Angle from the axis (°)', yLabel: 'Gain', unit: 'dBic', yMin: top - 40, yMax: top, series: [{ name: names[d.hand], y: cut.co }, { name: names[1 - d.hand], y: cut.cross, dash: true }] });
    antenna.sum = s;
  }

  function curves(d, rows, done) {
    var n = d.f < 1 ? 3 : 2, x = rows.map(function (r) { return Number(r.f.toFixed(4)); }), top = Math.ceil(Math.max.apply(null, rows.map(function (r) { return r.gain; })) + 0.5);
    function range(key, level, above) {
      var b = H.band(rows, d.f, key, level, above);
      return !b ? 'not at this frequency' : (b[0] ? b[0].toFixed(n) : '<' + rows[0].f.toFixed(n)) + ' to ' + (b[1] ? b[1].toFixed(n) : '>' + rows[rows.length - 1].f.toFixed(n)) + ' GHz';
    }
    function chart(id, name, unit, key, lo, hi) { window.AntennaChart($(id), { x: x, xLabel: 'Frequency (GHz)', yLabel: name, unit: unit, yMin: lo, yMax: hi, series: [{ name: name, y: rows.map(function (r) { return Math.min(Math.max(r[key], lo - (hi - lo)), hi + (hi - lo)); }) }] }); }
    $('r-1').textContent = range('gain', antenna.sum.gain - 1, true);
    $('r-3').textContent = range('axial', 3, false);
    $('r-10').textContent = range('s11', -10, false);
    chart('helix-gain', 'Gain', 'dBic', 'gain', top - 10, top);
    chart('helix-axial', 'Axial ratio', 'dB', 'axial', 0, 6);
    chart('helix-s11', 'S11', 'dB', 's11', -40, 0);
    if (done) $('o-state').textContent = '';
  }

  // ---------- drawing and files ----------

  function parts(d, k, steps) {
    return [[S.wire(d, steps, 16), 'copper'], [S.strip(d, 16), 'gold'], [S.plate(d, 72), 'steel']].map(function (p) {
      if (k !== 1) for (var i = 0; i < p[0].length; i++) p[0][i] *= k;
      return { pos: p[0], material: p[1] };
    });
  }

  // The viewer leaves room for turning a part to any side. This one is long and thin, so it can be drawn larger than that
  function fit(v, d, k) {
    var el = v.el, a = el.clientWidth / el.clientHeight, R = v.camera(), C = v.center, x = 0, y = 0, P = d.plate / 2 * k, q = (d.diameter / 2 + d.wire) * k;
    if (!C || !(a > 0)) return;
    for (var i = 0; i < 24; i++) [[P, -d.sheet * k], [P, d.cup * k], [q, d.height * k]].forEach(function (c) {
      var p = [c[0] * Math.cos(i * Math.PI / 12) - C[0], c[0] * Math.sin(i * Math.PI / 12) - C[1], c[1] - C[2]];
      x = Math.max(x, Math.abs(R[0][0] * p[0] + R[0][1] * p[1] + R[0][2] * p[2])); y = Math.max(y, Math.abs(R[1][0] * p[0] + R[1][1] * p[1] + R[1][2] * p[2]));
    });
    v.zoom = Math.max(1, Math.min(1.7, v.radius * 1.12 / (1.22 * Math.min(1, a) * Math.max(y, x / a))));
    v.draw();
  }

  function join(list) {
    var out = new Float32Array(list.reduce(function (n, p) { return n + p.length; }, 0)), o = 0;
    list.forEach(function (p) { out.set(p, o); o += p.length; });
    return out;
  }

  // Binary STL
  function save(mesh, end) {
    var n = mesh.length / 9, v = new DataView(new ArrayBuffer(84 + n * 50)), a = document.createElement('a'), url;
    v.setUint32(80, n, true);
    for (var i = 0; i < n; i++) for (var j = 0; j < 9; j++) v.setFloat32(84 + i * 50 + 12 + j * 4, mesh[i * 9 + j], true);
    url = URL.createObjectURL(new Blob([v.buffer], { type: 'model/stl' }));
    a.href = url;
    a.download = 'helix-' + antenna.f + 'ghz-' + antenna.turns + '-turns' + end + '.stl';
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
  }
})();
