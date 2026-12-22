# Whole-aircraft validation with two matched flights

Use this protocol to test **battery input power versus airspeed for one documented configuration**. A recording alone does not establish accuracy. A power curve also cannot validate a complete mission, battery endurance, or a different airframe.

## Start with the missing evidence

The [2024 NTNU X8 campaign](https://dataverse.no/dataset.xhtml?persistentId=doi%3A10.18710%2FNNHVBP) is the closest current match. The [bundled X8 results](flight-power.md#skywalker-x8) contain 65 steady windows near 17.9 m/s. Repeated windows there cannot establish a multi-speed curve. Ask the data provider for two separately recorded flights of the same configuration covering at least four distinct steady speeds, the files identifying the propeller and its measured wind-tunnel curve, and the channel definitions below.

If those records are unavailable, work with a university lab that can supply matched data from its own approved programme. An aircraft using a propeller already supported by Studio, such as the exact APC Thin Electric 12×8 with [UIUC measurements](https://m-selig.ae.illinois.edu/props/propDB.html), reduces the work needed. Check the actual model, diameter, pitch, blade count, hub and measurement range. A similar size, a static thrust reading, or a different folding propeller does not establish the in-flight curve.

| Evidence in hand | What prevents a matched validation |
| --- | --- |
| [Southampton](measurement-checks.md#southampton-flight-power) | The combined current duplicates the second channel. Obtain independent pack measurements or verified, synchronised measurements of every supply. |
| [TU Delft Cyclone](cyclone.md) | The available electrical measurement covers one ESC. It cannot establish total pack input. |
| [ETH AtlantikSolar](flight-power.md#atlantiksolar) | The worked example substitutes the propeller curve and wing section and lacks usable shaft speed for this check. |
| [NTNU X8](measurement-checks.md#skywalker-x8-voltage-response) | Besides the multi-speed logs, request the controller's efficiency, the auxiliary power, the pack's cell type and confirmation of the motor flown. The [existing check](flight-power.md#skywalker-x8) assumes the first two and takes the motor from NTNU's 2023 flights. |

Permission to use a recording and possession of its measurements are separate. Do not mix the motor data from one aircraft with the drag fit or pack from another and label the result matched.

## Rehearse the comparison with existing data

On **Home**, choose **Start two-flight test**, then **Freeze prediction**, **Fit current flight as A** and **Test on dawn flight**. In the [AtlantikSolar example](first-experiments.md#test-an-aircraft-prediction), 16 supported speeds on A determine the fitted drag. Over seven speeds on B, the original prediction has 6.97 W RMSE and the fitted prediction has 2.89 W RMSE. The fitted prediction still overestimates power by 1.13 W on average. A drag correction can absorb errors in other components. The substitute propeller and section prevent attributing the improvement to drag alone.

## Automatic checks in 0.5.0

A time log needs airspeed, altitude, battery voltage and current. When the signal selector finds several missing or ambiguous requirements, Studio lists them together. Use the [CSV header](../examples/matched-flight-header.csv) for column names and units.

After **Fit current flight as A**, read the evidence notes under **What this test used**. After testing B, a row below the two scores says whether the evidence is complete. Open it to read what is missing. The HTML report and the headless `flight_power` result (`measurement_notes`) include the same checks. Gaps between extracts, missing roll or shaft rpm, estimated signals, possible single-drive electrical measurements, averaged tables, simulations and a generic propeller limit the evidence. Studio also flags mixed sources and flights without shared speeds. Earlier experiments retain their scores.

Studio pairs supported speeds from slowest to fastest, using each speed once. Each pair must agree within half the selected airspeed band (1 m/s by default). For B both predictions must be available. The repeat check pairs only groups with at least two observations per flight, targeting four shared groups. A table's reported counts cannot establish how the original readings were taken. These checks screen data quality. Verify the aircraft configuration, whole-pack sensor locations, flight independence and actual propeller from the source records even when all checks pass.

## What to request from the lab

- Two raw logs with independent flight IDs. Keep the unmodified files, timestamps, units, sensor locations, sampling rates, calibration records, file hashes, attribution and usage terms. Record firmware version and the conversion from raw readings.
- One configuration sheet per flight with aircraft ID, measured take-off mass, payload, wing area, span and chord, section and aircraft drag evidence, control settings, propeller identifier, motor and controller settings, pack chemistry and series/parallel count, state of charge, pack temperature, auxiliary loads and weather. Explain any change. Do not pool incompatible configurations.
- A synchronised time series for measured airspeed, altitude, roll, whole-pack voltage and current, and propeller rpm. Identify airspeed as true or indicated. Ground speed is unsuitable. Use shaft rpm after correcting for gearing, with the matching effective motor Kv. For multiple independent packs, retain each V/I pair and document how simultaneous power is summed. Never infer total current by doubling one branch.
- Measured thrust and torque or power over the relevant shaft speeds and inflow speeds. Record air density and units. For published coefficients retain the definitions, advance ratio, thrust coefficient, power coefficient and rpm for each sweep. Confirm that the actual operating points are bracketed. If Studio does not support the measured propeller, first add and verify the curve and its provenance. Avoid extrapolation.

## Prepare and test

1. Copy the [CSV header](../examples/matched-flight-header.csv) into separate A and B files. This is an empty template for measured values. Use the indicated airspeed header instead if appropriate as described in [log requirements](flight-power.md#what-the-log-needs). Preserve raw sensor channels alongside the converted tables. Check timestamps for gaps and offsets, sensor saturation, current sign and agreement between independent instruments. Compute the voltage–current product at each timestamp before averaging.
2. Before opening the held-out log, agree on the usable speed range, level-flight and turn filters, instrumentation uncertainty, minimum usable windows per speed, acceptance limits for bias and RMSE, and which runs will be held out. Use the [existing recording criteria](flight-power.md#flying-the-test). Target four or more distinct common speed groups with repeated steady observations on both flights. If coverage is inadequate, report it as incomplete. Studio's minimum for calculating a fit is lower.
3. In **Aerodynamics**, enter the measured design and propeller under **Wing** and **Endurance**. Under **Flight test**, open **Prediction settings** and enter the auxiliary demand and comparison settings. Choose **Freeze prediction**, save a copy and retain its prediction ID. Record whether the data had already been seen. The model predicts electrical demand at observed conditions.
4. Use **Compare with flight log…** and **Fit current flight as A** on the first flight. Only the extra drag area is fitted. Save the result. Use **Test on flight B…** on the second recording, without adjusting the model or thresholds. A renamed or clipped copy of A is not independent. If the design changes after seeing B, obtain a new holdout.
5. On the common supported points, report the original and fitted predictions separately. For each, report signed bias (mean predicted minus observed watts), RMSE (square root of mean squared errors), maximum absolute error, per-speed residuals, support counts and every exclusion reason. Inspect the error at measured propeller rpm to distinguish propulsion mismatch from drag mismatch. Do not count neighbouring windows as independent flights.
6. Save the experiment and export the HTML report. Reopen to check the scores. Keep the conversion script, original hashes, experiment, prediction ID, exclusions and agreed criteria together. A failed prediction is a useful result. Claim agreement only for the configuration and conditions actually tested.

For a separate **endurance** claim, also obtain usable capacity and recorded energy to the specified cutoff under matching loads and temperatures. For **survey mission energy**, retain the full time history including transitions and auxiliary demand and compare integrated pack energy in Wh with a frozen mission prediction. A landing reserve is a planning allowance. Count actual consumption separately.
