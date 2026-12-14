# Tests, CI and coverage

## 1. How the suite runs
- Framework: stdlib `unittest`, 47 files `tests/test_*.py`, **438 tests**. No pytest and no conftest.
- **Runner** `tests/run_desktop_suite.py:14 main()`: sets `QT_QPA_PLATFORM=offscreen` (default), puts the repo root on `sys.path`, creates **one shared `QApplication([])`** and runs `unittest.defaultTestLoader.discover("tests")` with verbosity 2. In `finally` it calls `QThreadPool.globalInstance().waitForDone()`, `app.processEvents()`, `gc.collect()`, `sendPostedEvents(DeferredDelete)` and `app.shutdown()`. The shutdown happens before interpreter teardown (commit 49f6897). Tests reuse it via `QApplication.instance() or QApplication([])` in `setUpClass`.
- **Working directory:** `test_regression_values` resolves `examples/` from `__file__`, so it runs from any directory. The `test_studies` CLI-rerun test starts its subprocess in the repo root (`cwd=ROOT`, as `test_predictions` and `test_app_exit` do), so it runs from any directory too.
- Single module: `python -m unittest tests.test_survey -v` from the root, with the project environment active. Some files also run directly (`unittest.main()` at the bottom; test_survey was fixed in 28869f1).
- Subprocess tests: `test_app_exit` (a child Studio runs a flight and quits; checks that the JSBSim worker thread has exited; skipped unless win32 or linux), `test_predictions.ReproductionTests.test_rerun_is_bit_identical_in_another_process`, and `test_studies` (the CLI).

## 2. Fixtures and patterns
- No shared fixtures module. Each GUI test builds `Studio()` or a panel in `setUp`, shows it and calls `processEvents()`. `tearDown` closes it with `confirm_changes` patched, then `deleteLater()` and `processEvents()` (e.g. `tests/test_desktop_integration.py:21-30`).
- Real-dialog pattern: `tests/test_project_dialogs.py:32 setUp()` turns every unexpected QMessageBox/QInputDialog/QFileDialog call into an AssertionError. `tests/test_prediction_panel.py:46 Dialogs` wraps `exec()` for custom dialogs. `PanelTestCase.show()` (`:97`) waits for `panel.job is None` on cleanup.
- Temporary files use `tempfile.TemporaryDirectory()` with `addCleanup`. Example projects are under `examples/`.
- Workers: tests wait with `QThreadPool.globalInstance().waitForDone()` or a polling `wait_until` (test_prediction_panel). `test_uncertainty_panel.wait_for_ensemble` and the flight wait in `test_desktop_integration` poll with a `QTimer` and stop it in a `finally` before asserting: a timer left running once turned a failed wait into a segfault.

## 3. Test file → coverage map (count)
| File (n) | Covers |
| --- | --- |
| test_model (25) | overrides, generation/storage, outage and battery exhaustion, load sharing, cooling loss, empty airframe, save/load round trip, failed save, schema-1 migration, malformed files rejected with a reason, byte-identical re-save of every example, `project_fingerprint`; a save keeps the file's mode and a new file follows the umask (SC-09, POSIX only); load errors name the component by index, ID and label, unknown fields and newer or older schema versions get plain messages, and names are checked by Unicode category (SC-07); without override notes a project keeps its schema 2 bytes and fingerprints, a note saves as schema 3 and round-trips, and schema 1 and 2 files refuse a note (SC-08), a survey scenario's message names the Survey flight workspace (SHELL-21) |
| **test_regression_values (8)** | **Exact solver pins (SC-04):** nominal T(45) 35.482295 °C, cooling failure peak 67.649370, outage heat/cooling scaling, battery refill when the fan fails, AGM power limit, README generator outage, instrumentation bench, model-evidence accounting check |
| test_mass_properties (5) / _panel (3) | CG, inertia, limits, signed margin, loading-bench example, live envelope |
| test_catalogue (5) | evidence for every numeric field, misspelt status rejected, zero ratings, legacy entries |
| test_battery (6) | rate fits, order independence (SC-13), bounds, temperature, input validation |
| test_battery_bench (3) | temperature endpoints in worksheet and time history, guide steps (SC-14) |
| test_battery_transient (5) | profiled pool dispatch, mixed pools, cooling-fault reversal, uncertainty uses the profiled solver, legacy replay |
| test_load_analysis (7) / test_load_example (3) / test_load_panel (6) | hand-calculated load tables, single-source failures, emergency, priority, utilisation; two-bus example; panel edits and commit on save |
| test_dc_feeder (5) / test_feeder_panel (2) | worked 12→5 V balance, collapse limit (SC-12), export units (SC-11) |
| test_uncertainty (6) / _acceptance (5) / _panel (5) | zero-spread equals deterministic, seed repeatability, censored depletion, capacity is the top driver, no-battery handling, panel, a fault after the run ends shows a warning (SC-07) |
| test_predictions (21) / test_prediction_panel (13) | record format and canonical hash, tamper detection, measurement chain, units, band comparison, exact/rounding/not-reproduced tiers, cross-process reproduction, UI record/attach/read-only flows; a save keeps the file's mode (SC-09, POSIX only); a record names the aircraft schema it wrote, 2 or 3, and both reproduce (SC-08) |
| test_grader (11) | assignment parsing and refusals, seeded per-student values, roster rules, pass / edited number / other student's parameters / missing / bad files as report rows, `assign` and `grade` end to end from another directory |
| test_studies (22) / test_study_panel (8) | intervals, crossings, no-storage CSV, bench CSV formats (SC-03/10/17), model fingerprint (SC-01), CLI repeat incl. schema-1 and solver-1 bundles (SHELL-14), an export keeps the file's mode (SC-09, POSIX only); the exported evidence marks values that differ from the catalogue, and a bundle exported without the mark still repeats (SC-08); the evidence carries a component's override note, and schema 2 and 3 bundles both repeat (SC-08); a worker failure, including a `KeyError` and a `ValueError` with no message, frees the panel and logs unexpected errors (SHELL-15); a 64-case table in a splitter, right-aligned numbers, heading clicks that sort by value with each row keeping its case (SHELL-20); every entry of an exported ZIP is a 0644 regular file with Unix attributes, and the bundle still repeats (SC-09) |
| test_flight (13) | Cub trim/mass, C172P trim, payload, **golden values** (FS-3: default case right turn; held trim straight; east wind carries east), lateral channels, hold removes the turn, anti-windup |
| test_flight_panel (9) / test_flight_replay (4) / test_app_exit (1) | case note, comparison, continuous heading plot, lateral CSV, CSV export header/units/rows, failed run, 54 kg payload gate, previous-run overlay (FS-9); aviation signs, seek during playback (FS-2); exit after flight (SHELL-23) |
| test_survey (19) / test_survey_panel (32) | closed form, calm tracks, variable/sheared wind, **RK4 reference within 0.1 m**, README acceptance (gradual drift 47.80 ± 0.01 m), line tracking, settling, wind ≥ airspeed, per-aircraft lane error (FS-7); scenario v1/v2 round trip, refused files (schema 3, over 64 KiB, NaN, boolean duration), compare mode, baseline lanes and legends, playback seeking, width, CSV (FS-9), an aircraft project's message names Project → Open project… (SHELL-21); Survey mission section (`MissionPanelTests`): fly, summary, legs table with its Total row, CSV export, a changed input clears the flight, gaps highlighted, whole-flight view, spin boxes share the model's limits, an impossible plan explains itself, width |
| test_survey_mission (11) | turn radius V²/(g tan φ), footprint and spacing; lines cover the width; skip pattern below 2R with no turn tighter than R; bulb turns; plain refusals; calm air gives 100 % coverage at the planned sidelap; steady 6 m/s crosswind: line tracking keeps full coverage, heading hold opens gaps; head- and tailwind leg times within 0.5 % of L/(V ± w); energy = sum of legs = lines + turns; a line reproduces the survey lab's lane; legs CSV round-trips with units in the headers |
| test_aero_lab (32) | ISA table, UIUC knots, hold-out log-Re interpolation, AR ends, loader faults (ENG-AERO-7), outside-data polar, data SHA-256 pin, CSV provenance (ENG-AERO-8), steep segments, lifting line, reset (ENG-AERO-1), input guards, 0 and 11 km air properties, default-case loads against the guide, hold-out text, licence files (ENG-TEST-1) |
| test_structures (12) | point/distributed load, yield and LTB flags, cue text, binding, panel controls, baseline, scale lock, CSV export, combined loads |
| test_measured_battery (15) | provenance, held-out errors, instructor values, CSV formats (SC-16/17), exports and credit (ENG-LIC-2), panel import/export, trace names checked as project names are |
| test_csv_import (33) | decode, read_header, uses_decimal_comma, reading, pinned thousands-separator behaviour |
| test_widget_attributes (3) | no Studio widget hides a Qt method |
| test_screenshots (3) | Runs `tools/screenshots.py` in its own process into a temp dir: a clean exit, one `wrote` line per shot and the font line, and both README shots at their per-shot sizes, not blank; about 3 s (SHELL-12). A subprocess because the script applies the theme to its application, which would restyle every later test's widgets; the script joins the thread pool before exit, as `__main__` does (SHELL-23) |
| test_workspace_names (2) | the architecture node tooltip and the README workspace table use the names in `WORKSPACES` (SHELL-19) |
| test_charts (35) | nice ticks, labels, padding, layout, per-chart rendering, including the uncertainty and measured-battery charts and their empty states |
| test_theme (8) | fonts, palette roles, disabled look, arrows, focus, readouts |
| test_crashes (10) | headless log, rotation, worker thread, KeyboardInterrupt, slot exceptions; the log handler writes only errors with a traceback and installs once, the study, uncertainty and reproduction workers name the log from a pool thread, the flight worker logs an unexpected error and keeps its message (SHELL-15), and the Prediction records panel's failed reproduction check names the log |
| test_systems_lab (20) | no-battery charge display (SC-05), chart click mapping, plain-text names (SHELL-17), zero-rounding readouts and the Architecture margin with and without a real deficit (SC-06); a fault set after the run ends shows a warning and the run is nominal, and the component editor takes a non-breaking space in a name but not a control character (SC-07); the editor's Source or note field edits the override note (SC-08) |
| test_workbench (7) | accessible names, edits, pinned comparison, save/reopen, snapshots |
| test_unsaved_edits (5) / test_project_dialogs (12) | SHELL-01 typed edits; real New/Open/Save/Close dialogs (SHELL-11); project names follow the project file's rule and messages (SC-07) |
| test_desktop_integration (4), test_help_menu (3), test_first_experiments (3), test_workspace_routing (4), test_library_panel (4), test_science (10) | sidebar and guides, F1/About/licences, home presets incl. cold, CLI routing, library install, Explore-model inspector, zero-rounding readouts (SC-06) |
| test_licence (4) | SHELL-02, ENG-LIC-1: LICENSE text, SHA-256 pins of the four `uiuc_e387` files, `studio.spec` ships LICENSE, docs and data, notices page links LICENSE |

No test imports `viewport`, `home_panel` or `help_menu` directly (`workspaces` is imported only by test_workspace_names). They are covered through other modules and `window`.

## 4. CI (`.github/workflows/check.yml`)
- `check` matrix: windows-latest and ubuntu-24.04, `fail-fast: false` (SHELL-24), Python 3.12, `QT_QPA_PLATFORM=offscreen`. Linux installs libegl1 libgl1 libxkbcommon0. Steps: `pip install -r requirements.txt`; `python -X faulthandler tests/run_desktop_suite.py`; on a signal death (status ≥128) on Linux, rerun under gdb with `thread apply all bt`; then `tests/startup_smoke.py` (5 min timeout). On Windows only, then `tools/screenshots.py --out readme-screenshots` and an `actions/upload-artifact@v4` upload named `readme-screenshots-windows` (14 days), so release images show Segoe UI (SHELL-12).
- `lint-and-coverage` (ubuntu-24.04): `pip install -r requirements.txt -r requirements-dev.txt`; `ruff check --output-format=github .`; `coverage run tests/run_desktop_suite.py` + `coverage report`.
- **Coverage floor 93%** (`.coveragerc`: `source = aerostudio`, `core = sysmon` so Qt worker threads count, `fail_under = 93`). Coverage was 95% (about 440 of 8,988 statements missed) when this KB was built. The floor was set at 94.9 − 1, rounded down. Raise it as coverage grows.
- Ruff: `ruff.toml` selects E4, E7, E9 and F only, with target py312. The formatter is **not** adopted (an owner decision; see SHELL-11 in the roadmap review log).
- `windows-package.yml` (runs on push to `main` or `claude/roadmap-phase-1`, and on dispatch; private repo only): PyInstaller freeze, ZIP, then `--package-smoke` on the extracted exe with a clean PATH and the source renamed away.
- `macos.yml` (Check Studio on macOS; `workflow_dispatch` only, because macOS minutes cost ten times as much on a private repo): macos-latest, Python 3.12 with the pip cache, `pip install -r requirements.txt`, `QT_QPA_PLATFORM=offscreen`, `python -X faulthandler tests/run_desktop_suite.py`, 30 min timeout (SC-09).
- CI status at 372bbee: all checks green (check windows, check ubuntu, lint-and-coverage) per the GitHub check-runs API.

## 5. Slow and flaky tests (local timing, 2026-12-13)
Whole suite: 340 tests in 22.9 s (24 s wall). Slowest: `test_theme…every_palette_role_is_set_in_every_colour_group` 2.95 s, `test_theme…application_font_follows_the_theme` 1.34 s, `test_app_exit` 0.77 s (subprocess), `test_predictions…rerun_is_bit_identical_in_another_process` 0.54 s, `test_workbench…every_input_has_an_accessible_name` 0.45 s. Per module: test_theme 4.6 s, test_workbench 2.0 s, test_predictions 1.5 s, test_prediction_panel 1.4 s, test_project_dialogs 1.4 s. There are no known flaky tests. The SHELL-23 exit crash was the historical flake; it is fixed, and the PR reports 20/20 exit-test passes. `test_app_exit` is the canary if JSBSim or Qt changes.
Expected noise in logs: "This plugin does not support propagateSizeHints()" (offscreen QPA), "Error calling Python override of QRunnable::run()" (deliberate, from test_crashes worker test), and the JSBSim start-up banner.

## 6. Verification at the build SHA (Linux, Python 3.12.3, PySide6 6.12.1, jsbsim 1.3.3, numpy 2.5.5, offscreen)
| Command | Result |
| --- | --- |
| `python -X faulthandler tests/run_desktop_suite.py` | **340 tests OK**, 0 failures/errors/skips, 22.9 s (exit 0) |
| `python -X faulthandler tests/startup_smoke.py` | **OK**, about 1 s: "Studio 0.3.0 opened 15 workspaces on the offscreen platform." |
| `python -m ruff check .` | **All checks passed!** |
| coverage | not re-run (CI enforces the floor; about 95% at this SHA) |
Environment problems: none. The one gotcha found, the cwd dependence of the `test_studies` CLI-rerun test, is fixed (§1).

## 7. Adding tests (rules)
- Put physics or format changes in `test_regression_values.py` or the module's test file, with exact values (`assertAlmostEqual(places=5..9)`). Show that the test fails without the change (next-steps.md).
- A GUI test needs no new QApplication. Close windows with `confirm_changes` patched. Answer every dialog.
- When you add a workspace, update `WORKSPACES`. `startup_smoke` and `test_desktop_integration` iterate over all of them automatically.
