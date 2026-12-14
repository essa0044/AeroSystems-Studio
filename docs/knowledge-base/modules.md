# Module cards (aerostudio/ @ 372bbee)

Anchors are `path:line symbol()` and were verified with ast/grep. "Tests" are direct importers (graph `tests` edges). Indirect coverage through `window.Studio` is common. The diagram omits `theme`, `charts` and `__init__`, which nearly every UI module imports.

```mermaid
graph LR
  subgraph Pure_models
    catalogue; battery; battery_pool; model; load_analysis; dc_feeder; uncertainty; studies; predictions; reconciliation; grader; csv_import; atomic_file; flight; survey; survey_mission; aero_lab; structures; measured_battery; measured_data; measured_import; flight_logs; stability; stability_import; endurance; datasets
  end
  __main__ --> crashes & window & workspaces
  window --> workspaces & model & guides & help_menu & science
  window --> editor & architecture & experiments & flight_panel & survey_panel & library_panel & study_panel & aero_lab_panel & structures_panel & uncertainty_panel & load_panel & home_panel & feeder_panel & measured_battery_panel & prediction_panel
  model --> atomic_file & battery_pool & catalogue
  battery_pool --> battery & catalogue
  load_analysis --> battery_pool & catalogue & model
  uncertainty --> catalogue & model
  studies --> atomic_file & catalogue & csv_import & model
  predictions --> atomic_file & model & studies & uncertainty
  grader --> model & predictions & studies & uncertainty
  reconciliation --> atomic_file & model & predictions & studies & uncertainty
  measured_battery --> csv_import & measured_import & model
  measured_import --> csv_import & measured_data & flight_logs
  flight_logs --> measured_import & measured_data
  measured_data --> model
  stability --> model
  stability_import --> model & stability
  science --> battery_pool & model & stability & stability_import
  editor --> library_panel & model & stability & stability_import & viewport
  experiments --> model & science & viewport
  architecture --> model
  library_panel --> catalogue & model
  load_panel --> load_analysis & model
  feeder_panel --> dc_feeder & model
  study_panel --> model & science & studies
  uncertainty_panel --> predictions & uncertainty
  prediction_panel --> predictions & uncertainty & uncertainty_panel
  flight_panel --> flight & flight_replay
  flight_replay --> flight & viewport
  survey_panel --> survey & survey_mission
  survey_mission --> survey
  aero_lab_panel --> aero_lab & endurance_panel & polar_import
  polar_import --> aero_lab
  endurance_panel --> aero_lab & endurance
  endurance --> aero_lab & measured_battery
  datasets --> battery & measured_battery & aero_lab_panel & workspaces
  structures_panel --> model & structures
  measured_battery_panel --> measured_battery
  help_menu --> guides
```
Layering invariant: the pure model modules import no Qt. `crashes`, `guides`, `charts` and `theme` are Qt helpers. Private cross-module uses (fragile): `studies.py:383 _legacy_results_match()` → `model._simulate_ideal`; `prediction_panel.py:17` imports `uncertainty_panel._note/_table`; `flight_replay.py:13` imports `viewport._Mesh`.

---
## Core systems model

### model — `aerostudio/model.py` (660 lines)
- **Purpose:** the single source of truth for aircraft project, scenario, mass properties, the electrical/thermal solver and project I/O (AGENTS.md).
- **Dataclasses:** `:78 Component` (id, kind, label, station_m, enabled, mass_kg/power_w/generation_w/capacity_wh overrides or None, load_bus, load_priority 1–3, load_phases, load_time_band, override_note "" or ≤240 characters, saved only when non-empty, SC-08); `:96 Scenario` (duration_min 45, ambient_c 20, fault "None", fault_min 15); `:104 Project` (name, components, scenario, emergency_target_min 30); `:112 MassProperties`; `:128 Metrics`; `:138 Sample` (time_min, soc_pct, temp_c, demand_w, supply_w, unserved_w); `:148 Run` (samples, peak_temp_c, energy_unserved_wh, final_soc_pct, battery_flows_w, battery_warnings); `:333 BusState`.
- **Constants:** `:37 SCHEMA_VERSION=4` (a project saves with the oldest schema that holds it: 4 with `imported_neutral_point`, 3 with an override note, otherwise 2), `:76 SOLVER_VERSION=2`, `:77 FAULTS`, `:38-40 LOAD_BUSES/LOAD_PHASES/LOAD_TIME_BANDS`, `:44-50` airframe (690 kg, CG 3.15 m, length 8 m, limits 2.85/3.45 m, pitch radius 1.5 m), `:58-70` assumed wing and horizontal tail for the static margin (`WING_*`, `HTAIL_*`, roadmap 4.2; outside `simulate()` and `model_inputs()`), `:71 THERMAL_CAPACITY_J_K=8000`, `:72 PASSIVE_COOLING_W_K=4`, `:73 SAMPLE_STEP_MIN=0.5`.
- **Functions:** `:163 make_component()`, `:180 default_project()` (generator, battery, avionics, sensor, radio, cooling), `:209 effective_spec()` (applies overrides; capacity 0 also zeroes battery_limit_w), `:236 validate()` (checks each part in `:266 _validate_component()`; an error names the component by index, ID and label, SC-07), `:289 fault_after_run()` (a fault set after the run ends, which `simulate()` leaves out; the Systems lab warns, SC-07), `:320 mass_properties()`, `:327 analyze()`, `:351 bus_state()`, `:359 battery_flow()`, `:375 thermal_terms()`, `:383 temperature_after()` (exact exponential), `:392 model_inputs()` (fingerprint input; `legacy=True` gives solver 1), `:420 simulate()`, `:427 sample_times()`, `:436 simulate_resolved()` (dispatches `:445 _simulate_ideal()` or `:499 _simulate_profiled()`), `:545 saved_fields()` (the schema version a project needs, 2 or 3, and its saved fields; files and every project hash use it, SC-08), `:562 project_data()`, `:569 project_fingerprint()`, `:577 save_project()` (through `atomic_file.atomic_write()`, so the file keeps its mode, SC-09), `:591 legacy_project_data()`, `:628 load_project()` (≤2 MB, utf-8-sig), `:641 project_from_data()` (schema 1/2, migration; plain messages for unknown or missing fields and for newer or older schema versions, SC-07).
- **Depends on:** battery_pool (`BatteryPool`, `installed_profile`, `EVENT_TOLERANCE_MIN`, re-exported), catalogue (`CATALOG`, `Spec`).
- **Used by:** nearly everything (graph: 16 modules, 27 test files).
- **Invariants/gotchas:** mass includes disconnected parts, but only `enabled` parts enter the bus. `simulate()` takes the profiled path whenever any enabled spec has a battery profile (`installed_profile`), else the ideal path. Changing the results of either path means bumping SOLVER_VERSION and adding a regression pin. Validation raises ValueError with user-facing text. Names refuse Unicode categories Cc, Cf, Cs, Zl and Zp (`check_name()`, which the component editor and the project-name dialog also use), so a non-breaking space is allowed (SC-07). `battery_flow()` can return about 1e-15 W unserved (SC-06).
- **Tests:** test_model, test_regression_values, test_mass_properties(+_panel), test_battery_transient, test_catalogue, test_load_*, test_science, test_uncertainty*, test_predictions and others.

### catalogue — `aerostudio/catalogue.py` (87)
- **Purpose:** load `data/equipment.json` into immutable `Spec`s with per-field evidence.
- **Key:** `:9 Spec` (name, category, mass_kg, station_m, power_w, supply_w, capacity_wh, battery_limit_w, heat_fraction, cooling_w_k, role load|source|storage, connected_by_default, catalogue_id); `:26 FieldSource`, `:35 EntrySource`; `:44 EVIDENCE_STATUSES`; `:45 UNITS`; `:49 _assemble()` rejects unknown statuses (SC-04) and marks missing fields "not applicable"; `:71 _load()` rejects duplicate IDs; `:82 CATALOG` (dict id→Spec, loaded at import); `:85 provenance(kind)`.
- **Used by:** model, battery_pool, load_analysis, uncertainty, studies, library_panel, package_smoke. **Tests:** test_catalogue, test_library_panel.
- **Gotcha:** `CATALOG` loads at import time via `importlib.resources`. A broken JSON breaks every import of model.

### battery — `aerostudio/battery.py` (186)
- **Purpose:** datasheet discharge evidence for four AGM packs (Victron 15/25/38 Ah, CSPower CS12-15), with piecewise Peukert rate fits and temperature factors.
- **Key:** `:19 BatteryRate`, `:30 TemperaturePoint`, `:36 BatteryProfile` (`fit_rates` sorted by current, SC-13; `peukert_exponents`), `:64 BatteryEstimate`, `:72 _victron()`, `:90 BATTERY_PROFILES`, `:122 battery_profile_for_catalogue_id()`, `:126 _temperature_factor()`, `:149 evaluate_battery(profile, current_a, temperature_c)`.
- **Gotcha:** above the highest fitted current, capacity is **held at the endpoint**, with a warning. This is optimistic (SC-15, an owner modelling decision; see the roadmap review log) (`:171`). Temperature is clamped to the data range, with a warning.
- **Tests:** test_battery, test_battery_bench, test_battery_transient.

### battery_pool — `aerostudio/battery_pool.py` (165)
- **Purpose:** power sharing and SOC bookkeeping. Profiled packs are kept separate. Synthetic/ideal packs are aggregated into one "Ideal battery pool".
- **Key:** `:11 EVENT_TOLERANCE_MIN=1e-9`, `:14 installed_profile(spec)` (profile only if capacity>0 and limit>0), `:21 BatteryDispatch`, `:31 BatteryEndurance`, `:54 BatteryStep` (`duration_min` = next pack boundary), `:67 BatteryPool` (`step(deficit_w)` with a memoised allocation, `advance(step, minutes)`, `soc_pct`), `:149 estimate_endurance(batteries, power_w, ambient_c)`.
- **Invariants:** packs share power in proportion to their limits. An empty pack leaves discharge dispatch and a full pack leaves charge dispatch. A load change never jumps SOC. Recharge uses at least the low-current usable Wh.
- **Used by:** model, load_analysis, science. **Tests:** test_battery_transient (+ indirect).

### load_analysis — `aerostudio/load_analysis.py` (151)
- **Purpose:** steady-state worksheet per flight phase × time band × state (normal / generator_failed / emergency), roadmap 2.1.
- **Key:** `:15 LOAD_STATES`, `:16 CONTINUOUS_UTILIZATION_GUIDELINE_PCT=80` (AC 43.13 rule of thumb), `:21 LoadResult`, `:33 BusResult`, `:42 LoadAnalysis`, `:56 failure_sources()`, `:63 _allocate_loads()` (whole loads, essential first, then priority), `:98 analyze_loads(project, phase, band, state, failed_source_id)`.
- **Gotcha:** emergency isolates the main bus and uses storage only. Endurance is computed only for the `continuous` band with no essential shortfall.
- **Used by:** load_panel. **Tests:** test_load_analysis, test_load_example (two-bus example), test_battery_bench.

### dc_feeder — `aerostudio/dc_feeder.py` (95)
- **Purpose:** one regulated constant-power branch: P_in = I(V − I·R_loop), roadmap 2.3.
- **Key:** `:8 COPPER_RESISTIVITY=1/58 Ω·mm²/m` (20 °C, no temperature correction), `:13 Feeder`, `:24 FeederResult`, `:35 calculate_feeder()` (low-current root; collapse when R > V²/4P, SC-12), `:66 export_rows()` (unit-suffixed names, SC-11).
- **Used by:** feeder_panel. **Tests:** test_dc_feeder, test_feeder_panel. Worked case: 12 V→5 V, 9.52 W, η 0.8, gives source 1.00 A, rail 1.904 A, converter input 11.90 V.

### uncertainty — `aerostudio/uncertainty.py` (254)
- **Purpose:** seeded Monte Carlo over evidence-based uniform priors, propagated through `model.simulate_resolved`, roadmap 1.2.
- **Key:** `:11-15` limits (samples 1–1024, default 256; scale 0–3; seed 0..2^64−1), `:18 ENSEMBLE_VERSION=1`, `:20 OUTCOMES` (time_to_empty_min, peak_temp_c, energy_unserved_wh, final_soc_pct with units), `:28 EVIDENCE_HALF_WIDTHS` (manufacturer 5%, derived 10%, assumed 20%, synthetic 30%, instance override 25%), `:51 Assumption`, `:65 Band`, `:78 Outcome`, `:87 UncertaintyResult`, `:151 assumptions_for()`, `:172 _sensitivity()` (Spearman rank correlation), `:190 _run_values()`, `:208 run_uncertainty(project, *, samples, seed, scale)`.
- **Invariants:** draw order is fixed by assumption order, so reordering assumptions changes results and needs an ENSEMBLE_VERSION bump. `scale==0` returns the deterministic run. Time-to-empty is censored and uses only runs whose SOC hits exactly 0 (`:191`). Heat fraction is capped at 1.
- **Used by:** predictions, uncertainty_panel, prediction_panel. **Tests:** test_uncertainty, test_uncertainty_acceptance, test_uncertainty_panel, test_predictions, test_battery_transient.

### studies — `aerostudio/studies.py` (487)
- **Purpose:** trade-study matrix (ambient × fault onset), threshold intervals, bench-trace comparison, the reproducible ZIP bundle and a CLI re-runner.
- **Key:** `:23 CHANNELS`, `:28 Recipe`, `:37 Interval`, `:44 Case`, `:53 Study`, `:61 model_fingerprint()` (SC-01), `:91 intervals()`, `:120 run_study()` (≤8 values per axis, so ≤64 cases), `:159 read_trace()` (`,`/`;`/tab, decimal commas, ≤4 MB), `:223 match_trace()` (RMSE/bias), `:268 _installed_evidence()` (installed_equipment.json), `:288 export_study()` (atomic ZIP through `atomic_file.atomic_write()`; every entry comes from `:248 _zip_entry()`, a 0644 regular file with Unix attributes whatever the platform, SC-09), `:330 _changed_ratings()`, `:353 _reproduction_report()` (SHELL-14), `:380 _legacy_results_match()`, `:413 main()` (CLI `python -m aerostudio.studies aircraft settings output`).
- **Gotchas:** study `fingerprint` = project hash (names count). `model_fingerprint` ignores names, ambient and fault (the recipe sets them). The CLI refuses an edited aircraft even when only names changed, and gives the reason. In `installed_equipment.json`, each parameter is `{installed_value, catalogue}`, plus `"basis": "project override"` between them (and `"note"`, the component's override note, after it when it has one) when the installed value differs from the catalogue record (an author's rating, a moved station, or a battery limit zeroed by a 0 Wh capacity); an override equal to the catalogue value is not marked. Bundles without the key still repeat; only `_changed_ratings()` reads the file, and it ignores `basis` (SC-08).
- **Used by:** study_panel, predictions (`model_fingerprint`), reconciliation (`_zip_entry`, so bundle members are written as study ZIP entries are). **Tests:** test_studies, test_model, test_regression_values, test_battery_transient, test_predictions.

### csv_import — `aerostudio/csv_import.py` (112)
- **Purpose:** a shared tolerant reader for Excel/locale CSV (SC-03/10/16/17).
- **Key:** `:14 DELIMITERS`, `:20 decode()` (UTF-8 or BOM UTF-16), `:37 read_header(text, accepts)` (first delimiter whose header satisfies `accepts`), `:58 uses_decimal_comma()` (decided once per file; rejects mixed marks and ambiguous `1,234`), `:107 reading()`.
- **Used by:** measured_import, studies, measured_battery. **Tests:** test_csv_import (33), plus indirect via test_studies and test_measured_battery.

### atomic_file — `aerostudio/atomic_file.py` (44)
- **Purpose:** the one atomic writer for saved projects, prediction records and study ZIPs (SC-09).
- **Key:** `:29 atomic_write(path)`, a context manager that yields a binary file made beside the target, then fsyncs it and `os.replace`s the target; if the block raises, the target is untouched and the temporary file is removed. `:18 _mode()` gives the replaced file's mode, or 0o666 less the umask for a new file.
- **Gotchas:** on POSIX the temporary file is `fchmod`ed to that mode, best effort, because some network and FUSE mounts refuse chmod. Windows is left as before. The panel exports use `QSaveFile`, which already keeps an existing file's mode and gives a new file 0o666 less the umask (checked with Qt 6.12.1), so they do not use this writer.
- **Used by:** model (`save_project`), studies (`export_study`), predictions (`_write`), reconciliation (`write_bundle`). **Tests:** indirect via test_model, test_studies and test_predictions (file modes, POSIX only).

### predictions — `aerostudio/predictions.py` (653)
- **Purpose:** prediction records (roadmap 3.1). A frozen ensemble prediction is stored with SHA-256 plus hash-chained measurements, and reproduction is checked.
- **Key:** `:27 FORMAT='aerostudio.prediction.v1'`, `:28 ORIGIN='entered by student'`, limits `:29-34`, `:37 RELATIVE_TOLERANCE=1e-9`, `:40 MEASURED_RANGES`, `:63 Record` (`verified` = no problems), `:86 Comparison`, `:105 ReproductionPlan`, `:120 Reproduction` (exact|rounding|not reproduced|not run), `:129 canonical_json()`, `:159 _chain()`, `:164 build_prediction()`, `:192 new_record()`, `:358 _integrity_problems()`, `:378 parse_record()`, `:415 load_record()` (strict: unique keys, finite floats, ≤4 MB), `:438 save_record()`, `:447 attachable_outcomes()`, `:453 file_reference()`, `:468 append_measurement()`, `:510 compare()`, `:582 reproduction_plan()`, `:611 rerun()`, `:619 assess()`, `:650 reproduce()`. `:199 _clip()` shortens echoed names and values in refusals, `:398 _unique_fields()` finds a repeated field in one pass, and `compare()` subtracts in floating point through `:496 _as_float()`.
- **Gotchas:** the hash is not a signature, and removing the newest measurements is undetectable (documented). A record with problems opens read-only. A re-run is refused (`not run`) if solver, ensemble or model fingerprint or the sampled inputs changed.
- **Used by:** uncertainty_panel, prediction_panel, reconciliation, grader. **Tests:** test_predictions (24), test_prediction_panel (13).

### reconciliation — `aerostudio/reconciliation.py` (1694)
- **Purpose:** reconciliation report (roadmap 3.3), the Qt-free core. Each verified prediction record with measurements is one condition, C1… by prediction time, and the latest measurement of each outcome counts. Per outcome: n, bias, RMSE, k of n inside the band and, from 2 scored conditions, the RMS error with one condition withheld; Spearman ρ of each sampled input against the error only where the re-run reproduces the record. A ZIP bundle holds `reconciliation.json` and `records/Cn.json`. CLI: `python -m aerostudio.reconciliation bundle.zip` exits 0 (consistent, ensembles reproduce), 1 (each difference named) or 2 (unreadable, refused, or not re-runnable here).
- **Key:** `:35 FORMAT='aerostudio.reconciliation.v1'`, `:38 MAX_CONDITIONS=40`, `:53 MAX_PREDICTED=1e9`, `:60 RUBRIC`, `:71 EXIT_STATUS`, `:84 NO_SIGNATURE`, `:95 Condition`, `:104 Rerun`, `:118 Report` (`pending`, `sha256`), `:169 Bundle`, `:175 Check` (`exit_code`), `:338 add_records()`, `:363 rerun_condition()` (run it in a worker), `:506 error_statistics()`, `:576 compute_results()`, `:619 build_report()`, `:967 report_html()`, `:1129 write_bundle()`, `:1359 read_bundle()`, `:1540 bundle_conditions()`, `:1583 check_bundle()`, `:1666 main()`.
- **Gotchas:** a bundle has no signature, so exit 0 shows internal consistency only; the check prints the report and prediction SHA-256s to compare with those handed in. Errors are median − measured in floating point, and a statistic that floating point cannot hold is reported as not computed, with the reason. Before zipfile unpacks a member, the reader refuses anything `write_bundle` does not write: other methods, ZIP64, extra fields, local headers unlike the list of files, second names, comments, attributes other than a regular 0644 file, a second disk, stray bytes. A condition that an exporter of other versions stored as not run is a note, not a difference, when this Studio reproduces it. No Qt: the workspace (3.3, part B) is not built yet.
- **Used by:** command line only, until the Reconciliation workspace lands. **Tests:** test_reconciliation (38).

### grader — `aerostudio/grader.py` (694)
- **Purpose:** lab grader (roadmap 3.5). `assign` gives each student seeded aircraft parameters (`random.Random("<seed>:<id>")` on the `low`..`high` step grid); `grade` re-runs study bundles (via `studies.repeat_study`) and prediction records in memory and writes a per-check report and a per-student summary. CLI: `python -m aerostudio.grader assign|grade`.
- **Key:** `:62 Parameter`, `:71 Tolerance`, `:77 Assignment`, `:89 Row`, `:210 parse_assignment()`, `:248 load_assignment()`, `:264 read_roster()`, `:298 assigned_values()`, `:310 student_project()`, `:331 assign()`, `:606 grade()`, `:630 summarise()`, `:653 main()`.
- **Gotchas:** submissions are untrusted: size limits, ZIP entries read in memory, absolute or `..` paths refused, nothing run. A file belongs to the student whose ID starts its name (longest ID wins). A quantity with no tolerance must match to a relative 1e-9. The parameter checks do not prove which cases a study ran.
- **Used by:** command line only. **Tests:** test_grader (11). Guide: docs/grader.md.

## Flight, survey, labs (pure)

### flight — `aerostudio/flight.py` (253)
- **Purpose:** JSBSim 1.3.3 trainer cruise experiments (c172p, J3Cub).
- **Key:** `:40 MODEL_NAME='c172p'`, `:42 THROTTLE_REDUCTION=0.15`, `:43 DT_HZ=60`, `:52-54` bank-hold gains KP 0.04/deg, KI 0.01/deg·s, limit 1.0, `:58 Trainer`, `:72 TRAINERS`, `:85 FlightCase`, `:97 FlightSample` (20 fields), `:121 FlightResult` (incl. `cg_y_in`), `:130 compass_deg()`, `:137 WingsLevelHold` (PI with conditional integration), `:152 _sample()`, `:182 run_flight(case)`.
- **Gotchas:** `jsbsim` is imported lazily inside run_flight. The wings-level hold is C172P-only. The Cub has no baggage station, so payload must be 0. Payload is 0–54 kg. The run raises ValueError if trim fails or the aircraft reaches the ground. JSBSim leaves a thread-local logger on pool threads, which is why `__main__` joins the pool (SHELL-23).
- **Used by:** flight_panel, flight_replay, package_smoke. **Tests:** test_flight (golden values, lateral), test_flight_panel, test_flight_replay, test_app_exit.

### survey — `aerostudio/survey.py` (366)
- **Purpose:** kinematic wind-triangle lane keeping with four steering strategies, four wind fields and three layouts.
- **Key:** `:48-50 STRATEGIES/WINDS/LAYOUTS`, `:51-55` step 1 s, heading response 8 s, line-tracking step 0.25 s, lookahead 150 m, 3°/s, `:60 SETTLE_DWELL_S`, `:66 WIND_PEAK_EAST_MPS`, `:68 WIND_LAW_VERSION=1`, `:69 COMPARISON_COLUMNS` (11 columns, ending with `aircraft_peak_cross_track_m` and `aircraft_rms_cross_track_m`), `:75 SurveyCase`, `:85 SurveySample`, `:106 SurveyResult` (`track_max_cross_track_m`, `track_rms_cross_track_m`), `:125 LaneMetrics`, `:139 model_parameters()`, `:173 _wind()`, `:184 _crab_angle()`, `:193 wind_mps()`, `:198 lane_velocity()` (one strategy's ground velocity in a lane's own frame; `_motion()` and survey_mission fly lanes through it), `:273 run_survey()`, `:286 compare_strategies()`, `:314 lane_metrics()`, `:356 comparison_rows()`.
- **Gotchas:** Scenario files of schema 2 record WIND_LAW_VERSION through `model_parameters()`; schema 1 files carry no model settings. Pooled max/RMS includes t=0 and all aircraft; `SurveyResult.track_max_cross_track_m` and `track_rms_cross_track_m` give per-aircraft values (FS-7). The model is accurate to within 0.1 m of RK4 over 300 s.
- **Used by:** survey_panel, survey_mission. **Tests:** test_survey (19), test_survey_panel (32), test_survey_mission (11).

### survey_mission — `aerostudio/survey_mission.py` (882)
- **Purpose:** lawnmower survey missions over a rectangle (roadmap 4.4). Plan: footprint F = 2h tan(FOV/2), spacing F(1 − sidelap), turn radius V²/(g tan φ); a skip pattern when spacing < 2R, bulb turns when there are too few lines to skip. Fly: lines through `survey.lane_velocity()` in each line's own frame, turns at the bank limit drifting with the wind. Then raster coverage with gaps and achieved sidelap, and energy per leg.
- **Key:** `:83 G_MPS2`, `:84 RUN_IN_S=20` (camera-off run-in at the airspeed), `:86 MAX_LINES=60`, `:87 MAX_CELLS`, `:89 LEG_COLUMNS` (11; a unit on every physical column), `:94 MissionCase`, `:129 MissionPlan`, `:146 MissionLeg`, `:169 Coverage`, `:181 MissionResult`, `:194 footprint_width_m()`, `:199 turn_radius_m()`, `:204 turn_power_w()`, `:210 INPUT_RANGES` (also the panel's spin-box limits), `:250 _order()` (flight order), `:268 _turn()`, `:277 plan_mission()`, `:343 _fly_line()`, `:386 _fly_turn()`, `:504 _coverage()`, `:546 fly_mission()`, `:598 legs_csv()`, `:608 read_legs_csv()`; scenario inputs `:629 mission_settings()`, `:634 mission_case_from_settings()` (refusals name the field), `:663 check_anchor()`, `:673 anchor_from_settings()`; flight-log comparison `:688 LOG_COLUMNS`, `:703 LineComparison`, `:717 LogComparison`, `:732 log_positions()` (east_m/north_m or latitude/longitude), `:756 plan_frame()`, `:816 compare_log()` (nearest line, per-line max/RMS/mean cross-track and time, logged coverage, gaps and sidelap; refuses no position, outside the area, too short), `:867 log_comparison_csv()`.
- **Gotchas:** across is measured from the area's left edge facing the first line's heading, along from its start edge. Turns are fixed manoeuvres in the air mass, so heading hold and wind correction (no position feedback) keep each turn's drift and the offsets add up from line to line. Cruise power and kᵢ are user assumptions. Pure: no Qt. Survey scenario files keep the mission inputs as `mission` (older files load with the defaults). The log comparison's frame is the plan's south-west corner at the anchor latitude/longitude, projected like `measured_import`; the sample log is synthetic.
- **Used by:** survey_panel. **Tests:** test_survey_mission (18), test_survey_panel (`MissionPanelTests`, 10). Guide: docs/survey-missions.md.

### aero_lab — `aerostudio/aero_lab.py` (435)
- **Purpose:** ISA troposphere + UIUC E387 polars (5 runs, Re about 60k–460k) + Glauert lifting line for a rectangular wing.
- **Key:** `:14-19` constants and data paths, `:23 Atmosphere`, `:31 atmosphere(h)` (0–11 km), `:43 PolarPoint`, `:50 TunnelRun`, `:67 parse_tunnel_runs()` (ENG-AERO-7: header-driven, refuses return sweeps), `:163 bundled_data()` (lru_cache: runs + SHA-256), `:175 data_sha256()`, `:193 section_point()`, `:202-203` steep thresholds, `:206 steep_segments()` (ENG-AERO-3), `:224 polar_curve()` (log-Re/log-cd, ENG-AERO-2), `:245 OutsideData`, `:272-273` AR range 4–25 ± 1e-9 relative, `:277 WingCase`, `:304 rectangular_wing_loading()`, `:327 WingResult` (`speed_margin`, `root_cl`, `usable_cl`), `:373 solve(case)` (Mach < 0.3).
- **Used by:** aero_lab_panel, endurance, endurance_panel, package_smoke. **Tests:** test_aero_lab (32), test_charts, test_endurance.

### endurance — `aerostudio/endurance.py` (607)
- **Purpose:** electric endurance chain (roadmap 4.1). Level-flight drag from `aero_lab.solve(..., balance_lift=True)` plus q times an assumed parasite area; propeller rpm for thrust = drag inside the J range only (the assumed generic propeller, or a UIUC-format table with its SHA-256); first-order DC motor; controller duty ≤ 1 against the pack at cutoff; a constant-power discharge of NASA RW3 cells (the 1.00 A curve corrected by an assumed 0.08 Ω, at most 4.0 A per cell, to 3.20 V); a lumped bay from the ISA ambient. Each `Step(name, value, unit, basis, source)` is measured, model or assumed. Guide: docs/endurance.md.
- **Key:** `:21 BASES`, `:24-36` assumed defaults (0.006 m², 0.30 m, 700 rpm/V, 0.6 A, 0.10 Ω, 0.95, 4S3P, 0.5 W/K, cell 0.08 Ω, 45 J/K, 60 °C, 4.0 A), `:41 SWEEP_SPEEDS_M_S` (6–36 m/s by 0.5), `:48 UNITS` (step order and units), `:62 Step`, `:70 Refused` (`outside`: wing or propeller data; otherwise a limit), `:105 drag()`, `:117 GenericPropeller`, `:148 PropellerTable`, `:174 read_uiuc_propeller()` (refusals name the line), `:232 propeller_point()` (highest-J root, no extrapolation), `:286 motor_point()`, `:304 controller_point()`, `:327 reference_cell_curve()` (RW3 run 3), `:357 constant_power_discharge()`, `:397 bay_temperature_c()`, `:416 EnduranceCase`, `:431 Chain`, `:465 chain()`, `:557 sweep()`, `:573 column()`, `:578 sweep_csv()`.
- **Results:** default case flown from 11.5 to 21.5 m/s (slower, the root is beyond the lift data; faster, the cells exceed 4.0 A); best endurance 110.7 min at 11.5 m/s, best range 76.7 km at 12.0 m/s; at 15 m/s thrust 2.33 N, pack power 66.25 W, 79.7 min.
- **Gotchas:** the best-endurance speed is the least pack power, not the least power required: a light wing's lightly loaded propeller moves it 5.5 m/s slower (test_endurance, guide). A basis grades the step's own contribution, not its inputs. Pure: no Qt. Not a `simulate()` input, so SOLVER_VERSION is unaffected.
- **Used by:** endurance_panel. **Tests:** test_endurance (25).

### structures — `aerostudio/structures.py` (117)
- **Purpose:** Euler–Bernoulli cantilever with yield safety factor and lateral-torsional buckling (ENG-STR-1).
- **Key:** `:9 SAFETY_THRESHOLD=1.5`, `:13-14 LTB coefficients`, `:18 Material`, `:34 MATERIALS` (sourced E, ρ, yield, G), `:69 BeamResult`, `:86 solve(span_m, width_m, depth_m, end_kg, material, self_weight)`.
- **Used by:** structures_panel. **Tests:** test_structures, test_charts.

### measured_battery — `aerostudio/measured_battery.py` (350)
- **Purpose:** compare an earlier NASA RW3 discharge (prediction) with a held-out discharge: residual bias/RMSE and cutoff error.
- **Key:** `:16 LAB_VERSION=1`, `:17 RUN_FORMAT`, `:18 CUTOFF_V=3.2`, `:19 NOMINAL_A=1.0`, `:21 DATA`, `:24 CREDIT`, `:27 NASA_RUNS` ('3', '5', '945'), `:46 Sample`, `:54 Trace` (`cutoff_s`; `provenance` is shown, not saved or compared), `:79 Comparison`, `:126 _annotated_trace()` (a file without the lab header goes through `measured_import.read_csv`: one V, one A and at most one °C column, voltage measured, a reading on every row; 3.2), `:159 load_csv()`, `:193 reference_traces()`, `:206 compare()` (exact piecewise-linear integration), `:245 recipe()` (JSON export; `:274 _saved()` drops provenance, so runs are unchanged), `:320 load_run()` (trace names through `model.check_name`).
- **Used by:** measured_battery_panel, endurance (`reference_traces()`, `CUTOFF_V`, `NOMINAL_A`), package_smoke. **Tests:** test_measured_battery (18). Worked case: +236 s cutoff error, 31.8 mV RMSE.

### measured_data — `aerostudio/measured_data.py` (200)
- **Purpose:** imported signals with provenance in canonical units (3.2); guide `docs/measured-data.md`.
- **Key:** `:15 KINDS` (measured, estimated, commanded), `:16 FORMAT` (`aerostudio.measured-data.v1`), `:21 UNITS` (unit as written → canonical, multiplier, divisor, offset; A·h from Ah, mAh and C, W·h from Wh, kWh, J and kJ; exact divisions keep 4150 mV == 4.15 V), `:42 CANONICAL_UNITS`, `:50 find_unit()` (case-insensitive only for units of 3+ characters: kN is not kn), `:56 convert()`, `:72 Signal` (frozen; refusals name the column and row; estimated needs a note), `:123 Dataset` (file name only, SHA-256, importer and version, unique signal names, metadata pairs; `signal()`, `to_json()`), `:190 dataset_from_json()` (exact round trip).
- **Used by:** measured_import. **Tests:** test_measured_data (22).

### measured_import — `aerostudio/measured_import.py` (321)
- **Purpose:** readers for unit-annotated CSV and GPX 1.0/1.1, labelling each signal (3.2, part 1), and `import_file`, which also dispatches flight logs to flight_logs (part 2).
- **Key:** `:21 MAX_BYTES` (20 MB for CSV and GPX), `:22 TIME_NAMES`, `:25 ESTIMATED_WORDS` (checked before) `:26 COMMANDED_WORDS`, `:28 SUFFIXES` (`current_a` style), `:44 PROJECTION`, `:46 ULOG_MAGIC` and `:47 DATAFLASH_MAGIC`, `:50 HeaderError` (no time column with a time unit, or no unit columns; the lab turns it into its own message), `:63 column_unit()` (parentheses, brackets, suffix), `:99 _provenance()` (W beside V and A is estimated), `:128 read_csv()` (reuses csv_import; blank cells leave gaps; `skipped_columns`), `:208 radii()` and `:215 east_north()` (WGS-84 M and N at the first fix; 9.1 m from ENU at 10 km), `:245 read_gpx()` (refuses `<!DOCTYPE`/`<!ENTITY` before parsing; speed and track estimated), `:305 import_file()` (first bytes, then extension: ULog and DataFlash go to flight_logs under its 200 MB limit).
- **Used by:** measured_battery, survey_mission, survey_panel, flight_logs. **Tests:** test_measured_data (22), test_flight_logs, test_measured_battery, test_survey_mission.

### flight_logs — `aerostudio/flight_logs.py` (819)
- **Purpose:** PX4 ULog and ArduPilot DataFlash readers on stdlib `struct` that label each signal measured, estimated or commanded through a curated table per format (3.2, part 2).
- **Key:** `:22 MAX_BYTES` (200 MB), `:23 GPS_LEAP_SECONDS`, `:35 ULOG_SCALARS`, `:61 ULOG_ATTITUDES` (quaternion to Euler in `:183 _euler()`), `:70 ULOG_CHANNELS` (outputs below `noutputs`), `:84 _ULOG_STRUCT_LIMIT`, `:94 DATAFLASH_SCALARS`, `:125 DATAFLASH_CHANNELS`, `:131 _DF_DIVISORS` (c, C, e, E ÷ 100; L ÷ 10^7), `:194 _px4_version()`, `:203 _Series` (left-out samples counted in the note), `:223 _Gps` (3D fixes projected with `measured_import.east_north()`; `:227 finish()` writes the origin metadata as `read_gpx` does), `:333 _Ulog` (`:343 read()` one pass with appended-data offsets, `:374 _flags()`, `:436 _layout()` flattens nested formats and skips `_padding`; trailing padding is not logged), `:602 _DfFormat`, `:642 _DataFlash` (`:646 read()` resyncs on 0xA3 0x95 and counts corrupt bytes, `:666 _define()` checks FMT, `:742 _conversion()` takes FMTU, UNIT and MULT without scaling c/C/e/E/L twice), `:808 read_ulog()`, `:813 read_dataflash()`, `:819 ulog_records()`, `:827 dataflash_records()`.
- **Gotchas:** times are seconds after the log's start (the ULog header's timestamp, the first DataFlash TimeUS), so ULog samples published before logging began are negative. Instance n adds `_instance_n` to a signal name. Refusals name the byte offset and the message type. `CTUN.ThO` needs the vehicle from the MSG text. Consumed charge and energy are read as estimated signals (`battery_consumed_ah` from PX4 `discharged_mah` and ArduPilot `BAT.CurrTot`, `battery_energy_wh` from `BAT.EnrgTot`); `_DF_LOGGED` gives their unit when the log has no FMTU. The module imports `measured_import` as a module, which imports it back, so each uses the other's attributes only at call time.
- **Used by:** measured_import (`import_file`). **Tests:** test_flight_logs (16), test_measured_data.

### stability — `aerostudio/stability.py` (326)
- **Purpose:** static margin of the synthetic airframe (roadmap 4.2). One vortex lattice holds the assumed wing and horizontal tail (`model.WING_*`, `model.HTAIL_*`), so the tail sees the wing's downwash: horseshoe vortices on each panel's quarter chord, tangency at three-quarter chord, cosine-spaced strips, trailing legs in each surface's plane. Neutral point = lift-weighted station of the per-radian panel lift; SM = (x_np − x_cg)/c̄ with c̄ the wing MAC and x_cg from `model.mass_properties`. Linear, inviscid, incompressible; no fuselage or propeller. `python -m aerostudio.stability` prints the guide's tables.
- **Key:** `:22 SPANWISE_PANELS=32`, `:23 CHORDWISE_PANELS=8`, `:24 LOW_MARGIN=0.05`, `:31 Surface` (span, root/tip chord, LE sweep, LE station, incidence, height; area, aspect ratio, MAC, MAC LE station), `:69 Aerodynamics` (lift slope, neutral point, per-surface slopes, zero-α lift, C_m about the neutral point), `:87 TailVolumeEstimate`, `:157 solve(surfaces, *, spanwise, chordwise, spacing)` (lru-cached), `:187 downwash_gradient()`, `:196 tail_volume_estimate()`, `:207 helmbold_lift_slope()`, `:212 airframe_wing()`, `:218 airframe_tail()`, `:224 airframe()`, `:229 static_margin(cg_m, neutral_point_m=None)` (the lattice's neutral point unless one is given, such as an imported one), `:239 margin_status()` ("stable", "low" below 5 % MAC, "unstable" below 0), `:245-249` validation cases, `:252 geometry_table()`, `:271 validation_report()`.
- **Results:** neutral point 3.615 m, wing MAC 2.612 m, wing-and-tail lift slope 4.114 /rad; SM 29.3 % MAC at the 2.85 m forward limit, 17.8 % empty, 6.3 % at the 3.45 m aft limit.
- **Gotchas:** docs/static-margin.md quotes `geometry_table()` and `validation_report()` verbatim and test_stability checks it, so a geometry or lattice change means regenerating the guide. Not a `simulate()` input, so SOLVER_VERSION and study fingerprints are unaffected. The converged AR-8 rectangle is 6.5 % below Helmbold's equation (which fits elliptic loading), not within 3 %.
- **Used by:** editor, science, stability_import. **Tests:** test_stability (10), test_stability_import, test_systems_lab, test_science, test_model. Guide: docs/static-margin.md.

### polar_import — `aerostudio/polar_import.py` (291)
- **Purpose:** computed polars (roadmap 4.3, part 2). `:94 read_polar()` reads XFOIL polar save files (`iopol.f` POLWRIT, `xfoil.f`, `PINDEX.INC`; 6.97 and 6.99 columns; repositories and commits pinned in the module docstring) and XFLR5 6.10.04 text exports (`Polar::ExportPolar`) into a frozen `ImportedPolar` (tool, version, airfoil, Re, Mach, Ncrit, xtrf, points, alpha validity range, SHA-256, warnings); `:208 load_polar()` reads a file; `:252 compare_with_tunnel()` gives computed minus measured CL and CD over the overlapping angles against `aero_lab.polar_curve`; `:289 comparison_text()`.
- **Key:** `:33 MAX_BYTES=2_000_000`, `:219 Difference`, `:227 TunnelComparison`.
- **Gotchas:** refusals name the line; Re varying with CL, Re 0, multi-element, fixed-angle XFLR5 and CSV exports are refused. Nothing is compared outside the tunnel runs. Not an input to the wing study. flow5 and NeuralFoil unsupported.
- **Used by:** aero_lab_panel. **Tests:** test_polar_import (10). Guide: docs/polar-imports.md; samples in `examples/design-tools/`.

### stability_import — `aerostudio/stability_import.py` (312)
- **Purpose:** design-tool stability results (roadmap 4.3, part 1). `read_stability()` reads AVL stability-derivative output (`ST`, subroutines DERMATS and OUTTOT of AVL 3.32 `aoutput.f`, RobotLocomotion/avl b67837f) and VSPAERO `.stab` (`CalculateStabilityDerivatives()` and `WriteCaseHeader()` of VSPAERO 7.2.2, OpenVSP db456f7) into a frozen `StabilityResult`, and refuses, naming the line, files over 2 MB, unknown formats, missing derivatives (with no neutral point, naming both), non-finite numbers (`NaN`, `inf`, Fortran asterisks) and CLα ≤ 0. Neither format states the tool version or a length unit; the Configuration dialog asks. Station = origin station + X × metres per unit; both tools measure X aft.
- **Key:** `:28 MAX_BYTES=2_000_000`, `:29 UNITS` (m, cm, mm, in, ft), `:33-37` warning limits (Mach 0.3, alpha 10°, beta 5°, references 5 %, reported against derived neutral point 0.1 % of cref), `:58 StabilityResult` (tool, version, title, run case, length unit, Sref/Cref/Bref, Xref, Mach, alpha, beta, CL, CLα and Cmα per radian, Xnp, `reported` or `derived`, file name, SHA-256, warnings), `:84 NeutralPointImport` (`station_m`, `source()`), `:101 to_station()`, `:106 derive_neutral_point()` (Xref − (Cmα/CLα)·cref, as both tools compute it), `:178 read_stability(raw, name)`, `:231 read_file()`, `:238 reference_warnings(result, unit)` (against the synthetic wing's area, MAC and span), `:259 record()` (the project field), `:269 from_record()` (checks it; station within the 8 m airframe), `:310 project_import(project)`.
- **Gotchas:** a file with several results (AVL appends; VSPAERO writes one block per Mach, alpha and beta) gives the first, with a warning. A missing neutral-point line is derived, with a warning. `model.validate()` imports `from_record` lazily, because this module builds on stability, which imports model. Not a `simulate()` input.
- **Used by:** model (`validate`), editor, science. **Tests:** test_stability_import (16), test_model. Guide: docs/design-tool-imports.md; samples in `examples/design-tools/`.

### datasets — `aerostudio/datasets.py` (407)
- **Purpose:** the dataset registry (roadmap 3.4, part 1; ENG-AERO-7). `aerostudio/data/registry.json` lists every bundled dataset (uiuc-e387, nasa-rw3, agm-battery-ratings, equipment-catalogue, px4-ulog-sample) with its files and SHA-256 or a code location (`aerostudio.battery:BATTERY_PROFILES`), source, terms (a heading of docs/third-party-notices.md), quantities with units, workspace labels, evidence class, supported range and withheld-condition errors, or `null` with a `withheld_reason`.
- **Key:** `:23 REGISTRY`, `:24 FORMAT`, `:26 DATA_FOLDERS`, `:27 EVIDENCE`, `:34 STATISTICS`, `:46 RegistryError`, `:50 Mismatch`, `:96 METHODS` (the only code a check may name: `aero_lab_panel.holdout_check`, `measured_battery.compare`, `battery.evaluate_battery`), `:174 validate()` (unknown or missing fields refused, message starts with the entry id), `:225 registry()`, `:246 verify()` (hashes and code locations; a CRLF checkout still matches), `:272 unregistered()`, `:286 withheld_error()`, `:302 workspaces_without_measured_comparison()`, `:314 anchor()`, `:328 markdown_table()` (embedded verbatim in docs/datasets.md), `:358 main()` (`python -m aerostudio.datasets [--markdown]`, exit 1 on any mismatch).
- **Gotchas:** editing a registered file (such as equipment.json) means updating its SHA-256; the command prints the one it found. A new file under `aerostudio/data/` or `tests/data/` needs an entry. `withheld_error("uiuc-e387")` imports the Qt module aero_lab_panel and refuses if `HOLDOUT_RE` or `HOLDOUT_ALPHA_DEG` move without the registry.
- **Used by:** test_licence (UIUC pins). **Tests:** test_datasets (16), test_licence. Guide: docs/datasets.md.

## Qt shell and panels (details in ui.md)
| Module | Key anchors | Consumes | Tests |
| --- | --- | --- | --- |
| `__main__` (46) | `:8 main(*, on_ready)` (installs the crash hook and the log handler); `:41` pool join | crashes, window, workspaces | test_workspace_routing, test_first_experiments, test_app_exit, startup_smoke |
| `window` (333) | `:36 Studio`, `:162 bind()`, `:175 update_payload()`, `:189 show_workspace()`, `:204 start_experiment()`, `:245 changed()`, `:260 confirm_changes()`, `:301 open_project()`, `:310 save()`, `:329 closeEvent()` | every panel, model, guides | 11 test files |
| `workspaces` (102) | `:5 Workspace`, `:21 DEFAULT_WORKSPACE='configuration'`, `:22 START_WORKSPACE='home'`, `:25 WORKSPACES`, `:102 WORKSPACES_BY_KEY` | — | indirect |
| `editor` (502) | `:15 NeutralPointDialog` (Import neutral point…: the tool's values, version, length unit and origin station, a converted preview; OK only inside the airframe; 4.3), `:96 CGEnvelope` (loaded-CG ▼ and neutral-point ▲ markers), `:137 Editor` (`:272 bind`, `:288 refresh` (CG margin; static margin from the lattice or an imported neutral point, naming both, and its warning or error), `:343 import_neutral_point`, `:364 use_studio_lattice`, `:408 commit_pending`, `:461 install_component`) | model, stability, stability_import, viewport, library_panel | test_unsaved_edits, test_mass_properties_panel, test_systems_lab, test_stability_import |
| `architecture` (182) | `:82 ArchitecturePanel` (`selected` signal; node tooltip label from the registry, SHELL-19) | model.analyze/effective_spec, workspaces (tooltip label) | test_systems_lab, test_workspace_names |
| `experiments` (414) | `:30 Experiment` (`:36 capture()`), `:56 Plot`, `:154 Experiments` (`:286 show_fault_warning`, SC-07; `:293 run`, `:312 pin_run`, `:320 save_snapshot`, `:398 export_csv`) | model.simulate, science (`fixed`), theme (`signed`) | test_systems_lab, test_workbench |
| `science` (446) | `:22 fixed()` (fixed-point readout; a value that rounds to zero shows as plain 0, SC-06), `:41 _stability(project, …)` (static margin at every depth from the neutral point in use, naming its source: Studio's lattice or an import, roadmap 4.2 and 4.3), `:123 _balance()`, `:228 _power()`, `:348 ModelInspector` (Overview/Engineering/Equations; a fault after the run ends is a warning, and the run has no fault sample, SC-07) | model public bus/battery fns, battery_pool, stability, stability_import | test_science (11), test_stability_import |
| `viewport` (473) | `:95 _aircraft()`, `:191 aircraft_faces()`, `:196 AircraftViewport` | theme | indirect |
| `flight_panel` (570) | `:26 _FlightJob` (an unexpected error is logged, SHELL-15), `:71 channel_values()`, `:133 FlightPanel` (`:327 set_payload`, `:398 start_comparison`, `:421 _launch`, `:548 _export`) | flight, flight_replay | test_flight_panel |
| `flight_replay` (389) | `:17 cub_faces()`, `:93 _FlightView`, `:256 FlightReplay` (`:335 _seek`) | flight, viewport | test_flight_replay |
| `survey_panel` (1862, largest) | `:84 _expected_errors()`, `:93 _scenario_warnings()`, `:125 BASELINE_LANE`, `:126 LANE_MATCH_M`, `:173 _TransectMap` (`:206 lane_lines()`: current and baseline planned lanes, a baseline lane within `LANE_MATCH_M` of a current one is not drawn again; the legend shows "Baseline lane" only when baseline lanes are drawn), `:438 _ErrorChart`, `:631 _coverage_image()`, `:672 _read_mission()`, `:689 _MissionMap` (mission plan view, one scale on both axes: `:723 extent()`, `:740 frame()`; `:714 set_log()` draws the logged track with a legend entry), `:840 _MissionSection` (the Survey mission section: `:994 set_inputs()`, `:1024 _replan`, `:1047 fly`, `:1060 open_log()` Compare with flight log…, `:1086 _update_log()`, `:1144 export_log()`, `:1198 export_legs`), `:1226 SurveyPanel` (`:1697 export_comparison`, `:1749 save_scenario`, `:1784 open_scenario`; the comparison readout labels the pooled peak/RMS and adds a per-aircraft line, `_describe_comparison()` `:1720`) | survey, survey_mission | test_survey_panel |
| `library_panel` (292) | `:81 LibraryPanel` (`install_requested`) | catalogue.provenance, CATALOG | test_library_panel |
| `load_panel` (380) | `:138 LoadPanel` (`:318 commit_pending`, `:329 _render_case`) | load_analysis | test_load_panel |
| `feeder_panel` (199) | `:35 FeederPanel` (`:110 bind`, `:187 export_csv`) | dc_feeder | test_feeder_panel |
| `study_panel` (404) | `:27 _Job` (an unexpected error is logged to the crash log and reported with its location, SHELL-15), `:48 _Cell` (sorts by value; the Case cell holds the case's index, SHELL-20), `:62 _ResponsePlot`, `:124 StudyPanel` (table and chart in a splitter; `:275 start`, `:289 finish`, `:320 case_index`, `:373 import_trace`, `:391 export_zip`) | studies, science | test_study_panel |
| `uncertainty_panel` (503) | `:39 _Rows`, `:90 _Job`, `:111 _BandPlot` (draws through `charts`), `:196 RecordPredictionDialog`, `:242 UncertaintyPanel` (`prediction_saved`, `:434 record_prediction`) | uncertainty, predictions, charts, theme | test_uncertainty_panel, test_prediction_panel |
| `prediction_panel` (358) | `:38 _Rerun`, `:57 AttachMeasurementDialog`, `:160 PredictionPanel` (`:223 open_record`, `:303 _check_reproduction`, `:330 attach`) | predictions, uncertainty | test_prediction_panel |
| `aero_lab_panel` (596) | `:274 Import polar…` / `:400 import_computed_polar()` / `:428 clear_computed_polar()` (violet dashed overlay, legend entry, comparison text), `:26 HOLDOUT_RE`, `HOLDOUT_ALPHA_DEG`, `:30 holdout_check()` (lru_cached; computes the inspector's hold-out text from the data, ENG-TEST-1), `:42 PolarPlot` (`:55 sizeHint()`: 360 px tall, as the page now scrolls), `:209 AeroLabPanel` (`:286` the endurance card, `:294 reset`, `:376 update_case` (also calls `endurance.set_wing()`), `:486 export_curve`) | aero_lab, endurance_panel | test_aero_lab (32), test_endurance |
| `endurance_panel` (396) | `:22 FIELDS` (card inputs; defaults from `EnduranceCase`), `:62 summary()`, `:105 EnduranceChart` (endurance over range on one airspeed axis; refused speeds shaded), `:198 EnduranceCard` (`AeroLabPanel.endurance`, the last card on the page; `:307 set_wing()` ignores the study's speed, angle and mode; `:318 update_sweep`, `:336 update_chain`, `:364 open_propeller` (**Load UIUC propeller file…**), `:387 export_csv` (**Export endurance CSV…**)) | endurance, aero_lab, charts, theme | test_endurance (`EnduranceCardTests`, 3) |
| `structures_panel` (299) | `:17 BeamPlot` (`:33 scale_mm()` shared vertical axis; `:14 SCALE_HEADROOM`), `:61 StructurePanel` (inputs `width_input`, `depth_input`; `:174 pin()` baseline, Lock vertical scale, `:182 export_deflection()` writes `cantilever-deflection.csv`) | structures, model | test_structures (12) |
| `measured_battery_panel` (403) | `:68 _draw_plot(painter, area, result, font=None)` (draws through `charts`; stacks voltage over the residual, the lower plot's height derived from the metrics: two tick spacings, at least 38% of the area), `:150 write_report()` (PDF, same plot), `:206 DischargePlot` (has an empty state), `:225 MeasuredBatteryPanel` (run details list an imported file's column provenance). The PREDICTED, MEASURED and GRID constants are gone | measured_battery, charts, theme | test_measured_battery |
| `home_panel` (121) | `:11 EXPERIMENTS` (trainer, crosswind, cold), `:40 HomePanel` (`launch` signal) | theme | indirect (test_first_experiments) |
| `charts` (252) | `:55 nice_ticks()`, `:64 tick_label()`, `:83 padded()`, `:94 Axis`, `:125 Frame`, `:159 plot_rect()`, `:180 layout()`, `:184 begin()`, `:192 begin_area()`, `:207 draw_axes()`, `:248 draw_message()`. Users: experiments, study_panel, structures_panel, aero_lab_panel, flight_panel, survey_panel, uncertainty_panel (`_BandPlot`), measured_battery_panel (`_draw_plot()`, `DischargePlot`), endurance_panel (`EnduranceChart`) | theme | test_charts (35) |
| `theme` (211) | `:12 UI_FONTS`, `:15 ui_font()`, `:32 signed()`, `:38 bearing()`, `:45 ChartStyle`, `:57 CHART`, `:58 CHART_DARK`, `:113 PALETTE`, `:131 theme_palette()`, `:139 apply_theme()` | — | test_theme |
| `guides` (129) | `:11 ROOT` (repo root, outside package: SHELL-08), `:12 GUIDES`, `:32 Guides` | — | test_help_menu, test_desktop_integration |
| `help_menu` (35) | `:13 install_help_menu()` (F1, licences, About) | guides | test_help_menu |
| `crashes` (152) | `:18 _log_directory()`, `:25 _write_crash_log()` (256 KiB, rotate .1), `:68 install_crash_handler()` (no dialog offscreen or off the GUI thread), `:108 _LogHandler` (writes each ERROR record with a traceback to crash.log and echoes every record to stderr; safe on pool threads, SHELL-15), `:134 install_log_handler()` (idempotent; only `__main__` calls it), `:145 unexpected_error_message()` (a panel's message plus where this thread's last traceback was saved) | — | test_crashes |

## Test and tool helpers
| File | Anchors | Role |
| --- | --- | --- |
| `tests/run_desktop_suite.py` | `:14 main()` | One QApplication, discovers `tests/`, then waits for QThreadPool, processEvents, gc, DeferredDelete, `app.shutdown()` |
| `tests/startup_smoke.py` | `:20 main()` | `__main__.main(on_ready=…)` with `examples/two-bus-survey.json --workspace survey`. Visits all 15 workspaces. Fails if any exception reaches the crash hook |
| `tools/windows/studio.spec` | `datas` | Bundles docs, examples, assets, data, the `*.py` sources (for guide links), the JSBSim c172p/J3Cub, `LICENSE` (root and `licenses/`) and dependency licences |
| `tools/windows/studio_boot.py` | `__main__` | Frozen entry point. `--package-smoke` → `package_smoke.run()` |
| `tools/windows/package_smoke.py` | `:8 _check()`, `:81 run()` | Checks the extracted build: versions, a flight, data loading and the guides |
