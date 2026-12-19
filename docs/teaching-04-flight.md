# Teaching notes 4 — Test on a second flight

Allow 30 minutes. Ask students to defend a prediction before they select the sweep. After the test, ask which model they would choose if the aircraft spent all its time at the slowest dawn speed.

## Expected record

The frozen model uses 6.45 W for avionics. In the completed experiment, A is `atlantiksolar-power-curve.csv` and B is `atlantiksolar-dawn.csv`. The displayed prediction identifier stays the same through fitting, testing and replay. Check it against the student’s file.

| Stage | Speeds | Drag area | Bias | RMSE |
|---|---|---|---|---|
| A original | 16 of 20 | 0.01160 m² | +10.10 W | 10.57 W |
| A fitted | 16 of 20 | 0.00342 m² | — | 2.48 W |
| A withheld | 16 of 16 | Varies | — | 2.61 W |
| B original | 7 of 7 | 0.01160 m² | +6.04 W | 6.97 W |
| B calibrated on A | 7 of 7 | 0.00342 m² | +1.13 W | 2.89 W |

Accept 16 fitted points with either 20 observations or 16 supported speeds as the stated denominator. Allow ±0.01 W, ±0.01 m/s and ±0.00001 m² for display rounding. Counts must agree exactly.

## Reasoning

The four slowest A speeds require more lift at the wing root than the substitute E387 data cover. For example, at 7.405 m/s the required section lift coefficient is 1.327 and the data reach 1.206. The aircraft flew there. This is a limit of the model.

At 7.907 m/s (displayed as 7.91 m/s) the original error is 45.61 − 44.99 = +0.62 W. Calibration gives 41.91 − 44.99 = −3.08 W. Absolute error grows at that speed. Over the same seven B speeds, RMSE drops by about 4.08 W and the positive bias shrinks. Both results can hold because a large improvement elsewhere counts heavily in the squared errors.

Withholding one A speed still draws every fit from that flight. B tests transfer to a different flight. B’s dawn power points were held out of the drag fit. The exercise is retrospective. The fixed avionics estimate comes from motor-off glides in the same 81-hour log. The fitted area can absorb errors in the substitute propeller or wing section, so the data cannot isolate physical drag.

## Marking

Award 1 point for a reasoned prediction in either direction, 2 for a replayable file with identifier and sources, 2 for A’s results and a refusal, 3 for the two B scores with counts and the slowest-row calculations, and 2 for explaining transfer and the drag limitation. Total 10 points.

For a class, open `examples/assignment-aero.json` in **Instructor**. Collect files named with the student ID first, such as `ada-lab-04.aero`, and follow the [grading guide](grader.md#7-aerodynamics-experiments). Check the assigned flight pair and mark the reasoning yourself.

## Troubleshooting

- If the button says **Test on speed sweep**, dawn was selected first. Save any needed work, choose **Clear test**, select the sweep and freeze again.
- If the student reports 2.61 W for B, direct them to **Independent flight test**. The withheld score uses A only.
- Open the submitted file with **Open experiment…**. A pending B stage means the student needs to finish the test and save the experiment again.

[Teaching notes](teaching-notes.md)
