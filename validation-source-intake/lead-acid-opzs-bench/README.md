# Two comparable current segments from an external lead-acid bench

Javier Rocha, Ricardo Aguasca and Máximo Méndez (2025),
[Experimental Dataset of Charge and Discharge Patterns in a 1200Ah OpzS Battery Bank](https://doi.org/10.5281/zenodo.17252822).
The **data record** licenses the CSVs under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
[Experimental methods](https://doi.org/10.1016/j.dib.2025.112308).
Source archive: `Cell 1.zip`, MD5 `2410cefe271a8d08c591d5f239c464b3` (verified against Zenodo).

Both segments are from instrumented cell 1 in the same 12 V series bank.
They are repeat **load conditions** (measured −60 A in the source convention),
not identical preceding charge histories, terminations or independent cells.
Software must not infer the bank voltage from this one measured cell.

| Output | Source archive member | Source rows in segment | Kept rows | Source member SHA-256 |
| --- | --- | ---: | ---: | --- |
| `second-c20.csv` | `Cell 1/Cell 1 Measurements - Second Charge-C20 discharge.csv` | 1245 | 126 | `ee64d0a10bc641fefbe029e826945334211840c6bffdbec39b75eca9cfc6239d` |
| `fourth-c20.csv` | `Cell 1/Cell 1 Measurements - Fourth Load-C20 discharge.csv` | 1201 | 121 | `ded1d8fde7e4d3d10ca7744d4c666f138cec3660efa5453e81ddd6e89d695ee0` |

For each source file choose the longest consecutive segment with absolute
bank current in the 55–65 A range. Keep its first row, every tenth row from
there, and its last row. Read day/month/year timestamps and write elapsed
seconds from the first kept sample. Retain the supplied voltage in volts,
cell temperature in degrees Celsius and bank current in amperes, converting
decimal commas to decimal points. Negative current denotes discharge in
these source segments.

These are controlled external measurements suitable for pipeline and
repeat-load checks. OPzS is **flooded lead-acid, not AGM**, and this bank
does not validate the project's AGM model or replace a recording from
the project's own bench. An online-only evidence plan should leave the
project-specific claim unvalidated rather than imply those tests were run.
