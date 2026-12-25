# Waveguide filter design tool

Designs iris-coupled rectangular waveguide bandpass filters. Enter the passband, return loss and rejection, and it gives you the iris openings and cavity lengths, ready for the workshop.

## Run it

You need Python 3.9 or later. Keep all the files in one folder.

```
pip install -r requirements.txt
python wg_filter_tk.py
```

It opens with a worked example, a 9.5 to 10.5 GHz filter in WR-90. Change the spec and press **Design filter**.

| File | What it is |
|------|------------|
| `wg_filter_tk.py` | The window |
| `wg_filter_core.py` | Synthesis, tuning, checks and exports. Can be used without the window; see the example at the top of the file |
| `wg_mode_matching.py` | Full-wave model of the irises |

## What it does

- Chooses the waveguide and the number of cavities, odd or even, or uses the ones you set.
- Models the irises with mode matching, including their thickness, the corner radius left by the milling cutter, and the way neighbouring irises affect each other.
- Tunes the whole filter to the spec, rounds the sizes to your workshop step and checks the rounded filter.
- Shows the response, insertion loss, group delay, the next passband, thermal drift and a tolerance study.
- Saves the design (`.json`), a report (`.txt`), dimensions (`.csv`), a drawing (`.dxf`), a 3D model of the air region (`.stl`), S-parameters (`.s2p`) and a macro that builds the filter in CST Studio Suite (`.bas`).

**Design margin** makes the tool aim for a better return loss than you asked for, so that small cutting errors do not push the filter out of spec. Use the Tolerance tab to see how much you need.

**Achieved Q** is the cavity Q you expect as a percentage of the theoretical value. Real surfaces and joints lose more than theory says. It only affects the insertion loss.

## How accurate it is

The response was compared with a separate finite-element solution of four complete filters, at 9 to 11 GHz and 28 GHz. The reflection coefficient differed by about 0.002 at most, and the rejection at the stopband edges by no more than 0.1 dB.

It does not cover tuning screws, flanges and joints, misalignment of the two halves or irises that are off centre, and the insertion loss is an estimate. Check your design in a general EM solver before you machine it.

The CST macro follows the CST macro language but has not been tried in a CST installation yet.

## Changes in December 2026

The first version treated the irises as infinitely thin. For its own example with 1 mm irises, the passband came out 0.2 to 0.5 GHz too high. **If you designed a filter with the first version, design it again.** Filters now also use even numbers of cavities where that is enough.

## Disclaimer

Design aid only, provided as is, without warranty.
