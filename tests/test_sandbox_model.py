"""The private copy of an aircraft model that the Sandbox flies (aerostudio/sandbox_model.py)."""

import tempfile
import unittest
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree

from aerostudio.sandbox_fleet import craft
from aerostudio.sandbox_model import LB_PER_KG, Model, _fill_gaps, installed_root
from aerostudio.sandbox_types import SandboxError


class ModelTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_the_copy_opens_no_port_and_writes_no_file(self):
        for key, part in (("737", "input"), ("global5000", "output")):
            with self.subTest(key):
                installed = installed_root() / "aircraft" / key / f"{key}.xml"
                before = installed.read_bytes()
                self.assertIsNotNone(ElementTree.fromstring(before).find(part))
                # The copy normally goes away as soon as it is loaded.
                with mock.patch(
                    "aerostudio.sandbox_model.tempfile.TemporaryDirectory",
                    return_value=nullcontext(self.folder),
                ):
                    Model(craft(key))
                copy = ElementTree.parse(self.folder / key / f"{key}.xml").getroot()
                self.assertIsNone(copy.find("input"))
                self.assertIsNone(copy.find("output"))
                self.assertEqual(installed.read_bytes(), before)

    def test_a_load_changes_the_weight_and_not_the_balance(self):
        for key in ("c172p", "F450"):  # the F450 keeps its masses in a file of their own
            with self.subTest(key):
                model = Model(craft(key))
                fdm = model.fdm
                places = [f"inertia/cg-{axis}-in" for axis in "xyz"]
                fdm.run_ic()
                weight, before = fdm["inertia/weight-lbs"], [fdm[place] for place in places]
                for load_kg in (50.0, 0.0):
                    model.carry(load_kg)
                    fdm.run()
                    self.assertAlmostEqual(
                        fdm["inertia/weight-lbs"], weight + load_kg * LB_PER_KG, places=2
                    )
                    for place, there in zip(places, before):
                        self.assertAlmostEqual(fdm[place], there, places=2)

    def test_a_push_acts_at_the_centre_of_gravity(self):
        for key in ("c172p", "Concorde"):  # one without forces of this kind and one with its own
            with self.subTest(key):
                model = Model(craft(key))
                fdm = model.fdm
                names = [f"forces/fb{axis}-external-lbs" for axis in "xyz"]
                names += [f"moments/{axis}-external-lbsft" for axis in "lmn"]
                fdm.run_ic()
                before = [fdm[name] for name in names]
                model.push((100.0, 20.0, -50.0), (10.0, 20.0, 30.0))
                fdm.run()
                for name, was, more in zip(names, before, (100, 20, -50, 10, 20, 30)):
                    self.assertAlmostEqual(fdm[name] - was, more, places=3)

    def test_what_a_model_reads_and_jsbsim_lacks_is_zero(self):
        self.assertEqual(Model(craft("dr1")).fdm["/sim/model/pushback/position-norm"], 0.0)

    def test_any_other_refusal_of_jsbsim_is_passed_on(self):
        fdm = mock.MagicMock()
        fdm.run_ic.side_effect = RuntimeError("no such thing")
        with self.assertRaisesRegex(RuntimeError, "no such thing"):
            _fill_gaps(fdm)

    def test_a_model_that_does_not_load_gives_a_plain_message(self):
        home = self.folder / "aircraft" / "x"
        home.mkdir(parents=True)
        (home / "x.xml").write_text("<fdm_config><mass_balance/></fdm_config>", encoding="utf-8")
        broken = replace(craft("c172p"), key="x", name="Paper Dart", folder=self.folder)
        with self.assertRaisesRegex(SandboxError, "model of the Paper Dart could not be loaded"):
            Model(broken)


if __name__ == "__main__":
    unittest.main()
