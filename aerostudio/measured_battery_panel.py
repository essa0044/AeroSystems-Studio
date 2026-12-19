"""Measured battery lab workspace and its single-page report."""

import logging
from math import ceil
from pathlib import Path

from PySide6.QtCore import (
    QIODevice,
    QMarginsF,
    QObject,
    QPointF,
    QRectF,
    QRunnable,
    QSaveFile,
    QSignalBlocker,
    Qt,
    QThreadPool,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QPageLayout,
    QPageSize,
    QPainter,
    QPainterPath,
    QPdfWriter,
    QPen,
)
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from . import charts
from . import measured_battery as lab, pybamm_cells
from .theme import (
    CHART,
    CHART_AMBER,
    CHART_GREY,
    CHART_LIMIT,
    CHART_TEAL,
    card,
    label,
    sized_font,
    ui_font,
)

INK = QColor("#203443")
NASA_PROMPT = (
    "Compare the repeat run with the post-cycling run. Where does the baseline first diverge? "
    "Use the voltage error and cutoff timing to discuss what an earlier discharge can predict."
)
OTHER_CELL_PROMPT = (
    "This is another cell of the same set. Compare its cutoff error with that of RW3's own initial repeat. How far "
    "would you trust one measured cell to predict a battery built from others?"
)
IMPORTED_PROMPT = (
    "Where does your prediction first diverge from your measurement? Use the voltage residual and "
    "any observed cutoff to discuss how well the earlier discharge predicts the held-out run."
)
# Excel saves its Unicode Text export as .txt.
RECORDING_FILES = "CSV (*.csv);;Text (*.txt *.tsv);;All files (*)"


def _prompt(result):
    if not result.baseline.source:
        return IMPORTED_PROMPT
    return OTHER_CELL_PROMPT if lab.of_another_cell(result) else NASA_PROMPT


def _line(painter, points, project, color, width=1.6, style=Qt.SolidLine):
    path = QPainterPath(project(*points[0]))
    for point in points[1:]:
        path.lineTo(project(*point))
    painter.setPen(QPen(color, width, style))
    painter.drawPath(path)


def _draw_plot(painter, area, result, font=None, model=None):
    """The discharge chart in `area`: terminal voltage over the predicted-minus-measured residual on one time axis.

    It draws on the widget and on the report page through the shared chart axes, so both show the same content.
    A PyBaMM discharge, `model` (roadmap 2.2), joins the voltage plot with a legend row of its own; the residual stays
    the lab's.
    """
    painter.save()
    painter.translate(area.topLeft())
    width, height = area.width(), area.height()
    bounds = QRectF(0, 0, width, height)
    font = font or sized_font(painter.font(), max(7.5, painter.font().pointSizeF() - 1))
    metrics = charts.begin_area(painter, bounds, font)
    curves = (lab.trace_curve(result.baseline), lab.trace_curve(result.measured))
    extra = () if model is None else (tuple(zip(model.time_s, model.voltage_v)),)
    duration = max(curve[-1][0] for curve in curves + extra)
    time_unit, divisor = ("min", 60) if duration >= 600 else ("s", 1)
    volts = [v for curve in curves + extra for _, v in curve] + [lab.CUTOFF_V]
    residual_mv = tuple((time / divisor, value * 1000) for time, value in result.residual)
    residual_range = max(10, ceil(result.max_error_v * 100) * 10)
    x_axis = charts.Axis(0, duration / divisor, f"Elapsed discharge ({time_unit})")
    y_voltage = charts.Axis(*charts.padded(min(volts), max(volts), 0.04), "Terminal voltage (V)")
    y_residual = charts.Axis(
        -residual_range, residual_range, "Predicted − measured (mV)", plus=True
    )
    # The residual plot gets room for two tick spacings, so its negative, zero and positive ticks show even on the
    # report page; a tall area gives it at least 38 % of the height.
    spare = QRectF(0, 0, width, 1000)
    overhead = 1000 - charts.plot_rect(spare, metrics, y_residual).height()
    split = round(height - max(overhead + 2 * charts.Y_SPACING, 0.38 * height))
    upper, lower = QRectF(0, 0, width, split), QRectF(0, split, width, height - split)
    # The time axis is labelled once, under the residual; both plots share its left and right edges.
    voltage_rect = charts.plot_rect(upper, metrics, y_voltage, rows=1 + len(extra), below=0)
    residual_rect = charts.plot_rect(lower, metrics, y_residual)
    left = max(voltage_rect.left(), residual_rect.left())
    voltage_rect.setLeft(left)
    residual_rect.setLeft(left)
    voltage = charts.fit(upper, voltage_rect, x_axis, y_voltage)
    residual = charts.fit(lower, residual_rect, x_axis, y_residual)
    charts.draw_axes(painter, voltage, metrics, x_labels=False)
    charts.draw_axes(painter, residual, metrics)
    cutoff = QColor(CHART_LIMIT)
    cutoff_line = ((0, lab.CUTOFF_V), (x_axis.hi, lab.CUTOFF_V))
    _line(painter, cutoff_line, lambda t, v: voltage.point(t, v), cutoff, 1.2, Qt.DashLine)
    _line(painter, curves[0], lambda t, v: voltage.point(t / divisor, v), QColor(CHART_TEAL), 2)
    _line(
        painter,
        curves[1],
        lambda t, v: voltage.point(t / divisor, v),
        QColor(CHART_AMBER),
        2,
        Qt.DashLine,
    )
    model_color = QColor(CHART_GREY)
    for curve in extra:
        _line(
            painter, curve, lambda t, v: voltage.point(t / divisor, v), model_color, 2, Qt.DotLine
        )
    _line(painter, residual_mv, lambda t, v: residual.point(t, v), QColor(CHART_TEAL), 1.6)
    rows = [
        (
            (QColor(CHART_TEAL), Qt.SolidLine, "Predicted"),
            (QColor(CHART_AMBER), Qt.DashLine, "Measured"),
            (cutoff, Qt.DashLine, f"{lab.CUTOFF_V:.2f} V cutoff"),
        )
    ] + [((model_color, Qt.DotLine, model.cell.label),) for _ in extra]
    for index, entries in enumerate(rows, 1):
        legend = charts.text_row(upper, metrics, index)
        x = legend.left()
        for color, style, text in entries:
            y = legend.center().y()
            painter.setPen(QPen(color, 2, style))
            painter.drawLine(QPointF(x, y), QPointF(x + 24, y))
            painter.setPen(QColor(CHART.ink))
            painter.drawText(
                QRectF(x + 30, legend.top(), metrics.horizontalAdvance(text) + 4, legend.height()),
                Qt.AlignLeft | Qt.AlignVCenter,
                text,
            )
            x += 30 + metrics.horizontalAdvance(text) + 18
    painter.restore()


def _cutoff_text(result):
    predicted = result.baseline.cutoff_s / 60
    observed = result.measured.cutoff_s
    if observed is None:
        return f"Predicted cutoff {predicted:.2f} min · measured cutoff unobserved"
    error = result.cutoff_error_s
    return f"Cutoff {predicted:.2f} min predicted · {observed / 60:.2f} min measured · predicted − measured {error:+.1f} s"


def _voltage_text(result):
    return (
        f"RMSE {result.rmse_v * 1000:.1f} mV · mean residual {result.bias_v * 1000:+.1f} mV · "
        f"peak absolute error {result.max_error_v * 1000:.1f} mV · overlap {result.common_s / 60:.2f} min"
    )


def _save_file(path):
    out = QSaveFile(str(path))
    if not out.open(QIODevice.WriteOnly):
        raise OSError(out.errorString())
    return out


def write_report(path, result):
    """Paint one A4 page at fixed logical coordinates for consistent printing."""
    out = _save_file(path)
    writer = QPdfWriter(out)
    writer.setTitle("Measured battery lab — AeroSystems Studio")
    writer.setCreator(f"AeroSystems Studio {__version__}")
    writer.setResolution(72)
    writer.setPageLayout(
        QPageLayout(
            QPageSize(QPageSize.A4),
            QPageLayout.Portrait,
            QMarginsF(12, 12, 12, 12),
            QPageLayout.Millimeter,
        )
    )
    painter = QPainter(writer)
    if not painter.isActive():
        del writer
        out.cancelWriting()
        raise OSError("Could not start PDF rendering.")
    try:
        painter.scale(painter.viewport().width() / 520, painter.viewport().height() / 744)
        painter.setPen(INK)
        body_font = ui_font(9)
        title_font = sized_font(body_font, 22)
        title_font.setWeight(QFont.Weight.DemiBold)
        heading_font = sized_font(body_font, 10)
        heading_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.drawText(QPointF(0, 28), "Measured battery lab")
        painter.setFont(body_font)
        painter.drawText(
            QPointF(0, 49), f"AeroSystems Studio {__version__}  /  Lab method v{lab.LAB_VERSION}"
        )

        def section(title, content, top, height):
            painter.setFont(heading_font)
            painter.drawText(QPointF(0, top + 12), title)
            painter.setFont(body_font)
            painter.drawText(QRectF(0, top + 17, 520, height - 17), Qt.TextWordWrap, content)

        names = "\n".join(
            f"{role}  {trace.name[:105]} ({trace.temperature})"
            for role, trace in (
                ("Baseline", result.baseline),
                ("Measured", result.measured),
            )
        )
        section("Run inputs", names, 62, 70)
        section("Lab specification", lab.method(result) + " " + lab.bounds(result), 138, 73)
        _draw_plot(painter, QRectF(0, 214, 520, 285), result)
        section("Observed result", _cutoff_text(result) + "\n" + _voltage_text(result), 510, 62)
        section("Exercise", _prompt(result), 576, 53)
        provenance = (
            "B. Bole, C. Kulkarni and M. Daigle, NASA PCoE Randomized Battery Usage, Part 2. "
            + lab.SOURCE
            if result.baseline.source
            else f"User-supplied CSVs. SHA-256 prefixes: baseline {result.baseline.sha256[:16]}, "
            f"measurement {result.measured.sha256[:16]}."
        )
        section(
            "Data source and reproduction",
            provenance + "\nUse Export run data to share both input traces.",
            636,
            103,
        )
    finally:
        painter.end()
    del writer
    if not out.commit():
        raise OSError(out.errorString())


class _PyBaMMSignals(QObject):
    done = Signal(int, object, str)


class _PyBaMMRun(QRunnable):
    """PyBaMM's discharge of one cell at the measured run's current and temperature, off the GUI thread."""

    def __init__(self, cell, trace, serial):
        super().__init__()
        self.cell, self.trace, self.serial = cell, trace, serial
        self.signals = _PyBaMMSignals()

    def run(self):
        try:
            current, temperature, _ = pybamm_cells.conditions(self.trace)
            run = pybamm_cells.discharge(self.cell, current, temperature)
            result = (run, pybamm_cells.compare_trace(run, self.trace))
        except Exception as exc:  # PyBaMM fails in many ways: log the traceback and say why
            logging.getLogger(__name__).exception("PyBaMM run failed")
            self.signals.done.emit(
                self.serial, None, f"PyBaMM could not run {self.cell.key}: {exc}"
            )
        else:
            self.signals.done.emit(self.serial, result, "")


class DischargePlot(QWidget):
    def __init__(self):
        super().__init__()
        self.result = None
        self.model = None  # a PyBaMM discharge beside the runs (roadmap 2.2)
        self.setMinimumSize(420, 345)
        self.setAccessibleName(
            "Discharge voltage and predicted-minus-measured voltage residual over elapsed minutes"
        )

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            if self.result:
                _draw_plot(
                    painter, QRectF(self.rect()), self.result, charts.chart_font(self), self.model
                )
            else:
                charts.begin(painter, self)
                charts.draw_message(
                    painter, QRectF(self.rect()), "Select or import a run to plot its discharge."
                )
        finally:
            painter.end()


class MeasuredBatteryPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.traces = lab.reference_traces()
        self.result = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(12)

        sources = QHBoxLayout()
        run_label = QLabel("&NASA run")
        self.runs = QComboBox()
        run_label.setBuddy(self.runs)
        self.runs.addItem("After 50 random-walk cycles · RW3 step 945", "945")
        self.runs.addItem("Initial repeat · RW3 step 5", "5")
        self.runs.addItem("Another cell · RW4 step 3", "RW4-3")
        self.runs.addItem("Another cell · RW5 step 3", "RW5-3")
        self.runs.addItem("Another cell, two months later · RW6 step 6", "RW6-6")
        self.runs.currentIndexChanged.connect(self._select_reference)
        sources.addWidget(run_label)
        sources.addWidget(self.runs, 1)
        open_button = QPushButton("Open run…")
        open_button.clicked.connect(self._open_run)
        sources.addWidget(open_button)
        import_button = QPushButton("Import CSV pair…")
        import_button.clicked.connect(self._import_pair)
        sources.addWidget(import_button)
        layout.addLayout(sources)

        controls = QHBoxLayout()
        for title, action in (
            ("CSV format", self._show_schema),
            ("NASA source", lambda: QDesktopServices.openUrl(QUrl(lab.SOURCE))),
            ("Export run data…", self._export_run),
            ("Export one-page PDF…", self._export_report),
        ):
            button = QPushButton(title)
            button.clicked.connect(action)
            controls.addWidget(button)
        controls.addStretch()
        layout.addLayout(controls)

        # Compare with PyBaMM… (roadmap 2.2) has a row of its own, so that it never widens the page.
        self.pybamm = self.pybamm_job = None
        self.pybamm_serial = 0
        self.pybamm_button = QPushButton("Compare with PyBaMM…")
        menu = QMenu(self.pybamm_button)
        for cell in pybamm_cells.PARAMETER_SETS:
            action = menu.addAction(f"{cell.label} · {cell.form}, {cell.capacity_ah:.2f} A·h")
            action.triggered.connect(lambda _=False, cell=cell: self._compare_pybamm(cell))
        self.pybamm_button.setMenu(menu)
        if pybamm_cells.available():
            self.pybamm_button.setToolTip(
                f"Runs PyBaMM's {pybamm_cells.MODEL} for a published cell, a different cell from the measured "
                "one, at the measured run's current and temperature, and lists the papers to cite."
            )
        else:
            self.pybamm_button.setEnabled(False)
            self.pybamm_button.setToolTip(
                f"Needs the optional {pybamm_cells.EXTRA} extra, which the Windows build leaves out. Install it "
                f"in Studio's environment, from the repository root: {pybamm_cells.INSTALL}"
            )
        pybamm_row = QHBoxLayout()
        pybamm_row.addWidget(self.pybamm_button)
        pybamm_row.addStretch()
        layout.addLayout(pybamm_row)

        summary, summary_layout = card()
        self.run_details = label("", "detail")
        self.run_details.setTextFormat(Qt.PlainText)
        self.run_details.setWordWrap(True)
        self.result_details = label("", "detail")
        self.result_details.setWordWrap(True)
        summary_layout.addWidget(self.run_details)
        summary_layout.addWidget(self.result_details)
        layout.addWidget(summary)

        self.feedback = label("", "detail")
        self.feedback.setTextFormat(Qt.PlainText)
        self.feedback.setWordWrap(True)
        self.feedback.hide()
        layout.addWidget(self.feedback)

        self.plot = DischargePlot()
        layout.addWidget(self.plot, 1)
        self.bounds = label("", "detail")
        self.bounds.setWordWrap(True)
        layout.addWidget(self.bounds)
        self.exercise = label("", "detail")
        self.exercise.setWordWrap(True)
        layout.addWidget(self.exercise)
        self._select_reference()

    def _select_reference(self):
        run = self.runs.currentData()
        if run:
            self._display(lab.compare(self.traces[lab.BASELINE_RUN], self.traces[run]))

    def _display(self, result):
        self.result = result
        self.plot.result = result
        # A PyBaMM curve ran at the previous run's current and temperature.
        self.pybamm = self.plot.model = None
        self.pybamm_serial += 1
        self._show_texts()
        self.exercise.setText(_prompt(result))
        self.feedback.hide()

    def _show_texts(self):
        result = self.result
        self.plot.update()
        source = "Bundled NASA runs" if result.baseline.source else "User-supplied runs"
        lines = [source]
        for role, trace in (("Baseline", result.baseline), ("Measured", result.measured)):
            lines.append(f"{role}  {trace.name} · {trace.temperature}")
            if trace.provenance:  # a recording with units in its headers (roadmap 3.2)
                lines.append("    " + "; ".join(trace.provenance))
        results = [_cutoff_text(result), _voltage_text(result)]
        bounds = lab.bounds(result)
        if self.pybamm:
            run, comparison = self.pybamm
            lines.append(pybamm_cells.run_text(run))
            results.append(pybamm_cells.result_text(run, comparison))
            bounds += "\n\n" + pybamm_cells.limits_text(run)
        self.run_details.setText("\n".join(lines))
        self.result_details.setText("\n".join(results))
        self.bounds.setText(bounds)

    def _compare_pybamm(self, cell):
        job = _PyBaMMRun(cell, self.result.measured, self.pybamm_serial)
        self.pybamm_job = job
        job.signals.done.connect(self._pybamm_done)
        self.pybamm_button.setEnabled(False)
        self._show_feedback(f"Running PyBaMM's {pybamm_cells.MODEL} for {cell.label}…")
        QThreadPool.globalInstance().start(job)

    def _pybamm_done(self, serial, result, error):
        self.pybamm_job = None
        self.pybamm_button.setEnabled(True)
        if serial != self.pybamm_serial:
            return
        if result is None:
            self._show_feedback(error)
            return
        self.feedback.hide()
        self.pybamm = result
        self.plot.model = result[0]
        self._show_texts()

    def _show_feedback(self, message):
        self.feedback.setText(str(message))
        self.feedback.show()

    def _show_schema(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Discharge CSV format")
        layout = QVBoxLayout(dialog)
        details = QPlainTextEdit(
            "Supply two separate recordings of the same Li-ion cell under the lab conditions. "
            "Choose the earlier complete run as baseline and the other as measurement. "
            "Use room temperature, a fully charged start, 1.00 A discharge and a 3.20 V cutoff. "
            "Choose a cell whose approved test conditions match these values.\n\n"
            "Required header\ntime_s,voltage_v,current_a\n\n"
            "Optional fourth column\ntime_s,voltage_v,current_a,temperature_c\n\n"
            "Or name each column with its unit, in any order, such as\n"
            "Time (s),Voltage (mV),Current (mA),Temperature (°C)\n"
            "Studio converts mV, mA, ms, min, h, K and °F; the Measured data guide lists every unit.\n\n"
            "Save each file as CSV UTF-8 or as Excel's Unicode Text. Commas, semicolons or tabs may separate "
            "the columns, and a file separated by semicolons or tabs may use decimal commas. Use one decimal "
            "mark throughout, without thousands separators.\n\n"
            "Set the first loaded sample to 0 s. Record terminal voltage in V and positive discharge "
            "current in A. Record cell temperature in °C or omit its column. Include every numeric "
            "field on each row. Use at least 3 samples, strictly increasing times and 0.95–1.05 A. "
            "End at the first cutoff crossing or earlier for a partial measurement. "
            "The files may contain up to 20,000 samples and 2 MB each."
        )
        details.setReadOnly(True)
        layout.addWidget(details)
        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.rejected.connect(dialog.reject)
        layout.addWidget(close)
        dialog.resize(510, 400)
        dialog.exec()

    def _import_pair(self):
        baseline, _ = QFileDialog.getOpenFileName(
            self, "Earlier discharge CSV", "", RECORDING_FILES
        )
        if not baseline:
            return
        try:
            baseline_trace = lab.load_csv(Path(baseline))
            measured, _ = QFileDialog.getOpenFileName(
                self, "Held-out discharge CSV", "", RECORDING_FILES
            )
            if not measured:
                return
            result = lab.compare(baseline_trace, lab.load_csv(Path(measured)))
        except (OSError, ValueError) as exc:
            self._show_feedback(exc)
            return
        self.runs.setCurrentIndex(-1)
        self._display(result)

    def _open_run(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open measured battery run", "", "JSON files (*.json)"
        )
        if not path:
            return
        try:
            result = lab.load_run(Path(path))
        except (OSError, ValueError) as exc:
            self._show_feedback(exc)
            return
        key = next((key for key, trace in self.traces.items() if trace == result.measured), None)
        with QSignalBlocker(self.runs):
            self.runs.setCurrentIndex(self.runs.findData(key) if key else -1)
        self._display(result)
        self._show_feedback(f"Opened {Path(path).name}")

    def _export_run(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export run data", "measured-battery.json", "JSON files (*.json)"
        )
        if path:
            try:
                out = _save_file(path)
                payload = lab.recipe(self.result).encode("utf-8")
                if out.write(payload) != len(payload) or not out.commit():
                    raise OSError(out.errorString())
                self._show_feedback(f"Saved {Path(path).name}")
            except OSError as exc:
                self._show_feedback(exc)

    def _export_report(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export report", "measured-battery.pdf", "PDF files (*.pdf)"
        )
        if path:
            try:
                write_report(path, self.result)
                self._show_feedback(f"Saved {Path(path).name}")
            except OSError as exc:
                self._show_feedback(exc)
