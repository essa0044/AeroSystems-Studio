"""Flight power check card under the endurance chain in the Aerodynamics workspace (roadmap item 6.1).

The card reads a flight log, compares the battery power it measured with the power that the endurance chain above
predicts through flight_power.check(), and exports the comparison as CSV. It compares again whenever an input of the
chain or a setting changes, without reading the file again. docs/flight-power.md gives the method and its limits.
"""

from html import escape
from pathlib import Path

from PySide6.QtCore import QIODevice, QPointF, QRectF, QSaveFile, QSignalBlocker, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDoubleSpinBox, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView, QPushButton,
    QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import charts, flight_power, measured_import
from .theme import CHART, CHART_AMBER, CHART_TEAL, caption, card, label, signed

LOG_FILES = "Flight logs (*.csv *.ulg *.bin);;All files (*)"
# name, caption, lowest, highest, decimals (None: a whole number), step, suffix, tooltip; defaults are Settings's.
SETTINGS = (
    ("window_s", "Window", 5, 120, None, 5, " s",
     "Length of each steady stretch. Every window lasts this long and none overlap."),
    ("airspeed_band_m_s", "Airspeed band", .5, 5, 1, .1, " m/s",
     "The airspeed's highest minus lowest value in a window is at most this, and windows are grouped into one "
     "airspeed within it."),
    ("climb_limit_m_s", "Climb limit", .05, 2, 2, .05, " m/s",
     "The altitude's slope over a window is at most this, up or down. The prediction counts what climb is left."),
    ("roll_limit_deg", "Bank limit", 1, 45, 0, 1, "°",
     "The roll angle stays within this, either way, throughout a window. Not used when the log has no roll signal."),
    ("lowest_airspeed_m_s", "Lowest airspeed", 1, 60, 1, .5, " m/s",
     "A window's mean airspeed is at least this, which leaves out the aircraft standing or taxiing."),
    ("avionics_power_w", "Avionics power", 0, 500, 1, .5, " W",
     "Power the battery gives to the autopilot, radio and payload, measured with the motor stopped. The chain does not "
     "model it."),
)
COLUMNS = ("Airspeed\n(m/s)", "Windows", "Climb\n(m/s)", "Measured\n(W)", "Predicted\n(W)", "Difference\n(W)",
           "Difference\n(%)", "Withheld\nerror (W)")  # on two lines, so that the table fits the narrowest page
NO_COMPARISON = "There is no comparison. The text above the chart gives the reason."
NO_PREDICTION = "The chain has no prediction at these airspeeds. The text above the chart gives the reasons."
USE_TIP = "Set Parasite drag area, in the endurance chain above, to the fitted value."


def _signed(value, digits=2):
    return signed(value, digits).replace("-", "−")


def _count(number, noun):
    return f"{number:,} {noun}{'s' * (number != 1)}"


def provenance(log):
    """The log, the start of its SHA-256 and the signals used, by kind."""
    kinds = {}
    for _, name, kind in log.signals:
        kinds.setdefault(kind, []).append(name)
    signals = " ".join(f"{kind.capitalize()} signals: {', '.join(names)}." for kind, names in kinds.items())
    return f"{log.source_name}, SHA-256 {log.source_sha256[:12]}…. {signals}"


def summary(result):
    """The errors, the fitted drag area and the withheld errors of a comparison, one line each."""
    entered = result.case.parasite_drag_area_m2
    if not result.count:
        return "The chain has no prediction at any airspeed flown, so there are no errors and no fit."
    predicted = [point.measured_power_w for point in result.points if point.predicted_power_w is not None]
    percent = 100 / (sum(predicted) / len(predicted))
    lines = [f"Predicted minus measured at the entered drag area: bias {_signed(result.bias_w)} W "
             f"({_signed(result.bias_w * percent, 1)} % of the mean measured power) and RMSE {result.rmse_w:.2f} W "
             f"({result.rmse_w * percent:.1f} %), n = {result.count} airspeed{'s' * (result.count != 1)}."]
    if result.fitted_drag_area_m2 is None:
        return "\n".join((*lines, f"There is no fitted drag area. {result.fit_refusal}"))
    lines.append(f"Fitted drag area {result.fitted_drag_area_m2:.4f} m², against {entered:.4f} m² entered. It leaves "
                 f"an RMSE of {result.fitted_rmse_w:.2f} W, n = {result.fitted_count}.")
    if result.withheld_count:
        lines.append(f"Each airspeed predicted from a fit without it: RMSE {result.withheld_rmse_w:.2f} W, "
                     f"n = {result.withheld_count}.")
    else:
        reason = next(point.withheld_refusal for point in result.points if point.predicted_power_w is not None)
        lines.append(f"No airspeed could be predicted from a fit without it. {reason}")
    lines.append("The fitted area also takes up errors in the mass, propeller, motor and controller, so it is the drag "
                 "area that makes this chain match this flight, not a measurement of drag.")
    return "\n".join(lines)


class PowerChart(QWidget):
    """Battery power against true airspeed: the chain in level flight at the entered and the fitted drag area, and the
    measured power less the climb allowance. A line breaks where the chain refuses."""

    def __init__(self):
        super().__init__()
        self.result = None
        self.entered = self.fitted = ()  # flight_power.power_curve() at each drag area
        self.message = NO_COMPARISON
        self.setMinimumSize(250, 280)
        self.setAccessibleName("Battery power against true airspeed, measured in flight and predicted by the chain")

    def sizeHint(self):
        return QSize(560, 340)

    def set_result(self, result):
        """Show a comparison, or the message when it is None. The curves are worked out here, once."""
        self.result, self.entered, self.fitted = result, (), ()
        if result is not None:
            self.entered = flight_power.power_curve(result, result.case.parasite_drag_area_m2)
            if result.fitted_drag_area_m2 is not None:
                self.fitted = flight_power.power_curve(result, result.fitted_drag_area_m2)
        self.message = NO_COMPARISON if result is None else NO_PREDICTION
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            self._paint(painter)
        finally:
            painter.end()

    def _bars(self):
        return any(point.scatter_w is not None for point in self.result.points)

    def _legend(self, metrics, width):
        """The legend's entries in rows no wider than `width`: [[(kind, text, left), …], …]."""
        entries = [("line", f"Chain, entered drag area {self.result.case.parasite_drag_area_m2:.4f} m²")]
        if self.fitted:
            entries.append(("dash", f"Chain, fitted drag area {self.result.fitted_drag_area_m2:.4f} m²"))
        entries.append(("point", "Measured, less the climb allowance" + ", ± 1 standard deviation" * self._bars()))
        rows, left = [[]], 0
        for kind, text in entries:
            needed = 30 + metrics.horizontalAdvance(text) + 4
            if rows[-1] and left + needed > width:
                rows.append([])
                left = 0
            rows[-1].append((kind, text, left))
            left += needed + 14
        return rows

    def _paint(self, painter):
        metrics = charts.begin(painter, self)
        bounds = QRectF(self.rect())
        marks = [point for point in self.result.points if point.level_power_w is not None] if self.result else []
        powers = [power for _, power in (*self.entered, *self.fitted) if power is not None]
        if not marks and not powers:
            charts.draw_message(painter, bounds, self.message)
            return
        top = max([*powers, *(point.level_power_w + (point.scatter_w or 0) for point in marks)])
        legend = self._legend(metrics, charts.text_row(bounds, metrics, 1).width())
        frame = charts.layout(bounds, metrics,
                              charts.Axis(self.entered[0][0], self.entered[-1][0], "True airspeed (m/s)"),
                              charts.Axis(0, 1.08 * top, "Battery power (W)"), rows=len(legend))
        charts.draw_axes(painter, frame, metrics)
        teal, amber = QColor(CHART_TEAL), QColor(CHART_AMBER)
        solid, dashed, bar = QPen(teal, 2), QPen(teal, 2, Qt.DashLine), QPen(amber, 1.5)

        def mark(at, half):
            """A measured point, with a bar of `half` pixels either way unless it is None."""
            painter.setPen(QPen(QColor(CHART.background), 1))
            painter.setBrush(amber)
            painter.drawEllipse(at, 4, 4)
            if half is not None:
                painter.setPen(bar)
                painter.drawLine(QPointF(at.x(), at.y() - half), QPointF(at.x(), at.y() + half))
                for y in (at.y() - half, at.y() + half):
                    painter.drawLine(QPointF(at.x() - 7, y), QPointF(at.x() + 7, y))

        for curve, pen in ((self.entered, solid), (self.fitted, dashed)):
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            path, joined = QPainterPath(), False
            for speed, power in curve:
                if power is not None:
                    (path.lineTo if joined else path.moveTo)(frame.point(speed, power))
                joined = power is not None
            painter.drawPath(path)
        for point in marks:
            at = frame.point(point.airspeed_m_s, point.level_power_w)
            mark(at, None if point.scatter_w is None else frame.py(0) - frame.py(point.scatter_w))
        for index, entries in enumerate(legend, 1):
            row = charts.text_row(bounds, metrics, index)
            middle = row.center().y()
            for kind, text, offset in entries:
                left = row.left() + offset
                if kind == "point":
                    mark(QPointF(left + 12, middle), 6 if self._bars() else None)
                else:
                    painter.setPen(solid if kind == "line" else dashed)
                    painter.drawLine(QPointF(left, middle), QPointF(left + 24, middle))
                painter.setPen(QColor(CHART.ink))
                painter.drawText(QRectF(left + 30, row.top(), metrics.horizontalAdvance(text) + 4, row.height()),
                                 Qt.AlignLeft | Qt.AlignVCenter, text)


class FlightPowerCard(QWidget):
    """A flight log against the chain of the endurance card, whose aircraft it reads and whose drag area it can set."""

    def __init__(self, endurance_card, parent=None):
        super().__init__(parent)
        self.endurance = endurance_card
        self.dataset = self.log = None  # the imported file, and its signals at the chosen airspeed
        self.result = None
        self.description = ""  # the status without a problem reported since
        self.compared = None  # what the last comparison used: (log, case, settings)
        self.settings = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame, layout = card()
        outer.addWidget(frame)
        top = QHBoxLayout()
        layout.addLayout(top)
        top.addWidget(label("Flight power check", "section"), 1)
        self.export = QPushButton("Export comparison CSV…")
        self.export.setEnabled(False)
        self.export.clicked.connect(self.export_csv)
        top.addWidget(self.export)
        intro = label("Compares the endurance chain above with a flight. The check finds the steady, level stretches of "
                      "a flight log, averages the battery's measured voltage times current at each airspeed and sets it "
                      "beside the power the chain predicts. The aircraft is the one entered above: its mass, wing, "
                      "propeller and motor. The flight power guide gives the method and its limits.", "muted")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        open_row = QHBoxLayout()
        layout.addLayout(open_row)
        self.open_button = QPushButton("Compare with flight log…")
        self.open_button.setToolTip("Read a CSV, PX4 ULog (.ulg) or ArduPilot DataFlash (.bin) log with an airspeed, an "
                                    "altitude and the battery's voltage and current.")
        self.open_button.clicked.connect(self.open_log)
        open_row.addWidget(self.open_button)
        self.airspeed = QComboBox()
        self.airspeed.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.airspeed.setMinimumContentsLength(14)  # a long signal name must not widen the page
        self.airspeed.setAccessibleName("Airspeed signal")
        self.airspeed.setToolTip("The log's airspeed that the check uses. An indicated airspeed is converted to true "
                                 "airspeed with the standard atmosphere.")
        self.airspeed_caption = caption("Airspeed signal", self.airspeed)
        open_row.addWidget(self.airspeed_caption)
        open_row.addWidget(self.airspeed, 4)
        open_row.addStretch(1)
        self.settings_box = QWidget()
        grid = QGridLayout(self.settings_box)
        grid.setContentsMargins(0, 0, 0, 0)
        defaults = flight_power.Settings()
        for i, (name, text, lo, hi, decimals, step, suffix, tip) in enumerate(SETTINGS):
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
            self.settings[name] = spin
            row, column = i // 3 * 2, i % 3
            grid.addWidget(caption(text, spin), row, column)
            grid.addWidget(spin, row + 1, column)
            spin.valueChanged.connect(self.update_check)
        layout.addWidget(self.settings_box)
        self.status = label()
        self.status.setTextFormat(Qt.PlainText)  # it names the file and can quote a line of it
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.chart = PowerChart()
        layout.addWidget(self.chart)
        self.summary = label("", "muted")
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        use_row = QHBoxLayout()
        layout.addLayout(use_row)
        self.use_fit = QPushButton("Use fitted drag area")
        self.use_fit.setToolTip(USE_TIP)
        self.use_fit.clicked.connect(self.use_fitted_area)
        use_row.addWidget(self.use_fit)
        use_row.addStretch(1)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.setAccessibleName("Measured and predicted battery power at each airspeed")
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Stretch)
        for column in range(3):  # the short values leave their room to the powers
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self.table.horizontalHeaderItem(len(COLUMNS) - 1).setToolTip(
            "Predicted minus measured, from a drag area fitted to the other airspeeds only.")
        layout.addWidget(self.table)
        for widget in (self.status, self.settings_box, self.airspeed, self.airspeed_caption, self.chart, self.summary,
                       self.use_fit, self.table):
            widget.hide()
        self.airspeed.currentIndexChanged.connect(self.select_airspeed)
        self.endurance.changed.connect(self.update_check)

    def check_settings(self):
        return flight_power.Settings(**{name: spin.value() for name, spin in self.settings.items()})

    def open_log(self):
        """Read a log and compare it. A file without the signals the check needs leaves the last comparison as it
        was."""
        filename, _ = QFileDialog.getOpenFileName(self, "Compare with flight log", "", LOG_FILES)
        if not filename:
            return
        name = Path(filename).name
        kept = (f"The comparison with {self.dataset.source_name} is unchanged." if self.dataset
                else "There is no comparison.")
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            try:
                dataset = measured_import.import_file(filename)
                log = flight_power.read_log(dataset)
            except OSError as exc:
                self._report(f"{name} could not be read: {exc.strerror or exc}. {kept}")
                return
            except ValueError as exc:
                self._report(f"{name} could not be compared. {exc} {kept}")
                return
            self.dataset, self.log = dataset, log
            with QSignalBlocker(self.airspeed):
                self.airspeed.clear()
                for choice in flight_power.airspeed_choices(dataset):
                    kind = "autopilot estimate" if choice.kind == "estimated" else choice.kind
                    self.airspeed.addItem(f"{choice.name} ({kind}, {'true' if choice.true else 'indicated'})",
                                          choice.name)
            for widget in (self.airspeed, self.airspeed_caption, self.settings_box, self.chart):
                widget.show()
            self.update_check()
        finally:
            QGuiApplication.restoreOverrideCursor()

    def select_airspeed(self, *_):
        try:
            self.log = flight_power.read_log(self.dataset, self.airspeed.currentData())
        except ValueError as exc:
            self.log = None
            self._show(None, str(exc))
            return
        self.update_check()

    def update_check(self, *_):
        """Compare the loaded log with the chain as it is entered now, unless that is the comparison shown."""
        if self.log is None:
            return
        inputs = self.log, self.endurance.case(), self.check_settings()
        if inputs == self.compared:
            return
        try:
            result = flight_power.check(*inputs)
        except (OSError, ValueError) as exc:  # no steady window, inputs the chain refuses or unreadable wing data
            self._show(None, "\n".join((str(exc), provenance(self.log), *self.log.warnings)))
        else:
            windows = sum(len(point.windows) for point in result.points)
            found = (f"{_count(windows, 'steady window')} of {result.settings.window_s} s in the "
                     f"{self.log.duration_s:,} s searched, at {_count(len(result.points), 'airspeed')}.")
            refused = [point.refusal for point in result.points if point.refusal]
            self._show(result, "\n".join((f"{provenance(self.log)} {found}", *result.warnings, *refused)))
        self.compared = inputs

    def _report(self, problem):
        """A problem that leaves the comparison as it is: the status says it first and keeps what it said."""
        self.status.setText("\n".join(filter(None, (problem, self.description))))
        self.status.show()

    def _show(self, result, description):
        self.result, self.description = result, description
        self.status.setText(description)
        self.status.show()
        self.chart.set_result(result)
        self.export.setEnabled(result is not None)
        self.summary.setText(summary(result) if result else "")
        self.use_fit.setEnabled(self._fitted_input() is not None)
        self._fill_table(result.points if result else ())
        for widget in (self.summary, self.use_fit, self.table):
            widget.setVisible(result is not None)

    def _fitted_input(self):
        """The fitted drag area as the chain's input shows it, or None when it is outside its range or no change."""
        spin = self.endurance.inputs["parasite_drag_area_m2"]
        area = self.result.fitted_drag_area_m2 if self.result else None
        if area is None or not spin.minimum() <= area <= spin.maximum():
            return None
        area = round(area, spin.decimals())
        return None if area == round(spin.value(), spin.decimals()) else area

    def use_fitted_area(self):
        area = self._fitted_input()
        if area is not None:
            self.endurance.inputs["parasite_drag_area_m2"].setValue(area)  # the chain's changed signal compares again

    def _fill_table(self, points):
        table = self.table
        table.setRowCount(len(points))
        for row, point in enumerate(points):
            refused = point.predicted_power_w is None
            scatter = "" if point.scatter_w is None else f" ± {point.scatter_w:.2f}"
            texts = (f"{point.airspeed_m_s:.2f}", str(len(point.windows)), _signed(point.climb_m_s),
                     f"{point.measured_power_w:.2f}{scatter}",
                     "refused" if refused else f"{point.predicted_power_w:.2f}",
                     "—" if refused else _signed(point.error_w), "—" if refused else _signed(point.error_pct, 1),
                     "—" if point.withheld_error_w is None else _signed(point.withheld_error_w))
            for column, text in enumerate(texts):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                reason = {4: point.refusal, 7: point.withheld_refusal}.get(column)
                if reason:
                    item.setToolTip(f"<p>{escape(reason)}</p>")  # wrapped, and shown as written
                table.setItem(row, column, item)
        # As tall as its rows, so the table does not scroll inside the scrolling page.
        table.setFixedHeight(table.horizontalHeader().sizeHint().height() + 2 * table.frameWidth() + 2
                             + sum(table.rowHeight(row) for row in range(len(points))))

    def export_csv(self):
        if self.result is None:
            return
        filename, _ = QFileDialog.getSaveFileName(self, "Export comparison CSV", "flight-power-comparison.csv",
                                                  "CSV (*.csv)")
        if not filename:
            return
        payload = flight_power.check_csv(self.result).encode("utf-8")
        output = QSaveFile(filename)
        if not output.open(QIODevice.WriteOnly) or output.write(payload) != len(payload) or not output.commit():
            self._report(f"Export failed. {output.errorString()}")
