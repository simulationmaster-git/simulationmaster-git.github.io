# Slotted waveguide designer

An antenna made of tilted slots in the narrow wall of a rectangular waveguide. The tool cuts the slots of a slot file into the waveguide and builds the model in
CST Studio Suite, like the MATLAB version. It can also find the slots for you, and it estimates S11, gain and pattern.

    pip install -r requirements.txt
    python slotted_waveguide_tool.py

The window opens with the four slots of `data.txt`. On Linux, Tkinter is often a separate package (`python3-tk`).

| file | purpose |
|---|---|
| `slotted_waveguide_tool.py` | the program: window and command line |
| `slotted_waveguide.py` | slot file, design, S11, gain and pattern |
| `slotted_waveguide_export.py` | STEP, STL, CST macro and the direct link to CST |
| `test_slotted_waveguide.py` | checks (a few seconds) |
| `data.txt` | example of a slot file. It shows the format and is not a finished antenna |
| `Slotted_waveguide_designer_v1.m`, `.fig` | MATLAB version: slot file and CST model |

## Inputs
| group | field | meaning |
|---|---|---|
| Waveguide | Broad wall, Narrow wall | inside sizes |
| | Thickness, Waveguide length | wall, and length over all. One end is open, the other is closed by a wall of the same thickness |
| Slots | one line per slot | position, tilt, depth, width |
| Find the slots for me | Frequency, Number of slots | the slots are half a guide wavelength apart, with alternating tilt |
| | Sidelobes | 20 means sidelobes 20 dB below the main beam, 0: all slots equal, about 13 dB |
| | Slot width | 0: 0.05 wavelengths |
| Range in CST | Lowest, Highest frequency | 9 to 11 GHz, as in the MATLAB version |

**The slot file** has four numbers per line, in mm and degrees: position from the outside of the closed end to the middle of the slot, tilt, depth from the outside
of the narrow wall (so it includes the wall), and width. Spaces, tabs, commas or semicolons separate them. Files saved here can be read by the MATLAB version.

**Design slots** fills in the slots and the length of the waveguide. **Preview** draws what is in the fields. **Export...** writes `.txt` (slot file), `.step`, `.stl`,
`_cst.bas` (macro for the VBA editor of CST), `_pattern.csv` and `_match.csv`. **Construct in CST** sends the same model to CST on Windows (`pip install pywin32`).
The model has no port, as in the MATLAB version: add a waveguide port at the open end (z = 0) before you simulate.
The CST macro and the direct link have not been tried in a CST installation yet.

## Command line
    python slotted_waveguide_tool.py --slots data.txt --out example
    python slotted_waveguide_tool.py --design 10 --freq 10 --sidelobes 25 --out array --png array.png
    python slotted_waveguide_tool.py --design 8 --guide WR-28 --freq 32 --wall 0.3 --out ka_band --cst

`-h` lists all options.

## How it works
Every slot is an admittance across the waveguide, and the closed end is a short circuit. A slot at resonance is a plain conductance. If the slots are half a guide
wavelength apart and the first one is a quarter from the closed end, all conductances add up. With a sum of 1 the antenna is matched. Because the tilt alternates, all
slots radiate in phase.

    conductance(i) = amplitude(i)^2 / sum of all amplitude^2         amplitudes: Taylor's distribution for a row of sources (Villeneuve, 1984)

* The tilt sets the conductance: Stevenson's formula for a thin slot, times a correction.
* The depth sets the resonance: the slot must be a little shorter than half a wavelength, measured along the inside faces.
* The correction and the length at resonance were fitted to about 100 full-wave simulations (finite elements) of a slot in an endless row of alternating slots:
  broad wall 0.62 to 0.95 wavelengths, narrow wall 0.4 to 0.5 times the broad wall, thickness 0.012 to 0.11 and slot width 0.02 to 0.1 wavelengths, tilt 5 to 40 deg.

## How far to trust the numbers
* *One slot*: slots that were left out of the fit are predicted within 2 % in conductance (8 % at worst) and within 0.002 wavelengths in length (0.005 at worst).
* *Published slots*: Kumar et al. (Defence Science Journal) use a slot length of 0.4625 wavelengths in WR-90 with a 1.27 mm wall, 9.1 to 9.5 GHz. This tool finds
  0.465 to 0.472, so its slots are up to 0.15 mm deeper. The HFSS curves of Chou et al. (Journal of Marine Science and Technology, 2015) give the same tilt within
  1 deg and the same depth within 0.2 mm, if WR-90 at 9.4 GHz is assumed. The paper does not say which waveguide and frequency it used.
* *Whole antenna*: 15 designs of this tool with 6 to 10 slots, in eight sizes from WR-284 to WR-15, were simulated as complete antennas with finite elements. S11 at
  the design frequency was -19 to -42 dB. The gain was within 0.2 dB of the estimate, the cross-polar lobes within 1 dB, the beam width within 0.2 deg in 13 of
  them and within 1 deg in all. Where S11 was simulated over frequency, the edges of the -10 dB band were within 0.2 %.
* *Sidelobes* are up to 5 dB higher in the simulations than asked for: designs for 20 dB gave 17 to 21 dB, a design for 30 dB gave 25 dB.
* The estimates are meant for slots half a guide wavelength apart. For other slot files they are rough: `data.txt` has S11 = -3 dB in the simulation and -7 dB here.
* Not included: loss in the metal, the flange or adapter at the open end, a cover over the slots, and other waveguides next to this one.
* A narrow band is normal for this kind of antenna: about 5 % with 10 slots and 2 % with 24.

## Differences from the MATLAB version
* The slots are turned by the CST macro itself, so `Csttransform.m` is not needed.
* The frequency range in CST can be entered. It was fixed at 9 to 11 GHz.
* Slots that cannot be cut (outside the waveguide, or touching each other) are refused with a message.
