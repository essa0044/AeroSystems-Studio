"""The Reconciliation workspace (roadmap 3.3, part B): conditions, re-runs, chart, report text, exports and bundles."""

import base64
import functools
import html
import itertools
import json
import os
import re
import struct
import tempfile
import threading
import unittest
import zipfile
from dataclasses import replace
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QRectF, Qt, QThreadPool, QTimer
from PySide6.QtGui import QColor, QFontInfo, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFileDialog,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
)

from aerostudio import model, predictions, reconciliation, uncertainty
from aerostudio.reconciliation_panel import (
    CHART_SCALE,
    CHART_SIZE,
    EMPTY_CHART,
    EXPORT_AGAIN,
    PDF_MARGIN_MM,
    ReconciliationPanel,
    chart_png,
    chart_text,
    draw_chart,
    report_document,
)
from aerostudio.theme import CHART_GREY, CHART_TEAL, ui_font
from aerostudio.window import Studio
from tests.test_page import offered
from tests.test_project_dialogs import box_title

ROOT = Path(__file__).resolve().parents[1]
OUTAGE = ROOT / "examples" / "survey-generator-outage.json"
GUIDE = ROOT / "docs" / "reconciliation-report.md"
EMPTY, PEAK = "time_to_empty_min", "peak_temp_c"
SAMPLES = 512  # the guide's ensemble size; each re-run takes about 0.15 s
SEED, SPREAD = 57, 1.0  # the guide's other Uncertainty settings
NOTE = "Illustrative value typed for a test, not a measurement."
# The guide's example, in order of prediction time: file, ambient temperature (°C), then the time to empty (min) and
# peak bay temperature (°C) that the student types. Every value is illustrative, not a measurement.
EXAMPLE = (
    ("outage-15C.json", 15, 41.0, 26.5),
    ("outage-20C.json", 20, 37.5, 31.0),
    ("outage-25C.json", 25, 39.0, 35.0),
)
GUIDE_FILES = tuple(row[0] for row in EXAMPLE)
OUTLASTED = "outage-30C.json"  # its battery outlasts the 45 min scenario, so its time to empty is not scored
UNMEASURED = "outage-35C.json"  # no measurement attached yet
REPEATED = "outage-20C-again.json"  # the same aircraft and scenario as the 20 °C record
NEXT_SOLVER = "outage-45C-next-solver.json"  # predicted by a Studio one solver version later
CHOICES = QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel


@functools.cache
def record_files() -> dict:
    """File name → bytes of each test record, built once through the predictions API."""
    files = {}
    with tempfile.TemporaryDirectory() as folder:

        def make(name, ambient_c, day, measurements=()):
            project = model.load_project(OUTAGE)
            project = replace(
                project, scenario=replace(project.scenario, ambient_c=float(ambient_c))
            )
            result = uncertainty.run_uncertainty(project, samples=SAMPLES, seed=SEED, scale=SPREAD)
            prediction = predictions.build_prediction(
                project, result, created_utc=f"2026-12-{day:02d}T09:00:00Z"
            )
            path = Path(folder) / name
            record = predictions.save_record(predictions.new_record(prediction), path)
            for outcome, value, unit in measurements:
                record = predictions.append_measurement(
                    path,
                    expected_sha256=record.prediction_sha256,
                    outcome=outcome,
                    value=value,
                    unit=unit,
                    method_note=NOTE,
                    recorded_utc="2026-12-14T10:00:00Z",
                )
            files[name] = path.read_bytes()

        for day, (name, ambient_c, empty, peak) in enumerate(EXAMPLE, 1):
            make(name, ambient_c, day, ((EMPTY, empty, "min"), (PEAK, peak, "°C")))
        make(OUTLASTED, 30, 4, ((EMPTY, 70.0, "min"),))
        make(UNMEASURED, 35, 5)
        make(REPEATED, 20, 6, ((PEAK, 30.5, "°C"),))
        with patch.object(model, "SOLVER_VERSION", model.SOLVER_VERSION + 1):
            make(NEXT_SOLVER, 45, 7, ((PEAK, 55.0, "°C"),))
    return files


@functools.cache
def guide_conditions():
    """The guide's example conditions and their re-runs, computed by the core alone."""
    with tempfile.TemporaryDirectory() as folder:
        paths = []
        for name in GUIDE_FILES:
            paths.append(Path(folder) / name)
            paths[-1].write_bytes(record_files()[name])
        conditions, refusals = reconciliation.add_records((), paths)
    assert not refusals, refusals
    return conditions, reconciliation.rerun_all(conditions)


def guide_report(title="", text=None):
    conditions, reruns = guide_conditions()
    return reconciliation.build_report(title, conditions, text, reruns)


@functools.cache
def guide_bundle() -> bytes:
    """The guide's example report as the core writes its bundle, which is what Export bundle… writes."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "report.zip"
        reconciliation.write_bundle(path, guide_report())
        return path.read_bytes()


def wait_until(condition, timeout_ms=30000):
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


class Warnings:
    """Record each warning box in place of showing it: its title, text and text format. macOS keeps no title on
    a message box, so compare a recorded title with box_title()."""

    def __init__(self):
        self.shown = []

        def run(
            box,
        ):  # exec() is a built-in method, so the patch must be a plain function to receive the box
            self.shown.append((box.windowTitle(), box.text(), box.textFormat()))
            return QMessageBox.StandardButton.Ok

        self._patch = patch.object(QMessageBox, "exec", run)

    def __enter__(self):
        self._patch.__enter__()
        return self

    def __exit__(self, *details):
        self._patch.__exit__(*details)


def rewritten(source, target, change):
    """A copy of a bundle with change(name, data) applied to each member's bytes, every member written as before."""
    with zipfile.ZipFile(source) as archive:
        members = [(info, archive.read(info)) for info in archive.infolist()]
    with zipfile.ZipFile(target, "w") as archive:
        for info, data in members:
            archive.writestr(info, change(info.filename, data))
    return target


def saving_to(path):
    return patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), ""))


def bundle_index(path) -> dict:
    with zipfile.ZipFile(path) as archive:
        return json.loads(archive.read(reconciliation.INDEX_NAME))


class PanelTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        # Tests never open real dialogs: one this test does not answer fails it instead of waiting for a click.
        for name in ("question", "warning", "information", "exec"):
            stub = patch.object(
                QMessageBox, name, side_effect=AssertionError(f"unexpected QMessageBox.{name}")
            )
            stub.start()
            self.addCleanup(stub.stop)
        for name in ("getOpenFileName", "getOpenFileNames", "getSaveFileName"):
            stub = patch.object(
                QFileDialog, name, side_effect=AssertionError(f"unexpected QFileDialog.{name}")
            )
            stub.start()
            self.addCleanup(stub.stop)

    def write(self, *names) -> list[Path]:
        paths = []
        for name in names:
            path = self.directory / name
            path.write_bytes(record_files()[name])
            paths.append(path)
        return paths

    def panel(self) -> ReconciliationPanel:
        panel = ReconciliationPanel()
        panel.resize(1100, 900)
        panel.show()
        self.addCleanup(self.app.processEvents)
        self.addCleanup(panel.deleteLater)
        self.addCleanup(panel.close)
        # Let any re-run finish before the panel and its folder are removed.
        self.addCleanup(lambda: wait_until(lambda: panel.job is None))
        return panel

    def assert_hash(self, panel, said, sha256, hint):
        """The page says what happened in plain words. The report's hash is in a closed row that says what it is for."""
        self.assertTrue(panel.progress.text().startswith(said), panel.progress.text())
        self.assertNotIn(sha256, panel.progress.text())
        self.assertTrue(offered(panel.hash_row) and not panel.hash_row.is_open())
        self.assertTrue(panel.hash_note.text().startswith(sha256), panel.hash_note.text())
        self.assertIn(hint, panel.hash_row.hint.text())

    def scored(self, *names) -> ReconciliationPanel:
        """A panel holding the named records, by default the guide's three, with their re-runs finished."""
        panel = self.panel()
        with Warnings() as warnings:
            panel.add_records(self.write(*(names or GUIDE_FILES)))
        self.assertEqual(warnings.shown, [])
        self.assertTrue(wait_until(lambda: panel.job is None))
        return panel

    @staticmethod
    def rows(table):
        return table.model().rows

    @staticmethod
    def column(table, header):
        model = table.model()
        number = [name.replace("\n", " ") for name in model.headers].index(header)
        return [row[number] for row in model.rows]

    def write_text(self, panel, row, text):
        panel.difference_table.selectRow(row)
        panel.text_box.setPlainText(text)


class ConditionTests(PanelTestCase):
    def test_controls_have_the_names_screen_readers_announce(self):
        panel = self.panel()
        names = {widget.accessibleName() for widget in panel.findChildren(QAbstractItemView)}
        self.assertLessEqual(
            {
                "Conditions",
                "Agreement by outcome",
                "Counted and superseded measurements",
                "Differences and improvements",
            },
            names,
        )
        self.assertEqual(panel.conditions_table.accessibleName(), "Conditions")
        self.assertEqual(panel.findChild(QLineEdit).accessibleName(), "Report title")
        self.assertEqual(panel.findChild(QComboBox).accessibleName(), "Plotted outcome")
        self.assertEqual(panel.findChild(QPlainTextEdit).accessibleName(), "Explanation")
        self.assertEqual(panel.chart.accessibleName(), "Predicted versus measured")
        self.assertEqual(panel.chart.accessibleDescription(), EMPTY_CHART)
        self.assertEqual(panel.add_button.text(), "Add prediction records…")
        self.assertEqual(panel.add_button.property("role"), "primary")
        self.assertEqual(
            [
                button.text()
                for button in (
                    panel.remove_button,
                    panel.open_button,
                    panel.export_bundle_button,
                    panel.export_html_button,
                    panel.export_pdf_button,
                )
            ],
            ["Remove condition", "Open bundle…", "Export bundle…", "Export HTML…", "Export PDF…"],
        )
        self.assertIn("kept only in bundles", panel.kept_note.text())

    def test_the_steps_appear_with_the_first_condition(self):
        panel = self.panel()
        titles = [panel.steps.bar.tabText(i) for i in range(panel.steps.bar.count())]
        self.assertEqual(titles, ["Conditions", "Agreement", "Explain and export"])
        for step, title in enumerate(titles):
            with self.subTest(title):
                buttons = panel.steps.stack.widget(step).findChildren(QPushButton)
                green = [b.text() for b in buttons if b.property("role") == "primary"]
                self.assertLessEqual(len(green), 1)
        waiting = (panel.steps.bar, panel.conditions_table, panel.progress)
        for widget in (*waiting, panel.remove_button):
            self.assertFalse(offered(widget), widget)
        self.assertIn("Record a prediction in Uncertainty, do the test", panel.prompt.text())
        self.assertTrue(offered(panel.prompt))

        panel.add_records(self.write(GUIDE_FILES[0]))
        for widget in waiting:
            self.assertTrue(offered(widget), widget)
        self.assertFalse(offered(panel.prompt))
        self.assertEqual(panel.steps.current(), "Conditions")
        self.assertTrue(wait_until(lambda: panel.job is None))
        self.assertTrue(offered(panel.withheld_row))

        panel.steps.show_step("Agreement")
        panel.conditions_table.selectRow(0)
        panel.remove_condition()  # without a condition there is one step, so Studio goes back to it
        self.assertEqual(panel.steps.current(), "Conditions")
        self.assertFalse(offered(panel.steps.bar) or offered(panel.withheld_row))
        self.assertTrue(offered(panel.prompt))

    def test_records_become_conditions_and_refused_files_get_a_plain_warning(self):
        panel = self.panel()
        broken = self.directory / "not-a-record.json"
        broken.write_bytes(b"{}")
        files = self.write(GUIDE_FILES[1], GUIDE_FILES[0], UNMEASURED, REPEATED)
        chosen = [str(files[0]), str(files[1]), str(files[2]), str(files[3]), str(broken)]
        with (
            patch.object(QFileDialog, "getOpenFileNames", return_value=(chosen, "")) as dialog,
            Warnings() as warnings,
        ):
            panel.add_button.click()
        self.assertTrue(dialog.called)
        # Numbered by prediction time, not by the order chosen.
        self.assertEqual(
            [row[:2] for row in self.rows(panel.conditions_table)],
            [("C1", "outage-15C.json"), ("C2", "outage-20C.json")],
        )
        self.assertEqual(panel.progress.text()[:16], "Added 2 records.")
        self.assertEqual(
            [(title, form) for title, _, form in warnings.shown],
            [(box_title("Record not added"), Qt.TextFormat.PlainText)],
        )
        text = warnings.shown[0][1]
        self.assertIn(f"{UNMEASURED} has no measurements yet.", text)
        self.assertIn(
            f"{REPEATED} and outage-20C.json (C2) describe the same aircraft and scenario.", text
        )
        self.assertIn("not-a-record.json is not a prediction record Studio can read", text)
        self.assertTrue(wait_until(lambda: panel.job is None))

        self.assertFalse(offered(panel.remove_button))
        panel.conditions_table.selectRow(0)
        self.assertTrue(offered(panel.remove_button))
        self.assertEqual(panel.remove_button.toolTip(), "Remove C1 from the report.")
        panel.remove_button.click()
        self.assertEqual(
            [row[:2] for row in self.rows(panel.conditions_table)], [("C1", "outage-20C.json")]
        )
        self.assertEqual(
            panel.progress.text(), "Removed C1, outage-15C.json. The conditions are numbered again."
        )
        self.assertFalse(offered(panel.hash_row))  # there is no file to compare
        self.assertIsNone(panel.job)  # the remaining record was re-run already

    def test_reruns_run_in_a_worker_with_visible_status(self):
        panel = self.panel()
        threads = []
        real = reconciliation.rerun_condition

        def watched(record):
            threads.append(threading.current_thread() is threading.main_thread())
            return real(record)

        with patch.object(reconciliation, "rerun_condition", watched):
            panel.add_records(self.write(*GUIDE_FILES))
            # Shown at once, while the ensembles re-run off the interface thread.
            self.assertEqual(
                panel.progress.text(),
                "Added 3 records. Re-running 1536 samples to check reproduction…",
            )
            self.assertEqual(
                self.column(panel.conditions_table, "Reproduction"), ["Re-running…"] * 3
            )
            self.assertFalse(panel.export_html_button.isEnabled())
            self.assertEqual(
                panel.export_html_button.toolTip(),
                "Studio is still re-running the conditions' ensembles. Export when it finishes.",
            )
            self.assertTrue(wait_until(lambda: panel.job is None))
        self.assertEqual(threads, [False, False, False])
        self.assertEqual(
            panel.progress.text(),
            "Reproduction checked: 3 reproduced. The Reproduction column gives "
            "each condition's result.",
        )
        self.assertEqual(self.column(panel.conditions_table, "Reproduction"), ["Reproduced"] * 3)
        guide = GUIDE.read_text(encoding="utf-8")
        self.assertIn('"Re-running 1536 samples to check reproduction…"', guide)
        self.assertIn('"Reproduction checked: 3 reproduced."', guide)

    def test_a_rerun_that_finishes_after_the_conditions_change_is_discarded(self):
        panel = self.panel()
        pool = QThreadPool.globalInstance()
        threads = pool.maxThreadCount()
        pool.setMaxThreadCount(
            max(2, threads)
        )  # the held re-run and the one replacing it run side by side
        self.addCleanup(pool.setMaxThreadCount, threads)
        entered, release = threading.Event(), threading.Event()
        calls = itertools.count()
        real = reconciliation.rerun_condition

        def held(record):
            if next(calls) == 0:  # the first re-run finishes only after the one that replaces it
                entered.set()
                release.wait(20)
                return reconciliation.Rerun(
                    "not reproduced", "A stale result that must not be shown."
                )
            return real(record)

        with patch.object(reconciliation, "rerun_condition", held):
            panel.add_records(self.write(*GUIDE_FILES))
            self.assertTrue(entered.wait(20))
            first = panel.job
            panel.conditions_table.selectRow(2)
            panel.remove_condition()  # C1 and C2 stay, and are re-run again
            self.assertIsNot(panel.job, first)
            self.assertTrue(wait_until(lambda: panel.job is None))
            self.assertEqual(
                self.column(panel.conditions_table, "Reproduction"), ["Reproduced"] * 2
            )
            release.set()
            pool.waitForDone()
            self.app.processEvents()  # deliver the stale result, which must be discarded
        self.assertEqual(self.column(panel.conditions_table, "Reproduction"), ["Reproduced"] * 2)
        self.assertEqual(
            panel.progress.text(),
            "Reproduction checked: 2 reproduced. The Reproduction column gives "
            "each condition's result.",
        )
        self.assertTrue(panel.export_bundle_button.isEnabled())

    def test_a_failed_rerun_explains_why_exports_stay_unavailable(self):
        panel = self.panel()
        with patch.object(
            reconciliation, "rerun_condition", side_effect=ValueError("The test broke the re-run.")
        ):
            panel.add_records(self.write(GUIDE_FILES[0]))
            self.assertTrue(wait_until(lambda: panel.job is None))
        self.assertEqual(
            panel.progress.text(),
            "Studio could not re-run the ensembles. The test broke the re-run.",
        )
        self.assertFalse(panel.export_pdf_button.isEnabled())
        self.assertIn("could not re-run", panel.export_pdf_button.toolTip())
        panel.add_records(
            self.write(GUIDE_FILES[1])
        )  # a change re-runs every condition not yet re-run
        self.assertTrue(wait_until(lambda: panel.job is None))
        self.assertTrue(panel.export_pdf_button.isEnabled())

    def test_an_unexpected_worker_error_is_logged_and_explained(self):
        panel = self.panel()
        with (
            patch.object(
                reconciliation, "rerun_condition", side_effect=RuntimeError("A test fault.")
            ),
            self.assertLogs("aerostudio.reconciliation_panel", "ERROR") as logs,
        ):
            panel.add_records(self.write(GUIDE_FILES[0]))
            self.assertTrue(wait_until(lambda: panel.job is None))
        self.assertIn("Reconciliation worker failed", logs.output[0])
        self.assertIn("RuntimeError: A test fault.", logs.output[0])
        self.assertEqual(
            panel.progress.text(),
            "Studio could not re-run the ensembles. An unexpected solver error occurred.",
        )
        self.assertFalse(panel.export_bundle_button.isEnabled())

    def test_a_condition_from_another_solver_version_is_flagged_and_not_re_run(self):
        panel = self.scored(*GUIDE_FILES, NEXT_SOLVER)
        flag = panel.report.results["flag"]
        solver = model.SOLVER_VERSION
        self.assertEqual(
            flag,
            f"Conditions were predicted with different model versions: C1–C3 solver {solver}, "
            f"C4 solver {solver + 1}.",
        )
        # One plain line above the statistics, as in every export.
        self.assertEqual(
            (panel.flag_note.text(), panel.flag_note.textFormat()), (flag, Qt.TextFormat.PlainText)
        )
        panel.steps.show_step("Agreement")
        self.app.processEvents()
        self.assertTrue(panel.flag_note.isVisible())
        self.assertLessEqual(
            panel.flag_note.geometry().bottom(), panel.agreement_table.geometry().top()
        )
        reproduction = self.column(panel.conditions_table, "Reproduction")
        self.assertEqual(reproduction[:3], ["Reproduced"] * 3)
        self.assertTrue(reproduction[3].startswith("Not re-run: "), reproduction[3])
        self.assertEqual(
            panel.progress.text(),
            "Reproduction checked: 3 reproduced, 1 not re-run here. The "
            "Reproduction column gives each condition's result.",
        )
        self.assertTrue(panel.export_bundle_button.isEnabled())
        page = reconciliation.report_html(panel.report)
        self.assertIn(f'<p class="flag">{html.escape(flag)}</p>', page)

    def test_exports_wait_until_a_condition_is_scored(self):
        panel = self.panel()
        buttons = (panel.export_bundle_button, panel.export_html_button, panel.export_pdf_button)
        self.assertEqual(
            {(button.isEnabled(), button.toolTip()) for button in buttons},
            {
                (
                    False,
                    "Add prediction records with measurements first: the report has no condition to "
                    "export.",
                )
            },
        )
        panel.add_records(self.write(OUTLASTED))
        self.assertTrue(wait_until(lambda: panel.job is None))
        self.assertEqual(
            self.rows(panel.agreement_table)[0][:4],
            ("Time to empty (min)", "1 (1 not scored)", "0", "—"),
        )
        self.assertEqual({button.isEnabled() for button in buttons}, {False})
        self.assertTrue(panel.export_html_button.toolTip().startswith("No condition is scored yet"))
        self.assertEqual(
            panel.chart.accessibleDescription(),
            "No condition is scored yet, so there is nothing to plot.",
        )
        with Warnings() as warnings:
            self.assertFalse(
                panel.export_html()
            )  # reached only by a call: the button stays disabled
        self.assertEqual(
            warnings.shown[0][:2], (box_title("Export failed"), panel.export_html_button.toolTip())
        )
        panel.add_records(self.write(GUIDE_FILES[0]))
        self.assertTrue(wait_until(lambda: panel.job is None))
        self.assertEqual({button.isEnabled() for button in buttons}, {True})
        self.assertIn("python -m aerostudio.reconciliation", panel.export_bundle_button.toolTip())


class MeasurementTests(PanelTestCase):
    def test_the_notes_under_the_measurements_say_how_each_band_was_formed(self):
        self.assertTrue(self.panel().measured_note.isHidden())  # no measurement, so no note
        panel = self.scored(*GUIDE_FILES, OUTLASTED)
        notes = reconciliation.measurement_notes(panel.report)
        self.assertEqual(len(notes), 4)
        # The closed row says that there is something to read about the bands.
        row = panel.measured_row
        self.assertEqual(row.toggle.text(), "Counted and superseded measurements")
        self.assertEqual(row.hint.text(), "with 4 notes on the predicted bands")
        panel.steps.show_step("Agreement")
        row.set_open(True)
        for _ in range(20):  # a scroll bar beside the page narrows the table, which needs one too
            self.app.processEvents()
        note = panel.measured_note
        self.assertEqual(
            (note.text(), note.textFormat()), ("\n".join(notes), Qt.TextFormat.PlainText)
        )
        self.assertTrue(note.isVisible())
        # A time-to-empty band covers only the runs that emptied, which the table's band alone does not say.
        self.assertIn(
            "C1 measurement 1: The band covers the 331 of 512 runs that emptied within 45 min; 181 were "
            "still charged at the end.",
            note.text(),
        )
        self.assertIn(
            "C4 measurement 1: 181 of 512 runs were still charged at the end of the 45 min scenario",
            note.text(),
        )
        # Under the table, as report_html() prints them under its own.
        self.assertLessEqual(panel.measurement_table.geometry().bottom(), note.geometry().top())
        self.assertIn(html.escape(notes[0]), reconciliation.report_html(panel.report))


class RecordingPainter(QPainter):
    """A painter that notes each line a chart draws, with its pen, and each ellipse."""

    def __init__(self, device):
        super().__init__(device)
        self.lines, self.ellipses = [], []

    def drawLine(self, *points):
        self.lines.append((self.pen().style(), self.pen().color().name(), points))
        super().drawLine(*points)

    def drawEllipse(self, *shape):
        self.ellipses.append(shape)
        super().drawEllipse(*shape)


class ChartTests(PanelTestCase):
    def test_measured_values_run_across_and_predicted_medians_up_on_one_scale(self):
        report = guide_report()
        image = QImage(*CHART_SIZE, QImage.Format.Format_RGB32)
        painter = RecordingPainter(image)
        try:
            draw_chart(painter, QRectF(0, 0, *CHART_SIZE), ui_font(9), report, PEAK)
        finally:
            painter.end()
        grey = QColor(CHART_GREY).name()
        diagonal = [
            points
            for style, color, points in painter.lines
            if style == Qt.PenStyle.DashLine and color == grey and points[0].y() != points[1].y()
        ]
        self.assertEqual(
            len(diagonal), 1
        )  # the dashed 1:1 line; the legend's sample of it is level
        low, high = diagonal[0]  # the bottom-left and top-right corners of the plot
        self.assertLess(low.x(), high.x())
        self.assertGreater(low.y(), high.y())
        medians = [
            shape[0]
            for shape in painter.ellipses
            if low.x() <= shape[0].x() <= high.x() and high.y() <= shape[0].y() <= low.y()
        ]
        points = reconciliation.chart_points(report, PEAK)
        self.assertEqual(len(medians), len(points))
        scales = []
        for (_, measured, _, median, _), centre in zip(points, medians):
            across = (centre.x() - low.x()) / (high.x() - low.x())
            up = (low.y() - centre.y()) / (low.y() - high.y())
            scales.append(
                (up - across) / (median - measured)
            )  # 1 / the shared range, for every point
        self.assertGreater(min(scales), 0)  # over-predicted, so above the 1:1 line
        self.assertAlmostEqual(min(scales), max(scales), places=9)

    def test_the_chart_shows_the_plotted_outcome_with_the_core_description(self):
        panel = self.scored(*GUIDE_FILES, OUTLASTED)
        report = panel.report
        self.assertEqual(
            [panel.plotted.itemData(number) for number in range(panel.plotted.count())],
            [EMPTY, PEAK],
        )
        self.assertEqual(panel.plotted.currentData(), EMPTY)
        description = panel.chart.accessibleDescription()
        self.assertEqual(
            description,
            f"{reconciliation.chart_description(report, EMPTY)} Left out: C4 (after scenario end).",
        )
        self.assertIn("for C1–C3", description)
        self.assertIn("Bias +0.499 min and RMSE 1.52 min (n = 3).", description)
        panel.plotted.setCurrentIndex(1)
        self.assertEqual(
            panel.chart.accessibleDescription(),
            f"{reconciliation.chart_description(report, PEAK)} Left out: C4 (no peak bay temperature "
            "measured).",
        )
        self.assertEqual(
            self.rows(panel.withheld_table),
            reconciliation.withheld_cells(report.outcome_results(PEAK)),
        )
        self.assertEqual(panel.chart.grab().size(), panel.chart.size())  # paints without error

    def test_one_scored_condition_shows_why_nothing_is_withheld(self):
        panel = self.scored(GUIDE_FILES[0])
        self.assertTrue(panel.withheld_table.isHidden())
        self.assertEqual(
            panel.withheld_note.text(), "Not computed: needs at least 2 scored conditions."
        )
        self.assertEqual(
            panel.chart.accessibleDescription(),
            reconciliation.chart_description(panel.report, EMPTY),
        )

    def test_exported_charts_are_drawn_at_twice_their_size(self):
        report = guide_report()
        image = QImage.fromData(chart_png(report, PEAK), "PNG")
        self.assertEqual(
            (image.width(), image.height()),
            (CHART_SIZE[0] * CHART_SCALE, CHART_SIZE[1] * CHART_SCALE),
        )
        teal = QColor(CHART_TEAL).rgb()
        pixels = [
            image.pixel(x, y)
            for x in range(0, image.width(), 2)
            for y in range(0, image.height(), 2)
        ]
        self.assertGreater(pixels.count(teal), 50)  # the medians and their bars
        empty = QImage.fromData(chart_png(reconciliation.build_report("", ()), EMPTY), "PNG")
        self.assertEqual(
            sum(
                empty.pixel(x, y) == teal
                for x in range(0, empty.width(), 2)
                for y in range(0, empty.height(), 2)
            ),
            0,
        )
        self.assertEqual(chart_text(None, None), EMPTY_CHART)


class TextTests(PanelTestCase):
    def test_typed_text_follows_the_selected_row_and_is_stored_as_the_report_stores_it(self):
        panel = self.scored()
        statistics = panel.report.results
        self.assertEqual(panel.difference_table.currentIndex().row(), 0)  # ready to write about
        self.assertTrue(panel.text_box.isEnabled())
        self.assertIn("Explain the difference", panel.text_box.placeholderText())
        self.assertFalse(panel.unsaved)
        # The summary of the row being written stands above the box. The report's own table has them all.
        rows = reconciliation.difference_rows(panel.report)
        self.assertEqual(panel.summary.text(), rows[0][2])
        self.assertEqual(
            self.rows(panel.difference_table), [(row[0], row[1], row[3]) for row in rows]
        )
        panel.difference_table.selectRow(2)
        self.assertEqual(panel.summary.text(), rows[2][2])
        self.assertEqual(
            (panel.text_caption.text(), panel.text_box.accessibleName()),
            ("Explanation", "Explanation"),
        )
        panel.text_box.setPlainText("  The fan model is optimistic about cooling.  ")
        panel.difference_table.selectRow(3)
        self.assertEqual(
            (panel.text_caption.text(), panel.text_box.accessibleName()),
            ("Planned improvement", "Planned improvement"),
        )
        self.assertEqual(panel.text_box.toPlainText(), "")
        panel.text_box.setPlainText("Measure the fan's cooling conductance.")
        panel.title_field.setText("  Outage reconciliation  ")
        self.assertEqual(panel.report.title, "Outage reconciliation")
        self.assertEqual(
            panel.report.text,
            {
                PEAK: {
                    "explanation": "The fan model is optimistic about cooling.",
                    "improvement": "Measure the fan's cooling conductance.",
                }
            },
        )
        self.assertIs(panel.report.results, statistics)  # typing recomputes nothing
        self.assertEqual(
            self.column(panel.difference_table, "Student's text")[2:],
            [
                "The fan model is optimistic about cooling.",
                "Measure the fan's cooling conductance.",
            ],
        )
        self.assertTrue(panel.unsaved)
        self.assertIn("has changed since the last bundle export or open", panel.kept_note.text())
        panel.difference_table.selectRow(2)
        self.assertEqual(
            panel.text_box.toPlainText(), "  The fan model is optimistic about cooling.  "
        )
        panel.title_field.setText("")
        self.assertEqual(panel.report.title, reconciliation.DEFAULT_TITLE)

    def test_text_stays_with_its_outcome_when_the_conditions_change(self):
        panel = self.scored(GUIDE_FILES[0], OUTLASTED)  # only C1 has a peak bay temperature
        self.write_text(panel, 2, "Peak text.")
        self.assertEqual(
            panel.report.text, {PEAK: {"explanation": "Peak text.", "improvement": ""}}
        )
        panel.conditions_table.selectRow(0)
        panel.remove_condition()
        self.assertEqual(
            self.column(panel.difference_table, "Outcome"), ["Time to empty (min)"] * 2
        )
        self.assertEqual(panel.text_box.toPlainText(), "")  # that of the outcome still there
        self.assertEqual(panel.report.text, {})  # the report holds text only for its outcomes
        panel.add_records(self.write(GUIDE_FILES[0]))
        self.assertIsNone(panel.job)  # re-run already
        self.assertEqual(
            panel.report.text, {PEAK: {"explanation": "Peak text.", "improvement": ""}}
        )

    def test_the_row_being_written_keeps_its_place_when_the_conditions_change(self):
        panel = self.scored(GUIDE_FILES[0], REPEATED)  # only C1 has a time to empty
        self.write_text(
            panel, 3, "Log the bay air temperature."
        )  # the peak bay temperature's planned improvement
        panel.conditions_table.selectRow(0)
        panel.remove_condition()  # the time to empty rows go, so the row being written moves up
        self.assertEqual(
            self.column(panel.difference_table, "Outcome"), ["Peak bay temperature (°C)"] * 2
        )
        self.assertEqual(panel.difference_table.currentIndex().row(), 1)
        self.assertEqual(panel.text_caption.text(), "Planned improvement")
        self.assertEqual(panel.text_box.toPlainText(), "Log the bay air temperature.")
        panel.text_box.appendPlainText("Then repeat the test.")  # typing goes on in the same row
        self.assertEqual(
            panel.report.text,
            {
                PEAK: {
                    "explanation": "",
                    "improvement": "Log the bay air temperature.\nThen repeat the test.",
                }
            },
        )

    def test_text_is_limited_to_2000_characters(self):
        panel = self.scored()
        self.write_text(panel, 1, "x" * 2001)
        message = "The planned improvement for time to empty must contain 1–2000 characters."
        self.assertEqual(panel.text_problem.text(), message)
        buttons = (panel.export_bundle_button, panel.export_html_button, panel.export_pdf_button)
        self.assertEqual(
            {(button.isEnabled(), button.toolTip()) for button in buttons}, {(False, message)}
        )
        target = self.directory / "report.zip"
        with Warnings() as warnings:
            self.assertFalse(panel.export_bundle())
        self.assertEqual(
            warnings.shown, [(box_title("Export failed"), message, Qt.TextFormat.PlainText)]
        )
        self.assertFalse(target.exists())
        panel.text_box.setPlainText("x" * 2000)
        self.assertEqual(panel.text_problem.text(), "2,000 of 2,000 characters.")
        with saving_to(target):
            self.assertTrue(panel.export_bundle())
        self.assertEqual(bundle_index(target)["report"]["text"][EMPTY]["improvement"], "x" * 2000)

    def test_pasted_spaces_are_plain_spaces_and_a_title_problem_shows_beside_the_title(self):
        panel = self.scored()
        buttons = (panel.export_bundle_button, panel.export_html_button, panel.export_pdf_button)
        # Word processors and web pages write "20 °C" with a non-breaking or narrow no-break space. The title field
        # keeps every such space and the Explanation box all but the non-breaking one; the core refuses them all.
        panel.title_field.setText("Outage report at 15–25 °C")
        self.assertEqual(panel.report.title, "Outage report at 15–25 °C")
        self.write_text(panel, 2, "Hotter at 25 °C than predicted.")
        self.assertEqual(panel.report.text[PEAK]["explanation"], "Hotter at 25 °C than predicted.")
        self.assertTrue(panel.title_problem.isHidden())
        self.assertEqual({button.isEnabled() for button in buttons}, {True})
        target = self.directory / "report.zip"
        with saving_to(target):
            self.assertTrue(panel.export_bundle())
        self.assertEqual(bundle_index(target)["report"]["title"], "Outage report at 15–25 °C")

        panel.steps.show_step("Explain and export")
        panel.title_field.setText("Outage​report")  # a zero-width space, which the core refuses
        message = "The report title contains a control character."
        self.assertEqual(
            (panel.title_problem.text(), panel.title_problem.isVisible()), (message, True)
        )
        self.assertEqual(
            {(button.isEnabled(), button.toolTip()) for button in buttons}, {(False, message)}
        )
        # Beside the title, not under the Explanation box at the foot of the step.
        self.assertIs(panel.title_problem.parentWidget(), panel.title_field.parentWidget())
        self.assertLess(
            panel.title_problem.y() - panel.title_field.y(), 3 * panel.title_field.height()
        )
        self.assertNotEqual(panel.text_problem.text(), message)
        panel.title_field.setText("Outage report")
        self.assertTrue(panel.title_problem.isHidden())
        self.assertEqual({button.isEnabled() for button in buttons}, {True})


class ExportTests(PanelTestCase):
    def test_html_inlines_each_chart_and_loads_nothing_from_elsewhere(self):
        panel = self.scored()
        target = self.directory / "report.html"
        with saving_to(target) as dialog:
            panel.export_html_button.click()
        self.assertEqual(
            dialog.call_args.args[1:],
            ("Export report as HTML", "reconciliation-report.html", "HTML page (*.html)"),
        )
        page = target.read_text(encoding="utf-8")
        self.assertEqual(
            page,
            reconciliation.report_html(
                panel.report, {key: chart_png(panel.report, key) for key in (EMPTY, PEAK)}
            ),
        )
        self.assertIn(f"Report SHA-256 <code>{panel.report.sha256}</code>", page)
        self.assert_hash(panel, "Exported report.html.", panel.report.sha256, "hand it in with")

        class Resources(HTMLParser):
            def __init__(self):
                super().__init__()
                self.found = []

            def handle_starttag(self, tag, attrs):
                self.found += [
                    (tag, name, value)
                    for name, value in attrs
                    if name in ("src", "href", "srcset", "data", "action", "poster")
                ]
                if tag in ("script", "link", "iframe", "object", "embed", "base"):
                    self.found.append((tag, None, None))

        parser = Resources()
        parser.feed(page)
        self.assertEqual(
            [(tag, name) for tag, name, _ in parser.found], [("img", "src"), ("img", "src")]
        )
        for _, _, value in parser.found:
            self.assertTrue(value.startswith("data:image/png;base64,"))
            png = base64.b64decode(value.split(",", 1)[1])
            self.assertEqual(struct.unpack(">II", png[16:24]), (1280, 800))
        self.assertNotIn("url(", page)
        self.assertNotIn("@import", page)

    def test_pdf_is_the_same_page_printed_on_a4_with_the_report_metadata(self):
        panel = self.scored()
        panel.title_field.setText("Outage reconciliation")
        target = self.directory / "report.pdf"
        layouts = []
        given = QPdfWriter.setPageLayout

        def noted(writer, layout):
            layouts.append(QPageLayout(layout))
            return given(writer, layout)

        with saving_to(target), patch.object(QPdfWriter, "setPageLayout", noted):
            self.assertTrue(panel.export_pdf())
        (layout,) = layouts
        margins = layout.margins(QPageLayout.Unit.Millimeter)
        self.assertEqual(
            (layout.pageSize().id(), layout.orientation()),
            (QPageSize.PageSizeId.A4, QPageLayout.Orientation.Portrait),
        )
        self.assertEqual(
            (margins.left(), margins.top(), margins.right(), margins.bottom()), (PDF_MARGIN_MM,) * 4
        )
        pdf = target.read_bytes()
        self.assertTrue(pdf.startswith(b"%PDF-"))
        pages = len(re.findall(rb"/Type\s*/Page(?!s)", pdf))
        self.assertEqual(re.findall(rb"/Count\s+(\d+)", pdf), [str(pages).encode()])
        page = reconciliation.report_html(
            panel.report, {key: chart_png(panel.report, key) for key in (EMPTY, PEAK)}
        )
        self.assertEqual(pages, report_document(page).pageCount())
        self.assertGreater(pages, 1)
        boxes = {
            tuple(round(float(value)) for value in box.split())
            for box in re.findall(rb"/MediaBox\s*\[([^\]]*)\]", pdf)
        }
        self.assertEqual(boxes, {(0, 0, 595, 842)})  # A4 in points
        self.assertEqual(len(re.findall(rb"/Subtype\s*/Image", pdf)), 2)  # each chart
        for name, value in (("Title", "Outage reconciliation"), ("Creator", "AeroSystems Studio")):
            self.assertIn(f"/{name} (".encode() + ("﻿" + value).encode("utf-16-be"), pdf)
        self.assert_hash(panel, "Exported report.pdf.", panel.report.sha256, "hand it in with")

    def test_the_pdf_is_set_in_the_interface_font(self):
        # report_html()'s style names sans-serif and monospace, which Qt matches to an arbitrary font, such as Tahoma
        # or a symbol font (SHELL-13), so the PDF's document sets every fragment in the interface family.
        document = report_document(reconciliation.report_html(guide_report()))
        formats = []
        block = document.begin()
        while block.isValid():  # every paragraph, including each table cell's
            iterator = block.begin()
            while not iterator.atEnd():
                formats.append(iterator.fragment().charFormat())
                iterator += 1
            block = block.next()
        self.assertGreater(len(formats), 100)
        family = ui_font(9).family()
        self.assertEqual({tuple(form.fontFamilies() or ()) for form in formats}, {(family,)})
        self.assertEqual(
            {QFontInfo(form.font()).family() for form in formats}, {QFontInfo(ui_font(9)).family()}
        )
        # The page's sizes and weights stay: headings are larger and bold, table headers bold, body text 9 pt.
        self.assertGreater(max(form.font().pointSizeF() for form in formats), 9)
        self.assertEqual(min(form.font().pointSizeF() for form in formats), 9)
        self.assertEqual({form.font().bold() for form in formats}, {False, True})

    def test_a_failed_export_warns_and_keeps_the_report(self):
        panel = self.scored()
        self.write_text(panel, 0, "Typed before the failure.")
        for export, name in (
            (panel.export_html, "report.html"),
            (panel.export_pdf, "report.pdf"),
            (panel.export_bundle, "report.zip"),
        ):
            with (
                self.subTest(name=name),
                saving_to(self.directory / "missing" / name),
                Warnings() as warnings,
            ):
                self.assertFalse(export())
                self.assertEqual(len(warnings.shown), 1)
                title, text, form = warnings.shown[0]
                self.assertEqual(
                    (title, form), (box_title("Export failed"), Qt.TextFormat.PlainText)
                )
                self.assertTrue(text.startswith(f"{name} could not be saved. "), text)
        self.assertFalse((self.directory / "missing").exists())
        self.assertTrue(panel.unsaved)
        with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
            self.assertFalse(panel.export_bundle())  # cancelled
        self.assertTrue(panel.unsaved)


class BundleTests(PanelTestCase):
    def exported(self, panel, name="report.zip") -> Path:
        target = self.directory / name
        with saving_to(target):
            self.assertTrue(panel.export_bundle())
        return target

    def bundle(self, name="report.zip") -> Path:
        """The guide's example bundle, for tests of opening one."""
        target = self.directory / name
        target.write_bytes(guide_bundle())
        return target

    def test_an_exported_bundle_reopens_with_its_records_and_text(self):
        panel = self.scored()
        panel.title_field.setText("Outage reconciliation")
        self.write_text(panel, 2, "The fan model is optimistic.")
        target = self.exported(panel)
        self.assertFalse(panel.unsaved)
        sha256 = bundle_index(target)["report_sha256"]
        self.assert_hash(panel, "Exported report.zip.", sha256, "hand it in with")
        reopened = self.panel()
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(target), "")):
            reopened.open_button.click()
        self.assertTrue(
            reopened.progress.text().startswith("Opened report.zip. Re-running 1536 samples")
        )
        self.assertTrue(wait_until(lambda: reopened.job is None))
        self.assertEqual(reopened.title_field.text(), "Outage reconciliation")
        self.assertEqual(
            reopened.report.text,
            {PEAK: {"explanation": "The fan model is optimistic.", "improvement": ""}},
        )
        self.assertEqual(
            [(item.id, item.name, item.raw) for item in reopened.conditions],
            [(item.id, item.name, item.raw) for item in panel.conditions],
        )
        self.assertEqual(reopened.report.sha256, panel.report.sha256)
        self.assertEqual(reopened.report.results, panel.report.results)
        self.assertFalse(reopened.unsaved)
        opened = "Opened report.zip. Every record verifies"
        self.assert_hash(reopened, opened, sha256, "a bundle has no signature")
        self.assertIn(reconciliation.NO_SIGNATURE, reopened.hash_note.text())
        self.assertTrue(reopened.export_pdf_button.isEnabled())
        # The restored text can be edited and exported again, under the bundle's name.
        self.write_text(reopened, 3, "Measure the fan flow.")
        with saving_to(self.directory / "again.zip") as dialog:
            self.assertTrue(reopened.export_bundle())
        self.assertEqual(dialog.call_args.args[2], str(target))
        self.assertEqual(
            bundle_index(self.directory / "again.zip")["report"]["text"][PEAK]["improvement"],
            "Measure the fan flow.",
        )
        # The check's re-runs are kept, so removing a condition re-runs nothing.
        reopened.conditions_table.selectRow(2)
        reopened.remove_condition()
        self.assertIsNone(reopened.job)
        self.assertEqual(self.column(reopened.conditions_table, "Reproduction"), ["Reproduced"] * 2)

    def tampered(self, source) -> Path:
        """The bundle with the peak bay temperature bias changed and the report SHA-256 recomputed to match."""

        def edit(name, data):
            if name != reconciliation.INDEX_NAME:
                return data
            index = json.loads(data)
            entry = next(
                item for item in index["report"]["results"]["outcomes"] if item["outcome"] == PEAK
            )
            entry["bias"] += 1.0
            index["report_sha256"] = predictions.sha256_hex(
                predictions.canonical_json(index["report"])
            )
            return json.dumps(index).encode()

        return rewritten(source, self.directory / "tampered.zip", edit)

    def test_a_reopened_bundle_that_differs_from_its_records_warns(self):
        target = self.tampered(self.bundle())
        found = reconciliation.check_bundle(reconciliation.read_bundle(target)).differences
        self.assertTrue(found)
        reopened = self.panel()
        with Warnings() as warnings:
            self.assertTrue(reopened.open_bundle(target))
            self.assertTrue(wait_until(lambda: reopened.job is None))
        self.assertEqual(len(warnings.shown), 1)
        title, text, form = warnings.shown[0]
        self.assertEqual((title, form), (box_title("Bundle differs"), Qt.TextFormat.PlainText))
        for line in found:
            self.assertIn(line, text)
        self.assertIn(f"found {len(found)} difference", reopened.progress.text())
        # The workspace shows the recomputed bias, not the edited one, and no bundle holds that report.
        self.assertEqual(self.rows(reopened.agreement_table)[1][4], "+3.98 °C (n = 3)")
        self.assertTrue(reopened.progress.text().endswith(EXPORT_AGAIN))
        self.assertTrue(
            reopened.hash_note.text().endswith(
                f"The report shown is the recomputation, with SHA-256 {reopened.report.sha256}."
            )
        )
        self.assertTrue(reopened.unsaved)

    def test_a_restored_record_that_no_longer_verifies_blocks_exports_until_removed(self):
        def edit(
            name, data
        ):  # change C2's measured time to empty, but none of its hashes, as a hand edit would
            if name != "records/C2.json":
                return data
            record = json.loads(data)
            record["measurements"][0]["value"] = 38.5
            return json.dumps(record).encode()

        target = rewritten(self.bundle(), self.directory / "edited-record.zip", edit)
        panel = self.panel()
        with Warnings() as warnings:
            self.assertTrue(panel.open_bundle(target))
            self.assertTrue(wait_until(lambda: panel.job is None))
        self.assertEqual(warnings.shown[0][0], box_title("Bundle differs"))
        self.assertIn("C2: the record no longer verifies", warnings.shown[0][1])
        buttons = (panel.export_bundle_button, panel.export_html_button, panel.export_pdf_button)
        self.assertEqual(
            {(button.isEnabled(), button.toolTip()) for button in buttons},
            {
                (
                    False,
                    "Studio would not add the record of C2 to a report, as the check of the bundle "
                    "found. Remove it to export.",
                )
            },
        )
        panel.conditions_table.selectRow(1)
        panel.remove_condition()
        self.assertTrue(wait_until(lambda: panel.job is None))
        self.assertEqual({button.isEnabled() for button in buttons}, {True})

    def test_a_bundle_with_a_record_that_cannot_join_a_report_is_not_opened(self):
        target = rewritten(
            self.bundle(),
            self.directory / "unreadable-record.zip",
            lambda name, data: b"{}" if name == "records/C3.json" else data,
        )
        panel = self.panel()
        with Warnings() as warnings:
            self.assertFalse(panel.open_bundle(target))
        title, text, _ = warnings.shown[0]
        self.assertEqual(title, box_title("Open failed"))
        self.assertTrue(
            text.startswith(
                "unreadable-record.zip could not be opened, because a record in it cannot "
                "join a report.\n\nC3: records/C3.json does not load: "
            ),
            text,
        )
        self.assertEqual(panel.conditions, ())

    def test_a_check_that_fails_leaves_the_restored_report_unexportable(self):
        target = self.bundle()
        panel = self.panel()
        with patch.object(
            reconciliation, "check_bundle", side_effect=ValueError("The test broke the check.")
        ):
            self.assertTrue(panel.open_bundle(target))
            self.assertTrue(wait_until(lambda: panel.job is None))
        self.assertEqual(
            panel.progress.text(), "Studio could not check report.zip. The test broke the check."
        )
        self.assertEqual(len(panel.conditions), 3)
        self.assertFalse(panel.export_bundle_button.isEnabled())
        self.assertIn("could not re-run", panel.export_bundle_button.toolTip())

    def test_a_bundle_that_cannot_be_read_is_not_opened(self):
        panel = self.scored(GUIDE_FILES[0])
        broken = self.directory / "broken.zip"
        broken.write_bytes(b"not a zip")
        with Warnings() as warnings:
            self.assertFalse(panel.open_bundle(broken))
        self.assertEqual(warnings.shown[0][0], box_title("Open failed"))
        self.assertTrue(warnings.shown[0][1].startswith("broken.zip could not be opened."))
        self.assertEqual(len(panel.conditions), 1)

    def test_opening_another_bundle_asks_before_discarding_report_text(self):
        other = self.bundle("other.zip")
        panel = self.scored(GUIDE_FILES[0], GUIDE_FILES[1])
        self.write_text(panel, 0, "Unsaved explanation.")
        question = (
            "Unsaved report",
            "Save changes to the report text in a bundle?",
            CHOICES,
            QMessageBox.Save,
        )

        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel) as ask:
            self.assertFalse(panel.open_bundle(other))
        self.assertEqual(ask.call_args.args[1:], question)
        self.assertEqual(len(panel.conditions), 2)
        self.assertEqual(panel.report.text[EMPTY]["explanation"], "Unsaved explanation.")

        saved = self.directory / "saved.zip"
        with (
            patch.object(QMessageBox, "question", return_value=QMessageBox.Save) as ask,
            saving_to(saved),
        ):
            self.assertTrue(panel.open_bundle(other))
        self.assertEqual(ask.call_args.args[1:], question)
        self.assertEqual(
            bundle_index(saved)["report"]["text"][EMPTY]["explanation"], "Unsaved explanation."
        )
        self.assertTrue(wait_until(lambda: panel.job is None))
        self.assertEqual(len(panel.conditions), 3)
        self.assertEqual(panel.report.text, {})

        self.write_text(panel, 0, "Typed after opening.")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard) as ask:
            self.assertTrue(panel.open_bundle(saved))
        ask.assert_called_once()
        self.assertTrue(wait_until(lambda: panel.job is None))
        self.assertEqual(panel.report.text[EMPTY]["explanation"], "Unsaved explanation.")
        self.assertFalse(panel.unsaved)
        self.assertTrue(panel.open_bundle(other))  # nothing unsaved, so nothing is asked
        self.assertTrue(wait_until(lambda: panel.job is None))

    def test_reopening_a_bundle_after_saving_over_it_shows_what_was_saved(self):
        target = self.bundle()
        panel = self.panel()
        self.assertTrue(panel.open_bundle(target))
        self.assertTrue(wait_until(lambda: panel.job is None))
        self.write_text(panel, 2, "Second draft.")
        suggested = []

        def accept_suggested(parent, caption, name, filters):
            suggested.append(name)
            return name, filters

        # Open the same bundle again, answer Save and keep the suggested name: the bundle being opened.
        with (
            patch.object(QMessageBox, "question", return_value=QMessageBox.Save),
            patch.object(QFileDialog, "getSaveFileName", side_effect=accept_suggested),
        ):
            self.assertTrue(panel.open_bundle(target))
        self.assertEqual(suggested, [str(target)])
        self.assertTrue(wait_until(lambda: panel.job is None))
        self.assertEqual(
            panel.report.text, {PEAK: {"explanation": "Second draft.", "improvement": ""}}
        )
        self.assertEqual(bundle_index(target)["report"]["text"], panel.report.text)
        self.assertFalse(panel.unsaved)
        sha256 = bundle_index(target)["report_sha256"]
        self.assert_hash(panel, "Opened report.zip.", sha256, "compare it")

    def test_a_bundle_from_another_studio_version_asks_to_be_exported_again(self):
        report = guide_report("Outage reconciliation")
        target = self.directory / "from-0.2.9.zip"
        with patch.object(
            reconciliation, "__version__", "0.2.9"
        ):  # as an earlier release exported it
            index = reconciliation.write_bundle(
                target,
                reconciliation.build_report(
                    report.title, report.conditions, report.text, guide_conditions()[1]
                ),
            )
        panel = self.panel()
        self.assertTrue(panel.open_bundle(target))
        self.assertTrue(wait_until(lambda: panel.job is None))
        opened = "Opened from-0.2.9.zip. Every record verifies"
        self.assert_hash(panel, opened, index["report_sha256"], "compare it")
        about = panel.hash_note.text()
        # The same numbers, but this Studio names its own versions, so its report has another SHA-256, which an HTML
        # page or PDF exported now would print beside the bundle a student hands in.
        self.assertEqual(panel.report.results, index["report"]["results"])
        self.assertNotEqual(panel.report.sha256, index["report_sha256"])
        versions = reconciliation.current_versions()
        self.assertIn(
            f'The bundle was exported by AeroSystems Studio "0.2.9" (solver {versions["solver"]}, ensemble '
            f"{versions['ensemble']}). This Studio, {versions['studio']}",
            about,
        )
        self.assertTrue(about.endswith(f"so the report shown has SHA-256 {panel.report.sha256}."))
        self.assertTrue(panel.progress.text().endswith(EXPORT_AGAIN))
        self.assertTrue(panel.unsaved)
        self.assertTrue(panel.kept_note.text().startswith("No bundle holds the report shown"))
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel) as ask:
            self.assertFalse(panel.confirm_report())
        self.assertEqual(
            ask.call_args.args[1:],
            (
                "Unsaved report",
                "Save the recomputed report in a bundle?",
                CHOICES,
                QMessageBox.Save,
            ),
        )
        again = self.exported(panel, "again.zip")
        self.assertFalse(panel.unsaved)
        self.assertEqual(bundle_index(again)["report_sha256"], panel.report.sha256)

    def test_changing_the_conditions_while_a_bundle_is_checked_stops_the_check(self):
        target = self.bundle()
        panel = self.panel()
        pool = QThreadPool.globalInstance()
        threads = pool.maxThreadCount()
        pool.setMaxThreadCount(
            max(2, threads)
        )  # the held check and the re-run replacing it run side by side
        self.addCleanup(pool.setMaxThreadCount, threads)
        entered, release = threading.Event(), threading.Event()
        started = []
        real = reconciliation.rerun_condition

        def held(record):
            started.append(record.prediction_sha256)
            if (
                len(started) == 1
            ):  # the check's first re-run is still going when the conditions change
                entered.set()
                release.wait(20)
            return real(record)

        with patch.object(reconciliation, "rerun_condition", held):
            self.assertTrue(panel.open_bundle(target))
            self.assertTrue(entered.wait(20))
            panel.conditions_table.selectRow(0)
            panel.remove_condition()
            self.assertIn(
                "Studio stopped checking report.zip, because the conditions changed.",
                panel.progress.text(),
            )
            self.assertTrue(wait_until(lambda: panel.job is None))  # C1 and C2, re-run again
            release.set()
            pool.waitForDone()
            self.app.processEvents()  # deliver the stopped check's result, which must be discarded
        self.assertEqual(
            len(started), 3
        )  # the check re-ran no condition after the one it was running
        self.assertEqual([item.id for item in panel.conditions], ["C1", "C2"])
        self.assertTrue(panel.progress.text().startswith("Reproduction checked: 2 reproduced."))


class CloseTests(PanelTestCase):
    def studio(self):
        window = Studio()
        window.show()
        window.show_workspace("reconciliation")

        def close():
            wait_until(lambda: window.reconciliation.job is None)
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
                window.close()
            window.deleteLater()

        self.addCleanup(close)
        return window

    def test_closing_studio_asks_before_discarding_report_text(self):
        window = self.studio()
        panel = window.reconciliation
        panel.add_records(self.write(*GUIDE_FILES))
        self.assertTrue(wait_until(lambda: panel.job is None))
        self.write_text(panel, 0, "Unsaved explanation.")
        question = (
            "Unsaved report",
            "Save changes to the report text in a bundle?",
            CHOICES,
            QMessageBox.Save,
        )

        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel) as ask:
            self.assertFalse(window.close())
        self.assertEqual(ask.call_args.args, (panel, *question))
        self.assertTrue(window.isVisible())
        self.assertEqual(panel.report.text[EMPTY]["explanation"], "Unsaved explanation.")

        target = self.directory / "closing.zip"
        with (
            patch.object(QMessageBox, "question", return_value=QMessageBox.Save) as ask,
            saving_to(self.directory / "missing" / "closing.zip"),
            Warnings() as warnings,
        ):
            self.assertFalse(window.close())  # the save failed, so Studio stays open
        self.assertEqual(warnings.shown[0][0], box_title("Export failed"))
        with (
            patch.object(QMessageBox, "question", return_value=QMessageBox.Save) as ask,
            saving_to(target),
        ):
            self.assertTrue(window.close())
        ask.assert_called_once()
        self.assertEqual(
            bundle_index(target)["report"]["text"][EMPTY]["explanation"], "Unsaved explanation."
        )

    def test_discard_closes_and_unchanged_text_is_not_asked_about(self):
        window = self.studio()
        panel = window.reconciliation
        panel.add_records(self.write(GUIDE_FILES[0]))
        self.assertTrue(wait_until(lambda: panel.job is None))
        self.assertTrue(
            panel.confirm_report()
        )  # QMessageBox.question is not called: it would fail the test
        self.write_text(panel, 1, "Unsaved plan.")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard) as ask:
            self.assertTrue(window.close())
        ask.assert_called_once()
        self.assertFalse(window.isVisible())

    def test_closing_studio_stops_the_re_runs_before_the_next_condition(self):
        window = self.studio()
        panel = window.reconciliation
        entered, release = threading.Event(), threading.Event()
        started = []
        real = reconciliation.rerun_condition

        def held(record):
            started.append(record.prediction_sha256)
            if len(started) == 1:  # the first re-run is still going when Studio closes
                entered.set()
                release.wait(20)
            return real(record)

        with patch.object(reconciliation, "rerun_condition", held):
            panel.add_records(self.write(*GUIDE_FILES))
            self.assertTrue(entered.wait(20))
            self.assertTrue(window.close())  # no report text, so nothing is asked
            release.set()
            QThreadPool.globalInstance().waitForDone()  # as aerostudio.__main__.main() does once the window closes
        self.assertEqual(len(started), 1)  # the other two ensembles were never re-run
        self.assertIsNone(panel.job)


class GuideTests(unittest.TestCase):
    """docs/reconciliation-report.md quotes the example as the core computes it, at the printed precision."""

    def test_the_guide_quotes_the_example_as_studio_computes_it(self):
        guide = GUIDE.read_text(encoding="utf-8")
        report = guide_report()
        for (name, ambient_c, empty, peak), condition in zip(EXAMPLE, report.conditions):
            self.assertEqual(condition.name, name)
            self.assertIn(f"| {condition.id} | {ambient_c} | {empty:.1f} | {peak:.1f} |", guide)
        self.assertEqual([entry["outcome"] for entry in report.results["outcomes"]], [EMPTY, PEAK])
        for entry in report.results["outcomes"]:
            cells = reconciliation.agreement_cells(entry)
            self.assertIn(
                "| " + " | ".join(cells[index] for index in (0, 2, 3, 4, 5, 6, 7)) + " |", guide
            )
        self.assertIn(
            "| Outcome | Scored (n) | Inside band | Bias (median − measured) | RMSE | Held-out RMSE after "
            "bias correction | Largest discrepancy |",
            guide,
        )
        peak = report.outcome_results(PEAK)
        withheld = reconciliation.withheld_cells(peak)
        for cells in withheld:
            self.assertIn("| " + " | ".join(cells) + " |", guide)
        self.assertIn("| " + " | ".join(reconciliation.WITHHELD_HEADERS) + " |", guide)
        errors = [cells[1] for cells in withheld]
        self.assertIn(
            f"The peak bay temperature errors are {errors[0]}, {errors[1]} and {errors[2]}, and C3 lies "
            "below its band.",
            guide,
        )
        self.assertEqual(peak["below"], ["C3"])
        others, corrected = withheld[0][2].split()[0], withheld[0][3].split()[0]
        measured_error = errors[0].split()[0].lstrip("+")
        self.assertIn(
            f"the other two errors average {withheld[0][2]}, so its held-out error is "
            f"{measured_error} − {others.lstrip('+')} = {corrected.replace('-', '−')} °C",
            guide,
        )
        # The teaching point: consistent errors carry a bias correction, scattered ones do not.
        empty_entry = report.outcome_results(EMPTY)
        self.assertLess(peak["withheld_rmse"], peak["rmse"])
        self.assertGreater(empty_entry["withheld_rmse"], empty_entry["rmse"])
        self.assertEqual(empty_entry["inside"], 3)
        first = reconciliation.improvement_summary(report, peak).split("\n")[1]
        self.assertTrue(first.startswith("1. Bay ventilation fan — cooling conductance: ρ "), first)
        self.assertIn("evidence basis synthetic", first)
        self.assertIn(
            "**Bay ventilation fan — cooling conductance** ranks first, with evidence basis synthetic",
            guide,
        )
        self.assertIsNone(report.results["flag"])
        self.assertIn(
            f"C2's time to empty is the {EXAMPLE[1][2]} min from [Prediction records]", guide
        )
        self.assertIn(
            f"type {EXAMPLE[1][2]} min for time to empty",
            (ROOT / "docs" / "prediction-records.md").read_text(encoding="utf-8"),
        )

    def test_the_guide_states_the_settings_and_limits_studio_uses(self):
        guide = GUIDE.read_text(encoding="utf-8")
        # The settings the example records above are made with, so following the guide gives its numbers.
        self.assertIn(
            f"set **Seed** to {SEED}, **Samples** to {SAMPLES} and **Spread** to {SPREAD:g}, then select "
            "**Run ensemble**",
            guide,
        )
        self.assertIn(f"A report holds up to {reconciliation.MAX_CONDITIONS} conditions.", guide)
        self.assertIn(f"up to {reconciliation.TEXT_CHARACTERS:,} characters each.", guide)
        self.assertIn(f"A title holds up to {reconciliation.TITLE_CHARACTERS} characters.", guide)
        self.assertIn(f"prints the same page on A4 with {PDF_MARGIN_MM} mm margins.", guide)
        # certutil -hashfile without an algorithm prints a SHA-1, which never matches the SHA-256 in the report.
        self.assertIn(
            "`certutil -hashfile bench-log.csv SHA256` on Windows or `sha256sum bench-log.csv` on Linux",
            guide,
        )
        note = reconciliation.measurement_notes(guide_report())[0]
        self.assertTrue(
            note.startswith(
                "C1 measurement 1: The band covers the 331 of 512 runs that emptied within 45 min;"
            ),
            note,
        )
        self.assertIn(
            "C1's time-to-empty band covers the 331 of 512 runs that emptied within 45 min.", guide
        )

    def test_the_guide_names_no_rubric_points(self):
        guide = GUIDE.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"\d\s*(?:points?\b|pts?\b|%)", guide))
        self.assertIn(f"AIAA Design/Build/Fly {reconciliation.RUBRIC_YEAR} rubric", guide)
        self.assertIn(
            "This is Studio's mapping, not the rules' wording, and the rules change every year",
            guide,
        )


class CoreHelperTests(unittest.TestCase):
    """The additions to reconciliation.py that the workspace uses."""

    def test_with_text_stores_text_as_build_report_does_and_recomputes_nothing(self):
        report = guide_report()
        text = {
            PEAK: {"explanation": "  Hotter than the fan model.  ", "improvement": ""},
            EMPTY: {"explanation": " ", "improvement": ""},
            "final_soc_pct": {"explanation": "No such row."},
        }
        changed = reconciliation.with_text(report, "  Title  ", text)
        rebuilt = guide_report("  Title  ", text)
        self.assertEqual((changed.title, changed.text), (rebuilt.title, rebuilt.text))
        self.assertEqual(
            changed.text, {PEAK: {"explanation": "Hotter than the fan model.", "improvement": ""}}
        )
        self.assertIs(changed.results, report.results)
        self.assertEqual(changed.sha256, rebuilt.sha256)
        self.assertEqual(
            reconciliation.with_text(report, None, None).title, reconciliation.DEFAULT_TITLE
        )

    def test_the_chart_caption_names_each_condition_left_out_and_why(self):
        report = guide_report()
        self.assertIsNone(reconciliation.chart_caption(report, PEAK))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / OUTLASTED
            path.write_bytes(record_files()[OUTLASTED])
            conditions, refusals = reconciliation.add_records(report.conditions, [path])
        self.assertEqual(refusals, ())
        wider = reconciliation.build_report("", conditions)
        self.assertEqual(
            reconciliation.chart_caption(wider, EMPTY), "Left out: C4 (after scenario end)."
        )
        self.assertEqual(
            reconciliation.chart_caption(wider, PEAK),
            "Left out: C4 (no peak bay temperature measured).",
        )

    def test_withheld_cells_and_measurement_notes_are_what_the_html_shows(self):
        report = guide_report()
        page = reconciliation.report_html(report)
        for entry in report.results["outcomes"]:
            for cells in reconciliation.withheld_cells(entry):
                self.assertIn("<tr><td>" + "</td><td>".join(cells) + "</td></tr>", page)
        notes = reconciliation.measurement_notes(report)
        self.assertEqual(len(notes), 3)  # each time to empty, banded over the runs that emptied
        self.assertTrue(
            notes[0].startswith("C1 measurement 1: The band covers the 331 of 512 runs")
        )
        self.assertIn("<br>".join(html.escape(note) for note in notes), page)
        single = reconciliation.build_report("", report.conditions[:1], None, guide_conditions()[1])
        self.assertEqual(reconciliation.withheld_cells(single.outcome_results(PEAK)), [])

    def test_a_bundle_check_uses_given_re_runs_and_re_runs_only_the_others(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "report.zip"
            path.write_bytes(guide_bundle())
            bundle = reconciliation.read_bundle(path)
        plain = reconciliation.check_bundle(bundle)
        self.assertEqual((plain.differences, plain.unchecked, plain.notes), ((), (), ()))
        made = guide_conditions()[1]
        first = bundle.index["report"]["conditions"][0]["prediction_sha256"]
        given = {key: value for key, value in made.items() if key != first}
        real, ran = reconciliation.rerun_condition, []

        def counted(record):
            ran.append(record.prediction_sha256)
            return real(record)

        with patch.object(reconciliation, "rerun_condition", counted):
            check = reconciliation.check_bundle(bundle, reruns=given)
        self.assertEqual(ran, [first])  # only the condition the given re-runs leave out
        self.assertEqual(
            (check.report.sha256, check.differences, check.unchecked, check.notes),
            (plain.report.sha256, (), (), ()),
        )
        self.assertEqual(check.report.sha256, bundle.index["report_sha256"])
        # Given re-runs are what the check compares, so one that does not reproduce is a difference.
        failed = dict(made, **{first: reconciliation.Rerun("not reproduced", "The median moved.")})
        found = reconciliation.check_bundle(bundle, reruns=failed).differences
        self.assertIn(
            "C1: re-running its ensemble does not reproduce the record. The median moved.", found
        )


if __name__ == "__main__":
    unittest.main()
