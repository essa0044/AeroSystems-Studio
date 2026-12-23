"""Which files of the installed jsbsim package an aircraft needs, and what their headers say.

The Windows package carries only these files (tools/windows/studio.spec), and the notices page
repeats their licences and authors. No Qt: the spec imports this module while it builds.
"""

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import jsbsim

FLEET = Path(__file__).parent / "data" / "sandbox" / "fleet.json"
TRAINER = ("J3Cub", "c172p")  # Trainer flight needs them whatever the Sandbox lists

_LATER = r" as published by the Free Software Foundation; either version ([\d.]+) of the License"
# A comment that says which version counts for more than a <license> element that says only "GPL".
_STATED = (
    ("LGPL", "GNU Lesser General Public License" + _LATER),
    ("GPL", "GNU General Public License" + _LATER),
    ("LGPL", r"licensed under the LGPL license (?:version |v)([\d.]+) or later"),
    ("GPL", r"licensed under the GPL license (?:version |v)([\d.]+) or later"),
)


def root():
    return Path(jsbsim.__file__).parent


def packaged(fleet=FLEET):
    """The keys of every aircraft that the Windows package carries."""
    listed = json.loads(Path(fleet).read_text(encoding="utf-8"))["aircraft"]
    return sorted({*(entry["key"] for entry in listed), *TRAINER})


def needed(key):
    """Every file that JSBSim opens to load the aircraft, relative to root(), sorted."""
    base = root()
    home = base / "aircraft" / key
    queue = [home / f"{key}.xml"]
    found = set(queue)
    while queue:
        for element in ET.parse(queue.pop()).iter():
            name = element.get("file")
            if name is None:
                continue
            # JSBSim's own search order: the aircraft's folder first, then the shared one.
            if element.tag in ("engine", "thruster"):
                folders = (home / "Engines", base / "engine")
            else:
                folders = (home, home / "Systems", base / "systems")
            path = _find(folders, name if name.endswith(".xml") else f"{name}.xml")
            if path not in found:
                found.add(path)
                queue.append(path)
    return sorted(path.relative_to(base).as_posix() for path in found)


def _find(folders, name):
    for folder in folders:
        if (folder / name).is_file():
            return folder / name
    raise FileNotFoundError(f"JSBSim's {name} is in none of {', '.join(map(str, folders))}")


def statement(key):
    """What the headers of the aircraft's files state, for the notices.

    "licence" is None where a file names none. "not_to_be_sold" repeats that sentence of a model's
    header. "parts" lists the other files that name a licence or an author.
    """
    main = f"aircraft/{key}/{key}.xml"
    parts = [{"file": name, **_header(root() / name)} for name in needed(key) if name != main]
    text = _words(root() / main)
    return {
        "key": key,
        **_header(root() / main),
        "not_to_be_sold": "not to be sold" in text,
        "parts": [part for part in parts if part["licence"] or part["authors"]],
    }


def _words(path):
    return " ".join(path.read_text(encoding="utf-8", errors="replace").split())


def _header(path):
    return {"licence": _licence(path), "authors": _authors(path)}


def _licence(path):
    text = _words(path)
    for family, pattern in _STATED:
        if match := re.search(pattern, text):
            return f"{family} {match[1]} or later"
    element = ET.parse(path).find("fileheader/license")
    if element is None:
        return None
    name = element.get("licenseName") or element.findtext("licenseName")
    if name == "GPL v2+":
        return "GPL 2 or later"
    return "GPL, no version given" if name.startswith("GPL") else name


def _authors(path):
    """The names as the file gives them, without e-mail addresses."""
    names = [element.text or "" for element in ET.parse(path).findall("fileheader/author")]
    text = path.read_text(encoding="utf-8", errors="replace")
    if not any(name.strip() for name in names):
        names = re.findall(r"^\s*Author:[ \t]*(.*)$", text, re.MULTILINE)
    names += re.findall(r"Copyright \(C\)[\d\s,-]+([^\d\s(][^(\n]*)", text)
    cleaned = (re.sub(r",?\s*\S+@\S+", "", " ".join(name.split())) for name in names)
    return list(dict.fromkeys(name for name in cleaned if name))
