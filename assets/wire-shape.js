// Shapes for SIMPLE.html and QFH.html: round wires with bends, parts for a 3D printer, and STL files. Triangles in mm.
// The Python tools on those pages make the same shapes. follow() at the end belongs to the 3D view of viewer.js.
(function (root) {
  'use strict';
  var PI = Math.PI;

  function add(a, b, k) { return [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k]; }
  function dot(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
  function cross(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; }
  function far(a, b) { return Math.sqrt(Math.pow(a[0] - b[0], 2) + Math.pow(a[1] - b[1], 2) + Math.pow(a[2] - b[2], 2)); }
  function unit(a) { var l = Math.sqrt(dot(a, a)); return [a[0] / l, a[1] / l, a[2] / l]; }
  function way(a, b) { return unit(add(b, a, -1)); }
  // v turned by the angle w around the unit vector n
  function turn(v, n, w) { var c = Math.cos(w), s = Math.sin(w), q = cross(n, v), k = (1 - c) * dot(n, v); return [c * v[0] + s * q[0] + k * n[0], c * v[1] + s * q[1] + k * n[1], c * v[2] + s * q[2] + k * n[2]]; }

  function Mesh() { this.v = []; }
  Mesh.prototype.tri = function (a, b, c) { this.v.push(a[0], a[1], a[2], b[0], b[1], b[2], c[0], c[1], c[2]); };
  Mesh.prototype.quad = function (a, b, c, d) { this.tri(a, b, c); this.tri(a, c, d); };
  Mesh.prototype.done = function () { return new Float32Array(this.v); };

  // Closed body between rings of points
  function loft(R) {
    var m = new Mesh(), n = R[0].length, i, j, k, z = R[R.length - 1];
    for (k = 0; k < R.length - 1; k++) for (i = 0; i < n; i++) { j = (i + 1) % n; m.quad(R[k][i], R[k][j], R[k + 1][j], R[k + 1][i]); }
    for (i = 1; i < n - 1; i++) { m.tri(R[0][i + 1], R[0][i], R[0][0]); m.tri(z[0], z[i], z[i + 1]); }
    return m.done();
  }

  function ring(p, U, V, a, sides) { var o = []; for (var i = 0; i < sides; i++) { var q = 2 * PI * i / sides; o.push(add(add(p, U, a * Math.cos(q)), V, a * Math.sin(q))); } return o; }
  function across(T) { return unit(cross(T, Math.abs(T[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0])); }

  // Round wire of radius a along the corners P, with square corners rounded to the radius r
  function tube(P, a, r, sides, steps) {
    var T = way(P[0], P[1]), U = across(T), V = cross(T, U), R = [ring(P[0], U, V, a, sides)], at = P[0], i, k;
    for (i = 1; i < P.length - 1; i++) {
      var u = way(P[i - 1], P[i]), v = way(P[i], P[i + 1]), p = add(P[i], u, -r), c = add(p, v, r), n = cross(u, v), e = unit(add(p, c, -1)), f = cross(n, e), U0 = U, V0 = V;
      if (far(p, at) > 1e-6) R.push(ring(p, U, V, a, sides));
      for (k = 1; k <= steps; k++) { var w = PI / 2 * k / steps; U = turn(U0, n, w); V = turn(V0, n, w); R.push(ring(add(add(c, e, r * Math.cos(w)), f, r * Math.sin(w)), U, V, a, sides)); }
      at = add(P[i], v, r);
    }
    R.push(ring(P[P.length - 1], U, V, a, sides));
    return loft(R);
  }

  // Round wire of radius a along any smooth line of points. T: directions at the points, if they are known. Two reflections carry the rings on without a twist
  function hose(P, a, sides, T) {
    T = T || P.map(function (p, i) { return way(P[Math.max(i - 1, 0)], P[Math.min(i + 1, P.length - 1)]); });
    var N = across(T[0]), R = [ring(P[0], N, cross(T[0], N), a, sides)], i;
    for (i = 1; i < P.length; i++) {
      var v = add(P[i], P[i - 1], -1), c = dot(v, v), n = add(N, v, -2 / c * dot(v, N)), t = add(T[i - 1], v, -2 / c * dot(v, T[i - 1])), w = add(T[i], t, -1), e = dot(w, w);
      N = e > 1e-24 ? add(n, w, -2 / e * dot(w, n)) : n; R.push(ring(P[i], N, cross(T[i], N), a, sides));
    }
    return loft(R);
  }

  // ---------- parts for a 3D printer ----------

  // Cuts a polygon (counter-clockwise) into triangles, always the ear with the best shape first
  function ears(c) {
    function area(p, q, r) { return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]); }
    function flat(p, q) { return Math.sqrt(Math.pow(p[0] - q[0], 2) + Math.pow(p[1] - q[1], 2)); }
    var out = [], i, p, q, r, s;
    c = c.slice();
    while (c.length > 3) {
      var best = null;
      for (i = 0; i < c.length; i++) {
        p = c[(i + c.length - 1) % c.length]; q = c[i]; r = c[(i + 1) % c.length]; s = area(p, q, r);
        if (s <= 1e-9 || c.some(function (v) { return v !== p && v !== q && v !== r && area(p, q, v) >= -1e-9 && area(q, r, v) >= -1e-9 && area(r, p, v) >= -1e-9; })) continue;
        s /= Math.pow(Math.max(flat(p, q), flat(q, r), flat(r, p)), 2);
        if (!best || s > best[0]) best = [s, i];
      }
      if (!best) throw new Error('Not a simple polygon');
      i = best[1]; out.push([c[(i + c.length - 1) % c.length], c[i], c[(i + 1) % c.length]]); c.splice(i, 1);
    }
    out.push(c);
    return out;
  }

  // Surface of the filled cells. cells: polygons (x, y) that share their corners, z: heights of the layers, fill: the filled cells of every layer
  function pull(cells, z, fill) {
    var m = new Mesh(), owner = {}, cut = cells.map(ears);
    function key(p) { return Math.round(p[0] * 1e6) + ',' + Math.round(p[1] * 1e6); }
    function at(p, h) { return [p[0], p[1], h]; }
    function on(k, i) { return k >= 0 && k < fill.length && fill[k].indexOf(i) >= 0; }
    cells.forEach(function (c, n) { c.forEach(function (p, e) { owner[key(p) + '|' + key(c[(e + 1) % c.length])] = n; }); });
    fill.forEach(function (f, k) {
      f.forEach(function (i) {
        var c = cells[i];
        c.forEach(function (p, e) { var q = c[(e + 1) % c.length], n = owner[key(q) + '|' + key(p)]; if (n === undefined || f.indexOf(n) < 0) m.quad(at(p, z[k]), at(q, z[k]), at(q, z[k + 1]), at(p, z[k + 1])); });
        if (!on(k - 1, i)) cut[i].forEach(function (t) { m.tri(at(t[2], z[k]), at(t[1], z[k]), at(t[0], z[k])); });
        if (!on(k + 1, i)) cut[i].forEach(function (t) { m.tri(at(t[0], z[k + 1]), at(t[1], z[k + 1]), at(t[2], z[k + 1])); });
      });
    });
    return m.done();
  }

  // ---------- helpers ----------

  function join(list) {
    var out = new Float32Array(list.reduce(function (n, p) { return n + p.length; }, 0)), o = 0;
    list.forEach(function (p) { out.set(p, o); o += p.length; });
    return out;
  }
  // Every corner of a mesh through a function
  function map(mesh, f) { var out = new Float32Array(mesh.length); for (var i = 0; i < mesh.length; i += 3) out.set(f([mesh[i], mesh[i + 1], mesh[i + 2]]), i); return out; }
  // Binary STL
  function stl(mesh) {
    var n = mesh.length / 9, v = new DataView(new ArrayBuffer(84 + n * 50));
    v.setUint32(80, n, true);
    for (var i = 0; i < n; i++) for (var j = 0; j < 9; j++) v.setFloat32(84 + i * 50 + 12 + j * 4, mesh[i * 9 + j], true);
    return v.buffer;
  }

  // The 3D view leaves room for turning a part to any side. An antenna is long and thin, so the picture follows it and fills the view from every side.
  // points(): the places that have to stay in the view
  function follow(v, points) {
    var plain = v.draw;
    v.draw = function () {
      var a = v.el.clientWidth / v.el.clientHeight, P = points();
      if (!v.center || !(a > 0) || !P.length) return;
      var low = [0, 1, 2].map(function (k) { return Math.min.apply(null, P.map(function (q) { return q[k]; })); }), high = [0, 1, 2].map(function (k) { return Math.max.apply(null, P.map(function (q) { return q[k]; })); }), C = low.map(function (q, k) { return (q + high[k]) / 2; }), r = far(low, high) / 2;
      var R = v.camera(), t = Math.tan((11 - 10 * v.flat) * PI / 180);
      for (var n = 0; n < 8; n++) {                   // the points as they look from this distance, and the picture that just holds them
        var D = r / t / Math.min(1, a), lo = [1e9, 1e9], hi = [-1e9, -1e9];
        P.forEach(function (q) {
          var p = R.map(function (w) { return dot(w, add(q, C, -1)); }), near = D / Math.max(D - p[2], 0.3 * D);
          for (var k = 0; k < 2; k++) { lo[k] = Math.min(lo[k], p[k] * near); hi[k] = Math.max(hi[k], p[k] * near); }
        });
        var x = (lo[0] + hi[0]) / 2, y = (lo[1] + hi[1]) / 2;
        C = C.map(function (c, k) { return c + R[0][k] * x + R[1][k] * y; });
        r = 1.08 * Math.min(1, a) * Math.max((hi[1] - lo[1]) / 2, (hi[0] - lo[0]) / 2 / a, 1e-3);
      }
      v.center = C; v.zoom = v.radius * 1.12 / r;
      plain.call(v);
    };
    v.draw();
  }

  var api = { tube: tube, hose: hose, follow: follow, loft: loft, ring: ring, across: across, ears: ears, pull: pull, join: join, map: map, stl: stl, add: add, dot: dot, cross: cross, unit: unit, far: far, turn: turn };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.WireShape = api;
})(typeof self !== 'undefined' ? self : this);
