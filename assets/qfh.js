// Quadrifilar helix antenna on QFH.html. The solver is in qfh-antenna.js (with wire-solver.js) and the shapes are in qfh-shape.js (with wire-shape.js).
(function () {
  'use strict';
  var A = window.QfhAntenna, S = window.QfhShape, W = window.WireShape, $ = function (id) { return document.getElementById(id); };
  var PLASTIC = { pvc: 3, pe: 2.3 }, viewer = null, antenna = null, near = false, corners = [], job = 0, timer = 0, worker = null, stop = function () {}, last = null;
  var own = { wire: false, coat: false, bend: false, mast: false };        // sizes typed by the user do not follow the frequency any more

  // ---------- the model at the top of the page: 137.5 MHz, copper pipe of 8 mm. The numbers are results of qfh-antenna.js ----------

  (function () {
    var d = { f: 137.5, lam: 2180.309, wire: 8, coat: 0, ratio: 0.44, bend: 16, hand: 0, turn: 1, loops: [{ H: 686.99, W: 302.27, start: 0 }, { H: 723.04, W: 318.14, start: Math.PI / 2 }] }, v = window.AntennaViewer.create($('qfh')), m;
    if (!v) return;                                 // the picture stays in place
    m = model(d, 1, 40, false); v.setParts(m.parts, m.dims);
    W.follow(v, function () { return v.showDims ? m.points.concat(ends(m.dims)) : m.points; });
  })();

  // ---------- calculator ----------

  ['freq', 'wire', 'coat', 'ratio', 'bend', 'mast'].forEach(function (id) { $(id).addEventListener('input', function () { if (id in own) own[id] = $(id).value.trim() !== ''; if (id === 'freq') $('use').value = 'own'; later(); }); });
  $('use').addEventListener('change', function () { var o = $('use').selectedOptions[0]; if (o.value !== 'own') $('freq').value = o.value; later(); });
  $('cover').addEventListener('change', function () { own.wire = own.coat = false; later(); });
  $('hand').addEventListener('change', later);
  $('qfh-look').addEventListener('click', function (e) { var b = e.target.closest('button'); if (b) { near = b === $('near'); aim(); show(antenna); } });
  $('qfh-form').addEventListener('submit', function (e) { e.preventDefault(); update(); });
  $('list').addEventListener('click', function () { save(list(antenna), 'text/csv', '-list.csv'); });
  $('part').addEventListener('click', function () { save(W.stl(S.head(antenna, antenna.mast).print), 'model/stl', '-head.stl'); });
  $('nec').addEventListener('click', function () { save(S.nec(antenna), 'text/plain', '.nec'); });
  $('stl').addEventListener('click', function () { var d = antenna; save(W.stl(W.join([S.tube(d, 0, d.wire / 2, 20), S.tube(d, 1, d.wire / 2, 20)])), 'model/stl', '.stl'); });
  update();

  function number(id) { return parseFloat(String($(id).value).replace(',', '.')); }
  function later() { clearTimeout(timer); timer = setTimeout(update, 250); }
  function round(v, k) { return Number(v.toFixed(k)); }

  // Limits with two figures, rounded inwards
  function limits(range) {
    return range.map(function (v, i) { var p = Math.pow(10, Math.floor(Math.log(v) / Math.LN10) - 1); return Number(((i ? Math.floor(v / p + 1e-9) : Math.ceil(v / p - 1e-9)) * p).toPrecision(2)); });
  }
  function out(v, r) { return !(v >= r[0] && v <= r[1]); }

  function update() {
    clearTimeout(timer);
    var R = A.RANGE, f = number('freq'), cover = $('cover').value, o = { f: f, hand: Number($('hand').value), eps: PLASTIC[cover] || 3 }, problem = '', lam = A.C0 / f, use = $('use').selectedOptions[0];
    $('f-coat').hidden = cover === 'bare';
    if (out(f, R.freq)) problem = 'Enter a frequency from ' + R.freq[0] + ' to ' + R.freq[1] + ' MHz.';
    else {
      if (!own.wire) $('wire').value = A.usualWire(cover === 'bare' ? f : 2 * f);         // insulated wire is usually thinner than pipe
      if (!own.coat) $('coat').value = round(number('wire') * 1.5, 1);
      o.wire = number('wire'); o.coat = cover === 'bare' ? 0 : number('coat'); o.ratio = number('ratio');
      var outer = o.coat || o.wire, w = limits(R.wire.map(function (v) { return v * lam; })), c = limits([1.02 * o.wire, Math.min(R.coat[0] * o.wire, R.coat[1] * lam)]);
      if (out(o.wire, w)) problem = 'Enter a thickness of the metal from ' + w[0] + ' to ' + w[1] + ' mm at this frequency.';
      else if (cover !== 'bare' && out(o.coat, c)) problem = 'Enter a thickness with the insulation from ' + c[0] + ' to ' + c[1] + ' mm.';
      else if (out(o.ratio, R.ratio)) problem = 'Enter a width over height from ' + R.ratio[0] + ' to ' + R.ratio[1] + '.';
      else {
        if (!own.bend) $('bend').value = A.usualBend(outer);
        o.bend = number('bend');
        var b = limits(A.bends(lam, outer, o.ratio));
        if (b[0] > b[1]) problem = 'This metal is too thick for such a slim antenna.';
        else if (out(o.bend, b)) problem = 'Enter a radius of the corners from ' + b[0] + ' to ' + b[1] + ' mm.';
      }
    }
    if (use.hasAttribute('data-from')) o.band = [Number(use.getAttribute('data-from')), Number(use.getAttribute('data-to'))];
    $('qfh-problem').textContent = problem;
    job++; stop();
    if (problem) { $('qfh-out').hidden = true; if (worker) { worker.terminate(); worker = null; } return; }
    start(o);
  }

  // The solver runs in a background thread. Where that is not possible, it runs here in small steps
  function start(o) {
    var id = job;
    last = o;
    if (worker === null) {
      try {
        worker = new Worker('assets/qfh-antenna.js?v=1');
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
    else curves(m.d, m.rows);
  }

  function mm(v) { return v < 1000 ? v.toFixed(1) : v.toFixed(0); }
  function minus(v, k) { return v.toFixed(k).replace(/^-(0\.?0*)$/, '$1').replace('-', '\u2212'); }

  // [part, small loop, large loop, remark for the list], or a heading alone
  function cuts(d) {
    var a = [0, 1].map(function (i) { return A.marks(d, i); }), g = A.gap(d), head = d.mast ? S.head(d, d.mast) : null;
    function both(name, f, note) { return [name, mm(f(d.loops[0], 0)), mm(f(d.loops[1], 1)), note]; }
    var rows = [both('Height', function (l) { return l.H; }, 'from the middle of the upper arms to the middle of the lower arm'), both('Width', function (l) { return l.W; }, 'from middle to middle')];
    if (head) rows.push(both('Hole in the mast, below its top edge', function (l) { return l.H + head.z[1]; }, 'with the printed head on a mast of ' + d.mast + ' mm'));
    rows.push(['Bent from one piece']);
    rows.push(both('Length', function (l, i) { return a[i].wire; }, 'both ends at the top, ' + g.toFixed(1) + ' mm away from the middle of the mast'));
    [0, 1, 2, 3].forEach(function (n) { rows.push(both('Bend ' + (n + 1), function (l, i) { return a[i].list[n]; }, 'from one end of the straight pipe or wire to the middle of the bend')); });
    return rows.concat([['Or from pipe with elbows'], both('2 upper arms, each', function (l) { return l.W / 2 - g; }, 'from the end to the middle of the corner'), both('2 sides, each', function (l) { return l.side; }, 'along the pipe, from corner to corner'), both('1 lower arm', function (l) { return l.W; }, 'from corner to corner')]);
  }

  function sizes(d) {
    if (d.problem) { $('qfh-problem').textContent = d.problem; $('qfh-out').hidden = true; return; }
    var range = S.masts(d), room = range[0] <= range[1], body = $('cuts');
    if (!own.mast) $('mast').value = Math.min(Math.max(S.usualMast(d), range[0]), Math.max(range[1], range[0]));
    d.mast = room ? number('mast') : 0; antenna = d;
    if (room && out(d.mast, range)) { $('qfh-problem').textContent = 'The head is made for a mast of ' + range[0] + ' to ' + range[1] + ' mm.'; d.mast = 0; }
    $('qfh-out').hidden = false;
    body.textContent = '';
    cuts(d).forEach(function (r) {
      var row = body.insertRow(), th = document.createElement('th');
      th.scope = r.length > 1 ? 'row' : 'rowgroup'; th.textContent = r[0]; row.appendChild(th);
      if (r.length > 1) { row.insertCell().textContent = r[1]; row.insertCell().textContent = r[2]; } else { th.colSpan = 3; th.style.cssText = 'color:var(--ink);font-weight:600;padding-top:1.1rem'; }
    });
    $('s-hint').textContent = 'All in mm, to the middle of the ' + (d.coat ? 'wire' : 'pipe or wire') + '. Seen from above, the sides turn ' + (d.hand ? 'clockwise' : 'counter-clockwise') + ' on their way down. Bends count from one end of the straight piece.';
    ['r-z', 'r-45', 'r-20', 'r-10', 'r-w', 'r-k', 'r-s', 'r-2', 'r-3', 'r-b'].forEach(function (id) { $(id).textContent = '…'; });
    $('band').hidden = !d.band;
    if (d.band) $('band').cells[0].textContent = 'SWR from ' + d.band[0] + ' to ' + d.band[1] + ' MHz';
    $('part').style.display = d.mast ? '' : 'none';
    $('s-note').textContent = (d.mast ? 'The STL file has the head and its lid side by side, ready to print without supports.' + (S.head(d, d.mast).screws ? ' Four screws of 3\u00a0mm hold the lid.' : ' Glue holds the lid.') : room ? '' : 'This antenna is too small for a printed head.') + (d.coat ? ' The NEC file has the antenna of bare wire, because NEC-2 knows no insulation.' : '');
    if (!viewer) {
      viewer = window.AntennaViewer.create($('qfh-view'));
      if (viewer) W.follow(viewer, function () { return corners.concat(ends(viewer.dims)); });
    }
    if (!viewer) { $('qfh-stage').hidden = true; return; }
    show(d);
  }

  function aim() { if (!viewer) return; viewer.flat = 0; viewer.yaw = near ? -20 : viewer.home[0]; viewer.pitch = near ? 58 : viewer.home[1]; }
  // Drawn in a size that suits the viewer, whatever the frequency
  function show(d) {
    var m = model(d, 200 / (near ? 2.5 * Math.max(d.mast / 2, 3 * A.gap(d)) : d.loops[1].H), d.mast, near);
    $('far').setAttribute('aria-pressed', !near); $('near').setAttribute('aria-pressed', near);
    corners = m.points; viewer.setParts(m.parts, m.dims);
  }

  function result(d, s, cut) {
    [['r-z', s.gain], ['r-45', s.heights[45]], ['r-20', s.heights[20]], ['r-10', s.heights[10]]].forEach(function (q) { $(q[0]).textContent = minus(q[1], 1) + ' dBic'; });
    $('r-w').textContent = Math.round(s.width) + '°';
    $('r-k').textContent = minus(s.behind, 0) + ' dBic';
    $('r-s').textContent = s.swr.toFixed(1);
    var names = ['right-hand circular', 'left-hand circular'];
    window.AntennaChart($('qfh-pattern'), { x: cut.x, xLabel: 'Height above the horizon (°)', yLabel: 'Gain', unit: 'dBic', yMin: -30, yMax: 10, series: [{ name: names[d.hand], y: cut.co }, { name: names[1 - d.hand], y: cut.cross, dash: true }] });
  }

  function curves(d, rows) {
    var n = d.f < 1000 ? 1 : 0, x = rows.map(function (r) { return Number(r.f.toFixed(3)); }), top = Math.ceil(Math.max.apply(null, rows.map(function (r) { return r.gain; })) + 0.5);
    function range(key, level) { var b = A.band(rows, d.f, key, level); return !b ? 'nowhere' : (b[0] ? b[0].toFixed(n) : '<' + rows[0].f.toFixed(n)) + ' to ' + (b[1] ? b[1].toFixed(n) : '>' + rows[rows.length - 1].f.toFixed(n)) + ' MHz'; }
    function chart(id, name, unit, key, lo, hi, line) { window.AntennaChart($(id), { x: x, xLabel: 'Frequency (MHz)', yLabel: name, unit: unit, yMin: lo, yMax: hi, series: [{ name: line, y: rows.map(function (r) { return Math.min(Math.max(r[key], lo - (hi - lo)), hi + (hi - lo)); }) }] }); }
    $('r-2').textContent = range('swr', 2);
    $('r-3').textContent = range('axial', 3);
    if (d.band) { var most = rows.filter(function (r) { return r.f >= d.band[0] - 0.004 * d.f && r.f <= d.band[1] + 0.004 * d.f; }).reduce(function (s, r) { return Math.max(s, r.swr); }, 1); $('r-b').textContent = 'at most ' + most.toFixed(1); }
    chart('qfh-swr', '', 'SWR', 'swr', 1, 5, 'at 50 Ω');
    chart('qfh-axial', 'Axial ratio', 'dB', 'axial', 0, 6, 'straight up');
    chart('qfh-gain', 'Gain', 'dBic', 'gain', top - 6, top, 'straight up');
  }

  // ---------- drawing and files ----------

  // The solver and the shapes have z upwards, the viewer has y upwards. k: scale, mast: diameter or 0, close: only the upper end, without the lid
  function model(d, k, mast, close) {
    var parts = [], H = d.loops[1].H, R = d.loops[1].W / 2, h = mast ? S.head(d, mast) : null, o = (d.coat || d.wire) / 2, g = A.gap(d), a = A.loop(d, 0).out(0), b = A.loop(d, 1).out(0), low = -1.2 * H, cable = Math.min(2.6, 0.16 * (mast || 4 * o)), dims, points;
    function at(p) { return [p[0] * k, p[2] * k, -p[1] * k]; }
    function put(mesh, material) { parts.push({ material: material, pos: W.map(mesh, at) }); }
    function dim(p, q, off, t) { return { a: at(p), b: at(q), o: off, t: t }; }
    function rod(p, q, r, m) { put(W.tube([p, q], r, 0, 20, 1), m); }
    function wire(P, r, m) { put(W.hose(P, r, 12), m); }
    function mid(p, q, s) { return [s * g / 2 * (p[0] + q[0]), s * g / 2 * (p[1] + q[1]), 0]; }
    put(S.tube(d, 0, o, 20), d.coat ? 'white' : 'copper'); put(S.tube(d, 1, o, 20), d.coat ? 'steel' : 'brass');
    if (h) { put(h.body, 'white'); if (!close) put(h.lid, 'white'); }
    if (mast) put(pipe(mast / 2, 0.86 * mast / 2, low, h.z[1]), 'steel'); else rod([0, 0, low], [0, 0, -3 * o], cable, 'dark');
    // the cable: up through the mast, the inner conductor to one pair of arms, the screen to the other pair
    var top = h ? h.z[1] + 1 : -3 * o, foot = 0.8 * top, t = Math.max(0.3 * o, 0.12 * g);
    rod([0, 0, low + 1], [0, 0, top], cable, 'dark'); rod([0, 0, top], [0, 0, foot], 0.55 * cable, 'white');
    [[1, 'copper'], [-1, 'steel']].forEach(function (q) { rod(a.map(function (v) { return v * g * q[0]; }), b.map(function (v) { return v * g * q[0]; }), t, q[1]); });
    var m = mid(a, b, 1), n = mid(a, b, -1), e0 = 0.75 * cable / Math.sqrt(n[0] * n[0] + n[1] * n[1]);
    wire([[0, 0, foot - 0.2], [0, 0, 0.75 * foot], [0.45 * m[0], 0.45 * m[1], 0.4 * foot], m], 0.7 * t, 'copper');
    wire([[n[0] * e0, n[1] * e0, top - 0.4], [n[0] * e0, n[1] * e0, 0.8 * top], [0.8 * n[0], 0.8 * n[1], 0.35 * top], n], t, 'steel');
    if (mast && !close) {                             // a few turns of the cable below the lower arms
      var turns = [], r = mast / 2 + cable, z0 = -1.045 * H;
      for (var i = 0; i <= 100; i++) { var q = i / 100 * 10 * Math.PI; turns.push([r * Math.cos(q), r * Math.sin(q), z0 - i / 100 * 5 * 2.2 * cable]); }
      wire(turns, cable, 'dark');
    }
    if (close) {
      var e = h ? 1.35 * h.Ro : 6 * g;
      return { parts: parts, dims: [], points: [[e, 0, 0], [-e, 0, 0], [0, e, 0], [0, -e, 0]].map(at) };
    }
    dims = [dim([R, 0, 0], [R, 0, -H], [0.17 * H * k, 0, 0], H.toFixed(0)), dim([-R, 0, 0], [-R, 0, -d.loops[0].H], [-0.17 * H * k, 0, 0], d.loops[0].H.toFixed(0)), dim([-R, 0, 0], [R, 0, 0], [0, 0.11 * H * k, 0], (2 * R).toFixed(0))];
    points = []; for (var j = 0; j < 8; j++) { var c = R * Math.cos(j * Math.PI / 4), s = R * Math.sin(j * Math.PI / 4); points.push([c, s, 0], [c, s, -H]); }
    return { parts: parts, dims: dims, points: points.concat([[0, 0, low]]).map(at) };
  }

  // A tube of plastic
  function pipe(r1, r0, z0, z1) {
    var X = [1, 0, 0], Y = [0, 1, 0], ring = function (r, z) { return W.ring([0, 0, z], X, Y, r, 32); }, R = [ring(r1, z0), ring(r1, z1), ring(r0, z1), ring(r0, z0)], v = [], i, j, n;
    for (i = 0; i < 4; i++) for (j = 0; j < 32; j++) { n = (j + 1) % 32; [R[i][j], R[i][n], R[(i + 1) % 4][n], R[i][j], R[(i + 1) % 4][n], R[(i + 1) % 4][j]].forEach(function (p) { v.push(p[0], p[1], p[2]); }); }
    return new Float32Array(v);
  }

  // Ends of the dimension lines, which have to stay in the view
  function ends(dims) { var P = []; dims.forEach(function (q) { [q.a, q.b].forEach(function (p) { P.push(p.map(function (v, i) { return v + 1.15 * q.o[i]; })); }); }); return P; }

  function list(d) {
    var head = ['# quadrifilar helix antenna for ' + d.f + ' MHz; ' + (d.hand ? 'left' : 'right') + '-hand circular; metal ' + d.wire + ' mm' + (d.coat ? '; ' + d.coat + ' mm with the insulation' : '') + '; corners with a radius of ' + d.bend + ' mm', 'part,small_loop_mm,large_loop_mm,remark'];
    return head.concat(cuts(d).filter(function (r) { return r.length > 1; }).map(function (r) { return [r[0].toLowerCase(), r[1], r[2], r[3]].map(function (t) { return t.replace(/,/g, ';'); }).join(','); })).join('\n') + '\n';
  }

  function save(data, type, end) {
    var a = document.createElement('a'), url = URL.createObjectURL(new Blob([data], { type: type }));
    a.href = url;
    a.download = 'qfh-' + antenna.f + 'mhz' + end;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
  }
})();
