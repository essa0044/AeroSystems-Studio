# Handover: survey energy over the whole flight

Written on 20 December 2026, when Essa asked the session `claude-whole-flight` to stop.

Today the survey's energy starts on the first line, with the aircraft already at height. This task adds the climb from a home point, the way to the first line, the way back, the descent and a landing reserve. It extends roadmap item 7.3.

**No feature code, test or guide text exists yet.** What exists is the design below, the climb limits it has to respect, and [the script](../tools/whole_flight_limits.py) that computed them (`python tools/whole_flight_limits.py`). Nothing here holds up the release of v0.4.0. Leave this note and the script out of `main`.

## Left to do, in this order

1. **Claim it.** Pull `main` and take the row under "Up next" on the [board](https://github.com/essa0044/AeroSystems-Studio/blob/main/docs/knowledge-base/BOARD.md).
2. **Ask Essa about three choices.** My proposals:
   - A default climb rate of 1.0 m/s. The default aircraft manages 1.5 m/s only up to an airspeed of 16 m/s, but 1.0 m/s up to 18 m/s.
   - A default landing reserve of 5 minutes.
   - The aircraft climbs on its way to the first line and descends on its way back, instead of circling over home.
3. **Write the tests first** and watch them fail.
   - `tests/test_mission_energy.py`:
     - Time, distance, mean power and energy of each new leg, and that the total, the usable energy and the reserve include them.
     - The climb against (m g h + drag over the climb) / the chain's efficiency.
     - Wind on both ways: closed forms for calm and steady wind, a separate fine integration for variable and sheared wind.
     - Circles over home when the way is shorter than the climb.
     - Refusals by the propeller data, the cells and the motor's voltage. Each names a climb rate, and that rate works when entered. Also the airspeed at which no climb works.
     - Three descents: gliding, with some power, and with less thrust than the propeller data cover.
     - The landing reserve, and the message when the battery runs out during it.
     - With the option off, the same numbers and the same CSV as today.
   - `tests/test_survey_panel.py`: the inputs, the table, the summary, a version 5 file saved and reopened, and files of versions 1 to 4 unchanged.
4. **Build it** in `aerostudio/mission_energy.py`, then in `aerostudio/survey_panel.py`. Do not change `endurance.py`, `flight_power.py`, the design sweep or the QGroundControl export.
5. **Compare it with today.** Run the old module (`git show d359161:aerostudio/mission_energy.py`) against the new one with the option off, bit for bit, over many missions and designs.
6. **Update the texts in the same commit.**
   - `docs/survey-missions.md`: the energy section (use, equations, assumptions, worked example, CSV columns, limits) and the scenario files.
   - The knowledge-base cards, `CHANGELOG.md`, `docs/roadmap.md` and `docs/next-steps.md`.
   - Then run `kg.py anchors --fix` and `kg.py build --strict` in `docs/knowledge-base`, and `python -m aerostudio.tutor --build-manifest`.
7. **Check and land it.** Run Ruff and the full suite, and have a reviewer who did not write the code try to refute the numbers. Push to `main`, wait for GitHub's checks there, then move the board row to Done.

## The design

These are proposals. Essa has not confirmed them.

- **Interface.** `mission_energy(…, flight=None)`. Without `flight`, every number and the CSV stay as they are today. `WholeFlight` holds the home point (metres east and north of the area's start-left corner, the plan's anchor), the climb and descent rates, and the landing reserve.
- **Legs.** Climb, Way out, the survey's own legs, Way back, Descent, Landing reserve. They are always listed and numbered from 1. `line_number` stays blank for the new ones. New CSV columns appear only when the option is on.
- **Climb and descent on the way.** The climb to height h at rate c lasts h/c, at a horizontal airspeed of √(V² − c²). The rest of the way is level. Whatever does not fit on the way is flown in circles over home. The way back mirrors this. In the guide's example, a climb of 200 m at 1.5 m/s takes 1,990 m through still air. Seen from the area's corner, the first line starts after 422 m and the last line ends 1,590 m away. The guide therefore needs a home several kilometres away to show a level stretch.
- **Wind.** Use the survey's own wind fields (`survey.wind_mps()`) and wind triangle (`survey.lane_velocity()`). The clock is 0 at the start of the first line, so the way out has negative times. The way back starts at `result.total_time_s`. Integrate from the survey towards home in steps of 1 s. Refuse a way on which the aircraft makes no headway.
- **Climb power.** `flight_power.battery_power_w()` at the design's altitude and drag area, plus the auxiliary load. Check three limits in this order:
  1. The propeller data, with the voltage limit set to infinity.
  2. The cells, with `discharge()` at that power.
  3. The motor, at the voltage that the pack holds at its cutoff.

  When one refuses, search downwards in steps of 0.1 m/s and name the highest rate that works.
- **Descent power.** Thrust = drag − m g s / V for the sink rate s. At zero or less the motor is off and only the auxiliary load counts, assuming that the stopped propeller adds no drag. Above zero, use the same relation with a negative climb rate. If the thrust is too small for the propeller data, refuse and name the glide's sink rate, rounded up: 1.1 m/s for the default design at 15 m/s.
- **Landing reserve.** Minutes at level power in circles over home. It is part of the required energy, the total time and the mean power. Today's **Reserve** then shows what is left beyond it. If the battery runs out during it, say that the aircraft gets home and how many of the minutes it has.
- **Usable energy** stays one discharge at the mission's mean power. This overstates it only slightly: by 0.12% with a climb of 133 s at the start, and by 0.44% with one of 10 minutes.
- **Scenario file.** Version 5 is version 4 plus a `mission_flight` object, written only when the option is on. Otherwise Studio keeps writing versions 3 and 4.
- **Panel.** A checkbox in `_MissionSection`, off by default, and five `NumberBox` inputs that say why they are disabled. Do not call it "Show the whole flight": that checkbox already exists for the map.
- **Labels.** With the option on, replace the line "No climb, takeoff or landing…" in `ASSUMPTIONS`. Label these as assumed: flat ground at home's height, no takeoff run or flare, no turns onto or off the ways, the drag of level flight in climb and descent, the glide, and the landing reserve.
- **`ENERGY_VERSION`** stays 1. Its own rule raises it only when the same inputs give other energies.

## How fast the default design can climb

These are model values from Studio's own chain, not measurements. The default design weighs 3.5 kg and has an APC 12×8 propeller, a 700 rpm/V motor, and 4 cells in series by 3 in parallel.

| Airspeed | Highest climb rate | What stops a faster climb |
| --- | --- | --- |
| 15 m/s | 1.6 m/s | Cells |
| 16 m/s | 1.5 m/s | Cells |
| 17 m/s | 1.4 m/s | Cells |
| 18 m/s | 1.3 m/s | Propeller data |
| 19 m/s | 0.8 m/s | Propeller data |
| 20 m/s | 0.3 m/s | Propeller data |
| 20.4 m/s | None works | Propeller data |

With other parts at 15 m/s, which gives the tests a case for each limit:

| Change to the default design | Highest climb rate | What stops a faster climb |
| --- | --- | --- |
| 6 cells in parallel | 2.4 m/s | Propeller data |
| Generic propeller, 6 cells in parallel | 3.5 m/s | Cells |
| Fitted cells | 1.5 m/s | Cells |
| 3 cells in series, 8 in parallel | 1.6 m/s | Motor voltage |
| 480 rpm/V motor, 6 cells in parallel | 1.5 m/s | Motor voltage |

For a check by hand: climbing 200 m at 1.5 m/s and an airspeed of 15 m/s takes 133.3 s at 143.4 W, which is 5.31 Wh. The height takes 6,865 J and the drag 4,657 J. Divided by the chain's efficiency of 0.602 that is 5.31 Wh too. Without a climb, the relation returns the chain's own 60.1 W exactly.

## Traps in the code

Line numbers are those of d359161.

- `battery_power_w()` words its voltage refusal for a flight log: "that the flight's battery held on average" (`flight_power.py:931`). The climb needs its own sentence.
- `_fill_legs()` pairs the survey's legs with the energy legs using `strict=True` (`survey_panel.py:1733`), so extra legs raise an error.
- `read_scenario()` lets only version 4 exceed 64 KiB (`survey_panel.py:833`), and `open_scenario()` reads the aircraft only from version 4 (`survey_panel.py:2530`). Version 5 needs both.
- `tests/test_survey_panel.py:194` to `:200` expect "version 1, 2, 3 or 4" and use version 5 as the invalid one.
- `discharge()` refuses 0 W. Skip it for a glide without an auxiliary load.
- `MissionCase` must not get new fields.

## Found on the way, not fixed

When the motor needs more voltage than the pack holds, `endurance.controller_point()` advises "Add cells in series or choose a lower Kv" (`endurance.py:930`). A lower Kv needs more voltage, so this makes it worse. With 2 cells in series and 8 in parallel at 15 m/s, the motor needs 10.13 V at 500 rpm/V and 6.83 V at 800 rpm/V, and it works at 900 rpm/V. The message should ask for a higher Kv. This task leaves `endurance.py` alone, so fix it separately, for example with the [uncertainty bands](handover-endurance-bands.md).
