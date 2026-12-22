"""Validate complete experiment entry points, including damaged saved files."""

from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QFileDialog, QProgressDialog

from aerostudio import aero_api, aero_codec, aero_experiment as ex, aero_experiment_panel
from aerostudio import aero_report, design_search, endurance, endurance_uncertainty as eu
from aerostudio import flight_power, flight_validation as fv, measured_flights as mf
from aerostudio.aero_lab_panel import AeroLabPanel
from tests.test_aero_api import experiment, signed
from tests.test_aero_codec import section, log
from tests.test_aero_report import Document
from tests.test_flight_power import flight
from tests.test_flight_validation import table, bundled


class ExperimentValidationTests(unittest.TestCase):
    def test_numeric_numpy_scalars_encode_to_the_same_record(self):
        case = endurance.EnduranceCase()
        numpy_case = replace(
            case,
            series_cells=np.int64(case.series_cells),
            motor_kv_rpm_per_v=np.float64(case.motor_kv_rpm_per_v),
        )
        self.assertEqual(aero_codec.encode(numpy_case), aero_codec.encode(case))
        self.assertIs(type(aero_codec.encode(numpy_case)["series_cells"]), int)

    def test_model_and_envelope_refuse_inconsistent_controls(self):
        case = endurance.EnduranceCase()
        apc = endurance.apc_reference_propeller()
        for changed, reason in (
            (replace(case, propeller=apc, propeller_diameter_m=0.3), "APC propeller differs"),
            (replace(case, propeller=endurance.GENERIC_PROPELLER), "scaled propeller disagrees"),
        ):
            body = experiment(run=False)
            body["data"]["controls"]["case"] = aero_codec.encode(changed)
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                aero_api.invoke("endurance", signed(body))
        body = experiment(run=False)
        body["data"]["controls"]["vsp_geometry"] = None
        self.assertEqual(aero_api.invoke("endurance", signed(body))["status"], "evaluated")
        body["data"]["controls"] = None
        with self.assertRaisesRegex(ValueError, "Expected experiment data as an object"):
            aero_api.invoke("endurance", signed(body))
        old = experiment(version=ex.V1, run=False)
        old["data"]["controls"]["design_sweep"]["view"] = 5
        with self.assertRaisesRegex(ValueError, "Invalid view in the earlier design sweep"):
            aero_api.invoke("endurance", signed(old))
        body = experiment()
        body["data"]["controls"]["design_sweep"]["values"][0] = "invalid"
        with self.assertRaisesRegex(ValueError, "invalid"):
            aero_api.invoke("design_sweep", signed(body))

    def test_boundaries_of_headless_operation_and_data_failure_have_errors(self):
        wrapped = signed(experiment(run=False))
        with self.assertRaisesRegex(ValueError, "Unknown Aerodynamics operation"):
            aero_api.invoke("unknown", wrapped)
        for failure, reason in (
            (OSError("file missing"), "could not read the required bundled measurements"),
            (OverflowError("bad number"), "Invalid structure or numeric value"),
        ):
            with (
                patch.object(endurance, "sweep", side_effect=failure),
                self.assertRaisesRegex(ValueError, reason),
            ):
                aero_api.invoke("endurance", wrapped)

    def test_read_source_rejects_replaced_or_missing_flight_data(self):
        bundled = ex.flight_source(mf.flight("atlantiksolar-dawn").log, "atlantiksolar-dawn")
        for damaged, reason in (
            (dict(bundled, aircraft="missing"), "Unknown aircraft"),
            (dict(bundled, log={}), "cannot replace its own data"),
            (dict(bundled, aircraft="", log=None), "missing its flight data"),
        ):
            with self.subTest(damaged=damaged), self.assertRaisesRegex(ValueError, reason):
                ex.read_source(damaged)
        self.assertEqual(ex.read_source(bundled)[1], "atlantiksolar-dawn")

    def test_headless_flight_sources_cannot_swap_slots_or_settings(self):
        source = ex.flight_source(mf.flight("atlantiksolar-dawn").log, "atlantiksolar-dawn")
        embedded = ex.flight_source(log())
        for slot, value, reason in (
            ("own", source, "Expected an embedded log"),
            ("selected", embedded, "Expected a bundled flight identifier"),
        ):
            body = experiment(run=False)
            body["data"]["flight"][slot] = value
            with self.subTest(slot=slot), self.assertRaisesRegex(ValueError, reason):
                aero_api.invoke("flight_power", signed(body))
        body = experiment(run=False)
        body["data"]["flight"]["own_settings"]["avionics_power_w"] = 5.0
        with self.assertRaisesRegex(ValueError, "settings for the same flight disagree"):
            aero_api.invoke("flight_power", signed(body))

    def test_too_many_flight_speed_groups_are_a_headless_refusal(self):
        body = experiment(run=False)
        speeds = np.repeat(np.arange(flight_power.MOST_POINTS + 1) * 3.0 + 12.0, 22)
        many = flight(seconds=len(speeds), airspeed=speeds)
        body["data"]["flight"]["own"] = ex.flight_source(many)
        actual = aero_api.invoke("flight_power", signed(body))
        self.assertEqual(actual["status"], "refused")
        self.assertIn("at most 40 airspeed groups", actual["refusal"])
        self.assertIsNone(actual["comparison"])

    def test_frozen_prediction_and_bundled_evidence_validate_source_identity(self):
        record = bundled("atlantiksolar-dawn")
        # A detached source hash cannot identify the bundled flight.
        changed = replace(
            record,
            first=replace(record.first, log=replace(record.first.log, source_sha256="0" * 64)),
        )
        with self.assertRaisesRegex(ValueError, "bundled flight source cannot be identified"):
            ex.validation_data(changed)
        data = ex.validation_data(record)
        data["prediction"]["aircraft"] = 1
        data["prediction_sha256"] = ex.prediction_id(data["prediction"])
        with self.assertRaisesRegex(ValueError, "Invalid prediction aircraft"):
            ex.restore_validation(data)


class ExperimentControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = AeroLabPanel()
        self.panel.resize(850, 600)
        self.panel.show()
        self.app.processEvents()
        self.bar = self.panel.experiment
        self.addCleanup(self.close_panel)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "check.aero"

    def close_panel(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def test_desktop_rejects_flight_slot_errors_before_changing_workspace(self):
        source = ex.flight_source(mf.flight("atlantiksolar-dawn").log, "atlantiksolar-dawn")
        embedded = ex.flight_source(log())
        for slot, value, reason in (
            ("own", source, "cannot replace the user's own flight"),
            ("selected", embedded, "No bundled flight was selected"),
        ):
            data = self.bar.data()
            data["flight"][slot] = value
            ex.save(self.path, data)
            fresh = AeroLabPanel()
            try:
                with self.assertRaisesRegex(ValueError, reason):
                    fresh.experiment.restore(self.path)
            finally:
                fresh.close()
                fresh.deleteLater()
        data = self.bar.data()
        measured = mf.flight("skywalker-x8")
        data["validation"] = ex.validation_data(
            fv.freeze(measured.case, measured.settings, measured.key)
        )
        ex.save(self.path, data)
        with self.assertRaisesRegex(ValueError, "no matching pair of flights"):
            self.bar.restore(self.path)

    def test_cancelled_band_replay_and_unrepresentable_restored_settings_are_rejected(self):
        chain = self.panel.endurance
        fresh = eu.run(
            chain.case(), chain.chain_speed.value(), draws=4, limits=chain.drive_limits()
        )
        saved = fresh.to_dict()
        controls = {"endurance_band": {k: saved[k] for k in ("version", "draws", "seed", "spread")}}
        with patch.object(QProgressDialog, "exec", return_value=0):
            with self.assertRaisesRegex(ValueError, "Opening was cancelled"):
                aero_experiment_panel._restore_band(self.panel, controls, saved, self.panel)
        # Qt opens a progress window that was never shown by itself after 4 s, in the middle of another test.
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertEqual(self.panel.findChildren(QProgressDialog), [])
        self.assertIsNone(chain.band_card.band_result())
        chain.band_card.draws.setMaximum(2)
        with self.assertRaisesRegex(ValueError, "saved band settings cannot be shown"):
            aero_experiment_panel._restore_band(self.panel, controls, saved, None)

    def test_desktop_preserves_pending_edits_and_cancelling_the_second_flight(self):
        spin = self.panel.inputs["mass_kg"]
        spin.setFocus()
        self.app.processEvents()
        spin.lineEdit().setText("4.1")
        self.assertEqual(self.bar.data()["controls"]["case"]["wing"]["mass_kg"], 4.1)
        record = fv.calibrate(
            fv.freeze(self.panel.endurance.case(), flight_power.Settings()), log()
        )
        self.bar._display(record)
        with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
            self.bar.test_second()
        self.assertIs(self.bar.record, record)
        self.assertIsNone(record.predicted)

    def test_unencodable_input_is_dirty_and_report_still_identifies_imported_sections(self):
        polar = section()
        self.panel.apply_computed_polar(polar)
        text = Document(aero_report.render(self.panel)).text
        self.assertIn(f"Overlay only · {polar.source_name}", text)
        self.panel.section.setCurrentIndex(1)
        text = Document(aero_report.render(self.panel)).text
        self.assertIn(f"Selected section · {polar.source_name}", text)
        self.assertIn(f"Computed section from {polar.source_name}", text)
        self.assertIn(polar.sha256, text)
        self.panel.apply_computed_polar(replace(polar, source_name="bad\u200b.txt"))
        self.assertTrue(self.bar.dirty())

    def test_report_for_failed_model_and_flight_includes_actual_diagnostics(self):
        card = self.panel.flight_power
        card.log = table("1,100,0,0,15\n")
        card.update_check()
        self.assertEqual(card.result.count, 0)
        doc = Document(aero_report.render(self.panel))
        self.assertEqual(doc.named("Original")[-1][:2], ["0 of 1", "—"])
        # Refuse the wing calculation and retain its message in the report.
        self.panel.inputs["area_m2"].setValue(0.1)
        self.assertIsNone(self.panel.result)
        self.assertIn(self.panel.condition.text(), Document(aero_report.render(self.panel)).text)
        # When source files fail to read, show which source was missing instead of hiding the report.
        with (
            patch("aerostudio.aero_lab.data_sha256", side_effect=OSError("tunnel file missing")),
            patch(
                "aerostudio.endurance.reference_cell_curve",
                side_effect=ValueError("cell file missing"),
            ),
        ):
            report = aero_report._Report(self.panel)
            report.case(self.panel.endurance.case())
        text = Document("".join(report.html)).text
        self.assertIn("tunnel file missing", text)
        self.assertIn("cell file missing", text)

    def test_desktop_defaults_a_missing_search_version_without_repeating_the_search(self):
        card = self.panel.design_search
        spec = replace(card.spec(), version=1, designs=3)
        result = design_search.run_search(self.panel.endurance.case(), spec)
        card.restore(spec, result.to_dict())
        data = self.bar.data()
        del data["controls"]["design_search"]["version"]
        ex.save(self.path, data)
        fresh = AeroLabPanel()
        try:
            with patch.object(
                design_search, "run_search", side_effect=AssertionError("repeated search")
            ):
                fresh.experiment.restore(self.path)
            self.assertEqual(fresh.design_search.method.currentData(), 1)
            self.assertEqual(fresh.design_search.result, result)
            self.assertFalse(fresh.experiment.dirty())
        finally:
            fresh.close()
            fresh.deleteLater()
