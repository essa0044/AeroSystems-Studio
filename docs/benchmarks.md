# Compare Studio with established tools

Studio, LibreOffice Calc, GNU Octave, MATLAB and [AeroSandbox](#aircraft-calculator-check) repeated two registered measurement checks. On the common cases all five tools supported the same points and gave the same bias and RMSE to the digits shown. A third check compares Studio and AeroSandbox on measured propeller speeds. [eCalc and human task times](#unavailable-comparisons) remain open.

## Results

### Cyclone right drive

From TU Delft's tunnel map of the Cyclone's right drive, predict its electrical input on each second of a separate flight, `test.mat`, from airspeed and rpm alone ([method](cyclone.md)).

| Tool | Version | Supported | Rejected | Bias | RMSE | Largest difference from Studio |
| --- | --- | ---: | --- | ---: | ---: | ---: |
| Studio | 0.4.0 | 70 of 87 | 17 for airspeed | −0.18545 W | 1.84599 W | — |
| Spreadsheet: LibreOffice Calc | 24.2.7.2 | 70 of 87 | 17 for airspeed | −0.18545 W | 1.84599 W | 5.7e−14 W |
| MATLAB language: GNU Octave | 8.4.0 | 70 of 87 | 17 for airspeed | −0.18545 W | 1.84599 W | 1.3e−13 W |
| MATLAB | R2025b Update 7 | 70 of 87 | 17 for airspeed | −0.18545 W | 1.84599 W | 1.4e−14 W |

Bias and RMSE are over the seconds that every tool supports. In this flight they are the same 70 seconds for each tool, and each rejects the other 17 because their airspeed is outside the tunnel's 9.93 to 18.02 m/s.

The MATLAB-language script also predicts every second with `interp1`'s `'extrap'` option and none of the support rules. This probe is not part of the protocol. It shows what the airspeed rule removes on this flight.

| Seconds, all predicted with interp1's 'extrap' | Count | Bias | RMSE | Largest error |
| --- | ---: | ---: | ---: | ---: |
| Supported by every tool | 70 | −0.19 W | 1.85 W | 6.90 W |
| Rejected, airspeed below 9.93 m/s | 7 | +35.11 W | 39.57 W | 50.24 W |
| Rejected, airspeed above 18.02 m/s | 10 | +0.99 W | 2.48 W | 4.08 W |
| Every second | 87 | +2.79 W | 11.38 W | 50.24 W |

### Skywalker X8 voltage response

Fit an apparent resistance on 13 training manoeuvres of NTNU's X8 campaign. On each of the 4 withheld clips, predict voltage from measured current after the first second, which is the reference, and compare with holding that second's voltage ([method](measurement-checks.md#skywalker-x8-voltage-response)).

| Tool | Version | Fitted resistance | Scored | Not scored | Bias | RMSE | Largest difference from Studio |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: |
| Studio | 0.4.0 | 31.4530 mΩ | 1,469 of 1,629 | 160 in the first second | +4.2559 mV | 31.1752 mV | — |
| Spreadsheet: LibreOffice Calc | 24.2.7.2 | 31.4530 mΩ | 1,469 of 1,629 | 160 in the first second | +4.2559 mV | 31.1752 mV | 5.2e−11 mV |
| MATLAB language: GNU Octave | 8.4.0 | 31.4530 mΩ | 1,469 of 1,629 | 160 in the first second | +4.2559 mV | 31.1752 mV | 1.1e−11 mV |
| MATLAB | R2025b Update 7 | 31.4530 mΩ | 1,469 of 1,629 | 160 in the first second | +4.2559 mV | 31.1752 mV | 7.1e−12 mV |

Studio scores each clip on its own. The bias and RMSE above pool the 1,469 samples that every tool scores.

| Withheld manoeuvre | Scored | Studio RMSE | Constant voltage RMSE | Largest difference between tools |
| --- | ---: | ---: | ---: | ---: |
| lateral 121, run 4 | 341 | 33.68 mV | 81.35 mV | 1.7e−12 mV |
| lateral doublet, run 4 | 330 | 26.50 mV | 80.27 mV | 1.3e−12 mV |
| longitudinal 3211, run 5 | 376 | 28.22 mV | 110.73 mV | 4.9e−12 mV |
| longitudinal doublet, run 4 | 422 | 34.76 mV | 139.18 mV | 7.6e−13 mV |

In every tool, the fitted resistance gives a lower RMSE than the constant voltage on all four clips.

### Aircraft calculator check

[AeroSandbox 4.2.10](https://pypi.org/project/AeroSandbox/4.2.10/) ran in a separate Python environment. The [calculation script](../tools/aerosandbox_cases.py) imports no Studio code. The [record](../benchmarks/results/aerosandbox.json) keeps every prediction or exclusion, the external script and input hashes, versions, attribution and timings. Studio 0.5.0 checked the same inputs. A positive bias means the calculation overestimates the measurement.

| Case and tool | Scored | Excluded | Bias | RMSE | Largest difference from Studio |
| --- | ---: | --- | ---: | ---: | ---: |
| Cyclone drive, AeroSandbox | 70 of 87 | 17 outside the airspeed range | −0.18545 W | 1.84599 W | 1.5e−14 W or less |
| X8 voltage, AeroSandbox | 1,469 of 1,629 | 160 reference samples | +4.2559 mV | 31.1752 mV | 3.6e−12 mV or less |
| X8 propulsion, Studio | 65 of 65 | None | +16.05042 W | 16.65960 W | — |
| X8 propulsion, AeroSandbox | 65 of 65 | None | +16.05029 W | 16.65947 W | 0.000157 W or less |

**Two repeated calculations.** On Cyclone the script uses AeroSandbox linear interpolators for the measured rpm and airspeed strips. On the 2023 X8 clips its [least-squares fit](https://aerosandbox.readthedocs.io/en/master/autoapi/aerosandbox/modeling/fitting/index.html) estimates a resistance of 31.4530 mΩ from the demeaned training data. The held-out voltage reference uses only the first 40 readings per clip. These cases check implementations of the same calculations. The runs on Windows and on Linux gave identical numbers.

**One aircraft propulsion calculation.** The 2024 [NTNU X8 campaign](https://doi.org/10.18710/NNHVBP) supplies a different experiment. The comparison shares Studio's 65 steady 10-second windows, selected before either prediction. Each tool uses the measured airspeed, altitude, battery voltage and shaft rpm. Neither receives measured power as a model input. The [source and changes to the measurements](third-party-notices.md#measured-flights) include the 0.3556 m propeller's measured curve. Speed spans 17.51 to 19.00 m/s at one nominal cruise condition.

AeroSandbox uses its ISA atmosphere. For each window the script interpolates the power coefficient within the tested advance ratios, computes shaft torque and calls the [electric motor calculator](https://aerosandbox.readthedocs.io/en/master/autoapi/aerosandbox/library/propulsion_electric/index.html) with the shaft rpm and torque. The motor has 608 rpm/V, 0.017 Ω resistance and [2.0 A no-load current](flight-power.md#skywalker-x8). Both calculations assume 95% controller efficiency and no auxiliary power. Both check the required motor voltage against the pack voltage. The comparison scores each window separately. The [flight guide](flight-power.md#skywalker-x8) scores a single averaged condition, so its bias differs.

**What explains the gap?** With the same air density in both calculations the maximum difference falls below 1e−9 W. Using AeroSandbox's own density and changing only no-load current from 2.0 A to 1.5 or 2.5 A changes mean power by −4.61 or +4.62 W. Both original models miss measured power by much more than they differ from each other. The tiny numerical advantage for AeroSandbox does not establish a practical accuracy advantage. These windows cannot distinguish a motor error from propeller or controller error and do not replace [two matched flights](matched-flight-validation.md).

#### Reproduce the aircraft calculator check

In the Studio environment run `python -m tools.aerosandbox_benchmark` to verify the registered files and rescore the saved output. For fresh predictions run these commands from the checkout in PowerShell. AeroSandbox stays outside Studio's package and dependencies.

```powershell
python -m venv ../asb-check
../asb-check/Scripts/python.exe -m pip install aerosandbox==4.2.10
python -m tools.aerosandbox_benchmark --python ../asb-check/Scripts/python.exe
```

On Linux substitute `../asb-check/bin/python` for the executable. Only use `--record` when deliberately replacing the comparison. The script starts three new processes and requires identical outputs. On Linux x86_64 the median external process took 1.095 s for all three cases and sensitivity checks combined. It includes startup and excludes Studio's window selection. The measurements below used a different machine and workload. Human task time still needs a supervised trial.

### Repeat the MATLAB check

The [MATLAB run on Ubuntu x64](https://github.com/essa0044/AeroSystems-Studio/actions/runs/50628015854) used R2025b Update 7 at commit `712f185`. The two scripts also ran under GNU Octave. The [MATLAB record](../benchmarks/results/matlab/comparison.json) identifies the scripts, the registered inputs, the raw point and summary files, their SHA-256 digests and the comparison tolerances.

From a source checkout, run `python -m tools.matlab_benchmark_compare benchmarks/results/matlab` to check the saved MATLAB outputs against the current Studio model. This needs the Python environment only. The comparison checks the keys and rejection reasons for all 1,716 rows. For supported points it allows an absolute prediction difference of 1e−8 W for Cyclone and 1e−9 V for X8. The Cyclone extrapolation column is a separate probe and does not enter the scores. The measured errors in the tables are much larger than the differences between tools.

To generate fresh predictions, start **MATLAB benchmark (8.6)** manually in GitHub Actions. Its artifact contains the four CSVs and a JSON comparison. This run measured numerical agreement only. MATLAB has no entry in the machine-time comparison below.

### Where a comparator wins or differs

- **The two repeated calculations agree.** In both cases each tool supports the same points as Studio and rejects the others for the same reasons. Its predictions differ from Studio's by at most 1.3e−13 W and 5.2e−14 V, more than ten orders of magnitude below the RMSE. With the same method and inputs, none can win on accuracy.
- **GNU Octave was quicker on the X8 case,** at 0.09 s against Studio's 0.19 s, start-up included. On the Cyclone case Studio was quickest, at 0.17 s against 0.26 s for LibreOffice and 0.36 s for Octave. Every program finished within a second. This is [machine time](#machine-time), not the time a person takes.
- **Octave reads some numbers differently.** Its `textscan` read 136 of the Cyclone tables' 400 numbers, and 9,555 of the X8 table's 20,481, as a double other than the nearest one, by up to 3 units in the last place. Python's `float()`, which Studio uses, returns the nearest. With a different order of arithmetic, this is enough for the differences above. For the same reason the X8 script checks its time axis to 1e-9 s, where Studio checks it exactly.
- **LibreOffice writes at most 15 significant digits** to CSV. Its largest differences from Studio, 5.7e−14 W and 5.2e−14 V, are about half a unit in the 15th digit, the size of that rounding.
- **A spreadsheet can show a stale result.** LibreOffice 24.2.7.2, converting without a window, read back a formula's stored text result instead of calculating it. It recalculated a stored number. The [workbooks therefore store no results](#how-the-recalculation-is-shown).
- **Without the airspeed rule,** the 10 seconds above the tunnel's highest speed, 18.03 to 19.43 m/s, are predicted with a 2.48 W RMSE, near the 1.85 W of the supported seconds. The 7 seconds below its lowest, down to −1.24 m/s, have a 39.57 W RMSE. On this flight the rule removes large errors at low speed, and also 10 seconds that extrapolation predicted nearly as well.

### Machine time

Each program ran three times as a separate process on one Linux computer with 4 processors and Python 3.12.3. The table gives the median, from start to written output, including start-up. Studio's time is that of `python -m tools.benchmarks studio --case CASE`. LibreOffice's includes a new user profile and the CSV export of every sheet. Machine time varies between runs and computers.

| Case | Studio | LibreOffice Calc | GNU Octave |
| --- | ---: | ---: | ---: |
| cyclone-drive | 0.17 s | 0.26 s | 0.36 s |
| x8-voltage | 0.19 s | 0.71 s | 0.09 s |

## Unavailable comparisons

**Current evidence.** The 0.4.1 follow-up reached the [eCalc propCalc guide](https://www.ecalc.ch/calcinclude/help/propcalchelp.htm). It describes component inputs and thrust at a chosen flight speed. The comparison needs the Cyclone right controller’s electrical input power at the measured rpm. We have no equivalent eCalc result to score.

**Original benchmark record.** The rows below reproduce the entries in `benchmarks/results/runs.json` verbatim. Its connectivity note applies to the original test environment.

| Comparison | Why it is unavailable | What it needs |
| --- | --- | --- |
| eCalc | eCalc is closed and web-only, and its host cannot be reached from this environment, so it was not tried. | An eCalc account on a computer that can reach it, the Cyclone's motor, propeller and controller in its database, and a record of every input typed and every output read, on the seconds that Studio supports. |
| Task time | It needs the supervised trials of roadmap 8.7. Machine time, reported separately, is not task time. | Time each participant from receiving a case's registered CSV and task sheet to a written supported count, bias and RMSE: in Studio, in a spreadsheet built from the CSV, and in a MATLAB-language script written or adapted for it, without installation. Record each participant's experience, interventions and errors. |

Task time will come from the [supervised trials](roadmap.md#phase-8--commercial-validation) of 8.7. Each participant gets one case's registered CSV and a task sheet. The clock stops when they write down the supported count, bias and RMSE, or give up. Each participant uses Studio, a spreadsheet built from the CSV and a MATLAB-language script that they write or adapt. Installation is not timed. The record keeps each participant's experience, interventions and errors, without names.

## Protocol

1. **Inputs.** Each tool reads the registered CSVs that Studio reads, checked against the [dataset registry](datasets.md)'s SHA-256 before every run.

| Case | Dataset | File | SHA-256 |
| --- | --- | --- | --- |
| cyclone-drive | `cyclone-drive` | `aerostudio/data/measured_flights/cyclone_tunnel.csv` | `edd6b1e3df6c825c5beabacb7aacd44b423b3cb71cdbdcb52eb6a6e8c90382d5` |
| cyclone-drive | `cyclone-drive` | `aerostudio/data/measured_flights/cyclone_flight.csv` | `8c09dc73e710fbcb44f52365177d9381cb0b471d22a510d862687a1db7ea67d3` |
| x8-voltage | `x8-2023-voltage` | `aerostudio/data/measured_flights/x8-2023-voltage.csv` | `404bc4473dd2787f3e16695d1ba8ae7a4a51ed9b5c22093edc5df73d533584d1` |

- **cyclone-drive:** E. Ntouros, P. Kelley and E. Smeur (2025), Airspeed estimation for UAVs using only propeller feedback. TU Delft. Studio averaged wt.mat, test.mat and training.mat, corrected the probe offset and interpolated input power. CC BY 4.0, adapted measurements with attribution: <https://creativecommons.org/licenses/by/4.0/>. [Notice](third-party-notices.md#cyclone-drive).
- **x8-voltage:** B. Løw-Hansen and R. Hann, System identification campaign - Skywalker X8 UAV, DataverseNO, 2024. Electrical channels only. CC0 1.0, selected columns: <https://creativecommons.org/publicdomain/zero/1.0/>. [Notice](third-party-notices.md#measurement-checks).

2. **Studio.** `python -m aerostudio.cyclone` and `python -m aerostudio.measurement_checks` print Studio's own results. The tool takes Studio's predictions from `cyclone.check()` and, for the X8, rebuilds them as V₀ − R (I − I₀) in the order of `measurement_checks.voltage_errors()`. Each clip's RMSE must then match Studio's own to one part in 10¹².
3. **Spreadsheet.** `python -m tools.benchmarks workbook` writes the [Cyclone workbook](../benchmarks/cyclone-drive.fods) in flat ODF. It holds the registered values unchanged, Studio's method and support rules as formulas, and the counts, bias and RMSE. Its About sheet names the dataset, hashes, source and terms. LibreOffice Calc converts it to CSV without a window, with a new user profile, and the tool reads every sheet back.
4. **MATLAB language.** [cyclone_drive.m](../benchmarks/cyclone_drive.m) and [x8_voltage.m](../benchmarks/x8_voltage.m) use only core MATLAB functions. Before a run, a static check refuses Octave's own syntax and any call that is not one of 29 core MATLAB functions, a function of the script or one of its variables. Octave then parses the script with its language-extension warning as an error, before running it. In a test, that parser refused Octave's `!`, `!=`, `++` and `+=`, but accepted `endif`, `#` comments, double-quoted strings and `printf`, so the static check is also needed. The separate MATLAB run above checks agreement with MATLAB itself. Octave's `textscan` read some numbers of the registered tables as a double other than the nearest one:

| Case | Numbers read | Read as a double other than the nearest | Largest difference |
| --- | ---: | ---: | ---: |
| cyclone-drive | 400 | 136 | 2 units in the last place |
| x8-voltage | 20,481 | 9,555 | 3 units in the last place |

5. **Scores.** An error is predicted minus measured. Bias is the mean error and RMSE its root mean square, over the points that every tool supports. A tool's largest difference from Studio is over the points where both predict. A point supported by one and rejected by the other, or rejected for another reason, is counted separately. Each tool's own bias and RMSE must equal those of the predictions it saved to one part in 10¹¹.
6. **Records.** [runs.json](../benchmarks/results/runs.json) keeps each tool's version and its `--version` output, the commands, the inputs with their hashes and attribution, the workbook's and scripts' hashes, each tool's own summary and the checks below. One CSV per case and tool keeps a row for each point: its key, the prediction (empty for none) and the reason. The Cyclone script's file adds the probe's `extrapolated` column.

### How the recalculation is shown

The results must come from LibreOffice's calculation, not from values stored in the file.

1. No formula cell stores a result, so nothing can be shown without calculating. The tool refuses a workbook that stores one before LibreOffice runs.
2. The About sheet's `INFO("release")` formula returns the build that calculated it. It must match `soffice --version`.
3. A copy with every measured value doubled must double every prediction.
4. Three runs must give identical outputs.

| Case | Formula cells | Results stored in them | Build that calculated | Doubled measurements: largest relative deviation from double the predictions |
| --- | ---: | ---: | --- | ---: |
| cyclone-drive | 806 | 0 | 420(Build:2) | 3.9e−15 |
| x8-voltage | 41,156 | 0 | 420(Build:2) | 3.3e−15 |

The first rule is needed. In the run's own check, LibreOffice read back a stale stored text result:

| Formula, with A1 = 2 | Stored result | Calculated result | Read back |
| --- | --- | --- | --- |
| `=A1+1` | 99 | 3 | 3 |
| `=IF(A1=2; "new"; "other")` | stale | new | stale |

## Reproduce

From the checkout, in the Studio environment:

```bash
python -m tools.benchmarks run            # needs soffice and octave-cli on PATH; compares, saves nothing
python -m tools.benchmarks run --record   # saves the outputs and runs.json in benchmarks/results/
python -m tools.benchmarks tables         # this guide's tables, from the records and Studio as it is now
python -m tools.benchmarks workbook --out FOLDER   # both workbooks, to open in LibreOffice Calc
python -m unittest tests.test_benchmarks -v
```

`tests/test_benchmarks.py` needs neither comparator. It checks Studio's side, the scoring, the workbooks and scripts against their recorded hashes, and the recorded outputs against each other, Studio and these tables. Where LibreOffice 24.2.7.2 or GNU Octave 8.4.0 is installed, it runs them again and compares their outputs with the records. If Studio's results change, run `tables` again. If they change by more than rounding, record a new run, and check the figures in [Where a comparator wins or differs](#where-a-comparator-wins-or-differs) against the new tables.

## Decisions

The owner was away. These choices were made for this slice and can be revisited.

1. Both planned cases are included.
2. The X8 workbook is not committed. It is 7.7 MB of flat XML, five times the largest file in the repository. `workbook --out` writes it again byte for byte, and a test checks it against the SHA-256 in `runs.json`.
3. Every tool implements Studio's method and support rules. The comparison tests the implementations and their arithmetic on common supported conditions. It does not test whether the method is right.
4. The Cyclone case uses `test.mat`. The additional `training.mat` recording, 37 of 110 seconds, is not compared yet.
5. The scripts read with `textscan`, the usual MATLAB reader for a CSV, although Octave's does not always return the nearest double.
6. Machine time is the median of three runs, each a separate process including start-up.
7. The extrapolation probe runs in Octave only and stays outside the protocol.

## Limits

The agreement shows that three implementations of one method agree. The errors against measurement, and their limits, are those of the [Cyclone check](cyclone.md) and the [measurement checks](measurement-checks.md). GNU Octave is not MATLAB, whose `interp1`, `textscan` and `mean` can differ in the last digits. The machine times come from one computer. No person was timed.

© 2025 E. Ntouros, P. Kelley and E. Smeur, TU Delft, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/): the Cyclone measurements, which Studio selected, averaged and compared ([notice](third-party-notices.md#cyclone-drive)). B. Løw-Hansen and R. Hann, NTNU, [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/): the X8 measurements, of which Studio kept the electrical channels ([notice](third-party-notices.md#measurement-checks)).
