"""The aircraft that the Sandbox offers, read from data/sandbox/fleet.json.

The file says for each aircraft what people see in the list, which control law flies it and where a flight may start.
Every corner of the start ranges was flown, so a start inside them holds its speed and, with engines, its height. The
flight models themselves come with JSBSim.
"""

import json
from dataclasses import fields
from functools import cache
from pathlib import Path

from .sandbox_types import KINDS, Craft, SandboxError

FLEET = Path(__file__).parent / "data" / "sandbox" / "fleet.json"


@cache
def fleet() -> tuple[Craft, ...]:
    """Every aircraft: the kinds in the order of KINDS, and inside a kind in the order of the file."""
    names = {field.name for field in fields(Craft)}
    found = []
    for entry in json.loads(FLEET.read_text(encoding="utf-8"))["aircraft"]:
        # JSON has lists, and a Craft holds tuples. The file also says what no Craft needs, such as not_to_be_sold.
        values = {name: value for name, value in entry.items() if name in names}
        for name in ("altitude_m", "speed_m_s"):
            values[name] = tuple(values[name])
        values["settings"] = tuple((name, value) for name, value in values["settings"])
        found.append(Craft(**values))
    return tuple(sorted(found, key=lambda craft: KINDS.index(craft.kind)))


def craft(key) -> Craft:
    """The aircraft with JSBSim's name for it."""
    for each in fleet():
        if each.key == key:
            return each
    raise SandboxError(f"The Sandbox has no aircraft called {key}.")
