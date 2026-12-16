# Flight power check

The **Flight power check** card sits under the [electric endurance chain](endurance.md) in the Aerodynamics workspace. The chain predicts the battery power an aircraft needs at each airspeed. This card compares that prediction with a flight: it finds the steady, level stretches of a flight log, averages the battery's measured voltage × current at each airspeed and shows the difference. It then fits the parasite drag area, the one aerodynamic input that the chain only assumes.

With a [whole-aircraft polar](aircraft-polars.md) loaded in the chain, the prediction, the fit and the curves use its drag, and the fitted area is the drag that the polar leaves out.

The calculation is in `aerostudio/flight_power.py` and the card in `aerostudio/flight_power_panel.py`. The sample log is synthetic. No public flight has been checked yet, so nothing here says how well the chain predicts a real aircraft.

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

**Use fitted drag area** sets the chain's input to 0.0086 m². The bias becomes +0.23 W, and the endurance that the chain reports at 15.0 m/s falls from 79.7 to 71.0 min.

**Now set the avionics power back to 0 W** and the drag area back to 0.0060 m². The fit answers 0.0094 m², and the withheld RMSE rises from 0.49 to 2.91 W. The withheld errors run from −3.01 W at the slowest airspeed to +4.44 W at the fastest. The power of a drag area grows with V³, so it cannot imitate a constant 5 W: it predicts too little when slow and too much when fast. A trend like this means that an input other than the drag area is wrong. A mass entered too low gives the same trend, and one entered too high gives the opposite. Errors without a trend, no larger than the scatter, are what noise leaves.

## Method

1. **Cells.** The signals are averaged into one-second cells. Battery power is voltage × current, sample by sample. A gap of up to 3 s is interpolated; a longer one is missing.
2. **True airspeed.** V = V_ind √(ρ₀ / ρ(h)), with the 1976 standard atmosphere's density at the logged altitude.
3. **Windows.** A window is kept when it passes every limit below. Windows never overlap. Those within one airspeed band form one speed point, the mean of its windows.
4. **Thrust.** T = D + m g w / V (N), where D is the chain's drag at the point's airspeed V and altitude. The climb rate w is dh/dt + (V/g) dV/dt (m/s), so a gain of speed counts as a gain of height.
5. **Power.** The chain's propellers, motors and controllers turn T into battery power, each of several motors at an equal share of it, and the avionics power is added. With no climb and no avionics power this is exactly the chain's pack power.
6. **Errors** are predicted minus measured. Bias is their mean, and RMSE the root of their mean square.
7. **Fit.** The fitted area has the least sum of squared errors over the speed points.

| Setting | Default | Reason |
|---|---|---|
| Window | 20 s | It averages gusts and control movements, and a run of 30 s still holds one |
| Airspeed band | 2.0 m/s | Room for gusts around a held airspeed |
| Climb limit | 0.30 m/s | A climb of 0.1 m/s takes about 4.9 W in the default case at 15 m/s, where level flight takes 66.3 W. The prediction includes it, so the limit only keeps that correction small |
| Bank limit | 10° | At 10° the wing carries 1.5 % more lift, and the default aircraft has 1.3 % more drag at 15 m/s |
| Lowest airspeed | 8.0 m/s | Leaves out standing and taxiing |
| Avionics power | 0 W | Unknown until you measure it. The card warns while it is 0 W |

**Withheld error.** For each airspeed in turn, the drag area is fitted to the other airspeeds only and used to predict the one left out. This tests the fit on power it has not seen, so it needs at least two airspeeds.

**Chart.** The solid line is the chain in level flight with the entered drag area, and the dashed line with the fitted one; when both areas agree to four decimals, one line stands for both. They use the log's mean altitude and battery voltage, not the study's altitude, and include the avionics power. Each amber point is the measured power less the climb's share. Its bar, the ± in the table, is one standard deviation, over the point's windows, of measured minus predicted, so it moves a little with the chain's inputs. A hollow point is the power measured at an airspeed that the chain refuses.

## Published flights

Studio has not been compared with a real flight yet. The [FliTePlat flights](https://doi.org/10.5258/soton/d3042) (University of Southampton, CC BY 4.0) log the battery voltage, current and airspeed of a twin whose drag was [also measured in a wind tunnel](aircraft-polars.md#enter-drag-coefficients). Their paper alone is not enough for the check, because it gives no flown mass, motor or battery data.

## Exported CSV

**Export comparison CSV…** writes one row per airspeed: the windows and their start times, altitude, climb, voltage, measured, predicted, fitted and withheld power in W, errors, and the reason for a refused airspeed. Every row repeats the entered and fitted drag area, bias, each RMSE with its n, the settings, the log's SHA-256 and signals, the aircraft's inputs and the versions. `flight_power.check_csv()` names every column with its unit.

## Limitations

- The fitted area also takes up errors in the mass, propeller, motor and controller. It makes this chain match this flight; it is not a measurement of drag.
- The measured power is only as good as the current sensor's calibration, and a relative error of the airspeed acts about three times as strongly on the predicted power of the parasite drag.
- Rising or sinking air changes the power without changing the altitude, and the check cannot see it.
- GPS altitude wanders by metres. The standard atmosphere stands in for the day's density.
- A window can begin in the last seconds of a speed change. In a noise-free copy of the sample this puts the fitted area 1.1 % too high, and 0.6 % with an **Airspeed band** of 0.5 m/s. A noisy airspeed may leave few windows in so narrow a band.
- Several motors are taken as equal, so the check cannot show a weak one.
- Only one battery is read. The card warns when the log has a second one, whose power it does not add.
- The chain's 4 A limit for its NASA cells is not applied, because the check stops at the power and does not use the battery model.
- An airspeed outside the wing or propeller data is refused, not extrapolated, and left out of the fit.
