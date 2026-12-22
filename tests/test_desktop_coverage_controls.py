"""Exercise the desktop's rarely used viewport and small-workspace controls."""

import csv
import unittest
from importlib.metadata import PackageNotFoundError
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QPushButton

from aerostudio import charts, model, settings, theme
from aerostudio.architecture import ArchitecturePanel
from aerostudio.feeder_panel import FeederPanel
from aerostudio.help_menu import _show_about
from aerostudio.load_panel import LoadPanel
from aerostudio.structures import G, MATERIALS, solve
from aerostudio.structures_panel import BeamPlot, StructurePanel
from aerostudio.tutor_panel import AskGuides
from aerostudio.tutor_setup import TutorSetup, _Check
from aerostudio.vendor_import_dialog import (
    MeasuredDataReview,
    QuarcChannelDialog,
    open_vendor_import,
)
from aerostudio.viewport import AircraftViewport
from tests.test_page import offered, tab_traps
from tests.test_quarc_import import mat4


class DesktopControlsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(settings.temporary())

    def widget(self, cls):
        obj = cls()
        self.addCleanup(obj.deleteLater)
        self.addCleanup(obj.close)
        return obj

    def test_viewport_marker_hover_selection_and_camera_navigation(self):
        p = self.widget(AircraftViewport)
        p.resize(600, 450)
        p.set_components(
            [
                {"id": "one", "name": "Sensor & probe", "x_m": 2.5, "y_m": 0, "z_m": 0},
                {"id": "two", "name": "Battery", "x_m": 2.5, "y_m": 0, "z_m": 0},
                {"id": "invalid", "name": "Bad", "x_m": float("nan"), "y_m": 0, "z_m": 0},
            ]
        )
        p.show()
        self.app.processEvents()
        selected = []
        p.selected.connect(selected.append)
        self.assertEqual(len(p._hits), 2)
        self.assertGreater((p._hits[0][0] - p._hits[1][0]).manhattanLength(), 19)
        point = p._hits[0][0].toPoint()
        QTest.mouseMove(p, point)
        self.assertEqual(p.cursor().shape(), Qt.CursorShape.PointingHandCursor)
        self.assertIn("Sensor &amp; probe", p.toolTip())
        QTest.mouseClick(p, Qt.MouseButton.LeftButton, pos=point)
        self.assertEqual(selected, ["one"])
        self.assertEqual(p._selected, "one")
        empty = QPoint(15, 15)
        QTest.mouseMove(p, empty)
        self.assertIn("Drag to orbit", p.toolTip())
        QTest.mouseClick(p, Qt.MouseButton.LeftButton, pos=empty)
        QTest.mouseClick(p, Qt.MouseButton.RightButton, pos=empty)
        self.assertEqual(selected, ["one"])
        start = QPoint(150, 150)
        QTest.mousePress(p, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(p, start + QPoint(1, 0))
        self.assertFalse(p._dragged)
        QTest.mouseMove(p, start + QPoint(50, 25))
        QTest.mouseRelease(p, Qt.MouseButton.LeftButton, pos=start + QPoint(50, 25))
        self.assertNotEqual(p._az, -36)
        self.assertTrue(all(not button.isChecked() for button in p._buttons.values()))
        QTest.mousePress(p, Qt.MouseButton.MiddleButton, pos=start)
        QTest.mouseMove(p, start + QPoint(25, 30))
        QTest.mouseRelease(p, Qt.MouseButton.MiddleButton, pos=start + QPoint(25, 30))
        self.assertEqual(p._pan, QPointF(25, 30))
        QTest.mouseDClick(p, Qt.MouseButton.LeftButton, pos=empty)
        self.assertEqual(p._pan, QPointF())
        self.assertEqual((p._az, p._el), (-36, 27))
        for key, preset in [
            (Qt.Key.Key_2, "top"),
            (Qt.Key.Key_3, "side"),
            (Qt.Key.Key_4, "front"),
            (Qt.Key.Key_Home, "iso"),
        ]:
            QTest.keyClick(p, key)
            self.assertEqual((p._az, p._el), p._PRESETS[preset])
            self.assertFalse(p.grab().isNull())
        QTest.keyClick(p, Qt.Key.Key_Plus)
        self.assertAlmostEqual(p._zoom, 1.15)
        QTest.keyClick(p, Qt.Key.Key_Minus)
        self.assertAlmostEqual(p._zoom, 1.0)
        QTest.keyClick(p, Qt.Key.Key_A)
        for pixels, angle in [(QPoint(), QPoint(0, 120)), (QPoint(0, 90), QPoint())]:
            event = QWheelEvent(
                QPointF(start),
                QPointF(p.mapToGlobal(start)),
                pixels,
                angle,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            QApplication.sendEvent(p, event)
            self.assertTrue(event.isAccepted())
        self.assertAlmostEqual(p._zoom, 1.15**2)
        p.set_components([])
        self.assertIsNone(p._selected)
        p.grab()
        self.assertIsNone(p._hit(QPointF(point)))

    def test_architecture_disconnected_and_empty_bus(self):
        p = self.widget(ArchitecturePanel)
        part = model.make_component("sensor")
        part.enabled = False
        project = model.Project("One part", [part])
        p.bind(project)
        texts = [label.text() for label in p.findChildren(QLabel)]
        self.assertIn("No equipment is connected to the bus.", texts)
        self.assertIn("Disconnected equipment (1)", texts)
        seen = []
        p.selected.connect(seen.append)
        node = next(
            button
            for button in p.findChildren(QPushButton)
            if part.label in button.accessibleName()
        )
        node.click()
        self.assertEqual(seen, [part.id])
        part.enabled = True
        p.bind(project)
        self.assertIn("None connected", [label.text() for label in p.findChildren(QLabel)])

    def test_load_disconnected_duplicate_options_and_no_selection(self):
        p = self.widget(LoadPanel)
        a, b = model.make_component("sensor"), model.make_component("sensor")
        b.label = a.label
        b.enabled = False
        p.bind(model.Project("Two loads", [a, b]))
        self.assertEqual(p.load.itemText(p.load.findData(a.id)), f"{a.label} (1)")
        self.assertEqual(p.load.itemText(p.load.findData(b.id)), f"{a.label} (2) · disconnected")
        p.bind(model.Project("No loads", []))
        seen = []
        p.changed.connect(lambda: seen.append(True))
        p._write_load()
        self.assertFalse(seen)
        self.assertFalse(p.priority.isEnabled())

    def test_feeder_invalid_and_cancelled_and_failed_exports(self):
        p = self.widget(FeederPanel)
        with patch(
            "aerostudio.feeder_panel.calculate_feeder", side_effect=ValueError("infeasible feeder")
        ):
            p.refresh()
        self.assertEqual(p.warning.text(), "infeasible feeder")
        for widget in (p.export, p.balance, p.readings, p.supply, p.sizing):
            self.assertFalse(offered(widget), widget)
        p.export_csv()  # there is no result, so it does not ask for a file
        p.refresh()
        for widget in (p.export, p.balance, p.readings, p.supply, p.sizing):
            self.assertTrue(offered(widget), widget)
        self.assertFalse(offered(p.warning))
        with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
            p.export_csv()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "missing" / "feeder.csv"
            with (
                patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")),
                patch("aerostudio.feeder_panel.warn") as warning,
            ):
                p.export_csv()
            self.assertFalse(path.exists())
            self.assertEqual(warning.call_args.args[1], "Export failed")
            source, load = model.make_component("generator"), model.make_component("sensor")
            source.station_m, load.station_m = 0, 1
            p.bind(model.Project("Installed", [source, load]))
            p.mode.setCurrentIndex(1)
            path = Path(folder) / "installed.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                p.export_csv()
            with path.open(encoding="utf-8", newline="") as stream:
                document = dict(list(csv.reader(stream))[1:])
            self.assertIn(source.id, document.values())
            self.assertIn(load.id, document.values())

    def test_beam_empty_plot_zero_load_buckling_margin_and_export_failure(self):
        plot = self.widget(BeamPlot)
        plot.resize(400, 200)
        self.assertIsNone(plot.result)
        self.assertFalse(plot.grab().isNull())
        p = self.widget(StructurePanel)
        p.weight.setChecked(False)
        p.mass.setValue(0)
        self.assertIn("carries no load", p.cue.text())
        p.width_input.setValue(5)
        p.depth_input.setValue(60)
        p.span.setValue(1000)
        r = solve(1, 0.005, 0.060, 1, MATERIALS[p.material.currentData()], self_weight=False)
        p.mass.setValue(0.8 * r.buckling_end_load_n / G)
        flagged = p.warning.text()
        self.assertIn("lateral-torsional buckling margin", flagged)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "missing" / "beam.csv"
            with (
                patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")),
                patch("aerostudio.structures_panel.warn") as warning,
            ):
                p.export_csv.click()
            self.assertEqual(warning.call_args.args[1], "Export failed")
            self.assertEqual(p.warning.text(), flagged)  # the beam is still flagged
            self.assertFalse(path.exists())
        p.mass.setValue(0.5 * r.buckling_end_load_n / G)
        self.assertIn("No check flags this beam. Its buckling margin is 2.00.", p.cue.text())

    def test_about_displays_missing_jsbsim_version(self):
        seen = []

        def capture(box):
            seen.append((box.text(), box.informativeText()))

        with (
            patch("aerostudio.help_menu.version", side_effect=PackageNotFoundError),
            patch("aerostudio.help_menu.QMessageBox.exec", new=capture),
        ):
            _show_about(None)
        self.assertIn("JSBSim version unavailable", seen[0][0])
        self.assertIn("LGPL", seen[0][1])

    def test_preferred_font_and_signed_axis_labels(self):
        with patch.object(theme.QFontDatabase, "families", return_value=["Inter"]):
            font = theme.ui_font(13)
        self.assertEqual(font.pointSize(), 13)
        self.assertEqual(font.family(), "Inter")
        axis = charts.Axis(-1, 1, "Error", plus=True, decimals=2)
        self.assertEqual(axis.label(0.25), "+0.25")

    def test_tutor_ignores_stale_response_and_opens_https_link(self):
        p = self.widget(AskGuides)
        before = p.answer.toPlainText()
        p._finish(p._serial - 1, None)
        self.assertEqual(p.answer.toPlainText(), before)
        target = QUrl("https://example.org/guide")
        with patch("aerostudio.tutor_panel.QDesktopServices.openUrl") as open_url:
            p.open_link(target)
        open_url.assert_called_once_with(target)

    def test_cancelled_and_stale_tutor_setup_and_settings_error(self):
        job = _Check(4)
        job.cancelled.set()
        with patch("aerostudio.tutor_setup.tutor.ollama_models") as lookup:
            job.run()
        lookup.assert_not_called()
        self.assertTrue(job.ended.is_set())
        with patch.object(TutorSetup, "check"):
            p = self.widget(TutorSetup)
        before = p.outcome.text()
        p._finish(p._serial - 1, None)
        self.assertEqual(p.outcome.text(), before)
        p._fit()
        with (
            patch("aerostudio.tutor_setup.settings.set_tutor", side_effect=OSError("readonly")),
            patch("aerostudio.tutor_setup.warn") as warning,
        ):
            p.decline()
        self.assertEqual(p.result(), 0)
        self.assertIn("readonly", warning.call_args.args[-1])

    def test_vendor_import_cancel_blank_duplicate_and_failed_save(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "run.mat"
            raw = mat4(((0, 1, 2, 3), (0.25, 4, 5, 6)))
            path.write_bytes(raw)
            p = QuarcChannelDialog(path, raw)
            self.addCleanup(p.deleteLater)
            self.assertEqual(tab_traps(p), [])
            for i in (0, 1):
                p.channel_table.item(i, 0).setText("Same")
                p.channel_table.cellWidget(i, 1).setCurrentText("V")
                p.channel_table.cellWidget(i, 2).setCurrentText("measured")
            p.accept()
            self.assertIsNone(p.dataset)
            self.assertIn("both give the signal", p.error.text().lower())
            p.channel_table.item(1, 0).setText("Other")
            p.accept()
            self.assertEqual(len(p.dataset.signals), 2)
            review = MeasuredDataReview(p.dataset)
            self.addCleanup(review.deleteLater)
            self.assertEqual(tab_traps(review), [])
            with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
                review.save_dataset()
            self.assertFalse(review.status.text())
            with patch.object(
                QFileDialog,
                "getSaveFileName",
                return_value=(str(Path(folder) / "missing" / "data.json"), ""),
            ):
                review.save_dataset()
            self.assertIn("Could not save", review.status.text())
            with (
                patch.object(QFileDialog, "getOpenFileName", return_value=("", "")),
                patch.object(MeasuredDataReview, "exec") as preview,
            ):
                open_vendor_import(None)
            preview.assert_not_called()
            with (
                patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")),
                patch.object(QuarcChannelDialog, "exec", return_value=0),
                patch.object(MeasuredDataReview, "exec") as preview,
            ):
                open_vendor_import(None)
            preview.assert_not_called()
            warnings = []
            with (
                patch.object(
                    QFileDialog, "getOpenFileName", return_value=(str(path.with_suffix(".txt")), "")
                ),
                patch(
                    "aerostudio.vendor_import_dialog.QMessageBox.exec",
                    new=lambda box: warnings.append(box.text()),
                ),
            ):
                open_vendor_import(None)
            self.assertIn("MAT-file v4", warnings[0])
