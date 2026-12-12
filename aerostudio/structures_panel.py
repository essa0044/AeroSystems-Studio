"""Rectangular bench cantilever with an installed component as its test mass."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QGridLayout,
                               QScrollArea, QVBoxLayout, QWidget)

from . import model
from .structures import MATERIALS, SAFETY_THRESHOLD, solve
from .theme import card, label


class BeamPlot(QWidget):
    def __init__(self):
        super().__init__()
        self.result = None
        self.setMinimumHeight(190)
        self.setAccessibleName("Bench beam deflection versus distance from the clamp")

    def paintEvent(self, event):
        if self.result is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        area = QRectF(76, 33, max(10, self.width() - 115), max(10, self.height() - 82))
        end = self.result.points[-1][0]
        scale = max(self.result.tip_m * 1.15, 1e-6)
        painter.setPen(QColor("#4e6970"))
        painter.drawText(QRectF(0, 0, self.width(), 20), Qt.AlignLeft, "Downward deflection (mm)")
        for i in range(5):
            y = area.top() + area.height() * i / 4
            painter.setPen(QPen(QColor("#d9e6e5")))
            painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
            painter.setPen(QColor("#4e6970"))
            painter.drawText(QRectF(0, y-9, area.left()-10, 18), Qt.AlignRight | Qt.AlignVCenter,
                             f"{1000*scale*i/4:.3g}")
            x = area.left() + area.width() * i / 4
            painter.drawText(QRectF(x-24, area.bottom()+5, 48, 18), Qt.AlignCenter, f"{1000*end*i/4:g}")
        path = QPainterPath(QPointF(area.left(), area.top()))
        for x, deflection in self.result.points:
            path.lineTo(QPointF(area.left() + area.width()*x/end, area.top() + area.height()*deflection/scale))
        painter.setPen(QPen(QColor("#16766a"), 3))
        painter.drawPath(path)
        painter.setPen(QColor("#4e6970"))
        painter.drawText(QRectF(0, area.bottom()+25, self.width(), 18), Qt.AlignCenter,
                         "Distance from clamp (mm)")


class StructurePanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.project = None
        main = QVBoxLayout(self)
        main.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        main.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 4, 0)
        inputs, top = card()
        layout.addWidget(inputs)
        top.addWidget(label("Cantilever bench fixture", "section"))
        blurb = label("Clamp one end of a rectangular beam and hang the test mass from the free end.", "muted")
        blurb.setWordWrap(True)
        top.addWidget(blurb)
        grid = QGridLayout()
        top.addLayout(grid)
        self.material = QComboBox()
        for key, mat in MATERIALS.items():
            self.material.addItem(mat.name, key)
        self.load = QComboBox()
        self.load.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.load.setMinimumContentsLength(14)
        self.load.addItem("Manual test mass", None)
        self.mass = self._spin(0, 25, 1, " kg", 4)
        self.span = self._spin(50, 1000, 400, " mm")
        self.width = self._spin(5, 100, 30, " mm")
        self.depth = self._spin(2, 60, 10, " mm")
        for i, (caption, widget) in enumerate([("Material", self.material), ("End load", self.load),
                                                ("Manual mass", self.mass), ("Free span", self.span),
                                                ("Section width", self.width), ("Vertical depth", self.depth)]):
            row, col = divmod(i, 3)
            grid.addWidget(label(caption, "muted"), row*2, col)
            widget.setAccessibleName(caption)
            grid.addWidget(widget, row*2+1, col)
            grid.setColumnStretch(col, 1)
        self.weight = QCheckBox("Include beam self-weight")
        self.weight.setChecked(True)
        top.addWidget(self.weight)
        chart, graph = card()
        layout.addWidget(chart)
        graph.addWidget(label("Static deflection", "section"))
        self.summary = label()
        self.summary.setWordWrap(True)
        graph.addWidget(self.summary)
        self.plot = BeamPlot()
        graph.addWidget(self.plot)
        self.cue = label("", "muted")
        self.cue.setWordWrap(True)
        graph.addWidget(self.cue)
        self.show_details = QCheckBox("Show equations and material data")
        graph.addWidget(self.show_details)
        self.details = label()
        self.details.setWordWrap(True)
        self.details.setOpenExternalLinks(True)
        self.details.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.details.hide()
        graph.addWidget(self.details)
        layout.addStretch()
        self.show_details.toggled.connect(self.details.setVisible)
        for spin in (self.mass, self.span, self.width, self.depth):
            spin.valueChanged.connect(self.refresh)
        self.load.currentIndexChanged.connect(self.refresh)
        self.material.currentIndexChanged.connect(self.refresh)
        self.weight.toggled.connect(self.refresh)
        self.refresh()

    @staticmethod
    def _spin(lo, hi, value, suffix, decimals=1):
        spin = QDoubleSpinBox()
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

    def refresh(self):
        key = self.load.currentData()
        self.mass.setEnabled(key is None)
        end_mass = self.mass.value()
        if key and self.project:
            part = next((p for p in self.project.components if p.id == key), None)
            if part:
                end_mass = model.effective_spec(part).mass_kg
        material = MATERIALS[self.material.currentData()]
        r = solve(self.span.value()/1000, self.width.value()/1000, self.depth.value()/1000,
                  end_mass, material, self.weight.isChecked())
        self.plot.result = r
        self.plot.update()
        self.summary.setText(f"Tip deflection  {1000*r.tip_m:.4g} mm      Root bending stress  "
                             f"{r.stress_pa/1e6:.4g} MPa      Root moment  {r.moment_nm:.4g} N·m")
        cues = [f"Span/depth {r.span_depth_ratio:.3g}  ·  Tip deflection/span {r.tip_span_ratio:.2%}."]
        if r.span_depth_ratio < 10:
            cues.append("This short beam can show significant shear deflection.")
        if r.tip_span_ratio > .05:
            cues.append("Large deflection makes the linear beam prediction unreliable.")
        # Review finding ENG-STR-1: the old cue said the geometry passed while the beam yielded or buckled.
        if r.safety_factor < 1:
            cues.append(f"The root stress exceeds the {material.yield_pa/1e6:g} MPa yield stress, so the beam "
                        f"yields (safety factor {r.safety_factor:.2f}).")
        elif r.safety_factor < SAFETY_THRESHOLD:
            cues.append(f"The safety factor against yield, {r.safety_factor:.2f}, is below {SAFETY_THRESHOLD:g}.")
        if r.buckling_utilisation >= 1:
            cues.append("The load exceeds the lateral-torsional buckling load of this deep, narrow section, "
                        "so the beam would twist sideways.")
        elif r.buckling_utilisation * SAFETY_THRESHOLD > 1:
            cues.append(f"The lateral-torsional buckling margin, {1/r.buckling_utilisation:.2f}, is below "
                        f"{SAFETY_THRESHOLD:g}.")
        if len(cues) == 1:
            if r.stress_pa > 0:
                buckling = (f" and a buckling margin of {1/r.buckling_utilisation:.2f}"
                            if r.buckling_utilisation > 0 else "")
                cues.append(f"No check flags this beam: safety factor {r.safety_factor:.2f} against yield{buckling}.")
            else:
                cues.append("No check flags this beam: it carries no load.")
        cues.append("Not checked: fatigue, creep, stress concentrations, local buckling, and clamp and "
                    "attachment stresses.")
        self.cue.setText(" ".join(cues))
        if r.buckling_end_load_n < float("inf"):
            buckling = ("A section deeper than it is wide can buckle sideways and twist. The lateral second "
                        "moment is I<sub>y</sub> = hb³/12 and the torsion constant J = hb³[1/3 − 0.21(b/h)"
                        "(1 − b⁴/(12h⁴))]. For a cantilever loaded at the centroid, a tip load alone buckles it at "
                        "P<sub>cr</sub> = 4.013√(EI<sub>y</sub>GJ)/L² and a uniform load alone at a total of "
                        "12.85√(EI<sub>y</sub>GJ)/L² (Timoshenko and Gere). "
                        f"Here P<sub>cr</sub> = {r.buckling_end_load_n:.4g} N and the uniform-load limit is "
                        f"{r.buckling_weight_n:.4g} N. The lab adds the two load ratios: "
                        f"P/P<sub>cr</sub> + wL/(wL)<sub>cr</sub> = {r.buckling_utilisation:.3g}.")
        else:
            buckling = "This section is at least as wide as it is deep, so it does not buckle sideways."
        safety = f"{r.safety_factor:.3g}" if r.stress_pa > 0 else "not defined without load"
        self.details.setText(
            f"<p><b>{material.name}</b> · E = {material.modulus_pa/1e9:g} GPa · "
            f"ρ = {material.density_kg_m3:g} kg/m³. {material.conditions} "
            f"<a href='{material.url}'>{material.source}</a></p>"
            f"<p>Take x from the clamp and positive deflection downward. For width b, vertical depth h "
            f"and free span L, I = bh³/12 = {r.inertia_m4:.4g} m⁴. "
            f"End force P = mg = {r.load_n:.4g} N. Beam mass = {r.beam_kg:.4g} kg. "
            f"Applied line load w = {r.weight_n_m:.4g} N/m (ρbhg with self-weight enabled).</p>"
            "<p>Moment at clamp M = PL + wL²/2. Outer-fibre stress magnitude σ = M(h/2)/I. "
            "The point-load contribution to downward deflection at x is Px²(3L − x)/(6EI). "
            "Beam self-weight adds wx²(6L² − 4Lx + x²)/(24EI).</p>"
            f"<p><b>Strength.</b> σ<sub>y</sub> = {material.yield_pa/1e6:g} MPa and "
            f"G = {material.shear_modulus_pa/1e9:.3g} GPa. {material.strength} "
            f"<a href='{material.strength_url}'>{material.strength_source}</a></p>"
            f"<p>Safety factor against yield σ<sub>y</sub>/σ = {safety}. {buckling}</p>"
            "<p>The model assumes static gravity, a rigid clamp and a uniform, linearly elastic beam. "
            "The lab flags L/h below 10, tip deflection above 5% of span, and yield and lateral-torsional "
            "buckling margins below 1.5, the conventional aircraft factor of safety, as teaching cues. "
            "Fatigue, creep, stress concentrations, local buckling, clamp compliance and attachment stresses "
            "require separate evidence.</p>"
        )
