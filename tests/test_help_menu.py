import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from aerostudio import __version__, resources
from aerostudio.guides import Guides
from aerostudio.window import Studio

ROOT = Path(__file__).resolve().parent.parent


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

    def test_guide_links_resolve_where_a_wheel_installs_them(self):
        # A wheel keeps docs/ and examples/ inside the package (pyproject.toml), so a guide's links resolve
        # through aerostudio.resources by repository path, not beside the guide's file (review finding SHELL-08)
        site = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        package, licences = site / "aerostudio", site / "aerosystems_studio-1.0.dist-info" / "licenses"
        copies = {"docs/model-evidence.md": package / "_docs" / "model-evidence.md",
                  "docs/dc-feeder.md": package / "_docs" / "dc-feeder.md",
                  "examples/two-bus-survey.json": package / "_examples" / "two-bus-survey.json",
                  "aerostudio/model.py": package / "model.py", "LICENSE": licences / "LICENSE"}
        for name, copy in copies.items():
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, copy)
        guide_page = copies["docs/model-evidence.md"]
        with (patch.object(resources, "ROOT", site), patch.object(resources, "PACKAGE", package),
              patch.object(resources, "checkout", return_value=False),
              patch.object(resources, "licences", return_value=licences)):
            guide = Guides("Model evidence", self.window)
            self.addCleanup(guide.deleteLater)
            self.assertEqual(guide.current, guide_page)
            for link, name in (("../examples/two-bus-survey.json", "examples/two-bus-survey.json"),
                               ("../aerostudio/model.py", "aerostudio/model.py"), ("../LICENSE", "LICENSE")):
                with self.subTest(link=link):
                    guide.follow(QUrl(link))
                    self.assertEqual(guide.current, copies[name])
                    first_line = copies[name].read_text(encoding="utf-8").splitlines()[0]
                    self.assertEqual(guide.reader.toPlainText().splitlines()[0], first_line)
                    guide.go_back()
                    self.assertEqual(guide.current, guide_page)
            # The wheel leaves out the tests, so their files show a message in the page's place
            guide.follow(QUrl("../tests/data/pyulog/LICENSE"))
            self.assertEqual(guide.reader.toPlainText(),
                             "tests/data/pyulog/LICENSE is not installed with this copy of AeroSystems Studio.")
            self.assertIsNone(guide.current)
            self.assertIsNone(guide.location)  # the message is no page, so it never enters the history
            self.assertEqual(guide.topics.currentIndex(), -1)  # so any guide can be chosen, this one included
            self.assertTrue(guide.back.isEnabled())
            guide.back.click()  # Back leaves the message for the guide
            self.assertEqual(guide.current, guide_page)
            self.assertEqual(guide.topics.currentText(), "Model evidence")
            self.assertFalse(guide.back.isEnabled())
            # A guide chosen from the list while the message shows: Back returns to the page with the link, not to
            # the message
            guide.follow(QUrl("../tests/data/pyulog/LICENSE"))
            guide.topics.setCurrentIndex(guide.topics.findText("DC feeder"))
            self.assertEqual(guide.current, copies["docs/dc-feeder.md"])
            self.assertEqual([str(name) for name, _ in guide.history], ["docs/model-evidence.md"])
            guide.back.click()
            self.assertEqual((guide.current, guide.topics.currentText()), (guide_page, "Model evidence"))
            self.assertFalse(guide.back.isEnabled())
            guide.follow(QUrl("../tests/data/pyulog/LICENSE"))
            guide.topics.setCurrentIndex(guide.topics.findText("Model evidence"))
            self.assertEqual(guide.current, guide_page)
            self.assertEqual([str(name) for name, _ in guide.history], ["docs/model-evidence.md"])

    def test_links_that_leave_studios_files_change_nothing_and_open_nothing(self):
        # Whatever form a link takes, the guide viewer opens only Studio's own files (review finding SHELL-08)
        outside = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "outside.md"
        outside.write_text("# Outside Studio\n", encoding="utf-8")
        guide = Guides("Licences and notices", self.window)
        self.addCleanup(guide.deleteLater)
        page, text = guide.current, guide.reader.toPlainText()
        opened = []
        real_open = io.open

        def record(file, *args, **kwargs):
            opened.append(file)
            return real_open(file, *args, **kwargs)

        links = ("../../outside.md", "../" * 40 + "outside.md", "..\\..\\outside.md",  # above the repository
                 "/etc/hosts", "./D:/outside.md", "./dc-feeder.md:hidden",  # absolute, or a drive in a later step
                 "//server/share/outside.md", "file://server/share/outside.md",  # a network share
                 "file:../outside.md", outside.as_uri(), "C:/Windows/win.ini")  # files outside Studio's own
        with patch.object(io, "open", record), patch.object(QDesktopServices, "openUrl") as browse:
            for link in links:
                with self.subTest(link=link):
                    guide.follow(QUrl(link))
                    self.assertEqual((guide.current, guide.reader.toPlainText()), (page, text))
                    self.assertEqual(guide.history, [])
        browse.assert_not_called()
        self.assertEqual([file for file in opened if not isinstance(file, int)
                          and not Path(file).resolve().is_relative_to(ROOT)], [])
        guide.follow(QUrl("../LICENSE"))  # a link inside the repository still opens
        self.assertEqual(guide.current, ROOT / "LICENSE")

    def test_links_to_files_the_viewer_does_not_show_change_nothing(self):
        # Folders and design-tool outputs, such as an AVL .st file, are not text that a guide shows
        guide = Guides("Licences and notices", self.window)
        self.addCleanup(guide.deleteLater)
        page, text = guide.current, guide.reader.toPlainText()
        for link in ("../examples/design-tools/avl-synthetic-airframe.st", "../examples/measured/"):
            with self.subTest(link=link):
                self.assertTrue(resources.path(link.removeprefix("../")).exists())
                guide.follow(QUrl(link))
                self.assertEqual((guide.current, guide.reader.toPlainText(), guide.history), (page, text, []))
