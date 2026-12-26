// Slotted waveguide calculator on SLOT.html. The formulas are in slot-array.js.
(function () {
  'use strict';
  var S = window.SlotArray, calc = window.AntennaCalc, $ = function (id) { return document.getElementById(id); };
  var SHOWN = 12, MOST = 40;                      // slots in the picture, and the largest number that can be entered
  var viewer = null, antenna = null;

  calc.WAVEGUIDES.forEach(function (w, i) {
    var o = document.createElement('option');
    o.value = i; o.textContent = w.name + ', ' + w.f1 + ' to ' + w.f2 + ' GHz';
    if (w.name === 'WR-90') o.selected = true;
    $('guide').appendChild(o);
  });

  $('guide').addEventListener('change', function () {
    var w = calc.WAVEGUIDES[$('guide').value], f = Number(((w.f1 + w.f2) / 2).toPrecision(3)), lam = S.C0 / f;
    $('freq').value = f;
    $('wall').value = Number((0.035 * lam).toPrecision(1));
    $('width').value = Number((0.05 * lam).toPrecision(2));
    update();
  });
  ['freq', 'count', 'wall', 'width'].forEach(function (id) { $(id).addEventListener('input', update); });
  $('side').addEventListener('change', update);
  $('slot-form').addEventListener('submit', function (e) { e.preventDefault(); });
  $('slot-file').addEventListener('click', function () { save(new Blob([S.slotText(antenna.slots)], { type: 'text/plain' }), '.txt'); });
  $('stl').addEventListener('click', function () { save(stl(S.mesh(antenna)), '.stl'); });
  update();

  function number(id) { return parseFloat(String($(id).value).replace(',', '.')); }

  // Limits with two figures, rounded inwards
  function limits(range, lam) {
    var lo = range[0] * lam, hi = range[1] * lam, p = Math.pow(10, Math.floor(Math.log(lo) / Math.LN10) - 1), q = Math.pow(10, Math.floor(Math.log(hi) / Math.LN10) - 1);
    return [Number((Math.ceil(lo / p - 1e-9) * p).toPrecision(2)), Number((Math.floor(hi / q + 1e-9) * q).toPrecision(2))];
  }

  function update() {
    var w = calc.WAVEGUIDES[$('guide').value], f = number('freq'), n = number('count'), t = number('wall'), s = number('width'), lam = S.C0 / f, problem = '', d = null;
    $('band').textContent = 'Inside ' + w.a + ' × ' + w.b + ' mm.';
    if (!(f >= w.f1 && f <= w.f2)) problem = 'Enter a frequency from ' + w.f1 + ' to ' + w.f2 + ' GHz, or choose another waveguide.';
    else if (!(n >= 4 && n <= MOST && n === Math.round(n))) problem = 'Enter 4 to ' + MOST + ' slots.';
    else {
      var a = limits(S.RANGE.width, lam), b = limits(S.RANGE.wall, lam);
      if (!(s >= a[0] && s <= a[1])) problem = 'Enter a slot width from ' + a[0] + ' to ' + a[1] + ' mm at this frequency.';
      else if (!(t >= b[0] && t <= b[1])) problem = 'Enter a wall thickness from ' + b[0] + ' to ' + b[1] + ' mm at this frequency.' + (t > b[1] ? ' A thicker wall has to be milled down at the slots.' : '');
    }
    if (!problem) {
      d = S.design({ f: f, a: w.a, b: w.b, wall: t, width: s, n: n, sidelobes: Number($('side').value) });
      if (!d.slots) problem = d.need && d.need <= MOST ? 'The slots would have to be tilted too far. Enter at least ' + d.need + ' slots, or a lower frequency.' : 'A tilted slot is too long for this waveguide at this frequency. Enter a lower frequency' + (t > 0.03 * lam ? ' or a thinner wall.' : '.');
    }
    $('slot-problem').textContent = problem;
    $('slot-out').hidden = !!problem;
    if (problem) return;
    antenna = d;
    show(d, w, f);
  }

  function show(d, w, f) {
    var e = S.summary(d), b = S.band(d), dp = f < 30 ? 2 : 3, n = d.slots.length;
    function mm(v) { return v.toFixed(dp) + ' mm'; }
    function minus(v, k) { return v.toFixed(k).replace('-', '\u2212'); }
    $('o-d').textContent = mm(d.spacing);
    $('o-l').textContent = mm(d.length);
    $('o-g').textContent = e.gain.toFixed(1) + ' dBi';
    $('o-b').textContent = e.beamwidth.toFixed(1) + '°';
    $('o-c').textContent = 'about ' + Math.round(e.across) + '°';
    $('o-s').textContent = minus(e.sidelobes, 0) + ' dB';
    $('o-x').textContent = minus(e.cross, 0) + ' dB at ±' + Math.round(e.crossAngle) + '°';
    $('o-f').textContent = b ? b[0].toFixed(dp) + ' to ' + b[1].toFixed(dp) + ' GHz' : 'not at this frequency';

    var rows = document.createDocumentFragment();
    d.slots.forEach(function (s, i) {
      var tr = document.createElement('tr');
      [i + 1, s.position.toFixed(dp), minus(s.tilt, 1), s.depth.toFixed(dp)].forEach(function (v) { var c = document.createElement('td'); c.textContent = v; tr.appendChild(c); });
      rows.appendChild(tr);
    });
    $('o-rows').textContent = ''; $('o-rows').appendChild(rows);
    $('o-note').textContent = 'With the slot file, enter these sizes in the Python or MATLAB tool: ' + w.a + ' × ' + w.b + ' mm, wall ' + d.wall + ' mm, length ' + d.length.toFixed(2) + ' mm.';

    var x = [], fr = [], s11 = [], i;
    for (i = 0; i <= 720; i++) x.push(-90 + i / 4);
    var p = S.pattern(d, x), top = Math.ceil((Math.max(e.gain, e.gain + e.cross) + 1) / 10) * 10;
    window.AntennaChart($('slot-pattern'), {
      x: x, xLabel: 'Angle from the front (°)', yLabel: 'Gain', unit: 'dBi', yMin: top - 50, yMax: top,
      series: [{ name: 'co-polar', y: p.co.map(S.db) }, { name: 'cross-polar', y: p.cross.map(S.db), dash: true }]
    });
    var span = b ? Math.min(0.12, Math.max(0.02, 2.2 * Math.max(b[1] / f - 1, 1 - b[0] / f))) : 0.05;
    for (i = 0; i <= 120; i++) { fr.push(Number((f * (1 - span + 2 * span * i / 120)).toFixed(4))); s11.push(Math.max(-40, 20 * Math.log10(S.excite(d, fr[i]).s11))); }
    window.AntennaChart($('slot-s11'), { x: fr, xLabel: 'Frequency (GHz)', yLabel: 'S11', unit: 'dB', yMin: -40, yMax: 0, series: [{ name: 'S11', y: s11 }] });

    // The picture: with many slots only the part next to the closed end, or they would be too small to see
    var part = n > SHOWN ? { a: d.a, b: d.b, wall: d.wall, length: d.slots[SHOWN - 1].position + d.spacing, slots: d.slots.slice(0, SHOWN) } : d;
    $('o-part').textContent = n > SHOWN ? 'The picture shows the ' + SHOWN + ' slots next to the closed end. The downloads have all ' + n + '.' : '';
    if (!viewer) {
      viewer = window.AntennaViewer.create($('slot-view'));
      if (viewer) new ResizeObserver(fit).observe($('slot-view'));
    }
    if (!viewer) { $('slot-stage').hidden = true; return; }
    fit();
    var X = d.a / 2 + d.wall, Y = d.b / 2 + d.wall, L = part.length, z = L - d.slots[0].position, o = 0.35 * d.a;
    viewer.setParts([{ pos: S.mesh(part), material: 'brass' }], [
      n > SHOWN ? { a: [X, -Y, z - d.spacing], b: [X, -Y, z], o: [o / 2, -o, 0], t: d.spacing.toFixed(1) } : { a: [X, -Y, 0], b: [X, -Y, L], o: [o / 2, -o, 0], t: L.toFixed(1) }
    ]);
  }

  // The waveguide is long and thin, so it can be drawn larger where the picture is wide
  function fit() {
    var el = $('slot-view');
    if (!el.clientHeight) return;
    viewer.zoom = Math.min(1.9, Math.max(1.3, el.clientWidth / el.clientHeight));
    viewer.draw();
  }

  // Binary STL
  function stl(mesh) {
    var n = mesh.length / 9, v = new DataView(new ArrayBuffer(84 + n * 50));
    v.setUint32(80, n, true);
    for (var i = 0; i < n; i++) for (var j = 0; j < 9; j++) v.setFloat32(84 + i * 50 + 12 + j * 4, mesh[i * 9 + j], true);
    return new Blob([v.buffer], { type: 'model/stl' });
  }

  function save(blob, end) {
    var a = document.createElement('a'), url = URL.createObjectURL(blob);
    a.href = url;
    a.download = 'slots-' + calc.WAVEGUIDES[$('guide').value].name.toLowerCase() + '-' + antenna.f + 'ghz-' + antenna.slots.length + end;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
  }
})();
