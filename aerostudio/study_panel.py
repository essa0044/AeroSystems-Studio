"""Aircraft systems trade studies and bench-trace comparisons."""

import csv
import logging
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import charts, crashes, model
from .number_box import NumberBox, list_question
from .science import ModelInspector
from .studies import CHANNELS, Recipe, export_study, match_trace, read_trace, run_study
from .theme import (
    CHART_AMBER,
    CHART_GREY,
    CHART_LIMIT,
    CHART_TEAL,
    button,
    caption,
    card,
    label,
    warn,
)

UNEXPECTED = "An unexpected solver error occurred."


class _Signals(QObject):
    done = Signal(int, object, str)


class _Job(QRunnable):
    def __init__(self, project, recipe, serial):
        super().__init__()
        self.project = deepcopy(project)
        self.recipe = recipe
        self.serial = serial
        self.signals = _Signals()

    def run(self):
        try:
            result = run_study(self.project, self.recipe)
        except (ValueError, ArithmeticError) as err:
            self.signals.done.emit(self.serial, None, str(err))
        except Exception:
            # A defect, not a refused input: keep its traceback in the crash log, say where, and free the panel (SHELL-15).
            logging.getLogger(__name__).exception("Trade-study worker failed")
            self.signals.done.emit(self.serial, None, crashes.unexpected_error_message(UNEXPECTED))
        else:
            self.signals.done.emit(self.serial, result, "")


class _Cell(QTableWidgetItem):
    """A results cell that sorts by its value, not its text (review finding SHELL-20).

    The Case cell's value is the case's index in the study, so a row keeps its case when the table is sorted.
    """

    def __init__(self, text, value):
        super().__init__(text)
        self.setData(Qt.ItemDataRole.UserRole, value)

    def __lt__(self, other):
        return self.data(Qt.ItemDataRole.UserRole) < other.data(Qt.ItemDataRole.UserRole)


class _ResponsePlot(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(
            150
        )  # still readable; the reader can give the cases the rest of the card
        self.study = self.match = None
        self.index = 0
        self.field = "temp_c"
        self.setAccessibleName("Study time histories")

    def axis_titles(self):
        title, unit = CHANNELS[self.field]
        return "Time (min)", f"{title} ({unit})"

    def paintEvent(self, event):
        p = QPainter(self)
        metrics = charts.begin(p, self)
        bounds = QRectF(self.rect())
        if not self.study:
            charts.draw_message(p, bounds, "Run a study to compare responses.")
            return
        cases = self.study.cases
        field = self.field
        if field == "soc_pct" and not cases[0].has_storage:
            charts.draw_message(p, bounds, "No connected storage capacity in this aircraft.")
            return
        xmax = cases[0].scenario.duration_min
        series = [[(s.time_min, getattr(s, field)) for s in case.run.samples] for case in cases]
        values = [y for line in series for _, y in line]
        if self.match:
            values.extend(row[1] for row in self.match.rows)
        limit = {
            "temp_c": self.study.recipe.max_temp_c,
            "soc_pct": self.study.recipe.min_soc_pct,
            "unserved_w": 0.0,
        }[field]
        values.append(limit)
        lo, hi = min(values), max(values)
        pad = max(1.0, 0.07 * (hi - lo))
        lo, hi = (
            (0, 100)
            if field == "soc_pct"
            else (min(0, lo) if field == "unserved_w" else lo - pad, hi + pad)
        )
        x_title, y_title = self.axis_titles()
        frame = charts.layout(
            bounds, metrics, charts.Axis(0, xmax, x_title), charts.Axis(lo, hi, y_title)
        )
        charts.draw_axes(p, frame, metrics)
        p.setPen(QPen(QColor(CHART_LIMIT), 1, Qt.DashLine))
        p.drawLine(frame.point(0, limit), frame.point(xmax, limit))
        for idx in [i for i in range(len(cases)) if i != self.index] + [self.index]:
            line = series[idx]
            path = QPainterPath(frame.point(*line[0]))
            prev = line[0][1]
            for t, y in line[1:]:
                if field == "unserved_w":
                    path.lineTo(frame.point(t, prev))
                path.lineTo(frame.point(t, y))
                prev = y
            selected = idx == self.index
            p.setPen(QPen(QColor(CHART_TEAL if selected else CHART_GREY), 2.4 if selected else 1))
            p.drawPath(path)
        if self.match:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(CHART_AMBER))
            # Thin only rendered markers; error metrics always use every overlapping observation.
            step = max(1, len(self.match.rows) // 1000)
            for t, y, *_ in self.match.rows[::step]:
                p.drawEllipse(frame.point(t, y), 2.6, 2.6)


class StudyPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.project = self.study = self.job = self.trace = self.match = None
        self.serial = 0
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
        setup, col = card()
        layout.addWidget(setup)
        header = QHBoxLayout()
        col.addLayout(header)
        header.addWidget(label("Environmental test matrix", "section"))
        header.addStretch()
        self.run_button = button("Run study", self.start, "primary")
        header.addWidget(self.run_button)
        form = QGridLayout()
        col.addLayout(form)
        self.temps = QLineEdit()
        self.fault = QComboBox()
        self.fault.addItems(model.FAULTS)
        self.onsets = QLineEdit()
        self.temp_limit = self.spin(-80, 250, 45, " °C")
        self.reserve = self.spin(0, 100, 20, " %")
        for i, (name, control) in enumerate(
            [
                ("Ambient cases (°C)", self.temps),
                ("Fault", self.fault),
                ("Onsets (min)", self.onsets),
                ("Bay limit", self.temp_limit),
                ("Charge floor", self.reserve),
            ]
        ):
            form.addWidget(caption(name, control), 0, i)
            form.addWidget(control, 1, i)
        for edit in (self.temps, self.onsets):
            edit.setMaxLength(100)
            edit.setToolTip(
                "Separate up to eight values with commas. Write decimals with a point, such as 12.5, 20."
            )
            edit.textChanged.connect(self.refresh_status)
        self.fault.currentTextChanged.connect(self.refresh_status)
        self.temp_limit.valueChanged.connect(self.refresh_status)
        self.reserve.valueChanged.connect(self.refresh_status)
        self.status = label("", "muted")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        col.addWidget(self.status)
        results, data = card()
        layout.addWidget(results, 1)
        bar = QHBoxLayout()
        data.addLayout(bar)
        bar.addWidget(label("Case comparison", "section"))
        bar.addStretch()
        self.inspect = button("Explore case", self.inspect_case)
        self.export = button("Export study…", self.export_zip)
        bar.addWidget(self.inspect)
        bar.addWidget(self.export)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Case", "Ambient", "Fault onset", "Peak bay", "Final charge", "Unserved"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        # Qt's default indicator would sort by Case, descending: keep the run order until a heading is clicked.
        self.table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(
            self.table.fontMetrics().height() + 8
        )  # compact: 64 cases
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAccessibleName("Case comparison")
        self.table.setMinimumHeight(90)
        self.table.currentCellChanged.connect(self.render_case)
        chart = QWidget()
        chart_column = QVBoxLayout(chart)
        chart_column.setContentsMargins(0, 0, 0, 0)
        chart_column.setSpacing(data.spacing())
        # The reader divides the card between the cases and their chart (review finding SHELL-20).
        split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(data.spacing())
        split.addWidget(self.table)
        split.addWidget(chart)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 1)
        data.addWidget(split, 1)
        channel_row = QHBoxLayout()
        chart_column.addLayout(channel_row)
        self.channel = QComboBox()
        for key, (title, unit) in CHANNELS.items():
            self.channel.addItem(f"{title} ({unit})", key)
        self.channel.setAccessibleName("Case comparison channel")
        channel_row.addWidget(self.channel)
        channel_row.addStretch()
        self.import_btn = button("Compare bench CSV…", self.import_trace)
        self.clear = button("Clear trace", self.clear_trace)
        channel_row.addWidget(self.import_btn)
        channel_row.addWidget(self.clear)
        self.plot = _ResponsePlot()
        chart_column.addWidget(self.plot, 1)
        self.notes = label("", "muted")
        self.notes.setWordWrap(True)
        self.notes.setTextFormat(Qt.PlainText)
        chart_column.addWidget(self.notes)
        self.channel.currentIndexChanged.connect(self.render_case)

    @staticmethod
    def spin(lo, hi, value, suffix):
        spin = NumberBox()
        spin.setRange(lo, hi)
        spin.setValue(value)
        spin.setSuffix(suffix)
        return spin

    def bind(self, project):
        self.serial += 1
        self.project = project
        self.study = self.job = self.trace = None
        self.table.setRowCount(0)
        s = project.scenario
        self.temps.setText(
            ", ".join(
                f"{v:g}"
                for v in sorted(
                    {max(-80, s.ambient_c - 10), s.ambient_c, min(80, s.ambient_c + 10)}
                )
            )
        )
        self.onsets.setText(", ".join(f"{s.duration_min * f:.5g}" for f in (0, 1 / 3, 2 / 3)))
        self.fault.setCurrentText(s.fault if s.fault != "None" else "Generator outage")
        self.refresh_status()
        self.render_case()

    def recipe(self):
        def numbers(text):
            return tuple(float(value.strip()) for value in text.split(","))

        return Recipe(
            numbers(self.temps.text()),
            numbers(self.onsets.text()) if self.fault.currentIndex() else (0,),
            self.fault.currentText(),
            self.temp_limit.value(),
            self.reserve.value(),
        )

    def refresh_status(self, *args):
        if not self.project:
            return
        self.onsets.setEnabled(self.fault.currentText() != "None")
        self.run_button.setEnabled(self.job is None)
        if self.job:
            message = "Running the case matrix…"
        elif not self.study:
            message = f"One run for every combination. Aircraft scenario duration {self.project.scenario.duration_min:g} min."
        else:
            try:
                stale = self.recipe() != self.study.recipe or self.study.aircraft != self.project
            except ValueError:
                stale = True
            message = (
                f"{len(self.study.cases)} cases completed for {self.study.aircraft.name} · "
                f"Snapshot {self.study.fingerprint}."
            )
            if stale:
                message += " Inputs have changed. Run again to update the results."
        self.status.setText(message)

    def start(self):
        if self.job:
            return
        for name, edit in (("Ambient cases", self.temps), ("Onsets", self.onsets)):
            question = list_question(edit.text(), edit.locale().decimalPoint())
            if question and edit.isEnabled():
                self.status.setText(f"{name}: {question}")
                return
        try:
            recipe = self.recipe()
        except ValueError:
            self.status.setText(
                "Enter ambient temperatures and fault onsets as numbers separated by commas. "
                "Write decimals with a point, such as 12.5, 20."
            )
            return
        job = _Job(self.project, recipe, self.serial)
        self.job = job
        job.signals.done.connect(self.finish)
        self.refresh_status()
        QThreadPool.globalInstance().start(job)

    def finish(self, serial, result, error):
        if serial != self.serial:
            return
        self.job = None
        self.run_button.setEnabled(True)
        if result is None:  # a failure, whatever its message says (review finding SHELL-15)
            self.status.setText(
                (error or UNEXPECTED)
                + (" Previous results remain displayed." if self.study else "")
            )
            return
        self.study = result
        self.trace = None
        self.table.blockSignals(True)
        self.table.setSortingEnabled(
            False
        )  # or setItem() would move a row as soon as its sort column is filled
        self.table.setRowCount(len(result.cases))
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        for row, c in enumerate(result.cases):
            cells = [
                (c.key, row),
                (f"{c.scenario.ambient_c:g} °C", c.scenario.ambient_c),
                (
                    f"{c.scenario.fault_min:g} min" if c.scenario.fault != "None" else "—",
                    c.scenario.fault_min,
                ),
                (f"{c.run.peak_temp_c:.1f} °C", c.run.peak_temp_c),
                (f"{c.run.final_soc_pct:.1f}%" if c.has_storage else "N/A", c.run.final_soc_pct),
                (f"{c.run.energy_unserved_wh:.2f} Wh", c.run.energy_unserved_wh),
            ]
            for col, (text, value) in enumerate(cells):
                item = _Cell(text, value)
                if col:
                    item.setTextAlignment(right)
                self.table.setItem(row, col, item)
        self.table.setSortingEnabled(
            True
        )  # sorts the new rows by the heading the reader last chose, if any
        self.table.setCurrentCell(0, 0)
        self.table.blockSignals(False)
        self.refresh_status()
        self.render_case()

    def case_index(self):
        """Index in the study of the selected row's case, or None. Rows move when the table is sorted."""
        item = self.table.item(self.table.currentRow(), 0)
        return None if self.study is None or item is None else item.data(Qt.ItemDataRole.UserRole)

    def render_case(self, *args):
        if not hasattr(self, "plot"):
            return
        self.match = None
        index = self.case_index()
        active = index is not None
        self.plot.study = self.study if active else None
        self.plot.field = field = self.channel.currentData()
        self.plot.index = index if active else -1
        self.plot.match = None
        for widget in (self.inspect, self.export, self.import_btn):
            widget.setEnabled(active)
        self.clear.setVisible(self.trace is not None)
        message = ""
        if active:
            c = self.study.cases[index]
            unit = CHANNELS[field][1]
            condition = {
                "temp_c": f"Bay above {self.study.recipe.max_temp_c:g} °C",
                "soc_pct": f"Charge below {self.study.recipe.min_soc_pct:g}%",
                "unserved_w": "Demand unserved",
            }[field]
            windows = [w for w in c.intervals if w.condition == field]
            times = (
                ", ".join(f"{w.start_min:.2f}–{w.end_min:.2f} min" for w in windows)
                or "No interval"
            )
            if field == "soc_pct" and not c.has_storage:
                times = "N/A · no storage installed"
            message = (
                f"{c.key} in teal · Other cases in grey · {condition} (dashed limit): {times}."
            )
            if self.trace and self.trace[0] == field:
                try:
                    self.match = match_trace(c, field, self.trace[2])
                    self.plot.match = self.match
                    message += (
                        f"\n{self.trace[1]} in amber · RMSE {self.match.rmse:.3g} {unit} · "
                        f"Mean model minus measured {self.match.bias:+.3g} {unit} · "
                        f"{len(self.match.rows)} matched, {self.match.excluded} outside run."
                    )
                except ValueError as err:
                    message += f"\n{err}"
            elif self.trace:
                message += f"\nLoaded trace belongs to {CHANNELS[self.trace[0]][0]}."
            if c.run.battery_warnings:
                message += "\n" + "\n".join(c.run.battery_warnings)
        self.notes.setText(message)
        self.plot.update()

    def inspect_case(self):
        index = self.case_index()
        if index is not None:
            c = self.study.cases[index]
            snapshot = replace(self.study.aircraft, scenario=c.scenario)
            ModelInspector(snapshot, mode="systems", run=c.run, parent=self).exec()

    def import_trace(self):
        field = self.channel.currentData()
        path, _ = QFileDialog.getOpenFileName(
            self,
            f"CSV columns: time_min and {field}",
            "",
            "CSV (*.csv);;Text (*.txt *.tsv);;All files (*)",
        )
        if path:
            try:
                trace = read_trace(path, field)
                match_trace(self.study.cases[self.case_index()], field, trace)
            except (ValueError, OSError, csv.Error) as err:
                warn(self, "Trace import failed", str(err))
                return
            self.trace = field, Path(path).name, trace
            self.render_case()

    def clear_trace(self):
        self.trace = None
        self.render_case()

    def export_zip(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export reproducible study", "systems-study.zip", "ZIP (*.zip)"
        )
        if not path:
            return
        comparison = None
        if self.match is not None:
            c = self.study.cases[self.case_index()]
            comparison = c.key, self.channel.currentData(), self.match
        try:
            export_study(self.study, path, comparison)
            self.refresh_status()
            self.status.setText(self.status.text() + f" Exported {Path(path).name}.")
        except (ValueError, OSError) as exc:
            warn(self, "Export failed", str(exc))
