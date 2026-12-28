// Shared by the deep space pages: moving drawings, fields and results. The calculations are in deep-space-math.js.
(function () {
  'use strict';
  var NS = 'http://www.w3.org/2000/svg';
  var $ = function (id) { return document.getElementById(id); };

  // ---------- drawings ----------

  function make(tag, attrs, parent, text) {
    var e = document.createElementNS(NS, tag);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    if (text !== undefined) e.textContent = text;
    if (parent) parent.appendChild(e);
    return e;
  }

  // The colours of the top band, each with a spare in case the stylesheet does not arrive
  var COLOUR = { deep: 'var(--blue-deep, #142d72)', blue: 'var(--blue, #1c3d92)', pale: 'var(--on-blue-soft, #d3def8)', brass: 'var(--brass, #ecc66e)', white: '#fff', veil: 'rgb(255 255 255 / 0.1)', faint: 'rgb(255 255 255 / 0.3)' };

  // A moving drawing at the top of a page.
  //   scene(box, draw, show): draw(svg, w, h, box) makes the parts and returns them, show(parts, seconds) puts them where they belong
  // The height and the colours are set here and never measured, so nothing depends on the stylesheet and nothing can grow. It is drawn
  // again only for a new width. It moves on every device, because it is small and slow: a click, the space bar or Enter stops it. It
  // rests while it is out of view. The word "Paused" needs the top right corner.
  function scene(box, draw, show) {
    var drawn = 0, parts = null, stop = null, clock = 0, before = 0, paused = false, seen = true, running = false;

    function fresh() {
      var w = box.clientWidth;
      if (!w || w === drawn) return;
      drawn = w;
      var h = Math.round(Math.max(300, Math.min(400, window.innerWidth * 0.34)));
      box.style.cssText = 'position:relative;overflow:hidden;cursor:pointer;-webkit-user-select:none;user-select:none;-webkit-tap-highlight-color:transparent;background:' + COLOUR.deep + ';height:' + h + 'px';
      box.textContent = '';
      var svg = make('svg', { viewBox: '0 0 ' + w + ' ' + h, width: w, height: h, 'aria-hidden': 'true', style: 'display:block;position:relative' }, box);
      parts = draw(svg, w, h, box);
      stop = make('g', {}, svg);
      make('rect', { x: w - 69, y: 7, width: 62, height: 24, fill: COLOUR.deep }, stop);
      make('text', { x: w - 38, y: 24, 'text-anchor': 'middle', 'font-size': 15, fill: COLOUR.white }, stop, 'Paused');
      update();
    }
    function update() {
      if (!parts) return;
      show(parts, clock);
      stop.style.display = paused ? '' : 'none';
    }
    function step(time) {
      if (paused || !seen) { running = false; before = 0; return; }
      if (before) clock += Math.min(100, time - before) / 1000;
      before = time;
      update();
      requestAnimationFrame(step);
    }
    function go() { if (!running && !paused && seen) { running = true; requestAnimationFrame(step); } }
    function toggle() {
      paused = !paused;
      box.title = paused ? 'Click to go on' : 'Click to pause';
      update();
      go();
    }

    fresh();
    new ResizeObserver(fresh).observe(box);
    new IntersectionObserver(function (e) { seen = e[e.length - 1].isIntersecting; go(); }).observe(box);
    box.tabIndex = 0;
    box.title = 'Click to pause';
    box.setAttribute('role', 'button');
    box.addEventListener('click', toggle);
    box.addEventListener('keydown', function (e) { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); toggle(); } });
    go();
  }

  // A dish that looks along +x, about 60 pixels wide at size 1
  function dish(parent, size, colour) {
    var g = make('g', {}, parent), face = make('g', { transform: 'rotate(90) scale(' + size + ')' }, g);
    make('path', { d: 'M-30 -6Q0 26 30 -6Z', fill: colour || COLOUR.brass, stroke: COLOUR.deep, 'stroke-width': 1.5 }, face);
    make('path', { d: 'M-22 -5L0 -27L22 -5', stroke: COLOUR.white, 'stroke-width': 1.8, fill: 'none' }, face);
    make('circle', { cx: 0, cy: -27, r: 3.5, fill: COLOUR.white }, face);
    return g;
  }
  // A spacecraft that looks along -x: a dish, a body and two booms
  function craft(parent, size) {
    var g = make('g', { transform: 'rotate(-90) scale(' + size + ')' }, make('g', {}, parent));
    make('path', { d: 'M-7 15L-38 34M7 15L34 40', stroke: COLOUR.white, 'stroke-width': 2, fill: 'none' }, g);
    make('rect', { x: -43, y: 28, width: 10, height: 13, fill: COLOUR.white }, g);
    make('circle', { cx: 35, cy: 41, r: 4, fill: COLOUR.white }, g);
    make('rect', { x: -10, y: 9, width: 20, height: 10, fill: COLOUR.brass }, g);
    make('path', { d: 'M-21 -5Q0 18 21 -5Z', fill: COLOUR.white, stroke: COLOUR.deep, 'stroke-width': 1.5 }, g);
    make('path', { d: 'M-14 -4L0 -17L14 -4', stroke: COLOUR.white, 'stroke-width': 1.5, fill: 'none' }, g);
    return g.parentNode;
  }

  // ---------- numbers and words ----------

  function minus(s) { return String(s).replace(/-(?=[\d.])/g, '\u2212'); }
  function fix(v, n) { var s = v.toFixed(n); return minus(Number(s) === 0 ? s.replace('-', '') : s); }
  // 25960.4 -> 25 960.4, and four digits stay together
  function group(v) { var p = String(v).split('.'); if (/\d{5}/.test(p[0])) p[0] = p[0].replace(/\B(?=(\d{3})+$)/g, '\u00a0'); return minus(p.join('.')); }
  function sig(v, n) { return Number(Number(v).toPrecision(n)); }
  // A number with a fitting prefix: big(1234567, 3, 'Hz') -> "1.23 MHz"
  function big(v, n, unit) {
    var a = Math.abs(v), steps = [[1e12, 'T'], [1e9, 'G'], [1e6, 'M'], [1e3, 'k'], [1, ''], [1e-3, 'm'], [1e-6, '\u00b5'], [1e-9, 'n'], [1e-12, 'p'], [1e-15, 'f'], [1e-18, 'a'], [1e-21, 'z']];
    for (var i = 0; i < steps.length; i++) if (sig(a, n) >= steps[i][0] || i === steps.length - 1) return minus(String(sig(v / steps[i][0], n))) + '\u00a0' + steps[i][1] + unit;
  }
  // 6300000 -> "6.3 million"
  function many(v, n) {
    var steps = [[1e12, ' trillion'], [1e9, ' billion'], [1e6, ' million']];
    for (var i = 0; i < 3; i++) if (sig(v, n) >= steps[i][0]) return group(sig(v / steps[i][0], n)) + steps[i][1];
    return group(sig(v, n));
  }
  // Seconds in the words that fit: "1.3 s", "7.8 min", "4 h 9 min", "24.1 h"
  function wait(s) {
    if (s < 59.95) return sig(s, 2) + '\u00a0s';
    if (s < 3570) return sig(s / 60, s < 594 ? 2 : 3) + '\u00a0min';
    var m = Math.round(s / 60);
    if (s < 36000) return Math.floor(m / 60) + '\u00a0h' + (m % 60 ? ' ' + m % 60 + '\u00a0min' : '');
    return (s / 3600).toFixed(1) + '\u00a0h';
  }
  function day(time, year) { return new Date(time).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: year === false ? undefined : 'numeric', timeZone: 'UTC' }); }
  function put(id, text) { $(id).textContent = text; }

  // ---------- fields ----------

  function typed(id) { return parseFloat($(id).value.replace(/\s/g, '').replace(',', '.').replace('\u2212', '-')); }

  // Reads the numbers of one tool and marks the wrong ones. fields: { id: ['a frequency', least, most, 'MHz'] }. Hidden fields do not count.
  function numbers(fields) {
    var v = {}, problem = '';
    for (var id in fields) {
      if ($(id).closest('[hidden]')) continue;
      var f = fields[id];
      v[id] = typed(id);
      var bad = !(v[id] >= f[1] && v[id] <= f[2]);
      $(id).setAttribute('aria-invalid', bad);
      if (bad && !problem) problem = 'Enter ' + f[0] + ' from ' + group(f[1]) + ' to ' + group(f[2]) + (f[3] ? (/^[°%]/.test(f[3]) ? '' : '\u00a0') + f[3] : '') + '.';
    }
    return { v: v, problem: problem };
  }

  // One tool: the numbers of a form go through "work", which fills the results. name: the form is name-form, the results are name-out
  function tool(name, fields, work) {
    function run() {
      var n = numbers(typeof fields === 'function' ? fields() : fields);
      put(name + '-problem', n.problem);
      $(name + '-out').hidden = !!n.problem;
      if (!n.problem) work(n.v);
    }
    $(name + '-form').addEventListener('input', run);
    $(name + '-form').addEventListener('submit', function (e) { e.preventDefault(); });
    run();
    return run;
  }

  window.DeepKit = { $: $, make: make, COLOUR: COLOUR, scene: scene, dish: dish, craft: craft, minus: minus, fix: fix, group: group, sig: sig, big: big, many: many, wait: wait, day: day, put: put, tool: tool };
})();
