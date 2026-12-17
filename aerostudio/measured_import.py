"""Readers for unit-annotated CSV recordings and GPX tracks, labelling each signal's provenance (roadmap 3.2).

read_csv reads bench and thrust-stand columns whose headers carry units, read_gpx reads GPX 1.0 and
1.1 track points, and import_file chooses a reader by the file's first bytes and extension, passing
PX4 ULog and ArduPilot DataFlash flight logs to flight_logs. Each returns a measured_data.Dataset
that records the file's name and the SHA-256 of its bytes. The rules, the unit table and the
projection's error are in docs/measured-data.md.
"""

import csv
import hashlib
import io
import os
import re
import xml.etree.ElementTree as ElementTree
from datetime import datetime, timezone
from math import atan2, cos, degrees, hypot, isfinite, radians, sin, sqrt
from pathlib import Path

from . import csv_import, flight_logs
from .measured_data import UNITS, Dataset, Signal, convert, find_unit

IMPORTER_VERSION = 1
MAX_BYTES = 20_000_000  # CSV and GPX; flight logs may be up to flight_logs.MAX_BYTES
TIME_NAMES = ("time", "t", "timestamp", "elapsed", "elapsed time")
# Words that say a column was derived win over words that name a command: "Motor & ESC efficiency"
# is estimated. Each word must start a word of the column name, so "Descent rate" is not an ESC.
ESTIMATED_WORDS = ("efficiency", "calculated", "computed", "estimated", "mechanical power")
COMMANDED_WORDS = ("throttle", "esc", "servo", "pwm", "setpoint", "set point", "command", "target")
# Unit suffixes after an underscore, as in current_a or speed_m_s, matched in any case.
SUFFIXES = {
    "v": "V",
    "mv": "mV",
    "a": "A",
    "ma": "mA",
    "w": "W",
    "mw": "mW",
    "kw": "kW",
    "n": "N",
    "kgf": "kgf",
    "gf": "gf",
    "lbf": "lbf",
    "nm": "N·m",
    "n_m": "N·m",
    "rpm": "rpm",
    "s": "s",
    "ms": "ms",
    "min": "min",
    "h": "h",
    "m": "m",
    "km": "km",
    "ft": "ft",
    "m_s": "m/s",
    "mps": "m/s",
    "km_h": "km/h",
    "kmh": "km/h",
    "kn": "kn",
    "mph": "mph",
    "ft_s": "ft/s",
    "deg": "deg",
    "rad": "rad",
    "c": "°C",
    "degc": "°C",
    "k": "K",
    "f": "°F",
    "degf": "°F",
    "mah": "mAh",
    "ah": "Ah",
    "wh": "Wh",
    "kwh": "kWh",
    "j": "J",
    "kj": "kJ",
    "pa": "Pa",
    "kpa": "kPa",
    "bar": "bar",
    "mbar": "mbar",
    "deg_s": "deg/s",
    "rad_s": "rad/s",
    "pct": "%",
    "percent": "%",
    "us": "µs",
}
# The name ends in a non-space, so that a long run of spaces is crossed once: a lazy name tried every split of it.
_BRACKETED = re.compile(r"(?P<name>(?:.*\S)?)\s*[(\[](?P<unit>[^()\[\]]*)[)\]]")
_DELIMITER_NAMES = {",": "comma", ";": "semicolon", "\t": "tab"}

GPX_VERSIONS = {
    "http://www.topografix.com/GPX/1/0": "1.0",
    "http://www.topografix.com/GPX/1/1": "1.1",
}
GPX_MAX_DEPTH = 64  # gpx, trk, trkseg, trkpt and a receiver's extensions need about 8 levels
_GPX_CHUNK = 1 << 14
WGS84_A_M = 6_378_137.0
WGS84_F = 1 / 298.257223563
WGS84_E2 = WGS84_F * (2 - WGS84_F)
PROJECTION = (
    "Local east and north about the first fix: north = M(lat0) x dlat and east = N(lat0) x cos(lat0) "
    "x dlon, with the WGS-84 meridional (M) and prime-vertical (N) radii at the first fix's latitude."
)
ULOG_MAGIC = b"ULog\x01\x12\x35"
DATAFLASH_MAGIC = b"\xa3\x95"


class HeaderError(ValueError):
    """The header row has no time column with a unit of time, or no other column with a known unit."""


class NoTimeColumn(HeaderError):
    """A CSV file without a time column: not a recording, but perhaps a table of averages."""


def _file_name(name):
    return re.split(r"[\\/]", str(name))[-1]


def read_limited(stream, limit):
    """At most limit + 1 bytes of a binary file. One read(limit + 1) would allocate the whole limit at once, even
    for a small file, so the first read asks for the file's size and any later growth is read in 1 MB chunks."""
    try:
        request = min(os.fstat(stream.fileno()).st_size, limit) + 1
    except (AttributeError, OSError, io.UnsupportedOperation):
        request = 1 << 20
    chunks, size = [], 0
    while size <= limit:
        wanted = min(request, limit + 1 - size)
        chunks.append(stream.read(wanted))
        size, request = size + len(chunks[-1]), 1 << 20
        if len(chunks[-1]) < wanted:  # a buffered read returns less only at the end of the file
            break
    return b"".join(chunks)


def _check_size(raw, name):
    if len(raw) > MAX_BYTES:
        raise ValueError(f"{name} exceeds the {MAX_BYTES // 1_000_000} MB import limit.")


def column_unit(header):
    """(signal name, unit-table key) for a header such as 'Voltage (mV)', 'Thrust [kgf]' or 'current_a', else None."""
    text = header.strip()
    bracketed = _BRACKETED.fullmatch(text)
    if bracketed:
        # A bare (C) is ambiguous (coulomb or a temperature without its degree sign), so it names no unit.
        name, unit = bracketed["name"].strip(), find_unit(bracketed["unit"])
        unit = None if unit == "C" else unit
        return (name, unit) if name and unit else None
    parts = text.split("_")
    for size in (2, 1):
        unit = SUFFIXES.get("_".join(parts[-size:]).casefold()) if len(parts) > size else None
        name = "_".join(parts[:-size]).strip()
        if unit and name:
            return name, unit
    return None


def _is_time(header):
    parsed = column_unit(header)
    name = parsed[0] if parsed else header
    return " ".join(re.split(r"[\s_-]+", name.casefold())).strip() in TIME_NAMES


def _has_time_column(names):
    return any(_is_time(name) for name in names)


def _word(name, words):
    lowered = name.casefold()
    for word in words:
        if re.search(r"(?<![a-z])" + r"[\s_-]*".join(map(re.escape, word.split())), lowered):
            return word
    return None


def _provenance(name, unit, voltage, current):
    """The kind of a CSV column and its note, by the fixed rules in docs/measured-data.md."""
    word = _word(name, ESTIMATED_WORDS)
    if word:
        return (
            "estimated",
            f"The column name says it was derived ('{word}'); the file does not record how.",
        )
    word = _word(name, COMMANDED_WORDS)
    if word:
        return "commanded", f"The column name marks a command or setpoint ('{word}')."
    if unit == "W" and voltage and current:
        return "estimated", (
            f"Electrical power in a file that also records {voltage!r} and {current!r}: loggers "
            "compute it as voltage x current, so it is not an independent measurement."
        )
    return "measured", ""


def column_kind(name):
    """The kind that a column's name alone gives it: "measured", "estimated" or "commanded"."""
    return _provenance(name, None, None, None)[0]


def _reading(row, index, header, unit, line, name, decimal_comma, marks):
    cell = row[index].strip() if index < len(row) else ""
    if not cell:
        return None
    if csv_import.NUMBER.fullmatch(cell):
        marks.update(mark for mark in ",." if mark in cell)
        try:
            value = convert(csv_import.reading(cell, decimal_comma), unit)
        except (ValueError, OverflowError):
            value = None
        if value is not None and isfinite(value):
            return value
    raise ValueError(
        f"{name}, CSV line {line}: {header[index]!r} is {cell!r}, which is not a finite number."
    )


def read_csv(raw: bytes, name: str) -> Dataset:
    """Read a CSV recording whose column headers carry units, converted to canonical units.

    Units may follow the name in parentheses or brackets, 'Voltage (V)' or 'Thrust [kgf]', or end it
    after an underscore, 'current_a'. Times come from the first column named time, t, timestamp or
    elapsed. Columns without a known unit, or with fewer than two readings, are skipped and listed
    in the metadata as skipped_columns. Blank cells leave that column without a sample at that time.
    """
    name = _file_name(name)
    _check_size(raw, name)
    text = csv_import.decode(raw, name)
    reader, delimiter, header = csv_import.read_header(text, _has_time_column)
    if reader is None:
        found = ", ".join(cell or "(blank)" for cell in header) or "no column names"
        raise NoTimeColumn(
            f"{name} needs a time column named time, t, timestamp or elapsed, with its unit, such "
            f"as 'Time (s)' or 'time_s'; its header row has {found}."
        )
    header_line = reader.line_num
    parsed = [column_unit(cell) for cell in header]
    time_index = next(index for index, cell in enumerate(header) if _is_time(cell))
    time_column = header[time_index]
    time_unit = parsed[time_index][1] if parsed[time_index] else None
    if time_unit is None or UNITS[time_unit][0] != "s":
        raise HeaderError(
            f"{name}: the time column {time_column!r} needs a unit of time, such as 'Time (s)' or "
            "'time_ms'."
        )
    columns = [
        (index, cell, *parsed[index])
        for index, cell in enumerate(header)
        if index != time_index and parsed[index]
    ]
    if not columns:
        raise HeaderError(
            f"{name} has no column with a unit Studio knows besides {time_column!r}; write units as "
            "'Voltage (V)', 'Thrust [kgf]' or 'current_a'."
        )
    numeric = [(time_column, time_index)] + [(cell, index) for index, cell, _, _ in columns]
    decimal_comma = csv_import.uses_decimal_comma(
        delimiter, csv_import.read_header(text, _has_time_column)[0], numeric, name
    )
    readings = {index: [] for index, *_ in columns}
    marks = set()  # decimal marks seen, for the metadata
    rows = 0
    previous = None
    try:
        for row in reader:
            line = reader.line_num
            if not any(cell.strip() for cell in row):
                continue
            if any(cell.strip() for cell in row[len(header) :]):
                raise ValueError(f"{name}, CSV line {line} has more fields than its header row.")
            time = _reading(row, time_index, header, time_unit, line, name, decimal_comma, marks)
            if time is None:
                raise ValueError(f"{name}, CSV line {line}: {time_column!r} is blank.")
            if previous is not None and time < previous:
                raise ValueError(
                    f"{name}, CSV line {line}: {time_column!r} goes back from {previous:g} s to "
                    f"{time:g} s."
                )
            previous = time
            rows += 1
            for index, _, _, unit in columns:
                value = _reading(row, index, header, unit, line, name, decimal_comma, marks)
                if value is not None:
                    readings[index].append((time, value))
    except csv.Error as error:
        raise ValueError(
            f"{name}, CSV line {reader.line_num} could not be read: {error}."
        ) from None
    if rows < 2:
        raise ValueError(
            f"{name} needs at least two rows of readings below its header; it has {rows}."
        )
    usable = [column for column in columns if len(readings[column[0]]) >= 2]
    first = {}
    for _, cell, _, unit in usable:
        first.setdefault(UNITS[unit][0], cell)
    signals = []
    for index, cell, signal_name, unit in usable:
        canonical = UNITS[unit][0]
        kind, note = _provenance(signal_name, canonical, first.get("V"), first.get("A"))
        times, values = zip(*readings[index])
        signals.append(Signal(signal_name, canonical, kind, times, values, cell, note))
    used = {index for index, *_ in usable} | {time_index}
    skipped = tuple(cell for index, cell in enumerate(header) if index not in used)
    if not signals:
        raise ValueError(f"{name} has no column with a unit and at least two readings.")
    metadata = (
        ("delimiter", _DELIMITER_NAMES[delimiter]),
        ("decimal_mark", "comma" if decimal_comma and "," in marks else "point"),
        ("header_line", str(header_line)),
        ("time_column", time_column),
        ("skipped_columns", skipped),
    )
    return Dataset(
        name, hashlib.sha256(raw).hexdigest(), "csv", IMPORTER_VERSION, tuple(signals), metadata
    )


def radii(latitude_deg):
    """WGS-84 meridional and prime-vertical radii of curvature (m) at a geodetic latitude."""
    sine = sin(radians(latitude_deg))
    w = 1 - WGS84_E2 * sine * sine
    return WGS84_A_M * (1 - WGS84_E2) / w**1.5, WGS84_A_M / sqrt(w)


def east_north(origin_lat_deg, origin_lon_deg, lat_deg, lon_deg):
    """Metres east and north of an origin fix on the local plane of the PROJECTION note."""
    meridional, prime_vertical = radii(origin_lat_deg)
    dlon = (lon_deg - origin_lon_deg + 180) % 360 - 180
    return (
        prime_vertical * cos(radians(origin_lat_deg)) * radians(dlon),
        meridional * radians(lat_deg - origin_lat_deg),
    )


def lat_lon(origin_lat_deg, origin_lon_deg, east_m, north_m):
    """Latitude and longitude (degrees, longitude in [-180, 180)) of a point east_m and north_m of an origin fix.

    The exact inverse of east_north() on the same local plane. The plane has no east at a pole, and a point
    past a pole has no latitude on it, so both are refused."""
    meridional, prime_vertical = radii(origin_lat_deg)
    parallel = prime_vertical * cos(radians(origin_lat_deg))  # radius of the origin's parallel, m
    lat = origin_lat_deg + degrees(north_m / meridional)
    if abs(origin_lat_deg) >= 90 or parallel <= 0 or abs(lat) > 90:
        raise ValueError(
            f"A point {east_m:,.0f} m east and {north_m:,.0f} m north of {origin_lat_deg:.7f}°, "
            f"{origin_lon_deg:.7f}° is at or past a pole, where the local plane does not reach."
        )
    return lat, (origin_lon_deg + degrees(east_m / parallel) + 180) % 360 - 180


def _gpx_number(text, what, number, name, limit=None):
    try:
        value = float(text)
    except (TypeError, ValueError):
        value = None
    if value is None or not isfinite(value) or (limit is not None and abs(value) > limit):
        bounds = f" from -{limit} to {limit}" if limit else ""
        raise ValueError(
            f"{name}, track point {number}: {what} is {text!r}; it must be a finite number{bounds}."
        )
    return value


def _gpx_time(text, number, name):
    if text is None:
        raise ValueError(
            f"{name}, track point {number} has no time; Studio needs the time of every fix."
        )
    try:
        stamp = datetime.fromisoformat(text.strip())
    except ValueError:
        raise ValueError(
            f"{name}, track point {number}: time is {text!r}; it needs an ISO 8601 time such as "
            "2026-06-01T09:00:00Z."
        ) from None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)  # GPX times are UTC


def _gpx_points(raw, name):
    """The GPX namespace and the lat, lon, time and ele texts of every trkpt, in document order. The XML is parsed in
    pieces and each element is dropped once read, so that memory follows the track points, not the file's elements;
    nesting deeper than GPX_MAX_DEPTH is refused."""
    parser, namespace, points, fields = ElementTree.XMLPullParser(("start", "end")), None, [], {}
    stack, entries = (
        [],
        [],
    )  # the open elements, and each one's [lat, lon, time, ele] if it is a trkpt
    for offset in range(0, len(raw) + _GPX_CHUNK, _GPX_CHUNK):
        try:
            if offset < len(raw):
                parser.feed(raw[offset : offset + _GPX_CHUNK])
            else:
                parser.close()
            events = list(parser.read_events())
        except ElementTree.ParseError as error:
            raise ValueError(f"{name} is not well-formed XML: {error}.") from None
        except (
            LookupError,
            ValueError,
        ) as error:  # raised for an encoding the XML parser cannot read
            raise ValueError(
                f"{name}, line 1: the XML declaration names an encoding Studio does not read ({error}). "
                "Save the file as UTF-8 and import it again."
            ) from None
        for event, element in events:
            if event == "end":
                stack.pop()
                entries.pop()
                field = fields.get(element.tag)
                if (
                    field and entries and entries[-1] and entries[-1][field] is None
                ):  # findtext: the first child's
                    entries[-1][field] = element.text or ""
                continue
            if not stack:
                namespace = element.tag[1:].partition("}")[0] if element.tag.startswith("{") else ""
                if namespace not in GPX_VERSIONS or element.tag != f"{{{namespace}}}gpx":
                    raise ValueError(
                        f"{name} is not a GPX 1.0 or 1.1 file: its root element is {element.tag!r}."
                    )
                fields = {f"{{{namespace}}}time": 2, f"{{{namespace}}}ele": 3}
            elif len(stack) == GPX_MAX_DEPTH:
                raise ValueError(
                    f"{name} nests XML elements more than {GPX_MAX_DEPTH} deep, which a GPX track does "
                    "not."
                )
            stack.append(element)
            entries.append(
                [element.get("lat"), element.get("lon"), None, None]
                if element.tag == f"{{{namespace}}}trkpt"
                else None
            )
            if entries[-1]:
                points.append(entries[-1])
        for depth, element in enumerate(
            stack
        ):  # drop the children already read, but not the open one
            del element[: -1 if depth + 1 < len(stack) else None]
    return namespace, points


def read_gpx(raw: bytes, name: str) -> Dataset:
    """Read the track points of a GPX 1.0 or 1.1 file as local east, north and altitude, with times from the first fix."""
    name = _file_name(name)
    _check_size(raw, name)
    for marker in ("<!DOCTYPE", "<!ENTITY"):
        if any(marker.encode(codec) in raw for codec in ("ascii", "utf-16-le", "utf-16-be")):
            raise ValueError(
                f"{name} declares a DTD or an entity ({marker}), which Studio does not read. Remove "
                "the declaration and import the file again."
            )
    namespace, points = _gpx_points(raw, name)
    fixes = []
    for number, (lat, lon, time, ele) in enumerate(points, start=1):
        lat = _gpx_number(lat, "lat", number, name, 90)
        lon = _gpx_number(lon, "lon", number, name, 180)
        stamp = _gpx_time(time, number, name)
        if fixes and stamp < fixes[-1][2]:
            raise ValueError(
                f"{name}, track point {number}: time {stamp.isoformat()} is before the previous "
                "point's."
            )
        fixes.append(
            (
                lat,
                lon,
                stamp,
                _gpx_number(ele, "ele", number, name) if ele and ele.strip() else None,
            )
        )
    if len(fixes) < 2:
        raise ValueError(f"{name} needs at least two track points (trkpt); it has {len(fixes)}.")
    lat0, lon0, start, _ = fixes[0]
    points = [
        ((stamp - start).total_seconds(), *east_north(lat0, lon0, lat, lon), ele)
        for lat, lon, stamp, ele in fixes
    ]
    speed, track = [], []
    for (t0, e0, n0, _), (t1, e1, n1, _) in zip(points, points[1:]):
        distance = hypot(e1 - e0, n1 - n0)
        if t1 > t0:
            speed.append((t1, distance / (t1 - t0)))
        if distance > 0:
            track.append((t1, degrees(atan2(e1 - e0, n1 - n0)) % 360))
    fix_note = "GPS fixes from the file, projected to metres {} of the first fix (see the dataset's projection)."
    series = [
        (
            "east_m",
            "m",
            "measured",
            [(t, e) for t, e, _, _ in points],
            "trkpt lat, lon",
            fix_note.format("east"),
        ),
        (
            "north_m",
            "m",
            "measured",
            [(t, n) for t, _, n, _ in points],
            "trkpt lat",
            fix_note.format("north"),
        ),
        (
            "altitude_m",
            "m",
            "measured",
            [(t, ele) for t, _, _, ele in points if ele is not None],
            "trkpt ele",
            "GPS elevation from the file's fixes, as the receiver recorded it.",
        ),
        (
            "ground_speed_m_s",
            "m/s",
            "estimated",
            speed,
            "trkpt lat, lon, time",
            "From successive fixes: distance on the local plane over the time between them, at the later fix.",
        ),
        (
            "track_deg",
            "deg",
            "estimated",
            track,
            "trkpt lat, lon",
            "From successive fixes: direction of travel on the local plane, clockwise from true north, at the later "
            "fix; fixes at the same place are skipped.",
        ),
    ]
    signals = tuple(
        Signal(signal, unit, kind, *zip(*samples), column, note)
        for signal, unit, kind, samples, column, note in series
        if len(samples) >= 2
    )
    metadata = (
        ("gpx_version", GPX_VERSIONS[namespace]),
        ("track_points", str(len(fixes))),
        ("origin_latitude_deg", repr(lat0)),
        ("origin_longitude_deg", repr(lon0)),
        ("origin_time", start.isoformat()),
        ("projection", PROJECTION),
    )
    return Dataset(
        name, hashlib.sha256(raw).hexdigest(), "gpx", IMPORTER_VERSION, signals, metadata
    )


def import_file(path, *, quarc_channels=None, vdas_series=None) -> Dataset:
    """Read a PX4 ULog or ArduPilot DataFlash flight log (up to 200 MB), or a CSV recording or GPX track (up to
    20 MB). Also read QUARC MAT v4 with an explicit row map and supported VDAS .xlsx workbooks."""
    path = Path(path)
    suffix = path.suffix.casefold()
    if quarc_channels is not None and suffix != ".mat":
        raise ValueError("A QUARC channel map requires a .mat file.")
    if vdas_series is not None and suffix != ".xlsx":
        raise ValueError("A VDAS series selection requires a .xlsx file.")
    if suffix == ".mat":
        if quarc_channels is None:
            raise ValueError(
                f"{path.name}: QUARC MAT-file v4 needs an explicit channel map "
                "with names, units and provenance."
            )
        from .quarc_import import read_quarc_mat4

        with path.open("rb") as stream:
            return read_quarc_mat4(
                read_limited(stream, MAX_BYTES), path.name, channels=quarc_channels
            )
    if suffix == ".xlsx":
        from .vdas_import import read_vdas_xlsx

        with path.open("rb") as stream:
            return read_vdas_xlsx(read_limited(stream, MAX_BYTES), path.name, series=vdas_series)
    with path.open("rb") as stream:
        head = stream.read(len(ULOG_MAGIC))
        if head.startswith(ULOG_MAGIC):
            reader = flight_logs.read_ulog
        elif head.startswith(DATAFLASH_MAGIC):
            reader = flight_logs.read_dataflash
        else:
            reader = {".ulg": flight_logs.read_ulog, ".bin": flight_logs.read_dataflash}.get(suffix)
        raw = head + read_limited(
            stream, (flight_logs.MAX_BYTES if reader else MAX_BYTES) - len(head)
        )
    if reader:
        return reader(raw, path.name)
    _check_size(raw, path.name)
    if suffix == ".gpx" or raw.lstrip(b"\xef\xbb\xbf\xfe\xff\x00 \t\r\n").startswith(b"<"):
        return read_gpx(raw, path.name)
    return read_csv(raw, path.name)
