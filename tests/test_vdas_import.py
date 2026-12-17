import hashlib
import io
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from aerostudio import measured_data, measured_import, vdas_import

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
DOC_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
TAPS = tuple("FGHIJKLMNOPQRSTUVWXYZ") + tuple("A" + c for c in "ABCDEFGHIJK")


def xlsx(
    series=(1,),
    *,
    time_unit="(s)",
    backwards=False,
    formula=False,
    external=False,
    declaration="",
    duplicate=False,
    bad_shared_index=False,
):
    """Minimal test constructs an AF300-like workbook, not a copied recording."""
    shared_strings = ["Time"]

    def row(index, cells):
        body = []
        for column, value in cells.items():
            ref = f"{column}{index}"
            if value == "Time":
                pointer = 9 if bad_shared_index else 0
                body.append(f'<c r="{ref}" t="s"><v>{pointer}</v></c>')
            elif isinstance(value, str):
                body.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(value)}</t></is></c>')
            elif column == "E" and index == 6 and formula:
                body.append(f'<c r="{ref}"><f>0+1</f><v>{value}</v></c>')
            else:
                body.append(f'<c r="{ref}"><v>{value}</v></c>')
        return f'<row r="{index}">{"".join(body)}</row>'

    rows = [
        row(
            1, {"A": "Time", "B": "Operating Conditions", "F": "DP32 Multi-Channel Pressure System"}
        ),
        row(
            2,
            {
                "A": "Time",
                "C": "Atmospheric Pressure",
                "D": "Tunnel Reference Pressure",
                "E": "Model Angle",
            },
        ),
        row(3, {tap: str(number) for number, tap in enumerate(TAPS, 1)}),
        row(
            4,
            {"A": time_unit, "C": "(mbar)", "D": "(bar)", "E": "(°)", **dict.fromkeys(TAPS, "bar")},
        ),
    ]
    for number in series:
        index = 1 + len(rows)
        rows.extend(
            (
                row(index, {"A": f"Data Series {number}"}),
                row(index + 1, {"A": 0.25, "C": 1001, "D": -0.5, "E": number, "F": -0.2}),
                row(
                    index + 2,
                    {
                        "A": 0 if backwards else 0.75,
                        "C": 1002,
                        "D": 0.25,
                        "E": 2 * number,
                        "F": -0.3,
                    },
                ),
            )
        )
    root = io.BytesIO()
    with zipfile.ZipFile(root, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{NS}" xmlns:r="{DOC_REL}"><sheets>'
            '<sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        mode = "External" if external else "Internal"
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<Relationships xmlns="{PACKAGE_REL}"><Relationship Id="rId1" '
            f'Type="{DOC_REL}/worksheet" Target="worksheets/sheet1.xml" TargetMode="{mode}"/></Relationships>',
        )
        archive.writestr(
            "xl/sharedStrings.xml",
            f'<sst xmlns="{NS}">{"".join(f"<si><t>{s}</t></si>" for s in shared_strings)}</sst>',
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            f'{declaration}<worksheet xmlns="{NS}"><sheetData>{"".join(rows)}</sheetData></worksheet>',
        )
        if duplicate:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                archive.writestr("xl/workbook.xml", "")
    return root.getvalue()


class VdasXlsxTests(unittest.TestCase):
    def test_reads_native_grouped_headers_and_seconds(self):
        raw = xlsx()
        result = vdas_import.read_vdas_xlsx(raw, "D:/run/test.xlsx")
        self.assertEqual(result.source_name, "test.xlsx")
        self.assertEqual(result.source_sha256, hashlib.sha256(raw).hexdigest())
        self.assertEqual(result.importer, "vdas-xlsx")
        self.assertEqual(dict(result.metadata)["data_series"], "1")
        self.assertEqual(dict(result.metadata)["rows"], "2")
        self.assertEqual(len(result.signals), 3)
        pressure = result.signal("Tunnel Reference Pressure")
        self.assertEqual(
            (pressure.unit, pressure.kind, pressure.times_s), ("Pa", "measured", (0.25, 0.75))
        )
        self.assertEqual(pressure.source_column, "Data!D: Tunnel Reference Pressure [(bar)]")
        self.assertIn("Atmospheric Pressure", dict(result.metadata)["skipped_columns_or_groups"])
        self.assertEqual(result.signal("Tunnel Reference Pressure").values, (-50000, 25000))
        self.assertEqual(result.signal("Model Angle").unit, "deg")
        self.assertEqual(result.signal("Model Angle").values, (1, 2))
        self.assertEqual(result.signal("DP32 pressure 1").values, (-20000, -30000))
        self.assertIn("Pressure Ratios", dict(result.metadata)["skipped_columns_or_groups"])
        self.assertIn("DP32 pressure 2", dict(result.metadata)["skipped_columns_or_groups"])
        self.assertEqual(measured_data.dataset_from_json(result.to_json()), result)

    def test_multiple_series_require_selection_and_keep_original_clock(self):
        raw = xlsx((1, 2))
        with self.assertRaisesRegex(ValueError, "multiple data series"):
            vdas_import.read_vdas_xlsx(raw, "test.xlsx")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.xlsx"
            path.write_bytes(raw)
            second = measured_import.import_file(path, vdas_series=2)
        self.assertEqual(dict(second.metadata)["data_series"], "2")
        self.assertEqual(second.signal("Model Angle").times_s, (0.25, 0.75))
        self.assertEqual(second.signal("Model Angle").values, (2, 4))
        with self.assertRaisesRegex(ValueError, "Data Series was not found"):
            vdas_import.read_vdas_xlsx(raw, "test.xlsx", series=3)

    def test_refuses_missing_units_bad_time_formulas_and_unsafe_markup(self):
        cases = (
            ({"time_unit": ""}, "A4 must specify a unit"),
            ({"backwards": True}, "time goes backwards"),
            ({"formula": True}, "E6 is a formula"),
            ({"external": True}, "internal worksheet"),
            ({"declaration": "<!DOCTYPE a>"}, "unsupported XML encoding or declaration"),
            ({"bad_shared_index": True}, "invalid shared string index"),
            ({"duplicate": True}, "duplicate names"),
        )
        for options, message in cases:
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, message):
                vdas_import.read_vdas_xlsx(xlsx(**options), "test.xlsx")
        with self.assertRaisesRegex(ValueError, "cannot read VDAS XLSX"):
            vdas_import.read_vdas_xlsx(b"not an xlsx", "test.xlsx")


if __name__ == "__main__":
    unittest.main()
