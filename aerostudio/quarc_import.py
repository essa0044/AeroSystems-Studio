"""Read the documented, single-matrix QUARC MAT-file v4 layout."""

import hashlib
import re
import struct
from dataclasses import dataclass
from math import isfinite

from . import measured_data as md
from .measured_import import _check_size, _file_name

IMPORTER_VERSION = 1
_MAX_ROWS = 256
_MAX_SAMPLES = 250_000


@dataclass(frozen=True)
class Channel:
    """Description from the Simulink model; MAT-file rows are 1-based (row 1 is time)."""

    row: int
    name: str
    unit: str
    kind: str
    note: str = ""


def _layout(raw, name):
    _check_size(raw, name)
    if len(raw) < 20:
        raise ValueError(f"{name}: truncated QUARC MAT-file v4 header.")
    # MathWorks Level 4 MOPT: IEEE little (0) or big (1), order 0, double 0, full numeric 0.
    endian = {b"\x00\x00\x00\x00": "<", b"\x00\x00\x03\xe8": ">"}.get(raw[:4])
    if endian is None:
        raise ValueError(
            f"{name}: choose a QUARC MAT-file v4 with one real double matrix, not MAT v5 or later."
        )
    _, rows, samples, is_complex, name_bytes = struct.unpack_from(endian + "5i", raw)
    if is_complex or not 2 <= rows <= _MAX_ROWS or not 2 <= samples <= _MAX_SAMPLES:
        raise ValueError(
            f"{name}: expected a real time-and-signal matrix with 2–{_MAX_ROWS} rows "
            f"and 2–{_MAX_SAMPLES} samples."
        )
    start = 20 + name_bytes
    if not 2 <= name_bytes <= 64 or len(raw) != start + rows * samples * 8:
        raise ValueError(f"{name}: MAT-file size does not match one complete matrix.")
    variable = raw[20:start]
    if not re.fullmatch(rb"[A-Za-z][A-Za-z0-9_]*\x00", variable):
        raise ValueError(f"{name}: invalid MAT-file variable name.")
    return endian, rows, samples, start, variable[:-1].decode("ascii")


def inspect_quarc_mat4(raw: bytes, name: str) -> tuple[str, int, int]:
    """Return the matrix variable, rows and sample count without interpreting its channels."""
    _, rows, samples, _, variable = _layout(raw, _file_name(name))
    return variable, rows, samples


def read_quarc_mat4(raw: bytes, name: str, *, channels) -> md.Dataset:
    """Read QUARC File Write or To Host File MAT v4; do not infer units or kinds."""
    name = _file_name(name)
    endian, rows, samples, start, variable_name = _layout(raw, name)

    channels = tuple(channels)
    if not channels or len(channels) >= rows:
        raise ValueError(f"{name}: specify at least one signal row, excluding time row 1.")
    seen = set()
    mapped = []
    for channel in channels:
        if (
            not isinstance(channel, Channel)
            or type(channel.row) is not int
            or not 2 <= channel.row <= rows
        ):
            raise ValueError(f"{name}: map signal rows 2 through {rows}; row 1 is time in seconds.")
        if channel.row in seen:
            raise ValueError(f"{name}: signal row {channel.row} was mapped more than once.")
        seen.add(channel.row)
        unit = md.find_unit(channel.unit) if isinstance(channel.unit, str) else None
        if unit is None:
            raise ValueError(
                f"{name}: row {channel.row} needs a supported unit, not {channel.unit!r}."
            )
        if channel.kind not in md.KINDS:
            raise ValueError(
                f"{name}: row {channel.row} needs an explicit measured, estimated or commanded kind."
            )
        mapped.append((channel, unit, []))

    times = []
    for sample, column in enumerate(
        struct.iter_unpack(f"{endian}{rows}d", memoryview(raw)[start:]), 1
    ):
        instant = column[0]
        if not isfinite(instant) or (times and instant < times[-1]):
            raise ValueError(
                f"{name}: sample {sample}, time row 1 must be finite and cannot go backwards."
            )
        times.append(instant)
        for channel, unit, values in mapped:
            value = md.convert(column[channel.row - 1], unit)
            if not isfinite(value):
                raise ValueError(
                    f"{name}: sample {sample}, row {channel.row} is not a finite reading."
                )
            values.append(value)

    times = tuple(times)
    signals = tuple(
        md.Signal(
            channel.name,
            md.UNITS[unit][0],
            channel.kind,
            times,
            values,
            f"{variable_name} row {channel.row} ({unit})",
            channel.note,
        )
        for channel, unit, values in mapped
    )
    metadata = (
        ("variable", variable_name),
        ("time_row", "1 (s)"),
        ("samples", str(samples)),
        ("unmapped_rows", tuple(str(row) for row in range(2, rows + 1) if row not in seen)),
    )
    return md.Dataset(
        name, hashlib.sha256(raw).hexdigest(), "quarc-mat4", IMPORTER_VERSION, signals, metadata
    )
