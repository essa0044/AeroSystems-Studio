# Roadmap

*December 2026. Based on a code review of `codex/engineering-workbench` by four reviewers, each high and medium finding re-checked by an independent verifier, and a survey of 69 tools in four market segments. The full [code review](review-2026-12.md) and [market study](market-study.md) are published next to this page. Finding IDs such as SC-01 refer to the [review log](#review-log) at the end of this page.*

## Summary

*As found by the review of commit 4711275. The [review log](#review-log) and the [changelog](../CHANGELOG.md) show what has been fixed since.*

Studio's models are numerically sound and honestly documented. Every figure quoted in the README and guides reproduces exactly. The systems solver matches an independent fine-step reference to 5e-9 °C, the survey integrator stays within 0.09 m of RK4 over 300 s, the atmosphere matches the 1976 standard to 1e-6 Pa, and JSBSim runs are bit-for-bit reproducible.

What holds Studio back is trust plumbing and reach. A study fingerprint misses catalogue and solver changes, most deliberate physics changes still pass the test suite, typed edits can be lost on save, there is no package (the licence is settled, SHELL-02 and ENG-LIC-1, fixed), and the evidence theme does not yet pay off in features users can act on: uncertainty, side-by-side comparison, and scoring predictions against measurements.

No open, student-friendly tool links where a number came from, how aircraft systems interact, and how well predictions match measurements. Studio should own that gap: **an open, offline evidence workbench for aircraft systems — predict, test, reconcile.**

## Where Studio stands

As found by the review of commit 4711275. The [review log](#review-log) shows which findings have been fixed since.

| Area | Verified strengths | Confirmed problems | Largest gap |
| --- | --- | --- | --- |
| Systems core | Fault and battery events land at exact times; bay temperature uses the exact exponential solution; the energy audit closes to 1e-9 Wh; 40 fuzzed malformed projects are all rejected cleanly | Study fingerprint ignores catalogue and solver changes and the recorded version (SC-01); bench-CSV import rejects `;`, tab and Excel files with a misleading message (SC-03); five of six deliberate physics mutations pass the suite (SC-04); "0.0 % charge" when no battery is connected (SC-05) | Electrical load analysis by flight phase; rate- and temperature-dependent battery capacity |
| Flight and survey | C172P runs are reproducible and take 13–42 ms; replay attitude equals an independent direction-cosine matrix; every README survey number reproduces | The default throttle experiment enters an unexplained descending turn (FS-1); timeline clicks move 10 ms and flight-replay seeks are reverted during playback (FS-2, SHELL-07); no golden-value or wind-sign tests (FS-3) | Side-by-side steering comparison and validation against flight logs |
| Engineering labs | Atmosphere and beam exact against closed form; the documented hold-out check reproduces | Reset restores the wrong angle (ENG-AERO-1); interpolation passes silently through the Re 60,000 laminar-bubble jump (ENG-AERO-3); no stall margin near the end of the data (ENG-AERO-4); a "passes" message for beams that would yield or buckle (ENG-STR-1) | A second airfoil, propeller data, static margin |
| Shell and release | Atomic saves; bounded loaders survived 6,500 fuzzed inputs; flights and studies run off the GUI thread; 86 % branch coverage | Typed but uncommitted edits are lost on save or close (SHELL-01, high); disabled controls look enabled, focus is invisible and dark mode breaks links (SHELL-03…06); guides read from outside the package (SHELL-08); no licence or third-party notices (SHELL-02, fixed) | Packaged Windows build; first-run guidance; report export |
| Repository | Linear history; CI on Windows and Ubuntu | `main` holds one of four commits; version 0.3.0 has no tag (SHELL-22, partly fixed) | — |

## Market position

Condensed from the [market study](market-study.md), which gives each tool's price, licence, platforms, strengths, weaknesses and sources.

**What exists.** Four groups of tools, none of which connect:

- Single-discipline solvers that students already use: XFLR5 (marked abandoned after its final release in June 2026), flow5 (GPL since January 2026), AVL, XFOIL, OpenVSP/VSPAERO.
- Code-first research frameworks: RCAIDE, AeroSandbox, OpenConcept, NASA Aviary. Powerful, but driven by writing code, with batteries modelled from lookup tables.
- Commercial suites with capped student editions: Simulink/Simscape (student licences annual-only since January 2026), Dymola, Amesim (watermarked student edition), Capital Load Analyzer, AAA, RDS. Their examples rarely show test data.
- Closed calculators and planners: eCalc (stated accuracy ±10–15 %, a random 20 % of the database in the free demo), QGroundControl, Mission Planner, UgCS and DJI tools, which plan surveys in still air. Log viewers display flights but never score a model against them.

**What nobody does.**

- *Provenance.* No tool records whether a number is measured, derived, assumed or synthetic, or where it came from.
- *Coupling.* Aerodynamics tools ignore power, energy and heat; systems tools ignore the mission; planners ignore wind.
- *Validation.* Tools validate against other tools (NeuralFoil against XFOIL, Aviary against GASP/FLOPS). Nobody makes it easy to score a prediction against a measurement with one condition withheld.

**Why now.**

- The AIAA Design/Build/Fly 2026–27 rules score a "methodology for prediction of airplane performance (include capabilities and uncertainties)" and the comparison of test results with predictions. No common student tool supports either.
- Licences are unstable: perpetual MATLAB student licences ended, CEASIOMpy went proprietary, PIX4Dcapture Pro was retired and Gazebo Classic reached end of life. Educators want open, stable, offline tools.
- Engineers trust AI least for simulation set-up and V&V (16–17 % high trust, IoT Analytics, September 2026), and benchmarks show agents running cases they do not solve correctly. A tool that checks and explains numbers is the right partner for AI, not a competitor.
- Universities restrict cloud AI for controlled data, which favours offline tools.

**Principles.**

1. *Evidence first.* Every number carries its basis and source, every model states where it is valid, and every prediction can be scored against a measurement.
2. *Integrate rather than re-implement.* Import results from XFLR5/flow5, XFOIL/NeuralFoil, AVL, VSPAERO and autopilot logs with their tool version and validity range. Compete on evidence and coupling, not on solvers.
3. *Student-sized and offline.* One download, no account, no licence server, and it runs on a school laptop.
4. *Agents propose, Studio verifies.* Automation interfaces return fingerprints and evidence with every number.

## Phases

### Phase 1 — Trust and the comparison lab

In progress on `main`, which everyone works from since 13 December 2026. Done so far: all of 1.1, including saved scenario model parameters and result checks; from 1.3, the model fingerprint and reproduction report for repeated studies, tolerant bench-CSV import, exact physics regression values and the no-battery display; all of 1.4 (Reset, interpolation in log Reynolds number and log drag, flagged steep segments, a speed margin that keeps the wing's root inside the data, and yield, safety-factor and lateral-torsional buckling checks with sourced strengths); all of 1.5 (the explained throttle experiment with lateral channels and an optional wings-level hold, golden-value flight tests and replay seeking); from 1.6, typed edits are kept on save and close, names from files are shown as plain text, every label uses the interface font, disabled and focused controls are visible, outlines reach 3:1 contrast, every input has an accessible name, and the palette is complete and pinned to the light scheme. The shell also provides named workspace routing, contextual help, licence notices and local exception reporting. A follow-up review of these commits found 13 more issues, all now fixed. The [changelog](../CHANGELOG.md) lists each change.

**Systems uncertainty (1.2) is implemented.** The workspace displays sampled input ranges, outcome rankings and percentile bands. The outage example checks capacity sensitivity, censored depletion and the deterministic limit. [Worked example](uncertainty.md)

**Trainer flight** adds the Piper J-3 Cub alongside the Cessna 172P, with separate JSBSim trim and loading assumptions. The comparison applies the same throttle step at each model’s cruise speed and overlays the recorded response. [Trainer flight guide](trainer-flight.md)

**Private Windows distribution (1.7)** uses a versioned portable ZIP built and smoke-tested in GitHub Actions. The extracted build carries guides, examples and notices. The licence is all rights reserved (SHELL-02, ENG-LIC-1, fixed); public distribution awaits a commercial licence drafted by a lawyer. [Windows download guide](windows-download.md)

**Next implementation milestone** is the reconciliation report (3.3), built on prediction records. [Development handoff](next-steps.md)

Branch `claude/wip-flight-turn` is superseded: its work, checked and corrected, landed in f24d012 and 30d355f.

| Work | Why | How to check it |
| --- | --- | --- |
| **1.1 Steering comparison lab.** Run every steering method against identical airspeed, starting geometry and wind. Show cross-track error over time beside the replay, with per-aircraft peak, RMS, final error, time outside a tolerance and settling time. Add a fourth, line-tracking method that steers back to its lane, CSV export, and versioned scenario files. | Flight guidance exercises need a way to score lane tracking. | Calm-air tracks coincide. At 35 m/s and a steady 6 m/s crosswind, heading hold drifts 540 m in 90 s, ideal correction stays on its line and gradual correction keeps 47.80 m. Every track agrees with an RK4 reference within 0.1 m. |
| **1.2 Evidence-weighted uncertainty.** Turn each input's evidence basis into an uncertainty, propagate it through the systems solver with a seeded Monte Carlo run, show 5–95 % bands, rank the assumptions that dominate each outcome and name the measurement that would narrow it. | Design/Build/Fly scores "capabilities and uncertainties"; NASA-STD-7009B asks for stated credibility; no competitor turns provenance into ranges. | Zero uncertainty reproduces the deterministic run; the same seed reproduces the bands exactly; battery capacity ranks first for time-to-empty in the outage example. |
| **1.3 Systems and study fixes.** A model fingerprint covering the catalogue, solver constants and version, checked by the re-runner (SC-01, SHELL-14); tolerant bench-CSV import (SC-03); exact physics regression values (SC-04); the no-battery display (SC-05) and smaller fixes. | Reproducible studies are the product's promise. | Each of the six physics mutations from the review now fails a test; a study re-run after a catalogue change is refused or flagged. |
| **1.4 Lab fixes.** Reset; interpolation in log Reynolds number and log drag (hold-out drag error falls from +39 % to +11 %); flagged steep segments; a stall margin; yield, safety factor and lateral-torsional buckling with sourced allowables. | Students rely on these numbers. | Regression tests for each finding; documented hold-out figures regenerated from code. |
| **1.5 Flight fixes.** Explain and instrument the default throttle experiment (heading, sideslip and track channels, optional wings-level hold), fix replay seeking, and pin trajectories and the wind sign. | The headline image shows an unexplained turn. | Golden-value tests: 15 kt hold-trim drifts east more than 300 m; the default case loses 255 ± 10 ft by 40 s. |
| **1.6 Shell.** Never lose typed edits; visible focus and disabled states; accessible names; a pinned light scheme; a page registry; a Help menu with About, licences and F1 guides; a crash dialog and log. | Accessibility and data safety. | A GUI test types without pressing Enter and saves; every input has an accessible name. |
| **1.7 Release groundwork.** PyInstaller workflow for a private Windows build with offline guides and third-party notices. `pyproject.toml` is done (installable with pip; version from `aerostudio.__version__`). Broader lint and coverage gates remain future work. | Students need a download that works on a clean machine. | The workflow checks the extracted executable on a Windows runner. Verify the download guide on a clean collaborator’s machine before a broader trial. |

### Phase 2 — Systems realism

**CG envelope and pitch inertia (2.4) is implemented.** Configuration displays live loading results against the synthetic airframe’s forward and aft limits. The loading bench reaches the aft boundary at 759 kg with a loaded pitch inertia of 2,235.6 kg·m². [Worked calculation and assumptions](mass-properties.md)

**Battery performance (2.2) is implemented.** The worksheet and time histories use four product-specific discharge profiles. The CSPower bench demonstrates the temperature effect at the published ten-hour rate. The evidence guide reports errors against manufacturer ratings withheld from the fits. Independent bench validation remains open under 3.4. [Battery evidence](battery-data.md)

**Electrical load analysis (2.1) is implemented.** The worked two-generator survey aircraft reproduces its hand-built load table, and the original single-generator example retains its transient results. [Electrical loads guide](electrical-loads.md)

**DC feeder (2.3) is implemented.** A selectable regulated branch calculates source and load current, loop voltage drop and conversion and copper losses from the branch inputs and equipment stations. The worked 12 V to 5 V case balances 12.00 W at the source, 9.52 W at the load, 2.38 W in conversion and 0.10 W in wiring. [Feeder example and assumptions](dc-feeder.md)

| Work | Why | How to check it |
| --- | --- | --- |
| **2.1 Teaching-grade electrical load analysis.** Loads per bus (main, essential), per flight phase (ground, engine start, taxi, take-off and climb, cruise, approach and landing, emergency) and per time band (5 s, 5 min, continuous). Normal, generator-failed and emergency states; priority load shedding; emergency battery endurance against a stated target; the AC 43.13-1B 80 % check labelled as a rule of thumb rather than a load analysis. Follows the ASTM F2490 and MIL-E-7016F structure. Requires project schema 2 with migration from schema 1. | Professional load-analysis tools are enterprise-only and many analyses still live in spreadsheets. Proportional sharing runs every load at the same fraction; shedding the 135 W survey sensor after an outage stretches battery time from 27.7 to 42.4 minutes, a core teaching point. | Version 1 projects open unchanged; a worked example matches a hand-built load table; the essential bus stays powered after any single source failure. |
| **2.2 Battery realism.** Capacity that depends on discharge rate (a Peukert fit to two datasheet points), temperature derating, optional PyBaMM cell models with their citations. | The bench example uses the 20-hour capacity for a 5-hour discharge: endurance falls from 5.95 h to 5.17 h and unserved energy rises by half (SC-02). | Reproduce the manufacturer rating checks in the battery data guide. |
| **2.3 Bus voltage, current and converter losses** for one selected branch, using station-based wiring voltage drop. | A regulated instrument draws different currents at the source and load. | Verify source current, load current, wire voltage drop and power balance against the hand calculation. |
| **2.4 CG envelope and pitch inertia** for the synthetic airframe. | A loading exercise needs quantified CG margin and pitch inertia about the loaded centre of gravity. | Check centred, boundary and out-of-envelope cases against independent mass, moment and parallel-axis calculations. |

### Phase 3 — Predict, test, reconcile

**Measured Battery Lab** exercises the prediction and reconciliation workflow on NASA cell RW3, using a fixed earlier trace and independent held-out discharges. The 50-cycle comparison yields +236 s cutoff-time error and 31.8 mV voltage RMSE. The lab accepts a CSV pair and exports both inputs and results as JSON and a one-page PDF. [Measured lab and evidence](measured-battery-lab.md)

**Prediction records (3.1) are implemented.** A record freezes the aircraft, ensemble settings, sampled input ranges and predicted bands with a SHA-256 of their canonical JSON. Measurements are appended and chained to that hash. Edits to the prediction or to earlier measurements are detected, and a record that fails verification opens read-only. Opening a record re-runs its ensemble; the outage example at 512 samples reproduces exactly. [Prediction records guide](prediction-records.md)

**Grader and lab bundles (3.5) are implemented.** `python -m aerostudio.grader assign` gives each student their own aircraft parameters, drawn from a seed and their ID, and `grade` re-runs their study bundles and prediction records headlessly. The report has one row per check with the expected value, the found value and the tolerance, and a summary has one row per student. The outage example gives three students 44, 44 and 2 checks: one passes, one has an edited peak temperature that is reported as a mismatch, and one is missing. Reconciliation bundles (with 3.3) are graded too, with one row each for the headless check's exit status, each condition's re-run and assigned parameters, and the bundle's statistics compared exactly: in the second example, a genuine three-condition bundle passes its 15 rows and one with an edited bias fails two. [Grader guide](grader.md)

**Measured data importers (3.2) are partly implemented.** Unit-annotated CSV recordings, such as bench and thrust-stand exports, GPX 1.0 and 1.1 tracks, and PX4 ULog and ArduPilot DataFlash flight logs import as datasets in canonical units. Each signal is labelled measured, estimated or commanded and keeps the column or field it came from, and each dataset records its file's name and SHA-256 and round-trips through JSON. The flight-log readers map GPS, battery, attitude, airspeed, outputs and setpoints through a curated table per format and list every other topic. The Measured Battery Lab reads unit-annotated bench recordings, and Survey flight compares a flight log with its plan. The round-trip tests use Studio's synthetic samples in `examples/measured/`, PX4's public `sample_px4_events.ulg` from pyulog's test data, checked against pyulog, and DataFlash logs that the tests write, because ArduPilot's logs are GPL. Consumed charge (A·h) and energy (W·h) are canonical units too, so the readers give PX4 `discharged_mah` and ArduPilot `BAT.CurrTot` and `EnrgTot` as estimated signals. What remains is the TecQuipment VDAS and Quanser readers, which wait for vendor sample files. [Measured data guide](measured-data.md)

**Reconciliation report (3.3): the core and the headless check are done; the workspace is next.** Each verified prediction record with measurements is one condition, and the latest measurement of each outcome counts. For each outcome the report gives bias, RMSE, the measurements inside the band and, from two scored conditions, the held-out error with one condition withheld; a statistic that floating point cannot hold is reported as not computed. It lists the inputs associated with the largest discrepancy, with any tied with the third, only when the re-run ensemble reproduces its record. It builds the HTML report and a bundle, which `python -m aerostudio.reconciliation bundle.zip` re-checks. A bundle, like a record, has no signature, so the check prints the report and prediction SHA-256s to compare with those handed in. The Reconciliation workspace, with predicted-versus-measured charts and PDF export, comes next.

**Validation datasets (3.4) are partly implemented.** The dataset registry, `aerostudio/data/registry.json`, records every bundled dataset: the UIUC E387 polars, the NASA RW3 discharges, the AGM ratings in `battery.py`, the equipment catalogue and the PX4 test log. Each entry gives its files with their SHA-256, source, terms, quantities with units, workspaces, the range it supports and its error on a withheld condition, and `python -m aerostudio.datasets` recomputes each error with the code the entry names. With the E387 run at Re 199,604 withheld, c_l at 4.15° is 0.67 % low and c_d 10.91 % high; RW3 step 945, predicted from step 3, reaches cutoff 235.99 s early with 31.8 mV RMSE. The tests require every file under `aerostudio/data/` and `tests/data/` to be registered, so each new dataset only adds an entry. The data still wait on the owner: the second UIUC airfoil on its terms review, battery runs at several loads and a controlled bench recording on recordings, the cantilever load–deflection series on a recording or a reviewed public series, and public flight logs on a real log with reviewed terms. Twelve workspaces have no measured comparison yet. [Dataset guide](datasets.md)

| Work | Why | How to check it |
| --- | --- | --- |
| **3.1 Prediction records.** Freeze a prediction with its uncertainty and configuration fingerprint before a test. | Prediction before testing is what makes a lab credible and what Design/Build/Fly scores. | A record cannot be edited after measurements are attached. |
| **3.2 Bring-your-own-data importers** with provenance: bench voltage, current and power; thrust stands; TecQuipment VDAS and Quanser exports; ArduPilot `.bin`, PX4 `.ulg` and GPX tracks. Label each signal measured, estimated or commanded. | Hardware vendors keep analysis in their own tools; log viewers never score a model. | Round-trip tests on public sample files. |
| **3.3 Reconciliation report.** Predicted-versus-measured plots, bias and RMSE with one condition withheld, and a differences-and-improvements table that maps to the Design/Build/Fly rubric, exported as HTML or PDF. | Students hand in reports; the rubric asks for exactly this. | A teammate reproduces every number in the report from the exported bundle. |
| **3.4 Validation datasets.** Extend the first measured battery lab with a controlled benchtop recording, a second UIUC airfoil, battery runs at several loads, a cantilever load–deflection series and public flight logs. The second airfoil waits for the maintainers to review its terms, and then needs a dataset registry recording each file's airfoil, terms and hash (ENG-AERO-7). | Every workspace needs at least one measured comparison. | Each dataset reports the error on a withheld condition and the range it supports. |
| **3.5 Grader and lab bundles.** Re-run submissions headlessly, check tolerances and give each student their own parameters. | Instructors cannot trust unsupervised reports. | Batch re-run of a class set with a mismatch report. |

### Phase 4 — Design loop

**Electric endurance chain (4.1) is implemented.** The Aerodynamics workspace flies the wing study's wing through a propeller, a motor, a controller and a pack of NASA RW3 18650 cells, and labels every step measured, model or assumed. Profile drag comes from the E387 tunnel data and the battery from the measured 1.00 A discharge. Induced drag is a lifting-line model, and the parasite drag, motor, controller, cell resistance and bay are assumed. In the default case the best endurance is 110.7 min at 11.5 m/s, the slowest speed the wing data reach, and the best range is 76.7 km at 12.0 m/s. The best-endurance speed is the least battery power, which a lightly loaded fixed-pitch propeller can move well away from the least power required. Measured propeller tables load in the UIUC format with their SHA-256. None is bundled until the UIUC host is allowed and its terms are reviewed, so the default propeller is assumed. [Equations, assumptions and limits](endurance.md)

**Static margin (4.2) is implemented.** Configuration shows the margin live as equipment moves, warns below 5 % MAC and reports an error when it is negative. A vortex lattice of the assumed wing and horizontal tail, in which the tail sees the wing's downwash, puts the neutral point at 3.615 m, so the margin is 29.3 % MAC at the forward CG limit and 6.3 % at the aft limit. The lattice reproduces a published swept-wing lattice to 0.04 % and the tail-volume estimate to 0.8 % MAC. Fuselage and propeller effects are ignored. [Method, validation and limitations](static-margin.md)

**Design-tool importers (4.3) are partly implemented.** **Import neutral point…** in Configuration reads AVL stability-derivative output and VSPAERO `.stab` files, each layout derived from the tool's source (AVL 3.32 `aoutput.f`, VSPAERO 7.2.2 `vspaero.C`), and keeps the tool version, run case, file hash and validity warnings. A length unit and the tool origin's station convert the imported neutral point to a station, and the static margin uses it beside Studio's lattice value: the AVL sample gives 3.580 m and 16.5 % MAC for the empty airframe, against 3.615 m and 17.8 %. **Import polar…** in the Aerodynamics workspace reads XFOIL polar save files and XFLR5 polar text exports, overlays them on the measured E387 polar as computed results, and reports the computed-minus-measured CL and CD differences (the samples differ by a mean of −0.026 in CL); the wing study still uses the tunnel data. flow5 polars, XFLR5 and flow5 stability exports and NeuralFoil remain open. [Formats, sources and worked example](design-tool-imports.md); [polar imports guide](polar-imports.md)

- **4.1 Electric endurance chain.** Drag polar, power required, measured propeller data from the UIUC database, motor and controller losses, battery and bay temperature, each step labelled measured or assumed. An evidence-graded alternative to closed calculators.
- **4.2 Static margin** from a lifting-line or vortex-lattice model, or a neutral point imported from AVL or flow5, updating as equipment moves.
- **4.3 Importers** for XFLR5/flow5, XFOIL/NeuralFoil, AVL and VSPAERO results, with tool version and validity range.
- **4.4 Survey quality.** Lawnmower missions with bank-limited turns, sensor footprint, sidelap and coverage gaps under wind, and energy per leg.

**Survey quality (4.4) is implemented.** The Survey flight workspace plans a lawnmower over a rectangle and flies it in the survey lab's wind fields. In the worked example, 5 lines 161.7 m apart need a skip pattern, because the turn radius is 110.4 m. In the steady 6 m/s crosswind, line tracking covers 100 % of the area, wind correction 63.25 % and heading hold 28.87 %. The line-tracking flight takes 9.20 min and 93.31 Wh, 14.69 Wh of it in turns, with assumed cruise power and induced-drag share. Scenario files keep the mission inputs, and **Compare with flight log…** anchors a measured log to the plan at a latitude and longitude and reports per-line cross-track error, coverage, gaps and sidelap from the logged track beside the simulated values. [Worked example and assumptions](survey-missions.md)

### Phase 5 — Ecosystem and AI

- **5.1 Agent-safe interface.** A headless command line and an MCP server exposing run, compare and evidence tools. Every answer carries a fingerprint and its evidence.
- **5.2 Grounded tutor (optional).** Answers only from Studio's equations, inspector text and evidence register, cites them, and works with a local model or the user's own key.
- **5.3 Interchange.** QGroundControl `.plan` and SITL wind and fault parameters; JSBSim aircraft export with per-coefficient provenance; FMI/FMU; SysML v2 text.

## Decisions for the owner

1. **Integration.** Done on 13 December 2026: `main` was fast-forwarded to e75715c, which holds Phase 1 and every earlier branch, and everyone now works from it. Still open: the v0.3.0 tag, proposed at 4711275.
2. **Release form.** An unsigned ZIP built by CI first; an installer and code signing later.

## Measures of progress

- Every workspace has at least one measured dataset with a withheld-condition error.
- Every deliberate solver change in the mutation list fails a test.
- A new user completes the steering comparison and the instrumentation study from the packaged build on a clean Windows machine in under 30 minutes.
- An exported study re-runs byte-for-byte on another machine, and a changed model is detected rather than silently accepted.

## Review log

Confirmed findings from the December 2026 review. An independent verifier reproduced each high and medium finding. The [full review](review-2026-12.md) gives the evidence, reproduction steps and verifier notes for all 53 findings, including the low-severity ones. Status changes as fixes land; each fixing commit names the ID. A [follow-up review](review-2026-12.md#follow-up-review-of-the-landed-commits) of the commits on this branch found 13 more issues, all now fixed.

| ID | Area | Severity | Finding | Status |
| --- | --- | --- | --- | --- |
| SHELL-01 | Configuration | High | Typed but unconfirmed inspector edits (spin boxes and name) are lost on Save, Save As or close, because the fields commit only on Enter or focus change. | Fixed in 32b4c54 |
| SC-01 | Trade studies | Medium | The study fingerprint covers the project file only: catalogue or solver changes go undetected, `studio_version` is not checked, and cosmetic edits (480 against 480.0, labels) trip it. | Fixed in 0fe863e and d4a8602 (an edit that changes no result is still refused, with the reason) |
| SC-03 | Trade studies | Medium | Bench-CSV import rejects `;` and tab delimiters, spaces after commas, trailing empty columns and comment lines with a misleading message, and silently drops extra fields. | Fixed in b0dac74 |
| SC-04 | Tests | Medium | Five of six deliberate physics changes (no charging, halved bay capacity, Euler step, unscaled heat, unscaled fan cooling, higher passive conductance) pass the suite. | Fixed in da1c979, b962dbe and c26b56c |
| SC-05 | Systems lab | Medium | With no battery connected the lab reports "Final charge 0.0 %" and draws a flat zero line. | Fixed in de1b720, 72fda7f and 1ef7bec |
| SC-10 | Trade studies | Medium | Tab-separated bench traces reject decimal commas, so Excel's Unicode Text export from German, French and other decimal-comma locales cannot be imported. | Fixed in 3a8c1f6 |
| SC-16 | Measured battery lab | Medium | The CSV import accepts only comma-separated UTF-8, so Excel's Unicode Text (tab-separated UTF-16) and the semicolon-separated CSV UTF-8 of decimal-comma locales are rejected with "Use a UTF-8, comma-separated CSV." A semicolon-separated file with the right column names is told that its header is wrong. | Fixed in 97534fe |
| SC-17 | Trade studies | Medium | A semicolon-separated bench trace reads a comma as the decimal mark but still reads a `.` in the same file as a decimal point, so `0,5` and `1.234` import as 0.5 and 1.234, although 1.234 there most likely means 1234. | Fixed in 160f070 |
| FS-1 | Cessna flight | Medium | The default throttle experiment enters an unexplained descending right turn (heading 31.7° and −256 ft at 40 s). | Fixed in f24d012 and 30d355f |
| FS-2, SHELL-07 | Replays | Medium | Clicking the timeline groove moves 10 ms; seeking during flight-replay playback snaps back. | Fixed in 61c132c |
| FS-3 | Tests | Medium | No golden-value JSBSim tests; a mirrored-wind change passes. | Fixed in db0809f |
| SHELL-02, ENG-LIC-1 | Release | Medium | No licence or third-party notices, although the build redistributes GPL-2.0 airfoil data and LGPL Qt and JSBSim libraries. | Fixed: LICENSE reserves all rights in Studio's own code, the bundled data and libraries keep their own licences, and a test pins the UIUC files and the Windows spec. The LGPL obligations of the frozen build still need a legal review before shipping |
| ENG-AERO-1 | Aerodynamics | Medium | Reset from level-lift mode leaves the angle of attack at 2.65°. | Fixed in 3ce6467 |
| ENG-AERO-2 | Aerodynamics | Medium | Straight-line interpolation in Reynolds number and drag biases drag high: holding out the Re 199,604 run gives +21.5 % mean drag error, and +39 % at 4.15°. | Fixed in 2d41312 |
| ENG-AERO-3 | Aerodynamics | Medium | Interpolation passes silently through the laminar-bubble jump at Re 59,885 (lift slope 0.258 per degree between 7.11° and 8.29°). | Fixed in 0a80f47 |
| ENG-AERO-4 | Aerodynamics | Medium | No stall margin: a 6.8 kg glider is accepted at CL 1.2097 against a data maximum of 1.2180. | Fixed in db6f3f0 |
| ENG-STR-1 | Structures | Medium | The cue says a beam "passes" when it is stressed beyond yield or deep enough to buckle sideways. | Fixed in 66dc88b |
| SHELL-03 | Theme | Medium | Disabled inputs look enabled. | Fixed in c4a2677 |
| SHELL-04 | Theme | Medium | Spin-box arrows are hidden, input borders reach 1.65:1 contrast and checkboxes are faint. | Fixed in c4a2677 |
| SHELL-05 | Accessibility | Medium | Buttons show no keyboard focus; 17 of 56 inputs lack accessible names. | Fixed in 90002e7 |
| SHELL-06 | Theme | Medium | The palette is partial, so Windows dark mode leaks into links and other roles. | Fixed in c4a2677 |
| SHELL-08 | Release | Medium | Guides read documents from outside the package, which breaks packaged builds. | Open: the private Windows build bundles the guides and examples (`tools/windows/studio.spec`), but a wheel or pip install still reads `docs/` from outside the package |
| SHELL-09 | Code | Medium | Five chart classes duplicate about 300 lines with inconsistent ticks. | Fixed: all eight charts share the axes in `aerostudio/charts.py`, with round ticks, axis titles with units, an empty state and theme colours; the Uncertainty band chart and the Measured battery discharge chart, which the lab's PDF report also draws, were the last two to move |
| SHELL-10 | Code | Medium | Workspaces are addressed by numeric page indices; `science.py` calls private model functions. | Fixed with named workspace routing, project-change notification and shared public bus and battery-flow functions. |
| SHELL-11 | CI | Medium | CI runs no lint, coverage or start-up smoke test. | Partly fixed: tests drive the real unsaved-changes, project-name and file-error dialogs. CI starts Studio from source on Windows and Ubuntu, lints with ruff's E4, E7, E9 and F rules and fails below 93 % line coverage on Ubuntu; the packaging workflow smoke-tests the Windows build. Open: whether to adopt ruff's formatter, which would reformat every file. |
| SHELL-23 | Shell | Medium | Quitting within about 30 s of a trainer flight can crash on exit: an idle thread-pool worker releases JSBSim's thread-local logger, which holds a Python object, after the interpreter has shut down. | Fixed in a4e4e22 |
| SHELL-24 | CI | Medium | A failing Ubuntu job cancels the Windows job, so Windows results go unreported. The crash backtrace step cannot run because gdb is not installed, and the contributor guides name a different test command from CI. | Fixed in e64341f |
| SC-02 | Systems model | Gap | Fixed nominal capacity in the original AGM bench. | Addressed in phase 2.2. The current bench uses rate-dependent capacity and the CSPower comparison adds model-specific temperature evidence. [Discharge curves and checks](battery-data.md) |
| SC-11 | DC feeder | Low | The CSV export gives no units: it writes `efficiency,0.8` while the panel shows 80 %, and it omits the copper resistivity and loop-length assumptions that the guide says it includes. | Fixed in c1a0b29 |
| SC-12 | DC feeder | Low | When no operating point exists, the message quotes the 0.284 mm² area for the 3 % drop budget instead of the collapse limit, R > V²/(4P), which is 0.0331 mm² in the worked case. | Fixed in c1a0b29 |
| SC-13 | Systems model | Low | Battery rate fits are documented as sorted by current but keep the declared order, so the Peukert exponents and fit range depend on how a profile lists its ratings. The shipped profiles list them in ascending current, so no result was affected. | Fixed in 5810693 |
| SC-14 | Tests | Low | Figures quoted in the guides and README were not pinned: the loading bench opened from its example file, the Measured Battery Lab instructor values (mean residuals and the residuals at 60, 100 and 115 min) and the profiled-battery steps in the electrical loads guide. | Fixed in 12464ca |
| ENG-LIC-2 | Measured battery lab | Low | The exported run JSON carries only the NASA URL, so a teammate who receives it cannot see the dataset's title, authors or institution. | Fixed in ff7f6ab |
| SC-15 | Systems model | Low | Above the highest fitted discharge current, battery capacity is held at the fitted endpoint rather than extrapolated, and an out-of-range warning is shown. The catalogue's assumed power caps allow 3.0, 5.0, 7.6 and 3.0 A at 12 V for the Victron 15, 25 and 38 Ah and CSPower CS12-15 packs, above their highest fitted currents of 2.6, 4.4, 6.8 and 2.48 A. Holding the endpoint can overstate capacity in that range. Whether to keep the hold, extend the last fitted segment or limit the current is a modelling choice for the maintainers. | Open |

Low-severity findings: negative-zero watts in readouts (SC-06, partly fixed: readouts that round to zero show 0, and the solver tolerance remains in `model.py`); validation errors without the installation's name, and faults scheduled after the run ends (SC-07, fixed); project overrides not marked in exported evidence (SC-08, fixed); file permissions on POSIX saves (SC-09, fixed); the wind direction label and accumulated time noise (FS-4, FS-5, both fixed); scenario files without a model version (FS-6, fixed with backward-compatible result checks); pooled survey metrics and the playhead reset on rebuild (FS-7, fixed); an unguarded arcsine for winds near airspeed (FS-8, fixed); survey test gaps (FS-9, fixed); the aspect-ratio boundary, the out-of-range polar and CSV provenance (ENG-AERO-5, ENG-AERO-6, ENG-AERO-8, all fixed; a cl–cd polar view is a possible follow-up); loader errors (ENG-AERO-7, partly fixed: the loader reads the run count from the file's header, names the problem in every malformed input, refuses return sweeps, and Studio starts without the data; the dataset registry is in (3.4, part 1), and a second airfoil dataset waits for the maintainers' review of its terms); lab test gaps (ENG-TEST-1, fixed); beam baseline and export, and the structures inputs that shadowed Qt methods (ENG-STR-2, ENG-STR-3, both fixed); attribute names that shadow Qt methods (SHELL-16, fixed); and shell items SHELL-12 to SHELL-22, including a stale README screenshot (SHELL-12, fixed), the unbundled Inter font (SHELL-13, fixed), a trade-study worker that could leave its panel stuck, and worker tracebacks that the windowed build lost (SHELL-15, fixed), user labels rendered as markup (SHELL-17, fixed), workspace names that drifted between the UI, tooltips and docs (SHELL-19, fixed), a trade-study results table that showed about four of up to 64 rows (SHELL-20, fixed), survey scenarios and projects that shared `.json` and a project error with no hint (SHELL-21, fixed) and the missing v0.3.0 tag (SHELL-22, partly fixed: the naming and screenshot rules are in AGENTS.md and CONTRIBUTING.md; the tag, `main` and release rules remain with the owner).
