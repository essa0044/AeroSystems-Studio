"""The list of workspaces beside every page: Home, then groups of which one is open at a time."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QFrame, QScrollArea, QVBoxLayout, QWidget

from . import __version__
from .theme import ASSETS, button, label
from .workspaces import GROUPS, WORKSPACES


class _Group(QWidget):
    """A heading that shows or hides its workspaces."""

    def __init__(self, name, toggle):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(1)
        self.heading = button(name, toggle, "group")
        self.heading.setCheckable(True)
        outer.addWidget(self.heading)
        self.body = QWidget()
        self.items = QVBoxLayout(self.body)
        self.items.setContentsMargins(0, 0, 0, 4)
        self.items.setSpacing(1)
        outer.addWidget(self.body)
        self.set_open(False)

    def set_open(self, opened):
        self.heading.setChecked(opened)
        self.heading.setAccessibleDescription(
            "Hides this group's workspaces." if opened else "Shows this group's workspaces."
        )
        name = "chevron-down-light.svg" if opened else "chevron-right-light.svg"
        self.heading.setIcon(QIcon(str(ASSETS / name)))
        self.body.setVisible(opened)

    def set_current(self, current):
        """Mark the heading while its page is showing, so that a closed group still says where one is."""
        self.heading.setProperty("current", "true" if current else "false")
        self.heading.style().unpolish(self.heading)
        self.heading.style().polish(self.heading)


class Sidebar(QScrollArea):
    """Home, a heading for each group and Instructor. Opening a page opens its group and closes the others."""

    chosen = Signal(str)  # a workspace key

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(175)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # Tab goes to its entries
        rail = QFrame()
        rail.setObjectName("rail")
        self.setWidget(rail)
        links = QVBoxLayout(rail)
        links.setContentsMargins(12, 16, 12, 12)
        links.setSpacing(4)
        links.addWidget(label("AeroSystems\nStudio", "brand"))
        links.addSpacing(12)
        self.buttons = {}  # workspace key: its entry
        self.groups = {}
        ordered = sorted(WORKSPACES, key=lambda workspace: workspace.sidebar_order)
        for workspace in ordered:
            if not workspace.group and workspace.sidebar_order < 0:
                links.addWidget(self._entry(workspace))
        for name in GROUPS:
            group = _Group(
                name, lambda checked, name=name: self.open_group(name if checked else "")
            )
            for workspace in ordered:
                if workspace.group == name:
                    entry = self._entry(workspace)
                    entry.setProperty("nested", "true")
                    group.items.addWidget(entry)
            self.groups[name] = group
            links.addWidget(group)
        links.addStretch()
        for workspace in ordered:
            if not workspace.group and workspace.sidebar_order >= 0:
                links.addWidget(self._entry(workspace))
        links.addWidget(label(f"Version {__version__}", "railText"))

    def _entry(self, workspace):
        entry = button(
            workspace.label, lambda checked=False, key=workspace.key: self.chosen.emit(key), "nav"
        )
        entry.setCheckable(True)
        entry.setToolTip(workspace.caption)
        self.buttons[workspace.key] = entry
        return entry

    def open_group(self, name):
        """Show one group's workspaces, or none for an empty name."""
        for key, group in self.groups.items():
            group.set_open(key == name)

    def select(self, workspace):
        """Mark the page that is showing and open its group."""
        for key, entry in self.buttons.items():  # a QButtonGroup would let Tab reach only one entry
            entry.setChecked(key == workspace.key)
        for name, group in self.groups.items():
            group.set_current(name == workspace.group)
        self.open_group(workspace.group)
