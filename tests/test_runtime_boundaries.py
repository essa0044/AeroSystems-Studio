"""Exercise project, polar and desktop boundary paths with concrete examples."""

from dataclasses import replace
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from aerostudio import __main__ as desktop
from aerostudio import flight, flight_replay, model, science, stability_import
from tests.test_battery_transient import outage
from tests import test_stability_import as sources
from tests.test_aircraft_polar import (
    SEA_LEVEL,
    fixed_speeds,
    read,
    simple_rows,
    xflr5,
    vspaero,
    grid,
)


class ProjectEdges(unittest.TestCase):
    def test_validate_rejects_malformed_objects_before_using_them(self):
        with self.assertRaisesRegex(ValueError, "Unknown component"):
            model.make_component("unregistered")
        original = model.default_project()
        for value, reason in (
            (None, "aircraft project"),
            (replace(original, components=[None] * 501), "500"),
            (replace(original, components=[None]), "installation"),
            (replace(original, scenario=None), "scenario"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                model.validate(value)

    def test_oversized_saved_data_does_not_replace_a_project(self):
        project = model.default_project()
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "project.json"
            model.save_project(project, path)
            saved = path.read_bytes()
            with patch.object(model, "project_data", return_value={"data": "a" * 2_000_000}):
                with self.assertRaisesRegex(ValueError, "2 MB"):
                    model.save_project(project, path)
            self.assertEqual(path.read_bytes(), saved)
        part = project.components[0]
        part.load_priority += 1
        self.assertIsNone(model.legacy_project_data(project))

    def test_polar_requires_supported_speed_and_enough_rising_rows(self):
        rows = simple_rows(15)
        with self.assertRaisesRegex(ValueError, "airspeed"):
            read(xflr5([(*row[:4], 0) for row in rows], speed=15))
        with self.assertRaisesRegex(ValueError, "[Tt]hree|3"):
            read(xflr5([rows[0], rows[2], (rows[3][0], *rows[1][1:])], speed=15))
        with self.assertRaisesRegex(ValueError, "CL or CLtot"):
            read(vspaero(grid(0.5)).replace(b" CDo ", b" XXX "))
        self.assertNotIn(" and ", fixed_speeds(15, 16)._bands(SEA_LEVEL))

    def test_reference_warnings_are_visible_in_engineering_view(self):
        project = model.default_project()
        project.imported_neutral_point = stability_import.record(
            sources.read(sources.AVL), "ft", 0.0, "3.40"
        )
        body = science._stability(project, model.mass_properties(project), "Engineering")
        self.assertIn("Import warnings", body)
        self.assertIn("Reference chord", body)

    def test_profiled_battery_limits_and_charge_at_the_next_sample(self):
        project = outage("cspower_cs12_15", 16.56, 0, 45)
        run = model.simulate(project)
        self.assertIn("unmet", science._reserve(50, 5, 10))
        specs = [model.effective_spec(p) for p in project.components]
        self.assertIn("unserved", science._profile_reserve(specs, 1e6, 0))
        body = science._power(
            project,
            model.analyze(project),
            run.samples,
            run.battery_flows_w,
            0,
            "systems",
            "Equations",
        )
        self.assertIn("combined charge", body)
        self.assertIn("rated-capacity-weighted", body)


class RuntimeEdges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_desktop_notifies_caller_after_showing_the_window(self):
        with (
            patch("PySide6.QtWidgets.QApplication") as qt,
            patch("aerostudio.window.Studio") as studio,
            patch("aerostudio.theme.apply_theme"),
            patch("aerostudio.wheel_guard.install_wheel_guard") as wheel_guard,
            patch("aerostudio.crashes.install_crash_handler"),
            patch("aerostudio.crashes.install_log_handler"),
            patch.object(sys, "argv", ["studio"]),
        ):
            app = qt.return_value
            app.primaryScreen.return_value.availableGeometry.return_value.width.return_value = 1200
            app.primaryScreen.return_value.availableGeometry.return_value.height.return_value = 800
            app.exec.return_value = 0

            def ready(application, window):
                self.assertIs(application, app)
                self.assertIs(window, studio.return_value)
                window.show.assert_called_once()
                application.exec.assert_not_called()

            self.assertEqual(desktop.main(on_ready=ready), 0)
            wheel_guard.assert_called_once_with(app)

    def test_inspector_rejects_unknown_mode_and_escapes_battery_warnings(self):
        project = outage("cspower_cs12_15", 16.56, 0, 45)
        with self.assertRaisesRegex(ValueError, "inspector mode"):
            science.ModelInspector(project, mode="unknown")
        run = replace(model.simulate(project), battery_warnings=("limit < 5 W",))
        inspector = science.ModelInspector(project, run=run)
        self.addCleanup(inspector.close)
        self.assertIn("limit < 5 W", inspector.browser.toPlainText())

    def test_playback_restarts_at_zero_and_stops_at_the_end(self):
        replay = flight_replay.FlightReplay()
        self.addCleanup(replay.close)
        replay._seek(300)
        self.assertFalse(replay.timer.isActive())
        replay.set_result(flight.run_flight(flight.FlightCase(duration_s=15)))
        sampled = []
        replay.sampled.connect(sampled.append)
        replay.slider.setValue(250)
        self.assertEqual(sampled, [])
        replay.slider.setValue(replay.slider.maximum())
        replay.toggle()
        self.assertEqual(replay.slider.value(), 0)
        self.assertTrue(replay.timer.isActive())
        replay.origin_ms = replay.slider.maximum()
        replay._tick()
        self.assertFalse(replay.timer.isActive())
        self.assertEqual(replay.slider.value(), replay.slider.maximum())
