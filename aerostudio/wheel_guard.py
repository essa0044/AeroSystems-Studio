"""The mouse wheel and touchpad scroll the page over fields that the user has not chosen.

Qt gives a spin box or a list the focus when the wheel turns over it, and lets it, or a slider, take the wheel
whether it has the focus or not. Scrolling a workspace with two fingers then changed each value that passed under
the pointer: in the owner's first test of 0.5.0 a design sweep's maximum bay temperature and minimum range went from
Off to values without a click. A value control now takes the wheel only once the user has clicked or tabbed into
it. Until then Qt passes the ignored event on to the control's parents, and the page scrolls.
"""

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QAbstractSlider, QAbstractSpinBox, QComboBox, QScrollBar, QTabBar


def guarded(widget) -> bool:
    """A control that the wheel changes: spin boxes, lists, sliders and tabs, but not a scroll bar."""
    values = (QAbstractSpinBox, QComboBox, QAbstractSlider, QTabBar)
    return isinstance(widget, values) and not isinstance(widget, QScrollBar)


class WheelGuard(QObject):
    """An application event filter that keeps the wheel away from value controls without the focus."""

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.Polish and guarded(watched):
            if watched.focusPolicy() == Qt.FocusPolicy.WheelFocus:
                # Qt would give the control the focus as the wheel turns over it, before this filter sees the event.
                watched.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        elif kind == QEvent.Type.Wheel and guarded(watched) and not watched.hasFocus():
            event.ignore()  # handled here, so the control keeps its value; ignored, so Qt offers it to the parents
            return True
        return False


def install_wheel_guard(app) -> WheelGuard:
    """Filter every widget's events, before the first window is built, so that each control is polished with it."""
    guard = WheelGuard(app)
    app.installEventFilter(guard)
    return guard
