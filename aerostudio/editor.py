import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from . import model, stability, stability_import
from .library_panel import LibraryPanel
from .number_box import NumberBox, NumberDialog
from .theme import button, card, label
from .viewport import AircraftViewport


class NeutralPointDialog(NumberDialog):
    """Configuration → Import neutral point…: the tool's values, then its version, length unit and origin station.

    The station is the origin's station plus the tool's X times the unit in metres (stability_import.to_station).
    """

    def __init__(self, result, parent=None):
        super().__init__(parent)
        self.result = result
        self.setWindowTitle("Import neutral point")
        layout = QVBoxLayout(self)
        reference = stability_import.REFERENCE_LABEL[result.tool]
        lines = [
            f"{result.tool} stability derivatives"
            + (f" · configuration {result.title!r}" if result.title else "")
            + (f" · run {result.run_case!r}" if result.run_case else ""),
            f"File {result.source_name}"
            + (f", result {result.result_number}" if result.result_number else "")
            + f" · SHA-256 {result.source_sha256[:12]}…",
            f"{result.tool} {reference} {result.reference_x:g} · Sref {result.reference_area:g} · "
            f"Cref {result.reference_chord:g} · Bref {result.reference_span:g}",
            f"Mach {result.mach:g} · alpha {result.alpha_deg:g}° · beta {result.beta_deg:g}° · CL {result.cl:g} "
            f"· CLα {result.cl_alpha_per_rad:g} /rad · Cmα {result.cm_alpha_per_rad:g} /rad",
            f"Neutral point Xnp {result.neutral_point_x:g}, "
            + (
                f"reported by {result.tool}"
                if result.neutral_point_method == "reported"
                else "derived by Studio as Xref − (Cmα/CLα)·cref"
            ),
        ]
        unstated = [
            what
            for what, value in (
                ("version", result.tool_version),
                ("length unit", result.length_unit),
            )
            if not value
        ]
        if unstated:
            lines.append(
                f"The file does not state the {result.tool} {' or its '.join(unstated)}: enter "
                f"{'them' if len(unstated) > 1 else 'it'} below."
            )
        lines.extend(f"Warning: {warning}" for warning in result.warnings)
        self.summary = QLabel("\n".join(lines))
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        form = QFormLayout()
        self.version = QLineEdit(result.tool_version)
        self.version.setPlaceholderText("For example 3.40, from the tool's start-up banner")
        self.unit = QComboBox()
        self.unit.addItems(list(stability_import.UNITS))
        if result.length_unit in stability_import.UNITS:
            self.unit.setCurrentText(result.length_unit)
            self.unit.setEnabled(False)
        self.offset = NumberBox()
        self.offset.setDecimals(3)
        self.offset.setRange(-100, 100)
        self.offset.setSingleStep(0.01)
        self.offset.setSuffix(" m")
        self.offset.setToolTip(
            "Station of the tool's origin (X = 0), in metres aft of Studio's nose datum"
        )
        form.addRow(f"{result.tool} version", self.version)
        form.addRow(f"{result.tool} length unit", self.unit)
        form.addRow("Tool origin's station", self.offset)
        layout.addLayout(form)
        self.preview = QLabel()
        self.preview.setTextFormat(Qt.PlainText)
        self.preview.setWordWrap(True)
        layout.addWidget(self.preview)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.unit.currentTextChanged.connect(self.update_preview)
        self.offset.valueChanged.connect(self.update_preview)
        self.update_preview()

    def update_preview(self, *args):
        result, unit, origin = self.result, self.unit.currentText(), self.offset.value()
        station = stability_import.to_station(result.neutral_point_x, unit, origin)
        reference = stability_import.to_station(result.reference_x, unit, origin)
        lines = [
            f"Xnp {result.neutral_point_x:g} {unit} → {station:.3f} m aft of the nose",
            f"{stability_import.REFERENCE_LABEL[result.tool]} {result.reference_x:g} {unit} → {reference:.3f} m",
            *stability_import.reference_warnings(result, unit),
        ]
        inside = 0 <= station <= model.AIRFRAME_LENGTH_M
        if not inside:
            lines.append(
                f"The neutral point would be outside the {model.AIRFRAME_LENGTH_M:g} m airframe: check the "
                "length unit and the origin's station."
            )
        self.preview.setText("\n".join(lines))
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(inside)

    def record(self):
        return stability_import.record(
            self.result, self.unit.currentText(), self.offset.value(), self.version.text()
        )


class CGEnvelope(QWidget):
    """Station scale with a synthetic CG interval, a loaded-CG marker and the neutral point in use."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(20)
        self.setAccessibleName("Loaded centre of gravity on the longitudinal station scale")
        self.cg_m = model.AIRFRAME_CG_M
        self.status = "within"
        self.neutral_point_m = stability.airframe().neutral_point_m

    def set_properties(self, properties):
        self.cg_m = properties.cg_m
        self.status = properties.status
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        track = QRectF(8, 8, self.width() - 16, 8)

        def x(station_m):
            return track.left() + track.width() * station_m / model.AIRFRAME_LENGTH_M

        painter.setBrush(QColor("#dce6e9"))
        painter.drawRoundedRect(track, 4, 4)
        forward = x(model.CG_FORWARD_LIMIT_M)
        aft = x(model.CG_AFT_LIMIT_M)
        painter.setBrush(QColor("#3a8b7b"))
        painter.drawRect(QRectF(forward, track.top(), aft - forward, track.height()))
        marker = x(self.cg_m)
        painter.setBrush(QColor("#142d38" if self.status == "within" else "#933d28"))
        painter.drawPolygon(
            QPolygonF([QPointF(marker - 5, 1), QPointF(marker + 5, 1), QPointF(marker, 12)])
        )
        neutral = x(self.neutral_point_m)
        painter.setBrush(QColor("#6b4ea0"))
        painter.drawPolygon(
            QPolygonF([QPointF(neutral - 4, 20), QPointF(neutral + 4, 20), QPointF(neutral, 12)])
        )


class Editor(QWidget):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.project = None
        self.loading = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.metrics = []
        tiles = QHBoxLayout()
        layout.addLayout(tiles)
        for name in ("Installed mass", "Longitudinal CG", "Generation margin", "Battery capacity"):
            box, column = card()
            value = label("", "metric")
            self.metrics.append(value)
            column.addWidget(label(name, "muted"))
            column.addWidget(value)
            tiles.addWidget(box)
        split = QSplitter()
        layout.addWidget(split, 1)
        canvas, left = card()
        left.addWidget(label("Airframe view", "section"))
        self.canvas = AircraftViewport()
        self.canvas.setMinimumHeight(155)
        left.addWidget(self.canvas, 1)
        key = label(
            "Stations measured aft from the nose  ·  Equipment shown on the centreline", "muted"
        )
        key.setWordWrap(True)
        left.addWidget(key)
        cg_section = QVBoxLayout()
        cg_section.setSpacing(2)
        cg_heading = QHBoxLayout()
        cg_heading.addWidget(label("Synthetic airframe CG envelope", "section"))
        cg_heading.addStretch()
        cg_heading.addWidget(label("▼ Loaded CG  ·  ▲ Neutral point", "muted"))
        cg_section.addLayout(cg_heading)
        self.cg_envelope = CGEnvelope()
        cg_section.addWidget(self.cg_envelope)
        self.cg_limits = label(
            f"Forward limit {model.CG_FORWARD_LIMIT_M:.2f} m  ·  "
            f"Aft limit {model.CG_AFT_LIMIT_M:.2f} m",
            "muted",
        )
        self.cg_limits.setWordWrap(True)
        cg_section.addWidget(self.cg_limits)
        self.cg_margin = label()
        self.cg_margin.setWordWrap(True)
        cg_section.addWidget(self.cg_margin)
        self.static_margin = label()
        self.static_margin.setWordWrap(True)
        self.static_margin.setToolTip(
            "Static margin = (neutral point − loaded CG) / wing mean aerodynamic chord. The neutral point comes "
            "from a vortex-lattice model of the assumed wing and tail; fuselage and propeller effects are ignored. "
            "Import neutral point… uses one from AVL or VSPAERO instead."
        )
        margin_row = QHBoxLayout()
        margin_row.addWidget(self.static_margin, 1)
        self.import_button = button("Import neutral point…", lambda: self.import_neutral_point())
        self.import_button.setToolTip(
            "Use the neutral point from AVL stability-derivative output (ST) or a "
            "VSPAERO .stab file"
        )
        self.use_lattice = button("Use Studio lattice", lambda: self.use_studio_lattice())
        self.use_lattice.setToolTip("Return to the neutral point of Studio's own vortex lattice")
        self.use_lattice.setHidden(True)
        margin_row.addWidget(self.import_button, 0, Qt.AlignTop)
        margin_row.addWidget(self.use_lattice, 0, Qt.AlignTop)
        cg_section.addLayout(margin_row)
        self.stability_warning = label()
        self.stability_warning.setWordWrap(True)
        self.stability_warning.setHidden(True)
        cg_section.addWidget(self.stability_warning)
        self.pitch_inertia = label()
        cg_section.addWidget(self.pitch_inertia)
        left.addLayout(cg_section)
        split.addWidget(canvas)
        side, right = card()
        side.setMinimumWidth(255)
        right.setSpacing(6)
        row = QHBoxLayout()
        right.addLayout(row)
        row.addWidget(label("Equipment", "section"))
        row.addStretch()
        row.addWidget(button("+ Add", self.add, "primary"))
        self.parts = QListWidget()
        self.parts.setAccessibleName("Installed equipment")
        self.parts.setMinimumHeight(60)
        right.addWidget(self.parts, 1)
        right.addWidget(label("Installation properties", "section"))
        self.inspector = QWidget()
        form = QFormLayout(self.inspector)
        form.setContentsMargins(0, 0, 0, 0)
        form.setVerticalSpacing(4)
        self.title = QLineEdit()
        self.title.setMaxLength(160)
        self.station = self.measure(0, model.AIRFRAME_LENGTH_M, " m")
        self.mass = self.measure(0, 10000, " kg")
        self.mass.setDecimals(5)
        self.load = self.measure(0, 100000, " W")
        self.load.setDecimals(4)
        self.generation = self.measure(0, 100000, " W")
        self.capacity = self.measure(0, 100000, " Wh")
        self.note = QLineEdit()
        self.note.setMaxLength(240)
        self.note.setToolTip(
            "Where this installation's values come from, such as a datasheet or a measurement. "
            "Saved with the project and shown in exported study evidence."
        )
        self.property_form = form
        self.connected = QCheckBox("Connected to DC bus")
        form.addRow("Name", self.title)
        form.addRow("Station", self.station)
        form.addRow("Mass", self.mass)
        form.addRow("Demand", self.load)
        form.addRow("Generation", self.generation)
        form.addRow("Storage", self.capacity)
        form.addRow("Source or note", self.note)
        form.addRow(self.connected)
        right.addWidget(self.inspector)
        self.remove = button("Remove installation", self.delete)
        right.addWidget(self.remove)
        split.addWidget(side)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)
        split.setSizes([670, 285])
        self.parts.currentRowChanged.connect(self.inspect)
        self.canvas.selected.connect(self.select)
        self.title.editingFinished.connect(self.write)
        self.note.editingFinished.connect(self.write)
        for spin in (self.station, self.mass, self.load, self.generation, self.capacity):
            spin.valueChanged.connect(self.write)
        self.connected.toggled.connect(self.write)

    @staticmethod
    def measure(lo, hi, suffix):
        spin = NumberBox()
        spin.setDecimals(2)
        spin.setRange(lo, hi)
        spin.setSingleStep(0.1 if suffix == " m" else 1)
        spin.setSuffix(suffix)
        spin.setKeyboardTracking(False)
        return spin

    def bind(self, project, identifier=None):
        self.loading = True
        self.project = project
        self.parts.clear()
        for part in project.components:
            item = QListWidgetItem(part.label)
            item.setData(Qt.UserRole, part.id)
            item.setToolTip(model.CATALOG[part.kind].category)
            self.parts.addItem(item)
        self.loading = False
        self.parts.setCurrentRow(0)
        if identifier:
            self.select(identifier)
        self.refresh()
        self.inspect()

    def refresh(self):
        metrics = model.analyze(self.project)
        properties = model.mass_properties(self.project)
        values = [
            f"{properties.mass_kg:,.1f} kg",
            f"{properties.cg_m:.3f} m",
            f"{metrics.margin_w:+,.0f} W",
            f"{metrics.battery_wh:,.0f} Wh",
        ]
        for widget, value in zip(self.metrics, values):
            widget.setText(value)
        direction = {
            "within": "inside limits",
            "forward-limit": "at forward limit",
            "aft-limit": "at aft limit",
            "forward": "forward of limit",
            "aft": "aft of limit",
        }[properties.status]
        if properties.status == "within":
            forward_gap = properties.cg_m - model.CG_FORWARD_LIMIT_M
            aft_gap = model.CG_AFT_LIMIT_M - properties.cg_m
            if not math.isclose(forward_gap, aft_gap, abs_tol=1e-12):
                nearest = "forward" if forward_gap < aft_gap else "aft"
                direction = f"inside limits, nearest {nearest} limit"
        margin_m = properties.margin_m
        margin = f"{margin_m * 1000:+.2g} mm" if 0 < abs(margin_m) < 0.001 else f"{margin_m:+.3f} m"
        self.cg_margin.setText(f"CG margin {margin} · {direction}")
        self.pitch_inertia.setText(f"Pitch inertia {properties.pitch_inertia_kg_m2:,.1f} kg·m²")
        lattice = stability.airframe().neutral_point_m
        imported = stability_import.project_import(self.project)
        neutral = imported.station_m if imported else lattice
        static_margin = stability.static_margin(properties.cg_m, neutral)
        shown = f"Static margin {round(100 * static_margin, 1) or 0.0:+.1f} % MAC"
        self.static_margin.setText(
            f"{shown} from the imported neutral point · imported {neutral:.3f} m ({imported.source()}) · "
            f"Studio lattice {lattice:.3f} m"
            if imported
            else f"{shown} · neutral point {lattice:.3f} m"
        )
        self.cg_envelope.neutral_point_m = neutral
        self.use_lattice.setHidden(imported is None)
        status = stability.margin_status(static_margin)
        warning = {
            "stable": ("", ""),
            "low": (
                "Warning: static margin below 5 % MAC. The synthetic airframe is only weakly stable in "
                "pitch with this loading.",
                "#a64b20",
            ),
            "unstable": (
                "Error: negative static margin. The loaded CG is aft of the neutral point, so the "
                "synthetic airframe would be statically unstable in pitch.",
                "#933d28",
            ),
        }[status]
        self.stability_warning.setText(warning[0])
        self.stability_warning.setStyleSheet(f"color: {warning[1]};" if warning[1] else "")
        self.stability_warning.setHidden(status == "stable")
        envelope_description = (
            f"Loaded CG {values[1]}. {self.cg_limits.text()}. {self.cg_margin.text()}. "
            f"{self.static_margin.text()}." + (f" {warning[0]}" if warning[0] else "")
        )
        self.cg_envelope.setAccessibleDescription(envelope_description)
        self.cg_envelope.setToolTip(envelope_description)
        self.cg_envelope.set_properties(properties)
        self.canvas.set_components(
            [
                {"id": p.id, "name": p.label, "x_m": p.station_m, "y_m": 0, "z_m": 0}
                for p in self.project.components
            ]
        )
        self.canvas.set_selected(self.current.id if self.current else "")

    def import_neutral_point(self, path=None):
        """Configuration → Import neutral point…: read AVL or VSPAERO stability results and use their neutral point.

        A file that holds several results, AVL outputs or VSPAERO cases, first asks which one to use; Cancel there
        changes nothing. A file with one result goes straight to the dialog."""
        if self.project is None:
            return
        if path is None:
            path, _ = QFileDialog.getOpenFileName(
                self,
                "Import neutral point",
                "",
                "Stability results (*.st *.stab *.txt *.out *.dat);;All files (*)",
            )
            if not path:
                return
        name = Path(path).name
        try:
            raw = stability_import.read_bytes(path)
            choices = stability_import.results(raw, name)
            index = 0
            if len(choices) > 1:
                choice, chosen = QInputDialog.getItem(
                    self,
                    "Import neutral point",
                    f"{name} holds {len(choices)} results. Choose the one to use:",
                    list(choices),
                    0,
                    False,
                )
                if not chosen:
                    return
                index = choices.index(choice)
            result = stability_import.read_stability(raw, name, index)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Import neutral point", str(exc))
            return
        dialog = NeutralPointDialog(result, self)
        if dialog.exec() == QDialog.Accepted:
            self.project.imported_neutral_point = dialog.record()
            self.refresh()
            self.changed.emit()

    def use_studio_lattice(self):
        """Use Studio lattice: return the static margin to the neutral point Studio computes."""
        if self.project is None or self.project.imported_neutral_point is None:
            return
        self.project.imported_neutral_point = None
        self.refresh()
        self.changed.emit()

    @property
    def current(self):
        idx = self.parts.currentRow()
        return (
            self.project.components[idx]
            if self.project and 0 <= idx < len(self.project.components)
            else None
        )

    def select(self, identifier):
        for i, part in enumerate(self.project.components):
            if part.id == identifier:
                self.parts.setCurrentRow(i)
                break

    def inspect(self, *args):
        if self.loading:
            return
        p = self.current
        self.inspector.setEnabled(bool(p))
        self.remove.setEnabled(bool(p))
        self.loading = True
        try:
            self.canvas.set_selected(p.id if p else "")
            self.title.setText(p.label if p else "")
            self.note.setText(p.override_note if p else "")
            self.station.setValue(p.station_m if p else 0)
            spec = model.effective_spec(p) if p else None
            self.mass.setValue(spec.mass_kg if spec else 0)
            self.load.setValue(spec.power_w if spec else 0)
            self.generation.setValue(spec.supply_w if spec else 0)
            self.capacity.setValue(spec.capacity_wh if spec else 0)
            self.property_form.setRowVisible(self.generation, bool(spec and spec.role == "source"))
            self.property_form.setRowVisible(self.capacity, bool(spec and spec.role == "storage"))
            self.connected.setChecked(bool(p and p.enabled))
            self.shown_ratings = {
                spin: spin.value()
                for spin in (self.station, self.mass, self.load, self.generation, self.capacity)
            }
        finally:
            self.loading = False

    def commit_pending(self):
        """Apply inspector text that is still being typed.

        The spin boxes do not track keystrokes and the name applies on Enter or focus
        change, so a value typed just before Save, Open, New or Close would otherwise be lost.
        """
        if self.loading or self.current is None:
            return
        for spin in (self.station, self.mass, self.load, self.generation, self.capacity):
            spin.interpretText()
        self.write()

    def write(self, *args):
        p = self.current
        if self.loading or p is None:
            return
        spec = model.CATALOG[p.kind]
        name = self.title.text().strip()
        try:  # the project file's rule, so a non-breaking space is allowed (review finding SC-07)
            model.check_name(name, "Component label")
        except ValueError:
            name = p.label
        self.title.setText(name)
        note = self.note.text().strip()
        try:  # empty clears the note (review finding SC-08)
            if note:
                model.check_name(note, "Override note", 240)
        except ValueError:
            note = p.override_note
        self.note.setText(note)

        # A rounded display must not overwrite exact catalogue values on an unrelated edit.
        def override(spin, prior, catalogue_value):
            if spin.value() == self.shown_ratings[spin]:
                return prior
            return None if spin.value() == round(catalogue_value, spin.decimals()) else spin.value()

        station = (
            p.station_m
            if self.station.value() == self.shown_ratings[self.station]
            else self.station.value()
        )
        mass = override(self.mass, p.mass_kg, spec.mass_kg)
        load = override(self.load, p.power_w, spec.power_w)
        generation = (
            override(self.generation, p.generation_w, spec.supply_w)
            if spec.role == "source"
            else None
        )
        capacity = (
            override(self.capacity, p.capacity_wh, spec.capacity_wh)
            if spec.role == "storage"
            else None
        )
        values = name, station, self.connected.isChecked(), mass, load, generation, capacity, note
        if (
            p.label,
            p.station_m,
            p.enabled,
            p.mass_kg,
            p.power_w,
            p.generation_w,
            p.capacity_wh,
            p.override_note,
        ) == values:
            return
        (
            p.label,
            p.station_m,
            p.enabled,
            p.mass_kg,
            p.power_w,
            p.generation_w,
            p.capacity_wh,
            p.override_note,
        ) = values
        for spin in self.shown_ratings:
            self.shown_ratings[spin] = spin.value()
        self.parts.currentItem().setText(p.label)
        self.refresh()
        self.changed.emit()

    def install_component(self, kind):
        if self.project is None:
            return None
        if len(self.project.components) >= 500:
            QMessageBox.information(
                self, "Equipment limit", "This project contains 500 installations."
            )
            return None
        part = model.make_component(kind)
        self.project.components.append(part)
        self.bind(self.project, part.id)
        self.changed.emit()
        return part

    def add(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Add equipment")
        dialog.resize(870, 580)
        items = QVBoxLayout(dialog)
        choices = LibraryPanel(dialog)
        items.addWidget(choices)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        buttons.rejected.connect(dialog.reject)
        items.addWidget(buttons)
        choices.install_requested.connect(lambda _kind: dialog.accept())
        choices.search.setFocus()
        if dialog.exec() == QDialog.Accepted:
            self.install_component(choices.selected_kind)
        dialog.deleteLater()

    def confirm_removal(self, part):
        box = QMessageBox(
            QMessageBox.Question,
            "Remove installation",
            f"Remove {part.label} from this aircraft?",
            QMessageBox.Yes | QMessageBox.No,
            self,
        )
        box.setTextFormat(Qt.PlainText)  # labels come from shared project files
        return box.exec() == QMessageBox.Yes

    def delete(self):
        part = self.current
        if part is None:
            return
        if self.confirm_removal(part):
            self.project.components.remove(part)
            self.bind(self.project)
            self.changed.emit()
