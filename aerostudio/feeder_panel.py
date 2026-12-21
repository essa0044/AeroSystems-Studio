"""Explore voltage, current and loss on one regulated DC branch."""

import csv
import io

from PySide6.QtCore import QIODevice, QSaveFile, QSignalBlocker
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QVBoxLayout,
    QWidget,
)

from .dc_feeder import Feeder, calculate_feeder, export_rows
from .model import effective_spec
from .number_box import NumberBox
from .page import Columns, Disclosure, Fields, Notice, Prose, scrolling, sources, title_row
from .theme import button, card, label, warn


def _quantity(low, high, value, suffix, decimals=2):
    spin = NumberBox()
    spin.setDecimals(decimals)
    spin.setRange(low, high)
    spin.setValue(value)
    spin.setSuffix(suffix)
    return spin


class FeederPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.project = None
        self.parts = {}
        self.bench_load_w = 9.52
        self.case = self.result = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        layout = scrolling(outer)
        layout.addWidget(Columns(self._circuit_card(), self._result_card()))
        layout.addStretch(1)
        self.demand.valueChanged.connect(self.update_bench_demand)
        for spin in (self.voltage, self.rail, self.efficiency, self.area, self.extra, self.drop):
            spin.valueChanged.connect(self.refresh)
        for combo in (self.mode, self.source, self.load):
            combo.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def _circuit_card(self):
        """The cable and what it feeds. The voltages, the efficiency and the drop limit are in a closed row."""
        frame, col = card()
        col.addWidget(label("Circuit", "section"))
        col.addWidget(
            Prose("Current runs from the source through a copper pair and a converter to the load.")
        )
        self.mode = QComboBox()
        self.mode.addItems(("12 V reference bench", "Installed equipment"))
        self.source, self.load = QComboBox(), QComboBox()
        for box in (self.source, self.load):
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.area = _quantity(0.01, 100, 1, " mm²")
        self.demand = _quantity(0, 100000, self.bench_load_w, " W", 3)
        self.extra = _quantity(0, 1000, 0, " m")
        self.voltage = _quantity(0.1, 1000, 12, " V")
        self.rail = _quantity(0.1, 1000, 5, " V")
        self.efficiency = _quantity(0.1, 100, 80, " %")
        self.drop = _quantity(0.1, 49.9, 3, " %")
        circuit, cable = Fields(least=215), Fields(least=130)
        self.installed_fields = Fields(least=215)  # hidden for the bench
        limits = Fields(least=130)
        for place, name, control in (
            (circuit, "Circuit", self.mode),
            (self.installed_fields, "Installed source", self.source),
            (self.installed_fields, "Installed load", self.load),
            (cable, "Conductor area", self.area),
            (cable, "Load demand", self.demand),
            (cable, "Extra one-way routing", self.extra),
            (limits, "Source voltage", self.voltage),
            (limits, "Regulated rail", self.rail),
            (limits, "Converter efficiency", self.efficiency),
            (limits, "Allowed feeder drop", self.drop),
        ):
            place.add(name, control)
            control.setAccessibleName(name)
        for fields in (circuit, self.installed_fields, cable):
            col.addWidget(fields)
        self.route = Prose()
        col.addWidget(self.route)
        col.addWidget(Disclosure("Voltages, efficiency and drop limit", limits))
        col.addStretch(1)
        return frame

    def _result_card(self):
        """What the source must supply, and where the difference goes."""
        frame, col = card()
        self.export = button("Export calculation…", self.export_csv)
        col.addLayout(title_row("Branch power balance", self.export))
        self.balance = label("", "metric")
        self.balance.setWordWrap(True)
        col.addWidget(self.balance)
        self.sizing = Notice()  # whether the cable keeps to the drop limit
        col.addWidget(self.sizing)
        self.warning = Notice(warning=True)  # a cable or a source that is too small
        col.addWidget(self.warning)
        self.readings = Fields(least=125)
        col.addWidget(self.readings)
        self.source_current, self.input_voltage, self.wire_loss, self.converter_loss = (
            self.readings.add(title, label("—", "metric"))
            for title in ("Source current", "Converter input", "Wire loss", "Converter loss")
        )
        self.supply = Prose()
        col.addWidget(self.supply)
        self.figures = (self.balance, self.export, self.readings, self.supply)
        col.addWidget(
            sources(
                "Steady-state branch calculation. The voltages, the converter efficiency and the drop limit are "
                "assumptions.",
                "Annealed copper at 20 °C, 1/58 Ω·mm²/m, from the NBS Copper Wire Tables, Circular 31. The loop is "
                "twice the one-way length.",
                "Left out: connectors, heating, how much current the insulation allows, and protection. The minimum "
                "area answers only the question of the voltage drop.",
            )
        )
        col.addStretch(1)
        return frame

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
        self.installed_fields.setVisible(installed)
        self.demand.setReadOnly(installed)
        source_limit = None
        base_length = 2.9
        self.case = self.result = None
        if installed:
            src = self.parts.get(self.source.currentData())
            load = self.parts.get(self.load.currentData())
            if src is None or load is None:
                with QSignalBlocker(self.demand):
                    self.demand.setValue(0)
                self.route.clear()
                self._refuse("Connect a source and a load in Configuration.")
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
            self._refuse(str(exc))
            return
        self.result = r
        for widget in self.figures:
            widget.show()
        self.balance.setText(f"{r.source_w:,.3f} W source  →  {load_w:,.3f} W load")
        self.source_current.setText(f"{r.source_a:.4g} A")
        self.input_voltage.setText(f"{r.converter_input_v:.4g} V")
        self.wire_loss.setText(f"{r.wire_loss_w:.4g} W")
        self.converter_loss.setText(f"{r.converter_loss_w:.4g} W")
        supply = f"The load takes {r.load_a:.4g} A at {self.case.rail_v:g} V."
        drop_v = self.case.source_v - r.converter_input_v
        enough = self.case.area_mm2 >= r.minimum_area_mm2
        sizing = (
            f"Feeder drop {drop_v:.4g} V ({100 * drop_v / self.case.source_v:.3g} %), "
            f"{'within' if enough else 'above'} the {self.drop.value():g} % budget. Minimum area for this budget: "
            f"{r.minimum_area_mm2:.4g} mm² per conductor."
        )
        self.sizing.setText(sizing if enough else "")
        warnings = [] if enough else [sizing]
        if source_limit is not None:
            rating = f"the selected source's {source_limit:g} W rating."
            if r.source_w > source_limit:
                warnings.append(f"The required input power exceeds {rating}")
            else:
                supply += f" The required input power is within {rating}"
        self.warning.setText("\n".join(warnings))
        self.supply.setText(supply)

    def _refuse(self, reason):
        """Say why there is no operating point, in place of its figures."""
        for widget in self.figures:
            widget.hide()
        self.sizing.clear()
        self.warning.setText(reason)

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
