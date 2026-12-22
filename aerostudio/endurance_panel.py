"""The Endurance step of the Aerodynamics workspace (roadmap item 4.1).

It flies the wing of the Wing step, read from that step's inputs, through endurance.sweep(). It shows endurance and
range against airspeed and the figures at one airspeed, with each step's basis in a row that opens, and exports the
sweep as CSV. docs/endurance.md gives the equations, assumptions and limits.
"""

import re
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QIODevice, QPointF, QRectF, QSaveFile, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QHeaderView,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import (
    aero_lab as aero,
    aircraft_polar as plane_polar,
    cell_profile,
    charts,
    drive_limits,
    drive_validation,
    endurance,
    jsbsim_airframe,
    measured_import,
)
from .atomic_file import atomic_write
from .drag_coefficients import MAX_REFERENCE, ORIGINS, DragCoefficients
from .flight_battery import FlightBattery
from .endurance_band_panel import EnduranceBandCard
from .number_box import NumberBox, NumberDialog, ask_number
from .page import (
    OWN_DATA,
    Columns,
    Disclosure,
    Fields,
    Notice,
    Prose,
    TitleRow,
    in_a_row,
    primary,
    read_only,
    rows,
    sources,
    whole_rows,
    wrapped_rows,
)
from .theme import CHART, CHART_GREY, CHART_SHADE, CHART_TEAL, caption, card, label

CONTROLLER_TIP = "Assumed: the pack supplies the motor's input power divided by this."
PARASITE_TIP = "Assumed drag area of the fuselage, tail and gear: their drag is the dynamic pressure times this area."
POLAR_PARASITE_TIP = (
    "Assumed drag area of what the whole-aircraft polar leaves out, such as landing gear, a fuselage or "
    "an antenna: its drag is the dynamic pressure times this area."
)
FITTED_CONTROLLER_TIP = (
    "Disabled while a thrust-stand fit is loaded: the stand recorded the supply at full throttle, "
    "so the controller's losses are inside the fitted Rm and I0, and the chain takes 1."
)
AIRCRAFT_TIP = (
    "Save this design as a JSBSim 1.3.3 aircraft that cruises at the chosen airspeed. Its drag, "
    "propeller and motor are the chain's. The tail, control surfaces and inertia are assumed, and provenance.json "
    "in the ZIP names each value's source. Guide, under Help: JSBSim aircraft from a design."
)
# name, caption, lowest, highest, decimals (None: a whole number), step, suffix, tooltip; defaults are EnduranceCase's.
FIELDS = (
    ("parasite_drag_area_m2", "Parasite drag area", 0, 0.1, 4, 0.001, " m²", PARASITE_TIP),
    (
        "propeller_diameter_m",
        "Propeller diameter",
        0.05,
        2,
        4,
        0.01,
        " m",
        "Propeller diameter D: thrust is ρ n² D⁴ CT and shaft power ρ n³ D⁵ CP.",
    ),
    (
        "motors",
        "Motors",
        1,
        endurance.MAX_MOTORS,
        None,
        1,
        "",
        "Motors that are alike, each with its own propeller and controller. They share the thrust equally and draw from "
        "one battery. The chain's motor and propeller steps are for one of them.",
    ),
    ("motor_kv_rpm_per_v", "Motor Kv", 10, 5000, 0, 10, " rpm/V", "Assumed motor speed constant."),
    (
        "motor_no_load_current_a",
        "Motor no-load current",
        0,
        20,
        2,
        0.05,
        " A",
        "Assumed current I0 that the motor draws at any load.",
    ),
    (
        "motor_resistance_ohm",
        "Motor resistance",
        0,
        5,
        3,
        0.005,
        " Ω",
        "Assumed winding resistance Rm.",
    ),
    ("controller_efficiency", "Controller efficiency", 0.5, 1, 2, 0.01, "", CONTROLLER_TIP),
    (
        "series_cells",
        "Cells in series",
        1,
        24,
        None,
        1,
        "",
        "The motor voltage must not exceed the series cells at the cutoff of the cell profile, or at the lowest voltage of "
        "a battery measured in flight.",
    ),
    (
        "parallel_cells",
        "Cells in parallel",
        1,
        24,
        None,
        1,
        "",
        f"Each cell carries the pack current over this: at most {endurance.MAX_CELL_CURRENT_A:.1f} A with NASA RW3, and "
        "within the recorded currents of a fitted cell or of a battery measured in flight.",
    ),
    (
        "bay_conductance_w_per_k",
        "Bay conductance",
        0.01,
        20,
        2,
        0.05,
        " W/K",
        "Assumed heat conductance from the battery bay to the outside air.",
    ),
)
BASIC_FIELDS = (
    "motors",
    "motor_kv_rpm_per_v",
    "series_cells",
    "parallel_cells",
)  # the rest are More inputs
COLUMNS = ("Step", "Value", "Unit", "Basis", "Source")
FILE_HASH = re.compile(
    r"[,;] (?:UIUC Vol\. 4, profile )?SHA-256 [0-9a-f]+…"
)  # Sources and method names it
INTRO = (
    "Level flight from the wing's altitude, chord, area, mass and span efficiency, or from the drag of a whole "
    "aircraft, through the propeller, motor and controller to a pack of the cells under Cell profile. Each step is "
    "labelled measured, model or assumed. Speeds outside the data or over a limit are refused, not extrapolated."
)
GUIDE_NOTE = (
    "Guide, under Help: Electric endurance chain. It gives every equation, assumption and limit."
)
PROPELLER_FILES = "Propeller tables (*.txt *.dat);;All files (*)"
AIRCRAFT_POLAR_FILES = "Whole-aircraft polars (*.polar *.txt *.csv);;All files (*)"
POLAR_REPLACES = (
    "While it is loaded, the wing's section data, chord, area and span efficiency are not used; its "
    "altitude and mass are. {}Enter as Parasite drag area only the drag that the polar leaves out, such as "
    "landing gear, a fuselage or an antenna."
)
STAND_FILES = "Thrust-stand CSV (*.csv *.txt);;All files (*)"
CELL_FILES = "Cell discharge CSV (*.csv *.txt);;All files (*)"
REFERENCE_CELL_NOTE = (
    f"NASA RW3, recorded at {endurance.REFERENCE_CURRENT_A:.2f} A to the {endurance.CUTOFF_V:.2f} V "
    f"cutoff and moved to other currents by the {endurance.CELL_RESISTANCE_OHM:.3f} Ω that it showed under "
    f"loads of 0.5 to {endurance.MAX_CELL_CURRENT_A:.0f} A."
)
MOTOR_FIELDS = (
    "motor_kv_rpm_per_v",
    "motor_no_load_current_a",
    "motor_resistance_ohm",
)  # replaced by a fit
FIT_FIELDS = (
    *MOTOR_FIELDS,
    "controller_efficiency",
)  # set from a fit and disabled while it is loaded
NO_RESULT = "The endurance chain could not run."
NO_FLIGHT = (
    "No airspeed in the sweep is inside the data and limits. The text below gives the reasons."
)
SHADE = QColor(*CHART_SHADE)
LEGEND = (
    ("best", "Best speed"),
    ("line", "Chosen airspeed"),
    ("shade", "Refused: outside the data or over a limit"),
)


def _choice(name):
    """A list to choose from whose long entries do not widen the page."""
    choice = QComboBox()
    choice.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    choice.setMinimumContentsLength(14)
    choice.setAccessibleName(name)
    return choice


def _flight_independent(wing):
    """The wing alone: the chain sets its own airspeed and angle, so the study's are reset to their defaults."""
    default = aero.WingCase()
    return replace(
        wing,
        speed_m_s=default.speed_m_s,
        effective_alpha_deg=default.effective_alpha_deg,
        balance_lift=False,
    )


def _number(value):
    return f"{value:,.0f}" if abs(value) >= 1000 else f"{value:.4g}"


class _OptionalLimit(NumberBox):
    """Clear the entire selection to turn the limit off, even far from its minimum. The first step up from Off goes to
    `first`, a usual limit, instead of the lowest number the box takes."""

    first = 0.0

    def stepBy(self, steps):
        if steps > 0 and self.value() == self.minimum():
            self.setValue(self.first)
        else:
            super().stepBy(steps)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Delete and self.lineEdit().selectedText() == self.cleanText():
            self.setValue(self.minimum())
            return
        super().keyPressEvent(event)


def optional_limit(caption, unit, maximum, parent=None, *, decimals=1, minimum=0, first=0, step=1):
    """An optional limit. Reserve one display step below the permitted range for Off."""
    spin = _OptionalLimit(parent)
    spin.first = first
    spin.setDecimals(decimals)
    spin.setRange(minimum - 10.0**-decimals, maximum)
    spin.setSingleStep(step)
    spin.setSuffix(unit)
    spin.setSpecialValueText("Off")
    spin.setValue(spin.minimum())
    spin.setAccessibleName(caption)
    spin.setToolTip("Select the value and press Delete to turn this limit off.")
    spin.setKeyboardTracking(False)
    return spin


def optional_value(spin):
    """The entered limit, including zero, or None for Off."""
    return None if spin.value() == spin.minimum() else spin.value()


def cell_note(profile):
    """The profile's label, its files, the error at each withheld load and any warnings, for the card. A battery
    measured in flight says what that flight showed."""
    if isinstance(profile, FlightBattery):
        return profile.note
    lines = [
        f"{profile.label}; recordings: {', '.join(run.source for run in profile.runs)}.",
        profile.check_text,
    ]
    if profile.warnings:
        lines.append("Warning: " + " ".join(profile.warnings))
    return "\n".join(lines)


def summary(result):
    """The best speeds of a sweep, or why there are none."""
    flown = [point for point in result.points if point.chain]
    if not flown:
        return endurance.no_flight_reason(result)
    chains = {point.speed_m_s: point.chain for point in flown}
    slowest = flown[0].speed_m_s
    endurance_speed, range_speed = result.best_endurance_speed_m_s, result.best_range_speed_m_s
    text = (
        f"Best endurance {chains[endurance_speed].endurance_min:.1f} min at {endurance_speed:.1f} m/s · best "
        f"range {chains[range_speed].range_km:.1f} km at {range_speed:.1f} m/s."
    )
    if endurance_speed == slowest > result.points[0].speed_m_s:
        text += (
            " The best endurance is at the slowest evaluated speed, so the true optimum may be slower, where "
            "the chain is refused."
        )
    return text


def evaluated(result):
    """The speeds that a sweep evaluates, and why it refuses those beyond them. Nothing when it refuses them all."""
    points = result.points
    flown = [point for point in points if point.chain]
    if not flown:
        return ""
    slowest, fastest = flown[0].speed_m_s, flown[-1].speed_m_s
    text = f"Evaluated from {slowest:.1f} to {fastest:.1f} m/s."
    slower = [point for point in points if point.speed_m_s < slowest]
    faster = [point for point in points if point.speed_m_s > fastest]
    if slower:
        text += f" Slower: {endurance.first_sentence(slower[-1].refusal)}"
    if faster:
        text += f" Faster: {endurance.first_sentence(faster[0].refusal)}"
    if len(flown) < len(points) - len(slower) - len(faster):
        text += " Some speeds in between are refused too; the CSV gives each reason."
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
        return QSize(560, 310)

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
        x = charts.Axis(
            max(points[0].speed_m_s, flown[0].speed_m_s - 2),
            min(points[-1].speed_m_s, flown[-1].speed_m_s + 2),
            "True airspeed (m/s)",
        )
        plots = (
            (
                "Endurance (min)",
                lambda chain: chain.endurance_min,
                self.result.best_endurance_speed_m_s,
            ),
            ("Range (km)", lambda chain: chain.range_km, self.result.best_range_speed_m_s),
        )
        legend = charts.legend_rows(LEGEND, metrics, charts.text_row(bounds, metrics, 1).width())
        split = round(bounds.height() * 0.53)
        areas = (
            QRectF(0, 0, bounds.width(), split),
            QRectF(0, split, bounds.width(), bounds.height() - split),
        )
        axes = [
            charts.Axis(0, 1.08 * max(value(point.chain) for point in flown), title)
            for title, value, _ in plots
        ]
        # The airspeed axis is labelled once, under the range; both plots share its left and right edges.
        rects = (
            charts.plot_rect(areas[0], metrics, axes[0], rows=len(legend), below=0),
            charts.plot_rect(areas[1], metrics, axes[1]),
        )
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
                    hi = min(
                        frame.x.hi,
                        (speeds[i] + speeds[i + 1]) / 2 if i + 1 < len(speeds) else speeds[i],
                    )
                    if lo < hi:
                        painter.fillRect(
                            QRectF(
                                QPointF(frame.px(lo), r.top()), QPointF(frame.px(hi), r.bottom())
                            ),
                            SHADE,
                        )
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

        def symbol(kind, at):
            if kind == "best":
                painter.setPen(QPen(QColor(CHART.background), 1.5))
                painter.setBrush(teal)
                painter.drawEllipse(at, 4.5, 4.5)
            elif kind == "line":
                painter.setPen(QPen(grey, 1.4, Qt.DashLine))
                painter.drawLine(at - QPointF(0, 7), at + QPointF(0, 7))
            else:
                painter.fillRect(QRectF(at.x() - 12, at.y() - 5, 24, 10), SHADE)

        charts.draw_legend(painter, bounds, metrics, legend, symbol)


class ThrustStandDialog(NumberDialog):
    """The propeller diameter and the air at the stand, for the static point of a thrust-stand fit."""

    def __init__(self, diameter_m, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Thrust-stand conditions")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.addWidget(
            Prose(
                "Enter the propeller on the stand and the air around it. If you did not measure the air, keep "
                "the values below: the standard atmosphere at sea level."
            )
        )
        grid = QGridLayout()
        layout.addLayout(grid)
        self.spins = []
        for row, (text, value, lo, hi, decimals, step, suffix) in enumerate(
            (
                ("Propeller diameter on the stand", diameter_m, 0.05, 2, 3, 0.01, " m"),
                (
                    "Air temperature at the stand",
                    endurance.STAND_TEMPERATURE_C,
                    -50,
                    60,
                    1,
                    0.5,
                    " °C",
                ),
                (
                    "Air pressure at the stand",
                    endurance.STAND_PRESSURE_PA,
                    50_000,
                    110_000,
                    0,
                    100,
                    " Pa",
                ),
            )
        ):
            spin = NumberBox()
            spin.setDecimals(decimals)
            spin.setRange(lo, hi)
            spin.setSingleStep(step)
            spin.setSuffix(suffix)
            spin.setValue(value)
            spin.setAccessibleName(text)
            grid.addWidget(caption(text, spin), row, 0)
            grid.addWidget(spin, row, 1)
            self.spins.append(spin)
        layout.addWidget(
            sources(
                "The static thrust and power coefficients are CT0 = T / (ρ n² D⁴) and CP0 = 2π Q / (ρ n² D⁵), "
                "with the diameter D and the air density ρ = p / (R T). ISA sea level is "
                f"{endurance.STAND_TEMPERATURE_C:.1f} °C and {endurance.STAND_PRESSURE_PA:,.0f} Pa."
            )
        )
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        primary(buttons.button(QDialogButtonBox.Ok))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        """The diameter (m), temperature (°C) and pressure (Pa)."""
        return tuple(spin.value() for spin in self.spins)


class AircraftPolarDialog(NumberDialog):
    """What was read from whole-aircraft polars, and their reference values, which most files do not state."""

    def __init__(self, read, wing, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Whole-aircraft polar")
        self.read, self.polar = read, None
        self.reynolds = read[0].kind == plane_polar.FIXED_REYNOLDS
        layout = QVBoxLayout(self)
        found = label("\n".join(item.describe() for item in read))
        found.setTextFormat(Qt.PlainText)  # it names the files and the plane
        found.setWordWrap(True)
        found.setMinimumWidth(440)  # a long file name must not widen the dialog
        layout.addWidget(found)
        note = label(
            "Enter the reference values of the analysis, not those of the wing study, where they differ. Most files "
            "do not state them.",
            "muted",
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        grid = QGridLayout()
        layout.addLayout(grid)
        self.area = self._field(
            grid, 0, "Reference area (Sref)", wing.area_m2, 0.0001, 1000, 4, 0.01, " m²"
        )
        self.other = (
            self._field(grid, 1, "Reference chord (Cref)", wing.chord_m, 0.0001, 100, 4, 0.01, " m")
            if self.reynolds
            else self._field(
                grid, 1, "Altitude of the analysis", wing.altitude_m, 0, 11_000, 0, 100, " m"
            )
        )
        self.state = label("", "muted")
        self.state.setTextFormat(Qt.PlainText)
        self.state.setWordWrap(True)
        self.state.setMinimumWidth(440)
        layout.addWidget(self.state)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        primary(self.buttons.button(QDialogButtonBox.Ok))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        for spin in (self.area, self.other):
            spin.valueChanged.connect(self.apply)
        self.apply()

    @staticmethod
    def _field(grid, row, text, value, lo, hi, decimals, step, suffix):
        spin = NumberBox()
        spin.setDecimals(decimals)
        spin.setRange(lo, hi)
        spin.setSingleStep(step)
        spin.setSuffix(suffix)
        spin.setValue(value)
        spin.setAccessibleName(text)
        grid.addWidget(caption(text, spin), row, 0)
        grid.addWidget(spin, row, 1)
        return spin

    def apply(self, *_):
        """The polar with the values entered, or the reason why they do not fit the files."""
        altitude, chord = (0.0, self.other.value()) if self.reynolds else (self.other.value(), None)
        try:
            self.polar = plane_polar.with_references(self.read, self.area.value(), altitude, chord)
        except ValueError as exc:
            self.polar = None
            self.state.setText(str(exc))
        else:
            self.state.setText(self.polar.mass_text())
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(self.polar is not None)


class DragCoefficientsDialog(NumberDialog):
    """A whole aircraft's drag as CD = CD0 + K CL², with the range and the source of its data."""

    FIELDS = (  # caption, lowest, highest, decimals, step, suffix, start (None: the wing study's area)
        ("Zero-lift drag coefficient (CD0)", 0.0001, 1, 4, 0.001, "", 0.03),
        ("Lift factor (K)", 0.0001, 1, 4, 0.001, "", 0.05),
        ("Reference area (Sref)", 0.0001, 1000, 4, 0.01, " m²", None),
        ("Lowest lift coefficient", -2, 3, 2, 0.05, "", 0.1),
        ("Highest lift coefficient", -2, 3, 2, 0.05, "", 1.0),
        ("Lowest airspeed of the data", 0.1, 100, 1, 0.5, " m/s", 10.0),
        ("Highest airspeed of the data", 0.1, 100, 1, 0.5, " m/s", 25.0),
        ("Altitude of the data", 0, 11_000, 0, 100, " m", 0.0),
    )

    def __init__(self, wing, known=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Whole-aircraft drag coefficients")
        self.wing, self.polar = wing, None
        layout = QVBoxLayout(self)
        intro = label(
            "CD = CD0 + K CL², the drag of a whole aircraft as papers, wind-tunnel reports and glide tests give "
            "it. The chain uses it only inside the lift coefficients and airspeeds of the data.",
            "muted",
        )
        intro.setWordWrap(True)
        intro.setMinimumWidth(440)
        layout.addWidget(intro)
        grid = QGridLayout()
        layout.addLayout(grid)
        known = known if isinstance(known, DragCoefficients) else None
        values = (
            [wing.area_m2 if start is None else start for *_, start in self.FIELDS]
            if known is None
            else [
                known.zero_lift_cd,
                known.lift_factor,
                known.area_m2,
                *known.lift_range,
                *known.speeds_m_s,
                known.altitude_m,
            ]
        )
        self.spins = [
            AircraftPolarDialog._field(grid, row, text, value, *limits)
            for row, ((text, *limits, _), value) in enumerate(zip(self.FIELDS, values))
        ]
        self.origin = QComboBox()
        self.origin.addItems(ORIGINS)
        self.origin.setAccessibleName("Basis of the coefficients")
        self.reference = QLineEdit()
        self.reference.setMaxLength(MAX_REFERENCE)
        self.reference.setPlaceholderText("A paper and its table")
        self.reference.setAccessibleName("Source of the coefficients")
        if known is not None:
            self.origin.setCurrentText(known.origin)
            self.reference.setText(known.reference)
        for text, widget in (("Basis", self.origin), ("Source", self.reference)):
            row = grid.rowCount()
            grid.addWidget(caption(text, widget), row, 0)
            grid.addWidget(widget, row, 1)
        self.state = label("", "muted")
        self.state.setTextFormat(Qt.PlainText)
        self.state.setWordWrap(True)
        self.state.setMinimumWidth(440)
        layout.addWidget(self.state)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        primary(self.buttons.button(QDialogButtonBox.Ok))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        for spin in self.spins:
            spin.valueChanged.connect(self.apply)
        self.origin.currentIndexChanged.connect(self.apply)
        self.reference.textChanged.connect(self.apply)
        self.apply()

    def apply(self, *_):
        """The coefficients as entered, or the reason why they cannot be used."""
        cd0, k, area, lowest, highest, slowest, fastest, altitude = (
            spin.value() for spin in self.spins
        )
        try:
            self.polar = DragCoefficients(
                cd0,
                k,
                area,
                (lowest, highest),
                (slowest, fastest),
                altitude,
                self.origin.currentText(),
                self.reference.text().strip(),
            )
        except ValueError as exc:
            self.polar = None
            self.state.setText(str(exc))
        else:
            self.state.setText(self.polar.coverage(self.wing.mass_kg, self.wing.altitude_m))
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(self.polar is not None)


class EnduranceCard(QWidget):
    """The chain for the wing study's wing: its own inputs, the chart, the chain at one airspeed and the CSV."""

    changed = Signal()  # chain inputs or drive limits changed, for the checks and sweep below

    def __init__(self, wing, parent=None):
        super().__init__(parent)
        self.wing = _flight_independent(wing)
        self.section_polar = (
            None  # the wing study's imported polar when its Section data chooses it
        )
        self.aircraft_polar = (
            None  # an aircraft_polar.AircraftPolar in place of the wing study's drag
        )
        self.wing_parasite_m2 = (
            None  # the parasite drag area before the first polar, which clearing it restores
        )
        self.replaced_parasite = ""  # the entry that the last load set to 0, in words for the note
        self.result = self.chain = None
        self.propellers = [
            None
        ]  # one per propeller_choice item; None is the assumed generic propeller
        self.unlocked_diameter = None
        self.motor_fit = None  # an endurance.ThrustStandFit in place of the assumed motor
        self.assumed_motor = (
            None  # the assumed Kv, I0 and Rm a fit replaced, which Clear fit restores
        )
        self.inputs = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        measured = self._make_choices()
        self._make_inputs()
        outer.addWidget(Columns(self._input_card(), self._result_card()))
        for spin in self.inputs.values():
            spin.valueChanged.connect(self.update_sweep)
        self.propeller_choice.currentIndexChanged.connect(self.change_propeller)
        self.battery_choice.currentIndexChanged.connect(self.update_sweep)
        self.chain_speed.valueChanged.connect(self.update_chain)
        if measured is None:
            self.update_sweep()
        else:
            self.propeller_choice.setCurrentIndex(1)
        self.show_best()

    def _make_choices(self):
        """The propellers and cells to choose from. Returns the measured propeller, or None without its data."""
        self.propeller_choice = _choice("Propeller")
        self.propeller_choice.addItem(endurance.GENERIC_PROPELLER.name)
        self.propeller_choice.setItemData(0, endurance.GENERIC_PROPELLER.label, Qt.ToolTipRole)
        try:
            measured = endurance.apc_reference_propeller()
        except (OSError, ValueError):
            measured = None
        if measured is not None:
            self.propellers.append(measured)
            self.propeller_choice.addItem(measured.name)
            self.propeller_choice.setItemData(1, measured.label, Qt.ToolTipRole)
        self.battery_profiles = [
            None
        ]  # one per battery_choice item; None is the NASA RW3 reference curve
        self.battery_choice = _choice("Cell profile")
        self.battery_choice.addItem("NASA RW3 reference")
        self.battery_choice.setItemData(0, REFERENCE_CELL_NOTE, Qt.ToolTipRole)
        try:
            recorded_cell = cell_profile.dmegc_profile()
        except (OSError, ValueError):
            recorded_cell = None
        if recorded_cell is not None:
            self.add_cell(recorded_cell, "DMEGC R1 measured fit")
        return measured

    def _make_inputs(self):
        defaults = endurance.EnduranceCase()
        for name, text, lo, hi, decimals, step, suffix, tip in FIELDS:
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
            self.inputs[name] = spin

    def _input_card(self):
        """The propeller, motor and battery. The assumed values and one's own files are each in a row of their own."""
        frame, layout = card()
        layout.addWidget(label("Electric endurance chain", "section"))
        layout.addWidget(Prose("It flies the aircraft of the Wing step."))
        basic, more = Fields(least=180), Fields(least=150)  # a propeller's name needs the room
        layout.addWidget(basic)
        captions = {name: text for name, text, *_ in FIELDS}

        def place(fields, *names):
            for name in names:
                fields.add(captions[name], self.inputs[name])

        basic.add("Propeller", self.propeller_choice)
        place(basic, "motors", "motor_kv_rpm_per_v")
        basic.add("Cell profile", self.battery_choice)
        place(basic, "series_cells", "parallel_cells")
        place(more, *(name for name in captions if name not in BASIC_FIELDS))
        layout.addLayout(rows(Disclosure("More inputs", more), self._own_files()))
        layout.addStretch(1)
        return frame

    def _own_files(self):
        """Measurements and computed drag of the user's own, each with what it replaces."""
        self.load_aircraft_polar = QPushButton("Load whole-aircraft polar…")
        self.load_aircraft_polar.setToolTip(
            "Use the drag of a whole aircraft computed in XFLR5, flow5 or VSPAERO: one to eight files of one aircraft."
        )
        self.load_aircraft_polar.clicked.connect(self.open_aircraft_polar)
        self.enter_coefficients = QPushButton("Enter drag coefficients…")
        self.enter_coefficients.setToolTip(
            "Use the drag of a whole aircraft as CD0 and K, from a paper, a wind tunnel, a glide test or an estimate."
        )
        self.enter_coefficients.clicked.connect(self.open_drag_coefficients)
        self.clear_aircraft_polar = QPushButton("Clear whole-aircraft polar")
        self.clear_aircraft_polar.setToolTip(
            "Return to the wing study's drag and the earlier parasite drag area."
        )
        self.clear_aircraft_polar.hide()
        self.clear_aircraft_polar.clicked.connect(self.remove_aircraft_polar)
        self.aircraft_note = Prose()  # it names the files and the plane
        self.aircraft_note.setVisible(False)
        self.load_propeller = QPushButton("Load UIUC propeller file…")
        self.load_propeller.clicked.connect(self.open_propeller)
        self.fit_stand = QPushButton("Fit to thrust-stand file…")
        self.fit_stand.setToolTip(
            "Fit the motor's Kv, Rm and I0 and the propeller's static CT0 and CP0 to a thrust-stand "
            "CSV with thrust, torque, rpm, voltage and current columns, recorded at full throttle."
        )
        self.fit_stand.clicked.connect(self.fit_thrust_stand)
        self.clear_fit = QPushButton("Clear fit")
        self.clear_fit.hide()
        self.clear_fit.clicked.connect(self.clear_motor_fit)
        self.fit_note = Prose()  # it names the file
        self.fit_note.setVisible(False)
        self.load_cell = QPushButton("Fit cell discharge recordings…")
        self.load_cell.setToolTip(
            "Fit a cell's loaded voltage, resistance and capacity to two to eight CSV recordings "
            "of one cell, each a discharge at its own constant current to a common cutoff."
        )
        self.load_cell.clicked.connect(self.fit_cell)
        self.own_files = Disclosure(OWN_DATA)
        for heading, *controls in (
            (
                "Drag of the whole aircraft",
                self.load_aircraft_polar,
                self.enter_coefficients,
                self.clear_aircraft_polar,
                self.aircraft_note,
            ),
            ("Propeller", self.load_propeller),
            ("Motor", self.fit_stand, self.clear_fit, self.fit_note),
            ("Battery", self.load_cell),
        ):
            self.own_files.add(Prose(heading))
            for control in controls:
                self.own_files.add(control)
        return self.own_files

    def _result_card(self):
        """The answer at one airspeed, the chart over all of them, and how each figure came about in closed rows."""
        frame, layout = card()
        self.aircraft_export = QPushButton("Export JSBSim aircraft…")
        self.aircraft_export.setToolTip(AIRCRAFT_TIP)
        self.aircraft_export.clicked.connect(self.export_jsbsim_aircraft)
        self.export = QPushButton("Export endurance CSV…")
        self.export.clicked.connect(self.export_csv)
        layout.addWidget(TitleRow("Endurance and range", self.aircraft_export, self.export))
        self.chain_speed = NumberBox()
        self.chain_speed.setDecimals(1)
        self.chain_speed.setRange(1, 60)
        self.chain_speed.setSingleStep(0.5)
        self.chain_speed.setSuffix(" m/s")
        self.chain_speed.setValue(aero.WingCase().speed_m_s)
        self.chain_speed.setKeyboardTracking(False)
        self.chain_speed.setAccessibleName("Chain table airspeed")
        self.best = QPushButton("Best endurance speed")
        self.best.clicked.connect(self.show_best)
        layout.addLayout(
            in_a_row(caption("At true airspeed", self.chain_speed), self.chain_speed, self.best)
        )
        readings = Fields(least=130)
        layout.addWidget(readings)
        self.metrics = [
            readings.add(title, label("—", "metric"))
            for title in ("Endurance", "Range", "Pack power", "Peak bay temperature")
        ]
        self.status = Notice()  # a refusal, the chain's warnings, or what a file did
        layout.addWidget(self.status)
        self.drive_warning = Notice(warning=True)
        layout.addWidget(self.drive_warning)
        self.chart = EnduranceChart()
        layout.addWidget(self.chart, 1)
        self.summary = Prose()
        layout.addWidget(self.summary)
        self.table = self._step_table()
        self.band_card = EnduranceBandCard(self)
        self.limits_note = Prose()
        self.propeller_note = Prose()  # a propeller table names its file
        self.battery_note = Prose()  # it names the files
        layout.addLayout(
            rows(
                Disclosure("Every step at this airspeed", self.table),
                self._drive_row(),
                Disclosure("Uncertainty bands", self.band_card),
                sources(
                    INTRO, self.limits_note, self.propeller_note, self.battery_note, GUIDE_NOTE
                ),
            )
        )
        return frame

    @staticmethod
    def _step_table():
        table = read_only(QTableWidget(0, len(COLUMNS)))
        table.setHorizontalHeaderLabels(COLUMNS)
        table.verticalHeader().hide()
        table.setAccessibleName("Endurance chain at the chosen airspeed")
        header = table.horizontalHeader()
        for column in range(len(COLUMNS)):
            header.setSectionResizeMode(
                column,
                QHeaderView.Stretch if column == len(COLUMNS) - 1 else QHeaderView.ResizeToContents,
            )
        return whole_rows(wrapped_rows(table))

    def _drive_row(self):
        """The motor's and the controller's limits: two devices, three settings each."""
        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(0, 0, 0, 0)
        for column, heading in enumerate(
            ("Device", "Thermal resistance", "Temperature limit", "Current limit")
        ):
            grid.addWidget(label(heading, "muted"), 0, column)
        defaults = drive_limits.DriveLimits()
        self.drive_inputs = {}
        for row, device in enumerate(("motor", "controller"), 1):
            name = device.title()
            resistance = NumberBox()
            resistance.setDecimals(2)
            resistance.setRange(0.01, 100)
            resistance.setSingleStep(0.1)
            resistance.setSuffix(" K/W")
            resistance.setValue(getattr(defaults, f"{device}_k_per_w"))
            resistance.setAccessibleName(f"{name} thermal resistance")
            resistance.setKeyboardTracking(False)
            resistance.setToolTip(
                "Assumed temperature rise per watt of loss above "
                + ("ambient air." if device == "motor" else "peak bay air temperature.")
            )
            temperature = optional_limit(
                f"{name} continuous temperature limit", " °C", 500, minimum=-100, first=60
            )
            current = optional_limit(f"{name} continuous current limit", " A", 1000, first=10)
            grid.addWidget(caption(name, resistance), row, 0)
            self.drive_inputs[f"{device}_k_per_w"] = resistance
            self.drive_inputs[f"max_{device}_c"] = temperature
            self.drive_inputs[f"max_{device}_a"] = current
            for col, field in enumerate((resistance, temperature, current), 1):
                grid.addWidget(field, row, col)
                field.valueChanged.connect(self._drive_changed)
        self.drive_summary = Prose()
        self.drive_note = Prose()
        self.drive_row = Disclosure(
            "Motor and controller limits",
            "Enter the continuous limits of one motor and one controller. Going over a limit gives a warning here and "
            "rules the airspeed out in the design sweep. Select a value and press Delete to turn its limit off.",
            body,
            self.drive_summary,
            self.drive_note,
        )
        return self.drive_row

    def drive_limits(self):
        """The per-device assumptions and optional limits, independent of the chain inputs."""
        return drive_limits.DriveLimits(
            **{
                name: optional_value(spin) if spin.specialValueText() else spin.value()
                for name, spin in self.drive_inputs.items()
            }
        )

    def set_drive_limits(self, limits):
        """Restore all six controls together, rejecting any loss of range or precision."""
        if not isinstance(limits, drive_limits.DriveLimits):
            raise ValueError("The saved motor and controller settings are invalid.")
        values = {}
        for name, spin in self.drive_inputs.items():
            value = getattr(limits, name)
            if value is None and spin.specialValueText():
                value = spin.minimum()
            elif (
                not spin.minimum() <= value <= spin.maximum()
                or (spin.specialValueText() and value == spin.minimum())
                or round(value, spin.decimals()) != value
            ):
                raise ValueError(f"The saved value of {spin.accessibleName()} cannot be displayed.")
            values[name] = value
        if limits == self.drive_limits():
            return
        for name, value in values.items():
            spin = self.drive_inputs[name]
            with QSignalBlocker(spin):
                spin.setValue(value)
        self._drive_changed()

    def _drive_changed(self):
        # A limit edit affects the design sweep but leaves the solved power and endurance intact.
        self.band_card.invalidate()
        self._show_drive_check()
        self.changed.emit()

    def _show_drive_check(self):
        if self.chain is None:
            self.drive_summary.setText(
                "Choose an airspeed the chain can evaluate to check the limits."
            )
            self.drive_warning.clear()
            self.drive_note.clear()
            return
        limits = self.drive_limits()
        check = drive_limits.evaluate(self.case(), self.chain, limits)
        self.drive_note.setText(check.note)
        self.drive_warning.setText(" ".join(check.violations))

        def reading(value, unit, maximum, decimals):
            limit = "" if maximum is None else f" (limit {maximum:.1f} {unit})"
            return f"{value:.{decimals}f} {unit}{limit}"

        lines = []
        for device in ("motor", "controller"):
            loss = getattr(check, f"{device}_loss_w")
            parts = [device.title()]
            if loss is not None:
                temperature = getattr(check, f"{device}_c")
                parts.append(f"{loss:.2f} W loss")
                parts.append(reading(temperature, "°C", getattr(limits, f"max_{device}_c"), 1))
            current = getattr(check, f"{device}_a")
            parts.append(reading(current, "A", getattr(limits, f"max_{device}_a"), 2))
            lines.append(" · ".join(parts))
        self.drive_summary.setText("\n".join(lines))

    def change_propeller(self):
        diameter = self.inputs["propeller_diameter_m"]
        propeller = self.propellers[self.propeller_choice.currentIndex()]
        with QSignalBlocker(diameter):
            if isinstance(propeller, endurance.ApcPropeller):
                if self.unlocked_diameter is None:
                    self.unlocked_diameter = diameter.value()
                diameter.setValue(propeller.diameter_m)
                diameter.setEnabled(False)
            elif self.unlocked_diameter is not None:
                diameter.setValue(
                    getattr(propeller, "stand_diameter_m", None) or self.unlocked_diameter
                )
                self.unlocked_diameter = None
                diameter.setEnabled(True)
        self.update_sweep()

    def case(self):
        return endurance.EnduranceCase(
            wing=self.wing,
            section_polar=self.section_polar,
            motor_fit=self.motor_fit,
            propeller=self.propellers[self.propeller_choice.currentIndex()],
            cell_profile=self.battery_profiles[self.battery_choice.currentIndex()],
            aircraft_polar=self.aircraft_polar,
            **{name: spin.value() for name, spin in self.inputs.items()},
        )

    def speed_m_s(self):
        return self.chain_speed.value()

    def set_wing(self, wing, section_polar=None):
        """Follow the wing study's inputs and section data. Its own airspeed, angle and mode leave the card
        unchanged."""
        wing = _flight_independent(wing)
        if wing != self.wing or section_polar is not self.section_polar:
            self.wing, self.section_polar = wing, section_polar
            self.update_sweep()

    def use_battery(self, battery):
        """Fly the chain on a battery measured in flight."""
        index = self.cell_index(battery)
        self.battery_choice.setCurrentIndex(
            self.add_cell(battery, battery.name) if index is None else index
        )

    def show_best(self):
        if self.result and self.result.best_endurance_speed_m_s is not None:
            self.chain_speed.setValue(self.result.best_endurance_speed_m_s)

    def update_sweep(self, *_):
        profile = self.battery_profiles[self.battery_choice.currentIndex()]
        self.battery_note.setText(cell_note(profile) if profile else REFERENCE_CELL_NOTE)
        plane = self.aircraft_polar
        if plane is not None:
            self.aircraft_note.setText(
                f"{plane.note(self.wing.mass_kg, self.wing.altitude_m)}\n"
                f"{POLAR_REPLACES.format(self.replaced_parasite)}"
            )
        try:
            self.result = endurance.sweep(self.case())
        except (
            OSError,
            ValueError,
        ) as exc:  # the wing or battery data could not be read, or inputs it refuses
            self.result = None
            self.chart.message = f"{NO_RESULT} {exc}"
        else:
            self.chart.message = NO_FLIGHT
        self.chart.result = self.result
        self.export.setEnabled(self.result is not None)
        self.best.setEnabled(bool(self.result and self.result.best_endurance_speed_m_s is not None))
        text = summary(self.result) if self.result else ""
        if text and plane is not None and self.result.best_endurance_speed_m_s is not None:
            text = f"{text} {plane.narrow}".rstrip()
        self.summary.setText(text)
        self.limits_note.setText(evaluated(self.result) if self.result else "")
        self.own_files.set_hint("in use" if self._uses_own_files() else "")
        propeller = (
            self.propellers[self.propeller_choice.currentIndex()] or endurance.GENERIC_PROPELLER
        )
        self.propeller_note.setText(
            propeller.label
            + (
                ". Its shape stays assumed: only the static point was measured."
                if getattr(propeller, "static_point", "")
                else ". Choose the APC reference or load a measured UIUC-format table."
                if propeller.basis == "assumed"
                else ". Interpolated in advance ratio and rpm at the measured 0.3048 m diameter."
                if isinstance(propeller, endurance.ApcPropeller)
                else ". Studio labels any loaded table measured, so load measured data.\n"
                + drive_validation.propeller(propeller).summary()
            )
        )
        self.update_chain()
        self.changed.emit()

    def _uses_own_files(self):
        """Whether anything that the user loaded, fitted or entered takes part in the chain."""
        case = self.case()
        bundled = self.battery_choice.currentIndex() <= 1  # NASA RW3 and the DMEGC fit
        return bool(
            case.aircraft_polar
            or case.motor_fit
            or isinstance(case.propeller, endurance.PropellerTable)
            or not bundled
        )

    def update_chain(self, *_):
        self.band_card.invalidate()
        speed = self.chain_speed.value()
        self.chain = None
        self.chart.speed_m_s = speed
        self.chart.update()
        self.table.setRowCount(0)
        self.status.clear()
        for metric in self.metrics:
            metric.setText("—")
        if self.result is None:
            self.status.setText(self.chart.message)
        else:
            try:
                self.chain = endurance.chain(self.case(), speed)
            except (OSError, ValueError) as exc:  # endurance.Refused among them
                hint = (
                    f" Press {self.best.text()} for {self.result.best_endurance_speed_m_s:.1f} m/s."
                    if self.best.isEnabled()
                    else ""
                )
                self.status.setText(f"{exc}{hint}")
        self._show_drive_check()
        if self.chain is None:
            return
        chain = self.chain
        self.status.setText(" ".join(chain.warnings))
        for metric, text in zip(
            self.metrics,
            (
                f"{chain.endurance_min:.1f} min",
                f"{chain.range_km:.1f} km",
                f"{chain.value('Pack power'):.1f} W",
                f"{chain.peak_bay_temperature_c:.1f} °C",
            ),
            strict=True,
        ):
            metric.setText(text)
        self.table.setRowCount(len(chain.steps))
        for row, step in enumerate(chain.steps):
            for column, text in enumerate(
                (step.name, _number(step.value), step.unit, step.basis, step.source)
            ):
                item = QTableWidgetItem(text)
                if column == 1:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                elif column == len(COLUMNS) - 1:
                    item.setToolTip(text)
                    item.setText(FILE_HASH.sub("", text))
                self.table.setItem(row, column, item)

    def open_aircraft_polar(self):
        """Read one to eight polars of one aircraft, ask for their reference values and use them."""
        unchanged = "The drag of the chain is unchanged."
        filenames, _ = QFileDialog.getOpenFileNames(
            self, "Load whole-aircraft polar", "", AIRCRAFT_POLAR_FILES
        )
        if not filenames:
            return
        files = []
        try:
            for path in map(Path, filenames):
                with path.open("rb") as handle:
                    files.append(
                        (handle.read(plane_polar.MAX_BYTES + 1), path.name)
                    )  # longer files are refused
            read = plane_polar.read_files(files)
        except OSError as exc:
            self.status.setText(
                f"{path.name} could not be read: {exc.strerror or exc}. {unchanged}"
            )
            return
        except ValueError as exc:
            self.status.setText(f"{exc} {unchanged}")
            return
        dialog = AircraftPolarDialog(read, self.wing, self)
        if dialog.exec() == QDialog.Accepted and dialog.polar is not None:
            self.apply_aircraft_polar(dialog.polar)

    def open_drag_coefficients(self):
        """Ask for the aircraft's drag as two coefficients, starting from those in use, and use it."""
        dialog = DragCoefficientsDialog(self.wing, self.aircraft_polar, self)
        if dialog.exec() == QDialog.Accepted and dialog.polar is not None:
            self.apply_aircraft_polar(dialog.polar)

    def apply_aircraft_polar(self, polar):
        """The polar's drag in place of the wing study's, with no parasite drag until some is entered."""
        parasite = self.inputs["parasite_drag_area_m2"]
        if self.aircraft_polar is None:
            self.wing_parasite_m2 = parasite.value()
        self.replaced_parasite = (
            f"Loading set Parasite drag area from {parasite.text()} to 0. "
            if parasite.value()
            else ""
        )
        self._set_aircraft_polar(polar, 0.0)
        if self.chain is None:
            self.show_best()

    def remove_aircraft_polar(self):
        """Back to the wing study's drag and the parasite drag area that loading the polar replaced."""
        if self.aircraft_polar is not None:
            self._set_aircraft_polar(None, self.wing_parasite_m2)

    def _set_aircraft_polar(self, polar, parasite_drag_area_m2):
        self.aircraft_polar = polar
        parasite = self.inputs["parasite_drag_area_m2"]
        with QSignalBlocker(parasite):
            parasite.setValue(parasite_drag_area_m2)
        parasite.setToolTip(PARASITE_TIP if polar is None else POLAR_PARASITE_TIP)
        self.clear_aircraft_polar.setVisible(polar is not None)
        self.aircraft_note.clear()
        self.aircraft_note.setVisible(polar is not None)
        if polar is not None:  # what it replaces changes the meaning of the wing's inputs
            self.own_files.set_open()
        self.update_sweep()

    def open_propeller(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, "Load UIUC propeller file", "", PROPELLER_FILES
        )
        if not filename:
            return
        path = Path(filename)
        try:
            with path.open("rb") as handle:
                raw = handle.read(
                    endurance.MAX_PROPELLER_BYTES + 1
                )  # the reader refuses anything longer
            table = endurance.read_uiuc_propeller(raw, path.name)
        except OSError as exc:
            self.status.setText(
                f"{path.name} could not be read: {exc.strerror or exc}. The propeller is unchanged."
            )
            return
        except ValueError as exc:
            self.status.setText(f"{exc} The propeller is unchanged.")
            return
        self.propeller_choice.setCurrentIndex(self.add_propeller(table))

    def add_propeller(self, table):
        """Offer a measured propeller under Propeller and return its index."""
        index = next(
            (
                i
                for i, known in enumerate(self.propellers)
                if known and known.sha256 == table.sha256
            ),
            None,
        )
        if index is None:
            self.propellers.append(table)
            self.propeller_choice.addItem(table.name)
            index = len(self.propellers) - 1
            self.propeller_choice.setItemData(index, table.label, Qt.ToolTipRole)
        return index

    def fit_thrust_stand(self):
        """Read a thrust-stand CSV through measured_import.read_csv, ask for the diameter and air, and fit."""
        filename, _ = QFileDialog.getOpenFileName(self, "Fit to thrust-stand file", "", STAND_FILES)
        if not filename:
            return
        path = Path(filename)
        try:
            with path.open("rb") as handle:
                raw = measured_import.read_limited(
                    handle, measured_import.MAX_BYTES
                )  # the reader refuses anything longer
            dataset = measured_import.read_csv(raw, path.name)
            endurance.stand_readings(
                dataset
            )  # name missing columns before asking for the conditions
        except OSError as exc:
            self.status.setText(
                f"{path.name} could not be read: {exc.strerror or exc}. The motor is unchanged."
            )
            return
        except ValueError as exc:
            self.status.setText(f"{exc} The motor is unchanged.")
            return
        dialog = ThrustStandDialog(self.inputs["propeller_diameter_m"].value(), self)
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            conditions = dialog.values()
            fit = endurance.fit_thrust_stand(dataset, *conditions)
        except ValueError as exc:
            self.status.setText(f"{exc} The motor is unchanged.")
            return
        self.apply_fit(fit, drive_validation.thrust_stand(dataset, *conditions).summary())

    def cell_index(self, profile):
        """The Cell profile entry that gives the same results as a profile, or None."""
        return next(
            (
                i
                for i, known in enumerate(self.battery_profiles)
                if known and known.fingerprint == profile.fingerprint
            ),
            None,
        )

    def add_cell(self, profile, name):
        """Offer a cell under Cell profile and return its index. The earlier choices stay, and a name that one of them
        has gets a number."""
        text, number = name, 1
        while self.battery_choice.findText(text) >= 0:
            number += 1
            text = f"{name} ({number})"
        self.battery_profiles.append(profile)
        self.battery_choice.addItem(text)
        index = len(self.battery_profiles) - 1
        self.battery_choice.setItemData(index, profile.label, Qt.ToolTipRole)
        return index

    def fit_cell(self):
        """Read discharge recordings through measured_import.read_csv, ask for their common cutoff, and fit."""
        unchanged = "The cell profile is unchanged."
        filenames, _ = QFileDialog.getOpenFileNames(
            self, "Fit cell discharge recordings", "", CELL_FILES
        )
        if not filenames:
            self.status.setText(f"No recordings were chosen. {unchanged}")
            return
        datasets = []
        for path in map(Path, filenames):
            try:
                with path.open("rb") as handle:
                    raw = measured_import.read_limited(handle, cell_profile.MAX_FILE_BYTES)
                if len(raw) > cell_profile.MAX_FILE_BYTES:
                    raise ValueError(
                        f"{path.name} is larger than {cell_profile.MAX_FILE_BYTES / 1e6:.0f} MB. Export "
                        f"the discharge alone, or record fewer samples."
                    )
                datasets.append(measured_import.read_csv(raw, path.name))
            except OSError as exc:
                self.status.setText(
                    f"{path.name} could not be read: {exc.strerror or exc}. {unchanged}"
                )
                return
            except ValueError as exc:
                self.status.setText(f"{exc} {unchanged}")
                return
        question = "Cutoff voltage under load, common to all recordings"
        cutoff = ask_number(self, "Cell cutoff", question, endurance.CUTOFF_V, 1, 5, 2, " V")
        if cutoff is None:
            self.status.setText(f"No cutoff was entered. {unchanged}")
            return
        try:
            profile = cell_profile.fit_datasets(datasets, cutoff)
        except ValueError as exc:
            self.status.setText(f"{exc} {unchanged}")
            return
        index = self.cell_index(profile)
        if index is None:
            index = self.add_cell(profile, profile.name)
        with QSignalBlocker(self.battery_choice):
            self.battery_choice.setCurrentIndex(index)
        self.update_sweep()  # also when the same recordings are chosen again, to replace an earlier refusal

    def _scaled_index(self):
        """The propeller_choice item of a fit's scaled generic propeller, or None."""
        return next(
            (
                i
                for i, known in enumerate(self.propellers)
                if isinstance(known, endurance.GenericPropeller) and known.static_point
            ),
            None,
        )

    def apply_fit(self, fit, withheld="Refit the source CSV to check withheld rows."):
        """The fit's motor in place of the assumed one, and its static point as a propeller choice. A selected UIUC
        table stays selected, so the fit then changes only the motor. The controller efficiency shows 1 and is
        disabled: the fitted Rm and I0 hold the controller's losses (endurance.controller_efficiency)."""
        if self.assumed_motor is None:
            self.assumed_motor = {name: self.inputs[name].value() for name in FIT_FIELDS}
        self.motor_fit = fit
        for name, value in zip(
            FIT_FIELDS, (fit.kv_rpm_per_v, fit.no_load_current_a, fit.resistance_ohm, 1.0)
        ):
            with QSignalBlocker(self.inputs[name]):
                self.inputs[name].setValue(value)
            self.inputs[name].setEnabled(False)
        self.inputs["controller_efficiency"].setToolTip(FITTED_CONTROLLER_TIP)
        propeller, index = fit.propeller(), self._scaled_index()
        table = isinstance(
            self.propellers[self.propeller_choice.currentIndex()],
            (endurance.PropellerTable, endurance.ApcPropeller),
        )
        with QSignalBlocker(self.propeller_choice):
            if index is None:
                self.propellers.append(propeller)
                self.propeller_choice.addItem(propeller.name)
                index = len(self.propellers) - 1
            else:
                self.propellers[index] = propeller
            self.propeller_choice.setItemData(index, propeller.label, Qt.ToolTipRole)
            if not table:
                self.propeller_choice.setCurrentIndex(index)
                with QSignalBlocker(self.inputs["propeller_diameter_m"]):
                    self.inputs["propeller_diameter_m"].setValue(fit.diameter_m)
        self.fit_note.setText(
            fit.summary()
            + (
                " The selected UIUC table stays as it is: the fit changes only the motor, and its static point is "
                "offered under Propeller."
                if table
                else " The propeller is the generic shape scaled to this static point."
            )
            + "\n"
            + withheld
        )
        self.fit_note.setVisible(True)
        self.clear_fit.setVisible(True)
        self.own_files.set_open()
        self.update_sweep()

    def clear_motor_fit(self):
        """Back to the assumed motor and generic propeller: the inputs the fit replaced are restored."""
        self.motor_fit = None
        for name, value in (self.assumed_motor or {}).items():
            with QSignalBlocker(self.inputs[name]):
                self.inputs[name].setValue(value)
        for name in FIT_FIELDS:
            self.inputs[name].setEnabled(True)
        self.inputs["controller_efficiency"].setToolTip(CONTROLLER_TIP)
        self.assumed_motor = None
        index = self._scaled_index()
        if index is not None:
            with QSignalBlocker(self.propeller_choice):
                if self.propeller_choice.currentIndex() == index:
                    self.propeller_choice.setCurrentIndex(0)
                self.propeller_choice.removeItem(index)
                del self.propellers[index]
        self.fit_note.clear()
        self.fit_note.setVisible(False)
        self.clear_fit.setVisible(False)
        self.update_sweep()

    def export_jsbsim_aircraft(self):
        """Write the design at the chosen airspeed as a JSBSim aircraft (5.3). A design that cannot become one is
        refused before the file dialog opens."""
        speed = self.chain_speed.value()
        try:
            aircraft = jsbsim_airframe.bundle(jsbsim_airframe.Design(self.case(), speed))
        except (OSError, ValueError) as exc:  # jsbsim_airframe.Refused among them
            self.status.setText(f"Not exported to JSBSim. {exc}")
            return
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export JSBSim aircraft", "studio-electric-jsbsim.zip", "ZIP archives (*.zip)"
        )
        if not filename:
            return
        name = Path(filename).name
        try:
            with atomic_write(filename) as output:
                output.write(aircraft)
        except OSError as exc:
            self.status.setText(f"{name} could not be saved. {exc}")
        else:
            self.status.setText(
                f"Saved {name}, a JSBSim aircraft that cruises at {speed:.1f} m/s. Its tail, control surfaces and "
                "inertia are assumed."
            )

    def export_csv(self):
        if self.result is None:
            return
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export endurance CSV", "endurance-sweep.csv", "CSV (*.csv)"
        )
        if not filename:
            return
        payload = endurance.sweep_csv(self.case(), self.result, limits=self.drive_limits()).encode(
            "utf-8"
        )
        output = QSaveFile(filename)
        if (
            not output.open(QIODevice.WriteOnly)
            or output.write(payload) != len(payload)
            or not output.commit()
        ):
            self.status.setText(f"Export failed. {output.errorString()}")
