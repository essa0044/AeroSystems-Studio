"""The start page: one first step, three examples, one's own work and the labs, and the question about the tutor."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QBoxLayout,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import settings
from .page import BESIDE, scroll_area, tab_order
from .theme import ASSETS, button, card, label, warn

# Asked until it is answered here or in Help → Set up the tutor… (owner's decision, 18 December 2026). "Language
# model": in Studio, a model is also an aircraft's, a battery's or a wing's.
TUTOR_QUESTION = (
    "A language model on this computer can explain Studio's guides. It needs Ollama, a free program that you "
    "install yourself."
)
TUTOR_TIP = (
    "The guides answer without it. You can change your answer later in Help → Set up the tutor…"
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
        "Cut the throttle in two trainers and compare how they respond.",
        "Compare trainers",
    ),
    (
        "crosswind",
        "Crosswind survey",
        "Fly four steering methods through the same crosswind.",
        "Compare steering methods",
    ),
    (
        "cold",
        "Cold battery",
        "See how a battery at 0 °C shortens emergency power.",
        "Check battery endurance",
    ),
)
STEPS = ("1   Predict the power", "2   Fit it to flight A", "3   Test it on flight B")


class _Preview(QLabel):
    def __init__(self, key):
        super().__init__()
        self.source = QPixmap(str(ASSETS / f"home-{key}.png"))
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(124)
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


def _wrapped(text):
    detail = label(text, "muted")
    detail.setWordWrap(True)
    return detail


class HomePanel(QWidget):
    launch = Signal(str)
    tutor_requested = Signal()  # Set up the tutor… on the question's card

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll_area = scroll_area()
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self.scroll_area)

        body = QWidget()
        self.scroll_area.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(1, 1, 5, 5)
        layout.setSpacing(12)
        layout.addWidget(self._first_step())
        layout.addWidget(label("Or try an example", "section"))
        self.grid = QGridLayout()
        self.grid.setSpacing(12)
        layout.addLayout(self.grid)
        self.tiles = [self._example(*example) for example in EXPERIMENTS]
        self.pair = QHBoxLayout()
        self.pair.setSpacing(12)
        layout.addLayout(self.pair)
        own_work, labs = self._own_work(), self._university_labs()
        self.pair.addWidget(own_work, 1)
        self.pair.addWidget(labs, 1)
        self.tutor_card = self._tutor_card()
        layout.addWidget(self.tutor_card)
        self.show_tutor_question()
        layout.addStretch()

        self.columns = 0
        self._arrange()
        tab_order(self.flight_test, *self.tiles, own_work, labs, self.tutor_card)

    def _first_step(self):
        """The one green button: Studio's purpose as a worked example."""
        frame, layout = card()
        columns = QHBoxLayout()
        columns.setSpacing(24)
        layout.addLayout(columns)
        words = self.words = QVBoxLayout()
        words.setSpacing(10)
        columns.addLayout(words, 1)
        words.addStretch()
        words.addWidget(label("Test an aircraft prediction", "section"))
        self.intro = _wrapped("")
        words.addWidget(self.intro)
        steps = QHBoxLayout()
        steps.setSpacing(8)
        for text in STEPS:
            steps.addWidget(label(text, "step"))
        steps.addStretch()
        words.addLayout(steps)
        self.flight_test = self._action("Start two-flight test", "flight-test", "primary")
        self.set_flight_status(False)
        start = QHBoxLayout()
        start.addWidget(self.flight_test)
        start.addStretch()
        words.addLayout(start)
        words.addStretch()
        self.picture = _Preview("flight")
        self.picture.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.picture.setFixedWidth(316)
        columns.addWidget(self.picture)
        return frame

    def set_flight_status(self, resume):
        text = "Continue flight test" if resume else "Start two-flight test"
        self.flight_test.setText(text)
        self.flight_test.setAccessibleName(text)
        self.intro.setText(
            "Return to the flight test with your current aircraft, settings and measurements."
            if resume
            else "Predict how much power an aircraft needs, then check the prediction against two recorded flights."
        )

    def _example(self, key, name, description, action):
        tile, layout = card()
        layout.addWidget(_Preview(key))
        heading = label(name, "section")
        heading.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(_wrapped(description), 1, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self._action(action, key))
        return tile

    def _own_work(self):
        frame, layout = card()
        layout.addWidget(label("Your own aircraft", "section"))
        layout.addWidget(_wrapped("Enter a wing, a motor and a battery, or open a saved project."))
        layout.addStretch()
        self.design = self._action("Design aircraft", "design")
        self.plan = self._action("Plan a test", "plan")
        self.open_project = self._action("Open project…", "open")
        row = QHBoxLayout()
        for control in (self.design, self.plan, self.open_project):
            row.addWidget(control)
        row.addStretch()
        layout.addLayout(row)
        return frame

    def _university_labs(self):
        frame, layout = card()
        layout.addWidget(label("University labs", "section"))
        layout.addWidget(_wrapped("Five worksheets that use the measurements in Studio."))
        layout.addStretch()
        self.labs = QComboBox()
        self.labs.setAccessibleName("University labs")
        self.labs.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.labs.setMinimumContentsLength(12)
        for key, (title, _) in LABS.items():
            self.labs.addItem(title, key)
        self.worksheet = button("Open worksheet", lambda: self.launch.emit(self.labs.currentData()))
        self.worksheet.setAccessibleName(self.worksheet.text())
        row = QHBoxLayout()
        row.addWidget(self.labs, 1)
        row.addWidget(self.worksheet)
        layout.addLayout(row)
        return frame

    def _action(self, text, key, role=""):
        control = button(text, lambda: self.launch.emit(key), role)
        control.setAccessibleName(text)
        return control

    def _tutor_card(self):
        """The question whether to set up the tutor: a line on the page, which never holds up start-up."""
        frame, layout = card()
        row = QHBoxLayout()
        layout.addLayout(row)
        text = _wrapped(TUTOR_QUESTION)
        text.setToolTip(TUTOR_TIP)
        row.addWidget(text, 1)
        for control in (
            button("Set up the tutor…", lambda: self.tutor_requested.emit()),
            button("Not now", self.decline_tutor),
        ):
            control.setAccessibleName(control.text())
            control.setToolTip(TUTOR_TIP)
            row.addWidget(control)
        return frame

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
        cards = (self.pair.itemAt(index).widget() for index in range(self.pair.count()))
        pair = sum(card.minimumSizeHint().width() for card in cards) + self.pair.spacing()
        first = self.words.minimumSize().width() + self.picture.width() + 60  # with its margins
        roomy = width >= max(BESIDE - 20, pair, first)
        self.picture.setVisible(roomy)
        self.pair.setDirection(
            QBoxLayout.Direction.LeftToRight if roomy else QBoxLayout.Direction.TopToBottom
        )
        tile_width = max(210, *(tile.minimumSizeHint().width() for tile in self.tiles))
        columns = max(
            1, min(3, (width + self.grid.spacing()) // (tile_width + self.grid.spacing()))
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
