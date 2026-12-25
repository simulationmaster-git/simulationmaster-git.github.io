# reflector-po-mom

Design and analysis of reflector antennas by physical optics (PO) and the method of moments (MoM) in pure
Python (NumPy / SciPy / Matplotlib), with a Tkinter GUI.

* **Design**: diameter and edge taper of the smallest single reflector for a given gain and sidelobe
  limit; sweeps of any main parameter; STL export of the reflectors.
* **Single paraboloidal reflector** (symmetric or offset, any f/D): PO far field, gain, spillover,
  efficiency, co/cross-polar patterns, central blockage, displaced feed (beam scan, defocus), gain loss due
  to surface errors.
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
scan = run_po(ReflectorParams(feed_dx_cm=2))  # feed moved sideways: scanned beam

results = run_dual(DualParams())              # Cassegrain, all cases -> {label: Result}
ring = run_dual(RingFocusParams(phi_deg=45))  # ring focus

from design import design_single, sweep, export_stl
d = design_single(ReflectorParams(freq_ghz=30, f_over_d=0.5, blockage_cm=5), gain_dbi=45, max_sll_db=-25)
print(d.params.diameter_cm, d.params.taper_db, d.gain_dbi, d.sll_db, d.message)
table = sweep(p, "taper_db", [8, 10, 12, 14])  # gain, efficiency, sidelobe, beamwidth, spillover
export_stl(po.geom, "dish.stl", thickness_mm=2)
```

`Result` holds the pattern cut (`theta`, `co_dbi`, `cx_dbi`, `total_dbi`), peak gain, aperture efficiency,
spillover, half-power beamwidth, first and highest sidelobe, surface-error loss and `warnings` (for example
if the requested accuracy was not reached).  Peak, beamwidth and sidelobes come from a separate fine cut
through the main beam, so they do not depend on the step of the plotted cut.

| File | Content |
|---|---|
| `reflector_gui.py` | the GUI |
| `po_reflector.py` | geometry, feed models, single-reflector PO |
| `bor_po.py` | fast PO for rotationally symmetric systems |
| `dual_reflector.py` | Cassegrain and ring-focus systems |
| `mom_reflector.py` | body-of-revolution MoM |
| `design.py` | sizing, sweeps, STL export |
| `validate.py` | checks against independent references |

## Method (summary)

| Item | Approach | Refs |
|---|---|---|
| PO current | `J = 2 n x H_inc` on the illuminated side | [1, 2] |
| Far / near field of currents | radiation integrals of surface currents | [1, 17] |
| Symmetric systems | currents have a pure cos(phi) / sin(phi) dependence: far field by Bessel functions, reflector-to-reflector field by ring integrals; no azimuthal grid | [1, 9, 12, 17] |
| Integration grid (offset, displaced feed) | polar grid: trapezoid in phi, Gauss-Legendre in rho, azimuthal thinning; point counts chosen adaptively (doubling + bisection on test points) | [7] |
| Feed | ideal x-polarised source, Gaussian or cos^q pattern, or an exact Gaussian beam (Huygens source at a complex position), normalised to 1 W | [1, 6, 15, 22] |
| Surface errors | Ruze gain loss `exp(-(4 pi rms / lambda)^2)`; the pattern is not changed | [21] |
| Polarisation | Ludwig's third definition | [6] |
| Efficiency cross-check | closed-form spillover x taper efficiency | [3, 14] |
| Cassegrain geometry | hyperboloid with foci at the paraboloid focus and the feed; equivalent paraboloid | [1, 4, 5, 16] |
| MoM | PEC EFIE, mixed potentials, Galerkin, body of revolution, linear basis functions, direct LU solve; ring integrals with the 1/R part in closed form (elliptic integrals) | [8-12] |
| GO subreflector | reflection of the feed's spherical wave, energy-conserving ray tubes | [1, 18] |

## Validation

Run `python validate.py` (about half a minute).  It prints every measured value with its limit.

| Check | Result |
|---|---|
| PO peak gain vs closed-form spillover x taper efficiency: all feeds, f/D = 0.2 ... 0.5, central blockage, D up to 1000 wavelengths | agree to 0.0001 dB |
| Symmetric engine vs 2-D grid; dual reflectors vs brute-force 2-D integration | better than -180 dB |
| Offset reflector, adaptive grid: error vs a much finer grid (requested -80 dB) | -78 dB |
| Exact Gaussian beam feed: Maxwell's equations 3 wavelengths from the feed | satisfied to -147 dB (finite differences) |
| BoR MoM vs exact Mie series, PEC sphere, E- and H-plane, ka = 5 and 15 | -64 and -77 dB [13] |
| 50-wavelength reflector: peak gain, MoM vs PO | 42.839 vs 42.842 dBi |
| Cassegrain: GO subreflector vs equivalent-paraboloid closed form | 42.971 vs 42.971 dBi |
| Cassegrain: PO with 10 iterations vs two-body MoM | peak within 0.04 dB; 1 iteration is 0.4 dB off |
| Ring focus: ellipse and ray conditions of the geometry | satisfied to 1e-9 |
| Ring focus: PO with 10 iterations vs MoM peak gain | within 0.03 dB |
| Sized reflector re-analysed in full | target gain met to 0.001 dB |
| STL export | closed surfaces |

## Limitations

* PO neglects edge diffraction (no PTD / GTD [18, 19]); the GO subreflector case uses reflected rays only.
* The MoM needs rotational symmetry (single symmetric reflector, Cassegrain, ring focus) and uses
  low-order basis functions; higher-order hierarchical bases [20] would need fewer unknowns.
* Offset reflectors and laterally displaced feeds are available with PO only.  Central blockage is a
  null-field disc (no scattering from the blocking body); struts are not modelled.
* The Gaussian and cos^q feeds are far-field patterns used at any distance.  A few wavelengths from the feed this
  sets a false floor for cross-polarisation: in the example Cassegrain -42 dB below the peak, against -52 to -55 dB with the
  exact Gaussian beam feed.  Use the latter for cross-polarisation of dual reflectors.
* A cos^q feed radiates nothing beyond 90 degrees, so it cannot have its edge taper specified for f/D <= 0.25.
* The sidelobe limit of the design function covers 6 lambda/D around the beam in the planes phi = 0 and 90 deg.
* **Ring-focus cross-polarisation** (45-degree plane): PO is not reliable for a small subreflector.  In the
  example (subreflector of 5 wavelengths) PO gives -40 dB and MoM -25 dB below the peak.  The difference arises on the
  subreflector: PO on the main reflector illuminated by the MoM currents of the subreflector also gives
  -25 dB.  Use the MoM value.  Co-polar results agree well.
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
21. J. Ruze, "Antenna tolerance theory - a review," Proc. IEEE, vol. 54, no. 4, pp. 633-640, 1966.
22. G. A. Deschamps, "Gaussian beam as a bundle of complex rays," Electron. Lett., vol. 7, no. 23, pp. 684-685, 1971.

## License

MIT, see `LICENSE`.
