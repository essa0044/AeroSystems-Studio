"""Every workspace in the real window: what a new user meets there, and that all of it fits the smallest window."""

import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QFont, QFontMetricsF
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QFileDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableView,
)

from aerostudio.flight import FlightCase, run_flight
from aerostudio.page import OWN_DATA, SOURCES, Disclosure, Steps, scrolling_page
from aerostudio.window import Studio
from aerostudio.workspaces import WORKSPACES
from tests.test_instructor_panel import class_set
from tests.test_page import (
    cut_cells,
    cut_hints,
    cut_tables,
    cut_texts,
    empty_rows,
    open_rows,
    squeezed,
    tab_jumps,
    tab_stops,
    tab_traps,
    themed,
)
from tests.test_prediction_panel import attach_with, make_record, wait_until
from tests.test_reconciliation_panel import guide_bundle

ROOT = Path(__file__).parents[1]
SMALLEST, USUAL = (
    (900, 600),
    (1330, 823),
)  # the least size of the window, and what most screens show
BESIDE = (
    1136,
    1150,
)  # the least widths that put a result beside its inputs, without and with a scroll bar
WORDS = 150  # on a page before a row is opened; what does not fit belongs in a row
WAITING = {  # all that may be greyed out: each waits for an earlier step, and its page says for which
    "Play",
    "Freeze prediction",
    "Fit current flight as A",
    "Test on flight B…",
    "Test on dawn flight",
    "Save assignment",
    "Grade submissions…",
}
WIDEST = ("Aircraft configuration", 1218)  # its width in DejaVu Sans, bold and 100 pixels high


def widened(font):
    """Space the letters out to the width of DejaVu Sans, so that a page that fits here fits with any font of Studio."""
    text, widest = WIDEST
    measured = QFont(font)
    measured.setPixelSize(100)
    measured.setBold(True)
    percent = 100 * widest / QFontMetricsF(measured).horizontalAdvance(text)
    font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, max(100, percent))
    return font


def words(page):
    """How many words a page shows, without the lines, arrows and dots between them."""
    text = " ".join(
        re.sub(r"<[^>]+>", " ", widget.text())
        for kind in (QLabel, QPushButton)
        for widget in page.findChildren(kind)
        if widget.isVisible()
    )
    return len(re.findall(r"[^\s·|—–/→]+", text))


def shown(page, *kinds):
    """The visible parts of these kinds, except those of a table or a number field."""
    own = (QTableView, QAbstractSpinBox)
    parts = (part for kind in kinds for part in page.findChildren(kind))
    return [part for part in parts if part.isVisible() and not isinstance(part.parent(), own)]


def hashes(page):
    """The visible texts with a file's fingerprint in them, or the start of one."""
    texts = (part.text() for part in shown(page, QLabel, QPushButton, QLineEdit))
    return [
        text for text in texts if re.search(r"\b(?=[0-9a-f]*[a-f])(?=[a-f]*\d)[0-9a-f]{10,}", text)
    ]


def greyed(page):
    """The names of the visible controls that cannot be used, except those that may wait."""
    controls = shown(page, QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit, QPlainTextEdit)
    names = (
        control.text() if isinstance(control, QAbstractButton) else control.accessibleName()
        for control in controls
        if not control.isEnabled()
    )
    return [name for name in names if name not in WAITING]


class LayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(themed(self.app))
        self.app.setFont(widened(self.app.font()))
        self.window = Studio()
        self.window.flight.first_visit = False  # no flight of its own accord
        self.addCleanup(self.close)

    def close(self):
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
            self.window.close()
        self.window.deleteLater()

    def settle(self):
        for _ in range(12):  # a new width reaches a page through one layout after another
            self.app.processEvents()

    def pages(self, size):
        """Show each workspace, and each step of it, and give its name and its page."""
        self.window.resize(*size)
        self.window.show()
        for workspace in WORKSPACES:
            self.window.show_workspace(workspace.key)
            page = self.window.pages.currentWidget()
            steps = page.findChild(Steps)
            self.settle()
            if steps is None or not steps.bar.isVisible():
                yield workspace.label, page
                continue
            for index in range(steps.bar.count()):
                steps.bar.setCurrentIndex(index)
                self.settle()
                yield f"{workspace.label}, {steps.current()}", steps.stack.widget(index)

    def assert_calm(self):
        """What a page shows before a row is opened: few words, one green button at the most, no fingerprints and
        nothing that cannot be used, with its sources in the last of its closed rows. Tab goes down it and round."""
        self.assertEqual(tab_traps(self.window), [])
        for name, page in self.pages(USUAL):
            with self.subTest(page=name):
                self.assertLessEqual(words(self.window.pages.currentWidget()), WORDS)
                self.assertEqual(hashes(self.window), [])
                self.assertEqual(greyed(self.window), [])
                self.assertEqual(tab_jumps(self.window), [])
                buttons = shown(page, QPushButton)
                green = [b.text() for b in buttons if b.property("role") == "primary"]
                self.assertLessEqual(len(green), 1, green)
                every = page.findChildren(Disclosure)
                self.assertFalse([row.toggle.text() for row in every if row.is_open()])
                # Down each card: its own rows, then files of one's own, then where it all comes from.
                cards = {}
                for row in sorted(every, key=lambda row: row.mapTo(page, QPoint()).y()):
                    if row.isVisible():
                        cards.setdefault(row.parentWidget(), []).append(row.toggle.text())
                for titles in cards.values():
                    last = [title for title in (OWN_DATA, SOURCES) if title in titles]
                    self.assertEqual(titles[len(titles) - len(last) :], last)

    def assert_fits(self):
        """Nothing is cut, no page has to be scrolled sideways and Tab goes down it, with every row open. A result has
        the least room in the smallest window, and again where it first stands beside its inputs."""
        for name, page in self.pages(SMALLEST):
            open_rows(page)
            for width in (SMALLEST[0], *BESIDE):
                with self.subTest(page=name, width=width):
                    self.window.resize(width, SMALLEST[1])
                    self.settle()
                    for faults in (
                        squeezed,
                        cut_texts,
                        cut_hints,
                        cut_tables,
                        cut_cells,
                        empty_rows,
                        tab_jumps,
                    ):
                        self.assertEqual(faults(self.window), [])
                    areas = page.findChildren(QScrollArea)
                    areas += [page] if isinstance(page, QScrollArea) else []
                    sideways = {area.horizontalScrollBar().maximum() for area in areas}
                    self.assertLessEqual(sideways, {0})
            self.window.resize(*SMALLEST)

    def test_tab_scrolls_a_page_to_the_control_it_goes_to(self):
        """Also into the page from the header, and from the sidebar back to the end of the page."""
        window = self.window
        window.resize(*SMALLEST)
        window.show()
        window.show_workspace("loads")
        page = window.pages.currentWidget()
        open_rows(page)
        self.settle()
        stops = tab_stops(window)
        own = [stop for stop in stops if page.isAncestorOf(stop)]
        area = scrolling_page(own[0])
        bar = area.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        header = stops[stops.index(own[0]) - 1]
        for start, key, scrolled, control in (
            (header, Qt.Key.Key_Tab, bar.maximum(), own[0]),
            (stops[0], Qt.Key.Key_Backtab, 0, own[-1]),
        ):
            with self.subTest(control=control.accessibleName()):
                bar.setValue(scrolled)
                start.setFocus()
                QTest.keyClick(start, key)
                self.assertIs(window.focusWidget(), control)
                place = QRect(control.mapTo(area.viewport(), QPoint()), control.size())
                self.assertTrue(area.viewport().rect().contains(place), place)

    def test_every_page_is_calm_and_fits_the_smallest_window_before_it_has_results(self):
        self.assert_calm()
        self.assert_fits()
        with patch.object(QMessageBox, "question") as asked:
            self.assertTrue(self.window.close())
        asked.assert_not_called()  # looking at every page and into every row changed nothing

    def test_every_page_is_calm_and_fits_the_smallest_window_with_its_results(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        folder = Path(folder.name)
        window = self.window
        window.experiments.run()
        window.experiments.pin_run()
        window.project.scenario.fault = "Generator outage"
        window.experiments.run()
        window.studies.start()
        window.uncertainty.samples.setValue(8)
        window.uncertainty.start()
        case = {"altitude_ft": 3000, "airspeed_kcas": 90, "duration_s": 15}
        cub = run_flight(FlightCase(aircraft="J3Cub", **(case | {"airspeed_kcas": 65})))
        window.flight._compared(run_flight(FlightCase(**case)), cub)
        window.structures.pin()
        window.survey.compare.setChecked(True)
        window.survey.mission.fly()
        log = Path("examples", "measured", "survey-mission-flown.gpx")
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(ROOT / log), "")):
            window.survey.mission.open_log()
        window.start_experiment("flight-test")
        flight_test = window.aero.experiment
        for step in (flight_test.freeze, flight_test.fit, flight_test.test_second):
            step()
        window.aero.design_sweep.run_sweep()
        bands, search = window.aero.endurance.band_card, window.aero.design_search
        bands.draws.setValue(4)
        bands.start()
        search.budget.setValue(4)
        search.start()
        spec, roster, submissions = class_set(folder)
        window.instructor.open_assignment(spec)
        window.instructor.import_roster(roster)
        window.instructor.grade_folder(submissions)
        record = make_record(folder / "prediction.json", samples=8)
        window.predictions.open_record(record)
        with patch("aerostudio.prediction_panel.AttachMeasurementDialog.exec", attach_with()):
            window.predictions.attach()
        bundle = folder / "report.zip"
        bundle.write_bytes(guide_bundle())
        window.reconciliation.open_bundle(bundle)
        panels = (
            window.studies,
            window.uncertainty,
            window.predictions,
            window.reconciliation,
            window.instructor,
            bands,
        )
        self.assertTrue(
            wait_until(lambda: not (search.running or any(panel.job for panel in panels)))
        )
        for found in (
            window.survey.mission.legs_table.rowCount(),
            window.survey.mission.log_table.rowCount(),
            flight_test.points.rowCount(),
            window.aero.design_sweep.result,
            bands.result,
            search.result,
            window.studies.study,
            window.uncertainty.result,
            window.predictions.record.measurements,
            window.reconciliation.conditions,
            window.instructor._graded,
        ):
            self.assertTrue(found)
        self.assert_calm()
        self.assert_fits()


if __name__ == "__main__":
    unittest.main()
