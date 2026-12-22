"""Endurance design sweep in the Optimise step of the Aerodynamics workspace (roadmap item 6.4).

It varies two inputs of the endurance chain through design_sweep.sweep(), shows every combination in a grid and exports
them as CSV. It reads the chain and never changes it. docs/design-sweeps.md gives the method and its limits.
"""

from PySide6.QtCore import QIODevice, QSaveFile, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHeaderView,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import design_sweep
from .endurance_panel import optional_limit, optional_value
from .number_box import NumberBox, list_question
from .page import (
    NO_LIMIT,
    Columns,
    Disclosure,
    Fields,
    Notice,
    Prose,
    TitleRow,
    in_a_row,
    rows,
    whole_rows,
)
from .theme import button, caption, card, label, plain_tooltip


def _temperature(value):
    return "unknown" if value is None else f"{value:.1f}"


# The Show box: its name, the value's text, and the best design that the grid marks (None: the sweep's own).
VIEWS = (
    ("Endurance (min)", lambda design: f"{design.chain.endurance_min:.1f}", "endurance"),
    ("Range (km)", lambda design: f"{design.chain.range_km:.1f}", "range"),
    ("Airspeed (m/s)", lambda design: f"{design.airspeed_m_s:.1f}", None),
    ("All-up mass (kg)", lambda design: f"{design.mass_kg:.2f}", None),
    ("Pack power (W)", lambda design: f"{design.chain.value('Pack power'):.1f}", None),
    ("Peak pack current (A)", lambda design: f"{design.pack_a:.2f}", None),
    ("Peak bay (°C)", lambda design: f"{design.chain.peak_bay_temperature_c:.1f}", None),
    ("Motor (°C)", lambda design: _temperature(design.drive_check.motor_c), None),
    ("Controller (°C)", lambda design: _temperature(design.drive_check.controller_c), None),
    ("Motor current (A)", lambda design: f"{design.drive_check.motor_a:.2f}", None),
    ("Controller input (A)", lambda design: f"{design.drive_check.controller_a:.2f}", None),
)
MARKS = {
    "endurance": "longest",
    "range": "farthest",
    "mass": "lightest",
    "power": "lowest",
}  # the words that mark the best design in the grid
BEST_FILL = QColor("#e4f3ef")
REFUSED_INK = QColor("#62767e")
OVER_LIMIT = QColor("#fff0df")
OVER_INK = QColor("#803b14")


def speed_choices(objective):
    """Offer the actual optimisation policy and the fixed speed, without conflicting goals."""
    if objective in ("auto", "mass"):
        return design_sweep.AIRSPEEDS
    key = "range" if objective == "range" else "endurance"
    policy = "Its lowest pack power" if objective == "power" else design_sweep.AIRSPEEDS[key]
    return {key: policy, "chain": design_sweep.AIRSPEEDS["chain"]}


VALUES_TIP = (
    f"One to {design_sweep.MAX_VALUES} different values, separated by commas. Write decimals with a point, "
    "such as 0.36, 0.4."
)
WING_MASS_TIP = (
    "Assumed: each square metre of wing more or less than now changes the design's mass by this. Zero "
    "keeps the mass."
)
POLAR_WING_MASS_TIP = (
    "No effect while a whole-aircraft polar is loaded: the wing area cannot vary then, so no design has "
    "more or less wing."
)
READY = "Run the design sweep to evaluate every combination of the values."
STALE = "An input has changed, so the result was cleared. Run the design sweep again."


class DesignSweepCard(QWidget):
    """Two inputs and their values, the airspeed and mass rules, the grid of designs and the selected one in words."""

    def __init__(self, chain_card, parent=None):
        super().__init__(parent)
        self.endurance = chain_card
        self.result = None
        self.stale = False  # a result was cleared by a change
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(Columns(self._input_card(), self._result_card()))
        self.endurance.changed.connect(self.invalidate)
        self.endurance.chain_speed.valueChanged.connect(self._chain_speed_changed)
        self.invalidate()

    def _input_card(self):
        """The two inputs to vary and the goal. The limits and the assumed masses are each in a row of their own."""
        frame, layout = card()
        layout.addWidget(label("Endurance design sweep", "section"))
        layout.addWidget(
            Prose("Give two inputs a few values each. Studio flies every combination.")
        )
        fields = Fields(least=150, most=2)  # an input stands beside its values
        layout.addWidget(fields)
        self.chosen = ["area_m2", "parallel_cells"]  # the inputs that the Vary and And boxes show
        self.choices, self.value_fields, self.value_captions = [], [], []
        for index, text in enumerate(("Vary", "And")):
            choice = QComboBox()
            for item in design_sweep.INPUTS.values():
                choice.addItem(item.text, item.name)
            choice.setCurrentIndex(choice.findData(self.chosen[index]))
            choice.setAccessibleName(
                "First input to vary" if index == 0 else "Second input to vary"
            )
            choice.currentIndexChanged.connect(lambda _, i=index: self.choose(i))
            field = QLineEdit()
            field.setMaxLength(200)
            field.setToolTip(VALUES_TIP)
            values_caption = caption("", field)
            fields.add(text, choice)
            fields.add(values_caption, field)
            self.choices.append(choice)
            self.value_fields.append(field)
            self.value_captions.append(values_caption)
            self.fill(index)
            field.textChanged.connect(self.invalidate)
        self.objective = QComboBox()
        for key, text in design_sweep.OBJECTIVES.items():
            self.objective.addItem(text, key)
        self.objective.setAccessibleName("Optimisation objective")
        self.objective.setToolTip(
            "Match design airspeed chooses the longest endurance unless you choose best range. "
            "At a fixed speed, choose any objective to compare designs at that speed."
        )
        self.objective.currentIndexChanged.connect(self._change_objective)
        fields.add("Optimise for", self.objective)
        self.airspeed = QComboBox()
        for key, text in design_sweep.AIRSPEEDS.items():
            self.airspeed.addItem(text, key)
        self.airspeed.setAccessibleName("Design airspeed")
        self.airspeed.setToolTip(
            "A larger wing flies slower and a heavier pack faster, so each design is compared at "
            "its own best airspeed unless the chain's airspeed is chosen."
        )
        self.airspeed.currentIndexChanged.connect(self.invalidate)
        fields.add("Design airspeed", self.airspeed)
        for choice in (
            *self.choices,
            self.airspeed,
            self.objective,
        ):  # a long entry must not widen the page
            choice.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            choice.setMinimumContentsLength(8)
            choice.setToolTip(choice.toolTip() or choice.currentText())
            if choice in self.choices:
                choice.currentTextChanged.connect(choice.setToolTip)
        self.run = button("Run design sweep", self.run_typed, "primary")
        layout.addWidget(self.run)
        layout.addLayout(rows(self._limits_row(), self._masses_row()))
        layout.addStretch(1)
        return frame

    def _limits_row(self):
        fields = Fields(least=150)
        self.limit_fields = {}
        for key, title, suffix, maximum, decimals, low, first in (
            ("max_mass_kg", "Max. mass", " kg", 100, 3, 0, 5),
            ("min_range_km", "Min. range", " km", 100000, 2, 0, 10),
            ("max_bay_c", "Max. bay temp.", " °C", 500, 1, -100, 60),
            ("max_pack_a", "Max. pack current", " A", 10000, 2, 0, 10),
        ):
            spin = optional_limit(
                title, suffix, maximum, decimals=decimals, minimum=low, first=first
            )
            self.limit_fields[key] = spin
            spin.valueChanged.connect(self.invalidate)
            fields.add(title, spin)
        self.drive_note = self._text()
        self.drive_button = QPushButton("Drive limits")
        self.drive_button.setToolTip("Go to Motor and controller limits in the Endurance step.")
        self.limits_row = Disclosure(
            "Limits",
            "Rule out designs that break a limit. To turn one off, select its value and press Delete.",
            fields,
            self.drive_note,
            in_a_row(self.drive_button),
        )
        return self.limits_row

    def _masses_row(self):
        self.cell_mass = self._mass_field(
            "Cell mass",
            design_sweep.CELL_MASS_KG,
            1,
            4,
            0.001,
            " kg",
            "Assumed: each cell more or fewer than now changes the design's mass by this. Enter the "
            "mass of your own cell with its share of the pack. Zero keeps the mass.",
        )
        self.wing_mass = self._mass_field(
            "Wing mass", design_sweep.WING_MASS_KG_PER_M2, 50, 2, 0.1, " kg/m²", WING_MASS_TIP
        )
        fields = Fields(least=150)
        fields.add("Cell mass, assumed", self.cell_mass)
        fields.add("Wing mass, assumed", self.wing_mass)
        return Disclosure("Assumed masses", fields)

    def _result_card(self):
        frame, layout = card()
        self.export = button("Export design sweep CSV…", self.export_csv)
        layout.addWidget(TitleRow("Designs", self.export))
        self.status = self._text()
        layout.addWidget(self.status)
        self.grid_view = QWidget()  # everything that needs a result, hidden until there is one
        layout.addWidget(self.grid_view)
        view = QVBoxLayout(self.grid_view)
        view.setContentsMargins(0, 0, 0, 0)
        self.show_box = QComboBox()
        for name, *_ in VIEWS:
            self.show_box.addItem(name)
        self.show_box.setAccessibleName("Quantity shown in the grid")
        self.show_box.currentIndexChanged.connect(self.fill_grid)
        view.addLayout(in_a_row(caption("Show", self.show_box), self.show_box))
        self.axes_note = Prose()
        view.addWidget(self.axes_note)
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setWordWrap(False)
        self.table.setCornerButtonEnabled(False)
        self.table.setAccessibleName("Design sweep grid")
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(94)  # "489.7 longest" in bold; eight columns fit at 900 px
        header.setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.table.currentCellChanged.connect(self.show_detail)
        view.addWidget(whole_rows(self.table))
        self.design_name = label("", "eyebrow")
        self.design_name.setWordWrap(True)
        view.addWidget(self.design_name)
        self.problem = Notice(warning=True)  # why the chain refused it, or which limits it misses
        view.addWidget(self.problem)
        self.readings = Fields(least=125)
        view.addWidget(self.readings)
        self.metrics = [
            self.readings.add(title, label("", "metric"))
            for title in ("Endurance", "Range", "Airspeed", "All-up mass")
        ]
        self.detail = self._text()
        self.detail_row = Disclosure("", self.detail)
        view.addWidget(self.detail_row)
        layout.addStretch(1)
        return frame

    def _mass_field(self, name, value, highest, decimals, step, suffix, tip):
        spin = NumberBox()
        spin.setDecimals(decimals)
        spin.setRange(0, highest)
        spin.setSingleStep(step)
        spin.setSuffix(suffix)
        spin.setValue(value)
        spin.setKeyboardTracking(False)
        spin.setAccessibleName(f"{name}, assumed")
        spin.setToolTip(tip)
        spin.valueChanged.connect(self.invalidate)
        return spin

    @staticmethod
    def _text():
        text = Prose()  # a refusal can name a file
        text.setMaximumWidth(NO_LIMIT)
        return text

    def choose(self, index):
        """Follow a Vary or And box. Choosing the other box's input swaps the two, with their values."""
        name, other = self.choices[index].currentData(), 1 - index
        if name == self.chosen[other]:
            with QSignalBlocker(self.choices[other]):
                self.choices[other].setCurrentIndex(
                    self.choices[other].findData(self.chosen[index])
                )
            self.chosen.reverse()
            texts = [field.text() for field in self.value_fields]
            for i, text in enumerate(reversed(texts)):
                self.fill(i, text)
        else:
            self.chosen[index] = name
            self.fill(index)
        self.invalidate()

    def fill(self, index, text=None):
        """The caption and the values of one input: text, or values around the chain's own."""
        name = self.chosen[index]
        item = design_sweep.INPUTS[name]
        if text is None:
            text = ", ".join(
                f"{value:.10g}"
                for value in design_sweep.suggested_values(self.endurance.case(), name)
            )
        self.value_captions[index].setText(
            f"Values ({item.unit})" if item.unit else "Values (cells)"
        )
        self.value_fields[index].setAccessibleName(f"Values of {item.title}, separated by commas")
        self.value_fields[index].setText(text)

    def _change_objective(self, *_):
        previous = self.airspeed.currentData()
        choices = speed_choices(self.objective.currentData())
        with QSignalBlocker(self.airspeed):
            self.airspeed.clear()
            for key, text in choices.items():
                self.airspeed.addItem(text, key)
            if previous in choices:
                self.airspeed.setCurrentIndex(self.airspeed.findData(previous))
        self.invalidate()

    def limits(self):
        return design_sweep.Limits(
            **{name: optional_value(spin) for name, spin in self.limit_fields.items()}
        )

    def _drive_summary(self):
        drive = self.endurance.drive_limits()
        active = []
        for device, current, temp in (
            ("Motor", drive.max_motor_a, drive.max_motor_c),
            ("Controller", drive.max_controller_a, drive.max_controller_c),
        ):
            values = []
            if current is not None:
                values.append(f"{current:g} A")
            if temp is not None:
                values.append(f"{temp:g} °C")
            if values:
                active.append(f"{device} ≤ {' and '.join(values)}")
        return " · ".join(active) if active else "Motor and controller limits are off."

    def _chain_speed_changed(self, *_):
        if (
            self.airspeed.currentData() == "chain"
        ):  # no other sweep depends on the speed of the chain table
            self.invalidate()

    def invalidate(self, *_):
        """Clear the result, and say so or say why these inputs cannot vary."""
        self.stale = self.stale or self.result is not None
        self.result = None
        self.export.hide()
        self.grid_view.hide()
        self.table.setRowCount(0)
        self.detail.clear()
        self.wing_mass.setToolTip(
            WING_MASS_TIP if self.endurance.aircraft_polar is None else POLAR_WING_MASS_TIP
        )
        self.drive_note.setText(self._drive_summary())
        message = STALE if self.stale else READY
        try:
            design_sweep.check_inputs(self.endurance.case(), *self.chosen)
        except ValueError as exc:
            message = f"{STALE} {exc}" if self.stale else str(exc)
        self.status.setText(message)

    def run_typed(self):
        """Run the sweep that the user typed, unless a comma in it may be meant as a decimal mark. A saved sweep runs as
        it was saved, on any system."""
        for name, field in zip(self.chosen, self.value_fields):
            item = design_sweep.INPUTS[name]
            question = list_question(field.text(), field.locale().decimalPoint())
            if question and not item.whole:
                self.invalidate()
                self.status.setText(f"{item.text}: {question}")
                return
        self.run_sweep()

    def run_sweep(self):
        self.invalidate()
        self.stale = False
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            values = [
                design_sweep.parse_values(name, field.text())
                for name, field in zip(self.chosen, self.value_fields)
            ]
            self.result = design_sweep.sweep(
                self.endurance.case(),
                self.chosen[0],
                values[0],
                self.chosen[1],
                values[1],
                cell_mass_kg=self.cell_mass.value(),
                wing_mass_kg_per_m2=self.wing_mass.value(),
                airspeed=self.airspeed.currentData(),
                speed_m_s=self.endurance.chain_speed.value(),
                limits=self.limits(),
                drive=self.endurance.drive_limits(),
                objective=self.objective.currentData(),
            )
        except (
            OSError,
            ValueError,
        ) as exc:  # a value to correct, an input that cannot vary, or unreadable data
            self.status.setText(str(exc))
            return
        finally:
            QGuiApplication.restoreOverrideCursor()
        result = self.result
        self.status.setText(design_sweep.summary(result, figures=False))
        first, second = result.inputs
        self.table.setRowCount(len(result.values[0]))
        self.table.setColumnCount(len(result.values[1]))
        for item, values, set_labels in (
            (first, result.values[0], self.table.setVerticalHeaderLabels),
            (second, result.values[1], self.table.setHorizontalHeaderLabels),
        ):
            set_labels([item.heading(value) for value in values])
        self.fill_grid()
        best = result.best
        index = next((i for i, d in enumerate(result.designs) if d is best), 0)
        self.table.setCurrentCell(*divmod(index, len(result.values[1])))
        self.show_detail()
        self.export.show()
        self.grid_view.show()

    def fill_grid(self, *_):
        """Every design's value of the quantity chosen under Show, with the best design marked in words."""
        result = self.result
        if result is None:
            return
        _, text, goal = VIEWS[self.show_box.currentIndex()]
        # A specific optimisation keeps its winner when the user inspects another quantity.
        if not result.optimising and goal:
            best = result.best_range if goal == "range" else result.best_endurance
        else:
            goal, best = result.objective, result.best
        note = f"Rows show {result.inputs[0].phrase}. Columns show {result.inputs[1].phrase}."
        if any(d.violations for d in result.designs):
            note += " × means no speed met every limit. Select the cell for details."
        self.axes_note.setText(note)
        bold = self.table.font()
        bold.setBold(True)
        for row in range(self.table.rowCount()):
            for column in range(self.table.columnCount()):
                design = result.design(row, column)
                item = QTableWidgetItem(text(design) if design.chain else "refused")
                item.setTextAlignment(Qt.AlignCenter)
                if design.violations:
                    item.setText("× " + item.text())
                    item.setForeground(OVER_INK)
                    item.setBackground(OVER_LIMIT)
                    item.setToolTip(plain_tooltip(design_sweep.detail(result, design)))
                elif design is best:
                    item.setText(f"{item.text()} {MARKS[goal]}")
                    item.setFont(bold)
                    item.setBackground(BEST_FILL)
                elif design.chain is None:
                    item.setForeground(REFUSED_INK)
                    item.setToolTip(plain_tooltip(design.refusal))
                self.table.setItem(row, column, item)

    def show_detail(self, *_):
        """The selected design: its figures, what rules it out, and in a row how it got there."""
        row, column = self.table.currentRow(), self.table.currentColumn()
        if self.result is None or row < 0 or column < 0:
            self.detail.clear()
            return
        design = self.result.design(row, column)
        name, chain = design_sweep.described(self.result, design), design.chain
        self.design_name.setText(name[0].upper() + name[1:])
        self.problem.setText(" ".join(design.violations) if chain else f"Refused. {design.refusal}")
        self.readings.setVisible(chain is not None)
        notes = 0
        if chain:
            for reading, text in zip(
                self.metrics,
                (
                    f"{chain.endurance_min:.1f} min",
                    f"{chain.range_km:.1f} km",
                    f"{design.airspeed_m_s:.1f} m/s",
                    f"{design.mass_kg:.2f} kg",
                ),
            ):
                reading.setText(text)
            notes = len(chain.warnings) + bool(design.speed_note)
        self.detail_row.set_title(
            f"{notes} note{'s' * (notes != 1)} on this design" if notes else "This design in detail"
        )
        self.detail.setText(design_sweep.detail(self.result, design))

    def export_csv(self):
        result = self.result
        if result is None:
            return
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export design sweep CSV", "endurance-design-sweep.csv", "CSV (*.csv)"
        )
        if not filename:
            return
        payload = design_sweep.design_csv(result).encode("utf-8")
        output = QSaveFile(filename)
        if (
            not output.open(QIODevice.WriteOnly)
            or output.write(payload) != len(payload)
            or not output.commit()
        ):
            self.status.setText(
                f"{design_sweep.summary(result, figures=False)}\nExport failed. {output.errorString()}"
            )
