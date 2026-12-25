# SDR Lab

Five tools for an RTL-SDR dongle that run in the browser, and seven projects for GNU Radio. There is nothing to install on the website: these are plain files with no build step.

| Page | What it does |
|------|--------------|
| `index.html` | Start page, set-up steps and a receiver check |
| `spectrum.html` | Spectrum analyser with waterfall, sweeps, markers and CSV export |
| `radio.html` | FM, AM and SSB radio, with WAV recording |
| `aircraft.html` | Aircraft map: Mode S and ADS-B decoder for 1090 MHz |
| `satellites.html` | Pass times and pictures from Meteor-M satellites (LRPT, 137 MHz), and NOAA APT pictures from recordings |
| `pattern.html` | Records antenna patterns and works out beamwidth and front-to-back ratio |
| `gnuradio.html` | Seven GNU Radio projects to download, each with a demo that needs no dongle |

## Put it on the site

Upload the whole `sdr` folder to the root of the repository, next to `index.html`. On GitHub: **Add file**, **Upload files**, then drag the folder in. The pages appear at https://simulationmaster-git.github.io/sdr/

To link to it from the home page, add this line to the menu in the main `index.html`, after Calculators:

```html
<a href="sdr/index.html">SDR Lab</a>
```

and this block in the Software tools section, inside the "In your browser" list:

```html
<li><a href="sdr/index.html">SDR Lab</a><span>Use an RTL-SDR dongle in the browser: spectrum analyser, radio, aircraft map, weather satellite pictures and antenna patterns. Plus seven GNU Radio projects to download.</span></li>
```

## What it needs

- A dongle with an RTL2832U and an R820T, R860 or R828D tuner, such as the RTL-SDR Blog V3.
- Chrome, Edge or Opera on a computer or an Android phone. Other browsers can run the demos and open recordings.
- The page must come from an `https://` address or `localhost`, because browsers only allow USB access there. To try changes on your own computer, run `python3 -m http.server` in the folder above `sdr` and open http://localhost:8000/sdr/

## GNU Radio projects

These run in GNU Radio 3.10.6 or newer, not in the browser. On Windows and Mac, [Radioconda](https://github.com/ryanvolz/radioconda) installs everything. On Ubuntu 24.04, Debian 13 and newer, use `sudo apt install gnuradio gr-osmosdr`.

Open a `.grc` file in GNU Radio Companion and press play. Files ending in `_demo.grc` make their own signal and need no dongle.

| Folder in `gnuradio/` | What it does | Extra parts |
|------|--------------|-------------|
| `fm-radio-text` | FM stereo, with the station name and text hidden in the signal (RDS) | None |
| `vor-bearing` | Your bearing from an aircraft beacon (VOR), and its Morse name | None |
| `packet-radio` | Text and positions from the Space Station and radio amateurs (AX.25, APRS) | None |
| `meteor-echoes` | Counts meteors by the echoes of the GRAVES radar, in Europe | None |
| `weather-maps` | Weather charts sent to ships by shortwave (radiofax) | A long wire. Needs the V3. |
| `hydrogen-line` | Hydrogen in the Milky Way at 1420 MHz, by speed | A dish or horn, and an amplifier |
| `antenna-match` | Return loss and SWR of an antenna | A noise source and a directional coupler |

`hydrogen-line` puts 4.5 V on the antenna cable to power an amplifier. Delete `,bias=1` in the RTL-SDR block if you do not want that.

Results are saved in a folder called `sdr-lab` in your home folder. If you change a flowgraph, also replace it in `gnuradio/gnuradio-projects.zip`, which is what the big download button gives out.

## Files

- `sdr.css`: the look of every page. Colours and type follow the main site's `assets/styles.css`, copied so that the folder works on its own.
- `js/receiver.js`: talks to the dongle, plays recordings and runs the demos
- `js/worker.js`: the engine, which runs in the background
- `js/dsp.js`: FFT, filters and other signal processing
- `js/modes.js`: aircraft decoder
- `js/lrpt.js`: Meteor-M decoder, from radio signal to picture
- `js/apt.js`: NOAA picture decoder
- `js/demo.js`: the simulated signals
- `js/scope.js`, `bands.js`, `passes.js`, `place.js`: spectrum display, band names, satellite passes, location
- `js/spectrum.js`, `radio.js`, `aircraft.js`, `satellites.js`, `pattern.js`, `start.js`: one script for each page
- `data/orbits.js`: satellite orbits, used when fresh ones cannot be fetched
- `gnuradio/`: the GNU Radio flowgraphs, one folder for each project
- `img/`: pictures of the GNU Radio projects

## Recordings you can open

- WAV with two channels (I and Q), 8, 16 or 32 bits
- Raw samples: `.cu8`, `.bin`, `.iq` and `.raw` as 8-bit, `.cs16` as 16-bit, `.cf32` as 32-bit float
- The aircraft page needs 2 MHz recordings. `rtl_sdr -f 1090000000 -s 2000000 flight.bin` makes one.
- NOAA pictures come from an ordinary sound recording (WAV, MP3, OGG, FLAC).

## Outside services

- The aircraft map loads its background from OpenStreetMap.
- The satellite page fetches orbits from CelesTrak, at most twice a day.

Nothing you receive is sent anywhere. Your location is kept in the browser only.

## Other people's work

In `vendor/`, each with its licence:

- [webrtlsdr](https://github.com/jtarrio/webrtlsdr) by Jacobo Tarrio, Apache 2.0: the USB driver
- [Leaflet](https://leafletjs.com), BSD 2-Clause: the map
- [satellite.js](https://github.com/shashwatak/satellite-js), MIT: satellite positions

The Meteor-M decoder follows the packet layout documented by [meteor_decode and meteor_demod](https://github.com/dbdexter-dev) by dbdexter-dev, MIT. The Barlow typeface is under the SIL Open Font License, in `fonts/`.
