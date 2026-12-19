# Endurance design sweep

The **Endurance design sweep** card is the last card of the Aerodynamics workspace. It varies two inputs, such as wing area and cells in parallel, and shows which combination flies longest or farthest and which limit refuses the others.

Every design runs through the [electric endurance chain](endurance.md) as its own case, so it gives the answer that the chain's card gives for the same inputs. Endurance and range are model results.

## Worked example

1. In the **Electric endurance chain**, set **Propeller** to **Assumed generic propeller**. Keep its diameter at 0.30 m and the other inputs at their defaults.
2. In **Endurance design sweep**, set **Vary** to **Wing planform area** with the values `0.4, 0.6, 0.8, 1.2`, and **And** to **Cells in parallel** with `3, 6, 12`.
3. Keep **Design airspeed** at **Its best endurance**, the cell mass at 0.046 kg and the wing mass at 1.00 kg/m². Press **Run design sweep**.

| Endurance (min) | 3 cells | 6 cells | 12 cells |
| --- | --- | --- | --- |
| 0.4 m² | 110.5 | 181.0 | 259.2 |
| 0.6 m² | 165.7 | 269.6 | 402.1 |
| 0.8 m² | 206.2 | 349.9 | 519.1 longest |
| 1.2 m² | refused | refused | refused |

The best design, 0.8 m² with 12 cells in parallel, flies 519.1 min and 311.4 km at 10.0 m/s with a mass of 5.56 kg. Twelve is the highest count entered, so the card says that the optimum may lie beyond it. The 1.2 m² wing is refused: its aspect ratio is 30.

**Show** switches the grid to range, airspeed or all-up mass. Select a design to read its mass, aspect ratio and warnings, or why it is refused. For the best design, the card says that 10.0 m/s is the slowest airspeed the wing data reach, that its cells draw 0.21 to 0.27 A each, less than the 0.5 A from which their [resistance was measured](endurance.md#the-cell-away-from-100-a), and that the measured discharge ends before the cutoff.

## Optimise under limits

Choose **Aerodynamics → Optimise**. **Optimise for** offers longest endurance, greatest range, lowest mass and lowest pack power. The default **Match design airspeed** chooses greatest range for **Its best range**, and longest endurance otherwise. With the mass objective, the airspeed choice determines which flight to show for each mass.

1. Use the generic propeller and the 12 designs above. Choose **Longest endurance**. Set maximum mass to 5 kg, minimum range to 100 km, maximum bay temperature to 50 °C and maximum pack current to 6 A.
2. Choose **Drive limits**. Set illustrative motor limits of 40 °C and 8 A, controller limits of 42 °C and 6 A. Keep the assumed 3 and 4 K/W. These are example design requirements, independent of any hardware rating. Choose **Optimise** to return.
3. Press **Run design sweep**. Three designs meet every limit, six miss at least one, and the chain refuses three. At 0.8 m² and six cells in parallel, the best feasible model result is 349.9 min, 189.0 km and 4.45 kg at 9.0 m/s. Its estimated motor and controller temperatures are 33.0 and 25.2 °C. Its cells operate below the range used to estimate resistance. The unconstrained 519.1 min design exceeds the mass limit.
4. Choose **Show** to inspect power, temperatures or currents. A **×** marks a design with no feasible airspeed. Select it to see which limits failed at the displayed speed. Set maximum mass to 0 kg and run again to see **No feasible design**. Select a limit and press Delete to turn it off.

The search tests each entered combination at 61 speeds from 6 to 36 m/s, or only at **The chain's airspeed** if selected. Each speed must satisfy every enabled limit together. Equality passes. The search prefers the first speed in an exact tie, then the first design in ascending row and column order. For example, with just the 0.4 m² wing, three parallel cells and a minimum range of 76.4 km, the longest feasible flight moves from 11.5 to 12.0 m/s. Setting the bay limit to 23.8 °C as well leaves no feasible speed.

**Save experiment…** keeps the limits and objective, including a draft. Studio reruns a completed sweep and checks the winner on reopening. Earlier files start with no optional limits. A sweep does not replace the live aircraft.

## The mass rule

A design's mass is the entered mass, plus the **cell mass** for each cell more than the chain has, plus the **wing mass** for each square metre of wing more. Fewer cells or less wing take mass away. Both masses are assumed: 0.046 kg is about one bare 18650 cell, and 1.0 kg/m² is a round figure. Enter the mass of your own cell with its share of the pack. Zero keeps the mass. When the supported mass varies, its values are the entered mass.

The rule decides the answer. At 0.4 m², going from 3 to 12 cells in parallel adds 36 cells and 1.66 kg. It then flies 259.2 min at 14.0 m/s. With a cell mass of zero it would promise 454.9 min at 11.5 m/s.

## Inputs and airspeed

Any two of these can vary, with one to eight values each: wing planform area, wing chord, supported mass, parasite drag area, propeller diameter, motor Kv, cells in series and cells in parallel. The number of motors stays as the endurance chain has it. Everything else stays as entered. When the area varies the chord stays, so the span changes.

Each design flies at its own best-endurance airspeed, at its own best-range airspeed, or at the airspeed of the chain's table. Its endurance and its range are both those of that one airspeed, so choose **Its best range** to find the design that can fly farthest.

A measured propeller or motor fixes an input. The APC reference was measured at 0.3048 m, so its diameter cannot vary, and a thrust-stand fit gives the Kv.

## What refuses a design

- The aspect ratio is outside 4 to 25, or the mass is outside 0.01 to 100 kg.
- No airspeed from 6 to 36 m/s lies inside the wing data and the propeller data.
- The motor needs more voltage than the pack holds at its cutoff.
- The cells would carry more than 4.0 A each, or leave the recorded currents of a [fitted cell](cell-profile.md).

A refused design never stops the sweep. The original 60 °C bay warning stays advisory. To exclude a hot operating point, set the bay limit explicitly. [Motor and controller limits](endurance.md#motor-and-controller-limits) apply per device. Pack current covers all devices.

## Export

**Export design sweep CSV…** writes a row per design with the requested and resolved objective, tested and feasible speed counts, limits, best flag, selected point, violations and chain sources. For an infeasible design it shows the best physically evaluated point before limits. Its violations explain that point only. A refused design has no operating point. A change to the chain or the card clears the result, so an export matches the inputs shown.

## Limits of the search

The optimum covers the entered grid and tested speeds. It can miss a better combination between grid points. The search does not establish whether a 4 m wing carries the load or whether the cells fit the bay. The motor, propeller and drag area stay the same when the aircraft grows. Check a promising design in the chain, then against a flight with the [flight power check](flight-power.md).
