"""Interactive schematic of the aircraft's shared DC bus."""

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import model
from .theme import card, label, plain_tooltip
from .workspaces import DEFAULT_WORKSPACE, WORKSPACES_BY_KEY


def _rating(part):
    spec = model.effective_spec(part)
    base = model.CATALOG[part.kind]
    ratings = []
    if base.role == "source":
        ratings.append(f"{spec.supply_w:g} W generation")
    if base.role == "storage":
        ratings.append(f"{spec.capacity_wh:g} Wh storage")
    if spec.power_w or not ratings:
        ratings.append(f"{spec.power_w:g} W load")
    return "  ·  ".join(ratings)


class _Node(QPushButton):
    def __init__(self, part, connected=True):
        super().__init__()
        self.title = part.label
        self.detail = _rating(part)
        self.setAccessibleName(f"Edit {part.label}, {self.detail}")
        self.setToolTip(
            plain_tooltip(
                f"{part.label}\n{self.detail}\nOpen in {WORKSPACES_BY_KEY[DEFAULT_WORKSPACE].label}"
            )
        )
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(53)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        color = "#f4faf8" if connected else "#f5f6f7"
        self.setStyleSheet(
            "QPushButton {text-align: left; padding: 5px 12px; background: " + color + ";}"
            "QPushButton:hover, QPushButton:focus {background: #dceeea; border-color: #428b7e;}"
        )
        self._refresh(self.width())

    def _refresh(self, width):
        def shorten(line):
            return (
                self.fontMetrics()
                .elidedText(line, Qt.ElideRight, max(10, width - 32))
                .replace("&", "&&")
            )

        self.setText(shorten(self.title) + "\n" + shorten(self.detail))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh(event.size().width())


class _Wires(QWidget):
    def __init__(self, left, right, first, last):
        super().__init__()
        self.left, self.right = left, right
        self.first, self.last = first, last
        self.setFixedWidth(82)
        self.setMinimumHeight(65)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        mid = QPointF(w / 2, h / 2)
        painter.setPen(QPen(QColor("#5e998e"), 2))
        if self.left:
            painter.drawLine(QPointF(0, mid.y()), mid)
        if self.right:
            painter.drawLine(mid, QPointF(w, mid.y()))
        painter.setPen(QPen(QColor("#17645d"), 4))
        top = mid.y() - 13 if self.first else 0
        bottom = mid.y() + 13 if self.last else h
        painter.drawLine(QPointF(mid.x(), top), QPointF(mid.x(), bottom))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#17645d"))
        painter.drawEllipse(mid, 4.5, 4.5)


class ArchitecturePanel(QWidget):
    selected = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.NoFrame)
        layout.addWidget(self.scroll_area)
        self.signature = None

    def bind(self, project: model.Project):
        signature = tuple(
            (c.id, c.kind, c.label, c.enabled, c.power_w, c.generation_w, c.capacity_wh)
            for c in project.components
        )
        if self.signature == signature:
            return
        self.signature = signature
        budget = model.analyze(project)
        margin_w = (
            round(budget.margin_w) or 0
        )  # a margin that rounds to zero shows no sign and no warning (SC-06)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(12)
        summary, summary_layout = card()
        layout.addWidget(summary)
        summary_layout.addWidget(label("Nominal electrical balance", "section"))
        values = QHBoxLayout()
        summary_layout.addLayout(values)
        for caption, reading in [
            ("Generation", f"{budget.supply_w:,.0f} W"),
            ("Connected load", f"{budget.load_w:,.0f} W"),
            ("Generation margin", f"{margin_w:+,.0f} W"),
            ("Battery capacity", f"{budget.battery_wh:,.0f} Wh"),
        ]:
            col = QVBoxLayout()
            col.setSpacing(2)
            col.addWidget(label(caption, "muted"))
            reading_label = label(reading, "metric")
            if caption == "Generation margin" and margin_w < 0:
                reading_label.setStyleSheet("color: #a64b20;")
            col.addWidget(reading_label)
            values.addLayout(col, 1)

        connected, connections = card()
        layout.addWidget(connected)
        connections.addWidget(label("Power distribution", "section"))
        sources, loads, offline = [], [], []
        for part in project.components:
            spec = model.CATALOG[part.kind]
            if not part.enabled:
                offline.append(part)
            elif spec.role in ("source", "storage"):
                sources.append(part)
            else:
                loads.append(part)
        if sources or loads:
            grid = QGridLayout()
            grid.setHorizontalSpacing(0)
            grid.setVerticalSpacing(0)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(2, 1)
            connections.addLayout(grid)
            for col, heading in enumerate(("Sources & storage", "DC BUS", "Loads")):
                title = label(heading, "eyebrow")
                if col == 1:
                    title.setAlignment(Qt.AlignCenter)
                grid.addWidget(title, 0, col)
            count = max(len(sources), len(loads))
            for row in range(count):
                has_source, has_load = row < len(sources), row < len(loads)
                grid.addWidget(_Wires(has_source, has_load, row == 0, row == count - 1), row + 1, 1)
                for col, group in [(0, sources), (2, loads)]:
                    if row < len(group):
                        grid.addWidget(self._node(group[row]), row + 1, col)
                    elif row == 0:
                        grid.addWidget(label("None connected", "muted"), row + 1, col)
        else:
            connections.addWidget(label("No equipment is connected to the bus.", "muted"))

        if offline:
            disconnected, detached = card()
            layout.addWidget(disconnected)
            detached.addWidget(label(f"Disconnected equipment ({len(offline)})", "section"))
            detached.addWidget(
                label("These installations contribute mass and draw no bus power.", "muted")
            )
            grid = QGridLayout()
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 1)
            detached.addLayout(grid)
            for i, part in enumerate(offline):
                grid.addWidget(self._node(part, connected=False), i // 2, i % 2)
        layout.addStretch()
        position = self.scroll_area.verticalScrollBar().value()
        self.scroll_area.setWidget(body)
        self.scroll_area.verticalScrollBar().setValue(position)

    def _node(self, part, connected=True):
        node = _Node(part, connected)
        node.clicked.connect(lambda checked=False, key=part.id: self.selected.emit(key))
        return node
