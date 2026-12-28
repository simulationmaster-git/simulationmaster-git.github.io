// Simple antennas on SIMPLE.html. The solver is in simple-antennas.js (with wire-solver.js) and the shapes are in simple-shape.js (with wire-shape.js).
(function () {
  'use strict';
  var A = window.SimpleAntennas, S = window.SimpleShape, W = window.WireShape, $ = function (id) { return document.getElementById(id); };
  var NAMES = ['ground plane', 'dipole', 'J-pole', 'collinear'], FILES = ['ground-plane', 'dipole', 'j-pole', 'collinear'], PLASTIC = { pvc: 3, pe: 2.3 };
  var COVERED = [[0.8, 1.4], [1.4, 2.8], [1.8, 3.4], [2.3, 3.9], [2.8, 4.6], [3.6, 5.9], [4, 6.1]];     // house wire: thickness of the copper, with the insulation (mm)
  var viewer = null, antenna = null, near = false, corners = [], job = 0, timer = 0, worker = null, stop = function () {}, last = null;
  var own = { wire: false, coat: false, gap: false };        // sizes typed by the user do not follow the frequency any more

  // ---------- the model at the top of the page: all four for 868 MHz, side by side. The numbers are results of simple-antennas.js ----------

  (function () {
    var one = { f: 868, lam: 345.383, wire: 2, coat: 0, radials: 4, slope: 45, pins: [], up: [], stub: 0, tap: 0, hairpin: 0, top: 0 }, v = window.AntennaViewer.create($('simple')), all = [], dims = [], P = [], place = [0, 125, 232, 340];
    if (!v) return;                                 // the picture stays in place
    [{ kind: 0, gap: 0, length: 78.51 }, { kind: 1, gap: 5, length: 80.52 }, { kind: 2, gap: 10, length: 248.52, stub: 86.70, tap: 9.75, top: 161.82, up: [0.47074] },
      { kind: 3, gap: 10, length: 483.31, stub: 107.97, tap: 26.02, hairpin: 65.95, top: 182.28, up: [0.53, 0.53], pins: [0.19096] }].forEach(function (q, i) {
      var d = {}, k, m, h, low, x = place[i];
      for (k in one) d[k] = one[k];
      for (k in q) d[k] = q[k];
      h = A.height(d); low = i === 0 ? h - d.length : i === 1 ? h / 2 : 0; m = model(d, 1, 3.4);
      m.parts.forEach(function (p) { all.push({ material: p.material, pos: W.map(p.pos, function (c) { return [c[0] + x, c[1] + low, c[2]]; }) }); });
      dims.push({ a: [x + (i ? 0 : -56), 0, 0], b: [x + (i ? 0 : -56), h, 0], o: [[-14, -32, 38, 38][i], 0, 0], t: h.toFixed(0) });
      P.push([x - (i ? 8 : 56), 0, 0], [x - (i ? 8 : 56), h, 0], [x + (i ? 8 : 56), h, 0], [x, -52, 0]);
    });
    P.push([place[3], 300, 66]);
    var plain = v.drawDims;                         // their names, below each of them
    v.drawDims = function (project, w, h, dpr) {
      plain.call(v, project, w, h, dpr);
      if (!v.showDims || Math.abs(v.pitch) > 60) return;
      var g = v.over.getContext('2d'), style = getComputedStyle(v.el);
      g.font = '600 ' + (w < 420 ? 13 : 16) + 'px "Barlow Semi Condensed", sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillStyle = style.color;
      ['Ground plane', 'Dipole', 'J-pole', 'Collinear'].forEach(function (t, i) { var p = project([place[i], -44, 0]); g.fillText(t, p[0], p[1]); });
    };
    v.setParts(all, dims);
    W.follow(v, function () { return v.showDims ? P.concat(ends(dims)) : P; });
  })();

  // ---------- calculator ----------

  ['freq', 'wire', 'coat', 'radials', 'slope', 'gap'].forEach(function (id) { $(id).addEventListener('input', function () { if (id in own) own[id] = $(id).value.trim() !== ''; if (id === 'freq') $('use').value = 'own'; later(); }); });
  $('use').addEventListener('change', function () { var o = $('use').selectedOptions[0]; if (o.value !== 'own') $('freq').value = o.value; later(); });
  ['kind', 'parts'].forEach(function (id) { $(id).addEventListener('change', later); });
  $('cover').addEventListener('change', function () { own.wire = own.coat = false; later(); });
  $('simple-look').addEventListener('click', function (e) { var b = e.target.closest('button'); if (b) { near = b === $('near'); show(antenna); } });
  $('simple-form').addEventListener('submit', function (e) { e.preventDefault(); update(); });
  $('list').addEventListener('click', function () { save(list(antenna), 'text/csv', '-list.csv'); });
  $('part').addEventListener('click', function () { save(W.stl(S.printed(antenna)), 'model/stl', antenna.kind === 1 ? '-holder.stl' : '-clip.stl'); });
  $('nec').addEventListener('click', function () { save(S.nec(antenna), 'text/plain', '.nec'); });
  $('stl').addEventListener('click', function () { var d = antenna; save(W.stl(W.join(S.wires(d).concat(d.kind ? [] : [S.plate(d)]))), 'model/stl', '.stl'); });
  update();

  function number(id) { return parseFloat(String($(id).value).replace(',', '.')); }
  function later() { clearTimeout(timer); timer = setTimeout(update, 250); }

  // Limits with two figures, rounded inwards
  function limits(range) {
    return range.map(function (v, i) { var p = Math.pow(10, Math.floor(Math.log(v) / Math.LN10) - 1); return Number(((i ? Math.floor(v / p + 1e-9) : Math.ceil(v / p - 1e-9)) * p).toPrecision(2)); });
  }
  function out(v, r) { return !(v >= r[0] && v <= r[1]); }

  function update() {
    clearTimeout(timer);
    var R = A.RANGE, f = number('freq'), kind = Number($('kind').value), cover = $('cover').value, o = { f: f, kind: kind }, problem = '', lam = A.C0 / f, use = $('use').selectedOptions[0];
    $('f-coat').hidden = cover === 'bare'; $('f-radials').hidden = $('f-slope').hidden = kind !== 0; $('f-gap').hidden = kind < 2; $('f-parts').hidden = kind !== 3;
    if (out(f, R.freq)) problem = 'Enter a frequency from ' + R.freq[0] + ' to ' + R.freq[1] + ' MHz.';
    else {
      var w = limits([R.wire[0] * lam, R.wire[1] * lam]), usual = COVERED.filter(function (c) { return c[0] >= w[0] && c[0] > (f > 2500 ? 0 : f > 2000 ? 1 : 1.5); })[0];
      if (!own.wire) $('wire').value = cover === 'bare' ? A.usualWire(f) : usual[0];
      if (!own.coat) $('coat').value = own.wire ? round(number('wire') * 1.8, 1) : usual[1];
      o.wire = number('wire'); o.coat = cover === 'bare' ? 0 : number('coat'); o.eps = PLASTIC[cover] || 3; o.radials = kind ? 4 : number('radials'); o.slope = kind ? 45 : number('slope'); o.parts = kind === 3 ? Number($('parts').value) : 2;
      var c = limits([1.02 * o.wire, Math.min(R.coat[0] * o.wire, R.coat[1] * lam)]);
      if (out(o.wire, w)) problem = 'Enter a thickness of the wire from ' + w[0] + ' to ' + w[1] + ' mm at this frequency.';
      else if (o.coat && c[0] > c[1]) problem = 'This wire is too thick for insulation at this frequency. Use a thinner one.';
      else if (cover !== 'bare' && out(o.coat, c)) problem = 'Enter a thickness with the insulation from ' + c[0] + ' to ' + c[1] + ' mm.';
      else if (kind === 0 && (out(o.radials, R.radials) || o.radials !== Math.round(o.radials))) problem = 'Enter ' + R.radials[0] + ' to ' + R.radials[1] + ' lower wires.';
      else if (kind === 0 && out(o.slope, R.slope)) problem = 'Enter a slope from ' + R.slope[0] + ' to ' + R.slope[1] + '°.';
      else if (kind >= 2) {
        if (!own.gap) $('gap').value = A.usualGap(lam, o.wire, o.coat || o.wire);
        o.gap = number('gap');
        var g = limits(A.gaps(lam, o.wire, o.coat || o.wire, kind));
        if (out(o.gap, g)) problem = 'Enter a distance of the two wires from ' + g[0] + ' to ' + g[1] + ' mm, from middle to middle.';
      }
    }
    if (use.hasAttribute('data-from')) o.band = [Number(use.getAttribute('data-from')), Number(use.getAttribute('data-to'))];
    $('simple-problem').textContent = problem;
    job++; stop();
    if (problem) { $('simple-out').hidden = true; if (worker) { worker.terminate(); worker = null; } return; }
    start(o);
  }

  // The solver runs in a background thread. Where that is not possible, it runs here in small steps
  function start(o) {
    var id = job;
    last = o;
    if (worker === null) {
      try {
        worker = new Worker('assets/simple-antennas.js?v=1');
        worker.onmessage = function (e) { receive(e.data); };
        worker.onerror = function () { worker = false; if (last) here(last, job); };
      } catch (e) { worker = false; }
    }
    if (worker) worker.postMessage({ id: id, o: o }); else here(o, id);
  }
  function here(o, id) { stop(); stop = A.run(o, function (m) { m.id = id; receive(m); }); }

  function receive(m) {
    if (m.id !== job) return;
    if (m.kind === 'sizes') sizes(m.d);
    else if (m.kind === 'result') result(m.d, m.sum, m.cut);
    else curves(m.d, m.rows, m.worst);
  }

  function round(v, k) { return Number(v.toFixed(k)); }
  function mm(v) { return v < 1000 ? v.toFixed(1) : v.toFixed(0); }

  // [part, mm, remark for the list]
  function cuts(d) {
    if (d.kind === 0) return [['Upright wire', mm(d.length), 'from the top of the socket to the tip'], [d.radials + ' lower wires, each', mm(d.length), 'from the middle of the socket to the tip']];
    if (d.kind === 1) return [['Upper half', mm(d.length - d.gap / 2), ''], ['Lower half', mm(d.length - d.gap / 2), ''], ['Gap between them', mm(d.gap), '']];
    var b = A.bends(d), rows = [['Wire, one piece', mm(b.wire), '']];
    b.list.forEach(function (q, i) { rows.push(['Bend ' + (i + 1) + ', ' + q[1].split(',')[0].replace('90° ', ''), mm(q[0]), q[1]]); });
    return rows.concat([['Cable, above the bottom', mm(d.tap), 'inner conductor to the long side, screen to the short side'], ['Top of the short side', mm(d.stub), 'above the bottom'], ['Distance of the two wires', mm(d.gap), 'from middle to middle']]);
  }

  function sizes(d) {
    if (d.problem) { $('simple-problem').textContent = d.problem; $('simple-out').hidden = true; return; }
    antenna = d;
    $('simple-out').hidden = false;
    var body = $('cuts');
    body.textContent = '';
    cuts(d).forEach(function (r) { var row = body.insertRow(), th = document.createElement('th'); th.scope = 'row'; th.textContent = r[0]; row.appendChild(th); row.insertCell().textContent = r[1]; });
    $('s-hint').textContent = d.kind === 0 ? 'All wires have the same length. The upright one counts from the top of the socket, the lower ones from its middle.'
      : d.kind === 1 ? 'The cable goes on at the gap, and leaves square to the wire.'
      : 'Mark the bends on the straight wire, measured from the end that becomes the short side. The marks are the middle of each bend, with a radius of ' + mm(A.bend(d)) + ' mm to the middle of the wire.' + (d.kind === 3 ? ' “Out” is square to the plane of the two lower wires.' : '');
    $('r-h').textContent = A.height(d).toFixed(0) + ' mm';
    ['r-g', 'r-m', 'r-u', 'r-s', 'r-2', 'r-b'].forEach(function (id) { $(id).textContent = '…'; });
    $('band').hidden = !d.band;
    if (d.band) $('band').cells[0].textContent = 'SWR from ' + d.band[0] + ' to ' + d.band[1] + ' MHz';
    $('part').style.display = d.kind ? '' : 'none';
    $('part').textContent = d.kind === 1 ? 'Download holder for 3D printing (STL)' : 'Download clip for 3D printing (STL)';
    $('s-note').textContent = (d.kind === 0 ? 'A ground plane antenna needs no printed part, the socket holds the wires.' : d.kind === 1 ? 'The holder keeps the gap and screws onto a square arm of 15 mm.' : 'Print two clips or more. They hold the wires on a pole of wood or plastic, each with a cable tie.') + (d.coat ? ' The NEC file has the antenna of bare wire, because NEC-2 knows no insulation.' : '') + ' In the picture, thin wires are drawn thicker than they are.';
    if (!viewer) {
      viewer = window.AntennaViewer.create($('simple-view'));
      if (viewer) W.follow(viewer, function () { return corners.concat(ends(viewer.dims)); });
    }
    if (!viewer) { $('simple-stage').hidden = true; return; }
    show(d);
  }

  // Drawn in a size that suits the viewer, whatever the frequency. A J is so slim that its lower end has a view of its own
  function show(d) {
    var j = d.kind >= 2, close = j && near, h = close ? 1.2 * d.stub : A.height(d), w = d.coat || d.wire, m = model(d, 200 / h, close ? w : Math.max(w, Math.min(0.009 * h, j ? 0.5 * d.gap : 1e9)), close);
    $('simple-look').hidden = !j;
    $('far').setAttribute('aria-pressed', !close); $('near').setAttribute('aria-pressed', close);
    corners = m.points; viewer.setParts(m.parts, m.dims);
  }

  function result(d, s, cut) {
    var top = Math.ceil((s.best + 1) / 5) * 5;
    $('r-g').textContent = s.gain.toFixed(1) + ' dBi';
    $('r-m').textContent = s.best.toFixed(1) + ' dBi, ' + (s.at ? Math.abs(s.at) + '° ' + (s.at > 0 ? 'above' : 'below') + ' the horizon' : 'towards the horizon');
    $('r-u').textContent = s.uneven < 0.15 ? 'the same on all sides' : 'within ' + s.uneven.toFixed(1) + ' dB on all sides';
    $('r-s').textContent = s.swr.toFixed(2);
    window.AntennaChart($('simple-pattern'), { x: cut.x, xLabel: 'Height above the horizon (°)', yLabel: 'Gain', unit: 'dBi', yMin: top - 30, yMax: top, series: [{ name: 'average of all sides', y: cut.gain }] });
  }

  function curves(d, rows, worst) {
    var n = d.f < 1000 ? 1 : 0, x = rows.map(function (r) { return Number(r.f.toFixed(3)); }), b = A.band(rows, d.f, 2), top = Math.ceil(Math.max.apply(null, rows.map(function (r) { return r.gain; })) + 0.5);
    $('r-2').textContent = !b ? 'nowhere' : (b[0] ? b[0].toFixed(n) : '<' + rows[0].f.toFixed(n)) + ' to ' + (b[1] ? b[1].toFixed(n) : '>' + rows[rows.length - 1].f.toFixed(n)) + ' MHz';
    if (d.band) $('r-b').textContent = 'at most ' + (worst < 10 ? worst.toFixed(1) : worst.toFixed(0)) + (worst > 3 ? '. This antenna is too narrow for the whole band' : worst > 2 ? '. Good for a receiver, not for a transmitter' : '');
    window.AntennaChart($('simple-swr'), { x: x, xLabel: 'Frequency (MHz)', unit: 'SWR', yMin: 1, yMax: 5, series: [{ name: 'at 50 Ω', y: rows.map(function (r) { return Math.min(r.swr, 10); }) }] });
    window.AntennaChart($('simple-gain'), { x: x, xLabel: 'Frequency (MHz)', yLabel: 'Gain', unit: 'dBi', yMin: top - 8, yMax: top, series: [{ name: 'towards the horizon', y: rows.map(function (r) { return Math.max(r.gain, top - 16); }) }] });
  }

  // ---------- drawing and files ----------

  // The antenna with the parts that hold it. The solver and the shapes have z upwards, the viewer has y upwards and the side with the cable in front.
  // k: scale, w: thickness of the wires in the drawing, close: only the lower end has to be in the view
  function model(d, k, w, close) {
    var parts = [], h = A.height(d), l = d.length, half = w / 2;
    function put(mesh, material) { parts.push({ material: material, pos: W.map(mesh, function (p) { return at(p); }) }); }
    function at(p) { return [-p[0] * k, p[2] * k, p[1] * k]; }
    function dim(a, b, o, t) { return { a: at(a), b: at(b), o: o, t: t.toFixed(close ? 1 : 0) }; }           // o: in the directions of the viewer
    function rod(a, b, r, m) { put(W.tube([a, b], r, 0, 20, 1), m); }
    S.wires(d, w, 16).forEach(function (m, i) { put(m, d.coat ? 'white' : d.kind === 0 && i ? 'brass' : 'copper'); });
    var q = d.slope * Math.PI / 180, far = l * Math.cos(q), P = S.paths(d).reduce(function (all, p) { return all.concat(p); }, []), dims;
    if (d.kind === 0) {
      var r = S.disc(d)[0], s = Math.min(14, 0.5 * l);
      put(S.plate(d), 'steel'); rod([0, 0, -2 - s], [0, 0, -2], 0.62 * r, 'gold'); rod([0, 0, -Math.max(2 + s + 6, h - l + 0.12 * l)], [0, 0, -2 - s], 0.3 * r, 'dark');
      dims = [dim([0, 0, 0], [0, 0, l], [16, 0, 0], l), dim([0, 0, 0], [far, 0, -l * Math.sin(q)], [-13 * Math.sin(q), 13 * Math.cos(q), 0], l)];
      return { parts: parts, dims: dims, points: P.map(at) };
    }
    if (d.kind === 1) {
      var o = S.holder(d), x = -o.rise - o.arm / 2, e = -0.35 * h, a = o.arm / 2, y0 = o.width;
      put(o.mesh, 'white');
      put(W.loft([e, y0].map(function (y) { return [[x + a, y, -a], [x - a, y, -a], [x - a, y, a], [x + a, y, a]].reverse(); })), 'wood');
      var c = half + 1.6, line = [[c, 0, 0], [c, -4, 0], [c, e, 0]];
      put(W.hose(line, Math.min(2.4, 0.02 * h), 14), 'dark');
      dims = [dim([0, 0, -l], [0, 0, l], [-17, 0, 0], h)];
      return { parts: parts, dims: dims, points: P.concat([[x, e, 0]]).map(at) };
    }
    // the clips on a pole, and the cable
    var t = S.clip(d), mid = d.gap / 2, pole = Math.max(6, Math.min(10, 0.6 * d.gap)), behind = t.notch - pole * Math.SQRT2, first = d.tap + Math.max(8, 0.1 * d.stub), over = d.stub - t.height - 4, low = -Math.max(0.05 * h, 14);
    (over > first + t.height ? [first, over] : [Math.max(d.tap + 4, over)]).concat(d.kind === 3 && h > 300 ? [d.stub + 0.55 * d.up[0] * d.lam] : []).forEach(function (z, i) { put(W.map(t.mesh, function (p) { return [p[0], p[1], p[2] + z]; }), 'white'); });
    rod([mid, behind, low], [mid, behind, d.kind === 3 && h > 300 ? d.stub + 0.75 * d.up[0] * d.lam : d.stub + 0.06 * h], pole, 'wood');
    if (d.coat) [0, d.gap].forEach(function (x) { rod([x, 0, d.tap - 2.5], [x, 0, d.tap + 2.5], half * 1.04, 'copper'); });
    var n = Math.min(2.4, 0.3 * d.gap), run = [[mid, half, d.tap], [mid, half + 3, d.tap]];
    for (var j = 1; j <= 8; j++) { var g = Math.PI / 2 * j / 8; run.push([mid, half + 3 + 7 * Math.sin(g), d.tap - 7 * (1 - Math.cos(g))]); }
    run.push([mid, half + 10, Math.min(low, d.tap - 12)]);
    put(W.hose(run, n, 14), 'dark');
    rod([Math.min(half, mid) - 0.2, 0, d.tap], [d.gap - half + 0.2, 0, d.tap], Math.min(1, 0.12 * d.gap), 'gold');
    if (close) return { parts: parts, dims: [dim([d.gap, 0, 0], [d.gap, 0, d.stub], [-24, 0, 0], d.stub), dim([0, 0, 0], [0, 0, d.tap], [26, 0, 0], d.tap)], points: [[0, 0, 0], [d.gap, 0, d.stub], [0, 0, d.stub * 1.12], [mid, half + 10, 0.4 * low], [mid, behind - pole, 0.4 * low]].map(at) };
    dims = [dim([0, 0, 0], [0, 0, l], [20, 0, 0], l), dim([d.gap, 0, 0], [d.gap, 0, d.stub], [-15, 0, 0], d.stub)];
    if (d.kind === 3) dims.push(dim([0, 0, l - d.top], [0, 0, l], [-15, 0, 0], d.top));
    return { parts: parts, dims: dims, points: P.concat([[mid, half + 10, low], [mid, behind - pole, low]]).map(at) };
  }

  // Ends of the dimension lines, which have to stay in the view
  function ends(dims) { var P = []; dims.forEach(function (q) { [q.a, q.b].forEach(function (p) { P.push(p.map(function (v, i) { return v + 1.15 * q.o[i]; })); }); }); return P; }

  function list(d) {
    var head = ['# ' + NAMES[d.kind] + ' antenna for ' + d.f + ' MHz; wire ' + d.wire + ' mm' + (d.coat ? '; ' + d.coat + ' mm with the insulation' : '; bare'), 'part,mm,remark'];
    return head.concat(cuts(d).map(function (r) { return [r[0].toLowerCase(), r[1], r[2].replace('°', ' degrees')].map(function (t) { return t.replace(/,/g, ';'); }).join(','); })).join('\n') + '\n';
  }

  function save(data, type, end) {
    var a = document.createElement('a'), url = URL.createObjectURL(new Blob([data], { type: type }));
    a.href = url;
    a.download = FILES[antenna.kind] + '-' + antenna.f + 'mhz' + end;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
  }
})();
