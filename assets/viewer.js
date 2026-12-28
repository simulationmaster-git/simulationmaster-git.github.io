// Small 3D viewer for the design pages. No libraries needed.
//
// Usage on a page:
//   <div class="viewer" data-parts="assets/models/horn-wr90.stl brass"
//        data-yaw="-38" data-pitch="20" data-label="WR-90 horn">
//     <img src="assets/img/horn.png" alt="WR-90 horn" />   (shown until the model loads)
//   </div>
//   <script src="viewer.js"></script>
//
// data-parts: one or more "file material" pairs, separated by commas.
//             Files are binary STL in millimetres (CST, SolidWorks and most CAD tools export this).
// data-dims:  optional JSON list of dimension lines, each
//             {"a":[x,y,z], "b":[x,y,z], "o":[x,y,z], "t":"40.1"}
//             a and b are the measured points, o is how far to move the line off the part.
(function () {
  'use strict';

  var MATERIALS = {
    brass: [0.93, 0.74, 0.38],
    copper: [0.93, 0.58, 0.38],
    board: [0.36, 0.58, 0.42],
    steel: [0.74, 0.76, 0.80],
    white: [0.93, 0.93, 0.90],
    gold: [0.93, 0.74, 0.30],
    wood: [0.80, 0.63, 0.40],
    dark: [0.17, 0.21, 0.32],
    // waves: a little brighter than any metal
    amber: [1.25, 0.95, 0.36],
    light: [1.36, 1.40, 1.46]
  };

  var VIEWS = { '3d': null, front: [0, 0], side: [-90, 0], top: [0, 90] };

  // ---------- geometry ----------

  function parseSTL(buffer) {
    var dv = new DataView(buffer), n = dv.getUint32(80, true);
    if (buffer.byteLength < 84 + n * 50) throw new Error('Not a binary STL file');
    var pos = new Float32Array(n * 9);
    for (var i = 0; i < n; i++) {
      for (var j = 0; j < 9; j++) pos[i * 9 + j] = dv.getFloat32(84 + i * 50 + 12 + j * 4, true);
    }
    return pos;
  }

  function faceNormals(pos) {
    var out = new Float32Array(pos.length);
    for (var i = 0; i < pos.length; i += 9) {
      var ux = pos[i + 3] - pos[i], uy = pos[i + 4] - pos[i + 1], uz = pos[i + 5] - pos[i + 2];
      var vx = pos[i + 6] - pos[i], vy = pos[i + 7] - pos[i + 1], vz = pos[i + 8] - pos[i + 2];
      var x = uy * vz - uz * vy, y = uz * vx - ux * vz, z = ux * vy - uy * vx;
      var l = Math.sqrt(x * x + y * y + z * z) || 1;
      for (var j = 0; j < 9; j += 3) { out[i + j] = x / l; out[i + j + 1] = y / l; out[i + j + 2] = z / l; }
    }
    return out;
  }

  // Edges where two faces meet at an angle: these are the lines you would draw by hand.
  function featureEdges(pos, nor) {
    var map = new Map(), out = [];
    function key(i) {
      return Math.round(pos[i] * 200) + ',' + Math.round(pos[i + 1] * 200) + ',' + Math.round(pos[i + 2] * 200);
    }
    for (var t = 0; t < pos.length; t += 9) {
      var k = [key(t), key(t + 3), key(t + 6)];
      for (var e = 0; e < 3; e++) {
        var a = k[e], b = k[(e + 1) % 3];
        if (a === b) continue;
        var id = a < b ? a + '|' + b : b + '|' + a, hit = map.get(id);
        if (!hit) map.set(id, [t + e * 3, t + ((e + 1) % 3) * 3, t, 0]);
        else {
          var n = hit[2];
          var dot = nor[n] * nor[t] + nor[n + 1] * nor[t + 1] + nor[n + 2] * nor[t + 2];
          hit[3] = dot > 0.88 ? 1 : 2;
        }
      }
    }
    map.forEach(function (h) {
      if (h[3] !== 1) for (var c = 0; c < 2; c++) out.push(pos[h[c]], pos[h[c] + 1], pos[h[c] + 2]);
    });
    return new Float32Array(out);
  }

  // ---------- drawing ----------

  var VS = 'attribute vec3 p,n;uniform mat4 mvp;uniform mat3 rot;varying vec3 vn;' +
    'void main(){vn=rot*n;gl_Position=mvp*vec4(p,1.);}';
  var FS = 'precision mediump float;varying vec3 vn;uniform vec4 col;uniform float line;' +
    'void main(){if(line>.5){gl_FragColor=vec4(col.rgb*col.a,col.a);return;}' +
    'vec3 n=normalize(vn);float k=max(dot(n,normalize(vec3(-.45,.75,.6))),0.);' +
    'float f=max(n.z,0.);' +
    'float s=pow(max(dot(n,normalize(vec3(-.25,.42,.87))),0.),18.);' +
    'vec3 c=col.rgb*(.38+.44*k+.28*f)+vec3(1.,.95,.85)*s*.14;gl_FragColor=vec4(min(c,1.),1.);}';

  function program(gl) {
    var p = gl.createProgram();
    [[gl.VERTEX_SHADER, VS], [gl.FRAGMENT_SHADER, FS]].forEach(function (d) {
      var s = gl.createShader(d[0]);
      gl.shaderSource(s, d[1]); gl.compileShader(s); gl.attachShader(p, s);
    });
    gl.bindAttribLocation(p, 0, 'p'); gl.bindAttribLocation(p, 1, 'n');
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error('WebGL program failed');
    return p;
  }

  function Viewer(el) {
    var self = this;
    this.el = el;
    this.parts = [];
    this.dims = JSON.parse(el.getAttribute('data-dims') || '[]');
    this.showDims = true;
    this.home = [num(el, 'data-yaw', -35), num(el, 'data-pitch', 20)];
    this.zoom = num(el, 'data-zoom', 1);
    this.yaw = this.home[0]; this.pitch = this.home[1];
    this.flat = 0;                                // 0: perspective, 1: flat like a drawing
    this.tap = null;                              // called for a click that does not turn the model

    var canvas = this.canvas = document.createElement('canvas');
    var gl = this.gl = canvas.getContext('webgl', { antialias: true, alpha: true });
    if (!gl) throw new Error('No WebGL');
    this.prog = program(gl);
    this.loc = {};
    ['mvp', 'rot', 'col', 'line'].forEach(function (u) { self.loc[u] = gl.getUniformLocation(self.prog, u); });

    canvas.tabIndex = 0;
    canvas.setAttribute('role', 'img');
    canvas.setAttribute('aria-label', (el.getAttribute('data-label') || '3D model') + '. Use the arrow keys to turn it.');
    this.over = document.createElement('canvas');
    this.over.className = 'dims';
    this.over.setAttribute('aria-hidden', 'true');
    el.appendChild(canvas); el.appendChild(this.over);
    // The size is set here too. If the stylesheet did not arrive, a canvas in the flow of the page would push its own box
    // higher with every redraw, without end.
    [canvas, this.over].forEach(function (c) { c.style.cssText = 'position:absolute;left:0;top:0;width:100%;height:100%'; });
    this.over.style.pointerEvents = 'none';
    if (getComputedStyle(el).position === 'static') el.style.position = 'relative';
    el.style.minHeight = '260px';                 // the smallest height in the stylesheet

    this.bind();
    if (window.ResizeObserver) { this.ro = new ResizeObserver(function () { self.draw(); }); this.ro.observe(el); }
    else window.addEventListener('resize', function () { self.draw(); });
  }

  function num(el, name, fallback) {
    var v = parseFloat(el.getAttribute(name));
    return isNaN(v) ? fallback : v;
  }

  // parts: [{ pos: Float32Array of triangle corners in mm, material: 'brass' }]
  // A part with normals, one for every corner, is drawn smooth and without edges.
  // room: optional [[x, y, z], [x, y, z]], the box that has to fit into the view. Without it, that is the box around all parts.
  Viewer.prototype.setParts = function (parts, dims, room) {
    var gl = this.gl;
    this.parts.forEach(function (p) { [p.vp, p.vn, p.ve].forEach(function (b) { gl.deleteBuffer(b); }); });
    var lo = [1e9, 1e9, 1e9], hi = [-1e9, -1e9, -1e9];
    this.parts = parts.map(function (p) {
      var nor = p.normals || faceNormals(p.pos), edges = p.normals ? new Float32Array(0) : featureEdges(p.pos, nor);
      for (var i = 0; i < p.pos.length; i++) {
        var c = i % 3;
        if (p.pos[i] < lo[c]) lo[c] = p.pos[i];
        if (p.pos[i] > hi[c]) hi[c] = p.pos[i];
      }
      function buf(d) {
        var b = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, d, gl.STATIC_DRAW);
        return b;
      }
      return { vp: buf(p.pos), vn: buf(nor), ve: buf(edges), n: p.pos.length / 3, ne: edges.length / 3, color: MATERIALS[p.material] || MATERIALS.brass };
    });
    if (dims) this.dims = dims;
    if (room) { lo = room[0].slice(); hi = room[1].slice(); }
    // leave room for the dimension lines
    this.dims.forEach(function (d) {
      [d.a, d.b].forEach(function (p) {
        for (var i = 0; i < 3; i++) {
          lo[i] = Math.min(lo[i], p[i] + d.o[i]); hi[i] = Math.max(hi[i], p[i] + d.o[i]);
        }
      });
    });
    this.center = [0, 1, 2].map(function (i) { return (lo[i] + hi[i]) / 2; });
    this.radius = Math.sqrt([0, 1, 2].reduce(function (s, i) { return s + Math.pow(hi[i] - lo[i], 2); }, 0)) / 2;
    this.el.classList.add('ready');
    this.draw();
    var self = this;
    if (document.fonts) document.fonts.ready.then(function () { self.draw(); });
  };

  // New corners and normals for one part, for example for a beam that moves. The view stays as it is until draw() is called
  Viewer.prototype.replace = function (i, pos, normals) {
    var gl = this.gl, p = this.parts[i];
    [[p.vp, pos], [p.vn, normals]].forEach(function (b) { gl.bindBuffer(gl.ARRAY_BUFFER, b[0]); gl.bufferData(gl.ARRAY_BUFFER, b[1], gl.DYNAMIC_DRAW); });
    p.n = pos.length / 3;
  };

  Viewer.prototype.camera = function () {
    var y = this.yaw * Math.PI / 180, p = this.pitch * Math.PI / 180;
    var cy = Math.cos(y), sy = Math.sin(y), cp = Math.cos(p), sp = Math.sin(p);
    // rows of the rotation: turn about the vertical axis, then tilt towards the viewer
    return [[cy, 0, sy], [sp * sy, cp, -sp * cy], [-cp * sy, sp, cp * cy]];
  };

  Viewer.prototype.draw = function () {
    var w = this.el.clientWidth, h = this.el.clientHeight;
    if (!this.center || !w || !h) return;
    var dpr = Math.min(window.devicePixelRatio || 1, 2), gl = this.gl, c = this.canvas;
    if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) {
      c.width = this.over.width = Math.round(w * dpr);
      c.height = this.over.height = Math.round(h * dpr);
    }
    var R = this.camera(), C = this.center, tan = Math.tan((11 - 10 * this.flat) * Math.PI / 180);
    var r = this.radius * 1.12 / this.zoom, D = r / tan / Math.min(1, w / h), near = D - this.radius * 1.6, far = D + this.radius * 1.6;
    if (near < D * 0.05) near = D * 0.05;
    var fy = 1 / tan, fx = fy * h / w, A = (far + near) / (near - far), B = 2 * far * near / (near - far);
    var T = R.map(function (q) { return -(q[0] * C[0] + q[1] * C[1] + q[2] * C[2]); });
    var m = new Float32Array(16);
    for (var i = 0; i < 3; i++) {
      m[i * 4] = fx * R[0][i]; m[i * 4 + 1] = fy * R[1][i];
      m[i * 4 + 2] = A * R[2][i]; m[i * 4 + 3] = -R[2][i];
    }
    m[12] = fx * T[0]; m[13] = fy * T[1]; m[14] = A * (T[2] - D) + B; m[15] = -(T[2] - D);

    gl.viewport(0, 0, c.width, c.height);
    gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST); gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.useProgram(this.prog);
    gl.uniformMatrix4fv(this.loc.mvp, false, m);
    gl.uniformMatrix3fv(this.loc.rot, false, new Float32Array([R[0][0], R[1][0], R[2][0], R[0][1], R[1][1], R[2][1], R[0][2], R[1][2], R[2][2]]));
    gl.enable(gl.POLYGON_OFFSET_FILL); gl.polygonOffset(1, 1);
    gl.enableVertexAttribArray(0);
    var self = this;
    this.parts.forEach(function (p) {
      if (!p.n) return;
      gl.enableVertexAttribArray(1);
      gl.uniform1f(self.loc.line, 0); gl.uniform4f(self.loc.col, p.color[0], p.color[1], p.color[2], 1);
      gl.bindBuffer(gl.ARRAY_BUFFER, p.vp); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
      gl.bindBuffer(gl.ARRAY_BUFFER, p.vn); gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 0, 0);
      gl.drawArrays(gl.TRIANGLES, 0, p.n);
      gl.disableVertexAttribArray(1);
      if (!p.ne) return;
      gl.uniform1f(self.loc.line, 1); gl.uniform4f(self.loc.col, 0.10, 0.09, 0.12, 0.7);
      gl.bindBuffer(gl.ARRAY_BUFFER, p.ve); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
      gl.drawArrays(gl.LINES, 0, p.ne);
    });

    this.drawDims(function (q) {
      var x = m[0] * q[0] + m[4] * q[1] + m[8] * q[2] + m[12];
      var y = m[1] * q[0] + m[5] * q[1] + m[9] * q[2] + m[13];
      var k = m[3] * q[0] + m[7] * q[1] + m[11] * q[2] + m[15];
      return [(x / k + 1) / 2 * w, (1 - y / k) / 2 * h];
    }, w, h, dpr);
  };

  Viewer.prototype.drawDims = function (project, w, h, dpr) {
    var g = this.over.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
    if (!this.showDims || !this.dims.length) return;
    var style = getComputedStyle(this.el), ink = style.color, halo = style.getPropertyValue('--halo') || '#1a3a90';
    var size = w < 420 ? 13 : 15;
    g.font = '600 ' + size + 'px "Barlow Semi Condensed", sans-serif';
    g.textAlign = 'center'; g.textBaseline = 'middle'; g.lineJoin = 'round';
    function add(p, o, k) { return [p[0] + o[0] * k, p[1] + o[1] * k, p[2] + o[2] * k]; }
    function line(a, b) { g.beginPath(); g.moveTo(a[0], a[1]); g.lineTo(b[0], b[1]); g.stroke(); }
    this.dims.forEach(function (d) {
      var a = project(add(d.a, d.o, 1)), b = project(add(d.b, d.o, 1));
      var dx = b[0] - a[0], dy = b[1] - a[1], len = Math.sqrt(dx * dx + dy * dy);
      if (len < 26) return;                       // seen end-on: nothing useful to show
      dx /= len; dy /= len;
      g.strokeStyle = ink; g.fillStyle = ink; g.lineWidth = 1.2; g.globalAlpha = 0.75;
      line(project(add(d.a, d.o, 0.12)), project(add(d.a, d.o, 1.12)));
      line(project(add(d.b, d.o, 0.12)), project(add(d.b, d.o, 1.12)));
      line(a, b);
      g.globalAlpha = 1;
      [[a, 1], [b, -1]].forEach(function (e) {
        var x = e[0][0], y = e[0][1], s = e[1] * 9;
        g.beginPath(); g.moveTo(x, y);
        g.lineTo(x + dx * s - dy * 2.6, y + dy * s + dx * 2.6);
        g.lineTo(x + dx * s + dy * 2.6, y + dy * s - dx * 2.6);
        g.closePath(); g.fill();
      });
      var mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2;
      g.strokeStyle = halo; g.lineWidth = 7; g.strokeText(d.t, mx, my); g.fillText(d.t, mx, my);
    });
  };

  // ---------- turning ----------

  Viewer.prototype.bind = function () {
    var self = this, last = null, still = false, c = this.canvas;
    c.addEventListener('pointerdown', function (e) {
      last = [e.clientX, e.clientY]; still = true; self.stop();
      try { c.setPointerCapture(e.pointerId); } catch (err) { /* pointer already gone */ }
    });
    c.addEventListener('pointermove', function (e) {
      if (!last || (still && Math.abs(e.clientX - last[0]) + Math.abs(e.clientY - last[1]) < 4)) return;
      still = false;
      self.yaw += (e.clientX - last[0]) * 0.5;
      if (e.pointerType === 'mouse') self.pitch = clamp(self.pitch + (e.clientY - last[1]) * 0.4);
      last = [e.clientX, e.clientY];
      self.flat *= 0.8;
      self.mark(null); self.draw();
    });
    c.addEventListener('pointerup', function () { if (last && still && self.tap) self.tap(); last = null; });
    c.addEventListener('pointercancel', function () { last = null; });
    c.addEventListener('keydown', function (e) {
      if ((e.key === ' ' || e.key === 'Enter') && self.tap) { e.preventDefault(); self.tap(); return; }
      var k = { ArrowLeft: [-8, 0], ArrowRight: [8, 0], ArrowUp: [0, 8], ArrowDown: [0, -8] }[e.key];
      if (!k) return;
      e.preventDefault(); self.stop();
      self.flat = 0; self.yaw += k[0]; self.pitch = clamp(self.pitch + k[1]);
      self.mark(null); self.draw();
    });
    var bar = this.bar = document.querySelector('[data-controls="' + this.el.id + '"]');
    if (!bar || !this.el.id) { this.bar = null; return; }
    bar.hidden = false;
    bar.addEventListener('click', function (e) {
      var b = e.target.closest('button');
      if (!b) return;
      if (b.hasAttribute('data-view')) {
        var v = b.getAttribute('data-view');
        self.mark(v); self.turnTo(VIEWS[v] || self.home, VIEWS[v] ? 1 : 0, 400);
      } else {
        self.showDims = !self.showDims;
        b.setAttribute('aria-pressed', self.showDims); self.draw();
      }
    });
  };

  function clamp(v) { return Math.max(-90, Math.min(90, v)); }

  Viewer.prototype.mark = function (view) {
    if (this.bar) this.bar.querySelectorAll('[data-view]').forEach(function (b) {
      b.setAttribute('aria-pressed', b.getAttribute('data-view') === view);
    });
  };

  Viewer.prototype.stop = function () { cancelAnimationFrame(this.raf); };

  Viewer.prototype.turnTo = function (to, flat, ms) {
    var self = this, y0 = this.yaw, p0 = this.pitch, f0 = this.flat, t0 = null;
    var dy = ((to[0] - y0) % 360 + 540) % 360 - 180, dp = to[1] - p0;
    this.stop();
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) ms = 0;
    if (!ms) { this.yaw = to[0]; this.pitch = to[1]; this.flat = flat; this.draw(); return; }
    this.raf = requestAnimationFrame(function step(t) {
      if (t0 === null) t0 = t;
      var k = Math.min((t - t0) / ms, 1), e = 1 - Math.pow(1 - k, 3);
      self.yaw = y0 + dy * e; self.pitch = p0 + dp * e; self.flat = f0 + (flat - f0) * e; self.draw();
      if (k < 1) self.raf = requestAnimationFrame(step);
    });
  };

  // ---------- start ----------

  function create(el) {
    try { return new Viewer(el); } catch (e) { return null; }   // the picture stays in place
  }

  document.querySelectorAll('.viewer[data-parts]').forEach(function (el) {
    var list = el.getAttribute('data-parts').split(',').map(function (s) { return s.trim().split(/\s+/); });
    Promise.all(list.map(function (p) {
      return fetch(p[0]).then(function (r) {
        if (!r.ok) throw new Error(r.status);
        return r.arrayBuffer();
      }).then(function (b) { return { pos: parseSTL(b), material: p[1] }; });
    })).then(function (parts) {
      var v = create(el);
      if (!v) return;
      el.viewer = v;
      v.setParts(parts);
    }).catch(function () { /* the picture stays in place */ });
  });

  window.AntennaViewer = { create: create };
})();
