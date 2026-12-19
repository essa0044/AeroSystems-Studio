"""Flight power check card under the endurance chain in the Aerodynamics workspace (roadmap items 6.1 and 6.5).

The card reads a flight log or a table of steady points, compares the battery power it measured with the power that the
endurance chain above predicts through flight_power.check(), and exports the comparison as CSV. It compares again
whenever an input of the chain or a setting changes, without reading the file again. A log also measures the battery
through flight_battery.py: the chain can fly on it, and another flight tests how long it lasts. The card shows the
measured flights of measured_flights.py too, each with its own published aircraft in place of the one entered above.
docs/flight-power.md gives the method and its limits.
"""

import re
from html import escape
from pathlib import Path

from PySide6.QtCore import QIODevice, QPointF, QRectF, QSaveFile, QSignalBlocker, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import charts, flight_battery, flight_power, measured_flights, measured_import
from .number_box import NumberBox
from .theme import CHART, CHART_AMBER, CHART_TEAL, caption, card, label, signed

LOG_FILES = "Flight logs (*.csv *.ulg *.bin);;All files (*)"
# name, caption, lowest, highest, decimals (None: a whole number), step, suffix, tooltip; defaults are Settings's.
SETTINGS = (
    (
        "window_s",
        "Window",
        5,
        120,
        None,
        5,
        " s",
        "Length of each steady stretch. Every window lasts this long and none overlap.",
    ),
    (
        "airspeed_band_m_s",
        "Airspeed band",
        0.5,
        5,
        1,
        0.1,
        " m/s",
        "The airspeed's highest minus lowest value in a window is at most this, and windows are grouped into one "
        "airspeed within it.",
    ),
    (
        "climb_limit_m_s",
        "Climb limit",
        0.05,
        2,
        2,
        0.05,
        " m/s",
        "The altitude's slope over a window is at most this, up or down. The prediction counts what climb is left.",
    ),
    (
        "roll_limit_deg",
        "Bank limit",
        1,
        45,
        0,
        1,
        "°",
        "The roll angle stays within this, either way, throughout a window. Not used when the log has no roll signal.",
    ),
    (
        "lowest_airspeed_m_s",
        "Lowest airspeed",
        1,
        60,
        1,
        0.5,
        " m/s",
        "A window's mean airspeed is at least this, which leaves out the aircraft standing or taxiing.",
    ),
    (
        "avionics_power_w",
        "Avionics power",
        0,
        500,
        2,
        0.5,
        " W",
        "Power the battery gives to the autopilot, radio and payload, measured with the motor stopped. The chain does not "
        "model it.",
    ),
)
COLUMNS = (
    "Airspeed\n(m/s)",
    "Windows",
    "Climb\n(m/s)",
    "Measured\n(W)",
    "Predicted\n(W)",
    "Difference\n(W)",
    "Difference\n(%)",
    "Withheld\nerror (W)",
    "At motor\nspeed (W)",
)  # on two lines to fit the narrowest page
OWN_FLIGHT = "Your own flight"
FLIGHT_TIP = (
    "<p>Compare your own flight with the aircraft entered above, or look at how well the chain predicts a "
    "measured flight of a documented aircraft. A measured flight brings its own aircraft and leaves your "
    "inputs above as they are.</p>"
)
OWN_AIRCRAFT = "The prediction uses the aircraft listed below, not the one entered above."
WITHHELD_TIP = "Predicted minus measured, from a drag area fitted to the other airspeeds only."
SPEED_TIP = (
    "The battery power that the chain's propeller, motor and controller need at the measured motor speed. No "
    "drag takes part, so a difference from the measured power here is not an error of the drag."
)
MOST_REFUSALS = 2  # in the status, each in its own words
NO_COMPARISON = "There is no comparison. The text above the chart gives the reason."
NO_PREDICTION = (
    "The chain has no prediction at these airspeeds. The text above the chart gives the reasons."
)
MEASURED_TIP = (
    "The mean over the windows ± 1 standard deviation of measured minus predicted power, each window "
    "against its own prediction. The deviation therefore changes a little with the inputs above."
)
CHART_TIP = (
    "The chain's lines are level flight at the log's mean altitude and battery voltage, with the avionics "
    "power added."
)
USE_TIP = "Set Parasite drag area, in the endurance chain above, to the fitted value."
BATTERY_TIP = (
    "<p>Add the battery that this log measured to the Cell profile list of the endurance chain above, and "
    "fly the chain on it. Set Cells in series and Cells in parallel to the pack that flew first.</p>"
)


def _signed(value, digits=2):
    return signed(value, digits).replace("-", "−")


def _count(number, noun):
    return f"{number:,} {noun}{'s' * (number != 1)}"


def _breakable(text):
    """The text with a zero-width space every 40 characters of a longer word, such as a file name, so that a label
    can wrap it instead of widening the page."""
    return re.sub(r"\S{40}(?=\S)", "\\g<0>\u200b", text)


def _origin(log):
    """What the log's power is, in a word: simulated when a simulator wrote the log, otherwise measured."""
    return "simulated" if log.simulator else "measured"


def provenance(log):
    """The log, the start of its SHA-256 and the signals used, by kind. All of a simulator's signals are simulated."""
    kinds = {}
    for _, name, kind in log.signals:
        kinds.setdefault("simulated" if log.simulator else kind, []).append(name)
    signals = " ".join(
        f"{kind.capitalize()} signals: {', '.join(names)}." for kind, names in kinds.items()
    )
    return f"{log.source_name}, SHA-256 {log.source_sha256[:12]}…. {signals}"


def speed_summary(result):
    """What the logged motor speed says, in a list of one line, or no line without one."""
    origin = _origin(result.log)
    points = [point for point in result.points if point.speed_power_w is not None]
    if not points:
        refusal = next((point.speed_refusal for point in result.points if point.speed_refusal), "")
        return [f"The {origin} motor speed gives no power. {refusal}"] if refusal else []
    percent = (
        100 * result.speed_bias_w / (sum(point.measured_power_w for point in points) / len(points))
    )
    line = (
        f"From the {origin} motor speed, without the drag model: bias {_signed(result.speed_bias_w)} W "
        f"({_signed(percent, 1)} %) and RMSE {result.speed_rmse_w:.2f} W, n = {len(points)} "
        f"airspeed{'s' * (len(points) != 1)}."
    )
    both = [point for point in points if point.needed_thrust_n is not None]
    if both:
        given, needed = (
            sum(getattr(point, name) for point in both) / len(both)
            for name in ("speed_thrust_n", "needed_thrust_n")
        )
        line += (
            f" At that speed the propeller data give {given:.2f} N of thrust on average, and the drag model asks "
            f"for {needed:.2f} N."
        )
    return [line]


def inputs_html(flight):
    """The inputs of a measured flight's prediction with their basis and source, and what it cannot show."""
    rows = "".join(
        f"<tr><td>{escape(item.name)}</td><td>{escape(item.value)}</td><td>{item.basis}</td>"
        f"<td>{escape(item.source)}</td></tr>"
        for item in flight.inputs
    )
    limits = "".join(f"<li>{escape(text)}</li>" for text in flight.limits)
    return (
        f"<table cellpadding='3'><tr><th align='left'>Input</th><th align='left'>Value</th>"
        f"<th align='left'>Basis</th><th align='left'>Source</th></tr>{rows}</table>"
        f"<p>Limits of this comparison:</p><ul>{limits}</ul><p>Data: {escape(flight.credit)}</p>"
    )


def duration_text(check, flight="this flight"):
    """How long a flight took between two states of charge, and how long the battery of another flight gives there."""
    start, end = check.states_v
    text = (
        f"Between {start:.2f} and {end:.2f} V per cell at {check.battery.current_a:.2f} A, states of charge that both "
        f"had, {flight} took {flight_battery.spoken_time(check.measured_s)}. The battery measured in "
        f"{check.battery.source_name} gives {flight_battery.spoken_time(check.predicted_s)} "
        f"({_signed(check.error_pct, 1)} %) at the flight's own power, {check.power_w:.1f} W on average"
    )
    if check.chain_s is not None:
        return (
            f"{text}, and {flight_battery.spoken_time(check.chain_s)} ({_signed(check.chain_error_pct, 1)} %) at the "
            f"power that the chain predicts, {check.chain_power_w:.1f} W on average."
        )
    return f"{text}." + (
        f" It has no time at the power that the chain predicts, {check.chain_power_w:.1f} W on average. "
        f"{check.chain_refusal}"
        if check.chain_refusal
        else ""
    )


def refusals(result):
    """Why the chain has no prediction at some airspeeds: each reason, or only the slowest's when there are many."""
    reasons = [point.refusal for point in result.points if point.refusal]
    if len(reasons) <= MOST_REFUSALS:
        return reasons
    return [
        f"The chain has no prediction at {len(reasons)} airspeeds. The table's tooltips give every reason, and this "
        f"is the slowest's: {reasons[0]}"
    ]


def summary(result, published=False):
    """The errors, the fitted drag area and the withheld errors of a comparison, one line each. published says that
    the aircraft is a measured flight's own, not the one entered in the chain above."""
    entered = result.case.parasite_drag_area_m2
    which, origin = "published" if published else "entered", _origin(result.log)
    against = (
        f", in addition to the {which} drag coefficients"
        if result.case.aircraft_polar and not entered
        else f", against {entered:.4f} m² {which}"
    )
    if not result.count:
        return "\n".join(
            (
                "The chain has no prediction at any airspeed flown, so there are no errors and no fit.",
                *speed_summary(result),
            )
        )
    predicted = [
        point.measured_power_w for point in result.points if point.predicted_power_w is not None
    ]
    percent = 100 / (sum(predicted) / len(predicted))
    lines = [
        f"Predicted minus {origin} at the {which} drag area: bias {_signed(result.bias_w)} W "
        f"({_signed(result.bias_w * percent, 1)} % of the mean {origin} power) and RMSE {result.rmse_w:.2f} W "
        f"({result.rmse_w * percent:.1f} %), n = {result.count} airspeed{'s' * (result.count != 1)}.",
        *speed_summary(result),
    ]
    if result.fitted_drag_area_m2 is None:
        return "\n".join((*lines, f"There is no fitted drag area. {result.fit_refusal}"))
    lines.append(
        f"Fitted drag area {result.fitted_drag_area_m2:.4f} m²{against}. It leaves an RMSE of "
        f"{result.fitted_rmse_w:.2f} W, n = {result.fitted_count}."
    )
    if result.withheld_count:
        lines.append(
            f"Each airspeed predicted from a fit without it: RMSE {result.withheld_rmse_w:.2f} W "
            f"({result.withheld_rmse_w * percent:.1f} %), n = {result.withheld_count}."
        )
    else:
        reason = next(
            point.withheld_refusal for point in result.points if point.predicted_power_w is not None
        )
        lines.append(f"No airspeed could be predicted from a fit without it. {reason}")
    lines.append(
        "The fitted area also takes up errors in the mass, propeller, motor and controller, so it is the drag "
        "area that makes this chain match this flight, not a measurement of drag."
    )
    return "\n".join(lines)


class PowerChart(QWidget):
    """Battery power against true airspeed: the chain in level flight at the entered and the fitted drag area, and the
    measured power less the climb allowance. Where the chain refuses, a line breaks and a point is hollow, at the power
    as it was measured."""

    def __init__(self):
        super().__init__()
        self.result = None
        self.published = False  # the aircraft is a measured flight's own, not the one entered
        self.entered = self.fitted = ()  # flight_power.power_curve() at each drag area
        self.message = NO_COMPARISON
        self.agree = (
            False  # both drag areas read the same to four decimals, so one line stands for both
        )
        self.setMinimumSize(250, 280)
        self.setToolTip(CHART_TIP)
        self.setAccessibleName(
            "Battery power against true airspeed, in the flight and as the chain predicts it"
        )

    def sizeHint(self):
        return QSize(560, 340)

    def set_result(self, result, published=False):
        """Show a comparison, or the message when it is None. The curves are worked out here, once."""
        self.result, self.entered, self.fitted, self.agree = result, (), (), False
        self.published = published
        if result is not None:
            entered, fitted = result.case.parasite_drag_area_m2, result.fitted_drag_area_m2
            self.entered = flight_power.power_curve(result, entered)
            self.agree = fitted is not None and f"{fitted:.4f}" == f"{entered:.4f}"
            if fitted is not None and not self.agree:
                self.fitted = flight_power.power_curve(result, fitted)
        self.message = NO_COMPARISON if result is None else NO_PREDICTION
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            self._paint(painter)
        finally:
            painter.end()

    def marks(self):
        """The measured points as (airspeed m/s, power W, scatter W or None, refused)."""
        return [
            (point.airspeed_m_s, point.measured_power_w, None, True)
            if point.level_power_w is None
            else (point.airspeed_m_s, point.level_power_w, point.scatter_w, False)
            for point in (self.result.points if self.result else ())
        ]

    def speed_marks(self):
        """The power from the measured motor speed as (airspeed m/s, W), less the climb allowance where one is known."""
        return [
            (point.airspeed_m_s, point.speed_power_w - (point.climb_allowance_w or 0.0))
            for point in (self.result.points if self.result else ())
            if point.speed_power_w is not None
        ]

    def _bars(self):
        return any(scatter is not None for _, _, scatter, _ in self.marks())

    def _legend(self, metrics, width):
        """The legend's entries in rows no wider than `width`: [[(kind, text, left), …], …]."""
        which = ("published" if self.published else "entered") + " and fitted" * self.agree
        case = self.result.case
        area = f"drag area {case.parasite_drag_area_m2:.4f} m²"
        if self.published and case.aircraft_polar and not case.parasite_drag_area_m2:
            area = "drag coefficients"
        entries = [("line", f"Chain, {which} {area}")]
        if self.fitted:
            entries.append(
                ("dash", f"Chain, fitted drag area {self.result.fitted_drag_area_m2:.4f} m²")
            )
        refusals = {refused for *_, refused in self.marks()}
        origin = _origin(self.result.log)
        if False in refusals:
            entries.append(
                (
                    "point",
                    f"{origin.capitalize()}, less the climb allowance"
                    + ", ± 1 standard deviation" * self._bars(),
                )
            )
        if True in refusals:
            entries.append(("hollow", f"{origin.capitalize()}, refused by the chain"))
        if self.speed_marks():
            entries.append(("diamond", f"Chain, from the {origin} motor speed"))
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
        marks = self.marks()
        powers = [power for _, power in (*self.entered, *self.fitted) if power is not None]
        if not powers and all(refused for *_, refused in marks):
            charts.draw_message(painter, bounds, self.message)
            return
        turned = self.speed_marks()
        top = max(
            [
                *powers,
                *(power + (scatter or 0) for _, power, scatter, _ in marks),
                *(power for _, power in turned),
            ]
        )
        legend = self._legend(metrics, charts.text_row(bounds, metrics, 1).width())
        frame = charts.layout(
            bounds,
            metrics,
            charts.Axis(self.entered[0][0], self.entered[-1][0], "True airspeed (m/s)"),
            charts.Axis(0, 1.08 * top, "Battery power (W)"),
            rows=len(legend),
        )
        charts.draw_axes(painter, frame, metrics)
        teal, amber = QColor(CHART_TEAL), QColor(CHART_AMBER)
        solid, dashed, bar = QPen(teal, 2), QPen(teal, 2, Qt.DashLine), QPen(amber, 1.5)

        def mark(at, half, hollow=False):
            """A measured point, with a bar of `half` pixels either way unless it is None."""
            background = QColor(CHART.background)
            painter.setPen(QPen(amber, 2) if hollow else QPen(background, 1))
            painter.setBrush(background if hollow else amber)
            painter.drawEllipse(at, 4, 4)
            if half is not None:
                painter.setPen(bar)
                painter.drawLine(QPointF(at.x(), at.y() - half), QPointF(at.x(), at.y() + half))
                for y in (at.y() - half, at.y() + half):
                    painter.drawLine(QPointF(at.x() - 7, y), QPointF(at.x() + 7, y))

        def diamond(at):
            painter.setPen(QPen(QColor(CHART.background), 1))
            painter.setBrush(teal)
            painter.drawPolygon(
                [at + QPointF(0, -6), at + QPointF(6, 0), at + QPointF(0, 6), at + QPointF(-6, 0)]
            )

        for curve, pen in ((self.entered, solid), (self.fitted, dashed)):
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            path, joined = QPainterPath(), False
            for speed, power in curve:
                if power is not None:
                    (path.lineTo if joined else path.moveTo)(frame.point(speed, power))
                joined = power is not None
            painter.drawPath(path)
        for speed, power, scatter, refused in marks:
            mark(
                frame.point(speed, power),
                None if scatter is None else frame.py(0) - frame.py(scatter),
                refused,
            )
        for speed, power in turned:
            diamond(frame.point(speed, power))
        for index, entries in enumerate(legend, 1):
            row = charts.text_row(bounds, metrics, index)
            middle = row.center().y()
            for kind, text, offset in entries:
                left = row.left() + offset
                if kind in ("point", "hollow"):
                    hollow = kind == "hollow"
                    mark(
                        QPointF(left + 12, middle),
                        6 if self._bars() and not hollow else None,
                        hollow,
                    )
                elif kind == "diamond":
                    diamond(QPointF(left + 12, middle))
                else:
                    painter.setPen(solid if kind == "line" else dashed)
                    painter.drawLine(QPointF(left, middle), QPointF(left + 24, middle))
                painter.setPen(QColor(CHART.ink))
                painter.drawText(
                    QRectF(left + 30, row.top(), metrics.horizontalAdvance(text) + 4, row.height()),
                    Qt.AlignLeft | Qt.AlignVCenter,
                    text,
                )


class FlightPowerCard(QWidget):
    """A flight log against the chain of the endurance card, whose aircraft it reads and whose drag area it can set, or
    a measured flight against its own published aircraft."""

    def __init__(self, endurance_card, parent=None):
        super().__init__(parent)
        self.endurance = endurance_card
        self.dataset = self.log = (
            None  # the imported log, and its signals at the chosen airspeed or a table of points
        )
        self.replaying = False
        self.measured = None  # the measured flight shown, or None for the user's own
        self.own = (
            None,
            None,
            flight_power.Settings(),
        )  # the user's dataset, log and settings behind a measured flight
        self.result = None
        self.description = ""  # the status without a problem reported since
        self.compared = None  # what the last comparison used: (log, case, settings)
        self.traced = None, None, ""  # a log, its battery's trace or None, and why it has none
        self.battery = None  # the battery that the user's log measured
        self.durations = ()  # flight_battery.DurationCheck, for the export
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
        intro = label(
            "Compares the endurance chain above with a flight. The check finds the steady, level stretches of "
            "a flight log, averages the battery's measured voltage times current at each airspeed and sets it "
            "beside the power the chain predicts. The aircraft is the one entered above: its mass, wing, "
            "propeller and motor. The altitude is the log's, not the wing study's, and the avionics power "
            "entered below is added. The Flight list also has measured flights of two documented aircraft, each "
            "predicted from its own inputs. A log also measures the battery: the chain can fly on it, and "
            "another flight then tests how long it lasts. The flight power guide gives the method and its "
            "limits.",
            "muted",
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        flight_row = QHBoxLayout()
        layout.addLayout(flight_row)
        self.flight = QComboBox()
        self.flight.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.flight.setMinimumContentsLength(14)
        self.flight.setAccessibleName("Flight")
        self.flight.setToolTip(FLIGHT_TIP)
        self.flight.addItem(OWN_FLIGHT, "")
        for measured in measured_flights.flights():
            self.flight.addItem(measured.title, measured.key)
        flight_row.addWidget(caption("Flight", self.flight))
        flight_row.addWidget(self.flight, 4)
        flight_row.addStretch(1)
        open_row = QHBoxLayout()
        layout.addLayout(open_row)
        self.open_button = QPushButton("Compare with flight log…")
        self.open_button.setToolTip(
            "<p>Read a CSV, PX4 ULog (.ulg) or ArduPilot DataFlash (.bin) log with an airspeed, "
            "an altitude and the battery's voltage and current. A CSV without a time column is "
            "read as a table of steady points: one row for each airspeed, with its battery "
            "power.</p>"
        )
        self.open_button.clicked.connect(self.open_log)
        open_row.addWidget(self.open_button)
        self.preflight = QPushButton("Prediction settings…")
        self.preflight.setToolTip(
            "Set avionics power and flight window limits before freezing a prediction."
        )
        self.preflight.clicked.connect(lambda: self.settings_box.show())
        self.preflight.clicked.connect(self.preflight.hide)
        open_row.addWidget(self.preflight)
        self.airspeed = QComboBox()
        self.airspeed.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.airspeed.setMinimumContentsLength(14)  # a long signal name must not widen the page
        self.airspeed.setAccessibleName("Airspeed signal")
        self.airspeed.setToolTip(
            "The log's airspeed that the check uses. An indicated airspeed is converted to true "
            "airspeed with the standard atmosphere."
        )
        self.airspeed_caption = caption("Airspeed signal", self.airspeed)
        open_row.addWidget(self.airspeed_caption)
        open_row.addWidget(self.airspeed, 4)
        open_row.addStretch(1)
        self.settings_box = QWidget()
        grid = QGridLayout(self.settings_box)
        grid.setContentsMargins(0, 0, 0, 0)
        defaults = flight_power.Settings()
        for i, (name, text, lo, hi, decimals, step, suffix, tip) in enumerate(SETTINGS):
            spin = QSpinBox() if decimals is None else NumberBox()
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
        self.about = label("", "muted")
        self.about.setTextFormat(Qt.PlainText)
        self.about.setWordWrap(True)
        layout.addWidget(self.about)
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
        self.battery_note = label("", "muted")
        self.battery_note.setTextFormat(Qt.PlainText)  # it names the file
        self.battery_note.setWordWrap(True)
        layout.addWidget(self.battery_note)
        use_row = QHBoxLayout()
        layout.addLayout(use_row)
        self.use_fit = QPushButton("Use fitted drag area")
        self.use_fit.setToolTip(USE_TIP)
        self.use_fit.clicked.connect(self.use_fitted_area)
        use_row.addWidget(self.use_fit)
        self.use_battery = QPushButton("Use this flight's battery")
        self.use_battery.setToolTip(BATTERY_TIP)
        self.use_battery.clicked.connect(self.use_flight_battery)
        use_row.addWidget(self.use_battery)
        use_row.addStretch(1)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.setAccessibleName(
            "Battery power at each airspeed, in the flight and as the chain predicts it"
        )
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Stretch)
        for column in range(
            4
        ):  # the short values leave their room to the others, and "± 14.22" is never cut off
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        for column, tip in ((3, MEASURED_TIP), (7, WITHHELD_TIP), (8, SPEED_TIP)):
            self.table.horizontalHeaderItem(column).setToolTip(
                f"<p>{tip}</p>"
            )  # rich text, so that it wraps
        layout.addWidget(self.table)
        self.sources = label()
        self.sources.setTextFormat(Qt.RichText)
        self.sources.setWordWrap(True)
        self.sources.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.sources.setAccessibleName("Inputs of the measured flight, with their sources")
        layout.addWidget(self.sources)
        self._hide_all()
        self.flight.currentIndexChanged.connect(self.select_flight)
        self.airspeed.currentIndexChanged.connect(self.select_airspeed)
        self.endurance.changed.connect(self.update_check)

    def _hide_all(self):
        self.preflight.show()
        for spin in self.settings.values():
            spin.setEnabled(True)
        for widget in (
            self.status,
            self.settings_box,
            self.airspeed,
            self.airspeed_caption,
            self.chart,
            self.summary,
            self.battery_note,
            self.use_fit,
            self.use_battery,
            self.table,
            self.about,
            self.sources,
        ):
            widget.hide()

    def check_settings(self):
        return flight_power.Settings(**{name: spin.value() for name, spin in self.settings.items()})

    def _set_settings(self, settings):
        for name, spin in self.settings.items():
            with QSignalBlocker(spin):
                spin.setValue(getattr(settings, name))

    def case(self):
        """The aircraft compared: a measured flight's own, as published, or the one entered above."""
        return self.measured.case if self.measured else self.endurance.case()

    def select_flight(self, *_):
        """Show a measured flight with its published aircraft, or go back to the user's own flight and settings."""
        key = self.flight.currentData()
        if self.measured is None:
            self.own = self.dataset, self.log, self.check_settings()
        self.measured = measured_flights.flight(key) if key else None
        self.dataset, self.log, settings = (
            (None, self.measured.log, self.measured.settings) if key else self.own
        )
        self._set_settings(settings)
        self.compared = None
        if self.log is None and self.dataset is None:  # no file of the user's yet
            self.result, self.description = None, ""
            self.chart.set_result(None)
            self.export.setEnabled(False)
            self._hide_all()
            return
        self._show_inputs()
        if self.log is None:  # the file's chosen airspeed had no comparison: say why again
            self.select_airspeed()
        else:
            self.update_check()

    def restore_comparison(self, own_log, own_settings, key, settings):
        """Reopen only the selected aircraft signals. Other raw telemetry stays in the source file."""
        self.replaying = True
        try:
            self._set_settings(own_settings)
            if self.check_settings() != own_settings:
                raise ValueError("The saved flight settings are outside the desktop inputs.")
            self.log = own_log
            if key:
                index = self.flight.findData(key)
                if index < 1:
                    raise ValueError("The saved flight is not available.")
                with QSignalBlocker(self.flight):
                    self.flight.setCurrentIndex(index)
                self.select_flight()
                self._set_settings(settings)
            if self.check_settings() != settings:
                raise ValueError("The saved comparison settings cannot be restored.")
            if self.log is not None:
                self._show_inputs()
                self.update_check()
            elif own_settings != flight_power.Settings():
                self.preflight.click()
        finally:
            self.replaying = False

    def _show_inputs(self):
        """Show the widgets that the flight has a use for."""
        self.preflight.hide()
        for widget in (self.settings_box, self.chart):
            widget.show()
        for widget in (self.airspeed, self.airspeed_caption):
            widget.setVisible(self.dataset is not None)
        averaged = isinstance(self.log, flight_power.PointTable)
        for name, spin in self.settings.items():
            spin.setEnabled(not averaged or name == "avionics_power_w")
        for widget in (self.about, self.sources):
            widget.setVisible(self.measured is not None)
        if self.measured:
            self.about.setText(f"{self.measured.about} {OWN_AIRCRAFT}")
            self.sources.setText(inputs_html(self.measured))

    def open_log(self):
        """Read a log and compare it, at its first airspeed that can be used, or a table of steady points. A file
        without the signals the check needs leaves the last comparison as it was. A log without a steady window
        replaces it, because a setting can give it one, and the status says so."""
        filename, _ = QFileDialog.getOpenFileName(self, "Compare with flight log", "", LOG_FILES)
        if not filename:
            return
        name = Path(filename).name
        previous = (
            self.log.source_name if self.log else self.dataset.source_name if self.dataset else None
        )
        compared = self.result is not None
        kept = (
            "There is no comparison."
            if previous is None
            else f"The comparison with {previous} is unchanged."
            if compared
            else f"{previous} is still loaded, but it has no comparison."
        )
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            try:
                try:
                    dataset = measured_import.import_file(filename)
                    log, notes = self._read(dataset)
                except measured_import.NoTimeColumn:
                    dataset, log, notes = (
                        None,
                        flight_power.read_points(Path(filename).read_bytes(), name),
                        [],
                    )
            except OSError as exc:
                self._report(f"{name} could not be read: {exc.strerror or exc}. {kept}")
                return
            except ValueError as exc:
                self._report(f"{name} could not be compared. {exc} {kept}")
                return
            if self.measured:  # its settings were its own
                self.measured = None
                self._set_settings(self.own[2])
                with QSignalBlocker(self.flight):
                    self.flight.setCurrentIndex(0)
            self.dataset, self.log = dataset, log
            with QSignalBlocker(self.airspeed):
                self.airspeed.clear()
                for choice in flight_power.airspeed_choices(dataset) if dataset else ():
                    kind = "autopilot estimate" if choice.kind == "estimated" else _origin(log)
                    self.airspeed.addItem(
                        f"{choice.name} ({kind}, {'true' if choice.true else 'indicated'})",
                        choice.name,
                    )
                self.airspeed.setCurrentIndex(self.airspeed.findData(log.airspeed_choice.name))
            self._show_inputs()
            self.update_check()
            if compared and self.result is None:
                notes.append(f"{name} has replaced {previous} and its comparison.")
            if notes:
                self._report("\n".join(notes))
        finally:
            QGuiApplication.restoreOverrideCursor()

    @staticmethod
    def _read(dataset):
        """(the log at its first airspeed that can be used, what to say when that is not the default). When none can,
        the default's refusal."""
        refusal = None
        choices = flight_power.airspeed_choices(dataset)
        for choice in choices or (None,):
            try:
                log = flight_power.read_log(dataset, choice and choice.name)
            except ValueError as exc:
                refusal = refusal or exc
            else:
                return log, [
                    f"{choices[0].name} could not be used, so the check uses {choice.name}. "
                    f"{refusal}"
                ] if refusal else []
        raise refusal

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
        inputs = self.log, self.case(), self.check_settings()
        if inputs == self.compared:
            return
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)  # twenty airspeeds can take half a second
        try:
            result = flight_power.check(
                *inputs, max_points=flight_power.MOST_POINTS if self.replaying else None
            )
        except (
            OSError,
            ValueError,
        ) as exc:  # no steady window, inputs the chain refuses or unreadable wing data
            self._show(None, "\n".join((str(exc), provenance(self.log), *self.log.warnings)))
        else:
            windows = sum(len(point.windows) for point in result.points)
            found = (
                f"A table of {_count(len(result.points), 'steady point')}."
                if isinstance(self.log, flight_power.PointTable)
                else f"{_count(windows, 'steady window')} of {result.settings.window_s} s in the "
                f"{self.log.duration_s:,} s searched, at {_count(len(result.points), 'airspeed')}."
            )
            self._show(
                result,
                "\n".join((f"{provenance(self.log)} {found}", *result.warnings, *refusals(result))),
            )
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.compared = inputs

    def _report(self, problem):
        """A problem that leaves the comparison as it is: the status says it first and keeps what it said."""
        self.status.setText(_breakable("\n".join(filter(None, (problem, self.description)))))
        self.status.show()

    def _show(self, result, description):
        self.result, self.description = result, description
        self.status.setText(_breakable(description))
        self.status.show()
        self.chart.set_result(result, self.measured is not None)
        self.export.setEnabled(result is not None)
        self.summary.setText(
            _breakable(summary(result, self.measured is not None)) if result else ""
        )
        self.use_fit.setEnabled(self._fitted_input() is not None)
        if result:
            self.table.horizontalHeaderItem(3).setText(
                COLUMNS[3].replace("Measured", _origin(result.log).capitalize())
            )
        self._fill_table(result.points if result else ())
        for widget in (self.summary, self.table):
            widget.setVisible(result is not None)
        self.use_fit.setVisible(
            result is not None and self.measured is None
        )  # it sets the aircraft entered above
        self._show_battery()

    def _fitted_input(self):
        """The fitted drag area as the chain's input shows it, or None when it is outside its range or no change."""
        spin = self.endurance.inputs["parasite_drag_area_m2"]
        area = self.result.fitted_drag_area_m2 if self.result and not self.measured else None
        if area is None or not spin.minimum() <= area <= spin.maximum():
            return None
        area = round(area, spin.decimals())
        return None if area == round(spin.value(), spin.decimals()) else area

    def use_fitted_area(self):
        area = self._fitted_input()
        if area is not None:
            self.endurance.inputs["parasite_drag_area_m2"].setValue(
                area
            )  # the chain's changed signal compares again

    def _trace(self):
        """(the trace of the loaded log's battery or None, why there is none), read once for each log."""
        if self.traced[0] is not self.log:
            try:
                self.traced = self.log, flight_battery.trace_of(self.log), ""
            except ValueError as exc:
                self.traced = self.log, None, str(exc)
        return self.traced[1:]

    def _show_battery(self):
        """What the flight says about its battery, and how long another flight's battery lasts in it."""
        self.battery, self.durations, lines = None, (), []
        own_log = self.measured is None and isinstance(self.log, flight_power.FlightLog)
        in_use = None
        if own_log:
            case = self.endurance.case()
            cells, in_use = (case.series_cells, case.parallel_cells), case.cell_profile
            in_use = in_use if isinstance(in_use, flight_battery.FlightBattery) else None
            trace, refusal = self._trace()
            if trace:
                try:
                    self.battery = flight_battery.measure(trace, *cells)
                except ValueError as exc:
                    refusal = str(exc)
            lines.append(
                f"The battery in this flight: {self.battery.measured_text}"
                if self.battery
                else f"This log does not measure the battery. {refusal}"
            )
            if in_use and in_use.sha256 == self.log.source_sha256:
                pack = "" if in_use.pack_cells == cells else f", measured as a {in_use.pack} pack"
                lines.append(
                    f"The chain above flies on the battery of this flight{pack}. Compare another flight of the "
                    f"same cells to test how long it lasts."
                )
            elif in_use and trace:
                ratio = flight_power.chain_ratio(self.result.points) if self.result else None
                try:
                    check = flight_battery.check_duration(trace, in_use, *cells, ratio)
                except ValueError as exc:
                    lines.append(
                        f"This flight does not test the battery of {in_use.source_name}. {exc}"
                    )
                else:
                    self.durations = (check,)
                    lines.append(duration_text(check))
        elif self.measured and self.measured.nights and self.result:
            self.durations = measured_flights.durations(self.measured, self.result)
            nights = sorted(
                zip(self.measured.nights, self.durations), key=lambda pair: pair[0].number
            )
            lines += [
                duration_text(check, f"night {night.number} ({night.window.airspeed_m_s:.2f} m/s)")
                for night, check in nights
            ]
        self.battery_note.setText(_breakable("\n".join(lines)))
        self.battery_note.setVisible(bool(lines))
        self.use_battery.setVisible(own_log)
        self.use_battery.setEnabled(
            self.battery is not None
            and not (in_use and in_use.fingerprint == self.battery.fingerprint)
        )

    def use_flight_battery(self):
        if self.battery:
            self.endurance.use_battery(self.battery)  # the chain's changed signal compares again

    def _fill_table(self, points):
        table = self.table
        table.setColumnHidden(len(COLUMNS) - 1, all(point.speed_rpm is None for point in points))
        table.setRowCount(len(points))
        for row, point in enumerate(points):
            refused = point.predicted_power_w is None
            scatter = "" if point.scatter_w is None else f" ± {point.scatter_w:.2f}"
            texts = (
                f"{point.airspeed_m_s:.2f}",
                str(point.count),
                _signed(point.climb_m_s),
                f"{point.measured_power_w:.2f}{scatter}",
                "refused" if refused else f"{point.predicted_power_w:.2f}",
                "—" if refused else _signed(point.error_w),
                "—" if refused else _signed(point.error_pct, 1),
                "—" if point.withheld_error_w is None else _signed(point.withheld_error_w),
                "—" if point.speed_power_w is None else f"{point.speed_power_w:.2f}",
            )
            for column, text in enumerate(texts):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                reason = {4: point.refusal, 7: point.withheld_refusal, 8: point.speed_refusal}.get(
                    column
                )
                if reason:
                    item.setToolTip(f"<p>{escape(reason)}</p>")  # wrapped, and shown as written
                table.setItem(row, column, item)
        # As tall as its rows, so the table does not scroll inside the scrolling page.
        table.setFixedHeight(
            table.horizontalHeader().sizeHint().height()
            + 2 * table.frameWidth()
            + 2
            + sum(table.rowHeight(row) for row in range(len(points)))
        )

    def export_csv(self):
        if self.result is None:
            return
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export comparison CSV", "flight-power-comparison.csv", "CSV (*.csv)"
        )
        if not filename:
            return
        payload = flight_power.check_csv(self.result, self.durations).encode("utf-8")
        output = QSaveFile(filename)
        if (
            not output.open(QIODevice.WriteOnly)
            or output.write(payload) != len(payload)
            or not output.commit()
        ):
            self._report(f"Export failed. {output.errorString()}")
