# Helical antenna designer

An axial-mode helix: a wire wound like a corkscrew over a round ground plane. It radiates circular polarisation along its axis over a wide band. The tool finds the
sizes for a frequency and a number of turns, works out gain, pattern, axial ratio and S11, and saves CAD, 3D printer and simulation files.

    pip install -r requirements.txt
    python helix_antenna_tool.py

The window opens with an antenna for 2.4 GHz. On Linux, Tkinter is often a separate package (`python3-tk`).

| file | purpose |
|---|---|
| `helix_antenna_tool.py` | the program: window and command line |
| `helix_antenna.py` | sizes and solver |
| `helix_antenna_export.py` | STEP, STL, DXF, NEC and CST files, and the direct link to CST |
| `test_helix_antenna.py` | checks (about 20 seconds) |
| `2.4 GHz example/` | all files of the antenna the window opens with |

## Inputs
| field | meaning |
|---|---|
| Frequency | 0.05 to 30 GHz |
| Number of turns | 3 to 20. More turns give more gain and a narrower beam |
| Polarisation | right-hand or left-hand circular. A right-hand helix is wound like an ordinary screw |
| Wire diameter | empty: 0.012 wavelengths |
| Pitch angle | slope of the wire, 10 to 16 degrees |
| Ground plane diameter | empty: 0.8 wavelengths. Up to 1.5 wavelengths, a larger one gives a little more gain |
| Height of its rim | 0: flat plate. A rim of a quarter wavelength lowers the lobe behind the antenna by 5 to 9 dB |

On the command line:

    python helix_antenna_tool.py --freq 2.4 --turns 8 --out helix
    python helix_antenna_tool.py --freq 1.575 --turns 5 --cup 45 --png helix.png

## The sizes
The gain rises with the circumference of the helix up to a peak, and falls quickly beyond it. The tool chooses the circumference where the gain is about 0.3 dB below
the peak, on the safe side. For 8 turns that is 1.14 wavelengths, for 20 turns 1.04.

The wire of such a helix has an input impedance of about 100 ohm. To bring it to 50 ohm, the first fifth of a turn runs level, 0.02 wavelengths above the ground
plane, with a strip of copper sheet soldered under it. Strip and ground plane form a short line that matches the antenna. The tool finds the width of the strip.

At 2.4 GHz the example keeps S11 below -18 dB if the strip is half a millimetre too high or too low. A helix that is 3 % too wide or too narrow changes the gain by 0.3 dB.

## Files it writes
| file | content |
|---|---|
| `name.step`, `name.stl` | wire, strip and ground plane, in mm |
| `name_holder.stl` | holder for the wire, laid flat for a 3D printer: two plates that slide into each other, and a foot with holes for 3 mm screws. Small holders have no foot: glue them on |
| `name_holder.dxf` | the two plates for a laser cutter, without the foot |
| `name.nec` | input file for NEC-2 (4nec2, xnec2c, nec2c): the wire over an endless ground plane |
| `name_cst.bas` | macro that builds the model in CST Studio Suite, with a 50 ohm port at the foot of the wire |
| `name_pattern.csv`, `name_sweep.csv` | pattern, and gain, axial ratio and S11 over frequency |

The holder is made from 12 mm helix diameter. A tall one is longer than the bed of most printers: split it, or cut the plates from plastic sheet with the DXF file.

In CST, open a new and empty Microwave Studio project, open the macro in the VBA editor and run it. Or press **Construct in CST** on Windows (`pip install pywin32`).
The macro and the direct link follow the CST documentation and the free CST-MATLAB-API, but they have not been run in a CST installation. If CST reports an error,
import the STEP file instead.

## How to build one
1. Drill the ground plane at half the helix diameter from its middle, and fit a coaxial connector from behind. Its inner conductor joins the wire.
2. Wind the wire on a tube a little thinner than the size in the report, because it springs open. Then pull it to the right distance of the turns.
3. Turn it into the holder. The plates stand 10 degrees beside the foot of the wire, on the side away from the strip.
4. Bend the first fifth of a turn level and solder the strip under it. Copper sheet of about 0.25 mm is right.
5. Measure S11 and move the strip a little up or down until it is lowest.

## Method and checks
Thin-wire method of moments. The round ground plane, with or without a rim, carries ring currents, one Fourier term after the other around the axis. The impedance is
worked out over an endless plane, where the narrow gap under the strip is exact. Loss in the metal and the holder are left out.

* Radiated power equals the input power within 0.2 %.
* Five complete antennas, four of them with a strip, were also simulated with finite elements (NGSolve). At the design frequency gain and axial ratio agree within
  0.2 dB. S11 of the four with a strip was between -21 and -33 dB. The 2.4 GHz example is one of them: 13.2 dBic, axial ratio 1.1 dB, S11 -21 dB.
* The highest gain agrees within 0.3 dB with the formula that King and Wong fitted to their measurements (IEEE Transactions on Antennas and Propagation, 1980).
* A 3 mm printed holder, simulated with a permittivity of 2.7, moved the frequency of a 3-turn antenna down by 1 to 2 % and did not lower its gain.

The well-known formula of Kraus gives about 2 dB more gain than these simulations and measurements.
