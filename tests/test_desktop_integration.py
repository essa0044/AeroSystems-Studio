import os
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer, QUrl
from PySide6.QtWidgets import QApplication

from aerostudio import model
from aerostudio.guides import GUIDES, Guides
from aerostudio.window import PAGES, Studio
from aerostudio.workspaces import WORKSPACES
from tests.test_page import offered


class DesktopIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = Studio()
        self.window.resize(1050, 720)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        with patch.object(self.window, "confirm_changes", return_value=True):
            self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_sidebar_switches_workspace_and_shows_contextual_guide(self):
        for i, (name, title, _) in enumerate(PAGES):
            nav = self.window.nav[i]
            group = self.window.sidebar.groups.get(WORKSPACES[i].group)
            if group and not group.heading.isChecked():
                group.heading.click()
                self.app.processEvents()
            self.assertTrue(nav.isVisible(), name)
            self.assertFalse(nav.visibleRegion().isEmpty(), name)
            nav.click()
            self.app.processEvents()
            self.assertEqual(self.window.pages.currentIndex(), i)
            self.assertEqual(self.window.heading.text(), title)
            if self.window.pages.currentWidget() is self.window.flight:
                # Leaving the lab before its worker finishes hides its replay.
                loop = QEventLoop()
                timer = QTimer()
                timer.timeout.connect(
                    lambda: loop.quit() if self.window.flight.job is None else None
                )
                timeout = QTimer()
                timeout.setSingleShot(True)
                timeout.timeout.connect(loop.quit)
                try:
                    timer.start(10)
                    timeout.start(10000)
                    if self.window.flight.job:
                        loop.exec()
                finally:  # a polling timer left running once turned a failed wait into a segfault
                    timer.stop()
                    timeout.stop()
                self.assertIsNotNone(self.window.flight.result)
        self.window.nav[self.window.pages.indexOf(self.window.structures)].click()
        actual = []

        def capture_topic():
            dialog = QApplication.activeModalWidget()
            if dialog:
                try:
                    actual.append(dialog.reader.toPlainText().split("\n")[0])
                finally:
                    dialog.reject()

        self.assertEqual(self.window.guide_button.text(), "Guide")
        self.assertTrue(self.window.guide_button.isVisible())
        QTimer.singleShot(0, capture_topic)
        self.window.guide_button.click()
        self.assertEqual(actual, ["Structures"])

    def test_library_install_populates_beam_fixture_and_follows_mass_edits(self):
        w = self.window
        w.nav[w.pages.indexOf(w.library)].click()
        w.library.search.setText("Victron AGM 15Ah")
        kind = w.library.selected_kind
        self.assertEqual(kind, "victron_agm_15ah")
        w.library.install.click()
        self.assertIs(w.pages.currentWidget(), w.editor)
        part = w.editor.current
        self.assertEqual(part.kind, kind)
        w.nav[w.pages.indexOf(w.structures)].click()
        fixture = w.structures
        fixture.load.setCurrentIndex(fixture.load.findData(part.id))
        self.assertFalse(offered(fixture.mass))
        initial = model.effective_spec(part).mass_kg
        self.assertAlmostEqual(fixture.plot.result.load_n, 9.80665 * initial)
        w.nav[w.pages.indexOf(w.editor)].click()
        w.editor.mass.setValue(initial + 1)
        w.nav[w.pages.indexOf(fixture)].click()
        self.assertEqual(fixture.load.currentData(), part.id)
        self.assertAlmostEqual(fixture.plot.result.load_n, 9.80665 * (initial + 1))

    def test_guide_heading_links_scroll_and_back_restores_position(self):
        guides = Guides("Equipment data", self.window)
        guides.show()
        try:
            for topic, link in (
                ("Equipment data", "#battery-discharge-evidence"),
                ("Electrical loads", "component-data.md#battery-discharge-evidence"),
            ):
                with self.subTest(topic=topic):
                    guides.open_topic(topic)
                    self.app.processEvents()
                    source = guides.current
                    scroll = guides.reader.verticalScrollBar()
                    scroll.setValue(30)
                    position = scroll.value()
                    self.assertGreater(position, 0)
                    guides.reader.anchorClicked.emit(QUrl(link))
                    self.app.processEvents()
                    self.assertEqual(guides.topics.currentText(), "Equipment data")
                    self.assertEqual(
                        guides.reader.textCursor().block().text(), "Battery discharge evidence"
                    )
                    self.assertGreater(scroll.value(), position)
                    guides.back.click()
                    self.app.processEvents()
                    self.assertEqual(guides.current, source)
                    self.assertEqual(scroll.value(), position)
        finally:
            guides.close()
            guides.deleteLater()

    def test_all_rendered_local_guide_links_open_readonly_text(self):
        guides = Guides("Model evidence", self.window)
        for title in GUIDES:
            guides.open_topic(title)
            guide_file = guides.current
            block = guides.reader.document().begin()
            links = set()
            while block.isValid():
                cursor = block.begin()
                while not cursor.atEnd():
                    href = cursor.fragment().charFormat().anchorHref()
                    if href and QUrl(href).isRelative():
                        links.add(href)
                    cursor += 1
                block = block.next()
            for href in links:
                with self.subTest(topic=title, link=href):
                    guides.open_topic(title)
                    link = QUrl.fromLocalFile(str(guide_file)).resolved(QUrl(href))
                    guides.reader.anchorClicked.emit(link)
                    self.assertEqual(guides.current, Path(link.toLocalFile()).resolve())
                    self.assertTrue(guides.reader.isReadOnly())
                    self.assertTrue(guides.reader.toPlainText().strip())
                    self.assertTrue(guides.back.isEnabled())
                    guides.back.click()
                    self.assertEqual(guides.current, guide_file)
                    self.assertEqual(guides.topics.currentText(), title)
