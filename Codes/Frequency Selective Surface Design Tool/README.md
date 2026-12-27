# Frequency selective surface designer

A pattern of metal pieces on a thin board, or of holes in a metal sheet, that blocks or passes one band. The tool finds the sizes for a frequency and a board, shows what
passes and what is reflected for waves from any angle, and saves CAD, board, circuit and CST files.

    pip install -r requirements.txt
    python fss_tool.py

The window opens with square loops that block 10 GHz for waves from 30 degrees. On Linux, Tkinter is often a separate package (`python3-tk`).

| file | purpose |
|---|---|
| `fss_tool.py` | the program: window and command line |
| `fss.py` | the solver, and the search for the sizes |
| `fss_export.py` | STEP, DXF, Gerber, Touchstone, CSV and CST files, and the direct link to CST |
| `test_fss.py` | checks (about a minute) |
| `10 GHz example/` | all files of the pattern the window opens with |

## Inputs
| field | meaning |
|---|---|
| Frequency | 0.3 to 110 GHz |
| This band | pieces of metal block it, holes in metal pass it |
| Shape | square loop, ring, cross, Jerusalem cross, tripole, square or round. Squares and round pieces have their band close to the frequency at which a second beam appears, so they suit small angles only |
| Lattice | square or triangular. In a triangular one, every second row is moved by half a distance |
| Distance, size | from middle to middle, and the outer size of a piece or hole. For a tripole, the size is the circle through the ends of its arms. The end strips of a Jerusalem cross are half as long as the cross. Leave both empty, and the tool works them out with a gap of 10 % of the distance. Enter the distance, and it looks for the size. Enter the size, and it only calculates |
| Width of the strips or slots | 2 % of the distance to 25 % of the size. Empty: 8 % of the size |
| Board behind the metal, board in front of it | a material from the list, or your own dielectric constant (1 to 13) and loss tangent, and the thickness. Empty thickness: no board |
| Layers | two layers give steeper edges, and a blocked band gets wider. The second panel is the same one turned over, with its top edge down. Empty distance: a quarter of a wave |
| Angle, direction | of the wave, 0 to 75 degrees from straight ahead. The sizes are chosen for this angle, in the middle between TE and TM. Direction 0 is along the rows |
| Also show | a second frequency, for example the other band of a subreflector |
| Panel | width and height for the drawing and the Gerber file |

TE means that the electric field is parallel to the surface, TM that the magnetic field is.

On the command line:

    python fss_tool.py --freq 10 --shape loop --theta 30 --out loop
    python fss_tool.py --freq 20 --band pass --shape ring --layers 2 --foam 1.05 --png ring.png
    python fss_tool.py --freq 12 --shape jerusalem --p 6 --other 4 --height 0.25

## Files it writes
| file | content |
|---|---|
| `name.step` | boards and copper of a part of the panel, at most 8 x 8 pieces, in mm |
| `name.dxf` | drawing of the whole panel, with the layers BOARD and COPPER |
| `name_copper.gbr`, `name_outline.gbr` | Gerber files for the board maker, seen from the front. For two layers, order two of the same panel and turn the second one over, with its top edge down |
| `name_te.s2p`, `name_tm.s2p` | S-parameters at the chosen angle, for circuit programs |
| `name_frequency.csv`, `name_angles.csv` | transmission and reflection over the frequency, and for all angles, with the axial ratio |
| `name_cst.bas` | macro that builds one cell with periodic walls and two wave ports in CST Studio Suite. `theta` and `phi` are parameters |

In CST, open a new and empty Microwave Studio project, open the macro in the VBA editor and run it. Or press **Construct in CST** on Windows (`pip install pywin32`). The
macro and the direct link follow the CST documentation and the free CST-MATLAB-API, but they have not been run in a CST installation. If CST reports an error, import the
STEP file instead.

## How to use the results
* **Band.** For metal pieces: the range that is blocked by more than 10 dB. For holes: the range with less than 3 dB more loss than at its best.
* **Second beam.** From this frequency on, a part of the wave leaves in other directions. Keep all your bands below it, at the largest angle.
* **Circular waves.** TE and TM change differently at an angle, so a circular wave becomes slightly elliptical. The axial ratio shows by how much.
* **Copper 0.02 mm wider** shows how much the band moves when the board maker etches a little too little. Small gaps and thin strips move it more.
* A subreflector for two bands: choose pieces of metal for the band that it reflects, and look at the other band with "Also show". It passes best far below or above.
* The pattern should be at least 20 to 30 pieces wide. Smaller panels have edges that matter.

## Method and checks
Spectral method of moments for one cell of an endless surface. The current on the pieces, or the electric field in the holes, is made of 29 to 228 functions that have the
right behaviour at the edges. The metal has no thickness and no losses. Boards, their losses and the space between two layers are exact.

* Finite elements (NGSolve): the best frequency of 14 patterns of loops, rings, crosses, Jerusalem crosses and tripoles, on both lattices, in air and on boards, agrees
  within 1 %. Squares and round pieces and holes on a board: |S21| agrees within 0.01. TE and TM at 45 degrees agree within 0.8 dB on the slopes of the band.
* Without losses, no power is lost, a pattern of holes passes what the same pattern of pieces reflects, and both directions pass the same.
* Earlier versions of this tool drew the pattern with square pixels. With the settings that their window opened with, the band was off by several percent, and with thin
  rings and strips on a board by far more. Run old designs again.

The finished surface can be off by 1 to 2 % in frequency, because the dielectric constant of boards and the width of the strips vary. Order a small panel to test first.

Not included: the thickness of the copper (about 0.035 mm), its losses, the glue between boards, a frame and curved surfaces.

Sources: Mittra, Chan and Cwik, "Techniques for analyzing frequency selective surfaces - a review", Proceedings of the IEEE, 1988.
Munk, "Frequency Selective Surfaces: Theory and Design", Wiley, 2000.
