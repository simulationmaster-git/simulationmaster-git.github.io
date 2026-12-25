// Patch calculator on PATCH.html. The formulas are in calculators.js.
(function () {
  'use strict';
  var calc = window.AntennaCalc, $ = function (id) { return document.getElementById(id); }, last = null;

  $('material').addEventListener('change', function () {
    if ($('material').value) $('er').value = $('material').value;
    update();
  });
  $('er').addEventListener('input', function () {
    var m = $('material');
    m.value = $('er').value;
    if (m.selectedIndex < 0) m.value = '';
    update();
  });
  ['pf', 'ph'].forEach(function (id) { $(id).addEventListener('input', update); });
  $('patch-form').addEventListener('submit', function (e) { e.preventDefault(); });
  new ResizeObserver(draw).observe($('patch-draw'));
  update();

  function number(id) { return parseFloat(String($(id).value).replace(',', '.')); }

  function update() {
    var f = number('pf'), er = number('er'), h = number('ph'), problem = '';
    if (!(f >= 0.3 && f <= 40)) problem = 'Enter a frequency from 0.3 to 40 GHz.';
    else if (!(er >= 1 && er <= 12)) problem = 'Enter a dielectric constant from 1 to 12.';
    else if (!(h >= 0.1 && h <= 10)) problem = 'Enter a board thickness from 0.1 to 10 mm.';
    else if (h > 0.08 * calc.C0 / f / Math.sqrt(er)) problem = 'This board is too thick for the method at ' + f + ' GHz. Use a thinner board or a lower frequency.';
    $('patch-problem').textContent = problem;
    $('patch-out').hidden = !!problem;
    if (problem) return;
    last = calc.designPatch(f, er, h, 50);
    var mm = function (v) { return v.toFixed(v < 10 ? 2 : 1) + ' mm'; };
    $('p-w').textContent = mm(last.W); $('p-l').textContent = mm(last.L);
    $('p-i').textContent = mm(last.inset); $('p-f').textContent = mm(last.line);
    $('p-e').textContent = last.ereff.toFixed(2); $('p-r').textContent = Math.round(last.Rin) + ' Ω';
    draw();
  }

  function draw() {
    var svg = $('patch-draw'), w = svg.clientWidth, h = svg.clientHeight, d = last;
    if (!d || !w) return;
    var gap = d.line / 2, bw = d.W * 1.95, bh = d.L * 2.65, top = d.L * 0.82;
    var s = Math.min((w - 24) / bw, (h - 24) / bh), x0 = (w - bw * s) / 2, y0 = (h - bh * s) / 2, cx = w / 2;
    var px = cx - d.W * s / 2, py = y0 + top * s, pw = d.W * s, pl = d.L * s, i = d.inset * s, lw = d.line * s / 2, g = gap * s;
    svg.textContent = '';
    function el(tag, at, text) {
      var e = document.createElementNS('http://www.w3.org/2000/svg', tag);
      for (var k in at) e.setAttribute(k, at[k]);
      if (text) e.textContent = text;
      svg.appendChild(e);
    }
    el('rect', { x: x0, y: y0, width: bw * s, height: bh * s, fill: '#33543f' });
    // one outline: patch, two inset cuts, feed line to the board edge
    el('path', { fill: '#dd9062', d: 'M' + px + ' ' + py + 'h' + pw + 'v' + pl + 'H' + (cx + lw + g) + 'v' + -i + 'h' + -g + 'V' + (y0 + bh * s) +
      'h' + -2 * lw + 'V' + (py + pl - i) + 'h' + -g + 'v' + i + 'H' + px + 'z' });
    function dim(x1, y1, x2, y2, text, tx, ty, anchor) {
      el('path', { d: 'M' + x1 + ' ' + y1 + 'L' + x2 + ' ' + y2, stroke: '#fff', 'stroke-width': 1.2, fill: 'none' });
      var v = x1 === x2, a = 4;
      [[x1, y1, 1], [x2, y2, -1]].forEach(function (p) {
        el('path', { fill: '#fff', d: v
          ? 'M' + p[0] + ' ' + p[1] + 'l' + -a + ' ' + 9 * p[2] + 'h' + 2 * a + 'z'
          : 'M' + p[0] + ' ' + p[1] + 'l' + 9 * p[2] + ' ' + -a + 'v' + 2 * a + 'z' });
      });
      el('text', { x: tx, y: ty, fill: '#fff', 'text-anchor': anchor, 'font-size': 15, 'font-weight': 600, 'font-family': 'Barlow Semi Condensed, sans-serif' }, text);
    }
    var top1 = py - 14, right = px + pw + 14;
    dim(px, top1, px + pw, top1, d.W.toFixed(1), cx, top1 - 8, 'middle');
    dim(right, py, right, py + pl, d.L.toFixed(1), right + 8, py + pl / 2 + 5, 'start');
    var ix = px - 14;
    dim(ix, py + pl - i, ix, py + pl, d.inset.toFixed(1), ix - 8, py + pl - i / 2 + 5, 'end');
    el('path', { d: 'M' + ix + ' ' + (py + pl - i) + 'H' + (cx - lw - g), stroke: '#fff', 'stroke-width': 0.8, 'stroke-opacity': 0.7, fill: 'none' });
    el('text', { x: cx + lw + 10, y: y0 + bh * s - 14, fill: '#fff', 'font-size': 15, 'font-weight': 600, 'font-family': 'Barlow Semi Condensed, sans-serif' }, d.line.toFixed(2) + ' wide');
  }
})();
