# Antenna Lab

Open antenna and microwave designs. Download the STEP files and simulation results, then build your own. Everything here is free to use.

Live site: https://simulationmaster-git.github.io/

This repository is a GitHub Pages user site. Files in the repository root are served at the address above.

## Designs

Each design page offers:

- **CAD files:** STEP models you can open in any CAD tool or send to a machine shop.
- **Simulation results:** S-parameters, radiation patterns and gain, as plots and downloadable data.
- **Build notes:** dimensions, materials and tips for making it yourself.

| Design | Page | Notes |
|--------|------|-------|
| Standard gain horn | `SGH.html` | Standard gain horn designs for different frequency bands |
| 2.4 GHz patch antenna | `PATCH.html` | Planar patch antenna for the 2.4 GHz band |
| Slotted waveguide antenna | `SLOT.html` | MATLAB designer for slotted waveguide antennas |

More designs are planned.

## Software tools

Listed on `Software.html`, linked from the home page.

| Tool | Language | Anchor on `Software.html` |
|------|----------|---------------------------|
| Ultimate antenna design tool | MATLAB | `#ultimate` |
| Reflectarray tool | MATLAB | `#reflectarray` |
| Corrugated antenna design tool | MATLAB | `#corrugated` |
| Reflector antenna design tool | Python | `#reflector` |
| Waveguide filter design tool | Python | `#waveguide_filter` |
| Frequency selective surface (FSS) design tool | Python | `#fss` |

### FSS design tool (`fss_tool.py`)

A tkinter desktop tool for FSS unit cells. Choose an element and a lattice, set the dimensions, and it computes S21 and S11 versus frequency.

- **Elements:** circular ring, square loop, square patch, circular patch, cross dipole, Jerusalem cross, tripole, square aperture, circular aperture, cross slot
- **Lattices:** square or triangular
- **Solvers:** periodic Method of Moments (all elements) and an analytic equivalent circuit (ring, loop, patch, aperture grid only)
- **Excitation:** TE or TM, oblique incidence, a slab substrate (eps_r, loss tangent, thickness)
- **Outputs:** S21/S11 in dB or phase, -10 dB band, grating-lobe onset, current density map, CSV export

Install and run:

```bash
pip install numpy matplotlib
python fss_tool.py
```

Accuracy: treat MoM as the reference and the circuit model as a quick estimate. Keep the Floquet modes M at least half the pixels per period N (defaults N = 32, M = 16). The screen is modelled as an infinitely thin PEC sheet on a single dielectric slab. It has not been checked against a commercial full-wave solver, so verify critical designs independently.

## Repository contents

- `index.html`: home page (designs, software tools, contact)
- `SGH.html`, `PATCH.html`, `SLOT.html`: design pages
- `Software.html`: software tools page

## Contact

Questions, corrections or ideas for a new design: sdm.simulation@gmail.com

## Disclaimer

Designs are shared as-is, with no warranty. Check your local RF regulations and safety rules before you build or transmit.
