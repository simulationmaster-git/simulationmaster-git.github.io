# Reflectarray design tool

Designs a flat surface of printed elements that reflects the wave of a feed into one or several beams. Every element gets the size whose reflection
phase makes up for the path from the feed. The tool calculates the elements, the gain, the losses, the pattern and the bandwidth, and writes the
artwork for the board.

    pip install -r requirements.txt
    python reflectarray_tool.py

Press **Preview** for the default design (190 mm, 32 GHz). On Linux, Tkinter is often a separate package (`python3-tk`).

| file | purpose |
|---|---|
| `reflectarray_tool.py` | the program: window and command line |
| `reflectarray.py` | phases, sizes, feed, gain, pattern, bandwidth |
| `unit_cell.py` | reflection of an element in a periodic grid: method of moments, boards with a ground plane, any direction of incidence |
| `reflectarray_export.py` | tables, DXF, Gerber, CST |
| `test_reflectarray.py` | checks (under a minute) |
| `data.txt`, `data2.txt` | two examples of element data |
| `reflectarray_gui_v5.m`, `.fig`, `coord.jpg` | MATLAB version: phase, sizes and CST model |

## Inputs
| group | field | meaning |
|---|---|---|
| Surface | Shape, Width or diameter, Height | circle or rectangle |
| | Cell x, y | distance between the elements, usually half a wavelength or less |
| Feed | x, y, z | phase centre, measured from the middle of the surface; z is the height above it |
| | Aim x, y | point on the surface that the feed looks at |
| | Pattern given as, Value | exponent q of cos^q (field), gain in dBi, or edge taper in dB including the longer path to the edge |
| | Polarisation | x, y, RHCP or LHCP of the feed. The reflection reverses the sense of circular polarisation |
| | Feed blockage | diameter of the shadow of the feed, 0: none |
| Beam | Theta, Phi | direction: theta from the normal of the surface, phi from the x axis |
| | More beams | `theta, phi, dB; theta, phi, dB; ...` |
| | Phase reference | constant added to every phase; the tick box finds the best one |
| Element | Element, Width / size | square patch, cross dipole, circular patch, square ring, ring and patch |
| | Permittivity, Loss tangent, Board | layer under the metal |
| | Foam | second layer between board and ground plane, 0: none |
| | real angle of incidence | calculates every element for the direction that it sees the feed in (slower) |
| | Smallest / Largest size, Smallest gap | limits; 0: automatic |
| | Round sizes to, Phase bits | manufacturing step; 1, 2, 3 ... bits allow only 2, 4, 8 ... phases |
| | Etching error | the report shows the gain with all sizes larger and smaller by this |

**Get element data...** reads your own element data instead of using the solver: a text file with phase (deg), size (mm) and, optionally, loss (dB) in each line.
**Bandwidth** and **Feed distance** have their own buttons on their tabs. **Stop** ends a calculation.

## Files from Export
`_elements.csv` (position, phase, size), `_pattern.csv`, `.dxf` (layers METAL and BOARD, mm), `_top.gbr` and `_outline.gbr` (Gerber), `_cst.bas` (macro that builds
board, ground plane and elements in CST Studio Suite) and `.json` (all inputs). In the DXF a ring is two closed lines; the metal is between them.
**Construct in CST** sends the same model to CST on Windows (`pip install pywin32`). The CST macro and the direct link have not been tried in a CST installation yet.

## Command line
    python reflectarray_tool.py --out array --png array.png --auto-ref --band 29 35
    python reflectarray_tool.py --theta-deg 25 --feed-x-mm -70 --feed-z-mm 150 --element "Ring and patch" --h-mm 0.787 --out tilted
    python reflectarray_tool.py --data-file data2.txt --out as_matlab

`-h` lists all options.

## How it works
    phase(i) = k (R_i - r_i . r0) + reference        R_i: feed to element i, r0: direction of the beam

The same formula as in the MATLAB version, and with the same inputs the sizes are the same. The field of the feed at every element, times the reflection of the
element, gives the wave that leaves the surface. The far field is the sum over all elements, scaled so that it carries the power that leaves them. Gain is relative
to the power radiated by the feed, so it includes spillover, phase errors and losses in board and metal.

## How far to trust the numbers
* Element solver: compared with a separate time-domain simulation (FDTD) of a square patch from 8 to 12 GHz the phase agrees within 1 deg, and within 4 deg
  where it changes fastest. The mesh error corresponds to less than 0.3 % of the element size.
* Whole array: compared with FDTD simulations of five complete arrays of 9 x 9 elements (beam at 0, 25 and 40 deg, both polarisations) the beam points in the
  same direction. Its level agrees within 0.1 to 0.4 dB in four cases and is 1.1 dB too high in one (25 deg, field across the plane of the beam).
* Not included: loss and reflection of the feed itself, its direct radiation past the surface, struts, and the edge of the board.
* Neighbours of different size are treated as equal neighbours (local periodicity). This is usual for reflectarrays and good where the size changes slowly.
* With data from a file the bandwidth is an upper limit, because the file gives the phase at one frequency only.

## Corrected in the MATLAB version (December 2026)
* *Phase reference* is in degrees, as the window says. It was used as radians.
* Phases below the end of the element data got the first size of the file instead of the nearest one.
* The CST frequency range follows the design frequency. It was fixed at 2.2 to 2.6 GHz.
* The picture is found next to the program, the preview shows x to the right and y upwards, and the labels say *Antenna Diameter*, *Theta* and *Phi*.
