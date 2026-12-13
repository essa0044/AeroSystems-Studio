import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog

from aerostudio import model
from aerostudio.study_panel import StudyPanel

UNEXPECTED = "An unexpected solver error occurred."


class StudyPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.project = model.default_project()
        self.panel = StudyPanel()
        self.panel.bind(self.project)
        self.panel.resize(840,600)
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
        self.assertIsNotNone(self.panel.study,self.panel.status.text())

    def run_matrix(self, temps, onsets):
        self.panel.temps.setText(temps)
        self.panel.onsets.setText(onsets)
        self.panel.run_button.click()
        self.wait_for_study()
        return self.panel.study

    def test_run_change_inputs_import_measurements_and_export_frozen_results(self):
        p = self.panel
        p.temps.setText("20, 30")
        p.onsets.setText("0, 5")
        p.run_button.click()
        self.project.name = "Changed while running"
        p.temps.setText("35")
        self.wait_for_study()
        self.assertEqual(p.table.rowCount(),4)
        self.assertIn("changed",p.status.text().lower())
        self.assertNotEqual(p.study.aircraft.name, self.project.name)
        self.assertEqual(p.study.recipe.ambient_c, (20, 30))
        p.table.setCurrentCell(2,0)
        self.assertEqual(p.plot.index,2)
        case = p.study.cases[2]
        with tempfile.TemporaryDirectory() as folder:
            trace = Path(folder)/"sensors.csv"
            observed = case.run.samples[:2]
            trace.write_text("time_min,temp_c\n" + "".join(f"{r.time_min},{r.temp_c-2}\n" for r in observed),
                             encoding="utf-8")
            with patch.object(QFileDialog,"getOpenFileName",return_value=(str(trace),"")):
                p.import_btn.click()
            self.assertAlmostEqual(p.match.rmse, 2)
            self.assertAlmostEqual(p.match.bias, 2)
            target = Path(folder)/"class-study.zip"
            with patch.object(QFileDialog,"getSaveFileName",return_value=(str(target),"")):
                p.export.click()
            with zipfile.ZipFile(target) as z:
                self.assertEqual(json.loads(z.read("comparison.json"))["case"], case.key)
                self.assertEqual(json.loads(z.read("study.json"))["recipe"]["ambient_c"], [20,30])
            p.channel.setCurrentIndex(p.channel.findData("soc_pct"))
            self.assertIsNone(p.match)
            p.channel.setCurrentIndex(p.channel.findData("temp_c"))
            self.assertAlmostEqual(p.match.bias,2)
            p.clear.click()
            self.assertIsNone(p.trace)

    def test_imports_a_tab_separated_unicode_text_trace(self):
        p = self.panel
        p.temps.setText("20")
        p.onsets.setText("5")
        p.run_button.click()
        self.wait_for_study()
        p.table.setCurrentCell(0, 0)
        samples = p.study.cases[0].run.samples[:3]
        with tempfile.TemporaryDirectory() as folder:
            trace = Path(folder)/"logger.txt"
            rows = "".join(f"{s.time_min}\t{s.temp_c - 2}\r\n" for s in samples)
            trace.write_bytes(("# bay logger\r\ntime_min\ttemp_c\r\n" + rows).encode("utf-16"))
            # A failed import would otherwise wait on a modal warning.
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(trace), "")) as dialog, \
                    patch("aerostudio.study_panel.warn") as warned:
                p.import_btn.click()
        self.assertFalse(warned.called, warned.call_args)
        self.assertIn("*.txt", dialog.call_args.args[3])
        self.assertAlmostEqual(p.match.bias, 2)

    def test_no_battery_and_duration_boundary_in_results(self):
        for part in self.project.components:
            if part.kind=="battery":
                part.enabled = False
        p = self.panel
        p.temps.setText("20")
        p.onsets.setText(str(self.project.scenario.duration_min))
        p.run_button.click()
        self.wait_for_study()
        self.assertEqual(p.table.item(0,4).text(),"N/A")
        self.assertEqual(p.study.cases[0].run.energy_unserved_wh,0)
        p.channel.setCurrentIndex(p.channel.findData("soc_pct"))
        self.assertIn("N/A",p.notes.text())

    def test_an_unexpected_worker_error_frees_the_panel_and_logs_the_traceback(self):
        # Review finding SHELL-15: the worker caught only ValueError and ArithmeticError, so a KeyError left the job
        # set, Run disabled and "Running the case matrix…" on screen, with the traceback only on stderr.
        p = self.panel
        previous = self.run_matrix("20, 30", "5")
        with patch("aerostudio.study_panel.run_study", side_effect=KeyError("ambient_c")), \
                self.assertLogs("aerostudio.study_panel", "ERROR") as logged:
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
