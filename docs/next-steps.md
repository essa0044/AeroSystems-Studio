# Next steps

Last updated 14 December 2026. This page is the hand-off for everyone working on Studio: where the work is, how to pick up a task, and what to do next, in order. The [roadmap](roadmap.md) holds the full plan and the log of review findings. The [changelog](../CHANGELOG.md) lists every change made so far.

## Where the work is

| Branch | State |
| --- | --- |
| `main` | **Shared working branch** for everyone since 13 December 2026, when it was fast-forwarded to e75715c. It holds the work of every branch below except the superseded one. Claim a task on the [board](knowledge-base/BOARD.md) before you start. |
| `claude/roadmap-phase-1` | The earlier shared branch, contained in `main`. No new work goes here. |
| `claude/phase1-stabilisation` | Pull request #4, closed on 13 December 2026 because all of its commits are on `main`. No new work goes here. |
| `codex/engineering-workbench` | Contained in `main`. Its tip, 4711275, is the proposed v0.3.0 tag. |
| `codex/flight-exploration` | Contained in `main`. |
| `claude/wip-flight-turn` | Superseded. Its work, checked and corrected, landed in f24d012 and 30d355f. Do not build on it. |

## How to pick up a task

1. Take one task from the list below and claim it on the [board](knowledge-base/BOARD.md), so that two sessions do not take the same one.
2. Bring your local copy of the shared branch up to date before editing.
   ```bash
   git switch main
   git pull --ff-only origin main
   ```
3. Follow [AGENTS.md](../AGENTS.md): physical quantities carry units, parameter changes cite a source, result changes get regression tests, a change to `simulate()` results increases `SOLVER_VERSION`, and a change to `run_uncertainty()` results for the same inputs and seed increases `ENSEMBLE_VERSION`.
4. Write the test first and check that it fails without your change. Then run the whole suite from the repository root:
   ```bash
   python tests/run_desktop_suite.py
   ```
   For a UI change, also open the workspace and use the control you changed.
5. In the same commit, update the changelog, and change the finding's status in the roadmap's review log and in its entry in the [code review](review-2026-12.md).
6. Push tested commits directly with `git push origin main` so every session sees the latest work. If the remote has advanced, fetch, integrate your teammate’s commits, and rerun the tests before pushing.

## Next tasks, in order

Done since this page was first written: the wing study's speed margin (ENG-AERO-4, db6f3f0); disabled states, spin-box arrows, outline contrast and a complete palette (SHELL-03, SHELL-04, SHELL-06, c4a2677); button focus rings and accessible names for every input (SHELL-05, 90002e7); yield, safety-factor and lateral-torsional buckling checks with sourced strengths in the structures lab (ENG-STR-1, 66dc88b); quitting Studio soon after a trainer flight no longer crashes it (SHELL-23); separate Windows and Ubuntu CI results with a working crash backtrace (SHELL-24); bench traces saved as Excel Unicode Text with decimal commas (SC-10); feeder exports with a unit on every quantity and the true collapse limit (SC-11, SC-12); battery rate fits sorted by current (SC-13); regression pins for the loading bench, battery lab and worksheet figures (SC-14); NASA dataset credit in Measured Battery Lab exports (ENG-LIC-2); Excel Unicode Text and semicolon CSVs in the Measured Battery Lab (SC-16); semicolon traces that mix decimal marks are rejected (SC-17); round ticks, axis titles with units and shared chart colours in six of the eight charts (part of SHELL-09); tests of the real unsaved-changes and file-error dialogs, a start-up check, a ruff lint job and a 93% line-coverage floor in CI, now 94% (SHELL-11); the wing study accepts aspect ratios of exactly 4 and 25, keeps the polar in view outside the measured data, names every airfoil data fault and records atmosphere, runs, version and data hash in its CSV (ENG-AERO-5 to ENG-AERO-8; the dataset registry waits for a second dataset's terms).

The shared branch includes the survey scenario version check (FS-6) and the desktop shell work through commit `f3f339f`. Exercise them by saving and reopening a Survey flight scenario and pressing F1 in each workspace. The Help menu includes the third-party notices.

### Private Windows build review (1.7)

On a clean Windows x64 machine, follow the download guide for a successful **Package Studio for Windows** run. Open the extracted executable and use the offline guides, try a trainer comparison and export the measured battery exercise. Record the ZIP's version and commit alongside the checks. The workflow smoke test exercises the extracted build on a Windows runner before upload. [Windows download guide](windows-download.md) · [First experiments](first-experiments.md)

## Recently completed

**The grader says why a condition does not reproduce (3.5 with 3.3).** In a reconciliation bundle's report, the `re-run` row of a condition whose ensemble does not reproduce its record now reads `not reproduced:` and the reason, such as the largest difference with its outcome and percentile in the **Predictions** workspace's words, instead of only `not reproduced`. The grader takes each condition's parsed record and re-run from the headless check, so it parses each record once. [Grader guide](grader.md#6-reconciliation-bundles)

**Guides from an installed wheel (SHELL-08) and the Open project prompt.** `aerostudio/resources.py` finds the guides, examples and licence by repository path, such as `docs/dc-feeder.md`, in a source checkout, the Windows build and an installed wheel. The wheel now carries `docs/*.md` and `examples/` as package data, and Studio reads the licence from the wheel's `.dist-info/licenses` folder, which already held it. The guide viewer ignores any link that leaves the repository and opens no file outside Studio's own; a file that the copy leaves out, such as the test data in a wheel, shows a not-installed message, and Back returns to the page with the link. The CI job **wheel** installs the wheel in a fresh virtual environment and opens all 17 guides and their 83 local links from outside the checkout. **Open project** now asks about unsaved changes before it reads the chosen file, so a project saved over that file at the prompt opens as saved. The coverage floor is 94%. `aerostudio/datasets.py` still finds its files beside the package, so `python -m aerostudio.datasets` does not yet run from a wheel; that change waits for the 3.4 row. [Changelog](../CHANGELOG.md)

**Endurance chain review fixes (E-1 to E-3).** The propeller scaled to a thrust-stand fit now takes its pitch from the measured static CT0/CP0, J0 0.679 for the synthetic sweep, so its peak efficiency stays the generic 0.742. Any propeller point more efficient than momentum theory allows is refused as not physical. A fit sets the controller efficiency to 1, since its Rm and I0 already hold the controller's losses, and invalid wing inputs are errors that name the input, not speeds outside the data. The fitted example lasts 71.6 min at 15 m/s, against 100.4 min before; its best endurance is 110.2 min and its best range 76.0 km, both at 11.5 m/s, against 139.8 min and 96.8 km. The default case is unchanged. [Guide](endurance.md#thrust-stand-fit)

**Flight-log comparison by flight sequence (review M-1).** The survey mission's log comparison splits a log into straight runs at its turns. It gives each run to the line flown its way that is nearest the run's median, so a run-in that starts 157 m off its line after a turn in wind stays on that line. The simulated columns use the same window, from run-in start to run-out end. A perfect log of the simulated flight now reproduces every line's maximum, RMS, mean and time, at 000° and at 030°; before, line 2 read 157.02 m simulated against 75.45 m logged. The CSV counts the fixes left out per line. [Guide](survey-missions.md#compare-with-a-flight-log)

**Importer robustness.** `tests/test_fuzz_readers.py` feeds every file reader, 16 in all, seeded mutations of real samples; each call must return or give the reader's plain refusal within 2 s and in bounded memory. A run of 5,000 iterations per reader found, and this work fixed, reads that reserved a whole size limit, DataFlash columns of the wrong type and a log start before year 1, GPX trees of 60 to 150 times the file's size, CSV and polar patterns that backtracked for seconds, overflowing polar and propeller numbers, unreadable or oversized study-bundle members, and bundle settings that raised Python errors. `AEROSTUDIO_FUZZ_ITERATIONS=N` runs it longer. [Changelog](../CHANGELOG.md)

**Reconciliation workspace (3.3)** completes the reconciliation report. Add verified prediction records with measurements, one per test condition; read each outcome's bias, RMSE and held-out RMSE, each with its n; plot predicted medians against measured values; write an explanation and a planned improvement for each Design/Build/Fly rubric row; and export a bundle, an HTML page and a PDF that show the same report SHA-256. Closing Studio asks before discarding report text that no bundle holds. In the guide's outage example, three conditions with illustrative values typed by the student give a peak bay temperature bias of +3.98 °C, an RMSE of 4.03 °C and a held-out RMSE of 0.935 °C (7055472). [Reconciliation report](reconciliation-report.md)

**Thrust-stand fit (4.1 with 3.2).** **Fit to thrust-stand file…** fits Kv, Rm and I0 and the propeller's static CT0 and CP0 to a thrust-stand CSV and labels the motor steps measured, with the file's SHA-256; the generic propeller is scaled to the static point and stays assumed. The synthetic sweep gives Kv 763.2 rpm/V, Rm 0.0867 Ω and I0 0.612 A against its true 760, 0.085 and 0.70. [Guide](endurance.md#thrust-stand-fit)

**Imported polar as section data (4.1 with 4.3).** While an XFOIL or XFLR5 polar is imported, **Section data** in the Aerodynamics workspace lets the wing study and the endurance chain use it instead of the tunnel data, within 10 % of its Reynolds number and inside its angles. The chain labels the profile drag model, and both exports record the section data. With the synthetic XFOIL sample the default case lasts 83.5 min at 15 m/s against 79.7 min with the tunnel data, and the sweep is limited to 13.5–16.0 m/s. [Guide](aerodynamics-data.md#imported-polar-as-the-section-data)

**Grader checks reconciliation bundles (3.5 with 3.3).** An assignment can ask each student for a reconciliation bundle. `python -m aerostudio.grader grade` recognises one by its content and reports the headless check's exit status and meaning, each condition's re-run and assigned parameters, and the bundle's statistics, compared exactly with their recomputation; a bundle that cannot be read or is refused is one error row with the reason. `examples/assignment-reconciliation.json` and section 6 of the [grader guide](grader.md#6-reconciliation-bundles) are the worked example.

**Dataset registry (3.4, part 1)** records every bundled dataset in `aerostudio/data/registry.json`: its files with their SHA-256, source, terms, quantities with units, workspaces, the range it supports and its error on a withheld condition, which `python -m aerostudio.datasets` recomputes with the code the entry names. The tests require every file under `aerostudio/data/` and `tests/data/` to be registered and the UIUC files to match byte for byte. The second UIUC airfoil, battery runs at several loads, a controlled bench recording, a cantilever series and public flight logs still wait on the owner, and twelve workspaces have no measured comparison yet. [Dataset guide](datasets.md)

**Charge and energy units, `pyproject.toml` and polar source pins** (small batch). `measured_data` has A·h and W·h units and the CSV spellings, and the flight-log readers give consumed charge and energy as estimated signals. `pyproject.toml` (roadmap 1.7) makes Studio pip-installable, checked by `tests/test_packaging.py`. The XFOIL 6.97, XFOIL 6.99 and XFLR5 6.10.04 layouts are pinned to repositories and commits in `polar_import.py` and `docs/polar-imports.md`.

**Polar importers (4.3, part 2)** read XFOIL polar save files and XFLR5 polar text exports, keep the tool version and alpha validity range, and overlay the computed polar on the measured E387 chart with computed-minus-measured CL and CD differences and warnings for an out-of-range Re, no overlap or a non-E387 airfoil. The wing study and endurance chain still use the tunnel data; flow5 and NeuralFoil are not read. [Polar imports guide](polar-imports.md)

**Flight logs (3.2, part 2)** read PX4 ULog and ArduPilot DataFlash logs of up to 200 MB with Studio's own `struct` parsers. A curated table per format labels GPS, battery, attitude, airspeed, outputs and setpoints measured, estimated or commanded and lists every other topic, and a malformed log is refused with its byte offset and message type. The tests pin PX4's public `sample_px4_events.ulg` (BSD-3-Clause) against pyulog and write their own DataFlash logs. TecQuipment VDAS and Quanser readers still wait for vendor sample files. [Measured data guide](measured-data.md#flight-logs)

**Reconciliation core and headless check (3.3)** reconcile verified prediction records across test conditions. For each outcome they give bias, RMSE, the measurements inside the band and, from two scored conditions, the error with one condition withheld. `python -m aerostudio.reconciliation bundle.zip` checks an exported bundle without the desktop app and exits 0, 1 or 2. The workspace followed in 7055472 (499fb55..d2c2673).

**Electric endurance chain (4.1)** adds a card at the foot of the Aerodynamics workspace. It flies the wing study's wing through a propeller, a motor, a controller and a pack of measured NASA RW3 cells, and gives endurance and range against airspeed, the best-endurance and best-range speeds and the chain at one airspeed, each step labelled measured, model or assumed, with a CSV export. In the default case the best endurance is 110.7 min at 11.5 m/s. Measured propeller tables load in the UIUC format; the UIUC propeller database itself still needs its host allowed and its terms reviewed. [Endurance guide](endurance.md)

**Survey flight-log comparison and scenario files (4.4)** let a survey scenario keep the Survey mission inputs and compare a measured flight log with the plan. The comparison anchors the plan at an editable latitude and longitude, assigns logged positions to the nearest line and reports per-line cross-track error, time on the line, coverage, gaps and sidelap beside the simulated values, with a CSV export. The synthetic sample flies the default plan 3 m off the lines with a gap. [Survey missions](survey-missions.md)

**Design-tool importers (4.3, part 1)** read AVL stability-derivative output and VSPAERO `.stab` files into a `StabilityResult`: the tool, version, run case, reference area, chord, span and moment reference, the flight condition, CL, CLα, Cmα, the neutral point (reported, or derived as Xref − (Cmα/CLα)·cref) and the file's SHA-256. Refusals name the line, and validity warnings flag Mach, alpha, sideslip and reference values. **Import neutral point…** in Configuration converts the neutral point with a length unit and the tool origin's station and uses it for the static margin beside Studio's lattice value; **Use Studio lattice** reverts. The project saves it as the optional field `imported_neutral_point` (schema 4), and projects without it keep their bytes and fingerprints. Next: the polar importers (4.3, part 2). [Guide](design-tool-imports.md)

**Measured data with provenance (3.2, part 1)** imports unit-annotated CSV recordings and GPX tracks as datasets in canonical units. Each signal is labelled measured, estimated or commanded by fixed rules and keeps the column it came from, and the dataset records the file's name and SHA-256 and round-trips through JSON. The Measured Battery Lab accepts bench files such as `Time (s), Voltage (mV), Current (mA)` and shows each column's provenance. ArduPilot and PX4 logs and the Survey flight overlay are the next part; VDAS and Quanser wait for vendor sample files. [Measured data guide](measured-data.md)

**Static margin (4.2)** shows the synthetic airframe's static margin in Configuration as equipment moves, with a warning below 5 % MAC and an error when it is negative, and derives it in Explore model's mass and balance view. A vortex lattice of the assumed wing and horizontal tail, in which the tail sees the wing's downwash, puts the neutral point at 3.615 m, so the margin is 29.3 % MAC at the forward CG limit and 6.3 % at the aft limit. On the loading bench, moving the 69 kg test mass from 6.45 m to 7.55 m lowers the margin from 6.3 % to 2.5 % MAC and raises the warning. [Method and validation](static-margin.md)

**Survey quality (4.4)** plans lawnmower survey missions over a rectangle in the Survey flight workspace. The plan follows from the camera footprint, the sidelap and the bank-limited turn radius, with a skip pattern when lines are closer than two turn radii. The section flies the mission in the survey lab's wind fields, reports coverage, gaps, achieved sidelap, and time and energy for each leg, and exports the legs as CSV. [Survey missions guide](survey-missions.md)

**Grader and lab bundles (3.5)** give each student their own aircraft parameters from a seed and their ID, then re-run their study bundles and prediction records headlessly and write a mismatch report with per-check tolerances. `studies.repeat_study()` is the in-memory form of the study runner's checks. [Grader guide](grader.md)

**Prediction records (3.1)** let a student save an uncertainty ensemble before a test and attach measurements afterwards. The record's SHA-256 detects edits to the prediction, and each measurement is chained to it. Opening a record re-runs the ensemble and reports whether it reproduces exactly, within floating-point rounding or not at all. `ENSEMBLE_VERSION` in `aerostudio/uncertainty.py` must increase whenever ensemble results change for the same inputs and seed. [Record the outage prediction](prediction-records.md)

**CG envelope and pitch inertia (2.4)** adds a live loading check to Configuration and a component-by-component explanation in Explore model. The loading bench puts a 69 kg test mass at 6.45 m. The resulting CG is exactly at the 3.45 m aft limit with 2,235.6 kg·m² pitch inertia. [Loading bench](../examples/cg-loading-bench.json) · [Worked calculation](mass-properties.md)
**DC feeder (2.3)** adds a selectable constant-power regulated branch. It separates source and load currents, derives loop length from source and load stations, and reports copper and converter losses. For the 12 V to 5 V example with 9.52 W at the instrument, 80% efficiency and 0.10 Ω loop resistance, the rail supplies 1.904 A, the source supplies 1.00 A and the converter input is 11.90 V. [Feeder example and equations](dc-feeder.md)

**Measured Battery Lab** compares an earlier NASA RW3 discharge with separate held-out traces. The later case gives +236 s cutoff-time error and 31.8 mV voltage RMSE. The lab accepts a CSV pair and exports a one-page PDF. A teammate can open the exported JSON and recalculate the result from the samples. [Measured lab exercise](measured-battery-lab.md)

**Trainer flight** compares the Cessna 172P and Piper J-3 Cub at their respective cruise speeds with the same throttle step. The replay and CSV identify the selected model, and the chart retains the two traces for direct comparison. [Trainer flight guide](trainer-flight.md)

**Battery performance (2.2)** fits three Victron AGM models to their rated discharge currents and adds a CSPower pack with published temperature factors. The electrical worksheet, systems time history and trade studies share the battery calculation. The outstanding validation task is to compare predictions against an independently recorded discharge trace at a documented load, cutoff and pack temperature. [Battery bench and held-out checks](battery-data.md)

**Electrical load analysis (2.1)** adds equipment schedules, seven flight phases, three duration bands and individual generator or battery failures. The two-generator example serves 255 W of essential loads after any single source failure in cruise. Schema 1 aircraft open with editable defaults. [Run the hand calculation](electrical-loads.md)

**Systems uncertainty (1.2)** runs seeded ensembles from the Uncertainty workspace and ranks the input measurements for each outcome. The shipped outage guide uses 512 draws with seed 57. [Reproduce the example](uncertainty.md)

The workspace registry, project-change notification and public model functions for the equation inspector complete SHELL-10. All eight charts now share the axes in `charts.py` (SHELL-09, 3235c44). The other open findings are tracked in the [review log](roadmap.md).

## Decisions for the owner

1. **Licence (SHELL-02, ENG-LIC-1, fixed).** Studio's own code is all rights reserved under `LICENSE`. Before a paid release, a lawyer drafts the commercial licence and reviews the LGPL obligations of the Windows build.
2. **Release tag.** `main` holds all the work since 13 December 2026 (e75715c). Tag v0.3.0 at 4711275, as the roadmap proposes, and choose the next version.
3. **Clean-up.** Delete the superseded branch `claude/wip-flight-turn`.
