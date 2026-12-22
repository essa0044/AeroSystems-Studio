"""Open a prediction record, attach measurements and check that its ensemble reproduces (roadmap 3.1)."""

import hashlib
import logging
import math
from pathlib import Path

from PySide6.QtCore import QLocale, QObject, QRunnable, QSignalBlocker, Qt, QThreadPool, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import crashes, measured_import, model, predictions, studies
from .number_box import TYPED, number_question, reading
from .page import (
    Disclosure,
    Notice,
    Prose,
    TitleRow,
    in_a_row,
    primary,
    rows,
    scrolling,
    sources,
    usable,
    whole_rows,
)
from .theme import button, caption, card, label, warn
from .uncertainty import OUTCOMES
from .uncertainty_panel import HISTORIES, RECORD_FILTER, _BandPlot, _note, _table
from .workspaces import WORKSPACES_BY_KEY

RECORDING_WORKSPACE = WORKSPACES_BY_KEY["uncertainty"].label


def _number(text, locale):
    """(value, question): a typed number, read as a NumberBox reads it, which cannot be empty as this field is at first.
    Without a value, the question is about a thousands separator, or "" where the text is not a number."""
    typed, decimal = text.strip(), locale.decimalPoint()
    if TYPED.fullmatch(typed):
        plain = reading(typed, decimal, locale.groupSeparator())
        if plain is None:
            return None, number_question(typed, decimal)
        typed = plain.replace(decimal, ".")
    for known in (QLocale(locale), QLocale.c()):
        known.setNumberOptions(QLocale.NumberOption.RejectGroupSeparator)
        value, ok = known.toDouble(typed)
        if ok and math.isfinite(value):
            return value, ""
    return None, ""


def _value(value):
    return "—" if value is None else f"{value:.4g}"


class _Signals(QObject):
    done = Signal(int, object, str)


class _Rerun(QRunnable):
    def __init__(self, serial, plan):
        super().__init__()
        self.serial = serial
        self.plan = plan
        self.signals = _Signals()

    def run(self):
        try:
            result = predictions.rerun(self.plan)
            nominal = model.simulate(self.plan.project)
        except (ValueError, ArithmeticError) as err:
            self.signals.done.emit(self.serial, None, str(err))
        except Exception:
            logging.getLogger(__name__).exception("Reproduction worker failed")
            self.signals.done.emit(self.serial, None, crashes.unexpected_error_message())
        else:
            self.signals.done.emit(self.serial, (result, nominal), "")


class AttachMeasurementDialog(QDialog):
    """Collect one measured value in the predicted unit, with how it was measured and an optional file."""

    def __init__(self, record, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Attach measurement")
        self.resize(540, 430)
        self.file = self.measurement = None
        layout = QVBoxLayout(self)
        layout.addWidget(
            _note(
                "Type a value you measured, in the unit of the prediction. Studio records it as "
                "entered by student, with the time you attach it."
            )
        )
        form = QGridLayout()
        layout.addLayout(form)
        self.outcome = QComboBox()
        self.outcome.setAccessibleName("Measured outcome")
        for key in predictions.attachable_outcomes(record.prediction):
            title, unit = OUTCOMES[key]
            self.outcome.addItem(f"{title} ({unit})", key)
        self.value = QLineEdit()
        self.value.setAccessibleName("Measured value")
        self.unit = label("", "muted")
        self.method = QPlainTextEdit()
        self.method.setAccessibleName("How it was measured")
        self.method.setTabChangesFocus(True)
        self.method.setPlaceholderText("Instrument, test conditions and how the value was read")
        form.addWidget(caption("Measured outcome", self.outcome), 0, 0)
        form.addWidget(self.outcome, 0, 1, 1, 2)
        form.addWidget(caption("Measured value", self.value), 1, 0)
        form.addWidget(self.value, 1, 1)
        form.addWidget(self.unit, 1, 2)
        form.addWidget(caption("How it was measured", self.method), 2, 0, Qt.AlignmentFlag.AlignTop)
        form.addWidget(self.method, 2, 1, 1, 2)
        files = QHBoxLayout()
        layout.addLayout(files)
        self.choose_button = button("Choose supporting file…", self.choose_file)
        files.addWidget(self.choose_button)
        self.clear_button = button("Clear file", self.clear_file)
        files.addWidget(self.clear_button)
        files.addStretch()
        self.file_label = _note()
        layout.addWidget(self.file_label)
        layout.addWidget(
            _note(
                "Permanent: an attached measurement cannot be edited or removed. To correct one, "
                "attach a new measurement and explain the correction in how it was measured."
            )
        )
        self.error = _note()
        layout.addWidget(self.error)
        buttons = QDialogButtonBox()
        self.attach_button = buttons.addButton("Attach", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.outcome.currentIndexChanged.connect(self._show_unit)
        self._show_unit()
        self._show_file()

    def _show_unit(self, *_):
        key = self.outcome.currentData()
        unit = OUTCOMES[key][1]
        lower, upper = predictions.MEASURED_RANGES[key]
        self.unit.setText(unit)
        self.value.setPlaceholderText(f"{lower} to {upper}")

    def _show_file(self):
        if self.file is None:
            self.file_label.setText(
                "No supporting file. Studio stores a file's name, SHA-256 and size, "
                "never its folder or contents."
            )
        else:
            self.file_label.setText(
                f"{self.file['name']} · {self.file['size_bytes']} bytes · "
                f"SHA-256 {self.file['sha256']}"
            )
        self.clear_button.setEnabled(self.file is not None)

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose supporting file", "", "All files (*)")
        if not path:
            return
        try:
            self.file = predictions.file_reference(path)
        except (OSError, ValueError) as err:
            warn(self, "File not added", str(err))
            return
        self._show_file()

    def clear_file(self):
        self.file = None
        self._show_file()

    def accept(self):
        key = self.outcome.currentData()
        unit = OUTCOMES[key][1]
        lower, upper = predictions.MEASURED_RANGES[key]
        value, question = _number(self.value.text(), self.value.locale())
        if value is None or not lower <= value <= upper:
            self.error.setText(
                question or f"Enter the measured value as a number from {lower} to {upper} {unit}."
            )
            self.value.setFocus()
            return
        note = self.method.toPlainText().strip()
        if not note or len(note) > predictions.METHOD_NOTE_CHARACTERS:
            self.error.setText(
                f"Describe how it was measured in 1–{predictions.METHOD_NOTE_CHARACTERS} characters."
            )
            self.method.setFocus()
            return
        self.measurement = {
            "outcome": key,
            "value": value,
            "unit": unit,
            "method_note": note,
            "file": self.file,
        }
        super().accept()


class PredictionPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.path = self.record = self.plan = self.job = None
        self._ensemble = self._nominal = self._trace = None
        self._serial = 0
        self._comparisons = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        layout = scrolling(outer)
        layout.addWidget(self._record_card())
        self.compared = self._compared_card()  # there is nothing to compare before a record is open
        layout.addWidget(self.compared)
        layout.addStretch(1)
        self._show_history()
        self._show_record()

    def _record_card(self):
        """The record that is open and whether it can be trusted. Its settings and its hash are in a closed row."""
        frame, col = card()
        self.attach_button = button("Attach measurement…", self.attach)
        self.open_button = button("Open prediction record…", self.open_dialog)
        col.addWidget(TitleRow("Prediction record", self.attach_button, self.open_button))
        self.prompt = Prose(
            f"A record keeps what you predicted before a test. Record one in {RECORDING_WORKSPACE}, do the test, "
            "then come back here to add what you measured."
        )
        col.addWidget(self.prompt)
        self.summary = _note()
        col.addWidget(self.summary)
        self.integrity = _note()
        self.reproduction = _note()
        self.warning = Notice(warning=True)  # a record that is changed, or does not reproduce
        col.addWidget(self.warning)
        self.action_note = Notice()
        col.addWidget(self.action_note)
        self.details = _note()
        self.copy_button = button("Copy prediction SHA-256", self.copy_hash)
        self.checks_row = Disclosure(
            "Checks and settings",
            self.integrity,
            self.reproduction,
            self.details,
            in_a_row(self.copy_button),
        )
        col.addWidget(self.checks_row)
        return frame

    def _compared_card(self):
        """The predicted bands and what was measured. The time history is in a closed row."""
        frame, col = card()
        col.addWidget(label("Predicted outcomes", "section"))
        self.outcomes = _table(
            "Predicted outcomes",
            ("Outcome", "5th percentile", "Median", "95th percentile", "Runs observed"),
            (0,),
        )
        col.addWidget(whole_rows(self.outcomes))
        col.addWidget(label("Measurements compared with the prediction", "section"))
        self.measurements = _table(
            "Measurements compared with the prediction",
            (
                "#",
                "Outcome",
                "Measured",
                "Predicted band",
                "Position",
                "Median − measured",
                "How it was measured",
                "Supporting file",
                "Recorded (UTC)",
            ),
            (6,),
            wrap=True,
        )
        col.addWidget(whole_rows(self.measurements, 8))
        self.measurement_detail = _note()
        col.addWidget(self.measurement_detail)
        self.measurements.selectionModel().currentChanged.connect(self._show_measurement)
        col.addLayout(
            rows(
                self._history_row(),
                sources(
                    "Bands are the 5th to 95th percentiles of the ensemble under the recorded input ranges. "
                    "They show the spread of the model under assumed priors, not a confidence interval."
                ),
            )
        )
        return frame

    def _history_row(self):
        self.history_channel = QComboBox()
        self.history_channel.setAccessibleName("Time history channel")
        self.import_trace_button = button("Compare bench CSV…", self.import_trace)
        self.clear_trace_button = button("Clear trace", self.clear_trace)
        self.history_chart = _BandPlot()
        self.history_chart.setAccessibleName("Reproduced prediction time history")
        self.trace_note = _note()
        self.history_channel.currentIndexChanged.connect(self._show_history)
        return Disclosure(
            "Reproduced time history",
            in_a_row(
                caption("Channel", self.history_channel),
                self.history_channel,
                self.import_trace_button,
                self.clear_trace_button,
            ),
            self.history_chart,
            self.trace_note,
            hint="compare it with a bench CSV",
        )

    def open_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open prediction record", "", RECORD_FILTER)
        if path:
            self.open_record(path)

    def open_record(self, path):
        try:
            record = predictions.load_record(path)
        except (OSError, ValueError) as err:
            warn(self, "Open failed", str(err))
            return False
        self.path, self.record = str(path), record
        self._say("")
        self._show_record()
        self._check_reproduction()
        if not record.verified:
            warn(
                self,
                "Record cannot be verified",
                "This record opens read-only, so measurements cannot be "
                "attached.\n\n" + "\n".join(record.problems),
            )
        return True

    def _show_record(self):
        record = self.record
        self.prompt.setHidden(record is not None)
        for widget in (self.summary, self.attach_button, self.checks_row, self.compared):
            widget.setVisible(record is not None)
        primary(self.open_button, record is None)  # the next thing to do is the page's green button
        primary(self.attach_button, record is not None)
        if record is None:
            return
        self.copy_button.setEnabled(record.verified)
        prediction = record.prediction
        method, versions = prediction["method"], prediction["versions"]
        name = prediction["aircraft"].get("name")
        self.summary.setText(
            f"{Path(self.path).name} · {name if isinstance(name, str) else 'Unnamed aircraft'} · "
            f"recorded {prediction['created_utc']}\n"
            f"Hypothesis: {prediction['hypothesis'] or 'none recorded.'}"
        )
        self.details.setText(
            f"Recorded with Studio {versions['studio']} · {method['samples']} samples · seed {method['seed']} · "
            f"spread {method['spread']:g}×\nPrediction SHA-256 {record.prediction_sha256}"
        )
        count = len(record.measurements)
        if record.verified:
            self.integrity.setText(
                f"Verified: the prediction matches its SHA-256 and {count} attached "
                f"measurement{'s' if count != 1 else ''} {'are' if count != 1 else 'is'} intact."
            )
        else:
            self.integrity.setText(
                "Cannot be verified, so this record is read-only. " + " ".join(record.problems)
            )
        full = count >= predictions.MAX_MEASUREMENTS
        self.attach_button.setEnabled(record.verified and not full)
        self.attach_button.setToolTip(
            "This record cannot be verified, so it is read-only."
            if not record.verified
            else f"This record already holds {predictions.MAX_MEASUREMENTS} measurements."
            if full
            else "Add a value you measured. Attached measurements cannot be edited or removed."
        )
        samples = method["samples"]
        rows = []
        for key, (title, unit) in OUTCOMES.items():
            outcome = prediction["outcomes"][key]
            rows.append(
                (
                    f"{title} ({unit})",
                    _value(outcome["p05"]),
                    _value(outcome["p50"]),
                    _value(outcome["p95"]),
                    f"{outcome['observed']} of {samples}",
                )
            )
        self.outcomes.model().replace(rows)
        self._comparisons = predictions.compare(record)
        self.measurements.model().replace(
            [
                (
                    str(row.number),
                    row.label,
                    f"{row.value:.6g} {row.unit}",
                    f"{row.p05:.4g}–{row.p95:.4g} {row.unit}" if row.p05 is not None else "—",
                    row.status,
                    f"{row.error:+.3g} {row.unit}" if row.error is not None else "—",
                    " ".join(row.method_note.split()),
                    row.file_name or "—",
                    row.recorded_utc,
                )
                for row in self._comparisons
            ]
        )
        if self._comparisons:
            self.measurements.selectRow(len(self._comparisons) - 1)
        self.measurements.setVisible(bool(self._comparisons))
        self._show_measurement()

    def _show_measurement(self, *_):
        row = self.measurements.currentIndex().row()
        if not 0 <= row < len(self._comparisons):
            self.measurement_detail.setText("No measurements attached yet.")
            return
        item = self._comparisons[row]
        file = self.record.measurements[row]["file"]
        lines = [
            f"Measurement {item.number}: {item.value:.6g} {item.unit}, {item.status.lower()}.",
            item.note,
            f"How it was measured: {item.method_note}",
            f"Supporting file: {file['name']} · {file['size_bytes']} bytes · SHA-256 {file['sha256']}"
            if file
            else "No supporting file.",
        ]
        self.measurement_detail.setText("\n".join(line for line in lines if line))

    def _check_reproduction(self):
        self._serial += 1
        self.job = None
        self._ensemble = self._nominal = self._trace = None
        self._set_history_channels()
        try:
            self.plan = predictions.reproduction_plan(self.record)
        except Exception:
            logging.getLogger(__name__).exception("Reproduction plan failed")
            self.plan = None
            self._show_reproduction(
                "not reproduced",
                crashes.unexpected_error_message(
                    "Studio could not check whether this prediction reproduces."
                ),
            )
            return
        if not self.plan.runnable:
            self._show_reproduction("not run again", predictions.not_run(self.plan).message)
            return
        self._show_reproduction(
            "checking", f"Re-running {self.plan.samples} samples to check reproduction…"
        )
        self.job = _Rerun(self._serial, self.plan)
        self.job.signals.done.connect(self._finish)
        QThreadPool.globalInstance().start(self.job)

    def _finish(self, serial, runs, error):
        if serial != self._serial:
            return
        self.job = None
        if error:
            self._show_reproduction("not reproduced", f"Reproduction check failed. {error}")
        else:
            result, nominal = runs
            assessment = predictions.assess(self.record, self.plan, result)
            same = assessment.status in ("exact", "rounding")
            self._show_reproduction("reproduced" if same else "not reproduced", assessment.message)
            if self.record.verified and same:
                self._ensemble, self._nominal = result, nominal
                self._set_history_channels()

    def _show_reproduction(self, outcome, message):
        """Say in the closed row whether Studio gets the recorded prediction again, and in a word beside it. What
        weakens the record is also a warning on the page."""
        self.reproduction.setText(message)
        verified = self.record.verified
        self.checks_row.set_hint(f"{'verified' if verified else 'not verified'}, {outcome}")
        weak = [] if verified else [self.integrity.text()]
        if outcome == "not reproduced":
            weak.append(message)
        self.warning.setText("\n".join(weak))

    def _set_history_channels(self):
        with QSignalBlocker(self.history_channel):
            self.history_channel.clear()
            if self._ensemble is not None:
                for field, (title, unit) in HISTORIES.items():
                    if field != "soc_pct" or self._ensemble.outcomes["final_soc_pct"].observed:
                        self.history_channel.addItem(f"{title} ({unit})", field)
        self._show_history()

    def _show_history(self, *_):
        field = self.history_channel.currentData()
        self.history_channel.setEnabled(field is not None)
        self.import_trace_button.setEnabled(field is not None)
        usable(self.clear_trace_button, self._trace is not None)
        if field is None:
            self.history_chart.set_series(
                (), None, "", "", "Available after a verified record reproduces."
            )
            self.trace_note.clear()
            return
        title, unit = HISTORIES[field]
        nominal = tuple(
            (sample.time_min, getattr(sample, field)) for sample in self._nominal.samples
        )
        measured = ()
        note = "Compare a CSV for the selected channel. The overlay lasts until you clear it or open a record."
        if self._trace:
            trace_field, name, digest, match = self._trace
            if field == trace_field:
                measured = tuple((time, value) for time, value, _, _ in match.rows)
                note = (
                    f"{name} · SHA-256 {digest}\n"
                    f"Nominal − measured · RMSE {match.rmse:.3g} {unit} · "
                    f"mean residual {match.bias:+.3g} {unit} · "
                    f"{len(measured)} matched, {match.excluded} outside the run"
                )
            else:
                note = f"{name} is loaded for {HISTORIES[trace_field][0].lower()}."
        self.history_chart.set_series(
            self._ensemble.times_min,
            getattr(self._ensemble, field),
            title,
            unit,
            "",
            nominal=nominal,
            measured=measured,
        )
        self.trace_note.setText(note)

    def import_trace(self):
        field, serial = self.history_channel.currentData(), self._serial
        if field is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Compare bench CSV", "", "CSV files (*.csv);;All files (*)"
        )
        if not path or serial != self._serial or field != self.history_channel.currentData():
            return
        try:
            with Path(path).open("rb") as file:
                raw = measured_import.read_limited(file, studies.MAX_TRACE_BYTES)
            trace = studies.parse_trace(raw, field)
            match = studies.match_run_trace(
                self._nominal,
                field,
                trace,
                has_storage=bool(self._ensemble.outcomes["final_soc_pct"].observed),
            )
        except (OSError, ValueError, ArithmeticError) as err:
            warn(self, "Trace not loaded", str(err))
            return
        self._trace = field, Path(path).name, hashlib.sha256(raw).hexdigest(), match
        self._show_history()

    def clear_trace(self):
        self._trace = None
        self._show_history()

    def attach(self):
        if not self.attach_button.isEnabled():
            return
        dialog = AttachMeasurementDialog(self.record, self)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        measurement = dialog.measurement
        dialog.deleteLater()
        if not accepted or measurement is None:
            return
        try:
            record = predictions.append_measurement(
                self.path, expected_sha256=self.record.prediction_sha256, **measurement
            )
        except (OSError, ValueError) as err:
            warn(self, "Attach failed", str(err))
            return
        self.record = record
        self._show_record()
        self._say(f"Attached measurement {len(record.measurements)} to {Path(self.path).name}.")

    def copy_hash(self):
        QGuiApplication.clipboard().setText(self.record.prediction_sha256)
        self._say(
            "Copied the prediction SHA-256. Submit it before you test, so that the record can be checked "
            "against it later."
        )

    def _say(self, text):
        self.action_note.setText(text)
