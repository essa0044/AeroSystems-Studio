"""Decimal inputs read a point or a comma as the decimal mark, and never drop one silently."""

import os
import re
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QDeadlineTimer, QLocale, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDoubleSpinBox, QToolTip, QVBoxLayout, QWidget

from aerostudio import endurance_panel, number_box
from aerostudio.number_box import NumberBox, reading

ENGLISH, GERMAN, FRENCH = (
    QLocale(language)
    for language in (QLocale.Language.English, QLocale.Language.German, QLocale.Language.French)
)
SOURCES = Path(number_box.__file__).parent


class ReadingTests(unittest.TestCase):
    def check(self, decimal, group, cases):
        for typed, expected in cases.items():
            with self.subTest(typed, decimal=decimal):
                self.assertEqual(reading(typed, decimal, group), expected)

    def test_a_mark_that_cannot_separate_thousands_is_the_decimal_mark(self):
        self.check(
            ".",
            ",",
            {"16,5": "16.5", "0,125": "0.125", "-2,25": "-2.25", "1,2345": "1.2345", ",5": ".5"},
        )
        self.check(",", ".", {"16.5": "16,5", "0.125": "0,125", "1.2345": "1,2345"})

    def test_the_systems_own_decimal_mark_is_unchanged(self):
        self.check(".", ",", {"16.5": "16.5", "1.225": "1.225", "1500": "1500", "": "", "-": "-"})
        self.check(",", ".", {"16,5": "16,5", "1,225": "1,225"})

    def test_a_mark_that_may_separate_thousands_has_no_reading(self):
        self.check(".", ",", {"1,500": None, "-12,000": None, "1,5,2": None, "1.5.2": None})
        self.check(",", ".", {"1.225": None, "250.000": None})

    def test_a_comma_is_a_decimal_mark_where_it_separates_nothing(self):
        self.check(",", "\u202f", {"1.225": "1,225"})  # French: a narrow space separates thousands
        self.check(".", "'", {"1,225": "1.225"})  # Swiss

    def test_complete_grouping_is_read_in_either_style(self):
        for decimal, group in ((".", ","), (",", ".")):
            self.check(
                decimal,
                group,
                {
                    "1,234.5": f"1234{decimal}5",
                    "1.234,5": f"1234{decimal}5",
                    "1,234,567": "1234567",
                    "1.234.567": "1234567",
                    "12,34.5": None,
                },
            )


class NumberBoxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def box(self, locale=ENGLISH, tracking=False, high=10_000.0, value=20.0, suffix=" W"):
        box = NumberBox()
        box.setLocale(locale)
        box.setRange(0.0, high)
        box.setDecimals(3)
        box.setSuffix(suffix)
        box.setKeyboardTracking(tracking)
        box.setValue(value)
        self.addCleanup(box.deleteLater)
        box.show()
        return box

    def enter(self, box, text):
        box.selectAll()
        QTest.keyClicks(box, text)
        QTest.keyClick(box, Qt.Key.Key_Return)
        return box.value()

    def refused(self, box, text):
        """Enter a text without a single meaning. Return the value and the hint that is shown."""
        with (
            patch.object(number_box, "HINT_MS", 0),
            patch.object(number_box.QToolTip, "showText") as shown,
        ):
            value = self.enter(box, text)
            self.app.processEvents()
        return value, shown.call_args.args[1]

    def test_either_decimal_mark_gives_the_number_that_was_typed(self):
        for locale in (ENGLISH, GERMAN, FRENCH):
            for tracking in (False, True):
                for high in (500.0, 10_000.0):  # Qt treats ranges below 1000 differently
                    box = self.box(locale, tracking, high)
                    for text in ("16,5", "16.5"):
                        with self.subTest(text, locale=locale.name(), tracking=tracking, high=high):
                            self.assertEqual(self.enter(box, text), 16.5)
                            self.assertEqual(box.text(), f"16{locale.decimalPoint()}500 W")

    def test_a_number_that_may_hold_thousands_keeps_the_earlier_value_and_asks(self):
        for locale, text in ((ENGLISH, "1,500"), (GERMAN, "1.500")):
            for tracking in (False, True):
                with self.subTest(text, tracking=tracking):
                    box = self.box(locale, tracking)
                    value, hint = self.refused(box, text)
                    self.assertEqual(value, 20.0)
                    self.assertIn(f"{text} can mean 1500 or 1{locale.decimalPoint()}5.", hint)
                    self.assertIn("without a thousands separator", hint)

    def test_a_refused_entry_returns_to_the_value_after_the_last_accepted_one(self):
        box = self.box(tracking=True)
        self.assertEqual(self.enter(box, "30"), 30)
        box.stepUp()
        self.assertEqual(self.refused(box, "1,500")[0], 31)

    def test_a_step_starts_from_the_number_that_was_typed(self):
        for tracking in (False, True):
            with self.subTest(tracking=tracking):
                box = self.box(tracking=tracking)
                box.selectAll()
                QTest.keyClicks(box, "16,5")
                QTest.keyClick(box, Qt.Key.Key_Up)
                self.assertEqual(box.value(), 17.5)

    def test_a_value_that_studio_sets_becomes_the_earlier_value(self):
        box = self.box(tracking=True)
        box.selectAll()
        QTest.keyClicks(box, "3")  # an unfinished entry, then another project is opened
        box.setValue(45)
        self.assertEqual(self.refused(box, "1,500")[0], 45)

    def test_the_question_stays_visible_after_moving_to_the_next_input(self):
        holder = QWidget()
        self.addCleanup(holder.deleteLater)
        layout = QVBoxLayout(holder)
        box, following = self.box(), self.box()
        layout.addWidget(box)
        layout.addWidget(following)
        holder.show()
        holder.activateWindow()
        self.app.processEvents()
        box.setFocus()
        box.selectAll()
        QTest.keyClicks(box, "1,500")
        QTest.keyClick(box, Qt.Key.Key_Tab)
        self.assertTrue(following.hasFocus())
        deadline = QDeadlineTimer(5000)
        while not QToolTip.isVisible() and not deadline.hasExpired():
            QTest.qWait(10)
        self.assertIn("1,500 can mean 1500 or 1.5", QToolTip.text())
        QToolTip.hideText()

    def test_marks_without_a_reading_are_refused_too(self):
        box = self.box()
        value, hint = self.refused(box, "1,5,2")
        self.assertEqual(value, 20.0)
        self.assertIn("one decimal mark", hint)

    def test_a_pending_entry_is_read_when_studio_saves(self):
        box = self.box()  # SHELL-01: saving interprets what is typed but not confirmed
        box.selectAll()
        QTest.keyClicks(box, "16,5")
        self.assertEqual(box.value(), 20.0)
        box.interpretText()
        self.assertEqual(box.value(), 16.5)

    def test_pasted_text_is_read_like_typed_text(self):
        box = self.box()
        box.selectAll()
        box.lineEdit().insert("16,5")
        QTest.keyClick(box, Qt.Key.Key_Return)
        self.assertEqual(box.value(), 16.5)

    def test_the_range_still_holds(self):
        box = self.box(high=50.0)
        self.assertEqual(self.enter(box, "49,5"), 49.5)
        self.assertLessEqual(self.enter(box, "75,5"), 50.0)

    def test_an_optional_limit_reads_a_comma_and_stays_off(self):
        limit = endurance_panel.optional_limit("Max. motor current", " A", 500, decimals=2)
        self.addCleanup(limit.deleteLater)
        limit.setLocale(ENGLISH)
        limit.show()
        self.assertIsNone(endurance_panel.optional_value(limit))
        self.assertEqual(self.enter(limit, "6,5"), 6.5)
        limit.selectAll()
        QTest.keyClick(limit, Qt.Key.Key_Delete)
        self.assertIsNone(endurance_panel.optional_value(limit))

    def test_every_decimal_input_of_studio_is_a_number_box(self):
        plain = {
            f"{path.name}:{number}"
            for path in SOURCES.glob("*.py")
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if re.search(r"\bQDoubleSpinBox\(|\(QDoubleSpinBox\):", line)
            and path.name != "number_box.py"
        }
        self.assertEqual(plain, set())
        self.assertTrue(issubclass(NumberBox, QDoubleSpinBox))


if __name__ == "__main__":
    unittest.main()
