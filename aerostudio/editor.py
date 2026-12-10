from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QSplitter, QVBoxLayout, QWidget)

from . import model
from .theme import button, card, label
from .viewport import AircraftViewport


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
        left.addWidget(self.canvas, 1)
        key = label("Stations measured aft from the nose  ·  Equipment shown on the centreline", "muted")
        key.setWordWrap(True)
        left.addWidget(key)
        split.addWidget(canvas)
        side, right = card()
        side.setMinimumWidth(255)
        row = QHBoxLayout()
        right.addLayout(row)
        row.addWidget(label("Equipment", "section"))
        row.addStretch()
        row.addWidget(button("+ Add", self.add, "primary"))
        self.parts = QListWidget()
        self.parts.setMinimumHeight(68)
        right.addWidget(self.parts, 1)
        right.addWidget(label("Installation properties", "section"))
        self.inspector = QWidget()
        form = QFormLayout(self.inspector)
        form.setContentsMargins(0, 0, 0, 0)
        self.title = QLineEdit()
        self.title.setMaxLength(160)
        self.station = self.measure(0, model.AIRFRAME_LENGTH_M, " m")
        self.mass = self.measure(0, 10000, " kg")
        self.load = self.measure(0, 100000, " W")
        self.generation = self.measure(0, 100000, " W")
        self.capacity = self.measure(0, 100000, " Wh")
        self.property_form = form
        self.connected = QCheckBox("Connected to DC bus")
        form.addRow("Name", self.title)
        form.addRow("Station", self.station)
        form.addRow("Mass", self.mass)
        form.addRow("Demand", self.load)
        form.addRow("Generation", self.generation)
        form.addRow("Storage", self.capacity)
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
        for spin in (self.station, self.mass, self.load, self.generation, self.capacity):
            spin.valueChanged.connect(self.write)
        self.connected.toggled.connect(self.write)

    @staticmethod
    def measure(lo, hi, suffix):
        spin = QDoubleSpinBox()
        spin.setDecimals(2)
        spin.setRange(lo, hi)
        spin.setSingleStep(.1 if suffix == " m" else 1)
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
        values = [f"{metrics.mass_kg:,.1f} kg", f"{metrics.cg_m:.3f} m",
                  f"{metrics.margin_w:+,.0f} W", f"{metrics.battery_wh:,.0f} Wh"]
        for widget, value in zip(self.metrics, values):
            widget.setText(value)
        self.canvas.set_components([{"id": p.id, "name": p.label, "x_m": p.station_m, "y_m": 0,
                                     "z_m": 0} for p in self.project.components])
        self.canvas.set_selected(self.current.id if self.current else "")

    @property
    def current(self):
        idx = self.parts.currentRow()
        return self.project.components[idx] if self.project and 0 <= idx < len(self.project.components) else None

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
            self.station.setValue(p.station_m if p else 0)
            spec = model.effective_spec(p) if p else None
            self.mass.setValue(spec.mass_kg if spec else 0)
            self.load.setValue(spec.power_w if spec else 0)
            self.generation.setValue(spec.supply_w if spec else 0)
            self.capacity.setValue(spec.capacity_wh if spec else 0)
            self.property_form.setRowVisible(self.generation, bool(p and p.kind == "generator"))
            self.property_form.setRowVisible(self.capacity, bool(p and p.kind == "battery"))
            self.connected.setChecked(bool(p and p.enabled))
        finally:
            self.loading = False

    def write(self, *args):
        p = self.current
        if self.loading or p is None:
            return
        spec = model.CATALOG[p.kind]
        name = self.title.text().strip()
        if not name or not name.isprintable():
            name = p.label
        self.title.setText(name)
        mass = None if self.mass.value() == spec.mass_kg else self.mass.value()
        load = None if self.load.value() == spec.power_w else self.load.value()
        generation = self.generation.value() if p.kind == "generator" and self.generation.value() != spec.supply_w else None
        capacity = self.capacity.value() if p.kind == "battery" and self.capacity.value() != spec.capacity_wh else None
        values = name, self.station.value(), self.connected.isChecked(), mass, load, generation, capacity
        if (p.label, p.station_m, p.enabled, p.mass_kg, p.power_w, p.generation_w, p.capacity_wh) == values:
            return
        p.label, p.station_m, p.enabled, p.mass_kg, p.power_w, p.generation_w, p.capacity_wh = values
        self.parts.currentItem().setText(p.label)
        self.refresh()
        self.changed.emit()

    def add(self):
        if len(self.project.components) >= 500:
            QMessageBox.information(self, "Equipment limit", "This project contains 500 installations.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Add equipment")
        dialog.setMinimumWidth(345)
        items = QVBoxLayout(dialog)
        items.addWidget(label("Component library", "section"))
        choices = QComboBox()
        for kind, spec in model.CATALOG.items():
            choices.addItem(spec.name, kind)
        items.addWidget(choices)
        detail = label("", "muted")
        detail.setWordWrap(True)
        items.addWidget(detail)
        def describe():
            s = model.CATALOG[choices.currentData()]
            pieces = [s.category, f"{s.mass_kg:g} kg", f"{s.station_m:g} m station"]
            if s.supply_w:
                pieces.append(f"{s.supply_w:g} W generation")
            if s.capacity_wh:
                pieces.append(f"{s.capacity_wh:g} Wh storage")
            if s.power_w:
                pieces.append(f"{s.power_w:g} W demand")
            detail.setText("   ·   ".join(pieces))
        choices.currentIndexChanged.connect(describe)
        describe()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Install component")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        items.addWidget(buttons)
        if dialog.exec() == QDialog.Accepted:
            part = model.make_component(choices.currentData())
            self.project.components.append(part)
            self.bind(self.project, part.id)
            self.changed.emit()

    def delete(self):
        part = self.current
        if part is None:
            return
        if QMessageBox.question(self, "Remove installation", f"Remove {part.label} from this aircraft?") == QMessageBox.Yes:
            self.project.components.remove(part)
            self.bind(self.project)
            self.changed.emit()
