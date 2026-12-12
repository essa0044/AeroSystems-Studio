"""Editable electrical load schedules and per-case worksheet results."""

import math
from collections import Counter

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox,
                               QFrame, QGridLayout, QHeaderView, QScrollArea, QSizePolicy,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import model
from .load_analysis import CONTINUOUS_UTILIZATION_GUIDELINE_PCT, analyze_loads, failure_sources
from .theme import caption, card, label


PHASES = dict(zip(model.LOAD_PHASES, ("Ground", "Engine start", "Taxi", "Take-off and climb",
                                     "Cruise", "Approach and landing", "Emergency")))
BANDS = dict(zip(model.LOAD_TIME_BANDS, ("5 s", "5 min", "Continuous")))
BUSES = dict(zip(model.LOAD_BUSES, ("Main", "Essential")))
STATES = {"normal": "Normal", "generator_failed": "Single source failed",
          "emergency": "Emergency · battery only"}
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


def _field(layout, title, control, row, column):
    layout.addWidget(caption(title, control), row, column)
    layout.addWidget(control, row + 1, column)


def _table(name, columns):
    table = QTableWidget(0, len(columns))
    table.setAccessibleName(name)
    table.setHorizontalHeaderLabels(columns)
    table.horizontalHeaderItem(len(columns) - 2).setToolTip("Main-bus demand switched off.")
    table.horizontalHeaderItem(len(columns) - 1).setToolTip("Essential-bus demand that could not be served.")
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


def _power_cells(result):
    return tuple(f"{value:,.1f}" for value in (result.requested_w, result.served_w,
                                              result.shed_w, result.shortfall_w))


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
    if choices == [(combo.itemData(index), combo.itemText(index)) for index in range(combo.count())]:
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
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 4, 0)

        scenario, case_layout = card()
        layout.addWidget(scenario)
        case_layout.addWidget(label("Analysis case", "section"))
        form = QGridLayout()
        form.setColumnStretch(0, 1)
        form.setColumnStretch(1, 1)
        case_layout.addLayout(form)
        self.phase = _combo("Case flight phase", PHASES.items())
        self.band = _combo("Case time band", BANDS.items())
        self.state = _combo("Electrical state", STATES.items())
        self.failed_source = _combo("Failed source")
        _field(form, "Flight phase", self.phase, 0, 0)
        _field(form, "Time band", self.band, 0, 1)
        _field(form, "Electrical state", self.state, 2, 0)
        _field(form, "Failed source", self.failed_source, 2, 1)
        self.band.setToolTip("5 s includes all loads. 5 min includes 5 min and continuous loads.")
        self.failed_source.setPlaceholderText("No connected source")
        self.buses = _table("Bus totals", ("Bus", *POWER_COLUMNS))
        self.buses.setFixedHeight(self.buses.horizontalHeader().sizeHint().height()
                                 + len(BUSES) * self.buses.verticalHeader().defaultSectionSize() + 6)
        case_layout.addWidget(self.buses)
        self.sources = _message()
        self.endurance = _message()
        self.endurance.setToolTip("Assumes a fully charged battery and sustained served load.")
        self.utilization = _message()
        for readout in (self.sources, self.endurance, self.utilization):
            case_layout.addWidget(readout)

        schedule, schedule_layout = card()
        layout.addWidget(schedule)
        schedule_layout.addWidget(label("Load schedule", "section"))
        edit = QGridLayout()
        edit.setColumnStretch(0, 1)
        edit.setColumnStretch(1, 1)
        schedule_layout.addLayout(edit)
        self.load = _combo("Installed load")
        self.load.setPlaceholderText("No installed loads")
        self.bus = _combo("Load bus", BUSES.items())
        self.priority = _combo("Load priority", ((1, "1 · Highest"), (2, "2"), (3, "3 · Lowest")))
        self.load_band = _combo("Load time band", BANDS.items())
        self.target = QDoubleSpinBox()
        self.target.setAccessibleName("Emergency endurance target")
        self.target.setDecimals(1)
        self.target.setRange(model.MIN_EMERGENCY_TARGET_MIN, model.MAX_EMERGENCY_TARGET_MIN)
        self.target.setSuffix(" min")
        self.target.setKeyboardTracking(False)
        _field(edit, "Installed load", self.load, 0, 0)
        _field(edit, "Emergency endurance target", self.target, 0, 1)
        _field(edit, "Bus", self.bus, 2, 0)
        _field(edit, "Priority", self.priority, 2, 1)
        _field(edit, "Load time band", self.load_band, 4, 0)
        phase_grid = QGridLayout()
        schedule_layout.addWidget(label("Active flight phases", "muted"))
        schedule_layout.addLayout(phase_grid)
        self.phases = {}
        for index, (key, title) in enumerate(PHASES.items()):
            check = QCheckBox(title)
            self.phases[key] = check
            phase_grid.addWidget(check, index // 2, index % 2)
            check.toggled.connect(self._write_load)

        details, details_layout = card()
        layout.addWidget(details, 1)
        details_layout.addWidget(label("Active loads", "section"))
        self.active = _table("Active loads", ("Load", "Bus", "Priority", *POWER_COLUMNS))
        self.active.setMinimumHeight(190)
        details_layout.addWidget(self.active)
        self.empty_case = _message("No connected loads are scheduled for this phase and time band.")
        details_layout.addWidget(self.empty_case)

        for widget in (self.phase, self.band, self.state, self.failed_source):
            widget.currentIndexChanged.connect(self._render_case)
        for widget in (self.bus, self.priority, self.load_band):
            widget.currentIndexChanged.connect(self._write_load)
        self.load.currentIndexChanged.connect(self._read_load)
        self.target.valueChanged.connect(self._write_target)
        self.bind(None)

    def bind(self, project):
        self.project = project
        self._shown_target = None
        for widget, key in ((self.phase, "cruise"), (self.band, "continuous"), (self.state, "normal")):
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
        _update_installations(self.load, tuple(self._loads.values()))
        _update_installations(self.failed_source, sources)
        self._read_load()
        self._render_case()

    def _read_load(self, *_):
        part = self._loads.get(self.load.currentData())
        self.load.setEnabled(bool(self._loads))
        for control, value in ((self.bus, part.load_bus if part else None),
                               (self.priority, part.load_priority if part else None),
                               (self.load_band, part.load_time_band if part else None)):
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
        values = (self.bus.currentData(), self.priority.currentData(),
                  tuple(key for key, check in self.phases.items() if check.isChecked()),
                  self.load_band.currentData())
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

    def _render_case(self, *_):
        state = self.state.currentData()
        band = self.band.currentData()
        failure_case = state == "generator_failed"
        self.failed_source.setEnabled(failure_case and self.failed_source.count() > 0)
        self.result = None
        if self.project is not None:
            failed = self.failed_source.currentData() if failure_case else None
            self.result = analyze_loads(self.project, self.phase.currentData(), band, state, failed)
        result = self.result
        if result is None:
            self.buses.setRowCount(0)
            self.active.setRowCount(0)
            for readout in (self.sources, self.endurance, self.utilization, self.empty_case):
                readout.hide()
            return

        _fill_table(self.buses, [(BUSES[row.bus], *_power_cells(row)) for row in result.buses], 1)
        _fill_table(self.active, [(row.label, BUSES[row.bus], str(row.priority), *_power_cells(row))
                                  for row in result.loads], 3)
        self.empty_case.setVisible(not result.loads)
        self.sources.setText(f"Source output   ·   Generation {result.generation_used_w:,.1f} W of "
                             f"{result.generation_limit_w:,.1f} W   ·   Battery "
                             f"{result.battery_used_w:,.1f} W of {result.battery_limit_w:,.1f} W")
        self.sources.show()

        self.endurance.setVisible(band == "continuous")
        if result.endurance_min is None:
            endurance = "unavailable"
        elif math.isinf(result.endurance_min):
            endurance = "no battery draw"
        else:
            endurance = f"{result.endurance_min:,.1f} min"
        target = ""
        if state == "emergency" and band == "continuous":
            verdict = {True: "met", False: "missed", None: "not applicable"}[result.target_met]
            target = f"   ·   {result.target_min:,.1f} min target {verdict}"
        self.endurance.setText(f"Estimated endurance at sustained load   ·   {endurance}{target}")

        self.utilization.setVisible(state == "normal" and band == "continuous")
        utilization = result.continuous_utilization_pct
        if utilization is None:
            text = "Continuous generator utilization unavailable with no connected generation."
        else:
            threshold = CONTINUOUS_UTILIZATION_GUIDELINE_PCT
            comparison = "above" if utilization > threshold else "within"
            text = (f"Continuous generator utilization {utilization:,.1f}%   ·   {comparison} the "
                    f"{threshold:g}% rule of thumb (AC 43.13-1B)")
        self.utilization.setText(text)
