// Works out when a satellite passes over, from its orbit and the antenna's position.
(function (root) {
  'use strict';
  const SDR = root.SDR = root.SDR || {}, S = () => root.satellite;

  SDR.look = function (rec, home, date) {              // where to look, in degrees, and how far away it is
    const pv = S().propagate(rec, date);
    if (!pv || !pv.position) return null;
    const g = { latitude: home.lat * Math.PI / 180, longitude: home.lon * Math.PI / 180, height: 0.05 };
    const a = S().ecfToLookAngles(g, S().eciToEcf(pv.position, S().gstime(date)));
    return { az: (a.azimuth * 180 / Math.PI + 360) % 360, el: a.elevation * 180 / Math.PI, km: a.rangeSat };
  };
  SDR.passes = function (rec, home, from, hours, least) {
    const out = [], t0 = from.getTime(), end = t0 + hours * 3600e3, STEP = 30e3;
    const el = (t) => { const l = SDR.look(rec, home, new Date(t)); return l ? l.el : -90; };
    const cross = (a, b) => { const up = el(b) > 0; while (b - a > 500) { const m = (a + b) / 2; if (el(m) > 0 === up) b = m; else a = m; } return b; };
    let t = t0, last = el(t0), rise = null;
    if (last > 0) { let b = t0; while (el(b) > 0 && t0 - b < 1200e3) b -= STEP; rise = cross(b, b + STEP); }
    for (t += STEP; t < end + 1800e3; t += STEP) {
      const now = el(t);
      if (last <= 0 && now > 0) rise = cross(t - STEP, t);
      if (last > 0 && now <= 0 && rise !== null) {
        const set = cross(t - STEP, t), track = [];
        let top = null;
        for (let k = 0; k <= 60; k++) {
          const w = rise + (set - rise) * k / 60, l = SDR.look(rec, home, new Date(w));
          if (!l) continue;
          track.push({ t: w, ...l });
          if (!top || l.el > top.el) top = { t: w, ...l };
        }
        if (top && top.el >= least) out.push({ rise, set, top, track });
        rise = null;
        if (t > end) break;
      }
      if (t > end && rise === null) break;
      last = now;
    }
    return out;
  };
  SDR.compass = (deg) => ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'][Math.round(deg / 45) % 8];
})(self);
