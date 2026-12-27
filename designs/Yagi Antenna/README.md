# Yagi antenna designer

A Yagi antenna is a row of metal rods on a boom: a reflector, one driven rod with the cable, and directors in front. It sends and receives a narrow beam with linear
polarisation. The tool finds the length and the place of every rod for a frequency and a number of rods, works out gain, pattern and S11, and saves CAD, 3D printer and
simulation files.

    pip install -r requirements.txt
    python yagi_antenna_tool.py

The window opens with an antenna for 437 MHz, where many small satellites transmit. On Linux, Tkinter is often a separate package (`python3-tk`).

| file | purpose |
|---|---|
| `yagi_antenna_tool.py` | the program: window and command line |
| `yagi_antenna.py` | sizes and solver |
| `yagi_antenna_export.py` | STEP, STL, NEC and CST files, cutting list, and the direct link to CST |
| `test_yagi_antenna.py` | checks (a few seconds) |
| `437 MHz example/` | all files of the antenna the window opens with |

## Inputs
| field | meaning |
|---|---|
| Frequency | 50 to 3000 MHz |
| Number of rods | 3 to 20, with the reflector and the driven rod. More rods give more gain, a narrower beam and a longer boom |
| Thickness of the rods | 0.001 to 0.016 wavelengths. Empty: about 0.006 wavelengths. The lengths depend on it, so enter what you really have |
| Width of the boom | square bar or tube |
| Boom | wood or plastic, or metal with the rods above it, through it and insulated, or through it and touching. A metal boom makes the rods act shorter, so they are cut longer |

On the command line:

    python yagi_antenna_tool.py --freq 437 --rods 7 --out yagi
    python yagi_antenna_tool.py --freq 145.9 --rods 5 --mount 1 --boom 20 --png yagi.png

## The sizes
The tool holds one antenna for every number of rods. They were found by a search for the most gain with three conditions: a 50 ohm input, so that the cable needs no
matching circuit; side lobes about 15 dB and lobes behind about 20 dB below the beam; and S11 below -16 dB within 1.5 % of the frequency. The search used rods 0.006
wavelengths thick. For other rods the tool changes the lengths until every rod has the same reactance as before, and then sets the driven rod for the least reflection.

## Files it writes
| file | content |
|---|---|
| `name.step`, `name.stl` | rods and boom, in mm |
| `name_holders.stl` | two holders for a 3D printer. Print the small one for every rod but the driven one. In the long one, both halves of the driven rod end in open troughs, where the cable is soldered on. Only where the rods lie on top of the boom |
| `name.nec` | input file for NEC-2 (4nec2, xnec2c, nec2c) |
| `name_cst.bas` | macro that builds the model in CST Studio Suite, with a 50 ohm port between the halves of the driven rod |
| `name_list.csv` | cutting list |
| `name_pattern.csv`, `name_sweep.csv` | pattern, and gain, front to back ratio and S11 over frequency |

In CST, open a new and empty Microwave Studio project, open the macro in the VBA editor and run it. Or press **Construct in CST** on Windows (`pip install pywin32`).
The macro and the direct link follow the CST documentation and the free CST-MATLAB-API, but they have not been run in a CST installation. If CST reports an error,
import the STEP file instead.

## How to build one
1. Cut the rods to the list. At 437 MHz, errors of half a millimetre change the gain by less than 0.05 dB. If all rods are 2 % too long, S11 rises to -12 dB.
2. Print the holders. A 3 mm screw through one cheek holds them on the boom, and a drop of glue holds the rod.
3. Push the halves of the driven rod in from both ends until they meet the wall in the middle.
4. Solder the inner conductor of a 50 ohm coaxial cable to one half and the screen to the other, with wires as short as possible.
5. Put a few clip-on ferrite cores over the cable next to the driven rod. They keep current off the outside of the cable, which would spoil the pattern.
6. Cut the driven rod a little too long, measure S11 and shorten both halves evenly until it is lowest at your frequency. This does not change the pattern.

## Method and checks
Thin-wire method of moments. The flat ends of a real rod, which make it act a little longer, are taken from a full-wave solution of a solid rod. The effect of a metal boom
is taken from finite element simulations (NGSolve) with square tubes.

* Radiated power equals the input power within 0.1 %.
* NEC-2 gives the same gain within 0.1 dB and the same impedance within 2 ohm for twelve antennas of 3 to 20 rods.
* The six antennas that the US National Bureau of Standards measured in 1976 (Technical Note 688, 3 to 17 rods): gain within 0.25 dB for five of them and 0.45 dB for the
  one with 3 rods.
* A metal boom, measured by Guy Fletcher, VK2KU (QEX, January 2000): a rod through a round boom of 20.2 mm had to be 9.2 mm longer at 432 MHz. The formula of this tool
  gives 9.6 mm.

Not included: the plastic of the holders, the cable, the ground below the antenna and rain on the rods.
