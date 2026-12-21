import csv
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from aerostudio.dc_feeder import export_rows
from aerostudio.feeder_panel import FeederPanel
from aerostudio.model import Project, make_component
from tests.test_page import offered


class FeederPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_stations_demand_and_disconnection_follow_project(self):
        p = FeederPanel()
        self.addCleanup(p.deleteLater)
        source, load = make_component("generator"), make_component("sensor")
        source.station_m, load.station_m, load.power_w = 1, 3.9, 9.52
        source.generation_w = 10
        project = Project("Station check", [source, load])
        p.bind(project)
        p.demand.setValue(6)
        self.assertFalse(offered(p.source) or offered(p.load))
        p.mode.setCurrentIndex(1)
        self.assertTrue(offered(p.source) and offered(p.load))
        self.assertAlmostEqual(p.result.source_a, 1)
        self.assertIn(
            "The required input power exceeds the selected source's 10 W rating.", p.warning.text()
        )
        load.station_m += 2
        p.bind(project)
        self.assertAlmostEqual(p.case.one_way_m, 4.9)
        self.assertGreater(p.result.source_a, 1)
        load.enabled = False
        p.bind(project)
        self.assertIsNone(p.result)
        self.assertEqual(p.warning.text(), "Connect a source and a load in Configuration.")
        self.assertFalse(offered(p.export) or offered(p.balance))
        p.mode.setCurrentIndex(0)
        self.assertEqual(p.case.load_w, 6)
        self.assertTrue(offered(p.export) and offered(p.balance))

    def test_the_figures_say_where_the_power_goes_and_whether_the_cable_will_do(self):
        p = FeederPanel()
        self.addCleanup(p.deleteLater)
        self.assertEqual(p.balance.text(), "12.000 W source  →  9.520 W load")
        self.assertEqual(
            [reading.text() for reading in (p.source_current, p.input_voltage, p.wire_loss)],
            ["1 A", "11.9 V", "0.1 W"],
        )
        self.assertEqual(p.converter_loss.text(), "2.38 W")
        self.assertEqual(p.supply.text(), "The load takes 1.904 A at 5 V.")
        self.assertIn("(0.833 %), within the 3 % budget. Minimum area", p.sizing.text())
        self.assertFalse(offered(p.warning))
        p.drop.setValue(0.5)
        self.assertIn("(0.833 %), above the 0.5 % budget. Minimum area", p.warning.text())
        self.assertFalse(offered(p.sizing))

    def test_export_contains_inputs_and_balanced_output(self):
        p = FeederPanel()
        self.addCleanup(p.deleteLater)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "feeder.csv"
            with patch(
                "aerostudio.feeder_panel.QFileDialog.getSaveFileName",
                return_value=(str(target), ""),
            ):
                p.export.click()
            with target.open(encoding="utf-8", newline="") as stream:
                written = list(csv.reader(stream))
        self.assertEqual(
            written,
            [
                [str(value) for value in row]
                for row in export_rows(p.case, p.result, "12 V reference bench")
            ],
        )
        data = dict(written[1:])
        self.assertAlmostEqual(float(data["source_w"]), 12)
        self.assertAlmostEqual(float(data["converter_loss_w"]), 2.38)
        self.assertAlmostEqual(float(data["one_way_m"]), 2.9)
        self.assertEqual(float(data["efficiency_fraction"]), 0.8)
