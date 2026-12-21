# Flight, propeller and battery measurements

Run `python -m aerostudio.measurement_checks` in the Studio environment to repeat these comparisons offline. [Cyclone](cyclone.md) has its own command for two TU Delft recordings. The [registry](datasets.md) lists the files, hashes, sources, supported conditions and errors. Its command checks the values below. The desktop models are unchanged.

For the next matched study, use the [two-flight protocol and CSV template](matched-flight-validation.md).

## Southampton flight power

Can one flight predict the electrical input recorded in another at similar indicated airspeed and rpm? The [university record](https://doi.org/10.5258/SOTON/D3042) calls the platform FliTePlat and its README calls the airframe Believer. Studio keeps the recordings separate.

| Flight | Original rows | Eligible windows | Matched windows | Mean observed on matches | Bias | RMSE |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 21, reference | 16,557 | 1,382 | — | — | — | — |
| 421 | 11,700 | 1,064 | 972 | 55.77 W | +37.833 W | 50.535 W |
| 121 | 23,181 | 1,962 | 1,435 | 42.96 W | +56.671 W | 64.252 W |

1. Split each file from its first row into consecutive groups of ten, about one second each. Discard a short last group. Require finite values, 0.08 to 0.12 s between samples, positive throttle and voltage, at least 10 m/s indicated airspeed and at least 1,000 rpm throughout. These are Studio's choices. Manoeuvres remain in the data.
2. Average the airspeed, recorded rpm and simultaneous products of `voltage_bat2_v` and `current_bat2_a`. Round to six decimals. Only Flight 21 sets the reference mean power in each bin. Bins start at zero, include the lower edge and span 2 m/s by 500 rpm. Leave a window unscored if fewer than five reference windows share its bin.
3. Subtract the observed channel 2 power from that reference mean. Report the mean difference and its root mean square over matched windows. Consecutive windows can be correlated.

**Flight 21 overpredicts both recordings.** Do not transfer this map to a new aircraft. Every April `total_current_A` and July `current_bat_combined_a` equals twice the second channel wherever recorded. The corresponding combined voltages equal channel 2. April battery watts equal their product. These columns cannot independently verify pack power. The [paper](https://doi.org/10.1017/aer.2023.61) uses manufacturer performance data to infer thrust. The check uses neither inferred thrust nor an assumed efficiency.

## UIUC propeller runs

Withhold the entire middle run in each set of three measured Aero-Naut CAM 11×10 sweeps. For each of its advance ratios J, interpolate thrust and power coefficients in J on both neighbouring runs, then linearly in rpm. Drop points outside either neighbour. Ignore only identical repeated end rows in the 4,039 rpm input while reading. Retain the source table.

| Reference speeds | Withheld | Scored | Thrust coefficient RMSE | Power coefficient RMSE |
| --- | ---: | ---: | ---: | ---: |
| 3,990 and 5,980 rpm | 4,987 rpm | 10 of 16 | 0.001329 | 0.000351 |
| 4,039 and 6,040 rpm | 5,019 rpm | 12 of 24 | 0.001305 | 0.000629 |

This tests interpolation on the [UIUC propeller](third-party-notices.md#propeller-performance-data). The [AtlantikSolar calculation](flight-power.md) still uses the 5,019 rpm run as a stand-in.

## Skywalker X8 voltage response

Use the original split of [NTNU's May 2023 campaign](https://doi.org/10.18710/U4TLYV). The 6,827 rows are synchronised to 40 Hz, with electrical channels resampled from 10 Hz. Fit the slope of voltage against current after subtracting their respective means within each of 13 training manoeuvres. The negative of that slope is **31.453 mΩ**. This apparent resistance includes the response of the installed electrical system.

On each of the four validation clips take V₀ and I₀ from the first 40 samples. For the remaining samples compare V₀ − R × (I − I₀) with recorded voltage, using measured current I. Compare that error with holding V₀ constant.

| Withheld manoeuvre | Voltage RMSE | Constant voltage RMSE |
| --- | ---: | ---: |
| lateral 121, run 4 | 33.68 mV | 81.35 mV |
| lateral doublet, run 4 | 26.50 mV | 80.27 mV |
| longitudinal 3211, run 5 | 28.22 mV | 110.73 mV |
| longitudinal doublet, run 4 | 34.76 mV | 139.18 mV |

All four errors decrease. The manoeuvres are near 18 m/s and give no independent multi-speed endurance check. The November 2024 X8 measurements in [Flight power](flight-power.md) remain separate.

## AtlantikSolar monitor agreement

For each of three nights of the [81-hour recording](https://doi.org/10.3929/ethz-c-000787517), use the same unique timestamps as the existing night comparison, 21:15 to 05:45. All three solar current channels read zero. Convert each pack's mV and mA product to W, reversing the negative discharge sign. Compute main bus power from its simultaneous voltage and current. Average each channel's power over 51 ten-minute intervals per night. Compare the sum of the three pack means with the bus mean, weighting the intervals equally.

| Night | Packs minus bus | RMS difference |
| --- | ---: | ---: |
| 1 | +0.459 W | 0.490 W |
| 2 | +0.464 W | 0.486 W |
| 3 | +0.577 W | 0.595 W |

The bus channel is reserved for comparison. No correction is fitted and neither set of monitors is treated as calibrated ground truth. The ESC speed, current and voltage series in the source are empty of finite observations.

## MIT battery repeatability

The [MIT archive](https://dspace.mit.edu/entities/product/d007ce76-05e7-4fb5-abc5-7172bb61c254) gives a control protocol for 10 Ah sealed lead-acid batteries at 25 °C. Its charge uses 3 A and 14.5 V with a 0.3 A termination threshold. Discharge is nominally 5.8 A to 10.5 V. Exclude the first discharge because the preceding charge is absent. Use the mean of blocks 2 and 3 of each specimen to predict block 4 of that same specimen. Report predicted minus observed.

| Battery | Elapsed time error | Energy error |
| --- | ---: | ---: |
| 13 | +69.5 s | +1.30065 Wh |
| 21 | +81.5 s | +2.25520 Wh |
| 22 | −65.0 s | −1.46255 Wh |

Elapsed time runs from the first to last discharge timestamp. Energy is the final logged Wh. No extra sample interval or clock correction is assumed. The check measures variation under this protocol. It cannot validate another battery's rating, instrumentation calibration or Studio's AGM pack.

## Rebuild and permissions

Use a separate output directory. With NumPy installed, run the following from the checkout. Each source flag can be used alone. The ETH file also needs h5py.

```bash
python -m tools.measurement_checks --out rebuilt --southampton D3042 --ntnu interoperability_files --eth sysvector.mat --uiuc UIUC-propDB.zip --mit extreme_cycle_data.zip --traces discharges
python -m aerostudio.datasets
```

Compare the rebuilt files byte for byte with their namesakes under `aerostudio/data/measured_flights/`. The optional `--traces` exports all nine MIT discharges as time, voltage, current and power CSVs. The [TU Delft rebuild](cyclone.md#rebuild-from-source) uses a separate extractor.

The three original Southampton files belong in one folder. **Do not unpickle these files.** The extractor checks the exact file hashes before reading numeric literals with `pickletools.genops`. It never constructs the stored objects. A changed file requires a new review. The original arrays, archives and raw flight logs remain outside Studio.

On 19 December 2026 the owner reported permission for TU Delft battery measurements and licence confirmation, ETH propeller data and commercial use, UIUC Volume 3, access to the three Southampton files, the NTNU multi-speed request and MIT battery redistribution. The replies were not inspected. [Source notices](third-party-notices.md#measurement-checks) keep published terms separate. No extra whole-pack Cyclone recording, flown ETH propeller curve or new X8 speed sweep accompanied those permissions. A [clean Windows trial](first-use-trial.md) also remains open.
