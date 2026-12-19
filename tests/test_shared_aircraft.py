"""One electric design and its project equipment across workspaces."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
from aerostudio import electric_aircraft as electric, endurance, model, mission_energy
from aerostudio.window import Studio


def sample():
    p = model.default_project()
    part = next(part for part in p.components if part.kind == "sensor")
    part.mass_kg, part.power_w = 0.15, 4
    return p, part


class ElectricDesign(unittest.TestCase):
    def test_project_keeps_old_schema_until_explicit_capture(self):
        p, part = sample()
        old = model.project_data(p)
        self.assertEqual(old["schema_version"], 2)
        key = model.project_fingerprint(p)
        design = endurance.EnduranceCase()
        p.electric_aircraft = electric.record(design, [part.id])
        self.assertEqual(model.project_data(p)["schema_version"], 5)
        self.assertNotEqual(model.project_fingerprint(p), key)
        self.assertIsNone(model.legacy_project_data(p))
        new = model.project_from_data(json.loads(json.dumps(model.project_data(p))))
        linked = electric.resolve(new)
        self.assertEqual(linked.auxiliary_w, 4)
        self.assertEqual(linked.design.wing.mass_kg, 3.65)
        self.assertEqual(linked.design.parallel_cells, design.parallel_cells)
        self.assertEqual(linked.design.propeller, design.propeller)
        self.assertEqual(model.project_data(model.project_from_data(old)), old)
        p.electric_aircraft = None
        self.assertEqual(model.project_fingerprint(p), key)

    def test_link_does_not_add_generation_or_storage_and_tracks_disabled_mass(self):
        p, part = sample()
        other = next(c for c in p.components if c.kind == "battery")
        case = endurance.EnduranceCase()
        p.electric_aircraft = electric.record(case, [other.id])
        with self.assertRaisesRegex(ValueError, "storage|battery"):
            electric.resolve(p)
        p.electric_aircraft = electric.record(case, [part.id])
        part.enabled = False
        value = electric.resolve(p)
        self.assertEqual((value.auxiliary_w, value.design.wing.mass_kg), (0, 3.65))
        p.components.remove(part)
        model.validate(p)  # deleting a device must leave an editable project
        with self.assertRaisesRegex(ValueError, "removed|missing"):
            electric.resolve(p)

    def test_project_schema_and_digest_guard(self):
        p, part = sample()
        p.electric_aircraft = electric.record(endurance.EnduranceCase(), [part.id])
        for version in (1, 2, 3, 4):
            with self.assertRaises(ValueError):
                model.project_from_data({**model.project_data(p), "schema_version": version})
        for bad in (
            [],
            {},
            {"extra": 1},
            {**p.electric_aircraft, "equipment_ids": []},
            {**p.electric_aircraft, "sha256": "changed"},
        ):
            with self.assertRaises(ValueError):
                model.project_from_data({**model.project_data(p), "electric_aircraft": bad})
        with self.assertRaises(ValueError):
            electric.record(endurance.EnduranceCase(), [part.id, part.id])


class DesktopLinks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "study.json"
        self.w = Studio()
        self.addCleanup(self.close_studio)
        self.p, self.part = sample()
        self.w.bind(self.p)
        self.w.show()
        self.app.processEvents()

    def close_studio(self):
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
            self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def link(self):
        self.p.electric_aircraft = electric.record(self.w.aero.endurance.case(), [self.part.id])
        self.w.changed()
        m = self.w.survey.mission
        m.inputs["airspeed_mps"].setValue(15)
        m.source_choice.setCurrentText(electric.SOURCE)
        self.assertFalse(m.auxiliary.isEnabled())
        m.fly()
        self.assertIsNotNone(m.energy, m.summary.text())
        return m

    def test_live_project_edits_reprice_flight_without_changing_aircraft_sources(self):
        original = self.w.aero.endurance.case()
        m = self.link()
        before = m.energy
        self.assertEqual(before.auxiliary_power_w, 4)
        self.part.power_w = 7
        self.w.changed()
        self.assertAlmostEqual(m.energy.level_power_w, before.level_power_w + 3)
        self.assertLess(m.energy.reserve_wh, before.reserve_wh)
        self.part.mass_kg = 0.25
        self.w.changed()
        self.assertGreater(m.energy.level_power_w, before.level_power_w + 3)
        self.assertEqual(self.w.aero.endurance.case(), original)
        self.p.components.remove(self.part)
        self.w.changed()
        self.assertIsNone(m.energy)
        self.assertFalse(m.export_button.isEnabled())
        self.assertIn("removed", m.design_text.text())
        m.source_choice.setCurrentText(mission_energy.CHAIN_SOURCE)
        self.assertEqual(m.design, original)

    def test_report_action_requires_explicit_consent_to_embed_data(self):
        target = self.path.with_suffix(".html")
        self.assertFalse(self.w.report_action.isVisible())
        self.w.show_workspace("aerodynamics")
        self.assertTrue(self.w.report_action.isVisible())
        self.w.aero.experiment.freeze_button.click()
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            for answer in (QMessageBox.Cancel, QMessageBox.No, QMessageBox.Yes):
                with patch.object(QMessageBox, "question", return_value=answer):
                    self.w.report_action.trigger()
                if answer == QMessageBox.Cancel:
                    self.assertFalse(target.exists())
                else:
                    html = target.read_text(encoding="utf-8")
                    self.assertEqual(
                        'download="experiment.aero"' in html, answer == QMessageBox.Yes
                    )
                self.assertTrue(self.w.aero.experiment.dirty())
        self.assertIsNone(self.w.path)

    def test_shared_link_preserves_manual_assumption_and_snapshot_precision(self):
        m = self.w.survey.mission
        m.auxiliary.setValue(7)
        m = self.link()
        self.assertEqual(m.auxiliary.value(), 4)
        self.part.power_w = 3.123456
        self.w.changed()
        self.assertEqual(m.aircraft().auxiliary_w, 3.123456)
        frozen = m.aircraft()
        m.source_choice.setCurrentText(mission_energy.CHAIN_SOURCE)
        self.assertEqual(m.auxiliary.value(), 7)
        m.set_inputs(m.mission_case(), aircraft=frozen)
        self.assertEqual(m.aircraft().auxiliary_w, 3.123456)
        m.auxiliary.setValue(10)
        self.assertEqual(m.aircraft().auxiliary_w, 10)

    def test_survey_reopens_an_independent_snapshot_with_load_and_digest(self):
        m = self.link()
        expected = m.energy.level_power_w
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(self.path), "")):
            self.w.survey.save_scenario()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["schema_version"], 4)
        self.part.power_w = 12
        self.w.changed()
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.path), "")):
            self.w.survey.open_scenario()
        self.assertEqual(m.source_choice.currentText(), mission_energy.CHAIN_SOURCE)
        self.assertEqual(m.auxiliary.value(), 4)
        m.fly()
        self.assertAlmostEqual(m.energy.level_power_w, expected)
        data["electric_snapshot"]["auxiliary_w"] = 40
        self.path.write_text(json.dumps(data), encoding="utf-8")
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.path), "")):
            self.w.survey.open_scenario()
        self.assertIn("Could not open", self.w.survey.file_status.text())
        self.assertEqual(m.auxiliary.value(), 4)
        self.assertAlmostEqual(m.energy.level_power_w, expected)

    def test_openvsp_reference_is_separate_from_edits_and_replayed_offline(self):
        from aerostudio import vsp_geometry as vsp, vsp_geometry_panel, aero_report, aero_api
        from tests.test_vsp_geometry import document, wing

        self.w.show_workspace("aerodynamics")
        self.assertTrue(self.w.geometry_action.isVisible())
        panel = self.w.aero
        (reference,) = vsp.read_wings(document(wing("Imported", 0.6, 3, 0.22)), "wing.vsp3", "m")
        vsp_geometry_panel.apply_reference(panel, reference)
        self.assertTrue(panel.experiment.dirty())
        panel.inputs["area_m2"].setValue(0.61)
        path = self.path.with_suffix(".aero")
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
            self.assertTrue(panel.experiment.save())
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
            panel.experiment.open_button.click()
        self.assertIsNot(panel, self.w.aero)
        self.assertEqual(self.w.aero.vsp_geometry, reference)
        self.assertEqual(self.w.aero.case().area_m2, 0.61)
        self.assertIn("wing.vsp3", aero_report.render(self.w.aero))
        self.assertIn(
            "chain", aero_api.invoke("endurance", json.loads(path.read_bytes()))["verified"]
        )
        self.w.aero.vsp_clear.click()
        self.assertTrue(self.w.aero.experiment.dirty())

    def test_best_feasible_design_is_captured_independently_of_current_inputs(self):
        from aerostudio.electric_aircraft_panel import SharedAircraftDialog

        card = self.w.aero.design_sweep
        card.value_fields[0].setText("0.4")
        card.value_fields[1].setText("3, 5")
        card.limit_fields["max_mass_kg"].setValue(4)
        card.run.click()
        winner = card.result.best
        dlg = SharedAircraftDialog(self.w)
        self.addCleanup(dlg.deleteLater)
        dlg.design_choice.setCurrentIndex(1)
        dlg.apply_button.click()
        self.assertEqual(electric.resolve(self.p).design, winner.case)
        self.w.aero.endurance.inputs["parallel_cells"].setValue(8)
        self.assertEqual(electric.resolve(self.p).design, winner.case)

    def test_dialog_can_select_equipment_capture_and_disconnect(self):
        from aerostudio.electric_aircraft_panel import SharedAircraftDialog

        dlg = SharedAircraftDialog(self.w)
        self.addCleanup(dlg.deleteLater)
        self.assertNotIn(next(c.id for c in self.p.components if c.kind == "battery"), dlg.devices)
        dlg.devices[self.part.id].setChecked(True)
        self.assertIn("3.65", dlg.preview.text())
        dlg.apply_button.click()
        self.assertTrue(self.w.dirty)
        self.assertEqual(electric.resolve(self.p).auxiliary_w, 4)
        model.save_project(self.p, self.path)
        saved = model.load_project(self.path)
        self.assertEqual(electric.resolve(saved).design, electric.resolve(self.p).design)
        dlg = SharedAircraftDialog(self.w)
        self.addCleanup(dlg.deleteLater)
        dlg.remove_button.click()
        self.assertIsNone(self.p.electric_aircraft)
        self.assertEqual(model.project_data(self.p)["schema_version"], 2)
