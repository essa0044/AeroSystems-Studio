# Lab 3 — How long can the aircraft fly?

Choose a wing and battery for an electric survey aircraft. Find the longest modelled flight that meets all the design requirements, then test how a tighter motor temperature limit changes your choice. **45 minutes**

## Starting point

Use a fresh Studio session with the default aircraft. Save any work you want to keep before restarting. The wing’s **Reset** button restores only the wing inputs. All data are bundled for offline use. Have a folder ready for your CSV. You’ll use a calculator and simple mass and temperature differences.

The reference aircraft has a mass of 3.50 kg with a 0.40 m² wing of chord 0.20 m. Its pack has four cells in series and three in parallel. Increasing the parallel count by one adds four cells. Studio assumes 0.046 kg per added cell and 1.00 kg per extra square metre of wing.

## Predict

Before running a sweep, calculate the mass of a 0.80 m² design with 12 cells in parallel. Will it meet a 5.00 kg requirement? Predict which combination from the grid below will last longest with the requirements in steps 4 and 5 and explain your choice.

## Procedure

1. Open **Aerodynamics** and choose **Endurance** at the top. In **Electric endurance chain**, choose **Assumed generic propeller** under **Propeller**. Open **More inputs** and confirm that **Propeller diameter** is 0.300 m. Leave the other inputs at their defaults.
2. Choose **Optimise** at the top. Set **Vary** to **Wing planform area** and enter `0.4, 0.6, 0.8, 1.2`. Set **And** to **Cells in parallel** and enter `3, 6, 12`. Use decimal points in these lists.
3. Set **Optimise for** to **Longest endurance** and **Design airspeed** to **Its best endurance**. Open **Assumed masses** and confirm the cell and wing masses given above. The limits start **Off**. Choose **Run design sweep**. Record the winner and the three counts in the summary.
4. Open **Limits**. Set **Max. mass** to 5 kg, **Min. range** to 100 km, **Max. bay temp.** to 50 °C and **Max. pack current** to 6 A.
5. Under **Limits**, choose **Drive limits**. It takes you to **Motor and controller limits**, where you enter the values below. The limits are illustrative classroom requirements per device. The pack current limit applies to the whole pack.

| Device | Thermal resistance (K/W) | Temperature limit (°C) | Current limit (A) |
| --- | ---: | ---: | ---: |
| Motor | 3.00 | 40 | 8 |
| Controller | 4.00 | 42 | 6 |

6. Choose **Optimise** and **Run design sweep** again. Record the winner and counts. Use **Show** to inspect **Motor (°C)**, **Controller (°C)** and **Peak pack current (A)**. Record these for the winner. Calculate its remaining motor temperature margin.
7. Select the original winner and a design in the 1.2 m² row. Read the explanations below the grid. Explain how a **×** differs from **refused**. Save this sweep with **Export design sweep CSV…** as `limits-40.csv`.
8. Predict whether the current winner will survive a 32 °C motor limit. Use **Drive limits** to change only the motor temperature limit to 32 °C. Return with **Optimise**, rerun and complete the table. Open the notes under the selected design to read any warnings.

## Record

| Limits | Area (m²) | Cells in parallel | Mass (kg) | Speed (m/s) | Time (min) | Range (km) |
| --- | --- | --- | --- | --- | --- | --- |
| Off | | | | | | |
| 40 °C | | | | | | |
| 32 °C | | | | | | |

| Limits | Feasible | Infeasible | Refused |
| --- | --- | --- | --- |
| Off | | | |
| 40 °C | | | |
| 32 °C | | | |

At the 40 °C limit, the winner’s motor reaches ______ °C, the controller reaches ______ °C and peak pack current is ______ A. Motor margin ______ °C.

## What to submit

Submit both predictions, your mass calculation, the tables and readings, and `limits-40.csv`. Recommend a design for each motor limit. Quantify the endurance cost of tightening the limit. Explain the two exclusions in step 7 and name one reason to test a recommended design further before relying on its endurance.

## Marking

| Evidence | Points |
| --- | ---: |
| Predictions and mass calculation | 2 |
| Three winning designs, counts, readings and matching CSV | 3 |
| Temperature margin and endurance change | 2 |
| Explanations of the two exclusions | 2 |
| Recommendations with a model limitation | 1 |
| Total | 10 |

[All five labs](university-labs.md)
