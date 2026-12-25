// Aircraft decoder: finds Mode S and ADS-B messages in a 1090 MHz signal sampled at 2 MHz.
// Message formats follow ICAO Annex 10 and RTCA DO-260.
(function (root) {
  'use strict';
  const SDR = root.SDR = root.SDR || {};

  // ---------- Checksum ----------

  const CRC = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let c = i << 16;
    for (let b = 0; b < 8; b++) c = c & 0x800000 ? (c << 1) ^ 0xfff409 : c << 1;
    CRC[i] = c & 0xffffff;
  }
  // Zero for an intact message. Replies to radar carry the aircraft address in here instead.
  function remainder(msg, bytes) {
    let c = 0;
    for (let i = 0; i < bytes - 3; i++) c = ((c << 8) ^ CRC[((c >> 16) ^ msg[i]) & 0xff]) & 0xffffff;
    return c ^ (msg[bytes - 3] << 16 | msg[bytes - 2] << 8 | msg[bytes - 1]);
  }
  // Remainder caused by each single wrong bit of a long message, to repair one-bit errors.
  const ONE_BIT = new Map();
  for (let bit = 5; bit < 112; bit++) {
    const m = new Uint8Array(14);
    m[bit >> 3] = 0x80 >> (bit & 7);
    ONE_BIT.set(remainder(m, 14), bit);
  }
  SDR.modesCrc = remainder;

  // ---------- Finding messages in the signal ----------

  const PREAMBLE = 16;                 // 8 microseconds
  const LONG = PREAMBLE + 112 * 2 + 2; // samples needed for the longest message
  const VALID_DF = new Set([0, 4, 5, 11, 16, 17, 18, 20, 21]);

  SDR.ModeSDemod = class {
    constructor(onMessage) {
      this.onMessage = onMessage;
      this.tail = new Float32Array(0);
      this.clock = 0;                  // samples seen so far
      this.known = new Map();          // address -> time last confirmed
      this.stats = { tried: 0, good: 0, fixed: 0 };
      this.msg = new Uint8Array(14);
      this.from = new Uint8Array(224); // best previous bit for each bit and each of its two values
    }
    process(iq) {
      const n = iq.length >> 1, old = this.tail.length;
      const m = new Float32Array(old + n);
      m.set(this.tail);
      for (let i = 0, j = old; i < n; i++, j++) m[j] = Math.sqrt(iq[2 * i] * iq[2 * i] + iq[2 * i + 1] * iq[2 * i + 1]);
      const end = m.length - LONG - 1;
      let j = 0;
      for (; j < end; j++) {
        // The preamble has pulses at 0, 1, 3.5 and 4.5 microseconds and silence in between.
        // A pulse rarely starts exactly on a sample, so it is shared between two of them.
        const early = m[j] + m[j + 2] + m[j + 7] + m[j + 9];
        const late = m[j + 1] + m[j + 3] + m[j + 8] + m[j + 10];
        const quiet = (m[j + 4] + m[j + 5] + m[j + 6] + m[j + 11] + m[j + 12] + m[j + 13] + m[j + 14] + m[j + 15]) / 8;
        const level = (early + late) / 4 - quiet;
        if (level < 1.6 * quiet || early < 0.7 * late) continue;
        const least = 0.45 * level + quiet;
        if (m[j] + m[j + 1] < least || m[j + 2] + m[j + 3] < least || m[j + 7] + m[j + 8] < least || m[j + 9] + m[j + 10] < least) continue;
        this.stats.tried++;
        // How far between two samples the pulses start: 0 on the sample, 0.5 halfway.
        const share = Math.max(0, Math.min(0.6, (late / 4 - quiet) / Math.max(1e-9, level - quiet)));
        let used = this.slice(m, j, level, quiet, share);
        if (used < 0) used = this.slice(m, j, level, quiet, Math.min(0.6, share + 0.2));      // try a slightly different timing
        if (used < 0) used = this.slice(m, j, level, quiet, Math.max(0, share - 0.2));
        if (used > 0) j += used - 1;
      }
      this.tail = m.slice(j);
      this.clock += j;
    }
    // Reads the message whose preamble starts at sample j. Returns its length in samples, 0 if this is no message, or
    // -1 if it looks like one but the checksum is wrong. Every bit is a pulse in the first or the second half of
    // a microsecond. The part of a pulse that spills over depends on the bit before, so the most likely run of
    // bits is found as a whole instead of one bit at a time.
    slice(m, j, level, quiet, share) {
      const { msg, from } = this, at = j + PREAMBLE, f = share, g = 1 - f;
      const e = (x) => Math.sqrt(level * level * x * x + quiet * quiet);
      const a10 = e(f), a11 = e(0), b10 = e(g + f), b11 = e(g);          // first half: this bit 0 or 1, bit before 0 or 1
      const a2 = e(g), b2 = e(f);                                       // second half: this bit 0 or 1
      let c0 = 1e9, c1 = 0, bytes = 14, df = 0;
      const back = (k, last) => { for (let b = last; k >= 0; k--) { if (b) msg[k >> 3] |= 0x80 >> (k & 7); b = from[2 * k + b]; } };
      for (let k = 0; k < bytes * 8; k++) {
        const s = m[at + 2 * k], t = m[at + 2 * k + 1];
        const z0 = c0 + (s - a10) * (s - a10), z1 = c1 + (s - a11) * (s - a11);
        const o0 = c0 + (s - b10) * (s - b10), o1 = c1 + (s - b11) * (s - b11);
        from[2 * k] = z1 < z0 ? 1 : 0; from[2 * k + 1] = o1 < o0 ? 1 : 0;
        c0 = Math.min(z0, z1) + (t - a2) * (t - a2);
        c1 = Math.min(o0, o1) + (t - b2) * (t - b2);
        if (k === 7) {                                                  // enough to know the kind of message
          msg[0] = 0; back(7, c1 < c0 ? 1 : 0);
          df = msg[0] >> 3;
          if (!VALID_DF.has(df)) return 0;
          bytes = df & 16 ? 14 : 7;
        }
      }
      msg.fill(0); back(bytes * 8 - 1, c1 < c0 ? 1 : 0);
      df = msg[0] >> 3;
      if (!VALID_DF.has(df) || bytes !== (df & 16 ? 14 : 7)) return 0;
      const now = (this.clock + j) / 2e6, ok = this.check(msg, bytes, df, now);
      if (!ok) return -1;
      this.stats.good++;
      this.onMessage({ df, bytes: msg.slice(0, bytes), icao: ok.icao, fixed: ok.fixed, time: now, level: 20 * Math.log10(level + 1e-9) });
      return PREAMBLE + bytes * 16;
    }
    check(msg, bytes, df, now) {
      const r = remainder(msg, bytes);
      const address = msg[1] << 16 | msg[2] << 8 | msg[3];
      const seen = (a) => { const t = this.known.get(a); return t !== undefined && now - t < 60; };
      if (df === 17 || df === 18) {
        if (r === 0) { if (df === 17 || (msg[0] & 7) < 2) this.known.set(address, now); return { icao: address, fixed: false }; }
        const bit = ONE_BIT.get(r);
        if (bit === undefined) return null;
        msg[bit >> 3] ^= 0x80 >> (bit & 7);
        const a = msg[1] << 16 | msg[2] << 8 | msg[3];
        if (!seen(a)) return null;                       // only trust a repair for an aircraft already heard
        this.stats.fixed++;
        return { icao: a, fixed: true };
      }
      if (df === 11) {
        if (r === 0) { this.known.set(address, now); return { icao: address, fixed: false }; }
        return r < 80 && seen(address) ? { icao: address, fixed: false } : null;
      }
      return seen(r) ? { icao: r, fixed: false } : null;
    }
  };

  // ---------- Reading messages ----------

  const bits = (m, from, count) => {                     // from is 1 for the first bit, as in the standards
    let v = 0;
    for (let i = from - 1; i < from - 1 + count; i++) v = v * 2 + (m[i >> 3] >> (7 - (i & 7)) & 1);
    return v;
  };
  const LETTERS = '#ABCDEFGHIJKLMNOPQRSTUVWXYZ##### ###############0123456789######';

  function altitude13(v) {                               // 13-bit altitude code from radar replies, in feet
    if (!v || v & 0x40) return null;
    if (!(v & 0x10)) return null;                        // old 100 ft coding, very rare
    return (((v & 0x1f80) >> 2) | ((v & 0x20) >> 1) | (v & 0xf)) * 25 - 1000;
  }
  function altitude12(v) {                               // 12-bit altitude code from position messages, in feet
    if (!v || !(v & 0x10)) return null;
    return (((v & 0xfe0) >> 1) | (v & 0xf)) * 25 - 1000;
  }
  function squawk(v) {
    const b = (i) => v >> (12 - i) & 1;                  // C1 A1 C2 A2 C4 A4 X B1 D1 B2 D2 B4 D4
    const A = b(1) + 2 * b(3) + 4 * b(5), B = b(7) + 2 * b(9) + 4 * b(11);
    const C = b(0) + 2 * b(2) + 4 * b(4), D = b(8) + 2 * b(10) + 4 * b(12);
    return '' + A + B + C + D;
  }

  SDR.readMessage = function (msg) {
    const m = msg.bytes, out = { icao: msg.icao, df: msg.df, type: 'Radar reply' };
    if (msg.df === 4 || msg.df === 20 || msg.df === 0 || msg.df === 16) { out.altitude = altitude13(bits(m, 20, 13)); out.type = 'Altitude reply'; }
    else if (msg.df === 5 || msg.df === 21) { out.squawk = squawk(bits(m, 20, 13)); out.type = 'Squawk reply'; }
    else if (msg.df === 11) out.type = 'All-call reply';
    else if (msg.df === 17 || (msg.df === 18 && (m[0] & 7) < 3)) {
      const tc = bits(m, 33, 5);
      out.type = 'ADS-B';
      if (tc >= 1 && tc <= 4) {
        let s = '';
        for (let i = 0; i < 8; i++) s += LETTERS[bits(m, 41 + 6 * i, 6)];
        if (!s.includes('#')) out.callsign = s.trim();
        out.category = 'DCBA'[tc - 1] + bits(m, 38, 3);
        out.type = 'Callsign';
      } else if ((tc >= 9 && tc <= 18) || (tc >= 20 && tc <= 22)) {
        const alt = bits(m, 41, 12);
        out.altitude = tc < 19 ? altitude12(alt) : (alt ? Math.round(alt * 3.28084) : null);
        out.cpr = { odd: bits(m, 54, 1), lat: bits(m, 55, 17), lon: bits(m, 72, 17) };
        out.ground = false;
        out.type = 'Position';
      } else if (tc >= 5 && tc <= 8) {
        const mov = bits(m, 38, 7);
        if (mov > 0 && mov < 125) out.speed = groundSpeed(mov);
        if (bits(m, 45, 1)) out.track = bits(m, 46, 7) * 360 / 128;
        out.cpr = { odd: bits(m, 54, 1), lat: bits(m, 55, 17), lon: bits(m, 72, 17), surface: true };
        out.ground = true;
        out.type = 'Ground position';
      } else if (tc === 19) {
        const sub = bits(m, 38, 3);
        if (sub === 1 || sub === 2) {
          const k = sub === 2 ? 4 : 1, ew = bits(m, 47, 10), ns = bits(m, 58, 10);
          if (ew && ns) {
            const vx = (ew - 1) * k * (bits(m, 46, 1) ? -1 : 1), vy = (ns - 1) * k * (bits(m, 57, 1) ? -1 : 1);
            out.speed = Math.hypot(vx, vy);
            out.track = (Math.atan2(vx, vy) * 180 / Math.PI + 360) % 360;
          }
        } else if (sub === 3 || sub === 4) {
          const v = bits(m, 58, 10);
          if (bits(m, 46, 1)) out.track = bits(m, 47, 10) * 360 / 1024;
          if (v) out.speed = (v - 1) * (sub === 4 ? 4 : 1);
        }
        const vr = bits(m, 70, 9);
        if (vr) out.climb = (vr - 1) * 64 * (bits(m, 69, 1) ? -1 : 1);
        out.type = 'Velocity';
      } else if (tc === 28 && bits(m, 38, 3) === 1) {
        out.squawk = squawk(bits(m, 44, 13));
        out.type = 'Status';
      }
    }
    return out;
  };
  function groundSpeed(v) {
    if (v === 1) return 0;
    if (v < 9) return 0.125 * (v - 1);
    if (v < 13) return 1 + 0.25 * (v - 9);
    if (v < 39) return 2 + 0.5 * (v - 13);
    if (v < 94) return 15 + (v - 39);
    if (v < 109) return 70 + 2 * (v - 94);
    if (v < 124) return 100 + 5 * (v - 109);
    return 175;
  }

  // ---------- Positions (compact position reporting) ----------

  const mod = (a, b) => ((a % b) + b) % b;
  function zones(lat) {                                  // number of longitude zones at a latitude
    lat = Math.abs(lat);
    if (lat < 1e-9) return 59;
    if (lat > 87) return 1;
    const a = 1 - Math.cos(Math.PI / 30), c = Math.cos(Math.PI / 180 * lat);
    return Math.floor(2 * Math.PI / Math.acos(1 - a / (c * c)));
  }
  // From an even and an odd message of the same aircraft.
  SDR.cprGlobal = function (even, odd, newestOdd) {
    const la0 = even.lat / 131072, la1 = odd.lat / 131072, lo0 = even.lon / 131072, lo1 = odd.lon / 131072;
    const j = Math.floor(59 * la0 - 60 * la1 + 0.5);
    let r0 = 6 * (mod(j, 60) + la0), r1 = 360 / 59 * (mod(j, 59) + la1);
    if (r0 >= 270) r0 -= 360;
    if (r1 >= 270) r1 -= 360;
    if (zones(r0) !== zones(r1)) return null;
    const lat = newestOdd ? r1 : r0, nl = zones(lat);
    if (Math.abs(lat) > 90) return null;
    const ni = Math.max(1, nl - (newestOdd ? 1 : 0));
    const k = Math.floor(lo0 * (nl - 1) - lo1 * nl + 0.5);
    let lon = 360 / ni * (mod(k, ni) + (newestOdd ? lo1 : lo0));
    if (lon >= 180) lon -= 360;
    return { lat, lon };
  };
  // From one message and a known nearby position.
  SDR.cprLocal = function (c, ref) {
    const span = c.surface ? 90 : 360, la = c.lat / 131072, lo = c.lon / 131072;
    const dLat = span / (60 - c.odd);
    const j = Math.floor(ref.lat / dLat) + Math.floor(0.5 + mod(ref.lat, dLat) / dLat - la);
    const lat = dLat * (j + la);
    const dLon = span / Math.max(1, zones(lat) - c.odd);
    const k = Math.floor(ref.lon / dLon) + Math.floor(0.5 + mod(ref.lon, dLon) / dLon - lo);
    return { lat, lon: dLon * (k + lo) };
  };

  // Distance in km and bearing in degrees between two points.
  SDR.distance = function (a, b) {
    const r = Math.PI / 180, p1 = a.lat * r, p2 = b.lat * r, dl = (b.lon - a.lon) * r;
    const h = Math.sin((p2 - p1) / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
    return {
      km: 12742 * Math.asin(Math.min(1, Math.sqrt(h))),
      bearing: (Math.atan2(Math.sin(dl) * Math.cos(p2), Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl)) / r + 360) % 360
    };
  };

  // ---------- Keeping track of each aircraft ----------

  SDR.AircraftTracker = class {
    constructor() { this.planes = new Map(); this.home = null; this.total = 0; }
    add(msg) {
      const info = SDR.readMessage(msg);
      this.total++;
      let p = this.planes.get(info.icao);
      if (!p) {
        p = { icao: info.icao, first: msg.time, messages: 0, level: msg.level, trail: [] };
        this.planes.set(info.icao, p);
      }
      p.messages++;
      p.seen = msg.time;
      p.level += (msg.level - p.level) * 0.2;
      for (const key of ['callsign', 'category', 'squawk', 'speed', 'track', 'climb', 'ground']) {
        if (info[key] !== undefined && info[key] !== null) p[key] = info[key];
      }
      if (info.altitude !== undefined && info.altitude !== null) p.altitude = info.altitude;
      if (info.cpr) this.position(p, info.cpr, msg.time);
      return info;
    }
    position(p, c, t) {
      let at = null;
      if (c.surface) {
        const ref = p.lat !== undefined && t - p.positionTime < 600 ? p : this.home;
        if (ref) at = SDR.cprLocal(c, ref);
        if (at && this.home && SDR.distance(this.home, at).km > 80) at = null;
      } else {
        const slot = c.odd ? 'odd' : 'even', other = c.odd ? 'even' : 'odd';
        p[slot] = { lat: c.lat, lon: c.lon, t };
        if (p.lat !== undefined && !p.lastSurface && t - p.positionTime < 60) at = SDR.cprLocal(c, p);
        else if (p[other] && Math.abs(t - p[other].t) < 10) at = SDR.cprGlobal(p.even, p.odd, !!c.odd);
        if (at && this.home && SDR.distance(this.home, at).km > 700) at = null;
      }
      if (!at || Math.abs(at.lat) > 90) return;
      if (p.lat !== undefined) {                         // reject jumps no aircraft could make
        const km = SDR.distance(p, at).km, dt = Math.max(1, t - p.positionTime);
        if (km > 1 + dt * 0.7) {
          p.jumps = (p.jumps || 0) + 1;
          if (p.jumps < 4) return;
          delete p.even; delete p.odd; delete p.lat; p.jumps = 0; p.trail.length = 0;
          return;
        }
      }
      p.jumps = 0;
      p.lat = at.lat; p.lon = at.lon; p.positionTime = t; p.lastSurface = !!c.surface;
      if (this.home) { const d = SDR.distance(this.home, at); p.km = d.km; p.bearing = d.bearing; }
      const last = p.trail[p.trail.length - 1];
      if (!last || t - last[2] >= 3) { p.trail.push([at.lat, at.lon, t]); if (p.trail.length > 400) p.trail.shift(); }
    }
    // Aircraft heard in the last minute. One lone message could be noise, so it takes two.
    list(now, keep) {
      const out = [];
      for (const [id, p] of this.planes) {
        if (now - p.seen > (keep || 60)) { this.planes.delete(id); continue; }
        if (p.messages > 1) out.push(p);
      }
      return out;
    }
  };
})(self);
