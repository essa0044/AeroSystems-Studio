# Survey missions: coverage, gaps and energy (roadmap item 4.4)

The **Survey mission** section of the **Survey flight** workspace plans a lawnmower survey over a rectangle. It flies the plan in one of the survey lab's wind fields with one of its steering methods. It then measures where the camera's swaths covered the ground, where they left gaps, and what each leg cost in time and energy.

- Model: `aerostudio/survey_mission.py` (`plan_mission()`, `fly_mission()`, `legs_csv()`, `read_legs_csv()`).
- Lines reuse `aerostudio/survey.py` through `survey.lane_velocity()` and `survey.wind_mps()`. The lane experiment's results and `WIND_LAW_VERSION` are unchanged.
- Panel: the Survey mission section of `aerostudio/survey_panel.py`, below the lane experiment's telemetry.
- Tests: `tests/test_survey_mission.py` (model) and `MissionPanelTests` in `tests/test_survey_panel.py`.

## Use it

1. Open **Survey flight** and scroll to **Survey mission**.
2. Set the area, the camera, the aircraft, the wind field and the steering method used on the lines. The line under the inputs shows the plan as soon as an input changes: footprint, line spacing, turn radius, number of lines, flight pattern, line length and turn power. If the model refuses a plan, the same line says why in plain words, and **Fly mission** is disabled. For example, 20 m above ground over an area 2,000 m across with 80 % sidelap gives "This plan needs 430 lines; the limit is 60. Fly higher, widen the field of view, lower the sidelap or narrow the area." Each spin box stops at the model's own limits.
3. Press **Fly mission**. The summary gives coverage, gap area, the largest connected gap, the achieved sidelap, and total time, ground distance and energy, split between lines and turns.
4. The plan view shows the area, the planned lines (dashed), the flown lines and turns, covered ground in teal and gaps in coral. Line numbers sit below the area's start edge. **Show the whole flight** widens the view to the run-ins and turns. The map keeps one scale on both axes, and a block of cells that holds any gap is drawn as gap, so a small gap stays visible on a small map.
5. The legs table lists each line and turn with its direction, ground speed, distance, time, mean power, energy and peak cross-track error, followed by a **Total** row. **Export legs CSV…** saves the legs. The columns are listed [below](#csv-columns).

Changing any input clears the flight, so the summary, table and CSV always match the inputs shown.

## The model

The mission frame measures *across* from the area's left edge, facing the first line's heading, and *along* from its start edge. The area's centre sits at the survey lab's origin, so its wind fields apply unchanged.

**Plan.**
- Footprint across the track on flat ground: F = 2 h tan(FOV / 2).
- Line spacing: s = F (1 − sidelap). The lines are centred across the area, so the outer swaths reach both edges.
- Coordinated level turn at the bank limit: R = V² / (g tan φmax), with g = 9.80665 m/s².
- If s ≥ 2R, the lines are flown in order and joined by U-turns: a quarter circle, a straight of s − 2R and a quarter circle.
- If s < 2R, a U-turn to the next line would have to be tighter than R. The lines are flown out of order, k = ⌈2R / s⌉ apart, so every turn spans at least 2R. This is a skip pattern: ascending passes over every k-th line, or a racetrack between the two halves of the area for 2k to 3k − 2 lines.
- With fewer than 2k lines no order keeps every turn 2R wide. The lines are then joined by bulb turns at radius R.
- Each line runs past the area by a capture margin of F / 2, where the camera still records, and then by a camera-off run-in of 20 s at the airspeed. The run-in lets the steering settle after a turn.

**Fly.**
- Each line is flown with a survey-lab steering method (heading hold, wind correction, gradual wind correction or line tracking) in its wind field, with the lab's one-second Heun step and 0.25 s substeps for line tracking.
- The aircraft enters a line where the turn left it, heading along the line.
- Turns are flown at the bank limit in the air mass. The heading and the air-relative path follow exact circles, and the wind's drift is added with 0.25 s steps, which gives a trochoidal ground track.
- The camera records only on the lines, between the capture margins. Its footprint is a segment of width F across the aircraft's heading, so a crab angle turns it against the track.

**Coverage.**
- The area is divided into square cells of 1 m or F / 20, whichever is smaller. A very large area takes larger cells, up to F / 10, to stay under four million cells.
- A cell is covered when its centre lies in the region a captured footprint sweeps.
- The gap area is the total of the uncovered cells. The largest gap is the largest 4-connected group of them.
- Achieved sidelap compares neighbouring swaths row by row: their overlap divided by F. It is negative where they leave a gap between them.

**Energy.**
- Energy is E = P t.
- Lines and the straight parts of turns use the cruise power.
- Arcs at the bank limit use P = P_cruise (1 + kᵢ (n² − 1)), with load factor n = 1 / cos φmax. At the same airspeed, lift and so induced drag grow with n, while the rest of the drag does not. kᵢ is the induced share of cruise drag.
- Cruise power and kᵢ are labelled *assumed* in the panel: they are inputs, not data of a particular aircraft.

## Worked example

The inputs are the panel's defaults:
- area 800 m across by 1,000 m along, with the first line heading 000° true;
- camera 200 m above ground, with a 60° cross-track field of view and 30 % sidelap;
- true airspeed 25 m/s and a 30° bank limit;
- steady crosswind (6 m/s toward east) with line tracking;
- cruise power 600 W and kᵢ = 0.4, both assumed.

Every number below was printed by `fly_mission()` for these inputs, and the formulas reproduce them by hand.

**Plan.**

| Quantity | Formula | Value |
| --- | --- | --- |
| Footprint F | 2 · 200 · tan 30° | 230.9 m |
| Line spacing s | 230.9 · (1 − 0.30) | 161.7 m |
| Turn radius R | 25² / (9.80665 · tan 30°) | 110.4 m, so 2R = 220.8 m |
| Pattern | s < 2R, k = ⌈220.8 / 161.7⌉ | skip pattern, every 2 lines |
| Lines | ⌈(800 − 230.9) / 161.7⌉ + 1 | 5, centred 76.7, 238.3, 400.0, 561.7 and 723.3 m from the left edge |
| Flight order | | 1, 3, 5, 2, 4. U-turns span 323.3, 323.3, 485.0 and 323.3 m, each at least 2R |
| Line length | 1,000 + 2 · (115.5 + 500) | 2,230.9 m: a 115.5 m capture margin and a 500 m run-in at each end |
| Turn power | n = 1 / cos 30° = 1.1547; 600 · (1 + 0.4 · (n² − 1)) | 680.0 W |

**Legs** (steady crosswind, line tracking):

| Leg | Kind | Line | Direction | Ground speed (m/s) | Distance (m) | Time (s) | Mean power (W) | Energy (Wh) | Peak cross-track (m) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Line | 1 | 000° | 24.27 | 2,233.8 | 92.05 | 600.0 | 15.342 | 24.2 |
| 2 | Turn | 3 | U-turn right | 29.31 | 558.1 | 19.04 | 662.8 | 3.505 | |
| 3 | Line | 3 | 180° | 23.97 | 2,282.6 | 95.25 | 600.0 | 15.874 | 124.7 |
| 4 | Turn | 5 | U-turn left | 29.31 | 557.8 | 19.03 | 662.8 | 3.503 | |
| 5 | Line | 5 | 000° | 23.97 | 2,282.4 | 95.24 | 600.0 | 15.873 | 124.6 |
| 6 | Turn | 2 | U-turn left | 20.26 | 473.7 | 23.38 | 643.8 | 4.182 | |
| 7 | Line | 2 | 180° | 23.87 | 2,242.3 | 93.95 | 600.0 | 15.658 | 157.0 |
| 8 | Turn | 4 | U-turn left | 29.31 | 557.7 | 19.03 | 662.8 | 3.502 | |
| 9 | Line | 4 | 000° | 23.97 | 2,282.2 | 95.22 | 600.0 | 15.870 | 124.3 |
| **Total** | | | 5 lines, 4 turns | 24.40 | 13,470.7 | 552.18 | 608.3 | 93.310 | 157.0 |

The legs can be checked by hand:
- **Line 1** starts on the line and crabs about 13.9° into the wind, so it moves along at 25 · cos 13.9° ≈ 24.27 m/s. Its energy is 600 W · 92.05 s / 3,600 = 15.342 Wh.
- **The first turn** starts from that crab heading, so it turns through about 193.9°: 14.94 s of arc at 680 W, then 102.5 m of straight (4.10 s) at 600 W. That gives 3.505 Wh in 19.04 s, a mean of 662.8 W.
- **The longer turn to line 2** flies its 264 m straight into the wind, so its mean ground speed falls to 20.26 m/s.
- **The other lines** start up to 157 m off their centre lines, because each turn drifts with the wind. Line tracking brings them back during the 500 m run-in.
- **Totals:** 78.617 Wh on the lines plus 14.693 Wh in the turns is 93.310 Wh, which is also the sum of the nine legs. The flight takes 552.18 s, or 9.20 min.

**Coverage and steering.** These runs fly the same plan:

| Wind and steering | Coverage | Gap area | Largest gap | Achieved sidelap, min / mean | Time | Energy |
| --- | --- | --- | --- | --- | --- | --- |
| Calm, line tracking | 100.0 % | 0 m² | 0 m² | 30.0 % / 30.0 % | 524.55 s | 88.658 Wh |
| Steady crosswind, line tracking | 100.0 % | 0 m² | 0 m² | 15.7 % / 27.6 % | 552.18 s | 93.310 Wh |
| Steady crosswind, wind correction | 63.25 % | 294,000 m² | 210,000 m² | −131.2 % / 3.0 % | 542.30 s | 91.665 Wh |
| Steady crosswind, heading hold | 28.87 % | 569,040 m² | 340,120 m² | −926.3 % / −109.3 % | 524.55 s | 88.658 Wh |

- **Calm air** gives exactly the planned 30 % sidelap.
- **Line tracking** steers back to each line before the camera starts, so it keeps full coverage. The crab turns the footprint and the lines do not all settle at the same offset, which costs sidelap: the minimum falls to 15.7 %.
- **Wind correction** cancels the drift on a line, but it never steers back. Each line therefore keeps the offset the previous turn's drift gave it, and the offsets add up from line to line.
- **Heading hold** also drifts on the lines: about 535 m sideways on each 89 s line. A negative sidelap means the neighbouring swaths are that share of a footprint apart.
- **Time and energy:** heading hold takes the same time as calm air, because a wind square to the lines does not change the speed along them.

**Head and tail winds.** Turn the lines to 090°, so that the same 6 m/s wind blows along them, and use heading hold on an area 200 m across (one line).
- At 090° the 2,230.94 m line takes 71.966 s, and L / (V + w) = 2,230.94 / 31 = 71.966 s.
- At 270° it takes 117.418 s, and L / (V − w) = 2,230.94 / 19 = 117.418 s.

The tests require agreement within 0.5 %.

## CSV columns

`leg_number`, `kind` (`Line` or `Turn`), `line_number` (the line flown, or the line a turn leads to), `direction` (a line's heading such as `090°`, or a turn such as `U-turn left`), `heading_deg`, `ground_speed_mps`, `ground_distance_m`, `time_s`, `mean_power_w`, `energy_wh` and `peak_cross_track_m` (empty for turns). Every physical column names its unit. Numbers keep every digit, so `read_legs_csv()` reads a file back to the same legs. Totals are sums of the columns.

## Assumptions and limits

- Flat ground. The camera points straight down, stabilised in roll and pitch but fixed in yaw. Only the cross-track footprint is modelled, so forward overlap along the line is not assessed.
- Constant true airspeed and height, and no roll dynamics: turns are flown at the bank limit from the first instant to the last.
- Turns are fixed manoeuvres in the air mass, with no guidance to the next line. Their drift is left for the line steering to remove, inside a camera-off run-in of 20 s at the airspeed. That is 2.5 of the steering's 8 s heading time constants, a teaching assumption like the lab's own steering constants. Linearised, line tracking's error decays inside an envelope exp(−t / 16 s) at any airspeed.
- Steering on lines uses the survey lab's methods and constants: 8 s heading response, 150 m lookahead and a 3°/s limit, with perfect knowledge of the local wind ([model evidence](model-evidence.md)).
- The wind fields are the lab's prescribed fields, centred on the area. A field whose peak is not below the airspeed is refused.
- The power figures are assumptions. Turn power follows only the induced-drag growth with n²; there is no propulsion, payload or battery model.
- At most 60 lines. Every input has the limits listed in `survey_mission.INPUT_RANGES`, which the panel's spin boxes share.
- Survey scenario files save the lane experiment only, not the mission inputs.

## What the tests check

`tests/test_survey_mission.py`:
- the turn radius equals V² / (g tan φ), the footprint 2h tan(FOV / 2) and the spacing F (1 − sidelap);
- the lines cover the whole width;
- spacing below 2R gives a skip pattern with no turn span below 2R and no flown turn tighter than R, and too few lines give bulb turns of radius R;
- calm air gives 100 % coverage and exactly the planned sidelap for any sidelap of 0 % or more;
- in the steady 6 m/s crosswind, line tracking keeps full coverage and heading hold opens gaps;
- head- and tailwind leg times are within 0.5 % of L / (V − w) and L / (V + w);
- the total energy equals the sum of the legs, and also the line energy plus the turn energy;
- a line reproduces the survey lab's lane sample by sample;
- the legs CSV round-trips, with units in its headers;
- bad inputs are refused with plain messages.

`MissionPanelTests` in `tests/test_survey_panel.py`:
- fly a mission from the panel and check the summary, the legs table with its Total row, the plan view and the CSV export;
- a changed input clears the flight;
- gaps are highlighted on the plan view, and the whole-flight view includes the run-ins;
- the spin boxes share the model's limits;
- an impossible plan explains itself and disables **Fly mission**;
- the section fits the narrowest page.
