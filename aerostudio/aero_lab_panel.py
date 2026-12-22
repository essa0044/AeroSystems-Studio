"""Student wind-tunnel workspace for the Eppler E387 section."""

import csv
import io
from dataclasses import asdict
from functools import lru_cache
from math import degrees, pi

from PySide6.QtCore import QIODevice, QPointF, QRectF, QSaveFile, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import __version__, aero_lab as aero, charts, polar_import
from .aero_experiment_panel import ExperimentBar
from .design_sweep_panel import DesignSweepCard
from .design_search_panel import DesignSearchCard
from .endurance_panel import EnduranceCard
from .flight_power_panel import FlightPowerCard
from .number_box import NumberBox
from .page import (
    OWN_DATA,
    Columns,
    Disclosure,
    Fields,
    Notice,
    Prose,
    Steps,
    TitleRow,
    fit_window,
    in_a_row,
    read_only,
    rows,
    sources,
    usable,
)
from .theme import CHART, CHART_AMBER, CHART_GREY, CHART_LIMIT, CHART_SHADE, CHART_TEAL, card, label
from .theme import caption as caption_for  # the field loop below names its captions "caption"

STEEP_FILL = QColor(*CHART_SHADE)  # translucent coral over angles that cannot be interpolated
ROOT_LIMIT_COLOR = QColor(
    CHART_LIMIT
)  # dashed line at the highest wing CL with the root inside the data
IMPORTED_COLOR = (
    "#6a4fb0"  # violet dashed line: an imported XFOIL or XFLR5 polar, computed, not measured
)
Y_TITLES = {"cl": "Lift coefficient, cl", "cd": "Profile drag coefficient, cd"}  # dimensionless
OUTSIDE_MESSAGE = "Choose a condition inside the measured envelope."
NO_DATA_MESSAGE = "The wind-tunnel data could not be loaded."
HOLDOUT_RE, HOLDOUT_ALPHA_DEG = (
    199604,
    4.15,
)  # the bundled run left out of the inspector's hold-out check
SA7035_HOLDOUT_RE, SA7035_HOLDOUT_ALPHA_DEG = 150_142, 3.81


@lru_cache(maxsize=1)
def holdout_check():
    """The measured section point and the one interpolated with its run left out (review finding ENG-TEST-1)."""
    others = tuple(run for run in aero.tunnel_runs() if run.reynolds != HOLDOUT_RE)
    measured = aero.section_point(aero.polar_curve(HOLDOUT_RE)[0], HOLDOUT_ALPHA_DEG)
    held_out = aero.section_point(aero.polar_curve(HOLDOUT_RE, others)[0], HOLDOUT_ALPHA_DEG)
    return measured, held_out


def _signed_percent(value):
    return f"{value:+.1f} %".replace("-", "\u2212")


class PolarPlot(QWidget):
    picked_angle = Signal(float)

    def __init__(self):
        super().__init__()
        self.result = None
        self.outside = None  # an aero.OutsideData whose measured polar stays in view (review finding ENG-AERO-6)
        self.empty_message = OUTSIDE_MESSAGE  # shown while there is nothing to draw
        self.imported = (
            None  # a polar_import.ImportedPolar drawn over the measured polar (roadmap 4.3)
        )
        self.field = "cl"
        self.setMinimumSize(250, 195)
        self.setAccessibleName("Wind-tunnel coefficient versus effective angle")
        self.setToolTip("Click the chart to evaluate an effective angle.")

    def sizeHint(self):
        return QSize(560, 330)

    def axis_titles(self):
        return "Effective section angle (°)", Y_TITLES[self.field]

    def shown(self):
        """The solved result, or the polar kept in view beside a request outside the data, or None."""
        return self.result if self.result is not None else self.outside

    def measured(self):
        """Points of the bracketing wind-tunnel runs inside the curve's angles."""
        shown = self.shown()
        lo, hi = shown.curve[0].alpha_deg, shown.curve[-1].alpha_deg
        return [v for run in shown.bracket for v in run.points if lo <= v.alpha_deg <= hi]

    def angle_range(self):
        """The curve's angles, widened with a little room to show a requested angle outside them, and to
        the angles of an imported polar."""
        curve = self.shown().curve
        lo, hi = curve[0].alpha_deg, curve[-1].alpha_deg
        alpha = None if self.outside is None or self.result is not None else self.outside.alpha_deg
        if alpha is not None and not lo <= alpha <= hi:
            room = 0.04 * (max(hi, alpha) - min(lo, alpha))
            lo, hi = min(lo, alpha - room), max(hi, alpha + room)
        if self.imported is not None:
            lo, hi = (
                min(lo, self.imported.alpha_range_deg[0]),
                max(hi, self.imported.alpha_range_deg[1]),
            )
        return lo, hi

    def axes(self):
        """The curve's angles across, and up from zero or below to the curve and measured points.

        Drag coefficients are never negative, so the drag axis starts at zero (review finding ENG-AERO-6).
        """
        x_title, y_title = self.axis_titles()
        shown = self.shown()
        if shown is None:
            return charts.Axis(0.0, 1.0, x_title), charts.Axis(0.0, 1.0, y_title)
        imported = self.imported.points if self.imported is not None else ()
        values = [
            getattr(point, self.field) for point in (*shown.curve, *self.measured(), *imported)
        ]
        lo, hi = charts.padded(min(0, min(values)), max(values), 0.07, minimum=0.001)
        if self.field == "cd":
            lo = 0.0
        return charts.Axis(*self.angle_range(), x_title), charts.Axis(lo, hi, y_title)

    def note(self):
        """Why the requested point has no estimate, for the rows above the plot; empty when it has one."""
        o = self.outside if self.result is None else None
        if o is None:
            return ""
        if o.polar is not None and o.reynolds_outside:
            low, high = o.reynolds_range
            return (
                f"Re {o.reynolds:,.0f} is outside the imported polar's Re {o.polar.reynolds:,.0f} ± "
                f"{aero.POLAR_REYNOLDS_TOLERANCE:.0%}, {low:,.0f} to {high:,.0f}. The polar is shown, not used."
            )
        if o.polar is not None:
            return (
                f"Requested {o.alpha_deg:.2f}° is outside the imported polar's angles: "
                f"{o.curve[0].alpha_deg:g}° to {o.curve[-1].alpha_deg:g}°."
            )
        if o.reynolds_outside:
            low, high = o.reynolds_range
            return (
                f"Re {o.reynolds:,.0f} is outside the measured runs, Re {low:,} to {high:,}. "
                f"The nearest run, Re {o.bracket[0].reynolds:,}, is shown."
            )
        return (
            f"Requested {o.alpha_deg:.2f}° is outside the measured angles at Re {o.reynolds:,.0f}: "
            f"{o.curve[0].alpha_deg:g}° to {o.curve[-1].alpha_deg:g}°."
        )

    def note_rows(self, metrics):
        """Rows of text the note takes above the plot at this width: none, or one to three."""
        note = self.note()
        if not note:
            return 0
        width = max(1.0, self.width() - 2 * charts.PAD)
        height = metrics.boundingRect(QRectF(0, 0, width, 1e6), Qt.TextWordWrap, note).height()
        return max(1, min(3, round(height / metrics.lineSpacing())))

    def legend_entries(self):
        """The marks of a drawn chart in a few words each. Sources and method explains them in full."""
        shown = self.shown()
        nearest_run = self.result is None and shown.reynolds_outside and shown.polar is None
        entries = []
        if self.result is not None:
            entries.append(("point", "This wing"))
        if shown.polar is not None:
            entries.append(("curve", f"Imported polar, Re {shown.polar.reynolds:,.0f}"))
        elif not nearest_run:
            entries.append(("curve", f"Interpolated, Re {shown.reynolds:,.0f}"))
        for kind, run in zip(("run", "second"), dict.fromkeys(shown.bracket)):
            entries.append((kind, f"Measured, Re {run.reynolds:,}"))
        if self.result is not None and self.field == "cl":
            entries.append(("limit", "Highest lift with data"))
        if shown.steep_ranges:
            entries.append(("steep", "Changes too fast to interpolate"))
        if self.imported is not None and shown.polar is None:
            entries.append(("imported", f"{self.imported.tool}, computed"))
        return entries

    def legend_rows(self, metrics):
        width = charts.text_row(QRectF(self.rect()), metrics, 1).width()
        return charts.legend_rows(self.legend_entries(), metrics, width)

    def rows(self, metrics):
        """Rows of text above the plot: the note's, then the legend's."""
        return self.note_rows(metrics) + (len(self.legend_rows(metrics)) if self.shown() else 0)

    def area(self):
        metrics = charts.metrics(self)
        return charts.plot_rect(QRectF(self.rect()), metrics, self.axes()[1], self.rows(metrics))

    def _symbol(self, painter, kind, at):
        """One legend symbol, drawn as the chart draws its mark."""
        across = QPointF(12, 0)
        painter.setBrush(Qt.NoBrush)
        if kind == "steep":
            painter.fillRect(QRectF(at.x() - 12, at.y() - 5, 24, 10), STEEP_FILL)
        elif kind in ("run", "second"):
            color = CHART_AMBER if kind == "run" else CHART_GREY
            painter.setPen(QPen(QColor(color), 1.4))
            painter.drawEllipse(at, 3.0, 3.0)
        elif kind == "point":
            painter.setBrush(Qt.white)
            painter.setPen(QPen(QColor(CHART.title), 2))
            painter.drawEllipse(at, 5, 5)
        else:
            painter.setPen(
                {
                    "curve": QPen(QColor(CHART_TEAL), 2.4),
                    "limit": QPen(ROOT_LIMIT_COLOR, 1.4, Qt.DashLine),
                    "imported": QPen(QColor(IMPORTED_COLOR), 1.8, Qt.DashLine),
                }[kind]
            )
            painter.drawLine(at - across, at + across)

    def mousePressEvent(self, event):
        shown = self.shown()
        if (
            shown is not None
            and event.button() == Qt.LeftButton
            and self.area().contains(event.position())
        ):
            area, (lo, hi) = self.area(), self.angle_range()
            angle = lo + (hi - lo) * (event.position().x() - area.left()) / area.width()
            # A click beyond the measured angles picks the nearest of them.
            self.picked_angle.emit(
                min(max(angle, shown.curve[0].alpha_deg), shown.curve[-1].alpha_deg)
            )
        super().mousePressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            metrics = charts.begin(p, self)
            r = self.shown()
            if r is None:
                charts.draw_message(p, QRectF(self.rect()), self.empty_message)
                return
            frame = charts.fit(QRectF(self.rect()), self.area(), *self.axes())
            bounds = frame.rect
            charts.draw_axes(p, frame, metrics)

            def project(point):
                return frame.point(point.alpha_deg, getattr(point, self.field))

            lo, hi = frame.x.lo, frame.x.hi
            first, last = r.curve[0].alpha_deg, r.curve[-1].alpha_deg
            for run, color in zip(dict.fromkeys(r.bracket), (CHART_AMBER, CHART_GREY)):
                p.setPen(QPen(QColor(color), 1.4))
                p.setBrush(Qt.NoBrush)
                for point in run.points:
                    if first <= point.alpha_deg <= last:
                        p.drawEllipse(project(point), 3.0, 3.0)
            for (
                start,
                end,
            ) in r.steep_ranges:  # unreliable interpolation (review finding ENG-AERO-3)
                left, right = frame.px(start), frame.px(end)
                p.fillRect(QRectF(left, bounds.top(), right - left, bounds.height()), STEEP_FILL)
            if self.result is not None and self.field == "cl":
                # the highest wing CL that keeps the root inside the data (ENG-AERO-4)
                p.setPen(QPen(ROOT_LIMIT_COLOR, 1.4, Qt.DashLine))
                p.drawLine(frame.point(lo, r.usable_cl), frame.point(hi, r.usable_cl))
            path = QPainterPath(project(r.curve[0]))
            for point in r.curve[1:]:
                path.lineTo(project(point))
            # a measured run, not a polar at this Re
            nearest_run = self.result is None and r.reynolds_outside and r.polar is None
            p.setPen(
                QPen(QColor(CHART_AMBER), 1.4) if nearest_run else QPen(QColor(CHART_TEAL), 2.4)
            )
            p.drawPath(path)
            if self.imported is not None:  # a computed polar, in its own style (roadmap 4.3)
                overlay = QPainterPath(project(self.imported.points[0]))
                for point in self.imported.points[1:]:
                    overlay.lineTo(project(point))
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(IMPORTED_COLOR), 1.8, Qt.DashLine))
                p.drawPath(overlay)
            notes = self.note_rows(metrics)
            charts.draw_legend(
                p,
                QRectF(self.rect()),
                metrics,
                self.legend_rows(metrics),
                lambda kind, at: self._symbol(p, kind, at),
                first=notes + 1,
            )
            if self.result is not None:
                loc = project(r.operating_point)
                p.setBrush(Qt.white)
                p.setPen(QPen(QColor(CHART.title), 2))
                p.drawEllipse(loc, 5, 5)
                return
            # The requested point is outside the data: mark its angle, evaluate nothing, and say why.
            if r.alpha_deg is not None:
                p.setPen(QPen(QColor(CHART.title), 1.4, Qt.DashLine))
                x = frame.px(r.alpha_deg)
                p.drawLine(QPointF(x, bounds.top()), QPointF(x, bounds.bottom()))
            top, bottom = (charts.text_row(QRectF(self.rect()), metrics, row) for row in (1, notes))
            p.setPen(QColor(CHART.title))
            p.drawText(
                QRectF(top.left(), top.top(), top.width(), bottom.bottom() - top.top()),
                Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap,
                self.note(),
            )
        finally:
            p.end()


FIELDS = [
    ("altitude_m", "Geopotential altitude", 0, 11000, 0, 250, " m"),
    ("speed_m_s", "True airspeed", 1, 120, 2, 1, " m/s"),
    ("effective_alpha_deg", "Effective section angle", -10, 18, 2, 0.25, " °"),
    ("chord_m", "Wing chord", 0.02, 2, 3, 0.01, " m"),
    ("area_m2", "Wing planform area", 0.01, 20, 3, 0.05, " m²"),
    ("mass_kg", "Supported mass", 0.01, 100, 2, 0.25, " kg"),
    ("span_efficiency", "Span efficiency", 0.50, 1, 2, 0.01, ""),
]


class AeroLabPanel(QWidget):
    """Four steps for one aircraft: its wing, its endurance, a better design and a test against flights."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.result = None
        self.inputs = {}
        self.defaults = aero.WingCase()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.steps = Steps()
        outer.addWidget(self.steps)
        wing = self.steps.add_step("Wing", "Lift and drag of the wing, from wind-tunnel data.")
        wing.addWidget(Columns(self._wing_inputs(), self._wing_result()), 1)
        self.endurance = EnduranceCard(self.case())  # it follows the wing in update_case()
        self.steps.add_step("Endurance", "How long and how far the aircraft flies.").addWidget(
            self.endurance, 1
        )
        optimise = self.steps.add_step("Optimise", "Compare designs and find the best one.")
        self.design_sweep = DesignSweepCard(self.endurance)  # it varies the chain's inputs
        optimise.addWidget(self.design_sweep)
        self.design_search = DesignSearchCard(self.endurance, self.design_sweep)
        optimise.addWidget(self.design_search)
        optimise.addStretch(1)
        self.flight_power = FlightPowerCard(self.endurance)  # it follows the chain's inputs
        self.steps.add_step(
            "Flight test", "Compare the prediction with the power measured in flight."
        ).addWidget(self.flight_power, 1)
        for spin in self.inputs.values():
            spin.valueChanged.connect(self.update_case)
        self.mode.currentIndexChanged.connect(self.update_case)
        self.channel.currentIndexChanged.connect(self.update_case)
        self.section.currentIndexChanged.connect(self.update_case)
        self.update_case()
        self.experiment = ExperimentBar(self)

    def _wing_inputs(self):
        frame, layout = card()
        self.wing_card = layout  # an imported OpenVSP reference adds a row
        reset = QPushButton("Reset")
        reset.setToolTip("Put every wing input back to its first value.")
        reset.clicked.connect(self.reset)
        layout.addWidget(TitleRow("Eppler E387 wing study", reset))
        self.mode = QComboBox()
        self.mode.addItems(["Evaluate an angle", "Solve for level lift"])
        self.mode.setAccessibleName("Wing study mode")
        fields = Fields(least=172)  # the width of the longer mode
        layout.addWidget(fields)
        fields.add("Mode", self.mode)
        rare = Fields(least=110)  # few studies change these
        for name, caption, lo, hi, precision, step, unit in FIELDS:
            spin = NumberBox()
            spin.setDecimals(precision)
            spin.setRange(lo, hi)
            spin.setSingleStep(step)
            spin.setSuffix(unit)
            spin.setValue(getattr(self.defaults, name))
            spin.setKeyboardTracking(False)
            spin.setAccessibleName(caption)
            place = rare if name in ("altitude_m", "span_efficiency") else fields
            self.inputs[name] = place.add(caption, spin)
        layout.addWidget(Disclosure("Altitude and span efficiency", rare))
        # The section data of the study and the endurance chain, shown while a polar is imported (roadmap 4.1, 4.3).
        self.section = QComboBox()
        self.section.addItems([aero.TUNNEL_SECTION, aero.IMPORTED_SECTION])
        self.section.setAccessibleName("Section data")
        self.section.setToolTip(
            "The section polar the wing study and the endurance chain use. An imported polar is "
            f"computed, not measured, and is used within ±{aero.POLAR_REYNOLDS_TOLERANCE:.0%} of "
            "its Reynolds number."
        )
        self.section.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.section.setMinimumContentsLength(12)  # the choice must not widen the page
        self.section_caption = caption_for("Section data", self.section)
        for widget in (self.section_caption, self.section):
            widget.setVisible(False)
            layout.addWidget(widget)
        layout.addStretch(1)
        return frame

    def _wing_result(self):
        frame, layout = card()
        self.polar_title = label("Measured section polar", "section")
        self.channel = QComboBox()
        self.channel.addItems(["Lift coefficient", "Profile drag coefficient"])
        self.channel.setAccessibleName("Polar coefficient")
        self.export = QPushButton("Export polar CSV…")
        self.export.clicked.connect(self.export_curve)
        layout.addWidget(TitleRow(self.polar_title, self.channel, self.export))
        readings = Fields(least=105, most=5)
        layout.addWidget(readings)
        self.metrics = [
            readings.add(title, label("—", "metric"))
            for title in (
                "Wing lift",
                "Wing drag",
                "Lift minus weight",
                "Wing lift / drag",
                "Speed margin",
            )
        ]
        self.metrics[-1].setToolTip(
            "Speed over the lowest level-lift speed for this mass at which the root "
            "section stays inside the lift data. Below 1, level flight is not supported."
        )
        self.condition = Notice(warning=True)  # why there is no estimate, or what weakens it
        layout.addWidget(self.condition)
        self.plot = PolarPlot()
        self.plot.picked_angle.connect(self.pick_angle)
        layout.addWidget(self.plot, 1)
        self.comparison_summary = ""
        self.comparison = Prose()  # computed against measured, while a polar is imported
        self.comparison.setVisible(False)
        layout.addWidget(self.comparison)
        layout.addLayout(rows(self._own_polar(), self._wing_sources()))
        return frame

    def _own_polar(self):
        self.import_polar = QPushButton("Import polar…")  # roadmap 4.3; docs/polar-imports.md
        self.import_polar.setToolTip(
            "Overlay an XFOIL, XFLR5, flow5 or Studio NeuralFoil bridge polar, computed, "
            "on the measured polar and compare them."
        )
        self.import_polar.clicked.connect(self.import_computed_polar)
        self.clear_polar = QPushButton("Clear polar")
        usable(self.clear_polar, False)
        self.clear_polar.clicked.connect(self.clear_computed_polar)
        return Disclosure(
            OWN_DATA,
            "Compare a computed polar from XFOIL, XFLR5, flow5 or NeuralFoil with the measurements, then fly on it.",
            in_a_row(self.import_polar, self.clear_polar),
        )

    def _wing_sources(self):
        """The evidence behind the study: its measurements, how to read the chart, and every equation and limit."""
        self.credit = Prose(
            "Wind-tunnel measurements produced by the UIUC Low-Speed Airfoil Test Program · Volume 3 · Clean E387 (C)"
        )
        self.tunnel_data = QPushButton("Tunnel data…")
        self.tunnel_data.clicked.connect(self.show_measurements)
        self.legend = Prose()
        self.legend_base = ""  # the measured polar's legend, before an imported polar's entry
        self.flow = Prose()
        self.notes = QLabel()
        self.notes.setWordWrap(True)
        self.notes.setOpenExternalLinks(True)
        row = sources(self.credit, in_a_row(self.tunnel_data), self.legend, self.flow, self.notes)
        self.inspector = row.toggle
        return row

    def stop_work(self):
        self.endurance.band_card.cancel()
        if self.design_search.running:
            self.design_search.cancel()

    def reset(self):
        # Leave level-lift mode first and restore every input before solving once; otherwise each
        # restored input re-solves in level-lift mode and overwrites the restored angle of attack.
        with QSignalBlocker(self.mode):
            self.mode.setCurrentIndex(0)
        with QSignalBlocker(self.section):  # the measured study: the tunnel data
            self.section.setCurrentIndex(0)
        for name, spin in self.inputs.items():
            with QSignalBlocker(spin):
                spin.setValue(getattr(self.defaults, name))
        self.update_case()

    def section_polar(self):
        """The imported polar when Section data chooses it, else None for the tunnel data."""
        return self.plot.imported if self.section.currentIndex() == 1 else None

    def case(self):
        return aero.WingCase(
            **{name: spin.value() for name, spin in self.inputs.items()},
            balance_lift=self.mode.currentIndex() == 1,
        )

    def pick_angle(self, angle):
        self.mode.setCurrentIndex(0)
        self.inputs["effective_alpha_deg"].setValue(angle)

    def show_measurements(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("UIUC wind-tunnel measurements")
        dialog.resize(600, 510)
        fit_window(dialog)
        layout = QVBoxLayout(dialog)
        airfoil = QComboBox()
        airfoil.addItems(["Clean Eppler E387 (C)", "Clean SA7035"])
        airfoil.setAccessibleName("Wind-tunnel airfoil")
        layout.addWidget(caption_for("&Airfoil to inspect", airfoil))
        layout.addWidget(airfoil)
        combo = QComboBox()
        combo.setAccessibleName("Tunnel Reynolds number")
        layout.addWidget(caption_for("&Run", combo))
        layout.addWidget(combo)
        problem = Notice(warning=True)
        problem.setObjectName("tunnelProblem")
        layout.addWidget(problem)
        table = QTableWidget(0, 3)
        table.setAccessibleName("Measured airfoil coefficients")
        table.setHorizontalHeaderLabels(
            ["Section angle (°)", "Lift coefficient", "Mean drag coefficient"]
        )
        table.verticalHeader().hide()
        read_only(table)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        layout.addWidget(table, 1)
        credit, validation = Prose(), Prose()
        validation.setObjectName("tunnelHoldout")
        source = QLabel()
        source.setOpenExternalLinks(True)
        source.setTextInteractionFlags(Qt.TextBrowserInteraction)
        source.setWordWrap(True)
        layout.addWidget(sources(credit, source, validation))
        runs = ()

        def display(index):
            if index < 0:
                table.setRowCount(0)
                return
            points = runs[index].points
            table.setRowCount(len(points))
            for i, point in enumerate(points):
                for j, v in enumerate(
                    (f"{point.alpha_deg:.2f}", f"{point.cl:.3f}", f"{point.cd:.4f}")
                ):
                    table.setItem(i, j, QTableWidgetItem(v))

        def select_airfoil(index):
            nonlocal runs
            if index == 0:
                path, builder = aero.DATA_FILE, "J. Robertson"
                reynolds, alpha = HOLDOUT_RE, HOLDOUT_ALPHA_DEG
                url = aero.DATA_URL
                initial_re = self.result.reynolds if self.result else reynolds
            else:
                path, builder = aero.SA7035_FILE, "M. Allen"
                reynolds, alpha = SA7035_HOLDOUT_RE, SA7035_HOLDOUT_ALPHA_DEG
                url = "https://m-selig.ae.illinois.edu/pd/pub/lsat/vol3/SA7035.DRG"
                initial_re = reynolds
            credit.setText(
                f"UIUC Low-Speed Airfoil Test Program · Volume 3 · Model built by {builder}"
            )
            source.setText(
                f'<a href="{url}">{path.name} source</a> · '
                f'<a href="{aero.DATA_URL}">UIUC distribution terms</a>'
            )
            try:
                runs = aero.read_tunnel_runs(path)
                measured, predicted = aero.holdout_points(runs, reynolds, alpha)
            except (OSError, ValueError) as error:
                runs = ()
                problem.setText(f"{NO_DATA_MESSAGE} {error}")
                validation.clear()
            else:
                problem.clear()
                validation.setText(
                    f"To test how Studio interpolates between runs, it left out the run at Re {reynolds:,} and "
                    f"predicted it at {alpha:g}°. Lift coefficient {measured.cl:.3f} measured, "
                    f"{predicted.cl:.5f} predicted "
                    f"({_signed_percent(100 * (predicted.cl / measured.cl - 1))}). "
                    f"Drag coefficient {measured.cd:.4f} measured, {predicted.cd:.5f} predicted "
                    f"({_signed_percent(100 * (predicted.cd / measured.cd - 1))})."
                    "\nWhat you choose here changes nothing in the wing study or the endurance chain."
                )
            with QSignalBlocker(combo):
                combo.clear()
                for run in runs:
                    combo.addItem(f"Re {run.reynolds:,}")
                if runs:
                    combo.setCurrentIndex(
                        min(range(len(runs)), key=lambda i: abs(runs[i].reynolds - initial_re))
                    )
            combo.setEnabled(bool(runs))
            display(combo.currentIndex())

        combo.currentIndexChanged.connect(display)
        airfoil.currentIndexChanged.connect(select_airfoil)
        select_airfoil(airfoil.currentIndex())
        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.rejected.connect(dialog.reject)
        layout.addWidget(close)
        dialog.exec()

    def clear_result(self, condition, legend, notes, empty_message=OUTSIDE_MESSAGE, outside=None):
        """Show no estimate: dashes for the readings, no export, and the reason. With outside, an
        aero.OutsideData, the plot keeps its measured polar in view and marks the requested point."""
        self.result = self.plot.result = None
        self.plot.outside = outside
        self.plot.empty_message = empty_message
        self.plot.update()
        usable(self.export, False)
        for metric in self.metrics:
            metric.setText("—")
        self.condition.setText(condition)
        self.flow.clear()
        self.set_legend(legend)
        self.notes.setText(notes)

    def set_legend(self, text):
        """The measured polar's legend, then the entry of an imported polar drawn over it."""
        self.legend_base = text
        if self.plot.imported is not None:
            text += f"\nViolet dashed line: {self.plot.imported.legend()}"
        self.legend.setText(text)

    def import_computed_polar(self):
        """Overlay an XFOIL or XFLR5 polar and compare it with the measured polar at its Reynolds number.

        The study and the endurance card keep the tunnel data until Section data, shown from now on, chooses the polar.
        """
        filename, _ = QFileDialog.getOpenFileName(
            self, "Import polar", "", "Polar files (*.txt *.dat *.pol *.json);;All files (*)"
        )
        if not filename:
            return
        try:
            polar = polar_import.load_polar(filename)
        except (OSError, ValueError) as exc:  # an earlier polar and its comparison stay
            kept = f"\n{self.comparison_summary}" if self.plot.imported is not None else ""
            self.comparison.setText(f"The polar was not imported. {exc}{kept}")
            self.comparison.setVisible(True)
            return
        self.apply_computed_polar(polar)

    def apply_computed_polar(self, polar):
        """Show an imported section, either from the importer or a saved experiment."""
        try:
            summary = polar_import.comparison_text(polar, polar_import.compare_with_tunnel(polar))
        except (OSError, ValueError) as exc:  # the tunnel data could not be loaded
            summary = f"The polar cannot be compared with the tunnel data. {exc}"
        self.plot.imported = polar
        self.comparison_summary = summary
        self.comparison.setText(summary)
        self.comparison.setVisible(True)
        usable(self.clear_polar, True)
        for widget in (self.section_caption, self.section):
            widget.setVisible(True)
        if (
            self.section_polar() is not None
        ):  # the study already uses an imported polar: solve with the new one
            self.update_case()
            return
        self.set_legend(self.legend_base)
        self.plot.update()

    def clear_computed_polar(self):
        in_use = self.section_polar() is not None
        self.plot.imported = None
        self.comparison_summary = ""
        self.comparison.clear()
        self.comparison.setVisible(False)
        usable(self.clear_polar, False)
        with QSignalBlocker(self.section):
            self.section.setCurrentIndex(0)
        for widget in (self.section_caption, self.section):
            widget.setVisible(False)
        if in_use:  # back to the tunnel data
            self.update_case()
            return
        self.set_legend(self.legend_base)
        self.plot.update()

    def outside_legend(self, outside):
        """What the polar shows beside a requested point outside the data (review finding ENG-AERO-6)."""
        marker = (
            ""
            if outside.alpha_deg is None
            else f" · Dashed line at the requested {outside.alpha_deg:.2f}°"
        )
        if marker and not outside.reynolds_outside:
            marker += ", outside the measured angles, so nothing is evaluated there"
        shaded = (
            " Shaded angles: lift or drag changes too fast between neighbouring angles to interpolate."
            if outside.steep_ranges
            else ""
        )
        if outside.polar is not None:
            polar = outside.polar
            return (
                f"Teal line: the imported polar, {polar.tool} {polar.tool_version} at Re {polar.reynolds:,.0f}, "
                f"computed, not measured{marker}.{shaded}"
            )
        if outside.reynolds_outside:
            return (
                f"Amber line and circles: the nearest measured run, Re {outside.bracket[0].reynolds:,}{marker}. "
                f"No polar is interpolated outside the runs.{shaded}"
            )
        a, b = outside.bracket
        measurement = (
            f"Measured run {a.reynolds:,} (amber circles)."
            if a == b
            else f"Measured runs {a.reynolds:,} (amber circles) and {b.reynolds:,} (gray circles)."
        )
        return f"Teal line at Re {outside.reynolds:,.0f}{marker} · {measurement}{shaded}"

    def update_case(self, *_):
        case, polar = self.case(), self.section_polar()
        self.endurance.set_wing(case, polar)
        self.polar_title.setText(
            "Measured section polar" if polar is None else "Imported section polar (computed)"
        )
        self.inputs["effective_alpha_deg"].setEnabled(not case.balance_lift)
        self.plot.field = "cl" if self.channel.currentIndex() == 0 else "cd"
        refs = (
            f'<a href="{aero.DATA_URL}">UIUC source data and distribution terms</a> · '
            f'<a href="{aero.ATMOS_URL}">1976 U.S. Standard Atmosphere</a> · '
            '<a href="https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/induced-drag-coefficient/">NASA induced drag</a>'
        )
        try:  # a missing or malformed data file leaves the lab unavailable, not Studio (review finding ENG-AERO-7)
            aero.tunnel_runs()
        except (OSError, ValueError) as exc:
            self.clear_result(
                f"The E387 wind-tunnel data could not be loaded, so the wing study cannot run. {exc}",
                f"The lab reads the UIUC measurements from {aero.DATA_FILE.name} in Studio's "
                "aerostudio/data/uiuc_e387 folder. Restore that file from a Studio release.",
                refs,
                NO_DATA_MESSAGE,
            )
            self.tunnel_data.setEnabled(False)
            return
        self.tunnel_data.setEnabled(True)
        try:
            r = aero.solve(case, polar)
        except ValueError as exc:
            coverage = (
                "E387 test coverage spans Reynolds numbers 59,885–458,992. "
                "Reset restores a measured-domain study."
            )
            if polar is not None:
                coverage = (
                    f"The imported polar is used from Re {polar.reynolds * (1 - aero.POLAR_REYNOLDS_TOLERANCE):,.0f} "
                    f"to {polar.reynolds * (1 + aero.POLAR_REYNOLDS_TOLERANCE):,.0f} and inside its angles. "
                    "Choose the tunnel data under Section data, or Reset, for the measured study."
                )
            outside = exc if isinstance(exc, aero.OutsideData) else None
            self.clear_result(
                str(exc),
                coverage if outside is None else self.outside_legend(outside) + " " + coverage,
                "Measurements support interpolation only inside their overlapping angle ranges.<br>"
                + refs,
                outside=outside,
            )
            return
        self.result = self.plot.result = r
        self.plot.outside = None
        self.plot.update()
        usable(self.export, True)
        if polar is None:
            a, b = r.bracket
            measurement = (
                f"Measured run {a.reynolds:,} (amber circles)."
                if a == b
                else f"Measured runs {a.reynolds:,} (amber circles) and {b.reynolds:,} (gray circles)."
            )
        else:
            measurement = (
                f"Teal line: the imported polar, {polar.tool} {polar.tool_version} at Re "
                f"{polar.reynolds:,.0f}, computed, not measured; no tunnel data are used."
            )
        shaded = (
            " Shaded angles: lift or drag changes too fast between neighbouring angles to interpolate."
            if r.steep_ranges
            else ""
        )
        if self.plot.field == "cl":
            shaded += " Dashed line: the highest wing lift coefficient that keeps the root section inside the data."
        self.set_legend(
            f"Teal line at Re {r.reynolds:,.0f} · White point at {r.operating_point.alpha_deg:.2f}° · "
            + measurement
            + shaded
        )
        drag = r.profile_drag_n + r.induced_drag_n
        for metric, value in zip(
            self.metrics,
            (
                f"{r.lift_n:.1f} N",
                f"{drag:.2f} N",
                f"{r.lift_n - r.weight_n:+.1f} N",
                f"{r.lift_n / drag:.1f}",
                f"{r.speed_margin:.2f}",
            ),
        ):
            metric.setText(value)
        warning = ""
        if r.steep_range:
            start, end = r.steep_range
            warning = (
                f"Unmeasured regime change: {r.operating_point.alpha_deg:.2f}° lies between the measured angles "
                f"{start:g}° and {end:g}°, where lift or drag changes too fast to interpolate. At low Reynolds "
                "numbers a laminar separation bubble can collapse there, and the real value may depend on "
                "whether the angle is rising or falling.\n"
            )
        if r.root_beyond_data:
            warning += (
                f"Root beyond the data: on this rectangular wing the root section runs "
                f"{r.loading.root_cl_ratio:.3f} times the wing CL, at cl {r.root_cl:.3f}, above the highest lift "
                f"coefficient in the data at this Reynolds number, {r.cl_max_data:.3f}. The root may be stalled, "
                "so the measurements do not support this wing lift.\n"
            )
        self.condition.setText(warning.rstrip())
        self.flow.setText(
            f"Air density {r.atmosphere.density_kg_m3:.4f} kg/m³ · Dynamic pressure {r.q_pa:.1f} Pa · "
            f"Mach {r.mach:.3f} · Aspect ratio {r.aspect_ratio:.2f} · Estimated wing incidence to flow "
            f"{r.geometric_alpha_deg:+.2f}° · End-of-data speed for this mass {r.end_of_data_speed_m_s:.2f} m/s"
        )
        p = r.operating_point
        if case.balance_lift:
            with QSignalBlocker(self.inputs["effective_alpha_deg"]):
                self.inputs["effective_alpha_deg"].setValue(p.alpha_deg)
        measured, held_out = holdout_check()
        self.notes.setText(
            "<b>Atmosphere → flow → polar → wing loads</b><br>"
            f"T = 288.15 − 0.0065 H = {r.atmosphere.temperature_k:.2f} K. "
            f"p = 101325 (T / 288.15)<sup>g/(0.0065 R)</sup> = {r.atmosphere.pressure_pa:,.0f} Pa. "
            f"ρ = p / (RT). Sutherland viscosity μ = {r.atmosphere.viscosity_pa_s:.3g} Pa·s. "
            f"Re = ρ V c / μ = {r.reynolds:,.0f}. q = ½ρV² = {r.q_pa:.2f} Pa.<br><br>"
            "Interpolating first in angle, then in log Reynolds number, with drag interpolated in log space, "
            f"gives c<sub>l</sub> = {p.cl:.4f} "
            f"and c<sub>d</sub> = {p.cd:.5f}. The rectangular-wing estimate uses c<sub>l</sub> at the "
            "effective angle as representative wing C<sub>L</sub>. "
            f"L = q S C<sub>L</sub> = {r.lift_n:.2f} N. W = mg = {r.weight_n:.2f} N. "
            "In level-lift mode the solver inverts the rising portion of the polar for C<sub>L</sub> = W/(qS).<br><br>"
            f"With b = S/c and AR = b²/S, C<sub>Di</sub> = C<sub>L</sub>²/(πeAR) = {r.induced_cd:.5f}. "
            f"Profile drag is {r.profile_drag_n:.2f} N and induced drag is {r.induced_drag_n:.2f} N. "
            "The geometric angle adds C<sub>L</sub>/(πeAR) radians of induced angle. "
            "The wing estimate assumes steady, attached, incompressible flow, a rectangular planform and uniform effective incidence. "
            "The model omits fuselage drag and trim forces, and apart from the root check below it ignores how "
            "lift varies across the span.<br><br>"
            "<b>Spanwise loading and speed margin</b><br>"
            "An untwisted rectangular wing does not carry uniform lift. Prandtl's lifting line, solved by Glauert's "
            "method with the thin-airfoil section slope 2π per radian, puts the highest local c<sub>l</sub> at the root: "
            f"{r.loading.root_cl_ratio:.3f} × C<sub>L</sub> at aspect ratio {r.aspect_ratio:.2f}, here "
            f"c<sub>l</sub> = {r.root_cl:.3f} against the data's highest {r.cl_max_data:.3f} at this Reynolds number. "
            "Level-lift mode keeps the root inside the data, so the lowest speed for this mass is "
            f"{r.end_of_data_speed_m_s:.2f} m/s and the speed margin is {r.speed_margin:.2f}. The measured lift is still "
            "rising at the last angle of every bundled run, so this is a margin to the end of the measurements, "
            "not to stall. For this planform lifting line gives e = "
            f"{r.loading.drag_efficiency:.3f} for induced drag and {r.loading.slope_efficiency:.3f} for the lift slope; "
            f"the lab uses the input e = {case.span_efficiency:.2f} for both.<br><br>"
            f"<b>Reference checks</b><br>At sea level the 1976 reference density is 1.2250 kg/m³. "
            f"At Re {HOLDOUT_RE:,} and α {HOLDOUT_ALPHA_DEG:g}°, UIUC measured c<sub>l</sub> = {measured.cl:.3f} and "
            f"c<sub>d</sub> = {measured.cd:.4f}. Omitting that Reynolds-number run and interpolating from its neighbors "
            f"gives {held_out.cl:.3f} and {held_out.cd:.5f}, errors of {_signed_percent(100 * (held_out.cl / measured.cl - 1))} "
            f"and {_signed_percent(100 * (held_out.cd / measured.cd - 1))}. "
            f"This run's common measured angle interval is {r.curve[0].alpha_deg:g}° to {r.curve[-1].alpha_deg:g}°. "
            "Interpolation between tested conditions introduces uncertainty. Where lift rises faster than "
            f"{aero.STEEP_LIFT_SLOPE_PER_DEG:g} per degree, or drag changes by more than half, between measured angles, "
            "the plot shades the range: the flow regime changes there, as when the laminar separation bubble collapses "
            "at Re 59,885 between 7.11° and 8.29°.<br><br>" + refs
        )

    def export_curve(self):
        if not self.result:
            return
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export wing polar", "e387-wing-polar.csv", "CSV (*.csv)"
        )
        if not filename:
            return
        r = self.result
        case = self.case()
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        conditions = asdict(case)
        # Provenance on every row, each name with its unit; Mach number, aspect ratio and Reynolds numbers are
        # dimensionless (review finding ENG-AERO-8).
        writer.writerow(
            [
                "source",
                "section",
                "row_type",
                "reynolds",
                "q_pa",
                *conditions,
                "sample_alpha_deg",
                "section_cl",
                "section_cd",
                "wing_lift_n",
                "profile_drag_n",
                "induced_drag_n",
                "inside_steep_segment",
                "root_section_cl",
                "geometric_alpha_deg",
                "air_density_kg_m3",
                "dynamic_viscosity_pa_s",
                "temperature_k",
                "mach_number",
                "aspect_ratio",
                "lower_run_reynolds",
                "upper_run_reynolds",
                "studio_version",
                "data_file",
                "data_sha256",
                "section_data",
                "section_polar_reynolds",
            ]
        )
        atm, polar = r.atmosphere, r.polar
        if polar is None:
            (lower, upper), source, section = (
                r.bracket,
                "UIUC Low-Speed Airfoil Test Program, volume 3",
                "E387 (C)",
            )
            data = [
                lower.reynolds,
                upper.reynolds,
                __version__,
                aero.DATA_FILE.name,
                aero.data_sha256(),
                aero.TUNNEL_SECTION,
                "",
            ]
        else:  # an imported polar: computed, at one Reynolds number, with no tunnel runs behind it
            source, section = f"{polar.tool} {polar.tool_version}, computed", polar.airfoil
            data = [
                "",
                "",
                __version__,
                polar.source_name,
                polar.sha256,
                aero.IMPORTED_SECTION,
                polar.reynolds,
            ]
        provenance = [
            atm.density_kg_m3,
            atm.viscosity_pa_s,
            atm.temperature_k,
            r.mach,
            r.aspect_ratio,
            *data,
        ]
        rows = [("operating_point", r.operating_point), *(("polar_knot", p) for p in r.curve)]
        for row_type, p in rows:
            qs = r.q_pa * case.area_m2
            writer.writerow(
                [
                    source,
                    section,
                    row_type,
                    r.reynolds,
                    r.q_pa,
                    *conditions.values(),
                    p.alpha_deg,
                    p.cl,
                    p.cd,
                    qs * p.cl,
                    qs * p.cd,
                    qs * p.cl**2 / (pi * case.span_efficiency * r.aspect_ratio),
                    any(lo < p.alpha_deg < hi for lo, hi in r.steep_ranges),
                    r.loading.root_cl_ratio * p.cl,
                    p.alpha_deg
                    + degrees(
                        p.cl / (pi * r.aspect_ratio * case.span_efficiency)
                    ),  # as solve() does
                    *provenance,
                ]
            )
        payload = buffer.getvalue().encode("utf-8")
        output = QSaveFile(filename)
        if (
            not output.open(QIODevice.WriteOnly)
            or output.write(payload) != len(payload)
            or not output.commit()
        ):
            self.condition.setText(f"Export failed. {output.errorString()}")
