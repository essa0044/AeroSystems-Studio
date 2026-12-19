"""Explore voltage, current and loss on one regulated DC branch."""

import csv
import io

from PySide6.QtCore import QIODevice, QSaveFile, QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .dc_feeder import Feeder, calculate_feeder, export_rows
from .model import effective_spec
from .number_box import NumberBox
from .theme import button, caption, card, label, warn


def _quantity(low, high, value, suffix, decimals=2):
    spin = NumberBox()
    spin.setDecimals(decimals)
    spin.setRange(low, high)
    spin.setValue(value)
    spin.setSuffix(suffix)
    return spin


def _field(grid, row, col, name, control):
    grid.addWidget(caption(name, control), row * 2, col)
    grid.addWidget(control, row * 2 + 1, col)


def _note():
    note = label("", "muted")
    note.setWordWrap(True)
    note.setTextFormat(Qt.PlainText)
    return note


class FeederPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.project = None
        self.parts = {}
        self.bench_load_w = 9.52
        self.case = self.result = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 5, 0)

        circuit, top = card()
        layout.addWidget(circuit)
        top.addWidget(label("Source → copper pair → converter → instrument", "section"))
        grid = QGridLayout()
        top.addLayout(grid)
        self.mode = QComboBox()
        self.mode.addItems(("12 V reference bench", "Installed equipment"))
        self.area = _quantity(0.01, 100, 1, " mm²")
        self.source = QComboBox()
        self.load = QComboBox()
        for box in (self.source, self.load):
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.voltage = _quantity(0.1, 1000, 12, " V")
        self.rail = _quantity(0.1, 1000, 5, " V")
        self.demand = _quantity(0, 100000, self.bench_load_w, " W", 3)
        self.efficiency = _quantity(0.1, 100, 80, " %")
        self.extra = _quantity(0, 1000, 0, " m")
        self.drop = _quantity(0.1, 49.9, 3, " %")
        for i, (name, control) in enumerate(
            (
                ("Circuit", self.mode),
                ("Conductor area", self.area),
                ("Installed source", self.source),
                ("Installed load", self.load),
                ("Source voltage", self.voltage),
                ("Regulated rail", self.rail),
                ("Load demand", self.demand),
                ("Converter efficiency", self.efficiency),
                ("Extra one-way routing", self.extra),
                ("Allowed feeder drop", self.drop),
            )
        ):
            _field(grid, i // 2, i % 2, name, control)
        self.route = _note()
        top.addWidget(self.route)

        results, details = card()
        layout.addWidget(results)
        header = QHBoxLayout()
        details.addLayout(header)
        header.addWidget(label("Branch power balance", "section"))
        header.addStretch()
        self.export = button("Export calculation…", self.export_csv)
        header.addWidget(self.export)
        self.balance = label("", "metric")
        self.balance.setWordWrap(True)
        details.addWidget(self.balance)
        self.currents = _note()
        self.sizing = _note()
        self.status = _note()
        for note in (self.currents, self.sizing, self.status):
            details.addWidget(note)
        layout.addStretch()
        self.demand.valueChanged.connect(self.update_bench_demand)
        for spin in (self.voltage, self.rail, self.efficiency, self.area, self.extra, self.drop):
            spin.valueChanged.connect(self.refresh)
        for combo in (self.mode, self.source, self.load):
            combo.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def update_bench_demand(self, value):
        if self.mode.currentIndex() == 0:
            self.bench_load_w = value
            self.refresh()

    def bind(self, project):
        self.project = project
        self.parts = {part.id: part for part in project.components if part.enabled}
        sources, loads = [], []
        for part in self.parts.values():
            spec = effective_spec(part)
            if spec.role in ("source", "storage"):
                sources.append(part)
            if spec.power_w > 0:
                loads.append(part)
        for control, parts in ((self.source, sources), (self.load, loads)):
            selected = control.currentData()
            with QSignalBlocker(control):
                control.clear()
                for part in parts:
                    control.addItem(part.label, part.id)
                control.setCurrentIndex(max(0, control.findData(selected)) if parts else -1)
        self.refresh()

    def refresh(self, *_):
        installed = self.mode.currentIndex() == 1
        self.source.setEnabled(installed)
        self.load.setEnabled(installed)
        self.demand.setReadOnly(installed)
        source_limit = None
        base_length = 2.9
        self.case = self.result = None
        self.export.setEnabled(False)
        self.currents.clear()
        self.sizing.clear()
        self.status.clear()
        if installed:
            src = self.parts.get(self.source.currentData())
            load = self.parts.get(self.load.currentData())
            if src is None or load is None:
                with QSignalBlocker(self.demand):
                    self.demand.setValue(0)
                self.route.clear()
                self.balance.setText("Connect a source and a load in Configuration.")
                return
            src_spec = effective_spec(src)
            source_limit = (
                src_spec.battery_limit_w if src_spec.role == "storage" else src_spec.supply_w
            )
            base_length = abs(src.station_m - load.station_m)
            load_w = effective_spec(load).power_w
            reason = f"Station separation |{src.station_m:g} − {load.station_m:g}|"
        else:
            load_w = self.bench_load_w
            reason = "Bench separation"
        with QSignalBlocker(self.demand):
            self.demand.setValue(load_w)
        route = base_length + self.extra.value()
        self.route.setText(
            f"{reason} = {base_length:g} m. Each copper conductor runs {route:g} m "
            f"including extra routing. Total loop length {2 * route:g} m at 20 °C."
        )
        self.case = Feeder(
            self.voltage.value(),
            self.rail.value(),
            load_w,
            self.efficiency.value() / 100,
            route,
            self.area.value(),
            self.drop.value() / 100,
        )
        try:
            r = calculate_feeder(self.case)
        except ValueError as exc:
            self.balance.setText(str(exc))
            return
        self.result = r
        self.export.setEnabled(True)
        self.balance.setText(f"{r.source_w:,.3f} W source  →  {load_w:,.3f} W load")
        self.currents.setText(
            f"Source current {r.source_a:.4g} A · Load current {r.load_a:.4g} A\n"
            f"Converter input {r.converter_input_v:.4g} V · Regulated output {self.case.rail_v:g} V\n"
            f"Wire loss {r.wire_loss_w:.4g} W · Converter loss {r.converter_loss_w:.4g} W"
        )
        drop_v = self.case.source_v - r.converter_input_v
        verdict = "within" if self.case.area_mm2 >= r.minimum_area_mm2 else "above"
        self.sizing.setText(
            f"Feeder drop {drop_v:.4g} V ({100 * drop_v / self.case.source_v:.3g}%), "
            f"{verdict} the {self.drop.value():g}% budget. Minimum area for this drop budget "
            f"{r.minimum_area_mm2:.4g} mm² per conductor."
        )
        notes = [
            "Steady-state branch calculation. Converter efficiency and regulated voltage are assumptions."
        ]
        if source_limit is not None:
            available = "exceeds" if r.source_w > source_limit else "is within"
            notes.insert(
                0,
                f"Required input power {available} the selected source's {source_limit:g} W rating.",
            )
        self.status.setText(" ".join(notes))

    def export_csv(self):
        if self.result is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export feeder calculation", "dc-feeder.csv", "CSV files (*.csv)"
        )
        if not path:
            return
        installed = (
            (self.source.currentData(), self.load.currentData())
            if self.mode.currentIndex() == 1
            else ()
        )
        data = io.StringIO(newline="")
        csv.writer(data).writerows(
            export_rows(self.case, self.result, self.mode.currentText(), *installed)
        )
        raw = data.getvalue().encode("utf-8")
        file = QSaveFile(path)
        if not file.open(QIODevice.WriteOnly) or file.write(raw) != len(raw) or not file.commit():
            warn(self, "Export failed", file.errorString())
