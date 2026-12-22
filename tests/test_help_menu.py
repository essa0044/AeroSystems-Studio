import io
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QTextBrowser

from aerostudio import __version__, resources, settings, tutor
from aerostudio.guides import HOW_TO, Guides, show_markdown
from aerostudio.tutor_panel import AskGuides
from aerostudio.tutor_setup import TutorSetup
from aerostudio.window import Studio

ROOT = Path(__file__).resolve().parent.parent


class HelpMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(settings.temporary())  # the tutor has not been asked about
        self.window = Studio()
        self.window.show()
        self.window.activateWindow()
        self.app.processEvents()
        self.addCleanup(self.window.close)
        self.addCleanup(self.window.deleteLater)

    def help_actions(self):
        menu = next(
            action.menu()
            for action in self.window.menuBar().actions()
            if action.text().replace("&", "") == "Help"
        )
        return {action.text(): action for action in menu.actions()}

    def test_f1_opens_guide_for_current_workspace(self):
        self.window.nav[self.window.pages.indexOf(self.window.structures)].click()
        with patch("aerostudio.window.Guides", autospec=True) as guides:
            QTest.keyClick(self.window, Qt.Key_F1)
            self.app.processEvents()
            guides.assert_called_once_with(HOW_TO, self.window)
            guides.return_value.show_section.assert_called_once_with("Structures")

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

    def test_ask_the_guides_opens_from_help_and_gives_up_its_request_at_the_end(self):
        seen = []

        def look():
            dialog = self.app.activeModalWidget()
            seen.append((type(dialog), dialog.windowTitle(), dialog.parent()))
            dialog.job = Mock()
            QDialog.done(dialog, 0)  # ends exec() as quitting does, without AskGuides.done()
            seen.append(dialog)

        QTimer.singleShot(0, look)
        self.help_actions()["Ask the guides…"].trigger()
        self.assertEqual(seen[0], (AskGuides, "Ask the guides", self.window))
        seen[1].job.cancelled.set.assert_called_once_with()

    def test_set_up_the_tutor_follows_ask_the_guides_and_answers_the_home_page(self):
        names = list(self.help_actions())
        self.assertEqual(names[names.index("Ask the guides…") + 1], "Set up the tutor…")
        self.window.show_workspace("home")
        self.assertTrue(self.window.home.tutor_card.isVisible())
        # The answer reaches the Home page from any workspace
        self.window.show_workspace("structures")
        seen = []

        def answer():
            dialog = self.app.activeModalWidget()
            seen.append((type(dialog), dialog.windowTitle(), dialog.parent()))
            deadline = time.monotonic() + 10
            while dialog.job is not None and time.monotonic() < deadline:
                self.app.processEvents()
            dialog.use_button.click()

        with patch.object(tutor, "ollama_models", return_value=tutor.Ollama(("test-model",))):
            QTimer.singleShot(0, answer)
            self.help_actions()["Set up the tutor…"].trigger()
        self.assertEqual(seen, [(TutorSetup, "Set up the tutor", self.window)])
        self.assertEqual(settings.tutor(), (settings.OLLAMA, "test-model"))
        self.window.show_workspace("home")
        self.assertTrue(self.window.home.tutor_card.isHidden())

    def test_set_up_the_tutor_gives_up_its_check_at_the_end(self):
        started, jobs = threading.Event(), []

        def slow(address=None, cancelled=None):
            started.set()
            cancelled.wait(10)
            raise tutor.TutorError("The request was cancelled.")

        def end():
            dialog = self.app.activeModalWidget()
            started.wait(5)
            jobs.append(dialog.job)
            QDialog.done(dialog, 0)  # ends exec() as quitting does, without TutorSetup.done()

        with patch.object(tutor, "ollama_models", slow):
            QTimer.singleShot(0, end)
            self.help_actions()["Set up the tutor…"].trigger()
        (job,) = jobs
        self.assertTrue(job.cancelled.is_set())
        self.assertTrue(job.ended.is_set())  # its worker has ended with the window
        self.assertEqual(settings.tutor(), (settings.UNANSWERED, ""))

    def test_a_guide_opens_at_its_start(self):
        guides = Guides("Ask the guides")
        self.addCleanup(guides.deleteLater)
        self.addCleanup(guides.close)
        guides.show()
        self.app.processEvents()
        bar = guides.reader.verticalScrollBar()
        self.assertEqual(bar.value(), 0)
        self.assertGreater(bar.maximum(), 0)

    def test_a_linked_section_is_shown_from_its_heading_down(self):
        guides = Guides("Ask the guides")
        self.addCleanup(guides.deleteLater)
        self.addCleanup(guides.close)
        for part in (
            "what-studio-checks",
            "which-guides-it-quotes",
            "ask-a-question",
        ):  # the first before it shows
            guides.focus_fragment(part)
            guides.show()
            self.app.processEvents()
            self.assertLess(abs(guides.reader.cursorRect().top()), 40, part)

    def test_text_after_an_html_tag_is_shown(self):
        browser = QTextBrowser()
        show_markdown(
            browser,
            "## One\n\nMade by <tool> <version>.\n\n| A | B |\n|---|---|\n| x<br>y | z |\n\n## Two\n\nEnd.",
        )
        self.assertEqual(
            browser.toPlainText().split("\n"),
            ["One", "Made by <tool> <version>.", "A", "B", "x y", "z", "", "Two", "End."],
        )
        # A tag's bracket that a backslash makes plain text is no tag
        show_markdown(browser, r"Is a\<b\>? I<sub>y</sub> = hb³/12")
        self.assertEqual(browser.toPlainText(), "Is a<b>? Iy = hb³/12")

    def test_a_repeated_heading_is_found_by_its_number(self):
        guides = Guides("First experiments")
        self.addCleanup(guides.deleteLater)
        show_markdown(
            guides.reader, "# A\n\n## Same\n\nfirst\n\n## Same\n\nsecond\n\n## Same\n\nthird"
        )
        for fragment, text in (("same", "first"), ("same-1", "second"), ("same-2", "third")):
            self.assertTrue(guides.focus_section(fragment, fragment=True))
            self.assertEqual(guides.reader.textCursor().block().next().text(), text)
        self.assertFalse(guides.focus_section("same-3", fragment=True))

    def test_the_guide_button_shows_the_section_of_the_step(self):
        self.window.show_workspace("survey")
        self.window.survey.steps.show_step("Mission")
        observed = []

        def capture():
            dialog = self.app.activeModalWidget()
            if isinstance(dialog, Guides):
                observed.append(dialog.reader.textCursor().block().text())
                dialog.accept()

        QTimer.singleShot(0, capture)
        self.window.guide_button.click()
        self.assertEqual(observed, ["Survey flight: Mission"])

    def test_guide_links_resolve_where_a_wheel_installs_them(self):
        # A wheel keeps docs/ and examples/ inside the package (pyproject.toml), so a guide's links resolve
        # through aerostudio.resources by repository path, not beside the guide's file (review finding SHELL-08)
        site = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        package, licences = (
            site / "aerostudio",
            site / "aerosystems_studio-1.0.dist-info" / "licenses",
        )
        copies = {
            "docs/model-evidence.md": package / "_docs" / "model-evidence.md",
            "docs/dc-feeder.md": package / "_docs" / "dc-feeder.md",
            "examples/two-bus-survey.json": package / "_examples" / "two-bus-survey.json",
            "aerostudio/model.py": package / "model.py",
            "LICENSE": licences / "LICENSE",
        }
        for name, copy in copies.items():
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, copy)
        guide_page = copies["docs/model-evidence.md"]
        with (
            patch.object(resources, "ROOT", site),
            patch.object(resources, "PACKAGE", package),
            patch.object(resources, "checkout", return_value=False),
            patch.object(resources, "licences", return_value=licences),
        ):
            guide = Guides("Model evidence", self.window)
            self.addCleanup(guide.deleteLater)
            self.assertEqual(guide.current, guide_page)
            for link, name in (
                ("../examples/two-bus-survey.json", "examples/two-bus-survey.json"),
                ("../aerostudio/model.py", "aerostudio/model.py"),
                ("../LICENSE", "LICENSE"),
            ):
                with self.subTest(link=link):
                    guide.follow(QUrl(link))
                    self.assertEqual(guide.current, copies[name])
                    first_line = copies[name].read_text(encoding="utf-8").splitlines()[0]
                    self.assertEqual(guide.reader.toPlainText().splitlines()[0], first_line)
                    guide.go_back()
                    self.assertEqual(guide.current, guide_page)
            # The wheel leaves out the tests, so their files show a message in the page's place
            guide.follow(QUrl("../tests/data/pyulog/LICENSE"))
            self.assertEqual(
                guide.reader.toPlainText(),
                "tests/data/pyulog/LICENSE is not installed with this copy of AeroSystems Studio.",
            )
            self.assertIsNone(guide.current)
            self.assertIsNone(
                guide.location
            )  # the message is no page, so it never enters the history
            self.assertEqual(
                guide.topics.currentIndex(), -1
            )  # so any guide can be chosen, this one included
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
            self.assertEqual([str(name) for name, *_ in guide.history], ["docs/model-evidence.md"])
            guide.back.click()
            self.assertEqual(
                (guide.current, guide.topics.currentText()), (guide_page, "Model evidence")
            )
            self.assertFalse(guide.back.isEnabled())
            guide.follow(QUrl("../tests/data/pyulog/LICENSE"))
            guide.topics.setCurrentIndex(guide.topics.findText("Model evidence"))
            self.assertEqual(guide.current, guide_page)
            self.assertEqual([str(name) for name, *_ in guide.history], ["docs/model-evidence.md"])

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

        links = (
            "../../outside.md",
            "../" * 40 + "outside.md",
            "..\\..\\outside.md",  # above the repository
            "/etc/hosts",
            "./D:/outside.md",
            "./dc-feeder.md:hidden",  # absolute, or a drive in a later step
            "//server/share/outside.md",
            "file://server/share/outside.md",  # a network share
            "file:../outside.md",
            outside.as_uri(),
            "C:/Windows/win.ini",
        )  # files outside Studio's own
        with patch.object(io, "open", record), patch.object(QDesktopServices, "openUrl") as browse:
            for link in links:
                with self.subTest(link=link):
                    guide.follow(QUrl(link))
                    self.assertEqual((guide.current, guide.reader.toPlainText()), (page, text))
                    self.assertEqual(guide.history, [])
        browse.assert_not_called()
        self.assertEqual(
            [
                file
                for file in opened
                if not isinstance(file, int) and not Path(file).resolve().is_relative_to(ROOT)
            ],
            [],
        )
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
                self.assertEqual(
                    (guide.current, guide.reader.toPlainText(), guide.history), (page, text, [])
                )
