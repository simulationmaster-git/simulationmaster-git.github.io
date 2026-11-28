# reflector-po-mom

Physical optics (PO) and method of moments (MoM) analysis of reflector antennas in pure Python
(NumPy / SciPy / Matplotlib), with a Tkinter GUI.

* **Single paraboloidal reflector** (symmetric or offset): PO far field, gain, spillover, efficiency,
  co/cross-polar patterns.
* **Dual reflector (Cassegrain)**: PO chain feed -> subreflector -> main reflector, spillover, blockage
  (central hole, and PO iterations between the reflectors), geometrical-optics (GO) subreflector and a
  rigorous body-of-revolution MoM of both bodies.
* **Ring-focus reflector (Gregorian)**: the same cases for an axially displaced ring-focus system with
  a sharp-tipped elliptical subreflector.
* **BoR MoM** (symmetric reflectors): EFIE with Galerkin testing and linear basis functions; about 600
  unknowns for a 50-wavelength dish.

All gains are referred to the power radiated by the feed (spillover included).

This is an independent implementation based on the published literature listed below.

## Install

```
pip install -r requirements.txt
```

`tkinter` is part of the standard Python distribution on Windows and macOS; on Debian/Ubuntu install
`python3-tk`.

## Use

GUI (choose the system, edit the parameters, press *Run*; *Load example* fills in a working case):

```
python reflector_gui.py
```

Library:

```python
from po_reflector import ReflectorParams, run_po
from mom_reflector import run_mom
from dual_reflector import DualParams, RingFocusParams, run_dual

p = ReflectorParams(freq_ghz=30, diameter_cm=50, f_over_d=0.5, taper_db=12)
po, mom = run_po(p), run_mom(p)
print(po.peak_dbi, mom.peak_dbi)              # peak gain in dBi

results = run_dual(DualParams())              # Cassegrain, all cases -> {label: Result}
ring = run_dual(RingFocusParams(phi_deg=45))  # ring focus
```

`Result` holds the pattern cut (`theta`, `co_dbi`, `cx_dbi`, `total_dbi`), peak gain, aperture efficiency,
spillover, half-power beamwidth and first sidelobe level.

## Method (summary)

| Item | Approach | Refs |
|---|---|---|
| PO current | `J = 2 n x H_inc` on the illuminated side | [1, 2] |
| Far / near field of currents | radiation integrals of surface currents | [1, 17] |
| Integration grid | polar grid: trapezoid in phi, Gauss-Legendre in rho, azimuthal thinning; point counts chosen adaptively (doubling + bisection on test points) | [7] |
| Feed | ideal x-polarised source, Gaussian or cos^q pattern, normalised to 1 W | [1, 6, 15] |
| Polarisation | Ludwig's third definition | [6] |
| Efficiency cross-check | closed-form spillover x taper efficiency | [3, 14] |
| Cassegrain geometry | hyperboloid with foci at the paraboloid focus and the feed; equivalent paraboloid | [1, 4, 5, 16] |
| MoM | PEC EFIE, mixed potentials, Galerkin, body of revolution, linear basis functions, direct LU solve; ring integrals with the 1/R part in closed form (elliptic integrals) | [8-12] |
| GO subreflector | reflection of the feed's spherical wave, energy-conserving ray tubes | [1, 18] |

## Validation

Run `python validate_po.py`, `validate_mom.py`, `validate_dual.py`, `validate_ring.py`.

| Check | Result |
|---|---|
| PO peak gain vs closed-form spillover x taper efficiency (symmetric reflector, Gaussian and cos^q feeds) | agree to 0.01 dB |
| Adaptive grid: error vs a much finer grid (requested -80 dB) | -81.5 dB |
| BoR MoM vs exact Mie series, PEC sphere, E- and H-plane, ka = 5 ... 30 | -47 ... -80 dB relative to peak, improving with mesh density [13] |
| 50-wavelength reflector: peak gain, MoM vs PO | 42.839 vs 42.842 dBi |
| 50-wavelength reflector: MoM mesh convergence, 8 -> 20 segments/wavelength | -76 dB (|dE|/peak) |
| Cassegrain: hyperboloid property, edge-ray condition, equivalent-paraboloid half-angle | exact to printed precision |
| Cassegrain: GO subreflector vs equivalent-paraboloid closed form | 42.971 vs 42.971 dBi |
| Cassegrain: PO with 6 iterations vs two-body MoM | peak within 0.03 dB; 1 iteration is 0.4 dB off |
| Ring focus: ellipse / ray conditions of the geometry | satisfied to 1e-6 |
| Ring focus: PO chain vs MoM peak gain | within 0.07 dB |

## Limitations

* PO neglects edge diffraction (no PTD / GTD [18, 19]); the GO subreflector case uses reflected rays only.
* The MoM needs rotational symmetry (single symmetric reflector, Cassegrain, ring focus) and uses
  low-order basis functions; higher-order hierarchical bases [20] would need fewer unknowns.
* Offset reflectors are available with PO only. No struts or feed blockage in the single-reflector case.
* **Ring-focus cross-polarisation** (45-degree plane) is not reliable: PO, GO and MoM disagree by tens of
  dB (the MoM value is converged with the mesh but not independently verified; the sharp subreflector tip
  is not resolved by the basis functions). Co-polar results agree well.
* Only Gregorian ring-focus systems and Cassegrain (e > 1) dual reflectors are implemented.
* The GUI has been exercised with a virtual display in automated tests only.

## References

1. C. A. Balanis, Antenna Theory: Analysis and Design, 4th ed., Wiley, 2016.
2. R. E. Collin and F. J. Zucker, Antenna Theory, Parts 1 and 2, McGraw-Hill, 1969.
3. S. Silver (ed.), Microwave Antenna Theory and Design, MIT Rad. Lab. Series vol. 12, McGraw-Hill, 1949.
4. W. V. T. Rusch and P. D. Potter, Analysis of Reflector Antennas, Academic Press, 1970.
5. A. W. Love (ed.), Reflector Antennas, IEEE Press, 1978.
6. A. C. Ludwig, "The definition of cross polarization," IEEE Trans. Antennas Propag., vol. AP-21, no. 1, pp. 116-119, 1973.
7. P. J. Davis and P. Rabinowitz, Methods of Numerical Integration, 2nd ed., Academic Press, 1984.
8. R. F. Harrington, Field Computation by Moment Methods, Macmillan, 1968.
9. J. R. Mautz and R. F. Harrington, "Radiation and scattering from bodies of revolution," Appl. Sci. Res., vol. 20, pp. 405-435, 1969.
10. M. G. Andreasen, "Scattering from bodies of revolution," IEEE Trans. Antennas Propag., vol. AP-13, no. 2, pp. 303-310, 1965.
11. S. M. Rao, D. R. Wilton and A. W. Glisson, "Electromagnetic scattering by surfaces of arbitrary shape," IEEE Trans. Antennas Propag., vol. AP-30, no. 3, pp. 409-418, 1982.
12. M. Abramowitz and I. A. Stegun, Handbook of Mathematical Functions, National Bureau of Standards, 1964 (ch. 17, elliptic integrals).
13. C. F. Bohren and D. R. Huffman, Absorption and Scattering of Light by Small Particles, Wiley, 1983.
14. P.-S. Kildal, "Factorization of the feed efficiency of paraboloids and Cassegrain antennas," IEEE Trans. Antennas Propag., vol. AP-33, no. 8, pp. 903-908, 1985.
15. P. F. Goldsmith, Quasioptical Systems: Gaussian Beam Quasioptical Propagation and Applications, IEEE Press, 1998.
16. C. Granet, "Designing axially symmetric Cassegrain or Gregorian dual-reflector antennas from combinations of prescribed geometric parameters," IEEE Antennas Propag. Mag., vol. 40, no. 2, pp. 76-82, 1998.
17. J. A. Stratton, Electromagnetic Theory, McGraw-Hill, 1941.
18. J. B. Keller, "Geometrical theory of diffraction," J. Opt. Soc. Am., vol. 52, no. 2, pp. 116-130, 1962.
19. R. G. Kouyoumjian and P. H. Pathak, "A uniform geometrical theory of diffraction for an edge in a perfectly conducting surface," Proc. IEEE, vol. 62, no. 11, pp. 1448-1461, 1974.
20. E. Jorgensen, J. L. Volakis, P. Meincke and O. Breinbjerg, "Higher order hierarchical Legendre basis functions for electromagnetic modeling," IEEE Trans. Antennas Propag., vol. 52, no. 11, pp. 2985-2995, 2004.

## License

MIT, see `LICENSE`.
