"""Rectangular bench cantilever with an installed component as its test mass."""

import csv
import io

from PySide6.QtCore import QIODevice, QRectF, QSaveFile, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QVBoxLayout,
    QWidget,
)

from . import __version__, charts, model
from .number_box import NumberBox
from .page import READING_WIDTH, Columns, Fields, Notice, Prose, scrolling, sources, title_row
from .structures import MATERIALS, SAFETY_THRESHOLD, solve
from .theme import CHART_GREY, CHART_TEAL, button, card, label, warn

SCALE_HEADROOM = 1.15  # the vertical axis ends 15% beyond the largest tip deflection it has to show


class BeamPlot(QWidget):
    def __init__(self):
        super().__init__()
        self.result = None
        self.baseline = (
            None  # a pinned BeamResult drawn dashed on the same axes (review finding ENG-STR-2)
        )
        self.locked_m = (
            None  # with the scale locked, the vertical axis never shrinks below this (m)
        )
        self.setMinimumHeight(190)
        self.setAccessibleName("Bench beam deflection versus distance from the clamp")

    def axis_titles(self):
        return "Distance from clamp (mm)", "Downward deflection (mm)"

    def needed_scale_m(self):
        tips = [r.tip_m for r in (self.result, self.baseline) if r is not None]
        return SCALE_HEADROOM * max(tips, default=0)

    def scale_mm(self):
        """Vertical axis end. It fits the shown curves, and every shown curve uses the same one."""
        return 1000 * max(self.needed_scale_m(), self.locked_m or 0, 1e-6)

    def paintEvent(self, event):
        painter = QPainter(self)
        metrics = charts.begin(painter, self)
        bounds = QRectF(self.rect())
        if self.result is None:
            charts.draw_message(painter, bounds, "Choose a beam and load to plot its deflection.")
            return
        end_mm = 1000 * max(r.points[-1][0] for r in (self.result, self.baseline) if r is not None)
        scale_mm = self.scale_mm()
        x_title, y_title = self.axis_titles()
        frame = charts.layout(
            bounds,
            metrics,
            charts.Axis(0, end_mm, x_title),
            charts.Axis(0, scale_mm, y_title, inverted=True),
        )  # the beam bends down the chart
        charts.draw_axes(painter, frame, metrics)
        for result, pen in (
            (self.baseline, QPen(QColor(CHART_GREY), 2, Qt.DashLine)),
            (self.result, QPen(QColor(CHART_TEAL), 3)),
        ):
            if result is None:
                continue
            path = QPainterPath(frame.point(0, 0))
            for x, deflection in result.points:
                path.lineTo(frame.point(1000 * x, 1000 * deflection))
            painter.setPen(pen)
            painter.drawPath(path)


class StructurePanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.project = None
        self.baseline = None  # snapshot of the pinned beam: its inputs and its BeamResult
        self.current = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        layout = scrolling(outer)
        layout.addWidget(Columns(self._beam_card(), self._result_card()))
        layout.addStretch(1)
        for spin in (self.mass, self.span, self.width_input, self.depth_input):
            spin.valueChanged.connect(self.refresh)
        self.load.currentIndexChanged.connect(self.refresh)
        self.material.currentIndexChanged.connect(self.refresh)
        self.weight.toggled.connect(self.refresh)
        self.lock_scale.toggled.connect(self.refresh)
        self.refresh()

    def _beam_card(self):
        frame, col = card()
        col.addWidget(label("Cantilever bench fixture", "section"))
        col.addWidget(
            Prose("Clamp one end of a rectangular beam and hang the test mass from the free end.")
        )
        self.material = QComboBox()
        for key, mat in MATERIALS.items():
            self.material.addItem(mat.name, key)
        self.load = QComboBox()
        self.load.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.load.setMinimumContentsLength(14)
        self.load.addItem("Manual test mass", None)
        self.mass = self._spin(0, 25, 1, " kg", 4)
        self.span = self._spin(50, 1000, 400, " mm")
        self.width_input = self._spin(5, 100, 30, " mm")
        self.depth_input = self._spin(2, 60, 10, " mm")
        choices, sizes = Fields(least=215), Fields(least=130)
        self.mass_field = Fields(least=215)  # hidden for a component, which has its own mass
        for place, name, control in (
            (choices, "Material", self.material),
            (choices, "End load", self.load),
            (self.mass_field, "Manual mass", self.mass),
            (sizes, "Free span", self.span),
            (sizes, "Section width", self.width_input),
            (sizes, "Vertical depth", self.depth_input),
        ):
            place.add(name, control)
            control.setAccessibleName(name)
        for fields in (choices, self.mass_field, sizes):
            col.addWidget(fields)
        self.weight = QCheckBox("Include beam self-weight")
        self.weight.setChecked(True)
        col.addWidget(self.weight)
        col.addStretch(1)
        return frame

    def _result_card(self):
        """How far the beam bends and whether it holds. The equations and the material's data are in a closed row."""
        frame, col = card()
        self.pin_baseline = button("Pin as baseline", self.pin)
        self.pin_baseline.setToolTip(
            "Keep this beam's curve on the plot to compare later changes against it."
        )
        self.clear_baseline = button("Clear baseline", self.unpin)
        self.export_csv = button("Export deflection CSV…", self.export_deflection)
        col.addLayout(
            title_row("Static deflection", self.pin_baseline, self.clear_baseline, self.export_csv)
        )
        self.warning = Notice(warning=True)  # what a check finds wrong with this beam
        col.addWidget(self.warning)
        readings = Fields(least=140)
        col.addWidget(readings)
        self.tip, self.stress, self.moment, self.safety = (
            readings.add(title, label("—", "metric"))
            for title in ("Tip deflection", "Root bending stress", "Root moment", "Safety factor")
        )
        self.safety.setToolTip("The yield stress over the stress at the clamp.")
        self.pinned = Prose()
        col.addWidget(self.pinned)
        self.plot = BeamPlot()
        col.addWidget(self.plot)
        self.lock_scale = QCheckBox("Lock vertical scale")
        self.lock_scale.setToolTip(
            "Keep the deflection axis from shrinking when a stiffer beam is chosen."
        )
        col.addWidget(self.lock_scale)
        self.cue = Prose()
        col.addWidget(self.cue)
        self.details = label()
        self.details.setWordWrap(True)
        self.details.setMaximumWidth(READING_WIDTH)
        self.details.setOpenExternalLinks(True)
        self.details.setTextInteractionFlags(Qt.TextBrowserInteraction)
        col.addWidget(sources(self.details))
        col.addStretch(1)
        return frame

    @staticmethod
    def _spin(lo, hi, value, suffix, decimals=1):
        spin = NumberBox()
        spin.setDecimals(decimals)
        spin.setRange(lo, hi)
        spin.setValue(value)
        spin.setSuffix(suffix)
        return spin

    def bind(self, project: model.Project):
        selected = self.load.currentData()
        self.project = project
        self.load.blockSignals(True)
        self.load.clear()
        self.load.addItem("Manual test mass", None)
        for part in project.components:
            mass = model.effective_spec(part).mass_kg
            self.load.addItem(f"{part.label} · {mass:g} kg", part.id)
        index = self.load.findData(selected) if selected else 0
        self.load.setCurrentIndex(max(0, index))
        self.load.blockSignals(False)
        self.refresh()

    def pin(self):
        self.baseline = self.current
        self.refresh()

    def unpin(self):
        self.baseline = None
        self.refresh()

    def export_deflection(self):
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export beam deflection", "cantilever-deflection.csv", "CSV (*.csv)"
        )
        if not filename:
            return
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        # Every row repeats its inputs and the material source, each name with its unit (booleans and text have none).
        writer.writerow(
            [
                "row_type",
                "x_mm",
                "deflection_mm",
                "tip_deflection_mm",
                "root_stress_mpa",
                "root_moment_n_m",
                "span_mm",
                "width_mm",
                "depth_mm",
                "end_mass_kg",
                "self_weight_included",
                "end_load",
                "material",
                "modulus_gpa",
                "yield_mpa",
                "material_source",
                "strength_source",
                "studio_version",
            ]
        )
        for row_type, case in (("baseline", self.baseline), ("current", self.current)):
            if case is None:
                continue
            r, m = case["result"], case["material"]
            for x, deflection in r.points:
                writer.writerow(
                    [
                        row_type,
                        f"{1000 * x:.10g}",
                        f"{1000 * deflection:.10g}",
                        f"{1000 * r.tip_m:.10g}",
                        f"{r.stress_pa / 1e6:.10g}",
                        f"{r.moment_nm:.10g}",
                        f"{case['span_mm']:g}",
                        f"{case['width_mm']:g}",
                        f"{case['depth_mm']:g}",
                        f"{case['end_mass_kg']:g}",
                        str(case["self_weight"]).lower(),
                        case["load"],
                        m.name,
                        f"{m.modulus_pa / 1e9:g}",
                        f"{m.yield_pa / 1e6:g}",
                        m.source,
                        m.strength_source,
                        __version__,
                    ]
                )
        payload = buffer.getvalue().encode("utf-8")
        output = QSaveFile(filename)
        if (
            not output.open(QIODevice.WriteOnly)
            or output.write(payload) != len(payload)
            or not output.commit()
        ):
            warn(self, "Export failed", output.errorString())

    def refresh(self):
        key = self.load.currentData()
        self.mass_field.setVisible(key is None)
        end_mass = self.mass.value()
        if key and self.project:
            part = next((p for p in self.project.components if p.id == key), None)
            if part:
                end_mass = model.effective_spec(part).mass_kg
        material = MATERIALS[self.material.currentData()]
        r = solve(
            self.span.value() / 1000,
            self.width_input.value() / 1000,
            self.depth_input.value() / 1000,
            end_mass,
            material,
            self.weight.isChecked(),
        )
        self.current = {
            "result": r,
            "material": material,
            "span_mm": self.span.value(),
            "width_mm": self.width_input.value(),
            "depth_mm": self.depth_input.value(),
            "end_mass_kg": end_mass,
            "self_weight": self.weight.isChecked(),
            "load": self.load.currentText() if key else "Manual test mass",
        }
        self.plot.result = r
        self.plot.baseline = self.baseline["result"] if self.baseline else None
        self.plot.locked_m = (
            max(self.plot.locked_m or 0, self.plot.needed_scale_m())
            if self.lock_scale.isChecked()
            else None
        )
        self.clear_baseline.setVisible(self.baseline is not None)
        self.plot.update()
        self.tip.setText(f"{1000 * r.tip_m:.4g} mm")
        self.stress.setText(f"{r.stress_pa / 1e6:.4g} MPa")
        self.moment.setText(f"{r.moment_nm:.4g} N·m")
        self.safety.setText(f"{r.safety_factor:.4g}" if r.stress_pa > 0 else "—")
        pinned = ""
        if self.baseline:
            b = self.baseline
            pinned = (
                f"Baseline (dashed): tip deflection {1000 * b['result'].tip_m:.4g} mm  ·  "
                f"{b['material'].name}, span {b['span_mm']:g} mm, width {b['width_mm']:g} mm, "
                f"depth {b['depth_mm']:g} mm, end mass {b['end_mass_kg']:g} kg"
                f"{'' if b['self_weight'] else ', self-weight off'}"
            )
        self.pinned.setText(pinned)
        self.pinned.setVisible(bool(pinned))
        cues = []
        if r.span_depth_ratio < 10:
            cues.append("This short beam can show significant shear deflection.")
        if r.tip_span_ratio > 0.05:
            cues.append("Large deflection makes the linear beam prediction unreliable.")
        # Review finding ENG-STR-1: the old cue said the geometry passed while the beam yielded or buckled.
        if r.safety_factor < 1:
            cues.append(
                f"The root stress exceeds the {material.yield_pa / 1e6:g} MPa yield stress, so the beam "
                f"yields (safety factor {r.safety_factor:.2f})."
            )
        elif r.safety_factor < SAFETY_THRESHOLD:
            cues.append(
                f"The safety factor against yield, {r.safety_factor:.2f}, is below {SAFETY_THRESHOLD:g}."
            )
        if r.buckling_utilisation >= 1:
            cues.append(
                "The load exceeds the lateral-torsional buckling load of this deep, narrow section, "
                "so the beam would twist sideways."
            )
        elif r.buckling_utilisation * SAFETY_THRESHOLD > 1:
            cues.append(
                f"The lateral-torsional buckling margin, {1 / r.buckling_utilisation:.2f}, is below "
                f"{SAFETY_THRESHOLD:g}."
            )
        self.warning.setText("\n".join(cues))
        found = ""
        if not cues and r.stress_pa > 0:
            buckling = (
                f" and a buckling margin of {1 / r.buckling_utilisation:.2f}"
                if r.buckling_utilisation > 0
                else ""
            )
            found = f"No check flags this beam: safety factor {r.safety_factor:.2f} against yield{buckling}. "
        elif not cues:
            found = "No check flags this beam: it carries no load. "
        self.cue.setText(
            f"{found}Not checked: fatigue, creep, stress concentrations, local buckling, and clamp and attachment "
            f"stresses. Span/depth {r.span_depth_ratio:.3g}, tip deflection/span {r.tip_span_ratio:.2%}."
        )
        if r.buckling_end_load_n < float("inf"):
            buckling = (
                "A section deeper than it is wide can buckle sideways and twist. The lateral second "
                "moment is I<sub>y</sub> = hb³/12 and the torsion constant J = hb³[1/3 − 0.21(b/h)"
                "(1 − b⁴/(12h⁴))]. For a cantilever loaded at the centroid, a tip load alone buckles it at "
                "P<sub>cr</sub> = 4.013√(EI<sub>y</sub>GJ)/L² and a uniform load alone at a total of "
                "12.85√(EI<sub>y</sub>GJ)/L² (Timoshenko and Gere). "
                f"Here P<sub>cr</sub> = {r.buckling_end_load_n:.4g} N and the uniform-load limit is "
                f"{r.buckling_weight_n:.4g} N. The lab adds the two load ratios: "
                f"P/P<sub>cr</sub> + wL/(wL)<sub>cr</sub> = {r.buckling_utilisation:.3g}."
            )
        else:
            buckling = (
                "This section is at least as wide as it is deep, so it does not buckle sideways."
            )
        safety = f"{r.safety_factor:.3g}" if r.stress_pa > 0 else "not defined without load"
        self.details.setText(
            f"<p><b>{material.name}</b> · E = {material.modulus_pa / 1e9:g} GPa · "
            f"ρ = {material.density_kg_m3:g} kg/m³. {material.conditions} "
            f"<a href='{material.url}'>{material.source}</a></p>"
            f"<p>Take x from the clamp and positive deflection downward. For width b, vertical depth h "
            f"and free span L, I = bh³/12 = {r.inertia_m4:.4g} m⁴. "
            f"End force P = mg = {r.load_n:.4g} N. Beam mass = {r.beam_kg:.4g} kg. "
            f"Applied line load w = {r.weight_n_m:.4g} N/m (ρbhg with self-weight enabled).</p>"
            "<p>Moment at clamp M = PL + wL²/2. Outer-fibre stress magnitude σ = M(h/2)/I. "
            "The point-load contribution to downward deflection at x is Px²(3L − x)/(6EI). "
            "Beam self-weight adds wx²(6L² − 4Lx + x²)/(24EI).</p>"
            f"<p><b>Strength.</b> σ<sub>y</sub> = {material.yield_pa / 1e6:g} MPa and "
            f"G = {material.shear_modulus_pa / 1e9:.3g} GPa. {material.strength} "
            f"<a href='{material.strength_url}'>{material.strength_source}</a></p>"
            f"<p>Safety factor against yield σ<sub>y</sub>/σ = {safety}. {buckling}</p>"
            "<p>The model assumes static gravity, a rigid clamp and a uniform, linearly elastic beam. "
            "The lab flags L/h below 10, tip deflection above 5% of span, and yield and lateral-torsional "
            "buckling margins below 1.5, the conventional aircraft factor of safety, as teaching cues. "
            "Fatigue, creep, stress concentrations, local buckling, clamp compliance and attachment stresses "
            "require separate evidence.</p>"
        )
