"""A private copy of a JSBSim aircraft with the handles that the Sandbox pulls.

JSBSim reads an aircraft from files and offers no way to add to it later. So the Sandbox copies the aircraft's folder
to a temporary one, changes the copy and loads that. The installed files stay as they are. The copy

- opens no network ports and writes no files: some models ask for that in their <input> and <output> parts,
- carries one more point mass, for a load, and
- feels one more force and moment at its centre of gravity, for more or less drag and thrust.
"""

import re
import shutil
import tempfile
from pathlib import Path
from xml.etree import ElementTree

from .sandbox_types import SandboxError

LB_PER_KG = 1 / 0.45359237
FT_PER_M = 1 / 0.3048
KT_PER_M_S = 3600 / 1852
AXES = ("x", "y", "z")
PUSH = "external_reactions/sandbox"  # a force in body axes, in pounds
TURN = "external_reactions/sandbox-turn"  # a moment about them, in pound-feet


def installed_root():
    """The folder of the installed jsbsim package, with aircraft/, engine/ and systems/."""
    import jsbsim

    return Path(jsbsim.__file__).resolve().parent


def _add_load(folder, root):
    """Add an empty point mass and return its number. The masses can sit in a file of their own."""
    masses = root.find("mass_balance")
    path = None
    if masses.get("file"):
        path = folder / masses.get("file")
        tree = ElementTree.parse(path)
        masses = tree.getroot()
    number = len(masses.findall("pointmass"))
    load = ElementTree.SubElement(masses, "pointmass", name="Sandbox load")
    ElementTree.SubElement(load, "weight", unit="LBS").text = "0"
    place = ElementTree.SubElement(load, "location", unit="IN")
    for axis in AXES:
        ElementTree.SubElement(place, axis).text = "0"
    if path is not None:
        tree.write(path)
    return number


def _add_push(root):
    """Add a force and a moment. Their directions are zero, and the Sandbox writes the components into them."""
    extra = root.find("external_reactions")
    if extra is None:
        extra = ElementTree.SubElement(root, "external_reactions")
    force = ElementTree.SubElement(extra, "force", name="sandbox", frame="BODY")
    place = ElementTree.SubElement(force, "location", unit="IN")
    moment = ElementTree.SubElement(extra, "moment", name="sandbox-turn", frame="BODY")
    for part in (place, *(ElementTree.SubElement(node, "direction") for node in (force, moment))):
        for axis in AXES:
            ElementTree.SubElement(part, axis).text = "0"


def _fill_gaps(fdm):
    """Give a value of zero to what a model reads and JSBSim does not have, such as FlightGear's own properties."""
    fdm["ic/h-sl-ft"], fdm["ic/vc-kts"] = 10_000.0, 150.0
    while True:
        try:
            fdm.run_ic()
            return
        except RuntimeError as error:
            missing = re.search(r"property (\S+) does not exist", str(error))
            if missing is None:
                raise
            fdm[missing[1]] = 0.0
            fdm.resume_integration()  # the refusal has left it paused


class Model:
    """A loaded aircraft: JSBSim's executive and the handles of the copy."""

    def __init__(self, craft):
        import jsbsim

        source = craft.folder or installed_root()
        with tempfile.TemporaryDirectory(prefix="aerostudio-sandbox-") as directory:
            folder = Path(directory) / craft.key
            shutil.copytree(source / "aircraft" / craft.key, folder)
            path = folder / f"{craft.key}.xml"
            tree = ElementTree.parse(path)
            root = tree.getroot()
            for part in root.findall("input") + root.findall("output"):
                root.remove(part)
            load = _add_load(folder, root)
            _add_push(root)
            tree.write(path)
            fdm = self.fdm = jsbsim.FGFDMExec(str(source))
            fdm.set_debug_level(0)
            engines, systems = source / "engine", source / "systems"
            if not fdm.load_model_with_paths(
                craft.key, str(directory), str(engines), str(systems), True
            ):
                raise SandboxError(f"The flight model of the {craft.name} could not be loaded.")
        fdm.disable_output()
        _fill_gaps(fdm)
        self.weight = f"inertia/pointmass-weight-lbs[{load}]"
        self.places = [f"inertia/pointmass-location-{axis}-inches[{load}]" for axis in "XYZ"]
        fdm[f"{PUSH}/magnitude"] = 1.0
        fdm[f"{TURN}/magnitude-lbsft"] = 1.0

    def push(self, force_lbf, moment_lbf_ft):
        """Add a force at the centre of gravity and a moment, in body axes, until the next call."""
        fdm = self.fdm
        for axis, about, force, moment in zip(AXES, "lmn", force_lbf, moment_lbf_ft):
            fdm[f"{PUSH}/location-{axis}-in"] = fdm[f"inertia/cg-{axis}-in"]
            fdm[f"{PUSH}/{axis}"] = force
            fdm[f"{TURN}/{about}"] = moment

    def carry(self, mass_kg):
        """Put a load at the centre of gravity, so that it changes the weight and not the balance."""
        fdm = self.fdm
        fdm[self.weight] = 0.0
        for place, axis in zip(self.places, AXES):
            fdm[place] = fdm[f"inertia/cg-{axis}-in"]
        fdm[self.weight] = mass_kg * LB_PER_KG
