# Survey missions: coverage, gaps and energy (roadmap item 4.4)

The **Mission** step of the **Survey flight** workspace plans a lawnmower survey over a rectangle. It flies the plan in one of the wind fields of the **Steering** step with one of its steering methods. It then measures where the camera's swaths covered the ground, where they left gaps, and what each leg cost in time and energy.

- Model: `aerostudio/survey_mission.py` (`plan_mission()`, `fly_mission()`, `legs_csv()`, `read_legs_csv()`).
- Lines reuse `aerostudio/survey.py` through `survey.lane_velocity()` and `survey.wind_mps()`. The lane experiment's results and `WIND_LAW_VERSION` are unchanged.
- Page: `_MissionSection` in `aerostudio/survey_panel.py`, the **Mission** step beside the lane experiment's **Steering** step.
- Flight logs: `compare_log()`, `plan_frame()`, `log_comparison_csv()` in the same module set a log's GPS fixes, read by `measured_import.import_file()`, beside the plan and the simulated flight ([below](#compare-with-a-flight-log)).
- Scenario files: `mission_settings()`, `mission_case_from_settings()` and `anchor_from_settings()` ([below](#scenario-files)).
- Export: `aerostudio/mission_export.py` (`plan_json()`, `sitl_wind_parameters()`) writes the plan for QGroundControl and the wind for ArduPilot SITL, with `measured_import.lat_lon()` for the positions ([below](#export-to-qgroundcontrol-and-sitl)).
- Energy from a design: `aerostudio/mission_energy.py` (`mission_energy()`, `energy_csv()`) prices the flown legs with the Electric endurance chain of the **Aerodynamics** workspace ([below](#energy-from-the-electric-endurance-chain), roadmap item 7.3).
- Tests: `tests/test_survey_mission.py` (model), `tests/test_mission_export.py` (export), `tests/test_mission_energy.py` (energy from a design) and `MissionPanelTests` in `tests/test_survey_panel.py`.

## Use it

1. Open **Survey flight** and choose the **Mission** step.
2. Set the area, the height, the airspeed, the wind field and the steering method used on the lines. **Camera, lines and turns** holds the line heading, the field of view, the sidelap and the bank limit. The map redraws the plan as soon as an input changes, and **Lines and turns** gives its number of lines and their spacing. Open that row for the footprint, turn radius, flight pattern, line length and turn power. If the model refuses a plan, a notice says why in plain words, and **Fly mission** is disabled. For example, 20 m above ground over an area 2,000 m across with 80 % sidelap gives "This plan needs 430 lines; the limit is 60. Fly higher, widen the field of view, lower the sidelap or narrow the area." Each spin box stops at the model's own limits.
3. Press **Fly mission**. Above the map stand the area covered, the gaps, the flight time and the energy. **Coverage and energy in detail** adds the largest connected gap, the achieved sidelap and the distance, and splits time and energy between lines and turns.
4. The map shows the area, the planned lines (dashed), the flown lines and turns, covered ground in teal and gaps in coral. Line numbers sit below the area's start edge. **Show the whole flight** widens the view to the run-ins and turns. The map keeps one scale on both axes, and a block of cells that holds any gap is drawn as gap, so a small gap stays visible on a small map.
5. The table under **Lines and turns** lists each line and turn with its direction, ground speed, distance, time, mean power, energy and peak cross-track error, followed by a **Total** row. **Export legs CSV…** saves the legs. The columns are listed [below](#csv-columns).

Changing any input clears the flight, so the results, table and CSV always match the inputs shown.

6. **Use your own data** compares a real flight with the plan. **Compare with flight log…** loads a GPS track and sets it beside the plan and the simulated flight (flying the mission first if needed). The row names the file and its SHA-256, and states that the positions are measured GPS fixes, or names the [simulator that they come from](measured-data.md#flight-logs), while the plan and the simulated flight are a model. The map draws the logged track as a white dotted line, with a legend entry, broken where the log has a dropout. A summary gives the logged and simulated coverage, and a table gives, per line, the simulated and logged cross-track error and time on the line. **Export log comparison CSV…** saves it. A changed input clears the comparison but keeps the log, and **Fly mission** compares it again.
7. **Battery energy** says where the power comes from, and **Battery power from** in it changes that: **Assumed cruise power**, a figure that you enter, or **Electric endurance chain**, the design of the **Aerodynamics** workspace ([below](#energy-from-the-electric-endurance-chain)).
8. The **Scenario** menu's **Save survey scenario…** and **Open survey scenario…** keep the mission inputs and the anchor with the lane experiment ([below](#scenario-files)).
9. **Export QGroundControl plan and SITL wind…**, under **Export to a flight planner**, writes the planned lines as a QGroundControl plan for an ArduPilot plane and the steady wind as ArduPilot SITL parameters. It is a planning aid, not a flight-ready mission ([below](#export-to-qgroundcontrol-and-sitl)).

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
- Cruise power and kᵢ are labelled *assumed* on the page: they are inputs, not data of a particular aircraft.

## Worked example

The inputs are the page's defaults:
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

## Scenario files

**Save survey scenario…** writes schema 3: the lane experiment as before (`studio_version`, `model`, `case`, `baseline`, `expected`), and
- `mission`: every input of the **Mission** step by its `MissionCase` name: `area_width_m`, `area_length_m`, `line_heading_deg` (true), `height_above_ground_m`, `cross_track_fov_deg`, `sidelap_percent`, `airspeed_mps` (true airspeed), `max_bank_deg`, `wind` and `strategy` (names as in the lab's menus), `cruise_power_w` and `induced_drag_fraction` (kᵢ);
- `mission_anchor`: `{"latitude_deg": …, "longitude_deg": …}`, north and east positive, or `null` while no anchor is set.

**Open survey scenario…** restores them and closes a loaded flight log. Schema 1 and 2 files, which have no mission inputs, still open: the step returns to its defaults with no anchor. Every value must fit the step's number boxes: their limits (`INPUT_RANGES`; headings from 0 to 359.9°) and decimals (whole metres for the area and whole watts, 2 decimals for kᵢ, 1 for the rest, 7 for the anchor). A refusal names the field and keeps the run shown, for example "Could not open scenario. Survey mission input mission.area_width_m (Area width) must be between 50 and 2,000 m; it is 10.0." A plan that the model refuses (too many lines, a wind at the airspeed) still opens, and the step explains it as it does for typed inputs.

## Compare with a flight log

**Anchoring and frame.** The plan lives on a flat local frame: across from the area's left edge facing the line heading, along from its start edge. The **anchor** is the latitude and longitude of that frame's origin, the area's start-left corner: on the start edge, at the left edge facing the line heading, so the south-west corner for lines heading 000° true and the north-west corner for 090°. The first log loaded sets the anchor to the log's origin (for GPX, its first fix), so the track appears near the area; enter the corner's own position when the log starts elsewhere. Editing the anchor compares again at once. Each fix's east and north from the log's origin, as the importer gives them, are moved by `measured_import.east_north()` from the anchor to the log's origin, then turned by the line heading ψ: across = e cos ψ − n sin ψ, along = e sin ψ + n cos ψ. The comparison reads the signals `east_m` and `north_m` and the metadata `origin_latitude_deg` and `origin_longitude_deg`, whatever the file format.

**Lines.** Fixes go to lines by flight sequence, not by position alone, so a run-in that starts 157 m off its line after a turn in wind still counts on its own line, with its whole error.
- Each fix's course runs from the last fix at least 0.9 s before it to the first one as long after it (`LOG_COURSE_S`), never across a dropout, so noise that sets single fixes back does not turn it. A fix whose course lies within 45° of the line heading or of its reciprocal (`LOG_STRAIGHT_DEG`) is straight.
- Consecutive fixes that move the same way along the lines make one stretch. A stretch ends where the aircraft starts to move the other way along the lines, as in the turn between two lines, and at a dropout. Its straight run goes from its first straight fix to its last, so a steep intercept inside a run-in stays on the run.
- Each run goes to the planned line flown its way that has the most of its fixes beside it: within half the line spacing of its centre, between its run-in start and run-out end. A run beside no line is unmatched. Runs on one line with only a dropout between them are one pass of that line.
- A pass flown after a counting pass of the plan's line before, within the time that two circles at the plan's turn radius and twice the way across take, and followed in the same way by the plan's next line, was flown as planned. So was the survey's first line if no counting pass comes before it, and its last line if none comes after it. Such a pass counts as it is, with a turn that began early or ended late, a hold between the lines within that time, or a drift in the wind. A way out or home is no counting pass, so the pass after it was not flown as planned. Every pass is judged again against the passes that count until those stay the same. Where they go round instead, as in a log that zigzags over the area, only the passes that count every time do.
- Elsewhere the survey was broken off or taken up again, as for a battery change, or the pass is a way out or home. A straight way that leads out of the line is then left out from its bend on (`LOG_BEND_SPACINGS`, `LOG_WAY_SLOPE`), and so is one that leads into the line within the area or its capture margins. A way leads away from the line's centre and is measured by how far it moves across from its bend, so a way that crosses the line is left out whole. Its offsets count from where the line was flown: the median of the line's fixes within half a spacing of its centre, if three quarters of them lie within a tenth of a spacing of that median. So a line flown to one side leaves as much room for a way as one flown on its centre. A line that drifts across its half spacing, as in heading hold, was flown at no one offset: it keeps its centre, so the band in which a way is looked for does not move with the drift. A way into the run-in stays, because the run-in is there to reach the line. A way out that begins past the area and its capture margins stays only if the pass ends within half a spacing of both the line's centre and where the line was flown. A pass that leads straight across its line, by more than half a spacing, does not count either, unless it lies beside the line all over the area and its capture margins and no other pass flies along that line. Then the survey itself lies at an angle to the plan, as after a wrong heading.
- The median of a pass must lie within half a spacing of the line's centre, and the pass must move at least 20 m along the line within the area and its capture margins (`LOG_MIN_RUN_M`). So the wandering fixes of a parked aircraft, and circles flown beside the area, count on no line.
- The survey's own pass of each line counts, even where most of its fixes lie more than a quarter of the spacing off, because leaving it out would hide its error. The survey is the series of passes that takes the most lines in the plan's order, each once, with the fewest other passes in between. The way out comes too early in that order and the way home too late, so they take no line's place. Where two series are equal in this, the one counts whose passes are longer and lie as far to the side of their lines as most passes do.
- Any other pass counts as the line flown again if three quarters of its fixes lie within a quarter of the line spacing (`LOG_REPEAT_SPACINGS`). One farther off counts only where the line was not flown otherwise: if more than half of its fixes lie along a stretch of the line that a counting pass covers already, it is unmatched. So the way home counts on a line that it runs beside only if it runs within that quarter, or if the line was never flown.
- A line keeps its passes' fixes between its run-in start and run-out end, as the dashed lines are drawn.

A fix's cross-track error is its distance across from its line, positive right of the planned direction of flight. Per line, the table gives the logged maximum and RMS of that error, the logged mean (the bias), and the time on the line, the sum of the intervals between consecutive fixes on it. A dropout on a line still counts as time on it.

**Like for like.** The simulated columns use the same window as the logged ones: the simulated line's samples between its run-in start and run-out end. A turn that starts from a crab heading or drifts with the wind can end before the next line's run-in start, and the samples flown before it are left out of both columns. A perfect log of the simulated flight therefore gives the simulated maximum, RMS, mean and time on every line that was flown within about half a spacing of its centre. A line that the wind carried farther off has no fixes, or stands beside a neighbour's. Fixes and samples up to 0.1 m past either end still count (`LOG_EDGE_TOLERANCE_M`), because a simulated line ends exactly at its run-out end and chaining the anchor's plane and the log's moves a fix by centimetres. The legs table's peak cross-track covers the whole flown line, so it can exceed the simulated maximum here.

**Fixes left out.** The comparison counts every fix it leaves out, and why:
- *in a turn*: on no straight run, or parked. These count against the line the turn leads to, as in the table of legs, and fixes after the last line count against that line;
- *outside the along extent*: on one of the line's runs, but before its run-in start or past its run-out end, such as the first and last straight seconds of each turn;
- *unmatched*: on a straight run that is no pass of a line, such as a line flown against its planned direction, a transit beside the area, or the way out or home. They belong to no line, so only the `all` row counts them.

The fixes on the lines and the three kinds left out add up to the log's fixes. The CSV export lists them per line.

**Coverage.** The plan's footprint F is swept along the fixes on each line between the capture margins, square to the logged track: GPS fixes carry no yaw, so crab is unknown. It is not swept across a dropout, an interval longer than 3 times the log's median interval (`LOG_DROPOUT_FACTOR`). The swept quadrilaterals between consecutive fixes go through the same raster as the simulated flight (`_coverage()`), which gives coverage, gap area, the largest gap and the achieved sidelap.

**Refusals.** A file with no `east_m` and `north_m` signals, such as a bench CSV ("… has no position signals (east_m and north_m) …"); positions without an origin; a log with no fix inside the area with this anchor ("… lies entirely outside the survey area: … its nearest fix is 111,195 m from the area. Check the anchor …"); and a log with fewer than 10 fixes on the planned lines ("… is too short to assess: 5 of its 5 fixes lie on the planned lines …").

**Export.** **Export log comparison CSV…** writes one row per line, then a row `all` for every line pooled, with the coverage: `line_number`, `logged_fixes_count`, the fixes left out (`excluded_turn_count`, `excluded_outside_count`, and `excluded_unmatched_count`, which is blank on the line rows), then simulated and logged pairs of `max_cross_track_m`, `rms_cross_track_m`, `mean_cross_track_m`, `time_on_line_s`, `coverage_percent`, `gap_area_m2`, `largest_gap_m2`, `sidelap_min_percent` and `sidelap_mean_percent` (the coverage columns only on `all`). Numbers keep every digit; blank means none.

## Worked example: the sample log

`examples/measured/survey-mission-flown.gpx` is synthetic, written for Studio, not a recorded flight. It flies the step's default plan 3 m right of each line, from the run-in start to the run-out end at 24.27 m/s over the ground (√(25² − 6²), crabbing into the steady crosswind), with simple U-turns at 25 m/s and one fix a second. Five fixes are missing on line 3 near the middle of the area: a 6 s dropout. Its plan origin, the south-west corner, is 45.0000000° N, 30.0000000° W, as the file's description says. The positions were computed through the inverse of Studio's projection chain, so the bias is exact to the 8 decimals written.

1. With the defaults, open **Use your own data**, press **Compare with flight log…** and choose the file. The anchor becomes the first fix, 44.9944618°, −29.9989894°, which is the start of line 1's run-in, so the track appears 615 m too far along and 80 m to the left. Line 2's own run then lies 82.7 m from line 2, more than half the 161.7 m spacing, and its 99 fixes are unmatched, while line 3's run lies 79.0 m from line 2 and counts there. The turns at the start edge fall inside the lines' windows, and the logged maximum is 110.4 m.
2. Enter the anchor 45.0000000 and −30.0000000. The row then shows:

| Line | Fixes | Simulated max (m) | Logged max (m) | Simulated RMS (m) | Logged RMS (m) | Logged mean (m) | Simulated time (s) | Logged time (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 92 | 24.2 | 3.0 | 8.6 | 3.0 | +3.0 | 92.1 | 91.0 |
| 2 | 92 | 157.0 | 3.0 | 60.8 | 3.0 | +3.0 | 93.9 | 91.0 |
| 3 | 87 | 124.7 | 3.0 | 43.6 | 3.0 | +3.0 | 93.2 | 91.0 |
| 4 | 92 | 124.3 | 3.0 | 43.5 | 3.0 | +3.0 | 93.2 | 91.0 |
| 5 | 92 | 124.6 | 3.0 | 43.6 | 3.0 | +3.0 | 93.2 | 91.0 |
| All lines | 455 | 157.0 | 3.0 | 43.6 | 3.0 | +3.0 | 465.7 | 455.0 |

- **Bias:** every fix on a line is 3.000 m right of it (within 0.4 mm of rounding), so the maximum, RMS and mean are all 3.0 m.
- **Time:** each line is 2,230.94 m, which takes 91.92 s at 24.27 m/s. Its 92 fixes span 91 s, because the first and last fall inside the line's ends. Line 3 keeps 91 s over its dropout. Lines 3, 4 and 5 start 26 m before their run-in start, where their turns from the crab heading ended. Their simulated time is therefore 93.2 s inside the window, against 95.2 s in the legs table.
- **Fixes left out:** 51 fixes are in the turns, and 28 lie on runs past the lines' ends: the first and last straight seconds of each turn. None is unmatched, and 455 + 51 + 28 = 534.
- **Coverage:** logged 98.2 % with one gap of 14,308 m², against the simulated 100.0 % with no gaps. Only line 3 covers the strip from line 2's swath edge (238.34 − 3 + 115.47 = 350.81 m) to line 4's (561.66 + 3 − 115.47 = 449.19 m), 98.4 m wide. The dropout leaves it open for 6 s × 24.27 m/s = 145.6 m: 98 × 146 one-metre cells, 14,308 m², and 1 − 14,308 / 800,000 = 98.21 %.
- **Sidelap:** logged minimum 27.4 %, mean 30.1 %; simulated 15.7 % and 27.6 %. Lines 3 and 4 are flown in opposite directions, so a bias to the right moves them 6 m closer together in overlap terms: (69.28 − 6) / 230.94 = 27.40 %. Lines 1 and 2 gain the same 6 m (32.6 %), and neighbours flown the same way keep 30.0 %.
- **Why the model is worse here:** the model's turns are fixed manoeuvres in the air mass with no position feedback, so each line starts off the line by the turn's drift in the 6 m/s wind (157 m for line 2, after the longest turn), and line tracking removes it in the run-in. The sample holds every line from the run-in start, as an autopilot with position feedback would. Its crab is unknown to the comparison, so its footprint is square to the track, while the model's turns with the crab and loses sidelap.

## CSV columns

`leg_number`, `kind` (`Line` or `Turn`), `line_number` (the line flown, or the line a turn leads to), `direction` (a line's heading such as `090°`, or a turn such as `U-turn left`), `heading_deg`, `ground_speed_mps`, `ground_distance_m`, `time_s`, `mean_power_w`, `energy_wh` and `peak_cross_track_m` (empty for turns). Every physical column names its unit. Numbers keep every digit, so `read_legs_csv()` reads a file back to the same legs. Totals are sums of the columns.

## Energy from the Electric endurance chain

The cruise power and kᵢ above are assumptions. **Battery power from**, under **Battery energy**, can take the power from a design instead: the **Electric endurance chain** of the **Aerodynamics** workspace, with its drag, propeller, motor, controller and battery ([endurance.md](endurance.md)). Roadmap item 7.3; the model is `aerostudio/mission_energy.py`.

### Use it

1. In **Aerodynamics**, set up the design in the **Endurance** step. Its chart shows the airspeeds that it flies.
2. In the **Mission** step of **Survey flight**, open **Battery energy** and choose **Electric endurance chain** in **Battery power from**. The first time, the step takes the design from **Aerodynamics**. **Take design from Aerodynamics** takes it again.
3. A line under the button describes the design: the propeller, the motor, the cells in series and in parallel, the mass, the battery, the airspeeds it flies and the first 12 hex digits of its SHA-256. The step keeps this snapshot. A later change in **Aerodynamics** is not followed: take the design again to use it.
4. The design replaces **Cruise power, assumed** and **Induced share kᵢ, assumed**, so those two inputs disappear. **Auxiliary load, assumed** adds a constant load, such as the camera, autopilot and radio, in W. With [**Shared electric aircraft**](shared-aircraft.md) the project sets it and the box is disabled: the load is the rated power of the project's enabled equipment, assumed on for the whole mission, and **Coverage and energy in detail** names each item.
5. Set **True airspeed** inside the speeds that the design flies, and press **Fly mission**. **Battery energy needed** and the table's **Mean power (W)** and **Energy (Wh)** columns now come from the chain. **Coverage and energy in detail** shows the battery reserve in percent of the usable energy. Open it for the level and turn power, the usable battery energy, and the reserve in Wh and in minutes of level flight.
6. **Export legs CSV…** writes the energy file described [below](#energy-csv-columns) while the chain is selected, and the legs file otherwise.

A speed that the design does not fly, a turn that the wing or the propeller cannot hold and a load beyond the cells are refused in a notice, with what to change. A refused speed names the design's range in level flight and, when the mission has turns, its range in a turn at the bank limit, which can be narrower: set the airspeed where both fly, or choose a smaller bank limit. A design that the **Aerodynamics** card itself refuses, such as one with no cells, is not taken: the line under the button gives the reason and keeps the design taken before. A mission that needs more energy than the battery gives is flown, and a notice above the map says **Insufficient energy**, with the leg where the battery runs out.

### The equations

V is the mission's true airspeed, φ the bank limit and n = 1 / cos φ. The chain gives the battery's power for propulsion, its pack power, at one airspeed.

- Level power: P_level = pack power at V + P_aux.
- Turn power: P_turn = pack power at V for a lift of n times the weight + P_aux. The design's wing mass is multiplied by n, so the chain finds its own drag at that lift. This replaces the kᵢ law.
- A line leg, its run-in included: E = P_level t.
- A turn leg: E = P_turn t_bank + P_level (t − t_bank), where t_bank is its time at the bank limit and the rest is its straight part.
- Required energy: the sum over the legs. Mean battery power: P_mean = E_required / t_total.
- Usable energy: the design's battery discharged at P_mean to its end, its cutoff or, for a battery measured in flight, the end of that flight. It uses the same battery paths as the chain: the NASA RW3 cells, a fitted cell profile or a battery measured in flight. Its basis is that of the chain's **Endurance** step.
- Reserve: E_usable − E_required, in Wh; as a fraction of E_usable; and in minutes of level flight, reserve / P_level.

If E_required is above E_usable, the energy is insufficient. A notice names the leg, and the time into the mission, where the energy used so far passes the usable energy, assuming the leg's own mean power over the leg.

The battery is also discharged at P_level and at P_turn. If its cells cannot give either, the mission is refused with the cells' own reason.

### Assumptions

- Turns are level at a lift of n times the weight, with no other cost of the bank.
- The usable energy is that of one constant-power discharge at the mission's mean battery power.
- The chain's air is the standard atmosphere at the design's altitude, not at the mission's height.
- Wind changes the leg times, not the airspeed.
- No climb, takeoff or landing: the mission starts on its first line at height.
- The auxiliary load is constant.

### Worked example

The **Aerodynamics** workspace's default design: the measured APC Thin Electric 12×8 propeller, the assumed motor of 700 rpm/V, 4S3P NASA RW3 cells and a 3.5 kg wing. It flies from 11.5 to 20.5 m/s in level flight. The survey flies from 15 to 75 m/s, so the two share 15 to 20.5 m/s. A turn at the default 30° bank limit needs 1.155 times the lift, and the chain flies that from 12.5 to 20.0 m/s: at 20.5 m/s the propeller data hold no operating point for the turn's thrust. So with turns, the mission flies from 15 to 20 m/s. The mission's default 25 m/s is outside the design, and is refused: "The design flies from 11.5 to 20.5 m/s, and the survey flies from 15 to 75 m/s; in a turn at the 30° bank limit (n = 1.155) it flies from 12.5 to 20.0 m/s: set the true airspeed between 15.0 and 20.0 m/s."

Set **True airspeed** to 15 m/s and leave the other inputs at their defaults. The plan has 5 lines and 4 turns, flown in 12.5 min over 10.48 km.

- Level power: 60.09 W, the chain's pack power at 15 m/s.
- Turn power: 67.04 W, the chain at 15 m/s for a lift of n = 1.155 times the weight, as for a 4.04 kg aircraft.
- The turns spend 37.7 s of their 59.6 s at the bank limit.
- Required energy: 12.58 Wh, 11.51 Wh on the lines and 1.07 Wh in the turns. Mean battery power: 60.44 W.
- Usable energy: 87.84 Wh, the RW3 cells discharged at 60.44 W to their 3.20 V cutoff (measured).
- Reserve: 75.26 Wh, 85.7 % of the usable energy, or 75.1 min of level flight at 60.09 W.

With **Assumed cruise power**, the same flight takes 125.7 Wh: the default 600 W suits a larger aircraft than this 3.5 kg design.

A mission that runs out: the same design and airspeed over an area 2,000 m wide and 3,000 m long, from 60 m above ground, with the other inputs at their defaults. The plan has 41 lines in a skip pattern, flown in 195.5 min. It needs 196.5 Wh, and at its mean power of 60.31 W the battery gives 87.8 Wh. The notice says: "It runs out on leg 37 (line 37), 87.4 min into the mission." The reserve is −108.7 Wh.

`tests/test_mission_energy.py` checks these numbers, and `MissionPanelTests` checks that the card's default design is the one used here.

### Energy CSV columns

One row per leg: `leg_number`, `kind`, `line_number`, `direction`, `ground_distance_m`, `time_s`, `bank_time_s`, `mean_power_w`, `energy_wh` and `cumulative_energy_wh`. Then, the same on every row: `power_source`, `energy_version`, `airspeed_true_mps`, `bank_limit_deg`, `turn_load_factor`, `level_power_w`, `turn_power_w`, `auxiliary_power_w`, `mission_mean_power_w`, `total_time_s`, `required_energy_wh`, `line_energy_wh`, `turn_energy_wh`, `usable_energy_wh`, `reserve_wh`, `reserve_fraction`, `reserve_min`, `insufficient_energy`, `shortfall_leg_number`, `shortfall_time_s`, `design_min_airspeed_mps` and `design_max_airspeed_mps` (the design's flown range), the basis and source of each of the level power, turn power, auxiliary load, required energy, usable energy and reserve, the chain's `warnings`, the `assumptions`, `design_sha256`, the design's inputs and data as `design_` followed by the [endurance export](endurance.md)'s column name, and `studio_version`. `design_sha256` is the SHA-256 of the design's columns as canonical JSON, without Studio's version, so the same design keeps it from one release to the next. Every number is written as a float in that JSON, so a design entered as 0 m altitude in code and as 0.0 m in a spin box gets the same fingerprint.

With **Shared electric aircraft**, `auxiliary_load_source` names the enabled equipment with its power, and four more columns say what `design_mass_kg` and the load are made of:

- `design_source`: the project and where its design was captured.
- `design_mass_without_equipment_kg` and `equipment_mass_kg`: together they are `design_mass_kg`.
- `equipment`: each selected item with its mass in kg and its rated power in W. A disconnected item is marked: its mass counts and its power does not.

A scenario file holds only the total mass and load. After it is reopened, the two masses are empty and the texts say that the file does not record the equipment. Entering a load or taking a design replaces that text for the load or the design.

### Limits

- A survey scenario with an electric design saves the resolved aircraft and its auxiliary power as a [snapshot](shared-aircraft.md#save-and-reopen). Opening the scenario selects **Electric endurance chain**. To follow the current project again, choose **Shared electric aircraft**.
- No climb, takeoff, landing or loiter, and no energy for the way to the area and back.
- One design at a time, taken as a snapshot.

## Export to QGroundControl and SITL

**Export QGroundControl plan and SITL wind…**, under **Export to a flight planner**, writes the planned lines as a QGroundControl plan for an ArduPilot fixed-wing aircraft, and the steady wind as ArduPilot SITL parameters in a file beside it. **The export is a planning aid, not a flight-ready mission.** Open the plan in QGroundControl, add a takeoff and a landing, and check every altitude against the terrain and the airspace before any flight. You can [fly it in the simulator first](#fly-the-plan-with-qgroundcontrol-and-sitl).

- It needs a plan and the anchor, not a flight. Without an anchor it opens no file dialog and asks for one: the page opens **Use your own data** at **Anchor latitude, north +** and **Anchor longitude, east +**, puts the cursor in the latitude and says below them how to set the anchor. Enter the latitude and longitude of the area's start-left corner there, or open a scenario or a flight log that sets the anchor, then export again.
- Name the plan in the file dialog, for example `survey-mission.plan`. The SITL file is written beside it as `survey-mission-sitl-wind.parm`, replacing a file of that name. Like Studio's other exports, each file is written whole or not at all. A file that cannot be written is reported in a notice, and the plan, the flight and the anchor stay as they were.

**What the plan holds.** `mission_export.plan_json()` writes a QGroundControl plan file (`fileType` `Plan`, version 1) with an empty geofence and no rally points, and a mission (version 2) for ArduPilot (`firmwareType` 3, `MAV_AUTOPILOT_ARDUPILOTMEGA`) on a fixed-wing aircraft (`vehicleType` 1, `MAV_TYPE_FIXED_WING`):
- a waypoint (`MAV_CMD_NAV_WAYPOINT`, command 16) at each line's run-in start and another at its run-out end, line by line in the plan's flight order, so each line is flown from its run-in start to its run-out end. The default plan's 5 lines give 10 waypoints, numbered from 1;
- every waypoint at the plan's height above ground, as an altitude in metres relative to home (frame 3, `MAV_FRAME_GLOBAL_RELATIVE_ALT`, and QGroundControl's altitude mode `AltitudeFrameRelative`);
- the planned home at the anchor. Its height above sea level, which Studio does not know, is written as 0 m, QGroundControl's own default, and QGroundControl replaces it with the terrain's height when it has terrain data. Altitudes relative to home do not depend on it;
- `cruiseSpeed`: the plan's true airspeed in m/s. QGroundControl uses it only to estimate the mission's time; it does not command a speed. The estimate leaves out the turns and the wind: 8 min 25 s for the default plan, which takes 9 min 12 s in Studio's simulated flight. Opening the plan changes QGroundControl's own settings: it stores this value as the offline-editing cruise speed, and when no vehicle is connected it sets the offline-editing firmware and vehicle type to ArduPilot fixed wing. Planning for other aircraft in the same QGroundControl then starts from these values until they are changed back;
- each waypoint's hold, acceptance radius and pass radius are 0 and its yaw is unset, so ArduPlane decides with its own waypoint radius (`WP_RADIUS`) and turn when a waypoint is reached. It may start its turn before a line's run-out end.

Not exported: takeoff, landing, return to launch, camera triggering, a speed command and Studio's turns. **The autopilot flies its own turns between the lines, so its turns, track and coverage will differ from Studio's simulated flight.** No speed command is written because ArduPlane takes an airspeed target as an indicated airspeed and accepts it only between `AIRSPEED_MIN` and `AIRSPEED_MAX`, while Studio's airspeed is a true airspeed. The aircraft flies at its own `AIRSPEED_CRUISE`: set that to the indicated airspeed that gives the plan's true airspeed at the survey's height and temperature.

**Positions.** A waypoint's across and along are turned by the line heading ψ into metres east and north of the anchor: e = across cos ψ + along sin ψ and n = along cos ψ − across sin ψ, the inverse of the turn that **Compare with flight log…** applies. `measured_import.lat_lon()`, the exact inverse of `east_north()` on the anchor's local plane, then gives each waypoint's latitude and longitude in degrees, across the antimeridian too. Compared with the plan as a flight log would be, every waypoint lands back on its line's run-in start or run-out end.

**Flat ground.** The altitudes are relative to home: ArduPlane's own home, not the plan's planned home. ArduPlane keeps its own home as the mission's first item, so uploading the plan does not move it, and it normally sets its home where the aircraft is when it arms. The altitudes are therefore measured from where the aircraft arms, and they equal the plan's height above ground only where the ground is level with home, which is what Studio's flat-ground model assumes. Over sloping ground or hills the camera's footprint, the line spacing and the clearance above the ground all change: check them in QGroundControl against terrain data, and check the airspace, before flying.

**SITL wind.** The SITL file sets ArduPilot SITL's wind to Studio's at every height. ArduPilot parameter files carry no units, so the file's comment lines give them:

| Parameter | Steady crosswind | Meaning |
| --- | --- | --- |
| `SIM_WIND_SPD` | 6 | wind speed, m/s |
| `SIM_WIND_DIR` | 270 | the direction the wind blows **from**, degrees true (clockwise from north) |
| `SIM_WIND_DIR_Z` | 0 | no vertical wind, degrees above horizontal |
| `SIM_WIND_T` | 1 | the same wind at every height. SITL's default, 0, weakens the wind as the square root of the height below `SIM_WIND_T_ALT` (60 m by default) |
| `SIM_WIND_TURB` | 0 | no turbulence, m/s |
| `SIM_THML_SCENARI` | 0 | no thermals |

Studio's winds point toward east and north; SITL's direction is where the wind comes from. So `SIM_WIND_SPD` = √(e² + n²) and `SIM_WIND_DIR` = atan2(−e, −n) in degrees, from 0 up to 360, for a wind of e m/s toward east and n m/s toward north. The Steady crosswind, 6 m/s toward east (090°), gives 270; a wind toward north gives 180. **Calm** gives speed 0 and direction 0. SITL holds the wind at zero for its first 5 s, then eases it in with the time constant `SIM_WIND_TC` (5 s by default).

Load the file with `sim_vehicle.py -v ArduPlane --add-param-file=survey-mission-sitl-wind.parm -w --custom-location=LAT,LON,ALT,HEADING`. `--custom-location` starts SITL at the anchor: `LAT` and `LON` are the anchor's latitude and longitude in degrees, `ALT` the ground's height in metres above sea level and `HEADING` the aircraft's heading in degrees true. Without it SITL starts at its default location, which may be thousands of kilometres from the waypoints, and its home, and so every altitude, is wherever it arms. SITL takes the file's values as defaults, and a value it has already stored wins, so `-w` (wipe EEPROM) makes it start from the file. `sim_vehicle.py` and SITL split their list of parameter files at commas, so keep the file in a folder whose path has no comma. To run ArduPilot's ready-made simulator instead of building it, put its program `arduplane` from [firmware.ardupilot.org](https://firmware.ardupilot.org/Plane/stable/SITL_x86_64_linux_gnu/) into `build/sitl/bin` in a clone of ArduPilot's repository, make it executable and add `--no-rebuild`.

**Winds SITL cannot represent.** SITL's wind parameters give one speed and direction, the same everywhere, varied only with height and by random turbulence. The **Variable wind** changes with time and the **Sheared crosswind** changes with east position, so for them the plan is written and the SITL file is not. A notice says why: "Exported survey-mission.plan. No SITL wind file was written. The Variable wind changes with time, which ArduPilot SITL cannot represent: …".

**SITL faults.** **Export SITL faults…**, beside the plan export, writes six small parameter files into a folder you choose, replacing files of these names. It needs a plan, but no anchor and no flight. Studio's own survey model has no faults: the files let you see in the simulator what the autopilot does when one happens during the mission.

| File | What happens | Parameters |
| --- | --- | --- |
| `sitl-fault-engine-stopped.parm` | the engine gives no thrust | `SIM_ENGINE_MUL` 0, then `SIM_ENGINE_FAIL` 4 |
| `sitl-fault-half-throttle.parm` | the engine gets half of the commanded throttle | `SIM_ENGINE_MUL` 0.5, then `SIM_ENGINE_FAIL` 4 |
| `sitl-fault-airspeed-stuck.parm` | the airspeed sensor reads the plan's airspeed at any speed | `SIM_ARSPD_FAIL`, in m/s |
| `sitl-fault-gps-lost.parm` | the satellite receiver has no position fix | `SIM_GPS1_ENABLE` 0 |
| `sitl-fault-rc-lost.parm` | the radio control receiver gets no signal | `SIM_RC_FAIL` 1 |
| `sitl-fault-clear.parm` | every fault above ends | the values without a fault |

Start the mission in the simulator [as described below](#fly-the-plan-with-qgroundcontrol-and-sitl). Then type `param load sitl-fault-engine-stopped.parm` at MAVProxy's prompt, which `sim_vehicle.py` opens, with the file's full path if it lies elsewhere. `param load sitl-fault-clear.parm` ends the fault. SITL stores the values, so a fault that is not cleared is still there at the next start, unless you start with `-w`. Do not load a fault at the start: SITL would take off with it. `SIM_ENGINE_FAIL` 4 stands for servo output 3, the throttle of SITL's standard plane; a simulated aircraft with more engines needs their outputs added. What the autopilot does next depends on its own settings, such as `THR_FAILSAFE`, `FS_SHORT_ACTN` and `FS_LONG_ACTN`. [What the simulator showed](#what-the-simulator-showed) with the default settings is described below. The files are for the simulator only: a real autopilot has no `SIM_` parameters, and MAVProxy skips a parameter that the vehicle does not have.

**Sources.** Every key, enumeration value and convention comes from these releases. `mission_export.py`'s docstring cites each file and line.
- [QGroundControl](https://github.com/mavlink/qgroundcontrol) v5.1.5, the latest stable release: the Plan File Format guide (`docs/en/qgc-dev-guide/file_formats/plan.md`) and the loader (`src/MissionManager/PlanMasterController.cc`, `MissionController.cc`, `MissionItem.cc`, `SimpleMissionItem.cc`, `GeoFenceController.cc`, `RallyPointController.cc`), the takeoff and the landing pattern that you add there (`TakeoffMissionItem.cc`, `LandingComplexItem.cc`), and the port at which it waits for an aircraft (`src/Settings/AutoConnect.SettingsGroup.json`). Where the guide and the loader differ, the file follows the loader: it requires `geoFence` and `rallyPoints`, which the guide marks optional, so both are written; and it reads `hoverSpeed`, a multirotor speed that the guide lists as required, as optional and keeps it as the user's own setting, so a fixed-wing plan leaves it out.
- [MAVLink](https://github.com/mavlink/mavlink) at commit c409cf69, the one QGroundControl v5.1.5 builds with: `message_definitions/v1.0/minimal.xml` and `common.xml`. ArduPilot Plane-4.7.3's own MAVLink has the same values.
- [ArduPilot](https://github.com/ArduPilot/ardupilot) Plane-4.7.3, the ArduPlane stable release: the SITL parameters (`libraries/SITL/SITL.cpp`), the wind model (`libraries/AP_HAL/SIMState.cpp`, `libraries/SITL/SIM_Aircraft.cpp`), the parameter-file reader (`libraries/AP_Param/AP_Param.cpp`), `Tools/autotest/sim_vehicle.py`, the faults (`libraries/AP_HAL_SITL/SITL_State.cpp`, `libraries/AP_HAL_SITL/sitl_airspeed.cpp`, `libraries/SITL/SIM_GPS.cpp`, `libraries/AP_RCProtocol/AP_RCProtocol_UDP.cpp`), ArduPlane's waypoints and airspeeds (`ArduPlane/commands_logic.cpp`, `ArduPlane/Parameters.cpp`, `libraries/AP_Mission/AP_Mission.cpp`), and its check of the landing marker (`ArduPlane/AP_Arming_Plane.cpp`).
- [MAVProxy](https://github.com/ArduPilot/MAVProxy) v1.8.75 (`mavproxy_param.py`) with [pymavlink](https://github.com/ArduPilot/pymavlink) v2.4.50 (`mavparm.py`): how `param load` reads a file.

### Fly the plan with QGroundControl and SITL

These steps use the names in QGroundControl 5.1.5. Its logo opens the menu with **Fly**, **Plan** and **Configure**.

1. Start SITL at the anchor with the wind file, as described above. Set `HEADING` to the value of `SIM_WIND_DIR`, so that the aircraft stands into the wind: it takes off in the direction in which it stands, whatever the plan shows. `sim_vehicle.py` also starts MAVProxy, which sends the aircraft's data to UDP port 14550, where QGroundControl finds the aircraft by itself. In WSL 2 it sends the data to WSL's default gateway, which is Windows in WSL's default network mode, NAT. If `wslinfo --networking-mode` prints `mirrored`, the gateway is your router instead, so no data reaches Windows and QGroundControl does not find the aircraft: add `--no-wsl2-network`, which sends the data to 127.0.0.1, an address that Windows and WSL share in that mode.
2. Wait until QGroundControl shows the aircraft. Then go to **Plan**, press **Open** and choose the plan. When an aircraft connects, QGroundControl replaces an open plan with the one in the aircraft, and it asks first only if the open plan has unsaved changes.
3. Add the takeoff. Select **Initial Camera Settings**, the first row under **Mission Items**, and press **Takeoff**, which is grey while a waypoint is selected. QGroundControl asks you to move the **T** on the map to the climb-out. Leave it where it is, because ArduPlane does not need it and dragging it moves the planned home, and press **Done**. The aircraft will climb to 50 m first, then fly to the first line and climb on to the plan's height. The waypoints are now numbered from 2.
4. Add the landing. Select the last waypoint and press **Land**. The landing pattern appears in the middle of the map. Drag its landing point to the runway, and the whole pattern follows. The aircraft will circle down to 40 m at the loiter point, then land toward 270°, which is into the Steady crosswind. For another wind, drag the loiter point to turn the landing. Press **Done**.
5. Press **Upload**. QGroundControl refuses while the takeoff or the landing still waits for **Done**. To keep the changed plan in a file, use **Save as…** in the menu beside **Clear**, because **Save** overwrites Studio's file without asking.
6. Go to **Configure**, then **Parameters**, and set `RTL_AUTOLAND` to 3 (**OnlyForGoAround**). At its default of 0, ArduPlane 4.7.3 refuses to arm, because the landing pattern starts with the marker `DO_LAND_START`. QGroundControl then shows "PreArm: DO_LAND_START set and RTL_AUTOLAND disable", where the message is cut off. According to the parameter's description, a return to launch works as before with 3 and ends in that landing with 1 or 2. The simulator armed and landed with 1 and with 3. To fly at the plan's airspeed, set `AIRSPEED_CRUISE` there too, to the value that [Airspeed in SITL 4.7.3](#what-the-simulator-showed) gives.
7. Go to **Fly**, press **Start Mission**, then press it again and hold it to confirm. If the bar at the top says **Not Ready** instead of **Ready**, press it: the page that opens gives the reason. You do not need its second page, behind the **>** button. If you open it, QGroundControl reports missing parameters, which ArduPlane does not have, and you can press **Ok**.
8. After the landing ArduPlane disarms itself, and QGroundControl asks whether to remove the plan from the aircraft. Load the log with **Compare with flight log…**. SITL writes it to the folder `logs` in the folder where it was started.
9. To fly again, press **Leave plan on vehicle** and start SITL again from the same folder, without `-w`. It keeps the plan and the settings in the file `eeprom.bin` there, so you can go on with step 7. Directly after a landing ArduPlane refuses to arm with "In landing sequence", because the mission still stands at its landing.

### What the simulator showed

**With QGroundControl.** On 17 December 2026 two exported plans were flown in this way with QGroundControl 5.1.5 and ArduPlane 4.7.3's simulator: the default plan, and one with its lines at 037°, 150 m high and at 22 m/s. Both flew in the Steady crosswind. `AIRSPEED_CRUISE` was 23.17 and 20.39 m/s, for the reason given below, and the aircraft flew at 24.9 and 21.8 m/s true airspeed. QGroundControl opened the plans without a message. Each time the aircraft passed every waypoint in order and landed, and ArduPlane disarmed itself. **Compare with flight log…** read both logs:

| | Default plan | Lines at 037° |
| --- | --- | --- |
| Waypoints passed | 10 of 10 | 14 of 14 |
| Distance from the landing point after stopping | 26.5 m | 23.1 m |
| Time on the lines, ArduPlane and Studio | 461.6 s and 465.7 s | 677.4 s and 672.6 s |
| Cross-track error on the lines (RMS), ArduPlane and Studio | 12.9 m and 43.6 m | 10.9 m and 32.9 m |
| Coverage, ArduPlane and Studio | 100 % and 100 % | 100 % and 99.9 % |

ArduPlane stayed closer to the lines because Studio's turns have no guidance to the next line, as [the limits](#assumptions-and-limits) say. Only on line 1 was it farther off, 26 and 28 m against 9 and 8 m, because it joined that line from the takeoff and Studio starts on it. Both are simulations, so neither is checked by a real flight here.

Then the default plan was flown once more by following the steps above one by one. The result was about the same: 10 of 10 waypoints, 25.8 m from the landing point, 12.9 m RMS on the lines and full coverage. After a new start the simulator flew the stored plan again.

Seven plans were opened in QGroundControl and saved again, these two and five more, with 6 to 114 waypoints, skip patterns, bulb turns, and places at 64° N and beside the 180° meridian. Every waypoint came back as Studio wrote it.

For these flights QGroundControl ran on Linux, as its AppImage, and the simulator's program `arduplane` was started directly, not through `sim_vehicle.py`.

On 18 December 2026 the default plan was flown again by following steps 1 to 9 on Windows 11: QGroundControl 5.1.5 from its Windows installer, and `sim_vehicle.py` with MAVProxy 1.8.75 in WSL 2 (Ubuntu 24.04), running ArduPilot's ready-made `arduplane` 4.7.3. WSL ran in mirrored mode. Without `--no-wsl2-network`, MAVProxy sent the data to the router, and in a minute not one packet reached Windows; with it about 120 arrived each second, and QGroundControl found the aircraft by itself. After the upload ArduPlane reported "PreArm: DO_LAND_START set and RTL_AUTOLAND disable", as step 6 says. The aircraft passed the 10 waypoints in order, landed 29.7 m from the landing point and disarmed itself. Studio's comparison of its log gave a cross-track error on the lines of 12.8 m RMS for ArduPlane and 43.6 m for Studio, 462.0 and 465.7 s on the lines, and full coverage, close to the flights above. QGroundControl then offered **Remove plan from vehicle** and **Leave plan on vehicle**, and ArduPlane reported "PreArm: In landing sequence". After a new start from the same folder without `-w`, QGroundControl showed the stored plan and **Ready**. WSL's default mode, NAT, was not tried.

**With faults.** On the same day the simulator's standard plane flew the default mission with the wind file, an added takeoff and landing, and one fault for 40 s on the first line. Without a fault the aircraft passed the 10 waypoints in order and landed. Every fault did what its name says. With the simulator's default settings the autopilot stayed in its AUTO mode each time. After the clearing file the aircraft went back to its height and airspeed, which took about 40 s after the stopped engine, and flew on.

| Fault | What happened in 40 s |
| --- | --- |
| engine stopped | The autopilot commanded full throttle and the aircraft glided at 9 to 10 m/s indicated, near its lowest airspeed (`AIRSPEED_MIN`, 10 m/s). The height fell from 200 to 128 m. In a run without the clearing file it hit the ground after 110 s, still in AUTO |
| half throttle | The throttle command rose from 57 to 100 %. The mission went on at 22 to 23 m/s indicated, at most 8 m too low |
| airspeed stuck | The sensor read 25 m/s, 1 m/s more than the autopilot wanted, so the autopilot cut the throttle from 57 % to between 13 and 47 %. The true airspeed fell from 26 m/s to between 15 and 20 m/s, 17 m/s on average |
| GPS lost | The mission went on. The estimated position was up to 8.3 m wrong, against 4.5 m before the fault |
| radio link lost | The short failsafe came after 1.2 s and the long one after 5 s. With the default settings the mission went on; with `FS_LONG_ACTN` 1 the aircraft returned to launch, and went on returning when the link was back |

In these flights, too, `arduplane` was started directly. A script uploaded the plan's waypoints, and loaded the fault files with pymavlink's function behind `param load` instead of typing the command into MAVProxy. On 18 December 2026 the command was also typed at MAVProxy's prompt, which `sim_vehicle.py` opened in WSL 2, after the aircraft's takeoff: `param load sitl-fault-engine-stopped.parm` loaded 2 values, and the aircraft lost 28 m of height in 15 s at full throttle; `param load sitl-fault-clear.parm` loaded 5, and it climbed 32 m in the next 20 s. MAVProxy skipped a parameter that SITL does not have, with "Unknown parameter". After a start without `-w`, a fault left in place was still there and a value stored before won over the wind file; after a start with `-w`, the fault was gone and the file's value was back. A comma in the folder's path stopped SITL at the start with "PANIC: Failed to load defaults".

**Airspeed in SITL 4.7.3.** The simulator converts the true airspeed to an indicated airspeed twice (in `SIM_Aircraft.cpp` and again in `sitl_airspeed.cpp`), so the aircraft flies faster than `AIRSPEED_CRUISE` says. At 784 m above sea level, 24.07 m/s indicated should be 25 m/s true, and the aircraft flew 25.9 m/s. For the simulator alone, divide the plan's airspeed twice by the ratio of true to indicated airspeed, here 1.039: with 23.17 m/s it flew 25.0 m/s.

**Faster than real time.** At 10 times real time the simulator wrote a log without gaps. At 20 times it dropped log messages, and the comparison showed 20 dropouts and 98.1 % coverage for a flight that had covered the area.

## Assumptions and limits

- Flat ground. The camera points straight down, stabilised in roll and pitch but fixed in yaw. Only the cross-track footprint is modelled, so forward overlap along the line is not assessed.
- Constant true airspeed and height, and no roll dynamics: turns are flown at the bank limit from the first instant to the last.
- Turns are fixed manoeuvres in the air mass, with no guidance to the next line. Their drift is left for the line steering to remove, inside a camera-off run-in of 20 s at the airspeed. That is 2.5 of the steering's 8 s heading time constants, a teaching assumption like the lab's own steering constants. Linearised, line tracking's error decays inside an envelope exp(−t / 16 s) at any airspeed.
- Steering on lines uses the survey lab's methods and constants: 8 s heading response, 150 m lookahead and a 3°/s limit, with perfect knowledge of the local wind ([model evidence](model-evidence.md)).
- The wind fields are the lab's prescribed fields, centred on the area. A field whose peak is not below the airspeed is refused.
- With **Assumed cruise power**, the power figures are assumptions: turn power follows only the induced-drag growth with n², and there is no propulsion, payload or battery model. With the **Electric endurance chain**, the assumptions are those [above](#assumptions).
- At most 60 lines. Every input has the limits listed in `survey_mission.INPUT_RANGES`, which the page's number boxes share.
- Flight-log comparison: GPS fixes carry the receiver's error, typically a few metres for a standalone receiver, which is the size of the bias in the sample: treat cross-track differences of that order with care, and know your receiver. The footprint uses the plan's height above ground: there is no height-above-ground correction from the logged altitude or terrain. Positions use a local plane (`measured_import.east_north()`), exact at its origin; chaining the anchor's plane and the log's moves points by a few centimetres over a 1 km area. Crab is unknown from fixes, so the logged footprint is square to the track. Fixes go to lines by straight runs, whatever their height or speed. Something else that is straight, such as part of an orbit or a taxi over the area, can therefore count on a line flown its way: always with three quarters of its fixes within a quarter of the spacing, and within half a spacing over a stretch of the line that no other pass covers. A way out or home that meets a line at less than about 6° is not told from the line and counts on it. A battery change in the middle of a line can still raise that line's error: in 400 simulated surveys flown from one home point, part of the way home or back counted on the line in 27, by 0.15 of the spacing in the median. In 25 of those, the line's error rose by less than a tenth of the spacing, or home lay within 6° of the line, seen from where the survey broke off. A survey without one, or with the change between two lines, had no line wrong. If the lines are flown in another order than the plan's, each still counts, but a way out or home that runs nearer to a line can then take the place of a pass more than a quarter of the spacing off. Where a turn ends past a line's run-in start, its last straight seconds count on that line, while the simulated line starts where the turn ended.

## Energy over the whole flight

Under **Battery energy**, choose **Electric endurance chain** in **Battery power from**, take a design from Aerodynamics, then enable **Include climb, transit and landing reserve**. Home is in metres east and north of the area's start-left corner, the same origin as the plan anchor. The default home is 5,000 m west of that corner. Enter the climb and descent rates in m/s and the landing reserve in minutes. Fly the mission to see the additional legs and export their energy. The map's **Show the whole flight** control still governs the survey map view.

The aircraft climbs on the outbound transit leg, **Way out**, and descends on the return, **Way back**. When a leg is too short, it completes the remaining climb or descent in circles over home. Each vertical leg lasts height / rate. Its horizontal airspeed is √(V² − rate²). The level portion uses V. The wind triangle gives ground speed along the track from the horizontal airspeed and the wind's along- and cross-track components. Calm and steady wind use the closed form. Variable and sheared wind are integrated in steps of at most 1 s from the survey toward home, using negative times on the way out and the survey's end time on the way back. Studio refuses a leg if the wind prevents forward progress.

Climb thrust is D + mgc/V, where D is level-flight drag at the design altitude, m is aircraft mass, g = 9.80665 m/s² and c is the climb rate. The chain converts thrust into battery power, with the auxiliary load added. Propeller data, cell current and motor voltage at pack cutoff limit the climb. A refusal gives the highest working rate in 0.1 m/s steps below the requested rate. Descent thrust is D − mgs/V for sink rate s. When it is zero or negative, the motor is off and only the auxiliary load counts. If positive thrust falls below the propeller data, the message gives the glide sink rate rounded up to 0.1 m/s.

The landing reserve is level flight in circles over home. It contributes to required energy, total time and mean power. **Reserve** is the energy left after that allowance. **Coverage and energy in detail** calls it the reserve beyond the landing reserve. When the battery runs out during the allowance, the warning says how many minutes of it remain. Usable energy is one constant-power discharge at the mean power of the entire flight.

For the guide's 15 m/s, 200 m survey with the default electric design, steady crosswind, no auxiliary load and the default whole-flight inputs, the climb takes 200 s at 114.69 W (6.37 Wh). The way out takes 43.2 s at 60.09 W (0.72 Wh). The way back takes 448.2 s (7.48 Wh), and the descent takes 200 s at 14.48 W (0.80 Wh). The 5 min landing reserve takes 5.01 Wh. The full flight takes 32.35 min and needs 32.96 Wh. At the mean power the battery gives 87.77 Wh, leaving 54.80 Wh beyond the landing reserve.

The energy CSV adds `vertical_rate_mps` and the `flight_` inputs to the columns described above. New legs have an empty `line_number`. A positive vertical rate denotes climb and a negative one descent. Circle distances use horizontal airspeed times time, assuming the wind averages out around the circle. Flat ground at home's height, no takeoff run or flare, no turns onto or off the transit legs, level-flight drag in climb and descent, and no extra drag from the stopped propeller are assumed. The calculation does not model terrain, changing altitude's effect on density, or a takeoff and landing manoeuvre.

With the option on, **Save survey scenario…** writes schema 5, adding `mission_flight` to the schema 4 electric snapshot. With it off, assumed power still writes schema 3 and electric power schema 4. Versions 1 to 4 open with whole-flight energy off.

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
- bad inputs are refused with plain messages;
- scenario `mission` settings round-trip, and every refusal names its field; the anchor settings;
- the anchor math: east_north() from the anchor to the log's origin, then the turn by the line heading;
- a track exactly on the plan gives zero cross-track error and the plan's coverage, the same raster cell for cell;
- a perfect log of the simulated flight, one fix per line sample, gives the simulated maximum, RMS, mean, time on the line and fix count on every line (review M-1). This holds for the default plan and for lines at 030° in the steady crosswind, and line 2 keeps its 157.0 m run-in error. With its turns as fixes too, a turn point counts only inside a line's window;
- the sample gives its 3 m bias on every line, its 51 fixes in turns and 28 past the lines' ends, its dropout's gap and sidelap, and a CSV with units in its headers;
- a way out or home beside, across or along a line, up to 3 km straight into or out of one, and the wandering fixes of a parked aircraft, change no line's figures and no coverage, even when the whole survey lies more than a quarter of the spacing off its lines. A line flown again counts again and closes the sample's gap, but not more than that quarter off. The survey's own pass keeps its error beside a nearer way home or a better pass flown later. Two far passes over different halves of a line both count, and so do pieces of a line 10 m long between dropouts;
- a survey broken off in the middle of any of its lines, with a straight way home and out again at 10° or 40° to it, counts exactly what was flown on that line, also where the way home crosses the plan's line before. So does one whose lines are all flown 0.4 or 0.47 of the spacing to one side, with the way home at 14° to either side, ahead or behind: each line keeps its error and, to within three, its fixes of the same flight without the battery change. Between two lines, a way into the next run-in stays on that line with its error. A survey at 3° to the plan keeps the errors of every line beside a battery change or a way home. An early turn and a line that weaves in a changing wind stay whole, and a first line that drifts ever farther off in heading hold, by over a spacing, keeps its simulated error. A log that zigzags over the area, whose passes that count go round, counts only those that count every time. Fast logs with noise or rounded positions give the same lines as slow ones;
- each refusal: no position signals, no origin, entirely outside the area, too short, and a line flown against its planned direction, which matches no line.

`tests/test_mission_export.py` states each expected key, version and number with its source instead of reading the exporter's constants. It does not run QGroundControl or SITL, which were a separate check ([what the simulator showed](#what-the-simulator-showed)):
- `measured_import.lat_lon()` inverts `east_north()` to 1e-6 m and 1e-9 degrees at latitudes from −80° to 80°, across the antimeridian, and refuses the poles;
- for a lawnmower, a skip pattern and bulb turns, with lines at 000°, 090° and 037° and anchors at 45° N, 30° W and 62.5° S, 179.995° E, every waypoint placed back by `plan_frame()`, as **Compare with flight log…** places a fix, lands within 1e-6 m of its line's run-in start or run-out end, in flight order, at the plan's height; each line runs along its true heading;
- the plan file is strict JSON with the keys, versions and numbers that QGroundControl v5.1.5 and MAVLink give, and holds waypoints only;
- a wind toward east gives `SIM_WIND_DIR` 270, one toward north 180, toward west 90 and toward south 0, with the speed in m/s, and SITL's own formula gives the wind back; a direction a hair below 0° is written as 0, not 360; Calm and the Steady crosswind give the six parameters, written with up to six decimals; the file is ASCII and reads as SITL's parameter reader reads it (comment lines, names of up to 16 characters, lines of up to 98 characters) and says how to start SITL at the anchor (`--custom-location`); the Variable wind and the Sheared crosswind are refused with the reason, and an unknown wind field is refused.

`tests/test_mission_energy.py`:
- a line leg's energy is its power times its duration, and the level power is the chain's pack power plus the auxiliary load;
- the turn power is the chain at n times the weight and is above the level power; a turn leg's energy is the turn power over its bank time and the level power over the rest; the assumed source's numbers are unchanged;
- the default 25 m/s is refused with the design's range in level flight and in a 30° turn, the survey's and the shared one; 20.5 m/s, the top of the level range, is refused for the turns, and 20 m/s flies; a mission too large for the pack is flagged and names its leg and time;
- the usable energy is the battery's own discharge at the mean power, with the RW3 cells and with a cell profile fitted to `examples/measured/cell-discharge-1a.csv`, `-2a.csv` and `-4a.csv`;
- a negative or non-finite auxiliary load, a load beyond the cells and a 60° turn that the wing cannot hold at 15 m/s are refused, the turn with the speeds where both it and level flight fly; a NumPy number is taken as an auxiliary load;
- the energy CSV has a unit on every physical column and carries the fingerprint, the version and the assumptions; equal designs share a fingerprint whether a number is an int, a float or a NumPy float; the legs, their equality and their CSV are unchanged;
- the worked example's numbers.

`MissionPanelTests` in `tests/test_survey_panel.py`:
- fly a mission from the page and check its results, the table of legs with its Total row, the map and the CSV export;
- a changed input clears the flight;
- gaps are highlighted on the map, and the whole-flight view includes the run-ins;
- the number boxes share the model's limits;
- an impossible plan explains itself and disables **Fly mission**;
- the step fits the narrowest page;
- scenario files keep the mission inputs and the anchor, refusals name the field, and every `examples/survey-*.json` and a schema 2 file load as before, with the default mission;
- **Compare with flight log…** loads the sample, sets the anchor from the first log, names the file and SHA-256, draws the track with its legend entry, fills the table and exports the CSV; a changed input clears the comparison and **Fly mission** compares again;
- each refusal explains itself on the page, and the comparison does not widen it beyond its other cards;
- **Export QGroundControl plan and SITL wind…** writes both files for the default scenario with an anchor, without a flight; for the Variable wind it writes the plan and says why there is no SITL file, in a line that wraps instead of widening the page; it is disabled when the model refuses the plan;
- **Battery power from** starts with **Assumed cruise power**; the chain replaces the assumed inputs, and **Take design from Aerodynamics** is disabled without a design source; a design taken from a source prices the mission, its results and table, and the energy export; a later change is not followed until the design is taken again; a speed outside the design is refused and a short pack flagged; a saved electric scenario keeps the design and its auxiliary load; the card's default design is the guide's and has its fingerprint; a design that the card refuses is not taken, the line under the button says why, and the design taken before is kept; Studio's window connects the two workspaces;
- without an anchor it opens no file dialog, opens **Use your own data** and says under the anchor's fields how to set the anchor, with the fields and the request in view and the cursor in **Anchor latitude, north +**, and the request goes once the anchor is entered; a cancelled dialog writes nothing; an anchor at a pole is refused with the reason; a file that cannot be written is reported, and the plan, the flight, the inputs and the anchor are kept.
