# Handover: uncertainty bands for the Electric endurance chain

Written on 20 December 2026, when Essa asked to stop this task and leave a note.

**The bands do not exist yet.** There is no code for them, no test and no change to Studio. What exists is the preparation: the errors of the chain's steps, measured on withheld data, and a plan. [`tools/endurance_errors.py`](../tools/endurance_errors.py) repeats the measurements with `python -m tools.endurance_errors`.

**The release of v0.4.0 need not wait for this task.** Nothing of it is on `main` except its row on the [board](knowledge-base/BOARD.md). Leave this note and the script out of the release.

## Goal

Endurance, range, pack power and motor temperature are single numbers today. Each should get a band, the 5th to the 95th percentile of a seeded ensemble, and the input that moves it most. The task is done when:

- the same seed gives the same result, and a spread of zero gives today's numbers exactly;
- draws that the chain refuses are counted and shown;
- a run does not block the window, and changing an input marks the old band as outdated;
- the report and the headless result carry the same band, seed and number of draws, with units;
- `.aero` files from earlier versions still open and reproduce;
- tests were written first, guide, card and changelog are updated in the same commit, the full suite passes, someone who did not write it has tried to refute the numbers, and GitHub's checks pass on `main`.

## What was measured

Relative errors against measurements that the step did not use. The mean shows the direction.

| Step | Withheld | Cases | RMS | Mean |
| --- | --- | --- | --- | --- |
| E387 section drag at equal lift | the whole run at Re 99,744 | 14 | 26.8 % | +13.7 % |
| | at Re 199,604 | 15 | 10.1 % | +4.3 % |
| | at Re 299,856 | 13 | 6.8 % | +5.0 % |
| APC propeller, shaft power at equal thrust | the whole sweep at 3,997 rpm | 9 | 1.2 % | −0.8 % |
| | at 4,991 rpm | 6 | 1.6 % | −1.4 % |
| | at 5,964 rpm | 3 | 0.5 % | +0.4 % |
| | one row of the sweep at 3,026 rpm | 14 | 0.6 % | −0.2 % |
| | one row of the sweep at 6,024 rpm | 22 | 0.4 % | −0.1 % |
| Battery charge, random loads | NASA RW3, the chain's cell | 6 | 4.6 % | +3.5 % |
| | NASA RW4 | 6 | 12.0 % | +7.2 % |
| | NASA RW5 | 6 | 9.3 % | +8.1 % |
| | NASA RW6 | 6 | 42.8 % | +36.3 % |
| flow5's polar of the E387, drag at equal lift | tunnel, Re 59,885 and 99,744 | 31 | 28.0 and 23.1 % | −13.9 and −13.2 % |
| | tunnel, Re 199,604 to 458,992 | 45 | 11.9 to 12.9 % | −3.4 to −6.3 % |

The four fitted DMEGC cells miss the time to cutoff of their withheld 2.60 A recording by +0.7 to +1.4 %.

Three things follow:

- **Use the drag error at equal lift.** The chain solves for a fixed lift, but Studio's own hold-out check compares at equal angle. At Re 299,856 that gives 3.3 % instead of 6.8 %.
- **Draw one error for the propeller: its shaft power at equal thrust.** The registry holds the errors of C_T and C_P at 4,991 rpm (0.004836 and 0.002301), but they move together. Drawn separately, an error of that size moves the default design's shaft power by 8 to 13 %. Drawn together, it still moves it by 4 %. The model really misses by 1.6 %.
- **The withheld sweeps are not in the package.** They are in `validation-source-intake/`, so the propeller's 1.6 % needs a place in `aerostudio/data/registry.json` and a test that recomputes it.

## Proposed inputs

A proposal: none of these widths has been tried in an ensemble. Draws are uniform and centred on today's value. For a measured error the half-width is √3 times the RMS error, which gives the draws the same RMS. A measured direction, such as the battery's +3.5 %, belongs in the text and does not shift the band.

| Input | Half-width | Basis of the width |
| --- | --- | --- |
| Parasite drag area, Kv, no-load current, motor resistance, motor K/W | 20 % | assumed, as `EVIDENCE_HALF_WIDTHS` in `uncertainty.py` |
| Span efficiency | 0.10, at most 1 | assumed |
| Controller efficiency | 0.05, at most 1 | assumed |
| E387 section drag | √3 × the RMS above, interpolated in ln Re; about 17 % for the default design | measured. It overstates the error, because leaving out a run doubles the gap |
| APC propeller, shaft power | 2.8 % | measured at 4,991 rpm |
| NASA cell, charge | 7.9 % | measured on RW3. Say that other cells missed by more |
| Fitted cell, charge | √3 × the RMS of its own withheld recordings | measured; assumed if none was withheld |
| Computed section polar | about 21 % from Re 200,000 | flow5 on the E387 only, so an assumption for any other section |
| Generic propeller | 20 % on each coefficient | assumed |
| Drag area fitted on the user's own flight | the check's withheld RMSE in watts, in place of the widths behind pack power | measured |

Mass, altitude, airspeed, wing size, propeller diameter and the numbers of cells and motors are design choices and stay fixed. The bay's conductance, the cells' heat capacity and the controller's K/W move none of the four results, so leave them out and say so.

## Next steps, in this order

1. **Claim the task** on the board again. Saving the band also needs `aero_controls` and `aero_experiment_panel`. On 20 December `claude-design-search` had claimed `aero_controls` and parts of `aero_experiment`, `aero_api` and `aero_report`, so agree on the order first.
2. **Try the proposed widths.** Still open: how many draws of the generic propeller the momentum-theory limit refuses, and whether the band holds the powers measured on the bundled AtlantikSolar and X8 flights.
3. **Write the failing tests, then `aerostudio/endurance_uncertainty.py`** without Qt. Give `chain()` and `drag()` an optional argument for the model errors whose default changes nothing. `flight_power` calls `drag()` as well. One `chain()` takes about 1.3 ms, so 256 draws take about a third of a second.
4. **Add the band to the Electric endurance card.** Copy the background worker of `uncertainty_panel.py`. A new airspeed calls only `update_chain()` and does not emit `changed`, so mark the band as outdated there too.
5. **Add it to the report and the headless result.** `aero_api.invoke()` and the `.aero` reader accept only the fields they know. Save the band as an optional field, as `aero_controls` does with `vsp_geometry`, so that files without one keep their format.
6. **Finish:** `docs/endurance.md`, `docs/uncertainty.md`, `docs/lab-api.md`, `docs/engineering-report.md`, the knowledge-base cards, the changelog, the full suite, the independent review and GitHub's checks.

With a thrust-stand fit the chain has no motor temperature, so its band must say that it is unavailable. Do not change the results of `uncertainty.py`.

Not read yet: `lab_api.py`, `lab_mcp.py`, and how `electric_aircraft.py`, `jsbsim_airframe.py` and `mission_energy.py` read a saved design. Check there that a new optional field does not break them.
