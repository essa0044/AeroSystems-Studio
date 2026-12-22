"""Decimal inputs read a point or a comma as the decimal mark, and never drop one silently."""

import ast
import os
import random
import re
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QDeadlineTimer, QEvent, QLocale, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialogButtonBox,
    QDoubleSpinBox,
    QToolTip,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import delete

from aerostudio import aircraft_polar, editor, endurance_panel, number_box, stability_import
from aerostudio import instructor_panel, prediction_panel
from aerostudio.aero_lab import WingCase
from aerostudio.number_box import NumberBox, NumberDialog, ask_number, list_question, reading

ENGLISH, GERMAN, FRENCH = (
    QLocale(language)
    for language in (QLocale.Language.English, QLocale.Language.German, QLocale.Language.French)
)
SOURCES = Path(number_box.__file__).parent
SAMPLES = SOURCES.parent / "examples" / "design-tools"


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
        self.check(
            ".",
            ",",
            {"16.5": "16.5", "1.225": "1.225", "1500": "1500", "": "", "-": "-", "1.5.2": "1.5.2"},
        )
        self.check(",", ".", {"16,5": "16,5", "1,225": "1,225"})

    def test_a_mark_that_may_separate_thousands_has_no_reading(self):
        self.check(".", ",", {"1,500": None, "-12,000": None, "1,5,2": None})
        self.check(",", ".", {"1.225": None, "250.000": None})

    def test_a_comma_is_a_decimal_mark_where_it_separates_nothing(self):
        self.check(",", "\u202f", {"1.225": "1,225"})  # French: a narrow space separates thousands
        self.check(".", "'", {"1,225": "1.225"})  # Swiss

    def test_an_exponent_stays_with_the_number_before_it(self):
        self.check(
            ".",
            ",",
            {
                "8,6E-03": "8.6E-03",
                "8.6E-03": "8.6E-03",
                "-2,5e+1": "-2.5e+1",
                "2e5": "2e5",
                "1,234,567e-3": "1234567e-3",
                "1,500e-3": None,
            },
        )
        self.check(",", ".", {"8.6E-03": "8,6E-03", "8,6E-03": "8,6E-03", "1.500E+03": None})

    def test_complete_grouping_is_read_in_either_style(self):
        for decimal, group in ((".", ","), (",", ".")):
            self.check(
                decimal,
                group,
                {
                    "1,234.5": f"1234{decimal}5",
                    "1.234,5": f"1234{decimal}5",
                    f"1{group}234{group}567": "1234567",
                    "12,34.5": None,
                    "0,123.5": None,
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

    def test_a_repeated_decimal_mark_is_refused_as_it_is_typed(self):
        for locale in (ENGLISH, GERMAN):
            mark = locale.decimalPoint()
            for text in (f"16{mark}{mark}5", f"16{mark}5{mark}"):
                with self.subTest(text):
                    self.assertEqual(self.enter(self.box(locale), text), 16.5)

    def test_ordinary_entries_behave_as_in_qt(self):
        rng = random.Random(20261219)
        keys = {
            "\r": Qt.Key.Key_Return,
            "^": Qt.Key.Key_Up,
            "<": Qt.Key.Key_Backspace,
            "x": Qt.Key.Key_Delete,
            "h": Qt.Key.Key_Home,
            "e": Qt.Key.Key_End,
        }
        for _ in range(200):
            locale = rng.choice((ENGLISH, GERMAN, FRENCH))
            low, high = rng.choice(((0, 10_000), (0, 500), (-100, 100), (0.1, 2)))
            settings = rng.randint(0, 3), rng.choice((" W", "", " N.m")), rng.random() < 0.5
            typed = "".join(
                rng.choices(f"0123456789-a{locale.decimalPoint()}" + "".join(keys), k=9)
            )
            seen = []
            for kind in (NumberBox, QDoubleSpinBox):
                box, log = kind(), []
                self.addCleanup(box.deleteLater)
                box.setLocale(locale)
                box.setRange(low, high)
                box.setDecimals(settings[0])
                box.setSuffix(settings[1])
                box.setKeyboardTracking(settings[2])
                box.valueChanged.connect(log.append)
                box.editingFinished.connect(lambda log=log: log.append("finished"))
                box.show()
                for key in typed:
                    if key == "a":
                        box.selectAll()
                    elif key in keys:
                        QTest.keyClick(box, keys[key])
                    else:
                        QTest.keyClicks(box, key)
                    log.append(box.text())
                seen.append((box.value(), log))
            with self.subTest(typed, locale=locale.name(), range=(low, high), settings=settings):
                self.assertEqual(*seen)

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

    def test_a_pasted_exponent_does_not_cost_the_decimal_mark(self):
        # 8.6E-03 as a paper, another tool or a spreadsheet writes it had become 0.086 on a German system
        def paste(locale, text):
            box = self.box(locale)
            box.setDecimals(6)
            box.selectAll()
            box.lineEdit().insert(text)
            with (
                patch.object(number_box, "HINT_MS", 0),
                patch.object(number_box.QToolTip, "showText") as shown,
            ):
                QTest.keyClick(box, Qt.Key.Key_Return)
                self.app.processEvents()
            return box.value(), [call.args[1] for call in shown.call_args_list]

        for locale in (ENGLISH, GERMAN, FRENCH):
            for text, value in (("8,6E-03", 0.0086), ("8.6E-03", 0.0086), ("1,25e2", 125.0)):
                with self.subTest(text, locale=locale.name()):
                    self.assertEqual(paste(locale, text), (value, []))
        for locale, text in ((ENGLISH, "1,500E-03"), (GERMAN, "1.500E-03")):
            with self.subTest(text, locale=locale.name()):
                value, (hint,) = paste(locale, text)
                self.assertEqual(value, 20.0)
                small = f"1{locale.decimalPoint()}5E-03"
                self.assertIn(f"{text} can mean 1500E-03 or {small}.", hint)

    def test_a_text_field_reads_a_number_as_the_box_does(self):
        rng = random.Random(20261220)
        box = self.box(suffix="")
        box.setRange(-1e9, 1e9)
        box.setDecimals(15)
        for locale in (ENGLISH, GERMAN, FRENCH):
            box.setLocale(locale)
            for _ in range(300):
                text = "".join(rng.choices("0123456789.,.,", k=rng.randint(1, 8)))
                text = rng.choice(("", "-")) + text + rng.choice(("", "", f"e{rng.randint(-3, 3)}"))
                box.setValue(777.125)
                box.lineEdit().setText(text)
                box.interpretText()
                for panel in (instructor_panel, prediction_panel):
                    with self.subTest(text, locale=locale.name(), panel=panel.__name__):
                        value, question = panel._number(text, locale)
                        self.assertEqual(question, box._question)
                        if box.value() == 777.125:  # asked about, or not a number
                            self.assertNotIsInstance(value, (int, float))
                        else:
                            self.assertIsInstance(value, (int, float))
                            near = 1e-9 * max(1, abs(value))
                            self.assertAlmostEqual(value, box.value(), delta=near)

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
            if re.search(r"\bQDoubleSpinBox\(|\(QDoubleSpinBox\):|\.getDouble\(", line)
            and path.name != "number_box.py"
        }
        self.assertEqual(plain, set())
        self.assertTrue(issubclass(NumberBox, QDoubleSpinBox))

    def test_every_text_field_for_numbers_asks_too(self):
        # A text field's number read with float() alone takes 1,500 for 1.5 or refuses it without saying why. Every
        # function of a module with text fields that makes a number of a text is listed here. Before you add one, let
        # it ask with reading() or list_question(), and test that it does.
        def called(node):
            """The names of the functions called in it, float() only where it reads something that can change."""
            calls = (part for part in ast.walk(node) if isinstance(part, ast.Call))
            return {
                getattr(call.func, "id", getattr(call.func, "attr", ""))
                for call in calls
                if not (call.args and isinstance(call.args[0], ast.Constant))
            }

        readers = {}
        for path in SOURCES.glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            if "QLineEdit" not in called(tree):
                continue
            classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
            for node in (*tree.body, *(part for item in classes for part in item.body)):
                if isinstance(node, ast.FunctionDef) and called(node) & {"float", "toDouble"}:
                    readers[path.name, node.name] = called(node)
        self.assertEqual(
            set(readers),
            {
                ("instructor_panel.py", "_number"),
                ("instructor_panel.py", "displayText"),  # shortens the grader's own numbers
                ("prediction_panel.py", "_number"),
                ("study_panel.py", "recipe"),  # start() asks first
            },
        )
        for name in ("instructor_panel.py", "prediction_panel.py"):
            self.assertLessEqual({"reading", "number_question"}, readers[name, "_number"])


class ListQuestionTests(unittest.TestCase):
    """Lists such as 12.5, 20 separate their values with commas, so 12,5 in one may be two values or one."""

    def test_a_comma_that_may_be_a_decimal_mark_is_asked_about(self):
        for decimal, text, number, left, right in (
            (",", "12,5", "12.5", "12", "5"),
            (",", "12,5, 20", "12.5", "12", "5"),
            (",", "20, -2,25", "-2.25", "-2", "25"),
            (",", "1.500,5", "1500.5", "1.500", "5"),
            (",", "12.5,20,5", "20.5", "20", "5"),
            (".", "12,5, 20", "12.5", "12", "5"),  # the other comma has a space after it
            (".", "0.5, 2,5", "2.5", "2", "5"),
            (",", "8,6E-03", "8.6E-03", "8", "6E-03"),
            (".", "1,5e-3, 2", "1.5e-3", "1", "5e-3"),
        ):
            with self.subTest(text, decimal=decimal):
                question = list_question(text, decimal)
                self.assertIn(f"{left},{right} can mean {number} or the two values", question)
                self.assertIn(f"Write {number} or {left}, {right}.", question)

    def test_a_list_with_one_meaning_is_not(self):
        for decimal, text in (
            (",", "12.5, 20"),
            (",", "0, 13.333, 26.667"),  # Studio's own onsets for a 40 min scenario
            (",", " 0.6,0.4 , 5e-1"),
            (",", "-10, 0, 10"),
            (".", "12,5"),  # two values where a point is the decimal mark
            (".", "10,20,30"),
            (".", "0.6,0.4 , 5e-1"),
            (".", ""),
            (",", "12,"),
            (",", "12; 5"),
            (",", "1e-3,5"),  # an exponent has no decimals
            (",", "1E5,20"),
            (".", "1e+2,5, 20"),
        ):
            with self.subTest(text, decimal=decimal):
                self.assertEqual(list_question(text, decimal), "")


class NumberDialogTests(unittest.TestCase):
    """OK and Enter end an entry and close a dialog in one step, so the question about a refused number comes first."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.addClassCleanup(QLocale.setDefault, QLocale())
        QLocale.setDefault(ENGLISH)

    def setUp(self):
        self.hints = []
        for target, name, value in (
            (number_box, "HINT_MS", 0),
            (number_box, "SEEN_MS", 0),
            (number_box.QToolTip, "showText", lambda place, text, widget: self.hints.append(text)),
        ):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def shown(self, dialog):
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        dialog.activateWindow()
        self.app.processEvents()
        return dialog

    def dialogs(self):
        """Each dialog of Studio with decimal inputs, and one of those inputs."""
        polar = SAMPLES / "xflr5-synthetic-fixed-lift-plane-polar.txt"
        read = aircraft_polar.read_files([(polar.read_bytes(), polar.name)])
        result = stability_import.read_file(SAMPLES / "avl-synthetic-airframe.st")
        wing = WingCase()
        for dialog, box in (
            (endurance_panel.ThrustStandDialog(0.32), lambda d: d.spins[0]),
            (endurance_panel.AircraftPolarDialog(read, wing), lambda d: d.area),
            (endurance_panel.DragCoefficientsDialog(wing), lambda d: d.spins[2]),
            (editor.NeutralPointDialog(result), lambda d: d.offset),
        ):
            if isinstance(dialog, endurance_panel.DragCoefficientsDialog):
                dialog.reference.setText("Test report 7")
            yield self.shown(dialog), box(dialog)

    def enter(self, box, text):
        box.setFocus()
        box.selectAll()
        QTest.keyClicks(box, text)

    def confirm(self, dialog, how, box):
        if how == "Enter":
            QTest.keyClick(box, Qt.Key.Key_Return)
        else:
            buttons = dialog.findChild(QDialogButtonBox)
            ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
            QTest.mouseClick(ok, Qt.MouseButton.LeftButton)
        self.app.processEvents()

    def test_a_dialog_stays_open_once_when_a_number_is_refused(self):
        for how in ("Enter", "OK"):
            for dialog, box in self.dialogs():
                with self.subTest(type(dialog).__name__, how=how):
                    self.hints.clear()
                    accepted = []
                    dialog.accepted.connect(lambda accepted=accepted: accepted.append(True))
                    earlier = box.value()
                    self.enter(box, "1,500")
                    self.confirm(dialog, how, box)
                    self.assertTrue(dialog.isVisible())
                    self.assertEqual(box.value(), earlier)
                    self.assertTrue(box.hasFocus())
                    self.assertIn("1,500 can mean 1500 or 1.5", self.hints[-1])
                    self.confirm(dialog, how, box)  # the value that the box shows is accepted
                    self.assertFalse(dialog.isVisible())
                    self.assertEqual(accepted, [True])

    def test_an_enter_pressed_twice_or_held_does_not_skip_the_question(self):
        dialog = self.shown(endurance_panel.ThrustStandDialog(0.32))
        box = dialog.spins[0]
        with patch.object(number_box, "SEEN_MS", 60_000):
            self.enter(box, "1,500")
            for _ in range(3):
                self.confirm(dialog, "Enter", box)
            self.assertTrue(dialog.isVisible())
            self.assertEqual(box.value(), 0.32)
            self.assertEqual(len(self.hints), 4)  # the entry's own, and one for each Enter
            self.assertEqual(len(set(self.hints)), 1)
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):  # held until long after the question
            held = QKeyEvent(
                QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier, "\r", autorep=True
            )
            self.app.sendEvent(box, held)
            self.assertTrue(dialog.isVisible())
        self.confirm(dialog, "Enter", box)  # a new press after the user has had time to read it
        self.assertFalse(dialog.isVisible())
        self.assertEqual(dialog.values()[0], 0.32)

    def test_a_number_typed_after_the_question_is_accepted_at_once(self):
        for how in ("Enter", "OK"):
            with self.subTest(how):
                dialog = self.shown(endurance_panel.ThrustStandDialog(0.32))
                box = dialog.spins[0]
                with patch.object(number_box, "SEEN_MS", 60_000):
                    self.enter(box, "1,500")
                    self.confirm(dialog, how, box)
                    self.assertTrue(dialog.isVisible())
                    self.enter(box, "1,5")
                    self.confirm(dialog, how, box)
                self.assertFalse(dialog.isVisible())
                self.assertEqual(dialog.values()[0], 1.5)

    def test_the_question_is_repeated_when_the_user_has_moved_on(self):
        dialog = self.shown(endurance_panel.ThrustStandDialog(0.32))
        first, second, _ = dialog.spins
        self.enter(first, "1,500")
        QTest.keyClick(first, Qt.Key.Key_Tab)
        self.enter(second, "21,5")
        self.confirm(dialog, "Enter", second)
        self.assertTrue(dialog.isVisible())
        self.assertTrue(first.hasFocus())
        self.assertEqual(len(self.hints), 2)
        self.confirm(dialog, "Enter", first)
        self.assertEqual(dialog.values()[:2], (0.32, 21.5))
        self.assertFalse(dialog.isVisible())

    def test_cancel_closes_without_a_question(self):
        dialog = self.shown(endurance_panel.ThrustStandDialog(0.32))
        self.enter(dialog.spins[0], "1,500")
        QTest.keyClick(dialog.spins[0], Qt.Key.Key_Escape)
        self.app.processEvents()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(self.hints, [])

    def test_a_step_after_the_question_settles_it(self):
        dialog = self.shown(endurance_panel.ThrustStandDialog(0.32))
        box = dialog.spins[0]
        self.enter(box, "1,500")
        QTest.keyClick(box, Qt.Key.Key_Tab)
        box.setFocus()
        QTest.keyClick(box, Qt.Key.Key_Up)
        self.confirm(dialog, "Enter", box)
        self.assertFalse(dialog.isVisible())
        self.assertEqual(dialog.values()[0], 0.33)

    def test_the_question_outlives_an_input_that_is_removed_with_its_page(self):
        for remove in (NumberBox.hide, delete):
            with self.subTest(remove.__name__):
                self.hints.clear()
                window = QWidget()
                self.addCleanup(window.deleteLater)
                box = NumberBox(window)
                box.setAccessibleName("Component mass")
                box.setValue(20)
                window.show()
                self.enter(box, "1,500")
                QTest.keyClick(box, Qt.Key.Key_Return)
                remove(box)
                self.app.processEvents()
                self.assertEqual(len(self.hints), 1)
                self.assertTrue(self.hints[0].startswith("Component mass: 1,500 can mean"))

    def test_asking_for_one_number_reads_either_decimal_mark(self):
        for text, expected in (("3,2", 3.2), ("3.2", 3.2), ("", None)):
            with self.subTest(text):

                def answer(dialog, text=text):
                    self.shown(dialog)
                    box = dialog.findChild(NumberBox)
                    self.assertEqual(box.value(), 3.0)
                    self.assertEqual(box.accessibleName(), "Cutoff voltage")
                    if text:
                        self.enter(box, text)
                    QTest.keyClick(box, Qt.Key.Key_Return if text else Qt.Key.Key_Escape)
                    return dialog.result()

                with patch.object(NumberDialog, "exec", answer):
                    number = ask_number(None, "Cell cutoff", "Cutoff voltage", 3.0, 1, 5, 2, " V")
                self.assertEqual(number, expected)


if __name__ == "__main__":
    unittest.main()
