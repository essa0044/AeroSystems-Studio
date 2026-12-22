"""Constrained sweep controls, evidence, and migration from the original .aero format."""

import csv
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog
from aerostudio import aero_controls, aero_experiment as ex, design_sweep, drive_limits
from aerostudio.aero_lab_panel import AeroLabPanel
from tests.test_endurance import stand_fit


class DesignOptimisationPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "design.aero"
        self.panel = self.new_panel()
        self.panel.endurance.propeller_choice.setCurrentIndex(0)
        self.card = self.panel.design_sweep
        self.card.value_fields[0].setText("0.4, 0.6")
        self.card.value_fields[1].setText("3, 4")

    def new_panel(self):
        panel = AeroLabPanel()
        panel.resize(900, 720)
        panel.show()
        self.app.processEvents()
        self.addCleanup(self.close_panel, panel)
        return panel

    def close_panel(self, panel):
        panel.close()
        panel.deleteLater()
        self.app.processEvents()

    def save(self):
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(self.path), "")):
            self.assertTrue(self.panel.experiment.save(), self.panel.experiment.message.text())
        self.assertFalse(self.panel.experiment.dirty())
        return ex.load(self.path)

    def select(self, objective):
        self.card.objective.setCurrentIndex(self.card.objective.findData(objective))

    def test_selects_another_speed_for_a_range_requirement(self):
        card = self.card
        card.value_fields[0].setText("0.4")
        card.value_fields[1].setText("3")
        self.select("endurance")
        card.run.click()
        self.assertEqual(card.result.best.airspeed_m_s, 11.5)
        card.limit_fields["min_range_km"].setValue(76.4)
        self.assertIsNone(card.result)
        self.assertTrue(card.export.isHidden())
        card.run.click()
        self.assertEqual(card.result.best.airspeed_m_s, 12)
        self.assertIn("76.4", card.detail.text())
        card.airspeed.setCurrentIndex(card.airspeed.findData("chain"))
        self.panel.endurance.chain_speed.setValue(11.5)
        card.run.click()
        self.assertIsNone(card.result.best)
        self.assertIn("No feasible design", card.status.text())

    def test_all_objectives_and_explicit_winner_in_every_view(self):
        card = self.card
        self.panel.steps.show_step("Optimise")
        self.assertTrue(card.run.isVisible())
        self.assertFalse(card.grid_view.isVisible())  # an empty grid says nothing
        card.limit_fields["max_mass_kg"].setValue(3.8)
        for key in ("range", "endurance", "power", "mass"):
            self.select(key)
            self.assertIsNone(card.result)
            card.run.click()
            r = card.result
            self.assertTrue(card.table.isVisible())
            self.assertEqual(r.objective, key)
            self.assertEqual(r.speed_policy, "endurance" if key == "mass" else key)
            self.assertIs(r.design(card.table.currentRow(), card.table.currentColumn()), r.best)
            if key == "endurance":
                self.assertEqual(r.best.values, (0.6, 3))
            if key == "mass":
                self.assertEqual(r.best.values, (0.4, 3))
            for i in range(card.show_box.count()):
                card.show_box.setCurrentIndex(i)
                self.assertIn(
                    {
                        "mass": "lightest",
                        "power": "lowest",
                        "range": "farthest",
                        "endurance": "longest",
                    }[key],
                    card.table.currentItem().text(),
                )
                self.assertIn("×", card.table.item(1, 1).text())
                self.assertIn("kg", card.table.item(1, 1).toolTip())
        self.assertFalse(card.problem.text())
        card.table.setCurrentCell(1, 1)
        self.assertIn("kg, above the maximum of 3.8 kg.", card.problem.text())
        self.assertFalse(card.readings.isHidden())  # it flies, but misses a limit
        self.assertIn("kg", card.detail.text())
        self.assertIsNotNone(card.result)

    def test_drive_limits_and_no_feasible_grid_survive_replay(self):
        card = self.card
        self.select("power")
        self.panel.endurance.set_drive_limits(drive_limits.DriveLimits(5.15, 3.8, 28, 21, 0, 20))
        self.assertIn("0 A", card.drive_note.text())
        for name, value in zip(
            ("max_mass_kg", "min_range_km", "max_bay_c", "max_pack_a"), (3.857, 30.01, 33.3, 6.45)
        ):
            card.limit_fields[name].setValue(value)
        card.run.click()
        self.assertIsNone(card.result.best)
        self.assertIn("No feasible design", card.status.text())
        self.assertIn("Motor current", card.detail.text())
        card.show_box.setCurrentIndex(8)
        data = self.save()
        self.assertIsNone(data["results"]["optimisation"]["best_values"])
        self.assertTrue(all(not d["feasible"] for d in data["results"]["optimisation"]["designs"]))
        fresh = self.new_panel()
        fresh.experiment.restore(self.path)
        self.assertFalse(fresh.experiment.dirty())
        self.assertEqual(aero_controls.capture(fresh), aero_controls.capture(self.panel))
        self.assertEqual(fresh.design_sweep.status.text(), card.status.text())
        self.assertEqual(
            design_sweep.design_csv(fresh.design_sweep.result), design_sweep.design_csv(card.result)
        )
        rows = list(csv.DictReader(io.StringIO(design_sweep.design_csv(card.result))))
        self.assertEqual(float(rows[0]["max_motor_a"]), 0)
        self.assertEqual(rows[0]["status"], "infeasible")
        self.panel.endurance.drive_inputs["max_motor_a"].setValue(10)
        self.assertTrue(self.panel.experiment.dirty())
        self.assertTrue(card.export.isHidden())

    def test_draft_and_zero_and_off_are_distinct(self):
        self.save()
        self.card.limit_fields["max_pack_a"].setValue(0)
        self.assertTrue(self.panel.experiment.dirty())
        self.card.value_fields[0].setText("0.4, ")
        self.save()
        fresh = self.new_panel()
        fresh.experiment.restore(self.path)
        card = fresh.design_sweep
        self.assertIsNone(card.result)
        self.assertEqual(card.limits(), design_sweep.Limits(max_pack_a=0))
        self.assertEqual(card.value_fields[0].text(), "0.4, ")

    def test_rejects_malformed_controls_and_changed_outcomes(self):
        self.select("range")
        self.card.run.click()
        data = self.save()
        self.assertIsNotNone(data["results"]["optimisation"]["best_values"])
        for path, replacement in (
            ("controls.drive_limits.motor_k_per_w", 0),
            ("controls.drive_limits.max_motor_a", 0.0001),
            ("controls.design_sweep.objective", "smaller"),
            ("controls.design_sweep.airspeed", "endurance"),
            ("controls.design_sweep.limits.max_pack_a", True),
            ("controls.design_sweep.limits.max_bay_c", -100.1),
            ("controls.design_sweep.limits.max_mass_kg", 0.0001),
            ("controls.design_sweep.limits.min_range_km", 9999999),
            ("results.optimisation.best_values", None),
            ("results.optimisation.operating_point.motor_c", 9999),
        ):
            with self.subTest(path=path):
                changed = json.loads(json.dumps(data))
                fields = path.split(".")
                d = changed
                for field in fields[:-1]:
                    d = d[field]
                d[fields[-1]] = replacement
                ex.save(self.path, changed)
                with self.assertRaises(ValueError):
                    self.new_panel().experiment.restore(self.path)
        del data["results"]["optimisation"]
        ex.save(self.path, data)
        with self.assertRaisesRegex(ValueError, "reproduce"):
            self.new_panel().experiment.restore(self.path)

    def test_thrust_stand_does_not_invent_a_temperature(self):
        self.panel.endurance.apply_fit(stand_fit())
        self.panel.endurance.drive_inputs["max_controller_c"].setValue(125)
        self.card.run.click()
        self.assertIsNone(self.card.result.best)
        self.assertIn("unavailable", self.card.detail.text())
        self.card.show_box.setCurrentIndex(8)
        self.assertIn("unknown", self.card.table.item(0, 0).text())

    def test_pre_limits_file_replays_and_keeps_frozen_prediction(self):
        card = self.card
        card.airspeed.setCurrentIndex(card.airspeed.findData("range"))
        card.run.click()
        self.panel.experiment.freeze_button.click()
        saved = self.save()
        # The previous schema had neither checks nor limit settings. Its original scores still matter.
        saved["controls"].pop("drive_limits")
        for key in ("limits", "objective"):
            saved["controls"]["design_sweep"].pop(key)
        saved["results"].pop("optimisation")
        with patch.object(ex, "FORMAT", ex.V1):
            ex.save(self.path, saved)
        fresh = self.new_panel()
        fresh.experiment.restore(self.path)
        self.assertIn("limits off", fresh.experiment.message.text())
        self.assertEqual(fresh.design_sweep.result.best.values, card.result.best.values)
        self.assertEqual(fresh.design_sweep.limits(), design_sweep.Limits())
        self.assertEqual(fresh.endurance.drive_limits(), drive_limits.DriveLimits())
        self.assertEqual(
            ex.validation_data(fresh.experiment.record)["prediction_sha256"],
            saved["validation"]["prediction_sha256"],
        )
        saved["results"]["designs"][0]["endurance_min"] += 1
        with patch.object(ex, "FORMAT", ex.V1):
            ex.save(self.path, saved)
        with self.assertRaisesRegex(ValueError, "reproduce"):
            self.new_panel().experiment.restore(self.path)
