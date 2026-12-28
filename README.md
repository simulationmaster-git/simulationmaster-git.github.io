# Antenna Lab

Open antenna and microwave designs, with free design tools. Download the CAD models, drawings and CST projects, then build your own. Everything here is free to use.

Live site: https://openantennalab.com/

This repository is a GitHub Pages user site. Files in the repository root are served at the address above. There is no build step: edit a file, commit it, and the site updates. The `CNAME` file holds the domain name, so keep it.

## Designs

| Design | Page | What you get |
|--------|------|--------------|
| Simple antennas | `SIMPLE.html` | Calculator for ground plane, dipole, J-pole and collinear antennas from bare or insulated wire, a Python designer, and four examples |
| Standard gain horn | `SGH.html` | X-band horn on a WR-90 flange, and a horn calculator |
| 2.4 GHz patch antenna | `PATCH.html` | Inset-fed patch with an SMA connector, and a patch calculator |
| Slotted waveguide antenna | `SLOT.html` | Slot calculator, and Python and MATLAB designers that build an edge-slotted waveguide in CST |
| Helical antenna | `HELIX.html` | Calculator with a method-of-moments solver, a Python designer, and a 2.4 GHz example with a printable holder |
| Quadrifilar helix antenna | `QFH.html` | Calculator for the satellite antenna with two loops, a Python designer, and a 137.5 MHz example with a printable head |
| Cassegrain antenna | `CASSEGRAIN.html` | Calculator with physical optics and an ITU sidelobe check, a Python designer, and a 4.5 m example for 14 GHz |
| Yagi antenna | `YAGI.html` | Calculator with a method-of-moments solver, a Python designer, and a 437 MHz example with printable holders |
| Flat panel phased array | `ARRAY.html` | Calculator with a full-wave solver and beam steering, a Python designer, and a 10 GHz example with files for the board maker |
| Frequency selective surface | `FSS.html` | Calculator with a full-wave solver, a Python designer, and a 10 GHz example with files for the board maker |

The horn and the patch each come with a STEP model, a PDF drawing, a CST project and SolidWorks files. More designs are planned.

## Software tools

Listed on `Software.html`, linked from the home page.

| Tool | Language | Anchor on `Software.html` |
|------|----------|---------------------------|
| Reflector antenna design tool | Python | `#reflector` |
| Waveguide filter design tool | Python | `#waveguide_filter` |
| Waveguide mode simulator | Python | `#waveguide_modes` |
| Waveguide horn simulator | Python | `#horn_simulator` |
| Frequency selective surface (FSS) designer, with its own page `FSS.html` | Python | `#fss` |
| Corrugated horn and reflector design tool | Python (MATLAB: horn geometry only) | `#corrugated` |
| Reflectarray design tool | Python or MATLAB | `#reflectarray` |
| Ultimate antenna design tool (gain and efficiency from measured patterns) | MATLAB | `#ultimate` |

## Calculators

`Calculators.html` runs in the browser: link budget, receiver noise figure, power density and field strength, dish antenna, microstrip, rectangular waveguide, waveguide modes (rectangular and circular), coaxial line, VSWR and return loss, matching network, attenuator, power units and wavelength. The antenna calculators are on the design pages.

## Modulation

`Modulation.html` compares modulation types: AM, SSB, FM, PM, OOK, FSK, GMSK, PSK and QAM, with a section on OFDM, frequency hopping, direct sequence and LoRa. It simulates the signals in the browser and has a bandwidth and signal calculator. Everything it draws is worked out in `assets/modulation.js`.

## Ground station

`Ground-Station.html` has tools for a station that works with a geostationary satellite: dish pointing with a sky plot, a check whether the dish has to track, Sun outage times with a calendar file, G/T measured with the Sun, a link budget with uplink, downlink and rain, C/N from the levels on a spectrum analyser, and the power that carriers can have when they share an amplifier. The solar flux can be fetched from NOAA. Everything it works out is in `assets/groundstation.js`, `assets/satellite-link.js` and `assets/carrier.js`, with the sources at the top. What people type stays in their own browser.

## Reading

`Deep-Space.html` explains how NASA talks to Voyager and other deep space probes: the parts on the spacecraft, the Deep Space Network, a link budget at one light-day, codes, and lessons from six missions. Five more pages go deeper, each with calculators:

- `Deep-Space-Navigation.html`: distance, Doppler shift and angle, and what one station learns in a day
- `Deep-Space-Signal.html`: carrier and data, the loop that locks on, tones, and dishes that work together
- `Deep-Space-Laser.html`: laser against radio, pulses in time slots, aiming ahead, clouds
- `Deep-Space-Relays.html`: relays at Mars, delay-tolerant networking, planets behind the Sun, and who listens
- `Deep-Space-Reception.html`: whether a small dish can hear a probe, with a simulated waterfall, parts and frequencies

`5G-NTN.html` explains 5G over satellites: how it works, orbits, challenges, 3GPP releases and bands. All of them list their sources at the end. The numbers in the drawings and charts are worked out in `assets/deep-space.js`, `assets/deep-space-math.js` and `assets/ntn.js`. Some things change, so check them now and then: the status of Voyager 1 and of the 70 m dish at Goldstone, the relays at Mars, the services in the first table of the 5G page, and the 3GPP releases.

## Repository contents

- `index.html`: home page
- `SIMPLE.html`, `SGH.html`, `PATCH.html`, `SLOT.html`, `HELIX.html`, `QFH.html`, `CASSEGRAIN.html`, `YAGI.html`, `ARRAY.html`, `FSS.html`: design pages
- `Software.html`: software tools page
- `Calculators.html`: RF calculators
- `Modulation.html`: modulation comparison
- `Ground-Station.html`: ground station tools
- `Deep-Space.html` and the five `Deep-Space-….html` pages, `5G-NTN.html`: reading pages
- `sdr/`: SDR Lab, receiver tools for an RTL-SDR dongle and GNU Radio projects, with its own `sdr/README.md`
- `files.js`: file lists and the "Download all" ZIP buttons
- `assets/styles.css`: the look of every page
- `assets/viewer.js`: the 3D viewer
- `assets/calculators.js`: antenna and RF formulas; `rf.js`, `horn.js` and `patch.js` connect them to the pages
- `assets/slot-array.js`: formulas for the slotted waveguide calculator, the same as in the Python designer; `slot.js` connects them to the page
- `assets/helix-antenna.js`, `assets/cassegrain-antenna.js`: solvers for the helix and the Cassegrain, the same as in the Python designers. They run in a background thread. `helix-shape.js` makes the shapes of the helix, `helix.js` and `cassegrain.js` connect everything to the pages
- `assets/yagi-antenna.js`, `assets/array-antenna.js`: solvers for the Yagi and the phased array, the same as in the Python designers. `yagi-shape.js` and `array-shape.js` make their shapes and files, `yagi.js` and `array.js` connect everything to the pages
- `assets/wire-solver.js`: currents on bare and insulated wires, for the simple antennas and the quadrifilar helix. `simple-antennas.js` and `qfh-antenna.js` find the sizes with it, the same as the Python designers. `wire-shape.js`, `simple-shape.js` and `qfh-shape.js` make the shapes and files, `simple.js` and `qfh.js` connect everything to the pages
- `assets/fss-surface.js`: solver for frequency selective surfaces, the same as in the Python designer. `fss-shape.js` makes the shapes, waves and drawings, `fss.js` connects them to the page
- `assets/modulation.js`: signals and formulas for the modulation page; `modulation-page.js` draws them
- `assets/groundstation.js`: formulas for the ground station page; `satellite-link.js` has its link budget and rain maps, `carrier.js` its analyser and amplifier sums, and `groundstation-page.js` runs its tools
- `assets/deep-space.js`, `assets/ntn.js`: formulas, drawings and charts for the reading pages
- `assets/deep-space-math.js`: formulas for the five deep space pages: planets, Doppler shift, view times, carrier lock, radio and laser links. `deep-space-kit.js` has what these pages share, such as the moving drawings and the fields. `deep-navigation.js`, `deep-signal.js`, `deep-laser.js`, `deep-relays.js` and `deep-reception.js` run one page each
- `assets/charts.js`: line charts; `assets/data/tool-examples.json` holds the example results on `Software.html`
- `assets/models/`, `assets/img/`, `assets/fonts/`: 3D models for the viewer, pictures, and the Barlow typeface (SIL Open Font License)
- `designs/`, `Codes/`: the files people download

## Common changes

**Add files to a design.** Upload them to its folder in `designs/` or `Codes/`. They show up on the page by themselves, because the lists are read from GitHub. Each page also contains a written copy of its list, which is used when GitHub cannot be reached.

**Add a design.** Copy one design page and change its text. On the home page, copy one `<li>` block in the Designs section.

**Show a 3D model.** Export binary STL in millimetres from CST or SolidWorks into `assets/models/`, then point `data-parts` at it, for example `data-parts="assets/models/my-horn.stl brass"`. Materials are `brass`, `copper`, `board`, `steel`, `white`, `gold`, `wood` and `dark`, and `amber` and `light` for waves. The top of `viewer.js` explains the other settings.

**Change the stylesheet or a script.** Browsers keep their own copy of these files for a while, and an old copy can break a new page. The pages in the main folder therefore ask for them with a number at the end, such as `assets/styles.css?v=4`. After changing one of these files, raise its number in every page that uses it.

**Add a page.** List its address in `sitemap.xml`, so that search engines find it.

**Add simulation results.** `SIMPLE.html`, `PATCH.html`, `SLOT.html`, `HELIX.html`, `QFH.html`, `CASSEGRAIN.html`, `YAGI.html`, `ARRAY.html` and `FSS.html` contain a commented-out Results section to fill in.

## Contact

Show what you built, ask a question or suggest a design in the [discussions](https://github.com/simulationmaster-git/simulationmaster-git.github.io/discussions). Or write to sdm.simulation@gmail.com

The pages link to the categories Show and tell and Q&A. If you rename or delete one of them, change the links in the section "Built one?" of the design pages and in the section Contact of the home page.

## Disclaimer

Designs are shared as-is, with no warranty. Check your local RF regulations and safety rules before you build or transmit.
