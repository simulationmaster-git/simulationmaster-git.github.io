// Ground station calculations for Ground-Station.html: pointing, tracking, Sun outages and G/T.
// Nothing here touches the page, so every function can be tested on its own.
// Angles are in degrees, distances in km, times in milliseconds since 1970 (UTC), frequencies in GHz,
// dish diameters in metres and solar flux in sfu. East and north are positive.
//
// Sources:
//   Position of the Sun: J. Meeus, "Astronomical Algorithms", 2nd ed., chapter 25, good to about 0.01 degrees.
//   Sun outages: Recommendation ITU-R S.1525-1. Main lobe and side lobes: ITU Radio Regulations, Appendix 8, and ITU-R S.580.
//   Refraction and loss in the air: Recommendations ITU-R P.834 and P.676.
//   G/T from the Sun: Recommendation ITU-R S.733-2, and M. Morgan, paper SSC18-X-05, 2018.
//   Solar flux above 15.4 GHz: W. C. Daywitt, "10-60 GHz G/T Measurements Using the Sun as a Source", NBSIR 86-3046, 1986.
(function (root) {
  'use strict';

  var RAD = Math.PI / 180, DAY = 86400000;
  var BOLTZMANN = 1.380649e-23, LIGHT = 299792.458;                       // J/K, km/s
  var EARTH = 6378.137, FLAT = 1 / 298.257223563;                         // WGS-84
  var ORBIT = 42164.17, AU = 149597870.7;                                 // geostationary radius, Earth to Sun
  var EFFICIENCY = 0.65;                                                  // of the dish

  // Loss straight up through clear air at sea level in dB, by frequency in GHz (ITU-R P.676, 15 degrees C, 7.5 g/m3 of water vapour)
  var AIR = [[1, 0.031], [2, 0.035], [4, 0.038], [6, 0.041], [8, 0.046], [10, 0.052], [12, 0.061], [14, 0.075], [16, 0.098],
    [18, 0.146], [19, 0.192], [20, 0.271], [21, 0.402], [22.2, 0.567], [23.5, 0.492], [25, 0.351], [27, 0.269], [30, 0.244],
    [34, 0.274], [38, 0.35], [42, 0.488], [45, 0.675]];

  // Solar flux on ordinary days in December 2026, from NOAA's list: frequency in MHz, flux in sfu
  var TYPICAL = [[245, 14], [410, 26], [610, 41], [1415, 60], [2695, 90], [4995, 135], [8800, 232], [15400, 530]];

  // ---------- vectors ----------

  function dot(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
  function cross(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; }
  function minus(a, b) { return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]; }
  function unit(a) { var n = Math.sqrt(dot(a, a)); return [a[0] / n, a[1] / n, a[2] / n]; }
  function between(a, b) { var c = cross(a, b); return Math.atan2(Math.sqrt(dot(c, c)), dot(a, b)) / RAD; }
  function turn(d) { return ((d % 360) + 360) % 360; }
  function half(d) { return turn(d + 180) - 180; }                        // -180 to 180

  // ---------- positions, all in a frame that turns with the Earth ----------

  // A place on the ground, with its own east, north and up
  function place(lat, lon) {
    var p = lat * RAD, l = lon * RAD, e2 = FLAT * (2 - FLAT), n = EARTH / Math.sqrt(1 - e2 * Math.sin(p) * Math.sin(p));
    return {
      at: [n * Math.cos(p) * Math.cos(l), n * Math.cos(p) * Math.sin(l), n * (1 - e2) * Math.sin(p)],
      east: [-Math.sin(l), Math.cos(l), 0],
      north: [-Math.sin(p) * Math.cos(l), -Math.sin(p) * Math.sin(l), Math.cos(p)],
      up: [Math.cos(p) * Math.cos(l), Math.cos(p) * Math.sin(l), Math.sin(p)]
    };
  }

  function satellite(lon, lat) {
    var p = (lat || 0) * RAD, l = lon * RAD;
    return [ORBIT * Math.cos(p) * Math.cos(l), ORBIT * Math.cos(p) * Math.sin(l), ORBIT * Math.sin(p)];
  }

  function sun(ms) {
    var d = ms / DAY + 2440587.5 - 2451545, t = (d + 69 / 86400) / 36525;           // 69 s between clock time and orbit time
    var l0 = 280.46646 + t * (36000.76983 + t * 0.0003032), m = (357.52911 + t * (35999.05029 - t * 0.0001537)) * RAD;
    var e = 0.016708634 - t * 0.000042037;
    var c = (1.914602 - t * 0.004817) * Math.sin(m) + (0.019993 - t * 0.000101) * Math.sin(2 * m) + 0.000289 * Math.sin(3 * m);
    var node = (125.04 - 1934.136 * t) * RAD, wobble = -0.00478 * Math.sin(node);
    var lam = (l0 + c - 0.00569 + wobble) * RAD, eps = (23.4392911 - 0.0130042 * t + 0.00256 * Math.cos(node)) * RAD;
    var r = AU * 1.000001018 * (1 - e * e) / (1 + e * Math.cos(m + c * RAD));
    var turned = (280.46061837 + 360.98564736629 * d + wobble * Math.cos(eps)) % 360 * RAD;   // how far the Earth has turned
    var x = Math.cos(lam), y = Math.cos(eps) * Math.sin(lam), z = Math.sin(eps) * Math.sin(lam);
    return [r * (x * Math.cos(turned) + y * Math.sin(turned)), r * (y * Math.cos(turned) - x * Math.sin(turned)), r * z];
  }

  // Direction and distance from a place to a point in space
  function look(p, target) {
    var v = minus(target, p.at), dir = unit(v);
    return {
      az: turn(Math.atan2(dot(dir, p.east), dot(dir, p.north)) / RAD),
      el: Math.asin(dot(dir, p.up)) / RAD, km: Math.sqrt(dot(v, v)), dir: dir
    };
  }

  // Right and up as you face a direction. Straight overhead, right is east.
  function facing(p, dir) {
    var c = cross(dir, p.up), right = dot(c, c) < 1e-12 ? p.east : unit(c);
    return { right: right, above: cross(right, dir) };
  }

  // The air bends a signal downwards, so the dish has to look a little above the true direction
  function bend(el) { return el < -1 ? 0 : 1 / (1.728 + 0.5411 * el + 0.03723 * el * el); }

  // ---------- pointing ----------

  // tilt: how far the satellite's vertical polarisation leans from the local vertical, -90 to 90. Seen from behind the
  // dish, facing the satellite, clockwise is positive.
  function pointing(lat, lon, satLon) {
    var p = place(lat, lon), v = look(p, satellite(satLon)), o = facing(p, v.dir);
    var tilt = Math.atan2(o.right[2], o.above[2]) / RAD;
    return { az: v.az, el: v.el, km: v.km, ms: v.km / LIGHT * 1000, dir: v.dir, tilt: turn(tilt + 90) % 180 - 90 };
  }

  // The geostationary orbit as this place sees it, east to west
  function arc(lat, lon) {
    var p = place(lat, lon), out = [], d, v;
    for (d = 82; d >= -82; d -= 1) { v = look(p, satellite(lon + d)); if (v.el >= 0) out.push({ az: v.az, el: v.el, lon: half(lon + d) }); }
    return out;
  }

  function wavelength(f) { return LIGHT / f / 1e6; }                       // metres
  function beamwidth(dish, f) { return 70 * wavelength(f) / dish; }
  function gain(dish, f) { return EFFICIENCY * Math.pow(Math.PI * dish / wavelength(f), 2); }   // a ratio, not dB
  function pathLoss(km, f) { return 20 * Math.log10(4 * Math.PI * km * 1000 / wavelength(f)); }
  function dB(x) { return 10 * Math.log10(x); }

  // ---------- tracking ----------

  // A tilted orbit makes the satellite trace a figure of eight every day. A fixed dish looks at the middle of it.
  // The path is in degrees to the right (x) and upwards (y) from there, `off` being the distance from the middle.
  function track(lat, lon, satLon, tilt, beam) {
    var p = place(lat, lon), mid = look(p, satellite(satLon)), o = facing(p, mid.dir), N = 720, step = 1440 / N;   // minutes
    var path = [], most = 0, inside = 0, az = [Infinity, -Infinity], el = [Infinity, -Infinity], i, k, u, v;
    for (i = 0; i < N; i++) {
      u = 2 * Math.PI * i / N;
      v = look(p, satellite(satLon + half((Math.atan2(Math.cos(tilt * RAD) * Math.sin(u), Math.cos(u)) - u) / RAD),
        Math.asin(Math.sin(tilt * RAD) * Math.sin(u)) / RAD));
      v.off = between(v.dir, mid.dir);
      v.x = Math.atan2(dot(v.dir, o.right), dot(v.dir, mid.dir)) / RAD;
      v.y = Math.atan2(dot(v.dir, o.above), dot(v.dir, mid.dir)) / RAD;
      path.push(v);
      most = Math.max(most, v.off);
      if (12 * Math.pow(v.off / beam, 2) <= 1) inside++;
      k = mid.az + half(v.az - mid.az);
      az = [Math.min(az[0], k), Math.max(az[1], k)]; el = [Math.min(el[0], v.el), Math.max(el[1], v.el)];
    }
    // How long the dish can stand still before the fastest part of the path costs half a decibel
    var hold = beam * Math.sqrt(0.5 / 12), wait = Infinity, before, after;
    if (2 * most > hold) {
      for (i = 0; i < N; i++) {
        for (before = 0, k = 1; k < N && (k - 1) * step < wait; k++, before = after) {
          after = between(path[i].dir, path[(i + k) % N].dir);
          if (after > hold) { wait = Math.min(wait, (k - 1 + (hold - before) / (after - before)) * step); break; }
        }
      }
    }
    return { path: path, most: most, loss: 12 * Math.pow(most / beam, 2), hours: 24 * inside / N, minutes: wait, az: az, el: el };
  }

  // ---------- the Sun as a noise source ----------

  function sunWidth(f) { return 0.525 * Math.max(1, 1.24 - 0.162 * Math.log10(f)); }   // by radio it is a little wider than by eye

  // Flux at any frequency from a list of measured ones. Straight lines on a log scale in between.
  // Above the list, the quiet Sun's curve (Daywitt, equation 4) carries on from the last measured value.
  function quiet(f) { var x = Math.log10(f); return Math.pow(10, 1.2 + 1.1 * x + 0.179 * x * x); }
  function flux(f, list) {
    var t = list || TYPICAL, m = f * 1000, i = 0, n = t.length - 1;
    if (m >= t[n][0]) return t[n][1] * quiet(f) / quiet(t[n][0] / 1000);
    while (i < n - 1 && m > t[i + 1][0]) i++;
    return t[i][1] * Math.pow(m / t[i][0], Math.log(t[i + 1][1] / t[i][1]) / Math.log(t[i + 1][0] / t[i][0]));
  }

  // Dish pattern relative to its peak, as a ratio: a main lobe, a shelf for the first side lobes, then a steady fall.
  // The Sun covers many side lobes at once, so their average counts. For ordinary dishes that is about 4 dB under the
  // limit of ITU-R S.580, which is 29 - 25 log(angle) dBi.
  function pattern(dish, f, beam) {
    var ratio = dish / wavelength(f), peak = dB(gain(dish, f)), shelf = 15 * Math.log10(ratio) - 5;
    var start = ratio >= 100 ? 25 : 45 - 10 * Math.log10(ratio);
    return function (off) {
      var main = peak - 12 * Math.pow(off / beam, 2), side = Math.min(shelf, Math.max(-10, start - 25 * Math.log10(Math.max(off, 0.01))));
      return Math.pow(10, (Math.max(main, Math.min(side, peak)) - peak) / 10);
    };
  }

  // Average of the pattern over the Sun's face when its centre is `off` degrees from the middle of the beam
  function average(g, width, off) {
    var r = width / 2, lo = Math.max(0, off - r), hi = off + r, n = 240, sum = 0, i, a, share, h = (hi - lo) / n;
    for (i = 0; i < n; i++) {
      a = lo + (i + 0.5) * h;                                              // rings around the beam, and the share of each inside the disc
      share = a <= r - off ? 1 : Math.acos(Math.max(-1, Math.min(1, (a * a + off * off - r * r) / (2 * a * off)))) / Math.PI;
      sum += g(a) * share * 2 * a * h;
    }
    return sum / (r * r);
  }

  // Noise that the Sun adds, in kelvin
  function sunNoise(s, off) {
    var lam = wavelength(s.f), full = s.sfu * 1e-22 * lam * lam * gain(s.dish, s.f) / (8 * Math.PI * BOLTZMANN);
    return full * average(pattern(s.dish, s.f, s.beam), sunWidth(s.f), off);
  }

  // How far the carrier-to-noise ratio falls, in dB
  function drop(s, off) { return dB(1 + sunNoise(s, off) / s.temp); }

  // The Sun causes an outage while it is closer to the satellite than this. Zero when the margin is never used up.
  function reach(s) {
    if (drop(s, 0) < s.margin) return 0;
    var lo = 0, hi = 60, mid, i;
    if (drop(s, hi) >= s.margin) return hi;
    for (i = 0; i < 40; i++) { mid = (lo + hi) / 2; if (drop(s, mid) >= s.margin) lo = mid; else hi = mid; }
    return lo;
  }

  // ---------- Sun outages ----------

  // Separation of the Sun and the satellite as the dish sees them
  function apart(p, dir, ms) { return between(unit(minus(sun(ms), p.at)), dir); }

  // When the Sun passes closest to the satellite, on the day around ms
  function closest(p, dir, ms) {
    var goal = Math.atan2(dir[1], dir[0]) / RAD, i, v;
    for (i = 0; i < 5; i++) { v = minus(sun(ms), p.at); ms += half(Math.atan2(v[1], v[0]) / RAD - goal) / 360 * DAY; }
    return ms;
  }

  // Every outage between two times, grouped into seasons: [{ days: [{ start, worst, end, apart, drop }], best: index of the deepest }]
  function seasons(s, from, until) {
    var p = place(s.lat, s.lon), v = look(p, satellite(s.satLon)), limit = reach(s), out = [], last = null, t, w, a;
    if (v.el < 0 || !limit) return out;
    function edge(way) {                                                   // the moment the Sun crosses the limit, before or after w
      var lo = 0, hi = DAY * 0.49, mid, i;
      for (i = 0; i < 40; i++) { mid = (lo + hi) / 2; if (apart(p, v.dir, w + way * mid) < limit) lo = mid; else hi = mid; }
      return Math.round(w + way * lo);
    }
    for (t = closest(p, v.dir, from); t < until; t = closest(p, v.dir, t + DAY)) {
      w = t; a = apart(p, v.dir, w);
      if (a >= limit) { last = null; continue; }
      if (!last) { last = { days: [], best: 0 }; out.push(last); }
      last.days.push({ start: edge(-1), worst: Math.round(w), end: edge(1), apart: a, drop: drop(s, a) });
      if (a < last.days[last.best].apart) last.best = last.days.length - 1;
    }
    return out;
  }

  // ---------- G/T from the Sun ----------

  function airLoss(f, el) {
    var i = 0, a, b;
    while (i < AIR.length - 2 && f > AIR[i + 1][0]) i++;
    a = AIR[i]; b = AIR[i + 1];
    return (a[1] + (b[1] - a[1]) * Math.max(0, Math.min(1, (f - a[0]) / (b[0] - a[0])))) / Math.sin(el * RAD);
  }

  // A wide Sun does not fit in a narrow beam, which hides part of its noise. This ratio puts it back.
  function beamCorrection(width, beam) { var a = Math.LN2 * Math.pow(width / beam, 2); return a / (1 - Math.exp(-a)); }

  // y: Sun over cold sky in dB. air: loss in the atmosphere in dB. The answer is in dB/K.
  function gOverT(y, sfu, f, beam, air) {
    var lam = wavelength(f), rise = Math.pow(10, y / 10) - 1;
    return dB(8 * Math.PI * BOLTZMANN * rise / (sfu * 1e-22 * lam * lam) * beamCorrection(sunWidth(f), beam)) + air;
  }

  // The Y factor that a dish with this G/T should measure
  function yFactor(gt, sfu, f, beam, air) {
    return dB(1 + Math.pow(10, (gt - air) / 10) * sfu * 1e-22 * Math.pow(wavelength(f), 2) / (8 * Math.PI * BOLTZMANN * beamCorrection(sunWidth(f), beam)));
  }

  // Takes NOAA's list of solar flux readings, newest first, and returns the middle value of the good ones at each
  // frequency over the last day and a half, with the time of the newest. Null if there is not enough to use.
  function readings(list) {
    var seen = {}, sites = {}, newest = 0, out = [];
    (Array.isArray(list) ? list : []).forEach(function (r) { var t = Date.parse(r.time_tag + 'Z'); if (t > newest) newest = t; });
    if (!newest) return null;
    list.forEach(function (r) {
      if (!(newest - Date.parse(r.time_tag + 'Z') <= 1.5 * DAY)) return;
      (r.details || []).forEach(function (d) {
        if (!(d.flux > 0) || !/^good/i.test(d.observed_quality || '')) return;
        (seen[d.frequency] = seen[d.frequency] || []).push(d.flux);
        sites[r.common_name] = 1;
      });
    });
    Object.keys(seen).map(Number).sort(function (a, b) { return a - b; }).forEach(function (m) {
      var v = seen[m].sort(function (a, b) { return a - b; }), k = v.length;
      out.push([m, k % 2 ? v[(k - 1) / 2] : (v[k / 2 - 1] + v[k / 2]) / 2]);
    });
    return out.length < 3 ? null : { list: out, time: newest, sites: Object.keys(sites) };
  }

  // ---------- files to save ----------

  function stamp(ms) { return new Date(ms).toISOString().replace(/[-:]|\.\d+/g, ''); }

  // A calendar file (RFC 5545) with one entry for each outage. Whole minutes, rounded outwards.
  function calendar(days, title, about, now) {
    var lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Antenna Lab//Ground station//EN', 'CALSCALE:GREGORIAN'];
    function plain(t) { return t.replace(/([\\;,])/g, '\\$1').replace(/\n/g, '\\n'); }
    function fold(t) { var out = ''; while (t.length > 70) { out += t.slice(0, 70) + '\r\n '; t = t.slice(70); } return out + t; }
    days.forEach(function (d) {
      lines.push('BEGIN:VEVENT', 'UID:' + stamp(d.worst) + '-sun-outage@simulationmaster-git.github.io', 'DTSTAMP:' + stamp(now),
        'DTSTART:' + stamp(Math.floor(d.start / 60000) * 60000), 'DTEND:' + stamp(Math.ceil(d.end / 60000) * 60000),
        'SUMMARY:' + plain(title), 'DESCRIPTION:' + plain(about(d)), 'END:VEVENT');
    });
    return lines.concat('END:VCALENDAR', '').map(fold).join('\r\n');
  }

  function table(days) {
    return 'Date (UTC),Start (UTC),Worst (UTC),End (UTC),Minutes,C/N drop (dB),Closest approach (deg)\r\n' + days.map(function (d) {
      function at(ms) { return new Date(ms).toISOString().slice(11, 19); }
      return [new Date(d.worst).toISOString().slice(0, 10), at(d.start), at(d.worst), at(d.end), ((d.end - d.start) / 60000).toFixed(1), d.drop.toFixed(1), d.apart.toFixed(2)].join(',');
    }).join('\r\n') + '\r\n';
  }

  var api = {
    TYPICAL: TYPICAL, EFFICIENCY: EFFICIENCY, place: place, satellite: satellite, sun: sun, look: look, bend: bend, between: between,
    pointing: pointing, arc: arc, beamwidth: beamwidth, gain: gain, pathLoss: pathLoss, track: track,
    sunWidth: sunWidth, quiet: quiet, flux: flux, pattern: pattern, average: average, sunNoise: sunNoise, drop: drop, reach: reach, apart: apart, closest: closest, seasons: seasons,
    airLoss: airLoss, beamCorrection: beamCorrection, gOverT: gOverT, yFactor: yFactor, readings: readings, calendar: calendar, table: table
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.GroundStation = api;
})(typeof window !== 'undefined' ? window : globalThis);
