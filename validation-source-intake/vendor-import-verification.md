# Native measured-data import verification (3.2)

The files below were downloaded to check the readers, not copied into
Studio. Redistribution terms for these recordings were not established.
CI uses synthetic MAT v4 and XLSX files, with no network calls.

## Quanser QUARC

[QUBE-Servo 3 hardware project at 1262b00](https://github.com/ShubhamNayk/rotary-inverted-pendulum/tree/1262b006b6bb867f5d8585c4dc25755edcff66e9),
IIT Mandi EE302 group 17. The source archive includes models configured for
QUARC To Host File, MAT v4; its analysis script documents the row order.
The checks used time in seconds, two encoder angles, two angular rates
and the commanded motor voltage. Imported numeric values were checked
against the original time row and input rows, then round-tripped through
Studio's measured-data JSON. The files are not general Simulink logs.

| File in source archive | Samples | SHA-256 |
| --- | ---: | --- |
| `data_lqr.mat` | 9,131 | `547518931021e08cdcb28f4ea39a532647f579dd8db1d43b700bfe5e0c64739d` |
| `data_hinf.mat` | 9,912 | `86632969fd3c8d103d638030390bfd91cad8a4db72fb2390ae544994bb6e4185` |
| `disturb_lqr_r2.mat` | 5,219 | `b53353c1c4913c31939dd6aaeffc77acfc145a3924bbee1dbfa1f3b823ec7ea8` |
| `quiet_lqr_r1.mat` | 11,165 | `19cd5bec49b562550cbb36606ca50e5c617edba160ab2bbe2b53f6f7d5d34dfc` |

## TecQuipment VDAS

[AE3610 XLSX data at b0df8e8](https://github.com/sboebel2024/ae3610-supersonic-fa2025/tree/b0df8e802f6bcda947822929bbf192fb5194aaf3/data),
cross-checked with the [Georgia Tech export instructions](https://gtae.gitbook.io/ae3610/supersonic-wind-tunnel).
Both workbooks have a timed AF300/DP32 `Data` sheet. The importer verified
21 original timestamps from 0 to 10 seconds for each of five series, 34
measured channels, exact input hashes and measured-data JSON round trips.
It reads a selected series, not the entire workbook as one time trace.

| Workbook | Series | SHA-256 |
| --- | ---: | --- |
| `Test_With_Nothing.xlsx` | 1 | `31244cf7826c99e049c426771e31b2c67a0d14711d1a6cd48686468c421e98b0` |
| `Test_With_Wedge.xlsx` | 4 | `210fae188dcbc36e4eb814a285b367dc6ed94704db7fb32bb263edb512fe612e` |
