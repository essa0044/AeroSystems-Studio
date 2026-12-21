"""One electric design and its project equipment across workspaces."""

import csv
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
from aerostudio import electric_aircraft as electric, endurance, model, mission_energy
from aerostudio.window import Studio
from tests.test_page import offered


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

    def test_the_load_names_the_enabled_equipment_and_the_mass_it_adds(self):
        p, part = sample()
        part.label = "Survey camera"
        radio = next(c for c in p.components if c.kind == "radio")
        radio.label, radio.mass_kg, radio.power_w, radio.enabled = "Radio", 0.5, 6, False
        p.electric_aircraft = electric.record(endurance.EnduranceCase(), [part.id, radio.id])
        sources = electric.resolve(p).sources()
        text, columns = sources["auxiliary_source"], sources["provenance"]
        for token in ("Rated power", "enabled equipment", "whole mission", "Survey camera 4 W"):
            self.assertIn(token, text)
        self.assertNotIn("Radio", text)  # disconnected: its mass is carried, its power is not drawn
        self.assertIn("design mass includes 0.65 kg", text)
        self.assertIn(p.name, columns["design_source"])
        self.assertIn("Aerodynamics", columns["design_source"])
        self.assertEqual(columns["design_mass_without_equipment_kg"], 3.5)
        self.assertEqual(columns["equipment_mass_kg"], 0.65)
        self.assertEqual(
            columns["equipment"],
            "Survey camera: 0.15 kg, 4 W | Radio: 0.5 kg, 6 W, disconnected, so not drawn",
        )
        part.enabled = False
        text = electric.resolve(p).sources()["auxiliary_source"]
        self.assertIn("disconnected", text)
        self.assertIn("design mass includes 0.65 kg", text)
        p.electric_aircraft = electric.record(endurance.EnduranceCase(), [])
        sources = electric.resolve(p).sources()
        self.assertIn("No project equipment is selected", sources["auxiliary_source"])
        self.assertEqual(sources["provenance"]["equipment"], "None selected")
        self.assertEqual(sources["provenance"]["equipment_mass_kg"], 0)

    def test_a_snapshot_says_what_the_scenario_does_not_record(self):
        p, part = sample()
        p.electric_aircraft = electric.record(endurance.EnduranceCase(), [part.id])
        data = electric.snapshot(electric.resolve(p))
        self.assertEqual(set(data), {"case", "auxiliary_w", "origin", "sha256"})  # the file format
        sources = electric.read_snapshot(json.loads(json.dumps(data))).sources()
        self.assertIn("survey scenario", sources["auxiliary_source"])
        self.assertIn("does not record", sources["auxiliary_source"])
        columns = sources["provenance"]
        self.assertIn("Aerodynamics", columns["design_source"])
        self.assertIn("Not recorded", columns["equipment"])
        self.assertIn("may include", columns["equipment"])
        for name in ("design_mass_without_equipment_kg", "equipment_mass_kg"):
            self.assertEqual(columns[name], "")  # unknown, so never a zero
        # A design taken by hand with a load that the user entered keeps today's text and columns.
        self.assertEqual(
            electric.Aircraft(endurance.EnduranceCase(), 4, "Aerodynamics").sources(), {}
        )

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
        self.assertFalse(offered(m.export_button))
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

    def energy_row(self):
        mission = self.w.survey.mission
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(self.path), "")):
            mission.export_button.click()
        rows = list(csv.DictReader(io.StringIO(self.path.read_text(encoding="utf-8"))))
        self.assertEqual(len(rows), len(mission.energy.legs))
        return rows[0]

    def test_the_energy_names_the_equipment_whose_load_and_mass_it_includes(self):
        self.part.label = "Camera <b>1</b>"  # shown as it is written, never as rich text
        m = self.link()
        self.assertIn("Camera <b>1</b> 4 W", m.summary.text())
        self.assertIn("design mass includes 0.15 kg", m.summary.text())
        self.assertEqual(m.summary.textFormat(), Qt.TextFormat.PlainText)
        row = self.energy_row()
        self.assertIn("Camera <b>1</b> 4 W", row["auxiliary_load_source"])
        self.assertNotIn("Entered by the user", row["auxiliary_load_source"])
        self.assertIn(self.p.name, row["design_source"])
        self.assertEqual(row["equipment"], "Camera <b>1</b>: 0.15 kg, 4 W")
        self.assertEqual(
            [row[f"{name}_kg"] for name in ("design_mass_without_equipment", "equipment_mass")],
            ["3.5", "0.15"],
        )
        self.assertEqual(row["design_mass_kg"], "3.65")

    def test_the_fixed_load_says_who_sets_it_and_the_normal_tip_returns(self):
        box = self.w.survey.mission.auxiliary
        self.assertFalse(offered(box))  # the assumed cruise power includes it
        m = self.link()
        self.assertTrue(offered(box))
        self.assertFalse(box.isEnabled() or offered(m.take_design_button))
        for text in (box.toolTip(), box.accessibleDescription()):
            for token in ("Project → Shared electric aircraft…", "rated power", "Configuration"):
                self.assertIn(token, text)
        m.source_choice.setCurrentText(mission_energy.CHAIN_SOURCE)
        self.assertTrue(box.isEnabled())
        self.assertEqual((box.toolTip(), box.accessibleDescription()), (m.AUXILIARY_TIP, ""))

    def test_a_reopened_scenario_says_what_is_known_until_the_user_changes_it(self):
        m = self.link()
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(self.path), "")):
            self.w.survey.save_scenario()
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.path), "")):
            self.w.survey.open_scenario()
        m.fly()
        row = self.energy_row()
        self.assertIn("does not record", row["auxiliary_load_source"])
        self.assertIn("does not record", m.summary.text())
        self.assertIn("Not recorded", row["equipment"])
        self.assertEqual(row["equipment_mass_kg"], "")
        self.assertNotIn(self.part.label, " ".join(row.values()))
        # An edited load is the user's own. The design still comes from the file.
        m.auxiliary.setValue(9)
        m.fly()
        row = self.energy_row()
        self.assertEqual(
            row["auxiliary_load_source"], "Entered by the user, constant over the mission"
        )
        self.assertIn("Not recorded", row["equipment"])
        # With a design taken by hand too, nothing of the file is left.
        m.take_design()
        m.fly()
        self.assertNotIn("design_source", self.energy_row())

    def test_a_scenario_without_a_usable_electric_design_is_refused_by_name(self):
        self.link()
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(self.path), "")):
            self.w.survey.save_scenario()
        saved = self.path.read_text(encoding="utf-8")

        def without(name):
            return lambda data: data["electric_snapshot"].pop(name)

        for change, reason in (
            (lambda data: data.pop("electric_snapshot"), "is missing"),
            (lambda data: data.update(electric_snapshot=None), "is missing"),
            (lambda data: data.update(electric_snapshot=[]), "incomplete or has unknown fields"),
            (without("origin"), "incomplete or has unknown fields"),
            (without("sha256"), "incomplete or has unknown fields"),
            (
                lambda data: data["electric_snapshot"].update(extra=1),
                "incomplete or has unknown fields",
            ),
            (lambda data: data["electric_snapshot"].update(auxiliary_w=40), "checksum"),
        ):
            data = json.loads(saved)
            change(data)
            self.path.write_text(json.dumps(data), encoding="utf-8")
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.path), "")):
                self.w.survey.open_scenario()
            message = self.w.survey.file_status.text()
            with self.subTest(message):
                self.assertTrue(message.startswith("Could not open scenario. "))
                self.assertIn(
                    "electric design of this survey scenario (electric_snapshot)", message
                )
                self.assertIn(reason, message)
                self.assertNotIn("experiment", message)

    def test_a_disabled_dialog_button_says_what_enables_it(self):
        from aerostudio.electric_aircraft_panel import SharedAircraftDialog

        self.part.mass_kg = 99  # with the design's own mass this is above the 100 kg limit
        dialog = SharedAircraftDialog(self.w)
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog.remove_button.isEnabled())
        for token in ("no link", "Use design"):
            self.assertIn(token, dialog.remove_button.toolTip())
        self.assertTrue(dialog.apply_button.isEnabled())
        self.assertEqual(dialog.apply_button.toolTip(), "")
        dialog.devices[self.part.id].setChecked(True)
        self.assertIn("100 kg", dialog.preview.text())
        self.assertFalse(dialog.apply_button.isEnabled())
        for token in ("text above", "design", "equipment"):
            self.assertIn(token, dialog.apply_button.toolTip())
        dialog.devices[self.part.id].setChecked(False)
        self.assertTrue(dialog.apply_button.isEnabled())
        self.assertEqual(dialog.apply_button.toolTip(), "")
        dialog.apply_button.click()
        again = SharedAircraftDialog(self.w)
        self.addCleanup(again.deleteLater)
        self.assertTrue(again.remove_button.isEnabled())
        self.assertEqual(again.remove_button.toolTip(), "")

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
