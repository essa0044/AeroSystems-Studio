import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from aerostudio import __version__
from aerostudio.guides import Guides
from aerostudio.window import Studio


class HelpMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = Studio()
        self.window.show()
        self.window.activateWindow()
        self.app.processEvents()
        self.addCleanup(self.window.close)
        self.addCleanup(self.window.deleteLater)

    def help_actions(self):
        menu = next(action.menu() for action in self.window.menuBar().actions()
                    if action.text().replace("&", "") == "Help")
        return {action.text(): action for action in menu.actions()}

    def test_f1_opens_guide_for_current_workspace(self):
        self.window.nav[self.window.pages.indexOf(self.window.structures)].click()
        with patch("aerostudio.window.Guides", autospec=True) as guides:
            QTest.keyClick(self.window, Qt.Key_F1)
            self.app.processEvents()
            guides.assert_called_once_with("Structural materials", self.window)

    def test_licences_and_about_dialogs_open_from_help(self):
        contents = []
        def capture():
            dialog = self.app.activeModalWidget()
            if isinstance(dialog, Guides):
                contents.append(dialog.reader.toPlainText())
            elif isinstance(dialog, QMessageBox):
                contents.append(dialog.text())
            if dialog:
                dialog.accept()

        actions = self.help_actions()
        for name in ("Licences and notices", "About AeroSystems Studio"):
            QTimer.singleShot(0, capture)
            actions[name].trigger()
        self.assertIn("UIUC Low-Speed Airfoil Test", contents[0])
        self.assertIn("shiboken6", contents[0].lower())
        self.assertIn(f"AeroSystems Studio {__version__}", contents[1])
        self.assertIn("JSBSim", contents[1])

    def test_survey_guide_opens_at_its_science_section(self):
        self.window.show_workspace("survey")
        observed = []
        def capture():
            dialog = self.app.activeModalWidget()
            if isinstance(dialog, Guides):
                observed.append(dialog.reader.textCursor().block().text())
                dialog.accept()
        QTimer.singleShot(0, capture)
        self.window.open_guides()
        self.assertEqual(observed, ["Survey flight"])
