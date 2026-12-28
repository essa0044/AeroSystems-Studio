"""The Sandbox page: pick any aircraft and fly it, make something happen, change it, and compare it with another.

The flight runs on the page's own clock, in the interface thread: JSBSim needs a few milliseconds for a second of
flight. It pauses whenever its picture is out of sight.
"""

import tempfile
from math import floor, log10
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QEvent, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import sandbox_builder
from .flight import TRAINERS
from .page import (
    BESIDE,
    NO_LIMIT,
    SIDE_WIDTH,
    Disclosure,
    Fields,
    Notice,
    Placed,
    Prose,
    Steps,
    in_a_row,
    primary,
    read_only,
    rows,
    sources,
    text_columns,
    two_lines,
    usable,
    whole_rows,
    wrapped_rows,
)
from .sandbox import Sandbox, usual_setup
from .sandbox_build_dialog import BuildDialog
from .sandbox_chart import FlightChart, save_csv
from .sandbox_controls import Dial, Flow
from .sandbox_experiments import (
    CHARTS,
    EXPERIMENTS,
    TRAINER_CHARTS,
    Flight,
    Run,
    chart_for,
    fitting,
    fly,
    short,
    trainer_comparison,
)
from .sandbox_fleet import fleet
from .sandbox_shapes import shape_of
from .sandbox_types import KINDS, SandboxError, Setup
from .sandbox_units import UNITS, say_heading, say_share, say_side
from .sandbox_view import SandboxView
from .sandbox_wing import flap_command, flap_speed_m_s
from .theme import button, warn

FRAME_MS = 33
LONGEST_FRAME_S = 0.1  # a slow computer flies more slowly, not in jumps
STEP_S = 0.1  # an experiment looks at the flight this often at least
TRAIL_S = 90  # of the flight stay visible behind the aircraft
CAMERAS = {"From behind": "chase", "From the side": "side", "From the cockpit": "cockpit"}
RATES = (1, 2, 5, 10)

# What the person takes in hand when the autopilot lets go of the height, the speed and the heading.
HANDS = {
    "wing": ("pitch_deg", "throttle", "bank_deg"),
    "glider": (None, "pitch_deg", "bank_deg"),
    "airship": ("pitch_deg", "throttle", "bank_deg"),
    "balloon": (None, None, None),
    "helicopter": ("throttle", "pitch_deg", "bank_deg"),
    "multirotor": ("throttle", "pitch_deg", "bank_deg"),
}
RIVALS = ("c172p", "SGS")  # to compare with, unless the person chooses another
HOLDS = ("hold_altitude_m", "hold_speed_m_s", "hold_heading_deg")
ROTORS = ("helicopter", "multirotor")
KEYS = {
    Qt.Key.Key_Left: ("bank_deg", -1),
    Qt.Key.Key_Right: ("bank_deg", 1),
    Qt.Key.Key_Up: ("pitch_deg", 1),
    Qt.Key.Key_Down: ("pitch_deg", -1),
    Qt.Key.Key_W: ("throttle", 1),
    Qt.Key.Key_S: ("throttle", -1),
    Qt.Key.Key_A: ("rudder", -1),
    Qt.Key.Key_D: ("rudder", 1),
}
PACE = {"bank_deg": 40.0, "pitch_deg": 12.0, "throttle": 0.4}  # per second while a key is down
MOST = {"bank_deg": 30.0, "pitch_deg": 15.0, "throttle": 1.0}  # that the keys reach
HELP = {
    "balloon": "The balloon drifts freely. Use Change to adjust its load or the wind. Space pauses.",
    "wing": "Click the picture and fly with the arrow keys: left and right turn, up and down climb and sink. "
    "W and S change the power, Space pauses.",
    "glider": "Click the picture and fly with the arrow keys: left and right turn, up and down raise and lower the "
    "nose. Space pauses.",
    "rotor": "Click the picture and fly with the arrow keys: up and down fly forwards and back, left and right turn. "
    "W and S climb and sink, Space pauses.",
}
HELP["airship"] = HELP["wing"]


class Held(QWidget):
    """Something that the autopilot holds or, with that off, the control that changes it."""

    def __init__(self, name, target):
        super().__init__()
        self.target, self.hand = target, None
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.hold = QCheckBox(f"Hold {name}")
        row.addWidget(self.hold)
        self.dials = QVBoxLayout()
        row.addLayout(self.dials, 1)
        self.dials.addWidget(target)
        target.title.hide()

    def give(self, hand):
        self.hand = hand
        self.dials.addWidget(hand)

    def show_held(self, held):
        with QSignalBlocker(self.hold):
            self.hold.setChecked(held)
        self.target.setVisible(held)
        self.hand.setVisible(not held)


class Halves(Placed):
    """The picture beside its controls, or above them in a narrow window. Both stay in sight."""

    def __init__(self, picture, controls):
        super().__init__()
        self.controls = controls
        self.row = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(12)
        self.row.addWidget(picture, 3)
        self.row.addWidget(controls, 2)
        self._place()

    def _place(self):
        beside = self.width() >= BESIDE
        self.controls.setMinimumWidth(SIDE_WIDTH if beside else 0)
        self.controls.setMaximumWidth(SIDE_WIDTH if beside else NO_LIMIT)
        self.row.setDirection(
            QBoxLayout.Direction.LeftToRight if beside else QBoxLayout.Direction.TopToBottom
        )


class SandboxPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.crafts = {}  # filled when the page is first shown, as is the flight
        self.flight = self.run = None
        self.compared = ()
        self.flying, self.rate, self.units = True, 1, UNITS["metric"]
        self.down, self.levelling = set(), False  # the keys held down, and what follows a turn
        self.workshop = None  # the folder with the files of the person's own aircraft
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(9)
        outer.addLayout(self._top())
        outer.addWidget(Halves(self._picture(), self._controls()), 1)
        self.clock = QElapsedTimer()
        self.timer = QTimer(self, interval=FRAME_MS)
        self.timer.timeout.connect(self._tick)
        self.steps.bar.currentChanged.connect(self._turn_page)
        for part in self.findChildren(QWidget):
            if part is not self.view:
                # A click leaves the arrow keys with the picture. Tab still goes to every control.
                part.setFocusPolicy(part.focusPolicy() & Qt.FocusPolicy.TabFocus)

    # The page
    def _top(self):
        self.aircraft = QComboBox()
        self.aircraft.setAccessibleName("Aircraft")
        self.aircraft.setMaxVisibleItems(24)
        self.aircraft.setMinimumContentsLength(16)
        self.aircraft.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.aircraft.currentIndexChanged.connect(self._choose)
        self.build = button("Build your own…", self.build_own)
        self.build.setToolTip("Make an aircraft from its span, wing area, weight and engines.")
        self.again = button("Start again", self.begin)
        self.again.setToolTip("A new flight with the same aircraft and your changes.")
        self.pause = button("Pause", lambda: self.set_flying(not self.flying))
        row = QHBoxLayout()
        row.addWidget(self.aircraft, 1)
        for control in (self.build, self.again, self.pause):
            row.addWidget(control)
        return row

    def _picture(self):
        """The aircraft in flight, and in its place the chart of a comparison."""
        self.view, self.chart = SandboxView(), FlightChart()
        self.big = QStackedWidget()
        self.big.addWidget(self.view)
        self.big.addWidget(self.chart)
        self.notice = Notice()  # what the aircraft is, what is going on, and what came of it
        self.camera = self._list("View", CAMERAS)
        self.camera.currentIndexChanged.connect(
            lambda: self.view.set_camera(self.camera.currentData())
        )
        self.pace = self._list("Speed of time", {f"{rate}× speed": rate for rate in RATES})
        self.pace.currentIndexChanged.connect(self._set_pace)
        self.scale = self._list("Units", {"km/h and m": "metric", "kt and ft": "aviation"})
        self.scale.currentIndexChanged.connect(self._set_units)
        self.ahead = button("Skip to the result", self.skip)
        self.ignite = button("", self.start_engines)
        self.below = QWidget()  # belongs to the live picture, not to the chart
        under = QVBoxLayout(self.below)
        under.setContentsMargins(0, 0, 0, 0)
        under.addWidget(self.notice)
        under.addLayout(in_a_row(self.camera, self.pace, self.scale, self.ahead, self.ignite))
        whole = QWidget()
        column = QVBoxLayout(whole)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.big, 1)
        column.addWidget(self.below)
        return whole

    def _list(self, name, choices):
        control = QComboBox()
        control.setAccessibleName(name)
        control.setToolTip(name)
        for text, value in choices.items():
            control.addItem(text, value)
        return control

    def _controls(self):
        self.steps = Steps()
        self._try_step(self.steps.add_step("Try", "Press a button and watch what happens."))
        self._fly_step(self.steps.add_step("Fly", "Take the controls."))
        self._change_step(self.steps.add_step("Change", "Change the aircraft and the weather."))
        self._compare_step(self.steps.add_step("Compare", "Let two aircraft do the same."))
        return self.steps

    def _try_step(self, page):
        self.tries = Flow(least=140)
        self.try_buttons = {}
        for experiment in EXPERIMENTS:
            control = button(experiment.name, lambda *_, chosen=experiment: self.try_out(chosen))
            control.setToolTip(experiment.about)
            self.try_buttons[experiment] = self.tries.add(control)
        page.addWidget(self.tries)
        self.explained, self.about = Prose(), Prose()
        self.try_rows = (
            Disclosure("What each button does", self.explained),
            sources(self.about),
        )
        page.addLayout(rows(*self.try_rows))
        page.addStretch()

    def _fly_step(self, page):
        """The controls carry the names of the Pilot's wishes."""

        def say_speed(value):
            return self.units.say_speed(value)

        def say_height(value):
            return self.units.say_height(value)

        def say_part(less, more):
            return lambda value: say_side(100 * value, " %", less, more, "centred")

        def say_flaps(value):
            flight = self.flight
            if flight and value:
                state = flight.state
                allowed = flap_command(
                    flight.craft, flight.pilot.direct, value, state.flaps, state.airspeed_m_s
                )
                if allowed < value - 1e-6:
                    speed = flap_speed_m_s(flight.craft, value)
                    return f"{say_share(value)} · slow to {say_speed(speed)}"
            return say_share(value)

        self.keys_help = Prose()
        page.addWidget(self.keys_help)
        self.hands = {
            "hold_altitude_m": Dial("Height", 0, 1, 1, say_height),
            "hold_speed_m_s": Dial("Speed", 0, 1, 1, say_speed),
            "hold_heading_deg": Dial("Heading", 0, 355, 5, say_heading),
            "pitch_deg": Dial(
                "Nose", -30, 30, 1, lambda value: say_side(value, "°", "down", "up", "level")
            ),
            "throttle": Dial("Power", 0, 1, 0.01, say_share),
            "bank_deg": Dial(
                "Bank", -60, 60, 1, lambda value: say_side(value, "°", "left", "right", "level")
            ),
            "stick_pitch": Dial("Stick", -1, 1, 0.05, say_part("forward", "back")),
            "stick_roll": Dial("Stick", -1, 1, 0.05, say_part("left", "right")),
            "rudder": Dial("Rudder", -1, 1, 0.05, say_part("left", "right")),
            "flaps": Dial(
                "Flaps",
                0,
                1,
                0.05,
                say_flaps,
                "Slow down first. On airliners the autopilot waits for a lower speed to extend "
                "the flaps. Move the slider back to cancel.",
            ),
            "speedbrake": Dial("Air brake", 0, 1, 0.05, say_share),
        }
        for name, dial in self.hands.items():
            dial.moved.connect(lambda value, name=name: self._wish(name, value))
        self.held = [
            Held(name, self.hands[hold])
            for name, hold in zip(("height", "speed", "heading"), HOLDS)
        ]
        for index, held in enumerate(self.held):
            held.hold.toggled.connect(lambda on, index=index: self._hold(index, on))
        self.gear = QCheckBox("Landing gear down")
        self.gear.toggled.connect(lambda on: self._wish("gear_down", on))
        self.direct = QCheckBox("Fly without help")
        self.direct.setToolTip("The autopilot lets go. The stick moves the control surfaces.")
        self.direct.toggled.connect(self._go_direct)
        self.flow = Flow(least=250, most=3)
        others = ("stick_pitch", "stick_roll", "rudder", "flaps", "speedbrake")
        for part in (*self.held, *(self.hands[name] for name in others), self.gear, self.direct):
            self.flow.add(part)
        page.addWidget(self.flow)
        self.save_flight = button("Save as CSV…", lambda: self._save([self._this_flight()]))
        self.fly_rows = (
            Disclosure(
                "Save this flight",
                "Every tenth of a second of the flight so far, for a spreadsheet.",
                in_a_row(self.save_flight),
            ),
        )
        page.addLayout(rows(*self.fly_rows))
        page.addStretch()

    def _change_step(self, page):
        """The controls carry the names of the Setup's fields. All but the last two act at once."""

        def say_speed(value):
            return self.units.say_speed(value)

        self.changes = {
            "load_kg": Dial("Load", 0, 1, 1, say_load),
            "wing": Dial("Wing area", 0.5, 2, 0.05, say_share),
            "power": Dial("Power", 0, 3, 0.05, say_share),
            "drag": Dial("Drag", 0.5, 4, 0.05, say_share),
            "balance": Dial(
                "Balance",
                -0.2,
                0.3,
                0.01,
                lambda value: say_side(100 * value, " %", "forward", "aft", "as built"),
                "How far the centre of gravity moves, in percent of the wing's depth.",
            ),
            "wind_m_s": Dial("Wind", 0, 25, 1, lambda value: say_speed(value) if value else "calm"),
            "wind_from_deg": Dial("Wind from", 0, 355, 5, say_heading),
            "turbulence": Dial("Turbulence", 0, 1, 1 / 3, say_turbulence),
            "altitude_m": Dial("Height", 0, 1, 1, lambda value: self.units.say_height(value)),
            "speed_m_s": Dial("Speed", 0, 1, 1, say_speed),
        }
        for name, dial in self.changes.items():
            dial.moved.connect(lambda _, name=name: self._change(name))
        self.change_flow = Flow(least=140, most=4)
        self.starts = Flow(least=140, most=4)
        for name, dial in self.changes.items():
            (self.starts if name in ("altitude_m", "speed_m_s") else self.change_flow).add(dial)
        page.addWidget(self.change_flow)
        self.undo = button("Undo all changes", self.undo_changes)
        page.addLayout(in_a_row(self.undo))
        self.change_rows = (
            Disclosure(
                "Start from another height or speed",
                self.starts,
                "Counts from the next Start again.",
            ),
            sources(
                "A larger wing multiplies every force of the air, also those on the tail and the controls, and weighs "
                "the same. More power or drag acts at the centre of gravity. Turbulence follows the American standard "
                "MIL-F-8785C. The real aircraft would need other tails, engines and structures for most changes."
            ),
        )
        page.addLayout(rows(*self.change_rows))
        page.addStretch()

    def _compare_step(self, page):
        self.other, self.what, self.quantity = QComboBox(), QComboBox(), QComboBox()
        self.other.setMaxVisibleItems(24)
        for key, (title, _, _) in CHARTS.items():
            self.quantity.addItem(title, key)
        choices, self.drawn = Fields(least=215), Fields(least=215)
        for place, name, control in (
            (choices, "Compare with", self.other),
            (choices, "Both do this", self.what),
            (self.drawn, "Chart", self.quantity),
        ):
            control.setAccessibleName(name)
            control.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            control.setMinimumContentsLength(12)
            place.add(name, control)
        self.other.currentIndexChanged.connect(self._list_experiments)
        self.other.currentIndexChanged.connect(self._clear_comparison)
        self.quantity.currentIndexChanged.connect(self._draw)
        page.addWidget(choices)
        self.trainer_note = Prose()
        self.trainer_note.hide()
        self.what.currentIndexChanged.connect(self._explain_trainer)
        self.what.currentIndexChanged.connect(self._clear_comparison)
        page.addWidget(self.trainer_note)
        self.compare_button = button("Compare", self.compare, "primary")
        page.addLayout(in_a_row(self.compare_button))
        self.outcome = Notice()
        page.addWidget(self.outcome)
        self.table = read_only(whole_rows(wrapped_rows(QTableWidget(0, 3))))
        self.table.setAccessibleName("The two flights in numbers")
        text_columns(self.table, (0, 1, 2), 60)
        page.addWidget(self.table)
        page.addWidget(self.drawn)
        self.save_compared = button("Save as CSV…", lambda: self._save(self.compared))
        page.addLayout(in_a_row(self.save_compared))
        page.addStretch()
        self._show_comparison()

    # The list of aircraft
    def _open(self):
        """Fill the page the first time that it shows, so that Studio does not start slower for it."""
        self.workshop = tempfile.TemporaryDirectory(
            prefix="aerostudio-", ignore_cleanup_errors=True
        )
        own = [self._make(design) for design in sandbox_builder.saved()]
        self.crafts = {craft.key: craft for craft in (*fleet(), *own)}
        with QSignalBlocker(self.aircraft):
            self.aircraft.setModel(self._aircraft_model(self.aircraft))
            self.aircraft.setCurrentIndex(1)  # the first one under the first heading
        self._choose()

    def _make(self, design):
        return sandbox_builder.build(design, Path(self.workshop.name))

    def _aircraft_model(self, parent, without=None):
        """The aircraft under their kinds. A heading cannot be chosen."""
        model = QStandardItemModel(parent)
        for kind in KINDS:
            crafts = [c for c in self.crafts.values() if c.kind == kind and c is not without]
            if not crafts:
                continue
            heading = QStandardItem(kind)
            heading.setFlags(Qt.ItemFlag.NoItemFlags)
            font = heading.font()
            font.setBold(True)
            heading.setFont(font)
            model.appendRow(heading)
            for craft in crafts:
                item = QStandardItem(craft.name)
                item.setData(craft.key, Qt.ItemDataRole.UserRole)
                item.setToolTip(craft.about)
                model.appendRow(item)
        return model

    def choose(self, key):
        """Fly another aircraft."""
        self.aircraft.setCurrentIndex(self.aircraft.findData(key))

    def _choose(self):
        """Begin with the aircraft in the list, as it was built."""
        craft, before = self.crafts[self.aircraft.currentData()], self.flight
        self._put_changes(usual_setup(craft), craft)
        self.begin(craft)
        if self.flight is before:  # it could not fly, so the page stays with the one that does
            with QSignalBlocker(self.aircraft):
                self.aircraft.setCurrentIndex(self.aircraft.findData(before.craft.key))
            self._put_changes(before.setup, before.craft)
            return
        self._clear_comparison()
        self._turn_page()

    def build_own(self):
        """Ask for an aircraft of the person's own, keep it, and fly it."""
        here = self.flight.craft
        designs = {design.name: design for design in sandbox_builder.saved()}
        dialog = BuildDialog(self, designs.get(here.name) if here.folder else None)
        answer = dialog.exec()
        design = dialog.design() if answer == BuildDialog.DialogCode.Accepted else None
        dialog.deleteLater()
        if design:
            craft = self._make(design)
            try:
                sandbox_builder.save(design)
            except OSError as error:
                warn(self, "Build your own aircraft", f"{error} It can fly until Studio closes.")
            self.crafts[craft.key] = craft
            self._list_again(craft.key)
        elif answer == BuildDialog.DELETED:
            try:
                sandbox_builder.forget(here.name)
            except OSError:
                warn(self, "Build your own aircraft", f"Studio could not delete {here.name}.")
                return
            del self.crafts[here.key]
            self._list_again(next(iter(self.crafts)))

    def _list_again(self, key):
        """Make the list anew after a change, and fly one of the aircraft in it."""
        with QSignalBlocker(self.aircraft):
            self.aircraft.setModel(self._aircraft_model(self.aircraft))
            self.choose(key)
        self._choose()

    # The flight
    def begin(self, craft=None):
        """Start a new flight with the changes that are set. If that is impossible, the present flight goes on."""
        craft = craft or self.flight.craft
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            flight = Sandbox(craft, self.setup(), self.units)
        except SandboxError as error:
            self._say(str(error))
            return
        finally:
            QApplication.restoreOverrideCursor()
        if self.flight is None or craft is not self.flight.craft:
            self.view.set_shape(shape_of(craft))
        self.flight, self.run = flight, None
        self.down.clear()
        self.levelling = False
        self._say(craft.about)
        self._meet(craft)
        self.view.set_message("")
        self._show()
        self.set_flying(True)

    def _meet(self, craft):
        """Fit the page to an aircraft: what it can do, how fast it flies and who made its model."""
        flight, hands = self.flight, self.hands
        able = fitting(craft)
        self.tries.show_only([self.try_buttons[experiment] for experiment in able])
        self.explained.setText("\n".join(f"{e.name}: {e.about}" for e in able))
        self.about.setText(self._sources_of(craft))
        self.keys_help.setText(HELP["rotor" if craft.law in ROTORS else self._family()])
        low, high = craft.altitude_m[0], craft.altitude_m[1]
        hands["hold_altitude_m"].set_range(0, max(1.5 * high, high + 500), step_of(high))
        slow, fast = craft.speed_m_s[0], craft.speed_m_s[1]
        hands["hold_speed_m_s"].set_range(0.6 * slow, 1.4 * fast, 0.5)
        self.changes["altitude_m"].set_range(low, high, step_of(high))
        self.changes["speed_m_s"].set_range(slow, fast, 0.5)
        starts = ["altitude_m"] if slow == fast else ["altitude_m", "speed_m_s"]
        self.starts.show_only([self.changes[name] for name in starts])
        self.change_rows[0].set_title(
            "Release from another height" if slow == fast else "Start from another height or speed"
        )
        empty = flight.state.mass_kg - flight.load_kg
        self.changes["load_kg"].set_range(0, 60 * step_of(empty), step_of(empty))
        self.ignite.setText("Start the engine" if craft.engines == 1 else "Start the engines")
        wing = craft.law == "wing"
        useful = {"wing": wing, "balance": wing, "power": craft.power != "none"}
        self.change_flow.show_only(
            [
                dial
                for name, dial in self.changes.items()
                if useful.get(name, name not in ("altitude_m", "speed_m_s"))
            ]
        )
        self._hand_out()

    def _sources_of(self, craft):
        maker = f"by {craft.credit}" if craft.credit else "with no named author"
        licence = f" It is under the licence {craft.licence}." if craft.licence else ""
        return (
            f"The flight model of the {craft.name} is {maker}.{licence} {craft.note}".strip()
            + "\n\nJSBSim, an open-source flight simulator, works out the flight. Studio adds the autopilot, the "
            "changes and the experiments. Nobody has checked these models against flight tests here. Use them to "
            "see what happens and why, and never to plan a real flight."
        )

    def _family(self):
        craft = self.flight.craft
        return "glider" if craft.law == "wing" and craft.power == "none" else craft.law

    def set_flying(self, on):
        self.flying = on
        self.pause.setText("Pause" if on else "Fly on")
        self._run_clock()

    def _run_clock(self):
        """Let the flight go on while its picture is in sight, and only then."""
        seen = self.isVisible() and self.big.currentWidget() is self.view
        if self.flying and seen and self.flight and not self.flight.over:
            if not self.timer.isActive():
                self.clock.start()
                self.timer.start()
        else:
            self.timer.stop()
        over = bool(self.flight and self.flight.over)
        usable(self.pause, not over and self.big.currentWidget() is self.view)
        self._mark(over)

    def _mark(self, over):
        """Keep one green button: what to press next."""
        first = next((control for control in self.tries.parts if not control.isHidden()), None)
        for control in (self.again, *self.tries.parts):
            chosen = control is (self.again if over else first)
            if (control.property("role") == "primary") != chosen:
                primary(control, chosen)

    def _tick(self):
        seconds = min(LONGEST_FRAME_S, self.clock.restart() / 1000)
        self._steer(seconds)
        self.fly_on(seconds * self.rate)

    def fly_on(self, seconds):
        """Fly for so many seconds of the aircraft's time, and show where it is then."""
        flight = self.flight
        while seconds > 1e-9 and not flight.over:
            flight.advance(min(seconds, STEP_S))
            seconds -= STEP_S
            self._watch()
        self._arrive()

    def _watch(self):
        """Let the experiment look at the flight, and say what came of it."""
        if self.run:
            self.run.step()
            if self.run.done:
                self._say(self.run.result, strong=True)
                self.run = None

    def _arrive(self):
        """Show where the flight is now, and whether it has ended."""
        flight = self.flight
        if flight.over:
            if not self.notice.text().endswith(flight.over):  # as some results do
                self._say(flight.over, strong=True)
            self.view.set_message("The flight has ended")
            self._run_clock()
        self._show()

    def _say(self, text, strong=False):
        """Say under the picture what the aircraft is, what is going on or, so that it stands out, what came of it."""
        font = self.notice.font()
        font.setBold(strong)
        self.notice.setFont(font)
        self.notice.setText(text)

    def _show(self):
        state, history = self.flight.state, self.flight.history
        # The same moments every time, so that the trail does not tremble
        first = max(0, len(history) - 10 * TRAIL_S) // 5 * 5
        self.view.show_state(
            state, [(s.north_m, s.east_m, s.altitude_m) for s in history[first::5]]
        )
        usable(self.ahead, bool(self.run))
        usable(self.ignite, not (self.run or self.flight.over or all(state.engines)))
        if self.flight.pilot.direct != self.direct.isChecked():
            self._hand_out()  # an experiment lets go of the stick
        else:
            self._follow()

    # The controls
    def _hand_out(self):
        """Show the controls that this aircraft has. Without help there is the stick in place of the autopilot."""
        craft, pilot = self.flight.craft, self.flight.pilot
        shown = []
        for held, name in zip(self.held, HANDS[self._family()]):
            if name:
                held.give(self.hands[name])
                if not pilot.direct or name == "throttle":
                    shown.append(held)
        if pilot.direct:
            shown += [self.hands["stick_pitch"], self.hands["stick_roll"]]
        for name, there in (
            ("rudder", craft.law != "balloon"),
            ("flaps", craft.flaps),
            ("speedbrake", craft.speedbrake),
        ):
            if there:
                shown.append(self.hands[name])
        if craft.gear:
            shown.append(self.gear)
        if craft.law != "balloon":
            shown.append(self.direct)
        self.flow.show_only(shown)
        self._follow()

    def _follow(self):
        """Let the controls show what the autopilot or an experiment has set."""
        pilot = self.flight.pilot
        for held, name in zip(self.held, HOLDS):
            if held.hand:
                held.show_held(getattr(pilot, name) is not None)
        for name, dial in self.hands.items():
            value = getattr(pilot, name)
            if value is not None:
                dial.put(value)
        for control, on in ((self.gear, pilot.gear_down), (self.direct, pilot.direct)):
            with QSignalBlocker(control):
                control.setChecked(on)

    def _take_over(self):
        """The person moves a control, so an experiment that is going on ends."""
        if self.run:
            self.run.stop()
            self.run = None
            self._say("You have the controls.")

    def _wish(self, name, value):
        self._take_over()
        setattr(self.flight.pilot, name, value)

    def _hold(self, index, on):
        """Let the autopilot hold the present height, speed or heading, or let go of it."""
        self._take_over()
        pilot, state = self.flight.pilot, self.flight.state
        now = (state.altitude_m, state.airspeed_m_s, state.heading_deg)[index]
        setattr(pilot, HOLDS[index], now if on else None)
        if not on:
            self._take_in_hand(HANDS[self._family()][index])
        self._follow()

    def _take_in_hand(self, name):
        """The control goes on from where the autopilot had the aircraft."""
        setattr(self.flight.pilot, name, getattr(self.flight.state, name))

    def _go_direct(self, on):
        self._take_over()
        pilot = self.flight.pilot
        pilot.direct, pilot.stick_pitch, pilot.stick_roll = on, 0.0, 0.0
        for index, name in enumerate(HANDS[self._family()]):
            if name and (name != "throttle" or self.flight.craft.law in ROTORS or not on):
                self._hold(index, not on)
        self._hand_out()

    def start_engines(self):
        self._take_over()
        self.flight.restart()
        one = self.flight.craft.engines == 1
        self._say("The engine runs again." if one else "The engines run again.")

    # The keys
    def keyPressEvent(self, event):
        name, _ = KEYS.get(event.key(), ("", 0))
        flies = (
            self.flight
            and self.flight.craft.law != "balloon"
            and (name == "rudder" or name in HANDS[self._family()])
        )
        if event.key() == Qt.Key.Key_Space and self.flight and not event.isAutoRepeat():
            self.pause.click()
        elif not flies:
            super().keyPressEvent(event)
        elif not event.isAutoRepeat():
            self._take_over()
            self.down.add(event.key())
            self._grasp(name)

    def keyReleaseEvent(self, event):
        if event.key() not in self.down:
            super().keyReleaseEvent(event)
        elif not event.isAutoRepeat():
            self._let_go(event.key())

    def _grasp(self, name):
        """A key takes a control from the autopilot."""
        pilot, hands = self.flight.pilot, HANDS[self._family()]
        if pilot.direct:
            self._move_stick()
        elif name in hands and getattr(pilot, HOLDS[hands.index(name)]) is not None:
            setattr(pilot, HOLDS[hands.index(name)], None)
            self._take_in_hand(name)
        self.levelling = self.levelling and name != "bank_deg"

    def _let_go(self, key):
        """Once a key is up, the aircraft flies on steadily where it is. A throttle stays where it was put."""
        self.down.discard(key)
        name, _ = KEYS[key]
        flight, hands = self.flight, HANDS[self._family()]
        pilot, state = flight.pilot, flight.state
        if name == "rudder":
            pilot.rudder = 0.0
        elif pilot.direct:
            self._move_stick()
        elif name == "bank_deg":
            pilot.bank_deg, self.levelling = 0.0, True
        elif name != "throttle" or flight.craft.law in ROTORS:
            index = hands.index(name)
            ahead = state.altitude_m + 2 * state.climb_m_s  # so that it need not come back
            setattr(pilot, HOLDS[index], (ahead, state.airspeed_m_s)[index])

    def _pushed(self, name):
        """How the keys that are down push a control: -1, 0 or 1."""
        return sum(
            sign for key, (moves, sign) in KEYS.items() if moves == name and key in self.down
        )

    def _move_stick(self):
        pilot = self.flight.pilot
        pilot.stick_pitch = 0.6 * self._pushed("pitch_deg")
        pilot.stick_roll = 0.6 * self._pushed("bank_deg")

    def _steer(self, seconds):
        """Move the controls whose keys are down, for as long as they are."""
        pilot, state = self.flight.pilot, self.flight.state
        if turn := self._pushed("rudder"):
            pilot.rudder = float(turn)
        for name, pace in PACE.items():
            push = self._pushed(name)
            if not push or (pilot.direct and name != "throttle"):
                continue
            if name == "pitch_deg" and self.flight.craft.law in ROTORS:
                push = -push  # with the nose down a rotor pulls forwards
            most, least = MOST[name], 0.0 if name == "throttle" else -MOST[name]
            setattr(
                pilot, name, min(most, max(least, getattr(pilot, name) + push * pace * seconds))
            )
        if self.levelling and abs(state.bank_deg) < 2:
            pilot.hold_heading_deg, self.levelling = state.heading_deg, False

    # Experiments and changes
    def try_out(self, experiment):
        """Do an experiment with the present flight, or with a new one if it has ended."""
        if self.flight.over:
            self.begin()
        self._take_over()
        self.run = Run(experiment, self.flight, self.units)
        self._say(f"{experiment.about} The result follows here.")
        self.set_flying(True)

    def skip(self):
        """Fly the rest of the experiment as fast as it computes, in a second or two."""
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            while self.run:
                self.flight.advance(STEP_S)
                self._watch()
        finally:
            QApplication.restoreOverrideCursor()
        self._arrive()

    def setup(self):
        """How a flight starts with what is set on the page."""
        return Setup(**{name: dial.value for name, dial in self.changes.items()})

    def _put_changes(self, setup, craft):
        for name, dial in self.changes.items():
            dial.put(getattr(setup, name))
        usable(self.undo, setup != usual_setup(craft))

    def _change(self, name):
        """Carry a change over to the flight. A height or speed to start from waits for the next one."""
        flight, setup = self.flight, self.setup()
        if name == "load_kg":
            flight.carry(setup.load_kg)
        elif name.startswith("wind"):
            flight.set_wind(setup.wind_m_s, setup.wind_from_deg)
        elif name == "turbulence":
            flight.set_turbulence(setup.turbulence)
        elif name not in ("altitude_m", "speed_m_s"):
            flight.change(**{name: getattr(setup, name)})
        usable(self.undo, setup != usual_setup(flight.craft))
        self._clear_comparison()

    def undo_changes(self):
        """Give the aircraft and the weather back as they were."""
        self._put_changes(usual_setup(self.flight.craft), self.flight.craft)
        for name in ("load_kg", "wind_m_s", "turbulence", "wing", "power", "drag", "balance"):
            self._change(name)

    # The comparison
    def _other(self):
        """The aircraft to compare with: the same one as built, when it has been changed, or another."""
        return self.crafts.get(self.other.currentData(), self.flight.craft)

    def _list_others(self):
        """List all other aircraft, and first of all the same one as built where there is something to compare."""
        here = self.flight.craft
        changed = self.setup() != usual_setup(here)
        wanted = self.other.currentData()
        with QSignalBlocker(self.other):
            model = self._aircraft_model(self.other, without=here)
            if changed:
                same = QStandardItem("The same as built")
                same.setData("", Qt.ItemDataRole.UserRole)
                model.insertRow(0, same)
            self.other.setModel(model)
            usual = "" if changed else next(key for key in RIVALS if key != here.key)
            index = -1 if wanted is None else self.other.findData(wanted)
            self.other.setCurrentIndex(index if index >= 0 else self.other.findData(usual))
        self._list_experiments()

    def _list_experiments(self):
        """Offer what both aircraft can do."""
        others = fitting(self._other())
        both = [experiment for experiment in fitting(self.flight.craft) if experiment in others]
        if {self.flight.craft.key, self._other().key} == set(TRAINERS):
            both.extend(TRAINER_CHARTS)
        wanted = self.what.currentText()
        with QSignalBlocker(self.what):
            self.what.clear()
            for experiment in both:
                self.what.addItem(experiment.name, experiment)
            self.what.setCurrentIndex(max(0, self.what.findText(wanted)))
        self._explain_trainer()
        usable(self.compare_button, bool(both))

    def _explain_trainer(self):
        experiment = self.what.currentData()
        if experiment in TRAINER_CHARTS:
            self.trainer_note.setText(f"{experiment.about} Settings from Change do not apply.")
        self.trainer_note.setVisible(experiment in TRAINER_CHARTS)

    def compare(self):
        """Fly both aircraft through the same experiment and lay the flights side by side."""
        experiment, here, other = self.what.currentData(), self.flight.craft, self._other()
        setup, usual = self.setup(), usual_setup(here)
        weather = {
            name: getattr(setup, name) for name in ("wind_m_s", "wind_from_deg", "turbulence")
        }
        first = (here, setup, here.name if setup == usual else f"{here.name}, changed")
        second = (here, usual, f"{here.name}, as built")
        if other is not here:
            second = (other, usual_setup(other, **weather), other.name)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if experiment in TRAINER_CHARTS:
                self.compared = [
                    trainer_comparison(craft, self.units, experiment) for craft in (here, other)
                ]
            else:
                self.compared = [
                    fly(experiment, craft, start, name, self.units)
                    for craft, start, name in (first, second)
                ]
        except SandboxError as error:
            self.compared = []
            self._show_comparison()
            self.outcome.setText(str(error))
            return
        finally:
            QApplication.restoreOverrideCursor()
        with QSignalBlocker(self.quantity):
            self.quantity.setCurrentIndex(self.quantity.findData(chart_for(experiment)))
        self._show_comparison()

    def _clear_comparison(self):
        if self.compared or self.outcome.text():
            self.compared = ()
            self._show_comparison()

    def _show_comparison(self):
        flights = self.compared
        self.outcome.setText("\n".join(f"{flight.label}: {flight.result}" for flight in flights))
        names = list(dict.fromkeys(name for flight in flights for name in flight.values))
        self.table.setRowCount(len(names))
        if flights:
            self.table.setHorizontalHeaderLabels(["", *(two_lines(f.label) for f in flights)])
        for row, name in enumerate(names):
            self.table.setItem(row, 0, QTableWidgetItem(name))
            for column, flight in enumerate(flights, 1):
                value, unit = flight.values.get(name, (None, ""))
                text = "" if value is None else f"{short(value)} {unit}"
                self.table.setItem(row, column, QTableWidgetItem(text))
        for part, there in (
            (self.table, bool(names)),
            (self.drawn, bool(flights)),
            (self.save_compared, bool(flights)),
        ):
            part.setVisible(there)
        self._draw()

    def _draw(self):
        if not self.compared:
            self.chart.clear()
            return
        units = self.units
        title, unit, value = CHARTS[self.quantity.currentData()]
        name, per_si = {
            "speed": (units.speed, units.per_m_s),
            "height": (units.height, units.per_m),
            "climb": (units.climb, units.climb_per_m_s),
        }.get(unit, (unit, 1.0))
        self.chart.show_flights(
            self.compared, title, name, lambda state, first: per_si * value(state, first)
        )

    # Files
    def _this_flight(self):
        craft = self.flight.craft
        return Flight(craft.name, craft, tuple(self.flight.history), "", {})

    def _save(self, flights):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save as CSV", "sandbox-flight.csv", "CSV files (*.csv)"
        )
        if not path:
            return
        try:
            save_csv(path, flights)
        except OSError as error:
            warn(self, "Save failed", str(error))

    # What the lists under the picture set
    def _set_pace(self):
        self.rate = self.pace.currentData()

    def _set_units(self):
        """Say every speed, height and climb in other units. A comparison would mix them, so it goes."""
        name = self.scale.currentData()
        self.units = self.flight.units = UNITS[name]
        self.view.set_units(name)
        for dial in (*self.hands.values(), *self.changes.values()):
            dial.refresh()
        self._clear_comparison()

    # Coming and going
    def _turn_page(self):
        """The chart takes the picture's place while two flights are compared, and the flight waits."""
        comparing = self.steps.current() == "Compare"
        self.big.setCurrentWidget(self.chart if comparing else self.view)
        self.below.setHidden(comparing)
        self.again.setHidden(comparing)
        if comparing:
            self._list_others()
        elif not self.steps.bar.hasFocus():  # whose own arrow keys go from step to step
            self.view.setFocus()
        self._run_clock()

    def showEvent(self, event):
        super().showEvent(event)
        if not self.crafts:
            self._open()
        self.view.setFocus()  # so that the arrow keys fly at once
        self._run_clock()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._drop_keys()
        self._run_clock()

    def event(self, event):
        if event.type() == QEvent.Type.WindowDeactivate:
            self._drop_keys()  # the window will not hear of their release
        return super().event(event)

    def _drop_keys(self):
        for key in tuple(self.down):
            self._let_go(key)


def say_load(value_kg):
    return f"{value_kg:,.{0 if value_kg >= 10 else 2}f} kg" if value_kg else "none"


def say_turbulence(value):
    return ("calm", "light", "moderate", "severe")[round(3 * value)]


def step_of(size):
    """A round step for a slider, near a hundredth of a size: 1, 2 or 5 times a power of ten."""
    power = 10.0 ** floor(log10(size / 100))
    return next(step * power for step in (5, 2, 1) if step * power <= size / 100)
