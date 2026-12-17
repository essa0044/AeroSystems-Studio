"""Offline records of the quantities used by the shared aircraft systems model."""

import json
from dataclasses import dataclass
from importlib.resources import files


@dataclass(frozen=True)
class Spec:
    name: str
    category: str
    mass_kg: float
    station_m: float
    power_w: float = 0.0
    supply_w: float = 0.0
    capacity_wh: float = 0.0
    battery_limit_w: float = 0.0
    heat_fraction: float = 0.0
    cooling_w_k: float = 0.0
    role: str = "load"
    connected_by_default: bool = True
    catalogue_id: str | None = None


@dataclass(frozen=True)
class FieldSource:
    value: float
    unit: str
    status: str
    note: str
    url: str


@dataclass(frozen=True)
class EntrySource:
    title: str
    url: str
    description: str
    fields: dict[str, FieldSource]


# How each catalogue value was obtained. Manufacturer and derived values cite a source; the loader
# marks fields a record omits as "not applicable". Any other status is a typo that would skip that rule.
EVIDENCE_STATUSES = ("manufacturer", "derived", "assumed", "synthetic")
UNITS = {
    "mass_kg": "kg",
    "station_m": "m",
    "power_w": "W",
    "supply_w": "W",
    "capacity_wh": "Wh",
    "battery_limit_w": "W",
    "heat_fraction": "fraction",
    "cooling_w_k": "W/K",
}


def _assemble(record, sources):
    family = record["source"]
    title, url = sources[family]
    fields = {}
    for key, unit in UNITS.items():
        if key in record["fields"]:
            value, status, note, *reference = record["fields"][key]
            if status not in EVIDENCE_STATUSES:
                raise ValueError(
                    f"Catalogue entry {record['id']}: unknown evidence status {status!r} for {key}"
                )
            source_url = sources[reference[0]][1] if reference else url
            if not reference and status in ("assumed", "synthetic", "not applicable"):
                source_url = ""
        else:
            value, status, note, source_url = (
                0.0,
                "not applicable",
                "This model has no such function.",
                "",
            )
        fields[key] = FieldSource(value, unit, status, note, source_url)
    spec = Spec(
        record["name"],
        record["category"],
        role=record["role"],
        catalogue_id=record["id"],
        connected_by_default=record.get("connected_by_default", True),
        **{key: item.value for key, item in fields.items()},
    )
    return spec, EntrySource(title, url, record["description"], fields)


def _load():
    data = json.loads(
        files(__package__).joinpath("data", "equipment.json").read_text(encoding="utf-8")
    )
    catalogue, attribution = {}, {}
    for record in data["entries"]:
        key = record["id"]
        if key in catalogue:
            raise ValueError(f"Duplicate catalogue ID: {key}")
        catalogue[key], attribution[key] = _assemble(record, data["sources"])
    return catalogue, attribution


CATALOG, _SOURCES = _load()


def provenance(kind: str) -> EntrySource:
    """Return original field values and their evidence, before instance overrides."""
    return _SOURCES[kind]
