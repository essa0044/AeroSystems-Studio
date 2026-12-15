# Cantilever bench experiment

The bench fixture is a straight, uniform rectangular specimen held in an ideal rigid clamp. An installed component supplies its effective mass as a static gravity load at the free end. Its aircraft station and connection state have no effect on the bench. A manual mass supports reference experiments. Standard gravity is 9.80665 m/s².

## Material inputs

| Material | Young’s modulus | Density | Source and conditions |
| --- | ---: | ---: | --- |
| Aluminium 5052 | 69.3 GPa | 2,680 kg/m³ | Tensile modulus and density at 20 °C in the 5052 physical-properties section. [Austral Wright Metals](https://www.australwright.com.au/products/aluminium/aluminium-data-sheet/) |
| Core 304 / 1.4301 stainless steel | 200 GPa | 7,900 kg/m³ | Physical-properties table, modulus at 20 °C. Manufacturer density of 7.9 kg/dm³ is multiplied by 1,000 to obtain kg/m³. [Outokumpu Core range](https://otke-cdn.outokumpu.com/-/media/files/products/core/outokumpu-core-range-datasheet.pdf#page=10) |
| Sustarin C natural, POM-C | 2.8 GPa | 1,410 kg/m³ | Guideline tensile modulus, DIN EN ISO 527, and density, DIN EN ISO 1183-1. The source table does not specify test temperature. Stiffness under sustained loading requires creep characterization. [Röchling](https://www.roechling.com/industrial/materials/thermoplastics/engineering-plastics/pom-c/sustarin-c-natural-718470) |

## Strength inputs

| Material | 0.2% proof or yield stress | Shear modulus | Source and basis |
| --- | ---: | ---: | --- |
| Aluminium 5052-H32 | 160 MPa | 25.9 GPa | Specified minimum proof stress for the H32 temper under AS/NZS 1734, which the source gives for information only; torsion modulus at 20 °C. The lab assumes the H32 temper, the common sheet temper; the O temper's minimum is 65 MPa. [Austral Wright Metals](https://www.australwright.com.au/products/aluminium/aluminium-data-sheet/) |
| 304 stainless steel | 205 MPa | 77 GPa | Specification minimum for flat products under AS 1449 and ASTM A240; typical values are 240–260 MPa. Typical annealed shear modulus at 20 °C. [Austral Wright Metals](https://www.australwright.com.au/technical-data/alloys/stainless-steel/304-stainless-steel) |
| Sustarin C POM-C | 67 MPa | 1.04 GPa | Guideline yield stress, DIN EN ISO 527, from the Sustarin C orange data sheet (version 1.0, released 20 September 2023). It lists the natural grade's 2,800 MPa modulus and 1.41 g/cm³ density; the natural grade's own sheet was not available, and Röchling notes that pigments and crystallinity can change properties. The shear modulus is E/(2(1 + ν)) with an assumed Poisson's ratio of 0.35; buckling loads scale with √G, so a change of 0.05 in ν moves them by under 2%. The yield stress is a short-term value: sustained load makes POM-C creep. [Röchling](https://www.roechling.com/fileadmin/assets/Technical%20Data%20Sheet%20Sustarin%C2%AE%20C%20orange%20591422%20ES.pdf) |

## Hand calculation

Take a 200 mm long stainless-steel specimen, 20 mm wide and 10 mm deep, with a 1 kg end mass. Turn off beam self-weight. With all dimensions in metres, the second moment of area is 1.66667 × 10⁻⁹ m⁴. The 9.80665 N end force produces a root moment of 1.96133 N·m.

The nominal outer-fibre stress magnitude is 5.88399 MPa. Tip deflection is 0.0784532 mm downward. Halving the span reduces the tip deflection from that same point load by a factor of eight.

For lateral-torsional buckling, take a 5052-H32 beam 1,000 mm long, 5 mm wide and 60 mm deep. The lateral second moment is I<sub>y</sub> = hb³/12 = 6.25 × 10⁻¹⁰ m⁴, and the torsion constant J = hb³[1/3 − 0.21(b/h)(1 − b⁴/(12h⁴))] = 2.3687 × 10⁻⁹ m⁴. With E = 69.3 GPa and G = 25.9 GPa, a tip load alone buckles it at P<sub>cr</sub> = 4.013√(EI<sub>y</sub>GJ)/L² = 206.9 N. A 25 kg end mass weighs 245.2 N, so the beam twists sideways long before it yields: its root stress, 83.0 MPa, leaves a safety factor of 1.93 against yield.

## Measured tip deflection

The Structures solver predicts 2.47 mm at the published 1.01 N tip load of a three-ply poplar cantilever. The experiment measured 4.77 mm. Recompute the signed error (−48.20%) with `python -m aerostudio.cantilever_check`. [Fixture, stiffness assumptions and measured values](cantilever-check.md)

## Model scope

The solver adds the Euler–Bernoulli solution for a downward point force at the tip and for a uniform line load from beam self-weight. The diagram plots the deflected centreline with independently labelled horizontal and vertical scales. Dimensions are entered in millimetres, and calculations use SI units.

The lab flags span-to-depth ratios below 10 and tip deflection above 5% of span as teaching cues for shear and geometric effects. It also reports the safety factor against yield, σ<sub>y</sub>/σ at the root, and checks lateral-torsional buckling for sections deeper than they are wide. That check uses the Timoshenko and Gere solutions for a narrow rectangular cantilever loaded at the centroid: an end load alone buckles it at 4.013√(EI<sub>y</sub>GJ)/L², and a uniform load alone at a total of 12.85√(EI<sub>y</sub>GJ)/L². The lab adds the two load ratios, a linear interaction. A load hung below the centroid raises the buckling load slightly, and one above lowers it. Margins below 1.5, the conventional aircraft factor of safety, are flagged as teaching cues. Fatigue, creep, stress concentrations, local buckling, clamp flexibility, dynamic loading and attachment stresses are outside the calculation, and the cue names them.
