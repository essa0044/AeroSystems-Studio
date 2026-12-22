"""Aerodynamics edge cases in chart drawing, data selection and desktop exports."""

import tracemalloc
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QFileDialog, QLabel, QTableWidget

from aerostudio import (
    aero_controls,
    aero_lab,
    endurance,
    flight_battery,
    flight_power,
    polar_import,
)
from aerostudio.aero_lab_panel import AeroLabPanel, PolarPlot
from aerostudio.endurance_panel import EnduranceChart, ThrustStandDialog, evaluated, summary
from aerostudio.flight_power_panel import duration_text
from tests.test_endurance import STAND_SWEEP
from tests.test_flight_battery import line_pack
from tests.test_polar_import import XFOIL_SAMPLE, xfoil_text


class AeroDesktopFailuresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def panel(self, cls=AeroLabPanel):
        p = cls()
        self.addCleanup(p.deleteLater)
        self.addCleanup(p.close)
        return p

    def test_polar_plot_without_data_refused_angle_and_tunnel_read_failure(self):
        plot = self.panel(PolarPlot)
        horizontal, vertical = plot.axes()
        self.assertEqual((horizontal.lo, horizontal.hi, vertical.lo, vertical.hi), (0, 1, 0, 1))
        p = self.panel()
        before = p.result
        shown = []

        def inspect(dialog):
            choice = next(
                c
                for c in dialog.findChildren(QComboBox)
                if c.accessibleName() == "Tunnel Reynolds number"
            )
            table = dialog.findChild(QTableWidget)
            message = dialog.findChild(QLabel, "tunnelProblem")
            shown.append((choice.isEnabled(), table.rowCount(), message.text()))
            return QDialog.Rejected

        with (
            patch.object(aero_lab, "read_tunnel_runs", side_effect=OSError("missing tunnel data")),
            patch.object(QDialog, "exec", new=inspect),
        ):
            p.show_measurements()
        self.assertIs(p.result, before)
        self.assertEqual(shown[0][:2], (False, 0))
        self.assertIn("missing tunnel data", shown[0][2])
        polar = polar_import.read_polar(XFOIL_SAMPLE.read_bytes(), XFOIL_SAMPLE.name)
        with patch.object(
            polar_import, "compare_with_tunnel", side_effect=ValueError("bad tunnel data")
        ):
            p.apply_computed_polar(polar)
        self.assertIn("cannot be compared", p.comparison.text())
        self.assertIs(p.plot.imported, polar)
        p.section.setCurrentIndex(1)
        narrow = polar_import.read_polar(
            xfoil_text([(0, 0.1, 0.01), (1, 0.2, 0.02), (2, 0.3, 0.03)]), "narrow.pol"
        )
        p.apply_computed_polar(narrow)
        self.assertIsNone(p.result)
        self.assertIn("outside the imported polar", p.plot.note())
        self.assertFalse(p.plot.grab().isNull())
        p.export_curve()
        p.clear_computed_polar()
        with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
            p.import_computed_polar()
        self.assertIsNone(p.plot.imported)
        with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
            p.export_curve()
        with TemporaryDirectory() as folder:
            target = Path(folder) / "missing" / "wing.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                p.export_curve()
            self.assertFalse(target.exists())
            self.assertIn("Export failed", p.condition.text())

    def test_stopping_a_running_search_and_restore_failure(self):
        p = self.panel()
        p.design_search.budget.setValue(20)
        p.design_search.start()
        self.assertTrue(p.design_search.running)
        p.stop_work()
        QThreadPool.globalInstance().waitForDone(10000)
        self.app.processEvents()
        self.assertFalse(p.design_search.running)
        self.assertIsNone(p.design_search.result)
        self.assertIn("cancelled", p.design_search.status.text())
        data = aero_controls.capture(p)
        data["design_sweep"]["recalculate"] = True
        with patch(
            "aerostudio.design_sweep.sweep", side_effect=ValueError("cannot recalculate sweep")
        ):
            with self.assertRaisesRegex(ValueError, "cannot recalculate sweep"):
                aero_controls.restore(self.panel(), data)

    def test_endurance_disjoint_points_and_plot_marker(self):
        chart = self.panel(EnduranceChart)
        self.assertFalse(chart.grab().isNull())
        points = endurance.sweep(endurance.EnduranceCase(), speeds_m_s=(15, 16, 17)).points
        self.assertTrue(all(point.chain for point in points))
        gap = replace(points[1], chain=None, refusal="example measured data gap")
        result = endurance.Sweep((points[0], gap, points[2]), 15.0, 17.0)
        self.assertIn("Best endurance", summary(result))
        self.assertIn("Some speeds in between are refused", evaluated(result))
        self.assertEqual(evaluated(endurance.Sweep((gap,), None, None)), "")
        chart.result = result
        chart.speed_m_s = 16
        chart.resize(700, 400)
        self.assertFalse(chart.grab().isNull())
        chart.result = endurance.Sweep((gap,), None, None)
        self.assertFalse(chart.grab().isNull())

    def test_endurance_missing_bundled_files_and_file_dialog_errors(self):
        with (
            patch.object(
                endurance, "apc_reference_propeller", side_effect=OSError("no propeller file")
            ),
            patch("aerostudio.cell_profile.dmegc_profile", side_effect=ValueError("no cell file")),
        ):
            p = self.panel()
        c = p.endurance
        self.assertEqual(c.propeller_choice.count(), 1)
        self.assertEqual(c.battery_choice.count(), 1)
        self.assertIsNone(c.case().propeller)
        self.assertIsNotNone(c.result)
        with self.assertRaisesRegex(ValueError, "settings are invalid"):
            c.set_drive_limits({})
        before = c.case()
        with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
            c.open_propeller()
            c.fit_thrust_stand()
        self.assertEqual(c.case(), before)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "missing.txt"
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                c.open_propeller()
                self.assertIn("propeller is unchanged", c.status.text())
                c.fit_thrust_stand()
                self.assertIn("motor is unchanged", c.status.text())
            with (
                patch.object(QFileDialog, "getOpenFileName", return_value=(str(STAND_SWEEP), "")),
                patch.object(ThrustStandDialog, "exec", return_value=QDialog.Rejected),
            ):
                c.fit_thrust_stand()
            self.assertEqual(c.case(), before)
            with (
                patch.object(QFileDialog, "getOpenFileName", return_value=(str(STAND_SWEEP), "")),
                patch.object(ThrustStandDialog, "exec", return_value=QDialog.Accepted),
                patch.object(endurance, "fit_thrust_stand", side_effect=ValueError("poor fit")),
            ):
                c.fit_thrust_stand()
            self.assertIn("poor fit", c.status.text())
            self.assertEqual(c.case(), before)
            path = Path(folder) / "cell.csv"
            path.write_bytes(b"1234")
            with (
                patch("aerostudio.cell_profile.MAX_FILE_BYTES", 3),
                patch.object(QFileDialog, "getOpenFileNames", return_value=([str(path)], "")),
            ):
                c.fit_cell()
            self.assertIn("larger", c.status.text())
            self.assertEqual(c.case(), before)
            with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
                c.export_csv()
            target = Path(folder) / "missing" / "endurance.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                c.export_csv()
            self.assertIn("Export failed", c.status.text())
            self.assertFalse(target.exists())
        c.result = None
        c.export_csv()

    def test_stand_and_cell_files_are_read_up_to_their_own_size(self):
        # One read(limit + 1) reserved 20 MB for any thrust-stand file and 8 MB for each discharge recording (R8-02).
        c = self.panel().endurance
        with TemporaryDirectory() as folder:
            path = Path(folder) / "small.csv"
            path.write_bytes(b"1234")
            for call, dialog, chosen in (
                (c.fit_thrust_stand, "getOpenFileName", (str(path), "")),
                (c.fit_cell, "getOpenFileNames", ([str(path)], "")),
            ):
                with (
                    self.subTest(call=call.__name__),
                    patch.object(QFileDialog, dialog, return_value=chosen),
                ):
                    tracemalloc.start()
                    try:
                        call()
                        peak = tracemalloc.get_traced_memory()[1]
                    finally:
                        tracemalloc.stop()
                    self.assertIn("unchanged", c.status.text())
                    self.assertLess(peak, 2_000_000)

    def test_flight_power_rejects_restored_settings_and_optional_duration(self):
        p = self.panel()
        c = p.flight_power
        settings = flight_power.Settings()
        c.export_csv()
        with self.assertRaisesRegex(ValueError, "outside the desktop inputs"):
            c.restore_comparison(None, replace(settings, window_s=100000), None, settings)
        with self.assertRaisesRegex(ValueError, "not available"):
            c.restore_comparison(None, settings, "unknown", settings)
        with self.assertRaisesRegex(ValueError, "comparison settings cannot be restored"):
            c.restore_comparison(None, settings, None, replace(settings, window_s=21))
        pack = line_pack()
        measured = flight_battery.measure(pack, 4, 3)
        check = flight_battery.check_duration(pack, measured, 4, 3, 2.0)
        self.assertIsNone(check.chain_s)
        self.assertIn("no time at the power", duration_text(check))
        log = Path(__file__).resolve().parents[1] / "examples" / "measured" / "flight-power.csv"
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(log), "")):
            c.open_button.click()
        self.assertIsNotNone(c.result)
        with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
            c.export_csv()
