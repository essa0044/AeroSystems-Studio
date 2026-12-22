# Evidence-weighted systems uncertainty

Use the systems uncertainty experiment to see how uncertainty in equipment ratings affects temperature, charge and unserved power. Runs use the installed project and its current scenario and work offline.

## Run the outage example

1. Use **Project → Open project…** to load `examples/survey-generator-outage.json`. The scenario runs for 45 minutes and disconnects generation at minute 15. [Example project](../examples/survey-generator-outage.json)
2. Select **Uncertainty** under **Analysis** in the sidebar. Open **Samples, seed and spread** and set **Seed** to 57, **Samples** to 512 and **Spread** to 1. **Ratings and their ranges** shows what the experiment will vary, the range used for each input and the evidence behind the nominal value.
3. Select **Run ensemble**. Use **Outcome** to inspect scalar results and **Time history** to inspect the pointwise bands. **What matters most** ranks the inputs for the chosen outcome. For time to empty, backup battery capacity ranks first with these settings. Its measurement suggestion describes a way to narrow its range.
4. Repeat with the same project and settings to reproduce the ensemble. Set **Spread** to 0 and rerun to recover the deterministic traces and results. The battery supplies the 390 W load from minute 15 until minute `15 + 60 × 180 / 390 = 42.69`. That is 27.69 minutes of backup power, with 15 Wh of demand left unserved by minute 45.
5. To freeze the ensemble before a test and compare measurements with it afterwards, select **Record prediction…**. [Prediction records](prediction-records.md)

## Where the input ranges come from

Each varied input is drawn independently from a uniform range around its installed nominal value. **Spread** multiplies the default half-width. A spread of 1 uses the table below. A spread of 0 fixes all inputs at their nominal values. The displayed sampling range reflects any clipping to physical or solver bounds.

| Evidence basis | Default half-width |
| --- | ---: |
| Manufacturer | ±5% |
| Derived | ±10% |
| Assumed | ±20% |
| Synthetic | ±30% |
| Installation override | ±25% |

These percentages are assumed priors for exploring the effect of limited evidence. A manufacturer's value may refer to a particular operating point, and the assigned width is a modelling choice. An installation override takes the project value as its nominal and uses its own prior. The experiment also varies the synthetic bay thermal capacity and passive cooling conductance. [Equipment evidence labels](component-data.md)

## Read the results

- The 5th and 95th percentiles enclose the middle 90% of the sampled values at each plotted time. The 50th percentile is the median. At nonzero spread, histories share a 30-second grid that includes the run endpoints and any in-range fault time. Different runs can contribute to the envelope at different times. Scalar outcome bands are calculated from each run's whole-scenario result, including exact depletion events between plot samples.
- Time to empty is the first battery depletion time measured from the beginning of the scenario. A battery still charged at the end contributes an unobserved (right-censored) depletion time. The reported percentiles and ranking use only runs that depleted within the scenario, so read them with the depletion count. A disconnected battery has no charge or endurance outcome.
- Sensitivity ranks inputs by the magnitude of their Spearman rank correlation with the selected outcome. The sign indicates the direction of association within the sampled cases. The ranking depends on the scenario, prior widths and, for depletion time, which runs depleted. It measures association within the simulated ensemble. The suggested follow-up measurement targets the input range.

## What to measure next

For the outage example, measure usable battery energy in Wh to a defined cutoff at the expected load, temperature and initial charge. This directly informs the capacity range that drives depletion time. For another scenario, follow the measurement suggestion for the input that dominates the outcome you care about. Record the test conditions with the result, especially when using a bench result to set an aircraft installation rating.

The bands quantify variation under the stated priors and the current solver. The original outage example uses a synthetic battery with fixed usable energy. For a pack with discharge data, each draw scales the rated capacity and evaluates usable energy at the resulting load and scenario temperature. Temperature effects depend on the pack's published data. The bay is a single thermal mass. The ensemble holds scenario settings fixed and samples the inputs independently. [Battery evidence](battery-data.md) · [Model evidence and limits](model-evidence.md)

## Electric endurance bands

The Electric endurance chain has a separate seeded ensemble at the selected true airspeed. Open **Uncertainty bands** in the **Endurance** step of Aerodynamics. **Spread** multiplies the input half-widths. Zero spread reproduces the deterministic chain. Each input is sampled independently and uniformly around its nominal value, clipped to physical bounds where applicable. Percentiles use accepted draws only. The reported driver is the input with the largest absolute Spearman correlation with the outcome. A constant outcome has no driver.

| Input | Default half-width and basis |
| --- | --- |
| Parasite drag area, motor Kv, no-load current, resistance | 20% assumed, also for a drag area fitted to a measured flight |
| Motor thermal resistance | 20% of the selected K/W setting, assumed in method 2; positive only |
| Span efficiency | 0.10 absolute, capped at 1 |
| Controller efficiency | 0.05 absolute, capped at 1 |
| E387 section drag | Square root of 3 times equal-lift withheld RMS, interpolated in log Reynolds number from 26.8%, 10.1%, 6.8% at Re 99,744, 199,604, 299,856 |
| Computed section drag | 21% assumed from flow5 E387 comparisons near Re 200,000, also used as an assumption for other sections |
| Whole-aircraft profile drag | 20% assumed |
| APC shaft power | 2.8%, from 1.6% equal-thrust withheld RMS at 4,991 rpm (`uiuc-apc-4991` in the [dataset register](datasets.md)) |
| Other measured propeller shaft power | 20% assumed |
| Generic propeller CT and CP | 20% each, assumed independently |
| NASA RW3 charge | 8.0%, from 4.6% withheld RMS |
| Fitted cell charge | Square root of 3 times the RMS relative withheld time-to-cutoff error, or 20% assumed without a holdout |

The measured error direction does not shift the centre. Other NASA cells missed by more than RW3. The E387 holdout doubles the gap between adjacent runs, so it can overstate interpolation error. Shaft-power error is applied at equal thrust and rejected if it exceeds the momentum-theory limit. Generic coefficient draws can also violate that limit. The default generic design at 15 m/s, seed 57 and 256 draws refused 2 draws. The APC design at its measured diameter refused none of 128 draws.

Mass, altitude, airspeed, wing dimensions, propeller diameter and cell and motor counts remain fixed. Bay conductance, cell heat capacity and controller thermal resistance are omitted because they do not move these four outcomes. Motor thermal resistance affects motor temperature alone. With the default design at 15 m/s, 20% more than the default 3.0 K/W raises the nominal motor temperature by 6.8 °C, from 49.0 °C. Method 2 gives a 38.13–68.78 °C motor band with 256 draws and seed 57. A thrust-stand fit cannot separate motor losses, so it has no motor temperature band or thermal-resistance draw.

As a check, the bundled AtlantikSolar nights gave measured powers of 39.51, 43.71 and 40.49 W. With the published avionics load added, the 256-draw bands were 39.73–57.44, 40.19–58.12 and 41.13–59.54 W. The first and third measurements lie slightly below the bands. Skywalker X8 measured 179.23 W against 108.45–164.82 W. Its published drag model misses the elevon contribution during manoeuvres. The bands do not cover that model discrepancy. The comparisons use level-flight predictions at the reported altitude and speed and do not fit the flights.

The implementation is in `aerostudio/endurance_uncertainty.py`. A saved result records the version, input fingerprint, speed, draw count, seed, spread, drive settings, input ranges, refusal counts and bands. The workspace and the report count refusal reasons that differ only in their numbers together and quote one of them; the saved result keeps each reason. Replay checks the input fingerprint and version before rerunning. Method 1 keeps motor thermal resistance fixed and remains available for replay of earlier records. Method 2 retains the shared input draws and samples motor thermal resistance from the subsequent random stream, so the other three bands retain their earlier values.
