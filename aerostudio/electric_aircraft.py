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
class Equipment:
    """One selected installation with the ratings that the project gives it now."""

    name: str
    mass_kg: float  # always carried
    power_w: float  # rated, drawn only while the installation is enabled
    enabled: bool

    def describe(self):
        state = "" if self.enabled else ", disconnected, so not drawn"
        return f"{self.name}: {self.mass_kg:.12g} kg, {self.power_w:.12g} W{state}"


@dataclass(frozen=True)
class Aircraft:
    """A design with its equipment. Only resolve() knows the equipment. A saved survey scenario keeps the totals, so
    saved_design and saved_load mark what was read from one."""

    design: endurance.EnduranceCase
    auxiliary_w: float
    origin: str
    project: str = ""
    captured_mass_kg: float | None = None  # without the equipment
    equipment: tuple[Equipment, ...] | None = None
    saved_design: bool = False
    saved_load: bool = False

    def sources(self):
        """Where the design and its load come from, as keyword arguments of mission_energy.mission_energy(). Empty
        for a design taken in the survey with a load that the user entered."""
        if self.equipment is not None:
            return {
                "auxiliary_source": self._equipment_load(),
                "provenance": {
                    "design_source": f"{SOURCE} of the project {self.project}, captured from {self.origin}",
                    "design_mass_without_equipment_kg": self.captured_mass_kg,
                    "equipment_mass_kg": self._equipment_mass_kg(),
                    "equipment": " | ".join(part.describe() for part in self.equipment)
                    or "None selected",
                },
            }
        found = {}
        if self.saved_load:
            found["auxiliary_source"] = (
                "Saved in the survey scenario, constant over the mission; the file does not record whether the user "
                "entered it or project equipment draws it"
            )
        if self.saved_design:
            found["provenance"] = {
                "design_source": f"Saved survey scenario, first captured from {self.origin}",
                "design_mass_without_equipment_kg": "",
                "equipment_mass_kg": "",
                "equipment": "Not recorded in the survey scenario. The design mass may include equipment.",
            }
        return found

    def _equipment_mass_kg(self):
        return fsum(part.mass_kg for part in self.equipment)

    def _equipment_load(self):
        if not self.equipment:
            return "No project equipment is selected, so no load is added"
        mass = f"the design mass includes {self._equipment_mass_kg():g} kg of selected equipment"
        drawn = ", ".join(
            f"{part.name} {part.power_w:g} W" for part in self.equipment if part.enabled
        )
        if not drawn:
            return f"The selected project equipment is disconnected, so it draws no power; {mass}"
        return f"Rated power of the project's enabled equipment, assumed on for the whole mission: {drawn}; {mass}"

    def summary(self):
        c = self.design
        return (
            f"{self.origin} · {c.wing.mass_kg:.3f} kg all-up · {c.motors} motor{'s' if c.motors != 1 else ''} · "
            f"{c.series_cells}S{c.parallel_cells}P · {self.auxiliary_w:g} W equipment."
        )


def _seal(data):
    return {**data, "sha256": ex.fingerprint(data)}


def _open(data, keys):
    if not isinstance(data, dict) or set(data) != {*keys.split(), "sha256"}:
        raise ValueError("The saved electric design is incomplete or has unknown fields.")
    body = data.copy()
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
    equipment = []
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
        equipment.append(Equipment(part.label, spec.mass_kg, spec.power_w, part.enabled))
    mass = base.wing.mass_kg + fsum(part.mass_kg for part in equipment)
    power = fsum(part.power_w for part in equipment if part.enabled)
    if mass > 100 or power > 10000:
        raise ValueError(
            "The shared design supports at most 100 kg and 10,000 W of equipment demand."
        )
    return Aircraft(
        replace(base, wing=replace(base.wing, mass_kg=mass)),
        power,
        data["origin"],
        project.name,
        base.wing.mass_kg,
        tuple(equipment),
    )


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
    return Aircraft(case, watts, data["origin"], saved_design=True, saved_load=True)
