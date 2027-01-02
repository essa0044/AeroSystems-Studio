# AeroSystems Studio

Fly an aircraft, change it, and see what happens. Pick one of 43 models or build your own. The fleet includes gliders, airliners, a helicopter, a drone and airships. Stop the engines, stall it or fly it into a storm, then give it a bigger wing and try again.

![Aircraft in the Sandbox, one after another: a Cessna with its engine off, an airliner in a steep turn, a helicopter, a jet, an airship, and a flying boat in a storm](docs/sandbox.gif)

**Windows x64** · Read the [terms](LICENSE) and get [Studio 0.5.0](https://github.com/essa0044/AeroSystems-Studio/releases/tag/v0.5.0) for evaluation, teaching or learning. The Windows packages are **unsigned**. Download the [portable ZIP](https://github.com/essa0044/AeroSystems-Studio/releases/download/v0.5.0/AeroSystems-Studio-0.5.0-6822e171a965-windows-x64.zip) and [checksums](https://github.com/essa0044/AeroSystems-Studio/releases/download/v0.5.0/AeroSystems-Studio-0.5.0-6822e171a965-SHA256SUMS.txt) for **build 373**. Verify the SHA-256, extract the entire ZIP and open **AeroSystems Studio.exe**. [Download instructions](docs/windows-download.md)

This release includes the [Sandbox](docs/sandbox.md), [two-flight evidence checks](docs/matched-flight-validation.md) and [Method 3, ranked restarts](docs/design-sweeps.md#search-between-the-entered-bounds). **Build information.txt** should show build 373 and a commit starting with `6822e171a965`.

## In the first minute

1. Start Studio and select the green button, **Open the Sandbox**. You are behind a Cessna 172P in flight. Press **Cut the power**: it glides 8.5 times as far as it comes down.
2. Choose the **Boeing 747-400** in the list and press **Turn steeply**. The wing carries twice the weight of the aircraft, and the circle is 5.6 km across.
3. Go back to the Cessna and press **Stall it**. The wing gives up at 88 km/h. In **Change**, set **Wing area** to 200 %, then stall it again: now it flies down to 61 km/h.

![The Sandbox with an Airbus A320 in a steep turn, its readings below it, and the buttons that make something happen beside it](docs/sandbox.png)

[Keys, what each slider does, three lessons for a class and all aircraft](docs/sandbox.md)

The aircraft come with JSBSim, an open-source flight simulator. People made them from public data and estimates, and nobody has checked them against flight tests here. Use them to see what happens and why, and never to plan a real flight. [What to trust](docs/sandbox.md#what-to-trust)

## Go on from there

The rest of Studio is a workbench for small electric and survey aircraft: equipment and power, wings and batteries, survey flights in wind, and predictions that you test against measurements. What you change in the Sandbox stays there.

On **Home**, choose **Start two-flight test** to check a power prediction against two recorded AtlantikSolar flights. Freeze the prediction, fit it on the speed sweep and test it on the dawn flight. The [five offline labs](docs/university-labs.md) include [worked answers for instructors](docs/teaching-notes.md). The [first experiments](docs/first-experiments.md) also cover trainer flight, crosswind and battery temperature.

- **Electric aircraft design** lets you [search up to four input ranges](docs/design-sweeps.md#search-between-the-entered-bounds), inspect [uncertainty in your endurance estimate](docs/uncertainty.md#electric-endurance-bands) and [budget energy for the journey to and from a survey](docs/survey-missions.md#energy-over-the-whole-flight).
- **Measured Battery Lab** compares a prediction made from one NASA RW3 discharge with a separate measured discharge. In the post-cycling case it overpredicts time to the 3.20 V cutoff by 236 s and gives a 31.8 mV voltage RMSE. Export the recorded inputs and results as JSON and a one-page PDF. [Lab exercise and measurement provenance](docs/measured-battery-lab.md)
- **Trainer flight** runs the Cessna 172P and Piper J-3 Cub. Compare their response to the same throttle step at each aircraft's trimmed cruise speed, inspect the chart and switch replay aircraft. [Cruise assumptions and worked comparison](docs/trainer-flight.md)
- **DC feeder** calculates voltage, current and losses for a selected regulated branch. In the worked example a 12 V source supplies 1.00 A, while the 5 V instrument draws 1.904 A and the converter input sees 11.90 V. [Worked feeder balance and equations](docs/dc-feeder.md)

The **Reconciliation** workspace, roadmap milestone 3.3, compares measurements with predictions across test conditions and exports a report that a teammate can re-check. [Next steps](docs/next-steps.md) · [Roadmap](docs/roadmap.md) · [Changelog](CHANGELOG.md)

The headless systems interface runs the same electrical and thermal model as the desktop. Use the JSON CLI or local MCP server to run a project, compare two projects, or inspect evidence. [Commands and example](docs/lab-api.md)

## Engineering workspaces

- **Configuration** shows how moving installed equipment shifts the synthetic aircraft’s centre of gravity and changes its pitch inertia. Open the loading bench and move the 69 kg test mass from 6.45 m to 7.55 m. The loaded CG goes from exactly on the aft limit to 0.100 m beyond it. [Loading bench project](examples/cg-loading-bench.json) · [Equations and assumptions](docs/mass-properties.md) The static margin updates live as equipment moves, from a vortex lattice of the wing and tail or a neutral point read with **Import neutral point…** from AVL or VSPAERO. [Static margin](docs/static-margin.md) · [Design-tool imports](docs/design-tool-imports.md)
- **Electrical loads** shows which equipment stays powered in each flight phase. Open the two-generator survey example and try losing either generator, losing the battery, or shedding the main bus on emergency power. Each load's demand, served power, shed power and shortfall are visible in watts. [Worked example and equations](docs/electrical-loads.md)
- **Uncertainty** samples equipment and bay ratings using ranges tied to their evidence. Replay a study with the same seed, inspect the middle 90% of predictions, and see which measurement could narrow an outcome. The included generator-outage example compares the distribution with a hand-calculated battery depletion time. [Worked uncertainty experiment](docs/uncertainty.md)
- **Predictions** freezes an uncertainty ensemble before a test: the aircraft, settings, input ranges and predicted bands, with a SHA-256 you can submit to an instructor. Attach measured values afterwards and see whether each falls inside its 5th–95th percentile band. Opening a record re-runs the ensemble to check that it reproduces. [Record and compare a prediction](docs/prediction-records.md)
- **Reconciliation** compares measurements with predictions across test conditions, one prediction record for each. For each outcome it reports bias, RMSE and the held-out RMSE with one condition withheld, plots predicted medians against measured values and, for the condition with the largest discrepancy, names the inputs its ensemble associates most with the predicted outcome. Write an explanation and a planned improvement for each outcome, then export a bundle that `python -m aerostudio.reconciliation` re-checks, and the report as HTML or PDF. [Build and check a reconciliation report](docs/reconciliation-report.md)
- **Instructor** gives each student their own aircraft values from an assignment and a roster, then re-runs and checks the study bundles, prediction records and reconciliation bundles they hand in. Its report and summary are the ones `python -m aerostudio.grader` writes ([guide](docs/grader.md#in-studio-the-instructor-workspace)).
- **Equipment library** lets you search civilian avionics, sensors, fans, storage and power sources. Select a field to see its value, unit, source and operating condition. One click installs the equipment in the current aircraft. [Catalogue guide](docs/component-data.md)
- **Trade studies** runs a matrix of ambient temperatures and fault times. Compare histories, inspect the exact case, find when limits are crossed, import a bench CSV and export the complete experiment for a teammate. [Worked instrumentation-bench example](docs/workbench-guide.md)
- **Aerodynamics** combines a standard-atmosphere model with 76 measured lift and drag points across five wind-tunnel runs. Explore an Eppler E387 section, solve for level lift, and export a force estimate within the data envelope. [Measurements, terms and interpolation accuracy](docs/aerodynamics-data.md) The endurance chain flies the wing through a propeller, motor, controller and measured cells, labelling each step measured, model or assumed: the default measured APC case lasts 114.5 min at 11.5 m/s. The flight power check compares its battery power with your own flight log and [measures the battery that flew](docs/flight-power.md#the-battery-in-the-flight), so that another flight tests the endurance too. It also shows [four measured flights](docs/flight-power.md#measured-flights) of two documented aircraft. **Import polar…** overlays an XFOIL or XFLR5 polar on the tunnel data. [Endurance chain](docs/endurance.md) · [Polar imports](docs/polar-imports.md)
- **[Optimise](docs/design-sweeps.md#optimise-under-limits)** in Aerodynamics searches a grid of designs and airspeeds for the best endurance, range, mass or pack power under [motor and controller limits](docs/endurance.md#motor-and-controller-limits), pack current, bay temperature, mass and range requirements.
- **[Shared electric aircraft](docs/shared-aircraft.md)** connects a design or sweep winner to equipment in Configuration and prices a survey mission with the resulting mass and power demand.
- **[Engineering reports](docs/engineering-report.md)** capture the design and flight evidence in offline HTML. Aerodynamics also supports [OpenVSP geometry](docs/openvsp-geometry.md), [withheld propulsion checks](docs/drive-validation.md) and [headless experiment replay](docs/lab-api.md).
- **Two-flight test** in Aerodynamics freezes a prediction, fits the extra drag area on one flight and scores the original and calibrated predictions on another. [Save and reopen an experiment](docs/flight-power.md#save-and-reopen-an-experiment) or [try two AtlantikSolar flights](docs/flight-power.md#test-a-prediction-on-a-second-flight).
- **Structures** uses a manual tip mass or an installed component on a laboratory cantilever. Explore the effects of section depth, material stiffness and self-weight on deflection and root stress. The lab reports the safety factor against each material's sourced yield stress and checks deep, narrow sections for lateral-torsional buckling. [Material data and reference case](docs/structures-data.md)

**Guide**, beside a page's title, or **F1** says what the page is for and how to get a first result ([Workspace guide](docs/workspaces.md)). **Help → Ask the guides…** answers a question with excerpts copied from 28 of Studio’s guides, each with a link to its section, without a network or a language model ([Ask the guides](docs/tutor.md)). If you set up the optional tutor, which needs Ollama, a language model on your computer also explains the excerpts. The **Help** menu also lists installed versions and opens the [third-party notices](docs/third-party-notices.md). For the evidence behind the workspaces, see the [model evidence register](docs/model-evidence.md) and [user feedback behind the workspaces](docs/research-notes.md).

![Aerodynamics with measured E387 lift coefficients and the interpolated wing estimate](docs/airfoil-lab.png)

## Download or run from source

For Windows x64, choose **-windows-x64.zip** and the SHA-256 list from the same version on [GitHub Releases](https://github.com/essa0044/AeroSystems-Studio/releases). The separate **-library-sources.zip** provides [the matching third-party code and notices](docs/third-party-notices.md#library-sources-and-replacement). Verify the checksum before extracting the files. The Windows builds are unsigned. [Download and installation guide](docs/windows-download.md)

The [licence](LICENSE) permits free evaluation, teaching and learning with the published Windows packages. Commercial work beyond evaluation, redistribution and installation on an institution’s shared or managed computers require a separate written agreement.

For authorised managed installations, the installer deploys Studio to Program Files for all users. [Deploy Studio in a managed lab](docs/lab-deployment.md)

To run from source on **Windows**, install 64-bit Python 3.12 with the Python launcher, then double-click **Launch Studio.cmd** in this folder.

On **Linux**, install Python 3.12 with venv support and run these commands from the repository root.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m aerostudio
```

Initial dependency installation requires internet access. Once installed, the workspaces run offline. To open directly in a flying view, use `python -m aerostudio --workspace sandbox`, `trainer` or `survey` in the project environment.

The first time Studio starts, however you installed it, its Home page asks whether to set up the tutor. This step is optional. The tutor needs [Ollama](https://ollama.com), which you install yourself, and a model such as `qwen3:1.7b`. Select **Not now** to use Studio without it, and change your answer later in **Help → Set up the tutor…**. [Set up the tutor](docs/tutor.md#set-up-the-tutor)

## Watch and compare flights

**Trainer flight** opens a cruise replay from JSBSim. Select the Cessna 172P or Piper J-3 Cub, change the cruise settings and run the flight. Scrub to a sample to read altitude, airspeed, attitude and vertical speed. **Compare both aircraft** drops both models’ throttle commands 15 percentage points from their respective trim settings. To isolate the Cessna's turn in a separate run, open **Altitude, speed, wind and loading**, tick **Hold wings level** and overlay the previous run. [Trainer flight guide](docs/trainer-flight.md)

![Cessna 172P replay with track inset and sampled flight telemetry](docs/cessna-replay.png)

**Survey flight** opens an animated transect. Try this comparison:

1. In the **Steering** step, select **Heading hold**, **Line abreast**, and **Steady crosswind**. Choose **Pin baseline**.
2. Select **Wind correction**. The aircraft point into the wind and stay on the planned lines. With 35 m/s airspeed and a 6 m/s eastward wind, heading hold drifts 540 m in 90 s. **Gradual wind correction** takes time to turn and retains some of that early drift.
3. Switch to **Sheared crosswind** and **Heading hold**. Open **Flight telemetry** and select each aircraft. The eastward wind increases across the lanes, so the two aircraft experience different drift and their spacing changes. **Sources and method** shows east and north velocities using the selected aircraft’s heading, airspeed and local wind.
4. Switch back to **Steady crosswind**, then tick **Compare all steering methods**. Before looking, predict which method ends closest to its lane and which spends least time outside a 10 m tolerance. The chart plots cross-track error against time for every method, and the table lists peak, RMS and final error, time outside the tolerance and settling time. A method counts as settled once its error stays inside the tolerance for 16 s to the end of the run, or for a full 180 s cycle in variable wind; until then the table says *Unconfirmed*. **Line tracking** steers back towards its lane, so it swings about 6 m past the lane and settles within about 15 s. Gradual correction cancels the wind but keeps the 47.8 m it drifted while turning. Click the chart to move the replay, change the tolerance, or export every sample with **Export comparison CSV**.

The **Mission** step plans a lawnmower survey over a rectangle with bank-limited turns, sensor footprint, sidelap and energy per leg, and flies it in the lab's wind. Under **Use your own data**, **Compare with flight log…** places a measured GPX, ULog or DataFlash track on the plan and reports cross-track error and coverage per line. [Survey missions](docs/survey-missions.md)

**Scenario → Save survey scenario** saves the active settings, pinned baseline, Studio version, survey model parameters, and the expected peak and RMS cross-track errors in metres. Opening a scenario recomputes its results and flags differences. Older scenarios still open. Open the [example comparison](examples/survey-crosswind-comparison.json) from **Scenario → Open survey scenario**. Aircraft projects and survey scenarios use separate JSON formats.

## Try a generator outage

1. Open the default survey aircraft. Select an installation on the 3D aircraft or in the architecture view. The default configuration draws 390 W from a 900 W generator and carries a 180 Wh battery.
2. Run a 45-minute systems experiment with the fault set to **None**. Select **Pin baseline**.
3. Set the fault to **Generator outage** at minute 15 and run again. Compare the battery charge and unserved demand traces. The battery supplies the 390 W load until about minute 42.7. The remaining demand totals 15 Wh.
4. Disconnect the survey sensor in the designer and repeat the outage. Its mass stays aboard, while the connected load and battery drain decrease. Export the current and baseline time histories to CSV to inspect the differences.

The [nominal configuration](examples/survey-nominal.json) and [generator outage configuration](examples/survey-generator-outage.json) are ready to open under **Project → Open project**. In the systems lab, **Compare with a saved configuration** holds **Save last run configuration…**, which saves the inputs used for the last completed run, even after further edits. A collaborator can open that JSON or choose **Load configuration as baseline…** there to reproduce it with the same version of Studio.

Click a time on the results chart, or open **Sources and method** and choose **Explore this run**. The inspector opens the completed configuration and lets you move between **Overview**, **Engineering**, and **Equations**. At the outage in the default project, 180 Wh divided by 390 W gives about 27.7 minutes of battery operation. The same inspector can explain the next temperature sample. In Configuration and Architecture, **Explore model** explains the current mass or electrical budget. [Background on centre of gravity](https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/center-of-gravity/)

## What the models represent

| Workspace | Behavior and assumptions |
| --- | --- |
| Sandbox | JSBSim flies 43 aircraft whose models its community made from public data, estimates and guesses. Studio adds the autopilot, the experiments and the changes. A flight starts in steady flight. Extra load, and the push that more power or drag gives, act at the centre of gravity. A larger wing scales all forces and moments of the air and weighs nothing. The ground is flat and the wind is the same everywhere. Turbulence follows MIL-F-8785C from a fixed seed, so the same flight can be repeated. Nothing breaks in the air. No model has been checked against flight tests here. [Sandbox guide](docs/sandbox.md) |
| Configuration | Orbit and zoom the 3D aircraft, add or remove equipment, and edit its station, mass, power demand and bus connection. Adjust generator output and rated battery capacity per installation. Longitudinal CG includes the empty airframe and every installed component. Project JSON stores the configuration and systems scenario. |
| Architecture | The system-wide power budget uses an ideal DC bus. The dedicated feeder worksheet models a selected load’s regulated supply, wire resistance and conversion losses. |
| Systems lab | Generators support demand first. Storage starts full and supplies the deficit up to its discharge limit. Loads share available power proportionally. The bay has one thermal mass, a fixed ambient temperature, and passive and fan cooling. Faults can remove generation or disable cooling from a chosen time. |
| Trainer flight | JSBSim trims each trainer for level cruise within its own speed and altitude range. The Cessna supports an optional baggage load and wings-level hold. The Cub flies with its standard pilot and fuel. The solver runs at 60 Hz and the illustrative exterior follows recorded positions and attitudes between one-second samples. |
| Measured battery | Interpolate an earlier measured discharge of one cell and compare it with a held-out trace over their shared elapsed time. The lab shows voltage residuals and cutoff-time error under the specified 1 A load. |
| Reconciliation | Each verified prediction record with measurements is one test condition, and records of the same aircraft and scenario are refused. The latest measurement of each outcome in each record counts. An error is the predicted median minus the value the student typed, in the outcome's unit. Bias, RMSE and the held-out RMSE use only correctly rounded operations, so a bundle's numbers recompute exactly. Bands are ensemble percentiles under assumed input ranges, not confidence intervals. |
| Instructor | A submission passes when it reproduces under the student's assigned values within the assignment's tolerances. Studio re-runs it and runs nothing it contains. The parameter checks do not show which cases a study ran, and interpreting the results is left to the instructor. |
| Survey flight | Each aircraft flies its own northbound line in a horizontal plane at constant airspeed. Solo, line-abreast and staggered layouts specify starting geometry. Four steering methods and four wind fields drive ground motion. The gradual and line-tracking methods use an eight-second heading response; line tracking aims at its lane 150 m ahead and turns at no more than 3°/s. Samples are one second apart. Each aircraft samples its local wind at every integration step: one second for heading hold and the two correction methods, 0.25 s for line tracking. The model omits wake interactions, collision avoidance and aircraft-specific aerodynamics. [Background on relative velocity](https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/relative-velocity/) |

The original survey example uses synthetic airframe and equipment ratings. The expanded library includes manufacturer data, derived ratings and explicit installation assumptions. The generic design’s equipment stations determine its own CG. Each trainer uses the geometry, loading and aerodynamic data of its upstream model. Independent aircraft-level validation is pending. [Trainer model sources](docs/trainer-flight.md)

## Work together

Codex and Claude can edit separate clones of the same GitHub repository. Each contributor can develop a branch locally, then use a pull request for review and integration. [Collaboration guide](CONTRIBUTING.md)
