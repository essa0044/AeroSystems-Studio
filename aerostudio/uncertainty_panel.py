"""Explore how model input evidence affects systems predictions."""

import logging
from copy import deepcopy

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QObject,
    QPointF,
    QRectF,
    QRunnable,
    Qt,
    QThreadPool,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QPlainTextEdit,
    QSpinBox,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from . import charts, crashes, model, predictions
from .number_box import NumberBox
from .page import (
    Columns,
    Disclosure,
    Fields,
    Notice,
    Prose,
    in_a_row,
    rows,
    scrolling,
    sources,
    title_row,
    whole_rows,
)
from .theme import (
    CHART_AMBER,
    CHART_GREY,
    CHART_TEAL,
    button,
    caption,
    card,
    label,
    plain_tooltip,
    warn,
)
from .uncertainty import (
    DEFAULT_SAMPLES,
    MAX_SAMPLES,
    MAX_SCALE,
    MIN_SAMPLES,
    OUTCOMES,
    assumptions_for,
    run_uncertainty,
)
from .workspaces import WORKSPACES_BY_KEY

RECORD_FILTER = "Prediction record (*.json)"
SCENARIO_WORKSPACE = WORKSPACES_BY_KEY["systems"].label


HISTORIES = {
    "temp_c": ("Bay temperature", "°C"),
    "soc_pct": ("Battery charge", "%"),
    "unserved_w": ("Unserved power", "W"),
}


def _note(text=""):
    widget = label(text, "muted")
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return widget


class _Rows(QAbstractTableModel):
    def __init__(self, headers, parent):
        super().__init__(parent)
        self.headers = headers
        self.rows = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, section, orientation, role):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.headers[section]

    def data(self, index, role):
        if index.isValid():
            value = self.rows[index.row()][index.column()]
            if role == Qt.ItemDataRole.DisplayRole:
                return value
            if role == Qt.ItemDataRole.ToolTipRole:
                return plain_tooltip(value)

    def replace(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


class _Table(QTableView):
    """A table whose flexible columns share the room that the others leave, equally or by the parts in a dict. Where
    that is too little to read them, they keep a least width and the table scrolls sideways."""

    LEAST = 110  # pixels

    def __init__(self, headers, flexible):
        super().__init__()
        self.flexible = flexible if isinstance(flexible, dict) else dict.fromkeys(flexible, 1)
        self.setModel(_Rows(headers, self))
        self.model().modelReset.connect(self._share)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._share()

    def _share(self):
        header = self.horizontalHeader()
        taken = self.verticalScrollBar().sizeHint().width()  # whether it shows now or not
        for column in range(header.count()):
            if column not in self.flexible:
                taken += header.sectionSize(column)
        room, parts = self.width() - taken, self.flexible.values()
        roomy = room >= self.LEAST * len(parts)
        for column, part in self.flexible.items():
            if roomy and part == max(parts):  # the widest fill what is left
                header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
            else:
                header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
                share = room * part // sum(parts) if roomy else 0
                header.resizeSection(column, max(self.LEAST, share))


def _table(name, headers, flexible):
    view = _Table(headers, flexible)
    view.setAccessibleName(name)
    view.setAlternatingRowColors(True)
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    view.verticalHeader().hide()
    view.setMinimumHeight(155)  # it takes more where its page has room
    header = view.horizontalHeader()
    header.setResizeContentsPrecision(60)
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    return view


class _Signals(QObject):
    done = Signal(int, object, str)


class _Job(QRunnable):
    def __init__(self, serial, project, settings):
        super().__init__()
        self.serial = serial
        self.project = deepcopy(project)
        self.settings = settings
        self.signals = _Signals()

    def run(self):
        samples, seed, scale = self.settings
        try:
            result = run_uncertainty(self.project, samples=samples, seed=seed, scale=scale)
        except (ValueError, ArithmeticError) as err:
            self.signals.done.emit(self.serial, None, str(err))
        except Exception:
            logging.getLogger(__name__).exception("Ensemble worker failed")
            self.signals.done.emit(self.serial, None, crashes.unexpected_error_message())
        else:
            self.signals.done.emit(self.serial, result, "")


class _BandPlot(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(230)
        self.setAccessibleName("Ensemble time history")
        self.median = self.band = None
        self.message = ""
        self.title, self.unit = "", ""

    def axis_titles(self):
        return "Time (min)", f"{self.title} ({self.unit})"

    def set_series(self, times, series, title, unit, message, *, nominal=(), measured=()):
        self.median = self.band = None
        self.overlays = []
        self.title, self.unit = title, unit
        self.message = message
        description = message
        if series is not None:
            self.xmax = times[-1]
            lower, upper = min(series.p05), max(series.p95)
            steps = unit == "W"
            for points, color, style, text, step in (
                (nominal, CHART_GREY, Qt.PenStyle.DashLine, "Nominal model run", steps),
                (measured, CHART_AMBER, Qt.PenStyle.SolidLine, "Measured bench CSV", False),
            ):
                if points:
                    overlay_times, values = zip(*points)
                    self.overlays.append(
                        (self._path(overlay_times, values, step), color, style, text)
                    )
            values = [value for points in (nominal, measured) for _, value in points]
            floor, ceiling = min([lower, *values]), max([upper, *values])
            pad = max(0.1, 0.06 * (ceiling - floor))
            self.ymin, self.ymax = (0, 100) if unit == "%" else (floor - pad, ceiling + pad)
            if unit == "W" and floor >= 0:
                self.ymin = 0
            self.median = self._path(times, series.p50, steps)
            self.band = self._path(times, series.p95, steps)
            self.band.connectPath(
                self._path(reversed(times), reversed(series.p05), steps, reverse=True)
            )
            self.band.closeSubpath()
            description = (
                f"{title} in {unit}, from 0 to {self.xmax:g} minutes. "
                f"The 5th to 95th percentile band spans {lower:.4g} to {upper:.4g} {unit}. "
                f"Final median {series.p50[-1]:.4g} {unit}."
            )
            if self.overlays:
                description += (
                    " Re-run ensemble median and 5th–95th percentile band. "
                    + ". ".join(text for _, _, _, text in self.overlays)
                    + "."
                )
        self.setAccessibleDescription(description)
        self.update()

    @staticmethod
    def _path(times, values, steps, reverse=False):
        points = iter(zip(times, values))
        previous_time, previous_value = next(points)
        path = QPainterPath(QPointF(previous_time, previous_value))
        for time, value in points:
            if steps:
                corner = (previous_time, value) if reverse else (time, previous_value)
                path.lineTo(*corner)
            path.lineTo(time, value)
            previous_time, previous_value = time, value
        return path

    def paintEvent(self, event):
        painter = QPainter(self)
        metrics = charts.begin(painter, self)
        bounds = QRectF(self.rect())
        if self.median is None:
            charts.draw_message(painter, bounds, self.message)
            return
        x_title, y_title = self.axis_titles()
        legend = []
        if self.overlays:
            legend = [
                (
                    CHART_TEAL,
                    Qt.PenStyle.SolidLine,
                    "Re-run ensemble median and 5th–95th percentile band",
                )
            ]
            legend.extend((color, style, text) for _, color, style, text in self.overlays)
        frame = charts.layout(
            bounds,
            metrics,
            charts.Axis(0, self.xmax, x_title),
            charts.Axis(self.ymin, self.ymax, y_title),
            rows=len(legend),
        )
        charts.draw_axes(painter, frame, metrics)
        rect, x, y = frame.rect, frame.x, frame.y
        transform = QTransform()
        transform.translate(rect.left(), rect.bottom())
        transform.scale(rect.width() / (x.hi - x.lo), -rect.height() / (y.hi - y.lo))
        transform.translate(-x.lo, -y.lo)
        painter.save()
        painter.setClipRect(rect)
        shade = QColor(CHART_TEAL)
        shade.setAlpha(60)
        painter.fillPath(transform.map(self.band), shade)
        painter.setPen(QPen(QColor(CHART_TEAL), 2.2))
        painter.drawPath(transform.map(self.median))
        for path, color, style, _ in self.overlays:
            painter.setPen(QPen(QColor(color), 1.8, style))
            painter.drawPath(transform.map(path))
        painter.restore()
        for index, (color, style, text) in enumerate(legend, 1):
            row = charts.text_row(bounds, metrics, index)
            key_x, key_y = row.left(), row.center().y()
            painter.setPen(QPen(QColor(color), 1.8, style))
            painter.drawLine(QPointF(key_x, key_y), QPointF(key_x + 18, key_y))
            row.adjust(24, 0, 0, 0)
            painter.setPen(QColor(charts.CHART.ink))
            painter.drawText(row, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)


def _outcome_line(outcome, samples, key):
    """One line per outcome, in the unit of the prediction, for dialogs and summaries."""
    title, unit = OUTCOMES[key]
    if not outcome.observed:
        return f"{title}: not observed in any run."
    line = f"{title}: {outcome.p05:.4g}–{outcome.p95:.4g} {unit}, median {outcome.p50:.4g} {unit}"
    if outcome.observed < samples:
        line += f" ({outcome.observed} of {samples} runs)"
    return line + "."


class RecordPredictionDialog(QDialog):
    """Save the displayed ensemble as a prediction record before testing (roadmap 3.1)."""

    def __init__(self, project, result, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Record prediction")
        self.resize(560, 470)
        # Not self.result, which would hide QDialog.result().
        self.project, self.ensemble, self.saved_path = project, result, None
        layout = QVBoxLayout(self)
        layout.addWidget(label("Freeze this prediction before you test", "section"))
        battery = bool(result.outcomes["final_soc_pct"].observed)
        lines = [
            f"{project.name} · {result.samples} samples · seed {result.seed} · spread {result.scale:g}×"
        ]
        lines += [
            _outcome_line(result.outcomes[key], result.samples, key)
            for key in OUTCOMES
            if battery or key not in predictions.BATTERY_OUTCOMES
        ]
        layout.addWidget(_note("\n".join(lines)))
        layout.addWidget(
            _note(
                "The record stores the aircraft, these settings, the sampled input ranges and the predicted bands, "
                "with a SHA-256 that changes if any of them is edited. Give the SHA-256 to your instructor before "
                "you test. Measurements are attached later and cannot be edited or removed."
            )
        )
        self.hypothesis = QPlainTextEdit()
        self.hypothesis.setAccessibleName("Hypothesis")
        self.hypothesis.setPlaceholderText("What do you expect the test to show, and why?")
        layout.addWidget(caption("Hypothesis (optional)", self.hypothesis))
        layout.addWidget(self.hypothesis, 1)
        row = QHBoxLayout()
        layout.addLayout(row)
        row.addStretch()
        row.addWidget(button("Cancel", self.reject))
        self.save_button = button("Save prediction…", self.save, "primary")
        row.addWidget(self.save_button)

    def save(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save prediction record", "prediction-record.json", RECORD_FILTER
        )
        if not path:
            return
        try:
            prediction = predictions.build_prediction(
                self.project, self.ensemble, self.hypothesis.toPlainText()
            )
            predictions.save_record(predictions.new_record(prediction), path)
        except (OSError, ValueError) as err:
            warn(self, "Save failed", str(err))
            return
        self.saved_path = path
        self.accept()


class UncertaintyPanel(QWidget):
    prediction_saved = Signal(str)

    def __init__(self):
        super().__init__()
        self.project = self.job = self.result = self._result_project = None
        self._preview_components = self._preview_scale = None
        self._preview_error = ""
        self._assumptions = ()
        self._serial = 0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        layout = scrolling(outer)
        layout.addWidget(Columns(self._setup_card(), self._result_card()))
        layout.addStretch(1)
        self._show_result()

    def _setup_card(self):
        """The scenario and the run. The numbers that fix the random draws are in a closed row."""
        frame, col = card()
        col.addWidget(label("Vary the ratings", "section"))
        col.addWidget(
            Prose(
                "No rating is exact. Studio runs your scenario many times, and each run gives every rating another "
                "value from its range."
            )
        )
        self.scenario_context = _note()
        col.addWidget(self.scenario_context)
        self.fault_warning = Notice(warning=True)  # a fault set after the run ends (review SC-07)
        col.addWidget(self.fault_warning)
        self.run_button = button("Run ensemble", self.start, "primary")
        self.run_button.setEnabled(False)
        col.addLayout(in_a_row(self.run_button))
        self.status = _note()
        col.addWidget(self.status)
        self.seed = QSpinBox()
        self.seed.setRange(0, 2_147_483_647)
        self.seed.setToolTip("The same seed gives the same draws, so that a run can be repeated.")
        self.samples = QSpinBox()
        self.samples.setRange(MIN_SAMPLES, MAX_SAMPLES)
        self.samples.setValue(DEFAULT_SAMPLES)
        self.samples.setToolTip("How many times the scenario is run.")
        self.spread = NumberBox()
        self.spread.setRange(0, MAX_SCALE)
        self.spread.setSingleStep(0.25)
        self.spread.setValue(1)
        self.spread.setSuffix(" ×")
        self.spread.setToolTip("Multiplier on each evidence-based range. Zero uses nominal inputs.")
        numbers = Fields(least=130)
        for name, control in (
            ("Samples", self.samples),
            ("Seed", self.seed),
            ("Spread", self.spread),
        ):
            numbers.add(name, control)
            control.setAccessibleName(name)
            control.valueChanged.connect(self.refresh_status)
        col.addWidget(Disclosure("Samples, seed and spread", numbers))
        col.addStretch(1)
        return frame

    def _result_card(self):
        """How far one outcome can move, its time history and, in closed rows, what moves it and where the ranges
        come from."""
        frame, col = card()
        self.record_button = button("Record prediction…", self.record_prediction)
        col.addLayout(title_row("Range of results", self.record_button))
        self.prompt = Prose("Run the ensemble to see how far each result could move.")
        col.addWidget(self.prompt)
        self.results = QWidget()
        col.addWidget(self.results)
        found = QVBoxLayout(self.results)
        found.setContentsMargins(0, 0, 0, 0)
        found.setSpacing(9)
        self.outcome = self._selector(found, "Outcome", OUTCOMES)
        readings = Fields(least=125)
        found.addWidget(readings)
        self.readings = [
            readings.add(title, label("—", "metric"))
            for title in ("5th percentile", "Median", "95th percentile")
        ]
        self.summary = _note()
        found.addWidget(self.summary)
        self.channel = self._selector(found, "Time history", HISTORIES)
        self.plot = _BandPlot()
        found.addWidget(self.plot)
        found.addWidget(
            Prose("The band holds the middle 90 % of the runs, and the line is the median.")
        )

        self.ranking = _table(
            "Sensitivity ranking",
            ("Rank", "Input", "Spearman ρ", "Measurement to narrow the range"),
            (1, 3),
        )
        self.rank_note = _note()
        self.ranking_row = Disclosure("What matters most", self.ranking, self.rank_note)
        self.evidence = _table(
            "Ratings and their ranges",
            ("Input", "Evidence basis", "Nominal", "Sampling range"),
            (0,),
        )
        for table in (self.ranking, self.evidence):
            whole_rows(table, 12)
        self.evidence_detail = _note()
        self.evidence_row = Disclosure(
            "Ratings and their ranges",
            "Select a rating to see its source and a measurement that could narrow its range.",
            self.evidence,
            self.evidence_detail,
        )
        col.addLayout(
            rows(
                self.ranking_row,
                self.evidence_row,
                sources(
                    "Every rating is drawn on its own, and evenly, from its range. The width of the range is an "
                    "assumption that follows from the evidence: narrow for a manufacturer's value, wide for a "
                    "teaching value.",
                    "The percentiles are taken at each moment on its own, so the edge of the band is not one run. "
                    "They show the spread of the model under these assumptions, not a confidence interval.",
                    "The ranking uses the Spearman rank correlation between a rating and the outcome. It shows an "
                    "association within the runs, not a cause.",
                ),
            )
        )
        col.addStretch(1)
        self.evidence.selectionModel().currentChanged.connect(self._show_evidence)
        self.channel.currentIndexChanged.connect(self._show_history)
        self.outcome.currentIndexChanged.connect(self._show_outcome)
        return frame

    @staticmethod
    def _selector(layout, name, items):
        selector = QComboBox()
        for key, (title, unit) in items.items():
            selector.addItem(f"{title} ({unit})", key)
        layout.addLayout(in_a_row(caption(name, selector), selector))
        return selector

    def bind(self, project):
        self._serial += 1
        self.project = project
        self.result = self._result_project = None
        self._preview_components = None
        self.refresh_status()
        self._show_result()

    def _settings(self):
        return self.samples.value(), self.seed.value(), self.spread.value()

    def refresh_status(self, *_):
        if self.project is None:
            return
        _, _, scale = self._settings()
        scene = self.project.scenario
        fault = "No fault" if scene.fault == "None" else f"{scene.fault} at {scene.fault_min:g} min"
        late = model.fault_after_run(scene)
        if late:
            fault += " (after the run ends)"
        self.scenario_context.setText(
            f"The scenario in {SCENARIO_WORKSPACE}: {scene.duration_min:g} min duration · "
            f"{scene.ambient_c:g} °C ambient · {fault}"
        )
        self.fault_warning.setText(
            f"{scene.fault} at {scene.fault_min:g} min is after the run ends at "
            f"{scene.duration_min:g} min, so it does not happen in any run of the ensemble."
            if late
            else ""
        )
        if (
            self.project.components != self._preview_components
            or scale != self._preview_scale
            or self._preview_error
        ):
            self._preview_components = deepcopy(self.project.components)
            self._preview_scale = scale
            self._preview_error = ""
            try:
                self._assumptions = assumptions_for(self.project, scale)
            except ValueError as err:
                self._assumptions = ()
                self._preview_error = str(err)
            self.evidence.model().replace(
                [
                    (
                        a.label,
                        a.basis,
                        f"{a.nominal:.5g} {a.unit}",
                        f"{a.lower:.5g}–{a.upper:.5g} {a.unit}",
                    )
                    for a in self._assumptions
                ]
            )
            self.evidence_row.set_hint(f"{len(self._assumptions)} ratings vary")
            if self._assumptions:
                self.evidence.selectRow(0)
            self._show_evidence()
        self.run_button.setEnabled(self.job is None and not self._preview_error)
        message = ""
        recordable = False
        if self.job:
            message = (
                "Running the ensemble from a snapshot of the aircraft and settings."
                if self.job.serial == self._serial
                else "Finishing the ensemble for the previous aircraft."
            )
        if self.result:
            result = self.result
            completed = f"{result.samples} samples · seed {result.seed} · spread {result.scale:g}×."
            stale = self.project != self._result_project or self._settings() != (
                result.samples,
                result.seed,
                result.scale,
            )
            if stale:
                completed += " Inputs have changed. Run again to update the displayed results."
            recordable = not stale
            message = f"{message} {completed}".strip()
        self.record_button.setEnabled(recordable)
        self.record_button.setToolTip(
            "Save this ensemble as a prediction record before you test."
            if recordable
            else "Inputs have changed since the last run. Run the ensemble again to record its prediction."
            if self.result
            else "Run an ensemble first, then record its prediction before you test."
        )
        if self._preview_error:
            message = f"{message} {self._preview_error}".strip()
        self.status.setText(message)
        self.status.setVisible(bool(message))

    def _show_evidence(self, *_):
        row = self.evidence.currentIndex().row()
        if row < 0:
            self.evidence_detail.setText("No evidence inputs to sample.")
            return
        item = self._assumptions[row]
        self.evidence_detail.setText(
            f"{item.label}\n{item.source}\nMeasurement — {item.measurement}"
        )

    def start(self):
        if not self.run_button.isEnabled():
            return
        self.job = _Job(self._serial, self.project, self._settings())
        self.job.signals.done.connect(self._finish)
        self.refresh_status()
        QThreadPool.globalInstance().start(self.job)

    def record_prediction(self):
        if not self.record_button.isEnabled():
            return
        dialog = RecordPredictionDialog(self._result_project, self.result, self)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted and dialog.saved_path
        path = dialog.saved_path
        dialog.deleteLater()
        if accepted:
            self.prediction_saved.emit(path)

    def _finish(self, serial, result, error):
        job = self.job
        self.job = None
        if serial == self._serial:
            if error:
                self.refresh_status()
                self.status.setText(f"Ensemble failed. {error} {self.status.text()}".strip())
                self.status.show()
                return
            first, self.result, self._result_project = self.result is None, result, job.project
            if first and not result.outcomes[self.outcome.currentData()].observed:
                self.outcome.setCurrentIndex(
                    self.outcome.findData("peak_temp_c")
                )  # always observed
            self._show_result()
        self.refresh_status()

    def _show_result(self):
        """Show what the runs found, or before a run what to do first."""
        found = self.result is not None
        self.prompt.setHidden(found)
        for widget in (self.results, self.record_button, self.ranking_row):
            widget.setVisible(found)
        if found:
            self._show_history()
            self._show_outcome()

    def _show_history(self, *_):
        field = self.channel.currentData()
        title, unit = HISTORIES[field]
        if field == "soc_pct" and not self.result.outcomes["final_soc_pct"].observed:
            self.plot.set_series(
                (), None, title, unit, "Battery charge is unavailable without connected storage."
            )
        else:
            self.plot.set_series(
                self.result.times_min, getattr(self.result, field), title, unit, ""
            )

    def _show_outcome(self, *_):
        self.ranking.model().replace([])
        self.ranking_row.set_hint("")
        key = self.outcome.currentData()
        outcome = self.result.outcomes[key]
        _, unit = OUTCOMES[key]
        for reading, value in zip(self.readings, (outcome.p05, outcome.p50, outcome.p95)):
            reading.setText(f"{value:.4g} {unit}" if outcome.observed else "—")
        no_storage = (
            key in ("time_to_empty_min", "final_soc_pct")
            and not self.result.outcomes["final_soc_pct"].observed
        )
        summary = ""
        if no_storage:
            summary = "Unavailable without connected storage."
        elif key == "time_to_empty_min":
            summary = (
                f"{outcome.observed} of {self.result.samples} runs reached empty. "
                f"{self.result.samples - outcome.observed} still charged at scenario end."
            )
            if outcome.observed:
                summary += " Percentiles and ranking use runs that reached empty."
        self.summary.setText(summary)
        self.summary.setVisible(bool(summary))
        if no_storage:
            self.rank_note.clear()
            return
        if outcome.sensitivity:
            self.ranking.model().replace(
                [
                    (
                        str(rank),
                        entry.assumption.label,
                        f"{entry.correlation:+.3f}",
                        entry.assumption.measurement,
                    )
                    for rank, entry in enumerate(outcome.sensitivity, 1)
                ]
            )
            self.ranking_row.set_hint(outcome.sensitivity[0].assumption.label)
            message = "Sorted by absolute Spearman rank correlation."
        elif not outcome.observed:
            message = "Ranking unavailable because no depletion was observed."
        else:
            message = (
                "Ranking needs varying inputs and outcomes across at least three observed runs."
            )
        self.rank_note.setText(message)
