# Simple antennas

Four antennas made of wire that work in all directions around them: the ground plane antenna, the dipole, the J-pole and the collinear antenna. The tool finds the
lengths for a frequency and for your wire, works out the match to a 50 ohm cable, the gain and the pattern, and saves a cutting and bending list, CAD, 3D printer and
simulation files.

    pip install -r requirements.txt
    python simple_antennas_tool.py

The window opens with a ground plane antenna for 1090 MHz, where aircraft send their position. On Linux, Tkinter is often a separate package (`python3-tk`).

| file | purpose |
|---|---|
| `simple_antennas_tool.py` | the program: window and command line |
| `simple_antennas.py` | sizes and results of the four antennas |
| `wire_solver.py` | currents on bare and insulated wires |
| `simple_antennas_export.py` | STEP, STL, NEC and CST files, cutting list, and the direct link to CST |
| `test_simple_antennas.py` | checks (a few seconds) |
| `1090 MHz ground plane example/` | the antenna the window opens with |
| `162 MHz dipole example/`, `868 MHz J-pole example/`, `915 MHz collinear example/` | one antenna of each other kind |

## Which one
| | gain to the horizon | height at 868 MHz | SWR below 2 | good for |
|---|---|---|---|---|
| Ground plane | 1.9 dBi | 134 mm | 16 % of the frequency | the first antenna to build. Hardly anything can go wrong |
| Dipole | 2.1 dBi | 161 mm | 10 % | easy to make, but the cable has to leave it square |
| J-pole | 2.2 dBi | 249 mm | 5 % | one piece of wire, no lower wires, fits into a plastic tube |
| Collinear, 2 / 3 / 4 parts | 5.0 / 5.7 / 6.1 dBi | 483 / 690 / 888 mm | 6 % or more | more gain to the horizon, less above and below |

## Inputs
| field | meaning |
|---|---|
| Frequency | 50 to 3000 MHz |
| Thickness of the wire | the metal alone, 0.0006 to 0.014 wavelengths. Empty: a size that suits the frequency |
| With the insulation | the thickness over the plastic. Empty: bare wire. The plastic makes the wire act longer, so it has to be cut shorter |
| Lower wires, slope | ground plane only. 3 to 8 wires, 0 to 60 degrees down. 45 degrees gives 50 ohm, flat wires give an SWR of about 2.2 |
| Distance | J-pole and collinear: distance of the two parallel wires, from middle to middle |
| Straight parts | collinear only: 2 to 4 |

On the command line:

    python simple_antennas_tool.py --kind ground --freq 1090 --out adsb
    python simple_antennas_tool.py --kind jpole --freq 868 --wire 1.8 --coat 3.4 --out lora
    python simple_antennas_tool.py --kind collinear --parts 3 --freq 915 --png collinear.png

## Files it writes
| file | content |
|---|---|
| `name_list.csv` | what to cut, where to bend and where the cable goes |
| `name.step`, `name.stl` | the wires, in mm |
| `name_holder.stl` | for a 3D printer. Dipole: a holder on a square arm of 15 mm. J-pole and collinear: a clip that keeps the two wires apart and sits on a pole with a cable tie. Print two or more clips |
| `name.nec` | input file for NEC-2 (4nec2, xnec2c, nec2c). NEC-2 knows no insulation, so with insulated wire this file holds the antenna of bare wire |
| `name_cst.bas` | macro that builds the model in CST Studio Suite, with a 50 ohm port in place of the cable |
| `name_pattern.csv`, `name_sweep.csv` | gain against the height above the horizon, and SWR, impedance and gain over frequency |

In CST, open a new and empty Microwave Studio project, open the macro in the VBA editor and run it. Or press **Construct in CST** on Windows (`pip install pywin32`).
The macro and the direct link follow the CST documentation and the free CST-MATLAB-API, but they have not been run in a CST installation. If CST reports an error,
import the STEP file instead.

## How to build them
**Ground plane.** Solder the upright wire into the middle of a panel socket (N or SMA with four holes) and the lower wires into its corners. All wires have the same
length, measured from the top of the socket for the upright wire and from its middle for the lower ones. They are about a tenth shorter than a quarter of the wavelength,
which is the length most guides give. Wires that long work best at a lower frequency: at 1090 MHz the SWR would be about 2.2.

**Dipole.** Push the two halves into the printed holder until they meet the wall in the middle. Solder the inner conductor to the upper half and the screen to the lower
one. Lead the cable away square to the wire for at least a quarter of a wavelength, with a few clip-on ferrite cores next to the wire.

**J-pole and collinear.** Mark the bends on the straight wire, measured from the end that becomes the short side, and bend with the marks in the middle of the bends.
Solder the inner conductor to the long side and the screen to the short side, at the height in the list. The hairpins of the collinear antenna stand out square to the two
lower wires. Put ferrite cores over the cable next to the antenna, or wind the cable into a few turns.

**Tuning.** Cut every open end about 2 % too long, measure the SWR and shorten it until the lowest SWR is at your frequency. On a ground plane antenna, shorten all wires by the
same amount. On a J-pole, moving the cable by 1 mm at 868 MHz changes the SWR from 1.0 to about 1.3. A plastic tube around the antenna, or any plastic close to it, lowers its
frequency, so measure it in its final place.

## Method and checks
Thin-wire method of moments with copper losses. The flat ends of a real wire, which make it act a little longer, are taken from a full-wave solution of a solid rod.
Insulation is counted as extra charge on the wire.

* Radiated power equals the input power within 0.1 %.
* NEC-2 with the files that this tool writes, ten antennas of all four kinds: the same gain within 0.06 dB, and an SWR of at most 1.22 where this tool has 1.0.
* A solver for the exact round surface of the wires: a ground plane antenna for 1090 MHz with wires of 62.2 mm has 52.2 - j2.7 ohm, here 52.0 - j0.1. With 68.8 mm, a quarter of the
  wavelength, it has 76.3 + j40.1 ohm (SWR 2.1), here 74.5 + j42.0. A J-pole has 45.7 + j9.4 ohm, here 46.7 + j8.4.
* Finite elements for dipoles with and without insulation: impedance within 4 ohm, which is 0.3 % in length.

Not included: the socket, the cable, the plastic of holders and tubes, the ground below the antenna and anything else near it. No antenna of this tool has been built and
measured yet.
