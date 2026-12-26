// Shapes for HELIX.html: the wire, the matching strip, the ground plane and the holder for the wire, as triangles in mm.
// Nothing here touches the page. The Python tool on that page makes the same shapes. d is the result of match() in helix-antenna.js.
(function (root) {
  'use strict';
  var PI = Math.PI, FLAT = 0.2, SHEET = 0.25;        // level part of a turn, thickness of the strip (mm)

  // ---------- helpers ----------

  function Mesh() { this.v = []; }
  Mesh.prototype.tri = function (a, b, c) { this.v.push(a[0], a[1], a[2], b[0], b[1], b[2], c[0], c[1], c[2]); };
  Mesh.prototype.quad = function (a, b, c, d) { this.tri(a, b, c); this.tri(a, c, d); };
  Mesh.prototype.done = function () { return new Float32Array(this.v); };

  // Closed body between rings of points
  function loft(rings) {
    var m = new Mesh(), n = rings[0].length, i, j, last = rings[rings.length - 1];
    for (i = 0; i < rings.length - 1; i++) for (j = 0; j < n; j++) m.quad(rings[i][j], rings[i][(j + 1) % n], rings[i + 1][(j + 1) % n], rings[i + 1][j]);
    for (j = 1; j < n - 1; j++) { m.tri(rings[0][0], rings[0][j + 1], rings[0][j]); m.tri(last[0], last[j], last[j + 1]); }
    return m.done();
  }
  function cross(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; }

  // ---------- antenna ----------

  // Centre line of the wire. It lies on a cylinder: s runs around it, z up. Up through the ground plane, a bend, the level part, a soft change of slope, the helix
  function Line(d) {
    this.d = d; this.R = d.diameter / 2; this.a = d.wire / 2; this.z0 = d.start + this.a; this.rb = Math.min(1.5 * this.a, 0.7 * this.z0); this.hand = d.hand ? -1 : 1; this.soft = 0.04; this.turn = 2 * PI * this.R;
  }
  Line.prototype.rise = function (t) {               // height and slope at t turns
    var S = this.d.spacing, e = this.soft, u = t - FLAT;
    return u <= -e ? [this.z0, 0] : u >= e ? [this.z0 + S * u, S] : [this.z0 + S * (u + e) * (u + e) / 4 / e, S * (u + e) / 2 / e];
  };
  Line.prototype.ring = function (s, z, ws, wz, sides) {
    var q = s / this.R, c = Math.cos(q), g = this.hand, n = Math.sin(q) * g, T = [-ws * Math.sin(q), ws * c * g, wz], N = [c, n, 0], B = cross(T, N), out = [];
    for (var i = 0; i < sides; i++) { var v = 2 * PI * i / sides, x = this.a * Math.cos(v), y = this.a * Math.sin(v); out.push([this.R * c + x * N[0] + y * B[0], this.R * n + x * N[1] + y * B[1], z + x * N[2] + y * B[2]]); }
    return out;
  };

  function wire(d, steps, sides) {
    var w = new Line(d), rings = [w.ring(0, -d.sheet, 0, 1, sides)], i, first = w.rb / w.turn, t = [first];
    for (i = 0; i <= 6; i++) { var b = PI / 2 * i / 6; rings.push(w.ring(w.rb * (1 - Math.cos(b)), w.z0 - w.rb + w.rb * Math.sin(b), Math.sin(b), Math.cos(b), sides)); }
    for (i = 1; i <= d.turns * steps; i++) if (i / steps > first + 0.3 / steps) t.push(i / steps);
    [-1, -0.5, 0, 0.5, 1].forEach(function (k) { t.push(FLAT + w.soft * k); });
    t.sort(function (x, y) { return x - y; });
    var last = t[0];
    t.slice(1).forEach(function (q) {
      if (q - last <= 0.25 * w.soft) return;
      last = q; var r = w.rise(q), l = Math.sqrt(w.turn * w.turn + r[1] * r[1]); rings.push(w.ring(q * w.turn, r[0], w.turn / l, r[1] / l, sides));
    });
    return loft(rings);
  }

  function strip(d, steps) {
    var r0 = (d.diameter - d.strip[1]) / 2, r1 = (d.diameter + d.strip[1]) / 2, z0 = d.start - SHEET / 2, z1 = d.start + SHEET / 2, rings = [];
    for (var i = 0; i <= steps; i++) { var q = 2 * d.strip[0] / d.diameter * i / steps, c = Math.cos(q), s = Math.sin(q) * (d.hand ? -1 : 1), r = [[r0 * c, r0 * s, z0], [r0 * c, r0 * s, z1], [r1 * c, r1 * s, z1], [r1 * c, r1 * s, z0]]; rings.push(d.hand ? r.reverse() : r); }
    return loft(rings);
  }

  function plate(d, sides) {
    var m = new Mesh(), t = d.sheet, R = d.plate / 2, inner = d.cup ? R - t : R, i;
    function circle(x, r, z) { var o = []; for (var i = 0; i < sides; i++) o.push([x + r * Math.cos(2 * PI * i / sides), r * Math.sin(2 * PI * i / sides), z]); return o; }
    function band(a, b, turn) { for (var i = 0; i < sides; i++) { var j = (i + 1) % sides; if (turn) m.quad(a[i], a[j], b[j], b[i]); else m.quad(b[i], b[j], a[j], a[i]); } }
    function between(a, b, k) { return a.map(function (p, i) { return [p[0] + (b[i][0] - p[0]) * k, p[1] + (b[i][1] - p[1]) * k, p[2]]; }); }
    var top = circle(d.diameter / 2, d.hole / 2, 0), low = circle(d.diameter / 2, d.hole / 2, -t), e = circle(0, inner, 0), f = circle(0, R, -t), g = circle(0, R, d.cup), h = circle(0, inner, d.cup);
    // the rings between the hole and the edge grow from one circle to the other
    var a = between(top, e, 0.25), b = between(low, f, 0.25);
    band(a, top, true); band(e, a, true); band(low, b, true); band(b, f, true);
    band(top, low, true); band(f, g, true);
    if (d.cup) { band(h, e, true); band(g, h, true); }
    return m.done();
  }

  // ---------- holder for the wire ----------

  // Surface of the filled cells of a grid. bend moves the finished corners
  function blocks(X, fill, bend) {
    var n = X.map(function (x) { return x.length - 1; }), m = new Mesh(), i = [0, 0, 0];
    function on(p) { return p[0] >= 0 && p[1] >= 0 && p[2] >= 0 && p[0] < n[0] && p[1] < n[1] && p[2] < n[2] && fill(p[0], p[1], p[2]); }
    function at(p) { var q = [X[0][p[0]], X[1][p[1]], X[2][p[2]]]; return bend ? bend(q, p[2]) : q; }
    for (i[0] = 0; i[0] < n[0]; i[0]++) for (i[1] = 0; i[1] < n[1]; i[1]++) for (i[2] = 0; i[2] < n[2]; i[2]++) {
      if (!on(i)) continue;
      for (var ax = 0; ax < 3; ax++) for (var side = 0; side < 2; side++) {
        var q = i.slice(); q[ax] += side ? 1 : -1;
        if (on(q)) continue;
        var u = (ax + 1) % 3, v = (ax + 2) % 3, c = [[0, 0], [1, 0], [1, 1], [0, 1]].map(function (k) { var p = i.slice(); p[ax] += side; p[u] += k[0]; p[v] += k[1]; return at(p); });
        if (!side) c.reverse();
        m.quad(c[0], c[1], c[2], c[3]);
      }
    }
    return m.done();
  }

  var SMALLEST = 12, TURNED = -10, SCREW = 2.7;      // diameter below which the notches are too fine to print, angle of the first plate, holes of the foot (mm)

  // Two flat plates that slide into each other and hold the wire in notches, four in every turn, and a foot. All laid flat for the printer
  function holder(d) {
    var w = new Line(d), D = d.diameter, t = [1, 1.5, 2, 3, 4, 5].reduce(function (a, b) { return Math.abs(b - 0.065 * D) < Math.abs(a - 0.065 * D) ? b : a; }), play = Math.min(0.2, 0.05 * t), slot = t + play, pitch = d.pitch * PI / 180, slope = Math.tan(pitch) * w.hand, R = D / 2, gap = d.wire / Math.cos(pitch) + play;
    var inner = R - d.wire / 2 - play / 2 - t * t / 8 / R, r = R - Math.max(d.strip[1], d.wire) / 2 - 0.5 * t, q = r / Math.SQRT2, foot = q - slot / 2 > 2.6 * SCREW, base = foot ? Math.min(2, 0.7 * t) : 0, top = w.rise(d.turns)[0] + Math.max(1.5 * d.wire, t), mid = (base + top) / 2, parts = [], k;
    for (k = 0; k < 2; k++) (function (k) {
      var cuts = { '1': [], '-1': [] }, z = [[base, 0], [mid, 0], [top, 0]];
      [1, -1].forEach(function (side) {
        var first = (TURNED + 90 * k + (side > 0 ? 0 : 180)) / 360, n = Math.ceil(FLAT - first);
        for (; first + n < d.turns; n++) {
          var c = w.rise(first + n)[0], e = gap / 2 + (first + n < FLAT + w.soft ? t * Math.abs(slope) / 4 : 0), a = c - e;
          if (a - base < t) a = base; else z.push([a, side]);
          z.push([c + e, side]); cuts[side].push([a, c + e]);
        }
      });
      z.sort(function (a, b) { return a[0] - b[0]; });
      function free(side, m) { return cuts[side].some(function (c) { return c[0] < m && m < c[1]; }); }
      var step = k * (2 * R + 4);
      parts.push(blocks([[-R, -inner, -slot / 2, slot / 2, inner, R], [-t / 2, t / 2], z.map(function (v) { return v[0]; })], function (i, j, l) {
        var m = (z[l][0] + z[l + 1][0]) / 2; return i === 0 ? !free(-1, m) : i === 4 ? !free(1, m) : i === 2 ? (m > mid) === (k === 0) : true;
      }, function (p, l) { return [p[0] + step, p[2] + p[1] * slope * z[l][1], t / 2 - p[1]]; }));       // laid on its back
    })(k);
    if (foot) {
      var s = slot / 2, m = (q + s) / 2, x = [-q, -m - SCREW / 2, -m + SCREW / 2, -s, s, m - SCREW / 2, m + SCREW / 2, q];
      parts.push(blocks([x, x, [0, base, base + 2 * t]], function (i, j, l) { return !((i === 1 || i === 5) && (j === 1 || j === 5)) && !(l === 1 && (i === 3 || j === 3)); }, function (p) { return [p[0], p[1] - q - 4 + base, p[2]]; }));
    }
    var out = new Float32Array(parts.reduce(function (n, p) { return n + p.length; }, 0)), o = 0;
    parts.forEach(function (p) { out.set(p, o); o += p.length; });
    return { mesh: out, foot: foot, height: top - base };
  }

  var api = { wire: wire, strip: strip, plate: plate, holder: holder, SMALLEST: SMALLEST, SHEET: SHEET };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.HelixShape = api;
})(typeof self !== 'undefined' ? self : this);
