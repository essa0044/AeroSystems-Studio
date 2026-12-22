# Synthetic CG envelope and pitch inertia

The synthetic airframe uses the nose as its longitudinal datum. A station of 0 m is at the nose and stations increase toward the tail. The empty airframe has a mass of 690 kg, its centre of gravity (CG) is at 3.15 m, and its assumed pitch radius of gyration is 1.50 m. The 2.85–3.45 m CG limits are fixed at every mass in this synthetic teaching model. The values apply only to this exercise. Consult the aircraft's approved data for aircraft loading and operating limits, including for the reference trainers.

Let `mᵢ` be the mass at station `xᵢ`. The total mass is `M = Σ mᵢ` and the total mass moment about the nose is `J = Σ mᵢ xᵢ`. The loaded CG is `J / M` because the signed mass moments about that station must sum to zero. Installed equipment contributes to the sum even when it is electrically disconnected.

The signed envelope margin in metres is `min(CG − 2.85, 3.45 − CG)`. A positive value gives the distance to the closer limit, zero marks a boundary and a negative value gives the distance beyond the violated limit.

Pitch inertia measures how strongly the aircraft resists a change in pitch rate. The model calculates it about the transverse axis through the loaded CG. The empty airframe starts with intrinsic pitch inertia about its own CG, `690 × 1.50² = 1,552.5 kg·m²`. Moving that inertia to the loaded axis adds `690 × (3.15 − CG)²` by the parallel-axis theorem. Each equipment item contributes `mᵢ × (xᵢ − CG)²`, treating it as a point mass on the longitudinal station line. Doubling a mass's distance from the axis quadruples its inertia contribution.

The static margin is the distance from the loaded CG to the airframe's aerodynamic neutral point, as a fraction of the wing's mean aerodynamic chord. Configuration shows it under **Centre of gravity**, beside **Stability and inertia**, with a warning below 5 % MAC and an error when it is negative. At the aft limit it is 6.3 % MAC. Its assumed wing and tail, vortex-lattice method, validation and limitations are in [Static margin](static-margin.md).

## Worked exercise

In **Project → Open project…**, choose `cg-loading-bench.json` from the Examples folder. In **Configuration**, select **Movable test mass**. Use **Explore model → Mass and balance** for the derivation. [Example project](../examples/cg-loading-bench.json)

The 69 kg test mass starts at 6.45 m. The empty airframe contributes `690 × 3.15 = 2,173.50 kg·m` and the test mass contributes `69 × 6.45 = 445.05 kg·m`. Dividing the combined `2,618.55 kg·m` by `759 kg` gives 3.45 m, exactly at the aft boundary. The signed margin is 0 m. The pitch inertia is `1,552.5 + 690 × 0.30² + 69 × 3.00² = 2,235.6 kg·m²`.

Move the test mass to 7.55 m to increase the total moment to 2,694.45 kg·m. The loaded CG shifts to 3.55 m and the margin becomes −0.10 m. Its pitch inertia is now `1,552.5 + 690 × 0.40² + 69 × 4.00² = 2,766.9 kg·m²`.

For a centred comparison, consider replacing the 69 kg mass with two 34.5 kg masses at stations 0.15 m and 6.15 m. They contribute equal and opposite moments about 3.15 m, so the CG is centred with a +0.30 m margin. Their inertia contributions add to `2 × 34.5 × 3.00² = 621 kg·m²`, yielding 2,173.5 kg·m². Placing the same total mass at the CG would leave both total mass and CG unchanged and give 1,552.5 kg·m² of pitch inertia. A balance point alone therefore gives no measure of how far the mass is spread from the pitch axis.
