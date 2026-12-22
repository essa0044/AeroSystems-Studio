import copy
import csv
import json
import math
import os
import time
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QSlider

from aerostudio import __version__, mission_energy
from aerostudio.measured_import import import_file
from aerostudio.page import scrolling_page
from aerostudio.survey import COMPARISON_COLUMNS, STRATEGIES, model_parameters
from aerostudio.survey_mission import (
    INPUT_RANGES,
    LOG_COLUMNS,
    MissionCase,
    mission_settings,
    read_legs_csv,
)
from aerostudio.survey_panel import BAND_EDGE, BAND_FILL, CHART_BACKGROUND, MISSION_GAP, SurveyPanel
from aerostudio.theme import sized_font
from tests.test_mission_energy import desktop_design
from tests.test_page import offered, open_rows, squeezed, themed


SAMPLE = Path(__file__).parent.parent / "examples" / "measured" / "survey-mission-flown.gpx"


def _luminance(color):
    """WCAG 2.2 relative luminance of an opaque colour."""

    def channel(value):
        value /= 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    return (
        0.2126 * channel(color.red())
        + 0.7152 * channel(color.green())
        + 0.0722 * channel(color.blue())
    )


def _contrast(a, b):
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class SurveyPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = SurveyPanel()
        self.panel.resize(670, 470)
        self.panel.show()
        self.app.processEvents()

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def test_playback_seek_restart_and_hide(self):
        p = self.panel
        self.assertTrue(p.timer.isActive())
        p.play.click()
        self.assertFalse(p.timer.isActive())
        p.slider.setValue(720)
        p.track.setCurrentIndex(1)
        self.assertEqual(p.map.inspect, 1)
        self.assertEqual(p.map.playhead, 72)
        self.assertIn("72 s sample", p.telemetry.text())
        p.follow.click()
        self.assertTrue(p.map.is_following)
        self.assertFalse(p.map.grab().isNull())
        p.restart.click()
        self.assertEqual(p.playhead, 0)
        self.assertTrue(p.timer.isActive())
        p.hide()
        self.assertFalse(p.timer.isActive())

    def test_compare_independent_scenarios_and_reveal_equations(self):
        p = self.panel
        p.pin.click()
        original = p.result
        p.strategy.setCurrentText("Wind correction")
        self.assertIs(p.baseline, original)
        self.assertIs(p.map.baseline, original)
        self.assertAlmostEqual(p.result.max_cross_track_m, 0)
        self.assertIn("Change from baseline", p.change.text())
        self.assertTrue(p.change.isVisible())
        self.assertFalse(p.equations.isVisible())
        p.method.toggle.click()
        self.assertTrue(p.equations.isVisible())
        self.assertIn("vE = V sin", p.equations.text())
        p.layout_choice.setCurrentText("Solo")
        self.assertEqual(p.track.count(), 1)
        self.assertFalse(p.spacing.isEnabled())
        p.clear.click()
        self.assertIsNone(p.map.baseline)
        self.assertFalse(offered(p.change))
        self.assertFalse(offered(p.clear))  # there is nothing left to clear

    def test_scenario_round_trip_and_bad_baseline_preserves_current_run(self):
        p = self.panel
        p.airspeed.setValue(36.75)
        p.pin.click()
        p.wind.setCurrentText("Variable wind")
        p.strategy.setCurrentText("Wind correction")
        saved = p.result
        baseline = p.baseline
        with TemporaryDirectory() as directory:
            path = Path(directory) / "transects.json"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                p.scenario_menu.menu().actions()[1].trigger()
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["schema_version"], 3)
            self.assertEqual(data["studio_version"], __version__)
            self.assertEqual(data["model"], model_parameters())
            for name, result in (("case", saved), ("baseline", baseline)):
                self.assertEqual(
                    data["expected"][name],
                    {
                        "peak_cross_track_m": result.max_cross_track_m,
                        "rms_cross_track_m": result.rms_cross_track_m,
                    },
                )
            p.clear.click()
            p.duration.setValue(15)
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                p.scenario_menu.menu().actions()[0].trigger()
                self.assertEqual(p.file_status.text(), "Opened transects.json.")
                self.assertEqual(p.result, saved)
                self.assertEqual(p.baseline, baseline)
                self.assertFalse(p.timer.isActive())
                data["expected"]["case"]["peak_cross_track_m"] += 1
                data["expected"]["baseline"]["rms_cross_track_m"] += 1
                path.write_text(json.dumps(data), encoding="utf-8")
                p.scenario_menu.menu().actions()[0].trigger()
                self.assertIn("Current run peak cross-track error differs", p.file_status.text())
                self.assertIn("Baseline RMS cross-track error differs", p.file_status.text())
                for value in (saved.max_cross_track_m, baseline.rms_cross_track_m):
                    self.assertIn(
                        f"saved {value + 1:.9f} m, recomputed {value:.9f} m", p.file_status.text()
                    )
                self.assertEqual(p.result, saved)
                self.assertEqual(p.baseline, baseline)

                data["model"]["wind_law_version"] += 1
                path.write_text(json.dumps(data), encoding="utf-8")
                p.scenario_menu.menu().actions()[0].trigger()
                self.assertIn("Survey model settings differ", p.file_status.text())

                data["baseline"]["airspeed_mps"] = -80
                path.write_text(json.dumps(data), encoding="utf-8")
                p.scenario_menu.menu().actions()[0].trigger()
                self.assertIn("Could not open", p.file_status.text())
                self.assertEqual(p.result, saved)
                self.assertEqual(p.baseline, baseline)

    def _open(self, text_or_data):
        text = text_or_data if isinstance(text_or_data, (str, bytes)) else json.dumps(text_or_data)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "scenario.json"
            path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                self.panel.scenario_menu.menu().actions()[0].trigger()
        return self.panel.file_status.text()

    def _saved(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "saved.json"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                self.panel.scenario_menu.menu().actions()[1].trigger()
            return json.loads(path.read_text(encoding="utf-8"))

    def test_bad_scenario_files_are_refused_and_keep_the_current_run(self):
        p = self.panel
        good = self._saved()
        before = p.result
        oversize = json.dumps(good) + " " * 65536
        nan_airspeed = json.dumps(good).replace('"airspeed_mps": 35.0', '"airspeed_mps": NaN')
        self.assertIn("NaN", nan_airspeed)
        bool_duration = json.loads(json.dumps(good))
        bool_duration["case"]["duration_s"] = True
        for name, content, message in (
            ("schema version 6", {**good, "schema_version": 6}, "version 1, 2, 3, 4 or 5"),
            ("boolean schema version", {**good, "schema_version": True}, "version 1, 2, 3, 4 or 5"),
            ("more than 64 KiB", oversize, "64 KiB"),
            ("NaN airspeed", nan_airspeed, "Could not open"),
            ("boolean duration", bool_duration, "Could not open"),
            ("not JSON", b"{", "Could not open"),
            ("not an object", "[1]", "version 1, 2, 3, 4 or 5"),
        ):
            with self.subTest(name):
                text = self._open(content)
                self.assertIn("Could not open scenario", text)
                self.assertIn(message, text)
                self.assertEqual(p.result, before)

    def test_an_aircraft_project_names_the_project_menu(self):
        """An aircraft project is a .json file too; opened here it got the scenario error with no hint (SHELL-21)."""
        before = self.panel.result
        project = Path(__file__).resolve().parents[1] / "examples" / "survey-generator-outage.json"
        self.assertEqual(
            self._open(project.read_bytes()),
            "Could not open scenario. This file is an aircraft project, "
            "not a survey scenario. Open it with Project → Open project…",
        )
        self.assertEqual(self.panel.result, before)

    def test_non_finite_saved_errors_warn_instead_of_verifying(self):
        good = self._saved()
        text = json.dumps(good).replace(
            f'"peak_cross_track_m": {good["expected"]["case"]["peak_cross_track_m"]!r}',
            '"peak_cross_track_m": NaN',
            1,
        )
        self.assertIn("NaN", text)
        self.assertIn("Current run peak cross-track error could not be verified", self._open(text))

    def test_seeking_while_playing_keeps_playing_from_the_new_time(self):
        p = self.panel
        self.assertTrue(p.timer.isActive())
        p.slider.setValue(300)
        self.assertEqual(p.map.playhead, 30)
        self.assertTrue(p.timer.isActive())
        # Wait for the next tick, however late: a busy CI runner gave none within a fixed 120 ms.
        deadline = time.monotonic() + 10
        while p.playhead <= 30 and time.monotonic() < deadline:
            QTest.qWait(20)
        self.assertGreater(p.playhead, 30)
        self.assertLess(p.playhead, 45)

    def test_multi_aircraft_readout_labels_pooled_values_and_lists_each_aircraft(self):
        p = self.panel
        p.layout_choice.setCurrentText("Solo")
        self.assertNotIn("pooled", p.whole_run.text())
        self.assertNotIn("Aircraft 1", p.whole_run.text())
        self.assertEqual(p.error_caption.text(), "Error now")
        p.wind.setCurrentText("Sheared crosswind")
        p.spacing.setValue(180)
        p.layout_choice.setCurrentText("Line abreast")
        text = p.whole_run.text()
        self.assertEqual([m.text() for m in p.readings[1:3]], ["710.2 m", "362.0 m"])
        self.assertEqual(p.error_caption.text(), "Error now, Aircraft 1")
        self.assertIn("Peak absolute lane error 710.2 m  ·  RMS lane error 362.0 m  (pooled", text)
        self.assertIn("Aircraft 1  ·  peak 584.7 m  ·  RMS 308.5 m", text)
        self.assertIn("Aircraft 2  ·  peak 710.2 m  ·  RMS 408.5 m", text)

    def test_a_pinned_baseline_keeps_its_own_planned_lanes(self):
        p = self.panel
        p.layout_choice.setCurrentText("Line abreast")
        p.spacing.setValue(180)
        self.assertEqual([lane[3] for lane in p.map.lane_lines()], [False, False])
        p.pin.click()
        # Equal spacing: the baseline's lanes coincide with the current ones and are not drawn twice.
        self.assertEqual([lane[3] for lane in p.map.lane_lines()], [False, False])
        self.assertNotIn("Baseline lane", [row[2] for row in p.map.legend_rows(p.fontMetrics())])
        p.spacing.setValue(120)
        lanes = p.map.lane_lines()
        current = sorted(east for east, _a, _b, baseline in lanes if not baseline)
        pinned = sorted(east for east, _a, _b, baseline in lanes if baseline)
        self.assertEqual(current, [-60.0, 60.0])
        self.assertEqual(pinned, [-90.0, 90.0])
        for east, low, high, baseline in lanes:
            run = p.baseline if baseline else p.result
            track = next(t for t in run.tracks if t.lane_east_m == east)
            self.assertEqual(low, min(track.start_north_m, track.samples[-1].north_m))
            self.assertEqual(high, max(track.start_north_m, track.samples[-1].north_m))
        self.assertIn("Baseline lane", [row[2] for row in p.map.legend_rows(p.fontMetrics())])
        self.assertFalse(p.map.grab().isNull())
        # Comparing every method hides the baseline, and its lanes with it.
        p.compare.setChecked(True)
        self.assertFalse(any(lane[3] for lane in p.map.lane_lines()))
        p.compare.setChecked(False)
        p.clear.click()
        self.assertFalse(any(lane[3] for lane in p.map.lane_lines()))

    def test_scenario_round_trip_without_baseline(self):
        p = self.panel
        with TemporaryDirectory() as directory:
            path = Path(directory) / "solo.json"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                p.scenario_menu.menu().actions()[1].trigger()
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIsNone(data["baseline"])
            self.assertIsNone(data["expected"]["baseline"])
            p.pin.click()
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                p.scenario_menu.menu().actions()[0].trigger()
            self.assertIsNone(p.baseline)
            self.assertEqual(p.file_status.text(), "Opened solo.json.")

    def test_legacy_scenario_without_provenance(self):
        p = self.panel
        path = Path(__file__).parent.parent / "examples" / "survey-crosswind-comparison.json"
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
            p.scenario_menu.menu().actions()[0].trigger()
        self.assertEqual(p.result.case.strategy, "Wind correction")
        self.assertEqual(p.baseline.case.strategy, "Heading hold")
        self.assertEqual(
            p.file_status.text(),
            f"Opened {path.name}.\nThis scenario has no saved cross-track errors for verification.",
        )

    def test_shear_and_gradual_correction_report_local_conditions(self):
        p = self.panel
        p.wind.setCurrentText("Sheared crosswind")
        p.strategy.setCurrentText("Gradual wind correction")
        p.method.set_open(True)
        p.slider.setValue(170)
        first = p.telemetry.text()
        p.track.setCurrentIndex(1)
        self.assertIn("8 s time constant", p.equations.text())
        self.assertIn("Measured between aircraft", p.telemetry.text())
        left, right = p.result.tracks
        self.assertNotEqual(left.samples[17].wind_east_mps, right.samples[17].wind_east_mps)
        self.assertNotEqual(first, p.telemetry.text())
        self.assertFalse(p.map.grab().isNull())

    def test_timeline_click_moves_five_percent_of_the_flight(self):
        p = self.panel
        self.assertEqual(p.slider.pageStep(), p.slider.maximum() // 20)
        p.play.click()
        start = p.slider.value()
        p.slider.triggerAction(QSlider.SliderPageStepAdd)
        self.assertAlmostEqual(p.playhead, (start + p.slider.pageStep()) / 10)

    def test_each_method_has_one_name(self):
        # The selector, the equations, the comparison table, chart legends and CSV use the names that
        # scenario files store, so a student never has to match two names for one method.
        p = self.panel
        self.assertEqual(
            [p.strategy.itemText(i) for i in range(p.strategy.count())], list(STRATEGIES)
        )
        p.method.set_open(True)
        for strategy in STRATEGIES:
            p.strategy.setCurrentText(strategy)
            self.assertTrue(p.equations.text().count(strategy), strategy)
        p.compare.setChecked(True)
        self.assertEqual(
            {p.metrics.item(r, 0).text() for r in range(p.metrics.rowCount())}, set(STRATEGIES)
        )

    def test_chart_legend_stays_inside_the_chart(self):
        p = self.panel
        p.compare.setChecked(True)
        chart = p.error_chart
        font = QFont(chart.font())  # as painted
        font.setPointSizeF(max(7.5, font.pointSizeF() - 1))
        metrics = QFontMetrics(font, chart)
        names = 10 + sum(36 + metrics.horizontalAdvance(s) for s in STRATEGIES)
        _, key, _ = chart.legend_layout(metrics)
        self.assertTrue(key)  # two aircraft per method
        needed = names + metrics.horizontalAdvance(key) + 10
        for width, inline in (
            (needed + 40, True),
            (needed - 40, False),
            (max(needed - 160, names + 10), False),
        ):
            chart.resize(int(width), chart.height())
            title, key, at = chart.legend_layout(metrics)
            self.assertEqual(at.y() > 30, inline, width)
            self.assertLessEqual(at.x() + metrics.horizontalAdvance(key), chart.width() - 10, width)
            if not inline:  # the key ends the title row, and the title stops short of it
                self.assertLessEqual(10 + metrics.horizontalAdvance(title), at.x() - 16, width)

    def test_compare_mode_names_what_each_readout_shows(self):
        p = self.panel
        p.strategy.setCurrentText("Gradual wind correction")
        self.assertTrue(offered(p.pin))
        self.assertFalse(p.telemetry.text().startswith("Gradual"))
        p.compare.setChecked(True)
        self.assertFalse(offered(p.pin))  # the comparison takes the place of a baseline
        self.assertTrue(p.telemetry.text().startswith("Gradual wind correction  ·  Aircraft 1\n"))
        self.assertTrue(p.whole_run.text().startswith("Gradual wind correction  ·  Full run"))
        self.assertEqual(p.shown.text(), "Drift from the lane: Gradual wind correction")
        p.compare.setChecked(False)
        self.assertEqual(p.shown.text(), "Drift from the lane")

    def test_map_legend_explains_line_styles_and_wraps(self):
        p = self.panel
        p.compare.setChecked(True)
        key = ["Solid: aircraft 1", "Dashed: aircraft 2"]
        metrics = QFontMetrics(sized_font(p.map.font(), 8), p.map)  # as painted

        def size(color, caption):
            return (22 if color else 0) + metrics.horizontalAdvance(caption)

        placed = p.map.legend_rows(metrics)
        self.assertEqual([c for _, _, c, _, _ in placed][1:], [*STRATEGIES, *key])
        widest = max(size(color, caption) for _, _, caption, color, _ in placed)
        total = sum(size(color, caption) + 16 for _, _, caption, color, _ in placed) - 16
        narrow = max(p.map.minimumWidth(), 14 + widest + 60)
        for width in (narrow, 14 + total // 2 + 60, 14 + total + 60):
            p.map.resize(width, p.map.height())
            placed = p.map.legend_rows(metrics)
            for x, _, caption, color, _ in placed:  # each entry stays clear of the north arrow
                self.assertLessEqual(
                    x + size(color, caption), p.map.width() - 60, (p.map.width(), caption)
                )
            if width == narrow:
                self.assertGreater(placed[-1][1], 0)
        self.assertEqual({row for _, row, *_ in placed}, {0})  # a wide map keeps a single row
        p.compare.setChecked(False)
        self.assertFalse(set(key) & {c for _, _, c, _, _ in p.map.legend_rows(metrics)})

    def test_line_tracking_explains_its_steering_law(self):
        p = self.panel
        p.strategy.setCurrentText("Line tracking")
        self.assertEqual(p.result.case.strategy, "Line tracking")
        p.method.set_open(True)
        self.assertIn("Line tracking aims at its lane 150 m ahead", p.equations.text())
        self.assertNotIn("Gradual wind correction", p.equations.text())

    def pause(self):
        if self.panel.timer.isActive():
            self.panel.play.click()

    def test_the_replay_stops_in_the_other_step_and_a_prepared_case_returns_to_it(self):
        p = self.panel
        self.assertEqual(p.steps.current(), "Steering")
        self.assertTrue(p.timer.isActive())
        p.steps.show_step("Mission")
        self.assertFalse(p.timer.isActive())
        p.start_crosswind_experiment()
        self.assertEqual(p.steps.current(), "Steering")
        self.assertTrue(p.compare.isChecked() and p.compare_card.isVisible())
        self.assertTrue(p.timer.isActive())

    def test_comparison_controls_do_not_widen_the_page(self):
        # Studio's 900 px minimum window leaves the page about 675 px; the controls must still fit.
        content = scrolling_page(self.panel.strategy).widget()

        def narrowest():
            self.app.processEvents()
            return content.minimumSizeHint().width()

        with_checkbox = narrowest()
        self.panel.compare.hide()
        self.assertEqual(with_checkbox, narrowest())
        self.panel.compare.show()
        self.panel.compare.setChecked(True)
        self.assertLessEqual(narrowest(), with_checkbox)

    def test_compare_mode_flies_every_method_and_keeps_the_playhead(self):
        p = self.panel
        self.pause()
        p.slider.setValue(450)
        p.compare.setChecked(True)
        self.assertTrue(p.compare_card.isVisible())
        self.assertEqual(tuple(p.compared), STRATEGIES)
        self.assertIs(p.result, p.compared[p.strategy.currentText()])
        self.assertAlmostEqual(p.playhead, 45.0)
        self.assertEqual(len(p.error_chart.series), len(STRATEGIES) * len(p.result.tracks))
        self.assertEqual(p.map.comparison, p.compared)
        self.assertFalse(p.pin.isEnabled())
        self.assertFalse(p.error_chart.grab().isNull())
        p.wind.setCurrentText("Sheared crosswind")
        self.assertAlmostEqual(p.playhead, 45.0)
        p.compare.setChecked(False)
        self.assertFalse(p.compare_card.isVisible())
        self.assertIsNone(p.compared)
        self.assertEqual(p.map.comparison, {})
        self.assertTrue(p.pin.isEnabled())

    def test_metrics_table_follows_the_tolerance(self):
        p = self.panel
        p.compare.setChecked(True)
        table = p.metrics

        def rows():
            return {
                table.item(r, 0).text(): [table.item(r, c).text() for c in range(1, 6)]
                for r in range(table.rowCount())
            }

        self.assertEqual(
            rows()["Heading hold"], ["540.0", "312.6", "+540.0", "88.3", "Not settled"]
        )
        self.assertEqual(rows()["Wind correction"], ["0.0", "0.0", "+0.0", "0.0", "0.0"])
        self.assertEqual(rows()["Gradual wind correction"][3:], ["88.1", "Not settled"])
        p.tolerance.setValue(50)
        self.assertEqual(rows()["Gradual wind correction"][3:], ["0.0", "0.0"])
        self.assertEqual(p.error_chart.tolerance, 50)

    def test_a_method_has_a_row_for_each_aircraft_only_where_they_differ(self):
        p = self.panel
        p.compare.setChecked(True)
        table = p.metrics

        def names():
            return [table.item(r, 0).text() for r in range(table.rowCount())]

        self.assertEqual(names(), list(STRATEGIES))
        self.assertIn("Both aircraft have the same errors.", p.compare_note.text())
        p.wind.setCurrentText("Sheared crosswind")  # it changes across the lanes
        self.assertEqual(names()[:2], ["Heading hold, aircraft 1", "Heading hold, aircraft 2"])
        peaks = p.compared["Heading hold"].track_max_cross_track_m
        self.assertEqual([table.item(r, 1).text() for r in (0, 1)], [f"{x:.1f}" for x in peaks])
        self.assertNotEqual(*peaks)
        self.assertNotIn("Both aircraft", p.compare_note.text())
        p.layout_choice.setCurrentText("Solo")
        self.assertEqual(names(), list(STRATEGIES))
        self.assertNotIn("Both aircraft", p.compare_note.text())

    def test_settling_waits_for_a_full_variable_wind_cycle(self):
        p = self.panel
        p.wind.setCurrentText("Variable wind")
        p.compare.setChecked(True)
        p.tolerance.setValue(20)
        table = p.metrics

        def line_tracking():
            return next(
                table.item(r, 5)
                for r in range(table.rowCount())
                if table.item(r, 0).text() == "Line tracking"
            )

        cell = line_tracking()
        self.assertEqual(cell.text(), "Unconfirmed")
        self.assertIn("for 180 s", cell.toolTip())
        self.assertIn("A run of 194 s or longer", cell.toolTip())
        self.assertIn("180 s in variable wind", table.horizontalHeaderItem(5).toolTip())
        p.duration.setValue(300)
        self.assertEqual(line_tracking().text(), "13.9")
        p.tolerance.setValue(10)
        self.assertEqual(line_tracking().text(), "Not settled")

    def test_readouts_never_show_negative_zero(self):
        p = self.panel
        p.method.set_open(True)  # the equations as well as the telemetry
        negative_zero = r"-0(\.0+)?(?![\d.])"
        for strategy in STRATEGIES:
            for wind in ("Calm", "Steady crosswind"):
                p.strategy.setCurrentText(strategy)
                p.wind.setCurrentText(wind)
                for t in (0, 45, 60, 90):
                    p._seek(t)
                    for text in (p.telemetry.text(), p.equations.text(), p.readings[0].text()):
                        self.assertNotRegex(text, negative_zero, (strategy, wind, t))
                        self.assertNotIn("360.0°", text)

    def test_clicking_the_error_chart_moves_the_playhead(self):
        p = self.panel
        p.compare.setChecked(True)
        self.pause()
        chart = p.error_chart
        r = chart.plot_rect()
        QTest.mouseClick(
            chart,
            Qt.MouseButton.LeftButton,
            pos=QPoint(round(r.left() + 0.25 * r.width()), round(r.center().y())),
        )
        self.assertAlmostEqual(p.playhead, 0.25 * 90, delta=0.3)
        self.assertEqual(chart.playhead, p.playhead)
        self.assertEqual(p.slider.value(), round(p.playhead * 10))

    def test_a_drifting_method_leaves_the_scale(self):
        p = self.panel
        p.compare.setChecked(True)
        chart = p.error_chart
        self.assertEqual([s for s, _ in chart.off_scale], ["Heading hold"])
        self.assertTrue(47.8 < chart.limit < 100)
        # The note sits in a strip above the data, so it hides none of the curves.
        self.pause()
        self.app.processEvents()
        plot = chart.plot_rect()
        with_note = chart.grab().toImage()
        # Render the same geometry without the note to isolate the antialiased glyphs.
        with (
            patch.object(chart, "off_scale", []),
            patch.object(chart, "plot_rect", return_value=plot),
        ):
            without_note = chart.grab().toImage()
        ratio = with_note.devicePixelRatio()

        def strip(top, bottom):
            top, bottom = round(top * ratio), round(bottom * ratio)
            return (0, top, with_note.width(), bottom - top)

        above = strip(0, plot.top())
        data = strip(plot.top(), plot.bottom())
        self.assertNotEqual(with_note.copy(*above), without_note.copy(*above))
        self.assertEqual(with_note.copy(*data), without_note.copy(*data))
        p.wind.setCurrentText("Calm")
        self.assertEqual(chart.off_scale, [])
        self.assertEqual(chart.limit, 30)  # three times the 10 m tolerance

    def test_tolerance_band_edges_are_visible(self):
        p = self.panel
        p.compare.setChecked(True)
        chart = p.error_chart
        background, edge = QColor(CHART_BACKGROUND), QColor(BAND_EDGE)
        *rgb, alpha = BAND_FILL
        fill = QColor(
            *(
                round(alpha / 255 * c + (1 - alpha / 255) * b)
                for c, b in zip(rgb, (background.red(), background.green(), background.blue()))
            )
        )
        self.assertGreaterEqual(_contrast(edge, background), 3)
        self.assertGreaterEqual(_contrast(edge, fill), 3)
        self.app.processEvents()
        image = chart.grab().toImage()
        r = chart.plot_rect()
        ratio = image.devicePixelRatio()
        left, right = round(r.left() * ratio), round(r.right() * ratio)

        def edge_pixel(x, y):
            painted = image.pixelColor(x, y)
            # Fractional display scaling can blend the edge into the background.
            return all(abs(a - b) < 24 for a, b in zip(painted.getRgb()[:3], edge.getRgb()[:3]))

        for limit in (chart.tolerance, -chart.tolerance):
            center = r.center().y() - limit / chart.limit * r.height() / 2
            row = int(center * ratio)
            drawn = sum(edge_pixel(x, row) for x in range(left, right))
            # The dash pattern covers 2/5 of the row before antialiasing and curve overlays.
            self.assertGreater(drawn, 0.25 * (right - left), limit)
        above = sum(
            image.pixel(x, y) == edge.rgb()
            for x in range(image.width())
            for y in range(round((r.top() - 1) * ratio))
        )
        self.assertEqual(above, 0)  # the title and legend keep their own colour

    def test_export_comparison_csv(self):
        p = self.panel
        p.compare.setChecked(True)
        with TemporaryDirectory() as folder:
            path = os.path.join(folder, "comparison.csv")
            with patch.object(QFileDialog, "getSaveFileName", return_value=(path, "CSV (*.csv)")):
                p.export_compare.click()
            with open(path, encoding="utf-8", newline="") as file:
                rows = list(csv.reader(file))
        self.assertEqual(tuple(rows[0]), COMPARISON_COLUMNS)
        self.assertEqual(len(rows) - 1, len(STRATEGIES) * 2 * 91)
        self.assertEqual(len(rows[0]), 11)
        self.assertTrue(all(len(row) == 11 for row in rows))
        self.assertIn("Exported comparison.csv", p.file_status.text())


class MissionPanelTests(unittest.TestCase):
    """The Survey mission section of the Survey flight workspace (roadmap item 4.4)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = SurveyPanel()
        self.panel.resize(670, 470)
        self.panel.show()
        self.panel.steps.show_step("Mission")
        self.app.processEvents()
        self.mission = self.panel.mission
        for name, value in (
            ("area_width_m", 600.0),
            ("area_length_m", 400.0),
            ("height_above_ground_m", 150.0),
            ("airspeed_mps", 22.0),
        ):
            self.mission.inputs[name].setValue(value)

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def gap_pixels(self):
        image = self.mission.map.image.convertToFormat(QImage.Format.Format_RGBA8888)
        rows = np.frombuffer(image.constBits(), np.uint8).reshape(
            image.height(), image.bytesPerLine()
        )
        pixels = rows[:, : 4 * image.width()].reshape(image.height(), image.width(), 4)
        return (pixels == MISSION_GAP).all(axis=2)

    def test_panel_flies_a_mission_and_shows_its_summary(self):
        m = self.mission
        self.assertIn("Footprint 173.2 m", m.plan_text.text())
        self.assertIn("skip", m.plan_text.text())
        self.assertEqual(m.lines_row.hint.text(), "5 lines, 121.2 m apart")
        self.assertIn("Fly mission", m.prompt.text())
        self.assertTrue(m.prompt.isVisible())
        for widget in (m.readings, m.details_row, m.legs_table, m.export_button):
            self.assertFalse(offered(widget))  # nothing to read before the mission is flown
        m.fly_button.click()
        result = m.result
        self.assertFalse(offered(m.prompt))
        self.assertEqual(
            [reading.text() for reading in m.metrics],
            [
                "100.0 %",
                "None",
                f"{result.total_time_s / 60:.1f} min",
                f"{result.total_energy_wh:.1f} Wh",
            ],
        )
        self.assertEqual(m.energy_caption.text(), "Energy, assumed power")
        self.assertEqual(result.plan.case, m.mission_case())
        self.assertEqual(result.plan.case.wind, "Steady crosswind")
        self.assertEqual(result.coverage.coverage_percent, 100.0)
        self.assertIn("Coverage 100.0 %  ·  no gaps", m.summary.text())
        self.assertIn(f"{result.total_energy_wh:.1f} Wh", m.summary.text())
        self.assertEqual(m.legs_table.rowCount(), len(result.legs) + 1)
        self.assertEqual(m.legs_table.item(len(result.legs), 0).text(), "Total")
        parts = [m.legs_table.item(row, 1).text() for row in range(len(result.legs))]
        self.assertEqual(parts[:4], ["Line 1", "Turn", "Line 3", "Turn"])
        self.assertEqual(
            m.legs_table.item(len(result.legs), 7).text(), f"{result.total_energy_wh:.2f}"
        )
        headers = [
            m.legs_table.horizontalHeaderItem(c).text() for c in range(m.legs_table.columnCount())
        ]
        self.assertTrue(all(header.endswith(")") for header in headers[3:]))
        self.assertIsNotNone(m.map.image)
        m.map.grab()  # paints the plan view with its coverage and flown tracks
        with TemporaryDirectory() as folder:
            path = Path(folder) / "legs.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                m.export_button.click()
            self.assertEqual(read_legs_csv(path.read_text(encoding="utf-8")), result.legs)
            self.assertIn("Exported legs.csv", m.file_status.text())
        # A changed input replans and clears the flight.
        m.inputs["strategy"].setCurrentText("Heading hold")
        self.assertIsNone(m.result)
        self.assertFalse(offered(m.export_button))
        self.assertEqual(m.legs_table.rowCount(), 0)
        self.assertTrue(offered(m.prompt))
        self.assertFalse(offered(m.readings))
        m.fly_button.click()
        coverage = m.result.coverage
        self.assertEqual(m.metrics[1].text(), f"{coverage.gap_area_m2:,.0f} m²")
        self.assertLess(coverage.coverage_percent, 100.0)
        self.assertIn(
            f"Coverage {math.floor(coverage.coverage_percent * 10) / 10:.1f} %", m.summary.text()
        )
        self.assertIn(
            f"gaps {coverage.gap_area_m2:,.0f} m², largest {coverage.largest_gap_m2:,.0f} m²",
            m.summary.text(),
        )

    def test_the_plan_view_highlights_gaps_and_can_show_the_whole_flight(self):
        m = self.mission
        m.fly_button.click()
        self.assertFalse(self.gap_pixels().any())
        area = m.map.extent()
        m.whole.setChecked(True)
        whole = m.map.extent()
        run_in = m.result.plan.run_in_m
        self.assertLess(whole[2], area[2] - run_in)
        self.assertGreater(whole[3], area[3] + run_in)
        m.map.grab()
        m.inputs["strategy"].setCurrentText("Heading hold")
        m.fly_button.click()
        m.map.grab()
        gaps = self.gap_pixels()
        self.assertTrue(gaps.any())
        # A block of cells with any gap shows as gap, so gaps never shrink on a small map.
        self.assertGreaterEqual(
            gaps.mean(), (100 - m.result.coverage.coverage_percent) / 100 - 0.02
        )

    def test_mission_inputs_share_the_model_limits(self):
        for name, _, low, high, _ in INPUT_RANGES:
            with self.subTest(name=name):
                control = self.mission.inputs[name]
                self.assertEqual((control.minimum(), control.maximum()), (low, high))
        self.assertEqual(self.mission.inputs["line_heading_deg"].maximum(), 359.9)
        self.mission.inputs["sidelap_percent"].setValue(150.0)
        self.assertEqual(self.mission.mission_case().sidelap_percent, 90.0)

    def test_an_impossible_plan_explains_itself(self):
        m = self.mission
        m.inputs["height_above_ground_m"].setValue(20.0)
        m.inputs["area_width_m"].setValue(2000.0)
        m.inputs["sidelap_percent"].setValue(80.0)
        self.assertIn("This mission cannot be planned. This plan needs", m.problem.text())
        self.assertIn("lines", m.problem.text())
        self.assertTrue(m.problem.isVisible())
        self.assertFalse(m.fly_button.isEnabled())
        self.assertFalse(offered(m.lines_row))
        m.map.grab()
        m.inputs["height_above_ground_m"].setValue(150.0)  # 54 lines 34.6 m apart
        self.assertTrue(m.fly_button.isEnabled())
        self.assertFalse(m.problem.isVisible())
        self.assertTrue(m.lines_row.hint.text().startswith("54 lines, "))
        self.assertIn("54 lines", m.plan_text.text())

    def test_both_steps_fit_the_narrowest_window(self):
        """Every row open, a mission flown on a design, a log compared: nothing is cut off or runs over the edge."""
        self.enterContext(themed(self.app))
        m = self.mission
        self.panel.set_design_source(desktop_design)
        m.set_inputs(MissionCase(airspeed_mps=15.0), (45.0, -30.0))
        self.choose_chain()
        m.whole_energy.setChecked(True)
        self.compare()
        self.assertIsNotNone(m.comparison)
        self.assertIsNotNone(m.energy)
        self.panel.compare.setChecked(True)
        open_rows(self.panel)
        self.panel.resize(689, 468)
        for step in ("Steering", "Mission"):
            self.panel.steps.show_step(step)
            for _ in range(5):  # a new width reaches the page through one layout after another
                self.app.processEvents()
            area = self.panel.steps.stack.currentWidget()
            self.assertEqual(squeezed(area), [], step)
            self.assertEqual(area.horizontalScrollBar().maximum(), 0, step)

    # Scenario files keep the mission inputs (schema 3); older files load with the defaults.

    def save(self, folder):
        path = Path(folder) / "mission.json"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
            self.panel.scenario_menu.menu().actions()[1].trigger()
        return path, json.loads(path.read_text(encoding="utf-8"))

    def open(self, path, data=None):
        if data is not None:
            Path(path).write_text(json.dumps(data), encoding="utf-8")
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
            self.panel.scenario_menu.menu().actions()[0].trigger()
        return self.panel.file_status.text()

    def test_scenario_files_keep_the_mission_inputs(self):
        m = self.mission
        for name, value in (
            ("line_heading_deg", 45.5),
            ("wind", "Calm"),
            ("strategy", "Heading hold"),
            ("induced_drag_fraction", 0.35),
        ):
            control = m.inputs[name]
            control.setCurrentText(value) if isinstance(value, str) else control.setValue(value)
        m.anchor_inputs[0].setValue(52.1234567)
        m.anchor_inputs[1].setValue(-1.7654321)
        case = m.mission_case()
        with TemporaryDirectory() as folder:
            path, data = self.save(folder)
            self.assertEqual(data["schema_version"], 3)
            self.assertEqual(data["mission"], mission_settings(case))
            self.assertEqual(
                data["mission_anchor"], {"latitude_deg": 52.1234567, "longitude_deg": -1.7654321}
            )
            m.set_inputs(MissionCase())
            self.assertIsNone(m.anchor())
            self.assertEqual(self.open(path), "Opened mission.json.")
            self.assertEqual(m.mission_case(), case)
            self.assertEqual(m.plan.case, case)
            self.assertEqual(m.anchor(), (52.1234567, -1.7654321))
            # Each refusal names the field and keeps the inputs shown.
            for change, field in (
                (lambda d: d["mission"].update(area_width_m=10.0), "mission.area_width_m"),
                (lambda d: d["mission"].update(area_length_m=812.5), "mission.area_length_m"),
                (lambda d: d["mission"].update(wind="Gale"), "mission.wind"),
                (lambda d: d["mission"].update(sidelap_percent=True), "mission.sidelap_percent"),
                (lambda d: d["mission"].pop("strategy"), "mission.strategy"),
                (lambda d: d["mission"].update(colour="red"), "mission.colour"),
                (lambda d: d.pop("mission"), "(mission)"),
                (
                    lambda d: d.update(mission_anchor={"latitude_deg": 91, "longitude_deg": 0}),
                    "mission_anchor",
                ),
                (
                    lambda d: d.update(
                        mission_anchor={"latitude_deg": 45.123456789, "longitude_deg": 0}
                    ),
                    "mission_anchor",
                ),
            ):
                with self.subTest(field=field):
                    bad = copy.deepcopy(data)
                    change(bad)
                    text = self.open(path, bad)
                    self.assertIn("Could not open scenario", text)
                    self.assertIn(field, text)
                    self.assertEqual(m.mission_case(), case)
            data["mission_anchor"] = None
            self.open(path, data)
            self.assertIsNone(m.anchor())

    def test_older_scenarios_load_with_the_mission_defaults(self):
        m = self.mission
        examples = sorted((Path(__file__).parent.parent / "examples").glob("survey-*.json"))
        self.assertGreaterEqual(len(examples), 3)
        for path in examples:
            with self.subTest(path.name):
                m.inputs["area_width_m"].setValue(600.0)
                data = json.loads(path.read_text(encoding="utf-8"))
                text = self.open(path)
                if data.get("type") == "aerostudio.survey":  # survey-crosswind-comparison, schema 1
                    self.assertTrue(text.startswith(f"Opened {path.name}."), text)
                    self.assertEqual(m.mission_case(), MissionCase())
                else:  # aircraft projects, refused with the Project menu named, as before
                    self.assertIn("Open it with Project → Open project…", text)
                    self.assertEqual(m.mission_case().area_width_m, 600.0)
        with TemporaryDirectory() as folder:
            path, data = self.save(folder)
            for key in ("mission", "mission_anchor"):
                del data[key]
            data["schema_version"] = 2
            m.inputs["area_width_m"].setValue(700.0)
            self.assertEqual(self.open(path, data), "Opened mission.json.")
            self.assertEqual(m.mission_case(), MissionCase())

    # Compare with flight log…

    def compare(self, path=SAMPLE):
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
            self.mission.log_button.click()

    def test_compare_with_flight_log_loads_draws_and_exports(self):
        m = self.mission
        m.set_inputs(MissionCase())
        self.compare()
        self.assertIsNotNone(m.result)  # flown for the comparison
        self.assertEqual(
            m.anchor(), (44.9944618, -29.9989894)
        )  # the first log sets the log's origin, its first fix
        self.assertIsNotNone(m.comparison)
        m.anchor_inputs[0].setValue(45.0)
        m.anchor_inputs[1].setValue(-30.0)
        c = m.comparison
        self.assertEqual(c.anchor, (45.0, -30.0))
        self.assertAlmostEqual(c.total.logged_rms_m, 3.0, delta=0.002)
        status = m.log_status.text()
        for text in (
            "survey-mission-flown.gpx",
            c.source_sha256,
            "measured GPS fixes",
            "are a model",
            "534 fixes, 455 on the planned lines, 1 dropout",
        ):
            self.assertIn(text, status)
        summary = m.log_summary.text()
        self.assertIn("Logged coverage 98.2 %  ·  gaps", summary)
        self.assertIn("Simulated coverage 100.0 %  ·  no gaps", summary)
        self.assertIn("logged max 3.0 m, RMS 3.0 m, mean +3.0 m right", summary)
        table = m.log_table
        self.assertEqual(table.rowCount(), 6)
        self.assertEqual(
            [table.item(r, 0).text() for r in range(6)], ["1", "2", "3", "4", "5", "All lines"]
        )
        self.assertEqual({table.item(r, 3).text() for r in range(6)}, {"3.0"})
        self.assertEqual(table.item(2, 1).text(), "87")
        self.assertTrue(
            all(table.horizontalHeaderItem(c).text().endswith(")") for c in range(2, 9))
        )
        m.map.grab()
        self.assertIn("Logged track (GPS fixes)", m.map.legend_drawn)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "log.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                m.export_log_button.click()
            with path.open(encoding="utf-8", newline="") as stream:
                rows = list(csv.reader(stream))
        self.assertEqual(tuple(rows[0]), LOG_COLUMNS)
        self.assertEqual(len(rows), 7)
        self.assertEqual(
            float(rows[-1][LOG_COLUMNS.index("logged_rms_cross_track_m")]), c.total.logged_rms_m
        )
        self.assertIn("Exported log.csv", m.file_status.text())
        # A changed input clears the comparison but keeps the log; flying again compares it again.
        m.inputs["strategy"].setCurrentText("Heading hold")
        self.assertIsNone(m.comparison)
        self.assertFalse(m.export_log_button.isEnabled())
        self.assertIn("Fly mission to compare it", m.log_status.text())
        m.map.grab()
        self.assertNotIn("Logged track (GPS fixes)", m.map.legend_drawn)
        m.fly_button.click()
        self.assertEqual(m.comparison.anchor, (45.0, -30.0))
        self.assertTrue(m.export_log_button.isEnabled())

    def test_a_simulators_log_is_not_called_measured(self):
        m = self.mission
        m.set_inputs(MissionCase(), (45.0, -30.0))
        sample, name = import_file(SAMPLE), "ArduPilot's simulator (SIM messages in the log)"
        simulated = replace(sample, metadata=(*sample.metadata, ("simulator", name)))
        with patch("aerostudio.survey_panel.import_file", return_value=simulated):
            self.compare()
        self.assertEqual(m.comparison.simulator, name)
        self.assertIn(
            f"The logged positions come from {name}, so they are not measured; the plan and the "
            "simulated flight are a model too.",
            m.log_status.text(),
        )
        self.assertNotIn("measured GPS fixes", m.log_status.text())

    def test_flight_log_refusals_explain_themselves(self):
        m = self.mission
        m.set_inputs(MissionCase(), (45.0, -30.0))
        with TemporaryDirectory() as folder:
            bench = Path(folder) / "bench.csv"
            bench.write_text("time_s,voltage_v\n0,4.1\n1,4.0\n2,3.9\n", encoding="utf-8")
            short = Path(folder) / "short.gpx"
            fixes = "".join(
                f'<trkpt lat="{45.001 + 0.0002 * k:.7f}" lon="-29.9990000"><time>2026-06-01T09:00:0{k}Z'
                "</time></trkpt>"
                for k in range(5)
            )
            short.write_text(
                '<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>'
                f"{fixes}</trkseg></trk></gpx>",
                encoding="utf-8",
            )
            for path, message in (
                (bench, "has no position signals"),
                (short, "too short to assess: 5 of its 5"),
            ):
                with self.subTest(path.name):
                    self.compare(path)
                    self.assertIn(
                        f"Could not compare {path.name} with the plan.", m.log_status.text()
                    )
                    self.assertIn(message, m.log_status.text())
                    self.assertIsNone(m.comparison)
                    self.assertFalse(m.export_log_button.isEnabled())
        self.compare()
        self.assertIsNotNone(m.comparison)
        m.anchor_inputs[0].setValue(46.0)  # 111 km north: the track no longer meets the area
        self.assertIn("lies entirely outside the survey area", m.log_status.text())
        self.assertIsNone(m.comparison)
        self.assertIsNone(m.map.log)
        self.assertTrue(m.log_table.isHidden())

    # Export QGroundControl plan and SITL wind…

    def export_plan(self, path):
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")) as dialog:
            self.mission.export_plan_button.click()
        return dialog

    def in_view(self, widget):
        """Whether a widget lies wholly inside the page's scrolled view, top to bottom."""
        self.app.processEvents()
        viewport = scrolling_page(self.mission).viewport()
        top = widget.mapTo(viewport, QPoint(0, 0)).y()
        return widget.isVisible() and 0 <= top and top + widget.height() <= viewport.height()

    def test_export_plan_writes_the_plan_and_the_sitl_wind_beside_it(self):
        m = self.mission
        content = scrolling_page(self.mission).widget()
        self.app.processEvents()
        narrowest = content.minimumSizeHint().width()
        m.set_inputs(MissionCase(), (45.0, -30.0))  # the default scenario with an anchor
        self.assertEqual(m.export_plan_button.text(), "Export QGroundControl plan and SITL wind…")
        self.assertTrue(m.export_plan_button.isEnabled())  # a plan is enough: no flight needed
        self.assertIsNone(m.result)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "survey.plan"
            dialog = self.export_plan(path)
            self.assertEqual(
                dialog.call_args.args[1:],
                (
                    "Export QGroundControl plan",
                    "survey-mission.plan",
                    "QGroundControl plan (*.plan)",
                ),
            )
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["fileType"], "Plan")
            self.assertEqual(data["mission"]["plannedHomePosition"], [45.0, -30.0, 0.0])
            self.assertEqual(len(data["mission"]["items"]), 2 * len(m.plan.lines))
            wind = (Path(folder) / "survey-sitl-wind.parm").read_text(encoding="utf-8")
            self.assertIn("\nSIM_WIND_SPD 6\n", wind)
            self.assertIn("\nSIM_WIND_DIR 270\n", wind)
            self.assertEqual(
                m.file_status.text(), "Exported survey.plan and survey-sitl-wind.parm."
            )
            self.assertTrue(m.file_status.isVisible())
            # A wind SITL cannot represent: the plan is still written, the wind file is not, and the status says why.
            m.inputs["wind"].setCurrentText("Variable wind")
            other = Path(folder) / "variable.plan"
            self.export_plan(other)
            self.assertTrue(other.exists())
            self.assertFalse((Path(folder) / "variable-sitl-wind.parm").exists())
            status = m.file_status.text()
            self.assertTrue(
                status.startswith(
                    "Exported variable.plan. No SITL wind file was written. The Variable wind "
                ),
                status,
            )
            self.assertIn("changes with time", status)
            # The reason wraps under the buttons instead of widening the page.
            self.assertTrue(m.file_status.isVisible())
            self.app.processEvents()
            self.assertLessEqual(content.minimumSizeHint().width(), narrowest)
        # A plan the model refuses cannot be exported.
        m.inputs["height_above_ground_m"].setValue(20.0)
        m.inputs["area_width_m"].setValue(2000.0)
        m.inputs["sidelap_percent"].setValue(80.0)
        self.assertIsNone(m.plan)
        self.assertFalse(m.export_plan_button.isEnabled())
        with patch.object(QFileDialog, "getSaveFileName") as dialog:
            m.export_plan()
        dialog.assert_not_called()

    def test_export_sitl_faults_writes_one_file_per_fault_and_one_that_ends_them(self):
        m, names = (
            self.mission,
            sorted(
                f"sitl-fault-{name}.parm"
                for name in (
                    "engine-stopped",
                    "half-throttle",
                    "airspeed-stuck",
                    "gps-lost",
                    "rc-lost",
                    "clear",
                )
            ),
        )

        def export(folder):
            with patch.object(
                QFileDialog, "getExistingDirectory", return_value=str(folder)
            ) as dialog:
                m.export_faults_button.click()
            return dialog

        self.assertEqual(m.export_faults_button.text(), "Export SITL faults…")
        content = scrolling_page(self.mission).widget()
        self.app.processEvents()
        with_button = content.minimumSizeHint().width()
        m.export_faults_button.hide()
        self.app.processEvents()
        self.assertLessEqual(with_button, content.minimumSizeHint().width())
        m.export_faults_button.show()
        m.inputs["airspeed_mps"].setValue(19.0)
        with TemporaryDirectory() as folder:
            export("").assert_called_once()  # cancelled
            self.assertEqual(list(Path(folder).iterdir()), [])
            export(folder)  # neither an anchor nor a flight is needed
            self.assertEqual(sorted(path.name for path in Path(folder).iterdir()), names)
            stuck = (Path(folder) / "sitl-fault-airspeed-stuck.parm").read_text(encoding="utf-8")
            self.assertTrue(stuck.endswith("\nSIM_ARSPD_FAIL 19\n"), stuck)
            status = m.file_status.text()
            self.assertTrue(
                status.startswith(f"Exported 6 SITL fault files to {Path(folder).name}. "), status
            )
            self.assertIn("sitl-fault-clear.parm to end it", status)
            export(Path(folder) / "missing")
            self.assertTrue(
                m.file_status.text().startswith("Could not export sitl-fault-engine-stopped.parm")
            )
        # A plan the model refuses has no airspeed to take.
        m.inputs["height_above_ground_m"].setValue(20.0)
        m.inputs["area_width_m"].setValue(2000.0)
        m.inputs["sidelap_percent"].setValue(80.0)
        self.assertIsNone(m.plan)
        self.assertFalse(m.export_faults_button.isEnabled())

    def test_export_plan_asks_for_the_anchor_and_keeps_state_on_a_write_error(self):
        m = self.mission
        content = scrolling_page(self.mission).widget()
        self.app.processEvents()
        narrowest = content.minimumSizeHint().width()
        self.assertIsNone(m.anchor())
        with TemporaryDirectory() as folder:
            path = Path(folder) / "survey.plan"
            dialog = self.export_plan(path)
            dialog.assert_not_called()
            self.assertFalse(path.exists())
            # The request sits under the anchor's fields, both scrolled into view, with the cursor in the latitude.
            status = m.log_status.text()
            for text in (
                "Set the anchor",
                "Anchor latitude, north +",
                "Anchor longitude, east +",
                "start-left corner",
                "export again",
            ):
                self.assertIn(text, status)
            self.assertTrue(self.in_view(m.log_status))
            self.assertTrue(self.in_view(m.anchor_inputs[0]))
            focus = self.panel.focusWidget()
            self.assertTrue(
                focus is m.anchor_inputs[0] or m.anchor_inputs[0].isAncestorOf(focus), focus
            )
            self.app.processEvents()
            self.assertLessEqual(content.minimumSizeHint().width(), narrowest)
            # Once the anchor is entered the request goes and the export goes ahead; an unwritable folder is
            # reported, and nothing is lost.
            m.anchor_inputs[0].setValue(45.0)
            self.assertFalse(m.log_status.isVisible())
            m.anchor_inputs[1].setValue(-30.0)
            m.fly_button.click()
            plan, result, case = m.plan, m.result, m.mission_case()
            # A cancelled dialog writes nothing and leaves the status as it was.
            status = m.file_status.text()
            with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
                m.export_plan_button.click()
            self.assertEqual(list(Path(folder).iterdir()), [])
            self.assertEqual(m.file_status.text(), status)
            # An anchor at a pole: the local plane does not reach the lines, so nothing is asked for or written.
            m.anchor_inputs[0].setValue(90.0)
            dialog = self.export_plan(path)
            dialog.assert_not_called()
            self.assertTrue(
                m.file_status.text().startswith("Could not export the QGroundControl plan. ")
            )
            self.assertIn("pole", m.file_status.text())
            m.anchor_inputs[0].setValue(45.0)
            missing = Path(folder) / "missing" / "survey.plan"
            self.export_plan(missing)
            self.assertTrue(
                m.file_status.text().startswith("Could not export the QGroundControl plan. "),
                m.file_status.text(),
            )
            self.assertFalse(missing.parent.exists())
            self.assertIs(m.plan, plan)
            self.assertIs(m.result, result)
            self.assertEqual(m.mission_case(), case)
            self.assertEqual(m.anchor(), (45.0, -30.0))
            self.assertTrue(m.export_plan_button.isEnabled())
            self.assertTrue(m.export_button.isEnabled())
            self.export_plan(path)
            self.assertEqual(
                m.file_status.text(), "Exported survey.plan and survey-sitl-wind.parm."
            )
            self.assertTrue(path.exists())
            self.assertTrue((Path(folder) / "survey-sitl-wind.parm").exists())

    # Battery power from the Electric endurance chain (roadmap item 7.3).

    def choose_chain(self):
        self.mission.source_choice.setCurrentText(mission_energy.CHAIN_SOURCE)

    def test_whole_flight_controls_table_and_scenario_round_trip(self):
        m = self.mission
        self.assertFalse(offered(m.whole_energy))
        self.panel.set_design_source(desktop_design)
        self.choose_chain()
        self.assertTrue(offered(m.whole_energy))
        self.assertFalse(m.whole_energy.isChecked())
        self.assertFalse(any(offered(box) for box in m.flight_inputs.values()))
        m.whole_energy.setChecked(True)
        self.assertTrue(all(offered(box) for box in m.flight_inputs.values()))
        self.assertIn("start-left corner", m.flight_inputs["home_east_m"].toolTip())
        m.flight_inputs["home_east_m"].setValue(-4200)
        m.inputs["airspeed_mps"].setValue(15)
        m.fly_button.click()
        self.assertIsNotNone(m.energy)
        summary = m.summary.text()
        self.assertIn("including the transit legs, climb, descent and landing reserve", summary)
        # The landing reserve is in the required energy, so the reserve the summary reports is beyond it.
        self.assertIn(f"reserve beyond the landing reserve {m.energy.reserve_wh:.1f} Wh", summary)
        self.assertEqual(m.legs_table.rowCount(), len(m.result.legs) + 6)
        self.assertEqual(m.legs_table.item(0, 1).text(), "Climb")
        self.assertEqual(m.legs_table.item(len(m.energy.legs) - 1, 1).text(), "Landing reserve")
        with TemporaryDirectory() as folder:
            path, data = self.save(folder)
            self.assertEqual(data["schema_version"], 5)
            self.assertEqual(data["mission_flight"]["home_east_m"], -4200)
            m.whole_energy.setChecked(False)
            self.open(path)
        self.assertTrue(m.whole_energy.isChecked())
        self.assertEqual(m.flight_inputs["home_east_m"].value(), -4200)
        self.assertTrue(offered(m.flight_fields))
        m.set_inputs(MissionCase())
        self.assertFalse(m.whole_energy.isChecked())
        self.assertFalse(offered(m.flight_fields))

    def test_battery_power_from_starts_with_the_assumed_cruise_power(self):
        m = self.mission
        self.assertEqual(
            [m.source_choice.itemText(i) for i in range(m.source_choice.count())],
            [mission_energy.ASSUMED_SOURCE, mission_energy.CHAIN_SOURCE],
        )
        self.assertEqual(m.source_choice.currentText(), mission_energy.ASSUMED_SOURCE)
        self.assertEqual(m.energy_row.hint.text(), mission_energy.ASSUMED_SOURCE)
        for control in (m.inputs["cruise_power_w"], m.inputs["induced_drag_fraction"]):
            self.assertTrue(offered(control))
            self.assertIn("assumed", control.toolTip())
        for control in (m.auxiliary, m.take_design_button, m.design_text):
            self.assertFalse(offered(control))  # only the chain uses them
        self.assertIn("against 600 W in cruise", m.plan_text.text())
        for control in (m.source_choice, m.auxiliary):
            self.assertTrue(control.accessibleName())
            self.assertTrue(control.toolTip())
        self.assertEqual(m.auxiliary.value(), 0.0)
        self.assertEqual(m.auxiliary.suffix(), " W")

    def test_the_chain_replaces_the_assumed_inputs_and_needs_a_design_source(self):
        m = self.mission
        self.choose_chain()
        self.assertEqual(m.energy_row.hint.text(), mission_energy.CHAIN_SOURCE)
        for control in (m.inputs["cruise_power_w"], m.inputs["induced_drag_fraction"]):
            self.assertFalse(offered(control))
        self.assertTrue(offered(m.auxiliary) and m.auxiliary.isEnabled())
        self.assertEqual(m.auxiliary.accessibleDescription(), "")
        # Built alone, the panel has no Aerodynamics workspace to take a design from.
        self.assertFalse(m.take_design_button.isEnabled())
        self.assertIn("Aerodynamics", m.take_design_button.toolTip())
        self.assertNotIn("600 W", m.plan_text.text())
        self.assertNotIn("cruise", m.plan_text.text())
        self.assertFalse(m.energy_row.is_open())
        m.fly_button.click()
        self.assertIsNone(m.result)
        self.assertIn("Take design from Aerodynamics", m.problem.text())
        self.assertTrue(m.energy_row.is_open())  # where the design is taken
        self.assertEqual(m.legs_table.rowCount(), 0)
        self.assertFalse(offered(m.export_button))

    def test_a_design_taken_from_aerodynamics_prices_the_mission(self):
        m = self.mission
        designs = [desktop_design()]
        self.panel.set_design_source(lambda: designs[0])
        self.choose_chain()
        self.assertTrue(m.take_design_button.isEnabled())
        m.take_design_button.click()
        fingerprint = mission_energy.design_fingerprint(designs[0])
        text = m.design_text.text()
        for part in ("APC", "4S3P", "3.5 kg", "11.5 to 20.5 m/s", fingerprint[:12]):
            self.assertIn(part, text)
        m.inputs["airspeed_mps"].setValue(15.0)
        m.auxiliary.setValue(5.0)
        m.fly_button.click()
        energy = m.energy
        self.assertIsNotNone(energy)
        self.assertEqual(energy.auxiliary_power_w, 5.0)
        self.assertEqual(energy.design_sha256, fingerprint)
        summary = m.summary.text()
        self.assertIn(f"usable {energy.usable_energy_wh:.1f} Wh", summary)
        self.assertIn(f"reserve {energy.reserve_wh:.1f} Wh", summary)
        self.assertNotIn("landing reserve", summary)
        self.assertIn(f"{100 * energy.reserve_fraction:.1f} %", summary)
        self.assertIn(f"{energy.reserve_min:.1f} min", summary)
        self.assertIn(f"{energy.required_energy_wh:.1f} Wh", summary)
        self.assertNotIn(f"{m.result.total_energy_wh:.1f} Wh", summary)
        self.assertFalse(offered(m.problem))
        self.assertEqual(m.energy_caption.text(), "Battery energy needed")
        self.assertEqual(m.metrics[3].text(), f"{energy.required_energy_wh:.1f} Wh")
        self.assertEqual(
            m.details_row.hint.text(), f"battery reserve {100 * energy.reserve_fraction:.1f} %"
        )
        rows = len(energy.legs)
        self.assertEqual(m.legs_table.rowCount(), rows + 1)
        self.assertEqual(m.legs_table.item(0, 6).text(), f"{energy.legs[0].mean_power_w:,.0f}")
        self.assertEqual(m.legs_table.item(0, 7).text(), f"{energy.legs[0].energy_wh:.2f}")
        self.assertEqual(m.legs_table.item(rows, 7).text(), f"{energy.required_energy_wh:.2f}")
        self.assertNotIn("600", m.plan_text.text())
        with TemporaryDirectory() as folder:
            path = Path(folder) / "energy.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                m.export_button.click()
            self.assertEqual(path.read_bytes().decode("utf-8"), mission_energy.energy_csv(energy))
        # The snapshot does not follow later changes in Aerodynamics: take it again to update.
        designs[0] = replace(desktop_design(), parallel_cells=4)
        m.fly_button.click()
        self.assertEqual(m.energy.design_sha256, fingerprint)
        m.take_design_button.click()
        self.assertIsNone(m.result)  # a new design clears the flight
        m.fly_button.click()
        self.assertNotEqual(m.energy.design_sha256, fingerprint)
        self.assertIn("4S4P", m.design_text.text())
        # Back to the assumed cruise power: today's numbers and legs CSV.
        m.source_choice.setCurrentText(mission_energy.ASSUMED_SOURCE)
        m.fly_button.click()
        self.assertIsNone(m.energy)
        self.assertIn(f"{m.result.total_energy_wh:.1f} Wh", m.summary.text())
        with TemporaryDirectory() as folder:
            path = Path(folder) / "legs.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                m.export_button.click()
            self.assertEqual(read_legs_csv(path.read_text(encoding="utf-8")), m.result.legs)

    def test_an_airspeed_outside_the_design_is_refused_and_a_short_pack_is_flagged(self):
        m = self.mission
        self.panel.set_design_source(desktop_design)
        self.choose_chain()  # takes the design when there is none yet
        self.assertIn("SHA-256", m.design_text.text())
        m.fly_button.click()  # 22 m/s from setUp
        self.assertIsNone(m.result)
        self.assertFalse(offered(m.export_button))
        problem = m.problem.text()
        self.assertTrue(problem.startswith("The mission could not be flown."))
        self.assertIn("between 15.0 and 20.0 m/s", problem)  # the turns end it at 20.0
        m.inputs["airspeed_mps"].setValue(15.0)
        m.inputs["height_above_ground_m"].setValue(60.0)
        m.inputs["area_width_m"].setValue(2000.0)
        m.inputs["area_length_m"].setValue(3000.0)
        m.fly_button.click()
        self.assertTrue(m.energy.insufficient)
        self.assertTrue(m.problem.isVisible())
        self.assertTrue(m.problem.text().startswith("Insufficient energy"))
        self.assertIn(f"leg {m.energy.shortfall_leg}", m.problem.text())

    def test_scenarios_keep_the_chain_and_auxiliary_load(self):
        m = self.mission
        self.panel.set_design_source(desktop_design)
        self.choose_chain()
        with TemporaryDirectory() as folder:
            path, data = self.save(folder)
            self.assertIn(mission_energy.CHAIN_SOURCE, self.panel.file_status.text())
            self.assertIn("snapshot", self.panel.file_status.text())
            self.assertEqual(data["schema_version"], 4)
            self.assertIn("auxiliary_w", data["electric_snapshot"])
            m.auxiliary.setValue(20)
            self.open(path)
        self.assertEqual(m.auxiliary.value(), 0)
        self.assertEqual(m.design, desktop_design())
        self.assertEqual(m.source_choice.currentText(), mission_energy.CHAIN_SOURCE)
        self.assertFalse(offered(m.inputs["cruise_power_w"]))

    def test_the_cards_default_design_is_the_guides(self):
        from aerostudio.aero_lab_panel import AeroLabPanel

        panel = AeroLabPanel()
        try:
            card = panel.endurance.case()
            self.assertEqual(card, desktop_design())
            # Equal designs share a fingerprint, whether a number came from a spin box (a float) or code (an int).
            self.assertEqual(
                mission_energy.design_fingerprint(card),
                mission_energy.design_fingerprint(desktop_design()),
            )
        finally:
            panel.deleteLater()

    def test_a_design_that_aerodynamics_refuses_is_not_taken(self):
        m = self.mission
        designs = [desktop_design()]
        self.panel.set_design_source(lambda: designs[0])
        self.choose_chain()
        good = m.design
        self.assertIsNotNone(good)
        designs[0] = replace(desktop_design(), series_cells=0)
        m.take_design_button.click()  # no traceback out of the slot
        self.assertIs(m.design, good)
        text = m.design_text.text()
        self.assertIn("cannot be taken", text)
        self.assertIn("whole numbers", text)  # the chain's own reason
        self.assertIn("The design taken before is kept.", text)
        # With no design yet, the line says so and Fly mission asks for one.
        panel = SurveyPanel()
        try:
            panel.set_design_source(lambda: replace(desktop_design(), motors=0))
            panel.mission.source_choice.setCurrentText(mission_energy.CHAIN_SOURCE)
            self.assertIsNone(panel.mission.design)
            self.assertIn("cannot be taken", panel.mission.design_text.text())
            self.assertIn("There is no design yet.", panel.mission.design_text.text())
            panel.mission.fly_button.click()
            self.assertIsNone(panel.mission.result)
            self.assertIn("Take design from Aerodynamics", panel.mission.problem.text())
        finally:
            panel.deleteLater()

    def test_the_window_gives_survey_flight_the_aerodynamics_design(self):
        from aerostudio.window import Studio

        window = Studio()
        try:
            mission = window.survey.mission
            mission.source_choice.setCurrentText(mission_energy.CHAIN_SOURCE)
            self.assertTrue(mission.take_design_button.isEnabled())
            self.assertEqual(mission.design, window.aero.endurance.case())
        finally:
            with patch.object(window, "confirm_changes", return_value=True):
                window.close()
            window.deleteLater()
