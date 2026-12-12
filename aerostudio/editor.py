from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QHBoxLayout, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QSplitter, QVBoxLayout, QWidget)

from . import model
from .library_panel import LibraryPanel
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
        self.parts.setAccessibleName("Installed equipment")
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
        self.mass.setDecimals(5)
        self.load = self.measure(0, 100000, " W")
        self.load.setDecimals(4)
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
            self.property_form.setRowVisible(self.generation, bool(spec and spec.role == "source"))
            self.property_form.setRowVisible(self.capacity, bool(spec and spec.role == "storage"))
            self.connected.setChecked(bool(p and p.enabled))
            self.shown_ratings = {spin:spin.value() for spin in (
                self.station,self.mass,self.load,self.generation,self.capacity)}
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
        if not name or not name.isprintable():
            name = p.label
        self.title.setText(name)
        # A rounded display must not overwrite exact catalogue values on an unrelated edit.
        def override(spin, prior, catalogue_value):
            if spin.value() == self.shown_ratings[spin]:
                return prior
            return None if spin.value() == round(catalogue_value, spin.decimals()) else spin.value()

        station = p.station_m if self.station.value() == self.shown_ratings[self.station] else self.station.value()
        mass = override(self.mass,p.mass_kg,spec.mass_kg)
        load = override(self.load,p.power_w,spec.power_w)
        generation = override(self.generation,p.generation_w,spec.supply_w) if spec.role == "source" else None
        capacity = override(self.capacity,p.capacity_wh,spec.capacity_wh) if spec.role == "storage" else None
        values = name, station, self.connected.isChecked(), mass, load, generation, capacity
        if (p.label, p.station_m, p.enabled, p.mass_kg, p.power_w, p.generation_w, p.capacity_wh) == values:
            return
        p.label, p.station_m, p.enabled, p.mass_kg, p.power_w, p.generation_w, p.capacity_wh = values
        for spin in self.shown_ratings:
            self.shown_ratings[spin] = spin.value()
        self.parts.currentItem().setText(p.label)
        self.refresh()
        self.changed.emit()

    def install_component(self,kind):
        if self.project is None:
            return None
        if len(self.project.components) >= 500:
            QMessageBox.information(self, "Equipment limit", "This project contains 500 installations.")
            return None
        part = model.make_component(kind)
        self.project.components.append(part)
        self.bind(self.project,part.id)
        self.changed.emit()
        return part

    def add(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Add equipment")
        dialog.resize(870,580)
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
        box = QMessageBox(QMessageBox.Question, "Remove installation",
                          f"Remove {part.label} from this aircraft?", QMessageBox.Yes | QMessageBox.No, self)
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
