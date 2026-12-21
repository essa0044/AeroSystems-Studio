"""Saved Aerodynamics controls and the geometry import's desktop protections."""

import copy
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QFileDialog

from aerostudio import (
    aero_controls as controls,
    endurance,
    polar_import,
    vsp_geometry_panel as vsp_ui,
)
from aerostudio.aero_lab_panel import AeroLabPanel
from aerostudio.aero_codec import encode
from tests.test_aircraft_polar import fixed_lift
from tests.test_cell_profile import sample_profile
from tests.test_endurance import stand_fit
from tests.test_polar_import import XFOIL_SAMPLE
from tests.test_vsp_geometry import document, report, wing


class SavedAeroControlsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def panel(self):
        p = AeroLabPanel()
        self.addCleanup(p.deleteLater)
        self.addCleanup(p.close)
        return p

    def test_round_trip_fit_and_bundled_propeller_and_cell_and_aircraft_polar(self):
        p = self.panel()
        card = p.endurance
        card.propeller_choice.setCurrentIndex(0)
        before = card.case()
        card.apply_fit(stand_fit())
        card.use_battery(sample_profile())
        card.apply_aircraft_polar(fixed_lift())
        saved = controls.capture(p)
        other = self.panel()
        controls.restore(other, saved)
        self.assertEqual(controls.capture(other), saved)
        self.assertEqual(encode(other.endurance.case()), encode(card.case()))
        other.endurance.clear_motor_fit()
        for name in controls.FIT_FIELDS:
            self.assertEqual(other.endurance.inputs[name].value(), getattr(before, name))
        other.endurance.remove_aircraft_polar()
        self.assertEqual(
            other.endurance.inputs["parasite_drag_area_m2"].value(), before.parasite_drag_area_m2
        )
        card.propeller_choice.setCurrentIndex(0)
        saved = controls.capture(p)
        restored = self.panel()
        controls.restore(restored, saved)
        self.assertEqual(controls.capture(restored), saved)
        self.assertIsNone(restored.endurance.case().propeller)
        card.propeller_choice.setCurrentIndex(
            next(
                i
                for i, option in enumerate(card.propellers)
                if isinstance(option, endurance.ApcPropeller)
            )
        )
        saved = controls.capture(p)
        restored = self.panel()
        controls.restore(restored, saved)
        self.assertEqual(controls.capture(restored), saved)
        self.assertIsInstance(restored.endurance.case().propeller, endurance.ApcPropeller)
        self.assertFalse(restored.endurance.inputs["propeller_diameter_m"].isEnabled())

    def test_validate_saved_chain_rejects_controls_that_would_be_rounded_or_inconsistent(self):
        p = self.panel()
        card = p.endurance
        card.propeller_choice.setCurrentIndex(0)
        case = card.case()
        data = controls.capture(p)
        for key, value, message in [
            ("chain_speed_m_s", 100000, "cannot be displayed"),
            ("wing_parasite_m2", 0.1, "earlier parasite drag"),
            ("unlocked_diameter_m", 0.3, "locks the diameter"),
            ("assumed_motor", {}, "earlier motor"),
        ]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, message):
                controls._check_chain(card, dict(data, **{key: value}), case)
        fit = stand_fit()
        with self.assertRaisesRegex(ValueError, "scaled propeller disagrees"):
            controls._check_chain(card, data, replace(case, propeller=fit.propeller()))
        card.propeller_choice.setCurrentIndex(
            next(
                i
                for i, prop in enumerate(card.propellers)
                if isinstance(prop, endurance.ApcPropeller)
            )
        )
        case = card.case()
        data = controls.capture(p)
        with self.assertRaisesRegex(ValueError, "diameter disagrees"):
            controls._check_chain(card, data, replace(case, propeller_diameter_m=0.25))
        with self.assertRaisesRegex(ValueError, "bundled measurements"):
            controls._check_chain(
                card,
                data,
                replace(
                    case,
                    propeller=replace(
                        case.propeller, low=replace(case.propeller.low, name="Changed")
                    ),
                ),
            )
        card.apply_fit(fit)
        case = card.case()
        data = controls.capture(p)
        with self.assertRaisesRegex(ValueError, "motor controls disagree"):
            controls._check_chain(
                card, data, replace(case, motor_kv_rpm_per_v=case.motor_kv_rpm_per_v + 1)
            )

    def test_restore_refuses_disagreeing_studies_and_unsupported_display(self):
        p = self.panel()
        original = controls.capture(p)
        for change, message in [
            (lambda data: data["case"]["wing"].update(area_m2=0.5), "disagree on the wing"),
            (lambda data: data.update(channel="unknown"), "invalid display"),
            (lambda data: data["design_sweep"].update(view=100), "invalid input or choice"),
            (
                lambda data: data["design_sweep"]["limits"].update(
                    max_bay_c=p.design_sweep.limit_fields["max_bay_c"].minimum()
                ),
                "Invalid value",
            ),
            (
                lambda data: data["design_sweep"]["values"].__setitem__(0, "x" * 30000),
                "cannot be displayed",
            ),
        ]:
            saved = copy.deepcopy(original)
            change(saved)
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                controls.restore(p, saved)
            self.assertEqual(controls.capture(p), original)
        old = copy.deepcopy(original)
        old.pop("drive_limits")
        old["design_sweep"].pop("objective")
        old["design_sweep"].pop("limits")
        controls.restore(p, old, legacy=True)
        self.assertEqual(controls.capture(p), original)

    def test_section_overlay_and_use_are_mutually_exclusive(self):
        p = self.panel()
        imported = polar_import.read_polar(XFOIL_SAMPLE.read_bytes(), XFOIL_SAMPLE.name)
        p.apply_computed_polar(imported)
        data = controls.capture(p)
        self.assertEqual(data["overlay"], encode(imported))
        other = self.panel()
        controls.restore(other, data)
        self.assertEqual(controls.capture(other), data)
        p.section.setCurrentIndex(1)
        data = controls.capture(p)
        self.assertIsNone(data["overlay"])
        data["overlay"] = encode(imported)
        with self.assertRaisesRegex(ValueError, "both an overlay and in use"):
            controls.restore(other, data)

    def test_import_geometry_mass_picker_errors_and_active_polar(self):
        p = self.panel()
        before = p.case()
        dialog = vsp_ui.ImportDialog(p, b"invalid XML", "bad.vsp3")
        self.addCleanup(dialog.deleteLater)
        dialog.length.setCurrentText("m")
        self.assertFalse(dialog.apply.isEnabled())
        self.assertIsNone(dialog.reference)
        self.assertIn("XML", dialog.preview.text())
        dialog = vsp_ui.ImportDialog(p, document(wing()), "wing.vsp3")
        self.addCleanup(dialog.deleteLater)
        dialog.length.setCurrentText("m")
        p.endurance.apply_aircraft_polar(fixed_lift())
        dialog._update()
        self.assertIn("active aircraft polar", dialog.preview.text())
        with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
            dialog._choose_mass()
        self.assertIsNone(dialog.report)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "mass.txt"
            with (
                patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")),
                patch.object(vsp_ui.QMessageBox, "warning") as warning,
            ):
                dialog._choose_mass()
            self.assertEqual(warning.call_args.args[1], "Cannot read mass report")
            path.write_bytes(report())
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                dialog._choose_mass()
            dialog.mass_unit.setCurrentText("kg")
            self.assertIsNotNone(dialog.reference.mass)
            self.assertTrue(dialog.apply.isEnabled())
            dialog.remove.click()
            self.assertIsNone(dialog.reference.mass)
            with (
                patch.object(
                    QFileDialog,
                    "getOpenFileName",
                    return_value=(str(path.with_suffix(".vsp3")), ""),
                ),
                patch.object(vsp_ui.QMessageBox, "warning") as warning,
            ):
                vsp_ui.import_geometry(p)
            self.assertEqual(warning.call_args.args[1], "Cannot import OpenVSP geometry")
        self.assertEqual(p.case(), before)
