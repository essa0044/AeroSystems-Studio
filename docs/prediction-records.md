# Prediction records

Record what the model predicts before a test, then attach what you measure. A prediction record is one JSON file. It holds the aircraft, the ensemble settings, the sampled input ranges and the predicted 5th–95th percentile bands, with a SHA-256 that changes if any of them is edited. Measurements are added to the end of the file. Studio cannot edit or remove them.

## Record the outage example

1. Open `examples/survey-generator-outage.json` and select **Uncertainty**. Under **Samples, seed and spread**, set **Seed** to 57, **Samples** to 512 and **Spread** to 1, then select **Run ensemble**. [Worked uncertainty experiment](uncertainty.md) · [Example project](../examples/survey-generator-outage.json)
2. Select **Record prediction…**. The button appears with the results, and is available while they match the current aircraft and settings. The dialog lists the predicted bands:
   - time to empty 34.11–44.45 min, median 39.67 min, from the 331 of 512 runs that emptied within the 45 min scenario
   - peak bay temperature 30.62–40.21 °C, median 34.81 °C
   - unserved energy 0–71.62 Wh, median 17.37 Wh
   - final battery charge 0–19.97 %, median 0 %
3. Optionally type a **Hypothesis**, for example "Battery capacity sets the time to empty". Select **Save prediction…** and choose a file name. The record opens in **Predictions** under **Reports**.
4. Studio checks the record and re-runs its 512 samples. The hint beside **Checks and settings** then reads "verified, reproduced". Open the row for the details: "Reproduced exactly", and a line that confirms that the prediction matches its SHA-256.
5. In the same row, select **Copy prediction SHA-256** and submit the hash to your instructor before the test. You can keep the file. Later, the hash shows that the prediction has not changed since you submitted it.

## Attach a measurement

After the test, select **Attach measurement…**. Choose the **Measured outcome**, type the **Measured value** in the unit shown and describe **How it was measured**. Studio does not convert units. Optionally choose a supporting file, such as the logger CSV. Studio records its name, size and SHA-256, not its folder or contents. Keep the file with the record. Anyone can check it with a SHA-256 tool, for example `certutil -hashfile bench-log.csv SHA256` on Windows or `sha256sum bench-log.csv` on Linux. Each measurement is marked "entered by student" and stamped with the UTC time of attachment.

For example, type 37.5 min for time to empty. This is an illustrative number typed by the student, not a measurement. The row reads **Inside band**, and **Median − measured** is +2.17 min. The note explains that the band covers the 331 runs that emptied within 45 min, and that 181 runs were still charged at the end.

An attached measurement is permanent. To correct one, attach a new measurement and explain the correction in **How it was measured**.

## Read the comparison

- **Position** places the measured value inside, below or above the 5th–95th percentile band. The band's limits count as inside.
- **Median − measured** is the predicted median minus the measured value, in the outcome's unit. Trade-study residuals use the same sign.
- **Time to empty** needs care when some runs were still charged at the scenario end. The band then covers only the runs that emptied. A battery that lasted beyond the scenario reads **After scenario end** and has no error, like the runs that were still charged. If no run emptied, a battery that emptied within the scenario reads **Not predicted**. If every run emptied, a time after the scenario end is compared with the band like any other value.
- A record without a connected battery accepts only peak bay temperature and unserved energy.
- The bands show the spread of the model under the assumed input ranges, not a confidence interval. A value inside the band does not validate the model, and a value outside it does not identify the wrong input. Use the sensitivity ranking in **Uncertainty** to choose what to measure next.

To compare measurements with predictions across several test conditions, one record for each, add the records to a report in the **Reconciliation** workspace. [Reconciliation report](reconciliation-report.md)

## What a record shows

The SHA-256 detects any change to the frozen prediction: the aircraft, the settings, the input ranges, the bands or the hypothesis. It is not a signature, because anyone can edit a file and recompute the hash. It shows that a prediction came first only when it matches a hash that was submitted before the test. Times come from the computer's clock.

Each measurement is chained to the one before it. Editing, removing or reordering an earlier measurement is detected. Removing the newest measurements is not. A record that fails a check opens read-only, with a warning that lists the problem, and cannot take more measurements.

## Reproduction

When a record opens, Studio loads its aircraft and checks the solver version, the ensemble method version, the model fingerprint and the sampled input ranges. If any of them differ, Studio lists the change, such as "Ensemble method version 1 → 2", and shows the prediction as recorded without re-running it. Otherwise it re-runs the ensemble in the background and reports one of three results under **Checks and settings**:

- **Reproduced exactly**: every percentile and observed-run count is identical.
- **Reproduced within floating-point rounding**: the run counts are identical and every percentile agrees with its recorded value within a relative 1e-9, or an absolute 1e-12 near zero. A different processor, operating system or library build can cause such differences. The message gives the largest difference with its unit.
- **Not reproduced**: the message gives the run counts that differ and the largest percentile difference with its unit. It also names any change in the Studio, Python, NumPy or operating system version since the record was made.

A record of 1024 samples of the battery-temperature bench takes about 15 s to re-run. Closing Studio waits for a running check to finish.

## Compare a time history with a bench CSV

When a verified record reproduces exactly or within rounding, open **Reproduced time history**. It shows the ensemble median and the 5th–95th percentile band at each time, alongside the nominal run of the frozen aircraft. Studio regenerates these curves from the record's aircraft and settings. The record's hash covers the saved scalar outcomes, while the time-series curves are generated for this view.

Choose **Bay temperature**, **Battery charge**, or **Unserved power**, then select **Compare bench CSV…**. Use the same elapsed-time origin as the scenario and a `time_min` column. Name the measured column `temp_c` for degrees Celsius, `soc_pct` for percent (0–100), or `unserved_w` for watts. Battery charge is available when the frozen aircraft has connected storage. The CSV reader uses the same units and formats as **Trade studies**. [Bench trace format](workbench-guide.md)

The comparison needs at least two measured rows within the run. Studio plots those rows and reports the root mean square error and the mean of **nominal − measured**, in the selected channel's unit. It linearly interpolates nominal temperature and charge at the measured timestamps and holds nominal unserved power constant between samples. Rows outside the run are counted and excluded.

The CSV filename and SHA-256 identify the bytes used for the overlay. **Clear trace** or opening a record removes the overlay. The overlay leaves the record file and its measurements unchanged. Use **Attach measurement…** to preserve a scalar reading with its supporting file reference.

## File format

| Field | Content |
| --- | --- |
| `format` | `aerostudio.prediction.v1` |
| `prediction` | The frozen part. It contains `created_utc`; `versions` (Studio, solver, ensemble method and aircraft schema; the aircraft schema is the `schema_version` written in `aircraft`, 2, or 3 when a component has an override note) and `environment` (Python, NumPy and operating system). It also contains `aircraft` (the project file content), `aircraft_fingerprint` and `model_fingerprint`, and `method` (samples, seed and the dimensionless spread). The remaining fields are `sampled_inputs` (each input's evidence basis, nominal value and sampled range, with its unit), `outcomes` (5th, 50th and 95th percentiles with units, and the number of runs observed) and `hypothesis`. |
| `prediction_sha256` | SHA-256 of the canonical prediction |
| `measurements` | Appended entries with `outcome`, `value`, `unit`, `recorded_utc`, `origin`, `method_note`, `file` (name, SHA-256 and size in bytes, or null) and `sha256` |

The canonical form sorts keys, removes spaces and encodes text as UTF-8. Layout and key order are therefore not part of the hash, and a reformatted file still verifies. This Python code checks a record's prediction hash:

```python
import hashlib, json

record = json.load(open("prediction-record.json", encoding="utf-8"))
text = json.dumps(
    record["prediction"], sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
)
print(hashlib.sha256(text.encode("utf-8")).hexdigest() == record["prediction_sha256"])
```

A measurement's `sha256` is the hash of the canonical form of `{"previous_sha256": p, "measurement": m}`. Here `m` is the entry without its `sha256` and `p` is the previous entry's `sha256`, or `prediction_sha256` for the first entry. The aircraft fingerprint is the project hash that study bundles record.

Studio refuses a record with duplicate, missing or unknown fields, non-finite numbers, or values of the wrong type, range or unit. The limits are as follows:

- 4 MB per record
- 500 measurements
- 2,000 characters for the hypothesis and 500 for each method note. **Save prediction…** stores a non-breaking, narrow no-break or other special space in the hypothesis as a plain space, and Studio refuses any other character that does not print, apart from tabs and line breaks
- 100 MB per supporting file, with a name of up to 255 characters
- time to empty 0–100,000 min
- peak bay temperature −80 to 250 °C
- unserved energy 0–1,000,000 Wh
- final battery charge 0–100 %

[Model evidence and limits](model-evidence.md) · [Record code](../aerostudio/predictions.py)
