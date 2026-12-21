# Your own battery in the endurance chain

The **Electric endurance chain** can fly on a cell fitted to its own discharge recordings. Under **Cell profile**, choose:

- **NASA RW3 reference**, the default: one measured 1.00 A discharge, moved to other currents by [a resistance measured on the same cell](endurance.md#the-cell-away-from-100-a);
- **DMEGC R1 measured fit**: the public 0.5C and 2C recordings of one cell, to 2.50 V ([data and terms](battery-load-check.md));
- your own cell, with **Fit cell discharge recordings…**;
- the battery that a flight log measured, with **Use this flight's battery** in the [flight power check](flight-power.md#the-battery-in-the-flight).

The note under the box gives the fit, its error at each withheld load and any warnings.

## What to record

Discharge one cell at two to eight constant currents, from the same starting charge and temperature, and save one CSV for each current. Three or more let Studio check the fit. The currents must enclose what each cell carries in flight.

Each file needs time, voltage and current columns with units, such as `Time (s),Voltage (V),Current (A)`, and one unbroken discharge with positive current. Up to the cutoff, the current must stay within 5 % of its median, and the medians must be at least 0.05 A apart. Studio asks for one cutoff voltage (V), which every recording must reach under load.

## Worked example

Three files in [`examples/measured/`](../examples/measured/) are **synthetic, not measured**. `cell_discharge()` in `tests/test_cell_profile.py` made them with seeded noise from a resistance of 60 mΩ and capacities of 2.10, 2.06 and 1.94 Ah at 1, 2 and 4 A.

1. In the **Endurance** step of **Aerodynamics**, open **Use your own data**. Choose **Fit cell discharge recordings…** and select `cell-discharge-1a.csv`, `cell-discharge-2a.csv` and `cell-discharge-4a.csv`.
2. Enter a cutoff of **3.00** V. The box shows **Your cell, 3 recordings**. The note under **Sources and method** gives 1.00–4.00 A and a median fitted resistance of 60.0 mΩ, the value the files were made with.
3. Read the withheld load: at 2.00 A the predicted time to cutoff is −24.3 s from the recorded one (−0.66 % of 3,708 s), and the voltage RMSE is 13.3 mV. It is short because the true 2 A capacity lies 0.013 Ah above the line between the other two.
4. Set **At true airspeed** to 15.0 m/s. With the default wing, APC propeller and 4S3P pack, the chain gives 94.5 min, 85.1 km and a bay peak of 23.9 °C. The sweep covers 12.5 to 20.5 m/s. At 12.0 m/s the cells would start at 0.98 A, below the lowest recording, so the status line refuses that speed and points to **Best endurance speed**.
5. **Export endurance CSV…** saves the sweep with the fit. `battery_source_sha256` holds each file's SHA-256. The *fit fingerprint* in the note and in `battery_fit_fingerprint` identifies the files and cutoff together and is no file's hash. Choose **NASA RW3 reference** to return to the default.

A cancelled choice or a refused file leaves the profile unchanged, and the status line says why. Earlier fits stay in the box.

## The fit (model, from measured recordings)

Each recording ends where its voltage first crosses the cutoff. Its charge is the integral of its measured current. Voltages are compared at equal fractions of each recording's own charge, the *progress* s from 0 to 1. At each s, least squares across the currents gives

V = b(s) − I R(s)

with V and b in volts, I in amperes and R, an effective resistance that includes polarisation, in ohms. Capacity (Ah) is interpolated linearly between the recorded currents. At constant power P per cell (W), the chain solves P = I (b − I R) for the higher voltage and integrates to the cutoff. A speed at which a cell would leave the recorded currents is refused.

### Heat near the cutoff

Every recording is at the cutoff voltage at s = 1 by construction, so there the fitted R falls to zero. For DMEGC R1 it is 48.7 mΩ at s = 0.95 and 0 at s = 1. The cell still heats, so for the heat I² R only, Studio holds R from s = 0.95 at its value there, which is an assumption. With the generic 0.30 m propeller and a 4S3P pack of R1, the bay heat at cutoff at 15 m/s is 6.16 W, where the falling R would give 3.31 W. The voltage fit keeps the fall.

## The check

With three or more recordings, Studio withholds each current that lies between two others, fits the rest and predicts it. The lowest and highest cannot be withheld, because the fit does not extrapolate. Errors are predicted minus measured; the voltage RMSE covers the time that both traces share.

The same function scores the 1C recordings of the four measured DMEGC cells, predicted from 0.5C and 2C:

| Cell | Time to cutoff (s) | Voltage RMSE (mV) |
| --- | ---: | ---: |
| R1 | +32.31 | 22.08 |
| R2 | +26.29 | 16.83 |
| R3 | +24.95 | 16.63 |
| R4 | +46.90 | 29.13 |

`python -m aerostudio.cell_profile` recomputes them.

## Refusals and warnings

- **Refused:** the recording at the higher current holds the same or a higher voltage, so the median R from s = 0.1 to 0.9 is not positive.
- **Warning:** a gap between samples is longer than five median steps and 1 % of the discharge. If it holds the cutoff, the capacity may be wrong.
- **Warning:** R is negative at some s between 0.1 and 0.9. It is set to zero there.
- **Warning:** a higher current delivered more charge than a lower one. The temperature or starting charge may differ.

## Limits

The fit has no temperature, ageing or cell-imbalance model, and it was checked at constant current, not in flight. The bay's heat capacity and conductance stay assumed ([endurance guide](endurance.md#assumptions)).
