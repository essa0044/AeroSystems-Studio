# Run a reproducible engineering study

## An instrumentation bench

Open **Project → Open project…** and select `examples/instrumentation-bench.json`. This study uses a 40 W rated PV module, a 15 Ah AGM battery, a display, a GPS receiver, a radio in receive mode, an environmental sensor and a fan. The generic airframe supplies the editor geometry. The case is an ideal electrical and thermal bench calculation. Its voltage conversion, cooling and equipment placement are assumptions.

1. In **Equipment library**, search for `Victron AGM` and select the 15 Ah model. Select the storage field to see how its nominal 180 Wh was calculated. The manufacturer capacity test runs at a different discharge rate from this experiment.
2. Open **Trade studies**. Enter `15, 25, 35` in **Ambient cases (°C)** and `0, 30, 60` in **Onsets (min)**, the times at which generation stops. Keep the 480-minute duration and the **Generator outage** from the project. Set **Bay limit** and **Charge floor** for your comparison. These thresholds are user inputs.
3. Choose **Run study**. Each row represents one independent run using the same installed equipment. Select the 25 °C / 30 min row and choose **Battery charge**. The 30.255 W load draws about 2.52 A at 12 V. The Victron fit gives 156.55 usable Wh and **5.17 hours** of battery operation after the outage. The pack empties 340.47 minutes into the run and the eight-hour case ends with **70.36 Wh** of unmet demand. The Victron data support a rate correction only. To compare warm and cold endurance, open `examples/battery-temperature-bench.json` and use the CSPower pack. [Battery data and equations](battery-data.md)
4. Choose **Explore case** for the selected run’s assumptions, operating state and equations. Choose a different row or channel to compare the time histories. The teal line is the selected case. Its threshold intervals appear below the plot.

The matrix accepts up to eight values on each axis (64 combinations). With the fault set to **None** there is no onset to vary, so the study has one run for each temperature. The matrix snapshots the aircraft and settings when it starts. Editing the configuration does not alter completed results.

## Compare a recorded trace

After a study, choose **Bay temperature**, **Battery charge** or **Unserved electrical demand**, open **Use your own data** and select **Compare bench CSV…**. Supply a CSV file with a `time_min` column and the corresponding `temp_c`, `soc_pct` or `unserved_w` column. Commas, semicolons or tabs may separate the columns, and a file separated by semicolons or tabs may use decimal commas. Use one decimal mark throughout and no thousands separators. A file separated by semicolons or tabs whose numbers mix `.` and `,` is rejected, because beside decimal commas a value such as 1.234 most likely means 1234. A tab-separated file may also use decimal points, so a value such as 1,234 could mean 1234 or 1.234 there; it is accepted only when another value, such as 21,5, shows that the comma is the decimal mark. Lines starting with `#`, empty rows and unnamed columns are skipped. Save the file as UTF-8, or as UTF-16 with a byte-order mark, such as Excel's Unicode Text. The timestamps must increase. Align time zero to the same event in the recording and model. Match the ambient conditions, loads and sensor location when interpreting the residuals.

The workbench compares the model at each measurement timestamp. It interpolates recorded temperature and charge linearly and holds unmet watts constant between events. Out-of-run observations are counted and excluded. At least two overlapping observations are required. The orange dots are the observations; **bias** is the arithmetic mean of model minus measurement; **RMSE** is the square root of the mean squared residual. Samples have equal weight, even for irregular sampling intervals.

The interval report treats charge below its floor, temperature above its limit, and unmet demand above zero as excursions. Temperature crossings are estimates from the sampled trace. A threshold touched at one instant contributes no duration. A project with no connected battery has no charge percentage.

## Share a case with a teammate

**Export study…** writes a ZIP containing the aircraft snapshot, settings, per-installation catalogue evidence, case summaries, time histories and excursion intervals. The evidence marks an installed value that differs from the catalogue as a project override and adds the installation's **Source or note** from **Configuration**, such as the datasheet or measurement it comes from. If a comparison is displayed, it also includes the imported observations and their residuals. Extract the archive and run the following command using the same Studio version and dependencies from the repository root:

```text
python -m aerostudio.studies path/to/aircraft.json path/to/study.json repeated-study.zip
```

The runner checks the recorded aircraft configuration and compares the effective equipment ratings, battery profiles, solver constants and solver version. For a study from the original ideal-battery solver, it verifies that the current solver reproduces the original cases before accepting the repeat. A changed discharge result calls for a new study. New exports include per-case battery warnings in `study.json` and the installed profile data in `installed_equipment.json`. With the extracted `cases.csv` beside `study.json`, the runner also reports the largest difference between the repeated and exported case summaries. If it cannot read the file, or a summary value is missing or is not a finite number, it says that the file could not be compared. A physical measurement from a documented setup is needed to evaluate predictive accuracy.

## Two more experiments

- In **Aerodynamics**, move the effective section angle across the Eppler E387 polar. Compare the measured points against the interpolation, then solve for the angle that balances weight. Open the source table to see the original tunnel runs. [Airfoil data and checks](aerodynamics-data.md)
- In **Structures**, choose an installed component as the tip mass. Double the **vertical depth** of a rectangular cantilever with self-weight off, leaving the other conditions fixed. Its second moment of area increases eightfold and the predicted tip deflection falls to one eighth. [Material values and beam assumptions](structures-data.md)
