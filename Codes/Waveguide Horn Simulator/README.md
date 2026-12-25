# Waveguide horn simulator

Simulates a horn antenna with a rectangular waveguide input and a rectangular aperture. Start from a standard waveguide, change any dimension, and see S11, gain and far-field patterns. A typical horn takes a few seconds.

## Run it

You need Python 3.10 or later.

```
pip install -r requirements.txt
python horn_simulator.py
```

It opens with a 15.7 dBi horn in WR-90. The results update by themselves when you change a dimension. To start from a gain instead, enter it under **Horn** and press **Size for gain**.

## What it does

- Standard waveguides from WR-2300 to WR-3, or your own size.
- S11, VSWR and Smith chart over frequency.
- Far field: E, H and 45 degree cuts, a 3D pattern, gain, beamwidth, side lobes, cross-polarisation and phase centre.
- Electric field inside the horn and across the aperture.
- 40 standard port flanges (UBR, UDR / CPR-F, UAR, UG-383, UG-385 and UG-387), a plain plate, or no flange.

It saves a STEP model of the metal horn or of the air inside it (`.step`), S-parameters (`.s1p`), the far field and pattern cuts (`.csv`), a PDF report (`.pdf`) and the design itself (`.json`).

## How it works

The flare is split into many short waveguide steps and solved by mode matching. The aperture is joined to free space with its exact radiation admittance in a large metal plane.

Checked against a separate FDTD simulation in WR-90:

| Check | This tool | FDTD |
|-------|-----------|------|
| Gain, 70 x 52 x 60 mm horn, 10 GHz | 15.72 dBi | 15.74 dBi |
| Gain, 40 x 30 x 30 mm horn, 10 GHz | 11.43 dBi | 11.61 dBi |
| S11, 40 x 30 x 30 mm horn in a metal plane, 8.2 to 12.4 GHz | within 0.01 (linear) | reference |

## Limits

- The metal is a perfect conductor, so gain includes no ohmic loss.
- S11 assumes a large metal plane around the aperture. On a bare horn it can differ by up to about 0.04 (linear).
- Side lobes are good to 1 or 2 dB. Levels behind the horn are rough and usually too low.
- Flange sizes are nominal values from published tables. WR-975 and larger have no bolt holes. Check the flange standard before you have one made.
