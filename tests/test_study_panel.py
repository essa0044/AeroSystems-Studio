import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QLocale, QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QSplitter

from aerostudio import model
from aerostudio.study_panel import StudyPanel
from tests.test_page import offered

UNEXPECTED = "An unexpected solver error occurred."


def whole_rows(table):
    """Rows the table shows in full, from the top of its viewport."""
    height = table.viewport().height()
    return sum(
        table.rowViewportPosition(row) + table.rowHeight(row) <= height
        for row in range(table.rowCount())
    )


class StudyPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.project = model.default_project()
        self.panel = StudyPanel()
        self.panel.bind(self.project)
        self.panel.resize(840, 600)
        self.panel.show()

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def wait_for_job(self):
        loop = QEventLoop()
        check = QTimer()
        check.timeout.connect(lambda: loop.quit() if self.panel.job is None else None)
        check.start(5)
        timeout = QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        timeout.start(10000)
        if self.panel.job is not None:
            loop.exec()
        # A failure's traceback keeps this frame; a running timer in it could later be deleted from another thread.
        check.stop()
        timeout.stop()
        self.assertIsNone(self.panel.job, self.panel.status.text())

    def wait_for_study(self):
        self.wait_for_job()
        self.assertIsNotNone(self.panel.study, self.panel.status.text())

    def run_matrix(self, temps, onsets):
        self.panel.temps.setText(temps)
        self.panel.onsets.setText(onsets)
        self.panel.run_button.click()
        self.wait_for_study()
        return self.panel.study

    def click_heading(self, column):
        header = self.panel.table.horizontalHeader()
        x = header.sectionViewportPosition(column) + header.sectionSize(column) // 2
        QTest.mouseClick(
            header.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(x, header.height() // 2),
        )

    def keys(self):
        return [self.panel.table.item(row, 0).text() for row in range(self.panel.table.rowCount())]

    def test_the_plan_says_how_many_runs_the_lists_make(self):
        p = self.panel
        self.assertEqual(p.plan.text(), "9 runs of 45 min, one for every combination.")
        p.temps.setText("20")
        p.onsets.setText("5")
        self.assertEqual(p.plan.text(), "1 run of 45 min, one for every combination.")
        for unfinished in ("20,", "warm"):
            p.temps.setText(unfinished)
            self.assertEqual(p.plan.text(), "One run of 45 min for every combination.")
        self.project.scenario.duration_min = 30
        p.refresh_status()
        self.assertIn("of 30 min", p.plan.text())

    def test_without_a_fault_there_are_no_onsets_to_fill_in(self):
        p = self.panel
        self.assertEqual(p.fault.currentText(), "Generator outage")
        self.assertTrue(offered(p.onsets))
        p.fault.setCurrentText("None")
        self.assertFalse(offered(p.onsets))
        self.assertEqual(p.plan.text(), "3 runs of 45 min, one for every combination.")

    def test_the_cases_replace_the_prompt_when_the_study_has_run(self):
        p = self.panel
        results = (p.table, p.channel, p.plot, p.notes, p.inspect, p.export, p.import_btn)
        self.assertEqual(
            p.summary.text(), "Run the study to compare its cases in a table and a chart."
        )
        for widget in (*results, p.clear, p.status):
            self.assertFalse(offered(widget), widget)
        study = self.run_matrix("20, 30", "5")
        self.assertEqual(p.summary.text(), f"2 cases of {self.project.name}")
        self.assertIn(study.fingerprint, p.summary.toolTip())
        for widget in results:
            self.assertTrue(offered(widget), widget)
        self.assertFalse(offered(p.clear) or offered(p.status))
        self.run_matrix("20", "5")
        self.assertTrue(p.summary.text().startswith(f"1 case of {self.project.name}"))
        p.bind(model.default_project())  # another aircraft has no study yet
        for widget in results:
            self.assertFalse(offered(widget), widget)

    def test_run_change_inputs_import_measurements_and_export_frozen_results(self):
        p = self.panel
        p.temps.setText("20, 30")
        p.onsets.setText("0, 5")
        p.run_button.click()
        self.project.name = "Changed while running"
        p.temps.setText("35")
        self.wait_for_study()
        self.assertEqual(p.table.rowCount(), 4)
        self.assertIn("changed", p.status.text().lower())
        self.assertNotEqual(p.study.aircraft.name, self.project.name)
        self.assertEqual(p.study.recipe.ambient_c, (20, 30))
        p.table.setCurrentCell(2, 0)
        self.assertEqual(p.plot.index, 2)
        case = p.study.cases[2]
        with tempfile.TemporaryDirectory() as folder:
            trace = Path(folder) / "sensors.csv"
            observed = case.run.samples[:2]
            trace.write_text(
                "time_min,temp_c\n" + "".join(f"{r.time_min},{r.temp_c - 2}\n" for r in observed),
                encoding="utf-8",
            )
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(trace), "")):
                p.import_btn.click()
            self.assertAlmostEqual(p.match.rmse, 2)
            self.assertAlmostEqual(p.match.bias, 2)
            self.assertTrue(offered(p.clear))
            target = Path(folder) / "class-study.zip"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                p.export.click()
            with zipfile.ZipFile(target) as z:
                self.assertEqual(json.loads(z.read("comparison.json"))["case"], case.key)
                self.assertEqual(json.loads(z.read("study.json"))["recipe"]["ambient_c"], [20, 30])
            p.channel.setCurrentIndex(p.channel.findData("soc_pct"))
            self.assertIsNone(p.match)
            p.channel.setCurrentIndex(p.channel.findData("temp_c"))
            self.assertAlmostEqual(p.match.bias, 2)
            p.clear.click()
            self.assertIsNone(p.trace)
            self.assertFalse(offered(p.clear))

    def test_a_comma_that_may_be_a_decimal_mark_is_asked_about(self):
        p = self.panel
        p.setLocale(QLocale(QLocale.Language.German))
        for temps, onsets, name in (
            ("12,5, 20", "0, 5", "Ambient cases"),
            ("20, 30", "2,5", "Onsets"),
        ):
            with self.subTest(name):
                p.temps.setText(temps)
                p.onsets.setText(onsets)
                p.run_button.click()
                self.assertIsNone(p.job)
                self.assertRegex(
                    p.status.text(), rf"{name}: \d+,5 can mean \d+\.5 or the two values"
                )
        p.fault.setCurrentText("None")  # the onsets are not used
        p.temps.setText("12.5, 20")
        p.run_button.click()
        self.wait_for_study()
        self.assertEqual(p.study.recipe.ambient_c, (12.5, 20))
        p.temps.setText("warm")
        p.run_button.click()
        self.assertIn("with a point, such as 12.5, 20", p.status.text())

    def test_imports_a_tab_separated_unicode_text_trace(self):
        p = self.panel
        p.temps.setText("20")
        p.onsets.setText("5")
        p.run_button.click()
        self.wait_for_study()
        p.table.setCurrentCell(0, 0)
        samples = p.study.cases[0].run.samples[:3]
        with tempfile.TemporaryDirectory() as folder:
            trace = Path(folder) / "logger.txt"
            rows = "".join(f"{s.time_min}\t{s.temp_c - 2}\r\n" for s in samples)
            trace.write_bytes(("# bay logger\r\ntime_min\ttemp_c\r\n" + rows).encode("utf-16"))
            # A failed import would otherwise wait on a modal warning.
            with (
                patch.object(
                    QFileDialog, "getOpenFileName", return_value=(str(trace), "")
                ) as dialog,
                patch("aerostudio.study_panel.warn") as warned,
            ):
                p.import_btn.click()
        self.assertFalse(warned.called, warned.call_args)
        self.assertIn("*.txt", dialog.call_args.args[3])
        self.assertAlmostEqual(p.match.bias, 2)

    def test_no_battery_and_duration_boundary_in_results(self):
        for part in self.project.components:
            if part.kind == "battery":
                part.enabled = False
        p = self.panel
        p.temps.setText("20")
        p.onsets.setText(str(self.project.scenario.duration_min))
        p.run_button.click()
        self.wait_for_study()
        self.assertEqual(p.table.item(0, 4).text(), "N/A")
        self.assertEqual(p.study.cases[0].run.energy_unserved_wh, 0)
        p.channel.setCurrentIndex(p.channel.findData("soc_pct"))
        self.assertIn("N/A", p.notes.text())

    def test_an_unexpected_worker_error_frees_the_panel_and_logs_the_traceback(self):
        # Review finding SHELL-15: the worker caught only ValueError and ArithmeticError, so a KeyError left the job
        # set, Run disabled and "Running the case matrix…" on screen, with the traceback only on stderr.
        p = self.panel
        previous = self.run_matrix("20, 30", "5")
        with (
            patch("aerostudio.study_panel.run_study", side_effect=KeyError("ambient_c")),
            self.assertLogs("aerostudio.study_panel", "ERROR") as logged,
        ):
            p.run_button.click()
            self.wait_for_job()
        self.assertIs(logged.records[0].exc_info[0], KeyError)
        self.assertTrue(p.run_button.isEnabled())
        self.assertEqual(p.status.text(), UNEXPECTED + " Previous results remain displayed.")
        self.assertIs(p.study, previous)
        p.table.setCurrentCell(1, 0)
        self.assertEqual(p.plot.index, 1)  # the table still drives the chart
        self.assertEqual(len(self.run_matrix("25", "5").cases), 1)  # and the next run goes ahead

    def test_a_failure_without_a_message_still_frees_the_panel(self):
        # SHELL-15: a failure is a missing result, whatever its message says. An empty one was taken for a success.
        p = self.panel
        with patch("aerostudio.study_panel.run_study", side_effect=ValueError()):
            p.run_button.click()
            self.wait_for_job()
        self.assertEqual(p.status.text(), UNEXPECTED)
        self.assertIsNone(p.study)
        self.assertTrue(p.run_button.isEnabled())
        self.assertFalse(p.table.signalsBlocked())

    def test_a_64_case_study_gets_a_resizable_share_of_the_page(self):
        # Review finding SHELL-20: setMaximumHeight(165) showed about four of up to 64 rows.
        p = self.panel
        p.resize(1100, 760)
        study = self.run_matrix("-30, -20, -10, 0, 10, 20, 30, 40", "0, 5, 10, 15, 20, 25, 30, 35")
        self.assertEqual(len(study.cases), 64)
        table = p.table
        split = table.parentWidget()
        self.assertIsInstance(split, QSplitter)
        self.assertEqual(split.orientation(), Qt.Orientation.Vertical)
        self.assertTrue(split.isAncestorOf(p.plot))
        self.assertFalse(split.childrenCollapsible())
        self.app.processEvents()
        shown = whole_rows(table)
        self.assertGreaterEqual(shown, 8)
        split.setSizes([sum(split.sizes()), 0])  # the handle dragged down as far as it goes
        self.app.processEvents()
        self.assertGreater(whole_rows(table), shown)
        self.assertEqual(p.plot.height(), p.plot.minimumHeight())  # the chart keeps its minimum
        split.setSizes([0, sum(split.sizes())])  # and up
        self.app.processEvents()
        self.assertEqual(table.height(), table.minimumHeight())
        self.assertGreater(p.plot.height(), p.plot.minimumHeight())

    def test_numbers_are_right_aligned(self):
        p = self.panel
        self.run_matrix("20", "5")
        for column in range(p.table.columnCount()):
            with self.subTest(column=p.table.horizontalHeaderItem(column).text()):
                aligned = Qt.AlignmentFlag(p.table.item(0, column).textAlignment())
                self.assertEqual(bool(aligned & Qt.AlignmentFlag.AlignRight), column > 0)

    def test_sorting_orders_values_by_number_and_rows_keep_their_case(self):
        # Review finding SHELL-20: the table could not be sorted, and every action took the row number as the case.
        p = self.panel
        study = self.run_matrix("30, -10, 5, 0", "0, 20")
        self.assertEqual(
            self.keys(), [c.key for c in study.cases]
        )  # run order until a heading is clicked
        text = {
            p.table.item(row, 0).text(): [p.table.item(row, column).text() for column in range(6)]
            for row in range(len(study.cases))
        }

        def ordered(value, reverse=False):
            return [c.key for c in sorted(study.cases, key=value, reverse=reverse)]

        coldest = ordered(lambda c: c.scenario.ambient_c)
        hottest = ordered(lambda c: c.run.peak_temp_c, reverse=True)
        # Guards: coldest first is not the run order, and as text "30 °C" would sort before "5 °C" and "5.5 °C"
        # before "45.5 °C".
        self.assertNotEqual(coldest, self.keys())
        self.assertNotEqual(coldest, sorted(text, key=lambda key: text[key][1]))
        self.assertNotEqual(hottest, sorted(text, key=lambda key: text[key][3], reverse=True))
        self.click_heading(1)
        self.assertEqual(self.keys(), coldest)
        self.click_heading(3)
        self.assertEqual(
            self.keys(), ordered(lambda c: c.run.peak_temp_c)
        )  # a new heading sorts up first
        self.click_heading(3)  # and a second click reverses it
        self.assertEqual(self.keys(), hottest)

        p.table.setCurrentCell(0, 0)
        case = next(c for c in study.cases if c.key == hottest[0])
        self.assertEqual(p.plot.index, study.cases.index(case))
        self.assertTrue(p.notes.text().startswith(f"{case.key} in teal"), p.notes.text())
        with patch("aerostudio.study_panel.ModelInspector") as inspector:
            p.inspect.click()
        self.assertIs(inspector.call_args.kwargs["run"], case.run)
        self.assertIs(inspector.call_args.args[0].scenario, case.scenario)
        with tempfile.TemporaryDirectory() as folder:
            trace = Path(folder) / "sensors.csv"
            rows = "".join(f"{s.time_min},{s.temp_c - 1}\n" for s in case.run.samples[:3])
            trace.write_text("time_min,temp_c\n" + rows, encoding="utf-8")
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(trace), "")):
                p.import_btn.click()
            self.assertAlmostEqual(
                p.match.bias, 1
            )  # matched against the selected case, not the first one
            target = Path(folder) / "sorted.zip"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                p.export.click()
            with zipfile.ZipFile(target) as z:
                self.assertEqual(json.loads(z.read("comparison.json"))["case"], case.key)

        rerun = self.run_matrix("-10, 5, 30, 0", "0")  # a new study keeps the reader's order
        by_peak = sorted(rerun.cases, key=lambda c: c.run.peak_temp_c, reverse=True)
        self.assertEqual(self.keys(), [c.key for c in by_peak])
        self.assertEqual(p.table.currentRow(), 0)
        self.assertEqual(p.plot.index, rerun.cases.index(by_peak[0]))  # C03, the 30 °C case
        self.click_heading(0)  # Case sorts up first too, which restores the run order
        self.assertEqual(self.keys(), [c.key for c in rerun.cases])
