// Finds the antenna's position, shared by the aircraft and satellite pages. It never leaves this device.
(function () {
  'use strict';
  SDR.locate = function (note, done) {
    if (!navigator.geolocation) { note.textContent = 'This browser cannot tell where you are. Type the coordinates instead.'; return; }
    note.textContent = 'Finding your location';
    navigator.geolocation.getCurrentPosition(
      (p) => { note.textContent = ''; done({ lat: Math.round(p.coords.latitude * 1e4) / 1e4, lon: Math.round(p.coords.longitude * 1e4) / 1e4 }); },
      (e) => { note.textContent = e.code === 1 ? 'Location is blocked for this page. Allow it in the browser, or type the coordinates.' : 'Your location could not be found. Type the coordinates instead.'; },
      { timeout: 15000, maximumAge: 600000 });
  };
})();
