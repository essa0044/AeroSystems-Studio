# Engineering domain model

## 1. Aircraft configuration schema and units (`aerostudio/model.py`)
- **Project** (`:83`): `name` (1–160 chars without control or format characters, SC-07), `components: list[Component]` (≤500), `scenario: Scenario`, `emergency_target_min` (0.1–1440, default 30).
- **Component** (`:58`): `id` (≤80 chars, unique; uuid4 hex by default), `kind` (a catalogue id, e.g. `generator`, `victron_agm_25ah`), `label`, `station_m` (metres aft of the nose, 0–8), `enabled` (bool; connected to the bus). Optional per-installation overrides (None = catalogue): `mass_kg` (0–10000), `power_w` (0–1e5), `generation_w` (sources only, becomes `supply_w`), `capacity_wh` (storage only; 0 also sets `battery_limit_w` to 0). Load-worksheet fields: `load_bus` main|essential, `load_priority` 1–3, `load_phases` (tuple ⊆ 7 phases), `load_time_band` 5s|5min|continuous. `override_note` (schema 3): "" or 1–240 characters naming where the installed values come from, such as a datasheet; only a non-empty note is saved (SC-08). Default bus/priority: avionics and radio are essential/1, cooling is essential/2, the rest main/3 (`:145 _default_load_assignment()`).
- **Scenario** (`:75`): `duration_min` 0.1–1440, `ambient_c` −80–80, `fault` ∈ `FAULTS` ("None", "Generator outage", "Cooling failure"), `fault_min` 0–1440.
- **Spec** (catalogue, `catalogue.py:9`): mass_kg, station_m, power_w [W demand], supply_w [W generation], capacity_wh [Wh], battery_limit_w [W charge/discharge], heat_fraction [0–1 of served power to bay heat], cooling_w_k [W/K fan conductance], role load|source|storage, connected_by_default, catalogue_id.
- **Catalogue** (`data/equipment.json`): `{"sources": {key: [title, url]}, "entries": [{id, name, category, role, source, description, connected_by_default?, fields: {field: [value, status, note, source_key?]}}]}`. There are 30 entries: 7 synthetic "legacy" items (generator 900 W, battery 180 Wh/600 W, avionics 145 W, sensor 135 W, radio 65 W, cooling 45 W at 13 W/K, recorder 55 W) and 23 real products (Noctua fans, Victron AGM 15/25/38 Ah, CSPower CS12-15, Victron BlueSolar 40/150 W, Trig TY91/92, Dynon SkyView parts, Sensirion SPS30/SCD30, RPi cameras, B&C SF401 alternator 560 W, LXNAV Nano4).
- **Airframe** (synthetic, `model.py:41-46`): empty 690 kg at CG 3.15 m, length 8 m, CG limits 2.85–3.45 m, pitch radius of gyration 1.5 m.
- **Mass properties** (`:264 _mass_properties()`): all installed parts count, including disconnected ones. `cg = Σm·x/Σm`. Pitch inertia about the installed CG = airframe (k² + Δ²) + Σ point masses. Margin = min(fwd, aft). Status is `within`, `forward-limit`/`aft-limit` (|margin| < 1e-12) or `forward`/`aft`. Worked bench: `examples/cg-loading-bench.json`, 69 kg at 6.45 m gives CG exactly at the 3.45 m aft limit, 759 kg, 2,235.6 kg·m².

## 2. Systems solver: `simulate(project) -> Run` (`model.py:388`)
- **Inputs:** a validated project. Only `enabled` components enter, via `effective_spec()`. Constants are THERMAL_CAPACITY_J_K 8000 and PASSIVE_COOLING_W_K 4.
- **Bus** (`:319 bus_state()`): demand = Σ power_w; generation = Σ supply_w (0 after "Generator outage"); heat = Σ heat_fraction·power_w; cooling = Σ cooling_w_k (parts with cooling_w_k > 0 are removed after "Cooling failure").
- **Ideal path** (`:413 _simulate_ideal()`): one aggregate battery starts full and supplies the deficit up to Σ battery_limit_w. Surplus charges it up to the limit (`:327 battery_flow()`). Loads share power proportionally (served fraction = 1 − missing/demand).
- **Profiled path** (`:467 _simulate_profiled()`, used if any enabled spec has a battery profile): `BatteryPool` dispatch. The usable Wh depends on discharge current (Peukert segments) and ambient temperature. Warnings go to `Run.battery_warnings`.
- **Thermal** (`:343 thermal_terms()`, `:351 temperature_after()`): single mass, exact exponential over each constant segment. Effective heat = heat × served fraction. Conductance = passive + fan·served fraction. Ambient is constant.
- **Outputs:** `Run.samples` (`Sample`: time_min, soc_pct %, temp_c °C, demand_w W, supply_w W, unserved_w W), `peak_temp_c`, `energy_unserved_wh`, `final_soc_pct` (0 with no storage; the UI shows "N/A", SC-05), `battery_flows_w` (W, + = charging; profiled only), `battery_warnings`.
- **Regression pins** (`tests/test_regression_values.py`): default project T(45 min) = 35.482295 °C; cooling failure at 0 gives peak 67.649370 °C; README generator outage: the battery lasts to about 42.7 min, 15 Wh unserved; instrumentation bench unserved 70.35923159789743 Wh.

## 3. Fault/experiment timing model
- Grid (`model.py:395 sample_times()`): every `SAMPLE_STEP_MIN` = 0.5 min from 0, plus `duration_min`, plus `fault_min` when fault ≠ None and fault_min ≤ duration. A fault scheduled after the run ends is left out; `fault_after_run()` (`:257`) flags it, and the Systems lab, the Uncertainty panel and the model inspector show a warning (SC-07).
- Within a grid interval the solver steps to the next **battery event** (empty or full; ideal: `time_to_limit`; profiled: `BatteryStep.duration_min`) and inserts an extra sample there. So samples are irregular, and event times are exact (tolerance `EVENT_TOLERANCE_MIN` 1e-9 min).
- Fault state applies for `now >= fault_min` (closed at onset).
- Trade studies (`studies.py:120 run_study()`) override ambient_c, fault and fault_min per case (≤8 × ≤8 = 64 cases). Fault "None" uses onset 0. Threshold intervals (`:90 intervals()`) interpolate temperature and SOC linearly. Unserved power is piecewise-constant (held until the next sample).
- Load worksheet (`load_analysis.py:98`) is steady state with no time stepping. Endurance comes from `battery_pool.estimate_endurance()` from full at scenario ambient.

## 4. Uncertainty ensemble: `run_uncertainty(project, *, samples=256, seed=0, scale=1.0)` (`uncertainty.py:208`)
- **Priors:** independent uniform, nominal ± nominal·half_width·scale (lower bound clipped at 0; heat_fraction ≤ 1). Half-width by evidence basis (`:28`): manufacturer 0.05, derived 0.10, assumed 0.20, synthetic 0.30, instance override 0.25. Each enabled part has non-zero fields among power_w, supply_w, capacity_wh, battery_limit_w, heat_fraction, cooling_w_k (`:36 _FIELDS`), plus 2 bay constants (thermal capacity, passive cooling; synthetic).
- **Sampling:** `np.random.default_rng(seed).uniform(lower, upper, size=(samples, n_assumptions))`. Each row runs `model.simulate_resolved` on sampled specs and constants. Bands are pointwise 5/50/95 % on `model.sample_times()` (event samples dropped). Outcomes: time_to_empty_min (first sample with soc == 0; censored, so `observed` < samples), peak_temp_c, energy_unserved_wh, final_soc_pct (None without storage). Sensitivity is the Spearman rank correlation per assumption, sorted by |ρ|.
- `scale == 0` returns the deterministic `simulate()` result.
- Reference example: `examples/survey-generator-outage.json`, seed 57, 512 samples, spread 1. Capacity ranks first for time-to-empty (`docs/uncertainty.md`).
- **Determinism contract:** same project, samples, seed and scale give bit-identical results across processes and OSes (tested `test_predictions.ReproductionTests`). If you change it, bump `ENSEMBLE_VERSION`.

## 5. JSBSim integration (`aerostudio/flight.py`)
| Item | C172P (`c172p`) | J-3 Cub (`J3Cub`) |
| --- | --- | --- |
| Altitude min/max/default | 2000/6000/4000 ft | 2500/3500/3000 ft |
| Airspeed | 80/105/95 KCAS | 60/67/65 KCAS |
| Studio loading | Installed equipment → upstream **baggage point mass index 4** (x=95 in), 0–54 kg | None (payload must be 0). Upstream centreline pilot 137.22 lb + 65 lb fuel |
| Upstream loads | 180 lb pilot at y=−14 in (left seat), 2×100 lb fuel | — |
| Wings-level hold | PI bank→aileron (KP 0.04/deg, KI 0.01/deg·s, ±1, conditional integration) | Refused |
- **Run** (`:182 run_flight()`): FGFDMExec on the jsbsim package dir; IC lat 37, lon −120, heading 0, γ 0; `run_ic()`; `init_running(-1)`; `do_trim(1)` (full trim incl. lateral; failure gives ValueError). Integration at 60 Hz. Samples every 60 steps at exact times step/60 (FS-5). Throttle −0.15 (absolute normalised) at step 301 (t > 5 s) if `power_step`. East wind ramps linearly 5→10 s to `crosswind_kt` ("toward east" = from 270°, 0–15 kt). Duration is an integer 15–90 s. The run aborts if the aircraft reaches the ground.
- **FlightSample** fields: time_s, altitude_ft, airspeed_kcas, pitch_deg, bank_deg (+ right wing down), throttle, latitude_deg, longitude_deg, heading_deg (true, 0–360), vertical_speed_fpm, true_airspeed_m_s, density_kg_m3, dynamic_pressure_pa, alpha_deg, elevator_deg, east_wind_kt, engine_rpm, sideslip_deg, ground_track_deg, aileron_cmd_norm. `FlightResult` adds mass_kg, cg_in, cg_y_in (inches; JSBSim convention) and engine_version.
- **FS-1 explanation** (docstring `:9-18`): trim holds right aileron (+0.036) against propeller torque and the left-seat pilot. After the throttle cut the aircraft turns right: heading 31.7°, bank +8.6° at 40 s, about −256 ft. Golden values: `tests/test_flight.py GoldenFlightTests` (JSBSim 1.3.3; a version bump of jsbsim breaks these pins).
- **Payload bridge** (inferred from `window.py:175 update_payload()` → `flight_panel.py:327 set_payload()`): the total installed equipment mass and its mass-weighted station feed the C172P baggage load. Above 54 kg the panel refuses (`flight_panel.py:310`, `:355`).

## 6. Survey steering model (`aerostudio/survey.py`)
- Flat east/north frame. Lanes run due north. Ground velocity = (V sin h + w_e, V cos h + w_n). Strategies: Heading hold (h=0), Wind correction (h = asin(−w_e/V)), Gradual (first order, τ 8 s), Line tracking (h_cmd = h_c + atan2(−e, 150 m), τ 8 s, ≤3°/s, 0.25 s Heun substeps). Winds: Calm, Steady crosswind 6 m/s east, Variable (180 s cycle, peak 8), Sheared (→8 m/s eastward with distance). A case is rejected if the peak east wind ≥ airspeed (FS-8).
- Defaults: 35 m/s, 90 s, spacing 100 m, layouts Solo / Line abreast / Staggered. README acceptance: heading hold drifts 540 m in 90 s in a 6 m/s crosswind; gradual keeps 47.8 m.
- `lane_metrics()` (`:314`): per-aircraft peak, RMS, final, time outside tolerance, settling (the error must stay inside for `settling_dwell_s` to the end: 16 s, or 180 s in variable wind). The comparison CSV ends with `aircraft_peak_cross_track_m` and `aircraft_rms_cross_track_m`, from `SurveyResult.track_max_cross_track_m` and `track_rms_cross_track_m`.
- Survey missions (`aerostudio/survey_mission.py`, roadmap 4.4) fly lawnmower plans through `survey.lane_velocity()` and `survey.wind_mps()` with the same steps and constants, and turns at the bank limit in the air mass. The model, its assumptions and a worked example are in [survey-missions.md](../survey-missions.md).

## 7. File formats and versions
| Format | Writer → reader | Version / migration | Size limit |
| --- | --- | --- | --- |
| Aircraft project `.json` | `model.py:544 save_project()` → `:595 load_project()` / `:608 project_from_data()` | `schema_version` 3 (current) only when a component has an override note; otherwise 2, byte for byte as before, with no `type` field (a survey scenario's `type` gets a message naming the Survey flight workspace, SHELL-21), with unchanged fingerprints (`:516 saved_fields()`). Schema 1: components restricted to `_V1_COMPONENT_FIELDS`, schema 2 to `_V2_COMPONENT_FIELDS` (a note in either is refused), load fields defaulted; `legacy_project_data()` rebuilds the v1 identity for study hashes (None when a note exists) | 2 MB; strict key set |
| Survey scenario `.json` | `survey_panel.py:1473 save_scenario()` → `:1505 open_scenario()` | `type: aerostudio.survey`, `schema_version` 2 (`studio_version`, `model`=model_parameters(), `case`, `baseline`, `expected` peak/RMS m). v1 opens without verification. A recompute mismatch > 1e-6 m warns. A file with `components` and no `type` is an aircraft project: its message names Project → Open project… (SHELL-21) | 64 KiB |
| Study bundle `.zip` | `studies.py:290 export_study()` → CLI `:416 main()` | `study.json` format `aerostudio.study.v1` + studio_version, aircraft_schema_version (that of aircraft.json: 2, or 3 with a note; the CLI accepts 1 to 3), solver_version, project_hash, model_fingerprint, recipe, optional bench_trace and battery_warnings. Solver-1 bundles replay if `_legacy_results_match()` | — |
| Prediction record `.json` | `predictions.py:430 save_record()` / `:460 append_measurement()` → `:407 load_record()` | `format: aerostudio.prediction.v1`: `prediction{created_utc, versions{studio, solver, ensemble, aircraft_schema (the schema_version written in `aircraft`: 2, or 3 with a note)}, environment{python, numpy, os}, aircraft, aircraft_fingerprint, model_fingerprint, method{samples, seed, spread}, sampled_inputs[], outcomes{key:{label, unit, p05, p50, p95, observed}}, hypothesis}`, `prediction_sha256` = SHA-256 of canonical JSON, `measurements[]` chained (`sha256` = H({previous_sha256, measurement})) | 4 MB; ≤500 measurements; supporting file ≤100 MB (hash only) |
| Measured-battery run `.json` (+ PDF) | `measured_battery.py:210 recipe()` → `:281 load_run()` | `format: aerostudio.measured-battery.v1`, lab_version 1; NASA credit block ignored on load | 10 MB run, 2 MB CSV, 20k rows |
| Systems snapshot | `experiments.py:320 save_snapshot()` | the same project JSON as above | — |

Fingerprints: `model.project_fingerprint()` = sha256(json.dumps(asdict(project), sort_keys))[:10] (names count). `studies.model_fingerprint()` = sha256 of `model_inputs()` with scenario reduced to duration [:10] (names and number format ignored). `Experiment.fingerprint` (`experiments.py:36`) is a separate 10-hex hash of asdict(project), used as `configuration_hash` in the systems CSV.

### 7.1 Export formats (CSV columns and units)
| Export | Writer | Columns |
| --- | --- | --- |
| Systems run | `experiments.py:398 export_csv()` | series (current\|baseline), configuration_hash, time_min, soc_pct (blank without battery), temp_c, demand_w, supply_w, unserved_w |
| Study ZIP `cases.csv` | `studies.py:310` | case, ambient_c, fault, fault_min, duration_min, peak_temp_c, final_soc_pct, energy_unserved_wh, storage_present |
| Study `intervals.csv` / `samples.csv` | same | case, channel, start_min, end_min, duration_min / case + Sample fields |
| Study bench | same | `bench.csv` (time_min, field); `measurement_comparison.csv` (case, time_min, measured_/predicted_/residual_<field>); `comparison.json` (rmse, mean_model_minus_measured, unit) |
| Flight telemetry | `flight_panel.py:548 _export()` | model, jsbsim_version, integration_hz, gross_mass_kg, cg_x_in, cg_y_in, case_<FlightCase fields>, then all FlightSample fields (§5) |
| Steering comparison | `survey_panel.py:1421` + `survey.py:69 COMPARISON_COLUMNS` | strategy, aircraft, time_s, east_m, north_m, heading_deg, wind_east_mps, wind_north_mps, cross_track_m, aircraft_peak_cross_track_m, aircraft_rms_cross_track_m (the last two repeat each aircraft's own peak and RMS on every row; FS-7) |
| Survey mission legs | `survey_panel.py:922 export_legs()` + `survey_mission.py:581 legs_csv()` (`:591 read_legs_csv()` reads it back) | leg_number, kind, line_number, direction, heading_deg, ground_speed_mps, ground_distance_m, time_s, mean_power_w, energy_wh, peak_cross_track_m (empty for turns); every digit kept |
| Wing polar | `aero_lab_panel.py:478 export_curve()` | source, section, row_type (operating_point\|polar_knot), reynolds, q_pa, WingCase fields (altitude_m, speed_m_s, chord_m, area_m2, mass_kg, effective_alpha_deg, span_efficiency, balance_lift), sample_alpha_deg, section_cl, section_cd, wing_lift_n, profile_drag_n, induced_drag_n, inside_steep_segment, root_section_cl, geometric_alpha_deg, air_density_kg_m3, dynamic_viscosity_pa_s, temperature_k, mach_number, aspect_ratio, lower/upper_run_reynolds, studio_version, data_file, data_sha256 (ENG-AERO-8) |
| DC feeder | `dc_feeder.py:66 export_rows()` | 2-column quantity,value: source_v, rail_v, load_w, efficiency_fraction, one_way_m, area_mm2, allowed_drop_fraction, loop_length_m, copper_resistivity_ohm_mm2_per_m, resistivity_temperature_c, loop_ohm, source_a, load_a, converter_input_v, source_w, wire_loss_w, converter_loss_w, minimum_area_mm2 |
| Bench trace import | `studies.py:159 read_trace()` | time_min + temp_c\|soc_pct\|unserved_w; `,` `;` or tab; decimal commas only with `;`/tab, one mark per file |
| Measured battery CSV import | `measured_battery.py:124 load_csv()` | time_s, voltage_v, current_a[, temperature_c] |

## 8. Data sources and the evidence register
- **Evidence register:** `docs/model-evidence.md` gives sources, validity ranges and the measurements needed per workspace. Per-field evidence is in `equipment.json` and shown in the Equipment library. Update both when a source or validity changes.
- **UIUC E387** (`aerostudio/data/uiuc_e387/`): `E387C.DRG` (5 runs, Re about 60k–460k, 76 points; SHA-256 pinned by `test_aero_lab.bundled_data_file_matches_its_documented_sha256` and quoted in `docs/aerodynamics-data.md`), `GPL.TXT` (GPL-2.0), `README03.TXT` and `MANIFEST.TXT` (UIUC terms; *Summary of Low-Speed Airfoil Data* vol. 3, Lyon et al.). Must be redistributed unchanged with the terms. A second airfoil needs the owner's terms review, and then a dataset registry (ENG-AERO-7).
- **NASA battery** (`data/measured-battery-reference.csv`, columns run, time_s, voltage_v, current_a, temperature_c; runs 3, 5, 945): NASA Ames Randomized Battery Usage Data Set Part 2, cell RW3, 1 A, 3.20 V cutoff. The credit string is in `measured_battery.py:24 CREDIT`.
- **Battery datasheets:** Victron AGM Super Cycle, CSPower CS12-15 (rates and temperature table), in `battery.py:7-15`.
- **Materials:** `structures.py:34 MATERIALS`, each with a modulus/density source and a yield/shear source URL.
- **Atmosphere:** 1976 US Standard (NASA NTRS 19770009539), `aero_lab.py:19 ATMOS_URL`.
- **JSBSim aircraft:** upstream c172p and J3Cub XML at v1.3.3 (`flight.py:41 MODEL_SOURCE`, `Trainer.source`).
- **Licences:** Studio's own code is proprietary, all rights reserved (`LICENSE`; SHELL-02, ENG-LIC-1); `tests/test_licence.py` pins the UIUC data hashes. Notices are in `docs/third-party-notices.md` (Qt/PySide6 LGPL/GPL, JSBSim LGPL-2.1, NumPy BSD-3, CPython, PyInstaller).

## 9. Domain gotchas for implementers
- A capacity override scales a profiled pack's usable energy at every rate (`battery_pool.py:47 _Pack.usable_wh()`).
- Above the fitted current, capacity is held flat (SC-15, optimistic). Do not change it without an owner decision, a SOLVER_VERSION bump and regression updates.
- `model_fingerprint` ignores ambient and fault, so a study re-run with an edited scenario ambient is accepted (the recipe sets it).
- `uncertainty._run_values()` detects emptiness by exact `soc_pct == 0`. That relies on the solvers landing exactly on events.
- Survey wind laws: bump `WIND_LAW_VERSION`. Saved scenarios then warn "model settings differ".
- Changing assumption order or the field set in uncertainty changes the RNG draw mapping, so bump ENSEMBLE_VERSION.
