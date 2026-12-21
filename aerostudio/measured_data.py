"""Imported signals with their provenance, in canonical units (roadmap 3.2).

A Dataset is what Studio keeps of a bench, thrust-stand or flight file: the file's name and the
SHA-256 of its bytes, the importer that read it, and its signals. Each signal is labelled measured,
estimated or commanded, keeps the column it came from, and an estimated signal's note says how it
was derived. Readers live in measured_import; the guide is docs/measured-data.md.
"""

import json
import re
from dataclasses import dataclass
from math import isfinite, pi

from . import model

KINDS = ("measured", "estimated", "commanded")
FORMAT = "aerostudio.measured-data.v1"

# Unit as written -> (canonical unit, multiplier, divisor, offset), converted as
# (value + offset) * multiplier / divisor. Dividing by an exact divisor keeps a reading of 4150 mV
# equal to the 4.15 V that a file written in volts holds.
UNITS = {
    "V": ("V", 1, 1, 0),
    "mV": ("V", 1, 1000, 0),
    "A": ("A", 1, 1, 0),
    "mA": ("A", 1, 1000, 0),
    "W": ("W", 1, 1, 0),
    "mW": ("W", 1, 1000, 0),
    "kW": ("W", 1000, 1, 0),
    "N": ("N", 1, 1, 0),
    "kgf": ("N", 9.80665, 1, 0),
    "gf": ("N", 9.80665, 1000, 0),
    "lbf": ("N", 4.4482216152605, 1, 0),  # 0.45359237 kg x 9.80665 m/s², exact by definition
    "N·m": ("N·m", 1, 1, 0),
    "N⋅m": ("N·m", 1, 1, 0),
    "N.m": ("N·m", 1, 1, 0),
    "Nm": ("N·m", 1, 1, 0),
    "rpm": ("rpm", 1, 1, 0),
    "s": ("s", 1, 1, 0),
    "ms": ("s", 1, 1000, 0),
    "min": ("s", 60, 1, 0),
    "h": ("s", 3600, 1, 0),
    "m": ("m", 1, 1, 0),
    "km": ("m", 1000, 1, 0),
    "ft": ("m", 0.3048, 1, 0),
    "m/s": ("m/s", 1, 1, 0),
    "km/h": ("m/s", 1000, 3600, 0),
    "kn": ("m/s", 1852, 3600, 0),
    "mph": ("m/s", 1609.344, 3600, 0),
    "ft/s": ("m/s", 0.3048, 1, 0),
    "deg": ("deg", 1, 1, 0),
    "rad": ("deg", 180, pi, 0),
    "°C": ("°C", 1, 1, 0),
    "K": ("°C", 1, 1, -273.15),
    "°F": ("°C", 5, 9, -32),
    "A·h": ("A·h", 1, 1, 0),
    "Ah": ("A·h", 1, 1, 0),
    "mAh": ("A·h", 1, 1000, 0),
    "C": ("A·h", 1, 3600, 0),  # 1 A·h = 3600 C; "C" is a coulomb here, so °C needs its degree sign
    "W·h": ("W·h", 1, 1, 0),
    "Wh": ("W·h", 1, 1, 0),
    "kWh": ("W·h", 1000, 1, 0),
    "J": ("W·h", 1, 3600, 0),
    "kJ": ("W·h", 1000, 3600, 0),
    "Pa": ("Pa", 1, 1, 0),
    "kPa": ("Pa", 1000, 1, 0),
    "bar": ("Pa", 100_000, 1, 0),
    "mbar": ("Pa", 100, 1, 0),
    "deg/s": ("deg/s", 1, 1, 0),
    "rad/s": ("deg/s", 180, pi, 0),
    "%": ("%", 1, 1, 0),
    "µs": ("µs", 1, 1, 0),
    "μs": ("µs", 1, 1, 0),
    "us": ("µs", 1, 1, 0),  # micro sign, Greek mu, ASCII
}
CANONICAL_UNITS = tuple(dict.fromkeys(entry[0] for entry in UNITS.values()))
# Units of three or more characters, such as RPM or KGF, may be written in any case. Shorter ones
# may not: kN is not kn (knots), and MW is not mW.
_FOLDED = {unit.casefold(): unit for unit in UNITS if len(unit) >= 3}
_FIELDS = ("name", "unit", "kind", "source_column", "note", "times_s", "values")
_TOP = (
    "format",
    "source_name",
    "source_sha256",
    "importer",
    "importer_version",
    "metadata",
    "signals",
)


def find_unit(text):
    """The unit-table key for a unit as written, such as 'mV' or 'RPM', or None if Studio does not know it."""
    text = text.strip()
    return text if text in UNITS else _FOLDED.get(text.casefold()) if len(text) >= 3 else None


def convert(value, unit):
    """A reading in a unit-table unit, converted to that unit's canonical unit."""
    _, multiplier, divisor, offset = UNITS[unit]
    return (value + offset) * multiplier / divisor


def _numbers(sequence, column, what):
    if not isinstance(sequence, (list, tuple)):
        raise ValueError(f"{column}: its {what}s must be a list of numbers.")
    values = []
    for row, number in enumerate(sequence, start=1):
        try:  # an int beyond the float range, which JSON reads from a long run of digits, overflows
            value = float(number) if type(number) in (int, float) else None
        except OverflowError:
            value = None
        if value is None or not isfinite(value):
            raise ValueError(f"{column}, row {row}: the {what} {number!r} is not a finite number.")
        values.append(value)
    return tuple(values)


@dataclass(frozen=True)
class Signal:
    """One imported column in its canonical unit, with where it came from and how it was obtained."""

    name: str
    unit: str
    kind: str
    times_s: tuple
    values: tuple
    source_column: str
    note: str = ""

    def __post_init__(self):
        model.check_name(self.source_column, "A signal's source column")
        column = f"Column {self.source_column!r}"
        model.check_name(self.name, f"The signal name from column {self.source_column!r}")
        if self.unit not in CANONICAL_UNITS:
            raise ValueError(
                f"{column} has the unit {self.unit!r}; a signal's unit must be one of "
                f"{', '.join(CANONICAL_UNITS)}."
            )
        if self.kind not in KINDS:
            raise ValueError(
                f"{column} is {self.kind!r}; a signal must be measured, estimated or commanded."
            )
        if not isinstance(self.note, str):
            raise ValueError(f"{column}'s note must be text.")
        if self.note:
            model.check_name(self.note, f"{column}'s note", 1000)
        elif self.kind == "estimated":
            raise ValueError(f"{column} is estimated, so its note must say how it was derived.")
        times = _numbers(self.times_s, column, "time")
        values = _numbers(self.values, column, "value")
        if len(times) != len(values):
            raise ValueError(f"{column} has {len(times)} times but {len(values)} values.")
        if len(times) < 2:
            raise ValueError(f"{column} needs at least 2 samples; it has {len(times)}.")
        for row, (before, after) in enumerate(zip(times, times[1:]), start=2):
            if after < before:
                raise ValueError(
                    f"{column}, row {row}: the time {after:g} s is before the previous row's {before:g} s."
                )
        object.__setattr__(self, "times_s", times)
        object.__setattr__(self, "values", values)


def _metadata_entry(entry):
    if not isinstance(entry, (list, tuple)) or len(entry) != 2:
        raise ValueError("Each metadata entry must be a key and a value.")
    key, value = entry
    model.check_name(key, "A metadata key", 80)
    if isinstance(value, (list, tuple)) and all(isinstance(item, str) for item in value):
        return key, tuple(value)
    if not isinstance(value, str):
        raise ValueError(f"Metadata {key!r} must be text or a list of text.")
    return key, value


@dataclass(frozen=True)
class Dataset:
    """An imported file: its name and SHA-256, the importer and version that read it, and its signals."""

    source_name: str
    source_sha256: str
    importer: str
    importer_version: int
    signals: tuple
    metadata: tuple = ()

    def __post_init__(self):
        model.check_name(self.source_name, "The source file name", 255)
        if re.search(r"[\\/]", self.source_name):
            raise ValueError(
                f"The source {self.source_name!r} must be a file name, without its folders."
            )
        if not isinstance(self.source_sha256, str) or not re.fullmatch(
            r"[0-9a-f]{64}", self.source_sha256
        ):
            raise ValueError("The source SHA-256 must be 64 lower-case hexadecimal digits.")
        model.check_name(self.importer, "The importer", 80)
        if type(self.importer_version) is not int or self.importer_version < 1:
            raise ValueError("The importer version must be a whole number from 1.")
        signals = tuple(self.signals) if isinstance(self.signals, (list, tuple)) else ()
        if not signals or not all(isinstance(signal, Signal) for signal in signals):
            raise ValueError(f"{self.source_name} gave no signals; a dataset needs at least one.")
        columns = {}
        for signal in signals:
            if signal.name in columns:
                raise ValueError(
                    f"Columns {columns[signal.name]!r} and {signal.source_column!r} both give the "
                    f"signal {signal.name!r}; rename one of them."
                )
            columns[signal.name] = signal.source_column
        if not isinstance(self.metadata, (list, tuple)):
            raise ValueError("The metadata must be a list of keys and values.")
        metadata = tuple(_metadata_entry(entry) for entry in self.metadata)
        if len(dict(metadata)) != len(metadata):
            raise ValueError("The metadata repeats a key.")
        object.__setattr__(self, "signals", signals)
        object.__setattr__(self, "metadata", metadata)

    @property
    def simulator(self):
        """The simulator that wrote the file, as its reader recognised it, or None. Nothing in such a file was measured,
        whatever its signals are labelled."""
        return dict(self.metadata).get("simulator")

    def signal(self, name) -> Signal:
        """The signal with this name; KeyError if there is none."""
        for signal in self.signals:
            if signal.name == name:
                return signal
        raise KeyError(name)

    def to_json(self) -> str:
        """The dataset as aerostudio.measured-data.v1 JSON, which dataset_from_json reads back unchanged."""
        return (
            json.dumps(
                {
                    "format": FORMAT,
                    "source_name": self.source_name,
                    "source_sha256": self.source_sha256,
                    "importer": self.importer,
                    "importer_version": self.importer_version,
                    "metadata": [
                        [key, list(value) if isinstance(value, tuple) else value]
                        for key, value in self.metadata
                    ],
                    "signals": [
                        {
                            field: list(getattr(signal, field))
                            if field in ("times_s", "values")
                            else getattr(signal, field)
                            for field in _FIELDS
                        }
                        for signal in self.signals
                    ],
                },
                ensure_ascii=False,
                allow_nan=False,
            )
            + "\n"
        )


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Measured-data JSON repeats a field.")
    return fields


def _refuse_constant(name):
    raise ValueError(f"Measured-data JSON holds {name}, which is not a finite number.")


def dataset_from_json(text) -> Dataset:
    """Read Dataset.to_json() output back, checking it as an import is checked."""
    try:
        payload = json.loads(
            text, object_pairs_hook=_unique_fields, parse_constant=_refuse_constant
        )
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("Choose a valid measured-data JSON file.") from error
    if not isinstance(payload, dict) or payload.get("format") != FORMAT:
        raise ValueError(f"This is not {FORMAT} JSON.")
    if set(payload) != set(_TOP):
        raise ValueError(f"Measured-data JSON needs exactly the fields {', '.join(_TOP)}.")
    signals = payload["signals"]
    if not isinstance(signals, list) or not all(
        isinstance(s, dict) and set(s) == set(_FIELDS) for s in signals
    ):
        raise ValueError(f"Each signal needs exactly the fields {', '.join(_FIELDS)}.")
    return Dataset(
        payload["source_name"],
        payload["source_sha256"],
        payload["importer"],
        payload["importer_version"],
        tuple(Signal(**signal) for signal in signals),
        payload["metadata"],
    )
