# Teaching notes 1 — Can a fresh cell predict runtime?

Allow 30 minutes. Ask for the ranking before students read **Measured battery**, which opens on the later run. A student who expects the initial repeat to be closest because it shares a cell and recent charge history has a defensible prediction.

## Worked results

The baseline is NASA RW3 step 3. Its interpolated cutoff is 7,232.95 s, displayed as **120.55 min**.

| Test | Measured (min) | Error (s) | Error (%) | RMSE (mV) | Mean residual (mV) | Peak absolute error (mV) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| RW3 step 5 | 120.19 | +21.5 | +0.30 | 4.4 | +2.0 | 29.1 |
| RW3 step 945 | 116.62 | +236.0 | +3.37 | 31.8 | +14.7 | 206.5 |
| RW4 step 3 | 118.71 | +110.3 | +1.55 | 20.6 | +14.6 | 122.7 |

For step 945 the observed crossing is 6,996.96 s. The prediction is late by 7,232.95 − 6,996.96 = 235.99 s. Using the displayed figures, 100 × 236.0 ÷ (60 × 116.62) gives +3.37%. The repeat and RW4 pass the 2% screen. The cycled discharge fails. All three predictions are optimistic.

## Interpretation

RW3 step 945 falls away sooner. Its residual rises sharply near cutoff, reaching about +207 mV there. Much of the trace agrees more closely, so its time-weighted RMSE is 31.8 mV. The comparison ends at the earlier cutoff. The later part of the predicted curve contributes no residual.

The repeat’s cell sensor reads 20.30–24.35 °C and the cycled run’s reads 22.31–25.56 °C. These readings describe the cell sensor. Ambient temperature is unknown. A useful follow-up would compare replicated cycled and control cells under the same ambient and starting cell temperature, charge protocol, current and cutoff. Cycling alone cannot be identified as the cause here. One passing RW4 recording gives little evidence about cell spread or a pack under changing load.

## Marking

Award 1 point for a reasoned forecast regardless of its accuracy. Give 3 for the evidence (baseline and rows 2, reopening the correct JSON 1), 2 for percentages and decisions, 2 for linking the late positive residual to excess predicted runtime, and 2 for the control proposal and pack caveat supported by the temperatures. Total 10 points.

Accept ±0.01 min, ±0.1 s, ±0.1 mV and ±0.02 percentage points. Allow ±0.6 s for a clearly shown subtraction of rounded minutes. These allowances cover reading and rounding.

## Troubleshooting

If the answer is roughly 60 times too large, check the minutes-to-seconds conversion. If **Open run…**, under **Use your own data**, restores RW4, reselect step 945 and export the JSON again. The active comparison is the one saved.

[Teaching notes](teaching-notes.md)
