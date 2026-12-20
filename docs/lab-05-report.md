# Lab 5 — Audit the engineering report

**40 minutes** · Replay a flight test and decide whether its calibrated model beats a simple lookup from an earlier flight.

## Starting point

Use a fresh Studio session, a local browser, a calculator or spreadsheet and a folder for your files. Everything works offline. You can reuse the bundled AtlantikSolar experiment from Lab 4 or create it below. Use only the bundled data. An attached experiment can include a previously imported personal log.

Flight A is a speed sweep. Flight B is the dawn segment of a separate 81-hour flight. Studio fits extra drag area on A, then predicts battery power on B without adjusting it again. Your alternative uses only the measured power on A at nearby true airspeeds.

## Predict

Before opening the report, predict which method will give the smaller root mean square error (RMSE) on B. Give a reason. What would make a speed lookup risky on another flight?

## Procedure

1. In **Aerodynamics**, choose **Open experiment…** and select `lab-04.aero` if you have it. Otherwise choose **Flight test**. Under **Flight power check**, set **Flight** to **AtlantikSolar, speeds of 7.4 to 13.5 m/s**. Choose **Flight test** again, then **Freeze prediction**, **Fit current flight as A** and **Test on dawn flight**. Use **Save experiment…** to save `lab-04.aero`.
2. Choose **Flight test**. Under **Independent flight test**, record the identifier after **Prediction** and both Flight B scores. Choose **Project → Export engineering report…**, save `lab-05.html` and answer **Yes** to **Include experiment data?**
3. Open the HTML file in your browser. In **03 Independent flight test**, match the start of **Prediction SHA-256** to your identifier. Check the source names under **Flight A · Calibration** and **Flight B · Independent test** against the tables below. Record the scored counts and how many B speeds fall outside the range fitted on A.
4. Under **Reproducing the experiment**, use **Download experiment.aero**. In the same version of Studio, choose **Open experiment…** and select the downloaded copy. Record the message about recomputation. Choose **Flight test** and compare the identifier, counts and both B scores with your report.
5. For each B speed, estimate power from the two neighbouring A measurements using the rule below. Compute signed errors as **prediction − measured B power**. Copy **Error, original (W)** and **Error, fitted on A (W)** from the report’s Flight B table into the last two columns. Check one pair of errors by subtraction.
6. Score each error column over the same seven speeds. Square each error, sum the squares, divide by seven and take the square root. Each speed gets one vote, regardless of how many minutes it represents. Compare your two Studio results with the report. The displayed values are rounded.

## Record

Use the true airspeeds below to three decimal places. The report rounds them to two. The A table includes just the measurements needed to bracket every B speed.

**Flight A** · `atlantiksolar-power-curve.csv`

| True speed (m/s) | Measured power (W) |
|---|---|
| 7.808 | 42.05 |
| 8.013 | 40.58 |
| 8.326 | 39.71 |
| 8.650 | 42.09 |
| 9.123 | 44.06 |
| 9.551 | 44.47 |
| 9.929 | 48.59 |

For B speed **v**, let **v1** and **v2** be the A speeds immediately below and above it. Use their measured powers **P1** and **P2**. Draw a straight line between those two points. Its power at **v** is

`P1 + (v − v1) × (P2 − P1) / (v2 − v1)`

At an exact speed match use A’s measured power directly. Skip speeds outside the measured interval. Keep extra digits until the final RMSE.

**Flight B** · `atlantiksolar-dawn.csv`

| True speed (m/s) | Measured (W) | Line (W) | Line error (W) | Original error (W) | Fit error (W) |
|---|---|---|---|---|---|
| 7.907 | 44.99 | | | | |
| 8.101 | 44.10 | | | | |
| 8.314 | 42.67 | | | | |
| 8.720 | 41.24 | | | | |
| 9.123 | 43.90 | | | | |
| 9.274 | 47.14 | | | | |
| 9.662 | 45.31 | | | | |
| RMSE (W) | — | — | | | |

P. Oettershagen and colleagues at ETH Zurich published both sources. A contains points read from [Figure 13 of their 2017 paper](https://doi.org/10.1002/rob.21717). B contains Studio’s averages of 6 to 28 steady minutes per speed from the [81-hour flight dataset](https://doi.org/10.3929/ethz-c-000787517).

## What to submit

Submit the original HTML with its attachment, your prediction, replay checks, completed table and one worked interpolation. Write a short verdict on two claims. Did calibration improve Studio’s predictions? Did it beat the speed lookup? Give the RMSE differences in W, cite one speed where the ranking changes and explain how coverage limits your conclusion. What does a successful replay establish about these claims?

## Marking

| Evidence | Points |
|---|---|
| Prediction and reason | 1 |
| Offline report with attachment, matching sources and evidence of replay | 2 |
| Worked interpolation, exact match and seven signed line errors | 3 |
| Three RMSEs with equal coverage and one check by subtraction | 2 |
| Two verdicts supported by numbers, a counterexample and a limitation | 2 |
| **Total** | **10** |

## Optional reverse test

After saving your work, choose **Clear test** and confirm. In **Flight** above, select **AtlantikSolar, dawn of the 81-hour flight**. Repeat the freeze and fit, then choose **Test on speed sweep**. Use the dawn measurements for interpolation. Compare both methods only at the speed sweep points inside dawn’s measured interval. How does the ranking change?

[All five labs](university-labs.md)
