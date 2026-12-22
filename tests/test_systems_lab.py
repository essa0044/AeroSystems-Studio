"""Systems lab results without a battery (SC-05) and user text shown as text (SHELL-17)."""

import csv
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QTextDocument
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QMessageBox

from aerostudio import model, stability
from aerostudio.architecture import ArchitecturePanel, _Node
from aerostudio.editor import Editor
from aerostudio.experiments import Experiments
from aerostudio.window import Studio
from tests.test_page import offered

TEAL = QColor("#087b73").rgb()


def disconnect_storage(project, connected=False):
    for part in project.components:
        if model.CATALOG[part.kind].role == "storage":
            part.enabled = connected
    return project


class NoStorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = Experiments()
        self.panel.resize(1100, 800)
        self.panel.show()
        self.app.processEvents()

    def tearDown(self):
        self.panel.deleteLater()
        self.app.processEvents()

    def run_project(self, project):
        self.panel.bind(project)
        self.panel.run()
        self.app.processEvents()

    def teal_pixels(self, channel):
        self.panel.channel.setCurrentText(channel)
        image = self.panel.plot.grab().toImage()
        return sum(
            image.pixel(x, y) == TEAL
            for x in range(0, image.width(), 2)
            for y in range(0, image.height(), 2)
        )

    def click_chart_at(self, minutes, axis_min):
        """Click the chart where a time axis of axis_min minutes shows the given minute."""
        plot = self.panel.plot
        rect = plot.chart_rect()
        x = rect.left() + minutes / axis_min * rect.width()
        QTest.mouseClick(plot, Qt.LeftButton, pos=QPoint(round(x), round(rect.center().y())))

    def run_pair(self, baseline_battery, baseline_min, current_battery, current_min):
        """Pin a baseline run, then run the current case, and show the charge chart."""
        project = disconnect_storage(model.default_project(), baseline_battery)
        self.panel.bind(project)
        self.panel.duration.setValue(baseline_min)
        self.panel.run()
        self.panel.pin_run()
        disconnect_storage(project, current_battery)
        self.panel.duration.setValue(current_min)
        self.panel.run()
        self.panel.channel.setCurrentText("Battery charge (%)")
        self.app.processEvents()

    def test_charge_chart_click_follows_the_drawn_time_axis(self):
        # A longer baseline without a battery is hidden, so the axis ends with the 60-minute current run.
        self.run_pair(False, 120, True, 60)
        samples = self.panel.last.result.samples
        for minutes in (30, 57):
            with patch("aerostudio.experiments.ModelInspector") as dialog:
                self.click_chart_at(minutes, 60)
            dialog.assert_called_once()
            self.assertAlmostEqual(
                samples[dialog.call_args.kwargs["sample_index"]].time_min, minutes
            )
        self.assertEqual(self.panel.plot.span_min(), 60)

    def test_hidden_current_run_cannot_be_opened_from_the_charge_chart(self):
        for baseline_battery in (True, False):
            self.run_pair(baseline_battery, 60, False, 120)
            plot = self.panel.plot
            self.assertFalse(plot.inspectable)
            self.assertEqual(plot.cursor().shape(), Qt.ArrowCursor)
            self.assertEqual(plot.toolTip(), "")
            with patch("aerostudio.experiments.ModelInspector") as dialog:
                self.click_chart_at(30, 60)
            dialog.assert_not_called()
            self.panel.channel.setCurrentText("Bay temperature (°C)")
            self.assertTrue(plot.inspectable)
            self.assertEqual(plot.cursor().shape(), Qt.PointingHandCursor)
            self.assertIn("teal run", plot.toolTip())

    def test_summary_reports_charge_as_not_applicable(self):
        project = disconnect_storage(model.default_project())
        self.assertEqual(model.analyze(project).battery_wh, 0)
        self.run_project(project)
        self.assertEqual(self.panel.final_charge.text(), "N/A")
        self.assertEqual(self.panel.final_charge.toolTip(), "no battery connected")

    def test_unserved_energy_residue_reads_zero_not_negative_zero(self):
        self.run_project(model.default_project())
        for residue in (-1e-15, 1e-15):
            self.panel.last = replace(
                self.panel.last, result=replace(self.panel.last.result, energy_unserved_wh=residue)
            )
            self.panel.baseline = None
            self.panel.redraw()
            self.assertEqual(self.panel.unserved.text(), "0.0 Wh")
        self.panel.baseline = self.panel.last
        self.panel.last = replace(
            self.panel.last, result=replace(self.panel.last.result, energy_unserved_wh=1e-15)
        )
        self.panel.redraw()
        self.assertIn("Unserved +0.0 Wh", self.panel.legend.text())
        self.assertNotIn("-0.0", self.panel.legend.text())

    def test_real_unserved_energy_keeps_its_format(self):
        project = model.default_project()
        project.scenario.fault = "Generator outage"
        self.run_project(project)
        wh = self.panel.last.result.energy_unserved_wh
        self.assertEqual(self.panel.unserved.text(), f"{wh:.1f} Wh")
        self.panel.baseline = self.panel.last
        self.panel.last = replace(
            self.panel.last, result=replace(self.panel.last.result, energy_unserved_wh=wh - 5)
        )
        self.panel.redraw()
        self.assertIn("Unserved -5.0 Wh", self.panel.legend.text())
        # The configuration's hash is for matching a file, so it waits under Sources and method.
        self.assertNotIn(self.panel.last.fingerprint, self.panel.legend.text())
        self.assertIn(f"{self.panel.last.fingerprint} (teal)", self.panel.identity.text())
        self.assertIn(f"{self.panel.last.fingerprint} (amber)", self.panel.identity.text())

    def test_a_run_left_off_the_charge_chart_is_named(self):
        self.run_pair(True, 60, False, 60)
        plot = self.panel.plot
        self.assertEqual(plot.hidden_note(), "Teal run not plotted: no battery connected")
        self.assertIn("· no battery connected", self.panel.legend.text().splitlines()[0])
        self.assertNotIn("no battery", self.panel.legend.text().splitlines()[1])  # amber has one
        chart_rect = plot.chart_rect()
        rect = chart_rect.toRect()
        note_region = QRect(rect.left(), 0, rect.width(), rect.top())
        with_note = plot.grab(note_region).toImage()
        # Hold the chart position fixed so only the warning text changes. Antialiasing can
        # blend every glyph pixel with the background, depending on the platform and font.
        with (
            patch.object(plot, "hidden_note", return_value=""),
            patch.object(plot, "chart_rect", return_value=chart_rect),
        ):
            without_note = plot.grab(note_region).toImage()
        changed_pixels = sum(
            with_note.pixel(x, y) != without_note.pixel(x, y)
            for x in range(with_note.width())
            for y in range(with_note.height())
        )
        self.assertGreater(changed_pixels, 20)
        self.panel.channel.setCurrentText("Bay temperature (°C)")
        self.assertEqual(plot.hidden_note(), "")
        # Without a note its row goes, and the plot rises to just below the y-axis title (SHELL-09).
        self.assertLess(plot.chart_rect().top(), chart_rect.top())

    def test_zero_capacity_battery_is_not_called_disconnected(self):
        project = model.default_project()
        battery = next(p for p in project.components if model.CATALOG[p.kind].role == "storage")
        battery.capacity_wh = 0
        self.run_project(project)
        self.assertEqual(self.panel.final_charge.text(), "N/A")
        self.assertEqual(self.panel.final_charge.toolTip(), "battery capacity is 0 Wh")
        self.assertIn("· battery capacity is 0 Wh", self.panel.legend.text())
        self.panel.channel.setCurrentText("Battery charge (%)")
        self.assertEqual(
            self.panel.plot.hidden_note(), "Teal run not plotted: battery capacity is 0 Wh"
        )

    def test_summary_keeps_charge_with_a_battery(self):
        self.run_project(model.default_project())
        self.assertRegex(self.panel.final_charge.text(), r"^\d+\.\d%$")
        self.assertEqual(self.panel.final_charge.toolTip(), "")

    def test_charge_chart_is_not_drawn_without_a_battery(self):
        self.run_project(model.default_project())
        self.assertGreater(self.teal_pixels("Battery charge (%)"), 0)
        self.run_project(disconnect_storage(model.default_project()))
        self.assertEqual(self.teal_pixels("Battery charge (%)"), 0)
        self.assertGreater(self.teal_pixels("Bay temperature (°C)"), 0)

    def test_baseline_comparison_omits_charge_change(self):
        project = model.default_project()
        self.run_project(project)
        self.panel.pin_run()
        disconnect_storage(project)
        self.panel.run()
        self.assertIn("Charge N/A", self.panel.legend.text())
        self.assertNotIn("-100.0 points", self.panel.legend.text())

    def test_csv_leaves_charge_blank_without_a_battery(self):
        self.run_project(disconnect_storage(model.default_project()))
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "run.csv")
            with patch.object(QFileDialog, "getSaveFileName", return_value=(path, "CSV (*.csv)")):
                self.panel.export_csv()
            with open(path, encoding="utf-8", newline="") as file:
                rows = list(csv.DictReader(file))
        self.assertTrue(rows)
        self.assertTrue(all(row["soc_pct"] == "" for row in rows))
        self.assertTrue(all(row["temp_c"] != "" for row in rows))


class PageTests(unittest.TestCase):
    """The page shows what can be done or read at the moment, and nothing else."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = Experiments()
        self.addCleanup(self.panel.deleteLater)
        self.project = model.default_project()
        self.panel.bind(self.project)

    def test_the_results_replace_the_prompt_at_the_first_run(self):
        panel = self.panel
        results = (
            panel.readings,
            panel.channel,
            panel.plot,
            panel.legend,
            panel.method,
            panel.pin,
            panel.explore,
            panel.export,
            panel.save_snapshot_button,
        )
        self.assertTrue(offered(panel.prompt))
        for widget in (*results, panel.clear, panel.stale, panel.fault_warning):
            self.assertFalse(offered(widget), widget)
        panel.run()
        self.assertFalse(offered(panel.prompt) or offered(panel.stale) or offered(panel.clear))
        for widget in results:
            self.assertTrue(offered(widget), widget)
        panel.pin_run()  # the run is its own baseline now, so pinning it again would do nothing
        self.assertTrue(offered(panel.clear) and not offered(panel.pin))
        panel.run()
        self.assertTrue(offered(panel.clear) and offered(panel.pin))
        panel.clear_baseline()
        self.assertTrue(offered(panel.pin) and not offered(panel.clear))
        panel.bind(model.default_project())  # another aircraft has not been run
        self.assertTrue(offered(panel.prompt) and not offered(panel.plot))

    def test_the_onset_is_asked_for_only_with_a_fault(self):
        panel = self.panel
        self.assertEqual(panel.fault.currentText(), "None")
        self.assertFalse(offered(panel.fault_at))
        panel.fault.setCurrentText("Generator outage")
        self.assertTrue(offered(panel.fault_at))
        panel.fault.setCurrentText("None")
        self.assertFalse(offered(panel.fault_at))
        self.project.scenario.fault = "Generator outage"
        panel.bind(self.project)
        self.assertTrue(offered(panel.fault_at))

    def test_a_changed_configuration_says_that_the_results_are_older(self):
        panel = self.panel
        panel.run()
        self.project.components[0].enabled = False
        panel.redraw()
        self.assertTrue(offered(panel.stale))
        self.assertEqual(
            panel.stale.text(), "The configuration has changed. Run again to update the results."
        )
        panel.run()
        self.assertFalse(offered(panel.stale))

    def test_a_small_change_of_the_peak_has_no_negative_zero(self):
        panel = self.panel
        panel.run()
        panel.pin_run()
        result = panel.last.result
        panel.last = replace(
            panel.last, result=replace(result, peak_temp_c=result.peak_temp_c - 0.01)
        )
        panel.redraw()
        self.assertIn("Peak +0.0 °C", panel.legend.text())


class UserTextTests(unittest.TestCase):
    """Names from shared project files display as text, never as markup (review finding SHELL-17)."""

    NAME = '<h1 style="color:red">Spoofed</h1><img src="wallpaper.png">'

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_systems_legend_shows_project_name_as_text(self):
        panel = Experiments()
        try:
            project = model.default_project()
            project.name = self.NAME
            panel.bind(project)
            panel.run()
            self.assertEqual(panel.legend.textFormat(), Qt.PlainText)
            self.assertIn(self.NAME, panel.legend.text())
        finally:
            panel.deleteLater()

    def test_remove_confirmation_shows_label_as_text(self):
        editor = Editor()
        seen = []

        def answer(box):
            seen.append((box.text(), box.textFormat()))
            return QMessageBox.No

        try:
            project = model.default_project()
            project.components[0].label = self.NAME
            editor.bind(project)
            count = len(project.components)
            with patch.object(QMessageBox, "exec", answer):
                editor.delete()
            self.assertEqual(seen, [(f"Remove {self.NAME} from this aircraft?", Qt.PlainText)])
            self.assertEqual(len(project.components), count)
        finally:
            editor.deleteLater()

    def test_architecture_tooltip_shows_label_as_text(self):
        panel = ArchitecturePanel()
        try:
            project = model.default_project()
            project.components[0].label = self.NAME
            panel.bind(project)
            node = next(node for node in panel.findChildren(_Node) if node.title == self.NAME)
            shown = QTextDocument()
            shown.setHtml(node.toolTip())  # how Qt renders the tooltip
            self.assertEqual(shown.toPlainText().replace("\u2028", "\n").split("\n")[0], self.NAME)
        finally:
            panel.deleteLater()

    def margin_reading(self, margin_w):
        panel = ArchitecturePanel()
        try:
            project = model.default_project()
            budget = replace(model.analyze(project), margin_w=margin_w)
            with patch("aerostudio.architecture.model.analyze", return_value=budget):
                panel.bind(project)
            labels = panel.findChildren(QLabel)
            caption = next(i for i, w in enumerate(labels) if w.text() == "Generation margin")
            return labels[caption + 1].text(), labels[caption + 1].styleSheet()
        finally:
            panel.deleteLater()

    def test_margin_residue_reads_zero_without_sign_or_red(self):
        for residue in (-8.88e-16, 1e-15, -0.4):
            text, style = self.margin_reading(residue)
            self.assertIn(text, ("+0 W", "0 W"), residue)
            self.assertNotIn("-", text)
            self.assertNotIn("#a64b20", style)

    def test_real_margin_keeps_its_sign_and_red_deficit(self):
        text, style = self.margin_reading(-12.0)
        self.assertEqual(text, "-12 W")
        self.assertIn("#a64b20", style)
        text, style = self.margin_reading(35.0)
        self.assertEqual(text, "+35 W")
        self.assertNotIn("#a64b20", style)

    def test_open_failure_quotes_the_file_as_text(self):
        window = Studio()
        seen = []

        def answer(box):
            seen.append((box.text(), box.textFormat()))
            return QMessageBox.Ok

        try:
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "shared.json"
                model.save_project(model.default_project(), path)
                data = json.loads(path.read_text(encoding="utf-8"))
                for part in data["components"][:2]:
                    part["id"] = self.NAME
                path.write_text(json.dumps(data), encoding="utf-8")
                with patch.object(QMessageBox, "exec", answer):
                    window.open_project(path)
            self.assertEqual(
                seen,
                [
                    (
                        f"Component 2 (ID {self.NAME!r}, label 'Backup battery'): Duplicate component ID, "
                        "also used by component 1.",
                        Qt.PlainText,
                    )
                ],
            )
        finally:
            window.deleteLater()


class LateFaultTests(unittest.TestCase):
    """A fault set after the run ends is a warning, and simulate() still runs it (review finding SC-07)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_fault_after_the_run_ends_is_named_as_a_warning(self):
        panel = Experiments()
        try:
            project = model.default_project()
            project.scenario.fault, project.scenario.fault_min = "Generator outage", 1000.0
            nominal = model.simulate(
                replace(project, scenario=replace(project.scenario, fault="None"))
            )
            panel.bind(project)
            self.assertFalse(panel.fault_warning.isHidden())
            self.assertEqual(panel.fault_warning.textFormat(), Qt.PlainText)
            self.assertEqual(
                panel.fault_warning.text(),
                "Generator outage at 1000 min is after the run ends "
                "at 45 min, so it does not happen in this run.",
            )
            self.assertEqual(panel.fault_warning.property("role"), "warning")
            panel.run()
            self.assertEqual(panel.last.result, nominal)
            self.assertIn("Generator outage at 1000 min (after the run ends)", panel.legend.text())
            late = replace(project.scenario)
            for change in (
                lambda: panel.duration.setValue(1000),
                lambda: panel.fault_at.setValue(15),
                lambda: panel.fault.setCurrentText("None"),
            ):
                project.scenario = replace(late)
                panel.bind(project)
                self.assertFalse(panel.fault_warning.isHidden())
                change()
                self.assertTrue(panel.fault_warning.isHidden())
        finally:
            panel.deleteLater()


class EditorNameTests(unittest.TestCase):
    """The component editor takes the names that a project file accepts (review finding SC-07)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_editor_takes_a_non_breaking_space_and_refuses_control_characters(self):
        editor = Editor()
        try:
            project = model.default_project()
            part = project.components[2]
            editor.bind(project, part.id)
            for typed, kept in (
                ("Avionics bay", "Avionics bay"),
                ("Zero​width", "Avionics bay"),
                ("Bell\aname", "Avionics bay"),
                ("   ", "Avionics bay"),
            ):
                with self.subTest(typed=typed):
                    editor.title.setText(typed)
                    editor.write()
                    self.assertEqual(part.label, kept)
                    self.assertEqual(editor.title.text(), kept)
                    self.assertEqual(editor.parts.currentItem().text(), kept)
            model.validate(project)
        finally:
            editor.deleteLater()

    def test_editor_edits_the_override_note(self):
        """A note on where the installed values come from, saved with the project (review finding SC-08)."""
        editor = Editor()
        try:
            project = model.default_project()
            part = project.components[1]
            editor.bind(project, part.id)
            self.assertEqual(
                editor.property_form.labelForField(editor.note).text(), "Source or note"
            )
            self.assertTrue(editor.note.toolTip())
            self.assertEqual(editor.note.maxLength(), 240)
            changes = []
            editor.changed.connect(lambda: changes.append(part.override_note))
            for typed, kept in (
                ("  Datasheet rev. C  ", "Datasheet rev. C"),
                ("Bell\anote", "Datasheet rev. C"),
                ("Bench run, 12 May", "Bench run, 12 May"),
                ("   ", ""),
            ):
                with self.subTest(typed=typed):
                    editor.note.setText(typed)
                    editor.note.editingFinished.emit()
                    self.assertEqual(part.override_note, kept)
                    self.assertEqual(editor.note.text(), kept)
            self.assertEqual(changes, ["Datasheet rev. C", "Bench run, 12 May", ""])
            part.override_note = "Measured on the bench"
            editor.select(project.components[0].id)
            self.assertEqual(editor.note.text(), "")
            editor.select(part.id)
            self.assertEqual(editor.note.text(), "Measured on the bench")
            editor.note.setText("Measured on the bench, 13 May")
            editor.commit_pending()
            self.assertEqual(part.override_note, "Measured on the bench, 13 May")
            self.assertEqual(model.project_data(project)["schema_version"], 3)
        finally:
            editor.deleteLater()


class StaticMarginTests(unittest.TestCase):
    """The Configuration workspace shows the vortex-lattice static margin beside the CG envelope (roadmap 4.2)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_configuration_shows_the_static_margin_and_updates_it(self):
        editor = Editor()
        self.addCleanup(editor.deleteLater)
        editor.bind(model.Project("Static margin", []))
        neutral = stability.airframe().neutral_point_m
        mac = stability.airframe_wing().mac_m

        def shown(cg_m):
            return f"Static margin {round(100 * (neutral - cg_m) / mac, 1):+.1f} % MAC"

        self.assertIn(shown(model.AIRFRAME_CG_M), editor.static_margin.text())
        self.assertIn(f"neutral point {neutral:.3f} m", editor.static_margin.text())
        self.assertTrue(editor.stability_warning.isHidden())
        self.assertIn(editor.static_margin.text(), editor.cg_envelope.accessibleDescription())
        self.assertAlmostEqual(editor.cg_envelope.neutral_point_m, neutral)

        editor.install_component("sensor")
        editor.mass.setValue(345)
        # Put the loaded CG just ahead of the neutral point: a positive margin under 5 % MAC.
        editor.station.setValue(
            round(((neutral - 0.02 * mac) * 1035 - 690 * model.AIRFRAME_CG_M) / 345, 2)
        )
        cg = model.mass_properties(editor.project).cg_m
        self.assertTrue(0 < stability.static_margin(cg) < 0.05)
        self.assertIn(shown(cg), editor.static_margin.text())
        self.assertFalse(editor.stability_warning.isHidden())
        self.assertTrue(
            editor.stability_warning.text().startswith("Warning: static margin below 5 % MAC")
        )

        editor.station.setValue(model.AIRFRAME_LENGTH_M)
        cg = model.mass_properties(editor.project).cg_m
        self.assertLess(stability.static_margin(cg), 0)
        self.assertIn(shown(cg), editor.static_margin.text())
        self.assertTrue(editor.stability_warning.text().startswith("Error: negative static margin"))
        self.assertIn(editor.stability_warning.text(), editor.cg_envelope.accessibleDescription())

        editor.station.setValue(model.AIRFRAME_CG_M)
        self.assertTrue(editor.stability_warning.isHidden())


if __name__ == "__main__":
    unittest.main()
