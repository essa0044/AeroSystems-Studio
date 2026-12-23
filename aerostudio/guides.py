"""Offline engineering guides and source notes.

The guides and the files they link to are named by their repository path, such as docs/dc-feeder.md, and found
through aerostudio.resources, so that they open in a source checkout, the Windows build and an installed wheel
(review finding SHELL-08). A link that leaves the repository is ignored.
"""

from collections import Counter
from pathlib import PurePosixPath
import posixpath
import re

from PySide6.QtCore import QSignalBlocker, QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
)

from . import resources

# The folder that holds the package: the repository in a source checkout, the build's folder in the Windows
# build, site-packages for a wheel. The Windows package check and some tests import it; the guides themselves
# find files through aerostudio.resources.
ROOT = resources.ROOT
# Besides LICENSE, the kinds of file that a guide shows and links to
READABLE = (".md", ".txt", ".json", ".drg", ".py", ".csv")
HOW_TO = (
    "Workspace guide"  # a section for each page, and for each step of the pages with several tasks
)
GUIDES = {
    HOW_TO: "workspaces.md",
    "First experiments": "first-experiments.md",
    "Sandbox": "sandbox.md",
    "Plan a flight test": "flight-test-plan.md",
    "University labs": "university-labs.md",
    "Teaching notes": "teaching-notes.md",
    "Trainer flight": "trainer-flight.md",
    "Survey missions": "survey-missions.md",
    "Measured battery lab": "measured-battery-lab.md",
    "DC feeder": "dc-feeder.md",
    "Mass properties": "mass-properties.md",
    "Start a study": "workbench-guide.md",
    "Systems uncertainty": "uncertainty.md",
    "Prediction records": "prediction-records.md",
    "Reconciliation report": "reconciliation-report.md",
    "Assignments and grading": "grader.md",
    "Electrical loads": "electrical-loads.md",
    "Battery performance": "battery-data.md",
    "Model evidence": "model-evidence.md",
    "Equipment data": "component-data.md",
    "Airfoil measurements": "aerodynamics-data.md",
    "Electric endurance chain": "endurance.md",
    "Flight power check": "flight-power.md",
    "Shared electric aircraft": "shared-aircraft.md",
    "Design optimisation": "design-sweeps.md",
    "Propeller and motor checks": "drive-validation.md",
    "OpenVSP geometry": "openvsp-geometry.md",
    "JSBSim aircraft from a design": "jsbsim-airframe.md",
    "Engineering report": "engineering-report.md",
    "Headless experiments": "lab-api.md",
    "Structural materials": "structures-data.md",
    "Research and user feedback": "research-notes.md",
    "Ask the guides": "tutor.md",
    "Licences and notices": "third-party-notices.md",
}


def show_markdown(browser, text):
    """Show a guide's Markdown in a QTextBrowser, from its start.

    Qt loses the text that follows an HTML tag which it does not know, such as <tool>, or a <br> in a table. So a line
    break becomes a space, and a text with any tag but <sub> is read without HTML, which shows its tags as written. A <
    that a backslash makes plain text starts no tag.
    """
    text = re.sub(r"<br ?/?>", " ", text)
    features = QTextDocument.MarkdownDialectGitHub
    if re.search(r"(?<!\\)(?:\\\\)*<(?!/?sub>)[/!?a-zA-Z]", text):
        features |= QTextDocument.MarkdownNoHTML
    browser.document().setMarkdown(text, features)
    browser.setTextCursor(
        QTextCursor(browser.document())
    )  # Qt scrolls to the cursor when the window first shows


class Guides(QDialog):
    def __init__(self, topic, parent=None):
        super().__init__(parent)
        self.resize(760, 580)
        self.setWindowTitle("Engineering guides and data")
        layout = QVBoxLayout(self)
        self.current = (
            None  # the file shown; None while a message, such as a file not installed, shows
        )
        self.location = (
            None  # its repository path, such as docs/dc-feeder.md, against which links resolve
        )
        self.section = None  # the only one shown, if not the whole guide
        self.history = []  # (repository path, section, scroll position) of each page that Back returns to
        toolbar = QHBoxLayout()
        layout.addLayout(toolbar)
        self.back = QPushButton("Back")
        self.back.setEnabled(False)
        self.back.setShortcut(QKeySequence(QKeySequence.StandardKey.Back))
        self.back.clicked.connect(self.go_back)
        toolbar.addWidget(self.back)
        self.topics = QComboBox()
        self.topics.addItems(GUIDES)
        toolbar.addWidget(self.topics, 1)
        self.reader = QTextBrowser()
        self.reader.setOpenLinks(False)
        self.reader.anchorClicked.connect(self.follow)
        self.reader.document().setDocumentMargin(16)
        layout.addWidget(self.reader, 1)
        self.topics.currentTextChanged.connect(self.open_topic)
        self.open_topic(topic)
        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)

    def open_topic(self, title):
        self.display(f"docs/{GUIDES[title]}")

    def display(self, name, *, remember=True, fragment=""):
        """Show a repository file, such as docs/dc-feeder.md, wherever this copy of Studio keeps it."""
        try:
            name = resources.repository_path(name)
        except ValueError:  # a path that leaves the repository
            return
        if name.name != "LICENSE" and name.suffix.lower() not in READABLE:
            return
        if fragment and name == self.location:
            if remember:
                self.remember_position()
            self.focus_fragment(fragment)
            return
        try:
            path = resources.path(name)
            content = path.read_text(encoding="utf-8-sig", errors="replace")
        except (
            OSError
        ) as err:  # a file that this copy leaves out (NotInstalled), or one that cannot be read
            path, content = None, str(err)
        if remember and self.location is not None and (self.section or self.location != name):
            self.remember_position()
        self.section = None
        # While a message shows, no page is current: Back returns to the page before it, and any guide can be
        # chosen from the list, including the one the link was in.
        self.current, self.location = path, (name if path else None)
        self.back.setEnabled(bool(self.history))
        with QSignalBlocker(self.topics):
            title = next(
                (title for title, file in GUIDES.items() if name == PurePosixPath("docs", file)),
                None,
            )
            self.topics.setPlaceholderText(name.name)
            self.topics.setCurrentIndex(self.topics.findText(title) if title and path else -1)
        if path is None:
            self.reader.setPlainText(content)
            return
        base = QUrl.fromLocalFile(str(path))
        self.reader.document().setBaseUrl(base)
        if path.suffix.lower() == ".md":
            show_markdown(self.reader, content)
        else:
            self.reader.setPlainText(content)
        self.reader.verticalScrollBar().setValue(0)
        if fragment:
            self.focus_fragment(fragment)

    def show_section(self, heading):
        """Show one section of this guide on its own, with a link to the rest. Return whether the guide has it."""
        text = self.current.read_text(encoding="utf-8") if self.current else ""
        found = re.search(rf"^## {re.escape(heading)}\n.*?(?=^## |\Z)", text, re.M | re.S)
        if found:
            self.section = heading
            show_markdown(self.reader, f"{found.group()}\n[All pages]({self.location.name})\n")
        return found is not None

    def remember_position(self):
        self.history.append((self.location, self.section, self.reader.verticalScrollBar().value()))
        self.back.setEnabled(True)

    def go_back(self):
        if self.history:
            name, section, scroll = self.history.pop()
            self.display(name, remember=False)
            if section:
                self.show_section(section)
            self.reader.verticalScrollBar().setValue(scroll)

    def focus_section(self, heading, *, fragment=False):
        block, seen = self.reader.document().begin(), Counter()
        while block.isValid():
            if block.blockFormat().headingLevel():
                title = block.text()
                if fragment:
                    title = re.sub(r"[^\w\s-]", "", title.lower()).replace(" ", "-")
                    seen[title] += 1
                    if seen[title] > 1:  # a repeated heading gets -1, -2 and so on, as on GitHub
                        title += f"-{seen[title] - 1}"
                if title == heading:
                    self.reader.setTextCursor(QTextCursor(block))
                    self.start_at_cursor()
                    return True
            block = block.next()
        return False

    def start_at_cursor(self):
        """Scroll until the cursor's line, such as a linked heading, is the first one, with its text below it."""
        self.reader.document().size()  # finishes the layout, on which the scroll bar's range depends
        bar = self.reader.verticalScrollBar()
        bar.setValue(bar.value() + self.reader.cursorRect().top())

    def showEvent(self, event):
        super().showEvent(event)
        if self.reader.textCursor().position():  # Qt has just scrolled this line to the bottom
            self.start_at_cursor()

    def focus_fragment(self, fragment):
        if not self.focus_section(fragment, fragment=True):
            self.reader.scrollToAnchor(fragment)

    def follow(self, target):
        if target.scheme() == "https":
            QDesktopServices.openUrl(target)
        elif target.isRelative() and self.location is not None:
            # A link is relative to the page's repository path, such as ../examples/… from docs/, so it resolves
            # wherever this copy keeps the files; display() ignores a link that leaves the repository.
            link = target.path()
            name = (
                posixpath.join(posixpath.dirname(str(self.location)), link)
                if link
                else self.location
            )
            self.display(name, fragment=target.fragment())
        elif (
            target.isLocalFile() and (name := resources.relative(target.toLocalFile())) is not None
        ):
            self.display(name, fragment=target.fragment())  # a file URL inside Studio's own files
