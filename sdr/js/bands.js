// What is usually found where, in MHz. Band edges differ a little between countries.
(function () {
  'use strict';
  const SDR = window.SDR = window.SDR || {};
  SDR.BANDS = [
    [0.52, 1.71, 'AM broadcast'], [5.9, 6.2, 'Shortwave broadcast, 49 m'], [7.0, 7.2, 'Amateur radio, 40 m'], [7.2, 7.45, 'Shortwave broadcast, 41 m'],
    [9.4, 9.9, 'Shortwave broadcast, 31 m'], [14.0, 14.35, 'Amateur radio, 20 m'], [26.96, 27.41, 'CB radio'], [28, 29.7, 'Amateur radio, 10 m'], [50, 54, 'Amateur radio, 6 m'],
    [87.5, 108, 'FM broadcast'], [108, 117.975, 'Aircraft navigation'], [117.975, 137, 'Aircraft voice, AM'], [137, 138, 'Weather satellites'],
    [144, 148, 'Amateur radio, 2 m'], [156, 162.05, 'Ships'], [162.4, 162.55, 'Weather radio, North America'], [174, 230, 'DAB radio and TV'],
    [430, 433.05, 'Amateur radio, 70 cm'], [433.05, 434.79, 'Remote controls and sensors'], [434.79, 440, 'Amateur radio, 70 cm'], [446, 446.2, 'PMR446 handheld radios, Europe'],
    [470, 694, 'Digital TV'], [758, 821, 'Mobile phones'], [863, 870, 'Alarms and sensors'], [902, 928, 'ISM band, Americas'], [925, 960, 'Mobile phones'],
    [1088, 1092, 'Aircraft transponders'], [1240, 1300, 'Amateur radio, 23 cm'], [1420, 1421, 'Hydrogen line'], [1525, 1559, 'L-band satellites'], [1574.4, 1576.5, 'GPS']
  ];
  SDR.bandAt = (hz) => { const b = SDR.BANDS.find((x) => hz >= x[0] * 1e6 && hz <= x[1] * 1e6); return b ? b[2] : ''; };
})();
