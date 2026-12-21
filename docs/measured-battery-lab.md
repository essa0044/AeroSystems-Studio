# Measured battery lab

Open **Measured battery** and compare two independently recorded, constant-current discharges of NASA cell RW3, a single 18650 lithium-ion cell. The software freezes its prediction from the initial discharge, then checks that prediction against a different discharge. It can also check it against the first discharge of three other cells of the same set. This exercise uses the dataset on disk and requires no hardware or network connection.

## Lab specification

| Quantity | Value |
|---|---|
| Cell | NASA specimen RW3, 18650 lithium-ion. RW4, RW5 and RW6 of the same set serve as other cells. |
| Start | Fully charged by the laboratory’s reference protocol, with time zero at the first loaded sample |
| Load | Approximately 1.00 A constant-current discharge, positive by the CSV convention |
| Terminal cutoff | First loaded voltage crossing at or below 3.20 V |
| Temperature | Room temperature in the dataset title. The included temperature channel is a reported cell sensor reading. Exact ambient temperature and sensor mounting are unspecified in the archive documentation. |
| Baseline prediction | Earlier discharge, MATLAB step 3. Interpolate terminal voltage linearly between its sampled times and stop at its cutoff. |
| Held-out comparisons | RW3 step 5, initial repeat. RW3 step 945, first reference discharge after 50 random-walk cycles. First reference discharge of RW4 (step 3), RW5 (step 3) and RW6 (step 6). |

The prediction is an empirical same-cell repeatability baseline over the recorded loaded interval. Its validity is limited to this cell, charge protocol, load and room-temperature conditions. It contains no current, SoC, aging or temperature correction and has no extrapolation beyond its cutoff. The validation residual covers the shared elapsed-time interval ending at the earlier cutoff or end of record. A single held-out curve cannot establish a confidence interval. Cell-sensor temperature and elapsed cycling also differ between the records, so the comparisons alone cannot isolate causes or estimate a temperature coefficient. Against another cell, the same prediction shows how far one measured cell can stand for the cells of a battery.

Residual means predicted voltage minus measured voltage at the same elapsed time. The lab integrates that piecewise-linear residual and its square over the common interval to obtain the time-weighted mean and RMSE. Peak absolute error is the largest absolute residual in the interval. Cutoff time uses linear interpolation across the first crossing of 3.20 V. The signed cutoff error is predicted time minus observed time. A partial CSV measurement that ends above 3.20 V has an unobserved cutoff and still contributes a voltage residual.

## Student exercise

1. Under **NASA run**, select the initial repeat. Record each cutoff time, the signed cutoff error and voltage RMSE. Predict how the residual near the discharge knee will change after cycling.
2. Select the post-cycling run. Compare the residuals at 60, 100 and 115 minutes. Explain what happens near the knee and whether the baseline overpredicts or underpredicts runtime.
3. Identify the conditions both runs share and one difference besides elapsed cycling. Explain what a controlled repeat would need to measure to attribute the change.
4. Select another cell. Compare its cutoff error with that of RW3's own initial repeat. Explain how much of it comes from the cell, and what that means for a battery built from many cells.
5. Save **Export one-page PDF…** and **Export run data…** together. The A4 report records the inputs, plot, residual, observed result and version. The JSON contains both complete input traces, units in field names, checksums, model version and full-precision results. For the NASA runs it also credits the dataset, its authors and NASA Ames Research Center, and points to the third-party notices for the terms. A teammate can open the JSON with **Open run…** under **Use your own data**.

### Instructor values

| Held-out run | Predicted cutoff | Observed cutoff | Cutoff error | Voltage RMSE | Mean residual | Peak absolute error |
|---|---:|---:|---:|---:|---:|---:|
| Initial repeat | 120.55 min | 120.19 min | +21.5 s | 4.4 mV | +2.0 mV | 29.1 mV |
| After 50 cycles | 120.55 min | 116.62 min | +236.0 s | 31.8 mV | +14.7 mV | 206.5 mV |
| Cell RW4, step 3 | 120.55 min | 118.71 min | +110.3 s | 20.6 mV | +14.6 mV | 122.7 mV |
| Cell RW5, step 3 | 120.55 min | 118.20 min | +140.9 s | 24.5 mV | +16.5 mV | 147.3 mV |
| Cell RW6, step 6 | 120.55 min | 115.76 min | +287.1 s | 55.7 mV | +48.3 mV | 231.1 mV |

At 60, 100 and 115 minutes, the repeat residual is 0, +3 and +10 mV. The later run gives +6, +17 and +150 mV. The later run’s loaded voltage drops sooner and the earlier trace overpredicts time to the cutoff. The temperature sensor differed between runs. This exercise can support an observation about change and a hypothesis about cycling; a controlled test would be needed to separate cycling from temperature and other differences.

All three other cells reach the cutoff sooner than RW3 predicts, by 1.5 to 4.1 % of their time against 0.3 % for RW3's own repeat. RW6 was tested two months after the others. RW3 alone is therefore too favourable a stand-in for these cells, and more so under heavier loads ([endurance guide](endurance.md#the-cell-away-from-100-a)). Three cells are too few to say how much cells differ in general.

With the optional PyBaMM extra, **Compare with a battery model** below the plot sets a published cell's physics-based discharge beside the selected run, with the papers to cite: see [PyBaMM cell models](pybamm-cells.md).

## Import your own two recordings

Open **Use your own data**. **CSV format** shows the schema. **Import CSV pair…** asks for the earlier full discharge first and the held-out measurement second. Use two recordings from one cell under matching conditions and choose a cell whose approved test conditions match the lab envelope. CSV cannot establish chemistry, cell identity, state of health, ambient condition or sensor calibration. You supply those controls.

Save each recording as CSV UTF-8, with or without a byte-order mark, or as Excel's Unicode Text, a tab-separated UTF-16 .txt file. Commas, semicolons or tabs may separate the columns, and a file separated by semicolons or tabs may use decimal commas; use one decimal mark throughout, without thousands separators, as for [bench traces](workbench-guide.md#compare-a-recorded-trace). Enter the exact header below, optionally followed by a `temperature_c` column with finite values on every row. Use positive amperes, volts, and elapsed seconds from the first loaded observation. The following three lines are an example of the format.

```csv
time_s,voltage_v,current_a
0,4.105,1.002
10,4.091,1.000
20,4.084,1.000
```

Files can contain 3 to 20,000 sample rows and up to 2 MB. Time must increase strictly from 0 s to at most 18,000 s. Accepted voltage is 3.00–4.25 V and the first loaded reading must be 3.95–4.25 V. Every recorded current must be 0.95–1.05 A. If present, the cell-sensor reading must be 15–40 °C. End at the first cutoff crossing or earlier for a partial held-out measurement. Omit post-cutoff rest or discharge rows. The earlier baseline must reach 3.20 V.

A bench recording with other column names can be imported if each column names its unit, such as `Time (s),Voltage (mV),Current (mA),Temperature (°C)`, in any order. Studio reads it as [measured data](measured-data.md), converts it to seconds, volts, amperes and °C, and then checks it against the same limits. Every row needs a voltage and current reading, and the voltage must be measured: a column such as `Voltage setpoint (V)` is refused because it is commanded. **The two recordings** then shows where each lab column came from, for example `voltage_v measured, from 'Voltage (mV)'`. [`examples/measured/bench-discharge.csv`](../examples/measured/bench-discharge.csv) is a synthetic example in mV and mA. A run exported from such a pair stores the converted samples and the SHA-256 of each original file, as for any other import.

## Reopen a shared run

Under **Use your own data**, select **Open run…** and choose the JSON created by **Export run data…**. The lab checks the format and method version, validates both traces against the lab conditions and recalculates the result directly from the samples. The saved metrics and the dataset credit are included for reference, and files exported before the credit was added still open. Runs claiming NASA provenance must match the bundled comparison data. For user-supplied runs, the stored hashes identify the source CSVs reported in the export.

Run files can contain up to 20,000 samples per trace and take up to 10 MB. The lab keeps the active comparison if reopening fails and shows the reason above the plot.

## Archive provenance and reuse

Credit Brian Bole, Chetan S. Kulkarni and Matthew Daigle, *Randomized Battery Usage Data Set*, NASA Ames Research Center, Prognostics Data Repository, Part 2, and their companion paper *Adaptation of an Electrochemistry-based Li-Ion Battery Model to Account for Deterioration Observed Under Randomized Use*, PHM Society, 2014. The NASA dataset record gives its access level as public and its license as the U.S. government works policy. [NASA Open Data Portal](https://data.nasa.gov/dataset/randomized-battery-usage-2-room-temperature-random-walk) · [Data.gov license metadata](https://catalog.data.gov/dataset/randomized-battery-usage-2-room-temperature-random-walk) · [U.S. government works policy](https://www.usa.gov/government-works) · [Paper](https://doi.org/10.36001/phmconf.2014.v6i1.2490)

The official archive is [2.Battery_Uniform_Distribution_Discharge_Room_Temp_DataSet_2Post.zip](https://data.nasa.gov/docs/legacy/ames/2.Battery_Uniform_Distribution_Discharge_Room_Temp_DataSet_2Post.zip). It contains `data/Matlab/RW3.mat` and `README_RW_UniformDistDischarge_RT.Rmd` under the archive root directory. The README describes a reference charge at 2 A to 4.2 V followed by constant voltage until about 0.01 A. It also lists a 2 A reference discharge. The RW3 records selected here instead measure 0.999–1.005 A throughout the discharge; the lab uses the measured current.

| Cell and one-based MATLAB step | Recorded start (source time zone unspecified) | Samples | Cell sensor |
|---|---|---:|---|
| RW3 step 3 | 30 Dec 2013 00:42:36 | 725 | 20.49–24.52 °C |
| RW3 step 5 | 30 Dec 2013 05:43:27 | 723 | 20.30–24.35 °C |
| RW3 step 945 | 6 Jan 2014 01:03:45 | 701 | 22.31–25.56 °C |
| RW4 step 3 | 30 Dec 2013 00:59:13 | 714 | 20.02–24.24 °C |
| RW5 step 3 | 29 Dec 2013 23:37:04 | 711 | 19.27–23.73 °C |
| RW6 step 6 | 26 Feb 2014 22:35:26 | 696 | 21.42–27.16 °C |

The shipped [CSV](../aerostudio/data/measured-battery-reference.csv) contains all samples from the three `reference discharge` steps of RW3. To reproduce it, take the numbered entries from the MATLAB `data.step` array. For each write `run,time_s,voltage_v,current_a,temperature_c`, where `run` is the one-based step number and `time_s` is `relativeTime` minus that step’s first `relativeTime` (0.04 s). Use two decimal places for seconds, three for voltage and current, and five for temperature. Keep the original sample order with LF line endings. There is no smoothing, resampling, or synthetic data in the shipped CSV.

`python tools/nasa_cells.py ARCHIVE.zip` builds two more tables from the same archive. It needs SciPy to read the MATLAB files.

- [measured-battery-cells.csv](../aerostudio/data/measured-battery-cells.csv) holds all samples from the first `reference discharge` of RW4, RW5 and RW6, in the same columns.
- [measured-battery-loads.csv](../aerostudio/data/measured-battery-loads.csv) holds the first six discharges of each of the four cells under random loads, the `discharge (random walk)` steps and the rests of about a second between them. It keeps every tenth sample and the last one. Its charge is integrated from all samples. The endurance chain takes its [cell resistance](endurance.md#the-cell-away-from-100-a) from it.

| File | SHA-256 |
|---|---|
| Official ZIP | `18bf47337577e07872919327a6ee994adc59e33fd2901d69c5911c26102837b8` |
| RW3.mat | `f396291daf142d0cf9b59c6fa1344adb4156e4259a6e1129a8486fda2cfa60a4` |
| RW4.mat | `8505a7734995c89487be9769403011d5643f0b025631b2cd707fa11f32177437` |
| RW5.mat | `b6c63d59cccf30b397ab1e4ccf00edf68d46026765c748b9a82b123209148ded` |
| RW6.mat | `81b5a55896ad7dffa8f4124fc3b27c83b185f238d53fb95f78acd7da70887b92` |
| measured-battery-reference.csv (LF) | `026a2e18fcac2e761143caa2b0653bd90afdaab147f7f6e2e3eea89d15ffe769` |
| measured-battery-cells.csv (LF) | `d701ca16ab7a6132da3ee894f444f6ec130c0307822a738df7c06950a4d65cc0` |
| measured-battery-loads.csv (LF) | `3af6d464cb6161a02001b883df870dc6793c9c6412960b098411bd198618eacd` |
