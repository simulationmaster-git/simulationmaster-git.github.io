// Phased array calculator on ARRAY.html. The solver is in array-antenna.js and the shapes are in array-shape.js.
(function () {
  'use strict';
  var A = window.ArrayAntenna, S = window.ArrayShape, $ = function (id) { return document.getElementById(id); };
  var FIRST = { f: 10, step: 15, eps: 3.55, tan: 0.0027, h: 1.524 };             // the example
  var own = { step: false, h: false };             // sizes typed by the user do not follow the frequency any more
  var ROOM = [[-88, -50, -88], [88, 100, 88]];    // what the 3D pictures leave room for: the panel is 120 wide and the beam about 100 high
  var design = null, viewer = null, scale = 1, last = 0, timer = 0, rest = 0, cost = 0, job = 0, queued = false;

  // ---------- solver ----------

  // The slow part, half a second for a new patch, runs in a background thread. Where that is not possible, it runs here
  var worker = null, known = {}, waiting = {};
  function solve(o, done) {
    var key = [o.f, o.step, o.eps, o.tan, o.h].join();
    if (known[key]) { done(known[key]); return; }
    if (waiting[key]) { waiting[key].jobs.push(done); return; }
    waiting[key] = { o: o, jobs: [done] };
    if (worker === null) {
      try {
        worker = new Worker('assets/array-antenna.js?v=1');
        worker.onmessage = function (e) { receive(e.data.id, e.data.result); };
        worker.onerror = function () { worker = false; Object.keys(waiting).forEach(here); };
      } catch (e) { worker = false; }
    }
    if (worker) worker.postMessage({ id: key, o: { f: o.f, step: o.step, eps: o.eps, tan: o.tan, h: o.h } }); else here(key);
  }
  function here(key) { setTimeout(function () { if (waiting[key]) receive(key, A.work(waiting[key].o)); }, 30); }
  function receive(key, result) {
    var w = waiting[key];
    known[key] = result; delete waiting[key];
    if (w) w.jobs.forEach(function (f) { f(result); });
  }
  function merge(a, b) { var out = {}, k; for (k in a) out[k] = a[k]; for (k in b) out[k] = b[k]; return out; }

  // ---------- the panel at the top of the page: the beam follows one satellite, then jumps to the next ----------

  solve(FIRST, function (w) {
    var el = $('array'), v = window.AntennaViewer.create(el), SIZE = 100, PERIOD = 18, tag = document.createElement('span'), clock = 5.4, before = 0, paused = false, seen = true, running = false;
    if (!v) return;                                 // the picture stays in place
    var d = merge(FIRST, { nx: 8, ny: 8, side: 0, bits: 0, e: w.e, grid: w.grid }), up = d.h, body = S.satellite(5.5), panel = S.panel(d, 1), n = panel.length, RAD = Math.PI / 180;
    var TRACK = [[20, 15], [-3, 42]];                 // how far each satellite passes beside the top of the sky, and its heading (degrees)
    var off = new Float32Array(0), W = 60;
    el.viewer = v;
    v.setParts(panel.concat([{ pos: off, normals: off, material: 'gold' }, { pos: off, normals: off, material: 'white' }, { pos: off, normals: off, material: 'white' }]), [
      { a: [-W, 0, W], b: [W, 0, W], o: [0, 0, 14], t: '120' }, { a: [W, 0, -W], b: [W, 0, W], o: [14, 0, 0], t: '120' }
    ], ROOM);

    function show() {
      var best = null;
      TRACK.forEach(function (q, i) {
        var a = (-90 + 180 * ((clock / PERIOD + i / 2) % 1)) * RAD, c = q[0] * RAD, h = q[1] * RAD, x = Math.sin(a), y = Math.sin(c) * Math.cos(a), z = Math.cos(c) * Math.cos(a), g = [x * Math.cos(h) - y * Math.sin(h), z, -(x * Math.sin(h) + y * Math.cos(h))], pos = off, nor = off;
        if (Math.abs(a) < 80 * RAD) {
          pos = new Float32Array(body.pos); nor = body.normals;
          for (var j = 0; j < pos.length; j += 3) { pos[j] += 1.15 * SIZE * g[0]; pos[j + 1] += up + 1.15 * SIZE * g[1]; pos[j + 2] += 1.15 * SIZE * g[2]; }
        }
        v.replace(n + 1 + i, pos, nor);
        if (Math.abs(a) <= 45 * RAD && !best) best = g;
      });
      var beam = S.beam(A, A.panel(d, Math.acos(best[1]) / RAD, Math.atan2(-best[2], best[0]) / RAD), SIZE, up);
      v.replace(n, beam.pos, beam.normals);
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
  });

  // ---------- calculator ----------

  ['freq', 'nx', 'ny', 'step', 'eps', 'tan', 'h', 'noise', 'power'].forEach(function (id) { $(id).addEventListener('input', function () { if (id in own) own[id] = $(id).value.trim() !== ''; later(); }); });
  ['side', 'bits'].forEach(function (id) { $(id).addEventListener('change', update); });
  $('board').addEventListener('change', function () {
    var b = A.BOARDS[$('board').value];
    $('f-eps').hidden = $('f-tan').hidden = !!b;
    if (b) { $('eps').value = b.eps; $('tan').value = b.tan; own.h = false; }
    update();
  });
  ['theta', 'phi'].forEach(function (id) { $(id).addEventListener('input', turn); });
  $('array-form').addEventListener('submit', function (e) { e.preventDefault(); update(); });
  $('dxf').addEventListener('click', function () { save(S.dxf(design), 'image/vnd.dxf', '-board.dxf'); });
  $('csv').addEventListener('click', function () { save(S.phases(beam()), 'text/csv', '-phases-' + Math.round(number('theta')) + '-' + Math.round(number('phi')) + '.csv'); });
  update();

  function number(id) { return parseFloat(String($(id).value).replace(',', '.')); }
  function later() { clearTimeout(timer); timer = setTimeout(update, 350); }
  function minus(v, k) { var t = v.toFixed(k); return (Number(t) === 0 ? t.replace('-', '') : t).replace('-', '\u2212'); }
  // Limits with three figures, rounded inwards
  function limits(lo, hi) { return [lo, hi].map(function (v, i) { var p = Math.pow(10, Math.floor(Math.log(v) / Math.LN10) - 1); return Number(((i ? Math.floor(v / p + 1e-9) : Math.ceil(v / p - 1e-9)) * p).toPrecision(2)); }); }

  function update() {
    clearTimeout(timer);
    var R = A.RANGE, f = number('freq'), lam = A.C0 / f, o = { f: f, side: Number($('side').value), bits: Number($('bits').value), sky: 30 }, problem = '', name = $('board').value;
    if (!(f >= R.freq[0] && f <= R.freq[1])) problem = 'Enter a frequency from ' + R.freq[0] + ' to ' + R.freq[1] + ' GHz.';
    else {
      if (!own.step) $('step').value = Number((lam / 2).toPrecision(3));
      if (!own.h) $('h').value = A.usualBoard(f, name);
      ['nx', 'ny', 'step', 'eps', 'tan', 'h', 'noise', 'power'].forEach(function (id) { o[id] = number(id); });
      var s = limits(R.step[0] * lam, R.step[1] * lam), h = limits(R.h[0] * lam, R.h[1] * lam / Math.sqrt(o.eps > 1 ? o.eps : 1));
      function whole(v) { return v >= R.n[0] && v <= R.n[1] && v === Math.round(v); }
      if (!whole(o.nx) || !whole(o.ny)) problem = 'Enter ' + R.n[0] + ' to ' + R.n[1] + ' patches in a row, and as many rows.';
      else if (!(o.step >= s[0] && o.step <= s[1])) problem = 'Enter a distance of the patches from ' + s[0] + ' to ' + s[1] + ' mm at this frequency.';
      else if (!(o.eps >= R.eps[0] && o.eps <= R.eps[1])) problem = 'Enter a dielectric constant from ' + R.eps[0] + ' to ' + R.eps[1] + '.';
      else if (!(o.tan >= R.tan[0] && o.tan <= R.tan[1])) problem = 'Enter a loss tangent from ' + R.tan[0] + ' to ' + R.tan[1] + '.';
      else if (!(o.h >= h[0] && o.h <= h[1])) problem = 'Enter a board thickness from ' + h[0] + ' to ' + h[1] + ' mm at this frequency.';
      else if (!(o.noise >= 0 && o.noise <= 30)) problem = 'Enter a noise figure from 0 to 30 dB.';
      else if (!(o.power >= -30 && o.power <= 60)) problem = 'Enter a power from \u221230 to 60 dBm.';
      var b = A.BOARDS[name], usual = b ? b.h.filter(function (v) { return v >= h[0] && v <= h[1]; }) : [];
      $('h-help').textContent = usual.length ? 'Usual here: ' + usual.join(', ') + ' mm.' : 'A thicker board gives more bandwidth.';
    }
    $('array-problem').textContent = problem;
    var id = ++job;
    if (problem) { $('array-out').hidden = true; $('o-state').textContent = ''; return; }
    var wait = setTimeout(function () { $('o-state').textContent = 'Working out the patches and how they act on each other…'; }, 60);
    solve(o, function (w) {
      clearTimeout(wait);
      if (id !== job) return;
      $('o-state').textContent = '';
      if (w.e.side > 0.92 * o.step) { $('array-problem').textContent = 'The patches do not fit next to each other. Use a board with a higher dielectric constant or a larger distance.'; $('array-out').hidden = true; return; }
      show(merge(o, { e: w.e, grid: w.grid, scan: w.scan, sweep: w.sweep }));
    });
  }

  function mm(v) { return v.toFixed(v < 100 ? 2 : 1); }

  function show(d) {
    var W = d.nx * d.step, H = d.ny * d.step, lam = A.C0 / d.f, b = A.band(d.sweep, d.f, -10), n = d.f < 10 ? 3 : 2;
    design = d;
    $('array-out').hidden = false;
    $('s-size').textContent = Number(W.toFixed(1)) + ' × ' + Number(H.toFixed(1)) + ' mm';
    $('s-patch').textContent = mm(d.e.side) + ' × ' + mm(d.e.side) + ' mm';
    $('s-step').textContent = Number(d.step.toFixed(3)) + ' mm (' + (d.step / lam).toFixed(2) + ' wavelengths)';
    $('s-pin').textContent = d.e.pin.toFixed(1) + ' mm thick';
    $('s-feed').textContent = mm(d.e.feed) + ' mm from the middle, along the row';
    $('s-hole').textContent = mm(d.e.hole) + ' mm wide';
    $('r-band').textContent = !b ? 'not at this frequency' : (b[0] ? b[0].toFixed(n) : '<' + d.sweep[0].f.toFixed(n)) + ' to ' + (b[1] ? b[1].toFixed(n) : '>' + d.sweep[d.sweep.length - 1].f.toFixed(n)) + ' GHz';

    var p = beam(), top = A.db(d.grid[0][0] * p.sum * p.sum / p.sq), x = d.scan.map(function (r) { return r.theta; }), roof = Math.ceil(top + 0.5);
    function low(v, lo, hi) { return Math.min(Math.max(v, lo - (hi - lo)), hi + (hi - lo)); }
    function chart(id, unit, name, lo, hi, a, c) { window.AntennaChart($(id), { x: x, xLabel: 'Steering angle (°)', yLabel: name, unit: unit, yMin: lo, yMax: hi, series: [{ name: 'along the rows', y: a.map(function (v) { return low(v, lo, hi); }) }, { name: 'across the rows', y: c.map(function (v) { return low(v, lo, hi); }), dash: true }] }); }
    chart('array-scan', 'dBi', 'Gain', roof - 15, roof, d.scan.map(function (r) { return top + r.along; }), d.scan.map(function (r) { return top + r.across; }));
    chart('array-match', 'dB', 'S11', -30, 0, d.scan.map(function (r) { return r.s11[0]; }), d.scan.map(function (r) { return r.s11[1]; }));
    window.AntennaChart($('array-s11'), { x: d.sweep.map(function (r) { return Number(r.f.toFixed(4)); }), xLabel: 'Frequency (GHz)', yLabel: 'S11', unit: 'dB', yMin: -30, yMax: 0, series: [{ name: 'S11', y: d.sweep.map(function (r) { return low(r.s11, -30, 0); }) }] });

    if (!viewer && $('array-stage').style.display !== 'none') {
      viewer = window.AntennaViewer.create($('array-view'));
      if (!viewer) $('array-stage').style.display = 'none';
    }
    if (viewer) {                                   // drawn in a size that suits the viewer, whatever the frequency
      var k = scale = 120 / Math.max(W, H), off = new Float32Array(0), parts = S.panel(d, k), w = W / 2 * k, h = H / 2 * k;
      last = parts.length;
      viewer.setParts(parts.concat([{ pos: off, normals: off, material: 'gold' }]), [{ a: [-w, 0, h], b: [w, 0, h], o: [0, 0, 14], t: String(Number(W.toFixed(1))) }, { a: [w, 0, -h], b: [w, 0, h], o: [14, 0, 0], t: String(Number(H.toFixed(1))) }], ROOM);
    }
    point();
  }

  function beam() { return A.panel(design, number('theta'), number('phi')); }

  // The sliders call this for every step. One picture per frame is enough. On a slow device the map and the chart follow when the slider rests
  function turn() {
    if (queued || !design) return;
    queued = true;
    requestAnimationFrame(function () {
      queued = false;
      clearTimeout(rest);
      if (cost < 40) point(); else { quick(beam()); rest = setTimeout(point, 150); }
    });
  }

  // What is worked out at once: the phases, the gain and the beam in the 3D view
  function quick(p) {
    var d = design, u = A.direction(p.theta, p.phi), gain = A.db(A.gain(p, u[0], u[1])), ahead = A.db(d.grid[0][0] * p.sum * p.sum / p.sq), k = -360 / p.lam * d.step;
    $('theta-out').textContent = p.theta + '°';
    $('phi-out').textContent = minus(p.phi, 0) + '°';
    $('s-x').textContent = minus(k * u[0], 1) + '° from patch to patch';
    $('s-y').textContent = minus(k * u[1], 1) + '° from row to row';
    $('r-gain').textContent = gain.toFixed(1) + ' dBi';
    $('r-loss').textContent = minus(ahead - gain, 1) + ' dB';
    if (viewer) { var m = S.beam(A, p, 104, d.h * scale); viewer.replace(last, m.pos, m.normals); viewer.draw(); }
  }

  function point() {
    var start = Date.now(), d = design, p = beam(), n = A.points(d), G = A.skyMap(p, n), s = A.summary(p, G, n), t = [], a = [], c = [], step = Math.max(d.nx, d.ny) > 24 ? 0.25 : 0.5, top = Math.ceil((s.ahead + 1) / 5) * 5;
    clearTimeout(rest);
    quick(p);
    $('r-width').textContent = [s.width, s.across].map(function (v) { return v === null ? 'to the horizon' : v.toFixed(1) + '°'; }).join(' × ');
    $('r-side').textContent = s.side ? s.side.db < 0.05 ? 'as strong as the beam' : s.side.db.toFixed(1) + ' dB below the beam' : 'none';
    $('r-s11').textContent = minus(s.s11, 0) + ' dB';
    $('r-second').textContent = s.grating >= A.STEER ? 'at no angle up to ' + A.STEER + '°' : 'from ' + Math.ceil(s.grating) + '° on, in this direction';
    $('r-dish').textContent = s.dish >= 1000 ? (s.dish / 1000).toFixed(2) + ' m' : (s.dish / 10).toFixed(0) + ' cm';
    $('r-gt').textContent = minus(s.gt, 1) + ' dB/K';
    $('r-eirp').textContent = minus(s.eirp, 1) + ' dBW';
    for (var i = -90; i <= 90; i += step) { t.push(i); a.push(Math.max(A.db(A.cut(p, i, false)), top - 90)); c.push(Math.max(A.db(A.cut(p, i, true)), top - 90)); }
    window.AntennaChart($('array-cut'), { x: t, xLabel: 'Angle (°)', yLabel: 'Gain', unit: 'dBi', yMin: top - 45, yMax: top, series: [{ name: 'plane of steering', y: a }, { name: 'across it', y: c, dash: true }] });
    map(p, G, n, s.gain);
    cost = Date.now() - start;
  }

  // ---------- map of the sky ----------

  var sky = $('sky'), paper = sky.getContext('2d'), SIDE = sky.width, small = document.createElement('canvas');
  function colour(name) { var t = getComputedStyle(document.documentElement).getPropertyValue(name).trim(); return [1, 3, 5].map(function (i) { return parseInt(t.slice(i, i + 2), 16); }); }

  function map(p, G, n, gain) {
    var dark = window.matchMedia('(prefers-color-scheme: dark)').matches, stops = [colour('--mist'), colour('--line-1'), dark ? [240, 245, 255] : [8, 20, 66]], g = small.getContext('2d'), r = SIDE / 2 - 4, i, j, k;
    small.width = small.height = n;
    var image = g.createImageData(n, n), data = image.data;
    for (i = 0; i < n; i++) for (j = 0; j < n; j++) {        // u to the right, v upwards
      var q = Math.min(1, Math.max(0, 1 + (A.db(G[i * n + j]) - gain) / 40)) * 2, s = Math.min(1, Math.floor(q)), o = ((n - 1 - j) * n + i) * 4;
      for (k = 0; k < 3; k++) data[o + k] = stops[s][k] + (stops[s + 1][k] - stops[s][k]) * (q - s);
      data[o + 3] = 255;
    }
    g.putImageData(image, 0, 0);
    paper.clearRect(0, 0, SIDE, SIDE);
    paper.save(); paper.beginPath(); paper.arc(SIDE / 2, SIDE / 2, r, 0, 2 * Math.PI); paper.clip();
    paper.imageSmoothingEnabled = true; paper.drawImage(small, SIDE / 2 - r, SIDE / 2 - r, 2 * r, 2 * r);
    paper.restore();
    var style = getComputedStyle(document.documentElement), ink = style.getPropertyValue('--ink').trim(), soft = style.getPropertyValue('--soft').trim();
    paper.strokeStyle = soft; paper.lineWidth = 2; paper.fillStyle = ink; paper.textAlign = 'center'; paper.textBaseline = 'bottom'; paper.font = '600 27px "Barlow Semi Condensed", sans-serif'; paper.lineJoin = 'round';
    [30, 60, 90].forEach(function (a) {
      var R = r * Math.sin(a * Math.PI / 180);
      paper.globalAlpha = 0.7; paper.beginPath(); paper.arc(SIDE / 2, SIDE / 2, R, 0, 2 * Math.PI); paper.stroke(); paper.globalAlpha = 1;
      paper.strokeStyle = 'rgb(' + stops[0].join() + ')'; paper.lineWidth = 6; paper.strokeText(a + '°', SIDE / 2, SIDE / 2 + R - 4); paper.fillText(a + '°', SIDE / 2, SIDE / 2 + R - 4); paper.strokeStyle = soft; paper.lineWidth = 2;
    });
    var u = A.direction(p.theta, p.phi);              // a ring around the beam
    paper.strokeStyle = style.getPropertyValue('--line-2').trim(); paper.lineWidth = 5; paper.beginPath(); paper.arc(SIDE / 2 + r * u[0], SIDE / 2 - r * u[1], 15, 0, 2 * Math.PI); paper.stroke();
  }

  // A click on the map points the beam there. With a mouse, it can also be dragged
  function aim(e) {
    var b = sky.getBoundingClientRect(), r = (SIDE / 2 - 4) / SIDE, u = ((e.clientX - b.left) / b.width - 0.5) / r, v = (0.5 - (e.clientY - b.top) / b.height) / r, a = Math.asin(Math.min(1, Math.sqrt(u * u + v * v))) * 180 / Math.PI;
    $('theta').value = Math.min(A.STEER, Math.round(a));
    if (a > 0.5) $('phi').value = Math.round(Math.atan2(v, u) * 180 / Math.PI);
    turn();
  }
  sky.addEventListener('click', aim);
  sky.addEventListener('pointermove', function (e) { if (e.pointerType === 'mouse' && e.buttons === 1) aim(e); });
  var theme = window.matchMedia('(prefers-color-scheme: dark)');
  if (theme.addEventListener) theme.addEventListener('change', turn);
  if (document.fonts) document.fonts.ready.then(turn);

  // ---------- files ----------

  function save(data, type, end) {
    var a = document.createElement('a'), url = URL.createObjectURL(new Blob([data], { type: type }));
    a.href = url;
    a.download = 'phased-array-' + design.f + 'ghz-' + design.nx + 'x' + design.ny + end;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
  }
})();
