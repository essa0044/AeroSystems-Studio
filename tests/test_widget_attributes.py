"""Studio widgets must not hide Qt methods behind instance attributes (review finding SHELL-16).

An attribute such as ``self.width = QSpinBox()`` replaces ``QWidget.width()`` for that widget, so
``panel.width()`` raises TypeError and Qt code that calls the method breaks in confusing ways.
"""

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QWidget

from aerostudio import model
from aerostudio.science import ModelInspector
from aerostudio.window import Studio
from aerostudio.workspaces import WORKSPACES


def hidden_qt_methods(widget):
    """Names of the widget's instance attributes that hide a method of one of its Qt base classes."""
    qt_bases = [base for base in type(widget).__mro__ if base.__module__.startswith("PySide6")]
    return sorted(
        name
        for name, value in vars(widget).items()
        if not callable(value) and any(callable(getattr(base, name, None)) for base in qt_bases)
    )


def studio_clashes(widgets):
    return sorted(
        {
            f"{type(w).__module__}.{type(w).__qualname__}.{name}"
            for w in widgets
            if type(w).__module__.startswith("aerostudio")
            for name in hidden_qt_methods(w)
        }
    )


class WidgetAttributeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @staticmethod
    def close_window(window):
        with patch.object(window, "confirm_changes", return_value=True):
            window.close()
        window.deleteLater()

    def test_no_workspace_widget_hides_a_qt_method(self):
        window = Studio()
        self.addCleanup(self.close_window, window)
        for workspace in WORKSPACES:  # workspaces build their panels when first shown
            window.show_workspace(workspace.key)
        self.app.processEvents()
        self.assertEqual(studio_clashes([window, *window.findChildren(QWidget)]), [])

    def test_model_inspector_does_not_hide_a_qt_method(self):
        dialog = ModelInspector(model.default_project())
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(studio_clashes([dialog, *dialog.findChildren(QWidget)]), [])
        self.assertIsInstance(dialog.depth(), int)  # QPaintDevice.depth() is reachable again

    def test_the_check_catches_a_hidden_method(self):
        widget = QWidget()
        self.addCleanup(widget.deleteLater)
        widget.width = 3  # deliberately hide QWidget.width()
        self.assertEqual(hidden_qt_methods(widget), ["width"])


if __name__ == "__main__":
    unittest.main()
