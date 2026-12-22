# Endurance design sweep

The **Endurance design sweep** is in the **Optimise** step of the Aerodynamics workspace. It varies two inputs, such as wing area and cells in parallel, and shows which combination flies longest or farthest and which limit refuses the others.

Every design runs through the [electric endurance chain](endurance.md) as its own case, so it gives the answer that the chain's card gives for the same inputs. Endurance and range are model results.

## Worked example

1. In the **Endurance** step, set **Propeller** to **Assumed generic propeller**. Keep its diameter at 0.30 m and the other inputs at their defaults.
2. In the **Optimise** step, set **Vary** to **Wing planform area** with the values `0.4, 0.6, 0.8, 1.2`, and **And** to **Cells in parallel** with `3, 6, 12`.
3. Keep **Design airspeed** at **Its best endurance** and, under **Assumed masses**, the cell mass at 0.046 kg and the wing mass at 1.00 kg/m². Press **Run design sweep**.

| Endurance (min) | 3 cells | 6 cells | 12 cells |
| --- | --- | --- | --- |
| 0.4 m² | 110.5 | 181.0 | 259.2 |
| 0.6 m² | 165.7 | 269.6 | 402.1 |
| 0.8 m² | 206.2 | 349.9 | 519.1 longest |
| 1.2 m² | refused | refused | refused |

The best design, 0.8 m² with 12 cells in parallel, flies 519.1 min and 311.4 km at 10.0 m/s with a mass of 5.56 kg. Twelve is the highest count entered, so the card says that the optimum may lie beyond it. The 1.2 m² wing is refused: its aspect ratio is 30.

**Show** switches the grid to range, airspeed or all-up mass. Select a design to see its endurance, range, airspeed and all-up mass under the grid, or why it is refused. A row below them holds its aspect ratio, its mass in detail and its warnings. For the best design, that row is **3 notes on this design**. They say that 10.0 m/s is the slowest airspeed the wing data reach, that its cells draw 0.21 to 0.27 A each, less than the 0.5 A from which their [resistance was measured](endurance.md#the-cell-away-from-100-a), and that the measured discharge ends before the cutoff.

## Optimise under limits

Choose **Aerodynamics → Optimise**. **Optimise for** offers longest endurance, greatest range, lowest mass and lowest pack power. The default **Match design airspeed** chooses greatest range for **Its best range**, and longest endurance otherwise. With the mass objective, the airspeed choice determines which flight to show for each mass.

1. Use the generic propeller and the 12 designs above. Choose **Longest endurance**. Open **Limits** and set maximum mass to 5 kg, minimum range to 100 km, maximum bay temperature to 50 °C and maximum pack current to 6 A.
2. Choose **Drive limits**, which takes you to the **Endurance** step. Set illustrative motor limits of 40 °C and 8 A, controller limits of 42 °C and 6 A. Keep the assumed 3 and 4 K/W. These are example design requirements, independent of any hardware rating. Choose **Optimise** to return.
3. Press **Run design sweep**. Three designs meet every limit, six miss at least one, and the chain refuses three. At 0.8 m² and six cells in parallel, the best feasible model result is 349.9 min, 189.0 km and 4.45 kg at 9.0 m/s. Its estimated motor and controller temperatures are 33.0 and 25.2 °C. Its cells operate below the range used to estimate resistance. The unconstrained 519.1 min design exceeds the mass limit.
4. Choose **Show** to inspect power, temperatures or currents. A **×** marks a design with no feasible airspeed. Select it to see which limits failed at the displayed speed. Set maximum mass to 0 kg and run again to see **No feasible design**. Select a limit and press Delete to turn it off.

The search tests each entered combination at 61 speeds from 6 to 36 m/s, or only at **The airspeed set in Endurance** if selected. Each speed must satisfy every enabled limit together. Equality passes. The search prefers the first speed in an exact tie, then the first design in ascending row and column order. For example, with just the 0.4 m² wing, three parallel cells and a minimum range of 76.4 km, the longest feasible flight moves from 11.5 to 12.0 m/s. Setting the bay limit to 23.8 °C as well leaves no feasible speed.

**Save experiment…** keeps the limits and objective, including a draft. Studio reruns a completed sweep and checks the winner on reopening. Earlier files start with no optional limits. A sweep does not replace the live aircraft.

## The mass rule

A design's mass is the entered mass, plus the **cell mass** for each cell more than the chain has, plus the **wing mass** for each square metre of wing more. Fewer cells or less wing take mass away. Both masses are assumed: 0.046 kg is about one bare 18650 cell, and 1.0 kg/m² is a round figure. Enter the mass of your own cell with its share of the pack. Zero keeps the mass. When the supported mass varies, its values are the entered mass.

The rule decides the answer. At 0.4 m², going from 3 to 12 cells in parallel adds 36 cells and 1.66 kg. It then flies 259.2 min at 14.0 m/s. With a cell mass of zero it would promise 454.9 min at 11.5 m/s.

## Inputs and airspeed

Any two of these can vary, with one to eight values each: wing planform area, wing chord, supported mass, parasite drag area, propeller diameter, motor Kv, cells in series and cells in parallel. The number of motors stays as the endurance chain has it. Everything else stays as entered. When the area varies the chord stays, so the span changes.

Each design flies at its own best-endurance airspeed, at its own best-range airspeed, or at the airspeed set in the **Endurance** step. Its endurance and its range are both those of that one airspeed, so choose **Its best range** to find the design that can fly farthest.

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

## Search between the entered bounds

**Bounded design search**, a row below the sweep, searches one to four inputs at once. Set each input's lowest and highest value and choose a design budget and seed. It shares the sweep's objective, airspeed, mass assumptions and limits. Select **Run design search** to start, or **Cancel** to discard the run. Changing an input clears the result.

The search uses the card's decimal precision, including whole numbers for cells and motor Kv. Small spaces that fit the budget are checked exhaustively. The budget counts distinct designs. A bounded result has no guarantee of global optimality. A fixed airspeed evaluates one flight per design, while the other airspeed choices check the chain's modelled speeds.

**Method 3 · Ranked restarts** is the default. It samples a fifth of the budget across the bounds, using method 2's sampling and moves, described below. Up to four separated starts, chosen from the highest-ranked designs that were not refused, take turns at two thirds of the remaining budget. A start that converges early leaves the rest of its share to the next. The starts then continue in order of their results, each from its current design and step size, until it converges or the budget runs out. If the sample holds no usable design, further designs are tried until one is found to start from, while two designs remain to refine it. Remaining budget samples additional designs. Starts are made only when each share holds at least two new designs, so a budget of 10 or fewer designs has none. The card and report say whether a search without starts had too small a budget or found no usable design. The result lists the starts as method 2 does. Opening a saved method 3 search also checks that no start was refused, that the first start ranks highest and that the budget allows the number of starts.

**Method 2 · Restarts** samples roughly a quarter of the budget across the bounds, then searches from up to four separated, ranked candidates. When area and chord both vary on their regular lattices, exploration samples chord values within the model's aspect-ratio bounds where possible. Each restart tries moves in individual inputs and pairs at decreasing step sizes. Remaining budget refines the best finish, then samples additional designs if needed. The result lists each start, its finish and the number of new designs evaluated, excluding its first design (from the exploration sample) and designs already evaluated. A small budget can leave no restarts, or restarts that evaluate very few new designs. A separated start can be refused, even when the sample also contains unused feasible designs. The card and report state how many starts finished at feasible designs. The range and spread use only those finishes, in the objective's units. Finishes may reflect exhausted restart budgets and can differ from the overall best evaluated design.

**Method 1 · Single search** retains the original seeded differential evolution and pattern search. Select it to repeat earlier searches. Saved experiments retain their method and seed, and files without a method version use method 1.

A feasible design ranks ahead of an infeasible one. Infeasible designs are ranked by the sum of their limit excesses divided by each limit's magnitude, with temperature excesses scaled by 100 °C. Refused designs rank last. The result reports the number tried, counts of limit failures and grouped refusals. A limit is listed as blocking improvement when a tried design beats the feasible winner on the objective and violates only that limit. A range endpoint can also restrict the result. If no design qualifies, inspect the closest evaluated design's violations.

Saved experiments retain the search method version and seed. Opening checks the winner, closest alternative and examples of each reported limit failure and refusal against the current model. It checks the counts against those examples without repeating the full search. Opening also checks the saved start and finish designs against the model. Only the headless replay repeats the original search and verifies the full set of starts, their order and the exact numbers of new designs. Counts describe the original run and cannot be independently established by checking witnesses alone. A combined thrust-stand fit cannot supply separate motor or controller temperatures, so clear those limits or the fit before searching.

### Four-input check

A fixed 15 m/s trial varied area 0.2–1.2 m², chord 0.1–0.3 m, parallel cells 1–12 and motor Kv 300–1500 rpm/V. With a 5 kg mass limit and seed 5, the method 1 800-design search exceeded a manually chosen 240-point grid of areas 0.4, 0.6, 0.8 and 1.0 m², chords 0.15, 0.2 and 0.25 m, 3, 6, 9 and 12 cells and Kv 300 to 1500 rpm/V in steps of 300. The best endurance scores were 300.09 and 238.30 min respectively. The lowest power scores were 59.56 and 61.41 W, and the lowest mass scores were 3.116 and 3.500 kg. Each search took about 0.7–0.9 seconds on the test machine at fixed speed. Searching all modelled speeds is substantially slower. This comparison does not establish a global optimum.

The seed matters. With method 1 and seeds 0 to 9, eight endurance searches ended within 0.01% of 300.09 min, near 0.33 m², 0.115 m, 11 cells and 442 rpm/V. Seeds 0 and 8 stopped 11% short, at 267.14 min with 0.612 m², 0.18 m, 10 cells and 439 rpm/V.

With method 2, the same seeds 0 through 9 gave 299.45, 299.11, 298.90, 299.70, 299.50, 298.69, 297.32, 298.68, 299.50 and 298.05 min. The spread was 2.38 min, and the lowest result was about 0.92% below the best known 300.09 min. This is a measured comparison on this problem, with no bound on error for another problem. Method 2 spends part of its budget on diverse starts, which here left each start too few designs to converge. It finished below method 1 on 8 of the 10 seeds, and its median result was 0.36% below 300.09 min, against 0.003% for method 1. With 1,200 designs, method 2 gave 299.95–300.09 min on the same seeds, while method 1 still stopped at 267.14 min on seeds 0 and 8.

With method 3, the same seeds gave 300.09, 300.08, 300.08, 300.08, 300.08, 299.51, 300.09, 300.09, 300.09 and 300.09 min. Seed 5 ended 0.19% short of 300.09 min and the other nine within 0.01%. Its starts each continue until they converge, instead of stopping at a fixed share. Over seeds 0 to 49, the runs ended as follows:

| Designs | Method 1 | Method 2 | Method 3 |
| --- | --- | --- | --- |
| 400 | 21 / 21 | 2 / 34 | 12 / 14 |
| 800 | 38 / 10 | 10 / 4 | 47 / 0 |
| 1,200 | 43 / 7 | 45 / 1 | 49 / 0 |

Each cell gives the runs within 0.1% of 300.09 min, then the runs more than 1% short. With 400 designs, method 1 reached the best design more often than method 3, and also stopped more than 1% short more often.

At seed 5, methods 1, 2 and 3 respectively gave 300.09, 298.69 and 299.51 min, 59.56, 57.85 and 57.85 W, and 3.116, 3.116 and 3.120 kg for the three objectives. Each objective was searched separately under the same bounds and 5 kg limit.

A larger budget also changes when the search switches from exploring the space to refining the winner. For example, with method 1, the default aircraft, a 10 kg mass limit, seed 5, area 0.01–20 m², chord 0.02–2 m and 1–24 cells in each direction, 800 designs gave 982.84 min and 1,200 gave 938.10 min at each design's best endurance speed. Method 3 gave 983.51 and 986.18 min. Over seeds 0 to 19 of this search, 1,200 designs gave a worse result than 800 on three seeds with method 3, by at most 0.47%, and on six seeds with method 1, by up to 4.55%. Compare several seeds before committing to a design. These extreme inputs test the search method and give no evidence that the aircraft can be built.

For an infeasible design, the bounded search compares normalized excess across all modelled speeds and reports the smallest. A fixed search airspeed must be between 1 and 60 m/s.
