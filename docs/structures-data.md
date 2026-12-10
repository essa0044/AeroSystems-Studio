# Cantilever bench experiment

The bench fixture is a straight, uniform rectangular specimen held in an ideal rigid clamp. An installed component supplies its effective mass as a static gravity load at the free end. Its aircraft station and connection state have no effect on the bench. A manual mass supports reference experiments. Standard gravity is 9.80665 m/s².

## Material inputs

| Material | Young’s modulus | Density | Source and conditions |
| --- | ---: | ---: | --- |
| Aluminium 5052 | 69.3 GPa | 2,680 kg/m³ | Tensile modulus and density at 20 °C in the 5052 physical-properties section. [Austral Wright Metals](https://www.australwright.com.au/products/aluminium/aluminium-data-sheet/) |
| Core 304 / 1.4301 stainless steel | 200 GPa | 7,900 kg/m³ | Physical-properties table, modulus at 20 °C. Manufacturer density of 7.9 kg/dm³ is multiplied by 1,000 to obtain kg/m³. [Outokumpu Core range](https://otke-cdn.outokumpu.com/-/media/files/products/core/outokumpu-core-range-datasheet.pdf#page=10) |
| Sustarin C natural, POM-C | 2.8 GPa | 1,410 kg/m³ | Guideline tensile modulus, DIN EN ISO 527, and density, DIN EN ISO 1183-1. The source table does not specify test temperature. Stiffness under sustained loading requires creep characterization. [Röchling](https://www.roechling.com/industrial/materials/thermoplastics/engineering-plastics/pom-c/sustarin-c-natural-718470) |

## Hand calculation

Take a 200 mm long stainless-steel specimen, 20 mm wide and 10 mm deep, with a 1 kg end mass. Turn off beam self-weight. With all dimensions in metres, the second moment of area is 1.66667 × 10⁻⁹ m⁴. The 9.80665 N end force produces a root moment of 1.96133 N·m.

The nominal outer-fibre stress magnitude is 5.88399 MPa. Tip deflection is 0.0784532 mm downward. Halving the span reduces the tip deflection from that same point load by a factor of eight.

## Model scope

The solver adds the Euler–Bernoulli solution for a downward point force at the tip and for a uniform line load from beam self-weight. The diagram plots the deflected centreline with independently labelled horizontal and vertical scales. Dimensions are entered in millimetres, and calculations use SI units.

The lab flags span-to-depth ratios below 10 and tip deflection above 5% of span as teaching cues for shear and geometric effects. Yield stress, creep, stress concentrations, clamp flexibility, dynamic loading and material failure are outside the calculation. The computed stress is a response of this fixture model and has no built-in allowable or pass/fail criterion.
