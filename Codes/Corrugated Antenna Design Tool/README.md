# Antenna design tool: corrugated horns and reflectors

Designs a corrugated horn from a frequency range, analyses it by mode matching, and uses it as the feed of a standard dish, a Cassegrain, or a
reflector whose surface is optimised for the beam you ask for. Results can be checked in full wave (method of moments).

    pip install -r requirements.txt
    python corr_antn_desg_tool.py

Every option is explained in `antenna_design_tool_manual.pdf`. On Linux, Tkinter is often a separate package (`python3-tk`).
`Corr_Antn_Desg_Tool.m` and `.fig` are the MATLAB version, which generates the horn geometry only.

## Files

| file | purpose |
|---|---|
| `shaped_reflector.py` | single reflector: rim, free-form surface, PO with exact gradients, STL / CSV / NPZ export |
| `shaped_cassegrain.py` | Cassegrain: free-form subreflector and / or main reflector, exact gradients of both |
| `shaped_optimizer.py` | goals, sidelobe limits, optimiser, build errors, full-wave check and refinement, band sweep, plots, command line |
| `feed_position.py` | horn beside the focus: position, aim, tilt, beam report, feed scan |
| `step_export.py` | STEP (AP214) files: every reflector as one trimmed B-spline surface |
| `test_shaped.py` | 111 checks (about 5 minutes; `--quick` skips the 3D MoM) |
| `corr_antn_desg_tool.py` | the program: window and command line |
| `corrugated_horn.py`, `horn_mm.py`, `horn_optimizer.py`, `swe.py` | horn geometry, mode matching, optimiser, spherical waves |
| `po_reflector.py`, `feed_reflector.py`, `cassegrain.py`, `reflector_optimizer.py` | standard dish and Cassegrain, physical optics, best proportions |
| `reflector_mom.py`, `mom_*.py`, `horn_adapter.py` | full-wave solvers |
| `cst_export.py` | export to CST Studio Suite, directly or through MATLAB |

SciPy 1.15 or newer is needed by `swe.py`.

## GUI
1. *Analysis* tab: **Analyze**.
2. *Shaped reflector* tab: choose the antenna (single reflector, or Cassegrain with sub / main / both shaped), the beam and the limits.
   A Cassegrain takes its geometry from the *Cassegrain* tab.
3. **Optimize shape**, then Verify, Refine in full wave, Tolerances, Band sweep, Export.

### Horn beside the focus
Row *Horn position* on the *Reflector*, *Cassegrain* and *Shaped reflector* tabs. This is not *Offset / D*, which cuts the dish from the side of a
paraboloid and leaves the horn at the focus; both can be combined.
| field | meaning |
|---|---|
| x, y, z (mm) | distance of the phase centre from the focus (Cassegrain: the focus near the horn); x along the offset, y across, z along the beam |
| Aim | keep axis: move without turning; reflector centre: also turn to look at the centre of the dish or subreflector |
| Tilt x, y (deg) | turn about the phase centre; positive moves the lit spot to +x / +y |
| Feed scan | 11 positions along x, y or z: beam direction, gain, sidelobes, width; can be saved as a table |

*Run* then compares the horn as placed with the horn at the focus. **Analyze shape** on the *Shaped reflector* tab does the same for a shape without
optimising it; **Optimize shape** shapes the surface for the horn where it stands (not with a `radial` surface, which is the same all around).

### Sidelobe limit (off by default)
| option | "Value" |
|---|---|
| below coverage (dB) | dB below the worst gain in the coverage area |
| absolute (dBi) | dBi |
| envelope A, B | two numbers: A - B log10(theta) dBi, theta in degrees from the beam centre |
| from file | asks for a text file: theta (deg), limit (dBi) |
| ITU-R S.465-6, S.580-6, FCC 25.209 | not used |

"from" / "to" are the angles from the edge of the coverage between which the limit holds; blank = automatic. The published masks are applied to
every sidelobe in every direction, which is stricter than the texts (S.580 asks for 90 % of the peaks; 25.209 allows some excess).

### Build errors
"surface" is the rms surface error, "feed" the feed position error (standard deviation per axis), both in mm.
* **Tolerances** shows what these errors do to the finished design.
* Tick **in optimiser** before *Optimize shape*: the goals then have to hold for the design and for 20 simulated antennas with errors at the same
  time. The result is judged with 40 other antennas, and the report says how large the errors may be so that 90 % of the antennas pass.
* Errors scatter power into the sidelobes whatever the shape is. If they are too large for the limits, the design is made for smaller errors and
  the report shows the errors that it does tolerate.

### Full wave
Tick **full wave** to use the MoM for *Band sweep* and *Export*. The export then also has complete cuts (theta -180 to 180 deg, phi = 0, 45, 90 deg).
Without it, the pattern file is the PO result. **Refine in full wave** re-optimises until the limits hold in the MoM solution.

## Export
`name.step` (all reflectors in one file, millimetres, beam axis = z, vertex of the unshaped main reflector at the origin; within about 0.003 mm of the
design), STL, CSV, NPZ (to continue later with *Load design*), and the far-field pattern.

## Command line
    python corr_antn_desg_tool.py --analyze horn.png --swe feed.npz

    # single offset reflector, sidelobes 15 dB below the coverage, made for 0.1 mm surface and 0.3 mm feed errors
    python shaped_optimizer.py --feed feed.npz --diameter 1.2 --fd 1.3 --offset 0.62 --polygon "-3,-1; 2,-2; 3,1; -1,2" \
        --sll 15 --guard 2.5 --robust 0.1 0.3 --out dish --png dish.png

    # Cassegrain with a shaped subreflector and an envelope 29 - 25 log(theta), refined and exported in full wave
    python shaped_optimizer.py --feed feed.npz --diameter 2.4 --cassegrain sub --basis radial --sidelobes 29,25 --refine 6 \
        --out cass --fullwave-pattern --png cass.png

    # horn 60 mm beside the focus of a standard dish: beam report; table of a feed scan
    python shaped_optimizer.py --feed feed.npz --diameter 1 --fd 1.2 --offset 0 --feed-shift-mm 60 0 0 --feed-aim centre --analyze
    python shaped_optimizer.py --feed feed.npz --diameter 1 --fd 1.2 --offset 0 --feed-scan x 150 --out scan

`--sidelobes` takes off, below, absolute, two numbers A,B, a file name, or a mask name such as "ITU-R S.465-6". `-h` lists everything.

## Which options
* Surface: `radial` for axisymmetric designs (this makes the full-wave tools fast at any size); `poly` order 6-10 for contoured beams; `bspline`
  for local features.
* The rim (single reflector only) is optimised at constant area; its largest radius may grow by 20 %.
* With several frequencies the horn stands in one place (its mean phase centre at the focus).

## How far to trust the numbers
* Single reflectors: PO within about 0.3 dB of the MoM, also for small dishes.
* Horn beside the focus: dish within 0.1 dB and 0.03 deg of the MoM, Cassegrain (pencil beam) within about 0.1 dB. The horn body is not modelled;
  a horn outside the shadow of the subreflector would block part of the beam.
* Cassegrain, pencil beam: gain within about 0.4 dB for subreflectors of 4 to 10 wavelengths.
* Cassegrain, shaped beam: up to about 2 dB in the coverage and 5 dB in the sidelobes. Use *Refine in full wave*.
* The full-wave model of a Cassegrain is open in the centre of the main reflector, in the shadow of the subreflector, where a real antenna has its
  feed or a vertex plate. "radiated / feed power" in the report should be close to 1; the remaining difference (a few per cent) is a standing wave
  between horn, subreflector and dish, about +-0.2 dB. The horn body and the struts are not modelled.
* The full-wave tools cover axisymmetric designs of any size and others up to about 14 wavelengths.
