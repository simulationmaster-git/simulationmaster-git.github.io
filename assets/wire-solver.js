// Currents on thin wires of any shape in free space, for SIMPLE.html and QFH.html.
// Nothing here touches the page, so every function can be tested on its own. The Python tools on those pages work in the same way (wire_solver.py).
//
// Method: thin-wire method of moments (reduced kernel) with triangle functions. Where more than two pieces meet, the first one shares a function
// with each of the others. Losses in the metal and a plastic coat are included. All lengths are in wavelengths. The time factor is e^(jwt).
(function (root) {
  'use strict';
  var ETA = 376.730313668, C0 = 299792.458, K = 2 * Math.PI, PI = Math.PI;       // ohm, mm MHz

  // Gauss-Legendre points on 0..1
  function gauss(n) {
    var x = [], w = [];
    for (var i = 1; i <= n; i++) {
      var z = Math.cos(PI * (i - 0.25) / (n + 0.5)), p, d;
      for (var it = 0; it < 50; it++) {
        var a = 1, b = 0;
        for (var j = 1; j <= n; j++) { var c = b; b = a; a = ((2 * j - 1) * z * b - (j - 1) * c) / j; }
        d = n * (z * a - b) / (z * z - 1); p = a / d; z -= p;
        if (Math.abs(p) < 1e-15) break;
      }
      x.push((1 - z) / 2); w.push(1 / ((1 - z * z) * d * d));
    }
    return { x: x, w: w };
  }
  var G2 = gauss(2), G4 = gauss(4);

  // A solid wire with flat ends acts longer than the thin wire of this solver, by this much at each open end. a: radius.
  // From a full-wave solution of a solid rod. Meant for pieces of about 1/29 wavelength
  function tip(a) { var l = Math.log(a / 0.004); return 0.003748 - 0.001287 * a / 0.004 + 0.001961 * l + 0.000394 * l * l; }

  // Collects wires. Points at the same place become one node
  function Network() { this.nodes = []; this.pieces = []; this.radius = []; this.covered = []; this.seen = {}; }
  Network.prototype.node = function (p) {
    var k = p.map(function (v) { return Math.round(v * 1e7); }).join(',').replace(/-0(?=,|$)/g, '0');
    if (this.seen[k] === undefined) { this.seen[k] = this.nodes.length; this.nodes.push(p); }
    return this.seen[k];
  };
  Network.prototype.path = function (points, a, covered) {
    var last = this.node(points[0]);
    for (var i = 1; i < points.length; i++) { var q = this.node(points[i]); this.pieces.push([last, q]); this.radius.push(a); this.covered.push(covered !== false); last = q; }
  };
  // Straight wire in n pieces
  Network.prototype.line = function (p, q, n, a, covered) {
    var list = [];
    for (var i = 0; i <= n; i++) list.push([p[0] + (q[0] - p[0]) * i / n, p[1] + (q[1] - p[1]) * i / n, p[2] + (q[2] - p[2]) * i / n]);
    this.path(list, a, covered);
  };

  // net: a Network. o: { coat: [outer radius, dielectric constant] or nothing, loss: surface resistance of the metal (ohm) }
  function Wires(net, o) {
    o = o || {};
    var n = net.pieces.length, i, k, at = {}, f = [], use = [];
    this.net = net; this.n = n; this.A = []; this.T = []; this.L = [];
    for (i = 0; i < n; i++) {
      var p = net.nodes[net.pieces[i][0]], q = net.nodes[net.pieces[i][1]], d = [q[0] - p[0], q[1] - p[1], q[2] - p[2]], l = Math.sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]);
      this.A.push(p); this.L.push(l); this.T.push([d[0] / l, d[1] / l, d[2] / l]); use.push([]);
      for (k = 0; k < 2; k++) (at[net.pieces[i][k]] = at[net.pieces[i][k]] || []).push([i, k]);
    }
    // functions: node, piece and end that the current comes from, piece and end that it leaves through
    Object.keys(at).map(Number).sort(function (a, b) { return a - b; }).forEach(function (node) { at[node].slice(1).forEach(function (g) { f.push([node, at[node][0], g]); }); });
    f.forEach(function (c, m) { use[c[1][0]].push([m, c[1][1], c[1][1] ? 1 : -1]); use[c[2][0]].push([m, c[2][1], c[2][1] ? -1 : 1]); });       // function, end, along the piece or against it
    this.f = f; this.use = use; this.fill(o.coat, o.loss || 0);
  }

  Wires.prototype.fill = function (coat, loss) {
    var n = this.n, N = this.f.length, A = this.A, T = this.T, L = this.L, rad = this.net.radius, pc = this.net.pieces, Zr = new Float64Array(N * N), Zi = new Float64Array(N * N), p, q, x, y, i, j, u, v;
    for (p = 0; p < n; p++) for (q = p; q < n; q++) {
      var tq = T[q], tt = T[p][0] * tq[0] + T[p][1] * tq[1] + T[p][2] * tq[2], ax = A[q][0], ay = A[q][1], az = A[q][2], Lp = L[p], Lq = L[q], s2 = (rad[p] * rad[p] + rad[q] * rad[q]) / 2;
      var touch = pc[p][0] === pc[q][0] || pc[p][0] === pc[q][1] || pc[p][1] === pc[q][0] || pc[p][1] === pc[q][1], side = !touch && Math.abs(tt) > 0.9;
      var mx = A[p][0] + T[p][0] * Lp / 2 - ax - tq[0] * Lq / 2, my = A[p][1] + T[p][1] * Lp / 2 - ay - tq[1] * Lq / 2, mz = A[p][2] + T[p][2] * Lp / 2 - az - tq[2] * Lq / 2;
      var near = mx * mx + my * my + mz * mz < 6 * Math.max(Lp * Lp, Lq * Lq), g = near ? G4 : G2, ng = g.x.length;
      // sums of the kernel times 1, x', x and x x'
      var r00 = 0, i00 = 0, r01 = 0, i01 = 0, r10 = 0, i10 = 0, r11 = 0, i11 = 0;
      for (x = 0; x < ng; x++) {
        var s = g.x[x], ox = A[p][0] + T[p][0] * Lp * s - ax, oy = A[p][1] + T[p][1] * Lp * s - ay, oz = A[p][2] + T[p][2] * Lp * s - az, u0 = ox * tq[0] + oy * tq[1] + oz * tq[2], r2 = Math.max(ox * ox + oy * oy + oz * oz - u0 * u0, 0), f0r = 0, f0i = 0, f1r = 0, f1i = 0;
        r2 += side && r2 > 9 * s2 ? -2 * s2 : s2;       // wires side by side: their currents crowd on the sides that face each other
        if (near) {                                     // 1/R exactly, only the rest by points
          var rho = Math.sqrt(r2), R1 = Math.sqrt((Lq - u0) * (Lq - u0) + r2), R0 = Math.sqrt(u0 * u0 + r2);
          f0r = Math.asinh((Lq - u0) / rho) + Math.asinh(u0 / rho); f1r = (R1 - R0 + u0 * f0r) / Lq;
        }
        for (y = 0; y < ng; y++) {
          var t = Lq * g.x[y] - u0, R = Math.sqrt(t * t + r2), w = g.w[y] * Lq / R, cr = Math.cos(K * R) - (near ? 1 : 0), ci = -Math.sin(K * R);
          f0r += cr * w; f0i += ci * w; f1r += cr * w * g.x[y]; f1i += ci * w * g.x[y];
        }
        var o = g.w[x] * Lp / (4 * PI);
        r00 += o * f0r; i00 += o * f0i; r01 += o * f1r; i01 += o * f1i; r10 += o * s * f0r; i10 += o * s * f0i; r11 += o * s * f1r; i11 += o * s * f1i;
      }
      // ends of the pieces: ramp 0 falls from 1 to 0, ramp 1 rises
      var ar = [r00 - r01 - r10 + r11, r01 - r11, r10 - r11, r11], ai = [i00 - i01 - i10 + i11, i01 - i11, i10 - i11, i11], br = r00 / K / (Lp * Lq), bi = i00 / K / (Lp * Lq), er = [0, 0, 0, 0], ei = [0, 0, 0, 0], skin = 0, cover = 0;
      if (p === q) { skin = loss / (K * rad[p]) * Lp / 6; if (coat && this.net.covered[p]) cover = ETA / K * (1 - 1 / coat[1]) * Math.log(coat[0] / rad[p]) / K / Lp; }
      for (i = 0; i < 2; i++) for (j = 0; j < 2; j++) {
        var c = 2 * i + j, e = i === j ? 1 : -1;
        er[c] = -ETA * (K * tt * ai[c] - e * bi) + (i === j ? 2 : 1) * skin; ei[c] = ETA * (K * tt * ar[c] - e * br) + (i === j ? 2 : 1) * skin + e * cover;
      }
      var up = this.use[p], uq = this.use[q];
      for (u = 0; u < up.length; u++) for (v = 0; v < uq.length; v++) {
        var m = up[u][0], k = uq[v][0], h = 2 * up[u][1] + uq[v][1], sign = up[u][2] * uq[v][2];
        Zr[m * N + k] += sign * er[h]; Zi[m * N + k] += sign * ei[h];
        if (p !== q) { Zr[k * N + m] += sign * er[h]; Zi[k * N + m] += sign * ei[h]; }
      }
    }
    this.Zr = Zr; this.Zi = Zi;
  };

  // Solves A X = B in place for one right side
  function lu(n, Ar, Ai, Br, Bi) {
    var i, j, k, p, t;
    for (k = 0; k < n; k++) {
      var best = -1;
      for (i = k; i < n; i++) { t = Ar[i * n + k] * Ar[i * n + k] + Ai[i * n + k] * Ai[i * n + k]; if (t > best) { best = t; p = i; } }
      if (p !== k) {
        for (j = k; j < n; j++) { t = Ar[k * n + j]; Ar[k * n + j] = Ar[p * n + j]; Ar[p * n + j] = t; t = Ai[k * n + j]; Ai[k * n + j] = Ai[p * n + j]; Ai[p * n + j] = t; }
        t = Br[k]; Br[k] = Br[p]; Br[p] = t; t = Bi[k]; Bi[k] = Bi[p]; Bi[p] = t;
      }
      var dr = Ar[k * n + k] / best, di = -Ai[k * n + k] / best;
      for (i = k + 1; i < n; i++) {
        var xr = Ar[i * n + k], xi = Ai[i * n + k], fr = xr * dr - xi * di, fi = xr * di + xi * dr, a = i * n, b = k * n;
        if (fr === 0 && fi === 0) continue;
        for (j = k + 1; j < n; j++) { var ur = Ar[b + j], ui = Ai[b + j]; Ar[a + j] -= fr * ur - fi * ui; Ai[a + j] -= fr * ui + fi * ur; }
        Br[i] -= fr * Br[k] - fi * Bi[k]; Bi[i] -= fr * Bi[k] + fi * Br[k];
      }
    }
    for (k = n - 1; k >= 0; k--) {
      var sr = Br[k], si = Bi[k], q = Ar[k * n + k], r = Ai[k * n + k], m = q * q + r * r;
      for (j = k + 1; j < n; j++) { sr -= Ar[k * n + j] * Br[j] - Ai[k * n + j] * Bi[j]; si -= Ar[k * n + j] * Bi[j] + Ai[k * n + j] * Br[j]; }
      Br[k] = (sr * q + si * r) / m; Bi[k] = (si * q - sr * r) / m;
    }
  }

  // 1 V in the wire at these nodes. Where wires branch, it lies between the first piece and all others. Returns the impedance [r, x].
  // The matrix is used up
  Wires.prototype.drive = function (nodes) {
    var N = this.f.length, Ir = new Float64Array(N), Ii = new Float64Array(N), fed = [], yr = 0, yi = 0, J = [], i;
    this.f.forEach(function (c, m) { if (nodes.indexOf(c[0]) >= 0) { Ir[m] = 1; fed.push(m); } });
    lu(N, this.Zr, this.Zi, Ir, Ii); this.Zr = this.Zi = null;
    fed.forEach(function (m) { yr += Ir[m]; yi += Ii[m]; });
    for (i = 0; i < this.n; i++) J.push([0, 0, 0, 0]);
    this.f.forEach(function (c, m) {                    // current at both ends of every piece, counted along the piece
      var a = J[c[1][0]], b = J[c[2][0]], s = c[1][1] ? 1 : -1, t = c[2][1] ? -1 : 1;
      a[2 * c[1][1]] += s * Ir[m]; a[2 * c[1][1] + 1] += s * Ii[m]; b[2 * c[2][1]] += t * Ir[m]; b[2 * c[2][1] + 1] += t * Ii[m];
    });
    this.J = J; this.fed = fed; this.I = fed.map(function (m) { return [Ir[m], Ii[m]]; }); this.y = [yr, yi]; this.z = [yr / (yr * yr + yi * yi), -yi / (yr * yr + yi * yi)];
    return this.z;
  };

  // Far field at angles in radians: [along theta, along phi], each as [re, im]. The sum of the squares is the gain
  Wires.prototype.far = function (theta, phi) {
    var st = Math.sin(theta), ct = Math.cos(theta), sp = Math.sin(phi), cp = Math.cos(phi), r = [st * cp, st * sp, ct], e = [[ct * cp, ct * sp, -st], [-sp, cp, 0]], out = [0, 0, 0, 0], c = Math.sqrt(ETA * K * K / (4 * PI) / this.y[0]);
    for (var i = 0; i < this.n; i++) {
      var A = this.A[i], T = this.T[i], L = this.L[i], J = this.J[i], rt = r[0] * T[0] + r[1] * T[1] + r[2] * T[2], x = K * rt * L / 2, m = K * (r[0] * A[0] + r[1] * A[1] + r[2] * A[2]) + x, small = Math.abs(x) < 1e-3;
      var even = small ? 1 - x * x / 6 : Math.sin(x) / x, odd = small ? x / 3 : (Math.sin(x) - x * Math.cos(x)) / (x * x);              // the odd part is imaginary
      var ar = even * (J[0] + J[2]) / 2 - odd * (J[3] - J[1]) / 2, ai = even * (J[1] + J[3]) / 2 + odd * (J[2] - J[0]) / 2, pr = Math.cos(m) * L, pi = Math.sin(m) * L, fr = ar * pr - ai * pi, fi = ar * pi + ai * pr;
      for (var k = 0; k < 2; k++) { var d = T[0] * e[k][0] + T[1] * e[k][1] + T[2] * e[k][2]; out[2 * k] += fr * d; out[2 * k + 1] += fi * d; }
    }
    return [[out[0] * c, out[1] * c], [out[2] * c, out[3] * c]];
  };
  // Gain as a ratio, both polarisations together
  Wires.prototype.gain = function (theta, phi) { var f = this.far(theta, phi); return f[0][0] * f[0][0] + f[0][1] * f[0][1] + f[1][0] * f[1][0] + f[1][1] * f[1][1]; };
  // Gain as a ratio for right-hand and for left-hand circular polarisation
  Wires.prototype.circular = function (theta, phi) {
    var f = this.far(theta, phi), a = f[0], b = f[1];
    return [(Math.pow(a[0] - b[1], 2) + Math.pow(a[1] + b[0], 2)) / 2, (Math.pow(a[0] + b[1], 2) + Math.pow(a[1] - b[0], 2)) / 2];
  };

  function count(length, step) { return Math.max(1, Math.ceil(length / (step || 0.0345) - 1e-9)); }
  // Reflection as a complex number [re, im], SWR and dB
  function reflection(z) { var a = z[0] - 50, b = z[0] + 50, m = b * b + z[1] * z[1]; return [(a * b + z[1] * z[1]) / m, (z[1] * b - a * z[1]) / m]; }
  function swr(z) { var g = reflection(z), r = Math.sqrt(g[0] * g[0] + g[1] * g[1]); return (1 + r) / Math.max(1 - r, 1e-6); }
  function decibel(v) { return 10 * Math.log10(Math.max(v, 1e-12)); }

  // Range around f in which the SWR stays below a level. A missing end, null, lies outside the calculated range
  function band(rows, f, level) {
    function edge(a, b) { return a.f + (b.f - a.f) * (level - a.swr) / (b.swr - a.swr); }
    var i = 0, a, b;
    rows.forEach(function (r, k) { if (Math.abs(r.f - f) < Math.abs(rows[i].f - f)) i = k; });
    if (!(rows[i].swr <= level)) return null;
    for (a = i; a > 0 && rows[a - 1].swr <= level; a--);
    for (b = i; b < rows.length - 1 && rows[b + 1].swr <= level; b++);
    return [a ? edge(rows[a - 1], rows[a]) : null, b < rows.length - 1 ? edge(rows[b], rows[b + 1]) : null];
  }

  var api = { C0: C0, Network: Network, Wires: Wires, tip: tip, count: count, reflection: reflection, swr: swr, decibel: decibel, band: band };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.WireSolver = api;
})(typeof self !== 'undefined' ? self : this);
