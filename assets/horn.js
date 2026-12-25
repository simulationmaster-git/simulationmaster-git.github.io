// Horn calculator on SGH.html. The formulas are in calculators.js.
(function () {
  'use strict';
  var calc = window.AntennaCalc, $ = function (id) { return document.getElementById(id); };
  var viewer = null, mesh = null;

  // Estimated gain of the WR-90 horn that can be downloaded from this page
  var own = calc.hornRadii(22.86, 10.16, 40.13, 29.21, 43.11);
  gainChart($('wr90-gain'), 8.2, 12.4, 40.13, 29.21, own.rho1, own.rho2);

  calc.WAVEGUIDES.forEach(function (w, i) {
    var o = document.createElement('option');
    o.value = i; o.textContent = w.name + ', ' + w.f1 + ' to ' + w.f2 + ' GHz';
    if (w.name === 'WR-90') o.selected = true;
    $('guide').appendChild(o);
  });

  $('guide').addEventListener('change', function () {
    var w = calc.WAVEGUIDES[$('guide').value];
    $('freq').value = Number(((w.f1 + w.f2) / 2).toPrecision(3));
    update();
  });
  ['freq', 'gain', 'wall'].forEach(function (id) { $(id).addEventListener('input', update); });
  $('horn-form').addEventListener('submit', function (e) { e.preventDefault(); });
  $('stl').addEventListener('click', saveSTL);
  update();

  function gainChart(el, f1, f2, a1, b1, rho1, rho2) {
    var x = [], y = [];
    for (var i = 0; i <= 42; i++) {
      var f = f1 + (f2 - f1) * i / 42;
      x.push(Number(f.toFixed(2))); y.push(calc.hornGain(f, a1, b1, rho1, rho2));
    }
    var lo = Math.min.apply(null, y), hi = Math.max.apply(null, y);
    window.AntennaChart(el, {
      x: x, xLabel: 'Frequency (GHz)', yLabel: 'Estimated gain', unit: 'dBi',
      yMin: Math.floor((lo - 0.5) / 2) * 2, yMax: Math.ceil((hi + 0.5) / 2) * 2, series: [{ name: 'gain', y: y }]
    });
    return [lo, hi];
  }

  function number(id) { return parseFloat(String($(id).value).replace(',', '.')); }

  function update() {
    var w = calc.WAVEGUIDES[$('guide').value], f = number('freq'), g = number('gain'), t = number('wall');
    $('band').textContent = 'Inside ' + w.a + ' × ' + w.b + ' mm.';
    var problem = '';
    if (!(f >= w.f1 && f <= w.f2)) problem = 'Enter a frequency from ' + w.f1 + ' to ' + w.f2 + ' GHz, or choose another waveguide.';
    else if (!(g >= 15 && g <= 28)) problem = 'Enter a gain from 15 to 28 dBi. Outside that range this method is not reliable.';
    else if (!(t > 0 && t <= 10)) problem = 'Enter a wall thickness from 0.1 to 10 mm.';
    var h = problem ? null : calc.designHornForGain(f, g, w.a, w.b);
    if (!problem && !h) problem = 'No horn of this type reaches that gain. Try a slightly different gain.';
    $('horn-problem').textContent = problem;
    $('horn-out').hidden = !!problem;
    if (problem) return;

    var mm = function (v) { return v.toFixed(v < 20 ? 2 : 1) + ' mm'; };
    var range = gainChart($('horn-gain'), w.f1, w.f2, h.a1, h.b1, h.rho1, h.rho2);
    $('o-a').textContent = mm(h.a1);
    $('o-b').textContent = mm(h.b1);
    $('o-l').textContent = mm(h.length);
    $('o-g').textContent = h.gain.toFixed(1) + ' dBi at ' + f + ' GHz';
    $('o-r').textContent = range[0].toFixed(1) + ' to ' + range[1].toFixed(1) + ' dBi';

    mesh = hornMesh(w.a, w.b, h.a1, h.b1, h.length, t);
    if (!viewer) viewer = window.AntennaViewer.create($('horn-view'));
    if (!viewer) { $('horn-stage').hidden = true; return; }
    var z = w.a + h.length, s = h.a1 * 0.17, x = h.a1 / 2, y = h.b1 / 2;
    viewer.setParts([{ pos: mesh, material: 'brass' }], [
      { a: [-x, y + t, z], b: [x, y + t, z], o: [0, s, s / 2], t: h.a1.toFixed(1) },
      { a: [x + t, -y, z], b: [x + t, y, z], o: [s, 0, s / 2], t: h.b1.toFixed(1) },
      { a: [x + t, -y - t, w.a], b: [x + t, -y - t, z], o: [s / 2, -s, 0], t: h.length.toFixed(1) }
    ]);
  }

  // Closed solid: a waveguide stub as long as the waveguide is wide, then the flare
  function hornMesh(a, b, a1, b1, length, t) {
    function loop(w, h, z) { return [[-w / 2, -h / 2, z], [w / 2, -h / 2, z], [w / 2, h / 2, z], [-w / 2, h / 2, z]]; }
    var L = [
      loop(a + 2 * t, b + 2 * t, 0), loop(a + 2 * t, b + 2 * t, a), loop(a1 + 2 * t, b1 + 2 * t, a + length),
      loop(a1, b1, a + length), loop(a, b, a), loop(a, b, 0)
    ], out = [];
    for (var k = 0; k < L.length; k++) {
      var A = L[k], B = L[(k + 1) % L.length];
      for (var i = 0; i < 4; i++) {
        var j = (i + 1) % 4;
        out.push.apply(out, A[i].concat(A[j], B[j], A[i], B[j], B[i]));
      }
    }
    return new Float32Array(out);
  }

  function saveSTL() {
    var n = mesh.length / 9, v = new DataView(new ArrayBuffer(84 + n * 50));
    v.setUint32(80, n, true);
    for (var i = 0; i < n; i++) for (var j = 0; j < 9; j++) v.setFloat32(84 + i * 50 + 12 + j * 4, mesh[i * 9 + j], true);
    var a = document.createElement('a'), url = URL.createObjectURL(new Blob([v.buffer], { type: 'model/stl' }));
    a.href = url;
    a.download = 'horn-' + calc.WAVEGUIDES[$('guide').value].name.toLowerCase() + '-' + number('freq') + 'ghz-' + number('gain') + 'dbi.stl';
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
  }
})();
