"""Qt workspace for an independent C172P reference experiment."""

import csv
import io
from math import ceil, floor

from PySide6.QtCore import QIODevice, QObject, QPointF, QRectF, QRunnable, QSaveFile, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)

from .flight import DT_HZ, MODEL_NAME, MODEL_SOURCE, FlightCase, FlightResult, run_flight


class _Signals(QObject):
    finished = Signal(object)
    failed = Signal(str)


class _FlightJob(QRunnable):
    def __init__(self, case):
        super().__init__()
        self.case = case
        self.signals = _Signals()

    @Slot()
    def run(self):
        try:
            result = run_flight(self.case)
        except Exception as exc:
            self.signals.failed.emit(str(exc))
        else:
            self.signals.finished.emit(result)


CHANNELS = {
    "Altitude MSL (ft)": ("altitude_ft", "ft", 10),
    "Calibrated airspeed (kt)": ("airspeed_kcas", "kt", 1),
    "Pitch attitude (°)": ("pitch_deg", "°", 1),
    "Bank angle (°)": ("bank_deg", "°", 1),
    "Throttle command (%)": ("throttle", "%", 1),
}


class _Trace(QWidget):
    def __init__(self):
        super().__init__()
        self.result = None
        self.previous = None
        self.channel = next(iter(CHANNELS))
        self.setMinimumSize(250, 190)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Reference flight time series")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#10202d"))
        painter.setFont(QFont("Segoe UI", 9))
        if self.result is None:
            painter.setPen(QColor("#bed0de"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Run a flight to plot telemetry")
            return
        attribute, unit, tick = CHANNELS[self.channel]
        multiplier = 100 if attribute == "throttle" else 1
        series = [(self.result, QColor("#5ae1c2"))]
        if self.previous is not None:
            series.insert(0, (self.previous, QColor("#e6b35a")))
        values = [getattr(row, attribute) * multiplier for result, _ in series for row in result.samples]
        low = floor((min(values) - tick / 4) / tick) * tick
        high = ceil((max(values) + tick / 4) / tick) * tick
        xmax = max(result.case.duration_s for result, _ in series)
        rect = QRectF(73, 24, self.width() - 96, self.height() - 64)
        painter.setFont(QFont("Segoe UI", 8))
        for i in range(5):
            ratio = i / 4
            x = rect.left() + ratio * rect.width()
            y = rect.bottom() - ratio * rect.height()
            painter.setPen(QColor("#284353"))
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            painter.setPen(QColor("#b4cada"))
            ordinate = low + ratio * (high - low)
            label = f"{ordinate:,.0f}" if abs(high - low) >= 8 else f"{ordinate:.1f}"
            painter.drawText(QRectF(0, y - 10, 64, 20), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, label)
            painter.drawText(QRectF(x - 25, rect.bottom() + 4, 50, 18), Qt.AlignmentFlag.AlignCenter, f"{ratio * xmax:g} s")
        painter.setPen(QColor("#d0e0e9"))
        painter.drawText(QPointF(12, 16), unit)
        for result, color in series:
            path = QPainterPath()
            for i, row in enumerate(result.samples):
                x = rect.left() + row.time_s / xmax * rect.width()
                y = rect.bottom() - (getattr(row, attribute) * multiplier - low) / (high - low) * rect.height()
                if i == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            painter.setPen(QPen(color, 2.2))
            painter.drawPath(path)


class FlightPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.mass_kg = 0.0
        self.station_m = 0.0
        self.result: FlightResult | None = None
        self.previous = None
        self.job = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        content = QWidget()
        scroll.setWidget(content)
        outer.addWidget(scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(22, 16, 22, 16)
        layout.setSpacing(10)

        title = QLabel("Cessna 172P  /  Cruise response")
        title.setProperty("role", "title")
        layout.addWidget(title)
        source = QLabel(
            f'<a style="color:#11675e" href="{MODEL_SOURCE}">JSBSim c172p reference model</a>'
            " · Educational aircraft model · Standard atmosphere, still air"
        )
        source.setOpenExternalLinks(True)
        source.setWordWrap(True)
        layout.addWidget(source)

        config = QHBoxLayout()
        layout.addLayout(config)
        left, right = QFormLayout(), QFormLayout()
        for form in (left, right):
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            config.addLayout(form, 1)
        self.altitude = self._spin(2000, 6000, 4000, 250, " ft MSL")
        self.speed = self._spin(80, 105, 95, 1, " KCAS")
        self.duration = self._spin(15, 90, 40, 5, " s")
        self.maneuver = QComboBox()
        self.maneuver.addItems(["Throttle reduction", "Hold trim controls"])
        self.loading = QComboBox()
        self.loading.addItems(["Installed equipment", "Empty baggage station"])
        left.addRow("Altitude", self.altitude)
        left.addRow("Airspeed", self.speed)
        left.addRow("Duration", self.duration)
        right.addRow("Experiment", self.maneuver)
        right.addRow("Baggage load", self.loading)
        self.payload_label = QLabel()
        self.payload_label.setWordWrap(True)
        layout.addWidget(self.payload_label)
        self.case_note = QLabel()
        self.case_note.setWordWrap(True)
        layout.addWidget(self.case_note)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.run_button = QPushButton("Run flight")
        self.run_button.setProperty("role", "primary")
        self.run_button.clicked.connect(self._start)
        actions.addWidget(self.run_button)
        self.export = QPushButton("Export CSV…")
        self.export.setEnabled(False)
        self.export.clicked.connect(self._export)
        actions.addWidget(self.export)
        actions.addStretch(1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        toolbar = QHBoxLayout()
        layout.addLayout(toolbar)
        self.channel = QComboBox()
        self.channel.addItems(CHANNELS)
        toolbar.addWidget(self.channel)
        self.overlay = QCheckBox("Overlay previous run")
        self.overlay.setEnabled(False)
        toolbar.addWidget(self.overlay)
        toolbar.addStretch()
        self.chart = _Trace()
        layout.addWidget(self.chart, 1)
        self.stats = QLabel()
        self.stats.setWordWrap(True)
        layout.addWidget(self.stats)
        self.channel.currentTextChanged.connect(self._plot)
        self.overlay.toggled.connect(self._plot)
        for spin in (self.altitude, self.speed, self.duration):
            spin.valueChanged.connect(self._inputs_changed)
        for combo in (self.maneuver, self.loading):
            combo.currentIndexChanged.connect(self._inputs_changed)
        self._inputs_changed()

    @staticmethod
    def _spin(low, high, value, step, suffix):
        spin = QSpinBox()
        spin.setRange(low, high)
        spin.setValue(value)
        spin.setSingleStep(step)
        spin.setSuffix(suffix)
        return spin

    def set_payload(self, mass_kg, station_m):
        self.mass_kg = float(mass_kg)
        self.station_m = float(station_m or 0)
        self._inputs_changed()

    def _case(self):
        return FlightCase(
            self.mass_kg if self.loading.currentIndex() == 0 else 0,
            self.altitude.value(), self.speed.value(), self.duration.value(),
            self.maneuver.currentIndex() == 0,
        )

    def _inputs_changed(self, *_):
        case = self._case()
        mapping = "The C172P combines this equipment at its 95 in baggage station."
        if self.loading.currentIndex() == 1:
            mapping = "The C172P baggage station is empty for this run."
        self.payload_label.setText(
            f"Editor equipment totals {self.mass_kg:.1f} kg at station {self.station_m:.2f} m. {mapping}"
        )
        self.case_note.setText(
            "The aircraft starts in level cruise trim. At 5 s, throttle drops by 15 percentage points. Other controls stay fixed."
            if case.power_step else
            "The aircraft starts in level cruise trim. All controls stay at their trimmed positions."
        )
        ready = 0 <= case.payload_kg <= 54
        self.run_button.setEnabled(ready and self.job is None)
        if self.job is not None:
            return
        if not ready:
            self.status.setText("This experiment accepts 0–54 kg. Choose an empty baggage station or revise the installed equipment.")
        elif self.result is not None and self.result.case != case:
            self.status.setText("Inputs changed. The chart and CSV refer to the last completed run.")
        elif self.result is not None:
            self.status.setText(f"Run complete · JSBSim {self.result.engine_version} · {DT_HZ} Hz integration · 1 s samples")
        else:
            self.status.clear()

    def _start(self):
        if self.job is not None:
            return
        self.job = _FlightJob(self._case())
        self.job.signals.finished.connect(self._finished)
        self.job.signals.failed.connect(self._failed)
        self.run_button.setEnabled(False)
        self.status.setText("Trimming aircraft and integrating flight…")
        QThreadPool.globalInstance().start(self.job)

    @Slot(object)
    def _finished(self, result):
        self.previous, self.result = self.result, result
        self.job = None
        self.export.setEnabled(True)
        self.overlay.setEnabled(self.previous is not None)
        self._inputs_changed()
        self._plot()

    @Slot(str)
    def _failed(self, message):
        self.job = None
        self._inputs_changed()
        suffix = " The chart still shows the last completed run." if self.result else ""
        self.status.setText(message + suffix)

    def _plot(self, *_):
        self.chart.channel = self.channel.currentText()
        self.chart.result = self.result
        self.chart.previous = self.previous if self.overlay.isChecked() else None
        self.chart.update()
        if self.result is None:
            return
        first, last = self.result.samples[0], self.result.samples[-1]
        case = self.result.case
        summary = (
            f"Current run · {case.payload_kg:.1f} kg baggage · {self.result.mass_kg:.1f} kg initial gross mass · "
            f"CG {self.result.cg_in:.1f} in aft of datum · Δ altitude {last.altitude_ft-first.altitude_ft:+.0f} ft · "
            f"Δ airspeed {last.airspeed_kcas-first.airspeed_kcas:+.1f} kt"
        )
        if self.chart.previous:
            prior = self.previous.case
            control = "throttle reduction" if prior.power_step else "hold trim"
            summary += f"\nAmber trace · Previous run · {prior.payload_kg:.1f} kg baggage, {prior.altitude_ft} ft, {prior.airspeed_kcas} KCAS, {control}"
        self.stats.setText(summary)

    def _export(self):
        result = self.result
        if result is None:
            return
        name, _ = QFileDialog.getSaveFileName(self, "Export flight telemetry", "c172p-flight.csv", "CSV files (*.csv)")
        if not name:
            return
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        settings = vars(result.case)
        case_headers = [f"case_{name}" for name in settings]
        writer.writerow(["model", "jsbsim_version", "integration_hz", "gross_mass_kg", "cg_x_in", *case_headers, *vars(result.samples[0])])
        for row in result.samples:
            writer.writerow([MODEL_NAME, result.engine_version, DT_HZ, result.mass_kg, result.cg_in, *settings.values(), *vars(row).values()])
        data = buffer.getvalue().encode("utf-8")
        output = QSaveFile(name)
        if not output.open(QIODevice.OpenModeFlag.WriteOnly) or output.write(data) != len(data) or not output.commit():
            self.status.setText(f"Could not export the flight. {output.errorString()}")
        else:
            self.status.setText(f"Saved flight telemetry to {name}")
