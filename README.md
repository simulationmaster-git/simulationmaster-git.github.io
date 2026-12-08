# simulationmaster-git.github.io

Site for microwave designs.
Live site: https://simulationmaster-git.github.io/

## Repository contents

| File | Description |
|------|-------------|
| `index.html` | Site landing page |
| `SGH.html` | SGH design page |
| `fss_tool.py` | FSS Unit Cell Simulator (desktop Python tool, see below) |

## FSS Unit Cell Simulator (`fss_tool.py`)

A desktop tool (tkinter + matplotlib) for frequency selective surface (FSS) unit cells. Pick an element and a lattice, set the dimensions, and it computes S21 and S11 versus frequency.

### Features

- **Elements (10):** circular ring, square loop, square patch, circular patch, cross dipole, Jerusalem cross, tripole, square aperture, circular aperture, cross slot
- **Lattices:** square or triangular (triangular is solved as a 1 x sqrt(3) supercell holding two elements)
- **Excitation:** TE or TM, oblique incidence (theta), frequency sweep
- **Substrate:** slab with eps_r, loss tangent and thickness, air on both sides
- **Outputs:** S21/S11 in dB or S21 phase, minimum |S21|, -10 dB band, first -3 dB point, grating-lobe onset, current density map, CSV export
- **Update view:** redraws the unit cell geometry without running a simulation

### Solvers

| Solver | Description | Elements |
|--------|-------------|----------|
| **MoM** | Periodic Method of Moments. The cell is rasterised to pixels, with rooftop basis functions and a Floquet-mode spectral Green's function. The substrate is handled with a transmission-line model per Floquet mode. | all |
| **Circuit** | Analytic equivalent circuit (Marcuvitz / Langley-Drinkwater style strip-grating inductance and gap capacitance). Fast, approximate. | ring, loop, patch, aperture grid |
| **Both** | Overlays the two for comparison | ring, loop, patch, aperture grid |

### Install and run

```bash
pip install numpy matplotlib
python fss_tool.py
```

tkinter ships with most Python installs. On Debian/Ubuntu use `sudo apt install python3-tk`.

### Accuracy and convergence

- Treat **MoM** as the reference and the **circuit** model as a quick first estimate (roughly 5 % in resonance frequency, worse as the period approaches a wavelength).
- MoM accuracy depends on the pixels per period `N` and the Floquet modes `M`. Keep **M >= N/2**; the tool warns if M is too small.
- Defaults are `N = 32`, `M = 16` (about 0.7 s per frequency point for a patch). For final results use `N = 48`, `M = 24` (several seconds per point).
- Strips should be at least 2 pixels wide; the view warns when they are not.
- Aperture elements produce many unknowns; reduce `N` if they are slow.
- Results are not valid for frequencies above the grating-lobe onset (shaded in the plot).

### Validation performed

- Power balance (|R|^2 + |T|^2 = 1 for lossless cases), including oblique TE/TM on a substrate and the triangular lattice.
- Babinet check on a patch and its complementary aperture screen (within about 2 % at the default mesh, about 1 % at N = 48, M = 24).
- MoM and circuit loop resonances agree to about 2 % once MoM is converged.

### Model limitations

- Infinitely thin, perfectly conducting (PEC) screen; no conductor loss.
- Single screen on a single dielectric slab, no multilayer stacks.
- Pixelated geometry; curved edges are staircased.
- No full-wave validation against third-party solvers has been done, so verify critical designs with a commercial tool.

## Hosting note

This repository is a GitHub Pages user site. Files in the repository root are served at https://simulationmaster-git.github.io/.
