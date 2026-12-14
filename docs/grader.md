# Grader and lab bundles

Give each student their own aircraft parameters, collect their study bundles and prediction records, and re-run every submission headlessly. The grader writes a report with one row per check and a summary with one row per student. It runs from the command line and needs no window:

```
python -m aerostudio.grader assign SPEC ROSTER.csv OUT_DIR
python -m aerostudio.grader grade SPEC ROSTER.csv SUBMISSIONS_DIR OUT.csv
```

Run it from the repository root in the project environment, as you would the study runner. Paths inside the assignment file are relative to that file, not to the folder you run from. The worked example below uses [`examples/assignment-outage.json`](../examples/assignment-outage.json). Its numbers come from Studio 0.3.0 with solver version 2. [Grader code](../aerostudio/grader.py)

## 1. Write the assignment

An assignment is a JSON file in the `aerostudio.assignment.v1` format:

```json
{
  "format": "aerostudio.assignment.v1",
  "title": "Generator outage: bay temperature and battery reserve",
  "aircraft": "survey-generator-outage.json",
  "seed": "outage-2026",
  "parameters": [
    {"path": "scenario.ambient_c", "low": 10, "high": 40, "step": 0.5, "unit": "°C"},
    {"path": "scenario.fault_min", "low": 5, "high": 30, "step": 1, "unit": "min"}
  ],
  "deliverables": ["study", "prediction"],
  "tolerances": {
    "peak_temp_c": {"absolute": 0.001, "unit": "°C"},
    "final_soc_pct": {"absolute": 0.01, "unit": "%"}
  }
}
```

The example file lists more tolerances than this excerpt.

| Field | Meaning |
| --- | --- |
| `title` | 1–160 characters. |
| `aircraft` | The base aircraft project, as a path relative to the assignment file. |
| `seed` | A whole number or a text. Keep it private if students should not work out each other's values. |
| `parameters` | 1–20 entries. `path` is `scenario.ambient_c` (°C), `scenario.fault_min` (min), `scenario.duration_min` (min), or `components.<id>.<field>` for a component's rating, where the field is `mass_kg` (kg), `power_w` (W), `generation_w` (W), `capacity_wh` (Wh) or `station_m` (m). `unit` must be the path's unit. `low` and `high` must both be values the aircraft accepts, and `step` must be greater than 0. |
| `deliverables` | `"study"`, `"prediction"` or both. A study is the `.zip` from **Trade studies → Export study…**; a prediction is the `.json` record from **Uncertainty → Record prediction…**. |
| `tolerances` | The absolute tolerance for a checked quantity, with its unit: a parameter path, or a reported quantity such as `peak_temp_c` (°C), `temp_c` (°C), `soc_pct` (%), `final_soc_pct` (%), `energy_unserved_wh` (Wh), `time_to_empty_min` (min), `start_min` (min) or `demand_w` (W). A quantity without a tolerance must match to floating-point rounding, a relative difference of 10⁻⁹. Measured, predicted and residual columns of a bench comparison use the tolerance of their channel, such as `temp_c`. |

The grader refuses a file it cannot use, and names the field, for example `Parameter 2 (scenario.fault_min): 'high' is outside what the aircraft accepts. Fault time (min) must be a number from 0 to 1440.` or `tolerances.peak_temp_c.unit must be '°C'.`

## 2. Give each student their parameters

The roster is a CSV file with a `student_id` column. Other columns, such as names, are ignored. Each ID names a file, so it must be 1–64 letters, digits, `.`, `_` or `-`, starting with a letter or digit, and IDs must differ by more than letter case.

```
student_id,name
ada,Ada
bo,Bo
cy,Cy
```

```
python -m aerostudio.grader assign examples/assignment-outage.json roster.csv assigned
```

The command writes one aircraft per student, `assigned/ada.json` and so on, named after the student (`Survey aircraft (ada)`), and `assigned/assignment.csv`:

```
student_id,file,scenario.ambient_c (°C),scenario.fault_min (min),project_fingerprint
ada,ada.json,37.0,20.0,772ca2270f
bo,bo.json,35.0,23.0,70c1fd4759
cy,cy.json,35.5,11.0,36354f4595
```

Each value is drawn by `random.Random("<seed>:<student_id>")`, for example `outage-2026:ada`, on the grid `low`, `low + step`, … up to `high`. The same assignment and roster give the same values on every run and every computer, so you can run `assign` again to recreate a lost file. Adding a student does not change anyone else's values.

## 3. Collect the submissions

Send each student their aircraft file. In the example, Ada opens `ada.json` and then:

1. In **Trade studies**, she sets **Ambient cases (°C)** to 37, **Fault** to Generator outage and **Onsets (min)** to 20, selects **Run study**, then **Export study…**, and saves `ada-study.zip`.
2. In **Uncertainty**, she sets **Seed** to 7, **Samples** to 64 and **Spread** to 1, selects **Run ensemble**, then **Record prediction…**, and saves `ada-prediction.json`. [Prediction records](prediction-records.md)

Put every file in one folder. A file belongs to the student whose ID starts its name, and the longest such ID wins, so `ada-study.zip` and `ada_v2.zip` are Ada's. A `.zip` file is graded as a study bundle and a `.json` file as a prediction record. Files whose names start with `.` are skipped.

## 4. Grade

```
python -m aerostudio.grader grade examples/assignment-outage.json roster.csv submissions report.csv
```

```
ada: pass (44 pass; 2 files)
bo: mismatch (43 pass, 1 mismatch; 2 files)
cy: missing (2 missing; 0 files)
Report: report.csv. Summary: report-summary.csv.
```

For each study bundle, the grader:

1. reads `aircraft.json` and checks that it carries the student's values;
2. repeats the study in memory with the checks of `python -m aerostudio.studies` ([Share a case with a teammate](workbench-guide.md#share-a-case-with-a-teammate)). An aircraft file edited after export, or a study from another solver or catalogue, cannot be repeated;
3. exports the repeated study and compares every number in `cases.csv`, `intervals.csv` and `samples.csv` with the bundle's, and, when the bundle holds a bench comparison, `measurement_comparison.csv` and `comparison.json`. It also checks that `installed_equipment.json` matches the aircraft.

For each prediction record, the grader:

1. checks that the record's SHA-256 hash chain verifies;
2. checks that its aircraft carries the student's values;
3. re-runs the ensemble, as **Predictions** does when it opens a record, and compares the 5th, 50th and 95th percentiles and the run count of every outcome.

Student files are untrusted. The grader reads them with Studio's size limits (prediction records 4 MB, aircraft files 2 MB, bench traces 4 MB, bundles 100 MB), reads ZIP entries in memory, and refuses a bundle with an absolute or `..` entry path. It runs nothing from a submission. One bad file gives an error row, and grading continues.

## 5. Read the report

`report.csv` has one row per check, with the columns `student_id, file, check, expected, found, unit, tolerance, status`. *Expected* comes from the assignment or the re-run, and *found* from the submission. The status is:

| Status | Meaning |
| --- | --- |
| `pass` | The values agree within the tolerance. |
| `mismatch` | The values differ by more than the tolerance, or the hash chain does not verify. |
| `missing` | The student has no file for a deliverable. |
| `error` | The grader could not check the file: it is unreadable, not a submission type, belongs to no student on the roster, or cannot be re-run. *Found* gives the reason. |

Bo edited the peak bay temperature in his `cases.csv`:

```
student_id,file,check,expected,found,unit,tolerance,status
bo,bo-study.zip,C01 peak_temp_c,50.48229503724114,38.0,°C,0.001,mismatch
bo,bo-study.zip,C01 final_soc_pct,20.555555555555557,20.555555555555557,%,0.01,pass
cy,,study bundle,cy*.zip,no file,,,missing
```

Checks are named after what they compare: `parameter scenario.ambient_c`, `hash chain`, `C01 peak_temp_c` for a `cases.csv` cell, `samples.csv temp_c` for a whole column, `peak_temp_c p50` for a prediction percentile and `time_to_empty_min observed` for its run count. A column check shows its first disagreement, or else its largest difference, and names the case and row when the two cells differ. A submission made with another student's aircraft fails its `parameter` checks.

`report-summary.csv` has one row per student, and one for files that match no roster ID, with the number of files, checks and each status. Its `result` is the most serious status: `error`, then `mismatch`, then `missing`, then `pass`.

```
student_id,files,checks,pass,mismatch,missing,error,result
ada,2,44,44,0,0,0,pass
bo,2,44,43,1,0,0,mismatch
cy,0,2,0,0,2,0,missing
```

## What the grader does not check

- **The study's cases.** A study sets each case's ambient temperature and fault time from its recipe, and Studio proposes the aircraft's ambient temperature ±10 °C and onsets at 0, ⅓ and ⅔ of the flight. The `parameter` checks read the bundle's `aircraft.json`. Tell students which cases to run, and read the case values in rows such as `C01 ambient_c`.
- **Measurements.** Values attached to a prediction record were entered by the student. The hash chain shows that they have not changed since they were attached, not that they are right.
- **The rest of the aircraft.** Only the parameters are compared with the assignment. A re-run shows that the numbers follow from the submitted aircraft.
- **Who made a file.** A student can submit a classmate's work made with their own values.
