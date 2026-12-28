// The spectrum and waterfall display.
(function () {
  'use strict';
  const SDR = window.SDR = window.SDR || {};

  // Waterfall colours, from the blue of chamber absorber to polished brass.
  const STOPS = [[0, 8, 16, 46], [0.25, 28, 61, 146], [0.5, 84, 128, 226], [0.75, 236, 198, 110], [1, 255, 250, 232]];
  const PALETTE = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    const v = i / 255; let k = 0;
    while (k < STOPS.length - 2 && v > STOPS[k + 1][0]) k++;
    const a = STOPS[k], b = STOPS[k + 1], t = (v - a[0]) / (b[0] - a[0]), m = (j) => Math.round(a[j] + (b[j] - a[j]) * t);
    PALETTE[i] = 255 << 24 | m(3) << 16 | m(2) << 8 | m(1);
  }
  const INK = '#d3def8', SOFT = '#9fb0de', GRID = 'rgba(159,176,222,0.2)', TRACE = '#ecc66e', HOLD = '#8fb0ff';

  const nice = (span, count) => { const r = span / count, p = 10 ** Math.floor(Math.log10(r)), m = r / p; return (m < 1.5 ? 1 : m < 3.5 ? 2 : m < 7.5 ? 5 : 10) * p; };
  SDR.freqDigits = (step) => Math.max(0, Math.min(6, 6 - Math.floor(Math.log10(step) + 1e-9)));

  SDR.Scope = class {
    // opts: waterfall, height, onPick(hz), label, tuned() -> { hz, width } drawn as a shaded band
    constructor(mount, opts) {
      this.o = opts || {};
      this.lo = -90; this.hi = -10; this.auto = true;
      this.from = 0; this.to = 1; this.data = null; this.peaks = null; this.holding = false; this.marks = [];
      this.root = mount; mount.classList.add('scope');
      this.line = SDR.el('canvas', { class: 'line', role: 'img' });
      this.line.setAttribute('aria-label', this.o.label || 'Signal level across the band');
      this.fall = this.o.waterfall === false ? null : SDR.el('canvas', { class: 'fall' });
      if (this.fall) this.fall.setAttribute('aria-hidden', 'true');
      this.tip = SDR.el('div', { class: 'scope-tip', hidden: true });
      mount.append(this.line, ...(this.fall ? [this.fall] : []), this.tip);
      this.left = 44; this.bottom = 24;
      new ResizeObserver(() => this.resize()).observe(mount);
      this.resize();
      for (const c of [this.line, this.fall].filter(Boolean)) {
        c.addEventListener('pointermove', (e) => this.hover(e));
        c.addEventListener('pointerleave', () => { this.tip.hidden = true; this.cursor = null; this.render(); });
        c.addEventListener('click', (e) => { const f = this.freqAt(e); if (f !== null && this.o.onPick) this.o.onPick(f); });
        if (this.o.onPick) c.style.cursor = 'crosshair';
      }
    }
    resize() {
      const w = this.root.clientWidth, r = Math.min(2, window.devicePixelRatio || 1), h = this.line.clientHeight;
      if (!w || !h) return;
      this.w = w; this.h = h; this.r = r;
      this.line.width = Math.round(w * r); this.line.height = Math.round(h * r);
      // The number of pixels in a canvas must not change its size on the page. Without the stylesheet it does, and the page
      // would grow with every redraw, without end
      if (this.line.clientHeight !== h) Object.assign(this.line.style, { display: 'block', width: '100%', height: h + 'px' });
      if (this.fall) {
        const old = this.fall.width > 1 ? this.fall : null, keep = old ? Object.assign(document.createElement('canvas'), { width: old.width, height: old.height }) : null;
        if (keep) keep.getContext('2d').drawImage(old, 0, 0);
        const tall = this.fall.clientHeight, fw = Math.round((w - this.left) * r), fh = Math.round(tall * r);
        if (fw < 1 || fh < 1) return;
        if (fw !== this.fall.width || fh !== this.fall.height) {
          this.fall.width = fw; this.fall.height = fh;
          if (this.fall.clientHeight !== tall) Object.assign(this.fall.style, { display: 'block', width: 'calc(100% - ' + this.left + 'px)', marginLeft: this.left + 'px', height: tall + 'px' });
          const c = this.fall.getContext('2d');
          c.fillStyle = '#08102e'; c.fillRect(0, 0, fw, fh);
          if (keep) c.drawImage(keep, 0, 0, keep.width, keep.height, 0, 0, fw, keep.height);
        }
      }
      this.render();
    }
    freqAt(e) {
      const b = this.root.getBoundingClientRect(), x = e.clientX - b.left - this.left;
      return x < 0 ? null : this.from + (this.to - this.from) * Math.min(1, x / (this.w - this.left));
    }
    x(hz) { return this.left + (hz - this.from) / (this.to - this.from) * (this.w - this.left); }
    y(db) { return (this.hi - db) / (this.hi - this.lo) * (this.h - this.bottom); }
    // Strongest reading in every pixel column, so a narrow signal is never skipped.
    columns(db, f0, step, n) {
      const out = new Float32Array(n), per = (this.to - this.from) / n;
      for (let c = 0; c < n; c++) {
        const a = (this.from + c * per - f0) / step, b = a + per / step;
        const i0 = Math.max(0, Math.floor(a + 0.5)), i1 = Math.min(db.length, Math.max(i0 + 1, Math.floor(b + 0.5)));
        let m = -Infinity;
        for (let i = i0; i < i1; i++) if (db[i] > m) m = db[i];
        out[c] = m === -Infinity ? NaN : m;
      }
      return out;
    }
    // db: levels, f0: frequency of the first one, step: spacing. from/to: the part to show. noRow: leave the waterfall alone.
    draw(db, f0, step, from, to, noRow) {
      if (!this.w) this.resize();
      if (!this.w) return;
      if (from !== this.from || to !== this.to || !this.data || this.data.length !== db.length) this.peaks = null;
      this.from = from; this.to = to; this.data = db; this.f0 = f0; this.step = step;
      if (this.holding) {
        if (!this.peaks) this.peaks = db.slice();
        else for (let i = 0; i < db.length; i++) if (db[i] > this.peaks[i]) this.peaks[i] = db[i];
      } else this.peaks = null;
      if (this.auto) this.level(db);
      this.render();
      if (this.fall && !noRow) this.row();
    }
    level(db) {
      const a = Math.max(0, Math.floor((this.from - this.f0) / this.step)), b = Math.min(db.length, Math.ceil((this.to - this.f0) / this.step));
      const s = Float32Array.from(db.subarray(a, b)).filter((v) => v > -139).sort();
      if (s.length < 8) return;
      const floor = s[Math.floor(s.length * 0.3)], top = s[s.length - 1];
      const lo = Math.floor((floor - 8) / 5) * 5, hi = Math.max(lo + 40, Math.ceil((top + 6) / 5) * 5);
      const k = this.settled ? 0.08 : 1;
      this.floor = floor;
      if (hi > this.hi) this.hi = hi; else this.hi += (hi - this.hi) * k;
      this.lo += (lo - this.lo) * k;
      this.settled = true;
    }
    row() {
      const c = this.fall.getContext('2d'), w = this.fall.width, h = this.fall.height;
      if (w < 2 || h < 2) return;
      const step = Math.max(1, Math.round(this.r));
      c.drawImage(this.fall, 0, 0, w, h - step, 0, step, w, h - step);
      const v = this.columns(this.data, this.f0, this.step, w), img = c.createImageData(w, step), px = new Uint32Array(img.data.buffer);
      const lo = this.lo + 5, k = 255 / Math.max(10, this.hi - lo);
      for (let i = 0; i < w; i++) {
        const q = Number.isNaN(v[i]) ? 0 : Math.max(0, Math.min(255, (v[i] - lo) * k)) | 0;
        for (let s = 0; s < step; s++) px[i + s * w] = PALETTE[q];
      }
      c.putImageData(img, 0, 0);
    }
    clear() { this.data = null; this.peaks = null; this.settled = false; if (this.fall) { const c = this.fall.getContext('2d'); c.fillStyle = '#08102e'; c.fillRect(0, 0, this.fall.width, this.fall.height); } this.render(); }
    render() {
      const c = this.line.getContext('2d'), { w, h, r, left } = this;
      if (!w) return;
      const base = h - this.bottom;
      c.setTransform(r, 0, 0, r, 0, 0);
      c.fillStyle = '#0b1538'; c.fillRect(0, 0, w, h);
      c.font = '400 13px Barlow, system-ui, sans-serif'; c.textBaseline = 'middle';
      if (!this.data) { c.fillStyle = SOFT; c.textAlign = 'center'; c.fillText(this.o.empty || 'Connect a receiver or try the demo', w / 2, h / 2); return; }
      const dbStep = nice(this.hi - this.lo, Math.max(2, base / 44));
      c.lineWidth = 1; c.textAlign = 'right';
      for (let d = Math.ceil(this.lo / dbStep) * dbStep; d < this.hi; d += dbStep) {
        const y = Math.round(this.y(d)) + 0.5;
        if (y > base - 6 || y < 8) continue;
        c.strokeStyle = GRID; c.beginPath(); c.moveTo(left, y); c.lineTo(w, y); c.stroke();
        c.fillStyle = SOFT; c.fillText(String(Math.round(d)).replace('-', '\u2212'), left - 7, y);
      }
      const span = this.to - this.from, fs = nice(span, Math.max(2, (w - left) / 95)), dg = SDR.freqDigits(fs);
      c.textAlign = 'center';
      for (let f = Math.ceil(this.from / fs) * fs; f <= this.to; f += fs) {
        const x = Math.round(this.x(f)) + 0.5;
        c.strokeStyle = GRID; c.beginPath(); c.moveTo(x, 0); c.lineTo(x, base); c.stroke();
        if (x > left + 24 && x < w - 24) { c.fillStyle = SOFT; c.fillText(SDR.mhz(f, dg), x, h - this.bottom / 2 + 1); }
      }
      const t = this.o.tuned && this.o.tuned();
      if (t) {
        const a = this.x(t.hz + (t.low === undefined ? -t.width / 2 : t.low)), b = this.x(t.hz + (t.high === undefined ? t.width / 2 : t.high));
        c.fillStyle = 'rgba(143,176,255,0.22)'; c.fillRect(Math.max(left, a), 0, Math.min(w, b) - Math.max(left, a), base);
        const x = this.x(t.hz);
        if (x >= left && x <= w) { c.fillStyle = HOLD; c.fillRect(x - 0.75, 0, 1.5, base); }
      }
      c.save(); c.beginPath(); c.rect(left, 0, w - left, base); c.clip();
      const cols = Math.round((w - left) * Math.min(r, 1.5));
      const path = (data) => {
        const v = this.columns(data, this.f0, this.step, cols); let on = false;
        c.beginPath();
        for (let i = 0; i < cols; i++) { if (Number.isNaN(v[i])) { on = false; continue; } const x = left + (i + 0.5) * (w - left) / cols, y = this.y(v[i]); on ? c.lineTo(x, y) : c.moveTo(x, y); on = true; }
      };
      if (this.peaks) { path(this.peaks); c.strokeStyle = HOLD; c.lineWidth = 1; c.stroke(); }
      path(this.data); c.strokeStyle = TRACE; c.lineWidth = 1.4; c.lineJoin = 'round'; c.stroke();
      this.marks.forEach((m, i) => {
        const x = this.x(m), y = this.y(this.at(m));
        c.strokeStyle = INK; c.setLineDash([4, 4]); c.lineWidth = 1; c.beginPath(); c.moveTo(x, 0); c.lineTo(x, base); c.stroke(); c.setLineDash([]);
        c.fillStyle = INK; c.beginPath(); c.arc(x, y, 4, 0, 7); c.fill();
        c.textAlign = x > w - 40 ? 'right' : 'left'; c.font = '600 14px Barlow, system-ui, sans-serif'; c.fillText('AB'[i], x + (x > w - 40 ? -8 : 8), 12);
      });
      if (this.cursor) { c.strokeStyle = 'rgba(211,222,248,0.55)'; c.lineWidth = 1; const x = this.x(this.cursor); c.beginPath(); c.moveTo(x, 0); c.lineTo(x, base); c.stroke(); }
      c.restore();
    }
    // Level at a frequency: the strongest reading within a couple of pixels.
    at(hz) {
      if (!this.data) return NaN;
      const i = Math.round((hz - this.f0) / this.step), k = Math.max(0, Math.round((this.to - this.from) / this.w / this.step));
      let m = -Infinity;
      for (let j = Math.max(0, i - k); j <= Math.min(this.data.length - 1, i + k); j++) if (this.data[j] > m) m = this.data[j];
      return m;
    }
    hover(e) {
      if (!this.data || e.pointerType === 'touch') return;
      const f = this.freqAt(e);
      if (f === null) { this.tip.hidden = true; this.cursor = null; return; }
      this.cursor = f;
      const dg = SDR.freqDigits((this.to - this.from) / this.w), x = this.x(f), db = this.at(f);
      this.tip.textContent = `${SDR.mhz(f, dg)} MHz, ${Number.isFinite(db) ? db.toFixed(1).replace('-', '\u2212') : '?'} dB`;
      this.tip.hidden = false;
      const tw = this.tip.offsetWidth;
      this.tip.style.left = Math.max(this.left, Math.min(this.w - tw - 4, x + 10 + tw > this.w ? x - tw - 10 : x + 10)) + 'px';
      this.render();
    }
    // Peaks that stand out from the noise, strongest first.
    strongest(count, gapHz) {
      const d = this.data; if (!d) return [];
      const a = Math.max(1, Math.floor((this.from - this.f0) / this.step)), b = Math.min(d.length - 1, Math.ceil((this.to - this.f0) / this.step));
      const s = Float32Array.from(d.subarray(a, b)).sort(), floor = s[Math.floor(s.length * 0.4)], gap = Math.max(2, Math.round(gapHz / this.step));
      const all = [];
      for (let i = a; i < b; i++) if (d[i] > floor + 9 && d[i] >= d[i - 1] && d[i] > d[i + 1]) all.push(i);
      all.sort((x, y) => d[y] - d[x]);
      const out = [];
      for (const i of all) { if (out.length >= count) break; if (out.every((o) => Math.abs(o.i - i) > gap)) out.push({ i, hz: this.f0 + i * this.step, db: d[i], above: d[i] - floor }); }
      return out;
    }
  };
  SDR.palette = PALETTE;
})();
