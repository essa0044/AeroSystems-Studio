"""Browse installable aircraft equipment and inspect the basis of each model value."""

from html import escape
from urllib.parse import urlsplit

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import model
from .catalogue import provenance
from .page import TitleRow, read_only, scrolling, sources, whole_rows
from .theme import button, card, label

FIELD_NAMES = {
    "mass_kg": "Mass",
    "station_m": "Installation station",
    "power_w": "Electrical demand",
    "supply_w": "Generation",
    "capacity_wh": "Stored energy",
    "battery_limit_w": "Battery power limit",
    "heat_fraction": "Fraction of load heating bay",
    "cooling_w_k": "Cooling conductance",
}
ROLE_NAMES = {
    "load": "Electrical load",
    "source": "Power source",
    "storage": "Energy storage",
}
EVIDENCE_COLORS = {
    "manufacturer": "#135d58",
    "derived": "#295780",
    "assumed": "#8f5717",
    "synthetic": "#586572",
}


def _link(widget, caption, url):
    """Direct manufacturer references are clickable, teaching model sources remain plain text."""
    parsed = urlsplit(url or "")
    if parsed.scheme in ("https", "http") and parsed.netloc:
        widget.setTextFormat(Qt.TextFormat.RichText)
        widget.setText(
            f'<a href="{escape(url, quote=True)}" style="color:#136b63;">{escape(caption)}</a>'
        )
        widget.setToolTip(url)
    else:
        widget.setTextFormat(Qt.TextFormat.PlainText)
        widget.setText(caption)
        widget.setToolTip("")


def _source_label():
    widget = label()
    widget.setOpenExternalLinks(True)
    widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
    widget.setWordWrap(True)
    return widget


def _rating(spec):
    if spec.role == "source":
        return f"{spec.supply_w:g} W generation"
    if spec.role == "storage":
        return f"{spec.capacity_wh:g} Wh storage"
    return f"{spec.power_w:g} W demand"


class LibraryPanel(QWidget):
    install_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        filters = QHBoxLayout()
        outer.addLayout(filters)
        self.search = QLineEdit()
        self.search.setAccessibleName("Search component library")
        self.search.setPlaceholderText("Search by part, model or function…")
        self.search.setClearButtonEnabled(True)
        self.category = QComboBox()
        self.category.setAccessibleName("Equipment category")
        self.category.addItem("All categories", None)
        for category in sorted({s.category for s in model.CATALOG.values()}):
            self.category.addItem(category, category)
        self.reset = button("Reset", self.reset_filters)
        self.reset.setToolTip("Show all components")
        filters.addWidget(self.search, 1)
        filters.addWidget(self.category)
        filters.addWidget(self.reset)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        outer.addWidget(split, 1)
        left, column = card()
        left.setMinimumWidth(166)
        column.setContentsMargins(9, 12, 9, 10)
        self.count = label("", "eyebrow")
        column.addWidget(self.count)
        self.parts = QListWidget()
        self.parts.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.parts.setWordWrap(True)
        self.parts.setAccessibleName("Matching equipment definitions")
        self.parts.setStyleSheet("""
            QListWidget {border: 1px solid transparent; background: white}
            QListWidget:focus {border-color: #168376}
            QListWidget::item {border-bottom: 1px solid #e1eaec; padding: 8px 6px;}
            QListWidget::item:selected {background: #deefeb; color: #144e48;}
        """)
        column.addWidget(self.parts)
        split.addWidget(left)

        right, details = card()
        scrolling(split).addWidget(right)
        split.widget(1).setMinimumWidth(270)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 2)
        split.setSizes([280, 550])
        self.identity = label("", "eyebrow")
        details.addWidget(self.identity)
        self.name = label("", "section")
        self.install = button("Install on aircraft", self._request, "primary")
        details.addWidget(TitleRow(self.name, self.install))
        self.description = label()
        self.description.setWordWrap(True)
        details.addWidget(self.description)
        self.fields = read_only(QTableWidget(0, 3))
        self.fields.setAccessibleName("Component values, units and data basis")
        self.fields.setHorizontalHeaderLabels(("Model parameter", "Value", "Data basis"))
        self.fields.verticalHeader().hide()
        self.fields.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.fields.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.fields.setAlternatingRowColors(True)
        self.fields.setShowGrid(False)
        self.fields.setWordWrap(False)
        header = self.fields.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.fields.verticalHeader().setDefaultSectionSize(28)
        details.addWidget(whole_rows(self.fields))
        self.source = _source_label()
        self.note_title = label("", "eyebrow")
        self.note = label("")
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setWordWrap(True)
        self.note_source = _source_label()
        self.evidence = sources(self.source, self.note_title, self.note, self.note_source)
        self.evidence.set_hint("select a value to see where it comes from")
        details.addWidget(self.evidence)
        details.addStretch(1)
        self.entries = {}
        self.search_text = {}
        for kind, spec in model.CATALOG.items():
            record = provenance(kind)
            self.entries[kind] = record
            search_items = (
                spec.name,
                kind.replace("_", " "),
                spec.category,
                ROLE_NAMES[spec.role],
                record.title,
                record.description,
            )
            self.search_text[kind] = " ".join(search_items).casefold()
        self.search.textChanged.connect(self._filter)
        self.category.currentIndexChanged.connect(self._filter)
        self.parts.currentItemChanged.connect(self._inspect)
        self.fields.currentCellChanged.connect(self._field_detail)
        for chosen in (self.fields.cellClicked, self.fields.cellActivated):
            chosen.connect(lambda *_: self.evidence.set_open())
        self._filter()

    @property
    def selected_kind(self):
        item = self.parts.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def reset_filters(self):
        self.search.clear()
        self.category.setCurrentIndex(0)
        self.search.setFocus()

    def _filter(self, *_):
        previous = self.selected_kind
        terms = self.search.text().casefold().split()
        category = self.category.currentData()
        matches = [
            kind
            for kind, spec in model.CATALOG.items()
            if (not category or spec.category == category)
            and all(t in self.search_text[kind] for t in terms)
        ]
        matches.sort(
            key=lambda k: (
                not bool(self.entries[k].url),
                model.CATALOG[k].name.casefold(),
            )
        )
        self.parts.blockSignals(True)
        self.parts.clear()
        for kind in matches:
            spec = model.CATALOG[kind]
            item = QListWidgetItem(f"{spec.name}\n{spec.category}  ·  {_rating(spec)}")
            item.setData(Qt.ItemDataRole.UserRole, kind)
            item.setToolTip(f"{spec.name}\n{self.entries[kind].description}")
            self.parts.addItem(item)
        self.parts.setCurrentRow(matches.index(previous) if previous in matches else 0)
        self.parts.blockSignals(False)
        self.count.setText(f"{len(matches)} of {len(model.CATALOG)} components")
        self.reset.setVisible(bool(terms or category))
        self._inspect()

    def _request(self):
        if self.selected_kind is not None:
            self.install_requested.emit(self.selected_kind)

    def _inspect(self, *_):
        kind = self.selected_kind
        self.install.setEnabled(kind is not None)
        self.fields.blockSignals(True)
        self.fields.setRowCount(0)
        if kind is None:
            self.fields.blockSignals(False)
            self.identity.clear()
            self.name.setText("No matching components")
            self.description.setText(
                "Change the search terms or reset the filters to see all equipment."
            )
            self.source.clear()
            self._field_detail()
            return
        spec = model.CATALOG[kind]
        record = self.entries[kind]
        self.identity.setText(f"{spec.category.upper()}   /   {ROLE_NAMES[spec.role].upper()}")
        self.name.setText(spec.name)
        self.description.setText(record.description)
        _link(self.source, record.title, record.url)
        for key, title in FIELD_NAMES.items():
            field = record.fields[key]
            if field.status == "not applicable":
                continue
            row = self.fields.rowCount()
            self.fields.insertRow(row)
            parameter = QTableWidgetItem(title)
            parameter.setData(Qt.ItemDataRole.UserRole, key)
            parameter.setToolTip(title)
            value = QTableWidgetItem(f"{field.value:.8g} {field.unit}".strip())
            basis = QTableWidgetItem(field.status.capitalize())
            basis.setForeground(QBrush(QColor(EVIDENCE_COLORS.get(field.status, "#4e646d"))))
            for col, item in enumerate((parameter, value, basis)):
                self.fields.setItem(row, col, item)
        self.fields.blockSignals(False)
        self.fields.setCurrentCell(0, 0)
        self._field_detail()

    def _field_detail(self, *_):
        row = self.fields.currentRow()
        item = self.fields.item(row, 0)
        if self.selected_kind is None or item is None:
            self.note_title.clear()
            self.note.clear()
            self.note_source.clear()
            self.note_source.hide()
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        field = self.entries[self.selected_kind].fields[key]
        self.note_title.setText(f"{FIELD_NAMES[key]}  /  {field.status.capitalize()}")
        self.note.setText(field.note)
        self.note_source.setVisible(bool(field.url))
        _link(self.note_source, "View field reference", field.url)
