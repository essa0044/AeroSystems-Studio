# Grader and lab bundles

Collect study bundles, prediction records, reconciliation bundles and [Aerodynamics experiments](#7-aerodynamics-experiments). The grader checks them offline. The grader writes a report with one row per check and a summary with one row per student. The **Instructor** workspace does all of this in Studio, without editing JSON ([below](#in-studio-the-instructor-workspace)). The grader also runs from the command line and needs no window:

```
python -m aerostudio.grader assign SPEC ROSTER.csv OUT_DIR
python -m aerostudio.grader grade SPEC ROSTER.csv SUBMISSIONS_DIR OUT.csv
```

Run it from the repository root in the project environment, as you would the study runner. Paths inside the assignment file are relative to that file, not to the folder you run from. The worked example below uses [`examples/assignment-outage.json`](../examples/assignment-outage.json). Its numbers come from Studio 0.3.0 with solver version 2. [Section 6](#6-reconciliation-bundles) grades reconciliation bundles with [`examples/assignment-reconciliation.json`](../examples/assignment-reconciliation.json). [Grader code](../aerostudio/grader.py)

## In Studio: the Instructor workspace

Open **Instructor** at the foot of the sidebar. Its three steps, **Assignment**, **Students** and **Grading**, write the same files as the command line, and for the same assignment, roster and submissions its report and summary are the same, byte for byte. The sections below explain each step and file.

1. **Assignment.** Select **Open assignment…** to show an existing file in the form, or fill in a new one: a **Title**, a **Seed**, the **Base aircraft** from **Choose aircraft…** and the **Deliverables** to hand in. **Parameters** opens a list with the **Low**, **High** and **Step** of each value that differs between students, and **Tolerances** one with the accuracy that each result needs. Each parameter and tolerance shows its unit. A number may have a decimal point or a comma. For one such as `1,500`, which can mean 1500 or 1.5, the note at the end of the form asks you to write it without a thousands separator. While the form holds something the grader would refuse, that note gives the grader's reason, for example `Parameter 1 (scenario.fault_min): 'high' is outside what the aircraft accepts.`, and **Save assignment** stays unavailable. The saved file names the aircraft by a path relative to itself, so save it on the same drive as the aircraft. A file that the grader refuses still opens, with the reason, so that you can put it right in the form.
2. **Students.** **Import roster…** reads a CSV file with a `student_id` column and lists each student's values. **Assign to folder…** writes each student's aircraft and `assignment.csv` into a folder of your choice, and the table then shows `assignment.csv`. If the folder already holds any of these files, Studio names them and asks before replacing them. Send each student their own file.
3. **Grading.** **Grade submissions…** re-runs and checks every file in a folder. Grading runs in the background: **Stop grading** stops it before the next file. The summary has one row per student, and one for files that name no student, with the number of `pass`, `mismatch`, `missing` and `error` checks and the result. Select a row to see that student's checks. **What the checks compare** explains them. A damaged file is an `error` row with the reason, an edited number a `mismatch` row and a missing deliverable a `missing` row.
4. **Export report…** writes the report, such as `report.csv`, and `report-summary.csv` beside it. If either file exists, Studio names it and asks before replacing it. Studio refuses a path that would replace the assignment, the roster, the aircraft or a submission. The results belong to the assignment and roster that were graded: **New assignment**, **Open assignment…** and **Import roster…** clear them.

**Assign to folder…** and **Grade submissions…** read the saved assignment and the roster from their files, as the command line does. If the form has unsaved changes, Studio asks to save them first. If the file has changed since Studio opened or saved it, Studio refuses and asks you to open it again. Closing Studio asks about an unsaved assignment and stops grading before the next file.

The form offers each parameter as a range with a step. The `aerostudio.assignment.v1` format has no list of choices.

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
| `parameters` | 1–20 entries. Use an empty list only when the sole deliverable is `"aero"`. `path` is `scenario.ambient_c` (°C), `scenario.fault_min` (min), `scenario.duration_min` (min), or `components.<id>.<field>` for a component's rating, where the field is `mass_kg` (kg), `power_w` (W), `generation_w` (W), `capacity_wh` (Wh) or `station_m` (m). `unit` must be the path's unit. `low` and `high` must both be values the aircraft accepts, and `step` must be greater than 0. |
| `deliverables` | Choose from `"study"`, `"prediction"`, `"reconciliation"` and `"aero"` ([section 7](#7-aerodynamics-experiments)). A study is the `.zip` from **Trade studies → Export study…**; a prediction is the `.json` record from **Uncertainty → Record prediction…**; a reconciliation bundle is the `.zip` that holds `reconciliation.json` and the prediction records it reconciles ([section 6](#6-reconciliation-bundles)). |
| `tolerances` | The absolute tolerance for a checked quantity, with its unit: a parameter path, or a reported quantity such as `peak_temp_c` (°C), `temp_c` (°C), `soc_pct` (%), `final_soc_pct` (%), `energy_unserved_wh` (Wh), `time_to_empty_min` (min), `start_min` (min) or `demand_w` (W). Whatever the tolerance, values within a relative 10⁻⁹ or an absolute 10⁻¹² of each other match, so a quantity without a tolerance must match to floating-point rounding, and a value within 10⁻¹² of zero matches zero. Measured, predicted and residual columns of a bench comparison use the tolerance of their channel, such as `temp_c`. |

The grader refuses a file it cannot use, and names the field, for example `Parameter 2 (scenario.fault_min): 'high' is outside what the aircraft accepts. Fault time (min) must be a number from 0 to 1440.` or `tolerances.peak_temp_c.unit must be '°C'.` A deliverable it does not know is named too: `The field 'deliverables' lists 'Reconciliation', which is not "study", "prediction" or "reconciliation".`

## 2. Give each student their parameters

The roster is a CSV file with a `student_id` column. Other columns, such as names, are ignored. Each ID names a file, so it must be 1–64 letters, digits, `.`, `_` or `-`, starting with a letter or digit and not ending with `.`. It cannot be a name that Windows keeps for a device, `CON`, `PRN`, `AUX`, `NUL`, `COM0`–`COM9` or `LPT0`–`LPT9`, in any letter case, alone or before a `.`, as in `nul.x`. IDs must differ by more than letter case.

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

Each value is drawn by `random.Random("<seed>:<student_id>")`, for example `outage-2026:ada`, on the grid `low`, `low + step`, … up to `high`. The same assignment and roster give the same values on every run and every computer, so you can run `assign` again to recreate a lost file. Adding a student does not change anyone else's values. `assign` replaces files of those names, so give it a folder of its own, not the folder of submissions. **Assign to folder…** in Studio asks first.

## 3. Collect the submissions

Send each student their aircraft file. In the example, Ada opens `ada.json` and then:

1. In **Trade studies**, she sets **Ambient cases (°C)** to 37, **Fault** to Generator outage and **Onsets (min)** to 20, selects **Run study**, then **Export study…**, and saves `ada-study.zip`.
2. In **Uncertainty**, she sets **Seed** to 7, **Samples** to 64 and **Spread** to 1, selects **Run ensemble**, then **Record prediction…**, and saves `ada-prediction.json`. [Prediction records](prediction-records.md)

Put every file in one folder. A file belongs to the student whose ID starts its name with no letter or digit after it, and the longest such ID wins. So `ada-study.zip`, `ada_v2.zip` and `ada.json` are Ada's, but `adam-study.zip` and `ada2.zip` are not: they name no student on the roster, and their row says so. Ask students to put a separator such as `-` or `_` after their ID. Every file of a student is graded, so an old file beside a new one, such as `ada-study-old.zip` beside `ada-study.zip`, has its own rows and counts in the summary: remove it before grading. An `.aero` file is graded as an Aerodynamics experiment. A `.json` file is graded as a prediction record. A `.zip` file is graded by its content: as a reconciliation bundle when it holds `reconciliation.json`, and otherwise as a study bundle. A `.zip` file that cannot be read is graded as the assignment's only kind of bundle, if it asks for one, so that its row gives the reason. A deliverable is missing when none of the student's files is graded as it: a study bundle does not stand in for a reconciliation bundle. Files whose names start with `.` are skipped.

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

`grade` exits 0 once it has written the report, whatever the submissions hold, so read the summary for the results. It exits 2, with the reason, when it cannot read the assignment, the roster or the folder, or cannot write the report. `assign` exits 0 or 2 in the same way.

For each study bundle, the grader:

1. reads `aircraft.json` and checks that it carries the student's values;
2. repeats the study in memory with the checks of `python -m aerostudio.studies` ([Share a case with a teammate](workbench-guide.md#share-a-case-with-a-teammate)). An aircraft file edited after export, or a study from another solver or catalogue, cannot be repeated;
3. exports the repeated study and compares every number in `cases.csv`, `intervals.csv` and `samples.csv` with the bundle's, and, when the bundle holds a bench comparison, `measurement_comparison.csv` and `comparison.json`. A case with more than one row in `cases.csv` is a mismatch, and its first row is compared, so a repeated row cannot hide an edited one. It also checks that `installed_equipment.json` matches the aircraft.

For each prediction record, the grader:

1. checks that the record's SHA-256 hash chain verifies;
2. checks that its aircraft carries the student's values;
3. re-runs the ensemble, as **Predictions** does when it opens a record, and compares the 5th, 50th and 95th percentiles and the run count of every outcome.

Student files are untrusted. The grader reads them with Studio's size limits (prediction records 4 MB, aircraft files 2 MB, bench traces 4 MB, study bundles 100 MB, reconciliation bundles 169 MB), reads ZIP entries in memory, and refuses a bundle with an absolute or `..` entry path. Studio's bundle reader reads reconciliation bundles with its own limits, and refuses an archive unlike Studio's before it unpacks a member. It runs nothing from a submission. One bad file gives an error row, and grading continues.

## 5. Read the report

`report.csv` has one row per check, with the columns `student_id, file, check, expected, found, unit, tolerance, status`. *Expected* comes from the assignment or the re-run, and *found* from the submission. A spreadsheet runs a cell that starts with `=`, `+`, `-` or `@` as a formula, so such text, which a submission's name or content can hold, starts with an apostrophe in the report, such as `'=HYPERLINK(…)`. Numbers are written as they are. A file name that is not valid UTF-8 is written with escapes, such as `ada-\xff.zip`. The status is:

| Status | Meaning |
| --- | --- |
| `pass` | The values agree within the tolerance. |
| `mismatch` | The values differ by more than the tolerance, the hash chain does not verify, or the headless check of a reconciliation bundle finds a difference. A file absent from a bundle, such as `samples.csv`, is a mismatch: its row expects `present`. |
| `missing` | The student has no file for a deliverable. |
| `error` | The grader could not check the file: it is unreadable, not a submission type, belongs to no student on the roster, or cannot be re-run. *Found* gives the reason. |

Bo edited the peak bay temperature in his `cases.csv`:

```
student_id,file,check,expected,found,unit,tolerance,status
bo,bo-study.zip,C01 peak_temp_c,50.48229503724114,38.0,°C,0.001,mismatch
bo,bo-study.zip,C01 final_soc_pct,20.555555555555557,20.555555555555557,%,0.01,pass
cy,,study bundle,cy*.zip,no file,,,missing
```

Checks are named after what they compare: `parameter scenario.ambient_c`, `hash chain`, `C01 peak_temp_c` for a `cases.csv` cell, `C01 case` for a case that is absent, added or repeated, `samples.csv temp_c` for a whole column, `peak_temp_c p50` for a prediction percentile and `time_to_empty_min observed` for its run count. A reconciliation bundle's rows are `headless check`, `C1 re-run`, `C1 parameter …` and its statistics, such as `peak_temp_c bias` ([section 6](#6-reconciliation-bundles)). A column check shows its first disagreement, or else its largest difference, and names the case and row when the two cells differ. The row counts the rows of the whole file below its header, so `samples.csv temp_c (C02, row 98)` is the 98th row below the header, not the 98th row of case C02. A submission made with another student's aircraft fails its `parameter` checks.

`report-summary.csv` has one row per student, and one for files that match no roster ID, with the number of files, checks and each status. Its `result` is the most serious status: `error`, then `mismatch`, then `missing`, then `pass`.

```
student_id,files,checks,pass,mismatch,missing,error,result
ada,2,44,44,0,0,0,pass
bo,2,44,43,1,0,0,mismatch
cy,0,2,0,0,2,0,missing
```

## 6. Reconciliation bundles

A reconciliation bundle reconciles a student's prediction records across test conditions (roadmap 3.3). It is a `.zip` holding `reconciliation.json`, with the report's statistics, and the records it reconciles. The Reconciliation workspace that exports one from Studio is the next part of 3.3; until it lands, `reconciliation.write_bundle()` writes one, as the grader's tests do. [Reconciliation code](../aerostudio/reconciliation.py)

Ask for one with `"reconciliation"` in `deliverables`. Its conditions are different tests of one aircraft, so assign what every condition shares, such as component ratings, and let the conditions differ in what the assignment leaves open, such as the ambient temperature. [`examples/assignment-reconciliation.json`](../examples/assignment-reconciliation.json) gives each student a backup battery capacity and an avionics power:

```json
"parameters": [
  {"path": "components.battery-01.capacity_wh", "low": 150, "high": 240, "step": 5, "unit": "Wh"},
  {"path": "components.avionics-01.power_w", "low": 120, "high": 170, "step": 5, "unit": "W"}
],
"deliverables": ["reconciliation"],
```

With the roster from section 2, `assign` writes:

```
student_id,file,components.battery-01.capacity_wh (Wh),components.avionics-01.power_w (W),project_fingerprint
ada,ada.json,175.0,160.0,7aa820b41b
bo,bo.json,235.0,120.0,79fee08fac
cy,cy.json,215.0,130.0,4aecf4d3a6
```

Ada opens `ada.json`. Before each of three tests, at 15, 25 and 35 °C, she sets **Ambient temperature** in **Systems lab**, runs the ensemble in **Uncertainty** with **Seed** 7, **Samples** 64 and **Spread** 1, and selects **Record prediction…**. After each test she attaches the peak bay temperature with **Attach measurement…** in **Predictions**. She reconciles the three records and hands in `ada-reconciliation.zip`. The predicted medians are 29.88, 39.88 and 49.88 °C. The values typed in this example, 28.9, 40.4 and 47.9 °C, are illustrative, not measurements. Bo hands in a bundle whose peak-temperature bias he changed to 0, recomputing the report's SHA-256 so that only that number differs. Cy hands in nothing.

For each reconciliation bundle, the grader:

1. reads it as `python -m aerostudio.reconciliation` does, with the bundle reader's limits, and runs the same headless check in memory. Every record must verify and match the bundle's index, every number in the report must match its recomputation from the records exactly, and every ensemble is re-run. The `headless check` row gives the exit status and its meaning, with the first five findings;
2. reports each condition's re-run as the check found it, in `C1 re-run` and so on: `reproduced` passes; `not reproduced`, followed by the reason, is a mismatch; and `not run`, with the reasons, such as a record made by another solver version, is an error. The reason for `not reproduced` is what differs, as the **Predictions** workspace gives it, such as the largest difference with its outcome and percentile, or, when the re-run fails or cannot be compared with the record, the error, as the headless check gives it. When a record does not load or cannot join a report, nothing is re-run, and every condition's row is `not run` with the check's reason;
3. checks that each condition's record carries the student's values, as for a prediction record, in `C1 parameter components.battery-01.capacity_wh` and so on;
4. compares the bundle's statistics for each measured outcome with the check's recomputation: the number of scored conditions `n`, the number `inside` the band, `bias`, `rmse` and the held-out `withheld_rmse`. They must match exactly, as the headless check requires, so their tolerance reads `exact`. When a record does not load, nothing is recomputed, and these rows are left out.

| Exit status | Meaning | Row status |
| --- | --- | --- |
| 0 | Every record verifies, every number matches its recomputation and every ensemble reproduces. | `pass` |
| 1 | Something differs, and each difference is named. | `mismatch` |
| 2 | Nothing checked differs, but the check is incomplete, for example because an ensemble cannot be re-run here. | `error` |

A bundle that the reader refuses or cannot read, such as a damaged ZIP, gives one `reconciliation bundle` row with the reader's reason; the headless check exits 2 for it.

```
python -m aerostudio.grader grade examples/assignment-reconciliation.json roster.csv submissions report.csv
```

```
ada: pass (15 pass; 1 files)
bo: mismatch (13 pass, 2 mismatch; 1 files)
cy: missing (1 missing; 0 files)
```

A bundle of three conditions with one measured outcome gives 15 rows: the headless check, three rows for each condition and five statistics. An excerpt:

```
student_id,file,check,expected,found,unit,tolerance,status
ada,ada-reconciliation.zip,headless check,exit 0,"exit 0: every record verifies, every number matches its recomputation and every ensemble reproduces",,,pass
ada,ada-reconciliation.zip,C1 re-run,reproduced,reproduced,,,pass
ada,ada-reconciliation.zip,C1 parameter components.battery-01.capacity_wh,175.0,175.0,Wh,0.0,pass
ada,ada-reconciliation.zip,peak_temp_c bias,0.8108292863022513,0.8108292863022513,°C,exact,pass
ada,ada-reconciliation.zip,peak_temp_c withheld_rmse,1.5411035007422447,1.5411035007422447,°C,exact,pass
bo,bo-reconciliation.zip,headless check,exit 0,"exit 1: something differs. results › outcomes › peak_temp_c › bias: bundle 0.0, recomputed 0.8657242461664746.",,,mismatch
bo,bo-reconciliation.zip,peak_temp_c bias,0.8657242461664746,0.0,°C,exact,mismatch
cy,,reconciliation bundle,cy*.zip,no file,,,missing
```

A classmate's bundle passes its headless check but fails the `parameter` rows of every condition. A bundle with a record whose ensemble does not reproduce it fails that condition's `re-run` row and the headless check. The row says what moved. For a record whose median peak bay temperature was raised by 0.01 °C before it was hashed, the row reads `not reproduced: largest difference 0.01 °C in the peak bay temperature median. Studio, Python, NumPy and OS match the recording.` When any of these differs from the recording, the last sentence names what changed instead, such as the NumPy version.

## 7. Aerodynamics experiments

Open [assignment-aero.json](../examples/assignment-aero.json) in **Instructor** or choose **Aerodynamics experiment (.aero)** under **Deliverables**. Use **Save as…** for your copy. The example asks for `["aero"]` and uses empty `parameters` and `tolerances`. Keep the base aircraft and seed in the assignment. After **Import roster…**, you can go straight to **Grade submissions…**. Each experiment carries its own inputs. Assigning aircraft is optional here and would give every student the same base aircraft.

Ask students to freeze their prediction in **Aerodynamics**, calibrate on flight A, test on a different flight B and choose **Save experiment…**. Collect files such as `ada.aero` alongside a separate explanation of the result. Save after testing so that the file includes both flights. Keep reports outside the submissions folder.

The summary counts checks. Select a student to inspect each row.

| Check | What the instructor can verify |
| --- | --- |
| experiment file | Studio can read the file and verify its checksum. A checksum mismatch is reported even when further checks are possible. |
| saved results | Studio recomputes the rest of what the experiment saves, as it does when it opens the file: the wing study, the endurance chain and speed sweep, the optimisation, the flight power check, the design sweep if it was run, and any endurance band or design search. *Found* lists what was recomputed, or names the part that Studio cannot reproduce and gives its reason. An edited result or input is a mismatch even after the checksum has been recomputed. |
| frozen prediction | The ID agrees with the frozen aircraft, settings and prediction. |
| calibration | The experiment supplies flight A for calibration, and Studio can read it. Studio's other reasons to refuse flight A, such as fewer than two distinct airspeeds, appear in the support and scores rows. |
| independent flight | B is present and is not A again: it has another source, it is not part of the same recording, and its measured battery power is not A's. Studio's other reasons to refuse flight B, such as a bundled flight B for a prediction of your own aircraft, appear in the support and scores rows. Renaming a file or saving it again does not create an independent flight. The check also recognises [exact excerpts and reordered rows](flight-power.md#test-a-prediction-on-a-second-flight). Rounded excerpts, resampling or partial overlaps still need a manual check. |
| support | The saved selection of scored and rejected points agrees with the recomputed selection. |
| scores | Studio recomputes the level-power curve and results, including the errors before and after calibration. It compares numbers with the replay tolerance of 10⁻⁹ absolute or relative. A difference is named by its place, such as `B fit from A › rmse_w`. A field that only one side has shows `absent` on the other, and a long text is shown from shortly before its first difference. A refusal saved with wording that Studio has since corrected matches, as it does when Studio opens the file. |

A `pass` means the check agrees. A `missing` row identifies an absent submission or stage, such as a frozen prediction with no second flight. A `mismatch` reports a difference or refusal, such as a changed score or a repeated flight. An `error` means the check could not run, for example because the file was damaged, the flight-check version differs or Studio's bundled measurements cannot be read. A file that cannot be read can have only the file row. Review the reason before assigning marks.

There are no per-student values in an experiment. If the assignment also asks for a study, prediction or reconciliation, include parameters for those deliverables. Their tolerances do not change the experiment checks. Students can recompute a checksum. The grader cannot establish when a prediction was made, who made it, or whether the choice of measurements and interpretation are sound. Review those claims separately.

## What the grader does not check

- **The study's cases.** A study sets each case's ambient temperature and fault time from its recipe, and Studio proposes the aircraft's ambient temperature ±10 °C and onsets at 0, ⅓ and ⅔ of the flight. The `parameter` checks read the bundle's `aircraft.json`. Tell students which cases to run, and read the case values in rows such as `C01 ambient_c`.
- **Measurements.** Values attached to a prediction record were entered by the student. The hash chain shows that they have not changed since they were attached, not that they are right.
- **The rest of the aircraft.** Only the parameters are compared with the assignment. A re-run shows that the numbers follow from the submitted aircraft.
- **Who made a file.** A student can submit a classmate's work made with their own values.
- **Whether a reconciliation bundle is the one handed in.** A bundle has no signature, so anyone can edit it and recompute its hashes. Exit 0 shows that it is internally consistent and that its ensembles reproduce. To tie it to a hand-in, compare the report and prediction SHA-256s that `python -m aerostudio.reconciliation` prints with those handed in.
