"""The window for an aircraft of one's own: it says what the numbers mean, warns without refusing and fits its place."""

import os
import unittest
from dataclasses import replace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from aerostudio.sandbox_build_dialog import BuildDialog, flight_of
from aerostudio.sandbox_builder import STARTS, check
from aerostudio.theme import apply_theme

GLIDER, _, LIGHT, _, _, AIRLINER = STARTS
# Everything is wrong with it, so the window has the most to say.
WRONG = replace(
    AIRLINER,
    name="Everything is wrong with this one",
    span_m=80.0,
    wing_area_m2=60.0,
    balance=60.0,
    tail=0.3,
    engines=1,
    thrust_n_each=9000.0,
)


class BuildDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def open(self, design=None):
        dialog = BuildDialog(None, design)
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        self.settle()
        return dialog

    def settle(self):
        for _ in range(5):
            self.app.processEvents()

    def controls(self, dialog):
        return (dialog.start, dialog.name, dialog.kind, *dialog.boxes.values())

    def test_it_opens_with_a_light_aircraft(self):
        dialog = self.open()
        self.assertEqual(dialog.windowTitle(), "Build your own aircraft")
        self.assertEqual(dialog.start.currentText(), "Light aircraft")
        self.assertEqual(dialog.design(), replace(LIGHT, name="My aircraft"))
        self.assertEqual(dialog.flies.text(), flight_of(LIGHT))
        self.assertTrue(dialog.notice.isHidden())
        self.assertFalse(dialog.more.is_open())

    def test_a_start_fills_in_every_field_and_shows_what_its_kind_has(self):
        dialog = self.open()
        for index, start in enumerate(STARTS):
            with self.subTest(start.name):
                dialog.start.setCurrentIndex(index)
                dialog.start.activated.emit(index)
                self.assertEqual(dialog.design(), start)
                self.assertTrue(dialog.notice.isHidden())
                shown = [
                    name
                    for name in ("engines", "power_kw_each", "thrust_n_each")
                    if dialog.boxes[name].isVisible()
                ]
                usual = {
                    "Glider": [],
                    "Propeller aircraft": ["engines", "power_kw_each"],
                    "Jet": ["engines", "thrust_n_each"],
                }
                self.assertEqual(shown, usual[start.kind])

    def test_the_last_design_comes_back(self):
        own = replace(LIGHT, name="Mine", mass_kg=912.5, balance=31.5)
        dialog = self.open(own)
        self.assertEqual(dialog.design(), own)
        self.assertEqual(dialog.start.currentIndex(), -1)

    def test_only_a_design_that_is_kept_can_be_deleted(self):
        self.assertFalse(self.open().delete.isVisible())
        dialog = self.open(replace(LIGHT, name="Mine"))
        QTest.mouseClick(dialog.delete, Qt.MouseButton.LeftButton)
        self.assertEqual(dialog.result(), BuildDialog.DELETED)

    def test_a_design_with_a_warning_can_be_flown(self):
        dialog = self.open()
        dialog.boxes["balance"].setValue(60)
        self.assertIn("it will tip over", dialog.notice.text())
        self.assertEqual(dialog.notice.text(), "\n".join(check(dialog.design())))
        self.assertTrue(dialog.notice.isVisible())
        QTest.mouseClick(dialog.fly, Qt.MouseButton.LeftButton)
        self.assertEqual(dialog.result(), BuildDialog.DialogCode.Accepted)
        self.assertEqual(dialog.design().balance, 60)

    def test_a_design_without_a_name_keeps_the_window_open(self):
        dialog = self.open()
        dialog.name.setText("  ")
        QTest.keyClick(dialog.name, Qt.Key.Key_Return)
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.notice.text(), "Give the aircraft a name.")
        self.assertEqual(dialog.flies.text(), "")
        dialog.name.setText("Swift")
        QTest.keyClick(dialog.name, Qt.Key.Key_Return)
        self.assertEqual(dialog.result(), BuildDialog.DialogCode.Accepted)

    def test_every_field_says_what_it_is(self):
        dialog = self.open()
        captions = {label.buddy(): label.text() for label in dialog.findChildren(QLabel)}
        for control in self.controls(dialog):
            with self.subTest(control.accessibleName()):
                self.assertTrue(control.accessibleName())
                self.assertEqual(captions[control], control.accessibleName())
                self.assertTrue(control.toolTip())
                self.assertNotIn("\n", control.toolTip())

    def test_everything_fits_a_small_screen_uncut(self):
        dialog = self.open(WRONG)
        dialog.more.set_open(True)
        self.settle()
        self.assertGreater(dialog.notice.text().count("\n"), 2)
        self.assertLessEqual(dialog.width(), 900)
        self.assertLessEqual(dialog.height(), 600)
        for label in dialog.findChildren(QLabel):
            if label.isVisible():
                self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()))
        for control in self.controls(dialog):
            if control.isVisible():
                self.assertGreaterEqual(control.width(), control.minimumSizeHint().width())

    def test_tab_goes_from_top_to_bottom(self):
        dialog = self.open(WRONG)
        dialog.more.set_open(True)
        self.settle()
        stops, widget = [], dialog.start
        while widget not in stops:
            if widget.isVisible() and widget.focusPolicy() & Qt.FocusPolicy.TabFocus:
                stops.append(widget)
            widget = widget.nextInFocusChain()
        places = [stop.mapTo(dialog, QPoint(0, stop.height() // 2)) for stop in stops]
        rows = [(round(place.y() / 10), place.x()) for place in places]
        self.assertEqual(rows, sorted(rows))
        self.assertIn(dialog.boxes["balance"], stops)
        self.assertIn(dialog.fly, stops)

    def test_how_it_would_fly_in_a_line(self):
        self.assertRegex(
            flight_of(LIGHT),
            r"Stalls at \d+ km/h, glides \d+ m for each metre down, climbs [\d.]+ m/s, reaches \d+ km/h\.",
        )
        self.assertRegex(flight_of(GLIDER), r"down, sinks at least 0\.\d m/s\.$")
        self.assertIn("cannot carry", flight_of(replace(LIGHT, mass_kg=400_000.0)))


if __name__ == "__main__":
    unittest.main()
