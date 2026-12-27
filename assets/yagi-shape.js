// Shapes for YAGI.html: rods, boom and the holders for a 3D printer, as triangles in mm.
// Nothing here touches the page. The Python tool on that page makes the same shapes. d is the result of design() in yagi-antenna.js.
// The rods lie along x at y = 0, the beam goes along +z and the reflector is at z = 0.
(function (root) {
  'use strict';
  var PI = Math.PI;

  function Mesh() { this.v = []; }
  Mesh.prototype.tri = function (a, b, c) { this.v.push(a[0], a[1], a[2], b[0], b[1], b[2], c[0], c[1], c[2]); };
  Mesh.prototype.quad = function (a, b, c, d) { this.tri(a, b, c); this.tri(a, c, d); };
  Mesh.prototype.done = function () { return new Float32Array(this.v); };

  // ---------- rods ----------

  // [place z, from x, to x] of every piece. The driven rod has two halves
  function pieces(d) {
    var out = [];
    d.x.forEach(function (z, i) { var h = d.cut[i] / 2; if (i === 1) out.push([z, -h, -d.gap / 2], [z, d.gap / 2, h]); else out.push([z, -h, h]); });
    return out;
  }
  function rod(p, r, sides) {
    var m = new Mesh(), i, a = [], b = [];
    for (i = 0; i < sides; i++) { var q = 2 * PI * i / sides, y = r * Math.cos(q), z = p[0] + r * Math.sin(q); a.push([p[1], y, z]); b.push([p[2], y, z]); }
    for (i = 0; i < sides; i++) m.quad(a[i], a[(i + 1) % sides], b[(i + 1) % sides], b[i]);
    for (i = 1; i < sides - 1; i++) { m.tri(a[0], a[i + 1], a[i]); m.tri(b[0], b[i], b[i + 1]); }
    return m.done();
  }

  // ---------- boom ----------

  // A bar of wood or plastic, or a metal tube. Where the rods go through, the tube has holes: tight ones if they touch it, wider ones for an insulating sleeve
  function boomOf(d) {
    var r = d.rod / 2, through = d.mount >= 2;
    return { size: d.boom, wall: d.mount ? Math.min(Math.max(1, Math.round(0.8 * d.boom) / 10), d.boom / 4) : 0, z: [-d.end, d.x[d.x.length - 1] + d.end], y: through ? 0 : -d.rise - d.boom / 2,
      holes: through ? d.x.map(function (z, i) { return [z, d.mount === 2 || i === 1 ? 1.35 * r : r]; }) : [] };
  }

  // The walls are cut into fields, one for every hole, so that all triangles meet corner to corner
  function boom(d, sides) {
    var b = boomOf(d), m = new Mesh(), H = b.size / 2, h = H - b.wall, Z = [b.z[0]], i, k, s, w;
    for (i = 1; i < b.holes.length; i++) Z.push((b.holes[i - 1][0] + b.holes[i][0]) / 2);
    Z.push(b.z[1]);
    function face(c, keep) { if (keep) m.quad(c[0], c[1], c[2], c[3]); else m.quad(c[3], c[2], c[1], c[0]); }
    function tri(a, p, c, keep) { if (keep) m.tri(a, p, c); else m.tri(c, p, a); }
    function field(R, out, z0, z1, hole) {
      for (s = 1; s >= -1; s -= 2) {
        face([[R, b.y + s * R, z0], [-R, b.y + s * R, z0], [-R, b.y + s * R, z1], [R, b.y + s * R, z1]], s * out > 0);
        var f = [[s * R, b.y - R, z0], [s * R, b.y + R, z0], [s * R, b.y + R, z1], [s * R, b.y - R, z1]], p = [], n = sides / 4, j;
        if (!hole) { face(f, s * out > 0); continue; }
        for (j = 0; j < sides; j++) { var q = (-135 + 360 * j / sides) * PI / 180; p.push([s * R, b.y + hole[1] * Math.cos(q), hole[0] + hole[1] * Math.sin(q)]); }
        for (k = 0; k < 4; k++) {                      // the four sides of the field, from corner to corner
          var A = f[k], B = f[(k + 1) % 4], mid = k * n + n / 2;
          tri(A, B, p[mid % sides], s * out > 0);
          for (j = k * n; j < k * n + n; j++) tri(j < mid ? A : B, p[(j + 1) % sides], p[j], s * out > 0);
        }
      }
    }
    for (i = 0; i < Z.length - 1; i++) {
      field(H, 1, Z[i], Z[i + 1], b.holes[i]);
      if (b.wall) field(h, -1, Z[i], Z[i + 1], b.holes[i]);
      if (b.holes.length) for (s = 1; s >= -1; s -= 2) for (k = 0; k < sides; k++) {
        w = [[h, k], [h, k + 1], [H, k + 1], [H, k]].map(function (c) { var q = (-135 + 360 * c[1] / sides) * PI / 180; return [s * c[0], b.y + b.holes[i][1] * Math.cos(q), b.holes[i][0] + b.holes[i][1] * Math.sin(q)]; });
        face(w, s < 0);
      }
    }
    for (i = 0; i < 2; i++) {
      var o = [[H, b.y + H, b.z[i]], [-H, b.y + H, b.z[i]], [-H, b.y - H, b.z[i]], [H, b.y - H, b.z[i]]];
      if (!b.wall) { face(o, i === 1); continue; }
      var c = o.map(function (v) { return [v[0] * h / H, b.y + (v[1] - b.y) * h / H, v[2]]; });
      for (k = 0; k < 4; k++) face([o[k], o[(k + 1) % 4], c[(k + 1) % 4], c[k]], i === 1);
    }
    return m.done();
  }

  // ---------- holders ----------

  // Cuts a polygon (counter-clockwise) into triangles, always the ear with the best shape first
  function ears(c) {
    function area(p, q, r) { return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]); }
    function far(p, q) { return Math.hypot(p[0] - q[0], p[1] - q[1]); }
    var out = [];
    c = c.slice();
    while (c.length > 3) {
      var best = null;
      for (var i = 0; i < c.length; i++) {
        var p = c[(i + c.length - 1) % c.length], q = c[i], r = c[(i + 1) % c.length], s = area(p, q, r);
        if (s <= 1e-9 || c.some(function (v) { return v !== p && v !== q && v !== r && area(p, q, v) >= -1e-9 && area(q, r, v) >= -1e-9 && area(r, p, v) >= -1e-9; })) continue;
        var shape = s / Math.pow(Math.max(far(p, q), far(q, r), far(r, p)), 2);
        if (!best || shape > best[0]) best = [shape, i];
      }
      i = best[1]; out.push([c[(i + c.length - 1) % c.length], c[i], c[(i + 1) % c.length]]); c.splice(i, 1);
    }
    out.push(c);
    return out;
  }

  // A rectangle with a round hole as four cells: above and below the middle of the hole, and the two halves of the hole
  function around(y0, y1, c, r, w) {
    var up = [], low = [], n = 12;
    for (var k = 0; k <= n; k++) { var x = r * Math.cos(PI * k / n), y = r * Math.sin(PI * k / n); up.push([x, c + y]); low.push([x, c - y]); }
    return [[[w, c], [w, y1], [-w, y1], [-w, c]].concat(up.slice().reverse()), [[-w, c], [-w, y0], [w, y0], [w, c]].concat(low), up, low.slice().reverse()];
  }

  var SCREW = 2.7;                                     // hole for a screw of 3 mm that cuts its own thread

  // Block of plastic that sits on the boom, with two cheeks beside it. The one for the driven rod is longer: both halves end in an open trough,
  // where the cable is soldered to them, and a wall keeps them apart. Drawn as a cross-section (z, y) that is pulled along x
  function holder(d, driven) {
    var D = d.boom, r = d.rod / 2 + 0.1, t = Math.min(5, Math.max(2.4, 0.15 * D)), w = Math.max(5, r + 3, 0.25 * D), top = d.rise + r + Math.max(2, r), g = Math.min(20, Math.max(6, 0.8 * D));
    var cells = around(0, top, d.rise, r, w).concat(around(-g, 0, -g / 2, SCREW / 2, w)), a = D / 2 + 0.2, b = a + t, x = [a, b], m = 0, m3 = new Mesh(), owner = {}, i, j, k;
    if (driven) { m = d.gap / 2 + Math.max(8, 2 * d.rod); x.push(d.gap / 2, m, Math.max(m, b) + Math.max(10, 3 * d.rod)); }
    x = x.map(function (v) { return Math.round(v * 1e6) / 1e6; }).sort(function (p, q) { return p - q; }).filter(function (v, n, all) { return !n || v !== all[n - 1]; });
    x = x.map(function (v) { return -v; }).reverse().concat(x);
    // cells: 0 above and 1 below the rod, 2 and 3 its hole, 4 and 5 the cheek
    var fill = x.slice(1).map(function (q, n) {
      var c = Math.abs(x[n] + q) / 2, trough = driven && c < m && c > d.gap / 2, wall = driven && c < d.gap / 2, cheek = c > a && c < b;
      return [!trough, true, wall, wall, cheek, cheek];
    });
    function key(p) { return Math.round(p[0] * 1e6) + ',' + Math.round(p[1] * 1e6); }
    cells.forEach(function (c, n) { c.forEach(function (p, e) { owner[key(p) + '|' + key(c[(e + 1) % c.length])] = n; }); });
    var cut = cells.map(function (c) { return ears(c); });
    function at(v, p) { return [v, p[1], p[0]]; }
    function on(n, c) { return n >= 0 && n < fill.length && fill[n][c]; }
    // the section is seen from the side where x points away, so all triangles are turned round
    for (k = 0; k < fill.length; k++) for (i = 0; i < 6; i++) {
      if (!fill[k][i]) continue;
      var c = cells[i];
      for (j = 0; j < c.length; j++) {
        var p = c[j], q = c[(j + 1) % c.length], n = owner[key(q) + '|' + key(p)];
        if (n === undefined || !fill[k][n]) m3.quad(at(x[k + 1], p), at(x[k + 1], q), at(x[k], q), at(x[k], p));
      }
      if (!on(k - 1, i)) cut[i].forEach(function (e) { m3.tri(at(x[k], e[0]), at(x[k], e[1]), at(x[k], e[2])); });
      if (!on(k + 1, i)) cut[i].forEach(function (e) { m3.tri(at(x[k + 1], e[2]), at(x[k + 1], e[1]), at(x[k + 1], e[0])); });
    }
    return { mesh: m3.done(), top: top, w: w };
  }

  // One holder for a rod and the one for the driven rod, side by side and upside down on the bed, so that nothing hangs in the air
  function holders(d) {
    var a = holder(d, false), b = holder(d, true), out = new Float32Array(a.mesh.length + b.mesh.length), o = 0;
    [a, b].forEach(function (h, k) {
      for (var i = 0; i < h.mesh.length; i += 3) { out[o++] = h.mesh[i]; out[o++] = h.mesh[i + 2] + (k ? a.w + b.w + 5 : 0); out[o++] = h.top - h.mesh[i + 1]; }
    });
    return out;
  }

  var api = { pieces: pieces, rod: rod, boom: boom, holder: holder, holders: holders };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.YagiShape = api;
})(typeof self !== 'undefined' ? self : this);
