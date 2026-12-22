# Measured data

Studio can import your own bench, thrust-stand and GPS recordings as **datasets**. Each signal in a dataset carries its unit, the column it came from and one of three labels:

- **measured**: a sensor reading, such as a thrust load cell or a GPS fix;
- **estimated**: a value that was derived from other readings, with a note that says how;
- **commanded**: what the operator or autopilot asked for, such as an ESC signal or a speed setpoint.

A dataset also records the file's name and the SHA-256 of its bytes, so that a result can be traced to the exact file. This is roadmap item 3.2. It covers CSV recordings, GPX tracks, PX4 and ArduPilot flight logs, and the specific QUARC and VDAS layouts below; [what is not supported yet](#not-supported-yet) explains the rest. The code is in `aerostudio/measured_data.py` (the dataset and the unit table), `aerostudio/measured_import.py` (the CSV and GPX readers) and `aerostudio/flight_logs.py` (the flight-log readers).

## Reading a file

`measured_import.import_file(path)` chooses a reader by the file's first bytes: `ULog` 0x01 0x12 0x35 starts a PX4 ULog log, and 0xA3 0x95 an ArduPilot DataFlash log. For non-vendor files it goes by the extension: `.ulg` and `.bin` files go to the flight-log readers, which refuse them if their first bytes are wrong, and `.gpx` files, or files whose content starts with `<`, are read as GPX. Other files are read as CSV. Use the vendor options below for `.mat` and `.xlsx`. Flight logs may be up to 200 MB (`flight_logs.MAX_BYTES`) and other files up to 20 MB (`measured_import.MAX_BYTES`). `read_csv(raw, name)`, `read_gpx(raw, name)`, `flight_logs.read_ulog(raw, name)` and `flight_logs.read_dataflash(raw, name)` take the file's bytes and its name, and keep only the file name, without its folders.

## Import vendor recordings in the desktop app

Open **Project → Import measured data…** and choose a supported recording:

- **QUARC MAT v4 (`.mat`):** the dialog shows the detected matrix and
  sample count. Row 1 is the clock in seconds. For each signal row you want,
  enter its name and choose the recorded unit and whether it is measured,
  estimated or commanded. Leave unused rows blank. An estimated signal needs
  a note saying how it was derived. Use your QUARC model's channel map; the
  MAT file does not describe the rows.
- **VDAS AF300/DP32 (`.xlsx`):** Studio finds the recorded Data Series
  numbers. If there are multiple runs, choose the one to read. Studio does
  not combine independent clocks.

The review shows canonical units, provenance, sample counts, time span,
first and last values, and the original source fields. **Sources and method**
holds the file's hash.
Choose **Save dataset JSON…** to keep a portable dataset. Closing the
review without saving discards it. Import does not edit the aircraft
project, install a validation dataset, or attach the recording to a workspace.
The programmatic import examples below use the same readers.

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

### Quanser QUBE-Servo hardware CSV

The [public DECAR sample](https://github.com/essa0044/AeroSystems-Studio/blob/a817578a4d16edb82dd21031d7f046715a8e367c/validation-source-intake/quanser-qube/README.md)
was recorded on Quanser hardware with a Quanser HIL SDK logger, not exported
by QUARC File Write. Its original headers have no units. For this sample,
add `(s)` to `t` and `(rad)` to `theta`, `alpha`, `target_theta` and
`target_alpha`, leaving the numeric rows unchanged. Studio imports the
encoder angles and targets in degrees and labels the targets as commanded.
The regression test uses all 128 staged rows, checks the time base and
provenance, and round-trips the dataset through JSON. Other unannotated
columns are skipped. The dataset hash refers to the annotated copy it read.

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
| A·h | Ah, mAh, C | × 1; ÷ 1000; ÷ 3600 (a bare `(C)` in a header is not read: it could be a temperature) |
| W·h | Wh, kWh, J, kJ | × 1; × 1000; ÷ 3600; × 1000 ÷ 3600 |
| Pa | kPa, bar, mbar | × 1000, × 100,000, × 100 respectively |
| deg/s | rad/s | × 180 ÷ π |
| % | | |
| µs | μs (Greek mu), us | × 1 |

Divisions are exact divisions, so 4150 mV becomes exactly the 4.15 V that a file written in volts holds.

Suffixes after an underscore are matched in any case: `v`, `mv`, `a`, `ma`, `w`, `mw`, `kw`, `n`, `kgf`, `gf`, `lbf`, `nm` and `n_m` (N·m), `rpm`, `s`, `ms`, `min`, `h`, `m`, `km`, `ft`, `m_s` and `mps` (m/s), `km_h` and `kmh`, `kn`, `mph`, `ft_s`, `deg`, `rad`, `c` and `degc` (°C), `k`, `f` and `degf` (°F), `mah`, `ah`, `wh`, `kwh`, `j` and `kj` (charge and energy), `pct` and `percent` (%), and `us` (µs). A suffix can be read where none was meant, so `voltage_min` reads as a time in minutes. Use parentheses when in doubt.

## Quanser QUARC MAT-file v4

Studio reads one real double matrix from an uncompressed QUARC
[To Host File](https://docs.quanser.com/quarc/documentation/to_host_file_block.html)
or [File Write](https://docs.quanser.com/quarc/documentation/file_write_block.html)
MAT-file v4. One column is one sample; row 1 is the QUARC time in seconds.
The file does not describe the input channels. Give each selected row its
name, recorded unit and provenance from the model that created the log.
Unmapped rows are left out and listed in the dataset metadata.

```python
from aerostudio.measured_import import import_file
from aerostudio.quarc_import import Channel

dataset = import_file(
    "trial.mat",
    quarc_channels=(
        Channel(2, "Encoder angle", "rad", "measured"),
        Channel(3, "Motor voltage request", "V", "commanded"),
    ),
)
```

These row numbers are examples, not defaults. An estimated channel also
needs a note saying how it was derived. Import retains the original file
hash and uses the variable name and row number as each signal's source.
The [MAT-file specification](https://de.mathworks.com/help/pdf_doc/matlab/matfile_format.pdf#page=31)
describes the binary layout. The reader was checked against four public
[QUBE-Servo 3 To Host File runs](https://github.com/ShubhamNayk/rotary-inverted-pendulum/tree/1262b006b6bb867f5d8585c4dc25755edcff66e9);
the source files are not redistributed. Automated tests generate synthetic
matrices. The desktop mapping dialog and Python importer read the same format.

## TecQuipment VDAS AF300 / DP32 XLSX

The reader supports timed AF300 workbooks exported with the DP32 pressure
channels. It reads the grouped headings and unit row on the workbook's
`Data` sheet, preserving the recorded clock for each series. It imports the
reference pressure and pressure taps in Pa and the encoder angle in degrees.
It skips the liner, pressure-ratio group and the atmospheric pressure entry:
the workbook does not establish whether the latter is a sensor channel or
an operator-entered condition.

```python
dataset = import_file("wind-tunnel.xlsx", vdas_series=2)
```

Omit `vdas_series` for a single-series file. A workbook with multiple runs
requires the explicit Data Series number shown in the sheet. The reader
does not merge runs whose clocks restart. Input cells must contain recorded
values, not formulas. This is not a general Excel reader.

The [Georgia Tech lab guide](https://gtae.gitbook.io/ae3610/supersonic-wind-tunnel)
documents this export. The reader was checked against two public
[original workbooks](https://github.com/sboebel2024/ae3610-supersonic-fa2025/tree/b0df8e802f6bcda947822929bbf192fb5194aaf3/data),
including all four series in the multi-run workbook. The original files
are not redistributed. Automated tests generate synthetic workbooks.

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

## Flight logs

`aerostudio/flight_logs.py` reads PX4 `.ulg` and ArduPilot `.bin` logs with Python's `struct` module and no other library. Each reader makes one pass over the file, so its time grows in proportion to the file's size, and it keeps every sample: nothing is decimated. A curated table per format maps what Studio understands to signals in canonical units, each labelled measured, estimated or commanded. These rules apply to both formats:

- **Times** are seconds after the log's start: the ULog header's timestamp, or a DataFlash log's first `TimeUS`. `log_start_us` in the metadata gives that start on the autopilot's clock, in µs since it booted. A ULog sample published before logging began has a negative time.
- **GPS fixes** with a 3D fix or better (a fix type or `Status` of 3 or more) are projected to `east_m` and `north_m` about the first such fix, exactly as [GPX tracks](#gpx-tracks) are. The metadata records `origin_latitude_deg`, `origin_longitude_deg`, `origin_time_s` and the projection. Fixes without a 3D fix are left out and counted in each GPS signal's note. A second receiver is projected about the same origin.
- **Instances.** A topic or message logged for several sensors gives one set of signals per instance. Instance 0 keeps the table's names, and instance n adds `_instance_n`, as in `battery_voltage_v_instance_1`. The source column shows the instance, as in `battery_status[1].voltage_v` or `GPS[1].Lat`.
- **Samples left out.** A sample that is not a finite number, or that the autopilot marks as unknown, is left out, and the signal's note says how many and why, for example `Samples left out: not a finite number (3).` A signal with fewer than two usable samples is not made, and `skipped_signals` in the metadata names it and says why.
- **Simulators.** The metadata of a log that a simulator wrote has `simulator`, which `Dataset.simulator` returns. An ArduPilot log shows it by its `SIM` messages, which come with the attitude that ArduPilot logs by default. A PX4 log shows it by the hardware name `PX4_SITL`, or by a parameter `SYS_HITL` that is not 0 when the log starts. The signals keep their labels, which tell a sensor's reading from an estimate, but nothing in such a log was measured. **Compare with flight log…** says so in Survey flight and in the [flight power check](flight-power.md#what-the-log-needs).
- **Everything else** is listed in the metadata, in `other_topics` (ULog) or `other_messages` (DataFlash), each with its number of messages. `flight_logs.ulog_records(raw, name, topic)` and `flight_logs.dataflash_records(raw, name, message)` decode any one of them.
- The metadata also records the firmware, the vehicle type and the start time in UTC where the log has them, the log's text messages, and the number of parameters.

### PX4 ULog

The reader follows PX4's [ULog file format](https://docs.px4.io/main/en/dev_log/ulog_file_format.html): the header; the definitions, which are the F, I, M, P and Q messages and the B flag bits with their appended-data offsets; and the data section's A, R, D, L, C, S and O messages. Formats may nest other formats and arrays, which are flattened as `outer.inner` and `field[i]`. `_padding` fields are skipped, and a message may leave out its format's trailing padding, as PX4 does. Timestamps are in µs.

As the format asks, unknown message types are skipped and counted in `unknown_message_types`. A log with appended data is read up to each appended-data offset and then on from it; the bytes of a message cut short at the offset are counted in `bytes_discarded_before_appended_data`. A message cut short at the end of the file is counted in `truncated_bytes`. Dropouts are counted in `dropouts` and `dropout_ms`, and a message whose timestamp is 0, which its publisher never set, in `messages_with_timestamp_0`.

| Signal | Unit | Label | Source field |
|---|---|---|---|
| `east_m`, `north_m` | m | measured | `vehicle_gps_position.latitude_deg`, `longitude_deg` (older logs: `lat`, `lon` in 10⁻⁷ deg), when `fix_type` is 3 or more |
| `altitude_m` | m | measured | `vehicle_gps_position.altitude_msl_m` (older logs: `alt` in mm) |
| `ground_speed_m_s` | m/s | measured | `vehicle_gps_position.vel_m_s` |
| `track_deg` | deg | measured | `vehicle_gps_position.cog_rad`, from 0 to 360 |
| `battery_voltage_v` | V | measured | `battery_status.voltage_v` |
| `battery_current_a` | A | measured | `battery_status.current_a`, leaving out -1 (unknown) |
| `battery_consumed_ah` | A·h | estimated | `battery_status.discharged_mah` ÷ 1000, leaving out -1 (unknown). PX4's monitor integrates the current, so it is an estimate; the sample log holds 0 throughout |
| `battery_remaining_pct` | % | estimated | `battery_status.remaining` × 100, leaving out -1 (unknown) |
| `roll_deg`, `pitch_deg`, `yaw_deg` | deg | estimated | `vehicle_attitude.q`, the estimator's quaternion, as Euler angles, with yaw clockwise from north from 0 to 360 |
| `roll_setpoint_deg`, `pitch_setpoint_deg`, `yaw_setpoint_deg` | deg | commanded | `vehicle_attitude_setpoint.q_d`, in the same way |
| `thrust_setpoint_x_pct`, `thrust_setpoint_z_pct` | % | commanded | `vehicle_attitude_setpoint.thrust_body[0]` and `[2]` × 100. Body z points down, so upward thrust is negative |
| `airspeed_m_s` | m/s | measured | `airspeed.indicated_airspeed_m_s`, from the differential-pressure sensor |
| `airspeed_estimate_m_s`, `true_airspeed_estimate_m_s` | m/s | estimated | `airspeed_validated.indicated_airspeed_m_s` and `true_airspeed_m_s`, the airspeed selector's validated or synthetic value |
| `output_1_us`, `output_2_us`… | µs | commanded | `actuator_outputs.output[i]` for each output below `noutputs`. PWM outputs are in µs; other output drivers, such as DShot, log their own scale |
| `rc_input_1_us`, `rc_input_2_us`… | µs | commanded | `input_rc.values[i]` for each channel below `channel_count` |

A quaternion that is not of unit length, such as the zero setpoint that PX4 logs before it has one, is left out. The metadata records `firmware` (from `sys_name` and `ver_sw_release`, such as `PX4 1.15.0 dev`), `firmware_git` (`ver_sw`), `hardware` (`ver_hw`), `vehicle_type` (from the `MAV_TYPE` parameter) and `start_time_utc` (from the first 3D fix's `time_utc_usec`). It also records the logged messages with their level, and the numbers of parameters and default parameters.

### ArduPilot DataFlash

The reader starts from the FMT message (type 128) and reads each message type as its FMT message defines it. It knows every format character that ArduPilot uses: `b B h H i I f d n N Z c C e E L M q Q a`. `c`, `C`, `e` and `E` hold a value × 100, and `L` a latitude or longitude × 10⁷, which Studio divides out. `n`, `N` and `Z` are text, and `a` is an array of 32 16-bit integers. Times come from `TimeUS` (older logs: `TimeMS`). After corrupt bytes, or a message type that no FMT message defines, the reader skips to the next 0xA3 0x95 header. It counts the bytes skipped in `corrupt_bytes` and the places in `corrupt_regions`. A message cut short at the end of the file is counted in `truncated_bytes`.

Where the log has FMTU, UNIT and MULT messages (ArduPilot 3.6 and later), Studio takes each field's unit and multiplier from them. A field whose logged unit contradicts the table is skipped, and `skipped_signals` names the unit. The multiplier of a `c`, `C`, `e`, `E` or `L` field repeats its format character's scaling, so it is not applied twice. A log without FMTU messages is read with the units in the table, and `units` in the metadata says which applied.

| Signal | Unit | Label | Source field |
|---|---|---|---|
| `east_m`, `north_m` | m | measured | `GPS.Lat`, `Lng`, when `Status` is 3 or more |
| `altitude_m` | m | measured | `GPS.Alt` |
| `ground_speed_m_s` | m/s | measured | `GPS.Spd` |
| `track_deg` | deg | measured | `GPS.GCrs` |
| `battery_voltage_v` | V | measured | `BAT.Volt` |
| `battery_current_a` | A | measured | `BAT.Curr` |
| `battery_consumed_ah` | A·h | estimated | `BAT.CurrTot` (mAh), when the log has it. ArduPilot integrates the current, so it is an estimate |
| `battery_energy_wh` | W·h | estimated | `BAT.EnrgTot` (Wh), when the log has it. ArduPilot integrates voltage × current, so it is an estimate |
| `battery_remaining_pct` | % | estimated | `BAT.RemPct` |
| `roll_deg`, `pitch_deg`, `yaw_deg` | deg | estimated | `ATT.Roll`, `Pitch` and `Yaw`, the AHRS or EKF attitude |
| `roll_setpoint_deg`, `pitch_setpoint_deg`, `yaw_setpoint_deg` | deg | commanded | `ATT.DesRoll`, `DesPitch` and `DesYaw` |
| `airspeed_m_s` | m/s | measured | `ARSP.Airspeed` |
| `airspeed_estimate_m_s` | m/s | estimated | `CTUN.As`, the airspeed that ArduPlane's controllers used, from the sensor or synthetic |
| `motor_speed_rpm` | rpm | measured | `ESC.RPM`, as the speed controller reported it. For many of them ArduPilot calculates it from the electrical speed and the number of motor poles in its parameters (`SERVO_BLH_POLES`), so check that number |
| `throttle_out_pct` | % | commanded | `CTUN.ThO`. ArduPlane logs it in %, and ArduCopter as a fraction, which is multiplied by 100 |
| `output_1_us`, `output_2_us`… | µs | commanded | `RCOU.C1`, `C2`… |
| `rc_input_1_us`, `rc_input_2_us`… | µs | commanded | `RCIN.C1`, `C2`… |

The instance of `GPS`, `BAT`, `ARSP` and `ESC` comes from their `I`, `Inst` or `Instance` field, and the `GPS2`, `BAT2` and `ASP2` messages of older logs are instance 1. `CTUN.ThO` needs the vehicle. The reader takes `firmware` and `vehicle_type` from the first text message (MSG) that names ArduPlane, ArduCopter, ArduRover, ArduSub, AntennaTracker or Blimp, such as `ArduCopter V4.5.7 (2a3dc4b7)`, and skips the throttle if there is none. `start_time_utc` comes from the first 3D fix's GPS week (`GWk`) and milliseconds (`GMS`), less the 18 leap seconds by which GPS time has been ahead of UTC since 2017.

### Not read from flight logs

- **Other topics and messages**, such as estimated positions, IMU, magnetometer and barometer data, PX4's ESC telemetry (`esc_status`), the voltage, current and temperature of ArduPilot's `ESC` messages, parameter values and events. They are listed in `other_topics` or `other_messages`, and `ulog_records` or `dataflash_records` decode them.
- **Other log formats**: MAVLink telemetry logs (`.tlog`) and PX4's older `.px4log` format.

### Refusals

A malformed log is refused with its byte offset and the message type, for example `flight.ulg, byte 1234: D (data) message for 'battery_status' has 8 bytes of data; its format needs 37.` or `00000042.BIN, byte 5120: FMT message (type 128) for type 20 ('BAD') gives the length 99, but its format characters need 11 bytes.` The readers refuse:

- a file whose first bytes are not its format's;
- a ULog log that sets incompatible flag bits Studio does not know, or whose flag-bits message is not first;
- a ULog format that nests itself, uses an undefined type or needs more than 65 535 bytes, and a subscription to an undefined format;
- ULog data for a message ID that no subscription names, or of the wrong size;
- a DataFlash FMT message with an unknown format character, the wrong length or the wrong number of columns;
- a time that goes back within one topic or message and instance;
- a log with none of the topics or messages in the tables, listing what Studio reads.

### The PX4 sample

`tests/data/pyulog/sample_px4_events.ulg` (1 563 146 bytes, SHA-256 `4b43a23a7b7f649004facba5c7835d800bbc8cc13e71cbc96678d971451e3d7e`) is a 31 s software-in-the-loop flight of a PX4 1.15 quadrotor. It comes from the test data of [pyulog](https://github.com/PX4/pyulog) at commit [`5512a1a`](https://github.com/PX4/pyulog/blob/5512a1a0cfd4eb91b3cf966990da20a0fc57912f/test/sample_px4_events.ulg), under pyulog's BSD-3-Clause licence, which is beside it as `tests/data/pyulog/LICENSE`. It gives 423 GPS fixes from 9.18 s, 157 battery samples, 622 attitudes, 624 attitude setpoints and 313 sets of 16 outputs. Its battery current is logged as -1 (unknown) throughout, so `battery_current_a` is skipped.

The tests check the reader against values that pyulog 1.4.0 gives for the same file. When the reader was written, every field of all 69 logged topic instances (29 480 messages) agreed with pyulog. pyulog is not a dependency of Studio.

ArduPilot's logs are GPL-licensed, so Studio distributes none. The tests write their DataFlash logs, with FMT, FMTU, UNIT, MULT and data messages, in code.

## How a file is recorded

A `Dataset` holds `source_name` (the file name only), `source_sha256` (of the raw bytes, before decoding), `importer` (`csv`, `gpx`, `ulog` or `dataflash`), `importer_version`, `signals` and `metadata`. Each `Signal` holds `name`, `unit`, `kind`, `times_s`, `values`, `source_column` and `note`. Both are frozen and checked when made. Names follow the project's name rules, units must be canonical, there must be at least two samples, every number must be finite, and times may not go back. An estimated signal needs a note. Each refusal names the column, and the row where there is one.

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

The eleven files in [`examples/measured/`](../examples/measured/) are synthetic. They were written for Studio and are not recordings of real equipment or of anyone's location.

| File | Contents |
|---|---|
| `bench-discharge.csv` | A 1 A discharge from 4150 mV to the 3.2 V cutoff in 2 h, in mV and mA, with a cell temperature. The Measured Battery Lab accepts it |
| `thrust-stand.csv` | An ESC ramp from 1000 to 2000 µs, with headers styled after RCbenchmark exports |
| `survey-track.gpx` | A GPX 1.1 lawnmower pattern of three 300 m legs at 15 m/s, over the open North Atlantic at 45° N, 30° W |
| `survey-mission-flown.gpx` | The default Survey mission flown with a 3 m cross-track bias and a short gap, for **Compare with flight log…** in Survey flight ([survey missions](survey-missions.md)) |
| `thrust-stand-sweep.csv` | A full-throttle sweep with the supply stepped from 3.0 to 12.0 V, made from known motor and propeller constants with seeded noise, for **Fit to thrust-stand file…** in the endurance chain ([endurance](endurance.md)) |
| `cell-discharge-1a.csv`, `cell-discharge-2a.csv`, `cell-discharge-4a.csv` | Discharges of one cell at 1, 2 and 4 A to just below 3.00 V, made from a 60 mΩ resistance and known capacities with seeded noise, for **Fit cell discharge recordings…** in the endurance chain ([your own battery](cell-profile.md)) |
| `flight-power.csv` | A flight of four airspeeds with level runs and turns, made from the endurance chain with a known drag area, 5 W of avionics and seeded noise, for **Compare with flight log…** in the flight power check ([flight power](flight-power.md)) |
| `flight-battery-first.csv`, `flight-battery-second.csv` | Two flights of 54 and 29 min on the same 4S3P battery, made from the endurance chain with seeded noise. The first measures the battery and the second tests it, in the flight power check ([the battery in the flight](flight-power.md#the-battery-in-the-flight)) |

## Not supported yet

- **Other vendor layouts:** QUARC MAT v5 and later, unlabelled QUARC CSV, and VDAS proprietary `.dat`, HTML and other instrument workbooks are not supported. The generic CSV reader can read vendor CSV files with unit-annotated headers.
- **Imported data in other workspaces.** Four places read these files so far: the Measured Battery Lab (bench recordings), Survey flight (**Compare with flight log…** takes the position signals of a GPX, ULog or DataFlash file), the endurance chain in Aerodynamics (**Fit to thrust-stand file…** and **Fit cell discharge recordings…**) and the flight power check below it (**Compare with flight log…**, which also reads a [table of steady points](flight-power.md#a-table-of-steady-points) without a time column). Only the flight power check aligns signals with different sample times, by averaging them into one-second cells.
- **Dates in CSV time columns.** A CSV time column must hold numbers. A column of dates or clock times is refused.
