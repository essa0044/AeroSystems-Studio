"""First-run experiment launcher."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .theme import ASSETS, button, card, label


EXPERIMENTS = (
    (
        "trainer",
        "Trainer flight",
        "Reduce throttle in both trainers and compare how the Cessna 172P and Piper J-3 Cub respond.",
        "Compare trainers",
    ),
    (
        "crosswind",
        "Crosswind survey",
        "Fly four steering methods through the same crosswind and compare how closely they hold a survey lane.",
        "Compare steering methods",
    ),
    (
        "cold",
        "Cold-battery endurance",
        "See how a 0 °C pack changes emergency runtime for a 16.56 W load.",
        "Check battery endurance",
    ),
)


class _Preview(QLabel):
    def __init__(self, key):
        super().__init__()
        self.source = QPixmap(str(ASSETS / f"home-{key}.png"))
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(132)
        self.setStyleSheet("background: #eff3f5; border-radius: 5px;")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setPixmap(
            self.source.scaled(
                event.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )


class HomePanel(QWidget):
    launch = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll_area = QScrollArea()
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self.scroll_area)

        body = QWidget()
        self.scroll_area.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(1, 1, 5, 5)
        layout.setSpacing(12)
        self.grid = QGridLayout()
        self.grid.setSpacing(12)
        layout.addLayout(self.grid)

        self.tiles = []
        controls = []
        for key, name, description, action in EXPERIMENTS:
            tile, tile_layout = card()
            tile_layout.addWidget(_Preview(key))
            heading = label(name, "section")
            heading.setWordWrap(True)
            tile_layout.addWidget(heading)
            detail = label(description, "muted")
            detail.setWordWrap(True)
            tile_layout.addWidget(detail, 1, Qt.AlignmentFlag.AlignTop)
            control = self._action(action, key, "primary")
            tile_layout.addWidget(control)
            controls.append(control)
            self.tiles.append(tile)

        actions, actions_layout = card()
        self.action_row = QHBoxLayout()
        self.action_buttons = (
            self._action("Open measured battery lab", "measured-battery"),
            self._action("Open project…", "open"),
        )
        for control in self.action_buttons:
            self.action_row.addWidget(control)
        self.action_row.addStretch()
        actions_layout.addLayout(self.action_row)
        layout.addWidget(actions)
        layout.addStretch()

        self.columns = 0
        self._arrange()
        controls.extend(self.action_buttons)
        for current, following in zip(controls, controls[1:]):
            QWidget.setTabOrder(current, following)

    def _action(self, text, key, role=""):
        control = button(text, lambda: self.launch.emit(key), role)
        control.setAccessibleName(text)
        return control

    def _arrange(self):
        width = self.width() - 20  # leave room for the scroll bar and outer margins
        tile_width = max(235, *(tile.minimumSizeHint().width() for tile in self.tiles))
        columns = max(
            1, min(3, (width + self.grid.spacing()) // (tile_width + self.grid.spacing()))
        )
        actions_width = (
            sum(control.minimumSizeHint().width() for control in self.action_buttons) + 48
        )
        self.action_row.setDirection(
            QBoxLayout.Direction.LeftToRight
            if width >= actions_width
            else QBoxLayout.Direction.TopToBottom
        )
        if columns == self.columns:
            return
        self.columns = columns
        for column in range(3):
            self.grid.setColumnStretch(column, int(column < columns))
        for index, tile in enumerate(self.tiles):
            self.grid.removeWidget(tile)
            self.grid.addWidget(tile, *divmod(index, columns))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange()
