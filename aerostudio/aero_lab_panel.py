"""Student wind-tunnel workspace for the Eppler E387 section."""

import csv
import io
from dataclasses import asdict
from math import pi

from PySide6.QtCore import QIODevice, QRectF, QSaveFile, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFileDialog, QFrame, QGridLayout, QHeaderView, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import aero_lab as aero, charts
from .theme import CHART, CHART_AMBER, CHART_GREY, CHART_LIMIT, CHART_SHADE, CHART_TEAL, card, label

STEEP_FILL = QColor(*CHART_SHADE)      # translucent coral over angles that cannot be interpolated
ROOT_LIMIT_COLOR = QColor(CHART_LIMIT)  # dashed line at the highest wing CL with the root inside the data
Y_TITLES = {"cl": "Lift coefficient, cl", "cd": "Profile drag coefficient, cd"}  # dimensionless
OUTSIDE_MESSAGE = "Choose a condition inside the measured envelope."
NO_DATA_MESSAGE = "The wind-tunnel data could not be loaded."


class PolarPlot(QWidget):
    picked_angle = Signal(float)

    def __init__(self):
        super().__init__()
        self.result = None
        self.empty_message = OUTSIDE_MESSAGE  # shown while there is nothing to draw
        self.field = "cl"
        self.setMinimumSize(250, 195)
        self.setAccessibleName("Wind-tunnel coefficient versus effective angle")
        self.setToolTip("Click the chart to evaluate an effective angle.")

    def axis_titles(self):
        return "Effective section angle (°)", Y_TITLES[self.field]

    def measured(self):
        """Points of the bracketing wind-tunnel runs inside the curve's angles."""
        lo, hi = self.result.curve[0].alpha_deg, self.result.curve[-1].alpha_deg
        return [v for run in self.result.bracket for v in run.points if lo <= v.alpha_deg <= hi]

    def axes(self):
        """The curve's angles across, and up from zero or below to the curve and measured points."""
        x_title, y_title = self.axis_titles()
        if self.result is None:
            return charts.Axis(0.0, 1.0, x_title), charts.Axis(0.0, 1.0, y_title)
        curve = self.result.curve
        values = [getattr(point, self.field) for point in (*curve, *self.measured())]
        lo, hi = charts.padded(min(0, min(values)), max(values), 0.07, minimum=0.001)
        return charts.Axis(curve[0].alpha_deg, curve[-1].alpha_deg, x_title), charts.Axis(lo, hi, y_title)

    def area(self):
        return charts.plot_rect(QRectF(self.rect()), charts.metrics(self), self.axes()[1])

    def mousePressEvent(self, event):
        if self.result and event.button() == Qt.LeftButton and self.area().contains(event.position()):
            a, b = self.result.curve[0].alpha_deg, self.result.curve[-1].alpha_deg
            self.picked_angle.emit(a+(b-a)*(event.position().x()-self.area().left())/self.area().width())
        super().mousePressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            metrics = charts.begin(p, self)
            if self.result is None:
                charts.draw_message(p, QRectF(self.rect()), self.empty_message)
                return
            r = self.result
            frame = charts.fit(QRectF(self.rect()), self.area(), *self.axes())
            bounds = frame.rect
            charts.draw_axes(p, frame, metrics)
            def project(point):
                return frame.point(point.alpha_deg, getattr(point, self.field))
            lo, hi = frame.x.lo, frame.x.hi
            for run, color in zip(dict.fromkeys(r.bracket), (CHART_AMBER, CHART_GREY)):
                p.setPen(QPen(QColor(color), 1.4))
                p.setBrush(Qt.NoBrush)
                for point in run.points:
                    if lo <= point.alpha_deg <= hi:
                        p.drawEllipse(project(point),3.0,3.0)
            for start, end in r.steep_ranges:  # unreliable interpolation (review finding ENG-AERO-3)
                left, right = frame.px(start), frame.px(end)
                p.fillRect(QRectF(left, bounds.top(), right - left, bounds.height()), STEEP_FILL)
            if self.field == "cl":  # the highest wing CL that keeps the root inside the data (ENG-AERO-4)
                p.setPen(QPen(ROOT_LIMIT_COLOR, 1.4, Qt.DashLine))
                p.drawLine(frame.point(lo, r.usable_cl), frame.point(hi, r.usable_cl))
            path = QPainterPath(project(r.curve[0]))
            for point in r.curve[1:]:
                path.lineTo(project(point))
            p.setPen(QPen(QColor(CHART_TEAL), 2.4))
            p.drawPath(path)
            loc = project(r.operating_point)
            p.setBrush(Qt.white)  # the legend's "White point"
            p.setPen(QPen(QColor(CHART.title),2))
            p.drawEllipse(loc,5,5)
        finally:
            p.end()


FIELDS = [
    ("altitude_m", "Geopotential altitude", 0, 11000, 0, 250, " m"),
    ("speed_m_s", "True airspeed", 1, 120, 2, 1, " m/s"),
    ("effective_alpha_deg", "Effective section angle", -10, 18, 2, .25, " °"),
    ("chord_m", "Wing chord", .02, 2, 3, .01, " m"),
    ("area_m2", "Wing planform area", .01, 20, 3, .05, " m²"),
    ("mass_kg", "Supported mass", .01, 100, 2, .25, " kg"),
    ("span_efficiency", "Span efficiency", .50, 1, 2, .01, ""),
]


class AeroLabPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.result = None
        self.inputs = {}
        self.defaults = aero.WingCase()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0,0,0,0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0,0,5,0)
        layout.setSpacing(9)
        controls, section = card()
        layout.addWidget(controls)
        top = QHBoxLayout()
        section.addLayout(top)
        top.addWidget(label("Eppler E387 wing study", "section"), 1)
        self.mode = QComboBox()
        self.mode.addItems(["Evaluate an angle", "Solve for level lift"])
        self.mode.setAccessibleName("Wing study mode")
        top.addWidget(self.mode)
        reset = QPushButton("Reset")
        reset.clicked.connect(self.reset)
        top.addWidget(reset)
        self.credit = label("Wind-tunnel measurements produced by the UIUC Low-Speed Airfoil Test Program · Volume 3 · Clean E387 (C)", "muted")
        self.credit.setWordWrap(True)
        section.addWidget(self.credit)
        grid = QGridLayout()
        section.addLayout(grid)
        for i,(name,caption,lo,hi,precision,step,unit) in enumerate(FIELDS):
            spin = QDoubleSpinBox()
            spin.setDecimals(precision)
            spin.setRange(lo,hi)
            spin.setSingleStep(step)
            spin.setSuffix(unit)
            spin.setValue(getattr(self.defaults,name))
            spin.setKeyboardTracking(False)
            spin.setAccessibleName(caption)
            self.inputs[name] = spin
            col,row = i % 4, (i // 4)*2
            grid.addWidget(label(caption,"muted"),row,col)
            grid.addWidget(spin,row+1,col)
        plots, chart = card()
        layout.addWidget(plots,1)
        toolbar = QHBoxLayout()
        chart.addLayout(toolbar)
        toolbar.addWidget(label("Measured section polar", "section"),1)
        self.channel = QComboBox()
        self.channel.addItems(["Lift coefficient", "Profile drag coefficient"])
        self.channel.setAccessibleName("Polar coefficient")
        toolbar.addWidget(self.channel)
        self.tunnel_data = QPushButton("Tunnel data…")
        self.tunnel_data.clicked.connect(self.show_measurements)
        toolbar.addWidget(self.tunnel_data)
        self.export = QPushButton("Export polar CSV…")
        self.export.clicked.connect(self.export_curve)
        toolbar.addWidget(self.export)
        self.plot = PolarPlot()
        chart.addWidget(self.plot,1)
        self.plot.picked_angle.connect(self.pick_angle)
        self.legend = label("", "muted")
        self.legend.setWordWrap(True)
        chart.addWidget(self.legend)
        self.metrics = []
        readings = QGridLayout()
        chart.addLayout(readings)
        for i,title in enumerate(("Wing lift", "Wing drag", "Lift minus weight","Wing lift / drag","Speed margin")):
            readings.addWidget(label(title,"muted"),0,i)
            reading = label("—","metric")
            self.metrics.append(reading)
            readings.addWidget(reading,1,i)
        self.metrics[-1].setToolTip("Speed over the lowest level-lift speed for this mass at which the root "
                                    "section stays inside the lift data. Below 1, level flight is not supported.")
        self.condition = label()
        self.condition.setTextFormat(Qt.PlainText)  # it can quote a line of a damaged data file
        self.condition.setWordWrap(True)
        chart.addWidget(self.condition)
        self.inspector = QCheckBox("Inspect equations, limits and reference checks")
        chart.addWidget(self.inspector)
        self.notes = QLabel()
        self.notes.setWordWrap(True)
        self.notes.setOpenExternalLinks(True)
        self.notes.setVisible(False)
        self.inspector.toggled.connect(self.notes.setVisible)
        chart.addWidget(self.notes)
        for spin in self.inputs.values():
            spin.valueChanged.connect(self.update_case)
        self.mode.currentIndexChanged.connect(self.update_case)
        self.channel.currentIndexChanged.connect(self.update_case)
        self.update_case()

    def reset(self):
        # Leave level-lift mode first and restore every input before solving once; otherwise each
        # restored input re-solves in level-lift mode and overwrites the restored angle of attack.
        with QSignalBlocker(self.mode):
            self.mode.setCurrentIndex(0)
        for name,spin in self.inputs.items():
            with QSignalBlocker(spin):
                spin.setValue(getattr(self.defaults,name))
        self.update_case()

    def case(self):
        return aero.WingCase(**{name:spin.value() for name,spin in self.inputs.items()},
                             balance_lift=self.mode.currentIndex()==1)

    def pick_angle(self, angle):
        self.mode.setCurrentIndex(0)
        self.inputs["effective_alpha_deg"].setValue(angle)

    def show_measurements(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("UIUC wind-tunnel measurements · E387 (C)")
        dialog.resize(510,450)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("Clean Eppler E387 (C)", "section"))
        credit = label("UIUC Low-Speed Airfoil Test Program · Volume 3 · Model built by J. Robertson","muted")
        credit.setWordWrap(True)
        layout.addWidget(credit)
        runs = aero.tunnel_runs()
        combo = QComboBox()
        for r in runs:
            combo.addItem(f"Tunnel Reynolds number {r.reynolds:,}")
        layout.addWidget(combo)
        table = QTableWidget(0,3)
        table.setHorizontalHeaderLabels(["Section angle (°)", "Lift coefficient", "Mean drag coefficient"])
        table.verticalHeader().hide()
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        layout.addWidget(table)
        def display(index):
            points = runs[index].points
            table.setRowCount(len(points))
            for i,point in enumerate(points):
                for j,v in enumerate((f"{point.alpha_deg:.2f}",f"{point.cl:.3f}",f"{point.cd:.4f}")):
                    table.setItem(i,j,QTableWidgetItem(v))
        combo.currentIndexChanged.connect(display)
        if self.result:
            combo.setCurrentIndex(min(range(len(runs)),key=lambda i: abs(runs[i].reynolds-self.result.reynolds)))
        display(combo.currentIndex())
        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.rejected.connect(dialog.reject)
        layout.addWidget(close)
        dialog.exec()

    def clear_result(self, condition, legend, notes, empty_message=OUTSIDE_MESSAGE):
        """Show no estimate: dashes for the readings, no export, and the reason."""
        self.result = self.plot.result = None
        self.plot.empty_message = empty_message
        self.plot.update()
        self.export.setEnabled(False)
        for metric in self.metrics:
            metric.setText("—")
        self.condition.setText(condition)
        self.legend.setText(legend)
        self.notes.setText(notes)

    def update_case(self, *_):
        case = self.case()
        self.inputs["effective_alpha_deg"].setEnabled(not case.balance_lift)
        self.plot.field = "cl" if self.channel.currentIndex()==0 else "cd"
        refs = (f'<a href="{aero.DATA_URL}">UIUC source data and distribution terms</a> · '
                f'<a href="{aero.ATMOS_URL}">1976 U.S. Standard Atmosphere</a> · '
                '<a href="https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/induced-drag-coefficient/">NASA induced drag</a>')
        try:  # a missing or malformed data file leaves the lab unavailable, not Studio (review finding ENG-AERO-7)
            aero.tunnel_runs()
        except (OSError, ValueError) as exc:
            self.clear_result(f"The E387 wind-tunnel data could not be loaded, so the wing study cannot run. {exc}",
                              f"The lab reads the UIUC measurements from {aero.DATA_FILE.name} in Studio's "
                              "aerostudio/data/uiuc_e387 folder. Restore that file from a Studio release.",
                              refs, NO_DATA_MESSAGE)
            self.tunnel_data.setEnabled(False)
            return
        self.tunnel_data.setEnabled(True)
        try:
            r = aero.solve(case)
        except ValueError as exc:
            self.clear_result(str(exc), "E387 test coverage spans Reynolds numbers 59,885–458,992. "
                              "Reset restores a measured-domain study.",
                              "Measurements support interpolation only inside their overlapping angle ranges.<br>"+refs)
            return
        self.result = self.plot.result = r
        self.plot.update()
        self.export.setEnabled(True)
        a,b = r.bracket
        measurement = (f"Measured run {a.reynolds:,} (amber circles)." if a == b else
                       f"Measured runs {a.reynolds:,} (amber circles) and {b.reynolds:,} (gray circles).")
        shaded = (" Shaded angles: lift or drag changes too fast between measured angles to interpolate."
                  if r.steep_ranges else "")
        if self.plot.field == "cl":
            shaded += " Dashed line: the highest wing lift coefficient that keeps the root section inside the data."
        self.legend.setText(f"Teal line at Re {r.reynolds:,.0f} · White point at {r.operating_point.alpha_deg:.2f}° · "
                            + measurement + shaded)
        drag = r.profile_drag_n + r.induced_drag_n
        for metric,value in zip(self.metrics,(f"{r.lift_n:.1f} N",f"{drag:.2f} N",
                                              f"{r.lift_n-r.weight_n:+.1f} N",f"{r.lift_n/drag:.1f}",
                                              f"{r.speed_margin:.2f}")):
            metric.setText(value)
        warning = ""
        if r.steep_range:
            start, end = r.steep_range
            warning = (f"Unmeasured regime change: {r.operating_point.alpha_deg:.2f}° lies between the measured angles "
                       f"{start:g}° and {end:g}°, where lift or drag changes too fast to interpolate. At low Reynolds "
                       "numbers a laminar separation bubble can collapse there, and the real value may depend on "
                       "whether the angle is rising or falling.\n")
        if r.root_beyond_data:
            warning += (f"Root beyond the data: on this rectangular wing the root section runs "
                        f"{r.loading.root_cl_ratio:.3f} times the wing CL, at cl {r.root_cl:.3f}, above the highest lift "
                        f"coefficient in the data at this Reynolds number, {r.cl_max_data:.3f}. The root may be stalled, "
                        "so the measurements do not support this wing lift.\n")
        self.condition.setText(
            warning +
            f"Air density {r.atmosphere.density_kg_m3:.4f} kg/m³   ·   Dynamic pressure {r.q_pa:.1f} Pa   ·   "
            f"Mach {r.mach:.3f}   ·   Aspect ratio {r.aspect_ratio:.2f}   ·   Estimated wing incidence to flow {r.geometric_alpha_deg:+.2f}°   ·   "
            f"End-of-data speed for this mass {r.end_of_data_speed_m_s:.2f} m/s"
        )
        p = r.operating_point
        if case.balance_lift:
            with QSignalBlocker(self.inputs["effective_alpha_deg"]):
                self.inputs["effective_alpha_deg"].setValue(p.alpha_deg)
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
            "At Re 199,604 and α 4.15°, UIUC measured c<sub>l</sub> = 0.779 and c<sub>d</sub> = 0.0141. "
            "Omitting that Reynolds-number run and interpolating from its neighbors gives 0.774 and 0.01564, "
            "errors of −0.7 % and +10.9 %. "
            f"This run's common measured angle interval is {r.curve[0].alpha_deg:g}° to {r.curve[-1].alpha_deg:g}°. "
            "Interpolation between tested conditions introduces uncertainty. Where lift rises faster than "
            f"{aero.STEEP_LIFT_SLOPE_PER_DEG:g} per degree, or drag changes by more than half, between measured angles, "
            "the plot shades the range: the flow regime changes there, as when the laminar separation bubble collapses "
            "at Re 59,885 between 7.11° and 8.29°.<br><br>"+refs
        )

    def export_curve(self):
        if not self.result:
            return
        filename,_ = QFileDialog.getSaveFileName(self,"Export wing polar","e387-wing-polar.csv","CSV (*.csv)")
        if not filename:
            return
        r = self.result
        case = self.case()
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        conditions = asdict(case)
        writer.writerow(["source","section","row_type","reynolds","q_pa",*conditions,"sample_alpha_deg",
                         "section_cl","section_cd","wing_lift_n","profile_drag_n","induced_drag_n",
                         "inside_steep_segment","root_section_cl"])
        rows = [("operating_point",r.operating_point), *(("polar_knot",p) for p in r.curve)]
        for row_type,p in rows:
            qs = r.q_pa*case.area_m2
            writer.writerow(["UIUC Low-Speed Airfoil Test Program, volume 3","E387 (C)",row_type,r.reynolds,r.q_pa,
                             *conditions.values(),p.alpha_deg,p.cl,p.cd,qs*p.cl,qs*p.cd,
                             qs*p.cl**2/(pi*case.span_efficiency*r.aspect_ratio),
                             any(lo < p.alpha_deg < hi for lo, hi in r.steep_ranges),
                             r.loading.root_cl_ratio*p.cl])
        payload = buffer.getvalue().encode("utf-8")
        output = QSaveFile(filename)
        if not output.open(QIODevice.WriteOnly) or output.write(payload)!=len(payload) or not output.commit():
            self.condition.setText(f"Export failed. {output.errorString()}")
