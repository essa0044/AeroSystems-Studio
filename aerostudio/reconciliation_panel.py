"""Reconciliation workspace (roadmap 3.3): compare measurements with predictions across test conditions.

reconciliation.py, the Qt-free core, computes every statistic and writes every line of the report. This panel shows
them, draws the predicted-versus-measured chart, re-runs the conditions' ensembles in a worker as the Predictions
workspace does, and writes the bundle, the HTML page and the PDF, so the app, the exports and the headless check show
the same numbers. The report text, its title and every explanation and planned improvement, is kept only in
bundles, so Studio asks before discarding it.
"""

import json
import logging
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QIODevice,
    QMarginsF,
    QObject,
    QPointF,
    QRectF,
    QRunnable,
    QSaveFile,
    QSignalBlocker,
    QSizeF,
    Qt,
    QThreadPool,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QImage,
    QPageLayout,
    QPageSize,
    QPainter,
    QPdfWriter,
    QPen,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import __version__, charts, crashes, predictions, reconciliation
from .page import (
    Disclosure,
    Notice,
    Prose,
    Steps,
    TitleRow,
    in_a_row,
    rows,
    sources,
    usable,
    whole_rows,
)
from .theme import CHART, CHART_GREY, CHART_TEAL, button, caption, card, label, ui_font, warn
from .uncertainty import OUTCOMES
from .uncertainty_panel import RECORD_FILTER, _note, _table
from .workspaces import WORKSPACES_BY_KEY

RECORDING_WORKSPACE = WORKSPACES_BY_KEY["uncertainty"].label
MEASURING_WORKSPACE = WORKSPACES_BY_KEY["predictions"].label
BUNDLE_FILTER = "Reconciliation bundle (*.zip)"
HTML_FILTER = "HTML page (*.html)"
PDF_FILTER = "PDF document (*.pdf)"
CHART_SIZE = (
    640,
    400,
)  # an exported chart in logical pixels; report_html() shows it 640 pixels wide
CHART_SCALE = 2  # exported charts are drawn at twice that resolution
PDF_MARGIN_MM = 12
EMPTY_CHART = "Add prediction records with measurements to plot predicted against measured values."
NOTHING_PLOTTED = "No condition is scored yet, so there is nothing to plot."
LISTED_DIFFERENCES = (
    20  # a warning lists at most this many differences, then says how many more there are
)
EXPORT_TIPS = {
    "bundle": "Save the records and the report, with its text, as a ZIP that a teammate can check with "
    "python -m aerostudio.reconciliation.",
    "html": "Save the report as one HTML page with its charts inlined and nothing external.",
    "pdf": "Save the report as an A4 PDF.",
}


def _lower(text):
    return text[:1].lower() + text[1:]


def _join(words):
    words = list(words)
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def _spaced(text) -> str:
    """Text with each Unicode space separator as a plain space, such as the non-breaking or narrow no-break space
    that word processors put in "20 °C". The report title field keeps them all and the Explanation box all but the
    non-breaking space, and the core refuses them as control characters."""
    return "".join(
        " " if unicodedata.category(character) == "Zs" else character for character in text
    )


def _problem(title, text) -> str | None:
    """Why the core would not export this title or text, or None."""
    try:
        reconciliation.check_text(title, text)
    except ValueError as err:
        return str(err)
    return None


# The chart and its exported images


def _legend_text(painter, row, metrics, x, text):
    painter.setPen(QColor(CHART.ink))
    width = metrics.horizontalAdvance(text) + 4
    painter.drawText(
        QRectF(x, row.top(), width, row.height()),
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        text,
    )
    return x + width + 14


def _legend(painter, row, metrics):
    x, y = row.left(), row.center().y()
    teal = QColor(CHART_TEAL)
    painter.setPen(QPen(teal, 1.4))
    painter.drawLine(QPointF(x + 5, y - 6), QPointF(x + 5, y + 6))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(teal)
    painter.drawEllipse(QPointF(x + 5, y), 3.5, 3.5)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    x = _legend_text(painter, row, metrics, x + 16, "Predicted median with 5th–95th percentile bar")
    painter.setPen(QPen(QColor(CHART_GREY), 1.4, Qt.PenStyle.DashLine))
    painter.drawLine(QPointF(x, y), QPointF(x + 24, y))
    _legend_text(painter, row, metrics, x + 30, "1:1, prediction equals measurement")


def chart_text(report, key):
    """The chart's accessible description: the core's, with n, bias and RMSE, then any condition it leaves out."""
    if report is None or not report.conditions:
        return EMPTY_CHART
    if key not in OUTCOMES:
        return NOTHING_PLOTTED
    parts = (
        reconciliation.chart_description(report, key),
        reconciliation.chart_caption(report, key),
    )
    return " ".join(part for part in parts if part)


def draw_chart(painter, area, font, report, key):
    """One outcome's predicted-versus-measured chart in `area`, on the widget and on each exported image.

    Measured values run across and predicted medians up, on one padded range in the outcome's unit, so the dashed
    1:1 line is the diagonal: a point above it was over-predicted. Bars run from the 5th to the 95th percentile, each
    point is labelled with its condition, and a caption names any condition left out.
    """
    painter.save()
    try:
        painter.translate(area.topLeft())
        bounds = QRectF(0, 0, area.width(), area.height())
        metrics = charts.begin_area(painter, bounds, font)
        points = (
            reconciliation.chart_points(report, key)
            if report is not None and key in OUTCOMES
            else []
        )
        if not points:
            charts.draw_message(painter, bounds, chart_text(report, key))
            return
        title, unit = OUTCOMES[key]
        values = [value for point in points for value in point[1:]]
        lo, hi = charts.padded(min(values), max(values))
        note = reconciliation.chart_caption(report, key)
        frame = charts.layout(
            bounds,
            metrics,
            charts.Axis(lo, hi, f"Measured {_lower(title)} ({unit})"),
            charts.Axis(lo, hi, f"Predicted median {_lower(title)} ({unit})"),
            rows=2 if note else 1,
        )
        charts.draw_axes(painter, frame, metrics)
        teal = QColor(CHART_TEAL)
        painter.save()
        painter.setClipRect(frame.rect)
        painter.setPen(QPen(QColor(CHART_GREY), 1.4, Qt.PenStyle.DashLine))
        painter.drawLine(frame.point(frame.x.lo, frame.x.lo), frame.point(frame.x.hi, frame.x.hi))
        painter.setPen(QPen(teal, 1.4))
        for _, measured, p05, _, p95 in points:
            x = frame.px(measured)
            painter.drawLine(QPointF(x, frame.py(p05)), QPointF(x, frame.py(p95)))
            for value in (p05, p95):
                painter.drawLine(QPointF(x - 3, frame.py(value)), QPointF(x + 3, frame.py(value)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(teal)
        for _, measured, _, p50, _ in points:
            painter.drawEllipse(frame.point(measured, p50), 3.5, 3.5)
        painter.restore()
        painter.setPen(QColor(CHART.ink))
        line = metrics.height()
        for condition, measured, _, p50, _ in points:
            point = frame.point(measured, p50)
            width = metrics.horizontalAdvance(condition) + 4
            x = (
                point.x() + 5
                if point.x() + 5 + width <= frame.rect.right()
                else point.x() - 5 - width
            )
            painter.drawText(
                QRectF(x, point.y() - line - 1, width, line),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                condition,
            )
        _legend(painter, charts.text_row(bounds, metrics, 1), metrics)
        if note:
            row = charts.text_row(bounds, metrics, 2)
            painter.setPen(QColor(CHART.ink))
            painter.drawText(
                row,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                metrics.elidedText(note, Qt.TextElideMode.ElideRight, row.width()),
            )
    finally:
        painter.restore()


class PredictedMeasuredChart(QWidget):
    """The plotted outcome's predicted-versus-measured chart."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(340)
        self.setAccessibleName("Predicted versus measured")
        self.report = self.outcome = None
        self.plot(None, None)

    def plot(self, report, key):
        self.report, self.outcome = report, key
        self.setAccessibleDescription(chart_text(report, key))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            draw_chart(
                painter, QRectF(self.rect()), charts.chart_font(self), self.report, self.outcome
            )
        finally:
            painter.end()


def chart_png(report, key) -> bytes:
    """An outcome's chart as PNG bytes, drawn offscreen at twice CHART_SIZE, for the HTML page and the PDF."""
    width, height = CHART_SIZE
    image = QImage(
        width * CHART_SCALE, height * CHART_SCALE, QImage.Format.Format_RGB32
    )  # opaque: no PDF mask
    image.setDevicePixelRatio(CHART_SCALE)
    image.fill(QColor(CHART.background))
    painter = QPainter(image)
    try:
        draw_chart(painter, QRectF(0, 0, width, height), ui_font(9), report, key)
    finally:
        painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    saved = image.save(buffer, "PNG")
    buffer.close()
    if not saved:
        raise OSError("Studio could not draw the chart as a PNG image.")
    return bytes(data)


def chart_pngs(report) -> dict:
    """PNG bytes of the chart of each scored outcome, keyed by outcome, as report_html() takes them."""
    return {
        entry["outcome"]: chart_png(report, entry["outcome"])
        for entry in report.results["outcomes"]
        if entry["n"]
    }


# PDF


def page_layout():
    margins = QMarginsF(PDF_MARGIN_MM, PDF_MARGIN_MM, PDF_MARGIN_MM, PDF_MARGIN_MM)
    return QPageLayout(
        QPageSize(QPageSize.PageSizeId.A4),
        QPageLayout.Orientation.Portrait,
        margins,
        QPageLayout.Unit.Millimeter,
    )


def report_document(page) -> QTextDocument:
    """The report page laid out on A4 pages inside 12 mm margins, as write_pdf() prints it.

    Its page size is the printable area at the resolution Qt's text layout measures in, so print_() scales each page
    onto the paper at its true size and adds no margin of its own. The page's style names the generic families
    sans-serif and monospace, which Qt matches to whatever font it finds first, such as Tahoma or a symbol font
    (SHELL-13), so every fragment takes the interface family and keeps its size and weight.
    """
    document = QTextDocument()
    document.setDefaultFont(ui_font(9))
    document.setHtml(page)
    family = QTextCharFormat()
    family.setFontFamilies([document.defaultFont().family()])
    cursor = QTextCursor(document)
    cursor.select(QTextCursor.SelectionType.Document)
    cursor.mergeCharFormat(family)
    screen = QGuiApplication.primaryScreen()  # the text layout's resolution, as print_() assumes
    dpi_x, dpi_y = (
        (screen.logicalDotsPerInchX(), screen.logicalDotsPerInchY()) if screen else (96.0, 96.0)
    )
    printable = page_layout().paintRect(QPageLayout.Unit.Inch)
    document.setPageSize(QSizeF(printable.width() * dpi_x, printable.height() * dpi_y))
    return document


def write_pdf(path, report, page):
    """Print the report page to an A4 PDF through QSaveFile, so a failed export leaves an earlier file as it was."""
    document = report_document(page)
    output = QSaveFile(str(path))
    if not output.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(output.errorString())
    writer = QPdfWriter(output)
    writer.setTitle(report.title)
    writer.setCreator(f"AeroSystems Studio {__version__}")
    writer.setPageLayout(page_layout())
    document.print_(writer)
    del writer  # finishes the PDF before it is committed
    if not output.commit():
        raise OSError(output.errorString())


def _save(path, payload: bytes):
    output = QSaveFile(str(path))
    if (
        not output.open(QIODevice.OpenModeFlag.WriteOnly)
        or output.write(payload) != len(payload)
        or not output.commit()
    ):
        raise OSError(output.errorString())


def _failure(path, err) -> str:
    if isinstance(err, OSError):
        reason = err.strerror or str(err)
        return (
            f"{Path(path).name} could not be saved. {reason}{'' if reason.endswith('.') else '.'}"
        )
    return str(err)


# The re-run and check worker


class _Signals(QObject):
    done = Signal(int, object, str)


class _Job(QRunnable):
    """Re-run ensembles, or check an opened bundle, off the interface thread. `work` returns the result."""

    def __init__(self, serial, work):
        super().__init__()
        self.serial = serial
        self.work = work
        self.signals = _Signals()

    def run(self):
        try:
            result = self.work()
        except (ValueError, ArithmeticError) as err:
            self.signals.done.emit(self.serial, None, str(err) or type(err).__name__)
        except Exception:
            logging.getLogger(__name__).exception("Reconciliation worker failed")
            self.signals.done.emit(self.serial, None, crashes.unexpected_error_message())
        else:
            self.signals.done.emit(self.serial, result, "")


def _reruns(pending, stop):
    """Work for a job: re-run each pending record's ensemble in turn, until stop is set."""

    def work():
        reruns = {}
        for sha256, record in pending:
            if stop.is_set():
                break
            reruns[sha256] = reconciliation.rerun_condition(record)
        return reruns

    return work


@dataclass(frozen=True)
class _Checked:
    """A finished bundle check: the SHA-256 and versions of the report the bundle holds, and the check."""

    sha256: str
    versions: dict
    check: reconciliation.Check


def _checked(bundle, conditions, stop):
    """Work for a job: re-run each bundled record's ensemble in turn until stop is set, as check_bundle() would, then
    check the bundle with those re-runs. A stopped check gives None, as nothing shows it."""
    stored = bundle.index["report"]
    sha256 = predictions.sha256_hex(
        predictions.canonical_json(stored)
    )  # as the headless check prints it
    rerun = _reruns([(item.record.prediction_sha256, item.record) for item in conditions], stop)

    def work():
        reruns = rerun()
        if stop.is_set():
            return None
        return _Checked(
            sha256, stored["versions"], reconciliation.check_bundle(bundle, reruns=reruns)
        )

    return work


COMPARE_HASHES = "compare it with the one handed in, because a bundle has no signature"
EXPORT_AGAIN = (
    "The report shown was recomputed here. Export the bundle again, so that the HTML page and PDF you hand in match "
    "a bundle."
)


def _recomputed(versions, report) -> str:
    """Why the report shown has another SHA-256 than the opened bundle's."""
    if (
        versions != report.versions
    ):  # the bundle's Studio version is quoted, as the core quotes text from a file
        here = report.versions
        return (
            f"The bundle was exported by AeroSystems Studio {json.dumps(versions['studio'])} (solver "
            f"{versions['solver']}, ensemble {versions['ensemble']}). This Studio, {here['studio']} (solver "
            f"{here['solver']}, ensemble {here['ensemble']}), names its own versions in the report, so the report "
            f"shown has SHA-256 {report.sha256}."
        )
    return f"The report shown is the recomputation, with SHA-256 {report.sha256}."


def _unaddable(conditions) -> list[str]:
    """IDs of the conditions whose records Studio would not add to a report: a record restored from a bundle that no
    longer verifies, or that repeats an earlier condition's prediction or aircraft and scenario."""
    blocked = []
    for index, condition in enumerate(conditions):
        try:
            reconciliation.admit(conditions[:index], condition.name, condition.raw)
        except ValueError:
            blocked.append(condition.id)
    return blocked


def _reproduction_summary(report) -> str:
    statuses = [entry["reproduction"] for entry in report.results["conditions"]]
    parts = [
        f"{statuses.count(status)} {words}"
        for status, words in (
            ("reproduced", "reproduced"),
            ("not reproduced", "not reproduced"),
            ("not run", "not re-run here"),
        )
        if status in statuses
    ]
    return f"Reproduction checked: {', '.join(parts)}. The Reproduction column gives each condition's result."


def _listed(lines) -> str:
    shown = [f"• {line}" for line in lines[:LISTED_DIFFERENCES]]
    if len(lines) > LISTED_DIFFERENCES:
        shown.append(
            f"… and {len(lines) - LISTED_DIFFERENCES} more. "
            "python -m aerostudio.reconciliation lists them all."
        )
    return "\n".join(shown)


def _fill(view, rows):
    """Show new text in a table's cells in place, keeping its selection. Typing changes text, never the rows."""
    model = view.model()
    model.rows = rows
    if rows:
        model.dataChanged.emit(
            model.index(0, 0), model.index(len(rows) - 1, model.columnCount() - 1)
        )


class ReconciliationPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.conditions = ()
        self.reruns = {}  # prediction SHA-256 → Rerun, for every record re-run here
        self.report_text = {}  # outcome → {"explanation": …, "improvement": …} as typed
        self.report = reconciliation.build_report("", ())
        self.job = None
        self._serial = 0
        self._stop = None  # set to stop the running re-run between conditions
        self._checking = None  # the name of the opened bundle whose check is running
        self._editing = None  # (outcome, field) of the selected Differences and improvements row
        self._blocked = ()  # IDs of restored conditions whose records Studio would not add
        self._bundle = None  # the bundle last exported or opened
        self._saved = (self.report.title, self.report.text)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.steps = Steps()  # its tabs appear with the first condition
        outer.addWidget(self.steps)
        self.progress = Notice()  # what has just happened, in every step
        self.hash_note = Prose()
        self.hash_note.setTextInteractionFlags(self.progress.textInteractionFlags())  # to copy it
        self.hash_row = Disclosure("Report SHA-256", self.hash_note)
        self.hash_row.hide()  # until a report has been opened or exported
        for place, widget in enumerate((self.progress, self.hash_row), 1):
            self.steps.layout().insertWidget(place, widget)
        for name, tip, make in (
            ("Conditions", "The tests that the report compares", self._conditions_card),
            ("Agreement", "How far the predictions were from what was measured", self._agreement),
            ("Explain and export", "Write your part and hand the report in", self._explanations),
        ):
            step = self.steps.add_step(name, tip)
            step.addWidget(make())
            step.addStretch(1)

        self.conditions_table.selectionModel().currentChanged.connect(self._refresh_remove)
        self.plotted.currentIndexChanged.connect(self._show_chart)
        self.difference_table.selectionModel().currentChanged.connect(self._select_text)
        self.text_box.textChanged.connect(self._text_changed)
        self.title_field.textChanged.connect(self._apply_text)
        self._refresh()

    def _conditions_card(self):
        frame, col = card()
        self.remove_button = button("Remove condition", self.remove_condition)
        self.open_button = button("Open bundle…", self.open_bundle_dialog)
        self.open_button.setToolTip(
            "Open a reconciliation bundle. Studio restores its records and text, recomputes "
            "every number and warns about any difference."
        )
        self.add_button = button("Add prediction records…", self.add_dialog, "primary")
        self.add_button.setToolTip(
            "Add verified prediction records with measurements. Each record is one test condition."
        )
        col.addWidget(TitleRow("Conditions", self.open_button, self.add_button))
        col.addWidget(
            Prose(
                "Each prediction record with a measurement is one test condition. The report shows how far off the "
                "predictions were."
            )
        )
        self.prompt = Prose(
            f"No records yet? Record a prediction in {RECORDING_WORKSPACE}, do the test, then add what you "
            f"measured in {MEASURING_WORKSPACE}."
        )
        col.addWidget(self.prompt)
        self.conditions_table = _table(
            "Conditions", reconciliation.CONDITION_HEADERS, (2, 4), wrap=True
        )
        col.addWidget(whole_rows(self.conditions_table, 12))
        col.addLayout(in_a_row(self.remove_button))
        return frame

    def _agreement(self):
        """The statistics and the chart. Each condition's part in them is in closed rows."""
        frame, col = card()
        col.addWidget(label("Agreement by outcome", "section"))
        self.flag_note = Notice()  # one plain line above the statistics, as in every export
        col.addWidget(self.flag_note)
        self.agreement_table = _table(
            "Agreement by outcome", reconciliation.AGREEMENT_HEADERS, (7,), wrap=True
        )
        col.addWidget(whole_rows(self.agreement_table))
        self.plotted = QComboBox()
        self.plotted.setAccessibleName("Plotted outcome")
        col.addWidget(
            TitleRow(
                "Predicted versus measured", caption("Plotted outcome", self.plotted), self.plotted
            )
        )
        self.chart = PredictedMeasuredChart()
        col.addWidget(self.chart)
        self.withheld_table = _table("Withheld conditions", reconciliation.WITHHELD_HEADERS, (3,))
        self.withheld_note = _note()
        self.withheld_row = Disclosure(
            "Withheld conditions", whole_rows(self.withheld_table, 12), self.withheld_note
        )
        self.measurement_table = _table(
            "Counted and superseded measurements",
            reconciliation.MEASUREMENT_HEADERS,
            (9,),
            wrap=True,
            least=230,  # two or three lines for a sentence
        )
        # compare()'s notes, such as the runs a time-to-empty band covers
        self.measured_note = _note()
        self.files_note = _note()
        self.measured_row = Disclosure(
            "Counted and superseded measurements",
            whole_rows(self.measurement_table, 12),
            self.measured_note,
            self.files_note,
        )
        col.addLayout(
            rows(
                self.withheld_row,
                self.measured_row,
                sources(reconciliation.STATISTICS_NOTE, reconciliation.MEASURED_NOTE),
            )
        )
        return frame

    def _explanations(self):
        """The student's part: the report's title, an explanation for each difference, and the exports."""
        frame, col = card()
        self.export_bundle_button = button("Export bundle…", self.export_bundle, "primary")
        self.export_html_button = button("Export HTML…", self.export_html)
        self.export_pdf_button = button("Export PDF…", self.export_pdf)
        col.addWidget(
            TitleRow(
                "Differences and improvements",
                self.export_bundle_button,
                self.export_html_button,
                self.export_pdf_button,
            )
        )
        self.title_field = QLineEdit()
        self.title_field.setAccessibleName("Report title")
        self.title_field.setMaxLength(reconciliation.TITLE_CHARACTERS)
        self.title_field.setPlaceholderText(reconciliation.DEFAULT_TITLE)
        row = QHBoxLayout()
        row.addWidget(caption("Report title", self.title_field))
        row.addWidget(self.title_field, 1)
        col.addLayout(row)
        # beside the title, as the export buttons' tooltips also give it
        self.title_problem = Notice(warning=True)
        col.addWidget(self.title_problem)
        # What there is to write. The exported table also holds each row's summary and rubric item.
        self.difference_table = _table(
            "Differences and improvements", ("Outcome", "Row", "Student's text"), (2,)
        )
        col.addWidget(whole_rows(self.difference_table, 12))
        self.summary = Prose()  # of the row being written, which can run to several lines
        self.summary.setTextInteractionFlags(self.progress.textInteractionFlags())
        self.text_box = QPlainTextEdit()
        self.text_box.setAccessibleName("Explanation")
        self.text_box.setTabChangesFocus(True)
        self.text_box.setFixedHeight(110)
        self.text_caption = caption("Explanation", self.text_box)
        writing = QVBoxLayout()
        writing.setSpacing(3)
        for part in (label("Studio's summary", "muted"), self.summary):
            writing.addWidget(part)
        writing.addSpacing(6)
        for part in (self.text_caption, self.text_box):
            writing.addWidget(part)
        col.addLayout(writing)
        self.text_problem = _note()
        col.addWidget(self.text_problem)
        self.kept_note = _note()
        col.addWidget(self.kept_note)
        items = reconciliation.RUBRIC
        col.addWidget(
            sources(
                f"An explanation answers the rubric item {items['explanation']}. A planned improvement "
                f"answers {items['improvement']}.",
                reconciliation.RUBRIC_NOTE,
            )
        )
        return frame

    # State

    @property
    def unsaved(self) -> bool:
        """Whether to ask before discarding the report: its text differs from what the last bundle exported or opened
        holds, or the opened bundle recomputes here to a report that no bundle holds, such as one that names this
        Studio's versions."""
        return self._saved is None or (self.report.title, self.report.text) != self._saved

    def _say(self, text, sha256="", hint="", *about):
        """Say what has just happened. A report that was opened or exported has its hash in a row below."""
        self.progress.setText(text)
        self.hash_note.setText("\n".join((sha256, *about)))
        self.hash_row.set_hint(hint)
        self.hash_row.setVisible(bool(sha256))

    def _typed(self):
        """The title and text as typed, with each space separator a plain space (_spaced), and in the one-line title
        each tab too, as the core reads a tab in text."""
        text = {
            key: {field: _spaced(value) for field, value in entry.items()}
            for key, entry in self.report_text.items()
        }
        return _spaced(self.title_field.text().replace("\t", " ")), text

    def _rebuild(self):
        title, text = self._typed()
        self.report = reconciliation.build_report(title, self.conditions, text, self.reruns)
        self._refresh()

    def _refresh(self):
        report = self.report
        started = bool(report.conditions)
        if not started:
            self.steps.show_step("Conditions")
        for widget in (self.steps.bar, self.conditions_table, self.remove_button):
            widget.setVisible(started)
        self.prompt.setHidden(started)
        self.conditions_table.model().replace(reconciliation.condition_rows(report))
        self.flag_note.setText(report.results["flag"] or "")
        self.agreement_table.model().replace(
            [reconciliation.agreement_cells(entry) for entry in report.results["outcomes"]]
        )
        compared = reconciliation.comparisons(report)
        self.measurement_table.model().replace(reconciliation.measurement_cells(report, compared))
        notes = reconciliation.measurement_notes(
            report, compared
        )  # under the table, as report_html() prints them
        self.measured_note.setText("\n".join(notes))
        self.measured_note.setVisible(bool(notes))
        count = f"{len(notes)} note{'' if len(notes) == 1 else 's'}"
        self.measured_row.set_hint(f"with {count} on the predicted bands" if notes else "")
        self._show_files()
        self._fill_plotted()
        self._show_differences()
        self._refresh_actions()
        self._refresh_kept()

    def _refresh_kept(self):
        if self._saved is None:
            self.kept_note.setText(
                "No bundle holds the report shown: Studio recomputed the opened bundle, and its "
                "report differs. Export a bundle, so that the HTML page and PDF match a bundle you "
                "can hand in."
            )
        elif self.unsaved:
            self.kept_note.setText(
                "The report text has changed since the last bundle export or open. Export a bundle "
                "to keep it."
            )
        else:
            self.kept_note.setText(
                "The title and your texts are kept only in bundles. Studio asks before it discards "
                "them."
            )

    def _export_problem(self) -> str | None:
        """Why the report cannot be exported now, or None."""
        report = self.report
        if not report.conditions:
            return "Add prediction records with measurements first: the report has no condition to export."
        if report.pending:
            if self.job is None:
                return (
                    "Studio could not re-run the conditions' ensembles, so the report cannot be exported. Add "
                    "or remove a condition to try again."
                )
            return "Studio is still re-running the conditions' ensembles. Export when it finishes."
        if not any(entry["n"] for entry in report.results["outcomes"]):
            return (
                "No condition is scored yet: no counted measurement lies inside, below or above its predicted "
                "band, so there is nothing to compare."
            )
        if self._blocked:
            one = len(self._blocked) == 1
            return (
                f"Studio would not add {'the record of' if one else 'the records of'} {_join(self._blocked)} to a "
                f"report, as the check of the bundle found. Remove {'it' if one else 'them'} to export."
            )
        return self._text_problem()

    def _text_problem(self) -> str | None:
        return _problem(self.report.title, self.report.text)

    def _refresh_actions(self):
        problem = self._export_problem()
        for kind, widget in (
            ("bundle", self.export_bundle_button),
            ("html", self.export_html_button),
            ("pdf", self.export_pdf_button),
        ):
            widget.setEnabled(problem is None)
            widget.setToolTip(problem or EXPORT_TIPS[kind])
        self._refresh_remove()

    def _refresh_remove(self, *_):
        row = self.conditions_table.currentIndex().row()
        chosen = 0 <= row < len(self.conditions)
        usable(self.remove_button, chosen)
        self.remove_button.setToolTip(
            f"Remove {self.conditions[row].id} from the report."
            if chosen
            else "Select a condition to remove."
        )

    # Tables, chart and text

    def _show_files(self):
        if not self.report.conditions:
            self.files_note.setText("")
            return
        files = reconciliation.supporting_files(self.report)
        self.files_note.setText(
            "Bundles do not carry supporting files. Hand these in alongside the bundle; each SHA-256 lets a teammate "
            "check its file:\n" + "\n".join(files)
            if files
            else "No measurement names a supporting file. Bundles do not carry supporting files."
        )

    def _fill_plotted(self):
        current = self.plotted.currentData()
        keys = [entry["outcome"] for entry in self.report.results["outcomes"] if entry["n"]]
        with QSignalBlocker(self.plotted):
            self.plotted.clear()
            for key in keys:
                self.plotted.addItem(reconciliation.outcome_title(key), key)
            if current in keys:
                self.plotted.setCurrentIndex(keys.index(current))
        self.plotted.setEnabled(bool(keys))
        self._show_chart()

    def _show_chart(self, *_):
        key = self.plotted.currentData()
        self.chart.plot(self.report, key)
        entry = self.report.outcome_results(key) if key else None
        withheld = reconciliation.withheld_cells(entry) if entry else []
        self.withheld_table.model().replace(withheld)
        self.withheld_row.setVisible(entry is not None)
        self.withheld_table.setVisible(bool(withheld))
        self.withheld_note.setText(
            f"{reconciliation.agreement_cells(entry)[6]}." if entry and not withheld else ""
        )
        self.withheld_note.setVisible(bool(entry and not withheld))

    def _row_of(self, target):
        """The Differences and improvements row of an (outcome, field) pair, or None if the report has none."""
        if target is None:
            return None
        key, field = target
        for number, entry in enumerate(self.report.results["outcomes"]):
            if entry["outcome"] == key:
                return 2 * number + reconciliation.TEXT_FIELDS.index(field)
        return None

    def _to_write(self):
        """The rows of the report's table of differences and improvements, without what stands elsewhere here."""
        rows = reconciliation.difference_rows(self.report)
        self._summaries = [summary for _, _, summary, _, _ in rows]
        return [(outcome, kind, text) for outcome, kind, _, text, _ in rows]

    def _show_differences(self):
        target = self._row_of(self._editing)
        self.difference_table.model().replace(self._to_write())
        # The row being written keeps its place. At first the first one is ready to write about.
        self.difference_table.selectRow(target or 0)
        self._select_text()

    def _select_text(self, *_):
        row = self.difference_table.currentIndex().row()
        outcomes = self.report.results["outcomes"]
        target = None
        if 0 <= row < 2 * len(outcomes):
            target = outcomes[row // 2]["outcome"], reconciliation.TEXT_FIELDS[row % 2]
        self.summary.setText(self._summaries[row] if target else "")
        name = "Planned improvement" if target and target[1] == "improvement" else "Explanation"
        self.text_caption.setText(name)
        self.text_box.setAccessibleName(name)
        self.text_box.setEnabled(target is not None)
        if target is None:
            self.text_box.setPlaceholderText(
                "Select a Difference or Improvement row to write its explanation or "
                "planned improvement."
            )
        else:
            what = _lower(OUTCOMES[target[0]][0])
            self.text_box.setPlaceholderText(
                f"Explain the difference between the predicted and measured {what}."
                if target[1] == "explanation"
                else f"Plan what you would measure or change to improve the {what} prediction."
            )
        value = (self.report_text.get(target[0]) or {}).get(target[1], "") if target else ""
        if (
            target != self._editing or self.text_box.toPlainText() != value
        ):  # keep the cursor while typing
            with QSignalBlocker(self.text_box):
                self.text_box.setPlainText(value)
        self._editing = target
        self._show_text_problem()

    def _show_text_problem(self):
        self.title_problem.setText(_problem(self.report.title, None) or "")
        problem = _problem(
            "", self.report.text
        )  # an empty title stands for the default one, which the core takes
        if problem:
            self.text_problem.setText(problem)
        elif self._editing:
            key, field = self._editing
            typed = (self.report_text.get(key) or {}).get(field, "").strip()
            self.text_problem.setText(
                f"{len(typed):,} of {reconciliation.TEXT_CHARACTERS:,} characters."
            )
        else:
            self.text_problem.setText("")

    def _text_changed(self):
        if self._editing is None:
            return
        key, field = self._editing
        entry = self.report_text.setdefault(key, dict.fromkeys(reconciliation.TEXT_FIELDS, ""))
        entry[field] = self.text_box.toPlainText()
        self._apply_text()

    def _apply_text(self, *_):
        """Store typed text as the report stores it. Nothing is recomputed, so the statistics stay as they are."""
        self.report = reconciliation.with_text(self.report, *self._typed())
        _fill(self.difference_table, self._to_write())
        self._show_text_problem()
        self._refresh_actions()  # text the core would refuse disables the exports, and the tooltips say why
        self._refresh_kept()

    # Conditions and re-runs

    def add_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Add prediction records", "", RECORD_FILTER)
        if paths:
            self.add_records(paths)

    def add_records(self, paths) -> int:
        """Add record files as conditions and re-run the new ones; a refused file is named in a warning."""
        conditions, refusals = reconciliation.add_records(self.conditions, paths)
        added = len(conditions) - len(self.conditions)
        if added:
            self._change_conditions(conditions, f"Added {added} record{'s' if added != 1 else ''}.")
        if refusals:
            warn(self, "Record not added", "\n\n".join(refusals))
        return added

    def remove_condition(self):
        row = self.conditions_table.currentIndex().row()
        if not 0 <= row < len(self.conditions):
            return
        removed = self.conditions[row]
        kept = [
            (item.name, item.raw, item.record) for item in self.conditions if item is not removed
        ]
        self._change_conditions(
            reconciliation.numbered(kept),
            f"Removed {removed.id}, {removed.name}. The conditions are numbered again.",
        )

    def _stop_job(self) -> str:
        """Stop the running re-run or check before its next condition, discard whatever it then gives, and say what
        stopped."""
        self._serial += 1
        if self._stop is not None:
            self._stop.set()
        self._stop = self.job = None
        checking, self._checking = self._checking, None
        return (
            f"Studio stopped checking {checking}, because the conditions changed."
            if checking
            else ""
        )

    def stop_work(self):
        """As Studio closes: stop the running re-run or bundle check before its next condition, so that it does not
        keep Studio's process running after the window has gone."""
        self._stop_job()

    def _start(self, work, finish):
        self.job = _Job(self._serial, work)
        self.job.signals.done.connect(finish)
        QThreadPool.globalInstance().start(self.job)
        self._refresh_actions()

    def _change_conditions(self, conditions, message):
        """Show new conditions and re-run, in a worker, each ensemble not yet re-run here."""
        stopped = self._stop_job()
        self.conditions = tuple(conditions)
        if self._blocked:
            self._blocked = tuple(_unaddable(self.conditions))
        pending = [
            (item.record.prediction_sha256, item.record)
            for item in self.conditions
            if item.record.prediction_sha256 not in self.reruns
        ]
        self._rebuild()
        message = " ".join(part for part in (message, stopped) if part)
        if not pending:
            self._say(message)
            return
        samples = sum(record.prediction["method"]["samples"] for _, record in pending)
        self._say(f"{message} Re-running {samples} samples to check reproduction…")
        self._stop = threading.Event()
        self._start(_reruns(pending, self._stop), self._reruns_done)

    def _reruns_done(self, serial, reruns, error):
        if serial != self._serial:
            return  # the conditions changed while it ran, and a newer re-run covers them
        self.job = self._stop = None
        if error:
            self._say(f"Studio could not re-run the ensembles. {error}")
            self._refresh_actions()
            return
        self.reruns.update(reruns)
        self._rebuild()
        self._say(_reproduction_summary(self.report))

    # Bundles

    def confirm_report(self) -> bool:
        """Before Studio closes or another bundle opens: ask to save report text that has changed since the last
        bundle export or open, or an opened bundle's recomputed report, as Studio asks about an unsaved project.
        False means stay as it is."""
        if not self.unsaved:
            return True
        box = QMessageBox
        question = (
            "Save the recomputed report in a bundle?"
            if self._saved is None
            else "Save changes to the report text in a bundle?"
        )
        decision = box.question(
            self, "Unsaved report", question, box.Save | box.Discard | box.Cancel, box.Save
        )
        return decision == box.Discard or (decision == box.Save and self.export_bundle())

    def open_bundle_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open reconciliation bundle", "", BUNDLE_FILTER)
        if path:
            self.open_bundle(path)

    def open_bundle(self, path) -> bool:
        """Ask about unsaved report text, then restore a bundle's records and text, and recompute and check it in a
        worker. The bundle is read after the question, so a bundle just saved over it opens as saved."""
        if not self.confirm_report():
            return False
        name = Path(path).name
        try:
            bundle = reconciliation.read_bundle(path)
        except (OSError, ValueError) as err:
            reason = err.strerror if isinstance(err, OSError) and err.strerror else str(err)
            warn(self, "Open failed", f"{name} could not be opened. {reason}")
            return False
        conditions, problems = reconciliation.bundle_conditions(bundle)
        if any(item is None for item in conditions):
            warn(
                self,
                "Open failed",
                f"{name} could not be opened, because a record in it cannot join a report.\n\n"
                + "\n".join(problems),
            )
            return False
        stored = bundle.index["report"]
        self.report_text = {key: dict(entry) for key, entry in stored["text"].items()}
        self._editing = None
        with QSignalBlocker(self.title_field):
            self.title_field.setText(stored["title"])
        stopped = self._stop_job()
        self.conditions = tuple(conditions)
        self._blocked = tuple(_unaddable(self.conditions))
        self._rebuild()
        self._saved = (self.report.title, self.report.text)
        self._refresh_kept()
        self._bundle = Path(path)
        self._checking = name
        samples = sum(item.record.prediction["method"]["samples"] for item in self.conditions)
        self._say(
            " ".join(
                part
                for part in (
                    stopped,
                    f"Opened {name}. Re-running {samples} samples to check reproduction…",
                )
                if part
            )
        )
        self._stop = threading.Event()
        self._start(_checked(bundle, self.conditions, self._stop), self._check_done)
        return True

    def _check_done(self, serial, result, error):
        if serial != self._serial:
            return  # the conditions changed while it ran, or Studio closed
        name, self._checking = self._checking, None
        self.job = self._stop = None
        if (
            error or result.check.report is None
        ):  # a stopped check gives None, but only with an old serial
            self._say(
                f"Studio could not check {name}. {error or _listed(list(result.check.differences))}"
            )
            self._refresh_actions()
            return
        check = result.check
        # Keep the re-runs of records that verify, so that a later change re-runs only conditions added since
        self.reruns.update(
            {
                item.record.prediction_sha256: check.reruns[item.id]
                for item in check.report.conditions
                if item.record.verified
            }
        )
        self.conditions = check.report.conditions
        self.report = reconciliation.with_text(check.report, *self._typed())
        recomputed = (
            check.report.sha256 != result.sha256
        )  # such as a report that names this Studio's versions
        if recomputed:
            self._saved = None  # no bundle holds the report shown, so ask before discarding it
        self._refresh()
        lines = [f"Opened {name}."]
        if check.differences:
            lines.append(
                f"Recomputing it from its records found {len(check.differences)} "
                f"difference{'s' if len(check.differences) != 1 else ''}: see the warning."
            )
        elif check.unchecked:
            lines.append(
                "Nothing checked differs, but not everything could be checked here. "
                + " ".join(check.unchecked)
            )
        else:
            lines.append(
                "Every record verifies, and every number matches a recomputation from the records."
            )
        about = [reconciliation.NO_SIGNATURE, *check.notes]
        if recomputed:
            lines.append(EXPORT_AGAIN)
            about.append(_recomputed(result.versions, check.report))
        self._say(" ".join(lines), result.sha256, COMPARE_HASHES, *about)
        if check.differences:
            details = [
                f"{name} differs from a recomputation from its records:",
                "",
                _listed(list(check.differences)),
            ]
            if check.unchecked:
                details += ["", "Not checked here:", _listed(list(check.unchecked))]
            warn(self, "Bundle differs", "\n".join(details))

    # Exports

    def _exported(self, path, sha256):
        hint = "hand it in with the file, so that the reader can compare them"
        self._say(f"Exported {Path(path).name}.", sha256, hint)

    def _ready_to_export(self) -> bool:
        problem = self._export_problem()
        if problem:
            warn(self, "Export failed", problem)
            return False
        return True

    def _suggested(self, suffix) -> str:
        return (
            str(self._bundle.with_suffix(suffix))
            if self._bundle
            else f"reconciliation-report{suffix}"
        )

    def export_bundle(self) -> bool:
        """Write the bundle. Its report text then counts as saved."""
        if not self._ready_to_export():
            return False
        path, _ = QFileDialog.getSaveFileName(
            self, "Export reconciliation bundle", self._suggested(".zip"), BUNDLE_FILTER
        )
        if not path:
            return False
        report = self.report
        try:
            index = reconciliation.write_bundle(path, report)
        except (OSError, ValueError) as err:
            warn(self, "Export failed", _failure(path, err))
            return False
        self._saved = (report.title, report.text)
        self._bundle = Path(path)
        self._exported(path, index["report_sha256"])
        self._refresh_kept()
        return True

    def export_html(self) -> bool:
        if not self._ready_to_export():
            return False
        path, _ = QFileDialog.getSaveFileName(
            self, "Export report as HTML", self._suggested(".html"), HTML_FILTER
        )
        if not path:
            return False
        report = self.report
        try:
            _save(path, reconciliation.report_html(report, chart_pngs(report)).encode("utf-8"))
        except (OSError, ValueError) as err:
            warn(self, "Export failed", _failure(path, err))
            return False
        self._exported(path, report.sha256)
        return True

    def export_pdf(self) -> bool:
        if not self._ready_to_export():
            return False
        path, _ = QFileDialog.getSaveFileName(
            self, "Export report as PDF", self._suggested(".pdf"), PDF_FILTER
        )
        if not path:
            return False
        report = self.report
        try:
            write_pdf(path, report, reconciliation.report_html(report, chart_pngs(report)))
        except (OSError, ValueError) as err:
            warn(self, "Export failed", _failure(path, err))
            return False
        self._exported(path, report.sha256)
        return True
