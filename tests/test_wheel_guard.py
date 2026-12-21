"""A value control takes the mouse wheel only after the user clicks or tabs into it.

In the owner's first test of 0.5.0, scrolling a workspace with two fingers changed the spin boxes and lists that
passed under the pointer. Offscreen, QApplication.sendEvent() delivers a wheel event to its receiver alone. From a
real mouse or touchpad, Qt offers an event that the receiver ignores to its parents, so the page scrolls; that was
checked with X11 wheel events in the Aerodynamics workspace.
"""

import unittest

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLineEdit,
    QScrollArea,
    QSlider,
    QSpinBox,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from aerostudio.number_box import NumberBox
from aerostudio.wheel_guard import guarded, install_wheel_guard


def wheel(widget, notches):
    """Turn the wheel over the middle of the widget, upwards for positive notches, and return the event."""
    middle = widget.rect().center()
    event = QWheelEvent(
        QPointF(middle),
        QPointF(widget.mapToGlobal(middle)),
        QPoint(),
        QPoint(0, 120 * notches),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(widget, event)
    return event


class WheelGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.guard = install_wheel_guard(self.app)
        self.addCleanup(self.app.removeEventFilter, self.guard)
        self.area = QScrollArea()
        self.addCleanup(self.area.deleteLater)
        page = QWidget()
        layout = QVBoxLayout(page)
        self.number = NumberBox()  # Studio's own field
        self.number.setRange(0, 100)
        self.number.setValue(50)
        self.count = QSpinBox()
        self.count.setValue(5)
        self.choice = QComboBox()
        self.choice.addItems(["first", "second", "third"])
        self.choice.setCurrentIndex(1)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setValue(50)
        self.tabs = QTabBar()  # the steps of a workspace
        for title in ("Wing", "Endurance", "Optimise"):
            self.tabs.addTab(title)
        self.tabs.setCurrentIndex(1)
        self.text = QLineEdit()
        self.controls = (self.number, self.count, self.choice, self.slider, self.tabs)
        for widget in (*self.controls, self.text):
            layout.addWidget(widget)
        page.setMinimumHeight(2000)
        self.area.setWidget(page)
        self.area.resize(300, 200)
        self.area.show()
        self.area.activateWindow()
        self.text.setFocus()  # typing elsewhere on the page
        self.app.processEvents()

    def values(self):
        return (
            self.number.value(),
            self.count.value(),
            self.choice.currentIndex(),
            self.slider.value(),
            self.tabs.currentIndex(),
        )

    def test_only_scroll_bars_and_text_are_left_alone(self):
        self.assertTrue(all(guarded(widget) for widget in self.controls))
        self.assertFalse(guarded(self.area.verticalScrollBar()))
        self.assertFalse(guarded(self.text))

    def test_the_wheel_no_longer_gives_a_control_the_focus(self):
        for widget in (self.number, self.count, self.choice):
            with self.subTest(control=type(widget).__name__):
                self.assertEqual(
                    widget.focusPolicy(), Qt.FocusPolicy.StrongFocus
                )  # Qt sets WheelFocus
        self.assertEqual(
            self.slider.focusPolicy(), QSlider().focusPolicy()
        )  # already without the wheel
        self.assertEqual(self.tabs.focusPolicy(), QTabBar().focusPolicy())  # likewise

    def test_the_wheel_passes_over_controls_without_the_focus(self):
        before = self.values()
        for widget in self.controls:
            with self.subTest(control=type(widget).__name__):
                self.assertFalse(widget.hasFocus())
                self.assertFalse(
                    wheel(widget, -1).isAccepted()
                )  # so Qt offers it to the scroll area
        self.assertEqual(self.values(), before)
        # Without the guard the same turns change every control: the events above would have reached them.
        self.app.removeEventFilter(self.guard)
        for widget in self.controls:
            wheel(widget, -1)
        changed = [new != old for new, old in zip(self.values(), before)]
        self.assertEqual(changed, [True] * len(self.controls))

    def test_a_control_that_the_user_clicked_into_takes_the_wheel(self):
        self.number.setFocus()
        self.assertTrue(wheel(self.number, 1).isAccepted())
        self.assertEqual(self.number.value(), 51)
        self.choice.setFocus()
        wheel(self.choice, -1)
        self.assertEqual(self.choice.currentIndex(), 2)
        self.assertEqual(self.number.value(), 51)

    def test_the_page_still_scrolls_with_the_wheel(self):
        bar = self.area.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        wheel(bar, -1)
        self.assertGreater(bar.value(), 0)


if __name__ == "__main__":
    unittest.main()
