# Checking a propeller table or a thrust-stand fit

In the **Endurance** step of **Aerodynamics**, open **Use your own data** to load a UIUC propeller file or fit a thrust-stand file. The note on each source reports how well the model predicts one withheld row at a time. A thrust stand's note is under its buttons, and a propeller's is under **Sources and method**. The chain still uses the whole table or fit.

Each error is the prediction minus the reading. Bias is the mean signed error. Root mean square error (RMSE) measures the typical size of the errors. Both give each scored row equal weight. The note gives the count and explains skipped rows. With no supported predictions, the errors are unavailable.

## Load UIUC propeller file…

Studio hides each row in turn and interpolates its thrust coefficient CT and power coefficient CP linearly between the two neighbouring advance ratios J. All three quantities are dimensionless. The first and last rows would need extrapolation, so at least three rows are needed. This checks interpolation within one table. It cannot establish accuracy at another rpm or diameter.

## Fit to thrust-stand file…

Use a full-throttle static sweep. Studio keeps rows with all five readings and positive rpm. It needs at least four such rows so that three remain for a fit. Above 256 rows Studio skips the repeated fits to bound the work and keeps the full fit.

For each supported rpm, Studio removes the entire row and [refits the motor and static coefficients](endurance.md#thrust-stand-fit). Only the hidden row’s rpm enters its prediction. The refit predicts thrust and torque at that speed. Predicted torque and rpm then give current and voltage. A failed refit, rpm outside the remaining speed range or predicted current outside the remaining current range leaves that row out of all four scores.

These errors include the effect of predicting torque. The residuals above them describe the original fit on the same readings used to estimate its parameters. Neither check establishes accuracy in flight.

An experiment stores the propeller table and the fitted stand parameters. Opening it repeats the table check. Refit the original stand CSV to repeat the stand check because the individual stand readings are absent from the saved fit.

## Synthetic examples

The files below exercise the calculations with generated data. They provide no independent measurements.

| File in `examples/` | Rows scored | Withheld RMSE |
| --- | --- | --- |
| `propellers/synthetic-12x8-uiuc-format.txt` | 21 of 23 | CT 0.000141, CP 0.0000408 |
| `measured/thrust-stand-sweep.csv` at 0.30 m, 15 °C and 101325 Pa | 17 of 19 | Thrust 0.0355 N, torque 0.00244 N·m, voltage 0.0127 V, current 0.0827 A |
