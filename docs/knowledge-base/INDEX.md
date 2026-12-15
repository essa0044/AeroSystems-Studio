# AeroSystems Studio knowledge base: INDEX (read first)

This is a token-efficient map of the code for people and their Codex/Claude agents. It describes code and formats. Plans, task status and review findings stay in the team's own documents, which this KB links to and does not copy: [next steps](../next-steps.md), [roadmap and review log](../roadmap.md), [code review](../review-2026-12.md), [changelog](../../CHANGELOG.md).

## Build meta
| Key | Value |
| --- | --- |
| Built from | `claude/phase1-stabilisation` @ `372bbee7d69e6ca79497cc7ea1f97e7bc2696ccd` (2026-12-13) |
| Verified at build | 340 tests OK, start-up smoke OK, ruff clean (tests.md §6) |
| Refreshed | 2026-12-13: cards updated for ENG-STR-2, ENG-STR-3, ENG-TEST-1, SHELL-16, SHELL-09, FS-7, FS-9, SC-06, SHELL-19, SHELL-12, SHELL-22, SHELL-15, SHELL-20, SHELL-02, ENG-LIC-1, SC-09, SC-08, SC-07 and SHELL-21; 465 tests OK, ruff clean, 96% coverage 2026-12-14: static margin (4.2): stability card, wing and tail constants, model/editor/science anchors; 506 tests OK, ruff clean.; 2026-12-14: measured_data and measured_import cards (3.2, part 1); 2026-12-14: reconciliation card (3.3 core and headless check), predictions anchors, atomic_file and studies users; 609 tests OK, ruff clean, 96% coverage; 2026-12-14: polar_import card (4.3, part 2); 648 tests OK; stability_import card, schema 4, editor, science and model anchors (4.3, part 1); 2026-12-14: flight_logs card and measured_import anchors (3.2, part 2); 638 tests OK, ruff clean; 2026-12-14: charge and energy units (A·h, W·h) in measured_data, flight_logs anchors, polar_import source pins, pyproject.toml and test_packaging (1.7); 656 tests OK, ruff clean; 2026-12-14: datasets card, registry data, domain §8 and test_datasets (3.4, part 1); 681 tests OK, ruff clean; 2026-12-14: grader card for reconciliation bundles (3.5 with 3.3) and the reconciliation card's users; 690 tests OK, ruff clean; 2026-12-14: imported polar as section data (4.1 with 4.3): aero_lab and endurance cards, Aerodynamics row, wing-polar and endurance exports, tests; 2026-12-14: thrust-stand fit (4.1 with 3.2): endurance and measured_import cards, Aerodynamics row, endurance export, examples, tests; 696 tests OK, ruff clean; 2026-12-14: Reconciliation workspace (3.3, part B): reconciliation_panel card, workspace table, worker row and pasted-space gotcha, check_bundle `reruns=`, window, workspaces and guides anchors, reconciliation-bundle concept; 738 tests OK, ruff clean, 96% coverage; 2026-12-14: `Check.conditions` and `Check.reruns` for the grader (3.3 with 3.5), reconciliation and reconciliation_panel anchors; 776 tests OK, ruff clean, 96% coverage; 2026-12-14: resources card (SHELL-08), guides, window and pyproject facts and anchors, Open project order, test_resources, the CI `wheel` job and the 94% coverage floor; 791 tests OK, ruff clean, 96% coverage; 2026-12-15: grader card for the re-run reasons from `Check.reruns` and the records from `Check.conditions` (3.5 with 3.3), every anchor on its Key line, the reconciliation card's users (the `Check` and `Rerun` fields the grader reads) and test_grader; 797 tests OK, ruff clean, 96% coverage; 2026-12-15: mission_export card (5.3, first part: QGroundControl plan and SITL wind export), measured_import's `lat_lon()` with every anchor on its Key line, survey_panel's Export QGroundControl plan and SITL wind… with every anchor on its row and on ui.md's survey lines, the survey and survey_mission cards' users, test_mission_export; 813 tests OK on Windows and Ubuntu, start-up smoke OK, ruff clean, 96% coverage; 2026-12-15: mission_export card after review: ArduPlane's home is where it arms, SITL starts at the anchor with `--custom-location`, and opening the plan sets QGroundControl's offline cruise speed, firmware and vehicle class; 813 tests OK on Windows and Ubuntu, start-up smoke OK, ruff clean, 96% coverage |
| Root files | `pyproject.toml` (setuptools; version from `aerostudio.__version__`; lower bounds for `requirements.txt`'s pins; `aerosystems-studio` GUI script at `aerostudio.__main__:main`; the wheel also carries `docs/*.md` and `examples/` as the data packages `aerostudio._docs` and `aerostudio._examples` and LICENSE in `.dist-info/licenses`, which `aerostudio/resources.py` reads, SHELL-08; checked by `tests/test_packaging.py` and the CI `wheel` job), `LICENSE` (all rights reserved; third-party data and libraries keep their own licences) |
| Files | INDEX.md, [BOARD.md](BOARD.md) (who is doing what), modules.md, domain.md, ui.md, tests.md, graph_semantic.json (hand-edited), kg.py. `graph.json` is generated and not committed |
| Branches | On `main`, which every session works from since 13 December 2026 and which holds all earlier branches' work. Read the live board with `git show origin/main:docs/knowledge-base/BOARD.md` |

## Rules for agents
- **Read INDEX.md before exploring the repo.** Then open only the anchored lines you need. Anchors are `path:line symbol()`; if a line has drifted, search for the symbol or run `python docs/knowledge-base/kg.py query <symbol>`.
- **Before starting, check [BOARD.md](BOARD.md) and claim your task there.**
- Follow [AGENTS.md](../../AGENTS.md) and the [next-steps workflow](../next-steps.md#how-to-pick-up-a-task).
- **When a change makes a KB card wrong, update the card in the same commit.**
- Refresh procedure: run `git diff --stat <built-sha>..HEAD` (built SHA in the table above), update the affected cards and the build meta, then run `python docs/knowledge-base/kg.py build`. Edit `graph_semantic.json` by hand only for stable facts (concepts, roadmap items, docs, data, cross-module calls). After a refresh, run `build --strict`: it lists any semantic edge that points at a missing node and exits 1.
- Mark anything you inferred rather than read with "(inferred)".

The latest dataset checks include the second UIUC section and DMEGC multi-load discharges. Headless systems experiments are available from `aerostudio.lab_api` and `aerostudio.lab_mcp`. [Validation registry](../datasets.md) · [Systems interface](../lab-api.md) · [FMI DC feeder](../fmi-export.md) · [SysML snapshots](../sysml-export.md) · [Computed polar formats](../polar-imports.md) · [Static cantilever check](../cantilever-check.md)

## Project summary
AeroSystems Studio (`aerostudio/__init__.py:3 __version__`) is a Python 3.12 PySide6 desktop "evidence workbench" for civilian aircraft systems teaching: predict, test, reconcile. It has 16 workspaces (`aerostudio/workspaces.py:25 WORKSPACES`). They cover equipment configuration with CG/pitch inertia and a vortex-lattice static margin, an ideal-DC-bus electrical/thermal solver with faults (`model.simulate()`), electrical load analysis, a DC feeder, seeded Monte Carlo uncertainty, prediction records, reconciliation reports across test conditions, trade studies with bench-CSV comparison, a JSBSim trainer flight (C172P, J-3 Cub), a kinematic survey-steering lab with lawnmower survey missions (coverage, gaps and energy per leg), an E387 airfoil lab (UIUC data), a cantilever structures lab, and a NASA measured-battery lab. The code is about 42k lines of Python in 126 files, with numpy and jsbsim 1.3.3. For progress and next tasks, see [next steps](../next-steps.md) and the [roadmap](../roadmap.md).

## Commands (repo root, with the project environment active)
Setup is in [README → run from source](../../README.md#download-or-run-from-source) and [CONTRIBUTING.md](../../CONTRIBUTING.md#development-setup). Dev tools come from `python -m pip install -r requirements-dev.txt`.
| Task | Command |
| --- | --- |
| Run Studio | `python -m aerostudio [project.json] [--workspace KEY]` (KEY from `workspaces.py`, or `trainer`) |
| Full suite (as CI; about 25 s) | `python tests/run_desktop_suite.py` (CI adds `-X faulthandler` and `QT_QPA_PLATFORM=offscreen`) |
| One test module | `python -m unittest tests.test_model -v` |
| Start-up smoke | `python tests/startup_smoke.py` |
| README screenshots | `python tools/screenshots.py [--out DIR] [--only NAME ...] [--font-dir DIR]` (default `--out docs/`; CI artifact `readme-screenshots-windows`) |
| Lint (E4, E7, E9, F) | `python -m ruff check .` |
| Coverage (floor 94%) | `python -X faulthandler -m coverage run tests/run_desktop_suite.py` then `python -m coverage report` |
| Repeat an exported study | `python -m aerostudio.studies aircraft.json study.json out.zip` |
| Knowledge graph | `python docs/knowledge-base/kg.py query <text>` (builds graph.json if missing or stale) / `build` / `stats` |
Headless runs (agents, CI, servers) set `QT_QPA_PLATFORM=offscreen`. The `test_studies` CLI-rerun test starts the study CLI in the repo root, so it no longer depends on the working directory (tests.md §1). Pins: PySide6-Essentials 6.12.1, jsbsim 1.3.3, numpy 2.5.5 (`requirements.txt`); ruff 0.17.7 and coverage 7.18.0 (`requirements-dev.txt`).

## Project rules in brief (sources: AGENTS.md, CONTRIBUTING.md, docs/next-steps.md)
- **Placement:** configuration, systems calculations and project serialization live in `aerostudio/model.py`. Reference-aircraft integration lives in `aerostudio/flight.py`. Qt views consume the shared model.
- **Units:** every physical quantity carries a unit, including export column names (`_w`, `_wh`, `_min`, `_c`, `_m`, `_fraction`, `_mm2`…). Cite a source and state the assumptions for parameter changes.
- **Evidence:** every installed rating keeps its catalogue evidence (`manufacturer|derived|assumed|synthetic`). Update `docs/model-evidence.md` when a source or validity range changes. Keep `aerostudio/data/uiuc_e387/` with its upstream terms unchanged.
- **Version constants:** bump `SOLVER_VERSION` (`aerostudio/model.py:73`) when `simulate()` results change, and `ENSEMBLE_VERSION` (`aerostudio/uncertainty.py:18`) when `run_uncertainty()` results change for the same inputs and seed. Also `WIND_LAW_VERSION` (`aerostudio/survey.py:68`) for survey wind laws and `LAB_VERSION` (`aerostudio/measured_battery.py:16`) for the measured lab.
- **Compatibility:** supported files must keep loading (formats and versions: domain.md §7). Add regression cases when changing results, schema loading or fault timing (`tests/test_regression_values.py`).
- **Tests and workflow:** test first and see it fail; run the whole suite; for UI changes, exercise the control. Bookkeeping per commit (changelog, review-log status) and the branch to push to are in the [next-steps workflow](../next-steps.md#how-to-pick-up-a-task) and [CONTRIBUTING.md](../../CONTRIBUTING.md).

## Directory map
| Path | Contents |
| --- | --- |
| `aerostudio/` | 58 modules (incl. `__init__`, `__main__`). Pure models: model, catalogue, battery, battery_pool, load_analysis, dc_feeder, uncertainty, predictions, reconciliation, studies, grader, csv_import, atomic_file, flight, survey, survey_mission, mission_export, aero_lab, structures, measured_battery, measured_data, measured_import, flight_logs, stability, stability_import, polar_import, endurance, datasets; resources finds docs, examples and LICENSE. Qt: window, workspaces, `*_panel`, editor, experiments, architecture, viewport, flight_replay, science, charts, theme, guides, help_menu, crashes, home_panel |
| `aerostudio/data/` | `equipment.json` (30 catalogue entries, 16 sources). `measured-battery-reference.csv` (NASA RW3 runs 3, 5, 945). `uiuc_e387/` (E387C.DRG + GPL.TXT, MANIFEST.TXT, README03.TXT). `registry.json`: the dataset registry, with each bundled file's SHA-256, source, terms, range and withheld error (`datasets.py`, 3.4) |
| `aerostudio/assets/` | SVG arrows and check mark, home preview PNGs |
| `examples/` | Projects: survey-nominal (schema 1), survey-generator-outage (1), instrumentation-bench (1), two-bus-survey (2), battery-temperature-bench (2), cg-loading-bench (2). Survey scenario: survey-crosswind-comparison (survey schema 1). `measured/`: synthetic bench-discharge.csv, thrust-stand.csv, thrust-stand-sweep.csv (a full-throttle sweep for the endurance chain's thrust-stand fit) and survey-track.gpx for the measured-data importers, plus synthetic survey-mission-flown.gpx (default survey mission flown 3 m off the lines, with a gap) for Compare with flight log… `propellers/`: synthetic-12x8-uiuc-format.txt, a synthetic table in the UIUC propeller layout for trying **Load UIUC propeller file…** (not measured) `design-tools/`: self-authored AVL (`avl-synthetic-airframe.st`) and VSPAERO (`vspaero-synthetic-airframe.stab`) samples for **Import neutral point…** (4.3) Grader assignments: `assignment-outage.json` (study bundles and prediction records) and `assignment-reconciliation.json` (reconciliation bundles) |
| `tests/` | 62 `test_*.py` (813 unittest tests) + `run_desktop_suite.py` + `startup_smoke.py`. `data/pyulog/` holds PX4's BSD-3 sample log and its licence; every file under `data/` is in the dataset registry |
| `tools/` | `screenshots.py` renders the README screenshots from the real Studio window (offscreen, 1440×900 and 1440×1080) |
| `tools/windows/` | PyInstaller `studio.spec`, `studio_boot.py`, `package_smoke.py` (`--package-smoke`), pinned build requirements |
| `docs/` | User guides, `roadmap.md`, `next-steps.md`, `review-2026-12.md`, `market-study.md`, `model-evidence.md`, this KB |
| `.github/workflows/` | `check.yml` (suite and smoke on Windows and Ubuntu, plus the Windows-only `readme-screenshots-windows` artifact; lint and coverage job; the `wheel` job, which installs the wheel and opens every guide from it), `windows-package.yml`, `macos.yml` (the full suite on macos-latest, started by hand only) |

## Graph conventions (`kg.py`, `graph.json`)
Node ids: `mod:aerostudio.model`, `cls:aerostudio.model.Project`, `fn:aerostudio.model.simulate`, `fn:mod.Class.method`, `const:…`, `test:tests/test_x.py`, `doc:docs/x.md`, `data:path`, `item:SC-15` / `item:3.3`, `concept:…`. Edges: `imports` (module→module), `tests` (test→module), `calls`/`reads` (a module uses another module's function or class / constant; ast-derived at module level, plus hand-written function-level calls), `defines`, `implements` (code site → roadmap item or finding: the fix or defect location; status is in the roadmap log), `documents`, `writes` (function → file-format concept), `depends_on`, `blocks`.

## Routing table
| Task type | Read | Sections |
| --- | --- | --- |
| Status, priorities, what to do next | [next-steps.md](../next-steps.md), [roadmap.md](../roadmap.md) | "Next tasks, in order"; review log |
| Systems solver, faults, batteries | domain.md, modules.md | domain §1–3, §9; cards model, battery, battery_pool; tests.md §3 |
| Uncertainty, prediction records, reconciliation | domain.md, modules.md, ui.md | domain §4, §7; cards uncertainty, predictions, reconciliation, reconciliation_panel, studies; ui §2, §4 |
| Flight (JSBSim), survey steering or survey missions | domain.md, ui.md, modules.md | domain §5–6; ui §2, §4 (flight worker); cards survey, survey_mission (incl. flight-log comparison and scenario mission inputs), mission_export (QGroundControl plan and SITL wind) |
| Aero, structures, measured-battery labs, electric endurance | domain.md, modules.md, [endurance.md](../endurance.md) | domain §8; cards aero_lab, endurance, structures, measured_battery |
| Importing bench, thrust-stand, GPS files or PX4 and ArduPilot flight logs | modules.md, [measured-data.md](../measured-data.md) | cards measured_data, measured_import, flight_logs |
| Bundled datasets: hashes, terms, supported range, withheld errors | modules.md, [datasets.md](../datasets.md) | card datasets; domain §8; tests.md §3 (test_datasets) |
| Static margin, neutral point (vortex lattice, or imported from AVL or VSPAERO); XFOIL and XFLR5 polar import | domain.md, modules.md, [static-margin.md](../static-margin.md), [design-tool-imports.md](../design-tool-imports.md), [polar-imports.md](../polar-imports.md) | domain §1 (assumed wing and tail, imported neutral point), §7 (schema 4); cards stability, stability_import; tests.md §3 |
| Project file, schema or export change | domain.md | §7, §7.1; rules "Compatibility" above |
| New or changed workspace, panel, dialog | ui.md, modules.md | ui §1–5; table "Qt shell and panels" |
| Charts | ui.md, modules.md | ui §3; cards charts, theme |
| Tests, CI, coverage | tests.md | all |
| Guides, examples or LICENSE in a wheel or the Windows build | modules.md, tests.md | card resources; table row guides; tests.md §4 (`wheel` job) |
| Who uses symbol X | `python docs/knowledge-base/kg.py query X` | incoming `calls`/`reads`/`tests` edges |
