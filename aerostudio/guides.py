"""Offline engineering guides and source notes."""
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QUrl
from PySide6.QtGui import QDesktopServices, QTextCursor
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QHBoxLayout,
                               QPushButton, QTextBrowser, QVBoxLayout)


ROOT = Path(__file__).resolve().parents[1]
GUIDES = {
    "Start a study": "workbench-guide.md",
    "Systems uncertainty": "uncertainty.md",
    "Electrical loads": "electrical-loads.md",
    "Battery performance": "battery-data.md",
    "Model evidence": "model-evidence.md",
    "Equipment data": "component-data.md",
    "Airfoil measurements": "aerodynamics-data.md",
    "Structural materials": "structures-data.md",
    "Research and user feedback": "research-notes.md",
    "Licences and notices": "third-party-notices.md",
}


class Guides(QDialog):
    def __init__(self, topic, parent=None):
        super().__init__(parent)
        self.resize(760, 580)
        self.setWindowTitle("Engineering guides and data")
        layout = QVBoxLayout(self)
        self.current = None
        self.history = []
        toolbar = QHBoxLayout()
        layout.addLayout(toolbar)
        self.back = QPushButton("Back")
        self.back.setEnabled(False)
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
        self.display(ROOT / "docs" / GUIDES[title])

    def display(self, path, *, remember=True):
        path = path.resolve()
        if not path.is_relative_to(ROOT) or path.suffix.lower() not in (".md", ".txt", ".json", ".drg", ".py"):
            return
        try:
            content = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as err:
            self.reader.setPlainText(str(err))
            return
        if remember and self.current and self.current != path:
            self.history.append((self.current, self.reader.verticalScrollBar().value()))
        self.current = path
        self.back.setEnabled(bool(self.history))
        with QSignalBlocker(self.topics):
            title = next((name for name, file in GUIDES.items() if path == ROOT / "docs" / file), None)
            self.topics.setPlaceholderText(path.name)
            self.topics.setCurrentIndex(self.topics.findText(title) if title else -1)
        base = QUrl.fromLocalFile(str(path))
        self.reader.document().setBaseUrl(base)
        if path.suffix.lower() == ".md":
            self.reader.setMarkdown(content)
        else:
            self.reader.setPlainText(content)
        self.reader.verticalScrollBar().setValue(0)

    def go_back(self):
        if self.history:
            path, scroll = self.history.pop()
            self.display(path, remember=False)
            self.reader.verticalScrollBar().setValue(scroll)

    def focus_section(self, heading):
        block = self.reader.document().begin()
        while block.isValid():
            if block.blockFormat().headingLevel() and block.text() == heading:
                self.reader.setTextCursor(QTextCursor(block))
                self.reader.ensureCursorVisible()
                return
            block = block.next()

    def follow(self, target):
        if target.scheme() == "https":
            QDesktopServices.openUrl(target)
        elif target.isLocalFile() or target.isRelative():
            url = QUrl.fromLocalFile(str(self.current)).resolved(target)
            self.display(Path(url.toLocalFile()))
            if target.fragment():
                self.reader.scrollToAnchor(target.fragment())
