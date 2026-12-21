"""Editable electrical load schedules and per-case worksheet results."""

import math
from collections import Counter

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHeaderView,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import model
from .load_analysis import CONTINUOUS_UTILIZATION_GUIDELINE_PCT, analyze_loads, failure_sources
from .number_box import NumberBox
from .page import Columns, Disclosure, Fields, Notice, Prose, rows, scrolling, sources, whole_rows
from .theme import card, label
from .workspaces import WORKSPACES_BY_KEY

SCENARIO_WORKSPACE = WORKSPACES_BY_KEY["systems"].label


PHASES = dict(
    zip(
        model.LOAD_PHASES,
        (
            "Ground",
            "Engine start",
            "Taxi",
            "Take-off and climb",
            "Cruise",
            "Approach and landing",
            "Emergency",
        ),
    )
)
BANDS = dict(zip(model.LOAD_TIME_BANDS, ("5 s", "5 min", "Continuous")))
BUSES = dict(zip(model.LOAD_BUSES, ("Main", "Essential")))
STATES = {
    "normal": "Normal",
    "generator_failed": "Single source failed",
    "emergency": "Emergency · battery only",
}
POWER_COLUMNS = ("Demand (W)", "Served (W)", "Shed (W)", "Shortfall (W)")


def _combo(name, options=()):
    control = QComboBox()
    control.setAccessibleName(name)
    control.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    control.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    control.setMinimumWidth(104)
    for key, title in options:
        control.addItem(title, key)
    return control


def _table(name, columns):
    table = QTableWidget(0, len(columns))
    table.setAccessibleName(name)
    table.setHorizontalHeaderLabels(columns)
    table.horizontalHeaderItem(len(columns) - 2).setToolTip("Main-bus demand switched off.")
    table.horizontalHeaderItem(len(columns) - 1).setToolTip(
        "Essential-bus demand that could not be served."
    )
    table.setAlternatingRowColors(True)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
    table.verticalHeader().hide()
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeToContents)
    header.setSectionResizeMode(0, QHeaderView.Stretch)
    return table


def _message(text=""):
    widget = label(text, "muted")
    widget.setTextFormat(Qt.PlainText)
    widget.setWordWrap(True)
    return widget


def _battery_detail(analysis):
    reserve = analysis.battery_endurance
    if reserve is None:
        return ""
    rows = []
    for pack in reserve.initial_dispatch:
        profile = pack.profile
        if profile is None:
            rows.append(
                f"Ideal storage · {pack.rated_wh:,.1f} Wh at {pack.power_w:,.1f} W. "
                "Assumes fixed capacity at every load and temperature."
            )
            continue
        estimate = pack.estimate
        current = pack.power_w / profile.nominal_voltage_v
        rows.append(
            f"{profile.name} · starts at {pack.power_w:,.1f} W ({current:.3g} A at "
            f"{profile.nominal_voltage_v:g} V nominal) · "
            f"{pack.usable_wh:,.1f} Wh usable at this draw from {pack.rated_wh:,.1f} Wh rated."
        )
        if estimate is not None:
            rows.append(
                f"Capacity factors at initial draw · rate ×{estimate.rate_factor:.3f} "
                f"· temperature ×{estimate.temperature_factor:.3f}."
            )
        fit_currents = [rate.current_a for rate in profile.rates if rate.used_for_fit]
        temperatures = [point.temperature_c for point in profile.temperature_points]
        ranges = [f"rate {min(fit_currents):g} to {max(fit_currents):g} A"] if fit_currents else []
        if temperatures:
            ranges.append(f"temperature {min(temperatures):g} to {max(temperatures):g} °C")
        if ranges:
            rows.append(
                f"Datasheet fit ranges · {' · '.join(ranges)} · "
                f"{profile.cutoff_voltage_v:g} V datasheet cutoff."
            )
    if any(pack.profile is not None for pack in reserve.initial_dispatch):
        rows.append("Pack temperature is held at ambient.")
    return "\n".join(rows)


def _power_cells(result):
    return tuple(
        f"{value:,.1f}"
        for value in (result.requested_w, result.served_w, result.shed_w, result.shortfall_w)
    )


def _fill_table(table, rows, numeric_start):
    table.setRowCount(len(rows))
    for row_index, values in enumerate(rows):
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if column >= numeric_start:
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            table.setItem(row_index, column, item)


def _update_installations(combo, parts):
    counts = Counter(part.label for part in parts)
    seen = Counter()
    choices = []
    for part in parts:
        seen[part.label] += 1
        title = part.label
        if counts[part.label] > 1:
            title += f" ({seen[part.label]})"
        if not part.enabled:
            title += " · disconnected"
        choices.append((part.id, title))
    if choices == [
        (combo.itemData(index), combo.itemText(index)) for index in range(combo.count())
    ]:
        return
    selected = combo.currentData()
    with QSignalBlocker(combo):
        combo.clear()
        for identifier, title in choices:
            combo.addItem(title, identifier)
        if choices:
            combo.setCurrentIndex(max(0, combo.findData(selected)))


class LoadPanel(QWidget):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.project = None
        self.result = None
        self._loads = {}
        self._shown_target = None
        self._shown_ambient = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        layout = scrolling(outer)
        layout.addWidget(Columns(self._case_card(), self._result_card()))
        layout.addStretch(1)
        for widget in (self.phase, self.band, self.state, self.failed_source):
            widget.currentIndexChanged.connect(self._render_case)
        for widget in (self.bus, self.priority, self.load_band):
            widget.currentIndexChanged.connect(self._write_load)
        self.load.currentIndexChanged.connect(self._read_load)
        self.target.valueChanged.connect(self._write_target)
        self.ambient.valueChanged.connect(self._write_ambient)
        self.bind(None)

    def _case_card(self):
        """What is asked of the supplies. A field that the electrical state does not use is hidden."""
        frame, col = card()
        col.addWidget(label("Analysis case", "section"))
        col.addWidget(
            Prose(
                "Choose a moment of the flight and what has failed. The page shows which equipment stays powered."
            )
        )
        self.phase = _combo("Case flight phase", PHASES.items())
        self.state = _combo("Electrical state", STATES.items())
        self.failed_source = _combo("Failed source")
        self.failed_source.setPlaceholderText("No connected source")
        self.target = NumberBox()
        self.target.setAccessibleName("Emergency endurance target")
        self.target.setDecimals(1)
        self.target.setRange(model.MIN_EMERGENCY_TARGET_MIN, model.MAX_EMERGENCY_TARGET_MIN)
        self.target.setSuffix(" min")
        self.target.setKeyboardTracking(False)
        self.target.setToolTip("How long the battery must carry the essential loads on its own.")
        self.band = _combo("Case time band", BANDS.items())
        self.band.setToolTip("5 s includes all loads. 5 min includes 5 min and continuous loads.")
        self.ambient = NumberBox()
        self.ambient.setAccessibleName("Ambient temperature")
        self.ambient.setRange(-80, 80)
        self.ambient.setSuffix(" °C")
        self.ambient.setKeyboardTracking(False)
        self.ambient.setToolTip(
            f"Shared with the {SCENARIO_WORKSPACE} scenario. Battery calculations use ambient as pack temperature."
        )
        self.case_fields = []
        for pairs in (
            (("Flight phase", self.phase), ("Electrical state", self.state)),
            (("Failed source", self.failed_source),),
            (("Endurance target", self.target),),
            (("Time band", self.band), ("Ambient temperature", self.ambient)),
        ):
            fields = Fields(least=215)
            for title, control in pairs:
                fields.add(title, control)
            self.case_fields.append(fields)
            col.addWidget(fields)
        col.addStretch(1)
        return frame

    def _result_card(self):
        """Whether the supplies carry the loads. The loads themselves and their schedule are in closed rows."""
        frame, col = card()
        col.addWidget(label("Power for the loads", "section"))
        self.verdict = Notice()
        col.addWidget(self.verdict)
        self.warning = Notice(
            warning=True
        )  # power that is missing, or battery data that is stretched
        col.addWidget(self.warning)
        readings = Fields(least=150)
        col.addWidget(readings)
        self.generation_caption, self.battery_caption = label("", "muted"), label("", "muted")
        self.generation, self.battery, self.endurance, self.utilization = (
            readings.add(title, label("—", "metric"))
            for title in (
                self.generation_caption,
                self.battery_caption,
                "Battery endurance",
                "Generator use",
            )
        )
        self.endurance.setToolTip("Assumes a fully charged battery and sustained served load.")
        self.note = Prose()
        col.addWidget(self.note)
        self.buses = _table("Bus totals", ("Bus", *POWER_COLUMNS))
        col.addWidget(whole_rows(self.buses))
        self.active = _table("Active loads", ("Load", "Bus", "Priority", *POWER_COLUMNS))
        self.active_row = Disclosure("Active loads", whole_rows(self.active, 12))
        self.battery_detail = _message()
        self.battery_detail.setAccessibleName("Battery endurance assumptions")
        self.battery_row = Disclosure("Battery in detail", self.battery_detail)
        col.addLayout(
            rows(
                self.active_row,
                self._schedule_row(),
                self.battery_row,
                sources(
                    "The connected sources share the loads. Generators supply first and the battery adds the rest. "
                    "Each load is served whole or not at all, in order of priority, with the essential bus first.",
                    "Endurance assumes a full battery and a steady load. Wiring, voltage drop, battery ageing and "
                    "charging are left out.",
                    f"The {CONTINUOUS_UTILIZATION_GUIDELINE_PCT:g} % figure for a generator is a rule of thumb that "
                    "FAA AC 43.13-1B discusses, not an approval. An aircraft needs a full electrical load analysis "
                    "with the data of its own equipment.",
                ),
            )
        )
        col.addStretch(1)
        return frame

    def _schedule_row(self):
        self.load = _combo("Installed load")
        self.load.setPlaceholderText("No installed loads")
        self.bus = _combo("Load bus", BUSES.items())
        self.priority = _combo("Load priority", ((1, "1 · Highest"), (2, "2"), (3, "3 · Lowest")))
        self.load_band = _combo("Load time band", BANDS.items())
        fields = Fields(least=170)
        for title, control in (
            ("Installed load", self.load),
            ("Bus", self.bus),
            ("Priority", self.priority),
            ("Load time band", self.load_band),
        ):
            fields.add(title, control)
        phase_grid = QGridLayout()
        self.phases = {}
        for index, (key, title) in enumerate(PHASES.items()):
            check = QCheckBox(title)
            self.phases[key] = check
            phase_grid.addWidget(check, index // 3, index % 3)
            check.toggled.connect(self._write_load)
        return Disclosure(
            "Load schedule",
            fields,
            label("Active flight phases", "muted"),
            phase_grid,
            hint="when each load runs, and on which bus",
        )

    def bind(self, project):
        self.project = project
        self._shown_target = None
        self._shown_ambient = None
        for widget, key in (
            (self.phase, "cruise"),
            (self.band, "continuous"),
            (self.state, "normal"),
        ):
            with QSignalBlocker(widget):
                widget.setCurrentIndex(widget.findData(key))
        for combo in (self.load, self.failed_source):
            with QSignalBlocker(combo):
                combo.clear()
        self.refresh_status()

    def refresh_status(self, *_):
        self.setEnabled(self.project is not None)
        if self.project is None:
            self._loads = {}
            sources = ()
        else:
            self._loads = {}
            for part in self.project.components:
                spec = model.effective_spec(part)
                if spec.role == "load" or spec.power_w > 0:
                    self._loads[part.id] = part
            sources = failure_sources(self.project)
            target = self.project.emergency_target_min
            if self._shown_target != target:
                with QSignalBlocker(self.target):
                    self.target.setValue(target)
                self._shown_target = target
            ambient = self.project.scenario.ambient_c
            if self._shown_ambient != ambient:
                with QSignalBlocker(self.ambient):
                    self.ambient.setValue(ambient)
                self._shown_ambient = ambient
        _update_installations(self.load, tuple(self._loads.values()))
        _update_installations(self.failed_source, sources)
        self._read_load()
        self._render_case()

    def _read_load(self, *_):
        part = self._loads.get(self.load.currentData())
        self.load.setEnabled(bool(self._loads))
        for control, value in (
            (self.bus, part.load_bus if part else None),
            (self.priority, part.load_priority if part else None),
            (self.load_band, part.load_time_band if part else None),
        ):
            with QSignalBlocker(control):
                control.setCurrentIndex(control.findData(value))
                control.setEnabled(part is not None)
        for key, check in self.phases.items():
            with QSignalBlocker(check):
                check.setChecked(part is not None and key in part.load_phases)
                check.setEnabled(part is not None)

    def _write_load(self, *_):
        part = self._loads.get(self.load.currentData())
        if part is None:
            return
        values = (
            self.bus.currentData(),
            self.priority.currentData(),
            tuple(key for key, check in self.phases.items() if check.isChecked()),
            self.load_band.currentData(),
        )
        if values != (part.load_bus, part.load_priority, part.load_phases, part.load_time_band):
            part.load_bus, part.load_priority, part.load_phases, part.load_time_band = values
            self._render_case()
            self.changed.emit()

    def _write_target(self, value):
        if self.project is not None and value != self.project.emergency_target_min:
            self.project.emergency_target_min = self._shown_target = value
            self._render_case()
            self.changed.emit()

    def commit_pending(self):
        if self.project is not None:
            self.target.interpretText()
            self.ambient.interpretText()

    def _write_ambient(self, value):
        if self.project is not None and value != self.project.scenario.ambient_c:
            self.project.scenario.ambient_c = self._shown_ambient = value
            self._render_case()
            self.changed.emit()

    def _render_case(self, *_):
        state = self.state.currentData()
        band = self.band.currentData()
        failure_case = state == "generator_failed"
        _, failed_field, target_field, _ = self.case_fields
        failed_field.setVisible(failure_case)
        target_field.setVisible(state == "emergency")
        self.failed_source.setEnabled(self.failed_source.count() > 0)
        self.result = None
        if self.project is not None:
            failed = self.failed_source.currentData() if failure_case else None
            self.result = analyze_loads(self.project, self.phase.currentData(), band, state, failed)
        result = self.result
        if result is None:  # no project is open
            return

        _fill_table(self.buses, [(BUSES[row.bus], *_power_cells(row)) for row in result.buses], 1)
        _fill_table(
            self.active,
            [
                (row.label, BUSES[row.bus], str(row.priority), *_power_cells(row))
                for row in result.loads
            ],
            3,
        )
        self.active_row.set_hint(f"{len(result.loads)} in this case")
        self.generation_caption.setText(f"Generation, of {result.generation_limit_w:,.1f} W")
        self.generation.setText(f"{result.generation_used_w:,.1f} W")
        self.battery_caption.setText(f"Battery, of {result.battery_limit_w:,.1f} W")
        self.battery.setText(f"{result.battery_used_w:,.1f} W")
        self._show_verdict(result)

        steady = band == "continuous"  # endurance and generator use are about a sustained load
        notes = []
        endurance = "—"
        if steady and result.endurance_min is None:
            endurance = "Unavailable"
        elif steady:
            idle = math.isinf(result.endurance_min)
            endurance = "No draw" if idle else f"{result.endurance_min:,.1f} min"
        self.endurance.setText(endurance)
        if steady and state == "emergency":
            verdict = {
                True: "is met",
                False: "is missed",
                None: "does not apply, because no essential load is on",
            }
            notes.append(
                f"The {result.target_min:,.1f} min endurance target {verdict[result.target_met]}."
            )
        utilization = result.continuous_utilization_pct if steady and state == "normal" else None
        self.utilization.setText("—" if utilization is None else f"{utilization:,.1f} %")
        if utilization is not None:
            threshold = CONTINUOUS_UTILIZATION_GUIDELINE_PCT
            comparison = "above" if utilization > threshold else "within"
            notes.append(
                f"Generator use is {comparison} the {threshold:g} % rule of thumb (AC 43.13-1B)."
            )
        self.note.setText(" ".join(notes))
        self.note.setVisible(bool(notes))
        detail = _battery_detail(result) if steady else ""
        self.battery_detail.setText(detail)
        self.battery_row.setVisible(bool(detail))

    def _show_verdict(self, result):
        """Say in a sentence whether the loads are served, and as a warning what the supplies cannot do."""
        shed = sum(row.shed_w for row in result.buses)
        short = sum(row.shortfall_w for row in result.buses)
        off = f"{shed:,.1f} W on the main bus is switched off."
        warnings = []
        if short:
            warnings.append(f"{short:,.1f} W of essential demand cannot be served.")
            if shed:
                warnings.append(off)
            verdict = ""
        elif not result.loads:
            verdict = "No connected loads are scheduled for this phase and time band."
        else:
            verdict = f"{off} Everything else is served." if shed else "Every load is served."
        self.verdict.setText(verdict)
        reserve = result.battery_endurance if self.band.currentData() == "continuous" else None
        self.warning.setText(
            "\n".join([" ".join(warnings), *(reserve.warnings if reserve else ())]).strip()
        )
