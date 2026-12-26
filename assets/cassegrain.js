// Cassegrain calculator on CASSEGRAIN.html. The formulas and the solver are in cassegrain-antenna.js.
(function () {
  'use strict';
  var C = window.CassegrainAntenna, NS = 'http://www.w3.org/2000/svg', $ = function (id) { return document.getElementById(id); };
  var viewer = null, antenna = null, job = 0, timer = 0, worker = null, stop = function () {}, last = null, ownSub = false;       // ownSub: the user has typed a subreflector size

  // ---------- the model at the top of the page ----------

  (function () {
    var d = C.geometry({ f: 14, D: 4.5, fd: 0.35, angle: 25, taper: 12, sub: 0, rms: 0.3, struts: 2 }), v = window.AntennaViewer.create($('dish'));
    if (v) v.setParts(parts(d, 200 / d.dish), dims(d, 200 / d.dish));                 // without WebGL the picture stays in place
  })();

  // ---------- calculator ----------

  ['freq', 'dia', 'fd', 'angle', 'taper', 'sub', 'rms', 'struts'].forEach(function (id) { $(id).addEventListener('input', function () { if (id === 'sub') ownSub = $('sub').value.trim() !== ''; later(); }); });
  $('dish-form').addEventListener('submit', function (e) { e.preventDefault(); update(); });
  $('stl').addEventListener('click', function () { var m = parts(antenna, 1, true); save(stl(join([m[0].pos, m[1].pos])), '.stl'); });
  $('csv').addEventListener('click', function () { save(new Blob([csv(antenna)], { type: 'text/csv' }), '-profiles.csv'); });
  update();

  function number(id) { return parseFloat(String($(id).value).replace(',', '.')); }
  function later() { clearTimeout(timer); timer = setTimeout(update, 250); }
  function round(v, up) { var p = Math.pow(10, Math.floor(Math.log(v) / Math.LN10) - 2); return Number(((up ? Math.ceil(v / p - 1e-9) : Math.floor(v / p + 1e-9)) * p).toPrecision(3)); }      // three figures, up or down

  function update() {
    clearTimeout(timer);
    var R = C.RANGE, o = { f: number('freq'), D: number('dia'), fd: number('fd'), angle: number('angle'), taper: number('taper'), rms: number('rms'), struts: number('struts'), sub: 0 }, lam = C.C0 / o.f, problem = '';
    function inside(v, r) { return v >= r[0] && v <= r[1]; }
    if (!inside(o.f, R.freq)) problem = 'Enter a frequency from ' + R.freq[0] + ' to ' + R.freq[1] + ' GHz.';
    else {
      var a = round(R.size[0] * lam / 1000, true), b = round(R.size[1] * lam / 1000, false), e = Number((R.rms * lam).toPrecision(2));
      if (!inside(o.D, [a, b])) problem = 'Enter a dish diameter from ' + a + ' to ' + b + ' m at this frequency, which is 50 to 1500 wavelengths.';
      else if (!inside(o.fd, R.fd)) problem = 'Enter an f/D from ' + R.fd[0] + ' to ' + R.fd[1] + '.';
      else if (!inside(o.angle, R.angle)) problem = 'Enter a feed angle from ' + R.angle[0] + ' to ' + R.angle[1] + '°.';
      else if (!inside(o.taper, R.taper)) problem = 'Enter an edge taper from ' + R.taper[0] + ' to ' + R.taper[1] + ' dB.';
      else if (!(o.rms >= 0 && o.rms <= Math.min(e, R.rms * lam))) problem = 'Enter a surface error from 0 to ' + e + ' mm at this frequency.';
      else if (!inside(o.struts, R.struts)) problem = 'Enter 0 to ' + R.struts[1] + '% for the supports.';
    }
    if (!problem) {
      var best = C.geometry(o).best, lo = round(R.sub[0] * lam, true), hi = round(Math.min(R.sub[1] * o.D * 1000, R.sub[2] * lam), false);
      if (!ownSub) $('sub').value = best < 100 ? best.toFixed(1) : best.toFixed(0);
      else { o.sub = number('sub'); if (!inside(o.sub, [lo, hi])) problem = 'Enter a subreflector from ' + lo + ' to ' + hi + ' mm wide.'; }
    }
    $('dish-problem').textContent = problem;
    job++; stop();
    $('dish-out').hidden = !!problem;
    if (problem) { $('o-state').textContent = ''; if (worker) { worker.terminate(); worker = null; } return; }
    antenna = C.geometry(o);
    build(antenna);
    start(o);
  }

  // The solver runs in a background thread. Where that is not possible, it runs here in small steps
  function start(o) {
    last = o;
    $('o-state').textContent = 'Working out the currents on both reflectors…';
    if (worker === null) {
      try {
        worker = new Worker('assets/cassegrain-antenna.js?v=1');
        worker.onmessage = function (e) { receive(e.data); };
        worker.onerror = function () { worker = false; if (last) here(last, job); };
      } catch (e) { worker = false; }
    }
    if (worker) worker.postMessage({ id: job, o: o }); else here(o, job);
  }
  function here(o, id) { stop(); stop = C.run(o, function (m) { m.id = id; receive(m); }); }
  function receive(m) { if (m.id !== job) return; if (m.kind === 'result') result(antenna, m.e); else sidelobes(m.s); }

  function mm(v) { return v.toFixed(v < 20 ? 2 : v < 200 ? 1 : 0) + ' mm'; }
  function minus(v, k) { return v.toFixed(k).replace('-', '\u2212'); }

  function build(d) {
    $('s-f').textContent = mm(d.F);
    $('s-p').textContent = mm(d.depth);
    $('s-s').textContent = mm(d.sub) + ' (' + (d.sub / d.lam).toFixed(1) + ' wavelengths)';
    $('s-q').textContent = mm(d.subDepth);
    $('s-v').textContent = mm(d.subZ) + ' above the dish';
    $('s-z').textContent = mm(Math.abs(d.feedZ)) + (d.feedZ < 0 ? ' behind the dish' : ' above the dish');
    $('s-h').textContent = 'at least ' + mm(d.horn) + ' wide';
    $('s-e').textContent = d.ecc.toFixed(4);
    $('s-note').textContent = 'Heights are measured from the middle of the dish, where its surface would be without the hole for the feed.' + (d.hornShadow > d.sub ? ' The feed horn would block more of the dish than the subreflector. Choose a larger subreflector or a larger feed angle.' : '') + (d.size < 100 ? ' Edge effects are strong in a dish of less than 100 wavelengths, so the gain can be off by some tenths of a decibel.' : '');
    ['r-g', 'r-t', 'r-b', 'r-1', 'r-i', 'e-1', 'e-2', 'e-3', 'e-4', 'e-5', 'e-6'].forEach(function (id) { $(id).textContent = '…'; });
    section(d);
    if (!viewer) viewer = window.AntennaViewer.create($('dish-view'));
    if (!viewer) { $('dish-stage').hidden = true; return; }
    viewer.setParts(parts(d, 200 / d.dish), dims(d, 200 / d.dish));
  }

  function result(d, e) {
    var n = 57.3 / d.size > 1 ? 2 : 3, x = [], y = [], top = Math.ceil((e.y[0] + 1) / 10) * 10, i;
    $('r-g').textContent = e.gain.toFixed(1) + ' dBi';
    $('r-t').textContent = (100 * e.total).toFixed(0) + '%';
    $('r-b').textContent = e.beamwidth.toFixed(n) + '°';
    $('r-1').textContent = minus(e.sidelobe, 0) + ' dB at ' + e.sidelobeAngle.toFixed(2) + '°';
    ['pastSub', 'pastDish', 'illumination', 'blockage', 'supports', 'surface'].forEach(function (k, i) { var v = 10 * Math.log10(e[k]); $('e-' + (i + 1)).textContent = (v > 0.005 ? '+' : '') + minus(Math.abs(v) < 0.005 ? 0 : v, 2) + ' dB'; });
    for (i = e.x.length - 1; i > 0; i--) { x.push(-e.x[i]); y.push(e.y[i]); }
    x = x.concat(e.x).map(function (v) { return Number(v.toFixed(4)); }); y = y.concat(e.y);
    window.AntennaChart($('dish-beam'), { x: x, xLabel: 'Angle from the axis (°)', yLabel: 'Gain', unit: 'dBi', yMin: top - 50, yMax: top, series: [{ name: 'Gain', y: y }] });
    $('o-state').textContent = 'Working out the sidelobes…';
  }

  function sidelobes(s) {
    var ok = s.share >= 0.9;
    $('r-i').textContent = Math.floor(100 * s.share + 1e-9) + '% (' + (ok ? 'met' : 'not met') + ', 90% wanted)';
    $('r-n').textContent = ok ? '' : 'More peaks stay below the line with a larger feed angle, and often with one or two dB more edge taper.';
    window.AntennaChart($('dish-lobes'), { x: s.x.map(function (v) { return Number(v.toFixed(2)); }), xLabel: 'Angle from the axis (°)', yLabel: 'Gain', unit: 'dBi', yMin: -20, yMax: 30, series: [{ name: 'sidelobe peaks', y: s.y }, { name: 'ITU line', y: s.line, dash: true }] });
    $('o-state').textContent = '';
  }

  // ---------- drawing ----------

  // Cut through the antenna with rays from the feed. Colours and sizes are written into the drawing, so it does not depend on the stylesheet
  function section(d) {
    var W = 340, pad = 12, k = (W - 2 * pad) / d.dish, H = (Math.max(d.F, d.depth) + Math.max(0, -d.feedZ) + 2.2 * d.horn * (d.feedZ < 2.2 * d.horn ? 1 : 0)) * k + 44, base = 24 + Math.max(d.F, d.depth) * k, svg = document.createElementNS(NS, 'svg');
    function X(r) { return (W / 2 + r * k).toFixed(1); }
    function Y(z) { return (base - z * k).toFixed(1); }
    function add(tag, a, text) { var e = document.createElementNS(NS, tag); for (var q in a) e.setAttribute(q, a[q]); if (text) e.textContent = text; svg.appendChild(e); }
    function curve(R, f) { var p = ''; for (var i = -30; i <= 30; i++) p += (i > -30 ? 'L' : 'M') + X(R * i / 30) + ' ' + Y(f(Math.abs(R * i / 30))); return p; }
    H = Math.ceil(H);
    [['viewBox', '0 0 ' + W + ' ' + H], ['width', W * 1.6], ['height', Math.round(H * 1.6)], ['style', 'display:block;max-width:100%;height:auto'], ['role', 'img'], ['aria-label', 'Cut through the antenna: rays go from the feed up to the subreflector, down to the dish and out parallel to the axis'], ['fill', 'currentColor'], ['font-family', 'Barlow, system-ui, sans-serif'], ['font-size', 12]].forEach(function (a) { svg.setAttribute(a[0], a[1]); });
    [-1, -0.66, -0.33, 0.33, 0.66, 1].forEach(function (s) {
      var p = C.ray(d, Math.abs(s) * d.angle * 0.995), up = Math.max(d.F, p[3][1]);
      add('path', { d: 'M' + X(0) + ' ' + Y(d.feedZ) + p.slice(1, 3).map(function (q) { return 'L' + X(s < 0 ? -q[0] : q[0]) + ' ' + Y(q[1]); }).join('') + 'V' + Y(up), fill: 'none', stroke: '#c98f2e', 'stroke-width': 1 });
    });
    add('path', { d: curve(d.dish / 2, function (r) { return C.dishProfile(d, r)[0]; }), fill: 'none', stroke: '#3f6be0', 'stroke-width': 3.5, 'stroke-linecap': 'round' });
    add('path', { d: curve(d.sub / 2, function (r) { return C.subProfile(d, r)[0]; }), fill: 'none', stroke: '#3f6be0', 'stroke-width': 3.5, 'stroke-linecap': 'round' });
    var h = Math.max(d.horn / 2 * k, 2.5), l = Math.max(2.2 * d.horn * k, 9), y = Number(Y(d.feedZ)), x = W / 2;
    add('path', { d: 'M' + (x - h) + ' ' + y + 'h' + 2 * h + 'l' + (-0.66 * h) + ' ' + l + 'h' + (-0.68 * h) + 'z', fill: '#8a94ab' });
    add('text', { x: X(d.sub / 2 + 0.02 * d.dish), y: Number(Y(d.subZ + d.subDepth)) - 4 }, 'subreflector'); add('text', { x: x, y: y + l + 13, 'text-anchor': 'middle' }, 'feed'); add('text', { x: x, y: Math.min(H - 4, Number(Y(0)) + 17), 'text-anchor': 'middle' }, 'dish');
    $('dish-section').textContent = ''; $('dish-section').appendChild(svg);
  }

  // Body of revolution about z from a closed outline [r, z], counter-clockwise
  function turned(P, sides) {
    var v = [], n = P.length, c = [], s = [], i, j;
    for (i = 0; i <= sides; i++) { c.push(Math.cos(2 * Math.PI * (i % sides) / sides)); s.push(Math.sin(2 * Math.PI * (i % sides) / sides)); }
    function put(p, i) { v.push(p[0] * c[i], p[0] * s[i], p[1]); }
    for (j = 0; j < n; j++) {
      var a = P[j], b = P[(j + 1) % n];
      for (i = 0; i < sides; i++) { if (a[0] > 0) { put(a, i); put(a, i + 1); put(b, b[0] > 0 ? i + 1 : i); } if (b[0] > 0) { put(a, i); put(b, i + 1); put(b, i); } }
    }
    return new Float32Array(v);
  }

  // Straight rod between two points
  function rod(a, b, r) {
    var d = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], l = Math.sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]), u = [-d[1], d[0], 0], m = Math.sqrt(u[0] * u[0] + u[1] * u[1]), v = [], n = 16, A = [], B = [], i;
    d = d.map(function (x) { return x / l; }); u = u.map(function (x) { return x / m; });
    var w = [d[1] * u[2] - d[2] * u[1], d[2] * u[0] - d[0] * u[2], d[0] * u[1] - d[1] * u[0]];
    for (i = 0; i < n; i++) { var c = r * Math.cos(2 * Math.PI * i / n), s = r * Math.sin(2 * Math.PI * i / n), o = [0, 1, 2].map(function (k) { return u[k] * c + w[k] * s; }); A.push([a[0] + o[0], a[1] + o[1], a[2] + o[2]]); B.push([b[0] + o[0], b[1] + o[1], b[2] + o[2]]); }
    function t(p, q, r) { v.push.apply(v, p.concat(q, r)); }
    for (i = 0; i < n; i++) { var j = (i + 1) % n; t(A[i], A[j], B[j]); t(A[i], B[j], B[i]); if (i > 0 && i < n - 1) { t(A[0], A[i + 1], A[i]); t(B[0], B[i], B[i + 1]); } }
    return v;
  }

  // Dish, subreflector, feed and supports, times k. fine: for the download. The supports and the horn are only drawn
  function parts(d, k, fine) {
    function sheet(v) { return [2, 3, 4, 5, 6, 8, 10, 15, 20].reduce(function (a, b) { return Math.abs(b - v / 400) < Math.abs(a - v / 400) ? b : a; }); }
    var t = sheet(d.dish), u = sheet(4 * d.sub), hole = Math.min(1.2 * d.horn, 0.9 * d.sub) / 2, R = d.dish / 2, q = d.sub / 2, n = fine ? 40 : 22, front = [], back = [], sub = [], i, r, top = C.subProfile(d, q)[0] + u;
    if (!fine) { t = Math.max(t, d.dish / 250); }                                     // a very thin sheet would flicker in the picture
    for (i = 0; i <= n; i++) { r = hole + (R - hole) * i / n; back.push([r, C.dishProfile(d, r)[0] - t]); front.unshift([r, C.dishProfile(d, r)[0]]); }
    for (i = 0; i <= n / 2; i++) { r = q * i / (n / 2); sub.push([r, C.subProfile(d, r)[0]]); }
    sub.push([q, top], [0, top]);
    var out = [{ pos: turned(back.concat(front), fine ? 120 : 96), material: 'white' }, { pos: turned(sub, fine ? 120 : 64), material: 'white' }];
    if (!fine) {
      var h = d.horn / 2, l = 2.2 * d.horn, z = d.feedZ, low = Math.min(0, z - l - 0.02 * d.dish), legs = [], at = 0.36 * d.dish, foot = C.dishProfile(d, at)[0];
      out.push({ pos: turned([[0, low], [0.75 * h, low], [0.75 * h, z - l], [h, z], [0.9 * h, z], [0, z - 0.8 * l]], 48), material: 'brass' });
      for (i = 0; i < 4; i++) { var a = Math.PI / 4 + i * Math.PI / 2; legs = legs.concat(rod([at * Math.cos(a), at * Math.sin(a), foot], [0.93 * q * Math.cos(a), 0.93 * q * Math.sin(a), top - u / 2], d.dish / 260)); }
      out.push({ pos: new Float32Array(legs), material: 'steel' });
    }
    if (k !== 1) out.forEach(function (p) { for (var i = 0; i < p.pos.length; i++) p.pos[i] *= k; });
    return out;
  }
  function dims(d, k) {
    var R = d.dish / 2 * k, z = d.depth * k;
    return [{ a: [0, -R, z], b: [0, R, z], o: [-R - 12, 0, 0], t: d.D + ' m' }];
  }

  // ---------- files ----------

  function join(list) { var out = new Float32Array(list.reduce(function (n, p) { return n + p.length; }, 0)), o = 0; list.forEach(function (p) { out.set(p, o); o += p.length; }); return out; }
  function csv(d) {
    var rows = ['dish_radius_mm,dish_height_mm,subreflector_radius_mm,subreflector_height_mm'];
    for (var i = 0; i <= 400; i++) { var r = d.dish / 2 * i / 400, q = d.sub / 2 * i / 400; rows.push([r, C.dishProfile(d, r)[0], q, C.subProfile(d, q)[0]].map(function (v) { return Number(v.toFixed(4)); }).join(',')); }
    return rows.join('\n') + '\n';
  }
  function stl(mesh) {
    var n = mesh.length / 9, v = new DataView(new ArrayBuffer(84 + n * 50));
    v.setUint32(80, n, true);
    for (var i = 0; i < n; i++) for (var j = 0; j < 9; j++) v.setFloat32(84 + i * 50 + 12 + j * 4, mesh[i * 9 + j], true);
    return new Blob([v.buffer], { type: 'model/stl' });
  }
  function save(blob, end) {
    var a = document.createElement('a'), url = URL.createObjectURL(blob);
    a.href = url;
    a.download = 'cassegrain-' + antenna.D + 'm-' + antenna.f + 'ghz' + end;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
  }
})();
