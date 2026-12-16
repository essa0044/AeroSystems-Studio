# Flight power check

The **Flight power check** card sits under the [electric endurance chain](endurance.md) in the Aerodynamics workspace. The chain predicts the battery power an aircraft needs at each airspeed. This card compares that prediction with a flight: it finds the steady, level stretches of a flight log, averages the battery's measured voltage × current at each airspeed and shows the difference. It then fits the parasite drag area, the one aerodynamic input that the chain only assumes.

With a [whole-aircraft polar](aircraft-polars.md) loaded in the chain, the prediction, the fit and the curves use its drag, and the fitted area is the drag that the polar leaves out.

The **Flight** list at the top of the card starts with **Your own flight** and also holds three [measured flights](#measured-flights) of two documented aircraft, which show how well the chain predicts a real one.

The calculation is in `aerostudio/flight_power.py` and the card in `aerostudio/flight_power_panel.py`. The sample log of the worked example is synthetic.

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

In a CSV, name the motor speed `Motor speed (rpm)`. With it, the card also [separates the propulsion from the drag](#where-the-error-is). The check takes it as the propeller's speed. Behind a gearbox, divide it by the reduction, and enter the motor's Kv divided by the same number.

### A table of steady points

A test report or a published figure often gives averages instead of a log. A CSV without a time column is read as such a table, with one row for each airspeed:

```text
True airspeed (m/s),Battery power (W),Altitude (m),Climb (m/s),Battery voltage (V),Motor speed (rpm),Standard deviation (W),Windows
```

Only the true airspeed and the battery power are needed, and `Battery voltage (V)` with `Battery current (A)` can replace the power. The other columns are optional, and so is each of their cells. Without an altitude the check uses that of the wing study, and without a voltage nothing limits the motor. A column of the battery must say "battery" or "pack", because a report may also list the motor's power. Columns whose names say that they were commanded, estimated or calculated are not read.

Two mistakes are refused by name. One is an optional column in a unit that Studio cannot convert, such as `Climb (ft/min)`. The other is a column of time that rises from row to row, because such a file is a log: name that column `Time (s)`.

Every row stays an airspeed of its own, and a table has at most 40. Studio cannot check that the rows were steady, level flight, and the settings other than **Avionics power** do not apply.

## Flying the test

1. Weigh the aircraft ready to fly.
2. With the motor stopped and everything else running, measure the battery's voltage and current. Their product is the avionics power.
3. In calm air, fly straight, level runs of 30 s or more at four or more airspeeds, from slow to fast.
4. Fly each airspeed in both directions, so that a slow drift in the air or in the battery does not fall on one airspeed only.

## Worked example

`examples/measured/flight-power.csv` is a synthetic flight of 440 s at four airspeeds, made from the chain itself with a parasite drag area of 0.0085 m², 5 W of avionics and seeded noise.

1. In the Aerodynamics workspace, press **Reset**. It restores the wing study only, not the chain or the check.
2. In the endurance chain, press **Clear fit** if a thrust-stand fit is loaded, and choose the **Assumed generic propeller**. Set **Parasite drag area** to 0.0060 m², **Propeller diameter** to 0.30 m, **Motor Kv** to 700 rpm/V, **Motor no-load current** to 0.60 A, **Motor resistance** to 0.100 Ω, **Controller efficiency** to 0.95, the cells to 4 in series and 3 in parallel, and **Chain at true airspeed** to 15.0 m/s.
3. Press **Compare with flight log…** and open the sample.
4. Set **Avionics power** to 5 W and leave the other settings at the defaults listed under [Method](#method).

The card finds 16 steady windows of 20 s:

| Airspeed (m/s) | Windows | Climb (m/s) | Measured (W) | Predicted (W) | Difference (W) | Difference (%) | Withheld error (W) |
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

A wrong prediction can come from the drag or from the propulsion, and the battery power alone does not tell which. A measured motor speed does. At a measured speed n (rev/s) the propeller's advance ratio is J = V / (n D), where D is its diameter. Its data then give the thrust C_T ρ n² D⁴ (N) and the torque C_P ρ n² D⁵ / 2π (N m), and the chain's motor and controller turn that torque into battery power. No drag takes part.

- The difference between this power and the measured one is an error of the propeller, motor or controller.
- The difference between this thrust and the one the drag model asks for is mostly an error of the drag.

The card gives both in the text under the chart, shows the power at each airspeed in the column **At motor speed (W)** and marks it with a diamond in the chart. An advance ratio outside the propeller's data is refused.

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

## Measured flights

Choose one in the **Flight** list. The prediction then uses that aircraft, and your own inputs in the chain stay as they are. The inputs are what the builders published or measured. Where they published nothing, a stand-in or an assumption fills the gap. The card lists every input under the table with its source, and marks it as measured, published or assumed.

| Flight | Airspeeds compared | Bias, nothing fitted | RMSE, nothing fitted | Fitted drag area | RMSE with each airspeed withheld |
|---|---|---|---|---|---|
| AtlantikSolar, speeds of 7.4 to 13.5 m/s | 16 of 20 | +10.10 W (+17.8 %) | 10.57 W (18.7 %) | 0.0034 m², published 0.0116 m² | 2.61 W (4.6 %) |
| AtlantikSolar, dawn of the 81-hour flight | 7 | +6.04 W (+13.7 %) | 6.97 W (15.8 %) | 0.0009 m², published 0.0116 m² | 2.83 W (6.4 %) |
| Skywalker X8 with its motor speed, 18 m/s | 1 | −46.15 W (−25.8 %) | 46.15 W (25.8 %) | 0.0096 m² on top of the measured drag coefficients | None, as only one airspeed was flown |

What these flights say about the chain:

- **Before any fit it was 14 to 26 % off.** An endurance planned without a flight can be wrong by as much.
- **After a fit it predicts airspeeds it has not seen to about 3 W**, 5 to 6 % of these flights' power.
- **The fit carries over to another flight of the same aircraft.** With the area fitted to the first AtlantikSolar flight, the dawn flight has a bias of +1.13 W (+2.6 %) and an RMSE of 2.89 W (6.5 %). The other way round it is −2.01 W (−3.5 %) and 3.97 W (7.0 %).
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

### Skywalker X8

NTNU flew this flying wing of 2.1 m span and 3.73 kg on 19 November 2024 to study ice on its wing. The [data set](https://doi.org/10.18710/NNHVBP) gives the mass, the wing and the propeller's wind-tunnel fit, and it logs the motor speed. Studio holds one-second averages of the 53 manoeuvres without ice. Between them lie 65 steady windows of 10 s, all near 17.9 m/s, with a mean of 179.23 W at 4,878 rpm.

- **The propulsion is right to 7 %.** At the measured motor speed the chain asks for 191.09 W, 11.86 W (+6.6 %) more than measured.
- **The drag is too low.** At that speed the propeller's data give 6.52 N of thrust. The drag coefficients from [another wind-tunnel test of this type](https://torarnj.folk.ntnu.no/sysid_paper_icuas.pdf) ask for 4.18 N, and this is where the −46.15 W come from. They hold without elevon deflection, and these manoeuvres move the elevons. NTNU's own [drag model from earlier flights](https://doi.org/10.1007/s13272-025-00816-3) gives about 7.7 N here.

The motor's no-load current is not published. The check assumes 1.6 A, and 0.5 A more or less changes the predicted power by 4.6 W. The avionics power is not published either and is left out.

### Rebuild the tables

`python tools/measured_flights.py` rebuilds each table from the published files, which you download first. Its help lists the four tables and what each one needs. The [dataset registry](datasets.md#registered-datasets) has the checksums and the [notices](third-party-notices.md#measured-flights) the terms.

### Looked for and not used

- The [FliTePlat flights](https://doi.org/10.5258/soton/d3042) (University of Southampton, CC BY 4.0) log the battery voltage, current and airspeed of a twin whose drag was [also measured in a wind tunnel](aircraft-polars.md#enter-drag-coefficients). The site did not answer in December 2026. The paper alone is not enough for the check, because it gives no flown mass, motor or battery data.
- The [Holybro Ranger 2400 laps](https://zenodo.org/records/16992976) (CC BY 4.0) log the battery and airspeed of 120 laps. None of them has a steady window of 20 s and 38 have one of 10 s. The propeller's pitch, the motor's resistance and the load of each lap are not given.

## Exported CSV

**Export comparison CSV…** writes one row per airspeed: the windows and their start times, altitude, climb, voltage, measured, predicted, fitted and withheld power in W, errors, and the reason for a refused airspeed. With a motor speed it adds that speed, the power and thrust it gives and the thrust the drag model asks for. Every row repeats the entered and fitted drag area, bias, each RMSE with its n, the settings, the log's SHA-256 and signals, the aircraft's inputs and the versions. `flight_power.check_csv()` names every column with its unit.

## Limitations

- The fitted area also takes up errors in the mass, propeller, motor and controller. It makes this chain match this flight; it is not a measurement of drag.
- The measured power is only as good as the current sensor's calibration, and a relative error of the airspeed acts about three times as strongly on the predicted power of the parasite drag.
- Rising or sinking air changes the power without changing the altitude, and the check cannot see it.
- GPS altitude wanders by metres. The standard atmosphere stands in for the day's density.
- A window can begin in the last seconds of a speed change. In a noise-free copy of the sample this puts the fitted area 1.1 % too high, and 0.6 % with an **Airspeed band** of 0.5 m/s. A noisy airspeed may leave few windows in so narrow a band.
- Several motors are taken as equal, so the check cannot show a weak one. One measured motor speed is used for all of them.
- The motor is taken to drive the propeller directly. Behind a gearbox, [convert its speed and Kv](#what-the-log-needs).
- Only one battery is read. The card warns when the log has a second one, whose power it does not add.
- The chain's 4 A limit for its NASA cells is not applied, because the check stops at the power and does not use the battery model.
- An airspeed outside the wing or propeller data is refused, not extrapolated, and left out of the fit.
