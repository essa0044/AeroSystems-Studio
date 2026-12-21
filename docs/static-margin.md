# Static margin of the synthetic airframe

The static margin says how firmly the synthetic airframe returns to its trimmed angle of attack after a disturbance in pitch. It is the distance from the loaded centre of gravity (CG) to the neutral point, as a fraction of the wing's mean aerodynamic chord (MAC, `c̄`):

`SM = (x_np − x_cg) / c̄`

Stations are in metres aft of the nose, as in the [CG envelope](mass-properties.md). The neutral point `x_np` is the station about which the pitching moment does not change with angle of attack. When the CG is ahead of it, the margin is positive: a gust that raises the nose adds lift behind the CG, and that lift lowers the nose again. When the CG is behind it, the margin is negative and the same gust raises the nose further. The values apply only to this synthetic teaching airframe. Consult the aircraft's approved data for real loading limits.

## Where Studio shows it

**Configuration** shows the margin beside **Stability and inertia**, under the synthetic airframe CG envelope, and marks the neutral point with ▲ under the station scale. Open the row for the full readout, for example `Static margin +17.8 % MAC · neutral point 3.615 m` for the empty airframe. The margin updates whenever equipment is installed, removed, moved or given a new mass. Below 5 % MAC a warning says that the airframe is only weakly stable in pitch. Below zero an error says that it would be statically unstable. **Explore model → Mass and balance** gives the margin at every depth and names the neutral point's source. **Engineering** lists its inputs, and **Equations** derives it and shows how far moving one installation would change it.

**Import neutral point…**, in the same row, replaces Studio's neutral point with one from AVL or VSPAERO, described below. The readout then shows both, for example `Static margin +16.5 % MAC from the imported neutral point · imported 3.580 m (AVL 3.40, run 'cruise', Xnp 0.84 m) · Studio lattice 3.615 m`, and the ▲ marks the imported point. **Use Studio lattice** returns to the computed one.

## Assumed wing and tail

The synthetic airframe has no published geometry, so the wing and horizontal tail below are assumed. They are the `WING_*` and `HTAIL_*` constants in `aerostudio/model.py`. The CG limits came first, and this geometry was chosen to fit them, with a margin of about 6 % MAC at the 3.45 m aft limit and about 29 % at the 2.85 m forward limit. Spans, sweeps, stations and incidences are typical of a four-seat light aircraft of this length. The chords are larger than typical, because the 0.60 m CG envelope must span only about a quarter of the MAC, so the wing's aspect ratio is low. Both surfaces are flat trapezoids, symmetric about the centreline, with straight edges and no dihedral, twist or camber. The geometry is fixed: it is not saved in project files and does not enter `simulate()`.

| Assumed value | Wing | Horizontal tail |
| --- | ---: | ---: |
| Span (m) | 11.00 | 4.60 |
| Root chord (m) | 2.90 | 1.50 |
| Tip chord (m) | 2.30 | 1.00 |
| Leading-edge sweep (°) | 0.0 | 5.0 |
| Root leading-edge station (m aft of the nose) | 2.74 | 6.50 |
| Incidence to the datum (°) | +1.5 | -2.0 |
| Height above the wing plane (m) | 0.00 | 0.60 |
| Area (m²) | 28.60 | 5.75 |
| Aspect ratio | 4.23 | 3.68 |
| Mean aerodynamic chord (m) | 2.612 | 1.267 |
| MAC leading-edge station (m) | 2.740 | 6.594 |

## Method

`aerostudio/stability.py` solves one vortex lattice that holds both surfaces, so the tail sees the wing's downwash.

- Each surface has 32 strips across its whole span and 8 panels along each strip's chord, 512 panels in all. The strips are cosine spaced, so they are narrowest at the tips, where the loading changes fastest.
- Each panel carries a horseshoe vortex. Its bound vortex lies on the panel's quarter-chord line, and its two trailing legs run aft to infinity, parallel to the fuselage datum, in the surface's own plane. The tail plane lies 0.60 m above the wing plane.
- The flow must be tangent to the surface at each panel's three-quarter-chord point. The Biot–Savart law gives the upwash there from every horseshoe on both surfaces. Solving the linear system gives the vortex strengths `Γ_j` for one radian of angle of attack and, separately, for the incidences at zero angle.
- The Kutta–Joukowski theorem gives each panel's lift, `ΔL_j = ρ V Γ_j Δy_j`. The neutral point is where the lift per radian of angle of attack acts: `x_np = Σ ΔL_j x_j / Σ ΔL_j`, where `x_j` is the station of panel j's bound vortex. The incidences add lift that does not change with angle of attack. They set the trim but do not move the neutral point.
- The reference chord is the wing's MAC, 2.612 m. The CG `x_cg` comes from `model.mass_properties`, the same value as the CG envelope.

About the CG, the pitching-moment slope is `dC_m/dα = −C_Lα × SM`, where `C_Lα` = 4.114 per radian is the lift slope of the wing and tail on the wing area. A negative slope is stable. The neutral point depends only on the geometry, so moving a mass `m` aft by `Δx` moves the CG aft by `m Δx / M` and lowers the margin by exactly `m Δx / (M c̄)`.

`python -m aerostudio.stability` prints the tables in this guide, and `tests/test_stability.py` checks that the guide quotes them.

## Worked exercise

In **Project → Open project…**, choose `cg-loading-bench.json` from the Examples folder and select **Movable test mass** in **Configuration**. [Example project](../examples/cg-loading-bench.json)

The 69 kg test mass at 6.45 m puts the 759 kg aircraft's CG on the 3.45 m aft limit. The margin is `(3.615 − 3.450) / 2.612 = 6.3 %` MAC, so no warning appears. Each metre that the test mass moves aft lowers the margin by `69 / (759 × 2.612) = 3.48 %` MAC. At 7.55 m the CG is at 3.55 m, the margin falls to 2.5 % MAC and the warning appears beside the envelope's aft-of-limit status. The 69 kg mass alone cannot make the margin negative. That would need the mass at 8.27 m, beyond the 8 m airframe.

## Validation

The figures below come from `validation_report()` in `aerostudio/stability.py`. Each check has a test in `tests/test_stability.py`.

| Check | Lattice | Reference | Difference |
| --- | ---: | ---: | ---: |
| Rectangular wing, aspect ratio 8: lift-curve slope | 4.586 /rad | 4.906 /rad, Helmbold | -6.5 % |
| Tapered wing, aspect ratio 8, taper ratio 0.4: lift-curve slope | 4.727 /rad | 4.906 /rad, Helmbold | -3.6 % |
| Rectangular wing, aspect ratio 8: aerodynamic centre | 24.21 % chord | 25.00 % chord | -0.79 % chord |
| Bertin and Cummings' swept wing, 8 × 1 uniform panels: lift-curve slope | 3.444 /rad | 3.443 /rad, published lattice | +0.04 % |

| Panels per surface (spanwise × chordwise) | Rectangle: lift-curve slope (/rad) | Rectangle: aerodynamic centre (% chord) | Airframe: neutral point (m) |
| --- | ---: | ---: | ---: |
| 8 × 2 | 4.5734 | 24.421 | 3.6243 |
| 16 × 4 | 4.5835 | 24.258 | 3.6180 |
| 32 × 8 (default) | 4.5855 | 24.214 | 3.6154 |
| 64 × 16 | 4.5860 | 24.203 | 3.6146 |

| Leading-edge sweep of the rectangle (°) | Aerodynamic centre (m aft of the root leading edge) | Quarter chord of the MAC (m) |
| --- | ---: | ---: |
| 0 | 0.242 | 0.250 |
| 15 | 0.733 | 0.786 |
| 30 | 1.327 | 1.405 |

| Synthetic airframe | Value |
| --- | ---: |
| Wing alone: lift-curve slope a_w (/rad) | 3.743 |
| Tail alone, on its own area: lift-curve slope a_t (/rad) | 3.544 |
| Downwash gradient at the tail, dε/dα | 0.586 |
| Wing aerodynamic centre x_ac,w (m) | 3.358 |
| Tail aerodynamic centre x_ac,t (m) | 6.884 |
| Tail volume V_H = S_t (x_ac,t − x_ac,w) / (S c̄) | 0.271 |
| Neutral point, tail-volume estimate with η = 1 (m) | 3.636 |
| Same estimate with the wing-and-tail slope in place of a_w (m) | 3.611 |
| Neutral point, wing and tail in one lattice (m) | 3.615 |
| Lattice minus estimate (% MAC) | -0.8 |
| Wing and tail: lift-curve slope on the wing area (/rad) | 4.114 |

| Loading | CG (m aft of the nose) | Static margin (% MAC) |
| --- | ---: | ---: |
| Forward CG limit | 2.85 | 29.3 |
| Empty airframe | 3.15 | 17.8 |
| Aft CG limit | 3.45 | 6.3 |

- **Lift slope.** Helmbold's equation, `a = 2πA / (2 + √(A² + 4))` with a section slope of 2π, fits the elliptic loading of an elliptic wing. A rectangle carries more load near its tips and loses more lift there. The converged lattice therefore puts the aspect-ratio-8 rectangle 6.5 % below the equation, outside a 3 % band. The tapered wing, whose loading is close to elliptic, comes within 3.6 %. The test checks that the rectangle lies below the tapered wing, the tapered wing below Helmbold, and the rectangle within 7 % of Helmbold.
- **Published lattice.** With Bertin and Cummings' panels (*Aerodynamics for Engineers*, swept-wing vortex-lattice example), the lattice reproduces their 0.0601 per degree to 0.04 %. This checks the Biot–Savart terms and the sign conventions.
- **Aerodynamic centre.** The rectangle's aerodynamic centre lies 0.79 % of chord ahead of the quarter chord, inside the 1 % test band.
- **Convergence.** Each doubling of the panels in both directions changes the rectangle's lift slope by 0.0101, 0.0020 and 0.0005 per radian, and the airframe's neutral point by 6.3, 2.6 and 0.8 mm. The default 32 × 8 lattice is within 0.8 mm, 0.03 % MAC, of the finest.
- **Sweep.** Sweeping the rectangle's leading edge by 15° and 30° moves its aerodynamic centre aft by 0.491 m and 1.085 m, a little less than the quarter chord of its MAC moves.
- **Tail-volume estimate.** The classical `x_np ≈ x_ac,w + η V_H (a_t / a_w)(1 − dε/dα) c̄`, with `η = 1` and the slopes, centres and downwash taken from isolated lattices, gives 3.636 m. This is 0.8 % MAC aft of the wing-and-tail lattice, inside the 10 % test band. Some texts use the whole aircraft's lift slope in place of `a_w`, which gives 3.611 m. The test also checks the downwash gradient against DATCOM's empirical low-speed formula to within 0.1.
- **Margins.** The margin is 29.3 % MAC at the forward CG limit, 17.8 % for the empty airframe and 6.3 % at the aft limit.

## Imported neutral point

A neutral point from AVL or VSPAERO can stand in for the lattice's, for example to include a fuselage that the tool modelled. Studio reads AVL's stability-derivative output and VSPAERO's `.stab` file, converts the tool's X with `x_NP = x_origin + X_np × u`, where `x_origin` is the station of the tool's origin and `u` the tool's length unit in metres, and keeps the wing's MAC as `c̄`. The margin is then `(x_NP − x_CG) / c̄` with the imported `x_NP`; the lattice values in this guide are unchanged. The project saves the import as the optional field `imported_neutral_point` (schema 4). [Importing results from design tools](design-tool-imports.md) describes the formats, their sources, the validity warnings and a worked example with two samples.

## Limitations

- The lattice ignores the fuselage, nacelle and propeller; an imported neutral point includes them only if the tool modelled them. On a light aircraft with a tractor propeller, each of them usually moves the neutral point forward, so the margins here are larger than a real aircraft with this wing and tail would have.
- The model is linear, inviscid, steady, low speed and incompressible. It has no stall, no loss of section lift slope from viscosity or thickness, and no ground effect.
- The tail works at the free-stream dynamic pressure (`η = 1`). The wake is flat and stays in each surface's plane; it does not roll up or move with angle of attack.
- The neutral point is stick-fixed. A free elevator floats with the local flow and moves the neutral point forward. Elevator deflection, trim drag and the elevator power that usually sets a real forward CG limit are not modelled.
- The geometry is assumed. It applies only to this synthetic airframe, not to the C172P or the J-3 Cub, which fly with JSBSim's own aerodynamics.
