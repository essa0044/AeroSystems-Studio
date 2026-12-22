import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from aerostudio import model
from aerostudio.editor import Editor


class MassPropertiesPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.editor = Editor()
        self.addCleanup(self.editor.deleteLater)
        self.project = model.Project("Mass properties", [])
        self.editor.bind(self.project)

    def readouts(self):
        return (
            self.editor.metrics[0].text(),
            self.editor.metrics[1].text(),
            self.editor.cg_margin.text(),
            self.editor.pitch_inertia.text(),
        )

    def test_installed_mass_properties_follow_live_inspector_changes(self):
        self.assertEqual(
            self.editor.cg_limits.text(),
            "Limits of this synthetic airframe: 2.85 m to 3.45 m aft of the nose",
        )
        empty = self.readouts()
        self.assertEqual(
            empty,
            (
                "690.0 kg",
                "3.150 m",
                "CG margin +0.300 m · inside limits",
                "Pitch inertia 1,552.5 kg·m²",
            ),
        )

        self.editor.install_component("sensor")
        self.assertNotEqual(self.readouts(), empty)
        self.editor.mass.setValue(345)
        self.editor.station.setValue(0)
        forward = self.readouts()
        self.assertEqual(forward[1], "2.100 m")
        self.assertIn("-0.750 m · forward of limit", forward[2])
        self.assertIn("Loaded CG 2.100 m", self.editor.cg_envelope.accessibleDescription())
        self.editor.connected.setChecked(False)
        self.assertEqual(self.readouts(), forward)
        self.editor.connected.setChecked(True)
        self.assertEqual(self.readouts(), forward)

        self.editor.station.setValue(8)
        aft = self.readouts()
        self.assertEqual(aft[1], "4.767 m")
        self.assertIn("-1.317 m · aft of limit", aft[2])
        self.assertNotEqual(aft[3], forward[3])
        with patch.object(self.editor, "confirm_removal", return_value=True):
            self.editor.remove.click()
        self.assertEqual(self.readouts(), empty)

    def test_loading_project_updates_envelope_at_a_limit(self):
        part = model.make_component("sensor")
        part.mass_kg, part.station_m, part.enabled = 345, 4.05, False
        project = model.Project("Saved aircraft", [part])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "aircraft.json"
            model.save_project(project, path)
            self.editor.bind(model.load_project(path))

        self.assertEqual(self.editor.metrics[1].text(), "3.450 m")
        self.assertIn("+0.000 m · at aft limit", self.editor.cg_margin.text())
        self.assertAlmostEqual(self.editor.cg_envelope.cg_m, 3.45)

    def test_submillimetre_margins_keep_sign_and_boundary(self):
        part = model.make_component("sensor")
        part.mass_kg, part.station_m = 345, 4.0497
        project = model.Project("Near aft limit", [part])
        self.editor.bind(project)
        self.assertIn("+0.1 mm · inside limits, nearest aft limit", self.editor.cg_margin.text())
        part.station_m = 4.0503
        self.editor.bind(project)
        self.assertIn("-0.1 mm · aft of limit", self.editor.cg_margin.text())
