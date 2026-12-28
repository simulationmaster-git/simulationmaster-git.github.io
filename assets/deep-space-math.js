// Calculations for the deep space pages: planets, Doppler, view times, carrier lock, dish arrays, radio and laser links.
// There is no page code in here, so the same file also runs in Node, where it is compared with an independent calculation.
(function (root) {
  'use strict';

  var LIGHT = 299792.458;                                    // km/s
  var AU = 149597870.7;                                      // km
  var TURN = 7.2921159e-5;                                   // how fast Earth turns, rad/s
  var BOLTZMANN = -228.5991672;                              // dBW/K/Hz
  var PLANCK = 6.62607015e-34;                               // J s
  var RAD = Math.PI / 180, DAY = 86400000;

  function dB(x) { return 10 * Math.log(x) / Math.LN10; }
  function ratio(d) { return Math.pow(10, d / 10); }
  function wrap(deg) { return ((deg + 180) % 360 + 360) % 360 - 180; }

  // ---------- frequencies ----------

  // The middle channel (14) of each deep space band in MHz, and the exact ratio from up to down
  var BANDS = {
    S: { up: 2113.3125, down: 2295, by: '240/221' },
    X: { up: 7162.3125, down: 8415, by: '880/749' },
    Ka: { up: 7162.3125, down: 31977, by: '3344/749' }       // commands go up in X-band
  };

  // How far a signal is shifted by a speed away from Earth, as a part of its frequency. ways: 1 or 2.
  // Written so that very small speeds keep all their digits
  function stretch(speed, ways) {
    var b = speed / LIGHT;
    return ways === 2 ? -2 * b / (1 + b) : Math.expm1((Math.log1p(-b) - Math.log1p(b)) / 2);
  }

  // ---------- stations ----------

  var STATIONS = {
    'Goldstone': [35.4259, -116.8895], 'Madrid': [40.4314, -4.2480], 'Canberra': [-35.4024, 148.9813],
    'Cebreros': [40.4527, -4.3675], 'New Norcia': [-31.0482, 116.1915], 'Malarg\u00fce': [-35.7760, -69.3982]
  };

  // Distance from Earth's axis in km, at sea level
  function axis(lat) {
    var s = Math.sin(lat * RAD);
    return 6378.137 / Math.sqrt(1 - 0.00669437999 * s * s) * Math.cos(lat * RAD);
  }
  function xyz(p) {
    var s = Math.sin(p[0] * RAD), n = 6378.137 / Math.sqrt(1 - 0.00669437999 * s * s), c = n * Math.cos(p[0] * RAD);
    return [c * Math.cos(p[1] * RAD), c * Math.sin(p[1] * RAD), n * (1 - 0.00669437999) * s];
  }
  // Straight line between two stations, through Earth, in km
  function baseline(a, b) {
    var p = xyz(STATIONS[a]), q = xyz(STATIONS[b]);
    return Math.sqrt((p[0] - q[0]) * (p[0] - q[0]) + (p[1] - q[1]) * (p[1] - q[1]) + (p[2] - q[2]) * (p[2] - q[2]));
  }

  // Height above the horizon in degrees, for a probe at this declination, so many hours after it was highest
  function height(lat, dec, hours) {
    var s = Math.sin(lat * RAD) * Math.sin(dec * RAD) + Math.cos(lat * RAD) * Math.cos(dec * RAD) * Math.cos(hours * TURN * 3600);
    return Math.asin(Math.max(-1, Math.min(1, s))) / RAD;
  }
  // Hours from the highest point until it is as low as "mask" degrees. 0: never up, 12: never down
  function half(lat, dec, mask) {
    var c = (Math.sin(mask * RAD) - Math.sin(lat * RAD) * Math.sin(dec * RAD)) / (Math.cos(lat * RAD) * Math.cos(dec * RAD));
    return c >= 1 ? 0 : c <= -1 ? Math.PI / TURN / 3600 : Math.acos(c) / TURN / 3600;
  }
  // The speed away from the probe that Earth's turning gives to a station, in km/s
  function swing(lat, dec, hours) { return axis(lat) * TURN * Math.cos(dec * RAD) * Math.sin(hours * TURN * 3600); }

  // ---------- planets ----------

  // Keplerian elements for 1800 to 2050 and their change per century, by E. M. Standish, JPL:
  // semi-major axis (AU), eccentricity, inclination, mean longitude, longitude of perihelion, longitude of the node (degrees)
  var ORBITS = {
    Mercury: [0.38709927, 0.20563593, 7.00497902, 252.25032350, 77.45779628, 48.33076593, 0.00000037, 0.00001906, -0.00594749, 149472.67411175, 0.16047689, -0.12534081],
    Venus: [0.72333566, 0.00677672, 3.39467605, 181.97909950, 131.60246718, 76.67984255, 0.00000390, -0.00004107, -0.00078890, 58517.81538729, 0.00268329, -0.27769418],
    Earth: [1.00000261, 0.01671123, -0.00001531, 100.46457166, 102.93768193, 0, 0.00000562, -0.00004392, -0.01294668, 35999.37244981, 0.32327364, 0],
    Mars: [1.52371034, 0.09339410, 1.84969142, -4.55343205, -23.94362959, 49.55953891, 0.00001847, 0.00007882, -0.00813131, 19140.30268499, 0.44441088, -0.29257343],
    Jupiter: [5.20288700, 0.04838624, 1.30439695, 34.39644051, 14.72847983, 100.47390909, -0.00011607, -0.00013253, -0.00183714, 3034.74612775, 0.21252668, 0.20469106],
    Saturn: [9.53667594, 0.05386179, 2.48599187, 49.95424423, 92.59887831, 113.66242448, -0.00125060, -0.00050991, 0.00193609, 1222.49362201, -0.41897216, -0.28867794],
    Uranus: [19.18916464, 0.04725744, 0.77263783, 313.23810451, 170.95427630, 74.01692503, -0.00196176, -0.00004397, -0.00242939, 428.48202785, 0.40805281, 0.04240589],
    Neptune: [30.06992276, 0.00859048, 1.77004347, -55.12002969, 44.96476227, 131.78422574, 0.00026291, 0.00005105, 0.00035372, 218.45945325, -0.32241464, -0.00508664]
  };
  // Voyager 1 coasts away from the Sun in a nearly straight line. The distance is set so that it was one light-day from
  // Earth on 18 November 2026, as NASA announced. Direction: ecliptic longitude and latitude
  var VOYAGER = { lon: 256.4, lat: 35.2, speed: 3.565, on: Date.UTC(2026, 10, 18, 12), days: 1 };

  // Position in AU, seen from the Sun, at a time in milliseconds
  function place(name, time) {
    if (name === 'Voyager 1') {
      var far = start() + VOYAGER.speed * (time - VOYAGER.on) / (365.25 * DAY), u = way();
      return [u[0] * far, u[1] * far, u[2] * far];
    }
    var o = ORBITS[name], t = (time - Date.UTC(2000, 0, 1, 12)) / DAY / 36525, e = [];
    for (var i = 0; i < 6; i++) e.push(o[i] + o[i + 6] * t);
    var a = e[0], ecc = e[1], M = wrap(e[3] - e[4]) * RAD, w = (e[4] - e[5]) * RAD, node = e[5] * RAD, inc = e[2] * RAD, E = M + ecc * Math.sin(M);
    for (i = 0; i < 12; i++) E -= (E - ecc * Math.sin(E) - M) / (1 - ecc * Math.cos(E));
    var x = a * (Math.cos(E) - ecc), y = a * Math.sqrt(1 - ecc * ecc) * Math.sin(E);
    var cw = Math.cos(w), sw = Math.sin(w), cn = Math.cos(node), sn = Math.sin(node), ci = Math.cos(inc), si = Math.sin(inc);
    return [(cw * cn - sw * sn * ci) * x + (-sw * cn - cw * sn * ci) * y, (cw * sn + sw * cn * ci) * x + (-sw * sn + cw * cn * ci) * y, sw * si * x + cw * si * y];
  }
  function way() { var c = Math.cos(VOYAGER.lat * RAD); return [c * Math.cos(VOYAGER.lon * RAD), c * Math.sin(VOYAGER.lon * RAD), Math.sin(VOYAGER.lat * RAD)]; }
  function start() {                                         // its distance from the Sun on that day, from its distance to Earth
    if (VOYAGER.from) return VOYAGER.from;
    var e = place('Earth', VOYAGER.on), u = way(), along = e[0] * u[0] + e[1] * u[1] + e[2] * u[2];
    var far = LIGHT * 86400 * VOYAGER.days / AU, off = e[0] * e[0] + e[1] * e[1] + e[2] * e[2] - along * along;
    return (VOYAGER.from = along + Math.sqrt(far * far - off));
  }
  function seen(name, time) {                                // from Earth, with the angle to the Sun in degrees
    var e = place('Earth', time), p = place(name, time), d = [p[0] - e[0], p[1] - e[1], p[2] - e[2]];
    var far = Math.sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]), sun = Math.sqrt(e[0] * e[0] + e[1] * e[1] + e[2] * e[2]);
    var c = -(d[0] * e[0] + d[1] * e[1] + d[2] * e[2]) / far / sun;
    return { au: far, km: far * AU, seconds: far * AU / LIGHT, angle: Math.acos(Math.max(-1, Math.min(1, c))) / RAD };
  }
  // The next time that a value is smallest. f: a function of time in milliseconds, step: days between two looks
  function lowest(f, from, step, most) {
    var a = f(from - step * DAY), b = f(from), t = from;
    for (var i = 0; i * step < most; i++) {
      var c = f(t + step * DAY);
      if (b <= a && b < c) {                                 // the lowest point lies between the two neighbours: close in on it
        var lo = t - step * DAY, hi = t + step * DAY, g = (Math.sqrt(5) - 1) / 2;
        while (hi - lo > 600000) { var p = hi - g * (hi - lo), q = lo + g * (hi - lo); if (f(p) < f(q)) hi = q; else lo = p; }
        if ((lo + hi) / 2 >= from) return (lo + hi) / 2;
      }
      a = b; b = c; t += step * DAY;
    }
    return NaN;
  }
  function closest(name, from) { return lowest(function (t) { return seen(name, t).km; }, from, 5, 900); }
  // The next time that a planet passes behind the Sun, how close it comes to it in the sky, and the days on which the angle is below "limit"
  function behind(name, from, limit) {
    var t = from;
    for (var i = 0; i < 4; i++) {
      t = lowest(function (x) { return seen(name, x).angle; }, t, 5, 900);
      if (!(t > 0)) return null;
      if (seen(name, t).au > 1) break;                       // nearer than the Sun: it passes in front, not behind
      t += 20 * DAY;
    }
    var out = { time: t, angle: seen(name, t).angle, first: t, last: t, now: false };
    while (seen(name, out.first).angle < limit) out.first -= DAY / 24;
    while (seen(name, out.last).angle < limit) out.last += DAY / 24;
    return out;
  }
  // The same, but a planet that is still too close to the Sun today counts as "now", even if the worst is over
  function hidden(name, now, limit) {
    var s = seen(name, now), b = behind(name, s.au > 1 && s.angle < limit ? now - 30 * DAY : now, limit);
    if (b) b.now = b.first <= now && now <= b.last;
    return b;
  }

  // ---------- the signal ----------

  // How the power divides between the carrier and the data, for a modulation index in degrees
  function split(index) { var s = Math.sin(index * RAD); return { carrier: 1 - s * s, data: s * s }; }

  // A second-order loop with a damping of 0.707. over: carrier over noise in 1 Hz (dBHz), width: noise bandwidth to one side (Hz), drift: Hz/s
  function loop(over, width, drift) {
    var own = width / (0.5 * (Math.SQRT1_2 + 1 / (4 * Math.SQRT1_2)));    // natural frequency, rad/s
    return { snr: over - dB(width), jitter: Math.sqrt(ratio(dB(width) - over)) / RAD, lag: 2 * Math.PI * Math.abs(drift) / (own * own) / RAD };
  }
  // The bandwidth where three times the jitter and the lag together are smallest
  function bestLoop(over, drift) {
    var best = 0.01, least = Infinity;
    for (var i = 0; i <= 600; i++) {
      var width = Math.pow(10, -2 + 5 * i / 600), l = loop(over, width, drift), sum = 3 * l.jitter + l.lag;
      if (sum < least) { least = sum; best = width; }
    }
    return best;
  }

  // Dishes that work together: [[how many, metres], ...]. Returns the size of one dish with the same area
  function together(dishes) {
    return Math.sqrt(dishes.reduce(function (sum, d) { return sum + d[0] * d[1] * d[1]; }, 0));
  }

  // ---------- radio ----------

  function pathLoss(km, mhz) { return 2 * dB(4 * Math.PI * km * mhz * 1e6 / LIGHT); }
  function dish(metres, mhz, efficiency) { return dB(efficiency * Math.pow(Math.PI * metres * mhz * 1e3 / LIGHT, 2)); }
  function beam(metres, mhz) { return 70 * LIGHT / (mhz * 1e3) / metres; }       // full width at half power, degrees

  // Signal over noise in 1 Hz (dBHz). s: { eirp (dBW), km, mhz, metres, efficiency, kelvin, losses (dB) }
  function radio(s) {
    return s.eirp - pathLoss(s.km, s.mhz) + dish(s.metres, s.mhz, s.efficiency) - (s.losses || 0) - BOLTZMANN - dB(s.kelvin);
  }
  // A steady line on a spectrum display. over: dBHz, bin: Hz, seconds: how long it averages
  function line(over, bin, seconds) {
    var each = ratio(over) / bin, looks = Math.max(1, bin * seconds);
    return { ratio: each, looks: looks, rise: dB(1 + each), sigma: each * Math.sqrt(looks) };
  }

  // ---------- laser ----------

  // s: { watts, craft (metres), km, metres, nm, losses (dB), bits (per photon that is counted), most (bit/s) }
  function laser(s) {
    var wave = s.nm * 1e-9, far = s.km * 1000;
    var got = s.watts * Math.pow(Math.PI * s.craft / wave, 2) * Math.pow(wave / (4 * Math.PI * far), 2) * Math.pow(Math.PI * s.metres / wave, 2);
    var photons = got * wave / (PLANCK * LIGHT * 1000), counted = photons * ratio(-s.losses);
    return { watts: got, photons: photons, counted: counted, bits: Math.min(s.most || Infinity, counted * s.bits), free: counted * s.bits, spread: 1.029 * wave / s.craft, spot: 1.029 * wave / s.craft * s.km };
  }

  var api = { LIGHT: LIGHT, AU: AU, TURN: TURN, BANDS: BANDS, STATIONS: STATIONS, VOYAGER: VOYAGER, dB: dB, ratio: ratio, stretch: stretch, axis: axis, baseline: baseline, height: height, half: half, swing: swing,
    place: place, seen: seen, closest: closest, behind: behind, hidden: hidden, split: split, loop: loop, bestLoop: bestLoop, together: together, pathLoss: pathLoss, dish: dish, beam: beam, radio: radio, line: line, laser: laser };
  root.DeepMath = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
