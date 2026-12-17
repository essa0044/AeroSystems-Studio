"""Read timed TecQuipment VDAS AF300 / DP32 XLSX exports, without executing workbook content."""

import hashlib
import io
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib
from math import isfinite

from .measured_data import UNITS, Dataset, Signal, convert, find_unit

MAX_BYTES = 20_000_000
_MAX_XML = 8_000_000
_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_DOC_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL_ID = "{" + _DOC_REL + "}id"
_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_CELL_ADDRESS = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})")
_SHEET_TARGET = re.compile(r"/?((?:xl/)?worksheets/sheet[1-9][0-9]{0,5}\.xml)")
_SERIES = re.compile(r"Data Series ([1-9][0-9]{0,5})")
_TIMESTAMP = "Time"
_TAPS = tuple("FGHIJKLMNOPQRSTUVWXYZ") + tuple("A" + c for c in "ABCDEFGHIJK")


def _xml(archive, path):
    info = archive.getinfo(path)
    if info.file_size > _MAX_XML:
        raise ValueError(f"{path} exceeds the VDAS workbook XML size limit.")
    # VDAS XML is UTF-8. Decode before checking so alternate encodings cannot hide declarations.
    with archive.open(info) as part:
        data = part.read(_MAX_XML + 1)
    if len(data) > _MAX_XML:
        raise ValueError(f"{path} exceeds the VDAS workbook XML size limit.")
    text = data.decode("utf-8-sig")
    if "\x00" in text or "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError(f"{path} contains an unsupported XML encoding or declaration.")
    return ET.fromstring(text)


def _shared_text(element):
    return "".join(piece.text or "" for piece in element.iter(_NS + "t")).strip()


def _rows(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        files = archive.namelist()
        if len(files) > 1024 or len(set(files)) != len(files):
            raise ValueError("the ZIP has too many members or duplicate names.")
        workbook = _xml(archive, "xl/workbook.xml")
        if workbook.tag != _NS + "workbook":
            raise ValueError("no valid XLSX workbook was found.")
        sheets = workbook.findall(f"{_NS}sheets/{_NS}sheet")
        data_sheets = [s for s in sheets if s.get("name") == "Data"]
        if len(data_sheets) != 1 or not (rel_id := data_sheets[0].get(_REL_ID)):
            raise ValueError("the VDAS workbook needs exactly one Data worksheet.")
        relations = _xml(archive, "xl/_rels/workbook.xml.rels")
        matches = [r for r in relations.findall(_REL_NS + "Relationship") if r.get("Id") == rel_id]
        if (
            len(matches) != 1
            or matches[0].get("Type") != _DOC_REL + "/worksheet"
            or matches[0].get("TargetMode", "Internal") != "Internal"
            or not (target := _SHEET_TARGET.fullmatch(matches[0].get("Target", "")))
        ):
            raise ValueError("the VDAS Data worksheet does not reference an internal worksheet.")
        sheet_path = target[1]
        sheet = _xml(archive, sheet_path if sheet_path.startswith("xl/") else "xl/" + sheet_path)
        data = sheet.find(_NS + "sheetData")
        if sheet.tag != _NS + "worksheet" or data is None:
            raise ValueError("no worksheet rows were found in VDAS Data.")
        shared = ()
        if "xl/sharedStrings.xml" in files:
            source = _xml(archive, "xl/sharedStrings.xml")
            if source.tag != _NS + "sst":
                raise ValueError("invalid XLSX shared strings.")
            shared = tuple(_shared_text(value) for value in source.findall(_NS + "si"))
        return data, shared


def _cell_value(cell, shared):
    address = cell.get("r")
    if cell.find(_NS + "f") is not None:
        raise ValueError(f"Data!{address} is a formula, not a recorded value.")
    kind = cell.get("t", "n")
    value = cell.findtext(_NS + "v", "").strip()
    if kind == "s":
        if not re.fullmatch(r"[0-9]{1,8}", value) or int(value) >= len(shared):
            raise ValueError(f"Data!{address} has an invalid shared string index.")
        return shared[int(value)]
    if kind == "inlineStr":
        inline = cell.find(_NS + "is")
        return _shared_text(inline) if inline is not None else ""
    if kind in ("n", "str"):
        return value
    raise ValueError(f"Data!{address} is not a recorded number or label.")


def _columns(row):
    index = row.get("r", "")
    if not re.fullmatch(r"[1-9][0-9]{0,6}", index):
        raise ValueError("a Data worksheet row has an invalid number.")
    cells = {}
    for cell in row.findall(_NS + "c"):
        address = cell.get("r", "")
        match = _CELL_ADDRESS.fullmatch(address)
        if not match or match[2] != index or match[1] in cells:
            raise ValueError(f"invalid or duplicate cell address in Data row {index}.")
        cells[match[1]] = cell
    return int(index), cells


def _value(cells, column, shared):
    cell = cells.get(column)
    return _cell_value(cell, shared) if cell is not None else ""


def _headers(rows, shared):
    headers = []
    for expected in range(1, 5):
        row = next(rows, None)
        if row is None or row[0] != expected:
            raise ValueError("the Data worksheet needs the four VDAS header and unit rows.")
        headers.append(row[1])
    groups, names, sensors, units = headers
    if (
        _value(groups, "A", shared) != _TIMESTAMP
        or _value(groups, "B", shared) != "Operating Conditions"
        or _value(groups, "F", shared) != "DP32 Multi-Channel Pressure System"
        or _value(names, "A", shared) != _TIMESTAMP
    ):
        raise ValueError("the Data worksheet does not match the supported VDAS AF300/DP32 layout.")

    def header_unit(column, canonical):
        label = _value(units, column, shared)
        key = label[1:-1].strip() if label.startswith("(") and label.endswith(")") else label
        unit = find_unit("deg" if key == "°" else key)
        if unit is None or UNITS[unit][0] != canonical:
            raise ValueError(f"Data!{column}4 must specify a unit of {canonical}; found {label!r}.")
        return unit, label

    time_unit, _ = header_unit("A", "s")
    columns = {}
    for column, name, canonical in (
        ("D", "Tunnel Reference Pressure", "Pa"),
        ("E", "Model Angle", "deg"),
    ):
        if _value(names, column, shared) != name:
            raise ValueError(f"Data!{column}2 must be {name!r} in a VDAS AF300 export.")
        unit, label = header_unit(column, canonical)
        columns[column] = (name, unit, canonical, f"Data!{column}: {name} [{label}]")
    for number, column in enumerate(_TAPS, 1):
        if _value(sensors, column, shared) != str(number):
            raise ValueError(f"Data!{column}3 must identify DP32 pressure channel {number}.")
        unit, label = header_unit(column, "Pa")
        name = f"DP32 pressure {number}"
        columns[column] = (name, unit, "Pa", f"Data!{column}: {name} [{label}]")
    return time_unit, columns


def _number(text, unit, address):
    try:
        value = convert(float(text), unit)
    except (ValueError, OverflowError):
        value = float("nan")
    if not isfinite(value):
        raise ValueError(f"Data!{address} does not contain a finite numeric reading.")
    return value


def _series_events(rows, shared):
    """Yield each marker and its following rows in recording order."""
    active = None
    seen = set()
    last_row = 4
    for index, cells in rows:
        if index <= last_row:
            raise ValueError(f"Data row {index} is repeated or out of order.")
        last_row = index
        text = _value(cells, "A", shared)
        marker = _SERIES.fullmatch(text)
        if marker:
            active = int(marker[1])
            if active in seen:
                raise ValueError(f"Data Series {active} is repeated in row {index}.")
            seen.add(active)
        if active is None:
            raise ValueError(f"Data row {index} is missing a preceding Data Series marker.")
        yield active, index, cells, text, marker is not None


def _series(rows, shared, selected, columns, time_unit):
    seen = set()
    readings = {column: ([], []) for column in columns}
    row_count = 0
    first = previous_time = None
    for active, index, cells, text, marker in _series_events(rows, shared):
        if marker:
            seen.add(active)
            if first is None:
                first = active
            previous_time = None
            if len(seen) > 1 and selected is None:
                raise ValueError(
                    "the workbook has multiple data series; pass series= with its Data Series number."
                )
            continue
        if selected is not None and active != selected:
            continue
        values = {column: _value(cells, column, shared) for column in columns}
        if not text and not any(values.values()):
            continue
        timestamp = _number(text, time_unit, f"A{index}")
        if previous_time is not None and timestamp < previous_time:
            raise ValueError(f"Data!A{index}: time goes backwards within Data Series {active}.")
        previous_time = timestamp
        row_count += 1
        for column, cell in values.items():
            if cell:
                times, samples = readings[column]
                times.append(timestamp)
                samples.append(_number(cell, columns[column][1], f"{column}{index}"))
    if not seen or (selected is not None and selected not in seen):
        raise ValueError("the requested Data Series was not found.")
    if row_count < 2:
        raise ValueError("the selected Data Series needs at least two records.")
    return selected if selected is not None else first, row_count, readings


_READ_ERRORS = (
    zipfile.BadZipFile,
    ET.ParseError,
    UnicodeError,
    KeyError,
    RuntimeError,
    NotImplementedError,
    zlib.error,
    ValueError,
    OSError,
)


def _layout(raw, name):
    if len(raw) > MAX_BYTES:
        raise ValueError(f"{name} exceeds the 20 MB VDAS import limit.")
    row_elements, shared = _rows(raw)
    rows = (_columns(row) for row in row_elements.findall(_NS + "row"))
    time_unit, columns = _headers(rows, shared)
    return rows, shared, time_unit, columns


def inspect_vdas_series(raw: bytes, name: str) -> tuple[int, ...]:
    """List actual Data Series markers, without importing another run's readings."""
    name = re.split(r"[\\/]", str(name))[-1]
    try:
        rows, shared, _, _ = _layout(raw, name)
        numbers = []
        for active, _, _, _, marker in _series_events(rows, shared):
            if marker:
                numbers.append(active)
                if len(numbers) > 1000:
                    raise ValueError("there are too many Data Series to list.")
        if not numbers:
            raise ValueError("no Data Series markers were found.")
        return tuple(numbers)
    except _READ_ERRORS as exc:
        raise ValueError(f"{name}: cannot read VDAS XLSX: {exc}") from None


def read_vdas_xlsx(raw: bytes, name: str, *, series: int | None = None) -> Dataset:
    """Import one AF300/DP32 timed VDAS series. Select a series explicitly for multi-run workbooks."""
    name = re.split(r"[\\/]", str(name))[-1]
    if series is not None and (type(series) is not int or series < 1):
        raise ValueError(f"{name}: series must be a positive Data Series number.")
    try:
        rows, shared, time_unit, columns = _layout(raw, name)
        selected, row_count, readings = _series(rows, shared, series, columns, time_unit)
    except _READ_ERRORS as exc:
        raise ValueError(f"{name}: cannot read VDAS XLSX: {exc}") from None
    signals = []
    # Atmospheric pressure is in Operating Conditions; the file does not distinguish
    # a manual entry from an instrument reading. Do not mark it as measured.
    skipped = ["Liner", "Atmospheric Pressure", "Pressure Ratios"]
    for column, (times, samples) in readings.items():
        name_in_sheet, _, canonical, source = columns[column]
        if len(samples) >= 2:
            signals.append(Signal(name_in_sheet, canonical, "measured", times, samples, source))
        else:
            skipped.append(name_in_sheet)
    return Dataset(
        name,
        hashlib.sha256(raw).hexdigest(),
        "vdas-xlsx",
        1,
        tuple(signals),
        (
            ("worksheet", "Data"),
            ("data_series", str(selected)),
            ("rows", str(row_count)),
            ("skipped_columns_or_groups", tuple(skipped)),
        ),
    )
