"""Flight power check in the Flight test step of the Aerodynamics workspace (roadmap items 6.1 and 6.5).

It reads a flight log or a table of steady points, compares the battery power it measured with the power that the
endurance chain predicts through flight_power.check(), and exports the comparison as CSV. It compares again
whenever an input of the chain or a setting changes, without reading the file again. A log also measures the battery
through flight_battery.py: the chain can fly on it, and another flight tests how long it lasts. The card shows the
measured flights of measured_flights.py too, each with its own published aircraft in place of the one entered in the other steps.
docs/flight-power.md gives the method and its limits.
"""

import re
from html import escape
from pathlib import Path

from PySide6.QtCore import QIODevice, QPointF, QRectF, QSaveFile, QSignalBlocker, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import charts, flight_battery, flight_power, measured_flights, measured_import
from .number_box import NumberBox
from .page import (
    Columns,
    Disclosure,
    Fields,
    Prose,
    TitleRow,
    in_a_row,
    read_only,
    rows,
    sources,
    text_columns,
    usable,
    whole_rows,
)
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
    "Error\n(W)",
    "Error\n(%)",
    "Withheld\nerror (W)",
    "At motor\nspeed (W)",
)  # on two lines to fit the narrowest page
OWN_FLIGHT = "Your own flight"
START = (
    "Choose a recorded flight in the list, or open a log of your own. Studio finds its steady stretches and sets "
    "the measured power beside the prediction."
)
METHOD = (
    "The check averages the battery's measured voltage times current over the steady, level stretches of the flight "
    "at each airspeed. The prediction is the power that the endurance chain needs there, at the flight's altitude, "
    "with the avionics power added. Your own flight is compared with the aircraft entered in the Wing and Endurance "
    "steps. Each recorded flight is compared with its own documented aircraft."
)
GUIDE_NOTE = "Guide → Flight power check gives the method and its limits."
FLIGHT_TIP = (
    "<p>Compare your own flight with the aircraft of the Wing and Endurance steps, or look at how well the chain predicts a "
    "measured flight of a documented aircraft. A measured flight brings its own aircraft and leaves your "
    "inputs as they are.</p>"
)
OWN_AIRCRAFT = (
    "The prediction uses the aircraft listed below, not the one of the Wing and Endurance steps."
)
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
    "against its own prediction. The deviation therefore changes a little with the aircraft."
)
CHART_TIP = (
    "The chain's lines are level flight at the log's mean altitude and battery voltage, with the avionics "
    "power added."
)
USE_TIP = "Set Parasite drag area, in the Endurance step, to the fitted value."
BATTERY_TIP = (
    "<p>Add the battery that this log measured to the Cell profile list of the Endurance step, and "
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
    both = result.paired_points
    if both:

        def mean(name):
            return sum(getattr(point, name) for point in both) / len(both)

        if len(both) < max(result.count, result.speed_count):
            scale = 100 / mean("measured_power_w")
            chain, recorded = mean("error_w"), mean("speed_error_w")
            line += (
                f" On shared airspeeds (n = {len(both)}), bias is {_signed(chain)} W "
                f"({_signed(chain * scale, 1)} %) for the chain and {_signed(recorded)} W "
                f"({_signed(recorded * scale, 1)} %) at the {origin} motor speed."
            )
        line += (
            f" Mean predicted speed is {mean('predicted_speed_rpm'):,.0f} rpm against "
            f"{mean('speed_rpm'):,.0f} rpm {origin}. The propeller data give {mean('speed_thrust_n'):.2f} N "
            f"of thrust on average, and the chain requires {mean('needed_thrust_n'):.2f} N."
        )
    elif result.count:
        line += " The two predictions have no airspeeds in common."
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


def _percent(result):
    """What turns an error in watts into per cent of the mean measured power, at the airspeeds predicted."""
    powers = [
        point.measured_power_w for point in result.points if point.predicted_power_w is not None
    ]
    return 100 / (sum(powers) / len(powers))


def readings(result):
    """The mean error, the RMSE and the number of airspeeds compared, as the card shows them."""
    if result is None:
        return "—", "—", "—"
    compared = f"{result.count} of {len(result.points)}"
    if not result.count:
        return "—", "—", compared
    percent = _percent(result)
    return (
        f"{_signed(result.bias_w)} W ({_signed(result.bias_w * percent, 1)} %)",
        f"{result.rmse_w:.2f} W ({result.rmse_w * percent:.1f} %)",
        compared,
    )


def summary(result, published=False):
    """The errors, the fitted drag area and the withheld errors of a comparison, one line each. published says that
    the aircraft is a measured flight's own, not the one entered in the other steps."""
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
    percent = _percent(result)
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
            "Battery power against true airspeed, in the flight and as Studio predicts it"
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
        entries = [("line", f"Predicted, {which} {area}")]
        if self.fitted:
            entries.append(
                ("dash", f"Predicted, fitted drag area {self.result.fitted_drag_area_m2:.4f} m²")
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
            entries.append(("hollow", f"{origin.capitalize()}, no prediction"))
        if self.speed_marks():
            entries.append(("diamond", f"Predicted from the {origin} motor speed"))
        return charts.legend_rows(entries, metrics, width)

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

        def symbol(kind, at):
            if kind in ("point", "hollow"):
                mark(at, 6 if self._bars() and kind == "point" else None, kind == "hollow")
            elif kind == "diamond":
                diamond(at)
            else:
                painter.setPen(solid if kind == "line" else dashed)
                painter.drawLine(at - QPointF(12, 0), at + QPointF(12, 0))

        charts.draw_legend(painter, bounds, metrics, legend, symbol)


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
        self.blocked = False  # something stands in the way of a comparison, and the notes say what
        self.compared = None  # what the last comparison used: (log, case, settings)
        self.traced = None, None, ""  # a log, its battery's trace or None, and why it has none
        self.battery = None  # the battery that the user's log measured
        self.durations = ()  # flight_battery.DurationCheck, for the export
        self.settings = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.side, self.main = QWidget(), QWidget()  # each also holds a card of the frozen test
        for column, content in ((self.side, self._flight_card()), (self.main, self._result_card())):
            stack = QVBoxLayout(column)
            stack.setContentsMargins(0, 0, 0, 0)
            stack.setSpacing(9)
            stack.addWidget(content)
            stack.addStretch(1)
        outer.addWidget(Columns(self.side, self.main))
        self._hide_all()
        self.flight.currentIndexChanged.connect(self.select_flight)
        self.airspeed.currentIndexChanged.connect(self.select_airspeed)
        self.endurance.changed.connect(self.update_check)

    def _flight_card(self):
        """The flight to compare with. How steady its stretches must be is in a row of its own."""
        frame, layout = card()
        layout.addWidget(label("Flight power check", "section"))
        self.flight = QComboBox()
        self.flight.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.flight.setMinimumContentsLength(14)
        self.flight.setAccessibleName("Flight")
        self.flight.setToolTip(FLIGHT_TIP)
        self.flight.addItem(OWN_FLIGHT, "")
        for measured in measured_flights.flights():
            self.flight.addItem(measured.title, measured.key)
        layout.addWidget(caption("Flight", self.flight))
        layout.addWidget(self.flight)
        self.airspeed = QComboBox()
        self.airspeed.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.airspeed.setMinimumContentsLength(14)  # a long signal name must not widen the page
        self.airspeed.setAccessibleName("Airspeed signal")
        self.airspeed.setToolTip(
            "The log's airspeed that the check uses. An indicated airspeed is converted to true "
            "airspeed with the standard atmosphere."
        )
        self.airspeed_caption = caption("Airspeed signal", self.airspeed)
        layout.addWidget(self.airspeed_caption)
        layout.addWidget(self.airspeed)
        self.open_button = QPushButton("Compare with flight log…")
        self.open_button.setToolTip(
            "<p>Read a CSV, PX4 ULog (.ulg) or ArduPilot DataFlash (.bin) log with an airspeed, "
            "an altitude and the battery's voltage and current. A CSV without a time column is "
            "read as a table of steady points: one row for each airspeed, with its battery "
            "power.</p>"
        )
        self.open_button.clicked.connect(self.open_log)
        layout.addWidget(self.open_button)
        fields = Fields(least=110)
        defaults = flight_power.Settings()
        for name, text, lo, hi, decimals, step, suffix, tip in SETTINGS:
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
            self.settings[name] = fields.add(text, spin)
            spin.valueChanged.connect(self.update_check)
        self.settings_box = Disclosure("Prediction settings", fields)
        layout.addWidget(self.settings_box)
        return frame

    def _result_card(self):
        """Predicted against measured power. The errors, the battery and the evidence are each in a closed row."""
        frame, layout = card()
        self.export = QPushButton("Export comparison CSV…")
        usable(self.export, False)
        self.export.clicked.connect(self.export_csv)
        layout.addWidget(TitleRow("Predicted and measured power", self.export))
        self.start = Prose(START)
        layout.addWidget(self.start)
        self.readings = Fields(least=205, most=3)
        layout.addWidget(self.readings)
        self.metrics = [
            self.readings.add(title, label("—", "metric"))
            for title in ("Mean error", "Typical error (RMSE)", "Airspeeds compared")
        ]
        self.status = Prose()  # why there is no comparison, or what weakens the one shown
        self.status.setProperty("role", "")
        self.notes_row = Disclosure("", self.status)
        layout.addWidget(self.notes_row)
        self.chart = PowerChart()
        layout.addWidget(self.chart)
        self.summary = Prose()
        self.use_fit = QPushButton("Use fitted drag area")
        self.use_fit.setToolTip(USE_TIP)
        self.use_fit.clicked.connect(self.use_fitted_area)
        self.table = self._point_table()
        self.errors_row = Disclosure(
            "Errors at each airspeed", self.table, self.summary, in_a_row(self.use_fit)
        )
        self.battery_note = Prose()  # it names the file
        self.use_battery = QPushButton("Use this flight's battery")
        self.use_battery.setToolTip(BATTERY_TIP)
        self.use_battery.clicked.connect(self.use_flight_battery)
        self.battery_row = Disclosure(
            "The battery in this flight", self.battery_note, in_a_row(self.use_battery)
        )
        self.about = Prose()
        self.provenance = Prose()  # the file, its hash and the signals used
        self.sources = label()
        self.sources.setTextFormat(Qt.RichText)
        self.sources.setWordWrap(True)
        self.sources.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.sources.setAccessibleName("Inputs of the measured flight, with their sources")
        layout.addLayout(
            rows(
                self.errors_row,
                self.battery_row,
                sources(METHOD, self.about, self.provenance, self.sources, GUIDE_NOTE),
            )
        )
        return frame

    @staticmethod
    def _point_table():
        table = read_only(QTableWidget(0, len(COLUMNS)))
        table.setHorizontalHeaderLabels(COLUMNS)
        table.verticalHeader().hide()
        table.setWordWrap(False)
        table.setAccessibleName(
            "Battery power at each airspeed, in the flight and as Studio predicts it"
        )
        # The first four are as wide as their values, so that "± 14.22" is never cut off.
        text_columns(table, range(4, len(COLUMNS)), 0)
        for column, tip in ((3, MEASURED_TIP), (7, WITHHELD_TIP), (8, SPEED_TIP)):
            table.horizontalHeaderItem(column).setToolTip(
                f"<p>{tip}</p>"
            )  # rich text, so that it wraps
        return whole_rows(table)

    def _hide_all(self):
        """Without a flight there is nothing to compare: the card says how to start."""
        for spin in self.settings.values():
            usable(spin, True)
        self.start.show()
        self._say("")
        self.provenance.clear()
        for widget in (
            self.airspeed,
            self.airspeed_caption,
            self.readings,
            self.chart,
            self.errors_row,
            self.battery_row,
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
        """The aircraft compared: a measured flight's own, as published, or the one entered in the other steps."""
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
        self.notes_row.set_open(False)  # another flight has its own notes
        if self.log is None and self.dataset is None:  # no file of the user's yet
            self.result, self.description = None, ""
            self.chart.set_result(None)
            usable(self.export, False)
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
                self.settings_box.set_open()
        finally:
            self.replaying = False

    def _show_inputs(self):
        """Show the widgets that the flight has a use for."""
        self.start.hide()
        for widget in (self.readings, self.chart):
            widget.show()
        for widget in (self.airspeed, self.airspeed_caption):
            widget.setVisible(self.dataset is not None)
        averaged = isinstance(self.log, flight_power.PointTable)
        for name, spin in self.settings.items():
            usable(spin, not averaged or name == "avionics_power_w")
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
            self._show(None, "\n".join((str(exc), *self.log.warnings)))
        else:
            windows = sum(len(point.windows) for point in result.points)
            found = (
                f"A table of {_count(len(result.points), 'steady point')}."
                if isinstance(self.log, flight_power.PointTable)
                else f"{_count(windows, 'steady window')} of {result.settings.window_s} s in the "
                f"{self.log.duration_s:,} s searched, at {_count(len(result.points), 'airspeed')}."
            )
            self._show(result, "\n".join((*result.warnings, *refusals(result))), found)
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.compared = inputs

    def _say(self, text, problem=False):
        """Show the notes on the comparison: open when something stands in its way, else as a row with their number."""
        self.status.setText(_breakable(text))
        self.notes_row.setVisible(bool(text))
        opened = self.notes_row.is_open() and not self.blocked  # by the user
        self.blocked = bool(text) and (problem or self.result is None)
        count = _count(len(text.splitlines()), "note")
        self.notes_row.set_title("Please read" if self.blocked else f"{count} on this comparison")
        self.notes_row.set_open(self.blocked or (bool(text) and opened))

    def _report(self, problem):
        """A problem that leaves the comparison as it is: the status says it first and keeps what it said."""
        self._say("\n".join(filter(None, (problem, self.description))), problem=True)

    def _show(self, result, description, found=""):
        """Show a comparison, or why there is none. `found` says how much of the flight it uses."""
        self.result, self.description = result, description
        self._say(description)
        source = f"{provenance(self.log)} {found}".rstrip() if self.log else ""
        self.provenance.setText(_breakable(source))
        self.chart.set_result(result, self.measured is not None)
        usable(self.export, result is not None)
        for metric, text in zip(self.metrics, readings(result), strict=True):
            metric.setText(text)
        self.summary.setText(
            _breakable(summary(result, self.measured is not None)) if result else ""
        )
        self.use_fit.setEnabled(self._fitted_input() is not None)
        if result:
            self.table.horizontalHeaderItem(3).setText(
                COLUMNS[3].replace("Measured", _origin(result.log).capitalize())
            )
        self._fill_table(result.points if result else ())
        self.errors_row.setVisible(result is not None)
        self.use_fit.setVisible(self.measured is None)  # it sets the aircraft entered here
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
                    f"The endurance chain flies on the battery of this flight{pack}. Compare another flight of the "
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
        self.battery_row.setVisible(bool(lines))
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
