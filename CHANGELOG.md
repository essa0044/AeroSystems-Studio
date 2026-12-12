# Changelog

Notable changes to AeroSystems Studio. Finding IDs such as SHELL-01 refer to the [December 2026 code review](docs/review-2026-12.md).

## Unreleased

Work on branch `claude/roadmap-phase-1`, which builds on `codex/engineering-workbench` (version 0.3.0).

### Added

- Added discharge-rate models for the 15, 25 and 38 Ah Victron Super Cycle packs and a CSPower CS12-15 temperature bench. The electrical load worksheet shows the source of each endurance estimate. The systems solver uses the same pack behavior over time and the study export records its battery evidence. [Worked example and rating checks](docs/battery-data.md)
- **Electrical loads** compares normal operation, any single source failure and emergency battery power across flight phases and load durations. The project saves equipment schedules and an endurance target in schema 2. Existing aircraft and exported studies can still be opened. [Two-generator example and hand calculation](docs/electrical-loads.md)
- **Systems uncertainty** propagates assumed uniform input ranges through the existing electrical and thermal solver. A seeded ensemble shows pointwise 5th, 50th and 95th percentiles and ranks inputs for each scalar outcome. Depletion counts distinguish packs that emptied during the scenario from those still charged. [Worked example and assumptions](docs/uncertainty.md)
- Workspace subscribers now receive edits through a shared project-change signal. The equation inspector and simulation both use the same public bus-state and battery-flow calculations (SHELL-10).
- Saved survey scenarios record the Studio and wind-model versions, integration step, steering parameters and peak and RMS cross-track errors for the active run and pinned baseline. Reopening checks the recorded values against a fresh run (FS-6).
- The Help menu provides F1 workspace guides, installed Studio, JSBSim and Qt versions, and offline third-party notices. Desktop exception reports include a local log and a traceback.
- Sidebar navigation, the startup workspace option, guide selection and workspace actions use a shared registry of named workspaces (SHELL-10).

- **Steering comparison in Survey flight.** Tick *Compare all steering methods* to fly every method with the same airspeed, starting geometry and wind. The map draws every track. A cross-track error chart shows the lane tolerance as a band with dotted edges, drawn with at least 3:1 contrast; click the chart to move the playhead. A table gives each aircraft's peak, RMS and final error, time outside the tolerance and settling time. A method counts as settled only once its error stays inside the tolerance for 16 s to the end of the run, or for a full 180 s cycle in variable wind. The comparison exports to CSV with units in the column names.
- **Line tracking**, a fourth steering method. It aims at its lane 150 m ahead and turns at no more than 3°/s.
- **Lateral flight channels and a wings-level hold** for the Cessna flight model. Each sample records sideslip, ground track and the aileron command, and each run records the lateral CG. An optional proportional-integral hold keeps the wings level with the ailerons, so that the throttle reduction can be studied without its turn. The Cessna flight workspace offers it as *Hold wings level*, plots heading, ground track, sideslip and aileron command, and adds the lateral CG and the new channels to the CSV. The case note and the physics inspector explain why the default case turns right: trim holds right aileron against the propeller's torque reaction and the left-seat pilot, and the torque falls with power (FS-1).
- **Documentation:** the [roadmap](docs/roadmap.md), the [market study](docs/market-study.md) and the [code review](docs/review-2026-12.md), including a follow-up review of this branch's commits.

### Fixed

- Values typed in the Configuration inspector are kept when you save or close without pressing Enter (SHELL-01).
- The Systems lab shows battery charge as not applicable when no battery is connected, instead of 0.0 % (SC-05). The charge chart names any run it leaves out, and a connected battery with no capacity is described as such.
- Reset in the Aerodynamics lab restores every wing input after level-lift mode (ENG-AERO-1).
- Clicking a replay timeline jumps a twentieth of the run, at least one second, instead of 10 ms. A seek during flight-replay playback is kept (FS-2, SHELL-07).
- Survey cases whose wind reaches the airspeed are rejected with an explanation instead of failing inside the solver (FS-8).
- Survey flight keeps the playhead when the case changes (part of FS-7).
- Each steering method has one name in the selector, the chart legends, the comparison table, Model details and the CSV export. The error chart moves its line-style key to the title row when the chart is too narrow to show it after the method names.
- While comparing steering methods, the telemetry and the full-run summary name the method they describe. The map legend explains the solid and dashed lines and wraps to a second row on narrow windows, and the disabled **Pin baseline** button says why it is disabled.
- Repeating an exported study refuses when equipment ratings, solver constants or the solver version have changed since the export, and names any changed rating. It notes when the study came from another Studio version or predates this check. Renaming a part or writing 480 as 480.0 does not change the new model fingerprint. When the extracted `cases.csv` is present, the runner reports the largest difference between the repeated and exported results. A refused aircraft file is explained: the runner says when it differs only in names, IDs or number formatting, and otherwise names any changed rating (SC-01, SHELL-14).
- Bench traces import with semicolon or tab delimiters, decimal commas in semicolon-separated files, spaces after delimiters, comment lines, and Excel's trailing empty columns and rows and UTF-16 Unicode Text format. A rejected trace names the problem: the header row found, the line and value that is not a number, or how to save a file in another encoding. A row with more values than the header is rejected; a comma-separated file with decimal commas used to import `0,5,20,3` as 0 min and 5 °C (SC-03).
- The structures lab checks strength. Each material carries a sourced yield or proof stress and shear modulus: 5052-H32 160 MPa, 304 205 MPa and POM-C 67 MPa. The lab reports the safety factor against yield and checks lateral-torsional buckling for deep, narrow sections. The cue no longer says a beam passes when it yields or would twist sideways; it flags margins below 1.5 and names the failure modes it does not check (ENG-STR-1).
- Buttons show a visible ring when they have keyboard focus. Every input on every workspace has an accessible name for screen readers: field captions name their controls, and controls without a caption are named directly (SHELL-05).
- Disabled inputs look disabled, with muted text, a tinted field and muted arrows (SHELL-03). Spin boxes show their up and down arrows again, and combo boxes get a matching drop-down. Input outlines reach 3.2:1 contrast instead of 1.65:1, and checkbox outlines 4.0:1 instead of 1.85:1 (SHELL-04). The theme sets every palette role in every colour group and pins the light colour scheme, so Windows dark mode no longer turns links pale cyan on white (SHELL-06).
- The airfoil lab checks the root of the rectangular wing, which carries the most lift, against the end of the lift data. Prandtl's lifting line puts the root's local lift coefficient at 1.06 to 1.17 times the wing's, depending on aspect ratio. Level-lift mode refuses a mass that would take the root beyond the data and states how much the wing can carry. A new Speed margin reading, a dashed limit line on the lift plot and a warning when an evaluated angle exceeds the limit show the margin. The inspector gives the lifting-line span efficiencies for induced drag and lift slope, and the CSV export adds the root section's lift coefficient (ENG-AERO-4).
- The airfoil lab interpolates between Reynolds-number runs in log Reynolds number, and drag in log space, instead of along straight lines. Holding out the Re 199,604 run, the mean drag error falls from +21.5% to +6.7%, and the documented hold-out point's drag error from +39.2% to +10.9%. Lab results between the bundled runs change accordingly (ENG-AERO-2).
- The airfoil lab shades angle ranges where lift or drag changes too fast between measured angles to interpolate, such as the laminar-bubble jump at Re 59,885 between 7.11° and 8.29°. An operating point inside one, such as a small glider's level-lift solution at 7.57°, is reported with a warning instead of as a normal solution, and the CSV export marks it (ENG-AERO-3).
- The Cessna flight's wind control reads "kt from 270°" instead of "kt east", which read like the aviation convention for a wind from the east (FS-4).
- Cessna flight samples have exact whole-second times. They used to accumulate 1/60 s steps, giving times such as 6.9999999999999805 in the CSV (FS-5).
- A misspelt evidence status in the component catalogue now stops the catalogue loading, instead of silently skipping the rule that manufacturer and derived values cite a source (part of SC-04).
- Survey and Cessna flight readouts never show a negative zero such as -0.0 m or -0 ft/min, and a heading just west of north reads 000.0° instead of 360.0°.
- Names and IDs read from project files are shown as plain text, never interpreted as markup, in labels, confirmations, tooltips and error messages (SHELL-17).
- When Inter is not installed, the application uses the first installed interface font instead of an arbitrary fallback. Labels painted in the 3D view, the replays and the charts follow the same font (SHELL-13).

### Tests

- Exact regression values pin the systems solver: bay temperatures, a battery refill time, a battery power limit and the figures quoted in the README and guides. Each of eight deliberate physics changes now fails a test; five of six used to pass. A table of 23 malformed project files checks that each is rejected with a reason (SC-04).
- Golden values from JSBSim 1.3.3 pin the Cessna flights: the default throttle reduction's height loss, heading, bank and drift at 40 s; a straight, level 90 s with trim held; and the eastward drift in a 15 kt wind. A wind applied in the opposite direction, or a trim of the longitudinal axis only, now fails a test; the first used to pass (FS-3).
- The suite grows from 63 to 155 tests. New tests include an independent Runge–Kutta check of every steering method, GUI tests that type without pressing Enter, and checks on rendered charts for note placement, legend fit and contrast.

### Known issues

- With `python -X faulthandler`, the test process reports an access violation on a native thread after the suite has finished and reported OK. The exit code is 0, and the same happens at 4711275, before this branch.
