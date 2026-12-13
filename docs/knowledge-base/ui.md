# Qt shell, workspaces, panels and dialogs

## 1. Shell (`aerostudio/window.py:36 Studio(QMainWindow)`)
- **Start-up:** `__main__.py:8 main()`. It parses `project` and `--workspace KEY|trainer`, calls `crashes.install_crash_handler()` **before** QApplication, then `QApplication`, `theme.apply_theme(app)` and `Studio()`. It opens the project if one is given, then `show_workspace(arg or 'configuration' if project else 'home')`, resizes to ≤1330×823 and runs `app.exec()`. **After exec it calls `QThreadPool.globalInstance().waitForDone()`** (SHELL-23). The `on_ready(app, window)` hook is used by startup_smoke and test_app_exit.
- **Layout:** a 175 px scrollable left rail groups nav buttons by `Workspace.group` (START, AIRCRAFT, SIMULATION, ENGINEERING), ordered by `sidebar_order`, followed by "Guides && data" and the version. The top bar has the eyebrow identity, title and caption, **Explore model** (visible if `inspector_mode`), the **Project** menu (New/Open/Rename/Save/Save As with shortcuts) and **Save** (visible if `saveable`). Below is a `QStackedWidget` with one page per workspace, in WORKSPACES order. Minimum size is 900×600.
- **State:** `self.project`, `self.path`, `self.dirty`. `bind(project, path)` (`:162`) rebinds editor, architecture, experiments, studies, structures, uncertainty, loads and feeder, then shows `configuration`.
- **Change propagation:** `editor.changed`, `experiments.changed` and `loads.changed` → `Studio.changed()` (`:245`) sets dirty and emits `project_changed(project)`. Subscribers are `update_payload` (flight baggage mass), `experiments.redraw`, `studies.refresh_status`, `uncertainty.refresh_status`, `loads.refresh_status`, `structures.bind` and `feeder.bind`. `architecture` re-binds on show (`rebind_on_show`).
- **Cross-panel signals:** `home.launch(key)` → `start_experiment()` (`:204`; keys: trainer → flight.start_comparison, crosswind → survey.start_crosswind_experiment, cold → loads `examples/battery-temperature-bench.json` with ambient 0 °C, open, measured-battery). `architecture.selected(id)` → `inspect_part`. `experiments.open_survey`. `uncertainty.prediction_saved(path)` → `open_prediction` (Predictions workspace). `library.install_requested(kind)` → `editor.install_component`. `flight.aircraft_changed` → `refresh_title`.
- **Unsaved edits:** `confirm_changes()` (`:260`) and `save()` (`:308`) first call `editor.commit_pending()` and `loads.commit_pending()`, so typed but uncommitted spin-box text is kept (SHELL-01). They then ask Save/Discard/Cancel. `closeEvent` respects Cancel.
- **Help:** `help_menu.py:13 install_help_menu()` installs F1 → `open_guides()` (topic and section from the Workspace), Licences and notices, and About (JSBSim and Qt versions). `guides.py:32 Guides` is a QTextBrowser over `ROOT/docs/*.md` with link following and back history. It only opens files under the repo root with suffixes .md .txt .json .drg .py .csv.
- **Crash handling:** `crashes.py:66`. Uncaught `Exception`s are logged to `<GenericDataLocation>/AeroSystems Studio/crash.log` (256 KiB, rotates to `.log.1`, QLockFile) and passed to the previous hook. A plain-text dialog is shown only on the GUI thread, not offscreen/minimal, and not while closing.

## 2. Workspace table (`aerostudio/workspaces.py:25 WORKSPACES`; stack and CLI order)
| # | key | panel attr → class | group | saveable | inspector | Guide topic | Model APIs consumed |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | configuration | editor → `editor.py:51 Editor` (+ `:15 CGEnvelope`, `viewport.AircraftViewport`) | AIRCRAFT | yes | balance | Mass properties | model.make_component, effective_spec, analyze, mass_properties, CATALOG, CG limits |
| 1 | architecture | architecture → `architecture.py:81 ArchitecturePanel` | AIRCRAFT | yes | bus | Model evidence § Configuration… | model.analyze, effective_spec, CATALOG |
| 2 | systems | experiments → `experiments.py:154 Experiments` (+ `:56 Plot`) | SIMULATION | yes | — | Model evidence § Systems lab… | model.simulate, analyze, load/save_project (snapshots), science.ModelInspector |
| 3 | cessna (alias `trainer`) | flight → `flight_panel.py:129 FlightPanel` (+ `flight_replay.FlightReplay`, `_Trace`) | SIMULATION | — | — | Trainer flight | flight.run_flight (worker), TRAINERS, FlightCase |
| 4 | survey | survey → `survey_panel.py:567 SurveyPanel` (+ `_TransectMap`, `_ErrorChart`) | SIMULATION | — | — | Model evidence § Survey flight | survey.run_survey, compare_strategies, lane_metrics, comparison_rows, model_parameters (all synchronous) |
| 5 | library | library → `library_panel.py:81 LibraryPanel` | AIRCRAFT | — | — | Equipment data | catalogue.provenance, model.CATALOG |
| 6 | studies | studies → `study_panel.py:124 StudyPanel` (+ `_ResponsePlot`) | ENGINEERING | — | — | Start a study | studies.run_study (worker), read_trace, match_trace, export_study |
| 7 | aerodynamics | aero → `aero_lab_panel.py:176 AeroLabPanel` (+ `PolarPlot`) | ENGINEERING | — | — | Airfoil measurements | aero_lab.solve, tunnel_runs, data_sha256, OutsideData (sync) |
| 8 | structures | structures → `structures_panel.py:61 StructurePanel` (+ `BeamPlot`, baseline pin, scale lock, CSV export) | ENGINEERING | — | — | Structural materials | structures.solve, MATERIALS; installed component mass |
| 9 | uncertainty | uncertainty → `uncertainty_panel.py:246 UncertaintyPanel` (+ `_BandPlot`, `RecordPredictionDialog`) | ENGINEERING | — | — | Systems uncertainty | uncertainty.run_uncertainty (worker), assumptions_for; predictions.build_prediction/new_record/save_record |
| 10 | loads | loads → `load_panel.py:138 LoadPanel` | AIRCRAFT | yes | — | Electrical loads | load_analysis.analyze_loads, failure_sources |
| 11 | home | home → `home_panel.py:40 HomePanel` | START | — | — | First experiments | none (emits launch keys) |
| 12 | feeder | feeder → `feeder_panel.py:35 FeederPanel` | AIRCRAFT | — | — | DC feeder | dc_feeder.calculate_feeder, export_rows; model.effective_spec |
| 13 | measured-battery | measured_battery → `measured_battery_panel.py:233 MeasuredBatteryPanel` (+ `DischargePlot`, `write_report` PDF) | ENGINEERING | — | — | Measured battery lab | measured_battery.* (sync) |
| 14 | predictions | predictions → `prediction_panel.py:160 PredictionPanel` (+ `AttachMeasurementDialog`) | ENGINEERING | — | — | Prediction records | predictions.load_record, reproduction_plan, rerun (worker), assess, compare, append_measurement, file_reference |

Panels bound to the shared project: editor, architecture, experiments, studies, structures, uncertainty, loads and feeder. Panels that are project-independent: flight (payload only), survey, aero, library (catalogue), home, measured battery and predictions (the record carries its own aircraft).

**Dialogs:** `science.py:265 ModelInspector` (Overview/Engineering/Equations, scrub through run samples; opened by Explore model, by chart clicks in the Systems lab and by Studies inspect). `guides.Guides`. `uncertainty_panel.RecordPredictionDialog`. `prediction_panel.AttachMeasurementDialog`. Project dialogs use QMessageBox/QInputDialog/QFileDialog (the real ones, tested in `tests/test_project_dialogs.py`). `theme.warn()` shows warnings.

## 3. Charts and painting
- Shared axes are in `charts.py` (SHELL-09): `nice_ticks()` (1-2-5), `Axis`, `Frame`, `begin()`, `begin_area()`, `layout()`, `plot_rect(…, below)`, `draw_axes(…, x_labels)`, `draw_message()`. Styles are `theme.CHART` (light) and `theme.CHART_DARK` (survey error chart). Users: experiments.Plot, study_panel._ResponsePlot, structures_panel.BeamPlot (`:33 scale_mm()`), aero_lab_panel.PolarPlot, flight_panel._Trace, survey_panel._ErrorChart, `uncertainty_panel.py:111 _BandPlot`, and `measured_battery_panel.py:68 _draw_plot()`/`:206 DischargePlot` (stacked voltage and residual; also drawn on the PDF report page).
- 3D/2D views are custom QPainter widgets: `viewport.py:196 AircraftViewport` (orthographic mesh, pick, orbit, zoom), `flight_replay.py:93 _FlightView` (aircraft and ground track), `survey_panel.py:158 _TransectMap` (legend: Flown, Baseline, Baseline lane (only when baseline lanes are drawn), aircraft line styles).
- Fonts: painters must use `theme.ui_font()` and never name a family (test_theme). Readouts use `theme.signed()`/`bearing()` to avoid −0 and 360.0.

## 4. Threading and workers
| Worker (QRunnable on `QThreadPool.globalInstance()`) | Runs | Signals | Error handling | Stale-result guard |
| --- | --- | --- | --- | --- |
| `flight_panel.py:25 _FlightJob` | `flight.run_flight` (1 or 2 aircraft) | finished, compared, failed | `except Exception` → failed(str) | single job: `_launch` refuses while `self.job` is set |
| `study_panel.py:27 _Job` | `studies.run_study` on a deepcopy | done(serial, result, err) | Value/Arithmetic → message; other → logged + generic message (SHELL-15). `finish()` takes any missing result for a failure | serial |
| `uncertainty_panel.py:90 _Job` | `uncertainty.run_uncertainty` on a deepcopy | done | Value/Arithmetic → message; other → logged + generic message | serial |
| `prediction_panel.py:38 _Rerun` | `predictions.rerun(plan)` | done | same as uncertainty | serial; pending check ignored after a new open |
- Everything else (simulate, survey, aero, structures, feeder, loads, measured lab) runs **synchronously on the GUI thread**. That is fine for current sizes. A 64-case study or a 1024-sample ensemble is the reason those two use workers.
- Signals emitted from worker threads are delivered queued to the GUI thread (QObject `_Signals` created in the GUI thread). Tests wait with `QThreadPool.waitForDone()` or polling helpers.
- `FlightPanel.showEvent` (`flight_panel.py:306`) **auto-starts a flight on the first visit**, which spawns a JSBSim worker. Any test or smoke that shows the trainer workspace runs JSBSim, and exiting needs the pool join. `SurveyPanel.showEvent`/`hideEvent` (`survey_panel.py:790`) start and stop the playback timers.

## 5. UI gotchas and conventions
- **User text is plain text:** use `setTextFormat(Qt.PlainText)` or `theme.plain_tooltip()` (`theme.py:67`) for names from files (SHELL-17). Tests check this in `test_systems_lab.UserTextTests`.
- **Accessibility:** every input needs `setAccessibleName` (52 calls today). `test_workbench.every_input_has_an_accessible_name` fails otherwise. Buttons show a focus ring via the theme stylesheet (SHELL-05).
- **Palette:** `theme.apply_theme()` pins a complete light palette and disabled colours (SHELL-03/04/06). Do not set ad-hoc colours that ignore `theme.DISABLED`.
- **Exports** use `QSaveFile` (atomic) or tempfile + `os.replace`. Model saves are 0600 on POSIX (SC-09).
- **Width:** the Survey page must fit the 900 px minimum (`test_survey_panel.comparison_controls_do_not_widen_the_page`).
- **Attribute shadowing:** No Studio widget hides a Qt method; tests/test_widget_attributes.py enforces it (SHELL-16). Avoid attribute names such as width, height, depth, scroll, actions, update, show, layout, status or clear.
- **Packaged builds:** `guides.ROOT` and `window.start_experiment('cold')` (`window.py:213`, unguarded `load_project`) read `docs/` and `examples/` from the repo root, outside the package. The Windows spec bundles both (`tools/windows/studio.spec`). A wheel would break (SHELL-08). The 'cold' preset sets ambient 0 °C without marking the project dirty (inferred from code).
- **Workspace keys vs labels drift:** key `cessna` has the label "Trainer flight". The CLI also accepts `trainer`. Docs sometimes say "File → Open project" while the UI menu is "Project → Open project" (`docs/uncertainty.md` step 1; SHELL-19 family).
- **Sorted study table:** the trade-study table sorts, so a row's position is not its case. `StudyPanel.case_index()` (`study_panel.py:320`) reads the case's index from the row's Case cell (`:48 _Cell`, which sorts by value), and the chart, Explore case, the bench comparison and the export all use it (SHELL-20). The table and the response chart share a vertical `QSplitter`.
- **Index-based API:** `Studio.show_page(index)` and `Studio.nav[i]` are still kept for old tests. Prefer `show_workspace(key)`.
- **Modal dialogs in tests:** `tests/test_project_dialogs.py:30 setUp()` patches QMessageBox/QInputDialog/QFileDialog static calls with `side_effect=AssertionError`, so an unanswered dialog fails the test instead of hanging. Each test then patches the expected answer. For custom QDialogs, use the `tests/test_prediction_panel.py:46 Dialogs` helper, which replaces `exec()` and re-raises failed checks.
