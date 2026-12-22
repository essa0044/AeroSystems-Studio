# Reconciliation report

Compare measurements with predictions across several test conditions. Each condition is one prediction record: one aircraft and scenario, predicted before its test, with the measurements attached afterwards. For each outcome, the **Reconciliation** workspace under **Reports** says how far the predicted medians were from what you measured and whether a bias correction carries to a condition it was not estimated from. For the condition with the largest difference, it also names the inputs that the condition's ensemble associates most with the predicted outcome. Studio computes every number. You write the explanations and planned improvements.

## Build the outage example report

1. Use **Project → Open project…** to load `examples/survey-generator-outage.json`. In **Systems lab**, set **Ambient temperature** to 15 °C. [Example project](../examples/survey-generator-outage.json)
2. In **Uncertainty**, open **Samples, seed and spread**, set **Seed** to 57, **Samples** to 512 and **Spread** to 1, then select **Run ensemble**. Select **Record prediction…** and save the record as `outage-15C.json`. [Worked uncertainty experiment](uncertainty.md)
3. Repeat steps 1 and 2 at 20 °C and 25 °C, and save `outage-20C.json` and `outage-25C.json`. Studio numbers the conditions C1, C2 and so on in order of prediction time, so these records become C1, C2 and C3.
4. After each test, open its record in **Predictions** and use **Attach measurement…** to attach the time to empty and the peak bay temperature. In this example the values are illustrative numbers typed by the student, not measurements, and each record marks them "entered by student". C2's time to empty is the 37.5 min from [Prediction records](prediction-records.md).

   | Condition | Ambient temperature (°C) | Time to empty (min) | Peak bay temperature (°C) |
   | --- | ---: | ---: | ---: |
   | C1 | 15 | 41.0 | 26.5 |
   | C2 | 20 | 37.5 | 31.0 |
   | C3 | 25 | 39.0 | 35.0 |

5. Select **Reconciliation** under **Reports**, select **Add prediction records…** and choose the three files. Studio shows "Re-running 1536 samples to check reproduction…" while it re-runs each record's ensemble in the background, then "Reproduction checked: 3 reproduced." The **Reproduction** column gives each condition's result.
6. With the first record, the workspace shows its three steps: **Conditions** lists the tests, **Agreement** compares them with the predictions, and **Explain and export** is your part.

Studio refuses a record that does not verify or has no measurements yet. It also refuses a record that holds the same prediction, or the same aircraft and scenario, as a condition already in the report. Repeated tests of one condition belong in one record, as further measurements. A report holds up to 40 conditions. **Remove condition** takes the selected condition out of the report and numbers the rest again.

## Read the agreement

In the **Agreement** step, **Agreement by outcome** has one row for each outcome with a counted measurement. In the example it reads:

| Outcome | Scored (n) | Inside band | Bias (median − measured) | RMSE | Held-out RMSE after bias correction | Largest discrepancy |
| --- | --- | --- | --- | --- | --- | --- |
| Time to empty (min) | 3 | 3 of 3 | +0.499 min (n = 3) | 1.52 min (n = 3) | 2.15 min (n = 3) | C2: +2.17 min |
| Peak bay temperature (°C) | 3 | 2 of 3 | +3.98 °C (n = 3) | 4.03 °C (n = 3) | 0.935 °C (n = 3) | C3: +4.81 °C |

An error is the predicted median minus the measured value, so a positive error means the model over-predicted. The peak bay temperature errors are +3.31 °C, +3.81 °C and +4.81 °C, and C3 lies below its band. The model over-predicts every condition by about 4 °C, so a bias estimated from any two conditions carries to the third: the held-out RMSE is far below the RMSE. The time-to-empty errors scatter around zero inside their bands. A bias from two conditions does not carry to the third, and the held-out RMSE exceeds the RMSE.

Withholding needs at least 2 scored conditions, and every figure shows its n. A few conditions give fragile estimates: one more test can change the bias, the RMSE and, most of all, the held-out RMSE.

**Predicted versus measured** plots one outcome at a time. Choose it with **Plotted outcome**. Measured values run across and predicted medians up, on one range in the outcome's unit, and each bar spans the 5th to 95th percentile of its condition's ensemble. Points above the dashed 1:1 line were over-predicted. A caption below the legend names any condition left out, such as a battery that outlasted the scenario. Open **Withheld conditions** for the plotted outcome. It lists each condition's error, the bias from the other conditions and the error after correcting by that bias. For peak bay temperature:

| Withheld condition | Median − measured | Bias from the other conditions | Error after correcting by that bias |
| --- | --- | --- | --- |
| C1 | +3.31 °C | +4.31 °C | -1 °C |
| C2 | +3.81 °C | +4.06 °C | -0.25 °C |
| C3 | +4.81 °C | +3.56 °C | +1.25 °C |

**Counted and superseded measurements** opens a list of every measurement in every record. For each outcome, only the latest measurement in each record counts, and earlier ones are marked as superseded. A measurement after the scenario end, or of an outcome that was not predicted, is counted but not scored. Notes below the table say how a band was formed. In the example, C1's time-to-empty band covers the 331 of 512 runs that emptied within 45 min. Studio does not average across outcomes, because each has its own unit.

Conditions predicted with different solver or ensemble method versions, or with different spreads, are not refused. One plain line above the statistics names them, in the workspace and in every export.

## How Studio computes the statistics

For each outcome, take the n conditions whose counted measurement is scored, that is, inside, below or above its band. With eᵢ the predicted median minus the measured value for condition i:

- bias = (e₁ + … + eₙ) / n
- RMSE = √((e₁² + … + eₙ²) / n)
- held-out error cᵢ = eᵢ − the mean of the other n − 1 errors, for n ≥ 2
- held-out RMSE = √((c₁² + … + cₙ²) / n)

For C1's peak bay temperature, the other two errors average +4.31 °C, so its held-out error is 3.31 − 4.31 = −1 °C. Uncorrected errors involve no fitting. Corrected errors show whether a bias correction carries to a condition it was not estimated from. Studio uses only correctly rounded operations, so a recomputation from a bundle matches exactly on any machine. **Inside band** counts the measurements within the 5th–95th percentile band, limits included. The bands show the spread of the model under its assumed input ranges, not confidence intervals.

## Differences and improvements

In the **Explain and export** step, **Differences and improvements** has two rows for each outcome. Select a row to read **Studio's summary** of it under the table. For a **Difference**, the summary names the largest discrepancy, the conditions below and above their bands and the statistics. For an **Improvement**, it ranks, for the condition with the largest discrepancy, the inputs whose sampled values its re-run ensemble associates most strongly with the outcome, by Spearman ρ: the first three and any that tie with the third. Each input shows its evidence basis and, where Studio's data holds one, a suggested measurement. For peak bay temperature in the example, **Bay ventilation fan — cooling conductance** ranks first, with evidence basis synthetic. The association holds within the ensemble and does not show the cause of the difference. Studio ranks inputs only when the re-run reproduces the record.

Write the **Explanation** or **Planned improvement** of the selected row in the box below its summary, up to 2,000 characters each. The table shows which rows have a text. Studio stores a pasted non-breaking or other special space as a plain space. When the title or a text holds a character that a report cannot hold, such as a zero-width space, a note beside it says so, and the exports stay unavailable until you remove it.

An exported report shows the summaries in the table too, and its **Rubric item** column maps each row to an item of the AIAA Design/Build/Fly 2026–27 rubric: **Performance Results** for a Difference and **Preliminary Design** for an Improvement. This is Studio's mapping, not the rules' wording, and the rules change every year: check the current rules.

## Export and hand in

**Export bundle…**, **Export HTML…** and **Export PDF…** become available once a condition is scored and the re-runs have finished. Until then, their tooltips say why.

- **Export bundle…** writes a ZIP file with the report and each record's exact bytes.
- **Export HTML…** writes one page with the charts inlined as images. It loads nothing from elsewhere.
- **Export PDF…** prints the same page on A4 with 12 mm margins.

The HTML page and the PDF show the report SHA-256, which also identifies the report in the bundle. After each export, the row **Report SHA-256** at the top of the workspace holds it, so that you can hand it in with the file. Studio keeps the report title and every explanation and planned improvement only in bundles, not in records or projects. When the text has changed since the last bundle export or open, closing Studio or opening another bundle asks whether to save it. **Save** exports a bundle and asks for a file name, **Discard** drops the changes, and **Cancel** keeps Studio open with the report as it is.

Bundles do not carry supporting files, such as a logger CSV. Hand them in alongside the bundle. The report lists each file's name, size and SHA-256 from its record, so a teammate can check each file with a SHA-256 tool, for example `certutil -hashfile bench-log.csv SHA256` on Windows or `sha256sum bench-log.csv` on Linux.

## Check a bundle

**Open bundle…** restores a bundle's records and text, recomputes every number, re-runs each ensemble in the background and warns about any difference from what the bundle holds. A report names the Studio that computed it, so a bundle exported by another Studio version recomputes here to a report with another SHA-256. Studio says so and asks before discarding that report. Export the bundle again, so that the HTML page and PDF you hand in match a bundle. The row **Report SHA-256** holds the hash of the bundle that you opened: compare it with the one handed in. Without the workspace, run this command from the repository root:

```bash
python -m aerostudio.reconciliation outage-report.zip
```

The command prints the report SHA-256, each condition's prediction SHA-256 and the report as text. It exits with one of three statuses:

- **0**: the bundle is internally consistent. Every record verifies, every number matches its recomputation exactly, and every ensemble re-runs and reproduces its record.
- **1**: something differs, and the command names each difference.
- **2**: the bundle cannot be read or is refused, or nothing differs but an ensemble cannot be re-run here, for example because its record names another solver or ensemble method version.

A bundle has no signature. Anyone can edit a bundle and recompute its hashes, so a clean check shows that the bundle is consistent, not that it is the one handed in. Compare the SHA-256s that the command prints with those handed in.

## Bundle format

| Member | Content |
| --- | --- |
| `reconciliation.json` | `format` (`aerostudio.reconciliation.v1`), `report` and `report_sha256`, the SHA-256 of the canonical `report` |
| `records/C1.json`, `records/C2.json`, … | Each condition's prediction record, byte for byte as it was added |

`report` holds `title`, `versions` (the exporting Studio and its solver and ensemble method versions), `counting` (`latest`) and `conditions`: each condition's ID, member file, original file name, prediction SHA-256, number of measurements and last measurement SHA-256. It also holds `text`, each outcome's explanation and planned improvement, stripped and only where written, and `results`: the version flag, each condition's reproduction, every measurement's position, error and counting, and each outcome's statistics. The canonical form is the one that prediction records use: sorted keys, no spaces and UTF-8. A title holds up to 160 characters.

[Prediction records](prediction-records.md) · [Worked uncertainty experiment](uncertainty.md) · [Report code](../aerostudio/reconciliation.py)
