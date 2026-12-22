"""Guide shows, for the page and step in front of the user, what it is for and what to do, in the page's own words."""

import ast
import os
import re
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QAbstractButton, QApplication, QComboBox, QLabel, QTabBar, QWidget

from aerostudio import settings
from aerostudio.guides import GUIDES, HOW_TO, Guides
from aerostudio.window import Studio
from aerostudio.workspaces import WORKSPACES
from tests.test_page import themed

ROOT = Path(__file__).parents[1]
WORDS = 120  # in a section, so that nobody has to scroll or to search


def sections():
    """The text of each section of the workspace guide, by its heading."""
    text = (ROOT / "docs" / GUIDES[HOW_TO]).read_text(encoding="utf-8")
    return dict(part.split("\n", 1) for part in re.split(r"^## ", text, flags=re.M)[1:])


def names_on(page):
    """The words on a page's buttons, labels, lists and tabs, also of those that wait for a result."""
    names = set()
    for part in page.findChildren(QWidget):
        if isinstance(part, (QLabel, QAbstractButton)):
            names.add(part.text())
        elif isinstance(part, QComboBox):
            names.update(part.itemText(index) for index in range(part.count()))
        elif isinstance(part, QTabBar):
            names.update(part.tabText(index) for index in range(part.count()))
    return {re.sub(r"&(?=\w)", "", name) for name in names}


class WorkspaceGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.enterClassContext(settings.temporary())
        cls.enterClassContext(themed(cls.app))
        cls.window = Studio()
        cls.addClassCleanup(cls.window.deleteLater)
        cls.addClassCleanup(cls.window.close)
        cls.addClassCleanup(setattr, cls.window, "dirty", False)
        cls.window.flight.first_visit = False  # it would start a flight
        cls.window.show()

    def guides(self):
        """Every page and step with the guide that its Guide button opens."""
        for space in WORKSPACES:
            self.window.show_workspace(space.key)
            steps = getattr(getattr(self.window, space.panel), "steps", None)
            for index in range(steps.bar.count()) if steps else (None,):
                if steps:
                    steps.bar.setCurrentIndex(index)
                guide = self.window.page_guide()
                self.addCleanup(guide.deleteLater)
                yield space.label, f"{space.label}: {steps.current()}" if steps else "", guide

    def test_every_page_and_step_has_a_short_section_of_its_own(self):
        found = sections()
        opened = set()
        for page, step, guide in self.guides():
            guide.show()
            self.app.processEvents()
            text = guide.reader.toPlainText()
            heading, *_, last = text.split("\n")
            split = any(title.startswith(f"{page}: ") for title in found)
            with self.subTest(step or page):
                self.assertEqual(heading, step if split else page)
                self.assertEqual(last, "All pages")
                self.assertLessEqual(len(text.split()), WORDS)
                self.assertEqual(guide.reader.verticalScrollBar().maximum(), 0)  # no scrolling
            guide.close()
            opened.add(heading)
        self.assertEqual(opened, set(found))  # and no section is left over

    def test_a_section_names_what_is_on_its_page(self):
        pages = {space.label: names_on(getattr(self.window, space.panel)) for space in WORKSPACES}
        for heading, text in sections().items():
            names = set(re.findall(r"\*\*(.+?)\*\*", text))
            here = set(pages)
            for page in {heading.split(":")[0], *names & set(pages)}:
                here |= pages[page]
            with self.subTest(heading):
                self.assertTrue(names)
                self.assertEqual(names - here, set())

    def test_back_returns_to_the_section_after_a_link(self):
        self.window.show_workspace("feeder")
        guide = self.window.page_guide()
        self.addCleanup(guide.deleteLater)
        section = guide.reader.toPlainText()
        self.assertFalse(guide.back.isEnabled())
        for link, title, start in (
            ("dc-feeder.md", "DC feeder", "DC feeder"),
            ("workspaces.md", HOW_TO, HOW_TO),  # All pages
        ):
            with self.subTest(link):
                guide.follow(QUrl(link))
                self.assertEqual(guide.topics.currentText(), title)
                self.assertEqual(guide.reader.toPlainText().split("\n")[0], start)
                self.assertNotEqual(guide.reader.toPlainText(), section)
                guide.back.click()
                self.assertEqual(guide.reader.toPlainText(), section)
                self.assertFalse(guide.back.isEnabled())

    def test_an_unknown_section_leaves_the_guide_as_it_is(self):
        guide = Guides(HOW_TO, self.window)
        self.addCleanup(guide.deleteLater)
        text = guide.reader.toPlainText()
        self.assertFalse(guide.show_section("No such page"))
        self.assertEqual(guide.reader.toPlainText(), text)
        guide.follow(QUrl("../tests/no-such-file.md"))  # a message shows in place of a guide
        self.assertFalse(guide.show_section("Home"))

    def test_a_guide_that_studio_names_is_in_the_list(self):
        named = []
        for path in (ROOT / "aerostudio").glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    named += re.findall(r"Guide → (.+)", node.value)
        self.assertGreaterEqual(len(named), 3)
        for text in named:
            with self.subTest(text):
                self.assertTrue(text.startswith(tuple(GUIDES)))


if __name__ == "__main__":
    unittest.main()
