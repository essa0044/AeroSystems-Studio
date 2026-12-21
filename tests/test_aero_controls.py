"""Reopen the Aerodynamics controls from JSON in a fresh panel, including the choices a fit replaced."""

import json
import os
import unittest
from dataclasses import replace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QLocale
from PySide6.QtWidgets import QApplication, QFileDialog

from aerostudio.aero_codec import encode
from aerostudio.aero_controls import capture, restore
from aerostudio.aero_lab_panel import AeroLabPanel
from tests.test_aircraft_polar import fixed_lift
from tests.test_cell_profile import sample_profile
from tests.test_endurance import EXAMPLE, XFOIL_SAMPLE, stand_fit
from tests.test_page import offered


class AeroControlsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.source = AeroLabPanel()
        self.target = AeroLabPanel()
        self.card = self.source.endurance

    def tearDown(self):
        for panel in (self.source, self.target):
            panel.close()
            panel.deleteLater()
        self.app.processEvents()

    def reopen(self):
        saved = capture(self.source)
        restore(self.target, json.loads(json.dumps(saved, allow_nan=False)))
        self.target.resize(900, 720)
        self.target.show()
        self.app.processEvents()
        self.assertEqual(capture(self.target), saved)
        return self.target

    def test_wing_and_chain_keep_their_own_speed_and_propeller_unlocks(self):
        self.source.inputs["mass_kg"].setValue(3.12)
        self.source.inputs["speed_m_s"].setValue(17.25)
        self.source.mode.setCurrentIndex(1)
        self.source.channel.setCurrentIndex(1)
        self.source.inspector.setChecked(True)
        self.card.inputs["motors"].setValue(2)
        self.card.propeller_choice.setCurrentIndex(0)
        self.card.inputs["propeller_diameter_m"].setValue(0.35)
        self.card.propeller_choice.setCurrentIndex(1)
        self.card.chain_speed.setValue(15.7)
        restored = self.reopen()
        self.assertEqual(restored.case(), self.source.case())
        self.assertFalse(restored.inputs["effective_alpha_deg"].isEnabled())
        self.assertEqual(restored.plot.field, "cd")
        self.assertTrue(restored.notes.isVisible())
        card = restored.endurance
        self.assertEqual(card.case(), self.card.case())
        self.assertEqual(card.status.text(), self.card.status.text())
        self.assertFalse(card.inputs["propeller_diameter_m"].isEnabled())
        card.propeller_choice.setCurrentIndex(0)
        self.assertEqual(card.case().propeller_diameter_m, 0.35)

    def import_section(self):
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(XFOIL_SAMPLE), "")):
            self.source.import_polar.click()

    def test_overlay_can_still_be_selected(self):
        self.import_section()
        restored = self.reopen()
        self.assertEqual(restored.plot.imported, self.source.plot.imported)
        self.assertIsNone(restored.endurance.case().section_polar)
        self.assertTrue(restored.section.isVisible())
        self.assertTrue(restored.clear_polar.isEnabled())
        self.assertEqual(restored.comparison.text(), self.source.comparison.text())
        restored.section.setCurrentIndex(1)
        self.assertIs(restored.endurance.case().section_polar, restored.plot.imported)

    def test_active_import_is_used_by_both_cards(self):
        self.import_section()
        self.source.section.setCurrentIndex(1)
        restored = self.reopen()
        self.assertEqual(restored.section_polar(), self.source.section_polar())
        self.assertIs(restored.endurance.case().section_polar, restored.plot.imported)
        restored.clear_polar.click()
        self.assertIsNone(restored.endurance.case().section_polar)

    def test_aircraft_table_and_fits_can_be_cleared_after_reopening(self):
        self.card.inputs["parasite_drag_area_m2"].setValue(0.0045)
        self.card.apply_aircraft_polar(fixed_lift())
        self.card.inputs["parasite_drag_area_m2"].setValue(0.001)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(EXAMPLE), "")):
            self.card.load_propeller.click()
        self.card.inputs["motor_kv_rpm_per_v"].setValue(695)
        self.card.apply_fit(stand_fit())
        profile = sample_profile()
        self.card.battery_choice.setCurrentIndex(self.card.add_cell(profile, profile.name))
        card = self.reopen().endurance
        self.assertEqual(card.battery_note.text(), self.card.battery_note.text())
        self.assertEqual(card.propeller_note.text(), self.card.propeller_note.text())
        self.assertTrue(offered(card.aircraft_note))
        self.assertTrue(card.own_files.is_open())  # a file in use is not left behind a closed row
        self.assertEqual(card.fit_note.text(), self.card.fit_note.text())
        self.assertFalse(card.inputs["motor_kv_rpm_per_v"].isEnabled())
        card.clear_fit.click()
        card.clear_aircraft_polar.click()
        self.assertIsNone(card.case().motor_fit)
        self.assertIsNone(card.case().aircraft_polar)
        self.assertEqual(card.case().motor_kv_rpm_per_v, 695)
        self.assertEqual(card.case().parasite_drag_area_m2, 0.0045)
        self.assertEqual(card.case().propeller, self.card.case().propeller)

    def test_stand_propeller_with_its_own_diameter(self):
        self.card.propeller_choice.setCurrentIndex(0)
        self.card.apply_fit(stand_fit())
        self.card.inputs["propeller_diameter_m"].setValue(0.31)
        card = self.reopen().endurance
        self.assertEqual(card.case().propeller, card.motor_fit.propeller())
        self.assertEqual(card.case().propeller_diameter_m, 0.31)
        card.clear_fit.click()
        self.assertIsNone(card.case().propeller)

    def test_return_to_generic_after_fit_keeps_both_choices_and_bundled_cell(self):
        self.card.apply_fit(stand_fit())
        self.card.propeller_choice.setCurrentIndex(0)
        self.card.battery_choice.setCurrentIndex(1)
        card = self.reopen().endurance
        self.assertIsNone(card.case().propeller)
        self.assertEqual(card.battery_choice.count(), self.card.battery_choice.count())
        card.propeller_choice.setCurrentIndex(card.propeller_choice.count() - 1)
        self.assertEqual(card.case().propeller, card.motor_fit.propeller())

    def test_matching_source_identifiers_cannot_hide_conflicting_values(self):
        self.card.battery_choice.setCurrentIndex(1)
        case = self.card.case()
        prop, cell = case.propeller, case.cell_profile
        other_table = replace(
            prop.low, power_coefficient=tuple(2 * v for v in prop.low.power_coefficient)
        )
        other_cell = replace(cell, resistance_ohm=cell.resistance_ohm * 2)
        for field, conflict in (
            ("propeller", replace(case, propeller=replace(prop, low=other_table))),
            ("cell", replace(case, cell_profile=other_cell)),
        ):
            with self.subTest(source=field), self.assertRaises(ValueError):
                restore(self.target, {**capture(self.source), "case": encode(conflict)})

    def test_fit_and_overlay_cannot_disagree_with_saved_case(self):
        self.import_section()
        self.card.propeller_choice.setCurrentIndex(0)
        self.card.apply_fit(stand_fit())
        case = self.card.case()
        for conflict in (
            replace(case, controller_efficiency=0.8),
            replace(case, propeller=replace(case.propeller, static_point="another fit")),
            replace(case, section_polar=self.source.plot.imported),
        ):
            with self.assertRaises(ValueError):
                restore(self.target, {**capture(self.source), "case": encode(conflict)})

    def test_recomputes_grid_only_when_the_saved_sweep_had_results(self):
        sweep = self.source.design_sweep
        sweep.choices[0].setCurrentIndex(sweep.choices[0].findData("parallel_cells"))
        sweep.value_fields[0].setText("5, 6")
        sweep.value_fields[1].setText("0.4, 0.5")
        sweep.cell_mass.setValue(0.0525)
        sweep.wing_mass.setValue(0.8)
        sweep.airspeed.setCurrentIndex(sweep.airspeed.findData("chain"))
        self.card.chain_speed.setValue(15.5)
        sweep.run.click()
        self.assertIsNotNone(sweep.result)
        sweep.show_box.setCurrentIndex(1)
        other = self.reopen().design_sweep
        self.assertTrue(other.export.isEnabled())
        self.assertEqual(other.status.text(), sweep.status.text())
        self.assertEqual(other.table.item(0, 1).text(), sweep.table.item(0, 1).text())
        other.endurance.chain_speed.setValue(16.0)
        self.assertIsNone(other.result)

    def test_a_saved_list_is_read_the_same_on_a_system_with_a_decimal_comma(self):
        sweep = self.source.design_sweep
        sweep.setLocale(QLocale(QLocale.Language.English))
        sweep.value_fields[0].setText("1,2")
        sweep.value_fields[1].setText("3")
        sweep.run.click()
        self.assertEqual(sweep.result.values, ((1, 2), (3,)))
        self.target.setLocale(QLocale(QLocale.Language.German))
        self.assertEqual(self.reopen().design_sweep.result.values, ((1, 2), (3,)))

    def test_unfinished_values_are_kept_without_running(self):
        self.source.design_sweep.value_fields[0].setText("0.45, ")
        sweep = self.reopen().design_sweep
        self.assertEqual(sweep.value_fields[0].text(), "0.45, ")
        self.assertIsNone(sweep.result)
        self.assertFalse(sweep.export.isEnabled())

    def test_bad_controls_refused_before_any_widget_changes(self):
        self.source.inputs["altitude_m"].setValue(300)
        before = capture(self.target)
        valid = capture(self.source)
        case = self.card.case()
        sweep = valid["design_sweep"]
        for changes in (
            {"chain_speed_m_s": 0.5},
            {"chain_speed_m_s": 1.01},
            {"chain_speed_m_s": True},
            {"chain_speed_m_s": float("nan")},
            {"inspector": "yes"},
            {"unexpected": True},
            {"channel": -1},
            {"unlocked_diameter_m": None},
            {"wing_parasite_m2": 1.0},
            {"assumed_motor": {}},
            {"wing": encode(replace(self.source.case(), altitude_m=100))},
            {"case": encode(replace(case, propeller_diameter_m=0.25))},
            {"design_sweep": {**sweep, "airspeed": "fast"}},
            {"design_sweep": {**sweep, "inputs": ["area_m2", "area_m2"]}},
            {"design_sweep": {**sweep, "values": ["1" * 201, "2"]}},
            {"design_sweep": {**sweep, "values": ["", "2"], "recalculate": True}},
        ):
            with self.subTest(field=next(iter(changes))), self.assertRaises(ValueError):
                restore(self.target, {**valid, **changes})
            self.assertEqual(capture(self.target), before)
