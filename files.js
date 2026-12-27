// Lists the files in a repository folder, with a link to each one and a button that downloads them all as a ZIP.
//
// Usage on a page (you can have several lists on one page):
//   <div class="filebox" data-root="designs/sgh/" data-zip="standard-gain-horn"></div>
//   <script src="files.js"></script>
// Add data-short to show only the ZIP button, with the single files folded away below it.
//
// The list is read from GitHub, so files you upload show up by themselves.
// If GitHub cannot be reached, the list already written inside the <div> stays in place.
(function () {
  'use strict';
  var boxes = Array.prototype.slice.call(document.querySelectorAll('[data-root]'));
  if (!boxes.length) return;

  var REPO = 'simulationmaster-git/simulationmaster-git.github.io';
  var BRANCH = 'main';
  var API = 'https://api.github.com/repos/' + REPO + '/git/trees/' + BRANCH + '?recursive=1';

  // Description shown under each file name, by file extension. Files are listed in this order.
  var TYPES = {
    stp: 'STEP 3D model', step: 'STEP 3D model', stl: '3D mesh', dxf: 'Drawing (DXF)',
    pdf: 'Drawing (PDF)',
    gbr: 'Board layer (Gerber)', drl: 'Drill file (Excellon)',
    cst: 'CST Studio Suite project', bas: 'CST macro', ffs: 'CST far-field source', nec: 'NEC-2 model',
    sldasm: 'SolidWorks assembly', sldprt: 'SolidWorks part', slddrw: 'SolidWorks drawing',
    s1p: 'Touchstone S-parameters', s2p: 'Touchstone S-parameters', csv: 'Data (CSV)',
    py: 'Python code',
    m: 'MATLAB code', mlx: 'MATLAB live script', mlapp: 'MATLAB app', fig: 'MATLAB window layout', mat: 'MATLAB data',
    md: 'Notes', txt: 'Text file',
    jpg: 'Image', jpeg: 'Image', png: 'Image', zip: 'ZIP archive'
  };
  var ORDER = Object.keys(TYPES);

  // Better descriptions for particular files.
  var NAMES = {
    '2985-6035_Rev-.cst': 'CST model of the SMA connector',
    'requirements.txt': 'Python packages to install',
    'LICENSE': 'Licence',
    'antenna_design_tool_manual.pdf': 'User manual',
    'data.txt': 'Example input data',
    'data2.txt': 'Example input data'
  };

  function extension(name) {
    var m = /\.([^.]+)$/.exec(name);
    return m ? m[1].toLowerCase() : '';
  }
  function describe(name) { return NAMES[name] || TYPES[extension(name)] || ''; }
  function rank(name) {
    var i = ORDER.indexOf(extension(name));
    return i < 0 ? ORDER.length : i;
  }
  function formatSize(n) {
    if (n < 1024) return n + ' B';
    if (n < 1048576) return Math.round(n / 1024) + ' KB';
    return (n / 1048576).toFixed(1) + ' MB';
  }
  function rootOf(box) { return box.getAttribute('data-root').replace(/\/?$/, '/'); }

  // Folder names are compared ignoring capitals, spaces, hyphens and underscores,
  // so "Slotted Waveguide Antenna" and "slotted-waveguide-antenna" both match.
  function norm(s) { return s.toLowerCase().replace(/[\s_-]+/g, ''); }

  function filesIn(root, tree) {
    var want = root.split('/').filter(Boolean).map(norm), out = [];
    tree.forEach(function (t) {
      if (t.type !== 'blob' || /\.gitkeep$/.test(t.path)) return;
      var segs = t.path.split('/');
      if (segs.length <= want.length) return;
      for (var i = 0; i < want.length; i++) if (norm(segs[i]) !== want[i]) return;
      out.push({ rel: segs.slice(want.length), path: t.path, size: t.size });
    });
    return out;
  }

  // The list that is already written in the page
  function filesFromPage(box) {
    var depth = rootOf(box).split('/').filter(Boolean).length;
    return Array.prototype.map.call(box.querySelectorAll('a[data-size]'), function (a) {
      var path = decodeURIComponent(a.getAttribute('href'));
      return { rel: path.split('/').slice(depth), path: path, size: Number(a.getAttribute('data-size')) };
    });
  }

  function add(tag, parent, text) {
    var e = document.createElement(tag);
    if (text) e.textContent = text;
    parent.appendChild(e);
    return e;
  }
  function urlOf(path) { return path.split('/').map(encodeURIComponent).join('/'); }

  function render(box, files) {
    if (!files.length) return;
    // Files directly in the folder have no heading. Files in subfolders are grouped by subfolder.
    var groups = {};
    files.forEach(function (f) {
      var g = f.rel.length > 1 ? f.rel[0] : '';
      (groups[g] = groups[g] || []).push(f);
    });
    box.textContent = '';
    var list = box, short = box.hasAttribute('data-short') && files.length > 1;
    if (short) {
      zipButton(box, files);
      list = add('details', box);
      add('summary', list, 'Show the ' + files.length + ' files');
    }
    Object.keys(groups).sort().forEach(function (g) {
      if (g) add('h3', list, 'Folder ' + g);
      var ul = add('ul', list);
      ul.className = 'files';
      groups[g].sort(function (a, b) {
        return rank(a.path) - rank(b.path) || a.path.localeCompare(b.path);
      }).forEach(function (f) {
        var name = g ? f.rel.slice(1).join('/') : f.rel[0];
        var li = add('li', ul), left = add('div', li), a = add('a', left, name);
        a.href = urlOf(f.path);
        a.setAttribute('download', '');
        if (describe(name)) add('small', left, describe(name));
        add('span', li, formatSize(f.size));
      });
    });
    if (files.length > 1 && !short) zipButton(box, files);
  }

  // ---------- "Download all" ----------

  function zipButton(box, files) {
    var total = files.reduce(function (s, f) { return s + f.size; }, 0);
    var name = box.getAttribute('data-zip') || 'files';
    var label = 'Download all ' + files.length + ' files (ZIP, ' + formatSize(total) + ')';
    var row = add('div', box), b = add('button', row, label), out = add('output', row);
    row.className = 'zip'; b.className = 'button'; b.type = 'button';
    b.addEventListener('click', function () {
      b.disabled = true; b.textContent = 'Preparing the ZIP…'; out.textContent = '';
      Promise.all(files.map(function (f) {
        return fetch(urlOf(f.path)).then(function (r) {
          if (!r.ok) throw new Error(f.path);
          return r.arrayBuffer();
        }).then(function (d) { return { name: name + '/' + f.rel.join('/'), data: new Uint8Array(d) }; });
      })).then(function (list) {
        var a = document.createElement('a'), url = URL.createObjectURL(zip(list));
        a.href = url; a.download = name + '.zip';
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
        out.textContent = 'Downloaded ' + name + '.zip';
      }).catch(function () {
        out.textContent = 'The ZIP could not be made. Check your connection, or download the files one by one.';
      }).then(function () { b.disabled = false; b.textContent = label; });
    });
  }

  var CRC = [];
  for (var n = 0; n < 256; n++) {
    var c = n;
    for (var k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1;
    CRC[n] = c >>> 0;
  }
  function crc32(d) {
    var x = 0xFFFFFFFF;
    for (var i = 0; i < d.length; i++) x = CRC[(x ^ d[i]) & 255] ^ (x >>> 8);
    return (x ^ 0xFFFFFFFF) >>> 0;
  }

  // Writes an uncompressed ZIP file
  function zip(list) {
    var now = new Date(), parts = [], dir = [], offset = 0, enc = new TextEncoder();
    var time = now.getHours() << 11 | now.getMinutes() << 5 | now.getSeconds() >> 1;
    var date = (now.getFullYear() - 1980) << 9 | (now.getMonth() + 1) << 5 | now.getDate();
    function header(size, fields) {
      var v = new DataView(new ArrayBuffer(size)), p = 0;
      fields.forEach(function (f) {
        if (f[0] === 4) v.setUint32(p, f[1], true); else v.setUint16(p, f[1], true);
        p += f[0];
      });
      return new Uint8Array(v.buffer);
    }
    list.forEach(function (f) {
      var nm = enc.encode(f.name), crc = crc32(f.data), len = f.data.length;
      var common = [[2, 20], [2, 0x0800], [2, 0], [2, time], [2, date], [4, crc], [4, len], [4, len], [2, nm.length], [2, 0]];
      parts.push(header(30, [[4, 0x04034b50]].concat(common)), nm, f.data);
      dir.push(header(46, [[4, 0x02014b50], [2, 20]].concat(common, [[2, 0], [2, 0], [2, 0], [4, 0], [4, offset]])), nm);
      offset += 30 + nm.length + len;
    });
    var dirSize = dir.reduce(function (s, d) { return s + d.length; }, 0);
    var end = header(22, [[4, 0x06054b50], [2, 0], [2, 0], [2, list.length], [2, list.length], [4, dirSize], [4, offset], [2, 0]]);
    return new Blob(parts.concat(dir, [end]), { type: 'application/zip' });
  }

  // ---------- start ----------

  boxes.forEach(function (box) { render(box, filesFromPage(box)); });

  function fromGitHub() {
    // GitHub allows 60 anonymous requests an hour, so the answer is kept for ten minutes.
    try {
      var saved = JSON.parse(sessionStorage.getItem('files') || 'null');
      if (saved && Date.now() - saved.at < 600000) return Promise.resolve(saved.tree);
    } catch (e) { /* storage is off */ }
    return fetch(API).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.json();
    }).then(function (d) {
      try { sessionStorage.setItem('files', JSON.stringify({ at: Date.now(), tree: d.tree })); } catch (e) { /* storage is off */ }
      return d.tree;
    });
  }
  fromGitHub().then(function (tree) {
    boxes.forEach(function (box) { render(box, filesIn(rootOf(box), tree)); });
  }).catch(function () { /* the list in the page stays */ });
})();
