"""Electric endurance card at the foot of the Aerodynamics workspace (roadmap item 4.1).

The card flies the wing of the E387 wing study above it, read from the study's inputs, through endurance.sweep(). It
shows endurance and range against airspeed, the chain at one airspeed with each step's basis, and exports the sweep
as CSV. docs/endurance.md gives the equations, assumptions and limits.
"""

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QIODevice, QPointF, QRectF, QSaveFile, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDoubleSpinBox, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView, QPushButton,
    QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import aero_lab as aero, charts, endurance
from .theme import CHART, CHART_GREY, CHART_SHADE, CHART_TEAL, caption, card, label

# name, caption, lowest, highest, decimals (None: a whole number), step, suffix, tooltip; defaults are EnduranceCase's.
FIELDS = (
    ("parasite_drag_area_m2", "Parasite drag area", 0, .1, 4, .001, " m²",
     "Assumed drag area of the fuselage, tail and gear: their drag is the dynamic pressure times this area."),
    ("propeller_diameter_m", "Propeller diameter", .05, 2, 3, .01, " m",
     "Propeller diameter D: thrust is ρ n² D⁴ CT and shaft power ρ n³ D⁵ CP."),
    ("motor_kv_rpm_per_v", "Motor Kv", 10, 5000, 0, 10, " rpm/V", "Assumed motor speed constant."),
    ("motor_no_load_current_a", "Motor no-load current", 0, 20, 2, .05, " A",
     "Assumed current I0 that the motor draws at any load."),
    ("motor_resistance_ohm", "Motor resistance", 0, 5, 3, .005, " Ω", "Assumed winding resistance Rm."),
    ("controller_efficiency", "Controller efficiency", .5, 1, 2, .01, "",
     "Assumed: the pack supplies the motor's input power divided by this."),
    ("series_cells", "Cells in series", 1, 24, None, 1, "",
     "The motor voltage must not exceed the series cells at their 3.20 V cutoff."),
    ("parallel_cells", "Cells in parallel", 1, 24, None, 1, "",
     f"Each cell carries the pack current over this, at most {endurance.MAX_CELL_CURRENT_A:.1f} A."),
    ("bay_conductance_w_per_k", "Bay conductance", .01, 20, 2, .05, " W/K",
     "Assumed heat conductance from the battery bay to the outside air."),
)
COLUMNS = ("Step", "Value", "Unit", "Basis", "Source")
PROPELLER_FILES = "Propeller tables (*.txt *.dat);;All files (*)"
NO_RESULT = "The endurance chain could not run."
NO_FLIGHT = "No airspeed in the sweep is inside the data and limits. The text below gives the reasons."
SHADE = QColor(*CHART_SHADE)


def _flight_independent(wing):
    """The wing alone: the chain sets its own airspeed and angle, so the study's are reset to their defaults."""
    default = aero.WingCase()
    return replace(wing, speed_m_s=default.speed_m_s, effective_alpha_deg=default.effective_alpha_deg,
                   balance_lift=False)


def _number(value):
    return f"{value:,.0f}" if abs(value) >= 1000 else f"{value:.4g}"


def _first_sentence(text):
    return text.split(". ")[0].rstrip(".") + "."


def summary(result):
    """The best speeds of a sweep, the speeds it evaluates and why the speeds beyond them are refused."""
    points = result.points
    flown = [point for point in points if point.chain]
    if not flown:  # name a limit if one applies: a speed inside the data refused by the duty or the cell current
        limited = next((point for point in points if not point.outside), None)
        reason = (f"At {limited.speed_m_s:.1f} m/s: {_first_sentence(limited.refusal)}" if limited
                  else _first_sentence(points[0].refusal))
        return (f"No airspeed from {points[0].speed_m_s:.1f} to {points[-1].speed_m_s:.1f} m/s can be evaluated. "
                + reason)
    chains = {point.speed_m_s: point.chain for point in flown}
    slowest, fastest = flown[0].speed_m_s, flown[-1].speed_m_s
    endurance_speed, range_speed = result.best_endurance_speed_m_s, result.best_range_speed_m_s
    text = (f"Best endurance {chains[endurance_speed].endurance_min:.1f} min at {endurance_speed:.1f} m/s · best "
            f"range {chains[range_speed].range_km:.1f} km at {range_speed:.1f} m/s. Evaluated from {slowest:.1f} to "
            f"{fastest:.1f} m/s.")
    slower = [point for point in points if point.speed_m_s < slowest]
    faster = [point for point in points if point.speed_m_s > fastest]
    if slower:
        text += f" Slower: {_first_sentence(slower[-1].refusal)}"
    if faster:
        text += f" Faster: {_first_sentence(faster[0].refusal)}"
    if len(flown) < len(points) - len(slower) - len(faster):
        text += " Some speeds in between are refused too; the CSV gives each reason."
    if slower and endurance_speed == slowest:
        text += (" The best endurance is at the slowest evaluated speed, so the true optimum may be slower, where "
                 "the chain is refused.")
    return text


def _runs(points):
    """The evaluated points in unbroken runs of neighbouring speeds; a refused speed breaks a line."""
    run = []
    for point in points:
        if point.chain:
            run.append(point)
        elif run:
            yield run
            run = []
    if run:
        yield run


class EnduranceChart(QWidget):
    """Endurance above range on one airspeed axis. Lines join evaluated speeds only, circles mark the best speeds,
    the dashed line is the chain table's airspeed and shading covers the refused speeds."""

    def __init__(self):
        super().__init__()
        self.result = None
        self.speed_m_s = None
        self.message = NO_RESULT
        self.setMinimumSize(250, 280)
        self.setAccessibleName("Endurance and range against airspeed")

    def sizeHint(self):
        return QSize(560, 340)

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            self._paint(painter)
        finally:
            painter.end()

    def _paint(self, painter):
        metrics = charts.begin(painter, self)
        bounds = QRectF(self.rect())
        points = self.result.points if self.result else ()
        flown = [point for point in points if point.chain]
        if not flown:
            charts.draw_message(painter, bounds, self.message)
            return
        x = charts.Axis(max(points[0].speed_m_s, flown[0].speed_m_s - 2),
                        min(points[-1].speed_m_s, flown[-1].speed_m_s + 2), "True airspeed (m/s)")
        plots = (("Endurance (min)", lambda chain: chain.endurance_min, self.result.best_endurance_speed_m_s),
                 ("Range (km)", lambda chain: chain.range_km, self.result.best_range_speed_m_s))
        split = round(bounds.height() * .53)
        areas = (QRectF(0, 0, bounds.width(), split), QRectF(0, split, bounds.width(), bounds.height() - split))
        axes = [charts.Axis(0, 1.08 * max(value(point.chain) for point in flown), title) for title, value, _ in plots]
        # The airspeed axis is labelled once, under the range; both plots share its left and right edges.
        rects = (charts.plot_rect(areas[0], metrics, axes[0], rows=1, below=0),
                 charts.plot_rect(areas[1], metrics, axes[1]))
        left = max(rect.left() for rect in rects)
        for rect in rects:
            rect.setLeft(left)
        frames = [charts.fit(area, rect, x, axis) for area, rect, axis in zip(areas, rects, axes)]
        charts.draw_axes(painter, frames[0], metrics, x_labels=False)
        charts.draw_axes(painter, frames[1], metrics)
        speeds = [point.speed_m_s for point in points]
        teal, grey = QColor(CHART_TEAL), QColor(CHART_GREY)
        for frame, (_, value, best) in zip(frames, plots):
            r = frame.rect
            for i, point in enumerate(points):
                if point.chain is None:
                    lo = max(frame.x.lo, (speeds[i - 1] + speeds[i]) / 2 if i else speeds[i])
                    hi = min(frame.x.hi, (speeds[i] + speeds[i + 1]) / 2 if i + 1 < len(speeds) else speeds[i])
                    if lo < hi:
                        painter.fillRect(QRectF(QPointF(frame.px(lo), r.top()), QPointF(frame.px(hi), r.bottom())),
                                         SHADE)
            painter.setPen(QPen(teal, 2))
            painter.setBrush(Qt.NoBrush)
            for run in _runs(points):
                path = QPainterPath(frame.point(run[0].speed_m_s, value(run[0].chain)))
                for point in run[1:]:
                    path.lineTo(frame.point(point.speed_m_s, value(point.chain)))
                painter.drawPath(path)
                if len(run) == 1:
                    painter.drawEllipse(path.currentPosition(), 1.5, 1.5)
            if self.speed_m_s is not None and frame.x.lo <= self.speed_m_s <= frame.x.hi:
                painter.setPen(QPen(grey, 1.4, Qt.DashLine))
                position = frame.px(self.speed_m_s)
                painter.drawLine(QPointF(position, r.top()), QPointF(position, r.bottom()))
            best_chain = next(point.chain for point in flown if point.speed_m_s == best)
            painter.setPen(QPen(QColor(CHART.background), 1.5))
            painter.setBrush(teal)
            painter.drawEllipse(frame.point(best, value(best_chain)), 4.5, 4.5)
        row = charts.text_row(areas[0], metrics, 1)
        middle, left = row.center().y(), row.left()
        for kind, text in (("best", "Best endurance and best range"), ("line", "Chain table airspeed"),
                           ("shade", "Refused: outside the data or over a limit")):
            if kind == "best":
                painter.setPen(QPen(QColor(CHART.background), 1.5))
                painter.setBrush(teal)
                painter.drawEllipse(QPointF(left + 12, middle), 4.5, 4.5)
            elif kind == "line":
                painter.setPen(QPen(grey, 1.4, Qt.DashLine))
                painter.drawLine(QPointF(left + 12, row.top()), QPointF(left + 12, row.bottom()))
            else:
                painter.fillRect(QRectF(left, row.top() + 2, 24, row.height() - 4), SHADE)
            painter.setPen(QColor(CHART.ink))
            width = metrics.horizontalAdvance(text) + 4
            painter.drawText(QRectF(left + 30, row.top(), width, row.height()), Qt.AlignLeft | Qt.AlignVCenter, text)
            left += 30 + width + 14


class EnduranceCard(QWidget):
    """The chain for the wing study's wing: its own inputs, the chart, the chain at one airspeed and the CSV."""

    def __init__(self, wing, parent=None):
        super().__init__(parent)
        self.wing = _flight_independent(wing)
        self.section_polar = None  # the wing study's imported polar when its Section data chooses it
        self.result = self.chain = None
        self.propellers = [None]  # one per propeller_choice item; None is the assumed generic propeller
        self.inputs = {}
        defaults = endurance.EnduranceCase()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame, layout = card()
        outer.addWidget(frame)
        top = QHBoxLayout()
        layout.addLayout(top)
        top.addWidget(label("Electric endurance chain", "section"), 1)
        self.export = QPushButton("Export endurance CSV…")
        self.export.clicked.connect(self.export_csv)
        top.addWidget(self.export)
        intro = label("Level flight of the wing above, from its altitude, chord, area, mass and span efficiency, "
                      "through the propeller, motor and controller to a pack of NASA RW3 18650 cells. Each step is "
                      "labelled measured, model or assumed. Speeds outside the data or over a limit are refused, "
                      "not extrapolated. The endurance guide gives every equation, assumption and limit.", "muted")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        grid = QGridLayout()
        layout.addLayout(grid)
        self.propeller_choice = QComboBox()
        self.propeller_choice.addItem(endurance.GENERIC_PROPELLER.name)
        self.propeller_choice.setItemData(0, endurance.GENERIC_PROPELLER.label, Qt.ToolTipRole)
        self.propeller_choice.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.propeller_choice.setMinimumContentsLength(14)  # a long file name must not widen the page
        self.propeller_choice.setAccessibleName("Propeller")
        self.load_propeller = QPushButton("Load UIUC propeller file…")
        self.load_propeller.clicked.connect(self.open_propeller)
        grid.addWidget(caption("Propeller", self.propeller_choice), 0, 0, 1, 4)
        choice = QHBoxLayout()
        choice.addWidget(self.propeller_choice, 1)
        choice.addWidget(self.load_propeller)
        grid.addLayout(choice, 1, 0, 1, 4)
        self.propeller_note = label("", "muted")
        self.propeller_note.setWordWrap(True)
        grid.addWidget(self.propeller_note, 2, 0, 1, 4)
        for i, (name, text, lo, hi, decimals, step, suffix, tip) in enumerate(FIELDS):
            spin = QSpinBox() if decimals is None else QDoubleSpinBox()
            if decimals is not None:
                spin.setDecimals(decimals)
            spin.setRange(lo, hi)
            spin.setSingleStep(step)
            spin.setSuffix(suffix)
            spin.setValue(getattr(defaults, name))
            spin.setKeyboardTracking(False)
            spin.setAccessibleName(text)
            spin.setToolTip(tip)
            self.inputs[name] = spin
            row, column = 3 + i // 4 * 2, i % 4
            grid.addWidget(caption(text, spin), row, column)
            grid.addWidget(spin, row + 1, column)
        self.chart = EnduranceChart()
        layout.addWidget(self.chart)
        self.summary = label("", "muted")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        speed_row = QHBoxLayout()
        layout.addLayout(speed_row)
        self.chain_speed = QDoubleSpinBox()
        self.chain_speed.setDecimals(1)
        self.chain_speed.setRange(1, 60)
        self.chain_speed.setSingleStep(.5)
        self.chain_speed.setSuffix(" m/s")
        self.chain_speed.setValue(aero.WingCase().speed_m_s)
        self.chain_speed.setKeyboardTracking(False)
        self.chain_speed.setAccessibleName("Chain table airspeed")
        speed_row.addWidget(caption("Chain at true airspeed", self.chain_speed))
        speed_row.addWidget(self.chain_speed)
        self.best = QPushButton("Best endurance speed")
        self.best.clicked.connect(self.show_best)
        speed_row.addWidget(self.best)
        speed_row.addStretch(1)
        self.status = label()
        self.status.setTextFormat(Qt.PlainText)  # it can quote a line of a damaged propeller file
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.setAccessibleName("Endurance chain at the chosen airspeed")
        header = self.table.horizontalHeader()
        for column in range(len(COLUMNS)):
            header.setSectionResizeMode(column, QHeaderView.Stretch if column == len(COLUMNS) - 1
                                        else QHeaderView.ResizeToContents)
        # Tall enough for every step, so the table does not scroll inside the scrolling page.
        self.table.setMinimumHeight(self.table.verticalHeader().defaultSectionSize() * len(endurance.UNITS)
                                    + header.sizeHint().height() + 2 * self.table.frameWidth() + 2)
        layout.addWidget(self.table)
        for spin in self.inputs.values():
            spin.valueChanged.connect(self.update_sweep)
        self.propeller_choice.currentIndexChanged.connect(self.update_sweep)
        self.chain_speed.valueChanged.connect(self.update_chain)
        self.update_sweep()
        self.show_best()

    def case(self):
        return endurance.EnduranceCase(wing=self.wing, section_polar=self.section_polar,
                                       propeller=self.propellers[self.propeller_choice.currentIndex()],
                                       **{name: spin.value() for name, spin in self.inputs.items()})

    def set_wing(self, wing, section_polar=None):
        """Follow the wing study's inputs and section data. Its own airspeed, angle and mode leave the card
        unchanged."""
        wing = _flight_independent(wing)
        if wing != self.wing or section_polar is not self.section_polar:
            self.wing, self.section_polar = wing, section_polar
            self.update_sweep()

    def show_best(self):
        if self.result and self.result.best_endurance_speed_m_s is not None:
            self.chain_speed.setValue(self.result.best_endurance_speed_m_s)

    def update_sweep(self, *_):
        try:
            self.result = endurance.sweep(self.case())
        except (OSError, ValueError) as exc:  # the wing or battery data could not be read, or inputs it refuses
            self.result = None
            self.chart.message = f"{NO_RESULT} {exc}"
        else:
            self.chart.message = NO_FLIGHT
        self.chart.result = self.result
        self.export.setEnabled(self.result is not None)
        self.best.setEnabled(bool(self.result and self.result.best_endurance_speed_m_s is not None))
        self.summary.setText(summary(self.result) if self.result else "")
        propeller = self.propellers[self.propeller_choice.currentIndex()] or endurance.GENERIC_PROPELLER
        self.propeller_note.setText(propeller.label + (
            ". No propeller data are bundled: load a table in the UIUC format to make this step measured."
            if propeller.basis == "assumed" else ". Studio labels any loaded table measured, so load measured data."))
        self.update_chain()

    def update_chain(self, *_):
        speed = self.chain_speed.value()
        self.chain = None
        self.chart.speed_m_s = speed
        self.chart.update()
        self.table.setRowCount(0)
        if self.result is None:
            self.status.setText(self.chart.message)
            return
        try:
            self.chain = endurance.chain(self.case(), speed)
        except (OSError, ValueError) as exc:  # endurance.Refused among them
            self.status.setText(str(exc))
            return
        chain = self.chain
        self.status.setText(" ".join((
            f"At {speed:.1f} m/s the pack lasts {chain.endurance_min:.1f} min and covers {chain.range_km:.1f} km, "
            f"and the bay peaks at {chain.peak_bay_temperature_c:.1f} °C.", *chain.warnings)))
        self.table.setRowCount(len(chain.steps))
        for row, step in enumerate(chain.steps):
            for column, text in enumerate((step.name, _number(step.value), step.unit, step.basis, step.source)):
                item = QTableWidgetItem(text)
                if column == 1:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                elif column == len(COLUMNS) - 1:
                    item.setToolTip(text)
                self.table.setItem(row, column, item)

    def open_propeller(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Load UIUC propeller file", "", PROPELLER_FILES)
        if not filename:
            return
        path = Path(filename)
        try:
            with path.open("rb") as handle:
                raw = handle.read(endurance.MAX_PROPELLER_BYTES + 1)  # the reader refuses anything longer
            table = endurance.read_uiuc_propeller(raw, path.name)
        except OSError as exc:
            self.status.setText(f"{path.name} could not be read: {exc.strerror or exc}. The propeller is unchanged.")
            return
        except ValueError as exc:
            self.status.setText(f"{exc} The propeller is unchanged.")
            return
        index = next((i for i, known in enumerate(self.propellers) if known and known.sha256 == table.sha256), None)
        if index is None:
            self.propellers.append(table)
            self.propeller_choice.addItem(table.name)
            index = len(self.propellers) - 1
            self.propeller_choice.setItemData(index, table.label, Qt.ToolTipRole)
        self.propeller_choice.setCurrentIndex(index)

    def export_csv(self):
        if self.result is None:
            return
        filename, _ = QFileDialog.getSaveFileName(self, "Export endurance CSV", "endurance-sweep.csv", "CSV (*.csv)")
        if not filename:
            return
        payload = endurance.sweep_csv(self.case(), self.result).encode("utf-8")
        output = QSaveFile(filename)
        if not output.open(QIODevice.WriteOnly) or output.write(payload) != len(payload) or not output.commit():
            self.status.setText(f"Export failed. {output.errorString()}")
