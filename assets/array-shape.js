// Shapes for ARRAY.html: board, patches and feed pins as triangles, the beam as a smooth surface, and the drawing of the board (DXF).
// Nothing here touches the page. Sizes are in mm. The panel lies flat: rows along x, the beam goes up along y, and the rows follow each other towards -z.
// d: { nx, ny, step, h, e } with the patch e from array-antenna.js
(function (root) {
  'use strict';
  var PI = Math.PI, FOIL = 0.035, HOLE = 3.35;

  // Middle of every patch in the plane of the board, row by row
  function places(d) {
    var out = [];
    for (var j = 0; j < d.ny; j++) for (var i = 0; i < d.nx; i++) out.push([(i - (d.nx - 1) / 2) * d.step, (j - (d.ny - 1) / 2) * d.step]);
    return out;
  }

  // Collects triangles. Points are given as x, y in the plane of the board and height z above the ground plane
  function Mesh(k) { this.v = []; this.k = k; }
  Mesh.prototype.tri = function (a, b, c) { var k = this.k; this.v.push(a[0] * k, a[2] * k, -a[1] * k, b[0] * k, b[2] * k, -b[1] * k, c[0] * k, c[2] * k, -c[1] * k); };
  Mesh.prototype.quad = function (a, b, c, d) { this.tri(a, b, c); this.tri(a, c, d); };
  Mesh.prototype.box = function (x0, x1, y0, y1, z0, z1) {
    var c = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], q = this;
    this.quad.apply(this, c.map(function (p) { return [p[0], p[1], z1]; }));
    this.quad.apply(this, c.slice().reverse().map(function (p) { return [p[0], p[1], z0]; }));
    c.forEach(function (p, i) { var r = c[(i + 1) % 4]; q.quad([p[0], p[1], z0], [r[0], r[1], z0], [r[0], r[1], z1], [p[0], p[1], z1]); });
  };
  Mesh.prototype.tube = function (x, y, r, z0, z1, n) {
    var a = [], b = [], i;
    for (i = 0; i < n; i++) { var c = x + r * Math.cos(2 * PI * i / n), s = y + r * Math.sin(2 * PI * i / n); a.push([c, s, z0]); b.push([c, s, z1]); }
    for (i = 0; i < n; i++) this.quad(a[i], a[(i + 1) % n], b[(i + 1) % n], b[i]);
    for (i = 1; i < n - 1; i++) { this.tri(a[0], a[i + 1], a[i]); this.tri(b[0], b[i], b[i + 1]); }
  };
  Mesh.prototype.done = function () { return new Float32Array(this.v); };

  // The panel for the 3D view, k times as large as life: board, patches, ground plane and the coaxial lines behind it. Large panels leave out the small parts
  function panel(d, k) {
    var W = d.nx * d.step / 2, H = d.ny * d.step / 2, s = d.e.side / 2, r = d.e.pin / 2, R = r * HOLE, n = d.nx * d.ny, P = places(d), foil = Math.max(FOIL, 0.012 * d.step), rod = 2.2 * R;
    var board = new Mesh(k), patch = new Mesh(k), ground = new Mesh(k), coax = new Mesh(k), pin = new Mesh(k);
    board.box(-W, W, -H, H, 0, d.h);
    ground.box(-W, W, -H, H, -foil, 0);
    P.forEach(function (p) {
      if (n <= 400) patch.box(p[0] - s, p[0] + s, p[1] - s, p[1] + s, d.h, d.h + foil);
      else patch.quad([p[0] - s, p[1] - s, d.h + foil], [p[0] + s, p[1] - s, d.h + foil], [p[0] + s, p[1] + s, d.h + foil], [p[0] - s, p[1] + s, d.h + foil]);
      if (n > 256) return;
      coax.tube(p[0] + d.e.feed, p[1], R, -foil - rod, -foil, 10);
      pin.tube(p[0] + d.e.feed, p[1], r, d.h + foil, d.h + 1.6 * foil, 8);
      pin.tube(p[0] + d.e.feed, p[1], r, -foil - 1.6 * rod, -foil - rod, 8);
    });
    patch = { pos: patch.done(), material: 'copper' };
    if (n > 400) { patch.normals = new Float32Array(patch.pos.length); for (var i = 1; i < patch.pos.length; i += 3) patch.normals[i] = 1; }             // no outlines: they would hide such small patches
    return [{ pos: board.done(), material: 'board' }, patch, { pos: ground.done(), material: 'steel' }].concat(n > 256 ? [] : [{ pos: coax.done(), material: 'white' }, { pos: pin.done(), material: 'gold' }]);
  }

  // The beam: its distance from the middle of the panel shows the gain, from nothing at 30 dB below the gain straight ahead to size at that gain.
  // A: the functions of array-antenna.js, p: a panel with its phases, up: height of the starting point
  function beam(A, p, size, up) {
    var d = p.d, dir = A.direction(p.theta, p.phi), nx = p.x.length, ny = p.y.length, K = 2 * PI / p.lam, top = d.grid[0][0] * p.sum * p.sum / p.sq, i, j, q, a, o;
    // a window of the sky around the beam, wide enough for seven side lobes to each side
    function axis(n, c) {
      var one = p.lam / (n * d.step), lo = Math.max(-1, c - 7 * one), hi = Math.min(1, c + 7 * one), m = Math.min(150, Math.ceil((hi - lo) / Math.min(0.04, one / 11))), out = new Float64Array(m + 1);
      for (var t = 0; t <= m; t++) out[t] = lo + (hi - lo) * t / m;
      return out;
    }
    var U = axis(nx, dir[0]), V = axis(ny, dir[1]), nu = U.length, nv = V.length, Gr = new Float64Array(nx * nv), Gi = new Float64Array(nx * nv), P = new Float32Array(nu * nv * 3), N = new Float32Array(nu * nv * 3), rho = new Float32Array(nu * nv), Fr = new Float64Array(nv), Fi = new Float64Array(nv);
    for (q = 0; q < nv; q++) for (j = 0; j < ny; j++) {
      var c = Math.cos(K * V[q] * p.y[j]), s = Math.sin(K * V[q] * p.y[j]);
      for (i = 0; i < nx; i++) { var wr = p.re[i][j], wi = p.im[i][j]; Gr[i * nv + q] += wr * c - wi * s; Gi[i * nv + q] += wr * s + wi * c; }
    }
    for (a = 0; a < nu; a++) {
      Fr.fill(0); Fi.fill(0);
      for (i = 0; i < nx; i++) {
        c = Math.cos(K * U[a] * p.x[i]); s = Math.sin(K * U[a] * p.x[i]);
        for (q = 0, o = i * nv; q < nv; q++, o++) { Fr[q] += c * Gr[o] - s * Gi[o]; Fi[q] += c * Gi[o] + s * Gr[o]; }
      }
      for (q = 0; q < nv; q++) {
        var r2 = U[a] * U[a] + V[q] * V[q], g = r2 < 1 ? (Fr[q] * Fr[q] + Fi[q] * Fi[q]) / p.sq : 0;
        if (g * d.grid[0][0] * 2 > top * 1e-3) g *= A.patchGain(d.grid, Math.asin(Math.sqrt(r2)) * 180 / PI, Math.atan2(V[q], U[a]) * 180 / PI); else g = 0;             // the rest is too weak to be seen
        g = g > 0 ? Math.max(0, 1 + 10 * Math.log(g / top) / Math.LN10 / 30) * size : 0;
        o = a * nv + q; rho[o] = g; o *= 3; P[o] = g * U[a]; P[o + 1] = g * Math.sqrt(Math.max(0, 1 - r2)); P[o + 2] = -g * V[q];
      }
    }
    var cells = 0;
    for (a = 0; a < nu; a++) for (q = 0; q < nv; q++) {
      o = a * nv + q;
      if (a < nu - 1 && q < nv - 1 && (rho[o] || rho[o + 1] || rho[o + nv] || rho[o + nv + 1])) cells++;
      o *= 3;
      var e = (Math.min(a + 1, nu - 1) * nv + q) * 3, w = (Math.max(a - 1, 0) * nv + q) * 3, n = (a * nv + Math.min(q + 1, nv - 1)) * 3, z = (a * nv + Math.max(q - 1, 0)) * 3;
      var ux = P[e] - P[w], uy = P[e + 1] - P[w + 1], uz = P[e + 2] - P[w + 2], vx = P[n] - P[z], vy = P[n + 1] - P[z + 1], vz = P[n + 2] - P[z + 2], x = uy * vz - uz * vy, y = uz * vx - ux * vz, t = ux * vy - uy * vx, l = Math.sqrt(x * x + y * y + t * t);
      if (l > 1e-9) { if (x * U[a] + y * Math.sqrt(Math.max(0, 1 - U[a] * U[a] - V[q] * V[q])) - t * V[q] < 0) l = -l; N[o] = x / l; N[o + 1] = y / l; N[o + 2] = t / l; } else { N[o] = U[a]; N[o + 1] = 1; N[o + 2] = -V[q]; }
    }
    var pos = new Float32Array(cells * 18), nor = new Float32Array(cells * 18), at = 0, corner = [0, nv, nv + 1, 0, nv + 1, 1];
    for (a = 0; a < nu - 1; a++) for (q = 0; q < nv - 1; q++) {
      o = a * nv + q;
      if (!(rho[o] || rho[o + 1] || rho[o + nv] || rho[o + nv + 1])) continue;
      for (i = 0; i < 6; i++, at += 3) { j = (o + corner[i]) * 3; pos[at] = P[j]; pos[at + 1] = P[j + 1] + up; pos[at + 2] = P[j + 2]; nor[at] = N[j]; nor[at + 1] = N[j + 1]; nor[at + 2] = N[j + 2]; }
    }
    return { pos: pos, normals: nor };
  }

  // A small satellite with two wings, as corners and normals around the origin. s: width of its body
  function satellite(s) {
    var m = new Mesh(1), n;
    m.box(-s / 2, s / 2, -s / 2, s / 2, -s / 2, s / 2);
    [-1, 1].forEach(function (k) { m.box(Math.min(k * 0.7 * s, k * 2.4 * s), Math.max(k * 0.7 * s, k * 2.4 * s), -0.45 * s, 0.45 * s, -0.06 * s, 0.06 * s); m.box(Math.min(k * 0.5 * s, k * 0.7 * s), Math.max(k * 0.5 * s, k * 0.7 * s), -0.08 * s, 0.08 * s, -0.05 * s, 0.05 * s); });
    m = m.done(); n = new Float32Array(m.length);
    for (var i = 0; i < m.length; i += 9) {
      var ux = m[i + 3] - m[i], uy = m[i + 4] - m[i + 1], uz = m[i + 5] - m[i + 2], vx = m[i + 6] - m[i], vy = m[i + 7] - m[i + 1], vz = m[i + 8] - m[i + 2], x = uy * vz - uz * vy, y = uz * vx - ux * vz, z = ux * vy - uy * vx, l = Math.sqrt(x * x + y * y + z * z);
      for (var j = 0; j < 9; j += 3) { n[i + j] = x / l; n[i + j + 1] = y / l; n[i + j + 2] = z / l; }
    }
    return { pos: m, normals: n };
  }

  // DXF in its oldest and simplest form (R12), the same as the Python tool writes
  function dxf(d) {
    var W = d.nx * d.step / 2, H = d.ny * d.step / 2, a = d.e.side / 2, r = d.e.pin / 2, out = ['0', 'SECTION', '2', 'HEADER', '9', '$ACADVER', '1', 'AC1009', '9', '$INSUNITS', '70', '4', '0', 'ENDSEC', '0', 'SECTION', '2', 'TABLES', '0', 'TABLE', '2', 'LAYER', '70', '4'];
    function f(v) { var t = v.toFixed(4); return t === '-0.0000' ? '0.0000' : t; }
    [['BOARD', 7], ['PATCH', 30], ['PIN', 1], ['OPENING', 5]].forEach(function (l) { out.push('0', 'LAYER', '2', l[0], '70', '0', '62', String(l[1]), '6', 'CONTINUOUS'); });
    out.push('0', 'ENDTAB', '0', 'ENDSEC', '0', 'SECTION', '2', 'ENTITIES');
    function box(layer, x0, y0, x1, y1) {
      out.push('0', 'POLYLINE', '8', layer, '66', '1', '70', '1', '10', '0.0', '20', '0.0', '30', '0.0');
      [[x0, y0], [x1, y0], [x1, y1], [x0, y1]].forEach(function (p) { out.push('0', 'VERTEX', '8', layer, '10', f(p[0]), '20', f(p[1]), '30', '0.0'); });
      out.push('0', 'SEQEND', '8', layer);
    }
    box('BOARD', -W, -H, W, H);
    places(d).forEach(function (p) {
      box('PATCH', p[0] - a, p[1] - a, p[0] + a, p[1] + a);
      [['PIN', r], ['OPENING', r * HOLE]].forEach(function (q) { out.push('0', 'CIRCLE', '8', q[0], '10', f(p[0] + d.e.feed), '20', f(p[1]), '30', '0.0', '40', f(q[1])); });
    });
    return out.concat(['0', 'ENDSEC', '0', 'EOF']).join('\n') + '\n';
  }

  // Amplitude and phase of every patch
  function phases(p) {
    var rows = ['patch,column,row,x_mm,y_mm,amplitude,amplitude_db,phase_deg'], n = p.x.length;
    for (var j = 0; j < p.y.length; j++) for (var i = 0; i < n; i++) {
      var a = p.ax[i] * p.ay[j];
      rows.push([j * n + i + 1, i + 1, j + 1, Number(p.x[i].toFixed(4)), Number(p.y[j].toFixed(4)), a.toFixed(4), (20 * Math.log(Math.max(a, 1e-6)) / Math.LN10).toFixed(2), p.phase[i][j].toFixed(1)].join(','));
    }
    return rows.join('\n') + '\n';
  }

  var api = { places: places, panel: panel, beam: beam, satellite: satellite, dxf: dxf, phases: phases };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.ArrayShape = api;
})(typeof self !== 'undefined' ? self : this);
