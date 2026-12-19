# Online-only validation follow-up

Three public sources are staged for review:
[Quanser hardware CSV](quanser-qube/README.md),
[two external lead-acid bench segments](lead-acid-opzs-bench/README.md),
and [recorded flight track, waypoint commands and estimated wind](flight-idf-ds-lap001/README.md).
They are not bundled in the app or registered as validated datasets.

For native formats, see the later [QUARC MAT v4 and VDAS XLSX verification](vendor-import-verification.md).

- **Matched AGM:** Rakesh Kumar's [MIT cycle archive](https://dspace.mit.edu/entities/product/d007ce76-05e7-4fb5-abc5-7172bb61c254)
  contains controlled 10 Ah sealed lead-acid runs, including multiple batteries
  at 25 °C under a nominal 5.8 A discharge and 10.5 V cutoff. The owner reported redistribution
  permission on 19 December 2026. [Nine control discharges](../docs/measurement-checks.md#mit-battery-repeatability)
  now test repeatability within each specimen. Applicability to the modelled pack remains open.
- **VDAS:** [TecQuipment's documentation](https://www.tecquipment.com/assets/documents/downloads/Introduction-to-VDAS.pdf)
  specifies native DAT saves and spreadsheet/HTML exports. The public VDAS
  download checked contains the installer, not a standalone data export. No
  measured VDAS export with confirmed redistribution terms is staged.
- **QUARC:** Quanser's [File Write documentation](https://docs.quanser.com/quarc/documentation/file_write_block.html)
  covers multiple export formats. The staged CSV is from real Quanser hardware
  but uses a research logger and is not a native QUARC fixture.
- **Survey:** The PX4 CSVs pair a real track with logged commands and estimated
  wind, but do not establish loading or independent weather for a held-out
  straight-line survey comparison. Use them to exercise the comparison pipeline
  and keep the full validation criterion open.
