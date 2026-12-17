import hashlib
import math
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aerostudio import measured_data as md
from aerostudio import measured_import as mi

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "measured"
SHA = "0" * 64


def csv_dataset(text, name="bench.csv"):
    return mi.read_csv(text.encode("utf-8"), name)


def gpx(points, version="1.1"):
    """A GPX file with one track segment; each point is (lat, lon, time, ele or None)."""
    body = "".join(
        f'<trkpt lat="{lat}" lon="{lon}">'
        + (f"<ele>{ele}</ele>" if ele is not None else "")
        + (f"<time>{when}</time>" if when else "")
        + "</trkpt>"
        for lat, lon, when, ele in points
    )
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="{version}" creator="test" '
        f'xmlns="http://www.topografix.com/GPX/{version.replace(".", "/")}"><trk><trkseg>{body}</trkseg></trk>'
        "</gpx>\n"
    ).encode("utf-8")


def meridian_arc(lat1_deg, lat2_deg, steps=1000):
    """WGS-84 meridian arc length by Simpson's rule over the meridional radius of curvature."""
    a, e2 = mi.WGS84_A_M, mi.WGS84_E2
    lower, upper = math.radians(lat1_deg), math.radians(lat2_deg)
    width = (upper - lower) / steps
    radius = [
        a * (1 - e2) / (1 - e2 * math.sin(lower + k * width) ** 2) ** 1.5 for k in range(steps + 1)
    ]
    return (
        width
        / 3
        * sum(r * (1 if k in (0, steps) else 4 if k % 2 else 2) for k, r in enumerate(radius))
    )


class UnitTableTests(unittest.TestCase):
    def test_each_unit_converts_to_its_canonical_unit(self):
        cases = {  # unit as written: (reading, canonical unit, reading in the canonical unit)
            "V": (3.7, "V", 3.7),
            "mV": (4150, "V", 4.15),
            "A": (1.5, "A", 1.5),
            "mA": (250, "A", 0.25),
            "W": (12, "W", 12),
            "mW": (500, "W", 0.5),
            "kW": (1.2, "W", 1200),
            "N": (5, "N", 5),
            "kgf": (1, "N", 9.80665),
            "gf": (100, "N", 0.980665),
            "lbf": (1, "N", 4.4482216152605),
            "N·m": (0.2, "N·m", 0.2),
            "N⋅m": (0.2, "N·m", 0.2),
            "N.m": (0.2, "N·m", 0.2),
            "Nm": (0.2, "N·m", 0.2),
            "rpm": (6000, "rpm", 6000),
            "s": (2, "s", 2),
            "ms": (1500, "s", 1.5),
            "min": (2, "s", 120),
            "h": (1.5, "s", 5400),
            "m": (3, "m", 3),
            "km": (1.2, "m", 1200),
            "ft": (1000, "m", 304.8),
            "m/s": (4, "m/s", 4),
            "km/h": (36, "m/s", 10),
            "kn": (1, "m/s", 1852 / 3600),
            "mph": (10, "m/s", 4.4704),
            "ft/s": (10, "m/s", 3.048),
            "deg": (90, "deg", 90),
            "rad": (math.pi, "deg", 180),
            "°C": (21.5, "°C", 21.5),
            "K": (300, "°C", 26.85),
            "°F": (212, "°C", 100),
            "A·h": (2, "A·h", 2),
            "Ah": (2, "A·h", 2),
            "mAh": (1500, "A·h", 1.5),
            "C": (7200, "A·h", 2),
            "W·h": (3, "W·h", 3),
            "Wh": (3, "W·h", 3),
            "kWh": (0.5, "W·h", 500),
            "J": (7200, "W·h", 2),
            "kJ": (3.6, "W·h", 1),
            "Pa": (98_100, "Pa", 98_100),
            "kPa": (98.1, "Pa", 98_100),
            "bar": (0.981, "Pa", 98_100),
            "mbar": (981, "Pa", 98_100),
            "deg/s": (24, "deg/s", 24),
            "rad/s": (math.pi, "deg/s", 180),
            "%": (55, "%", 55),
            "µs": (1500, "µs", 1500),
            "μs": (1500, "µs", 1500),
            "us": (1500, "µs", 1500),
        }
        self.assertEqual(set(cases), set(md.UNITS))
        for unit, (reading, canonical, expected) in cases.items():
            with self.subTest(unit=unit):
                self.assertEqual(md.UNITS[unit][0], canonical)
                self.assertAlmostEqual(md.convert(reading, unit), expected, places=9)
        self.assertEqual(
            md.CANONICAL_UNITS,
            (
                "V",
                "A",
                "W",
                "N",
                "N·m",
                "rpm",
                "s",
                "m",
                "m/s",
                "deg",
                "°C",
                "A·h",
                "W·h",
                "Pa",
                "deg/s",
                "%",
                "µs",
            ),
        )
        self.assertEqual(md.convert(4150, "mV"), 4.15)  # exactly the 4.15 V a file in volts holds

    def test_long_units_may_be_in_any_case_and_short_ones_may_not(self):
        self.assertEqual(
            [md.find_unit(text) for text in ("RPM", " KGF ", "Km/H", "mV")],
            ["rpm", "kgf", "km/h", "mV"],
        )
        for text in ("kN", "MV", "MW", "g", "", "volts"):
            with self.subTest(text=text):
                self.assertIsNone(md.find_unit(text))

    def test_headers_in_three_unit_styles(self):
        cases = {
            "Voltage (V)": ("Voltage", "V"),
            "Thrust [kgf]": ("Thrust", "kgf"),
            "current_a": ("current", "A"),
            "speed_m_s": ("speed", "m/s"),
            "motor_temp_c": ("motor_temp", "°C"),
            "Torque ( N·m )": ("Torque", "N·m"),
            "Charge (mAh)": ("Charge", "mAh"),
            "Energy [Wh]": ("Energy", "Wh"),
            "used_mah": ("used", "mAh"),
            "energy_wh": ("energy", "Wh"),
            "Energy (kWh)": ("Energy", "kWh"),
            "Temp (C)": None,
            "Notes": None,
            "Vibration (g)": None,
            "(V)": None,
            "_v": None,
        }
        for header, expected in cases.items():
            with self.subTest(header=header):
                self.assertEqual(mi.column_unit(header), expected)


class ProvenanceTests(unittest.TestCase):
    def kinds(self, *columns):
        rows = ",".join("1" for _ in columns)
        dataset = csv_dataset(f"Time (s),{','.join(columns)}\n0,{rows}\n1,{rows}\n")
        return {signal.source_column: (signal.kind, signal.note) for signal in dataset.signals}

    def test_commanded_columns(self):
        for column in (
            "Throttle (%)",
            "ESC signal (µs)",
            "Servo 2 (µs)",
            "pwm_out_us",
            "Speed setpoint (rpm)",
            "Set point (rpm)",
            "Commanded speed (rpm)",
            "Target airspeed (m/s)",
        ):
            with self.subTest(column=column):
                kind, note = self.kinds(column)[column]
                self.assertEqual(kind, "commanded")
                self.assertIn("command or setpoint", note)

    def test_estimated_columns_say_how_they_were_derived(self):
        for column in (
            "Propeller efficiency (%)",
            "Calculated thrust (N)",
            "Computed torque (N·m)",
            "Estimated airspeed (m/s)",
            "Mechanical Power (W)",
            "Motor & ESC efficiency (%)",
        ):
            with self.subTest(column=column):
                kind, note = self.kinds(column)[column]
                self.assertEqual(kind, "estimated")
                self.assertIn("derived", note)

    def test_electrical_power_beside_voltage_and_current_is_estimated(self):
        kinds = self.kinds("Voltage (V)", "Current (A)", "Electrical Power (W)")
        self.assertEqual(kinds["Electrical Power (W)"][0], "estimated")
        self.assertIn("'Voltage (V)' and 'Current (A)'", kinds["Electrical Power (W)"][1])
        self.assertEqual(
            self.kinds("Voltage (V)", "Electrical Power (W)")["Electrical Power (W)"],
            ("measured", ""),
        )

    def test_other_columns_are_measured(self):
        kinds = self.kinds(
            "Thrust (kgf)", "Descent rate (m/s)", "Voltage (V)", "Current (A)", "rpm_rpm"
        )
        self.assertEqual({kind for kind, _ in kinds.values()}, {"measured"})


class CsvTests(unittest.TestCase):
    EXPECTED = {"Voltage": (4.1, 3.9), "Thrust": (9.80665, 19.6133), "current": (1.5, 1.25)}

    def check(self, dataset):
        for name, values in self.EXPECTED.items():
            signal = dataset.signal(name)
            self.assertEqual(signal.times_s, (0.0, 0.5))
            for value, expected in zip(signal.values, values):
                self.assertAlmostEqual(value, expected, places=12)
        self.assertEqual(
            [s.source_column for s in dataset.signals], ["Voltage (V)", "Thrust [kgf]", "current_a"]
        )

    def test_delimiters_decimal_marks_and_unit_styles(self):
        cases = {
            "comma": (
                "Time (ms),Voltage (V),Thrust [kgf],current_a\n0,4.1,1,1.5\n500,3.9,2,1.25\n",
                "comma",
                "point",
            ),
            "semicolon, decimal comma": (
                "Time (ms);Voltage (V);Thrust [kgf];current_a\r\n0;4,1;1;1,5\r\n500;3,9;2;1,25\r\n",
                "semicolon",
                "comma",
            ),
            "tab, decimal comma": (
                "Time (ms)\tVoltage (V)\tThrust [kgf]\tcurrent_a\n0\t4,1\t1\t1,5\n500\t3,9\t2\t1,25\n",
                "tab",
                "comma",
            ),
            "semicolon, decimal point": (
                "Time (ms);Voltage (V);Thrust [kgf];current_a\n0;4.1;1;1.5\n500;3.9;2;1.25\n",
                "semicolon",
                "point",
            ),
        }
        for label, (text, delimiter, mark) in cases.items():
            with self.subTest(label):
                dataset = csv_dataset(text)
                self.check(dataset)
                metadata = dict(dataset.metadata)
                self.assertEqual(
                    (metadata["delimiter"], metadata["decimal_mark"]), (delimiter, mark)
                )
                self.assertEqual(
                    (metadata["time_column"], metadata["header_line"]), ("Time (ms)", "1")
                )
        self.check(mi.read_csv(cases["tab, decimal comma"][0].encode("utf-16"), "excel.txt"))

    def test_unknown_units_and_sparse_columns_are_skipped_and_blank_cells_leave_gaps(self):
        dataset = csv_dataset(
            "Notes,t_s,Voltage (V),Vibration (g),Spare (A),Thrust (N)\n"
            "start,0,4.1,0.1,,1\n,1,,0.2,,2\n,2,3.9,0.1,0.5,3\n\n"
        )
        self.assertEqual(
            dict(dataset.metadata)["skipped_columns"], ("Notes", "Vibration (g)", "Spare (A)")
        )
        self.assertEqual(dataset.signal("Voltage").times_s, (0.0, 2.0))
        self.assertEqual(dataset.signal("Thrust").values, (1.0, 2.0, 3.0))

    def test_refusals_name_the_column_and_the_row(self):
        cases = {
            "Time (s),Voltage (V)\n0,4.1\n1,abc\n": "bench.csv, CSV line 3: 'Voltage (V)' is 'abc', which is not a finite number.",
            "Time (s),Voltage (V)\n0,4.1\n1,1e999\n": "bench.csv, CSV line 3: 'Voltage (V)' is '1e999', which is not a finite number.",
            "Time (s),Voltage (V)\n5,4.1\n4,4.0\n": "bench.csv, CSV line 3: 'Time (s)' goes back from 5 s to 4 s.",
            "Time (s),Voltage (V)\n0,4.1\n,4.0\n": "bench.csv, CSV line 3: 'Time (s)' is blank.",
            "Time (s),Voltage (V)\n0,4.1\n1,4.0,9\n": "bench.csv, CSV line 3 has more fields than its header row.",
            "Time (s),Voltage (V)\n0,4.1\n": "bench.csv needs at least two rows of readings below its header; it has 1.",
            "Time (s),Voltage (V),voltage_mv\n0,4.1,4100\n1,4.0,4000\n": None,
        }
        for text, message in cases.items():
            with self.subTest(text=text):
                if message is None:
                    self.assertEqual(csv_dataset(text).signal("voltage").values, (4.1, 4.0))
                    continue
                with self.assertRaises(ValueError) as caught:
                    csv_dataset(text)
                self.assertEqual(str(caught.exception), message)

    def test_header_refusals(self):
        cases = {
            "Zeit (s),Spannung (V)\n0,1\n1,2\n": "needs a time column named time, t, timestamp or elapsed",
            "time,voltage_v\n0,1\n1,2\n": "the time column 'time' needs a unit of time",
            "Time (V),Voltage (V)\n0,1\n1,2\n": "the time column 'Time (V)' needs a unit of time",
            "Time (s),Notes\n0,a\n1,b\n": "has no column with a unit Studio knows besides 'Time (s)'",
            "": "its header row has no column names.",
        }
        for text, message in cases.items():
            with self.subTest(text=text):
                with self.assertRaisesRegex(mi.HeaderError, re.escape(message)):
                    csv_dataset(text)


class QuanserHardwareCsvTests(unittest.TestCase):
    SOURCE = (
        EXAMPLES.parents[1] / "validation-source-intake" / "quanser-qube" / "response-first-128.csv"
    )

    def test_original_hardware_csv_needs_explicit_time_units(self):
        with self.assertRaisesRegex(mi.HeaderError, "the time column 't' needs a unit of time"):
            mi.import_file(self.SOURCE)

    def test_unit_annotated_hardware_samples_round_trip(self):
        # The DECAR logger uses seconds and radians. Annotate the relevant headers only;
        # use the real sample rows byte for byte, and leave the other fields unlabelled.
        header, _, rows = self.SOURCE.read_bytes().partition(b"\n")
        units = {
            b"t": b"s",
            b"target_theta": b"rad",
            b"target_alpha": b"rad",
            b"theta": b"rad",
            b"alpha": b"rad",
        }
        columns = [cell.strip() for cell in header.split(b",")]
        annotated_header = b",".join(
            column + b" (" + units[column] + b")" if column in units else column
            for column in columns
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "qube-with-units.csv"
            raw = annotated_header + b"\n" + rows
            path.write_bytes(raw)
            dataset = mi.import_file(path)

        self.assertEqual(dataset.importer, "csv")
        self.assertEqual(dataset.source_name, path.name)
        self.assertEqual(dataset.source_sha256, hashlib.sha256(raw).hexdigest())
        metadata = dict(dataset.metadata)
        self.assertEqual(metadata["time_column"], "t (s)")
        self.assertEqual(
            metadata["skipped_columns"],
            ("control_output", "feedforward", "plant_input", "saturation"),
        )
        self.assertEqual(
            [(s.name, s.unit, s.kind, s.source_column) for s in dataset.signals],
            [
                ("target_theta", "deg", "commanded", "target_theta (rad)"),
                ("target_alpha", "deg", "commanded", "target_alpha (rad)"),
                ("theta", "deg", "measured", "theta (rad)"),
                ("alpha", "deg", "measured", "alpha (rad)"),
            ],
        )
        for signal in dataset.signals:
            with self.subTest(signal=signal.name):
                self.assertEqual(len(signal.values), 128)
                self.assertEqual(len(signal.times_s), 128)
                for index, timestamp in enumerate(signal.times_s):
                    self.assertAlmostEqual(timestamp, index / 500, places=12)
        for name, first_deg, last_deg in (
            ("theta", 0.3515625, -0.703125),
            ("alpha", -4.921875, -1.40625),
            ("target_theta", 0, 0),
            ("target_alpha", 0, 0),
        ):
            with self.subTest(signal=name):
                values = dataset.signal(name).values
                self.assertAlmostEqual(values[0], first_deg, places=9)
                self.assertAlmostEqual(values[-1], last_deg, places=9)

        self.assertEqual(md.dataset_from_json(dataset.to_json()), dataset)


class SignalAndDatasetTests(unittest.TestCase):
    def signal(self, **changes):
        fields = dict(
            name="Voltage",
            unit="V",
            kind="measured",
            times_s=(0, 1, 2),
            values=(4.1, 4.0, 3.9),
            source_column="Voltage (mV)",
            note="",
        )
        fields.update(changes)
        return md.Signal(**fields)

    def test_signal_refusals_name_the_column_and_the_row(self):
        cases = {
            "Column 'Voltage (mV)', row 2: the value nan is not a finite number.": dict(
                values=(4.1, math.nan, 3.9)
            ),
            "Column 'Voltage (mV)', row 3: the time inf is not a finite number.": dict(
                times_s=(0, 1, math.inf)
            ),
            "Column 'Voltage (mV)', row 3: the time 0.5 s is before the previous row's 1 s.": dict(
                times_s=(0, 1, 0.5)
            ),
            "Column 'Voltage (mV)' has 3 times but 2 values.": dict(values=(4.1, 4.0)),
            "Column 'Voltage (mV)' needs at least 2 samples; it has 1.": dict(
                times_s=(0,), values=(4.1,)
            ),
            "Column 'Voltage (mV)' has the unit 'mV'; a signal's unit must be one of": dict(
                unit="mV"
            ),
            "Column 'Voltage (mV)' is 'predicted'; a signal must be measured, estimated or commanded.": dict(
                kind="predicted"
            ),
            "Column 'Voltage (mV)' is estimated, so its note must say how it was derived.": dict(
                kind="estimated"
            ),
            "The signal name from column 'Voltage (mV)' contains a control character.": dict(
                name="Volt\x07age"
            ),
            "Column 'Voltage (mV)', row 1: the value 'x' is not a finite number.": dict(
                values=("x", 1, 2)
            ),
        }
        for message, changes in cases.items():
            with self.subTest(message):
                with self.assertRaises(ValueError) as caught:
                    self.signal(**changes)
                self.assertTrue(str(caught.exception).startswith(message), caught.exception)
        self.assertEqual(
            self.signal(times_s=[0, 1, 1]).times_s, (0.0, 1.0, 1.0)
        )  # repeated times are allowed

    def test_dataset_refusals(self):
        voltage = self.signal()
        cases = {
            "must be a file name, without its folders": dict(source_name="lab/bench.csv"),
            "64 lower-case hexadecimal digits": dict(source_sha256="ABC"),
            "gave no signals": dict(signals=()),
            "Columns 'Voltage (mV)' and 'Volts (V)' both give the signal 'Voltage'": dict(
                signals=(voltage, self.signal(source_column="Volts (V)"))
            ),
            "repeats a key": dict(metadata=(("a", "1"), ("a", "2"))),
        }
        for message, changes in cases.items():
            with self.subTest(message):
                fields = dict(
                    source_name="bench.csv",
                    source_sha256=SHA,
                    importer="csv",
                    importer_version=1,
                    signals=(voltage,),
                    metadata=(),
                )
                fields.update(changes)
                with self.assertRaisesRegex(ValueError, re.escape(message)):
                    md.Dataset(**fields)

    def test_json_round_trips_exactly(self):
        for path in sorted(EXAMPLES.iterdir()):
            with self.subTest(path.name):
                dataset = mi.import_file(path)
                text = dataset.to_json()
                self.assertEqual(md.dataset_from_json(text), dataset)
                self.assertEqual(md.dataset_from_json(text).to_json(), text)
        dataset = md.Dataset(
            "x.csv",
            SHA,
            "csv",
            1,
            (self.signal(values=(0.1 + 0.2, 1e-300, -0.0)),),
            (("k", ("a", "")),),
        )
        self.assertEqual(md.dataset_from_json(dataset.to_json()), dataset)

    def test_json_refusals(self):
        good = md.Dataset("x.csv", SHA, "csv", 1, (self.signal(),)).to_json()
        cases = {
            "not json": "Choose a valid measured-data JSON file.",
            good.replace(
                '"format": "aerostudio.measured-data.v1"', '"format": "other"'
            ): "This is not",
            good.replace(
                '"importer": "csv"', '"importer": "csv", "extra": 1'
            ): "needs exactly the fields",
            good.replace(
                '"note": ""', '"note": "", "extra": 1'
            ): "Each signal needs exactly the fields",
            good.replace("4.1", "NaN"): "not a finite number",
            good.replace(
                '"importer": "csv"', '"importer": "csv", "importer": "gpx"'
            ): "repeats a field",
        }
        for text, message in cases.items():
            with self.subTest(message):
                with self.assertRaisesRegex(ValueError, re.escape(message)):
                    md.dataset_from_json(text)


class GpxTests(unittest.TestCase):
    def test_a_hundredth_of_a_degree_of_latitude_at_45_north_matches_the_meridian_arc(self):
        east, north = mi.east_north(45.0, 7.0, 45.01, 7.0)
        self.assertEqual(east, 0.0)
        self.assertLess(abs(north - meridian_arc(45.0, 45.01)), 1.0)
        self.assertAlmostEqual(north, 1111.5, delta=1.0)
        east, _ = mi.east_north(0.0, 179.995, 0.0, -179.995)  # across the antimeridian, 0.01° east
        self.assertAlmostEqual(east, 1113.2, delta=0.1)

    def test_gpx_1_0_and_1_1_tracks(self):
        points = [
            (45.0, 7.0, "2026-06-01T09:00:00Z", 100),
            (45.0, 7.001, "2026-06-01T09:00:05Z", 101.5),
            (45.0005, 7.001, "2026-06-01T10:00:10+01:00", None),
            (45.0005, 7.001, "2026-06-01T09:00:15", 102),
        ]
        for version in ("1.0", "1.1"):
            with self.subTest(version):
                dataset = mi.read_gpx(gpx(points, version), "track.gpx")
                self.assertEqual(dict(dataset.metadata)["gpx_version"], version)
                kinds = {s.name: (s.kind, s.unit) for s in dataset.signals}
                self.assertEqual(
                    kinds,
                    {
                        "east_m": ("measured", "m"),
                        "north_m": ("measured", "m"),
                        "altitude_m": ("measured", "m"),
                        "ground_speed_m_s": ("estimated", "m/s"),
                        "track_deg": ("estimated", "deg"),
                    },
                )
                self.assertEqual(dataset.signal("east_m").times_s, (0.0, 5.0, 10.0, 15.0))
                self.assertEqual(dataset.signal("altitude_m").times_s, (0.0, 5.0, 15.0))
                self.assertIn("GPS fixes", dataset.signal("north_m").note)
                speed = dataset.signal("ground_speed_m_s")
                self.assertAlmostEqual(speed.values[0], dataset.signal("east_m").values[1] / 5)
                self.assertEqual(speed.values[2], 0.0)
                self.assertEqual(
                    dataset.signal("track_deg").times_s, (5.0, 10.0)
                )  # no direction while stationary
                self.assertEqual([round(v) for v in dataset.signal("track_deg").values], [90, 0])

    def test_dtd_and_entity_declarations_are_refused_before_parsing(self):
        bomb = (
            b'<?xml version="1.0"?><!DOCTYPE gpx [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]>'
            b'<gpx xmlns="http://www.topografix.com/GPX/1/1">&b;</gpx>'
        )
        for raw in (
            bomb,
            bomb.decode().encode("utf-16"),
            b'<?xml version="1.0"?><!ENTITY x "y"><gpx/>',
        ):
            with self.subTest(raw=raw[:20]):
                with patch("xml.etree.ElementTree.fromstring") as parse:
                    with self.assertRaisesRegex(ValueError, "declares a DTD or an entity"):
                        mi.read_gpx(raw, "bomb.gpx")
                    parse.assert_not_called()

    def test_gpx_refusals_name_the_track_point(self):
        good = (45.0, 7.0, "2026-06-01T09:00:00Z", 100)
        cases = {
            "track point 2 has no time": [good, (45.0, 7.0, None, 100)],
            "track point 2: lat is '95.0'; it must be a finite number from -90 to 90.": [
                good,
                (95.0, 7.0, "2026-06-01T09:00:01Z", 1),
            ],
            "track point 2: time is 'yesterday'": [good, (45.0, 7.0, "yesterday", 1)],
            "track point 2: ele is 'high'": [good, (45.0, 7.0, "2026-06-01T09:00:01Z", "high")],
            "track point 2: time 2026-06-01T08:59:00+00:00 is before": [
                good,
                (45.0, 7.0, "2026-06-01T08:59:00Z", 1),
            ],
            "needs at least two track points (trkpt); it has 1.": [good],
        }
        for message, points in cases.items():
            with self.subTest(message):
                with self.assertRaisesRegex(ValueError, re.escape(message)):
                    mi.read_gpx(gpx(points), "track.gpx")
        with self.assertRaisesRegex(ValueError, "is not a GPX 1.0 or 1.1 file"):
            mi.read_gpx(b"<kml xmlns='http://www.opengis.net/kml/2.2'/>", "x.gpx")
        with self.assertRaisesRegex(ValueError, "is not well-formed XML"):
            mi.read_gpx(b"<gpx", "x.gpx")


class ImportFileTests(unittest.TestCase):
    def test_sample_files_import_with_their_provenance(self):
        bench = mi.import_file(EXAMPLES / "bench-discharge.csv")
        self.assertEqual(
            [(s.name, s.unit, s.kind) for s in bench.signals],
            [
                ("Voltage", "V", "measured"),
                ("Current", "A", "measured"),
                ("Temperature", "°C", "measured"),
            ],
        )
        self.assertEqual(
            (bench.signal("Voltage").values[0], bench.signal("Current").values[0]), (4.15, 1.001)
        )
        stand = mi.import_file(EXAMPLES / "thrust-stand.csv")
        kinds = {s.source_column: s.kind for s in stand.signals}
        self.assertEqual(
            kinds,
            {
                "ESC signal (µs)": "commanded",
                "Thrust (kgf)": "measured",
                "Torque (N·m)": "measured",
                "Voltage (V)": "measured",
                "Current (A)": "measured",
                "Electrical Power (W)": "estimated",
                "Mechanical Power (W)": "estimated",
                "Motor Electrical Speed (RPM)": "measured",
                "Motor & ESC efficiency (%)": "estimated",
            },
        )
        self.assertEqual(dict(stand.metadata)["skipped_columns"], ("Vibration (g)", "Notes"))
        self.assertAlmostEqual(stand.signal("Thrust").values[-1], 1.226 * 9.80665)
        track = mi.import_file(EXAMPLES / "survey-track.gpx")
        self.assertEqual(len(track.signal("east_m").values), 18)
        self.assertAlmostEqual(max(track.signal("east_m").values), 300, delta=0.05)
        self.assertAlmostEqual(max(track.signal("north_m").values), 120, delta=0.05)
        for value in track.signal("ground_speed_m_s").values:
            self.assertAlmostEqual(value, 15, delta=0.02)

    def test_the_file_name_and_sha256_are_recorded(self):
        with tempfile.TemporaryDirectory() as work:
            for name, raw in (
                ("run.csv", b"t_s,v_v\n0,1\n1,2\n"),
                (
                    "run.gpx",
                    gpx([(1, 2, "2026-01-01T00:00:00Z", 0), (1, 2, "2026-01-01T00:00:01Z", 0)]),
                ),
            ):
                with self.subTest(name):
                    path = Path(work) / name
                    path.write_bytes(raw)
                    dataset = mi.import_file(path)
                    self.assertEqual(
                        (dataset.source_name, dataset.source_sha256),
                        (name, hashlib.sha256(raw).hexdigest()),
                    )
                    self.assertEqual(dataset.importer_version, 1)
            self.assertEqual(
                mi.read_csv(b"t_s,v_v\n0,1\n1,2\n", r"C:\lab\run.csv").source_name, "run.csv"
            )

    def test_dispatch_size_limit_and_flight_logs_by_their_first_bytes(self):
        with tempfile.TemporaryDirectory() as work:
            cases = {
                "track.xml": (
                    gpx([(1, 2, "2026-01-01T00:00:00Z", 0), (1, 2, "2026-01-01T00:00:01Z", 0)]),
                    "gpx",
                ),
                "track.txt": (b"\xef\xbb\xbftime_s;v_v\n0;1,5\n1;2\n", "csv"),
                "log.ulg": (
                    b"ULog\x01\x12\x35\x01",
                    "log.ulg, byte 0: a PX4 ULog log starts with a 16-byte header",
                ),
                "renamed.dat": (b"ULog\x01\x12\x35\x01", "byte 0: a PX4 ULog log"),
                "00000001.BIN": (
                    b"\xa3\x95\x80\x80",
                    "this ArduPilot DataFlash log gives no signal",
                ),
                "renamed.txt": (
                    b"\xa3\x95\x80\x80",
                    "this ArduPilot DataFlash log gives no signal",
                ),
                "notes.bin": (
                    b"time_s,v_v\n0,1\n",
                    "notes.bin, byte 0: an ArduPilot DataFlash log starts with",
                ),
            }
            for name, (raw, expected) in cases.items():
                with self.subTest(name):
                    path = Path(work) / name
                    path.write_bytes(raw)
                    if expected in ("gpx", "csv"):
                        self.assertEqual(mi.import_file(path).importer, expected)
                    else:
                        with self.assertRaisesRegex(ValueError, re.escape(expected)):
                            mi.import_file(path)
            path = Path(work) / "big.csv"
            path.write_bytes(b"t_s,v_v\n0,1\n1,2\n")
            with patch.object(mi, "MAX_BYTES", 10):
                with self.assertRaisesRegex(ValueError, "big.csv exceeds the .* MB import limit"):
                    mi.import_file(path)
        self.assertEqual(mi.MAX_BYTES, 20_000_000)


if __name__ == "__main__":
    unittest.main()
