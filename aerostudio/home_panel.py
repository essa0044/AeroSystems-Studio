"""First-run experiment launcher, and the question whether to set up the tutor."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QBoxLayout,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import settings
from .theme import ASSETS, button, caption, card, label, warn

# Asked until it is answered here or in Help → Set up the tutor… (owner's decision, 18 December 2026). "Language
# model": in Studio, a model is also an aircraft's, a battery's or a wing's.
TUTOR_QUESTION = (
    "The tutor lets a language model on this computer explain the excerpts that Help → Ask the guides… quotes from "
    "Studio's guides. It needs Ollama, a free program that you install yourself. The excerpts answer without it, "
    "and you can change your answer later in Help → Set up the tutor…"
)


LABS = {
    "01-battery": ("1. Can a fresh cell predict runtime?", "measured-battery"),
    "02-wing": ("2. Trust the wing data?", "design"),
    "03-design": ("3. How long can the aircraft fly?", "endurance"),
    "04-flight": ("4. Test on a second flight", "flight"),
    "05-report": ("5. Audit the engineering report", "flight"),
}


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
    tutor_requested = Signal()  # Set up the tutor… on the question's card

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
        workflow, controls = self._workflow()
        layout.addWidget(workflow)
        self.grid = QGridLayout()
        self.grid.setSpacing(12)
        layout.addLayout(self.grid)

        self.tiles = []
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
        self.tutor_card, tutor_controls = self._tutor_card()
        layout.addWidget(self.tutor_card)
        self.show_tutor_question()
        layout.addStretch()

        self._across = 0
        self.columns = 0
        self._arrange()
        controls.extend(self.action_buttons)
        controls.extend(tutor_controls)
        for current, following in zip(controls, controls[1:]):
            QWidget.setTabOrder(current, following)

    def _workflow(self):
        frame, layout = card()
        layout.addWidget(label("Test an aircraft prediction", "section"))
        self.intro = label("", "muted")
        self.intro.setWordWrap(True)
        layout.addWidget(self.intro)
        self.flight_test = self._action("Start two-flight test", "flight-test", "primary")
        self.set_flight_status(False)
        self.routes = (
            self.flight_test,
            self._action("Design aircraft", "design"),
            self._action("Plan a test", "plan"),
            self._action("Export report…", "report"),
        )
        self.route_grid = QGridLayout()
        layout.addLayout(self.route_grid)
        self.labs = QComboBox()
        self.labs.setAccessibleName("University labs")
        self.labs.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.labs.setMinimumContentsLength(12)
        for key, (title, _) in LABS.items():
            self.labs.addItem(title, key)
        self.worksheet = button("Open worksheet", lambda: self.launch.emit(self.labs.currentData()))
        self.worksheet.setAccessibleName(self.worksheet.text())
        self.lab_row = QHBoxLayout()
        self.lab_row.addWidget(caption("University labs", self.labs))
        self.lab_row.addWidget(self.labs, 1)
        self.lab_row.addWidget(self.worksheet)
        layout.addLayout(self.lab_row)
        return frame, [*self.routes, self.labs, self.worksheet]

    def set_flight_status(self, resume):
        text = "Continue flight test" if resume else "Start two-flight test"
        self.flight_test.setText(text)
        self.flight_test.setAccessibleName(text)
        self.intro.setText(
            "Return to the independent flight test with your current aircraft, settings and measurements."
            if resume
            else "Use two recorded AtlantikSolar flights offline. Freeze a power prediction, fit it on one flight and test it on the other."
        )

    def _action(self, text, key, role=""):
        control = button(text, lambda: self.launch.emit(key), role)
        control.setAccessibleName(text)
        return control

    def _tutor_card(self):
        """The question whether to set up the tutor: a card on the page, which never holds up start-up."""
        frame, frame_layout = card()
        frame_layout.addWidget(label("Set up the tutor?", "section"))
        text = label(TUTOR_QUESTION, "muted")
        text.setWordWrap(True)
        frame_layout.addWidget(text)
        row = QHBoxLayout()
        controls = [
            button("Set up the tutor…", lambda: self.tutor_requested.emit(), "primary"),
            button("Not now", self.decline_tutor),
        ]
        for control in controls:
            control.setAccessibleName(control.text())
            row.addWidget(control)
        row.addStretch()
        frame_layout.addLayout(row)
        return frame, controls

    def show_tutor_question(self):
        """Show the question until the tutor's answer is in the settings, from here or from the Help menu."""
        self.tutor_card.setHidden(settings.tutor()[0] != settings.UNANSWERED)

    def decline_tutor(self):
        """Not now: remember the answer, so that Studio asks no more."""
        try:
            settings.set_tutor(settings.DECLINED)
        except OSError as error:
            warn(
                self, "Set up the tutor", f"{error} Studio will ask again the next time it starts."
            )
        self.tutor_card.hide()

    def _arrange(self):
        width = self.width() - 20  # leave room for the scroll bar and outer margins
        across = 4 if width >= sum(b.sizeHint().width() for b in self.routes) + 72 else 2
        if self._across != across:
            self._across = across
            for index, control in enumerate(self.routes):
                self.route_grid.removeWidget(control)
                self.route_grid.addWidget(control, *divmod(index, across))
        self.lab_row.setDirection(
            QBoxLayout.Direction.LeftToRight if width >= 545 else QBoxLayout.Direction.TopToBottom
        )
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
