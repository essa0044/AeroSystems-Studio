"""Configuration, project links, and guide navigation safeguards."""

import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QLabel, QMessageBox

from aerostudio import electric_aircraft as electric, model, settings
from aerostudio.editor import Editor, NeutralPointDialog
from aerostudio.electric_aircraft_panel import SharedAircraftDialog
from aerostudio.guides import Guides
from aerostudio.window import Studio
from tests.test_stability_import import AVL, read


class WindowBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(settings.temporary())

    def widget(self, cls, *args):
        p = cls(*args)
        self.addCleanup(p.deleteLater)
        if isinstance(p, Studio):

            def close_studio():
                with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
                    p.close()

            self.addCleanup(close_studio)
        else:
            self.addCleanup(p.close)
        return p

    def test_editor_no_project_empty_selection_and_component_limit(self):
        p = self.widget(Editor)
        p.import_neutral_point()
        p.use_studio_lattice()
        p.commit_pending()
        p.delete()
        self.assertIsNone(p.install_component("sensor"))
        project = model.default_project()
        p.bind(project)
        with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
            p.import_neutral_point()
        self.assertIsNone(project.imported_neutral_point)
        p.use_studio_lattice()
        project.components = [model.make_component("sensor") for _ in range(500)]
        p.bind(project)
        with patch.object(QMessageBox, "information") as box:
            self.assertIsNone(p.install_component("sensor"))
        self.assertIn("500 installations", box.call_args.args[-1])
        self.assertEqual(len(project.components), 500)
        d = self.widget(NeutralPointDialog, replace(read(AVL), length_unit="m"))
        self.assertFalse(d.unit.isEnabled())
        self.assertEqual(d.unit.currentText(), "m")

    def test_shared_dialog_without_compatible_or_still_selected_equipment(self):
        w = self.widget(Studio)
        part = model.make_component("sensor")
        w.project.components = [part]
        w.project.electric_aircraft = electric.record(
            w.aero.endurance.case(), [part.id], "Test design"
        )
        w.project.components.clear()
        d = self.widget(SharedAircraftDialog, w)
        texts = [label.text() for label in d.findChildren(QLabel)]
        self.assertTrue(any("Previously selected equipment was removed" in text for text in texts))
        self.assertIn("No compatible equipment in Configuration.", texts)
        self.assertFalse(d.devices)
        d.apply_button.click()
        self.assertEqual(w.project.electric_aircraft["equipment_ids"], [])
        with patch.object(electric, "MAX_BYTES", 10):
            d = self.widget(SharedAircraftDialog, w)
        self.assertIn("exceeds 2 MB", d.preview.text())
        self.assertFalse(d.apply_button.isEnabled())

    def test_studio_action_routes_commit_project_and_experiment_and_report_error(self):
        w = self.widget(Studio)
        with patch.object(SharedAircraftDialog, "exec", return_value=QDialog.Rejected) as execute:
            w.shared_aircraft()
        execute.assert_called_once()
        with patch("aerostudio.vsp_geometry_panel.import_geometry") as geometry:
            w.import_geometry()
        geometry.assert_called_once_with(w.aero)
        with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
            w.export_report()
        with TemporaryDirectory() as folder:
            bad = Path(folder) / "missing" / "report.html"
            with (
                patch.object(QFileDialog, "getSaveFileName", return_value=(str(bad), "")),
                patch.object(QMessageBox, "question", return_value=QMessageBox.No),
            ):
                w.export_report()
            self.assertIn("Could not export engineering report", w.aero.experiment.message.text())
            self.assertFalse(bad.exists())
        # The scheduled scroll is a no-op if the window closes or the workspace is hidden first.
        w._show_flight_test()
        w.show_workspace("home")
        self.app.processEvents()
        self.assertIs(w.pages.currentWidget(), w.home)

    def test_guides_anchor_fallback_and_https(self):
        g = self.widget(Guides, "Ask the guides")
        target = QUrl("https://example.org/guide")
        with patch("aerostudio.guides.QDesktopServices.openUrl") as opened:
            g.follow(target)
        opened.assert_called_once_with(target)
        with patch.object(g.reader, "scrollToAnchor") as fallback:
            g.focus_fragment("unknown-anchor")
        fallback.assert_called_once_with("unknown-anchor")
