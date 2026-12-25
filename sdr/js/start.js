// Start page: a simulated FM band in the header, and the receiver check.
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const SIZE = 2048, demo = new SDR.demos.band({ rate: 2.4e6, frequency: 98.9e6 }), spec = new SDR.Spectrum(SIZE);
  const scope = new SDR.Scope($('hero'), { label: 'A simulated FM radio band with several stations' });
  let smooth = null;
  const frame = () => {
    const iq = demo.block(SIZE * 4);
    demo.t += 0.06;
    for (let i = 0; i < 4; i++) spec.add(iq, i * SIZE);
    const db = spec.take();
    if (!smooth) smooth = db; else for (let i = 0; i < SIZE; i++) smooth[i] += 0.4 * (db[i] - smooth[i]);
    scope.draw(smooth, demo.frequency - 1.2e6, 2.4e6 / SIZE, demo.frequency - 1.1e6, demo.frequency + 1.1e6);
  };
  for (let i = 0; i < 260; i++) frame();                 // start with a full screen
  let seen = true;
  new IntersectionObserver((e) => { seen = e[0].isIntersecting; }).observe($('hero'));
  if (!matchMedia('(prefers-reduced-motion: reduce)').matches) setInterval(() => { if (seen && !document.hidden) frame(); }, 70);

  if (!navigator.usb) { $('check').hidden = true; $('result').textContent = 'This browser cannot talk to USB devices, so a receiver will not work here. Open this page in Chrome, Edge or Opera on a computer or an Android phone.'; }
  $('check').onclick = async () => {
    $('check').disabled = true; $('result').textContent = 'Listening for two seconds';
    try {
      const r = await SDR.checkReceiver();
      $('result').textContent = !r.alive ? `${r.name} answers but sends no signal. Unplug it, wait a few seconds and plug it back in.`
        : r.share < 0.97 ? `${r.name} works, but only ${Math.round(r.share * 100)}% of the signal arrives. Plug it straight into the computer, without a hub.`
          : `${r.name} works. Pick a tool above.`;
    } catch (e) { console.error(e); $('result').textContent = SDR.usbHelp(e); }
    $('check').disabled = false;
  };
})();
