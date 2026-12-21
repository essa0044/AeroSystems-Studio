# Lab 4 — Test on a second flight

**30 minutes** · Decide whether calibrating a model on one flight improves its battery power predictions on another.

## Starting point

Use a fresh Studio session, a folder for your work and a calculator. Save any earlier work first. Both flights of ETH Zurich’s solar aircraft AtlantikSolar come with Studio. You can work offline without previous labs.

Flight A is a speed sweep. Flight B is a separate set of steady runs at dawn during an 81-hour flight. The model uses an extra drag area to account for drag beyond the wing. Studio can adjust this one number to fit A, then test both the original and the adjusted model on B.

## Predict

Before selecting a flight, write down which model you expect to have the smaller error on B and why. Would you expect the same model to win at every speed?

Use **error = predicted power − measured power**. Bias is the mean signed error. A positive bias means the model predicts too much power. Root mean square error (RMSE) is the square root of the mean of the squared errors. Large misses matter even if their signs cancel in the bias.

## Procedure

1. In **Aerodynamics**, choose **Flight test** and find **Flight power check**. Set **Flight** to **AtlantikSolar, speeds of 7.4 to 13.5 m/s**. Keep the supplied settings. If you used **Start two-flight test** on **Home**, the sweep is already selected.
2. Below the chart, open **Errors at each airspeed** and find a **refused** cell under **Predicted**. Hover over the cell to read why, or open the notes above the chart. Record one speed and the reason. A refused speed contributes no error to the score.
3. Under **Independent flight test**, choose **Freeze prediction**. Open **What this test used**. Copy the identifier after **Prediction**, the frozen drag area and the avionics power. This fixes the inputs for the test. The comparison in **Flight power check** stays editable.
4. Choose **Fit current flight as A**. Under **What this test used**, record the original and fitted results and the error with one point withheld at a time. For each withheld prediction Studio fits the remaining speeds of A.
5. Keep the speed sweep selected. Choose **Test on dawn flight**. Under **What this test used**, copy both source names and check the prediction identifier against step 3. Record both B scores from **Test on flight B**. Studio uses B’s recorded conditions and keeps the drag areas fixed.
6. Open **Flight B at each airspeed**. For the slowest row, subtract **Measured** from **Original** and from **Fit from A**. Compare the absolute errors. Check whether your conclusion at that speed agrees with the overall RMSE.
7. Choose **Save experiment…** and save the completed test as `lab-04.aero`. Keep it for replay in Lab 5. If your instructor collects files by student ID, prefix your submission copy with your ID, for example `ada-lab-04.aero`. The separate aircraft project file does not hold this test.

## Record

Copy this table. Count speeds, giving the number scored and the total available at each stage. The withheld test uses only A’s supported speeds.

| Stage | Speeds scored / available | Drag area (m²) | Bias (W) | RMSE (W) |
|---|---|---|---|---|
| A original | | | | |
| A fitted | | | — | |
| A withheld | | Varies | — | |
| B original | | | | |
| B calibrated on A | | | | |

Alongside the table give the prediction identifier, avionics power (W), source names, one refusal and your two calculations at the slowest B speed (m/s).

## What to submit

Submit `lab-04.aero`, your prediction and your completed record. In a short paragraph, decide whether the calibration helped on B. Cite coverage, bias, RMSE and the slowest row. Explain what B tests beyond withholding a speed from A. The model uses a substitute propeller and wing section. How might that affect the meaning of the fitted drag area?

## Marking

| Evidence | Points |
|---|---|
| Prediction with reasoning before the test | 1 |
| Replayable experiment with A and B, prediction identifier and sources | 2 |
| A results, drag areas and explanation of one refusal | 2 |
| Both B scores with coverage and the signed error calculations | 3 |
| Conclusion about the second flight and a limit on the interpretation of drag | 2 |
| **Total** | **10** |

[All five labs](university-labs.md)
