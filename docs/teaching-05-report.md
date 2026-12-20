# Teaching notes 5 — Audit the engineering report

Allow 40 minutes. Ask for the two verdicts separately. Students can reproduce the software’s result and still question the choice of baseline.

## Replay checks

Under **03 Independent flight test**, look for `atlantiksolar-power-curve.csv` as A and `atlantiksolar-dawn.csv` as B. The prediction identifier displayed in Studio matches the first 16 characters of **Prediction SHA-256**. Both models cover 7 of 7 dawn speeds. Zero fall outside A’s supported range of 7.808 to 13.498 m/s.

Opening the embedded experiment in the same version should give **Recomputed results match the saved experiment.** Check the same identifier, counts and scores after replay. This checks reproducibility. It cannot establish when the prediction was made, who made it or whether the model is accurate on new flights.

## Worked comparison

At 7.907 m/s the fraction between A’s neighbours is (7.907 − 7.808) / (8.013 − 7.808) = 0.48293. Interpolated power is 42.05 + 0.48293 × (40.58 − 42.05) = 41.340 W. Subtracting 44.99 W gives −3.650 W. The report’s original and calibrated powers give 45.61 − 44.99 = +0.62 W and 41.91 − 44.99 = −3.08 W.

| True speed (m/s) | Line (W) | Line error (W) | Original error (W) | Fit error (W) |
|---|---|---|---|---|
| 7.907 | 41.340 | −3.650 | +0.62 | −3.08 |
| 8.101 | 40.335 | −3.765 | +2.27 | −1.66 |
| 8.314 | 39.743 | −2.927 | +4.58 | +0.31 |
| 8.720 | 42.382 | +1.142 | +8.82 | +3.91 |
| 9.123 | 44.060 | +0.160 | +8.51 | +3.04 |
| 9.274 | 44.205 | −2.935 | +6.55 | +0.84 |
| 9.662 | 45.680 | +0.370 | +10.97 | +4.59 |

At 9.123 m/s both flights have an observation. Copy A’s 44.06 W and compare it with B’s 43.90 W. The line’s squared errors total 46.141 W². Taking the square root of 46.141 / 7 gives **2.567 W**. Studio’s original and calibrated RMSEs are **6.969 W** and **2.894 W**. Accept ±0.01 W throughout for rounding and require the same seven speeds.

Calibration saves about 4.08 W of RMSE. The lookup beats the calibrated model by about 0.33 W, despite losing at four of the seven speeds. For example, calibration is closer at 8.314 m/s but misses by 4.59 W at 9.662 m/s, where the line misses by just 0.37 W. Squaring gives that large miss considerable weight.

This is one narrow range on one other flight. Interpolation can exploit nearby observations of the same aircraft but has no estimate outside the measured interval and ignores changes in conditions. The small gap alone cannot establish which method will win on a new flight.

## Optional reverse test

Fit on dawn and test on the sweep. Studio scores 16 of 20 points at 3.97 W RMSE after fitting. Eleven of those lie outside dawn’s range. Restrict both methods to 8.013, 8.326, 8.650, 9.123 and 9.551 m/s. Studio now wins with **1.918 W** against **2.287 W** for interpolation. Comparing a five-point lookup to the full 16-point score would reverse the verdict.

## Marking

Award 1 point for a reasoned prediction, 2 for the report and replay checks, 3 for interpolation with the exact match and signed errors, 2 for the three equal-coverage scores and subtraction, and 2 for the two verdicts with a counterexample and limitation. Total 10 points. The reverse test is optional.

## Troubleshooting

- If the attachment is missing, export again with **Yes** and use the original HTML. Printing loses the download link.
- For unexpected errors use the worksheet’s three-decimal speeds, A’s **Measured (W)** column and B’s **Flight B · Independent test** table. Use seven equal weights.
- An opposite sign throughout leaves RMSE unchanged. Check the worked subtraction before awarding the signed-error point.

[Teaching notes](teaching-notes.md)
