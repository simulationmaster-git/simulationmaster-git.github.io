// Line charts for the calculators and the software page. No libraries needed.
//
//   AntennaChart(element, {
//     x: [8, 9, 10], xLabel: 'Frequency (GHz)', unit: 'dBi', yMin: 0, yMax: 20,
//     series: [{ name: 'Gain', y: [10, 11, 12], dash: false }]      (one or two lines)
//   });
//
// Optional: yText: function (v) { return 'text'; } writes the numbers on the vertical scale and in the tip.
// Calling it again on the same element redraws it with the new data.
// Elements with data-chart="name" are filled from assets/data/tool-examples.json.
(function () {
  'use strict';
  var NS = 'http://www.w3.org/2000/svg', count = 0;

  function make(tag, attrs, parent, text) {
    var e = document.createElementNS(NS, tag);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    if (text !== undefined) e.textContent = text;
    parent.appendChild(e);
    return e;
  }

  function html(tag, cls, parent, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    parent.appendChild(e);
    return e;
  }

  function ticks(lo, hi, count) {
    var raw = (hi - lo) / count, mag = Math.pow(10, Math.floor(Math.log(raw) / Math.LN10)), n = raw / mag;
    var step = (n < 1.5 ? 1 : n < 3.5 ? 2 : n < 7.5 ? 5 : 10) * mag, out = [];
    for (var v = Math.ceil(lo / step - 1e-9) * step; v <= hi + step * 1e-6; v += step) out.push(Math.round(v * 1e6) / 1e6);
    return out;
  }

  function sign(v) { return String(v).replace('-', '\u2212'); }

  function AntennaChart(el, data) {
    var first = !el._chart;
    el._chart = data;
    el.classList.add('chart');
    if (first) {
      new ResizeObserver(function () { draw(el); }).observe(el);
      el.addEventListener('pointermove', function (e) { read(el, e.clientX - el.getBoundingClientRect().left); });
      el.addEventListener('pointerdown', function (e) { read(el, e.clientX - el.getBoundingClientRect().left); });
      el.addEventListener('pointerleave', function () { clear(el); });
      el.addEventListener('focusout', function () { clear(el); });
      el.addEventListener('keydown', function (e) {
        var s = { ArrowLeft: -1, ArrowRight: 1 }[e.key], n = el._chart.x.length;
        if (!s) return;
        e.preventDefault();
        var i = el._i === undefined ? Math.floor(n / 2) : el._i + s * Math.max(1, Math.round(n / 60));
        show(el, Math.max(0, Math.min(n - 1, i)));
      });
    }
    draw(el);
  }

  function draw(el) {
    var d = el._chart, w = el.clientWidth;
    if (!w) return;
    var h = Math.round(Math.max(230, Math.min(320, w * 0.6))), m = { l: 44, r: 10, t: 26, b: 48 };
    el.textContent = ''; el._i = undefined;

    if (d.series.length > 1) {
      var legend = html('div', 'legend', el);
      d.series.forEach(function (s, i) {
        var item = html('span', '', legend);
        html('span', 'key' + (i ? ' k2' : '') + (s.dash ? ' dash' : ''), item);
        item.appendChild(document.createTextNode(s.name));
      });
    }

    var svg = make('svg', { viewBox: '0 0 ' + w + ' ' + h, height: h, role: 'img', tabindex: 0 }, el);
    svg.setAttribute('aria-label', (d.label || d.series.map(function (s) { return s.name; }).join(' and ')) +
      ' against ' + d.xLabel + '. Use the left and right arrow keys to read values.');
    var x0 = d.x[0], x1 = d.x[d.x.length - 1];
    var X = function (v) { return m.l + (v - x0) / (x1 - x0) * (w - m.l - m.r); };
    var Y = function (v) { return m.t + (d.yMax - v) / (d.yMax - d.yMin) * (h - m.t - m.b); };

    ticks(d.yMin, d.yMax, 5).forEach(function (v) {
      make('line', { class: 'grid', x1: m.l, x2: w - m.r, y1: Y(v), y2: Y(v) }, svg);
      make('text', { x: m.l - 8, y: Y(v) + 5, 'text-anchor': 'end' }, svg, d.yText ? d.yText(v) : sign(v));
    });
    ticks(x0, x1, w < 420 ? 4 : 7).forEach(function (v) {
      make('text', { x: X(v), y: h - m.b + 20, 'text-anchor': 'middle' }, svg, sign(v));
    });
    make('text', { x: 0, y: 13 }, svg, (d.yLabel ? d.yLabel + ' (' + d.unit + ')' : d.unit));
    make('text', { x: (m.l + w - m.r) / 2, y: h - 6, 'text-anchor': 'middle' }, svg, d.xLabel);

    // Lines that leave the plot are cut off at its edge
    var id = 'plot' + (++count), clip = make('clipPath', { id: id }, svg);
    make('rect', { x: m.l, y: m.t - 2, width: w - m.l - m.r + 2, height: h - m.t - m.b + 2 }, clip);
    d.series.forEach(function (s, i) {
      var p = s.y.map(function (v, j) { return (j ? 'L' : 'M') + X(d.x[j]).toFixed(1) + ' ' + Y(v).toFixed(1); }).join('');
      make('path', { class: 's' + (i + 1) + (s.dash ? ' dash' : ''), d: p, 'clip-path': 'url(#' + id + ')' }, svg);
    });
    el._map = { X: X, x0: x0, x1: x1, m: m, w: w, h: h, svg: svg };
  }

  function read(el, px) {
    var a = el._map, d = el._chart;
    if (!a) return;
    var v = a.x0 + (px - a.m.l) / (a.w - a.m.l - a.m.r) * (a.x1 - a.x0), best = 0;
    d.x.forEach(function (x, i) { if (Math.abs(x - v) < Math.abs(d.x[best] - v)) best = i; });
    show(el, best);
  }

  function clear(el) {
    if (el._cross) el._cross.remove();
    if (el._tip) el._tip.remove();
    el._cross = el._tip = null; el._i = undefined;
  }

  function show(el, i) {
    clear(el);
    var a = el._map, d = el._chart, x = a.X(d.x[i]);
    el._i = i;
    el._cross = make('line', { class: 'cross', x1: x, x2: x, y1: a.m.t, y2: a.h - a.m.b }, a.svg);
    var tip = el._tip = html('div', 'tip', el);
    d.series.forEach(function (s, k) {
      var row = html('div', '', tip);
      if (d.series.length > 1) html('span', 'key' + (k ? ' k2' : '') + (s.dash ? ' dash' : ''), row);
      html('b', '', row, d.yText ? d.yText(s.y[i], true) : sign(s.y[i].toFixed(1)) + ' ' + d.unit);
      row.appendChild(document.createTextNode(' ' + s.name));
    });
    html('div', '', tip, d.xLabel.replace(/ \(.*/, '') + ' ' + sign(d.x[i]) + ' ' + (/\(([^)]*)\)/.exec(d.xLabel) || ['', ''])[1]);
    var top = a.svg.offsetTop || a.svg.getBoundingClientRect().top - el.getBoundingClientRect().top;
    tip.style.top = top + a.m.t + 4 + 'px';
    var left = x + 10;
    if (left + tip.offsetWidth > a.w) left = Math.max(0, x - 10 - tip.offsetWidth);
    tip.style.left = left + 'px';
  }

  window.AntennaChart = AntennaChart;

  var boxes = document.querySelectorAll('[data-chart]');
  if (boxes.length) {
    fetch('assets/data/tool-examples.json').then(function (r) { return r.json(); }).then(function (all) {
      boxes.forEach(function (b) { if (all[b.getAttribute('data-chart')]) AntennaChart(b, all[b.getAttribute('data-chart')]); });
    }).catch(function () { /* the caption and screenshot still describe the result */ });
  }
})();
