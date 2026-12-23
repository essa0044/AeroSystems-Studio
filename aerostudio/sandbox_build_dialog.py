"""The window in which a person builds an aircraft of their own for the Sandbox.

It asks for a few numbers and says at once what they mean: how slowly and how fast the aircraft would fly, and what
will go wrong. A design with a warning can still be flown, because finding out is what the Sandbox is for.
"""

from dataclasses import replace

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLineEdit, QVBoxLayout

from .number_box import NumberBox, NumberDialog
from .page import Disclosure, Fields, Notice, Prose, primary, tab_order, usable
from .sandbox_builder import DESIGN_KINDS, LIMITS, STARTS, Design, check, estimate
from .sandbox_types import SandboxError
from .theme import button, label

# Caption, unit, decimals, step and what it means. Without a step, a step is a tenth of what is there: a model glider
# weighs 1 kg and an airliner 70,000.
NUMBERS = {
    "span_m": ("Span", " m", 1, None, "From one wing tip to the other."),
    "wing_area_m2": ("Wing area", " m²", 2, None, "Of the whole wing. More flies more slowly."),
    "mass_kg": ("Mass", " kg", 1, None, "Everything together: aircraft, people and fuel."),
    "engines": ("Engines", "", 0, 1.0, "How many there are, from none to four."),
    "power_kw_each": (
        "Power of each",
        " kW",
        2,
        None,
        "At sea level. A small car has about 60 kW.",
    ),
    "thrust_n_each": ("Thrust of each", " N", 0, None, "At sea level. 10 N lift one kilogram."),
    "sweep_deg": ("Sweep", "°", 1, 1.0, "How far the wing leans back. Fast jets need it."),
    "tail": ("Tail size", " × usual", 2, 0.05, "A larger tail steadies the aircraft."),
    "balance": (
        "Balance",
        " %",
        1,
        1.0,
        "Where the weight sits: 0 is the front of the wing, 100 its back.",
    ),
}
FEW = ("span_m", "wing_area_m2", "mass_kg", "engines", "power_kw_each", "thrust_n_each")


class BuildDialog(NumberDialog):
    """After exec() has returned Accepted, design() is what the person has built. After DELETED, they no longer want the
    design with which the window opened."""

    DELETED = 2

    def __init__(self, parent=None, design=None):
        super().__init__(parent)
        self.setWindowTitle("Build your own aircraft")
        layout = QVBoxLayout(self)
        layout.setSpacing(9)
        layout.addWidget(
            Prose("Start from one of these, change a number, and see what it does to the flight.")
        )
        most = Fields(least=170, most=3)
        layout.addWidget(most)
        self.start = QComboBox()
        self.start.addItems([start.name for start in STARTS])
        self.start.setToolTip("Fills in all numbers below.")
        self.start.activated.connect(lambda index: self.show_design(STARTS[index]))
        self.name = QLineEdit()
        self.name.setMaxLength(40)
        self.name.setToolTip("Under this name you find it in the list of aircraft.")
        self.name.textChanged.connect(self._update)
        self.kind = QComboBox()
        self.kind.addItems(DESIGN_KINDS)
        self.kind.setToolTip("What drives it: nothing, propellers or jets.")
        self.kind.currentIndexChanged.connect(self._update)
        self._add(most, "Start from", self.start)
        self._add(most, "Name", self.name)
        self._add(most, "Kind", self.kind)
        rest = Fields(least=170, most=3)
        self.boxes = {}
        for name, (title, unit, decimals, step, tip) in NUMBERS.items():
            box = self.boxes[name] = NumberBox()
            box.setDecimals(decimals)
            box.setRange(*LIMITS[name])
            if step is None:
                box.setStepType(NumberBox.StepType.AdaptiveDecimalStepType)
            else:
                box.setSingleStep(step)
            box.setSuffix(unit)
            box.setToolTip(tip)
            box.valueChanged.connect(self._update)
            self._add(most if name in FEW else rest, title, box)
        self.more = Disclosure("Sweep, tail and balance", rest)
        layout.addWidget(self.more)
        self.flies = label("", "section")
        self.flies.setWordWrap(True)
        self.flies.setMinimumWidth(1)
        self.flies.setAccessibleName("How it would fly")
        layout.addWidget(self.flies)
        self.notice = Notice(warning=True)
        layout.addWidget(self.notice)
        layout.addStretch(1)
        row = QHBoxLayout()
        self.delete = button("Delete it", lambda: self.done(self.DELETED))
        self.delete.setToolTip("Takes this aircraft out of the list.")
        usable(self.delete, design is not None)
        row.addWidget(self.delete)
        row.addStretch(1)
        self.fly, cancel = button("Fly it", self.accept), button("Cancel", self.reject)
        primary(self.fly)
        self.fly.setDefault(True)
        row.addWidget(self.fly)
        row.addWidget(cancel)
        layout.addLayout(row)
        tab_order(most, self.more.toggle, rest, self.notice, self.delete, self.fly, cancel)
        self.resize(640, self.sizeHint().height())
        self.show_design(design or replace(STARTS[2], name="My aircraft"))
        if design is None:
            self.start.setCurrentIndex(2)
        else:
            self.start.setCurrentIndex(-1)
            self.start.setPlaceholderText("Your last one")

    @staticmethod
    def _add(fields, title, control):
        fields.add(title, control).setAccessibleName(title)

    def show_design(self, design):
        """Fill in all fields at once."""
        quiet = [QSignalBlocker(field) for field in (self.name, self.kind, *self.boxes.values())]
        self.name.setText(design.name)
        self.kind.setCurrentText(design.kind)
        for name, box in self.boxes.items():
            box.setValue(getattr(design, name))
        for each in quiet:
            each.unblock()
        self._update()

    def design(self):
        """The Design in the fields. Raises SandboxError where they do not make one."""
        values = {name: box.value() for name, box in self.boxes.items()}
        values["engines"] = int(values["engines"])
        return Design(self.name.text().strip(), self.kind.currentText(), **values)

    def _update(self, *_):
        """Show the fields that the kind has, and say how the design would fly. Return whether there is one."""
        kind = self.kind.currentText()
        for name, wanted in (
            ("engines", kind != "Glider"),
            ("power_kw_each", kind == "Propeller aircraft"),
            ("thrust_n_each", kind == "Jet"),
        ):
            usable(self.boxes[name], wanted)
        try:
            design = self.design()
        except SandboxError as error:
            self.flies.setText("")
            self.notice.setText(str(error))
            return False
        self.flies.setText(flight_of(design))
        self.notice.setText("\n".join(check(design)))
        return True

    def accept(self):
        if self._update():
            super().accept()


def flight_of(design):
    """One line on how a design would fly."""
    found = estimate(design)
    if found.stall_m_s > 300:
        return "The wing cannot carry this weight at any speed below that of sound."
    parts = [
        f"Stalls at {3.6 * found.stall_m_s:,.0f} km/h",
        f"glides {found.glide:.0f} m for each metre down",
    ]
    if found.climb_m_s > 0:
        parts.append(f"climbs {found.climb_m_s:.1f} m/s")
    else:
        parts.append(f"sinks at least {-found.climb_m_s:.1f} m/s")
    if found.top_m_s:
        parts.append(f"reaches {3.6 * found.top_m_s:,.0f} km/h")
    return ", ".join(parts) + "."
