// Shapes for FSS.html: boards and copper as triangles, waves as ribbons, and the drawing of the panel (DXF).
// Nothing here touches the page. Sizes are in mm. The surface lies flat: rows along x, the wave comes from above (y), and the rows follow each other towards -z.
// d: { shape, holes, lattice, p, d, w, front, back (boards [eps, loss tangent, thickness] from the metal outwards), layers, gap, foam }. A: the functions of fss-surface.js
(function (root) {
  'use strict';
  var PI = Math.PI, ROOT3 = Math.sqrt(3), FOIL = 0.035, LARGEST = 50000;

  // Middle of every piece that fits on a panel of W x H mm, row by row. The same as in the Python tool
  function places(A, d, W, H) {
    var o = A.outline(d.shape, d.d, d.w)[0], x0 = -o / 2, x1 = o / 2, y0 = x0, y1 = x1, p = d.p, square = d.lattice === 'square', row = square ? p : p * ROOT3 / 2, free = 0.05 * p, out = [];
    if (typeof o !== 'number') { x0 = y0 = 1e9; x1 = y1 = -1e9; o.forEach(function (q) { x0 = Math.min(x0, q[0]); x1 = Math.max(x1, q[0]); y0 = Math.min(y0, q[1]); y1 = Math.max(y1, q[1]); }); }
    var w = W - (x1 - x0) - 2 * free, h = H - (y1 - y0) - 2 * free;
    if (w < 0 || h < 0) return out;
    var nx = Math.floor(w / p + 1e-9) + 1, ny = Math.floor(h / row + 1e-9) + 1;
    if (!square && d.layers === 2 && ny % 2 === 0) ny--;                          // an odd number of rows, so that the second panel fits behind the first when it is turned over
    var cx = (x0 + x1) / 2, cy = (y0 + y1) / 2, shift = !square && ny > 1, wide = shift && (nx - 0.5) * p <= w + 1e-9;
    for (var j = 0; j < ny; j++) {
      var n = nx - (shift && !wide && j % 2 ? 1 : 0), a = wide ? (j % 2 ? p / 4 : -p / 4) : 0;
      for (var i = 0; i < n; i++) out.push([a + (i - (n - 1) / 2) * p - cx, (j - (ny - 1) / 2) * row - cy]);
    }
    return out;
  }

  // Corners of an outline, circles with many sides
  function corners(o, n) {
    if (typeof o !== 'number') return o;
    var out = [];
    for (var i = 0; i < n; i++) out.push([o / 2 * Math.cos(2 * PI * i / n), o / 2 * Math.sin(2 * PI * i / n)]);
    return out;
  }

  // Cuts a polygon (counter-clockwise) into triangles: lists of three corner numbers
  function triangles(P) {
    var left = P.map(function (_, i) { return i; }), out = [];
    function turn(a, b, c) { return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]); }
    while (left.length > 3) {
      var n = left.length, found = false;
      for (var i = 0; i < n && !found; i++) {
        var a = left[(i + n - 1) % n], b = left[i], c = left[(i + 1) % n];
        if (turn(P[a], P[b], P[c]) <= 1e-12) continue;
        found = left.every(function (k) { return k === a || k === b || k === c || turn(P[a], P[b], P[k]) < -1e-9 || turn(P[b], P[c], P[k]) < -1e-9 || turn(P[c], P[a], P[k]) < -1e-9; });
        if (found) { out.push([a, b, c]); left.splice(i, 1); }
      }
      if (!found) { out.push([left[0], left[1], left[2]]); left.splice(1, 1); }                // corners on one line
    }
    out.push(left);
    return out;
  }

  // Collects triangles. Points are given as x, y in the plane of the surface and height z
  function Mesh(k) { this.v = []; this.k = k; }
  Mesh.prototype.tri = function (a, b, c) { var k = this.k; this.v.push(a[0] * k, a[2] * k, -a[1] * k, b[0] * k, b[2] * k, -b[1] * k, c[0] * k, c[2] * k, -c[1] * k); };
  Mesh.prototype.quad = function (a, b, c, d) { this.tri(a, b, c); this.tri(a, c, d); };
  Mesh.prototype.box = function (x0, x1, y0, y1, z0, z1) {
    var c = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], q = this;
    this.quad.apply(this, c.map(function (p) { return [p[0], p[1], z1]; }));
    this.quad.apply(this, c.slice().reverse().map(function (p) { return [p[0], p[1], z0]; }));
    c.forEach(function (p, i) { var r = c[(i + 1) % 4]; q.quad([p[0], p[1], z0], [r[0], r[1], z0], [r[0], r[1], z1], [p[0], p[1], z1]); });
  };
  Mesh.prototype.walls = function (P, z0, z1, out) {
    for (var i = 0; i < P.length; i++) {
      var a = P[i], b = P[(i + 1) % P.length];
      if (out) this.quad([a[0], a[1], z0], [b[0], b[1], z0], [b[0], b[1], z1], [a[0], a[1], z1]); else this.quad([b[0], b[1], z0], [a[0], a[1], z0], [a[0], a[1], z1], [b[0], b[1], z1]);
    }
  };
  Mesh.prototype.done = function () { return new Float32Array(this.v); };

  // One normal for every triangle. Parts with normals are drawn without outlines, which would cover such small pieces
  function flat(pos) {
    var out = new Float32Array(pos.length);
    for (var i = 0; i < pos.length; i += 9) {
      var ux = pos[i + 3] - pos[i], uy = pos[i + 4] - pos[i + 1], uz = pos[i + 5] - pos[i + 2], vx = pos[i + 6] - pos[i], vy = pos[i + 7] - pos[i + 1], vz = pos[i + 8] - pos[i + 2], x = uy * vz - uz * vy, y = uz * vx - ux * vz, z = ux * vy - uy * vx, l = Math.sqrt(x * x + y * y + z * z) || 1;
      for (var j = 0; j < 9; j += 3) { out[i + j] = x / l; out[i + j + 1] = y / l; out[i + j + 2] = z / l; }
    }
    return out;
  }
  function pieces(m, material) { var pos = m.done(); return { pos: pos, normals: flat(pos), material: material }; }

  // Flat shape with an outer edge and, if it has one, an inner edge with as many corners, at height z, with walls down to z0
  function plate(m, o, at, z0, z, cut) {
    function put(P) { return P.map(function (q) { return [q[0] + at[0], q[1] + at[1]]; }); }
    var P = put(o[0]), Q = o[1] && put(o[1]);
    if (Q) { for (var i = 0; i < P.length; i++) { var j = (i + 1) % P.length; m.quad([P[i][0], P[i][1], z], [P[j][0], P[j][1], z], [Q[j][0], Q[j][1], z], [Q[i][0], Q[i][1], z]); } } else cut.forEach(function (t) { m.tri.apply(m, t.map(function (k) { return [P[k][0], P[k][1], z]; })); });
    if (z0 < z) { m.walls(P, z0, z, true); if (Q) m.walls(Q, z0, z, false); }
  }

  // A part of the surface for the 3D view, k times as large as life. W, H: its size in mm. A board in front of the copper is cut away on the left, so that the pattern can be
  // seen. Returns { parts, top (height of the copper) }
  function surface(A, d, W, H, k) {
    var P = places(A, d, W, H), o = A.outline(d.shape, d.d, d.w).map(function (q) { return corners(q, 28); }), cut = triangles(o[0]), foil = Math.max(FOIL, 0.012 * d.p), thin = 0.02 * d.p, x = W / 2, y = H / 2, parts = [], z = 0;
    function copper(at, up) {                           // up: seen from above, otherwise the pattern is on the lower side
      var m = new Mesh(k), h = new Mesh(k), lo = up ? at : at - foil;
      if (!d.holes) { P.forEach(function (q) { plate(m, o, q, lo, lo + foil, cut); }); parts.push(pieces(m, 'copper')); return; }
      m.box(-x, x, -y, y, lo, lo + foil);
      parts.push({ pos: m.done(), material: 'copper' });
      if (up) { P.forEach(function (q) { plate(h, o, q, lo, lo + foil + 0.004 * d.p, cut); }); parts.push(pieces(h, d.back.length ? 'board' : 'dark')); }
    }
    function board(b, from, dir, left) { var m = new Mesh(k), t = Math.max(b[2], thin), a = dir > 0 ? from : from - t; m.box(left, x, -y, y, a, a + t); parts.push({ pos: m.done(), material: 'board' }); return dir > 0 ? a + t : a; }
    copper(0, true);
    d.back.forEach(function (b) { z = board(b, z, -1, -x); });
    var top = foil;
    d.front.forEach(function (b) { top = board(b, top, 1, 0); });
    if (d.layers === 2) {                               // the second panel, turned round
      z -= d.gap;
      d.back.slice().reverse().forEach(function (b) { z = board(b, z, -1, -x); });
      copper(z, false);
      z -= foil;
      d.front.forEach(function (b) { z = board(b, z, -1, -x); });
    }
    return { parts: parts, top: foil, low: z };
  }

  // A wave as a ribbon from a to b: { a, b, e (direction of the field), size (height of the wave), length (wavelength), turn (phase in radians), wide }. It starts and
  // ends flat. Returns corners and normals
  function ribbon(r) {
    var n = 84, L = Math.sqrt(sq(r.b[0] - r.a[0]) + sq(r.b[1] - r.a[1]) + sq(r.b[2] - r.a[2])), t = [0, 1, 2].map(function (i) { return (r.b[i] - r.a[i]) / L; }), e = r.e, s = [t[1] * e[2] - t[2] * e[1], t[2] * e[0] - t[0] * e[2], t[0] * e[1] - t[1] * e[0]], K = 2 * PI / r.length, P = [], N = [], pos = new Float32Array(n * 72), nor = new Float32Array(n * 72), at = 0, thick = 0.055 * r.wide;
    function sq(v) { return v * v; }
    function smooth(v) { v = Math.min(1, Math.max(0, v)); return v * v * (3 - 2 * v); }
    function height(u) { return r.size * smooth(u / (0.22 * L)) * smooth((L - u) / (0.22 * L)) * Math.cos(K * u - r.turn); }
    for (var i = 0; i <= n; i++) {
      var u = L * i / n, h = height(u), g = (height(u + 0.01) - height(u - 0.01)) / 0.02, l = Math.sqrt(1 + g * g);
      P.push([0, 1, 2].map(function (c) { return r.a[c] + t[c] * u + e[c] * h; })); N.push([0, 1, 2].map(function (c) { return (e[c] - t[c] * g) / l; }));
    }
    // corner of the band number i: on the side q (-1 or 1), above (1) or below (-1) the middle
    function put(i, q, up, m) { for (var c = 0; c < 3; c++) { pos[at] = P[i][c] + s[c] * q * r.wide / 2 + up * thick * N[i][c]; nor[at] = m[c]; at++; } }
    function minus(m) { return [-m[0], -m[1], -m[2]]; }
    for (i = 0; i < n; i++) [1, -1].forEach(function (d) {
      var j = i + 1, e = d > 0 ? s : minus(s);
      [[i, -1], [j, -1], [j, 1], [i, -1], [j, 1], [i, 1]].forEach(function (q) { put(q[0], q[1], d, d > 0 ? N[q[0]] : minus(N[q[0]])); });                 // the two faces
      [[i, -1], [j, -1], [j, 1], [i, -1], [j, 1], [i, 1]].forEach(function (q) { put(q[0], d, q[1], e); });                                               // the two edges
    });
    return { pos: pos, normals: nor };
  }

  // Cone with its tip at b that points away from a
  function tip(a, b, r, length) {
    var L = Math.sqrt([0, 1, 2].reduce(function (s, i) { return s + (b[i] - a[i]) * (b[i] - a[i]); }, 0)), t = [0, 1, 2].map(function (i) { return (b[i] - a[i]) / L; }), u = Math.abs(t[2]) < 0.9 ? [0, 0, 1] : [1, 0, 0], v, w, n = 24, pos = [], nor = [];
    function cross(p, q) { return [p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]]; }
    function unit(p) { var l = Math.sqrt(p[0] * p[0] + p[1] * p[1] + p[2] * p[2]); return p.map(function (c) { return c / l; }); }
    v = unit(cross(t, u)); w = cross(t, v);
    function at(i) { var c = Math.cos(2 * PI * i / n), s = Math.sin(2 * PI * i / n); return [0, 1, 2].map(function (k) { return b[k] - t[k] * length + r * (v[k] * c + w[k] * s); }); }
    function side(i) { var c = Math.cos(2 * PI * i / n), s = Math.sin(2 * PI * i / n); return unit([0, 1, 2].map(function (k) { return v[k] * c + w[k] * s + t[k] * r / length; })); }
    for (var i = 0; i < n; i++) {
      [at(i), at(i + 1), b].forEach(function (p) { pos.push.apply(pos, p); }); [side(i), side(i + 1), side(i + 0.5)].forEach(function (p) { nor.push.apply(nor, p); });
      var m = [0, 1, 2].map(function (k) { return b[k] - t[k] * length; }), back = t.map(function (c) { return -c; });
      [at(i + 1), at(i), m].forEach(function (p) { pos.push.apply(pos, p); nor.push.apply(nor, back); });
    }
    return { pos: new Float32Array(pos), normals: new Float32Array(nor) };
  }

  // DXF in its oldest and simplest form (R12), the same as the Python tool writes. W, H: size of the panel in mm
  function dxf(A, d, W, H) {
    var out = ['0', 'SECTION', '2', 'HEADER', '9', '$ACADVER', '1', 'AC1009', '9', '$INSUNITS', '70', '4', '0', 'ENDSEC', '0', 'SECTION', '2', 'TABLES', '0', 'TABLE', '2', 'LAYER', '70', '2'], o = A.outline(d.shape, d.d, d.w);
    function f(v) { var t = v.toFixed(4); return t === '-0.0000' ? '0.0000' : t; }
    [['BOARD', 7], ['COPPER', 30]].forEach(function (l) { out.push('0', 'LAYER', '2', l[0], '70', '0', '62', String(l[1]), '6', 'CONTINUOUS'); });
    out.push('0', 'ENDTAB', '0', 'ENDSEC', '0', 'SECTION', '2', 'ENTITIES');
    function draw(layer, P) {
      out.push('0', 'POLYLINE', '8', layer, '66', '1', '70', '1', '10', '0.0', '20', '0.0', '30', '0.0');
      P.forEach(function (p) { out.push('0', 'VERTEX', '8', layer, '10', f(p[0]), '20', f(p[1]), '30', '0.0'); });
      out.push('0', 'SEQEND', '8', layer);
    }
    draw('BOARD', [[-W / 2, -H / 2], [W / 2, -H / 2], [W / 2, H / 2], [-W / 2, H / 2]]);
    places(A, d, W, H).forEach(function (q) {
      o.forEach(function (c) {
        if (typeof c === 'number') out.push('0', 'CIRCLE', '8', 'COPPER', '10', f(q[0]), '20', f(q[1]), '30', '0.0', '40', f(c / 2));
        else draw('COPPER', c.map(function (p) { return [p[0] + q[0], p[1] + q[1]]; }));
      });
    });
    return out.concat(['0', 'ENDSEC', '0', 'EOF']).join('\n') + '\n';
  }

  // Curves over the frequency as a table: straight ahead, and at an angle if there is one
  function curves(a, b, angle) {
    function n(v) { return v.toFixed(3); }
    var head = ['frequency_ghz', 'transmission_te_0deg_db', 'transmission_tm_0deg_db', 'reflection_te_0deg_db', 'reflection_tm_0deg_db'], rows = [head.concat(b ? head.slice(1).map(function (h) { return h.replace('0deg', angle + 'deg'); }) : []).join(',')], list = a.f.slice();
    // both curves have their own frequencies: values between them are interpolated
    function at(c, y, f) { var i = 0; if (f < c.f[0] - 1e-9 || f > c.f[c.f.length - 1] + 1e-9) return ''; while (i < c.f.length - 2 && c.f[i + 1] < f) i++; return n(y[i] + (y[i + 1] - y[i]) * (f - c.f[i]) / (c.f[i + 1] - c.f[i])); }
    list.forEach(function (f) { rows.push([f.toFixed(4)].concat([a.te, a.tm, a.rte, a.rtm].map(function (y) { return at(a, y, f); }), b ? [b.te, b.tm, b.rte, b.rtm].map(function (y) { return at(b, y, f); }) : []).join(',')); });
    return rows.join('\n') + '\n';
  }

  var api = { LARGEST: LARGEST, places: places, triangles: triangles, surface: surface, ribbon: ribbon, tip: tip, dxf: dxf, curves: curves };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.FssShape = api;
})(typeof self !== 'undefined' ? self : this);
