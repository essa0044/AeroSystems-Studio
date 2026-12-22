"""Record, open, attach and copy prediction records through the desktop panels (roadmap 3.1)."""

import hashlib
import json
import os
import tempfile
import tracemalloc
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QLocale, QThreadPool, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QLabel, QPushButton

from aerostudio import model, predictions, uncertainty
from aerostudio.prediction_panel import AttachMeasurementDialog, PredictionPanel
from aerostudio.uncertainty_panel import RecordPredictionDialog, UncertaintyPanel
from aerostudio.window import Studio
from tests.test_page import offered, tab_traps

OUTAGE = Path(__file__).resolve().parents[1] / "examples" / "survey-generator-outage.json"


def wait_until(condition, timeout_ms=20000):
    loop = QEventLoop()
    check = QTimer()
    check.timeout.connect(lambda: loop.quit() if condition() else None)
    check.start(5)
    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(loop.quit)
    timeout.start(timeout_ms)
    if not condition():
        loop.exec()
    check.stop()
    return condition()


def make_record(path, project=None, samples=64):
    project = project or model.load_project(OUTAGE)
    result = uncertainty.run_uncertainty(project, samples=samples, seed=57, scale=1.0)
    prediction = predictions.build_prediction(project, result, "Capacity sets the time to empty.")
    predictions.save_record(predictions.new_record(prediction), path)
    return path


class Dialogs:
    """Run a function on each dialog in place of its modal loop, and keep the dialogs shown.

    PySide's exec() is a built-in method, so a patch must be a plain function to receive the dialog.
    A failed check inside the function happens in a Qt slot, which would only print it, so it is
    raised again when the block ends.
    """

    def __init__(self, cls, behaviour=lambda dialog: QDialog.DialogCode.Rejected):
        self.shown, self.errors = [], []

        def run(dialog):
            self.shown.append(dialog)
            try:
                return behaviour(dialog)
            except Exception as error:
                self.errors.append(error)
                return QDialog.DialogCode.Rejected

        self._patch = patch.object(cls, "exec", run)

    def __enter__(self):
        self._patch.__enter__()
        return self

    def __exit__(self, *details):
        self._patch.__exit__(*details)
        if self.errors and details[0] is None:
            raise self.errors[0]


def attach_with(outcome="time_to_empty_min", value="37.5", note="Bench discharge at 390 W."):
    def fill(dialog):
        dialog.outcome.setCurrentIndex(dialog.outcome.findData(outcome))
        dialog.value.setText(value)
        dialog.method.setPlainText(note)
        dialog.attach_button.click()
        return dialog.result()

    return fill


class PanelTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def show(self, panel):
        panel.resize(900, 700)
        panel.show()
        self.addCleanup(self.app.processEvents)
        self.addCleanup(panel.deleteLater)
        self.addCleanup(panel.close)
        # Let any reproduction finish before the panel and its folder are removed.
        self.addCleanup(lambda: wait_until(lambda: panel.job is None))
        return panel


class RecordPredictionTests(PanelTestCase):
    def setUp(self):
        super().setUp()
        self.panel = self.show(UncertaintyPanel())
        self.panel.bind(model.load_project(OUTAGE))
        self.panel.seed.setValue(57)
        self.panel.samples.setValue(64)
        self.saved = []
        self.panel.prediction_saved.connect(self.saved.append)

    def run_ensemble(self):
        self.panel.run_button.click()
        self.assertTrue(wait_until(lambda: self.panel.job is None))
        self.assertIsNotNone(self.panel.result)

    def test_recording_needs_a_current_ensemble(self):
        record = self.panel.record_button
        self.assertEqual((record.text(), record.isEnabled()), ("Record prediction…", False))
        self.assertFalse(offered(record))
        self.run_ensemble()
        self.assertTrue(offered(record) and record.isEnabled())
        self.panel.seed.setValue(58)
        self.assertFalse(record.isEnabled())
        self.assertIn("Run the ensemble again", record.toolTip())
        self.panel.seed.setValue(57)
        self.assertTrue(record.isEnabled())
        self.panel.project.scenario.duration_min = 50
        self.panel.refresh_status()
        self.assertFalse(record.isEnabled())
        with Dialogs(RecordPredictionDialog) as dialogs:
            self.panel.record_prediction()
        self.assertEqual(dialogs.shown, [])

    def test_saving_freezes_the_displayed_run_and_announces_the_file(self):
        self.run_ensemble()
        target = self.directory / "outage-prediction.json"

        def save(dialog):
            self.assertEqual(dialog.hypothesis.accessibleName(), "Hypothesis")
            self.assertEqual(dialog.save_button.text(), "Save prediction…")
            dialog.hypothesis.setPlainText("  Battery capacity sets the time to empty.\n")
            with patch.object(
                QFileDialog, "getSaveFileName", return_value=(str(target), "")
            ) as chosen:
                dialog.save_button.click()
            self.assertEqual(chosen.call_args.args[3], "Prediction record (*.json)")
            return dialog.result()

        with Dialogs(RecordPredictionDialog, save):
            self.panel.record_button.click()
        self.assertEqual(self.saved, [str(target)])
        record = predictions.load_record(target)
        self.assertTrue(record.verified)
        prediction = record.prediction
        self.assertEqual(prediction["method"], {"samples": 64, "seed": 57, "spread": 1.0})
        self.assertEqual(prediction["hypothesis"], "Battery capacity sets the time to empty.")
        self.assertEqual(model.project_from_data(prediction["aircraft"]), self.panel.project)
        for key, outcome in self.panel.result.outcomes.items():
            self.assertEqual(
                [prediction["outcomes"][key][name] for name in ("p05", "p50", "p95", "observed")],
                [outcome.p05, outcome.p50, outcome.p95, outcome.observed],
            )

    def test_dialog_summarises_the_prediction_in_its_units(self):
        self.run_ensemble()
        dialog = RecordPredictionDialog(self.panel._result_project, self.panel.result, self.panel)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(tab_traps(dialog), [])
        texts = [widget.text() for widget in dialog.findChildren(QLabel)]
        summary = next(text for text in texts if "samples · seed" in text)
        observed = self.panel.result.outcomes["time_to_empty_min"].observed
        self.assertIn("64 samples · seed 57 · spread 1×", summary)
        self.assertIn("Time to empty: ", summary)
        self.assertIn(f" min ({observed} of 64 runs).", summary)
        self.assertIn("Peak bay temperature: ", summary)
        self.assertIn(" °C, median ", summary)

    def test_cancelled_or_failed_saves_announce_nothing(self):
        self.run_ensemble()
        missing = self.directory / "no-such-folder" / "record.json"

        def fail(dialog):
            with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
                dialog.save_button.click()
            with (
                patch.object(QFileDialog, "getSaveFileName", return_value=(str(missing), "")),
                patch("aerostudio.uncertainty_panel.warn") as warned,
            ):
                dialog.save_button.click()
            self.assertEqual(warned.call_args.args[1], "Save failed")
            return dialog.result()

        with Dialogs(RecordPredictionDialog, fail) as failed:
            self.panel.record_button.click()
        with Dialogs(RecordPredictionDialog) as cancelled:
            self.panel.record_button.click()
        self.assertEqual((len(failed.shown), len(cancelled.shown)), (1, 1))
        self.assertEqual(self.saved, [])
        self.assertFalse(missing.parent.exists())


class PredictionPanelTests(PanelTestCase):
    def setUp(self):
        super().setUp()
        self.path = make_record(self.directory / "prediction.json")
        self.panel = self.show(PredictionPanel())

    def open(self, path):
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
            self.panel.open_button.click()
        self.assertTrue(wait_until(lambda: self.panel.job is None))

    def green(self):
        buttons = self.panel.findChildren(QPushButton)
        return [b.text() for b in buttons if offered(b) and b.property("role") == "primary"]

    def test_open_shows_the_frozen_prediction_and_reproduces_it_in_the_background(self):
        panel = self.panel
        self.assertTrue(offered(panel.prompt))
        self.assertIn("Record one in Uncertainty, do the test, then come back", panel.prompt.text())
        needs_a_record = (panel.attach_button, panel.copy_button, panel.summary, panel.outcomes)
        for widget in needs_a_record:
            self.assertFalse(offered(widget), widget)
        self.assertEqual(self.green(), ["Open prediction record…"])
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.path), "")):
            panel.open_button.click()
        self.assertEqual(panel.reproduction.text(), "Re-running 64 samples to check reproduction…")
        self.assertIsNotNone(panel.job)
        self.assertEqual(panel.checks_row.hint.text(), "verified, checking")
        self.assertTrue(wait_until(lambda: panel.job is None))
        self.assertFalse(offered(panel.prompt))
        for widget in needs_a_record:
            self.assertTrue(offered(widget), widget)
        self.assertEqual(self.green(), ["Attach measurement…"])
        self.assertEqual(panel.checks_row.hint.text(), "verified, reproduced")
        self.assertFalse(offered(panel.warning))
        self.assertTrue(
            panel.reproduction.text().startswith(
                "Reproduced exactly: re-running 64 samples with seed 57"
            )
        )
        record = predictions.load_record(self.path)
        for text in (
            "prediction.json",
            "Hypothesis: Capacity sets the time to empty.",
            "recorded 20",
        ):
            self.assertIn(text, panel.summary.text())
        for text in (
            "64 samples · seed 57 · spread 1×",
            f"Prediction SHA-256 {record.prediction_sha256}",
        ):
            self.assertIn(text, panel.details.text())
        self.assertEqual(
            panel.integrity.text(),
            "Verified: the prediction matches its SHA-256 and 0 attached measurements are intact.",
        )
        rows = panel.outcomes.model().rows
        observed = record.prediction["outcomes"]["time_to_empty_min"]["observed"]
        self.assertEqual(
            [row[0] for row in rows],
            [
                "Time to empty (min)",
                "Peak bay temperature (°C)",
                "Unserved energy (Wh)",
                "Final battery charge (%)",
            ],
        )
        self.assertEqual(rows[0][4], f"{observed} of 64")
        self.assertEqual(rows[1][2], f"{record.prediction['outcomes']['peak_temp_c']['p50']:.4g}")
        self.assertEqual(
            (panel.outcomes.accessibleName(), panel.measurements.accessibleName()),
            ("Predicted outcomes", "Measurements compared with the prediction"),
        )
        self.assertTrue(panel.attach_button.isEnabled() and panel.copy_button.isEnabled())
        self.assertFalse(offered(panel.measurements))
        self.assertEqual(panel.measurement_detail.text(), "No measurements attached yet.")

    def test_attaching_compares_the_value_and_keeps_the_prediction(self):
        self.open(self.path)
        before = predictions.load_record(self.path)
        with Dialogs(AttachMeasurementDialog, attach_with()):
            self.panel.attach_button.click()
        after = predictions.load_record(self.path)
        self.assertTrue(after.verified)
        self.assertEqual(after.prediction_sha256, before.prediction_sha256)
        entry = after.measurements[0]
        self.assertEqual(
            (
                entry["outcome"],
                entry["value"],
                entry["unit"],
                entry["origin"],
                entry["method_note"],
            ),
            ("time_to_empty_min", 37.5, "min", "entered by student", "Bench discharge at 390 W."),
        )
        expected = predictions.compare(after)[0]
        row = self.panel.measurements.model().rows[0]
        self.assertEqual(
            row[:5],
            (
                "1",
                "Time to empty",
                "37.5 min",
                f"{expected.p05:.4g}–{expected.p95:.4g} min",
                expected.status,
            ),
        )
        self.assertEqual(row[5], f"{expected.error:+.3g} min")
        self.assertEqual(row[7:], ("—", entry["recorded_utc"]))
        detail = self.panel.measurement_detail.text()
        self.assertIn("Measurement 1: 37.5 min, inside band.", detail)
        self.assertIn("runs that emptied within 45 min", detail)
        self.assertIn("How it was measured: Bench discharge at 390 W.", detail)
        self.assertEqual(
            self.panel.action_note.text(), "Attached measurement 1 to prediction.json."
        )
        self.assertIn("1 attached measurement is intact", self.panel.integrity.text())
        # Cancelling leaves the file untouched.
        saved = self.path.read_bytes()
        with Dialogs(AttachMeasurementDialog) as cancelled:
            self.panel.attach_button.click()
        self.assertEqual(len(cancelled.shown), 1)
        self.assertEqual(self.path.read_bytes(), saved)

    def test_attach_dialog_checks_the_value_and_hashes_a_supporting_file(self):
        self.open(self.path)
        bench = self.directory / "bench-log.csv"
        bench.write_bytes(b"time_min,bay_temp_c\n0,20.0\n45,33.5\n")
        size = bench.stat().st_size

        def fill(dialog):
            self.assertEqual(
                [dialog.outcome.itemData(index) for index in range(dialog.outcome.count())],
                list(uncertainty.OUTCOMES),
            )
            self.assertEqual(
                [
                    dialog.outcome.accessibleName(),
                    dialog.value.accessibleName(),
                    dialog.method.accessibleName(),
                ],
                ["Measured outcome", "Measured value", "How it was measured"],
            )
            dialog.outcome.setCurrentIndex(dialog.outcome.findData("peak_temp_c"))
            self.assertEqual(dialog.unit.text(), "°C")
            for typed in ("", "warm", "300"):
                dialog.value.setText(typed)
                dialog.attach_button.click()
                self.assertEqual(
                    dialog.error.text(), "Enter the measured value as a number from -80 to 250 °C."
                )
            dialog.value.setText("33.5")
            dialog.attach_button.click()
            self.assertEqual(
                dialog.error.text(), "Describe how it was measured in 1–500 characters."
            )
            self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
            dialog.method.setPlainText("Thermocouple on the bay wall, logged every 30 s.")
            self.assertFalse(dialog.clear_button.isEnabled())
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(bench), "")):
                dialog.choose_button.click()
            self.assertTrue(
                dialog.file_label.text().startswith(f"bench-log.csv · {size} bytes · SHA-256 ")
            )
            self.assertTrue(dialog.clear_button.isEnabled())
            dialog.attach_button.click()
            return dialog.result()

        with Dialogs(AttachMeasurementDialog, fill):
            self.panel.attach_button.click()
        entry = predictions.load_record(self.path).measurements[0]
        self.assertEqual(
            (entry["outcome"], entry["value"], entry["unit"]), ("peak_temp_c", 33.5, "°C")
        )
        self.assertEqual(entry["file"], predictions.file_reference(bench))
        self.assertEqual(self.panel.measurements.model().rows[0][7], "bench-log.csv")
        self.assertIn(
            f"Supporting file: bench-log.csv · {size} bytes · SHA-256 {entry['file']['sha256']}",
            self.panel.measurement_detail.text(),
        )

    def test_a_measured_value_is_read_like_every_other_number(self):
        german, english = (
            QLocale(language) for language in (QLocale.Language.German, QLocale.Language.English)
        )
        dialog = AttachMeasurementDialog(predictions.load_record(self.path))
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(tab_traps(dialog), [])
        dialog.outcome.setCurrentIndex(dialog.outcome.findData("time_to_empty_min"))
        dialog.method.setPlainText("Bench discharge at 390 W.")
        for locale, typed, meant in (
            (german, "1.200", "1200 or 1,2"),
            (english, "1,200", "1200 or 1.2"),
            (english, "1,200E0", "1200E0 or 1.2E0"),
        ):
            with self.subTest(typed):
                dialog.setLocale(locale)
                dialog.value.setText(typed)
                dialog.attach_button.click()
                self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
                self.assertIn(f"{typed} can mean {meant}. ", dialog.error.text())
        for locale, typed, value in (
            (german, "16,5", 16.5),
            (german, "16.5", 16.5),
            (german, "1,225", 1.225),
            (english, "16,5", 16.5),
            (english, "16.5", 16.5),
            (english, "1.225", 1.225),
            (english, "1.6e1", 16.0),
            (english, "1,65E1", 16.5),
            (german, "1.65E1", 16.5),
        ):
            with self.subTest(typed, locale=locale.name()):
                dialog.setLocale(locale)
                dialog.value.setText(typed)
                dialog.attach_button.click()
                self.assertEqual(dialog.measurement["value"], value)

    def test_copy_puts_the_prediction_hash_on_the_clipboard(self):
        self.open(self.path)
        QGuiApplication.clipboard().setText("")
        self.panel.copy_button.click()
        self.assertEqual(
            QGuiApplication.clipboard().text(), predictions.load_record(self.path).prediction_sha256
        )
        self.assertIn("Submit it before you test", self.panel.action_note.text())

    def test_time_history_compares_a_csv_to_the_frozen_nominal_run(self):
        record_bytes = self.path.read_bytes()
        self.open(self.path)
        panel = self.panel
        self.assertTrue(panel.import_trace_button.isEnabled())
        self.assertEqual(panel.history_chart.axis_titles(), ("Time (min)", "Bay temperature (°C)"))
        nominal = model.simulate(model.load_project(OUTAGE))
        start, end = nominal.samples[0], nominal.samples[-1]
        bench = self.directory / "bench.csv"
        bench.write_bytes(
            f"time_min,temp_c\n-1,15\n{start.time_min},{start.temp_c - 2}\n"
            f"{end.time_min},{end.temp_c + 2}\n{end.time_min + 1},20\n".encode()
        )
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(bench), "")):
            panel.import_trace_button.click()
        self.assertIn("RMSE 2 °C", panel.trace_note.text())
        self.assertIn("2 matched, 2 outside the run", panel.trace_note.text())
        self.assertIn(hashlib.sha256(bench.read_bytes()).hexdigest(), panel.trace_note.text())
        self.assertIn("Re-run ensemble median", panel.history_chart.accessibleDescription())
        self.assertIn("Measured bench CSV", panel.history_chart.accessibleDescription())
        self.assertFalse(panel.history_chart.grab().isNull())
        self.assertEqual(self.path.read_bytes(), record_bytes)

        panel.history_channel.setCurrentIndex(panel.history_channel.findData("soc_pct"))
        self.assertNotIn("RMSE", panel.trace_note.text())
        panel.history_channel.setCurrentIndex(panel.history_channel.findData("temp_c"))
        self.assertIn("RMSE 2 °C", panel.trace_note.text())
        panel.clear_trace_button.click()
        self.assertNotIn("RMSE", panel.trace_note.text())

    def test_a_bench_csv_is_read_up_to_its_own_size(self):
        # One read(limit + 1) reserved the trace limit of 4 MB for any bench CSV (R8-02).
        self.open(self.path)
        bench = self.directory / "bench.csv"
        bench.write_text("time_min,temp_c\n0,20\n1,21\n", encoding="utf-8")
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(bench), "")):
            tracemalloc.start()
            try:
                self.panel.import_trace()
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
        self.assertTrue(self.panel.clear_trace_button.isEnabled())
        self.assertLess(peak, 2_000_000)

    def test_bad_trace_and_a_new_record_do_not_leave_an_overlay(self):
        self.open(self.path)
        panel = self.panel
        bench = self.directory / "bench.csv"
        for content, error in (
            ("time_s,temp_c\n0,20\n1,21\n", "time_min"),
            ("time_min,temp_c\n70,20\n71,21\n", "within the run"),
        ):
            with self.subTest(content=content):
                bench.write_text(content, encoding="utf-8")
                with (
                    patch.object(QFileDialog, "getOpenFileName", return_value=(str(bench), "")),
                    patch("aerostudio.prediction_panel.warn") as warned,
                ):
                    panel.import_trace_button.click()
                self.assertIn(error, warned.call_args.args[2])
                self.assertFalse(panel.clear_trace_button.isEnabled())
        bench.write_text("time_min,temp_c\n0,20\n1,21\n", encoding="utf-8")
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(bench), "")):
            panel.import_trace_button.click()
        self.assertTrue(panel.clear_trace_button.isEnabled())
        with patch.object(predictions, "rerun", side_effect=ValueError("test solver failure")):
            self.open(self.path)
        self.assertFalse(
            panel.import_trace_button.isEnabled() or panel.clear_trace_button.isEnabled()
        )
        self.assertIsNone(panel.history_chart.median)
        self.assertIn("test solver failure", panel.reproduction.text())

    def test_edited_record_opens_read_only_and_does_not_reproduce(self):
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["prediction"]["outcomes"]["time_to_empty_min"]["p50"] += 1
        self.path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        with patch("aerostudio.prediction_panel.warn") as warned:
            self.open(self.path)
        self.assertEqual(warned.call_args.args[1], "Record cannot be verified")
        self.assertIn("changed since it was saved", warned.call_args.args[2])
        self.assertTrue(
            self.panel.integrity.text().startswith(
                "Cannot be verified, so this record is read-only."
            )
        )
        self.assertFalse(self.panel.attach_button.isEnabled() or self.panel.copy_button.isEnabled())
        self.assertIn("read-only", self.panel.attach_button.toolTip())
        self.assertTrue(
            self.panel.reproduction.text().startswith(
                "Not reproduced: largest difference 1 min in the time to empty median."
            )
        )
        # What weakens the record is on the page, although its checks are in a closed row.
        self.assertEqual(self.panel.checks_row.hint.text(), "not verified, not reproduced")
        self.assertTrue(offered(self.panel.warning))
        for text in (self.panel.integrity.text(), self.panel.reproduction.text()):
            self.assertIn(text, self.panel.warning.text())
        with Dialogs(AttachMeasurementDialog) as dialogs:
            self.panel.attach()
        self.assertEqual(dialogs.shown, [])

    def test_unreadable_files_are_refused_and_the_open_record_stays(self):
        self.open(self.path)
        broken = self.directory / "broken.json"
        broken.write_text("{", encoding="utf-8")
        for path, reason in (
            (broken, "Prediction record must contain valid UTF-8 JSON."),
            (OUTAGE, "This file is an aircraft project, not a prediction record."),
        ):
            with self.subTest(path.name), patch("aerostudio.prediction_panel.warn") as warned:
                self.assertFalse(self.panel.open_record(path))
                self.assertEqual(warned.call_args.args[1], "Open failed")
                self.assertTrue(warned.call_args.args[2].startswith(reason))
        self.assertIn("prediction.json", self.panel.summary.text())
        self.assertTrue(self.panel.attach_button.isEnabled())

    def test_changed_model_is_explained_and_a_pending_check_is_ignored(self):
        other = make_record(self.directory / "other.json", samples=32)
        self.panel.open_record(self.path)
        self.assertIsNotNone(self.panel.job)
        with patch.object(uncertainty, "ENSEMBLE_VERSION", uncertainty.ENSEMBLE_VERSION + 1):
            self.panel.open_record(other)
        self.assertIsNone(self.panel.job)
        QThreadPool.globalInstance().waitForDone()
        self.app.processEvents()
        self.assertIn("other.json", self.panel.summary.text())
        self.assertFalse(self.panel.import_trace_button.isEnabled())
        self.assertIsNone(self.panel.history_chart.median)
        self.assertEqual(
            self.panel.reproduction.text(),
            f"Not re-run: Ensemble method version {uncertainty.ENSEMBLE_VERSION} → "
            f"{uncertainty.ENSEMBLE_VERSION + 1}. The prediction is shown as recorded.",
        )
        self.assertEqual(self.panel.checks_row.hint.text(), "verified, not run again")
        self.assertFalse(offered(self.panel.warning))

    def test_record_without_a_battery_offers_only_bay_and_bus_outcomes(self):
        project = model.load_project(OUTAGE)
        next(part for part in project.components if part.kind == "battery").enabled = False
        self.open(make_record(self.directory / "no-battery.json", project))
        rows = self.panel.outcomes.model().rows
        self.assertEqual(rows[0], ("Time to empty (min)", "—", "—", "—", "0 of 64"))
        self.assertEqual(self.panel.history_channel.findData("soc_pct"), -1)

        def offered(dialog):
            self.assertEqual(
                [dialog.outcome.itemData(index) for index in range(dialog.outcome.count())],
                ["peak_temp_c", "energy_unserved_wh"],
            )
            return QDialog.DialogCode.Rejected

        with Dialogs(AttachMeasurementDialog, offered) as dialogs:
            self.panel.attach_button.click()
        self.assertEqual(len(dialogs.shown), 1)


class StudioPredictionTests(PanelTestCase):
    def test_a_saved_prediction_opens_in_the_predictions_workspace(self):
        window = Studio()
        self.addCleanup(window.close)
        self.addCleanup(lambda: wait_until(lambda: window.predictions.job is None))
        path = make_record(self.directory / "prediction.json")
        window.uncertainty.prediction_saved.emit(str(path))
        self.assertEqual(window.current_workspace.key, "predictions")
        self.assertIs(window.pages.currentWidget(), window.predictions)
        self.assertEqual(window.predictions.path, str(path))
        self.assertEqual(window.heading.text(), "Predictions")


if __name__ == "__main__":
    unittest.main()
