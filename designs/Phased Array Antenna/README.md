# Phased array designer

A flat panel of square patches on a circuit board. Every patch gets its own phase, and together they form a beam that moves without moving the panel. The tool finds the
patch for a frequency and a board, works out gain, pattern, reflection, G/T and EIRP for any beam direction, and saves CAD, board and CST files.

    pip install -r requirements.txt
    python phased_array_tool.py

The window opens with a panel of 8 x 8 patches for 10 GHz and its beam at 30 degrees. On Linux, Tkinter is often a separate package (`python3-tk`).

| file | purpose |
|---|---|
| `phased_array_tool.py` | the program: window and command line |
| `phased_array.py` | patch, panel and pattern |
| `phased_array_export.py` | STEP, STL, DXF, Gerber, drill, CSV and CST files, and the direct link to CST |
| `test_phased_array.py` | checks (about 15 seconds) |
| `10 GHz example/` | all files of the panel the window opens with |

## Inputs
| field | meaning |
|---|---|
| Frequency | 1 to 40 GHz |
| Patches in a row, rows | 2 to 64 each |
| Distance of the patches | 0.4 to 0.9 wavelengths. Empty: half a wavelength. Wider means more gain, but a second main beam when the beam is steered far |
| Board | a material from the list, or your own dielectric constant (1.5 to 10.5) and loss tangent |
| Thickness | 0.008 wavelengths to 0.11 wavelengths / square root of the dielectric constant. Empty: a usual board of about 0.05 wavelengths. A thicker board gives more bandwidth, and more loss when the beam is steered |
| Beam | angle from straight ahead, 0 to 75 degrees, and direction: 0 along the rows, 90 across them |
| Amplitudes | all patches alike for the most gain, or weaker towards the edges for side lobes 20 to 35 dB below the beam |
| Phase shifters | 2 to 6 bits, or no steps |
| Noise figure | of the receiver behind every patch, for G/T. The sky is taken as 30 K |
| Power per patch | of the strongest patch, for EIRP |

On the command line:

    python phased_array_tool.py --freq 10 --nx 8 --ny 8 --theta 30 --out panel
    python phased_array_tool.py --freq 28 --nx 16 --ny 16 --side 25 --bits 4 --png panel.png

## Files it writes
| file | content |
|---|---|
| `name.step`, `name.stl` | board, ground plane, patches and pins, in mm |
| `name.dxf` | drawing of the board: outline, patches, pins and openings on separate layers |
| `name_top.gbr`, `name_ground.gbr`, `name_outline.gbr`, `name.drl` | Gerber and drill files for the board maker |
| `name_phases.csv` | amplitude and phase of every patch for the chosen beam. A smaller phase means that the patch sends later |
| `name_pattern.csv`, `name_steering.csv` | pattern through the beam, and gain and S11 for all steering angles |
| `name_cell_cst.bas` | macro that builds one patch in an endless panel in CST Studio Suite. `theta` and `phi` are parameters |
| `name_panel_cst.bas` | macro that builds the whole panel in CST, with one 50 ohm port behind every patch and all ports on at once |

Panels of more than 1024 patches get no STEP, STL and no CST model of the whole panel.

In CST, open a new and empty Microwave Studio project, open a macro in the VBA editor and run it. Or press **Construct in CST** on Windows (`pip install pywin32`) for the
whole panel. The macros and the direct link follow the CST documentation and the free CST-MATLAB-API, but they have not been run in a CST installation. If CST reports an
error, import the STEP file instead. If the beam comes out on the opposite side, CST counts the phases the other way round: change their sign.

## How to use the board
* The board holds the patches, the ground plane and plated pins. The phase shifters and amplifiers sit on a second board behind it, or the pins go to coaxial connectors.
  Each pin leaves through a round opening in the ground plane, which carries on a 50 ohm coaxial line with PTFE.
* The pin is the finished outer diameter of the plated hole. A small copper ring around it, 0.15 mm wide, is included for the board maker.
* Both sides are drawn as seen from the front.
* The panel sends and receives linear polarisation along the rows. Circular polarisation needs a second pin, turned by 90 degrees and fed a quarter period later.

## Method and checks
Spectral method of moments for one patch in an endless panel, with the couplings between all patches and the waves in the board. The panel is the pattern of that patch times
the sum over all patches. The amplitudes are samples of Taylor's distribution. The capacitance of the opening in the ground plane was fitted to finite element simulations.

* Without losses, all the power that enters the pin leaves the panel (within one millionth).
* Finite elements (NGSolve) of the finished 10 GHz patch with its coaxial line: S11 is -29 dB at 10 GHz, within 0.3 dB of the tool at four frequencies between 9.5 and
  10.5 GHz, and within 1 dB when the beam is steered along the rows up to 60 degrees. For three other panels the best frequency was at most 1 % lower than in the tool.
* A complete panel of 8 x 8 patches with all couplings and edges: gain within 0.15 dB up to 30 degrees, 0.4 dB lower at 45 and 0.8 dB lower at 60 degrees. With 4 x 4
  patches, 0.2, 0.8 and 1 dB.

The finished board can be off by about 1 % in frequency, because the dielectric constant of boards varies. Order one to test before you build many.

Not included: errors of the phase shifters and amplifiers, the lines behind the ground plane, the frame around the board and a radome.

Sources: Pozar and Schaubert, "Analysis of an infinite array of rectangular microstrip patches with idealized probe feeds", IEEE Trans. Antennas and Propagation, 1984.
Taylor, "Design of line-source antennas for narrow beamwidth and low side lobes", IRE Trans. Antennas and Propagation, 1955.
