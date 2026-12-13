# Evidence-weighted systems uncertainty

Use the systems uncertainty experiment to see how uncertainty in equipment ratings affects temperature, charge and unserved power. Runs use the installed project and its current scenario and work offline.

## Run the outage example

1. Use **Project → Open project…** to load `examples/survey-generator-outage.json`. The scenario runs for 45 minutes and disconnects generation at minute 15. [Example project](../examples/survey-generator-outage.json)
2. Select **Uncertainty** under **Engineering** in the sidebar. Set **Seed** to 57, **Samples** to 512 and **Spread** to 1. Review **Evidence inputs** to see what the experiment will vary, the range used for each input and the evidence behind the nominal value.
3. Select **Run ensemble**. Use **Time history** to inspect the pointwise bands and **Outcome** to inspect scalar results. For time to empty, backup battery capacity ranks first with these settings. The input's measurement suggestion describes a way to narrow its range.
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
