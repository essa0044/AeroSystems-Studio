import logging
import os
import sys
import unittest
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRunnable, Qt, QThreadPool, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QTextEdit

from aerostudio import crashes, flight_panel, prediction_panel, study_panel, uncertainty_panel
from tests.test_prediction_panel import make_record


class CrashHandlerTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, sys, "excepthook", sys.excepthook)
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log_dir = Path(tmp.name) / "AeroSystems Studio"
        self.log_path = self.log_dir / "crash.log"

    def trigger(self):
        try:
            raise RuntimeError("Unexpected <failure>")
        except RuntimeError:
            sys.excepthook(*sys.exc_info())

    def test_headless_exception_records_traceback_and_reports_location(self):
        with (
            patch.object(crashes, "_log_directory", return_value=self.log_dir),
            patch.object(crashes.QApplication, "instance", return_value=None),
            patch.object(sys, "excepthook") as previous,
            patch.object(sys, "stderr", new_callable=StringIO) as stderr,
        ):
            crashes.install_crash_handler()
            self.trigger()

        log = self.log_path.read_text(encoding="utf-8")
        self.assertIn("AeroSystems Studio", log)
        self.assertIn("OS", log)
        self.assertIn("Traceback (most recent call last)", log)
        self.assertIn("RuntimeError: Unexpected <failure>", log)
        self.assertIn(str(self.log_path), stderr.getvalue())
        previous.assert_called_once()

    def test_log_write_failure_preserves_traceback_on_stderr(self):
        self.log_dir.write_text("obstruction", encoding="utf-8")
        with (
            patch.object(crashes, "_log_directory", return_value=self.log_dir),
            patch.object(crashes.QApplication, "instance", return_value=None),
            patch.object(sys, "excepthook") as previous,
            patch.object(sys, "stderr", new_callable=StringIO) as stderr,
        ):
            crashes.install_crash_handler()
            self.trigger()

        self.assertIn("Could not write the crash log", stderr.getvalue())
        self.assertIs(previous.call_args.args[0], RuntimeError)

    def test_log_rotates_and_keeps_each_file_within_its_byte_limit(self):
        self.log_dir.mkdir()
        original_log = b"previous crash\n" * 35
        self.log_path.write_bytes(original_log)
        with (
            patch.object(crashes, "_log_directory", return_value=self.log_dir),
            patch.object(crashes, "_LOG_LIMIT", 512),
        ):
            crashes._write_crash_log("x" * 1000 + "\nRuntimeError: last line\n")

        self.assertEqual(self.log_path.with_suffix(".log.1").read_bytes(), original_log)
        self.assertLessEqual(self.log_path.stat().st_size, 512)
        self.assertIn("RuntimeError: last line", self.log_path.read_text(encoding="utf-8"))

    def test_worker_thread_reports_without_opening_a_qt_dialog(self):
        app = QApplication.instance() or QApplication([])

        class Worker(QRunnable):
            def run(self):
                raise RuntimeError("Unexpected worker failure")

        with (
            patch.object(crashes, "_log_directory", return_value=self.log_dir),
            patch.object(crashes.QApplication, "platformName", return_value="desktop"),
            patch.object(crashes, "_show_crash_dialog") as dialog,
            patch.object(sys, "excepthook") as previous,
            patch.object(sys, "stderr", new_callable=StringIO),
        ):
            crashes.install_crash_handler()
            pool = QThreadPool()
            pool.start(Worker())
            pool.waitForDone()

        self.assertIs(QApplication.instance(), app)
        self.assertIn("Unexpected worker failure", self.log_path.read_text(encoding="utf-8"))
        dialog.assert_not_called()
        previous.assert_called_once()

    def test_keyboard_interrupt_reaches_original_hook_without_logging(self):
        with (
            patch.object(crashes, "_log_directory", return_value=self.log_dir),
            patch.object(sys, "excepthook") as previous,
        ):
            crashes.install_crash_handler()
            try:
                raise KeyboardInterrupt
            except KeyboardInterrupt:
                sys.excepthook(*sys.exc_info())

        self.assertFalse(self.log_path.exists())
        self.assertIs(previous.call_args.args[0], KeyboardInterrupt)

    def test_qt_slot_exception_shows_plain_text_log_and_traceback(self):
        app = QApplication.instance() or QApplication([])
        observed = {}

        def inspect_dialog():
            dialog = app.activeModalWidget()
            if isinstance(dialog, QMessageBox):
                observed["format"] = dialog.textFormat()
                observed["location"] = dialog.informativeText()
                observed["traceback"] = dialog.detailedText()
                details = dialog.findChild(QTextEdit)
                if details is not None:
                    details.selectAll()
                    observed["selection"] = details.textCursor().selectedText()
                    # Check Qt's Copy action and shortcut without changing the system clipboard.
                    menu = details.createStandardContextMenu()
                    for action in menu.actions():
                        if action.objectName() == "edit-copy":
                            observed["copy_enabled"] = action.isEnabled()
                            observed["copy_shortcut"] = action.text().partition("\t")[2]
                dialog.accept()

        def fail_in_slot():
            QTimer.singleShot(0, inspect_dialog)
            raise RuntimeError("Unexpected <failure>")

        with (
            patch.object(crashes, "_log_directory", return_value=self.log_dir),
            patch.object(crashes.QApplication, "platformName", return_value="desktop"),
            patch.object(sys, "excepthook") as previous,
            patch.object(sys, "stderr", new_callable=StringIO),
        ):
            crashes.install_crash_handler()
            QTimer.singleShot(0, fail_in_slot)
            app.processEvents()

        self.assertEqual(observed["format"], Qt.TextFormat.PlainText)
        self.assertIn(str(self.log_path), observed["location"])
        self.assertIn("RuntimeError: Unexpected <failure>", observed["traceback"])
        self.assertIn("RuntimeError: Unexpected <failure>", observed["selection"])
        self.assertTrue(observed["copy_enabled"])
        self.assertTrue(observed["copy_shortcut"])
        previous.assert_called_once()


class WorkerLogTests(unittest.TestCase):
    """Worker failures reach the crash log, which the windowed Windows build keeps (SHELL-15)."""

    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log_path = Path(tmp.name) / "AeroSystems Studio" / "crash.log"
        directory = patch.object(crashes, "_log_directory", return_value=self.log_path.parent)
        directory.start()
        self.addCleanup(directory.stop)
        stderr = patch.object(sys, "stderr", new_callable=StringIO)
        self.stderr = stderr.start()
        self.addCleanup(stderr.stop)
        self.handler = crashes.install_log_handler()
        self.addCleanup(logging.getLogger("aerostudio").removeHandler, self.handler)

    def test_errors_logged_with_a_traceback_reach_the_crash_log_once(self):
        self.assertIs(crashes.install_log_handler(), self.handler)
        self.assertEqual(
            [type(h) for h in logging.getLogger("aerostudio").handlers], [type(self.handler)]
        )
        log = logging.getLogger("aerostudio.study_panel")
        log.error("An error without a traceback")
        try:
            raise KeyError("ambient_c")
        except KeyError:
            log.warning("A warning with a traceback", exc_info=True)
            log.exception("Trade-study worker failed")

        text = self.log_path.read_text(encoding="utf-8")
        self.assertEqual(text.count("Traceback (most recent call last)"), 1)
        self.assertIn("aerostudio.study_panel: Trade-study worker failed", text)
        self.assertIn("KeyError: 'ambient_c'", text)
        self.assertNotIn("A warning", text)
        # A console run still shows every record, as logging's last-resort handler did.
        self.assertIn("An error without a traceback", self.stderr.getvalue())
        self.assertIn(str(self.log_path), self.stderr.getvalue())

    def test_unexpected_worker_failures_say_where_the_traceback_was_saved(self):
        messages = []
        jobs = (
            ("aerostudio.study_panel.run_study", study_panel._Job(None, None, 1)),
            (
                "aerostudio.uncertainty_panel.run_uncertainty",
                uncertainty_panel._Job(1, None, (8, 1, 1.0)),
            ),
            ("aerostudio.predictions.rerun", prediction_panel._Rerun(1, None)),
        )
        pool = QThreadPool()
        for target, job in jobs:
            job.signals.done.connect(lambda serial, result, error: messages.append(error))
            with patch(target, side_effect=KeyError("ambient_c")):
                pool.start(job)
                pool.waitForDone()
        self.app.processEvents()

        expected = (
            f"An unexpected solver error occurred. Crash log saved locally to {self.log_path}."
        )
        self.assertEqual(messages, [expected] * 3)
        self.assertEqual(
            self.log_path.read_text(encoding="utf-8").count("KeyError: 'ambient_c'"), 3
        )

    def test_a_failed_reproduction_check_says_where_the_traceback_was_saved(self):
        panel = prediction_panel.PredictionPanel()
        self.addCleanup(panel.deleteLater)
        record = make_record(self.log_path.parents[1] / "prediction.json", samples=8)
        with patch("aerostudio.predictions.reproduction_plan", side_effect=KeyError("seed")):
            self.assertTrue(panel.open_record(record))
        for text in (panel.reproduction, panel.warning):
            self.assertEqual(
                text.text(),
                "Studio could not check whether this prediction reproduces. "
                f"Crash log saved locally to {self.log_path}.",
            )
        self.assertIn("KeyError: 'seed'", self.log_path.read_text(encoding="utf-8"))

    def test_flight_worker_logs_an_unexpected_failure_and_keeps_its_message(self):
        failures = []
        job = flight_panel._FlightJob(None)
        job.signals.failed.connect(failures.append)
        for error in (
            KeyError("pitch_deg"),
            ValueError("Choose a whole number of seconds between 15 and 90."),
        ):
            with patch("aerostudio.flight_panel.run_flight", side_effect=error):
                job.run()

        self.assertEqual(
            failures, ["'pitch_deg'", "Choose a whole number of seconds between 15 and 90."]
        )
        log = self.log_path.read_text(encoding="utf-8")
        self.assertIn("aerostudio.flight_panel: Trainer flight worker failed", log)
        self.assertIn("KeyError: 'pitch_deg'", log)
        self.assertNotIn("ValueError", log)
