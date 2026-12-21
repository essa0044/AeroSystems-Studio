"""Constrained sweep options stay consistent in the model and on the desktop."""

import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QFileDialog

from aerostudio import design_sweep as grid, endurance
from aerostudio.aero_lab_panel import AeroLabPanel
from tests.test_endurance import stand_fit


class SweepLimitsTests(unittest.TestCase):
    def test_limit_format_distinguishes_close_numbers_and_validates_units(self):
        for kwargs, message in (
            ({"max_mass_kg": float("nan")}, "Maximum mass must be finite"),
            ({"max_pack_a": -1}, "Maximum pack current must be at least 0 A"),
        ):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, message):
                grid.Limits(**kwargs)
        chain = endurance.chain(endurance.EnduranceCase(), 15)
        check = grid.Limits(max_mass_kg=3.500001).violations(3.500002, chain, 5)
        self.assertEqual(check, ("Mass is 3.500002 kg, above the maximum of 3.500001 kg.",))

    def test_objective_rules_and_speed_limits(self):
        case = endurance.EnduranceCase()
        args = (case, "area_m2", (0.4,), "parallel_cells", (3, 4))
        for changes, error in (
            ({"limits": None}, "Supply the design Limits"),
            ({"objective": "unknown"}, "objective must be one of"),
        ):
            with self.assertRaisesRegex(ValueError, error):
                grid.sweep(*args, **changes)
        lowest = grid.sweep(*args, objective="mass")
        self.assertEqual(lowest.best, min(lowest.designs, key=lambda d: d.mass_kg))
        power = grid.sweep(*args, objective="power")
        self.assertEqual(power.best, min(power.designs, key=lambda d: d.chain.value("Pack power")))
        self.assertIn("Pack power is", grid.summary(power))
        # The range limit rejects the otherwise best endurance speed (11.5 m/s).
        constrained = grid.sweep(
            case,
            "area_m2",
            (0.4,),
            "parallel_cells",
            (3,),
            objective="endurance",
            limits=grid.Limits(min_range_km=76.4),
        )
        self.assertAlmostEqual(constrained.best.airspeed_m_s, 12)
        self.assertIn("Without the limits, 11.5 m/s", constrained.best.speed_note)
        self.assertIn("One design tested", grid.summary(constrained))
        refused = grid.sweep(case, "area_m2", (0.1,), "parallel_cells", (3,), objective="endurance")
        self.assertIn("The chain refused the only design", grid.summary(refused))
        fixed = grid.sweep(*args, airspeed="chain", speed_m_s=15, objective="endurance")
        self.assertIn("Only 15.0 m/s was tested.", grid.detail(fixed, fixed.best))


class SweepCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = AeroLabPanel()
        self.panel.resize(850, 600)
        self.panel.show()
        self.app.processEvents()
        self.card = self.panel.design_sweep
        self.addCleanup(self.close_panel)

    def close_panel(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def test_choose_objective_preserves_fixed_speed_and_updates_speed_choices(self):
        card = self.card
        card.airspeed.setCurrentIndex(card.airspeed.findData("chain"))
        card.objective.setCurrentIndex(card.objective.findData("power"))
        self.assertEqual(card.airspeed.currentData(), "chain")
        self.assertEqual(card.airspeed.itemText(0), "Its lowest pack power")
        card.airspeed.setCurrentIndex(0)
        card.objective.setCurrentIndex(card.objective.findData("range"))
        self.assertEqual(card.airspeed.currentData(), "range")
        self.assertEqual(card.airspeed.itemText(0), "Its best range")
        card.objective.setCurrentIndex(card.objective.findData("mass"))
        self.assertEqual(card.airspeed.count(), 3)
        self.assertEqual(card.airspeed.currentData(), "range")
        card.show_box.setCurrentIndex(1)
        with patch.object(QFileDialog, "getSaveFileName") as prompt:
            card.export_csv()
        prompt.assert_not_called()
        self.assertEqual(card.table.rowCount(), 0)
        self.panel.endurance.drive_inputs["max_motor_c"].setValue(80)
        self.assertIn("Motor ≤ 80 °C", card.drive_note.text())

    def test_fixed_speed_combined_fit_temperature_is_unknown_in_grid(self):
        chain = self.panel.endurance
        chain.apply_fit(stand_fit())
        chain.chain_speed.setValue(15)
        self.card.objective.setCurrentIndex(self.card.objective.findData("endurance"))
        self.card.airspeed.setCurrentIndex(self.card.airspeed.findData("chain"))
        self.card.value_fields[0].setText("0.4")
        self.card.value_fields[1].setText("3")
        self.card.run.click()
        self.assertIsNotNone(self.card.result.best)
        for label in ("Motor (°C)", "Controller (°C)"):
            self.card.show_box.setCurrentIndex(self.card.show_box.findText(label))
            self.assertIn("unknown", self.card.table.item(0, 0).text())
        self.assertIn("Only 15.0 m/s was tested", self.card.detail.text())

    def test_the_drive_limits_button_opens_their_step_and_row(self):
        self.panel.steps.show_step("Optimise")
        self.card.limits_row.set_open()
        limit = self.panel.endurance.drive_inputs["max_motor_c"]
        self.assertFalse(limit.isVisible())
        self.card.drive_button.click()
        for _ in range(3):  # the page scrolls once Qt has laid out what was opened
            self.app.processEvents()
        self.assertEqual(self.panel.steps.current(), "Endurance")
        self.assertIs(self.panel.focusWidget(), limit)
        self.assertFalse(limit.visibleRegion().isEmpty())
