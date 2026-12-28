// Shapes for SIMPLE.html: the wires of the four antennas, the holder and the clip for a 3D printer. Triangles in mm. Needs wire-shape.js.
// Nothing here touches the page. The Python tool on that page makes the same shapes. d is the result of design() in simple-antennas.js.
(function (root) {
  'use strict';
  var node = typeof module !== 'undefined' && module.exports, W = node ? require('./wire-shape.js') : root.WireShape, A = node ? require('./simple-antennas.js') : root.SimpleAntennas, PI = Math.PI;

  // Gap for the cable. Ground plane: between the disc and the upright wire
  function gap(d) { return d.kind === 0 ? Math.min(2, 0.008 * d.lam) : d.gap; }
  // Radius and thickness of the disc that joins the lower wires of a ground plane antenna
  function disc(d) { return [Math.max(6, 2.5 * d.wire), 2]; }

  // Corners of every wire. J-pole and collinear: one bent wire
  function paths(d) {
    var l = d.length, out;
    if (d.kind === 0) {
      out = [[[0, 0, gap(d)], [0, 0, l]]];
      for (var i = 0; i < d.radials; i++) { var p = 2 * PI * i / d.radials, q = d.slope * PI / 180; out.push([[0, 0, -disc(d)[1] / 2], [l * Math.cos(q) * Math.cos(p), l * Math.cos(q) * Math.sin(p), -l * Math.sin(q)]]); }
      return out;
    }
    return d.kind === 1 ? [[[0, 0, d.gap / 2], [0, 0, l]], [[0, 0, -l], [0, 0, -d.gap / 2]]] : [A.corners(d)];
  }

  // The wires as triangles. thick: another thickness, for a drawing
  function wires(d, thick, sides) {
    var a = (thick || d.wire) / 2, r = d.kind >= 2 ? Math.max(A.bend(d), a * 1.01) : 0;
    return paths(d).map(function (P) { return W.tube(P, a, Math.min(r, d.gap / 2 || r), sides || 20, 6); });
  }
  function plate(d) { var s = disc(d); return W.tube([[0, 0, -s[1]], [0, 0, 0]], s[0], 0, 48, 1); }

  // Holds the two wires of a J in open slots, or one wire in one of them, on a round or square pole. A cable tie goes round the waist.
  // The wires run along z, the first one at x = 0 and the second one at x = gap, both at y = 0. The pole lies in the notch at the back
  function clip(d) {
    var SIDE = 3.2, FLOOR = 2.4, u = 1.6, r = (d.coat || d.wire) / 2 + 0.1, g = d.gap, a = -r - SIDE, b = g + r + SIDE, m = (a + b) / 2, v = Math.min(8, (b - a) / 2 - u - 1), front = r + 0.6, back = -(r + FLOOR + v);
    function slot(x) { var o = [[x - r, front]]; for (var q = 180; q <= 360; q += 30) o.push([x + r * Math.cos(q * PI / 180), r * Math.sin(q * PI / 180)]); o.push([x + r, front]); return o; }
    var body = [[a + u, back], [m - v, back], [m, back + v], [m + v, back], [b - u, back], [b - u, front]].concat(slot(g).reverse(), slot(0).reverse(), [[a + u, front]]);
    return { mesh: W.pull([body, [[a, back], [a + u, back], [a + u, front], [a, front]], [[b - u, back], [b, back], [b, front], [b - u, front]]], [0, 3, 8.2, 11.2], [[0, 1, 2], [0], [0, 1, 2]]), height: 11.2, notch: back + v };
  }

  // A rectangle with a round hole as four cells: beyond and before the middle of the hole, and the two halves of the hole
  function around(x0, x1, c, r, w) {
    var over = [], low = [], n = 12;
    for (var k = 0; k <= n; k++) { over.push([c + r * Math.sin(PI * k / n), -r * Math.cos(PI * k / n)]); low.push([c - r * Math.sin(PI * k / n), -r * Math.cos(PI * k / n)]); }
    return [[[c, -w], [x1, -w], [x1, w], [c, w]].concat(over.slice().reverse()), [[c, w], [x0, w], [x0, -w], [c, -w]].concat(low), over, low.slice().reverse()];
  }

  // Holds the two halves of a dipole on a square arm of 15 mm. Each half ends in an open trough, where the cable is soldered to it, and a wall keeps them apart.
  // Two cheeks sit beside the arm, a screw of 3 mm through one of them holds it. The dipole runs along z at x = y = 0, the arm along y at negative x
  function holder(d) {
    var ARM = 15, SCREW = 2.7, o = d.coat || d.wire, r = o / 2 + 0.1, t = Math.max(2.4, 0.15 * ARM), w = Math.max(5, r + 3, 0.25 * ARM), rise = Math.max(ARM / 2, o / 2 + 1.2), top = rise + r + Math.max(2, r), g = 0.8 * ARM, half = ARM / 2 + 0.2, s = d.gap / 2, m = s + Math.max(8, 2 * o);
    var z = [half, half + t, s, m, Math.max(m, half + t) + Math.max(10, 3 * o)].map(function (v) { return Math.round(v * 1e6) / 1e6; }).sort(function (p, q) { return p - q; }).filter(function (v, n, all) { return !n || v !== all[n - 1]; });
    z = z.map(function (v) { return -v; }).reverse().concat(z);
    // cells: 0 beyond and 1 before the wire, 2 and 3 its hole, 4 and 5 the cheek
    var fill = z.slice(1).map(function (q, n) { var e = Math.abs(z[n] + q) / 2, f = e > s && e < m ? [1] : e < s ? [0, 1, 2, 3] : [0, 1]; return e > half && e < half + t ? f.concat([4, 5]) : f; });
    var mesh = W.map(W.pull(around(0, top, rise, r, w).concat(around(-g, 0, -g / 2, SCREW / 2, w)), z, fill), function (p) { return [p[0] - rise, p[1], p[2]]; });
    return { mesh: mesh, rise: rise, top: top - rise, arm: ARM, width: w, print: W.map(mesh, function (p) { return [p[2], p[1], top - rise - p[0]]; }) };       // upside down on the bed
  }

  // The part for the printer. A ground plane antenna needs none, the socket holds it
  function printed(d) { return d.kind === 0 ? null : d.kind === 1 ? holder(d).print : clip(d).mesh; }

  // ---------- input file for NEC-2 ----------

  // Straight wires: [from, to, number of segments, radius]. The source is on wire `fed`, segment `at`
  function straight(d) {
    var a = d.wire / 2, l = d.length;
    if (d.kind === 0) return { list: paths(d).map(function (P) { return [[0, 0, 0], P[1], 21, a]; }), fed: 0, at: 1 };
    if (d.kind === 1) return { list: [[[0, 0, -l], [0, 0, l], 41, a]], fed: 0, at: 21 };
    var P = A.corners(d), size = d.gap / 3, side = [d.gap, 0, d.tap], low = [0, 0, d.tap], big = Math.min(d.lam / 60, 3 * size), pts = [P[0], side, P[1], P[2], low, [0, 0, d.stub]].concat(P.slice(3)), list = [];
    for (var i = 0; i < pts.length - 1; i++) { var q = W.far(pts[i], pts[i + 1]); list.push([pts[i], pts[i + 1], Math.max(1, Math.round(q / (i >= 5 && q > 1.5 * d.gap ? big : size))), a]); }
    list.push([low, side, 3, a]);
    return { list: list, fed: list.length - 1, at: 2 };
  }

  // The wires in free space. NEC-2 knows no insulation: with insulated wire, the file has the antenna of bare wire for the same frequency
  function nec(d) {
    var b = d, w, e = d.kind < 2 ? 0.12 : 0.06, f0 = (1 - e) * d.f, k, out;
    if (d.coat) { b = {}; for (k in d) b[k] = d[k]; b.coat = 0; b = A.design(b); }
    w = straight(b);
    function num(v) { return String(Number(v.toPrecision(7))); }
    out = ['CM ' + ['Ground plane', 'Dipole', 'J-pole', 'Collinear'][d.kind] + ' antenna for ' + d.f + ' MHz, wire of ' + d.wire + ' mm.  Written by openantennalab.com', 'CM The antenna stands along z in free space.'];
    if (d.coat) out.push('CM NEC-2 knows no insulation, so these are the lengths for bare wire.  The insulated wire has to be shorter.');
    out.push('CE');
    w.list.forEach(function (q, i) { out.push('GW ' + (i + 1) + ',' + q[2] + ',' + q[0].concat(q[1]).map(function (v) { return (v / 1000 + 0).toFixed(6).replace(/^-(0\.0+)$/, '$1'); }).join(',') + ',' + (q[3] / 1000).toFixed(6)); });
    return out.concat(['GE 0', 'LD 5,0,0,0,5.8e+07', 'EX 0,' + (w.fed + 1) + ',' + w.at + ',0,1.0,0.0', 'FR 0,1,0,0,' + num(d.f) + ',0', 'RP 0,91,8,1000,0.0,0.0,2.0,45.0', 'FR 0,25,0,0,' + num(f0) + ',' + num(2 * e * d.f / 24), 'RP 0,1,1,1000,90.0,0.0,1.0,1.0', 'EN']).join('\n') + '\n';
  }

  var api = { nec: nec, paths: paths, wires: wires, plate: plate, disc: disc, clip: clip, holder: holder, printed: printed };
  if (node) module.exports = api; else root.SimpleShape = api;
})(typeof self !== 'undefined' ? self : this);
