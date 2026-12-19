# Teaching notes 3 — How long can the aircraft fly?

Allow 45 minutes. Keep the 0.300 m generic propeller, 0.20 m chord and four cells in series throughout. The 12 designs each face 61 candidate speeds from 6 to 36 m/s in 0.5 m/s steps. A speed qualifies only when it satisfies every enabled limit together.

## Worked results

The predicted mass of the 0.80 m² wing with 12 parallel cells is 3.50 + 4 × (12 − 3) × 0.046 + (0.80 − 0.40) × 1.00 = **5.556 kg**. It exceeds the cap by 0.556 kg at every speed. A forecast favouring six parallel cells on the larger supported wing is reasonable given the added energy and mass.

| Limits | Area (m²) | Cells in parallel | Mass (kg) | Speed (m/s) | Time (min) | Range (km) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Off | 0.8 | 12 | 5.56 | 10.0 | 519.1 | 311.4 |
| 40 °C | 0.8 | 6 | 4.45 | 9.0 | 349.9 | 189.0 |
| 32 °C | 0.8 | 3 | 3.90 | 8.5 | 206.2 | 105.2 |

| Limits | Feasible | Infeasible | Refused |
| --- | ---: | ---: | ---: |
| Off | 9 | 0 | 3 |
| 40 °C | 3 | 6 | 3 |
| 32 °C | 1 | 8 | 3 |

At 40 °C, recommend 0.8 m² and six cells in parallel. Seven speeds meet all the requirements for that design. At the selected 9.0 m/s the motor estimate is 33.0 °C, the controller estimate is 25.2 °C and peak pack current is 2.39 A. The motor margin is 40.0 − 33.0 = **7.0 °C**.

With a 32 °C limit, no tested speed saves that design. The remaining choice has three cells in parallel and a motor estimate of 30.7 °C. Tightening the limit costs 349.9 − 206.2 = **143.7 min**, about 41% of the earlier constrained endurance.

## Interpretation

A **×** means the model evaluated at least one speed but none met every limit. The displayed point shows the best performance before applying the limits. Its listed violations apply at that speed. Mass alone excludes the first winner. A **refused** design has no operating point. For the 1.2 m² wing, aspect ratio is 1.2 ÷ 0.20² = 30, beyond the supported range of 4 to 25.

Each winner is local to this grid and these assumptions. The six-parallel design draws 0.31–0.40 A per cell, below the 0.5 A lower bound for the resistance measurements. Both constrained winners fly at the slowest speed the model evaluates for their design. Testing the cell model at lower currents or extending the wing measurements would address specific gaps.

## Marking

Give 2 points for reasoned predictions and mass, 3 for winners, counts and supporting readings with the 40 °C CSV, 2 for the margin and endurance cost, 2 for explaining the exclusions, and 1 for recommendations with a limitation. Total 10 points.

Require exact design choices and counts. Accept ±0.01 kg, ±0.1 m/s, ±0.1 min, ±0.1 km, ±0.1 °C and ±0.01 A on displayed values. Allow ±0.2 min on the difference.

## Troubleshooting

If all designs fail, check whether a zero limit was entered. Select the value and press Delete to restore **Off**. If the first winner differs, check **Assumed generic propeller** and the two mass assumptions. Input changes clear the grid. Rerun at 40 °C before exporting if the file records the final 32 °C sweep.

[Teaching notes](teaching-notes.md)
