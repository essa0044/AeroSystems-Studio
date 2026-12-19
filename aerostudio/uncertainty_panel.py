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
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QPlainTextEdit,
    QScrollArea,
    QSpinBox,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from . import charts, crashes, model, predictions
from .number_box import NumberBox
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

RECORD_FILTER = "Prediction record (*.json)"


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


def _table(name, headers, flexible):
    view = QTableView()
    view.setAccessibleName(name)
    view.setModel(_Rows(headers, view))
    view.setAlternatingRowColors(True)
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    view.verticalHeader().hide()
    view.setMinimumHeight(155)
    header = view.horizontalHeader()
    header.setResizeContentsPrecision(60)
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    for column in flexible:
        header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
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
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 4, 0)

        setup, col = card()
        layout.addWidget(setup)
        header = QHBoxLayout()
        col.addLayout(header)
        header.addWidget(label("Ensemble settings", "section"))
        header.addStretch()
        self.record_button = button("Record prediction…", self.record_prediction)
        self.record_button.setEnabled(False)
        self.record_button.setToolTip(
            "Run an ensemble first, then record its prediction before you test."
        )
        header.addWidget(self.record_button)
        self.run_button = button("Run ensemble", self.start, "primary")
        self.run_button.setEnabled(False)
        header.addWidget(self.run_button)
        form = QGridLayout()
        col.addLayout(form)
        self.seed = QSpinBox()
        self.seed.setRange(0, 2_147_483_647)
        self.samples = QSpinBox()
        self.samples.setRange(MIN_SAMPLES, MAX_SAMPLES)
        self.samples.setValue(DEFAULT_SAMPLES)
        self.spread = NumberBox()
        self.spread.setRange(0, MAX_SCALE)
        self.spread.setSingleStep(0.25)
        self.spread.setValue(1)
        self.spread.setSuffix(" ×")
        self.spread.setToolTip("Multiplier on each evidence-based range. Zero uses nominal inputs.")
        for index, (name, control) in enumerate(
            (
                ("Seed", self.seed),
                ("Samples", self.samples),
                ("Spread", self.spread),
            )
        ):
            form.addWidget(caption(name, control), 0, index)
            form.addWidget(control, 1, index)
            control.valueChanged.connect(self.refresh_status)
        self.scenario_context = _note()
        col.addWidget(self.scenario_context)
        self.fault_warning = label()  # a fault set after the run ends (review finding SC-07)
        self.fault_warning.setTextFormat(Qt.TextFormat.PlainText)
        self.fault_warning.setWordWrap(True)
        self.fault_warning.hide()
        col.addWidget(self.fault_warning)
        self.status = _note()
        col.addWidget(self.status)

        evidence, col = card()
        layout.addWidget(evidence)
        col.addWidget(label("Evidence inputs", "section"))
        col.addWidget(
            _note(
                "Each range is an independent uniform sampling assumption. "
                "Select a row to see its source and a measurement that could narrow the range."
            )
        )
        self.evidence = _table(
            "Evidence inputs", ("Input", "Evidence basis", "Nominal", "Sampling range"), (0,)
        )
        col.addWidget(self.evidence)
        self.evidence_detail = _note()
        col.addWidget(self.evidence_detail)
        self.evidence.selectionModel().currentChanged.connect(self._show_evidence)

        histories, col = card()
        layout.addWidget(histories)
        self.channel = self._selector(col, "Time history", HISTORIES)
        col.addWidget(
            _note(
                "Shaded area shows the pointwise 5th–95th percentiles. Solid line shows the median."
            )
        )
        self.plot = _BandPlot()
        col.addWidget(self.plot)
        self.channel.currentIndexChanged.connect(self._show_history)

        outcomes, col = card()
        layout.addWidget(outcomes)
        self.outcome = self._selector(col, "Outcome", OUTCOMES)
        self.summary = _note()
        col.addWidget(self.summary)
        col.addWidget(label("Sensitivity ranking", "section"))
        self.ranking = _table(
            "Sensitivity ranking",
            ("Rank", "Input", "Spearman ρ", "Measurement to narrow the range"),
            (1, 3),
        )
        col.addWidget(self.ranking)
        self.rank_note = _note()
        col.addWidget(self.rank_note)
        self.outcome.currentIndexChanged.connect(self._show_outcome)
        self._show_history()
        self._show_outcome()

    @staticmethod
    def _selector(layout, name, items):
        row = QHBoxLayout()
        layout.addLayout(row)
        selector = QComboBox()
        for key, (title, unit) in items.items():
            selector.addItem(f"{title} ({unit})", key)
        row.addWidget(caption(name, selector))
        row.addWidget(selector)
        row.addStretch()
        return selector

    def bind(self, project):
        self._serial += 1
        self.project = project
        self.result = self._result_project = None
        self._preview_components = None
        self.refresh_status()
        self._show_history()
        self._show_outcome()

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
            f"{scene.duration_min:g} min duration · {scene.ambient_c:g} °C ambient · {fault}"
        )
        self.fault_warning.setText(
            f"Warning: {scene.fault} at {scene.fault_min:g} min is after the run ends at "
            f"{scene.duration_min:g} min, so it does not happen in any run of the ensemble."
            if late
            else ""
        )
        self.fault_warning.setHidden(not late)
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
        self.status.setText(message or "Run an ensemble using the current aircraft and scenario.")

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
                old_status = self.status.text() if self.result else ""
                self.status.setText(f"Ensemble failed. {error} {old_status}".strip())
                return
            self.result, self._result_project = result, job.project
            self._show_history()
            self._show_outcome()
        self.refresh_status()

    def _show_history(self, *_):
        field = self.channel.currentData()
        title, unit = HISTORIES[field]
        if self.result is None:
            self.plot.set_series((), None, title, unit, "Run an ensemble to see time histories.")
        elif field == "soc_pct" and not self.result.outcomes["final_soc_pct"].observed:
            self.plot.set_series(
                (), None, title, unit, "Battery charge is unavailable without connected storage."
            )
        else:
            self.plot.set_series(
                self.result.times_min, getattr(self.result, field), title, unit, ""
            )

    def _show_outcome(self, *_):
        self.ranking.model().replace([])
        if self.result is None:
            self.summary.setText("Run an ensemble to calculate outcome percentiles.")
            self.rank_note.clear()
            return
        key = self.outcome.currentData()
        outcome = self.result.outcomes[key]
        _, unit = OUTCOMES[key]
        no_storage = (
            key in ("time_to_empty_min", "final_soc_pct")
            and not self.result.outcomes["final_soc_pct"].observed
        )
        if no_storage:
            self.summary.setText("Unavailable without connected storage.")
            self.rank_note.clear()
            return
        summary = ""
        if outcome.observed:
            summary = (
                f"5th percentile {outcome.p05:.4g} {unit} · Median {outcome.p50:.4g} {unit} · "
                f"95th percentile {outcome.p95:.4g} {unit}."
            )
        if key == "time_to_empty_min":
            censored = self.result.samples - outcome.observed
            summary = (
                f"{outcome.observed} of {self.result.samples} runs reached empty. "
                f"{censored} still charged at scenario end. {summary}"
            )
            if outcome.observed:
                summary += " Percentiles and ranking use runs that reached empty."
        self.summary.setText(summary.strip())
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
            message = "Sorted by absolute Spearman rank correlation."
        elif not outcome.observed:
            message = "Ranking unavailable because no depletion was observed."
        else:
            message = (
                "Ranking needs varying inputs and outcomes across at least three observed runs."
            )
        self.rank_note.setText(message)
