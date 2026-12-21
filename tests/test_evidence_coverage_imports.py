"""Additional evidence-import and published comparison edge cases."""

import contextlib
import io
import json
import runpy
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest.mock import patch

from aerostudio import (
    battery_load_check,
    cantilever_check,
    catalogue,
    measurement_checks,
    vdas_import,
)
from tests.test_vdas_import import xlsx


def changed_workbook(part, transform, raw=None):
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(raw or xlsx())) as original,
        zipfile.ZipFile(out, "w") as archive,
    ):
        for name in original.namelist():
            value = original.read(name)
            archive.writestr(name, transform(value) if name == part else value)
    return out.getvalue()


class VdasEvidenceTests(unittest.TestCase):
    SHEET = "xl/worksheets/sheet1.xml"

    def test_bad_workbook_parts(self):
        cases = (
            ("xl/workbook.xml", b"<workbook", b"<document", "no valid XLSX workbook"),
            ("xl/workbook.xml", b'name="Data"', b'name="Notes"', "exactly one Data worksheet"),
            (self.SHEET, b"sheetData", b"otherData", "no worksheet rows"),
            ("xl/sharedStrings.xml", b"sst", b"wrong", "invalid XLSX shared strings"),
            (self.SHEET, b'<row r="1">', b'<row r="a">', "invalid number"),
            (self.SHEET, b'r="D2"', b'r="D1"', "invalid or duplicate cell address"),
            (self.SHEET, b'<row r="1">', b'<row r="2">', "invalid or duplicate cell address"),
            (self.SHEET, b"Operating Conditions", b"Electrical Conditions", "AF300/DP32 layout"),
            (
                self.SHEET,
                b"Tunnel Reference Pressure",
                b"Tunnel Temperature",
                "must be 'Tunnel Reference Pressure'",
            ),
            (
                self.SHEET,
                b'<c r="F3" t="inlineStr"><is><t>1</t>',
                b'<c r="F3" t="inlineStr"><is><t>9</t>',
                "pressure channel 1",
            ),
            (
                self.SHEET,
                b'<c r="E6"><v>1</v>',
                b'<c r="E6" t="b"><v>1</v>',
                "not a recorded number",
            ),
            (
                self.SHEET,
                b'<c r="E6"><v>1</v>',
                b'<c r="E6"><v>invalid</v>',
                "finite numeric reading",
            ),
            (self.SHEET, b"Data Series 1", b"Not a marker", "missing a preceding Data Series"),
        )
        for part, old, new, error in cases:
            with self.subTest(error=error):

                def transform(data):
                    # Change both XML tag boundaries where the element name changes.
                    result = data.replace(old, new)
                    if old == b"<workbook":
                        result = result.replace(b"</workbook>", b"</document>")
                    self.assertNotEqual(data, result)
                    return result

                raw = changed_workbook(part, transform)
                with self.assertRaisesRegex(ValueError, error):
                    vdas_import.read_vdas_xlsx(raw, "test.xlsx")

    def test_series_listing_validates_markers_and_layout(self):
        self.assertEqual(vdas_import.inspect_vdas_series(xlsx((1, 4)), "run.xlsx"), (1, 4))
        with self.assertRaisesRegex(ValueError, "Data Series 2 is repeated"):
            vdas_import.inspect_vdas_series(xlsx((2, 2)), "run.xlsx")
        with self.assertRaisesRegex(ValueError, "no Data Series markers"):
            vdas_import.inspect_vdas_series(xlsx(()), "run.xlsx")
        with self.assertRaisesRegex(ValueError, "requested Data Series was not found"):
            vdas_import.read_vdas_xlsx(xlsx(()), "run.xlsx")
        with self.assertRaisesRegex(ValueError, "positive Data Series number"):
            vdas_import.read_vdas_xlsx(xlsx(), "sample.xlsx", series=True)
        with self.assertRaisesRegex(ValueError, "too many Data Series"):
            vdas_import.inspect_vdas_series(xlsx(range(1, 1002)), "run.xlsx")

    def test_empty_rows_and_missing_records(self):
        raw = changed_workbook(
            self.SHEET,
            lambda data: (
                data.replace(b'<row r="7">', b'<row r="7"/> <row r="8">')
                .replace(b'7"', b'8"')
                .replace(b'<row r="8"/>', b'<row r="7"/>')
            ),
        )
        ds = vdas_import.read_vdas_xlsx(raw, "sample.xlsx")
        self.assertEqual(ds.signal("Model Angle").values, (1, 2))
        single = changed_workbook(
            self.SHEET, lambda data: data.split(b'<row r="7">')[0] + b"</sheetData></worksheet>"
        )
        with self.assertRaisesRegex(ValueError, "at least two records"):
            vdas_import.read_vdas_xlsx(single, "sample.xlsx")
        wrong_order = changed_workbook(
            self.SHEET,
            lambda data: data.replace(b'<row r="7">', b'<row r="6">').replace(b'7"', b'6"'),
        )
        with self.assertRaisesRegex(ValueError, "repeated or out of order"):
            vdas_import.read_vdas_xlsx(wrong_order, "sample.xlsx")
        header_only = changed_workbook(
            self.SHEET, lambda data: data.split(b'<row r="4">')[0] + b"</sheetData></worksheet>"
        )
        with self.assertRaisesRegex(ValueError, "four VDAS header"):
            vdas_import.read_vdas_xlsx(header_only, "sample.xlsx")

    def test_xml_and_whole_file_limits(self):
        raw = xlsx()
        with patch.object(vdas_import, "MAX_BYTES", len(raw) - 1):
            with self.assertRaisesRegex(ValueError, "20 MB VDAS import limit"):
                vdas_import.read_vdas_xlsx(raw, "large.xlsx")
        with patch.object(vdas_import, "_MAX_XML", 10):
            with self.assertRaisesRegex(ValueError, "XML size limit"):
                vdas_import.read_vdas_xlsx(raw, "large.xlsx")


class ComparisonEvidenceTests(unittest.TestCase):
    def test_malformed_battery_and_missing_cantilever(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "trace.csv"
            path.write_text("cell,nominal_rate,time_s,voltage_v\nR1,0.5C,0,nan\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Non-finite measurement"):
                battery_load_check.all_checks(path)
            path.write_text("run,orientation\n1,P\n2,X\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "no P-oriented run 2"):
                cantilever_check.held_out_check(path)

    def test_x8_invalid_time_and_duplicate_clips(self):
        def row(clip, time):
            return dict(
                clip=clip, split="training", time_s=str(time), current_a="2", voltage_v="12"
            )

        with patch.object(measurement_checks, "_rows", return_value=[row("a", 1)]):
            with self.assertRaisesRegex(ValueError, "time axis or split"):
                measurement_checks.x8_clips()
        with patch.object(
            measurement_checks, "_rows", return_value=[row("a", 0), row("b", 0), row("a", 0)]
        ):
            with self.assertRaisesRegex(ValueError, "Duplicate X8 manoeuvre"):
                measurement_checks.x8_clips()

    def test_command_line_comparison_reports(self):
        for name, fields in (
            ("battery_load_check", ("R1", "R4", "rmse_v")),
            ("cantilever_check", ("predicted_mm", "measured_mm=4.77")),
            ("measurement_checks", ("ETH night 3", "MIT battery 22", "UIUC CAM 5019")),
        ):
            with (
                self.subTest(name=name),
                warnings.catch_warnings(),
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                warnings.filterwarnings(
                    "ignore", category=RuntimeWarning, message=".*found in sys.modules.*"
                )
                runpy.run_module(f"aerostudio.{name}", run_name="__main__")
                for field in fields:
                    self.assertIn(field, output.getvalue())

    def test_catalogue_rejects_duplicate_ids(self):
        loaded = json.loads(
            (Path(__file__).resolve().parents[1] / "aerostudio/data/equipment.json").read_text(
                encoding="utf-8"
            )
        )
        loaded["entries"].append(loaded["entries"][0])
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder)
            (package / "data").mkdir()
            (package / "data/equipment.json").write_text(json.dumps(loaded), encoding="utf-8")
            with patch.object(catalogue, "files", return_value=package):
                with self.assertRaisesRegex(ValueError, "Duplicate catalogue ID"):
                    catalogue._load()

    def test_cam_does_not_extrapolate_without_common_advance_ratio(self):
        from types import SimpleNamespace

        a = SimpleNamespace(advance_ratio_range=(0.1, 0.3))
        b = SimpleNamespace(advance_ratio_range=(0.6, 0.8))
        target = SimpleNamespace(
            advance_ratio=(0.5,), thrust_coefficient=(0.1,), power_coefficient=(0.01,)
        )
        with patch.object(measurement_checks, "_cam", side_effect=[a, b, target]):
            with self.assertRaisesRegex(ValueError, "No matching advance ratios"):
                measurement_checks.cam_errors(4987)

    def test_xml_reader_enforces_actual_bytes_even_if_size_metadata_is_wrong(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        # A part stream whose metadata underreports the number of uncompressed bytes.
        archive = Mock()
        archive.getinfo.return_value = SimpleNamespace(file_size=2)
        archive.open.return_value = io.BytesIO(b"0123456789")
        with patch.object(vdas_import, "_MAX_XML", 5):
            with self.assertRaisesRegex(ValueError, "XML size limit"):
                vdas_import._xml(archive, "xl/workbook.xml")
