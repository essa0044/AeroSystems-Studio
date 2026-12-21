"""Malformed and boundary polar formats refused by the evidence reader."""

import json
import unittest

from aerostudio import polar_import
from tests.test_polar_import import HAND_ROWS, XFLR5_SAMPLE, xfoil_text


class PolarEvidenceTests(unittest.TestCase):
    def test_bad_text_headers_and_rows(self):
        raw = xfoil_text(HAND_ROWS)
        variants = (
            (raw.replace(b"E387 hand check", b"E387 2 elements"), "multi-element polar"),
            (raw.replace(b"xtrf =", b"xtrf bad"), "expected 'xtrf ="),
            (xfoil_text(HAND_ROWS, re="1e308"), "too large"),
            (raw.replace(b"Ncrit =   9.000", b"Ncrit = 3 4 5"), "expected one Ncrit"),
            (raw.replace(b" 1 1 Reynolds", b"x y Reynolds"), "Mach-number types"),
            (raw.replace(b"   alpha", b"   angles"), "no column table"),
            (raw.replace(b"Calculated polar for:", b"Unknown profile:"), "no 'Calculated polar"),
            (raw.replace(b"Top_Xtr", b"Top_invalid"), "unexpected columns"),
            (raw.replace(b"------", b"======"), "expected the dashed line"),
            (raw.replace(b"0.01300", b""), "values; the table"),
            (xfoil_text([(0, 0.1, 0)]), "not positive"),
            (xfoil_text([(0, 0.1, 0.00001)]), "every row's CD"),
            (XFLR5_SAMPLE.read_bytes().replace(b"  alpha", b"alpha,foo,"), "CSV export"),
        )
        for data, error in variants:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                polar_import.read_polar(data, "bad.pol")

    def test_latin1_and_variable_mach_and_order(self):
        raw = (
            xfoil_text(HAND_ROWS[::-1])
            .replace(b"E387 hand check", b"Donn\xe9es")
            .replace(b"1 1 Reynolds", b"1 2 Reynolds")
            .replace(b"Mach =   0.000", b"Mach =   0.050")
        )
        polar = polar_import.read_polar(raw, "flight.pol")
        self.assertEqual(polar.airfoil, "Données")
        self.assertEqual(polar.mach, 0.05)
        self.assertEqual(polar.alpha_range_deg, (-1, 5))
        self.assertTrue(any("varies with CL" in message for message in polar.warnings))
        self.assertTrue(any("sorted" in message for message in polar.warnings))

    def test_neuralfoil_bridge_refuses_invalid_numbers_names_and_angles(self):
        def bridge():
            return dict(
                format="aerostudio.neuralfoil.v1",
                neuralfoil_version="1",
                aerosandbox_version="1",
                model_size="large",
                airfoil="E387",
                geometry_sha256="a" * 64,
                reynolds=200000,
                n_crit=9,
                xtr_upper=1,
                xtr_lower=1,
                rows=[
                    dict(
                        alpha_deg=0,
                        CL=0.1,
                        CD=0.01,
                        CM=-0.05,
                        Top_Xtr=0.8,
                        Bot_Xtr=0.9,
                        analysis_confidence=0.8,
                    )
                ],
            )

        for change, error in (
            (lambda p: p.update(format="other"), "unknown bridge format"),
            (lambda p: p.update(airfoil=""), "short printable name"),
            (lambda p: p.update(reynolds=True), "finite JSON number"),
            (lambda p: p.update(xtr_upper=-1), "invalid metadata"),
            (lambda p: p["rows"][0].update(CD=0), "invalid output row"),
            (lambda p: p["rows"].append(p["rows"][0]), "empty or duplicate angles"),
        ):
            data = bridge()
            change(data)
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                polar_import.read_polar(json.dumps(data).encode(), "n.json")
