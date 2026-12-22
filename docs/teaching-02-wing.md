# Teaching notes 2 — Trust the wing data?

Allow 40 minutes. A useful prediction is that a small absolute change in a small drag coefficient can become a large percentage error. Any reasoned forecast earns credit.

## Worked results

UIUC’s clean E387 run at Re 199,604 contains the 4.15° measurement. Omitting that run leaves Re 99,744 (4.12° and 5.16°) and Re 299,856 (3.11° and 4.19°) as the neighbours around this point.

| Coefficient | Measured | Predicted | Error (%) |
| --- | ---: | ---: | ---: |
| Lift | 0.779 | 0.77377 | −0.67 |
| Profile drag | 0.0141 | 0.01564 | +10.9 |

For profile drag, 100 × (0.01564 − 0.0141) ÷ 0.0141 gives +10.92% from the rounded coefficients. Lift passes the 5% criterion. Drag fails. The dialog displays −0.7% and +10.9%.

The model blends neighbouring runs using a logarithmic Reynolds scale and interpolates drag in logarithms across runs. It interpolates linearly in angle. Keeping the target run would reproduce its recorded point by construction. A check at one omitted run tests just this gap and angle.

## Wing check

**Reset** puts the wing at Re 205,378 between the measured runs at Re 199,604 and 299,856. The normal wing study has access to all the runs. Its 4.00° case is separate from the 4.15° test.

| Wing case | Effective angle (°) | Lift (N) | Profile drag (N) | Induced drag (N) | Wing drag (N) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fixed angle | 4.00 | 42.17 | 0.76 | 1.21 | 1.97 |
| Level lift | 2.65 | 34.32 | 0.70 | 0.80 | 1.50 |

Weight is 3.50 × 9.80665 = 34.32 N. The lift surplus falls from about 7.8 N to zero. At fixed speed and geometry, induced drag scales with the square of the lift coefficient. It falls by about 0.41 N, compared with about 0.06 N of profile drag. The tunnel check concerns a section. Wing loading and span efficiency also enter the wing estimate, and the aircraft adds drag from the fuselage and other components.

## Marking

Give 1 point for prediction, 2 for the coefficients and source brackets, 2 for signed errors and pass decisions, 2 for the force tables and balance check, and 3 for explaining the holdout, drag changes and limits of inference. Total 10 points.

Accept the displayed coefficients to their last digit, ±0.1 percentage point on errors, ±0.01° on interpolated angle, ±0.1 N on lift and ±0.02 N on drag. Use the exact measured run identifiers and bracketing angles.

## Troubleshooting

If students see Re 150,142 beside the predictions, return to **Clean Eppler E387 (C)**. The reference check under **Sources and method** rounds the predicted lift coefficient to three decimals. Use **Tunnel data…** for five. If the wing lift remains at 42 N, confirm **Solve for level lift** is selected.

[Teaching notes](teaching-notes.md)
