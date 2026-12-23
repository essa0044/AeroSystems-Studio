"""The sidebar shows Home, Sandbox, one open group and Instructor, so that a new user is not met by every workspace at once."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QLabel

from aerostudio import __version__
from aerostudio.sidebar import Sidebar
from aerostudio.window import Studio
from aerostudio.workspaces import GROUPS, WORKSPACES, WORKSPACES_BY_KEY

ALWAYS = ["home", "sandbox", "instructor"]  # whichever group is open


class SidebarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.sidebar = Sidebar()
        self.sidebar.resize(175, 700)
        self.sidebar.show()
        self.app.processEvents()
        self.addCleanup(self.sidebar.deleteLater)

    def shown(self):
        return [key for key, entry in self.sidebar.buttons.items() if entry.isVisible()]

    def in_group(self, name):
        return {workspace.key for workspace in WORKSPACES if workspace.group == name}

    def test_every_workspace_has_an_entry_that_says_what_it_is_for(self):
        self.assertEqual(set(self.sidebar.buttons), set(WORKSPACES_BY_KEY))
        self.assertEqual(tuple(self.sidebar.groups), GROUPS)
        for key, entry in self.sidebar.buttons.items():
            workspace = WORKSPACES_BY_KEY[key]
            self.assertEqual((entry.text(), entry.toolTip()), (workspace.label, workspace.caption))
            self.assertTrue(entry.toolTip().endswith("."), key)
        # A group without a workspace would be a heading that opens nothing.
        self.assertTrue(all(self.in_group(name) for name in GROUPS))

    def test_home_shows_only_the_group_headings(self):
        self.sidebar.select(WORKSPACES_BY_KEY["home"])
        self.assertEqual(self.shown(), ALWAYS)
        for group in self.sidebar.groups.values():
            self.assertTrue(group.heading.isVisible())
            self.assertFalse(group.heading.isChecked())
        entries = [self.sidebar.buttons[key] for key in ALWAYS]
        tops = [w.mapTo(self.sidebar, w.rect().topLeft()).y() for w in entries]
        headings = [
            group.heading.mapTo(self.sidebar, group.heading.rect().topLeft()).y()
            for group in self.sidebar.groups.values()
        ]
        self.assertEqual([*tops[:2], *headings, tops[2]], sorted([*tops, *headings]))
        texts = [item.text() for item in self.sidebar.findChildren(QLabel)]
        self.assertIn(f"Version {__version__}", texts)

    def test_one_group_is_open_at_a_time(self):
        self.sidebar.select(WORKSPACES_BY_KEY["survey"])
        self.assertEqual(set(self.shown()), {*ALWAYS} | self.in_group("Simulation"))
        self.assertTrue(self.sidebar.buttons["survey"].isChecked())
        analysis = self.sidebar.groups["Analysis"]
        QTest.mouseClick(analysis.heading, Qt.LeftButton)
        self.assertEqual(set(self.shown()), {*ALWAYS} | self.in_group("Analysis"))
        # The closed group still says that the page showing is one of its own.
        for name, group in self.sidebar.groups.items():
            current = "true" if name == "Simulation" else "false"
            self.assertEqual(group.heading.property("current"), current, name)
        analysis.heading.setFocus()
        QTest.keyClick(analysis.heading, Qt.Key_Space)
        self.assertEqual(self.shown(), ALWAYS)
        self.assertIn("Shows", analysis.heading.accessibleDescription())

    def test_an_entry_asks_for_its_page(self):
        chosen = QSignalSpy(self.sidebar.chosen)
        self.sidebar.open_group("Reports")
        self.sidebar.buttons["predictions"].click()
        self.assertEqual([chosen.at(i)[0] for i in range(chosen.count())], ["predictions"])

    def test_tab_and_the_arrow_keys_go_through_all_that_shows_and_open_nothing(self):
        self.sidebar.select(WORKSPACES_BY_KEY["home"])
        chosen = QSignalSpy(self.sidebar.chosen)
        heading = self.sidebar.groups["Analysis"].heading
        QTest.keyClick(heading, Qt.Key_Space)
        analysis = sorted(
            self.in_group("Analysis"), key=lambda k: WORKSPACES_BY_KEY[k].sidebar_order
        )
        entries = [
            self.sidebar.buttons[key] for key in ("home", "sandbox", *analysis, "instructor")
        ]
        headings = [group.heading for group in self.sidebar.groups.values()]
        after = headings.index(heading) + 1
        shown = [*entries[:2], *headings[:after], *entries[2:-1], *headings[after:], entries[-1]]
        for key in (Qt.Key_Tab, Qt.Key_Down):
            shown[0].setFocus()
            visited = [self.sidebar.focusWidget()]
            for _ in shown[1:]:
                QTest.keyClick(visited[-1], key)
                visited.append(self.sidebar.focusWidget())
            self.assertEqual([entry.text() for entry in visited], [entry.text() for entry in shown])
        self.assertEqual(chosen.count(), 0)
        self.assertTrue(entries[0].isChecked())

    def test_a_page_opened_from_elsewhere_opens_its_group(self):
        window = Studio()
        self.addCleanup(window.deleteLater)
        window.show_workspace("home")
        window.start_experiment("measured-battery")
        self.assertTrue(window.nav_by_key["measured-battery"].isChecked())
        self.assertTrue(window.sidebar.groups["Analysis"].heading.isChecked())
        window.show_workspace("home")
        self.assertFalse(window.sidebar.groups["Analysis"].heading.isChecked())
        window.nav_by_key["home"].click()  # the page that is already open stays marked
        marked = [key for key, entry in window.nav_by_key.items() if entry.isChecked()]
        self.assertEqual(marked, ["home"])


if __name__ == "__main__":
    unittest.main()
