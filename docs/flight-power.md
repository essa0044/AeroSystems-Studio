# Flight power check

The **Flight power check** is in the **Flight test** step of the Aerodynamics workspace. The [electric endurance chain](endurance.md) predicts the battery power an aircraft needs at each airspeed. The check compares that prediction with a flight: it finds the steady, level stretches of a flight log, averages the battery's measured voltage × current at each airspeed and shows the difference. It then fits the parasite drag area, the one aerodynamic input that the chain only assumes. The same log also [measures the battery](#the-battery-in-the-flight), and another flight tests how long that battery lasts.

With a [whole-aircraft polar](aircraft-polars.md) loaded in the chain, the prediction, the fit and the curves use its drag, and the fitted area is the drag that the polar leaves out.

The **Flight** list at the top of the card starts with **Your own flight** and also holds four [measured flights](#measured-flights) of two documented aircraft, which show how well the chain predicts a real one.

The calculation is in `aerostudio/flight_power.py`, the battery's in `aerostudio/flight_battery.py` and the card in `aerostudio/flight_power_panel.py`. The sample logs of the worked examples are synthetic.

## Save and reopen an experiment

In **Aerodynamics**, choose **Save experiment…** or press Ctrl+S. Choose **Open experiment…** in the same workspace to reopen the `.aero` file. **Project → Save project** saves the aircraft project separately. Studio asks about unsaved experiment changes before replacing the workspace or quitting.

The experiment keeps the wing, section overlay, active whole-aircraft polar, propeller, thrust-stand fit, cell or flight battery, operating point, design sweep inputs and flight comparison. The file includes the [optimisation objective and limits](design-sweeps.md#optimise-under-limits) and the motor and controller assumptions. A completed design sweep runs again. Version 1 files reopen with the new limits off. Saving writes version 2. Inactive propeller and battery choices and the selected cell of the grid are session history. The file keeps a thrust-stand fit but not the scores of its withheld rows. The reopened card says so: to see the scores again, fit the original CSV. To use the reopened design in **Survey flight**, choose **Take design from Aerodynamics**. Any design already taken there stays fixed until you take a new one.

**Before sharing**, remember that the file includes source names, hashes, imported model data and the selected signals for your own flights. This includes the last log under **Your own flight** even when a bundled flight is on screen. Studio keeps one-second records or rows of steady points. To change to another airspeed signal, reopen the original log. Bundled flights are identified by their key and source hash. The file limit is 64 MiB. An experiment can compare up to 40 groups of airspeeds per flight.

Studio checks the version, SHA-256 checksum, input structure, sources and calculated results in a separate workspace before replacing the current one. An incompatible file or a result it cannot reproduce leaves the current experiment in place. If Studio has corrected the data of a bundled aircraft since the file was saved, it checks the saved comparison with the earlier data, shows the new one and says so. The checksum detects accidental changes. Someone who edits the file can also recalculate the checksum.

Use **Project → Export engineering report…** for a [standalone HTML report](engineering-report.md). Including the experiment file is optional.

## Test a prediction on a second flight

Choose **Flight test** at the top of **Aerodynamics**. **Flight power check** is a live comparison, which can change as you edit the aircraft. **Two-flight test** keeps its own inputs and scores. Its three buttons follow one another, and a tick marks each step that is done.

1. For a worked example, select **AtlantikSolar, speeds of 7.4 to 13.5 m/s** in **Flight**. For your own aircraft, enter its design in the endurance chain, keep **Your own flight** selected and use **Prediction settings** to set avionics power and window limits before opening a log.
2. Choose **Freeze prediction**. To keep evidence of a prediction before the flight, save a copy now and keep its prediction identifier separately. Freezing after looking at the data is useful for practice but does not demonstrate a prediction made in advance.
3. For your own aircraft, open the first flight with **Compare with flight log…**. Choose **Fit current flight as A**. At least two distinct supported airspeeds are needed. The test fits only the extra drag area and keeps the original prediction. The error with one point left out at a time still describes flight A.
4. Choose **Test on dawn flight** for the example, or **Test on flight B…** and choose a separate log or table of the same aircraft. The original model and the model calibrated on A both use B's observed conditions. Neither model is fitted to B. Compare the number of speeds, bias and RMSE, then open **Flight B at each airspeed** to see the individual errors. The row above it says whether the evidence is complete. At least one speed must be supported by both predictions.
5. Save the experiment again to keep both flights. Reopen it and check the same scores. **Clear test** removes the frozen record from the workspace and leaves the live comparison alone.

For [ETH Zurich's AtlantikSolar](#atlantiksolar), the fit on 16 of 20 speeds changes the extra drag area from 0.01160 to about 0.00342 m². On the seven dawn speeds, mean power bias falls from +13.7% to +2.6% and RMSE from 6.97 W to 2.89 W. Reversing the flights gives −3.5% bias on the 16 supported speeds. The fitted area can absorb errors in the propeller and other inputs.

The prediction identifier covers the model and settings. The saved reference curve uses level flight at the entered altitude and omits the voltage limit because the log is still unknown. Scoring uses the flight's actual conditions where supplied. Studio refuses a flight B with the same file hash or the same measured battery power as flight A, such as one log saved twice. The checks work in either order.

- **Logs of equal length** match when the power at each second differs by at most 1% of the largest absolute power in either log. This usually covers a log saved again with two decimals.
- **Logs of different lengths** match when the entire shorter power trace appears unchanged within the longer one at a whole-second offset, with the same gaps. The shorter trace must contain at least 20 distinct finite power readings. A constant setting alone tells us little about where a recording came from.
- **Tables** match when they have the same number of rows and the airspeed and power in every pair agree within 0.1% of the larger absolute value for that quantity. Reordering readings at the same airspeed preserves the pairs.

A rounded or resampled excerpt, two partly overlapping extracts, or a short or nearly constant trace can escape these checks. Verify the original recording, aircraft, instrumentation, airspeed signal and test conditions yourself before calling a flight independent.

## What the log needs

The log needs an airspeed, an altitude, and the battery's voltage and current. Roll is optional, but without it turns are not excluded. A ground speed does not replace the airspeed, because it includes the wind. A CSV with this header works:

```text
Time (s),True airspeed (m/s),Altitude (m),Roll (deg),Battery voltage (V),Battery current (A)
```

The airspeed column's name must contain "airspeed", so rename one called `TAS (m/s)` or `IAS (m/s)`. With "true" or "TAS" as a separate word in it, as in `TAS airspeed (m/s)`, the airspeed is true. Any other airspeed is read as indicated and converted. From PX4 `.ulg` and ArduPilot `.bin` logs the check uses these [signals](measured-data.md#flight-logs):

| Quantity | Signal |
|---|---|
| Airspeed | `airspeed_m_s`, the sensor's indicated airspeed. Otherwise an autopilot estimate, which the card labels and warns about: `true_airspeed_estimate_m_s` (PX4 only) or `airspeed_estimate_m_s` |
| Altitude | `altitude_m`, from GPS |
| Battery | `battery_voltage_v` and `battery_current_a` |
| Roll | `roll_deg`, the autopilot's estimate |
| Motor speed, optional | `motor_speed_rpm`, from the `ESC` messages of an ArduPilot log. Studio does not read a PX4 log's motor speed |

The card warns when ArduPilot's or PX4's simulator wrote the log. It then calls the log's values simulated instead of measured, and takes no battery from it.

In a CSV, name the motor speed `Motor speed (rpm)`. With it, the card also [checks power at the recorded speed](#where-the-error-is). The check takes it as the propeller's speed. Behind a gearbox, divide it by the reduction, and enter the motor's Kv divided by the same number.

### A table of steady points

A test report or a published figure often gives averages instead of a log. A CSV without a time column is read as such a table, with one row for each airspeed:

```text
True airspeed (m/s),Battery power (W),Altitude (m),Climb (m/s),Battery voltage (V),Motor speed (rpm),Standard deviation (W),Windows
```

Only the true airspeed and the battery power are needed, and `Battery voltage (V)` with `Battery current (A)` can replace the power. The other columns are optional, and so is each of their cells. Without an altitude the check uses that of the wing study, and without a voltage nothing limits the motor. A column of the battery must say "battery" or "pack", because a report may also list the motor's power. Columns whose names say that they were commanded, estimated or calculated are not read.

Two mistakes are refused by name. One is an optional column in a unit that Studio cannot convert, such as `Climb (ft/min)`. The other is a column of time that rises from row to row, because such a file is a log: name that column `Time (s)`.

Every row stays an airspeed of its own, and a table has at most 40. Studio cannot check that the rows were steady, level flight, and the settings other than **Avionics power** do not apply.

See [whole-aircraft validation](matched-flight-validation.md) for the aircraft record, sensor channels, CSV header and independent holdout criteria.

## Flying the test

1. Weigh the aircraft ready to fly.
2. With the motor stopped and everything else running, measure the battery's voltage and current. Their product is the avionics power.
3. In calm air, fly straight, level runs of 30 s or more at four or more airspeeds, from slow to fast.
4. Fly each airspeed in both directions, so that a slow drift in the air or in the battery does not fall on one airspeed only.
5. To [measure the battery](#the-battery-in-the-flight) too, start with it full, climb or add throttle a few times, and land with little charge left.

## Worked example

`examples/measured/flight-power.csv` is a synthetic flight of 440 s at four airspeeds, made from the chain itself with a parasite drag area of 0.0085 m², 5 W of avionics and seeded noise.

1. In the Aerodynamics workspace, press **Reset**. It restores the wing study only, not the chain or the check.
2. In the endurance chain, press **Clear fit** if a thrust-stand fit is loaded, and choose the **Assumed generic propeller**. Set **Parasite drag area** to 0.0060 m², **Propeller diameter** to 0.30 m, **Motor Kv** to 700 rpm/V, **Motor no-load current** to 0.60 A, **Motor resistance** to 0.100 Ω, **Controller efficiency** to 0.95, the cells to 4 in series and 3 in parallel, and **At true airspeed** to 15.0 m/s.
3. Press **Compare with flight log…** and open the sample.
4. Set **Avionics power** to 5 W and leave the other settings at the defaults listed under [Method](#method).

The card finds 16 steady windows of 20 s:

| Airspeed (m/s) | Windows | Climb (m/s) | Measured (W) | Predicted (W) | Error (W) | Error (%) | Withheld error (W) |
|---|---|---|---|---|---|---|---|
| 12.97 | 4 | +0.00 | 64.47 ± 0.92 | 59.67 | −4.79 | −7.4 | +0.50 |
| 15.95 | 4 | +0.03 | 88.30 ± 1.29 | 79.56 | −8.74 | −9.9 | +0.29 |
| 18.96 | 4 | +0.02 | 125.47 ± 1.54 | 110.98 | −14.49 | −11.5 | +0.16 |
| 21.99 | 4 | +0.00 | 182.05 ± 1.00 | 159.05 | −23.00 | −12.6 | −0.76 |

The bias is −12.75 W (−11.1 %) and the RMSE 14.47 W (12.6 %), n = 4. The fitted drag area is 0.0086 m², and it leaves an RMSE of 0.32 W. Each airspeed predicted from a fit without it gives an RMSE of 0.49 W.

**Use fitted drag area** sets the chain's input to 0.0086 m². The bias becomes +0.23 W, and the endurance that the chain reports at 15.0 m/s falls from 79.0 to 70.1 min.

**Now set the avionics power back to 0 W** and the drag area back to 0.0060 m². The fit answers 0.0094 m², and the withheld RMSE rises from 0.49 to 2.91 W. The withheld errors run from −3.01 W at the slowest airspeed to +4.44 W at the fastest. The power of a drag area grows with V³, so it cannot imitate a constant 5 W: it predicts too little when slow and too much when fast. A trend like this means that an input other than the drag area is wrong. A mass entered too low gives the same trend, and one entered too high gives the opposite. Errors without a trend, no larger than the scatter, are what noise leaves.

## Method

1. **Cells.** The signals are averaged into one-second cells. Battery power is voltage × current, sample by sample. A gap of up to 3 s is interpolated; a longer one is missing.
2. **True airspeed.** V = V_ind √(ρ₀ / ρ(h)), with the 1976 standard atmosphere's density at the logged altitude.
3. **Windows.** A window is kept when it passes every limit below. Windows never overlap. Those within one airspeed band form one speed point, the mean of its windows.
4. **Thrust.** T = D + m g w / V (N), where D is the chain's drag at the point's airspeed V and altitude. The climb rate w is dh/dt + (V/g) dV/dt (m/s), so a gain of speed counts as a gain of height.
5. **Power.** The chain's propellers, motors and controllers turn T into battery power, each of several motors at an equal share of it, and the avionics power is added. With no climb and no avionics power this is exactly the chain's pack power.
6. **Errors** are predicted minus measured. Bias is their mean, and RMSE the root of their mean square.
7. **Fit.** The fitted area has the least sum of squared errors over the speed points.

### Where the error is

The chain first works out how much thrust the aircraft needs and finds the propeller speed that gives that thrust. A second calculation uses the recorded speed directly. At n revolutions per second the advance ratio is J = V / (n D), where D is the propeller diameter. The propeller data give thrust C_T ρ n² D⁴ (N) and torque C_P ρ n² D⁵ / 2π (N m). The same motor, controller and avionics model turns that torque and speed into battery power.

Under **Errors at each airspeed**, **At motor speed (W)** and the chart’s diamonds show the second calculation. The drag model can refuse an airspeed where the recorded rpm gives a valid advance ratio. Conversely, rpm may be missing or outside the propeller data. **Compare the two biases on the same airspeeds.** When the sets differ, the summary gives both biases on their intersection, or says that it is empty. Each percentage uses the mean measured power on that set. Averages give each airspeed equal weight.

- A change in power when you supply rpm tells you how much the predicted operating point matters. Both the drag estimate and the propeller’s thrust curve affect the predicted rpm.
- Any error left at recorded rpm can come from the torque curve, electrical losses, other loads, measurements or averaging. Even a small mean bias can hide errors of opposite signs. Check the errors at each airspeed before changing a parameter.

| Setting | Default | Reason |
|---|---|---|
| Window | 20 s | It averages gusts and control movements, and a run of 30 s still holds one |
| Airspeed band | 2.0 m/s | Room for gusts around a held airspeed |
| Climb limit | 0.30 m/s | A climb of 0.1 m/s takes about 4.9 W in the default case at 15 m/s, where level flight takes 66.3 W. The prediction includes it, so the limit only keeps that correction small |
| Bank limit | 10° | At 10° the wing carries 1.5 % more lift, and the default aircraft has 1.3 % more drag at 15 m/s |
| Lowest airspeed | 8.0 m/s | Leaves out standing and taxiing |
| Avionics power | 0 W | Unknown until you measure it. The card warns while it is 0 W |

**Withheld error.** For each airspeed in turn, the drag area is fitted to the other airspeeds only and used to predict the one left out. This tests the fit on power it has not seen, so it needs at least two airspeeds.

**Chart.** The solid line is the chain in level flight with the entered drag area, and the dashed line with the fitted one; when both areas agree to four decimals, one line stands for both. They use the log's mean altitude and battery voltage, not the study's altitude, and include the avionics power. Each amber point is the measured power less the climb's share. Its bar, the ± in the table, is one standard deviation, over the point's windows, of measured minus predicted, so it moves a little with the chain's inputs. A hollow point is the power measured at an airspeed that the chain refuses, and a diamond the power that the measured motor speed asks for.

## The battery in the flight

A log also measures the battery that flew. The voltage against the charge drawn gives its discharge curve, and the voltage's fall when the current rises gives its resistance. Open **The battery in this flight** for the charge, the voltage at the start and the end, and the resistance. **Use this flight's battery** adds that battery to **Cell profile** in the **Endurance** step and flies on it. Another flight of the same cells then tests how long it lasts.

First set **Cells in series** and **Cells in parallel** to the pack that flew. The log must hold one discharge of at least two minutes without charging, in which the current changes. Idle time before and after the flight is left out.

Then check the voltages per cell that the card gives. Studio refuses a pack only when its median voltage is outside 2.8 to 4.4 V per cell, so a wrong number of cells can pass: four lithium-polymer cells entered as five look like five lithium iron phosphate cells.

### Worked example: one flight tests another

`examples/measured/flight-battery-first.csv` and `flight-battery-second.csv` are two synthetic flights of 54 and 29 min on the same 4S3P pack. They are made from the chain with a parasite drag area of 0.0085 m², 5 W of avionics, cells like NASA RW3 with 0.12 Ω each, and seeded noise.

1. Set the chain and the avionics power as in the [worked example](#worked-example) above.
2. Press **Compare with flight log…** and open the first flight. In 54.0 min each cell gave 1.55 Ah, from 4.00 to 3.51 V, with a resistance of 120 mΩ.
3. Press **Use this flight's battery**. The endurance at 15.0 m/s falls from 79.0 to 62.6 min, because it now ends where that flight ended and not at NASA's 3.20 V cutoff.
4. Open the second flight. The battery was between 3.96 and 3.59 V per cell in both flights, and the second one took 27.1 min from one to the other. The first flight's battery gives 26.9 min (−0.7 %) at the second flight's own power, 101.3 W on average, but 30.5 min (+12.3 %) at the power that the chain predicts, 90.4 W on average.
5. Press **Use fitted drag area**. The chain now predicts 101.4 W, and that gives 26.9 min (−0.8 %).

So the battery was right, and the 12.3 % came from the drag area.

### How the battery is measured and tested

1. **Flight.** It runs from the first to the last moment at which the current, averaged over 10 s, is more than a tenth of a strong one (the 90th percentile of these averages). Before and after it the voltage recovers slowly while almost no charge is drawn, and the fit would take that for resistance. A long cruise at a small current after a strong climb can fall outside too. When the log holds more than 5 % of the flight's charge outside it, the card says how much.
2. **Charge.** The current is integrated over the flight. A gap of up to 10 s is bridged. After a longer one the charge drawn is unknown, so the battery is not measured.
3. **Curve and resistance.** Least squares fits V = u(q) − (I − I₀) R, where V (V) and I (A) are the pack's voltage and current, q (Ah) is the charge drawn and I₀ the mean current. The curve u(q) has up to 23 straight pieces of equal charge. R (Ω) includes the wiring up to the sensor. A flight is refused when the standard error of R is more than a quarter of R.
4. **Noise.** Noise in the current sensor would make R too small. The fit therefore takes the current 6 s later as its instrument: that still follows the battery's current, but has other noise. The one-minute averages of the [nights](#three-nights-on-one-battery) hold little noise, and there the fit uses the current itself.
5. **One cell** has the pack's voltage over the cells in series, and its charge and current over those in parallel.
6. **In the chain** the cell gives a constant power, as in the [chain's equations](endurance.md#equations). The endurance is the time from the charge at which the flight began to the charge at which it ended. An airspeed at which the cells would leave the currents of the flight, from the 1st to the 99th percentile, is refused.
7. **The test.** A state of charge is the voltage that a cell would have at the first flight's mean current. The first flight's resistance moves the second flight's voltages to that current. The card takes the highest and the lowest state that both flights had, each at the middle of a straight piece, where the fit is surest. The highest counts from the peak of the voltage on, because a cold battery's voltage can rise at first. Between them, the first flight's battery gives the second flight's power at every moment. The predicted time is the measured time × the charge that the battery holds between the two states ÷ the charge that this power takes from it.
8. **Two powers.** The first time uses the second flight's own power, so it tests the battery alone. The second one multiplies that power by predicted ÷ measured over the steady windows, so it tests the whole chain. A time is refused when more than half of the charge would be drawn at currents that the first flight did not have.

With the noise of the two samples drawn again 40 times, the first error is −0.2 % on average, with a standard deviation of 0.5 %. Without noise it is −0.3 %, because the straight pieces cut the bends of the battery's curve.

## Measured flights

Choose one in the **Flight** list. The prediction then uses that aircraft, and your own inputs in the chain stay as they are. The inputs are what the builders published or measured. Where they published nothing, a stand-in or an assumption fills the gap. **Sources and method** lists every input with its source and marks it as measured, published or assumed.

| Flight | Airspeeds compared | Bias, nothing fitted | RMSE, nothing fitted | Fitted drag area | RMSE with each airspeed withheld |
|---|---|---|---|---|---|
| AtlantikSolar, speeds of 7.4 to 13.5 m/s | 16 of 20 | +10.10 W (+17.8 %) | 10.57 W (18.7 %) | 0.0034 m², published 0.0116 m² | 2.61 W (4.6 %) |
| AtlantikSolar, dawn of the 81-hour flight | 7 | +6.04 W (+13.7 %) | 6.97 W (15.8 %) | 0.0009 m², published 0.0116 m² | 2.83 W (6.4 %) |
| AtlantikSolar, three nights on its battery | 3 | +7.10 W (+17.2 %) | 7.34 W (17.8 %) | None fits, because rising air helped the flight | None |
| Skywalker X8 with its motor speed, 18 m/s | 1 | −42.80 W (−23.9 %) | 42.80 W (23.9 %) | 0.0089 m² on top of the measured drag coefficients | None, as only one airspeed was flown |

What these flights say about the chain:

- **Before any fit it was 14 to 24 % off.** An endurance planned without a flight can be wrong by as much.
- **After a fit it predicts airspeeds it has not seen to about 3 W**, 5 to 6 % of these flights' power.
- **The fit carries over to another flight of the same aircraft.** With the area fitted to the first AtlantikSolar flight, the dawn flight has a bias of +1.13 W (+2.6 %) and an RMSE of 2.89 W (6.5 %). The other way round it is −2.01 W (−3.5 %) and 3.97 W (7.0 %). On the three nights, which had rising air, the area of the first flight leaves a bias of +2.64 W (+6.4 %).
- **The battery is right to within 0.4 % and the endurance as wrong as the power.** The battery measured in one night gives the time that another night took between two states of charge to within 0.4 %. At the power that the chain predicts, that time is 9 to 18 % too short, or 0 to 10 % with the drag area of the first AtlantikSolar flight.
- **The fitted area is not a drag measurement.** 0.0009 m² is far too little for the fuselage and tail of a 5.7 m aircraft. Here the fit mostly makes up for the propeller, which the next section explains.

`python -m aerostudio.datasets` recomputes these errors, and `tests/test_measured_flights.py` checks the numbers of this section against the code.

### AtlantikSolar

ETH Zurich's [AtlantikSolar](https://doi.org/10.1002/rob.21717) is a hand-launched solar aircraft of 5.69 m span and 6.93 kg. In July 2015 it stayed in the air for 81 hours.

- **Speeds of 7.4 to 13.5 m/s.** The 20 points of Figure 13 of the paper, read from the figure, where one pixel is 0.003 m/s and 0.04 W. Each is an average over 200 s, flown in circles at a constant altitude shortly after sunrise. The four slowest, up to 7.6 m/s, need more lift than the E387 data hold, so the chain refuses them.
- **Dawn of the 81-hour flight.** Seven averages from the [flight's log](https://doi.org/10.3929/ethz-c-000787517), between about 03:53 and 06:30 on 15 July 2015. The tool kept the minutes in which the autopilot flew at one commanded airspeed, the motor ran and the airspeed, climb and bank stayed within the check's limits, and averaged the 6 to 28 such minutes at each commanded airspeed. Single minutes scatter by 3.3 to 6.5 W. Studio uses the log with [ETH Zurich's permission](third-party-notices.md#measured-flights) and holds averages of it, not the log itself.

Two parts of this aircraft have no published data, so others stand in:

- **The propeller.** The stand-in is an Aero-Naut CAM folding 11×10 of the UIUC Propeller Database. It also folds, has the same ratio of pitch to diameter and was tested near the same Reynolds number. The flown propeller, however, was redesigned and tested in a wind tunnel for this aircraft's level flight, and the paper credits its low power to that. Its design assumes an efficiency of 0.62 for propeller, gearbox, motor and controller together, where this chain gives 0.58 at the slowest airspeed compared and 0.51 at the fastest. At 0.62 throughout, the bias of +10.10 W would be +2.30 W (+4.1 %).
- **The wing section.** The E387 stands in for the MH139-F.

The motor's losses are assumed too, chosen to give the 80.6 % efficiency that the paper reports for level flight. They can be divided between the no-load current and the resistance in other ways. With 0.15 to 0.45 A instead of 0.30 A at the same efficiency, the bias is +9.52 to +10.76 W and the withheld RMSE 2.43 to 2.78 W. The paper does not give the altitude of the first flight, and the check uses the 578 m of the second. At 800 m the bias is +10.09 W.

#### Three nights on one battery

From 21:15 to 05:45 local time the solar panels gave nothing, and AtlantikSolar flew on its 6S10P battery alone. It did so on three nights in a row, and Studio holds one-minute averages of them, 510 for each night. Each night measures the battery:

| Night | Pack's charge | A cell's voltage | A cell's resistance | RMSE of the fit |
|---|---|---|---|---|
| 1 | 14.90 Ah | 4.07 to 3.62 V at 0.176 A | 227 mΩ | 1.1 mV |
| 2 | 16.23 Ah | 4.06 to 3.58 V at 0.191 A | 223 mΩ | 1.0 mV |
| 3 | 14.49 Ah | 4.08 to 3.64 V at 0.171 A | 224 mΩ | 0.9 mV |

The battery of each night predicts how long the other two took between the states of charge that both had, at their own power:

| Night predicted | Battery from night | States of charge | Measured | Predicted | Error |
|---|---|---|---|---|---|
| 1 | 2 | 4.05 to 3.62 V | 8.07 h | 8.05 h | −0.3 % |
| 1 | 3 | 4.06 to 3.65 V | 7.86 h | 7.83 h | −0.3 % |
| 2 | 1 | 4.05 to 3.63 V | 7.24 h | 7.25 h | +0.2 % |
| 2 | 3 | 4.05 to 3.65 V | 6.87 h | 6.86 h | −0.2 % |
| 3 | 1 | 4.06 to 3.65 V | 7.46 h | 7.48 h | +0.2 % |
| 3 | 2 | 4.05 to 3.64 V | 7.18 h | 7.20 h | +0.2 % |

The card shows nights 2 and 3 with the battery of the night before, and night 1 with that of night 2. At the power that the chain predicts, the same three times are off by:

| Night | Airspeed | Measured | Predicted | Time, published drag area | Time, drag area fitted to Figure 13 |
|---|---|---|---|---|---|
| 1 | 8.57 m/s | 40.5 W | 49.4 W, +22.0 % | −18.5 % | −9.8 % |
| 2 | 8.40 m/s | 43.7 W | 48.2 W, +10.4 % | −9.3 % | −0.1 % |
| 3 | 8.32 m/s | 39.5 W | 47.3 W, +19.8 % | −16.6 % | −8.2 % |

The chain flies in still air, and these nights had rising air. In night 1 the battery gave less than 8 W for 49 minutes, with the motor stopped, while the aircraft sank by only 0.01 m/s on average. Night 3 had 9 such minutes. Night 2 had none, and the chain predicts it best.

The nights do not test a cold battery, an old one or another type. It was one battery, at about 25 to 30 °C, over three days.

### Skywalker X8

NTNU flew this flying wing of 2.1 m span and 3.73 kg on 19 November 2024 to study ice on its wing. The [data set](https://doi.org/10.18710/NNHVBP) gives the mass, the wing and the propeller's wind-tunnel fit, and it logs the motor speed. Studio holds one-second averages of the 53 manoeuvres without ice. Between them lie 65 steady windows of 10 s, all near 17.9 m/s, with a mean of 179.23 W at 4,878 rpm.

- **The chain predicts 4,490 rpm.** At the measured motor speed the chain asks for 194.78 W, 15.55 W (+8.7 %) more than measured. This is a shift of +58.35 W from the original prediction of 136.42 W. It reverses the sign of the error. With the assumed motor parameters, the motor alone needs 185 W there, before the controller, and the battery gave 179 W.
- **The thrust estimates disagree.** At the recorded speed the propeller data imply 6.52 N of thrust. Coefficients from [a separate wind-tunnel test](https://torarnj.folk.ntnu.no/sysid_paper_icuas.pdf#page=3) and the small climb term ask for 4.18 N. The coefficients assume zero elevon deflection. The flight included control manoeuvres. This difference is consistent with missing drag, but the propeller fit also affects the predicted rpm and the thrust inferred from recorded rpm.

[NTNU’s model from the 2023 flights](https://doi.org/10.1007/s13272-025-00816-3) gives about 7.7 N here using the thrust coefficient at the recorded speed. [The later clean flight model, Table 14](https://doi.org/10.1017/aer.2026.10234) gives 6.3 N at 18 m/s, from the 113 W of modelled drag power. Its 175.1 W electrical estimate uses an apparent efficiency derived from flight measurements. That is a useful check at one speed. It cannot establish the electrical efficiency or a drag correction across a range of speeds. Studio keeps the wind-tunnel prediction separate from the extra 0.0089 m² fitted to this flight.

**Motor and controller.** NTNU's paper on the 2023 flights names a Hacker A40-12S V2 of 608 rpm/V and 0.017 Ω and a Jeti SPIN Pro 66. The paper on this flight names neither, so Studio takes the same ones. The no-load current of 2.0 A at 8.4 V is on page 10 of [Hacker's 2016 catalogue](https://www.hacker-motor.com/daten/kataloge/Hacker-Katalog-2016-Gesamt-Web.compressed.pdf), for the A40-12S V4 with the same 610 rpm/V and 0.017 Ω. An earlier, lighter A40-12S had 2.8 A ([2010 manual](https://www.hacker-motor.com/daten/anleitungen/Hacker-A40-14Pole-Anleitung.pdf)). 0.5 A more or less changes the predicted power by 4.2 W, and the power from the motor speed by 4.6 W. The controller's efficiency and the avionics power are not published. The check assumes 95 % and leaves the avionics out.

Studio 0.4.0 and 0.4.1 assumed 1.6 A, which gave −46.15 W (−25.8 %). An experiment saved there still opens, and Studio says that its comparison shows new figures.

### Rebuild the tables

`python tools/measured_flights.py` rebuilds each table from the published files, which you download first. Its help lists the five tables and what each one needs. The [dataset registry](datasets.md#registered-datasets) has the checksums and the [notices](third-party-notices.md#measured-flights) the terms.

### Same drive in flight and in a tunnel

The separate [TU Delft Cyclone comparison](cyclone.md) predicts right controller input with a map measured on the same propulsion system. It scores 70 of 87 seconds, with a bias of −0.185 W and an RMSE of 1.846 W. The source provides one drive channel. Doubling that channel would assume equal power on both sides and omit all other equipment. Studio keeps it separate from these battery checks.

The [additional Cyclone recording](cyclone.md) scores 37 of 110 seconds. The [Southampton comparison](measurement-checks.md#southampton-flight-power) checks one electrical channel on two withheld flights against Flight 21. The combined current is double the second channel wherever recorded. The [X8](measurement-checks.md#skywalker-x8-voltage-response) and [AtlantikSolar](measurement-checks.md#atlantiksolar-monitor-agreement) checks test voltage response and monitor agreement separately.

### Looked for and not used

- The [Holybro Ranger 2400 laps](https://zenodo.org/records/16992976) (CC BY 4.0) log the battery and airspeed of 120 laps. None of them has a steady window of 20 s and 38 have one of 10 s. The propeller's pitch, the motor's resistance and the load of each lap are not given.

## Exported CSV

**Export comparison CSV…** writes one row per airspeed: the windows and their start times, altitude, climb, voltage, measured, predicted, fitted and withheld power in W, errors, and the reason for a refused airspeed. The CSV includes the predicted propeller speed at the entered drag area (`predicted_motor_speed_rpm`), the recorded speed, the power and thrust it gives and the thrust required. The column `power_change_at_recorded_rpm_w` is power at recorded rpm minus the original prediction. It is blank unless both predictions exist. When the flight tests a battery, the columns that start with `duration_` give that battery, the pack of the flight tested, the two states of charge, the measured and predicted times and the mean power behind each. Every row repeats the entered and fitted drag area, bias, each RMSE with its n, the settings, the log's SHA-256 and signals, the simulator if one wrote the log, the aircraft's inputs and the versions. `flight_power.check_csv()` names every column with its unit.

## Limitations

- The fitted area also takes up errors in the mass, propeller, motor and controller. It makes this chain match this flight; it is not a measurement of drag.
- The measured power is only as good as the current sensor's calibration, and a relative error of the airspeed acts about three times as strongly on the predicted power of the parasite drag.
- Rising or sinking air changes the power without changing the altitude, and the check cannot see it.
- GPS altitude wanders by metres. The standard atmosphere stands in for the day's density.
- A window can begin in the last seconds of a speed change. In a noise-free copy of the sample this puts the fitted area 1.1 % too high, and 0.6 % with an **Airspeed band** of 0.5 m/s. A noisy airspeed may leave few windows in so narrow a band.
- Several motors are taken as equal, so the check cannot show a weak one. One measured motor speed is used for all of them.
- The motor is taken to drive the propeller directly. Behind a gearbox, [convert its speed and Kv](#what-the-log-needs).
- Only one battery is read. The card warns when the log has a second one, whose power it does not add.
- The chain's 4 A limit for its NASA cells is not applied, because the check does not use those cells.
- An airspeed outside the wing or propeller data is refused, not extrapolated, and left out of the fit.
- A battery measured in flight holds only the charge that this flight drew. A flight that began half empty gives about half the endurance of a full battery, and the card cannot tell. Begin with a full one and land with little charge left.
- It is that battery at its age and temperature in that flight, so test it on a flight that began with the battery about as warm. The resistance holds what the voltage does within one straight piece of the curve, 1 to 4 min in the samples and 14 to 51 min in the nights. What it does more slowly goes into the curve.
- A rest inside the flight that measures the battery, such as a landing, raises the resistance when the voltage recovers slowly. In a made-up flight with 15 minutes on the ground and a slow recovery of 0.13 V per cell, the next flight's time came out 2.3 % too long.
- A current sensor that reads 5 % too much changes the charge and the power alike, so the battery's own time does not show the error. The time at the chain's power does.
