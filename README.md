# AeroSystems Studio

A desktop workbench for civilian aircraft experiments. Configure aircraft equipment, explore the electrical and thermal calculations, watch a Cessna 172P cruise response, or compare the paths of survey aircraft flying in wind.

## Next steps

**Working on Studio?** Start new work from branch `claude/roadmap-phase-1`. The [next-steps page](docs/next-steps.md) lists the tasks in order, with each one's problem, files and checks, and explains how to pick one up.

Open **Project → Open project** and choose `examples/battery-temperature-bench.json`. In **Electrical loads**, change the ambient temperature from 25 °C to 0 °C. At 16.56 W, the CSPower CS12-15 estimate falls from 10 hours to 8.5 hours. Change the installed load in **Configuration** or run the same case in **Systems lab** to see how quickly the pack empties. The next systems milestone covers bus voltage, current and conversion losses. [Discharge data and equations](docs/battery-data.md) · [Next steps](docs/next-steps.md)

The [roadmap](docs/roadmap.md) sets out the market position, the phased plan and a log of confirmed review findings with their status. It draws on a [market study](docs/market-study.md) of 69 tools and a [code review](docs/review-2026-12.md) of version 0.3.0. The [changelog](CHANGELOG.md) lists what has changed since. The near-term milestones are:

| Priority | Work | How to check it |
| --- | --- | --- |
| 1 · Validate one complete experiment | Record a discharge and temperature trace on a benchtop instrumentation setup. Publish the recording with consent, equipment settings, units, sensor locations and measurement uncertainty. | A teammate can import the raw CSV, reproduce the error metrics from the exported study, and identify which operating conditions the comparison covers. |
| 2 · Compare flight algorithms side by side · **done** | **Compare all steering methods** in Survey flight runs every method, including the new line-tracking method, against identical airspeed, starting geometry and wind, with cross-track error over time beside the replay. | Covered by `tests/test_survey.py`: calm-air tracks coincide; at 35 m/s and a steady 6 m/s crosswind heading hold drifts 540 m in 90 s and ideal correction stays on its line; every method agrees with a Runge-Kutta reference within 0.1 m. |
| 3 · Expand measured datasets | Add a second airfoil with documented tunnel conditions, battery discharge curves at several loads and a measured cantilever load–deflection series. Keep original units, reuse terms and uncertainty with each dataset. | Withhold one condition per dataset, report prediction errors and plot the range where interpolation is supported. Track gaps in the [model evidence register](docs/model-evidence.md). |
| 4 · Prepare a student release | Package a versioned Windows build and walk a new user through the flight comparison and instrumentation study on a clean machine. | The user can identify the aircraft, inspect an equation, find a source and rerun a teammate’s exported case using the documented steps. |

## Engineering workspaces

- **Electrical loads** shows which equipment stays powered in each flight phase. Open the two-generator survey example and try losing either generator, losing the battery, or shedding the main bus on emergency power. Each load's demand, served power, shed power and shortfall are visible in watts. [Worked example and equations](docs/electrical-loads.md)
- **Uncertainty** samples equipment and bay ratings using ranges tied to their evidence. Replay a study with the same seed, inspect the middle 90% of predictions, and see which measurement could narrow an outcome. The included generator-outage example compares the distribution with a hand-calculated battery depletion time. [Worked uncertainty experiment](docs/uncertainty.md)
- **Equipment library** lets you search civilian avionics, sensors, fans, storage and power sources. Select a field to see its value, unit, source and operating condition. One click installs the equipment in the current aircraft. [Catalogue guide](docs/component-data.md)
- **Trade studies** runs a matrix of ambient temperatures and fault times. Compare histories, inspect the exact case, find when limits are crossed, import a bench CSV and export the complete experiment for a teammate. [Worked instrumentation-bench example](docs/workbench-guide.md)
- **Aerodynamics** combines a standard-atmosphere model with 76 measured lift and drag points across five wind-tunnel runs. Explore an Eppler E387 section, solve for level lift, and export a force estimate within the data envelope. [Measurements, terms and interpolation accuracy](docs/aerodynamics-data.md)
- **Structures** uses a manual tip mass or an installed component on a laboratory cantilever. Explore the effects of section depth, material stiffness and self-weight on deflection and root stress. The lab reports the safety factor against each material's sourced yield stress and checks deep, narrow sections for lateral-torsional buckling. [Material data and reference case](docs/structures-data.md)

Press **F1** for the current workspace’s guide. The **Help** menu also lists installed versions and opens the [third-party notices](docs/third-party-notices.md). For the evidence behind the workspaces, see the [model evidence register](docs/model-evidence.md) and [user feedback behind the workspaces](docs/research-notes.md).

![Airfoil laboratory showing measured E387 lift coefficients and the interpolated wing estimate](docs/airfoil-lab.png)

## Run locally

On **Windows**, install 64-bit Python 3.12 with the Python launcher, then double-click **Launch Studio.cmd** in this folder.

On **Linux**, install Python 3.12 with venv support and run these commands from the repository root.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m aerostudio
```

Initial dependency installation requires internet access. Once installed, the workspaces run offline. To open directly in a flying view, use `python -m aerostudio --workspace cessna` or `python -m aerostudio --workspace survey` in the project environment.

## Watch and compare flights

**Cessna flight** opens a cruise replay from JSBSim. Watch the aircraft's attitude and ground track, then scrub to a sample to read altitude, airspeed and vertical speed. Change the throttle experiment, eastward wind or baggage load and run it again. With the controls held at their trim positions, the throttle reduction rolls and yaws the aircraft into a gentle right turn, because trim holds right aileron against the propeller's torque reaction; tick **Hold wings level** to remove the turn and compare the two runs. The model explanation gives dynamic pressure using the recorded air density and true airspeed. [JSBSim reference manual](https://jsbsim-team.github.io/jsbsim-reference-manual/)

![Cessna 172P replay with track inset and sampled flight telemetry](docs/cessna-replay.png)

**Survey flight** opens an animated transect. Try this comparison:

1. Select **Heading hold**, **Line abreast**, and **Steady crosswind**. Pin the run as a baseline.
2. Select **Wind correction**. The aircraft point into the wind and stay on the planned lines. With 35 m/s airspeed and a 6 m/s eastward wind, heading hold drifts 540 m in 90 s. **Gradual wind correction** takes time to turn and retains some of that early drift.
3. Switch to **Sheared crosswind** and **Heading hold**. Select each aircraft in the telemetry panel. The eastward wind increases across the lanes, so the two aircraft experience different drift and their spacing changes. **Model details** shows east and north velocities using the selected aircraft’s heading, airspeed and local wind.
4. Switch back to **Steady crosswind**, then tick **Compare all steering methods**. Before looking, predict which method ends closest to its lane and which spends least time outside a 10 m tolerance. The chart plots cross-track error against time for every method, and the table lists peak, RMS and final error, time outside the tolerance and settling time. A method counts as settled once its error stays inside the tolerance for 16 s to the end of the run, or for a full 180 s cycle in variable wind; until then the table says *Unconfirmed*. **Line tracking** steers back towards its lane, so it swings about 6 m past the lane and settles within about 15 s. Gradual correction cancels the wind but keeps the 47.8 m it drifted while turning. Click the chart to move the replay, change the tolerance, or export every sample with **Export comparison CSV**.

**Scenario → Save survey scenario** saves the active settings, pinned baseline, Studio version, survey model parameters, and the expected peak and RMS cross-track errors in metres. Opening a scenario recomputes its results and flags differences. Older scenarios still open. Open the [example comparison](examples/survey-crosswind-comparison.json) from **Scenario → Open survey scenario**. Aircraft projects and survey scenarios use separate JSON formats.

## Try a generator outage

1. Open the default survey aircraft. Select an installation on the 3D aircraft or in the architecture view. The default configuration draws 390 W from a 900 W generator and carries a 180 Wh battery.
2. Run a 45-minute systems experiment with the fault set to **None**. Select **Pin run as baseline**.
3. Set the fault to **Generator outage** at minute 15 and run again. Compare the battery charge and unserved demand traces. The battery supplies the 390 W load until about minute 42.7. The remaining demand totals 15 Wh.
4. Disconnect the survey sensor in the designer and repeat the outage. Its mass stays aboard, while the connected load and battery drain decrease. Export the current and baseline time histories to CSV to inspect the differences.

The [nominal configuration](examples/survey-nominal.json) and [generator outage configuration](examples/survey-generator-outage.json) are ready to open under **Project → Open project**. In the systems lab, **Snapshots → Save last run configuration** saves the inputs used for the last completed run, even after further edits. A collaborator can open that JSON or choose **Snapshots → Load configuration as baseline** to reproduce it with the same version of Studio.

Choose **Explore this run** or click a time on the results chart. The inspector opens the completed configuration and lets you move between **Overview**, **Engineering**, and **Equations**. At the outage in the default project, 180 Wh divided by 390 W gives about 27.7 minutes of battery operation. The same inspector can explain the next temperature sample. In Configuration and Architecture, **Explore model** explains the current mass or electrical budget. [Background on centre of gravity](https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/center-of-gravity/)

## What the models represent

| Workspace | Behavior and assumptions |
| --- | --- |
| Aircraft design | Orbit and zoom the 3D aircraft, add or remove equipment, and edit its station, mass, power demand and bus connection. Adjust generator output and rated battery capacity per installation. Longitudinal CG includes the empty airframe and every installed component. Project JSON stores the configuration and systems scenario. |
| Electrical architecture | Sources, storage and loads share one ideal DC bus. The diagram shows nominal generation, connected demand, available margin and battery capacity. Select a node to edit the installation. |
| Systems experiments | Generators support demand first. Storage starts full and supplies the deficit up to its discharge limit. Loads share available power proportionally. The bay has one thermal mass, a fixed ambient temperature, and passive and fan cooling. Faults can remove generation or disable cooling from a chosen time. |
| Cessna flight | The JSBSim C172P trims for level cruise in still air. Installed equipment contributes one baggage mass of up to 54 kg at the C172P baggage station. An optional wind from 270° (toward the east) ramps in between 5 and 10 seconds. Controls stay at their trimmed positions unless the optional wings-level hold moves the ailerons. The solver runs at 60 Hz. The illustrative exterior follows recorded positions and attitudes between one-second samples. |
| Survey flight | Each aircraft flies its own northbound line in a horizontal plane at constant airspeed. Solo, line-abreast and staggered layouts specify starting geometry. Four steering methods and four wind fields drive ground motion. The gradual and line-tracking methods use an eight-second heading response; line tracking aims at its lane 150 m ahead and turns at no more than 3°/s. Samples are one second apart. Each aircraft samples its local wind at every integration step: one second for heading hold and the two correction methods, 0.25 s for line tracking. The model omits wake interactions, collision avoidance and aircraft-specific aerodynamics. [Background on relative velocity](https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/relative-velocity/) |

The original survey example uses synthetic airframe and equipment ratings. The expanded library includes manufacturer data, derived ratings and explicit installation assumptions. The generic design’s equipment stations determine its own CG. The C172P uses its upstream geometry, mass distribution and aerodynamic data. Independent aircraft-level validation is pending. [JSBSim C172P model](https://github.com/JSBSim-Team/jsbsim/blob/v1.3.3/aircraft/c172p/c172p.xml)

## Work together

Codex and Claude can edit separate clones of the same GitHub repository. Each contributor can develop a branch locally, then use a pull request for review and integration. [Collaboration guide](CONTRIBUTING.md)
