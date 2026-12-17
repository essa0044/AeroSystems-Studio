"""Endurance design sweep card under the flight power check in the Aerodynamics workspace (roadmap item 6.4).

The card varies two inputs of the endurance chain above through design_sweep.sweep(), shows every combination in a grid
and exports them as CSV. It reads the chain and never changes it. docs/design-sweeps.md gives the method and its limits.
"""

from PySide6.QtCore import QIODevice, QSaveFile, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import design_sweep
from .theme import button, caption, card, label

# The Show box: its name, what the grid holds, the value's text, and the best design it marks (None: the sweep's own).
VIEWS = (
    (
        "Endurance (min)",
        "Endurance in minutes",
        lambda design: f"{design.chain.endurance_min:.1f}",
        "endurance",
    ),
    ("Range (km)", "Range in kilometres", lambda design: f"{design.chain.range_km:.1f}", "range"),
    (
        "Airspeed (m/s)",
        "Airspeed in metres per second",
        lambda design: f"{design.airspeed_m_s:.1f}",
        None,
    ),
    ("All-up mass (kg)", "All-up mass in kilograms", lambda design: f"{design.mass_kg:.2f}", None),
)
MARKS = {
    "endurance": "longest",
    "range": "farthest",
}  # the words that mark the best design in the grid
BEST_FILL = QColor("#e4f3ef")
REFUSED_INK = QColor("#62767e")
VALUES_TIP = (
    f"One to {design_sweep.MAX_VALUES} different values, separated by commas. Write decimals with a point, "
    "such as 0.36, 0.4."
)
WING_MASS_TIP = (
    "Assumed: each square metre of wing more or less than above changes the design's mass by this. Zero "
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
        frame, layout = card()
        outer.addWidget(frame)
        top = QHBoxLayout()
        layout.addLayout(top)
        top.addWidget(label("Endurance design sweep", "section"), 1)
        self.export = button("Export design sweep CSV…", self.export_csv)
        top.addWidget(self.export)
        intro = label(
            "Change two inputs of the endurance chain above and see which combination flies longest or "
            "farthest, and which limit refuses the others. Each design carries the mass of its own cells and "
            "wing area. Endurance here is a model result.",
            "muted",
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        grid = QGridLayout()
        layout.addLayout(grid)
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
            for column, (heading, widget) in enumerate(
                ((caption(text, choice), choice), (values_caption, field))
            ):
                grid.addWidget(heading, 0, 2 * index + column)
                grid.addWidget(widget, 1, 2 * index + column)
            self.choices.append(choice)
            self.value_fields.append(field)
            self.value_captions.append(values_caption)
            self.fill(index)
            field.textChanged.connect(self.invalidate)
        self.airspeed = QComboBox()
        for key, text in design_sweep.AIRSPEEDS.items():
            self.airspeed.addItem(text, key)
        self.airspeed.setAccessibleName("Design airspeed")
        self.airspeed.setToolTip(
            "A larger wing flies slower and a heavier pack faster, so each design is compared at "
            "its own best airspeed unless the chain's airspeed is chosen."
        )
        self.airspeed.currentIndexChanged.connect(self.invalidate)
        self.cell_mass = self._mass_field(
            "Cell mass",
            design_sweep.CELL_MASS_KG,
            1,
            4,
            0.001,
            " kg",
            "Assumed: each cell more or fewer than in the chain above changes the design's mass by this. Enter the "
            "mass of your own cell with its share of the pack. Zero keeps the mass.",
        )
        self.wing_mass = self._mass_field(
            "Wing mass", design_sweep.WING_MASS_KG_PER_M2, 50, 2, 0.1, " kg/m²", WING_MASS_TIP
        )
        for column, (text, widget) in enumerate(
            (
                ("Design airspeed", self.airspeed),
                ("Cell mass, assumed", self.cell_mass),
                ("Wing mass, assumed", self.wing_mass),
            )
        ):
            grid.addWidget(caption(text, widget), 2, column)
            grid.addWidget(widget, 3, column)
        self.run = button("Run design sweep", self.run_sweep)
        grid.addWidget(self.run, 3, 3)
        for column in range(4):
            grid.setColumnStretch(column, 1)
        for choice in (*self.choices, self.airspeed):  # a long entry must not widen the page
            choice.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            choice.setMinimumContentsLength(8)  # 12 made the card the widest one with Linux's fonts

        self.status = self._text()
        layout.addWidget(self.status)
        self.grid_view = QWidget()  # everything that needs a result, hidden until there is one
        layout.addWidget(self.grid_view)
        view = QVBoxLayout(self.grid_view)
        view.setContentsMargins(0, 0, 0, 0)
        show_row = QHBoxLayout()
        view.addLayout(show_row)
        self.show_box = QComboBox()
        for name, *_ in VIEWS:
            self.show_box.addItem(name)
        self.show_box.setAccessibleName("Quantity shown in the grid")
        self.show_box.currentIndexChanged.connect(self.fill_grid)
        self.axes_note = label("", "muted")
        self.axes_note.setWordWrap(True)
        show_row.addWidget(caption("Show", self.show_box))
        show_row.addWidget(self.show_box)
        show_row.addSpacing(8)
        show_row.addWidget(self.axes_note, 1)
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
        self.table.horizontalScrollBar().rangeChanged.connect(self._fit_height)
        view.addWidget(self.table)
        self.detail = self._text()
        view.addWidget(self.detail)
        self.endurance.changed.connect(self.invalidate)
        self.endurance.chain_speed.valueChanged.connect(self._chain_speed_changed)
        self.invalidate()

    def _mass_field(self, name, value, highest, decimals, step, suffix, tip):
        spin = QDoubleSpinBox()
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
        text = label("", "muted")
        text.setTextFormat(Qt.PlainText)  # a refusal can name a file
        text.setWordWrap(True)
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

    def _chain_speed_changed(self, *_):
        if (
            self.airspeed.currentData() == "chain"
        ):  # no other sweep depends on the speed of the chain table
            self.invalidate()

    def invalidate(self, *_):
        """Clear the result, and say so or say why these inputs cannot vary."""
        self.stale = self.stale or self.result is not None
        self.result = None
        self.export.setEnabled(False)
        self.grid_view.hide()
        self.table.setRowCount(0)
        self.detail.clear()
        self.wing_mass.setToolTip(
            WING_MASS_TIP if self.endurance.aircraft_polar is None else POLAR_WING_MASS_TIP
        )
        message = STALE if self.stale else READY
        try:
            design_sweep.check_inputs(self.endurance.case(), *self.chosen)
        except ValueError as exc:
            message = f"{STALE} {exc}" if self.stale else str(exc)
        self.status.setText(message)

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
        self.status.setText(design_sweep.summary(result))
        first, second = result.inputs
        self.table.setRowCount(len(result.values[0]))
        self.table.setColumnCount(len(result.values[1]))
        for item, values, set_labels in (
            (first, result.values[0], self.table.setVerticalHeaderLabels),
            (second, result.values[1], self.table.setHorizontalHeaderLabels),
        ):
            set_labels([item.heading(value) for value in values])
        self.fill_grid()
        best = result.best_range if result.airspeed == "range" else result.best_endurance
        index = result.designs.index(best) if best else 0
        self.table.setCurrentCell(*divmod(index, len(result.values[1])))
        self.show_detail()
        self.export.setEnabled(True)
        self.grid_view.show()
        self._fit_height()

    def fill_grid(self, *_):
        """Every design's value of the quantity chosen under Show, with the best design marked in words."""
        result = self.result
        if result is None:
            return
        _, title, text, goal = VIEWS[self.show_box.currentIndex()]
        goal = goal or ("range" if result.airspeed == "range" else "endurance")
        best = result.best_range if goal == "range" else result.best_endurance
        self.axes_note.setText(
            f"{title}. Rows: {result.inputs[0].phrase}. Columns: {result.inputs[1].phrase}."
        )
        bold = self.table.font()
        bold.setBold(True)
        for row in range(self.table.rowCount()):
            for column in range(self.table.columnCount()):
                design = result.design(row, column)
                item = QTableWidgetItem(text(design) if design.chain else "refused")
                item.setTextAlignment(Qt.AlignCenter)
                if design is best:
                    item.setText(f"{item.text()} {MARKS[goal]}")
                    item.setFont(bold)
                    item.setBackground(BEST_FILL)
                elif design.chain is None:
                    item.setForeground(REFUSED_INK)
                self.table.setItem(row, column, item)

    def _fit_height(self, *_):
        """Tall enough for every row, so that the grid does not scroll inside the scrolling page."""
        table, bar = self.table, self.table.horizontalScrollBar()
        table.setFixedHeight(
            table.horizontalHeader().sizeHint().height()
            + table.verticalHeader().length()
            + 2 * table.frameWidth()
            + (bar.sizeHint().height() if bar.maximum() else 0)
        )

    def show_detail(self, *_):
        row, column = self.table.currentRow(), self.table.currentColumn()
        self.detail.setText(
            design_sweep.detail(self.result, self.result.design(row, column))
            if self.result and row >= 0 and column >= 0
            else ""
        )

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
                f"{design_sweep.summary(result)}\nExport failed. {output.errorString()}"
            )
