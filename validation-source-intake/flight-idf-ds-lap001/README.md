# Fixed-wing flight track and logged mission waypoints

César García-Gascón, Javier Bas-Bolufer, Pablo Castelló-Pedrero and Juan Antonio
García-Manrique, [Fixed-Wing UAS Telemetry Benchmark (IDF_DS)](https://doi.org/10.5281/zenodo.16992975).
[Archive version 16992976](https://zenodo.org/records/16992976), under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
[Experiment description](https://doi.org/10.1038/s41597-026-06716-3).

All excerpts come from one recorded Pixhawk lap in `Holybro Pixhawk.zip`,
archive MD5 `8b990cc4c7ec1225a16e9a28225e5162` as listed upstream. ZIP member CRCs
were checked on extraction. Source directory:
`Holybro Pixhawk/processed/UnGrouped flights/lap_001/`.

| File | Source member basename | Source rows | Retained rows | Original member SHA-256 |
| --- | --- | ---: | ---: | --- |
| `commanded-waypoints.csv` | `log_67_2025-8-21-14-24-48_navigator_mission_item_0.csv` | 53 | 53 | `de67f7ad2f918cef40e124eb210e8dcabaf06365c43395131026111bab5239d8` |
| `track.csv` | `log_67_2025-8-21-14-24-48_vehicle_global_position_0.csv` | 1319 | 265 | `9d3b613c87e5873f21bea85f0cb139e2bec99aa32e416dac4bb5a17b1a5234a7` |
| `wind-estimate.csv` | `log_67_2025-8-21-14-24-48_airspeed_wind_0.csv` | 264 | 89 | `0aee0fef4e210b5e588ab2272968a17db0f1ce0776f975beb4a497d09ec34c2f` |

Only the output header's columns are retained. For the track, keep the first
row, every fifth row thereafter, and the final row. For wind, use the same
rule with every third row. Keep all available navigator mission-item rows.
Timestamps are the original PX4 boot-clock timestamps in microseconds on
the same timebase. Coordinates are in decimal degrees, altitude in metres,
and wind components in metres per second. Compare horizontal positions
unless both streams are explicitly put in the same altitude datum:
the track's altitude is AMSL and the logged waypoint heights are relative.
The track is the autopilot's estimated global position. Wind is an **onboard
estimate**, not an independent weather observation.

This is an offline teaching and comparison sample of a real waypoint flight,
not a documented straight-line survey. Logged navigator items are the
commanded positions observed in this excerpt, not the complete preflight
mission file. Takeoff mass, centre of gravity and loading for this particular
lap are not established. No Survey held-out score or binary ULog importer
qualification is claimed here.
