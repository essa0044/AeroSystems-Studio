"""Link a captured Aerodynamics case to chosen project installations (7.5).

The base mass already carries propulsion and the flight battery. Only the selected
equipment is additional. The reference airframes and the electrical bus model are independent.
"""

from dataclasses import dataclass, replace
from math import fsum

from . import aero_codec, aero_experiment as ex, endurance, model

SOURCE = "Shared electric aircraft"
MAX_BYTES = 2_000_000


@dataclass(frozen=True)
class Aircraft:
    design: endurance.EnduranceCase
    auxiliary_w: float
    origin: str

    def summary(self):
        c = self.design
        return (
            f"{self.origin} · {c.wing.mass_kg:.3f} kg all-up · {c.motors} motor{'s' if c.motors != 1 else ''} · "
            f"{c.series_cells}S{c.parallel_cells}P · {self.auxiliary_w:g} W equipment."
        )


def _seal(data):
    return {**data, "sha256": ex.fingerprint(data)}


def _open(data, keys):
    body = ex.fields(data, keys + " sha256").copy()
    if body.pop("sha256") != ex.fingerprint(body):
        raise ValueError("The electric design checksum does not match.")
    case = aero_codec.decode(body["case"], endurance.EnduranceCase)
    if not 0 < case.wing.mass_kg <= 100:
        raise ValueError("The electric design needs a positive mass up to 100 kg.")
    return case


def record(design, equipment_ids, origin="Aerodynamics"):
    """Keep immutable model inputs, with live references to selected installations by ID."""
    body = _seal(
        {"case": aero_codec.encode(design), "equipment_ids": list(equipment_ids), "origin": origin}
    )
    unpack(body)
    return body


def unpack(data):
    case = _open(data, "case equipment_ids origin")
    names = data["equipment_ids"]
    if not isinstance(names, list) or len(names) > 500:
        raise ValueError("Invalid electric aircraft equipment list.")
    for name in names:
        model.check_name(name, "Electric aircraft equipment ID", 80)
    if len(set(names)) != len(names):
        raise ValueError("An installation was selected more than once.")
    model.check_name(data["origin"], "Design source", 160)
    return case


def compatible(part):
    return model.effective_spec(part).role not in ("source", "storage")


def resolve(project):
    """Read the latest ratings from the project. Removing a selected part cannot silently improve reserve."""
    data = project.electric_aircraft
    if data is None:
        raise ValueError("Choose Project → Shared electric aircraft… to capture a design.")
    base = unpack(data)
    installed = {part.id: part for part in project.components}
    masses = []
    demand = []
    for key in data["equipment_ids"]:
        part = installed.get(key)
        if part is None:
            raise ValueError(
                "Selected equipment was removed. Review Project → Shared electric aircraft… and apply the selection again."
            )
        if not compatible(part):
            raise ValueError(
                "The flight battery is already in the design. Project storage and sources cannot be linked."
            )
        spec = model.effective_spec(part)
        masses.append(spec.mass_kg)
        if part.enabled:
            demand.append(spec.power_w)
    mass = base.wing.mass_kg + fsum(masses)
    power = fsum(demand)
    if mass > 100 or power > 10000:
        raise ValueError(
            "The shared design supports at most 100 kg and 10,000 W of equipment demand."
        )
    return Aircraft(replace(base, wing=replace(base.wing, mass_kg=mass)), power, data["origin"])


def snapshot(aircraft):
    """Freeze mass and demand in a portable survey, without a live project dependency."""
    data = _seal(
        {
            "case": aero_codec.encode(aircraft.design),
            "auxiliary_w": aircraft.auxiliary_w,
            "origin": aircraft.origin,
        }
    )
    read_snapshot(data)
    return data


def read_snapshot(data):
    case = _open(data, "case auxiliary_w origin")
    watts = data["auxiliary_w"]
    if type(watts) not in (int, float) or not 0 <= watts <= 10000:
        raise ValueError("Invalid saved survey auxiliary power in W.")
    model.check_name(data["origin"], "Design source", 160)
    return Aircraft(case, watts, data["origin"])
