# Cassegrain antenna designer

A large dish with a small second reflector. The feed stands in the middle and looks at a hyperboloid subreflector, which spreads the wave over a paraboloid dish. The
tool finds the geometry for a frequency and a dish, works out gain, efficiency and pattern, checks the sidelobes against the ITU line for earth stations, and saves CAD
and CST files.

    pip install -r requirements.txt
    python cassegrain_antenna_tool.py

The window opens with a 4.5 m dish for 14 GHz. On Linux, Tkinter is often a separate package (`python3-tk`).

| file | purpose |
|---|---|
| `cassegrain_antenna_tool.py` | the program: window and command line |
| `cassegrain_antenna.py` | geometry, gain and pattern |
| `cassegrain_antenna_export.py` | STEP, STL, DXF, CSV and CST files, and the direct link to CST |
| `test_cassegrain_antenna.py` | checks (a few seconds) |
| `4.5 m example/` | all files of the antenna the window opens with |

## Inputs
| field | meaning |
|---|---|
| Frequency | 0.5 to 100 GHz |
| Dish diameter | 50 to 1500 wavelengths |
| f/D of the dish | focal length / diameter, 0.25 to 0.6. A deep dish (small f/D) has weaker lobes at the side, a flat one is easier to make |
| Feed angle | half angle under which the feed sees the subreflector, 8 to 40 degrees. A small angle needs a large horn |
| Edge taper | how much weaker the feed is at the edge of the subreflector. 11 to 13 dB give the most gain |
| Subreflector | empty: the diameter with the highest efficiency. Otherwise 4 to 150 wavelengths, and at most a quarter of the dish |
| Surface error | rms error of both reflectors together. A twentieth of a wavelength costs 1.7 dB |
| Supports | share of the dish that the supports of the subreflector block, seen from the front. 2 to 5 % is usual |

On the command line:

    python cassegrain_antenna_tool.py --freq 14 --diameter 4.5 --out dish
    python cassegrain_antenna_tool.py --freq 30 --diameter 2.4 --angle 25 --taper 14 --png dish.png

## Files it writes
| file | content |
|---|---|
| `name.step` | dish and subreflector as solids, in mm. The surfaces are the exact paraboloid and hyperboloid, not triangles |
| `name.stl` | the same as triangles |
| `name_profile.csv`, `name_profile.dxf` | both curves, for a template or for measuring the surfaces |
| `name_cst.bas` | macro that builds the model in CST Studio Suite |
| `name_feed.ffs` | pattern of the feed as a CST far-field source |
| `name_pattern.csv`, `name_sidelobes.csv` | main beam and near sidelobes, and all sidelobe peaks up to 30 degrees with the ITU line |

The dish has a hole in the middle for the feed. Its sheet and the rim of the subreflector are drawn 1/400 of the dish diameter thick (2 to 20 mm). Supports, ribs and the
horn are not in the model.

In CST, open a new and empty Microwave Studio project, open the macro in the VBA editor and run it. Or press **Construct in CST** on Windows (`pip install pywin32`). Then
import the feed file as a far-field source at the place of the feed, looking along +z. A dish of this size is best solved with the integral equation or the asymptotic
solver. The macro, the feed file and the direct link follow the CST documentation, but they have not been tried in a CST installation. If CST reports an error, import the
STEP file instead.

## Method
Geometry after Hannan (1961). The subreflector diameter follows Kildal's formula (1983), which balances the loss past the edge of the dish against the blocked area.

Gain and pattern come from physical optics. The feed, with a pattern of the form cos(angle)^n, drives currents on the subreflector, their near field drives currents on the
dish, and both radiate. Diffraction at the edges and the shadow of the subreflector are included. Surface errors follow Ruze's formula. Supports lower the gain by the square
of the free area. Both raise the sidelobes, which is not in the pattern. Losses in the horn and reflections are left out as well, so a real antenna has a little less gain.

The sidelobe line is 29 - 25 log(angle) dBi from Recommendation ITU-R S.580-6, from 1 degree (or 100 wavelengths / diameter) to 20 degrees. At least 90 % of the peaks should be
below it. From 20 degrees on the line of Recommendation S.465-6 is drawn.

## Checks
* Every ray from the feed leaves parallel to the axis, and all ways to the opening are equal within a billionth of a millimetre.
* Five antennas of 50 to 210 wavelengths were compared with a rigorous solution (method of moments for bodies of revolution, from the Reflector Antenna Design Tool on this
  site), with a hole as large as the subreflector in the dish. For 100 wavelengths and more, the gain agrees within 0.15 dB, for 50 wavelengths within 0.35 dB.
* The first sidelobe agrees within 3 dB, for the 4.5 m example within 1 dB. There, 91 % of the sidelobe peaks are below the ITU line here, and 95 % in the rigorous solution.
* Without a horn or a hole in the middle, waves run back and forth between dish and subreflector. In small antennas this changes the gain by about 1 dB. A horn or an absorber
  in the middle of the dish prevents it.
