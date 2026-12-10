# E387 wing study

The lab links a standard atmosphere, a flight condition, measured airfoil coefficients and a finite-wing estimate. Its default case represents a small rectangular model-aircraft wing. At sea level, 15 m/s, 0.20 m chord, 0.40 m² planform area, 3.50 kg supported mass, span efficiency 0.85 and effective angle 4°, it estimates 42.15 N lift, 1.97 N wing drag and +7.83 N lift above weight.

## Wind-tunnel measurements

The **UIUC Low-Speed Airfoil Test Program** produced the original clean Eppler E387 (C) wind-tunnel data. J. Robertson built this test article. The five runs at average chord Reynolds numbers 59,885, 99,744, 199,604, 299,856 and 458,992 supply 76 measured rows. Each row gives effective section angle in degrees, section lift coefficient, average section drag coefficient and the contributing spanwise drag measurements. Studio reads the first three columns and retains the original rows for inspection.

Christopher A. Lyon, Andy P. Broeren, Philippe Giguère, Ashok Gopalarathnam and Michael S. Selig published *Summary of Low-Speed Airfoil Data, Volume 3* in 1998. The relevant file is the E387C.DRG section of DRAG03.TXT, release C06.01. The [publisher's data page](https://m-selig.ae.illinois.edu/pd.html) links the [original Volume 3 ZIP](https://m-selig.ae.illinois.edu/pd/pub/lsat/volume03.zip) and the [research report](https://m-selig.ae.illinois.edu/uiuc_lsat/Low-Speed-Airfoil-Data-V3.pdf).

The [distributed excerpt](../aerostudio/data/uiuc_e387/E387C.DRG) preserves the source text from the E387C.DRG heading through the separator before E387D.DRG. No values were edited. The archived DRAG03.TXT SHA-256 is `b75e98b6ffd88e3f049434a9a1e4c4f3abeee1db04564ddaff98bc7cf92df1f1`. The archive SHA-256 is `199e7fd9441469c4c49ab21b4f3443cd0de26d950a7053cf6d0e53575b706421`.

The publisher permits copying and commercial use of the data under its stated terms, including conspicuous attribution, the freedom to copy and redistribute the source data, and no separate charge for the data beyond its reproduction and distribution cost. The original [data license identifying GPL version 2](../aerostudio/data/uiuc_e387/GPL.TXT), [copyright and distribution notice](../aerostudio/data/uiuc_e387/README03.TXT) and [program manifesto](../aerostudio/data/uiuc_e387/MANIFEST.TXT) accompany the data. Keep these files with redistributed copies.

## Calculation

1. Use geopotential altitude H from 0 to 11,000 m, dry air and standard gravity g = 9.80665 m/s². Calculate T = 288.15 − 0.0065 H in kelvin, p = 101325 (T/288.15) raised to g/(0.0065 R), and ρ = p/(RT), with R = 287.05287 J/(kg K). Calculate dynamic viscosity with Sutherland's formula μ = 1.458 × 10⁻⁶ T^(3/2)/(T + 110.4) in Pa·s. The [U.S. Standard Atmosphere, 1976](https://ntrs.nasa.gov/citations/19770009539) documents the troposphere model.
2. Use true airspeed V and wing chord c to evaluate Re = ρ V c/μ, dynamic pressure q = ρ V²/2 and Mach number V/√(1.4 RT). The lab supports Mach below 0.3.
3. Interpolate cₗ and cᵈ piecewise linearly in angle for each of the two bracketing experimental runs, then linearly in Reynolds number at the same angle. The union of the angle knots gives the plotted curve over the two runs’ common angle interval. A point outside the measured support produces an explanation and clears the force estimates.
4. The finite-wing estimate treats section cₗ at the effective angle as representative wing lift coefficient Cₗ. For a rectangular wing with area S, the span is S/c, aspect ratio is S/c² and induced drag coefficient is Cₗ²/(πeAR). The efficiency e is an input assumption. The equivalent geometric angle adds Cₗ/(πeAR) radians of induced angle. The study range is 4 ≤ AR ≤ 25. NASA Glenn explains the [induced drag relation](https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/induced-drag-coefficient/).
5. Lift = q S Cₗ, profile drag = q S cᵈ and induced drag = q S Cᵢ. Lift margin is lift minus mg. The alternative level-lift mode solves for Cₗ = mg/(q S) on the first rising branch; a solution balances vertical force for the chosen mass. This steady wing approximation omits fuselage and interference drag, tail loads, moments, propulsive forces, unsteady separation and spanwise lift redistribution.

## Reference checks and uncertainty

The standard-atmosphere check uses independent tabulated values at 0, 1,000 and 3,000 m from the [Planetary Data System Atmospheres Node](https://atmos.nmsu.edu/planetary_datasets/earth_temppres.html). The source table rounds its values. Tests check temperature within 0.01 K, pressure within 1 Pa and density within 0.0001 kg/m³.

At Re 199,604 and α 4.15°, tunnel run CL02134 reports cₗ = 0.779 and cᵈ = 0.0141. The interpolation returns those measured values at the exact knot. A separate holdout check removes the whole Re 199,604 run and predicts the same point from the adjacent Reynolds runs. It gives cₗ = 0.76489 (−1.81%) and cᵈ = 0.01963 (+39.2%). This single check illustrates how much the interpolated drag can differ at an unmeasured condition. The measurements characterize the tunnel section; the wing force estimates also depend on the assumed loading and span efficiency.

The plot displays original measurements as open circles and the interpolated curve as a line. Click the curve to evaluate an angle. CSV export includes the case inputs, interpolated curve nodes, lift and both drag contributions. A teammate can use the original rows above to perform an independent comparison.
