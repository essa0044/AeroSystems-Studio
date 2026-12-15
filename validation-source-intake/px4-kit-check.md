# PX4 dataset kit importer check

Studio ran `aerostudio.measured_import.import_file` on twelve kit ULog files, with a fresh process and a 35-second timeout for each. Counts below describe imported signals. The longest signal span in a recording is a lower bound on recording duration. It gives no independent airborne-duration measurement.

| Result | Count or range |
| --- | ---: |
| Files with ULog signature | 12 |
| Accepted files | 10 |
| Refused because fewer than two usable supported samples were present | 2 |
| Accepted files with battery voltage and current | 10 |
| Accepted files with GPS position fixes | 5 |
| Accepted GPS fix counts within those files | 3–1,893 |
| Longest imported signal span per accepted file | 0.5–920.9 s |
| Accepted files with messages in at least one mission-related topic | 5 |
| Accepted files with messages in a wind topic | 0 |

Two nominal captures were refused, including one minimal header and information record. Among accepted files, one track had only three position fixes over 0.5 seconds. Mission-related messages establish topic activity. A complete independently saved mission, loading and weather have not been independently matched to a recording. The cohort is evidence of importer coverage only. It does not supply a verified withheld survey leg or cross-track prediction validation.

PX4 describes public Flight Review logs as CC-BY PX4. The kit does not preserve per-file terms or the licence version. Confirm public provenance, attribution, reuse terms and location sensitivity for each original before redistribution. This review retains aggregate counts and omits original flight identifiers, geographic coordinates and ULog files. [Official PX4 public-log notice](https://docs.px4.io/v1.18/en/dev_log/flight_log_analysis_statistical) · [Studio measured-data guide](../docs/measured-data.md)
