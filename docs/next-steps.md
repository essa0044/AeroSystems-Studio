# Next steps

Last updated 13 December 2026. This page is the hand-off for everyone working on Studio: where the work is, how to pick up a task, and what to do next, in order. The [roadmap](roadmap.md) holds the full plan and the log of review findings. The [changelog](../CHANGELOG.md) lists every change made so far.

## Where the work is

| Branch | State |
| --- | --- |
| `claude/roadmap-phase-1` | **Shared working branch.** It includes the guided experiments, Phase 2 electrical studies and the synthetic airframe’s mass properties (2.4). |
| `claude/phase1-stabilisation` | Open pull request #4 into the shared branch, waiting for review: the exit-crash fix (SHELL-23), separate Windows and Ubuntu CI results (SHELL-24), the review fixes listed in the changelog, shared chart axes (SHELL-09), CI lint, coverage and start-up checks (SHELL-11) and prediction records (3.1). |
| `codex/engineering-workbench` | The base of the active branch (4711275), already contained in it. |
| `codex/flight-exploration` | Already contained in the active branch. |
| `main` | Still at 327063c, behind every branch above. Merging waits for the owner (see the last section). |
| `claude/wip-flight-turn` | Superseded. Its work, checked and corrected, landed on the active branch in f24d012 and 30d355f. Do not build on it. |

## How to pick up a task

1. Take one task from the list below and claim it on the [board](knowledge-base/BOARD.md), so that two sessions do not take the same one.
2. Bring your local copy of the shared branch up to date before editing.
   ```bash
   git switch claude/roadmap-phase-1
   git pull --ff-only origin claude/roadmap-phase-1
   ```
3. Follow [AGENTS.md](../AGENTS.md): physical quantities carry units, parameter changes cite a source, result changes get regression tests, a change to `simulate()` results increases `SOLVER_VERSION`, and a change to `run_uncertainty()` results for the same inputs and seed increases `ENSEMBLE_VERSION`.
4. Write the test first and check that it fails without your change. Then run the whole suite from the repository root:
   ```bash
   python tests/run_desktop_suite.py
   ```
   For a UI change, also open the workspace and use the control you changed.
5. In the same commit, update the changelog, and change the finding's status in the roadmap's review log and in its entry in the [code review](review-2026-12.md).
6. Push tested commits directly with `git push origin claude/roadmap-phase-1` so both contributors see the latest work. If the remote has advanced, fetch, integrate your teammate’s commits, and rerun the tests before pushing.

## Next tasks, in order

Done since this page was first written: the wing study's speed margin (ENG-AERO-4, db6f3f0); disabled states, spin-box arrows, outline contrast and a complete palette (SHELL-03, SHELL-04, SHELL-06, c4a2677); button focus rings and accessible names for every input (SHELL-05, 90002e7); yield, safety-factor and lateral-torsional buckling checks with sourced strengths in the structures lab (ENG-STR-1, 66dc88b); quitting Studio soon after a trainer flight no longer crashes it (SHELL-23); separate Windows and Ubuntu CI results with a working crash backtrace (SHELL-24); bench traces saved as Excel Unicode Text with decimal commas (SC-10); feeder exports with a unit on every quantity and the true collapse limit (SC-11, SC-12); battery rate fits sorted by current (SC-13); regression pins for the loading bench, battery lab and worksheet figures (SC-14); NASA dataset credit in Measured Battery Lab exports (ENG-LIC-2); Excel Unicode Text and semicolon CSVs in the Measured Battery Lab (SC-16); semicolon traces that mix decimal marks are rejected (SC-17); round ticks, axis titles with units and shared chart colours in six of the eight charts (part of SHELL-09); tests of the real unsaved-changes and file-error dialogs, a start-up check, a ruff lint job and a 93% line-coverage floor in CI (SHELL-11); the wing study accepts aspect ratios of exactly 4 and 25, keeps the polar in view outside the measured data, names every airfoil data fault and records atmosphere, runs, version and data hash in its CSV (ENG-AERO-5 to ENG-AERO-8; the dataset registry waits for a second dataset's terms).

The shared branch includes the survey scenario version check (FS-6) and the desktop shell work through commit `f3f339f`. Exercise them by saving and reopening a Survey flight scenario and pressing F1 in each workspace. The Help menu includes the third-party notices.

### Reconciliation report (3.3)

Build the report on prediction records: predicted-versus-measured plots, bias and RMSE with one condition withheld, and a differences-and-improvements table that maps to the Design/Build/Fly rubric, exported as HTML or PDF. A teammate must be able to reproduce every number from the exported bundle. `predictions.compare()` already gives each attached measurement's band position and predicted-minus-measured error with its unit. The importers (3.2) need redistributable public sample files chosen by the maintainers. [Phase 3 scope](roadmap.md#phase-3--predict-test-reconcile) · [Prediction records](prediction-records.md)

### Private Windows build review (1.7)

On a clean Windows x64 machine, follow the download guide for a successful **Package Studio for Windows** run. Open the extracted executable and use the offline guides, try a trainer comparison and export the measured battery exercise. Record the ZIP's version and commit alongside the checks. The workflow smoke test exercises the extracted build on a Windows runner before upload. [Windows download guide](windows-download.md) · [First experiments](first-experiments.md)

## Recently completed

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

1. **Licence** for Studio's own code before public distribution. Private workflow artifacts are available to repository collaborators after a successful build. The UIUC airfoil data stays under GPL-2.0 and the UIUC terms.
2. **Merging.** Fast-forward `main` to `codex/engineering-workbench` and tag v0.3.0, as the roadmap proposes. Then review `claude/roadmap-phase-1` as a pull request into `main`.
3. **Clean-up.** Delete the superseded branch `claude/wip-flight-turn`.
