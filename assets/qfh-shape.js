// Shapes for QFH.html: both loops, the head for the mast and its lid. Triangles in mm. Needs wire-shape.js and qfh-antenna.js.
// Nothing here touches the page. The Python tool on that page makes the same shapes. d is the result of design() in qfh-antenna.js.
(function (root) {
  'use strict';
  var node = typeof module !== 'undefined' && module.exports, W = node ? require('./wire-shape.js') : root.WireShape, A = node ? require('./qfh-antenna.js') : root.QfhAntenna, PI = Math.PI;

  // Outer diameter of the mast, a tube of plastic
  function usualMast(d) {
    var t = Math.max(0.13 * d.loops[0].W, 3.6 * (d.coat || d.wire) + 6), best = 10;
    [12, 16, 20, 25, 32, 40, 50].forEach(function (m) { if (Math.abs(m - t) < Math.abs(best - t)) best = m; });
    return best;
  }
  // Smallest and largest mast for the printed head. The first one is larger than the second one where the antenna is too small for it
  function masts(d) { return [Math.ceil(Math.max(10, 2.2 * (d.coat || d.wire) + 5.5)), Math.floor(Math.min(110, 0.3 * d.loops[0].W))]; }

  // Middle line of a loop from one end at the top to the other: points and directions
  function line(d, i, fine) {
    var l = A.loop(d, i), c = l.corners(), g = A.gap(d), P = [], T = [], n = fine || 1, k;
    function put(p, t) { P.push(p); T.push(t); }
    function slope(q, t) { var e = 1e-4, a = A.curve(q, t - e), b = A.curve(q, t + e); return W.unit(W.add(b, a, -1)); }
    var out = l.out(0); put(out.map(function (v) { return v * g; }), out);
    for (k = 0; k <= 6 * n; k++) put(A.curve(c[0], k / 6 / n), slope(c[0], k / 6 / n));
    for (k = 1; k <= 40 * n; k++) put(l.side(l.f + (1 - 2 * l.f) * k / 40 / n), l.way(l.f + (1 - 2 * l.f) * k / 40 / n));
    for (k = 1; k <= 6 * n; k++) put(A.curve(c[1], k / 6 / n), slope(c[1], k / 6 / n));
    for (k = P.length - 1; k >= 0; k--) put([-P[k][0], -P[k][1], P[k][2]], [T[k][0], T[k][1], -T[k][2]]);      // the other half: turned by 180 degrees, and backwards
    return { P: P, T: T };
  }
  function tube(d, i, r, sides) { var q = line(d, i); return W.hose(q.P, r, sides, q.T); }

  // Sits on the mast. The upper arms lie in four slots that are open at the top, and their ends meet in the space in the middle, where the cable comes up through the mast.
  // The lid presses on the arms. If there is room, four screws of 3 mm hold it, otherwise glue. Heights count from the middle of the arms
  function head(d, mast) {
    var SCREW = 2.7, FREE = 3.4, LID = 2.6, OVER = 3, o = d.coat || d.wire, w = o + 0.4, Rs = mast / 2 + 0.2, Ro = Rs + Math.max(3, 0.08 * mast), screws = Rs - 6.4 >= Math.max(0.9 * w, 1.1 * o + 1), Rc = Rs - (screws ? 6.4 : 2.4), z = [0, 0, 0, -o / 2 - 0.1, o / 2 + OVER];
    z[1] = z[3] - Math.max(8, o); z[2] = Math.max(z[1] + 2, z[4] - 12); z[0] = z[1] - Math.max(20, 0.8 * mast);
    function turned(P, k) { return P.map(function (p) { for (var i = 0; i < k; i++) p = [-p[1], p[0]]; return [Math.round(p[0] * 1e9) / 1e9 + 0, Math.round(p[1] * 1e9) / 1e9 + 0]; }); }
    // Cross-section as polygons: in every quarter the wall in two rings, with a hole for a screw, and the slot at its start
    function section(w, hole) {
      function arc(R) { var e = Math.asin(w / 2 / R), a = []; for (var i = 0; i <= 16; i++) { var q = e + (PI / 2 - 2 * e) * i / 16; a.push([R * Math.cos(q), R * Math.sin(q)]); } return a; }      // from slot to slot, point 8 at 45 degrees
      function edge(R) { var x = R * Math.cos(Math.asin(w / 2 / R)); return [[x, -w / 2], [R, 0], [x, w / 2]]; }
      function back(a) { return a.slice().reverse(); }
      var c = arc(Rc), s = arc(Rs), u = arc(Ro), parts, cells = [], kind = [], k;
      if (screws) {
        var m = (Rs - 3.2) * Math.SQRT1_2, half = function (a) { var p = []; for (var i = 0; i <= 8; i++) p.push([m + hole / 2 * Math.cos(a + PI * i / 8), m + hole / 2 * Math.sin(a + PI * i / 8)]); return p; }, right = half(1.25 * PI), left = half(0.25 * PI);
        parts = [['inner', s.slice(0, 9).concat(back(right), back(c.slice(0, 9)))], ['inner', s.slice(8).concat(back(c.slice(8)), back(left))], ['hole', right.slice(0, -1).concat(left.slice(0, -1))]];
      } else parts = [['inner', s.concat(back(c))]];
      parts.push(['outer', u.concat(back(s))], ['in slot', edge(Rs).concat(back(edge(Rc)))], ['out slot', edge(Ro).concat(back(edge(Rs)))]);
      for (k = 0; k < 4; k++) parts.forEach(function (p) { cells.push(turned(p[1], k)); kind.push(p[0]); });
      return { cells: cells, kind: kind, rim: edge(Rc).slice(0, 2).concat(c.slice(0, -1)) };
    }
    function pick(kind, f) { return kind.map(function (k, i) { return f(k) ? i : -1; }).filter(function (i) { return i >= 0; }); }
    var q = section(w, SCREW), order = z.slice().sort(function (a, b) { return a - b; }).filter(function (v, i, all) { return !i || v !== all[i - 1]; }), fill = order.slice(1).map(function (v, i) {
      var m = (order[i] + v) / 2;
      return pick(q.kind, function (k) { return !(m < z[1] && (k === 'inner' || k === 'in slot' || k === 'hole')) && !(m > z[3] && /slot/.test(k)) && !(m > z[2] && screws && k === 'hole'); });
    }), body = W.pull(q.cells, order, fill), l = section(w - 0.6, FREE), t = z[4], rim = [];
    for (var k = 0; k < 4; k++) rim = rim.concat(turned(l.rim, k));
    l.cells.push(rim); l.kind.push('middle');
    var lid = W.pull(l.cells, [t - OVER + 0.1, t, t + LID], [pick(l.kind, function (k) { return /slot/.test(k); }), pick(l.kind, function (k) { return k !== 'hole' || !screws; })]);
    // body and lid side by side, both upside down, so that nothing needs a support
    var print = W.join([W.map(body, function (p) { return [p[0], -p[1], t - p[2]]; }), W.map(lid, function (p) { return [p[0] + 2 * Ro + 4, -p[1], t + LID - p[2]]; })]);
    return { body: body, lid: lid, z: z, Ro: Ro, Rs: Rs, screws: screws, mast: mast, print: print };
  }

  // ---------- input file for NEC-2 ----------

  // Both loops in straight pieces. They start at two points beside the middle, with the source on a short wire between them. NEC-2 knows no insulation: with insulated wire,
  // the file has the antenna of bare wire for the same frequency
  function nec(d) {
    var b = d, k, i, list, out, f0 = 0.95 * d.f, lam = d.lam;
    if (d.coat) { b = {}; for (k in d) b[k] = d[k]; b.coat = 0; b = A.design(b); }
    var a = b.wire / 2, u = A.loop(b, 0).out(0), v = A.loop(b, 1).out(0), p = W.unit([u[0] + v[0], u[1] + v[1], 0]).map(function (q) { return 1.5 * a * q; }), n = p.map(function (q) { return -q; });
    function num(q) { return String(Number(q.toPrecision(7))); }
    list = [[p, n]];
    for (i = 0; i < 2; i++) {
      var l = A.loop(b, i), P = l.pieces(Math.max(1, Math.ceil((l.R - l.r) / lam / 0.025)), Math.max(1, Math.ceil(PI / 2 * l.r / lam / 0.008)), Math.max(4, Math.ceil((l.S - 2 * l.r) / lam / 0.02)));
      P[0] = p; P.push(n); for (k = 1; k < P.length; k++) list.push([P[k - 1], P[k]]);
    }
    out = ['CM Quadrifilar helix antenna for ' + d.f + ' MHz, ' + (d.hand ? 'left-hand circular (LHCP)' : 'right-hand circular (RHCP)') + ', wire of ' + d.wire + ' mm.  Written by openantennalab.com', 'CM It stands along z in free space, with the cable at z = 0.'];
    if (d.coat) out.push('CM NEC-2 knows no insulation, so these are the sizes for bare wire.  The insulated wire has to be shorter.');
    out.push('CE');
    list.forEach(function (q, j) { out.push('GW ' + (j + 1) + ',1,' + q[0].concat(q[1]).map(function (v) { return (v / 1000 + 0).toFixed(6).replace(/^-(0\.0+)$/, '$1'); }).join(',') + ',' + (a / 1000).toFixed(6)); });
    return out.concat(['GE 0', 'LD 5,0,0,0,5.8e+07', 'EX 0,1,1,0,1.0,0.0', 'FR 0,1,0,0,' + num(d.f) + ',0', 'RP 0,91,8,1000,0.0,0.0,2.0,45.0', 'FR 0,21,0,0,' + num(f0) + ',' + num(0.1 * d.f / 20), 'RP 0,1,1,1000,0.0,0.0,1.0,1.0', 'EN']).join('\n') + '\n';
  }

  var api = { nec: nec, usualMast: usualMast, masts: masts, line: line, tube: tube, head: head };
  if (node) module.exports = api; else root.QfhShape = api;
})(typeof self !== 'undefined' ? self : this);
