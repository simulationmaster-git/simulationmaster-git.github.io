// Yagi antenna calculator on YAGI.html. The solver is in yagi-antenna.js and the shapes are in yagi-shape.js.
(function () {
  'use strict';
  var Y = window.YagiAntenna, S = window.YagiShape, $ = function (id) { return document.getElementById(id); };
  var viewer = null, scale = 1, antenna = null, timer = 0, job = 0;
  var own = { rod: false, boom: false };          // sizes typed by the user do not follow the frequency any more

  // ---------- the model at the top of the page ----------

  (function () {
    var d = Y.design({ f: 437, n: 7, rod: 4, mount: 0, boom: 15 }), v = window.AntennaViewer.create($('yagi')), h = d.cut[0] / 2, end = d.x[d.x.length - 1];
    if (!v) return;                                 // the picture stays in place
    $('yagi').viewer = v;
    var dims = [
      { a: [-d.end, 0, h], b: [end + d.end, 0, h], o: [0, -40, 70], t: d.length.toFixed(0) },
      { a: [0, 0, -h], b: [0, 0, h], o: [-80, 0, 0], t: d.cut[0].toFixed(0) },
      { a: [end, 0, -d.cut[6] / 2], b: [end, 0, d.cut[6] / 2], o: [80, 0, 0], t: d.cut[6].toFixed(0) }
    ];
    v.setParts(parts(d, 1), dims);
    follow(v, function () { return points(d, 1, v.showDims ? dims : []); });
  })();

  // ---------- calculator ----------

  ['freq', 'rods', 'rod', 'boom'].forEach(function (id) { $(id).addEventListener('input', function () { if (id in own) own[id] = $(id).value.trim() !== ''; later(); }); });
  $('mount').addEventListener('change', later);
  $('yagi-form').addEventListener('submit', function (e) { e.preventDefault(); update(); });
  $('stl').addEventListener('click', function () { var d = antenna; save(stl(join(bodies(d).map(function (p) { return p[0]; }))), 'model/stl', '.stl'); });
  $('holders').addEventListener('click', function () { save(stl(S.holders(antenna)), 'model/stl', '-holders.stl'); });
  $('list').addEventListener('click', function () { save(list(antenna), 'text/csv', '-cutting-list.csv'); });
  update();

  function number(id) { return parseFloat(String($(id).value).replace(',', '.')); }
  function later() { clearTimeout(timer); timer = setTimeout(update, 250); }

  // Limits with two figures, rounded inwards
  function limits(range) {
    return range.map(function (v, i) { var p = Math.pow(10, Math.floor(Math.log(v) / Math.LN10) - 1); return Number(((i ? Math.floor(v / p + 1e-9) : Math.ceil(v / p - 1e-9)) * p).toPrecision(2)); });
  }

  function update() {
    clearTimeout(timer);
    var R = Y.RANGE, f = number('freq'), o = { f: f, mount: Number($('mount').value) }, problem = '', lam = Y.C0 / f;
    if (!(f >= R.freq[0] && f <= R.freq[1])) problem = 'Enter a frequency from ' + R.freq[0] + ' to ' + R.freq[1] + ' MHz.';
    else {
      if (!own.rod) $('rod').value = Y.usual(f);
      if (!own.boom) $('boom').value = Y.usualBoom(f);
      o.n = number('rods'); o.rod = number('rod'); o.boom = number('boom');
      var w = limits(R.rod.map(function (v) { return v * lam; })), b = limits([Math.max(1.6 * o.rod, 4), o.mount ? Math.min(60, 0.06 * lam) : 60]);
      if (!(o.n >= R.rods[0] && o.n <= R.rods[1] && o.n === Math.round(o.n))) problem = 'Enter ' + R.rods[0] + ' to ' + R.rods[1] + ' rods.';
      else if (!(o.rod >= w[0] && o.rod <= w[1])) problem = 'Enter a thickness of the rods from ' + w[0] + ' to ' + w[1] + ' mm at this frequency.';
      else if (b[0] > b[1]) problem = 'A metal boom does not fit rods of this thickness at this frequency. Use thinner rods, or a boom of wood or plastic.';
      else if (!(o.boom >= b[0] && o.boom <= b[1])) problem = 'Enter a width of the boom from ' + b[0] + ' to ' + b[1] + ' mm.';
    }
    $('yagi-problem').textContent = problem;
    job++;
    if (problem) { $('yagi-out').hidden = true; return; }
    solve(o, job);
  }

  // In small steps, so that the page stays quick
  function solve(o, id) {
    var d, s, rows = [], steps = [
      function () { d = Y.design(o); sizes(d); },
      function () { s = Y.at(d, d.f); result(d, s); }
    ];
    function next() {
      if (id !== job) return;
      var t = Date.now();
      while (Date.now() - t < 12) {
        if (steps.length) { steps.shift()(); if (!steps.length) Y.sweep(d).forEach(function (f) { rows.push(f); }); }
        else if (rows.length && typeof rows[0] === 'number') rows.push(Y.figures(d, rows.shift()));
        else { curves(d, rows); return; }
      }
      setTimeout(next, 0);
    }
    if (antenna) next(); else setTimeout(next, 0);
  }

  function mm(v) { return v.toFixed(antenna.lam < 400 ? 2 : 1); }
  function minus(v, k) { return v.toFixed(k).replace('-', '\u2212'); }

  // [name, place from the end of the boom, length]
  function rods(d) { return d.x.map(function (z, i) { return [i === 0 ? 'Reflector' : i === 1 ? 'Driven rod' : 'Director ' + (i - 1), z + d.end, d.cut[i]]; }); }

  function sizes(d) {
    antenna = d;
    $('yagi-out').hidden = false;
    var body = $('cuts'), half = (d.cut[1] - d.gap) / 2, k = d.lam < 400 ? 1 : 0;
    body.textContent = '';
    rods(d).forEach(function (r) {
      var row = body.insertRow(), th = document.createElement('th');
      th.scope = 'row'; th.textContent = r[0]; row.appendChild(th);
      [r[1].toFixed(k), mm(r[2])].forEach(function (t) { row.insertCell().textContent = t; });
    });
    $('s-cable').textContent = 'The driven rod is two halves of ' + mm(half) + ' mm with a gap of ' + d.gap + ' mm between them. The cable goes on there. Places count from the end of the boom to the middle of each rod.';
    $('s-boom').textContent = d.length.toFixed(0) + ' mm';
    ['r-g', 'r-b', 'r-l', 'r-k', 'r-s', 'r-1', 'r-10'].forEach(function (id) { $(id).textContent = '…'; });
    var on = d.mount < 2;
    $('holders').style.display = on ? '' : 'none';
    $('s-note').textContent = on ? 'The STL file has two holders side by side: a small one, to print once for every rod but the driven one, and a long one for the driven rod.' : 'The rods go through the boom, so there are no holders to print. The driven rod always needs an insulating sleeve or block.';
    if (!viewer) {
      viewer = window.AntennaViewer.create($('yagi-view'));
      if (viewer) follow(viewer, function () { return points(antenna, scale, viewer.dims); });
    }
    if (!viewer) { $('yagi-stage').hidden = true; return; }
    // Drawn in a size that suits the viewer, whatever the frequency
    var K = scale = 200 / d.length, h = d.cut[0] / 2 * K, a = -d.end * K, b = (d.x[d.x.length - 1] + d.end) * K;
    viewer.setParts(parts(d, K), [{ a: [a, 0, h], b: [b, 0, h], o: [0, -7, 14], t: d.length.toFixed(0) }, { a: [0, 0, -h], b: [0, 0, h], o: [-14, 0, 0], t: d.cut[0].toFixed(0) }]);
  }

  function result(d, s) {
    var r = Y.summary(d, s), p = Y.pattern(s, 1), top = Math.ceil((r.gain + 1) / 5) * 5;
    antenna.sum = r;
    $('r-g').textContent = r.gain.toFixed(1) + ' dBi';
    $('r-b').textContent = Math.round(r.along) + '° × ' + Math.round(r.across) + '°';
    $('r-l').textContent = r.side < 90 ? Math.round(r.side) + ' dB below the beam' : 'none';
    $('r-k').textContent = Math.round(r.behind) + ' dB below the beam';
    $('r-s').textContent = minus(r.s11, 0) + ' dB';
    window.AntennaChart($('yagi-pattern'), { x: p.x, xLabel: 'Angle from the beam (°)', yLabel: 'Gain', unit: 'dBi', yMin: top - 40, yMax: top, series: [{ name: 'in the plane of the rods', y: p.along }, { name: 'across it', y: p.across, dash: true }] });
  }

  function curves(d, rows) {
    var n = d.f < 1000 ? 1 : 0, x = rows.map(function (r) { return Number(r.f.toFixed(3)); }), top = Math.ceil(Math.max.apply(null, rows.map(function (r) { return r.gain; })) + 0.5);
    function range(key, level, above) {
      var b = Y.band(rows, d.f, key, level, above);
      return !b ? 'not at this frequency' : (b[0] ? b[0].toFixed(n) : '<' + rows[0].f.toFixed(n)) + ' to ' + (b[1] ? b[1].toFixed(n) : '>' + rows[rows.length - 1].f.toFixed(n)) + ' MHz';
    }
    function chart(id, name, unit, key, lo, hi) { window.AntennaChart($(id), { x: x, xLabel: 'Frequency (MHz)', yLabel: name, unit: unit, yMin: lo, yMax: hi, series: [{ name: name, y: rows.map(function (r) { return Math.min(Math.max(r[key], lo - (hi - lo)), hi + (hi - lo)); }) }] }); }
    $('r-1').textContent = range('gain', antenna.sum.gain - 1, true);
    $('r-10').textContent = range('s11', -10, false);
    chart('yagi-gain', 'Gain', 'dBi', 'gain', top - 10, top);
    chart('yagi-back', 'Front to back', 'dB', 'back', 0, 40);
    chart('yagi-s11', 'S11', 'dB', 's11', -40, 0);
  }

  // ---------- drawing and files ----------

  // Rods and boom, as [triangles, material]
  function bodies(d) {
    return S.pieces(d).map(function (p, i) { return [S.rod(p, d.rod / 2, 16), i === 1 || i === 2 ? 'copper' : 'steel']; }).concat([[S.boom(d, 16), d.mount ? 'steel' : 'wood']]);
  }

  // With the holders. The boom runs from left to right in the viewer, and the beam goes to the right
  function parts(d, k) {
    var all = bodies(d);
    if (d.mount < 2) {
      var one = S.holder(d, false).mesh, two = S.holder(d, true).mesh, list = d.x.map(function (z, i) {
        var m = new Float32Array(i === 1 ? two : one);
        for (var j = 0; j < m.length; j += 3) { m[j + 1] -= d.rise; m[j + 2] += z; }
        return m;
      });
      all.push([join(list), 'white']);
    }
    return all.map(function (p) {
      var m = p[0], out = new Float32Array(m.length);
      for (var i = 0; i < m.length; i += 3) { out[i] = m[i + 2] * k; out[i + 1] = m[i + 1] * k; out[i + 2] = -m[i] * k; }
      return { pos: out, material: p[1] };
    });
  }

  // The viewer leaves room for turning a part to any side. This one is long and thin, so the picture follows it and fills the view from every side
  function follow(v, points) {
    var plain = v.draw;
    v.draw = function () {
      var a = v.el.clientWidth / v.el.clientHeight, P = points(), C = v.center, r = v.radius;
      if (!C || !(a > 0)) return;
      var R = v.camera(), t = Math.tan((11 - 10 * v.flat) * Math.PI / 180);
      for (var n = 0; n < 8; n++) {                   // the points as they look from this distance, and the picture that just holds them
        var D = r / t / Math.min(1, a), lo = [1e9, 1e9], hi = [-1e9, -1e9];
        P.forEach(function (q) {
          var p = R.map(function (w) { return w[0] * (q[0] - C[0]) + w[1] * (q[1] - C[1]) + w[2] * (q[2] - C[2]); }), near = D / Math.max(D - p[2], 0.3 * D);
          for (var k = 0; k < 2; k++) { lo[k] = Math.min(lo[k], p[k] * near); hi[k] = Math.max(hi[k], p[k] * near); }
        });
        var x = (lo[0] + hi[0]) / 2, y = (lo[1] + hi[1]) / 2;
        C = C.map(function (c, k) { return c + R[0][k] * x + R[1][k] * y; });
        r = 1.08 * Math.min(1, a) * Math.max((hi[1] - lo[1]) / 2, (hi[0] - lo[0]) / 2 / a, 1e-3);
      }
      v.center = C; v.zoom = v.radius * 1.12 / r;
      plain.call(v);
    };
    v.draw();
  }
  // Ends of the rods, the boom and the dimension lines
  function points(d, k, dims) {
    var out = [];
    d.x.forEach(function (z, i) { out.push([z * k, 0, d.cut[i] / 2 * k], [z * k, 0, -d.cut[i] / 2 * k]); });
    [-d.end, d.x[d.x.length - 1] + d.end].forEach(function (z) { out.push([z * k, -(d.mount < 2 ? d.rise + d.boom : d.boom / 2) * k, 0]); });
    dims.forEach(function (q) { [q.a, q.b].forEach(function (p) { out.push(p.map(function (v, i) { return v + 1.15 * q.o[i]; })); }); });
    return out;
  }

  function join(list) {
    var out = new Float32Array(list.reduce(function (n, p) { return n + p.length; }, 0)), o = 0;
    list.forEach(function (p) { out.set(p, o); o += p.length; });
    return out;
  }

  function list(d) {
    return 'rod,from_the_end_of_the_boom_mm,length_mm,note\n' + rods(d).map(function (r, i) {
      return [r[0].toLowerCase(), r[1].toFixed(1), r[2].toFixed(1), i === 1 ? 'two halves of ' + ((d.cut[1] - d.gap) / 2).toFixed(1) + ' mm with a gap of ' + d.gap + ' mm' : ''].join(',');
    }).join('\n') + '\n';
  }

  function stl(mesh) {
    var n = mesh.length / 9, v = new DataView(new ArrayBuffer(84 + n * 50));
    v.setUint32(80, n, true);
    for (var i = 0; i < n; i++) for (var j = 0; j < 9; j++) v.setFloat32(84 + i * 50 + 12 + j * 4, mesh[i * 9 + j], true);
    return v.buffer;
  }
  function save(data, type, end) {
    var a = document.createElement('a'), url = URL.createObjectURL(new Blob([data], { type: type }));
    a.href = url;
    a.download = 'yagi-' + antenna.f + 'mhz-' + antenna.x.length + '-rods' + end;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
  }
})();
