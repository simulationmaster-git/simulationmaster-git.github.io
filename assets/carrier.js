// Two sums for Ground-Station.html: C/N from the levels on a spectrum analyser, and the power that carriers can have when
// they share an amplifier. Nothing here touches the page, so every function can be tested on its own.
// Levels are in dBm, powers in watts, and back-off and losses in positive dB.
//
// Sources:
//   Noise on an analyser: Keysight, "Spectrum and Signal Analyzer Measurements and Noise", publication 5966-4008.
//   Typical amplifiers: makers' datasheets, such as that of the CPI T04UO, a 400 W tube.
//   Many carriers and clipping: fitted to simulated amplifiers with QPSK and 8-PSK carriers, roll-off 0.2.
(function (root) {
  'use strict';

  function dB(x) { return 10 * Math.log10(x); }
  function ratio(d) { return Math.pow(10, d / 10); }

  // ---------- reading a spectrum analyser ----------

  // Levels are in dBm. "own" is the floor with the input off, or null. It is the analyser's own noise, and comes out as power.

  // A modulated carrier looks like noise. Whatever the resolution bandwidth and the averaging do to one reading they also
  // do to the other, so the difference needs no correction. The top holds the noise as well as the carrier.
  function hump(top, floor, own) {
    var noise = ratio(floor) - (own === null ? 0 : ratio(own)), carrier = ratio(top) - ratio(floor);
    return {
      cn: dB(carrier / noise),                     // in one symbol rate, the same as Es/N0
      carrier: dB(carrier), noise: dB(noise),      // the two levels by themselves
      swing: ratio(top) / carrier                  // dB of change in C/N for each dB of error in a reading
    };
  }

  // A resolution filter lets through a little more noise than its 3 dB width suggests: 0.25 dB more on a digital
  // analyser, about 0.5 dB on an old analogue one. Averaging decibels instead of power reads noise 2.51 dB too low.
  var FILTER = 1.06, LOG = 2.51;

  // A bare carrier or a beacon. rbw in kHz. how: 'rms' power averaging, 'log' video or log averaging, 'density' a noise
  // marker in dBm/Hz.
  function tone(peak, floor, own, rbw, how) {
    var width = dB(rbw * 1000 * FILTER);
    function real(level) { return level + (how === 'density' ? width : how === 'log' ? LOG : 0); }    // noise power in the filter
    var all = ratio(real(floor)), noise = all - (own === null ? 0 : ratio(real(own)));
    var carrier = ratio(peak) - (how === 'log' ? 0 : all);                                            // on a log average the noise hardly lifts the peak
    return { cn0: dB(carrier) - dB(noise) + width, carrier: dB(carrier), noise: dB(noise), density: dB(noise) - width, above: peak - real(floor) };
  }

  // G/T from a beacon of known strength. path: free-space and air loss in dB
  function gOverT(cn0, eirp, path) { return cn0 - eirp + path - 228.6; }

  // ---------- sharing an amplifier ----------

  // Typical figures from makers' datasheets: with two equal carriers, the intermodulation is this far below each of them
  // (im, dB) when the total power is this far below the rated power (at, dB).
  var AMPLIFIERS = [
    { id: 'solid', im: 25, at: 4 },                // SSPA or BUC, from its saturated power
    { id: 'tube', im: 24, at: 7 },                 // TWTA
    { id: 'linear', im: 24, at: 4 }                // TWTA with a lineariser
  ];

  // Third-order mixing. Carriers a, b and c make a product at a + b - c. Slots are numbered 0 to n - 1, and the products
  // reach from slot 1 - n to 2n - 2. The weights hold for carriers side by side, 1.2 symbol rates apart. The first one is
  // theory, the others were fitted to simulated QPSK and 8-PSK carriers, and match them within 0.1 dB.
  var TWICE = 1.12, CROSS = [0.62, 0.21], SELF = [0.1, 0.05];

  function products(n) {
    var list = [], k, s, three;
    for (k = -n - 1; k <= 2 * n; k++) {
      three = 0;
      for (s = Math.max(1, k); s <= Math.min(2 * n - 3, k + n - 1); s++) three += Math.floor((Math.min(s, 2 * n - 2 - s) + 1) / 2);    // pairs a < b with a + b = s
      if (k >= 0 && k < n) three -= n - 1;                                                            // those that contain k itself are no new product
      var twice = 0;
      for (s = 0; s < n; s++) if (s !== k && 2 * s - k >= 0 && 2 * s - k < n) twice++;
      list.push({ slot: k, weight: 4 * three + TWICE * twice });
    }
    list.forEach(function (p) {
      if (p.slot >= 0 && p.slot < n) p.weight += CROSS[0] * (n - 1) + SELF[0];
      [p.slot - 1, p.slot + 1].forEach(function (q) { if (q >= 0 && q < n) p.weight += CROSS[1] * (n - 1) + SELF[1]; });
    });
    return list;
  }

  // One product is three times as wide as a carrier and shaped like a bell. x: distance from its middle, in symbol rates
  function bell(x) { x = Math.abs(x); return x < 0.5 ? 0.75 - x * x : x < 1.5 ? 0.5 * (1.5 - x) * (1.5 - x) : 0; }

  var kept = {};
  // For n equal carriers, against the two-carrier figure at the same total power, in dB:
  // on[i]: how much stronger the intermodulation on carrier i is. worst: on the worst carrier. at(x): the density x slots
  // from the first carrier, against the density of a carrier.
  function mix(n) {
    if (kept[n]) return kept[n];
    var list = products(n), scale = 4 / (n * n), on = [], i, first = list[0].slot;
    function weight(k) { var p = list[k - first]; return p ? p.weight : 0; }
    for (i = 0; i < n; i++) on.push(dB(scale * (weight(i) * 0.6667 + (weight(i - 1) + weight(i + 1)) * 0.0853)));      // the share of each bell that a carrier's filter lets in
    return kept[n] = {
      on: on, worst: Math.max.apply(null, on),
      at: function (x) {
        var sum = 0, k;
        for (k = Math.ceil(x - 1.25); k <= x + 1.25; k++) sum += weight(k) * bell((x - k) * 1.2);
        return sum > 0 ? dB(scale * sum) : -Infinity;
      }
    };
  }

  // Even an amplifier without any curvature clips the peaks, and many carriers have high ones. The least back-off that
  // leaves this C/IM, fitted to a simulated amplifier that only clips.
  function clipping(want, n) {
    var x = want - 20;
    return Math.max(0.5, 3.73 + 0.275 * x - 0.0037 * x * x - (3.8 + 0.13 * x) / Math.max(n, 1.25));
  }

  // C/IM on the worst of n carriers against the total back-off. Each dB of back-off gains 2 dB, the third-order law.
  // Closer to saturation than the maker's test it changes faster, so 3 dB are counted there.
  // amp: { im, at }, the two-carrier figure
  function backOff(want, n, amp) {
    var here = amp.im - mix(n).worst;
    return Math.max(clipping(want, n), want > here ? amp.at + (want - here) / 2 : amp.at - (here - want) / 3);
  }
  function ratioAt(back, n, amp) {
    var here = amp.im - mix(n).worst, law = back > amp.at ? here + 2 * (back - amp.at) : here - 3 * (amp.at - back), lo = 0, hi = 60, i, mid;
    if (clipping(law, n) <= back) return law;
    for (i = 0; i < 40; i++) { mid = (lo + hi) / 2; if (clipping(mid, n) < back) lo = mid; else hi = mid; }
    return Math.min(law, lo);
  }

  // o: { rated (W), n, want, loss, control (dB), im, at }
  function share(o) {
    var amp = { im: o.im, at: o.at }, rain = backOff(o.want, o.n, amp), back = rain + o.control, total = o.rated * ratio(-back);
    return { back: back, total: total, each: total / o.n, dish: total / o.n * ratio(-o.loss), im: ratioAt(back, o.n, amp), rain: ratioAt(rain, o.n, amp) };
  }

  var api = { hump: hump, tone: tone, gOverT: gOverT, AMPLIFIERS: AMPLIFIERS, products: products, mix: mix, clipping: clipping, backOff: backOff, ratioAt: ratioAt, share: share, LOG: LOG, FILTER: FILTER };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.Carrier = api;
})(this);
