# Phase 3.4 validation data: source intake

Review-only data for AeroSystems Studio. No runtime files, registry entries,
held-out scores or packaging settings are changed here. Each folder contains
measured source data or an explicitly identified derivative. SHA256SUMS covers
the files staged here. Follow the links for the full upstream datasets and terms.

## UIUC SD7037 (D) wind-tunnel polars

Christopher A. Lyon, Andy P. Broeren, Philippe Giguère, Ashok Gopalarathnam,
and Michael S. Selig, *Summary of Low-Speed Airfoil Data*, Volume 3 (1998).
**Produced under the UIUC Low-Speed Airfoil Test Program.**
[Source and redistribution terms](https://m-selig.ae.illinois.edu/pd.html) ·
[Volume 3 ZIP](https://m-selig.ae.illinois.edu/pd/pub/lsat/volume03.zip).

SD7037D.DRG is the complete, unchanged SD7037D section extracted from DRAG03.TXT,
excluding the archive's filename delimiter. The clean model has 16 measurements
at each of Reynolds numbers 59,200, 98,500, 196,600 and 295,100. Upstream ZIP
SHA-256: 199e7fd9441469c4c49ab21b4f3443cd0de26d950a7053cf6d0e53575b706421.
Keep the upstream licence, copyright notice and manifesto beside the data.
The data are offered on UIUC's terms and under GPL version 2 as supplied;
Studio's own licence does not replace them. Airfoil coordinates are not included.

## Multi-rate lithium-ion discharge curves

Iulian-Teodor Voicilă, Bogdan-Adrian Enache, Irina Vîlciu and George-Călin Serițan
(2026), *Battery charge-discharge voltage curves*, IEEE DataPort, v1,
[DOI 10.21227/cm0f-jg66](https://doi.org/10.21227/cm0f-jg66). The workbook's
Header identifies [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Related paper: Voicila, Enache, Mateescu and Seritan (2025), *A high-speed
multi-chemistry and multi-battery state-of-health screening system for retired
lithium-ion batteries*, UPB Scientific Bulletin, Series C 87(3), WOS:001562110500021.

Derived from sheet DCHG-APREH171000701957 of the
[authors' workbook mirror](https://github.com/BulyK47/battery-datasets/tree/main/charge-discharge-voltage-curves).
The three curves are for one 1.1 Ah Lithium Werks APR 18650 LiFePO4 cell
(BATT_001), chamber setpoint 23 ±2 °C. These files retain every 25th valid
sample and the last sample, separate the three source profiles, and convert
elapsed hours to seconds. DC1, DC2 and DC3 are upstream curve IDs; the workbook
calls the profiles C1/1, C2/2 and C3/3. It does not record measured current
or cell temperature alongside these voltage traces. Do not treat those as
measured channels, or assume these curves validate the bundled NASA RW3 cell or
an AGM pack. Workbook SHA-256:
fad9980125d4e4fe035563e91e8f6a5d3715f248fea81a7294028036c2750108.

## Controlled external battery bench recordings

Yann Bultel, Mohd Hilmi Noh, Pierre-Xavier Thivel and Christine Lefrou,
*Data for fast-charging of lithium iron phosphate battery with ohmic-drop
compensation method*, [DOI 10.57745/IZDE4Q](https://doi.org/10.57745/IZDE4Q),
[Etalab Open Licence 2.0](https://spdx.org/licenses/etalab-2.0.html).
Device: PHET IFR13N0-PE1150 cylindrical LiFePO4 cell, nominal 1.1 Ah.

All 390 numeric rows from each source run are included. Time is relative to
the first recorded sample; current is converted from signed mA to amperes
positive on discharge. The files include the rests and measured cell
temperature. The three source XLSM files are not redistributed:

| File ID | Upstream file | SHA-256 |
| --- | --- | --- |
| 398649 | Discharge_1.xlsm | 17ec16d856ed601d230b9cdcda7213ab83916662b2842ea66bee34994a564c00 |
| 398652 | Discharge_2.xlsm | fa33aea97428c80015606d3b6cddcf35dd9a247246f1864b7d07464cfbe51048 |
| 398658 | Discharge_3.xlsm | f8a1f3901531375c9eb1972a25e256118f8d6a47d7a17c22fd331985650ae8c0 |

These are external recordings, not a recording made on Essa's bench.
Their dominant measured load is about 1.65 A, so they are not evidence of
performance at three different currents. Establish that the preceding charge
protocols and cell identity are comparable before treating one run as a
held-out repeat. A recording from the project bench still needs to be made.

## Stainless steel cantilever S1-L1

Isabel González-de-León, Elide Nastri, Itsaso Arrayago, Rosario Montuori,
Vincenzo Piluso and Esther Real (2024), *Experimental load-displacement
response of a stainless steel specimen under cyclic loading*,
[Zenodo 10829958](https://zenodo.org/records/10829958),
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
[Experimental setup paper](https://doi.org/10.1016/j.tws.2022.109969).

Austenitic stainless steel rectangular hollow section, nominally 120 × 80 ×
6 mm, effective span 1,650 mm, bending around the major axis. The CSV extracts
rows 4–104 of sheet S1_L1 from the first positive loading excursion, with
force converted from kN to N. The full workbook contains cyclic loading;
this excerpt does not establish a model's elastic range or fit boundary
conditions. Workbook SHA-256:
26065e56a3923add82c988876037fa5e50991eecc5c2e8c2ad636b3e2b430673.

## Civilian fixed-wing flight track and weather

Sean C. C. Bailey, Suzanne W. Smith and Michael P. Sama, *University of
Kentucky files from LAPSE-RATE*, v3,
[Zenodo 3923056](https://zenodo.org/records/3923056),
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
[Aircraft and field campaign paper](https://doi.org/10.5194/essd-12-1759-2020).

UKY.BCT5C.b1.20180716.155644.cdf is a recorded BLUECAT5 fixed-wing atmospheric
research flight segment. The CSV retains selected GPS, airspeed and weather
channels at approximately 1 Hz (every 200th source row and the final row).
The elapsed clock starts at the first included source row. Raw NetCDF
SHA-256: 21e2ccb55e028e2e66278a37d0fc6a5e26c3fd5a90436c773bef4c95e417d56f.
Not a ULog/DataFlash fixture or a documented straight-line survey mission:
no commanded route or run-specific loading is supplied in this extract, so
the data alone do not close the Survey flight cross-track validation criterion.

## UIUC APC Thin Electric 12x6 and 12x8 propeller tables

J.B. Brandt, R.W. Deters, G.K. Ananda, O.D. Dantsker and M.S. Selig,
*UIUC Propeller Database*, Vols 1–4, University of Illinois at
Urbana-Champaign, Department of Aerospace Engineering. These tables are from
Volume 4 (tests by Or Dantsker, 2021–2022).
[Volume 4](https://m-selig.ae.illinois.edu/props/volume-4/propDB-volume-4.html) ·
[full archive](https://m-selig.ae.illinois.edu/props/download/UIUC-propDB.zip).
The authors permit their use on condition that the database is cited; see
[Propeller performance data](../docs/third-party-notices.md#propeller-performance-data)
in the third-party notices.

The 15 files in `uiuc-apc-12in/` are copied unchanged from
`UIUC-propDB/volume-4/data/` in the full archive (90,906,721 bytes, dated
27 June 2022, SHA-256
089b66db10391b9a3ad53aac1b95fa63d24bb7130f0dc1e6a4e7d971c5645995). `.gitattributes` marks the folder binary, so no checkout converts their
line endings. On 15 December
2026 they matched, byte for byte, the files served at
https://m-selig.ae.illinois.edu/props/volume-4/data/.

`apce_12x6_*` and `apce_12x8_*` are the APC Thin Electric 12x6 and 12x8
propellers: 12 in (0.3048 m) diameter, 6 and 8 in pitch. Each `*od_NNNN.txt`
file is one wind-tunnel sweep at the propeller speed in its name, NNNN rpm,
with columns J, CT, CP and eta: advance ratio, thrust coefficient, power
coefficient and efficiency, all dimensionless. Each `*_static_*.txt` file
gives the static CT and CP against propeller speed in rpm. They are staged for
the endurance chain (4.1), whose default propeller is an assumed generic shape
of 0.30 m diameter; Studio does not read them yet.

## Online-only sourcing follow-up

See [the public-source intake and remaining limitations](online-source-follow-up.md)
for Quanser hardware data, repeat-load bench measurements, and a flight with
logged waypoint commands and estimated wind.
