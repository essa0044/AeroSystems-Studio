"""Desktop controls for the existing measured-data vendor readers."""

from html import escape
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from .atomic_file import atomic_write
from .measured_data import KINDS, UNITS
from .measured_import import MAX_BYTES, read_limited
from .page import read_only
from .quarc_import import Channel, inspect_quarc_mat4, read_quarc_mat4
from .vdas_import import inspect_vdas_series, read_vdas_xlsx

MENU_LABEL = "Import measured data…"
_FILE_FILTER = (
    "Supported vendor recordings (*.mat *.xlsx);;"
    "Quanser QUARC MAT v4 (*.mat);;TecQuipment VDAS XLSX (*.xlsx)"
)


def _text(text, layout):
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setText(text)
    label.setWordWrap(True)
    layout.addWidget(label)
    return label


def _picker(options, accessible_name):
    combo = QComboBox()
    combo.setAccessibleName(accessible_name)
    combo.addItem("Select…", None)
    for option in options:
        combo.addItem(option, option)
    return combo


class QuarcChannelDialog(QDialog):
    """Choose named, unit-labelled input rows; the first matrix row is always time."""

    def __init__(self, path, raw, parent=None):
        super().__init__(parent)
        self.dataset = None
        self.source_name = path.name
        self.raw = raw
        variable, rows, samples = inspect_quarc_mat4(raw, path.name)
        self.setWindowTitle("Map Quanser QUARC channels")
        self.resize(820, 415)
        layout = QVBoxLayout(self)
        _text(
            f"{path.name} · {variable} · {samples:,} samples\n"
            "Row 1 is time in seconds. Use the channel names, units and sources from your QUARC model. "
            "Leave a row blank to skip it. Estimated signals also need a note.",
            layout,
        )
        table = self.channel_table = QTableWidget(rows - 1, 4)
        table.setTabKeyNavigation(False)  # Tab goes on to the lists of units and sources
        table.setAccessibleName("QUARC channel mapping")
        table.setHorizontalHeaderLabels(
            ("Signal name", "Recorded unit", "Provenance", "Note (optional unless estimated)")
        )
        table.setVerticalHeaderLabels(tuple(str(n) for n in range(2, rows + 1)))
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for index in range(rows - 1):
            row = index + 2
            table.setItem(index, 0, QTableWidgetItem(""))
            table.setCellWidget(
                index, 1, _picker(tuple(UNITS), f"Recorded unit for QUARC row {row}")
            )
            table.setCellWidget(index, 2, _picker(KINDS, f"Provenance for QUARC row {row}"))
            table.setItem(index, 3, QTableWidgetItem(""))
        layout.addWidget(table)
        self.error = _text("", layout)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Import recording")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        channels = []
        for index in range(self.channel_table.rowCount()):
            row = index + 2
            name = self.channel_table.item(index, 0).text().strip()
            unit = self.channel_table.cellWidget(index, 1).currentData()
            kind = self.channel_table.cellWidget(index, 2).currentData()
            note = self.channel_table.item(index, 3).text().strip()
            if not any((name, unit, kind, note)):
                continue
            if not (name and unit and kind):
                self.error.setText(
                    f"Row {row}: enter a name and choose its unit and provenance, or clear the row."
                )
                return
            if kind == "estimated" and not note:
                self.error.setText(f"Row {row}: explain how the estimated value was derived.")
                return
            channels.append(Channel(row, name, unit, kind, note))
        try:
            self.dataset = read_quarc_mat4(self.raw, self.source_name, channels=channels)
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        super().accept()


class MeasuredDataReview(QDialog):
    """Review canonical signal metadata and optionally save a portable dataset."""

    def __init__(self, dataset, parent=None):
        super().__init__(parent)
        self.dataset = dataset
        self.setWindowTitle("Review imported measurements")
        self.resize(900, 455)
        layout = QVBoxLayout(self)
        metadata = dict(dataset.metadata)
        series = (
            f" · VDAS Data Series {metadata['data_series']}" if "data_series" in metadata else ""
        )
        _text(
            f"{dataset.source_name}{series} · {len(dataset.signals)} signals. The aircraft project is unchanged.",
            layout,
        )
        digest = _text(f"Source SHA-256: {dataset.source_sha256}", layout)
        digest.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        skipped = metadata.get("unmapped_rows", metadata.get("skipped_columns_or_groups", ()))
        if skipped:
            label = (
                "Unmapped QUARC rows"
                if "unmapped_rows" in metadata
                else "Skipped VDAS columns or groups"
            )
            suffix = f" (and {len(skipped) - 8} more)" if len(skipped) > 8 else ""
            _text(f"{label}: {', '.join(skipped[:8])}{suffix}.", layout)
        table = self.signal_table = read_only(QTableWidget(len(dataset.signals), 8))
        table.setAccessibleName("Imported measurement signals")
        table.setHorizontalHeaderLabels(
            (
                "Signal",
                "Unit",
                "Provenance",
                "Samples",
                "Time span (s)",
                "First / last value",
                "Source",
                "Note",
            )
        )
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for index, signal in enumerate(dataset.signals):
            values = (
                signal.name,
                signal.unit,
                signal.kind,
                str(len(signal.values)),
                f"{signal.times_s[0]:.7g} to {signal.times_s[-1]:.7g}",
                f"{signal.values[0]:.7g} / {signal.values[-1]:.7g}",
                signal.source_column,
                signal.note,
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(f"<qt>{escape(value)}</qt>")
                table.setItem(index, column, item)
        table.setColumnWidth(0, 155)
        table.setColumnWidth(1, 58)
        table.setColumnWidth(5, 125)
        table.setColumnWidth(6, 245)
        layout.addWidget(table)
        self.status = _text("", layout)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.save_button = buttons.addButton(
            "Save dataset JSON…", QDialogButtonBox.ButtonRole.ActionRole
        )
        self.save_button.clicked.connect(self.save_dataset)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def save_dataset(self):
        suggested = f"{Path(self.dataset.source_name).stem}-measured.json"
        destination, _ = QFileDialog.getSaveFileName(
            self, "Save measured dataset", suggested, "Measured dataset (*.json)"
        )
        if not destination:
            return
        if Path(destination).suffix.casefold() != ".json":
            # Use a second picker rather than silently writing to a different, potentially existing path.
            self.status.setText("Choose a filename ending in .json. The dataset was not saved.")
            return
        try:
            with atomic_write(destination) as output:
                output.write(self.dataset.to_json().encode("utf-8"))
        except (OSError, ValueError) as exc:
            self.status.setText(f"Could not save the dataset: {exc}")
        else:
            self.status.setText(f"Saved dataset to {destination}.")


def open_vendor_import(parent):
    filename, _ = QFileDialog.getOpenFileName(parent, "Import measured data", "", _FILE_FILTER)
    if not filename:
        return
    path = Path(filename)
    try:
        suffix = path.suffix.casefold()
        if suffix not in (".mat", ".xlsx"):
            raise ValueError(
                "Choose a Quanser QUARC MAT-file v4 or TecQuipment VDAS AF300/DP32 XLSX export."
            )
        with path.open("rb") as stream:
            raw = read_limited(stream, MAX_BYTES)
        if suffix == ".mat":
            mapping = QuarcChannelDialog(path, raw, parent)
            try:
                if mapping.exec() != QDialog.DialogCode.Accepted:
                    return
                dataset = mapping.dataset
            finally:
                mapping.deleteLater()
        else:
            options = inspect_vdas_series(raw, path.name)
            selected = options[0]
            if len(options) > 1:
                choice, ok = QInputDialog.getItem(
                    parent,
                    "Choose VDAS Data Series",
                    "Read one run from this workbook:",
                    [f"Data Series {number}" for number in options],
                    0,
                    False,
                )
                if not ok:
                    return
                selected = int(choice.rsplit(" ", 1)[-1])
            dataset = read_vdas_xlsx(raw, path.name, series=selected)
    except (OSError, ValueError) as exc:
        # Use a plain-text message; filenames and workbook labels are user-supplied.
        warning = QMessageBox(
            QMessageBox.Icon.Warning,
            "Could not import measurements",
            "",
            QMessageBox.StandardButton.Ok,
            parent,
        )
        warning.setTextFormat(Qt.TextFormat.PlainText)
        warning.setText(str(exc))
        try:
            warning.exec()
        finally:
            warning.deleteLater()
        return
    review = MeasuredDataReview(dataset, parent)
    try:
        review.exec()
    finally:
        review.deleteLater()
