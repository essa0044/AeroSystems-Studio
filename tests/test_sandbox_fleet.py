"""The aircraft that the Sandbox offers (aerostudio/sandbox_fleet.py and data/sandbox/fleet.json)."""

import json
import unittest

from aerostudio import jsbsim_files
from aerostudio.sandbox import Sandbox, usual_setup
from aerostudio.sandbox_fleet import FLEET, craft, fleet
from aerostudio.sandbox_model import installed_root
from aerostudio.sandbox_types import KINDS, SandboxError

LICENCES = {
    None: "",
    "GPL, no version given": "GPL-1.0-or-later",
    "GPL 2 or later": "GPL-2.0-or-later",
}


class FleetTests(unittest.TestCase):
    def test_the_kinds_come_in_their_order_with_the_best_known_first(self):
        kinds = [each.kind for each in fleet()]
        self.assertEqual(kinds, sorted(kinds, key=KINDS.index))
        self.assertEqual(fleet()[0].key, "c172p")
        for kind, key in (("Airliners", "A320"), ("Fast jets", "f16")):
            self.assertEqual(next(each.key for each in fleet() if each.kind == kind), key)

    def test_every_entry_is_complete(self):
        keys = [each.key for each in fleet()]
        self.assertEqual(len(keys), len(set(keys)))
        for each in fleet():
            with self.subTest(each.key):
                self.assertTrue((installed_root() / "aircraft" / each.key).is_dir())
                self.assertIn(each.law, ("wing", "helicopter", "multirotor", "airship"))
                self.assertIn(each.power, ("propeller", "jet", "electric", "none"))
                self.assertEqual(each.engines == 0, each.power == "none")
                self.assertTrue(each.credit)
                for least, most, usual in (each.altitude_m, each.speed_m_s):
                    self.assertTrue(0 <= least <= usual <= most)

    def test_every_engine_runs_after_the_start(self):
        """With one too many in the file, the page would always offer to start it. test_sandbox_wing has the others."""
        for each in fleet():
            if each.law != "wing":
                with self.subTest(each.key):
                    state = Sandbox(each, usual_setup(each)).advance(5)
                    self.assertEqual(state.engines, (True,) * each.engines)

    def test_the_texts_fit_their_places(self):
        limitations = {
            "c172p": "climb",
            "B747": "climb",
            "MD11": "climb",
            "A4": "top speed",
            "dr1": "top speed",
            "c182": "descending bank",
            "F4N": "steeply",
        }
        for key, limitation in limitations.items():
            with self.subTest(key):
                self.assertIn(limitation, craft(key).note.lower())
        for each in fleet():
            with self.subTest(each.key):
                self.assertTrue(0 < len(each.about) <= 90)
                self.assertTrue(0 < len(each.note) <= 160)
                self.assertNotIn("!", each.about + each.note)

    def test_the_terms_are_those_that_the_models_state(self):
        for entry in json.loads(FLEET.read_text(encoding="utf-8"))["aircraft"]:
            with self.subTest(entry["key"]):
                stated = jsbsim_files.statement(entry["key"])
                self.assertEqual(entry["licence"], LICENCES[stated["licence"]])
                self.assertEqual(entry["not_to_be_sold"], stated["not_to_be_sold"])

    def test_an_aircraft_is_found_by_its_key(self):
        concorde = craft("Concorde")
        self.assertEqual(concorde.name, "Concorde")
        self.assertEqual(concorde.settings, (("propulsion/fuel_freeze", 1),))
        self.assertIs(craft("Concorde"), concorde)
        with self.assertRaisesRegex(SandboxError, "no aircraft called Pegasus"):
            craft("Pegasus")


if __name__ == "__main__":
    unittest.main()
