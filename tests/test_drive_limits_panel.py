"""Drive assumptions and continuous limits on the endurance card."""

import csv
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from aerostudio import drive_limits, page
from aerostudio.aero_lab_panel import AeroLabPanel
from aerostudio.endurance_panel import optional_limit, optional_value
from tests.test_endurance import stand_fit
from tests.test_page import squeezed, themed


class LimitFieldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_off_does_not_consume_zero_or_the_lowest_temperature(self):
        for unit, lowest, decimals in ((" A", 0, 1), (" °C", -100, 1), (" kg", 0, 3)):
            spin = optional_limit("Limit", unit, 500, minimum=lowest, decimals=decimals)
            self.addCleanup(spin.deleteLater)
            self.assertEqual(spin.accessibleName(), "Limit")
            self.assertEqual(spin.text(), "Off")
            self.assertIsNone(optional_value(spin))
            self.assertEqual(spin.minimum(), lowest - 10**-decimals)
            spin.setValue(lowest)
            self.assertEqual(optional_value(spin), lowest)
            self.assertTrue(spin.text().endswith(unit))
            spin.setValue(20)
            spin.selectAll()
            QTest.keyClick(spin, Qt.Key_Delete)
            self.assertIsNone(optional_value(spin))


class DriveCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = AeroLabPanel()
        self.panel.resize(900, 720)
        self.panel.steps.show_step("Endurance")
        self.panel.show()
        self.app.processEvents()
        self.card = self.panel.endurance

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def test_assumptions_follow_the_chain_and_clear_on_refusal(self):
        card = self.card
        self.assertEqual(card.drive_limits(), drive_limits.DriveLimits())
        self.assertFalse(set(card.drive_inputs) & set(card.inputs))
        for field in card.drive_inputs.values():
            self.assertTrue(field.accessibleName())
        for speed in (15.0, 17.0):
            card.chain_speed.setValue(speed)
            check = drive_limits.evaluate(card.case(), card.chain, card.drive_limits())
            text = card.drive_summary.text()
            for value in (check.motor_c, check.controller_c):
                self.assertIn(f"{value:.1f} °C", text)
            for value in (check.motor_a, check.controller_a):
                self.assertIn(f"{value:.2f} A", text)
            for value in (check.motor_loss_w, check.controller_loss_w):
                self.assertIn(f"{value:.2f} W", text)
            self.assertEqual(card.drive_note.text(), check.note)
            self.assertFalse(card.drive_warning.isVisible())
        card.drive_inputs["max_motor_a"].setValue(0)
        self.assertTrue(card.drive_warning.isVisible())
        card.chain_speed.setValue(60)
        self.assertIsNone(card.chain)
        self.assertNotIn("°C", card.drive_summary.text())
        self.assertFalse(card.drive_warning.isVisible())
        self.assertFalse(card.drive_note.text())

    def test_active_limits_warn_without_rejecting_the_speed_or_widening_the_page(self):
        self.enterContext(themed(self.app))
        card = self.card
        case, chain = card.case(), card.chain
        self.panel.resize(690, 560)  # what the smallest window leaves for a page
        changes = QSignalSpy(card.changed)
        limits = drive_limits.DriveLimits(5.45, 6.21, 0, -1.2, 0.1, 0.2)
        card.set_drive_limits(limits)
        self.assertEqual(changes.count(), 1)
        self.assertEqual(card.drive_limits(), limits)
        self.assertEqual(card.case(), case)
        self.assertIs(card.chain, chain)
        self.assertTrue(card.export.isEnabled())
        self.assertGreater(card.table.rowCount(), 0)
        check = drive_limits.evaluate(case, chain, limits)
        self.assertEqual(len(check.violations), 4)
        self.assertTrue(card.drive_warning.isVisible())
        for reason in check.violations:
            self.assertIn(reason, card.drive_warning.text())
        for value in ("0.0 °C", "-1.2 °C", "0.1 A", "0.2 A"):
            self.assertIn(value, card.drive_summary.text())
        for _ in range(5):  # a new width reaches the page through one layout after another
            self.app.processEvents()
        self.assertEqual(squeezed(card), [])
        area = page.scrolling_page(card)
        self.assertEqual(area.horizontalScrollBar().maximum(), 0)
        self.assertLessEqual(card.width(), area.viewport().width())
        card.set_drive_limits(drive_limits.DriveLimits())
        self.assertFalse(card.drive_warning.isVisible())
        self.assertIsNone(card.drive_limits().max_controller_a)

    def test_edits_invalidate_an_existing_design_sweep(self):
        sweep = self.panel.design_sweep
        sweep.value_fields[0].setText("0.4")
        sweep.value_fields[1].setText("3")
        for field in self.card.drive_inputs.values():
            sweep.run_sweep()
            self.assertIsNotNone(sweep.result)
            self.assertTrue(sweep.export.isEnabled())
            field.stepUp()
            self.assertIsNone(sweep.result)
            self.assertFalse(sweep.export.isEnabled())

    def test_fit_does_not_report_separate_losses_or_temperatures(self):
        card = self.card
        card.apply_fit(stand_fit())
        card.drive_inputs["max_motor_c"].setValue(85)
        card.drive_inputs["max_controller_a"].setValue(0)
        self.assertIsNotNone(card.chain)
        self.assertIn("thrust-stand", card.drive_note.text().lower())
        self.assertIn("unavailable", card.drive_note.text())
        self.assertNotIn(" W", card.drive_summary.text())
        self.assertNotIn("°C", card.drive_summary.text())
        self.assertIn(" A", card.drive_summary.text())
        self.assertTrue(card.drive_warning.isVisible())
        card.clear_fit.click()
        self.assertIn("°C", card.drive_summary.text())
        self.assertNotIn("unavailable", card.drive_note.text())

    def test_the_first_step_up_from_off_is_a_usual_limit(self):
        # From Off, a step of one led to a motor limit of -99 °C, which no design can meet.
        for name, usual in (("max_motor_c", 60), ("max_motor_a", 10)):
            with self.subTest(name=name):
                spin = self.card.drive_inputs[name]
                self.assertEqual(spin.text(), "Off")
                spin.stepDown()
                self.assertEqual(spin.text(), "Off")
                spin.stepUp()
                self.assertEqual(spin.value(), usual)
                spin.stepUp()
                self.assertEqual(spin.value(), usual + 1)

    def test_restoring_a_value_outside_the_controls_never_changes_other_inputs(self):
        before = self.card.drive_limits()
        for name, value in (
            ("controller_k_per_w", 1.235),
            ("max_motor_c", 500.1),
            ("max_controller_c", -100.1),
            ("max_motor_a", 1.05),
            ("max_controller_a", 1000.1),
        ):
            with self.subTest(field=name), self.assertRaises(ValueError):
                self.card.set_drive_limits(replace(before, motor_k_per_w=1.5, **{name: value}))
            self.assertEqual(self.card.drive_limits(), before)

    def test_csv_carries_the_edited_limits_and_warnings(self):
        self.card.drive_inputs["max_motor_a"].setValue(0.1)
        self.card.drive_inputs["controller_k_per_w"].setValue(2.75)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "drive.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                self.card.export.click()
            with target.open(encoding="utf-8", newline="") as handle:
                row = next(r for r in csv.DictReader(handle) if r["motor_temperature_c"])
        self.assertEqual(float(row["max_motor_a"]), 0.1)
        self.assertEqual(float(row["controller_k_per_w"]), 2.75)
        self.assertTrue(row["drive_violations"])
