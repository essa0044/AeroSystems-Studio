# Lab 2 — Trust the wing data?

Test a prediction against a wind-tunnel run withheld from the calculation. Use the result to explain how much confidence you would put in a wing drag estimate. **40 minutes**

## Starting point

Use a fresh Studio session, paper and a calculator. The lab works offline. You’ll use percentages and add forces in newtons. The bundled clean Eppler E387 measurements come from the UIUC Low-Speed Airfoil Test Program, Volume 3.

Each tunnel run measures a section at a series of angles. The Reynolds number (Re) describes the flow condition. The lift and profile drag coefficients are dimensionless. Studio can estimate them between measured runs. Withholding one whole run lets you test that estimate against a measurement it never used.

## Predict

Before opening **Tunnel data…**, pick the coefficient you expect to have the larger percentage error at Re 199,604 and 4.15°. Explain why. Predict whether each estimate will be within **5%** of its measured value. Use that classroom target throughout the comparison.

## Procedure

1. Open **Aerodynamics**. In **Eppler E387 wing study**, choose **Reset**. Check **Evaluate an angle**, true airspeed 15 m/s, effective section angle 4.00°, wing chord 0.20 m and wing planform area 0.40 m².
2. Below the plot, open **Sources and method**. Choose **Tunnel data…** and under **Airfoil to inspect** keep **Clean Eppler E387 (C)**. In **Run**, select **Re 199,604**. Find the row for **4.15°**. Below the table, open **Sources and method**, which gives Studio's two predictions for that point. Copy the two measured coefficients and the two predictions into the Lift and Profile drag rows of the Record table at the end of this sheet.
3. Identify the immediately lower and higher Reynolds numbers in **Run**. Visit each run and find the two measured angles bracketing 4.15°. Record these pairs. The two predictions stay the same while you look at the other runs.
4. Calculate each signed percentage error as **100 × (predicted − measured) ÷ measured**. Use the absolute value to decide whether it meets the target. Why would leaving the target run in the interpolation give a misleading test?
5. Close the dialog. Read the wing’s Re from the plot legend. Under **Sources and method**, use the equations for lift, profile drag and induced drag. Read **Wing drag** above the plot and check that it is the sum of the two drag terms. Fill the Fixed angle row of the wing table.
6. Switch **Evaluate an angle** to **Solve for level lift**. Keep the 3.50 kg supported mass and the same airspeed. Fill the Level lift row. Use **Lift minus weight** to check that vertical forces balance.

## Record

| Coefficient | Measured | Predicted | Error (%) | Within 5%? |
| --- | --- | --- | --- | --- |
| Lift | | | | |
| Profile drag | | | | |

Lower Re ______ with angles ______° and ______°. Higher Re ______ with angles ______° and ______°.

Wing Re ______. Lift minus weight (N) at the fixed angle ______ and at level lift ______.

| Wing case | Effective angle (°) | Lift (N) | Profile drag (N) | Induced drag (N) | Wing drag (N) |
| --- | --- | --- | --- | --- | --- |
| Fixed angle | | | | | |
| Level lift | | | | | |

## What to submit

Submit the prediction, both tables, the bracketing runs and one worked percentage calculation. Add a short explanation of why the whole run was withheld. Which drag term changed more when the wing balanced its weight? Explain why the section error at one point cannot serve as a percentage error for total aircraft drag.

## Marking

| Evidence | Points |
| --- | ---: |
| Reasoned prediction before looking up the holdout | 1 |
| Measured and predicted coefficients, bracketing runs and angles | 2 |
| Signed errors and decisions against the target | 2 |
| Both wing cases, drag sums and vertical force check | 2 |
| Purpose of withholding, drag comparison and limits of the evidence | 3 |
| Total | 10 |

[All five labs](university-labs.md)
