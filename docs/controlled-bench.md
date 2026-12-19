# External LiFePO₄ discharge holdout

The three recordings support an empirical check of voltage and load-switch timing under a common observed discharge profile. Runs 1 and 2 give a reference. Run 3 was withheld from that reference. The held-out voltage RMSE is **2.107 mV** over **2,405.9212 s** of shared loaded time. The reference predicts load shutoff **0.105 s earlier** than the held-out recording. This is a retrospective, single-condition comparison.

See also the [MIT control discharges](measurement-checks.md#mit-battery-repeatability) for a separate, same-specimen check on sealed lead-acid batteries.

## Source and compatibility

Yann Bultel, Mohd Hilmi Noh, Pierre-Xavier Thivel and Christine Lefrou published *Data for fast-charging of lithium iron phosphate battery with ohmic-drop compensation method* in Recherche Data Gouv. The repository metadata identifies the PHET IFR13N0-PE1150 cylindrical LiFePO₄ model and a nominal 1.1 Ah capacity. The source lists separately named charge files at different rates and discharge workbooks with numeric suffixes. The three original discharge workbooks match the SHA-256 values recorded in Studio's source intake. The workbooks have time, cell voltage, current and temperature columns. The workbook sheets and catalogue give no specimen IDs or explicit run-to-preceding-charge mapping. The catalogue links the 2016 paper; the accessible publication material describes the charging-rate experiment, and the linked full-text download could not be retrieved. [Source dataset and Etalab Open Licence 2.0](https://doi.org/10.57745/IZDE4Q) · [Publisher metadata](https://entrepot.recherche.data.gouv.fr/api/datasets/:persistentId/?persistentId=doi:10.57745/IZDE4Q) · [Related paper](https://doi.org/10.1016/j.est.2016.10.005)

Studio's **Measured battery** importer rejects all three staged CSVs at the starting rest because it requires 0.95–1.05 A. Selecting only the loaded rows would still leave roughly 1.651 A, 3.418–3.421 V loaded starts and a near-2.000 V endpoint. Studio's comparison expects a 3.95–4.25 V loaded start and a 3.20 V cutoff. The analysis below uses the observed protocol directly.

| File | Loaded rows | Median loaded current (A) | Loaded temperature channel (°C) | Last loaded voltage (V) | Recorded shutoff bracket (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Discharge 1 | 224 | 1.65107 | 25.38–30.32 | 1.999980 | 2,405.9212–2,405.9214 |
| Discharge 2 | 224 | 1.65094 | 25.34–30.41 | 2.000095 | 2,407.6682–2,407.6684 |
| Discharge 3 | 224 | 1.65104 | 25.52–30.40 | 1.999980 | 2,406.8994–2,406.8996 |

## Comparison rule

Use the first recorded row above 1 A as loaded time zero and the single contiguous block above 1 A as a run's voltage support. The threshold separates rest rows at 0 A from discharge rows above 1.47 A. Interpolate voltage linearly in each file's elapsed loaded time. At each time in the interval shared by all three runs, average the two reference voltages and subtract the held-out voltage. Integrate the square of that piecewise-linear residual exactly over the union of the sample times, divide by the common duration, and take the square root.

For cutoff timing, bracket the observed switch with the last loaded and first unloaded timestamps. Each switch coincides with terminal voltage near 2.000 V, and the final loaded sample of run 2 is slightly above 2.000 V. Average the two reference brackets and take the midpoint difference from run 3. Predicted and observed midpoint elapsed times are 2,406.7948 s and 2,406.8995 s. The timestamp-only error bracket is −0.1049 to −0.1045 s. It describes the stored sample brackets, with instrument timing accuracy unspecified.

## Evidence needed for validation

Same-cell identity, starting state of charge, exact preceding charge/discharge history, ambient temperature, temperature-sensor placement, instrumentation calibration and clock accuracy remain unverified for these files. The temperature column describes the logged channel. Similar discharge settings do not establish matched charge history or independently verified repeatability. This check carries no claim about other currents, batteries or Studio's battery model. A project-bench recording with a documented protocol is still needed for that validation.

## Reproduce

Run in the Studio environment. The command reads the three bundled CSVs without modifying them and prints ranges, checksums and statistics as JSON. The optional directory argument reproduces the calculation from the staged source intake in a checkout.

```text
python -m aerostudio.controlled_bench
python -m aerostudio.controlled_bench validation-source-intake/controlled-bench
python -m aerostudio.datasets
```

### Source workbook checksums

The bundled CSVs retain all 390 numeric rows per run, including rest rows. Elapsed time is relative to the first recorded row and signed mA values have been converted to amperes, positive on discharge. The source workbooks remain available from the publication.

| File ID | Workbook | SHA-256 |
| --- | --- | --- |
| 398649 | Discharge_1.xlsm | `17ec16d856ed601d230b9cdcda7213ab83916662b2842ea66bee34994a564c00` |
| 398652 | Discharge_2.xlsm | `fa33aea97428c80015606d3b6cddcf35dd9a247246f1864b7d07464cfbe51048` |
| 398658 | Discharge_3.xlsm | `f8a1f3901531375c9eb1972a25e256118f8d6a47d7a17c22fd331985650ae8c0` |

[Registered CSV hashes](datasets.md) · [Attribution and terms](third-party-notices.md#external-lifepo4-discharge-recordings)
