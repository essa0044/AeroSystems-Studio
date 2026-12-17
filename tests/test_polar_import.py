"""XFOIL and XFLR5 polar imports and their overlay on the measured E387 polar (roadmap 4.3, part 2)."""

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QFileDialog, QScrollArea, QStyle, QStyleOptionComboBox

from aerostudio import polar_import
from aerostudio.aero_lab import PolarPoint, TunnelRun
from aerostudio.aero_lab_panel import IMPORTED_COLOR, AeroLabPanel
from aerostudio.polar_import import ComputedPoint, compare_with_tunnel, comparison_text, read_polar

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "design-tools"
XFOIL_SAMPLE = EXAMPLES / "e387-xfoil-polar-sample.txt"
XFLR5_SAMPLE = EXAMPLES / "e387-xflr5-polar-sample.txt"

# Two synthetic tunnel runs for the hand calculation. At Re 200,000 the log-Reynolds weight is
# ln 2 / ln 4 = 0.5, so the measured curve is cl 0.42, 0.62, 0.82 and cd sqrt(0.020 x 0.005) = 0.010,
# sqrt(0.016 x 0.009) = 0.012 and sqrt(0.018 x 0.008) = 0.012 at 0, 2 and 4 degrees.
RUNS = (
    TunnelRun(
        100000,
        (PolarPoint(0.0, 0.40, 0.020), PolarPoint(2.0, 0.60, 0.016), PolarPoint(4.0, 0.80, 0.018)),
    ),
    TunnelRun(
        400000,
        (PolarPoint(0.0, 0.44, 0.005), PolarPoint(2.0, 0.64, 0.009), PolarPoint(4.0, 0.84, 0.008)),
    ),
)


def xfoil_text(rows, re="0.200", name="E387 hand check"):
    """A polar in the XFOIL 6.97 layout: one Ncrit and seven columns (iopol.f POLWRIT, PINDEX.INC)."""
    head = [
        " ",
        "       XFOIL         Version 6.97",
        " ",
        f" Calculated polar for: {name}",
        " ",
        " 1 1 Reynolds number fixed          Mach number fixed         ",
        " ",
        " xtrf =   1.000 (top)        1.000 (bottom)  ",
        f" Mach =   0.000     Re =     {re} e 6     Ncrit =   9.000",
        " ",
        "   alpha    CL        CD       CDp       CM     Top_Xtr  Bot_Xtr",
        "  ------ -------- --------- --------- -------- -------- --------",
    ]
    body = [
        f" {a:7.3f}{cl:9.4f}{cd:10.5f}{0.004:10.5f}{-0.08:9.4f}{0.5:9.4f}{0.9:9.4f}"
        for a, cl, cd in rows
    ]
    return ("\n".join(head + body) + "\n").encode()


HAND_ROWS = [(-1.0, 0.30, 0.0130), (1.0, 0.50, 0.0120), (3.0, 0.75, 0.0115), (5.0, 0.95, 0.0140)]


class ReadPolarTest(unittest.TestCase):
    def test_xfoil_sample_parses_every_field(self):
        raw = XFOIL_SAMPLE.read_bytes()
        polar = read_polar(raw, XFOIL_SAMPLE.name)
        self.assertEqual((polar.tool, polar.tool_version), ("XFOIL", "6.99"))
        self.assertEqual(polar.airfoil, "E387 sample written for Studio, not XFOIL output")
        self.assertEqual(
            (polar.reynolds, polar.mach, polar.ncrit, polar.ncrit_bottom), (200000.0, 0.0, 9.0, 9.0)
        )
        self.assertEqual((polar.xtr_forced_top, polar.xtr_forced_bottom), (1.0, 1.0))
        self.assertEqual(len(polar.points), 18)
        self.assertEqual(
            polar.points[0], ComputedPoint(-5.0, -0.2231, 0.01288, 0.0048, -0.085, 0.72, 0.55)
        )
        self.assertEqual(
            polar.points[-1], ComputedPoint(12.0, 1.3087, 0.03968, 0.02905, -0.068, 0.04, 1.0)
        )
        self.assertEqual(polar.alpha_range_deg, (-5.0, 12.0))
        self.assertEqual(polar.source_name, "e387-xfoil-polar-sample.txt")
        self.assertEqual(polar.sha256, hashlib.sha256(raw).hexdigest())
        self.assertEqual(polar.warnings, ())
        self.assertEqual(polar.legend(), "XFOIL 6.99 · Re 200,000 · Ncrit 9 · computed")

    def test_xflr5_sample_parses_every_field(self):
        raw = XFLR5_SAMPLE.read_bytes()
        polar = read_polar(raw, XFLR5_SAMPLE.name)
        self.assertEqual((polar.tool, polar.tool_version), ("XFLR5", "6.10.04"))
        self.assertEqual(polar.airfoil, "E387 sample written for Studio, not XFLR5 output")
        self.assertEqual(
            (polar.reynolds, polar.mach, polar.ncrit, polar.ncrit_bottom), (300000.0, 0.0, 9.0, 9.0)
        )
        self.assertEqual((polar.xtr_forced_top, polar.xtr_forced_bottom), (1.0, 1.0))
        self.assertEqual(len(polar.points), 29)
        self.assertEqual(
            polar.points[0], ComputedPoint(-2.0, 0.1242, 0.00943, 0.00296, -0.083, 0.66, 0.62)
        )
        self.assertEqual(
            polar.points[-1], ComputedPoint(12.0, 1.3448, 0.03727, 0.02744, -0.069, 0.03, 1.0)
        )
        self.assertEqual(polar.alpha_range_deg, (-2.0, 12.0))
        self.assertEqual(polar.source_name, "e387-xflr5-polar-sample.txt")
        self.assertEqual(polar.sha256, hashlib.sha256(raw).hexdigest())
        self.assertEqual(polar.warnings, ())
        self.assertEqual(polar.legend(), "XFLR5 6.10.04 · Re 300,000 · Ncrit 9 · computed")

    def test_xflr5_rows_without_transition_and_xfoil_697_layout(self):
        # ExportPolar writes the two transition columns only when XTr1 < 990, so such rows have 8 values.
        lines = XFLR5_SAMPLE.read_text().splitlines()
        lines[11] = "  -2.000   0.1242   0.00943   0.00296  -0.0830  -0.4500   0.0000   0.9185"
        polar = read_polar("\n".join(lines).encode(), "x.txt")
        self.assertEqual(
            polar.points[0], ComputedPoint(-2.0, 0.1242, 0.00943, 0.00296, -0.083, None, None)
        )
        old = read_polar(xfoil_text(HAND_ROWS), "old.pol")
        self.assertEqual(
            (old.tool_version, old.ncrit, old.ncrit_bottom, len(old.points)), ("6.97", 9.0, 9.0, 4)
        )
        two = read_polar(
            xfoil_text(HAND_ROWS).replace(b"Ncrit =   9.000", b"Ncrit =   9.000  7.000"), "two.pol"
        )
        self.assertEqual((two.ncrit, two.ncrit_bottom), (9.0, 7.0))
        self.assertIn("Ncrit 9/7", two.legend())

    def assertRefused(self, raw, *parts):
        with self.assertRaises(ValueError) as caught:
            read_polar(raw, "bad.pol")
        for part in parts:
            self.assertIn(part, str(caught.exception))

    def test_refusals_name_the_line(self):
        sample = XFOIL_SAMPLE.read_bytes()
        self.assertRefused(
            sample.replace(b"Re =     0.200 e 6", b""), "bad.pol, line 9", "Reynolds number"
        )
        self.assertRefused(sample.replace(b"0.200 e 6", b"0.000 e 6"), "line 9", "inviscid")
        self.assertRefused(b"\n".join(sample.splitlines()[:12]), "line 12", "no rows")
        self.assertRefused(sample.replace(b"-0.2231", b"    NaN"), "line 13", "CL", "finite")
        self.assertRefused(sample.replace(b"-0.2231", b"*******"), "line 13", "CL", "not a number")
        self.assertRefused(sample.replace(b"  -4.000", b"  -5.000"), "line 14", "repeats line 13")
        self.assertRefused(sample + b" " * polar_import.MAX_BYTES, "2 MB")
        self.assertRefused(b"alpha,cl,cd\n0,0.3,0.01\n", "line 1", "unknown format")
        self.assertRefused(
            sample.replace(b" 1 1 Reynolds number fixed   ", b" 2 1 Reynolds number ~ 1/sqrt(CL)"),
            "line 6",
            "varies with CL",
        )
        xflr5 = XFLR5_SAMPLE.read_bytes()
        self.assertRefused(
            xflr5.replace(b"  alpha     CL   ", b"  alpha     Re      CL   "), "line 10", "type 4"
        )

    def test_load_polar_refuses_a_large_file_without_reading_it_all(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "huge.pol")
            path.write_bytes(XFOIL_SAMPLE.read_bytes() + b" " * (polar_import.MAX_BYTES + 10))
            with self.assertRaisesRegex(ValueError, "huge.pol is larger than the 2 MB"):
                polar_import.load_polar(path)


class CompareTest(unittest.TestCase):
    def test_differences_match_a_hand_calculation(self):
        polar = read_polar(xfoil_text(HAND_ROWS), "hand.pol")
        c = compare_with_tunnel(polar, RUNS)
        # Measured at 1 deg: cl (0.42 + 0.62) / 2 = 0.52, cd (0.010 + 0.012) / 2 = 0.011; at 3 deg: 0.72 and 0.012.
        # Computed minus measured: cl -0.02 and +0.03, cd +0.001 and -0.0005; -1 and 5 deg lie outside 0 to 4 deg.
        self.assertEqual((c.count, c.alpha_range_deg, c.bracket), (2, (1.0, 3.0), (100000, 400000)))
        self.assertEqual(c.measured_alpha_deg, (0.0, 4.0))
        self.assertAlmostEqual(c.cl.mean, 0.005, places=12)
        self.assertAlmostEqual(c.cl.largest, 0.03, places=12)
        self.assertEqual(c.cl.largest_alpha_deg, 3.0)
        self.assertAlmostEqual(c.cd.mean, 0.00025, places=12)
        self.assertAlmostEqual(c.cd.largest, 0.001, places=12)
        self.assertEqual(c.cd.largest_alpha_deg, 1.0)
        self.assertEqual(c.warnings, ())
        text = comparison_text(polar, c)
        self.assertIn("2 computed angles from 1° to 3°", text)
        self.assertIn("CL mean +0.0050, largest +0.0300 at 3°", text)
        self.assertIn("CD mean +0.00025, largest +0.00100 at 1°", text)

    def test_warnings(self):
        outside = compare_with_tunnel(read_polar(xfoil_text(HAND_ROWS, re="0.600"), "a.pol"), RUNS)
        self.assertEqual((outside.count, outside.cl, outside.cd), (0, None, None))
        self.assertIn(
            "Re 600,000 is outside the tunnel runs, Re 100,000 to 400,000", outside.warnings[0]
        )
        apart = compare_with_tunnel(
            read_polar(xfoil_text([(6.0, 1.0, 0.02), (8.0, 1.1, 0.03)]), "b.pol"), RUNS
        )
        self.assertEqual((apart.count, apart.cl), (0, None))
        self.assertIn("do not overlap", apart.warnings[0])
        named = compare_with_tunnel(
            read_polar(xfoil_text(HAND_ROWS, name="NACA 4412"), "c.pol"), RUNS
        )
        self.assertEqual(named.count, 2)
        self.assertIn("does not mention E387", named.warnings[0])
        for name in ("e387", "Eppler E-387 (C)", "EPPLER 387"):
            polar = read_polar(xfoil_text(HAND_ROWS, name=name), "d.pol")
            self.assertEqual(compare_with_tunnel(polar, RUNS).warnings, (), name)


def violet_pixels(widget):
    image = widget.grab().toImage().convertToFormat(QImage.Format_RGB32)
    pixels = np.frombuffer(image.constBits(), np.uint8).reshape(
        image.height(), image.bytesPerLine() // 4, 4
    )
    target = QColor(IMPORTED_COLOR)
    bgr = np.array([target.blue(), target.green(), target.red()], dtype=int)
    return int((np.abs(pixels[:, : image.width(), :3].astype(int) - bgr).max(axis=2) < 30).sum())


class AeroLabOverlayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = AeroLabPanel()
        self.panel.resize(1100, 900)
        self.panel.show()
        self.app.processEvents()

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()

    def import_file(self, path):
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
            self.panel.import_polar.click()
        self.app.processEvents()

    def test_neuralfoil_bridge_import_via_control(self):
        self.import_file(EXAMPLES / "e387-neuralfoil-studio.json")
        self.assertEqual(self.panel.plot.imported.tool, "NeuralFoil")
        self.assertIn("confidence", self.panel.comparison.text().lower())
        self.assertIn("NeuralFoil", self.panel.legend.text())

    def test_flow5_import_via_control(self):
        raw = XFLR5_SAMPLE.read_bytes().replace(b"xflr5 v6.10.04", b"flow5 v7.59", 1)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "flow5.txt"
            path.write_bytes(raw)
            self.import_file(path)
        self.assertEqual(self.panel.plot.imported.tool, "flow5")
        self.assertIn("flow5 7.59", self.panel.legend.text())

    def test_overlay_legend_comparison_and_clear(self):
        before, readings = self.panel.result, [m.text() for m in self.panel.metrics]
        self.assertFalse(self.panel.clear_polar.isEnabled())
        # Antialiased edges of the measured curves can blend into a few violet pixels on some platforms (7 on
        # Ubuntu CI), so the overlay is measured against the chart's own count without it.
        baseline = violet_pixels(self.panel.plot)
        self.assertLess(baseline, 50)
        self.import_file(XFOIL_SAMPLE)
        polar = self.panel.plot.imported
        self.assertEqual(polar.legend(), "XFOIL 6.99 · Re 200,000 · Ncrit 9 · computed")
        self.assertIn(
            "Violet dashed line: XFOIL 6.99 · Re 200,000 · Ncrit 9 · computed",
            self.panel.legend.text(),
        )
        self.assertGreater(violet_pixels(self.panel.plot), baseline + 50)
        self.assertTrue(self.panel.comparison.isVisible())
        self.assertIn("Computed − measured at Re 200,000", self.panel.comparison.text())
        self.assertIn("14 computed angles from −3° to 10°", self.panel.comparison.text())
        self.assertTrue(self.panel.clear_polar.isEnabled())
        # The wing study keeps using the tunnel data: its result and readings do not change.
        self.assertEqual(self.panel.result, before)
        self.assertEqual([m.text() for m in self.panel.metrics], readings)
        # The drag channel shows the computed drag coefficients, inside the axis.
        self.panel.channel.setCurrentIndex(1)
        self.assertEqual(self.panel.plot.field, "cd")
        self.assertGreaterEqual(self.panel.plot.axes()[1].hi, max(p.cd for p in polar.points))
        self.assertLessEqual(self.panel.plot.axes()[0].lo, polar.alpha_range_deg[0])
        self.assertIn("Violet dashed line", self.panel.legend.text())
        self.panel.clear_polar.click()
        self.app.processEvents()
        self.assertIsNone(self.panel.plot.imported)
        self.assertNotIn("computed", self.panel.legend.text())
        self.assertFalse(self.panel.comparison.isVisible())
        self.assertFalse(self.panel.clear_polar.isEnabled())
        self.panel.channel.setCurrentIndex(0)
        self.app.processEvents()
        self.assertEqual(violet_pixels(self.panel.plot), baseline)

    def test_warnings_and_refusals_show_below_the_chart(self):
        with tempfile.TemporaryDirectory() as folder:
            other = Path(folder, "naca.pol")
            other.write_bytes(xfoil_text(HAND_ROWS, re="0.600", name="NACA 4412"))
            self.import_file(other)
            text = self.panel.comparison.text()
            self.assertIn("Re 600,000 is outside the tunnel runs, Re 59,885 to 458,992", text)
            self.assertIn("does not mention E387", text)
            broken = Path(folder, "broken.pol")
            broken.write_bytes(XFOIL_SAMPLE.read_bytes().replace(b"  -4.000", b"  -5.000"))
            self.import_file(broken)
            self.assertIn("broken.pol, line 14", self.panel.comparison.text())
            self.assertEqual(
                self.panel.plot.imported.source_name, "naca.pol"
            )  # the earlier polar stays

    def test_the_section_data_box_shows_its_whole_text(self):
        # "(measured)" and "(computed)" end its two entries, and the box cut them off at every window size.
        self.import_file(XFOIL_SAMPLE)
        box, option = self.panel.section, QStyleOptionComboBox()
        box.initStyleOption(option)
        field = box.style().subControlRect(
            QStyle.CC_ComboBox, option, QStyle.SC_ComboBoxEditField, box
        )
        entries = [box.itemText(i) for i in range(box.count())]
        self.assertGreaterEqual(
            field.width(), max(map(box.fontMetrics().horizontalAdvance, entries))
        )

    def test_polar_import_stays_within_the_page(self):
        # Relative to the page's other cards, as for the endurance card: styles change every control's width.
        content = self.panel.findChild(QScrollArea).widget()
        cards = [content.layout().itemAt(i).widget() for i in range(content.layout().count())]
        polar_card = self.panel.plot.parentWidget()
        others = [card for card in cards if card is not polar_card]
        self.assertIn(polar_card, cards)
        self.assertEqual(
            len(others), 4
        )  # the wing study inputs, and the endurance, flight power and design sweep cards

        def narrowest():
            self.app.processEvents()
            return content.minimumSizeHint().width()

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        broken = Path(folder.name, "a-long-file-name-for-a-refused-xfoil-polar-save-file.pol")
        broken.write_bytes(b"not a polar")
        self.import_file(XFLR5_SAMPLE)
        self.import_file(
            broken
        )  # the comparison text now also quotes the refusal and the file name
        added = (self.panel.import_polar, self.panel.clear_polar, self.panel.comparison)
        with_import = narrowest()
        for widget in added:
            widget.hide()
        without_import = narrowest()
        for widget in added:
            widget.show()
        self.assertLessEqual(with_import, without_import)
        narrowest_card = min(card.minimumSizeHint().width() for card in others)
        self.assertLessEqual(self.panel.comparison.minimumSizeHint().width(), narrowest_card)
        self.assertLessEqual(
            self.panel.import_polar.minimumSizeHint().width()
            + self.panel.clear_polar.minimumSizeHint().width(),
            narrowest_card,
        )


class NeuralFoilBridgeTests(unittest.TestCase):
    def test_import_real_bridge_sample(self):
        p = polar_import.load_polar(EXAMPLES / "e387-neuralfoil-studio.json")
        self.assertEqual(p.tool, "NeuralFoil")
        self.assertEqual(p.reynolds, 200000)
        self.assertGreater(len(p.points), 3)
        self.assertTrue(all(0 <= x.confidence <= 1 for x in p.points))
        self.assertTrue(any("confidence" in w.lower() for w in p.warnings))
        raw = json.loads((EXAMPLES / "e387-neuralfoil-studio.json").read_text())
        self.assertEqual(len(p.points), len(raw["rows"]))
        self.assertAlmostEqual(p.points[0].confidence, raw["rows"][0]["analysis_confidence"])
        self.assertAlmostEqual(p.points[0].cd, raw["rows"][0]["CD"])
        self.assertEqual(p.points[0].cdp, None)
        self.assertEqual(p.mach, 0)

    def test_reject_bad_bridge(self):
        with self.assertRaises(ValueError):
            polar_import.read_polar(b'{"format":"aerostudio.neuralfoil.v1"}', "bad.json")
        for field, value in (("airfoil", None), ("model_size", ["xlarge"]), ("reynolds", True)):
            with self.subTest(field=field):
                sample = json.loads((EXAMPLES / "e387-neuralfoil-studio.json").read_text())
                sample[field] = value
                with self.assertRaises(ValueError):
                    polar_import.read_polar(json.dumps(sample).encode(), "bad.json")

    def test_bad_rows_are_rejected_not_silently_discarded(self):
        sample = json.loads((EXAMPLES / "e387-neuralfoil-studio.json").read_text())
        sample["rows"][0]["analysis_confidence"] = -0.1
        with self.assertRaisesRegex(ValueError, "invalid output row"):
            polar_import.read_polar(json.dumps(sample).encode(), "bad.json")
        sample["rows"][0]["analysis_confidence"] = 0.01
        p = polar_import.read_polar(json.dumps(sample).encode(), "low.json")
        self.assertEqual(p.points[0].confidence, 0.01)
        self.assertEqual(len(p.points), len(sample["rows"]))


class Flow5PolarTests(unittest.TestCase):
    def test_the_file_that_flow5_7_58_wrote(self):
        """tools/flow5_polars.py makes the file."""
        path = EXAMPLES / "naca2412-flow5-polar.txt"
        result = read_polar(path.read_bytes(), path.name)
        self.assertEqual(
            (result.tool, result.tool_version, result.airfoil), ("flow5", "7.58", "NACA 2412")
        )
        self.assertEqual((result.reynolds, result.mach, result.ncrit), (200_000, 0, 9))
        self.assertEqual((result.points[0].alpha_deg, result.points[-1].alpha_deg), (-8, 15))
        point = next(point for point in result.points if point.alpha_deg == 0)
        self.assertEqual((point.cl, point.cd), (0.2817, 0.01017))
        self.assertEqual(result.warnings, ())

    def test_every_release_with_the_known_layout_is_read(self):
        for version in (
            "7.53",
            "7.54",
            "7.58",
            "7.59",
            "8.00",
        ):  # 7.58 is the release of October 2026
            raw = XFLR5_SAMPLE.read_bytes().replace(
                b"xflr5 v6.10.04", b"flow5 v" + version.encode(), 1
            )
            with self.subTest(version):
                result = read_polar(raw, "flow5.txt")
                self.assertEqual((result.tool, result.tool_version), ("flow5", version))
                self.assertEqual(result.reynolds, 300000)
                self.assertGreater(len(result.points), 3)

    def test_a_changed_layout_is_refused(self):
        raw = XFLR5_SAMPLE.read_bytes().replace(b"xflr5 v6.10.04", b"flow5 v8.00", 1)
        changed = raw.replace(b"Chinge", b"Cflap ", 1)
        self.assertNotEqual(changed, raw)
        with self.assertRaisesRegex(ValueError, "unexpected columns .*flow5's text export"):
            read_polar(changed, "flow5.txt")

    def test_reject_csv_and_variable_re(self):
        raw = XFLR5_SAMPLE.read_bytes().replace(b"xflr5 v6.10.04", b"flow5 v7.59", 1)
        csv = raw.replace(b"alpha     CL", b"alpha,    CL", 1)
        with self.assertRaises(ValueError):
            read_polar(csv, "flow5.csv")
        variable = raw.replace(b" 1 1 Reynolds number", b" 2 1 Reynolds number", 1)
        self.assertNotEqual(variable, raw)
        with self.assertRaisesRegex(ValueError, "varies with CL"):
            read_polar(variable, "flow5.txt")


if __name__ == "__main__":
    unittest.main()
