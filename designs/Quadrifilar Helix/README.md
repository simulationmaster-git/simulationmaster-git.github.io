# Quadrifilar helix antenna (QFH)

Two loops of wire or copper pipe, wound half a turn round a mast. The antenna sees the whole sky at once with circular polarisation, so it receives satellites from horizon
to horizon without being turned. It needs no reflector and no phasing cable. The tool finds the sizes of both loops for a frequency and for your wire or pipe, works out gain,
pattern, axial ratio and SWR, and saves a list of sizes, CAD, 3D printer and simulation files.

    pip install -r requirements.txt
    python qfh_antenna_tool.py

The window opens with an antenna for 137.5 MHz, between the two frequencies of the Meteor-M weather satellites. On Linux, Tkinter is often a separate package (`python3-tk`).

| file | purpose |
|---|---|
| `qfh_antenna_tool.py` | the program: window and command line |
| `qfh_antenna.py` | sizes and results |
| `wire_solver.py` | currents on bare and insulated wires |
| `qfh_antenna_export.py` | STEP, STL, NEC and CST files, list of sizes, and the direct link to CST |
| `test_qfh_antenna.py` | checks (a few seconds) |
| `137.5 MHz example/` | all files of the antenna the window opens with |

## Inputs
| field | meaning |
|---|---|
| Frequency | 50 to 3000 MHz |
| Thickness of wire or pipe | the metal alone, 0.0008 to 0.01 wavelengths. Empty: a size that suits the frequency |
| With the insulation | the thickness over the plastic. Empty: bare metal. For coaxial cable, enter the thickness of its screen as the metal and that of its jacket as the insulation |
| Width over height | 0.25 to 0.7. 0.44 is the usual shape. A slimmer antenna hears more near the horizon and less overhead, and its SWR is higher |
| Radius of the corners | to the middle of the pipe. Empty: twice the thickness |
| Diameter of the mast | a plastic tube. It only matters for the printed head |
| Polarisation | right-hand circular for almost all satellites |

On the command line:

    python qfh_antenna_tool.py --freq 137.5 --out weather
    python qfh_antenna_tool.py --freq 437 --wire 2 --ratio 0.35 --png qfh.png

## Files it writes
| file | content |
|---|---|
| `name_list.csv` | height and width of both loops, marks for the bends, and lengths for pipe with soldered elbows |
| `name.step`, `name.stl` | both loops, in mm |
| `name_head.stl` | head for the top of the mast and its lid, for a 3D printer. Only where there is room for it |
| `name.nec` | input file for NEC-2 (4nec2, xnec2c, nec2c). NEC-2 knows no insulation, so with insulated wire this file holds the antenna of bare wire |
| `name_cst.bas` | macro that builds the model in CST Studio Suite, with a 50 ohm port at the top |
| `name_pattern.csv`, `name_sweep.csv` | gain with both senses against the height above the horizon, and SWR, gain and axial ratio over frequency |

In CST, open a new and empty Microwave Studio project, open the macro in the VBA editor and run it. Or press **Construct in CST** on Windows (`pip install pywin32`).
The macro and the direct link follow the CST documentation and the free CST-MATLAB-API, but they have not been run in a CST installation. If CST reports an error,
import the STEP file instead.

## How to build one
1. Print the head. It sits on a plastic tube as the mast.
2. Drill two holes through the mast, at the places in the list and at right angles to each other. They count from the top edge of the mast, with the printed head. Each lower arm lies
   in the same direction as the upper arm of its loop, because the sides turn through half a circle.
3. Push the lower arms through the holes. Bend the sides and join them, with elbows or by bending the whole loop from one piece. For right-hand circular polarisation, the
   sides turn **counter-clockwise** on their way down, seen from above. At half the height they are a quarter of a turn further.
4. Lay the upper arms into the slots of the head. Their four ends must not touch.
5. Lead the cable up through the mast. Solder its inner conductor to one arm of the small loop and to the arm of the large loop that comes next **counter-clockwise**, seen from
   above. Solder the screen to the other two arms. The picture in the tool shows it. With the wrong pair, the antenna sends downwards.
6. Put a few clip-on ferrite cores over the cable, or wind it round the mast for five turns, just below the lower arms.
7. Close the lid and seal it with silicone.

If a loop is 1 % too large or too small, the gain falls by less than 0.3 dB and the SWR stays below 2. At 2 %, it is less than 0.7 dB.

## Method and checks
Thin-wire method of moments with copper losses. The search changes the heights of both loops until no wave with the wrong sense goes straight up.

* Radiated power equals the input power, apart from 0.4 % that heats the copper.
* A solver for the exact round surface of the pipes, for three antennas: gain within 0.03 dB, impedance within 0.8 ohm, and the best sizes within 0.2 %.
* NEC-2 with the files that this tool writes, four antennas: gain within 0.06 dB, SWR within 0.07, and the same sense of rotation.

Not included: the plastic of mast and head, the cable, the ground below the antenna and anything else near it. No antenna of this tool has been built and measured yet.
