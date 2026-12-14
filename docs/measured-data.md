# Measured data

Studio can import your own bench, thrust-stand and GPS recordings as **datasets**. Each signal in a dataset carries its unit, the column it came from and one of three labels:

- **measured**: a sensor reading, such as a thrust load cell or a GPS fix;
- **estimated**: a value that was derived from other readings, with a note that says how;
- **commanded**: what the operator or autopilot asked for, such as an ESC signal or a speed setpoint.

A dataset also records the file's name and the SHA-256 of its bytes, so that a result can be traced to the exact file. This is the first part of roadmap item 3.2. It covers CSV recordings and GPX tracks; [what is not supported yet](#not-supported-yet) explains the rest. The code is in `aerostudio/measured_data.py` (the dataset and the unit table) and `aerostudio/measured_import.py` (the readers).

## Reading a file

`measured_import.import_file(path)` reads a file of up to 20 MB. It reads a file as GPX if the extension is `.gpx` or the content starts with `<`, and otherwise as CSV. PX4 `.ulg` and ArduPilot `.bin` logs are recognised by their extension or their first bytes and refused with a message that says so. `read_csv(raw, name)` and `read_gpx(raw, name)` take the file's bytes and its name, and keep only the file name, without its folders.

## CSV recordings

A CSV file is read as the [bench traces](workbench-guide.md#compare-a-recorded-trace) are. It may be UTF-8 text, with or without a byte-order mark, or UTF-16 with one, such as Excel's Unicode Text. Commas, semicolons or tabs may separate the columns, and a file separated by semicolons or tabs may use decimal commas. The decimal mark is decided once for the whole file, and a file that leaves it in doubt is refused.

Each column's header names its unit in one of three styles:

| Style | Example | Signal name and unit |
|---|---|---|
| Parentheses | `Voltage (mV)` | `Voltage`, V |
| Brackets | `Thrust [kgf]` | `Thrust`, N |
| Suffix after an underscore | `current_a`, `speed_m_s` | `current`, A; `speed`, m/s |

The time column is the first column named `time`, `t`, `timestamp`, `elapsed` or `elapsed time`, in any case and in any of the three styles, for example `Time (s)` or `time_ms`. It must have a unit of time. Times are kept as recorded, converted to seconds, and may stay the same from row to row but may not go back.

Every other column with a known unit becomes a signal, converted to its canonical unit. The signal keeps the original header in `source_column`. A blank cell leaves that signal without a sample at that time, so signals may have different sample times. Blank rows are ignored. A column with no known unit, or with fewer than two readings, is skipped and listed in the dataset's metadata as `skipped_columns`. The metadata also records the delimiter, the decimal mark, the header's line and the time column.

A cell that is not a finite number is refused with its file, CSV line and column, for example `bench.csv, CSV line 3: 'Voltage (V)' is 'abc', which is not a finite number.` A time that goes back, a blank time, a row longer than the header and a file with fewer than two rows of readings are refused in the same way.

## Provenance rules

The label comes from the column's name, by fixed rules. A word counts only at the start of a word in the name, so `Descent rate` does not contain an ESC, and words may be joined by spaces, underscores or hyphens.

| Label | Rule | Note given |
|---|---|---|
| estimated | The name contains `efficiency`, `calculated`, `computed`, `estimated` or `mechanical power` | The word that marked it, and that the file does not record how it was derived |
| commanded | The name contains `throttle`, `esc`, `servo`, `pwm`, `setpoint` (or `set point`), `command` or `target` | The word that marked it |
| estimated | The column is a power in W, and the file also has a voltage (V) and a current (A) column | Names both columns: loggers compute such power as voltage × current |
| measured | Every other column | None |

The rules are applied in that order. Words that say a value was derived therefore win over words that name a command: `Motor & ESC efficiency (%)` is estimated, not commanded.

The rules read names, not physics. A column named `Voltage (V)` is labelled measured because nothing in its name says otherwise, and Studio cannot tell a sensor from a copy. Check the labels against how the file was recorded.

## Unit table

Units are case-sensitive, except that units of three or more characters, such as `RPM`, `KGF` or `Km/h`, may be written in any case. Shorter ones may not: `kN` is not `kn` (knots), and `MW` is not `mW`.

| Canonical unit | Also accepted | Conversion to the canonical unit |
|---|---|---|
| V | mV | ÷ 1000 |
| A | mA | ÷ 1000 |
| W | mW, kW | ÷ 1000; × 1000 |
| N | kgf, gf, lbf | × 9.80665; × 9.80665 ÷ 1000; × 4.4482216152605 |
| N·m | N⋅m, N.m, Nm | × 1 |
| rpm | | |
| s | ms, min, h | ÷ 1000; × 60; × 3600 |
| m | km, ft | × 1000; × 0.3048 |
| m/s | km/h, kn, mph, ft/s | × 1000 ÷ 3600; × 1852 ÷ 3600; × 1609.344 ÷ 3600; × 0.3048 |
| deg | rad | × 180 ÷ π |
| °C | K, °F | − 273.15; (value − 32) × 5 ÷ 9 |
| % | | |
| µs | μs (Greek mu), us | × 1 |

Divisions are exact divisions, so 4150 mV becomes exactly the 4.15 V that a file written in volts holds.

Suffixes after an underscore are matched in any case: `v`, `mv`, `a`, `ma`, `w`, `mw`, `kw`, `n`, `kgf`, `gf`, `lbf`, `nm` and `n_m` (N·m), `rpm`, `s`, `ms`, `min`, `h`, `m`, `km`, `ft`, `m_s` and `mps` (m/s), `km_h` and `kmh`, `kn`, `mph`, `ft_s`, `deg`, `rad`, `c` and `degc` (°C), `k`, `f` and `degf` (°F), `pct` and `percent` (%), and `us` (µs). A suffix can be read where none was meant, so `voltage_min` reads as a time in minutes. Use parentheses when in doubt.

## GPX tracks

`read_gpx` reads the track points (`trkpt`) of GPX 1.0 and 1.1 files in document order, across every track and segment. Each point needs `lat`, `lon` and a `time`, and may have an `ele`. Waypoints and routes are not read. Times are ISO 8601, such as `2026-06-01T09:00:00Z`, and become seconds after the first fix. A time without a zone is taken as UTC, as GPX specifies. A time may not go back.

A file that declares a DTD or an entity (`<!DOCTYPE` or `<!ENTITY`) is refused before it is parsed, because entities can expand to exhaust memory or read other files.

The fixes are projected to metres east and north of the first fix. With φ₀ the first fix's latitude and the WGS-84 meridional radius M(φ₀) and prime-vertical radius N(φ₀) there:

- north = M(φ₀) × Δφ
- east = N(φ₀) × cos φ₀ × Δλ, with Δλ taken across the antimeridian by the short way

This local flat-Earth approximation is exact for small distances. Its error grows with the square of the distance from the first fix. At 45° N it differs from an exact local tangent plane (east-north-up from WGS-84 Earth-centred coordinates) by at most 0.09 m at 1 km and 9.1 m at 10 km, about 0.09% of the distance. A hundredth of a degree of latitude at 45° N comes out within 1 m of the WGS-84 meridian arc, and the tests check this. Use tracks that stay within a few kilometres of their first fix.

| Signal | Unit | Label | Derived from |
|---|---|---|---|
| `east_m`, `north_m` | m | measured | GPS fixes, projected as above |
| `altitude_m` | m | measured | `ele`, as the receiver recorded it; points without one are left out |
| `ground_speed_m_s` | m/s | estimated | The distance between successive fixes on the local plane over the time between them, at the later fix |
| `track_deg` | deg | estimated | The direction from one fix to the next, clockwise from true north, at the later fix. Fixes at the same place are skipped |

The metadata records the GPX version, the number of track points, the first fix and its time, and the projection.

## How a file is recorded

A `Dataset` holds `source_name` (the file name only), `source_sha256` (of the raw bytes, before decoding), `importer` (`csv` or `gpx`), `importer_version`, `signals` and `metadata`. Each `Signal` holds `name`, `unit`, `kind`, `times_s`, `values`, `source_column` and `note`. Both are frozen and checked when made. Names follow the project's name rules, units must be canonical, there must be at least two samples, every number must be finite, and times may not go back. An estimated signal needs a note. Each refusal names the column, and the row where there is one.

`Dataset.to_json()` writes `aerostudio.measured-data.v1` JSON, and `measured_data.dataset_from_json()` reads it back to an equal dataset. Shortened, it looks like this:

```json
{"format": "aerostudio.measured-data.v1", "source_name": "thrust-stand.csv",
 "source_sha256": "…", "importer": "csv", "importer_version": 1,
 "metadata": [["delimiter", "comma"], ["skipped_columns", ["Vibration (g)", "Notes"]]],
 "signals": [{"name": "Thrust", "unit": "N", "kind": "measured", "source_column": "Thrust (kgf)",
              "note": "", "times_s": [0.0, 1.0], "values": [0.0, 0.18632635]}]}
```

The SHA-256 lets anyone check that a dataset came from a given file: `sha256sum thrust-stand.csv` must print the same digest.

The [Measured Battery Lab](measured-battery-lab.md#import-your-own-two-recordings) uses `read_csv` for bench recordings whose headers carry units.

## Worked example

[`examples/measured/thrust-stand.csv`](../examples/measured/thrust-stand.csv) is laid out like a thrust-stand export:

```python
from aerostudio.measured_import import import_file

stand = import_file("examples/measured/thrust-stand.csv")
for signal in stand.signals:
    print(f"{signal.source_column:30} {signal.name:24} {signal.unit:4} {signal.kind}")
print(dict(stand.metadata)["skipped_columns"])
```

| Column | Unit | Label | Why |
|---|---|---|---|
| ESC signal (µs) | µs | commanded | `esc` |
| Thrust (kgf) | N | measured | |
| Torque (N·m) | N·m | measured | |
| Voltage (V), Current (A) | V, A | measured | |
| Electrical Power (W) | W | estimated | A power beside a voltage and a current |
| Mechanical Power (W) | W | estimated | `mechanical power` |
| Motor Electrical Speed (RPM) | rpm | measured | |
| Motor & ESC efficiency (%) | % | estimated | `efficiency`, which wins over `esc` |

`Vibration (g)` and `Notes` are skipped: g is not in the unit table, and Notes has no unit. At full throttle the stand reads 1.226 kgf, which the dataset holds as 1.226 × 9.80665 = 12.023 N.

## Sample files

The three files in [`examples/measured/`](../examples/measured/) are synthetic. They were written for Studio and are not recordings of real equipment or of anyone's location.

| File | Contents |
|---|---|
| `bench-discharge.csv` | A 1 A discharge from 4150 mV to the 3.2 V cutoff in 2 h, in mV and mA, with a cell temperature. The Measured Battery Lab accepts it |
| `thrust-stand.csv` | An ESC ramp from 1000 to 2000 µs, with headers styled after RCbenchmark exports |
| `survey-track.gpx` | A GPX 1.1 lawnmower pattern of three 300 m legs at 15 m/s, over the open North Atlantic at 45° N, 30° W |

## Not supported yet

- **ArduPilot `.bin` and PX4 `.ulg` flight logs** come in the next part of item 3.2. Until then they are refused, with a suggestion to export the messages you need as CSV.
- **An overlay of imported tracks on Survey flight** comes with them.
- **TecQuipment VDAS and Quanser exports** wait for vendor sample files, so that the readers can be tested against real exports rather than guessed layouts. A CSV export from either can already be read if its headers carry units.
- **Imported data in other workspaces.** Only the Measured Battery Lab reads these files so far, and nothing resamples or aligns signals with different sample times.
- **Dates in CSV time columns.** A CSV time column must hold numbers. A column of dates or clock times is refused.
