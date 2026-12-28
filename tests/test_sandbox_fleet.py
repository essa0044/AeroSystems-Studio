"""The aircraft that the Sandbox offers (aerostudio/sandbox_fleet.py and data/sandbox/fleet.json)."""

import json
import unittest
from dataclasses import replace
from pathlib import Path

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
                self.assertIn(each.law, ("wing", "helicopter", "multirotor", "airship", "balloon"))
                self.assertIn(each.power, ("propeller", "jet", "electric", "none"))
                self.assertEqual(each.engines == 0, each.power == "none")
                self.assertTrue(each.credit)
                for least, most, usual in (each.altitude_m, each.speed_m_s):
                    self.assertTrue(0 <= least <= usual <= most)

    def test_the_new_trainer_and_model_glider_start_at_the_edges_of_their_ranges(self):
        self.assertTrue(craft("c172r").flaps)
        self.assertFalse(craft("minisgs").flaps)
        for key in ("c172r", "minisgs"):
            each = craft(key)
            for height in each.altitude_m[:2]:
                for speed in each.speed_m_s[:2]:
                    with self.subTest(key, height=height, speed=speed):
                        box = Sandbox(
                            each, replace(usual_setup(each), altitude_m=height, speed_m_s=speed)
                        )
                        state = box.advance(10)
                        self.assertFalse(box.over)
                        self.assertAlmostEqual(state.airspeed_m_s, speed, delta=1)
                        self.assertLess(abs(state.bank_deg), 2)

    def test_a_weather_balloon_rises_from_rest_and_drifts_with_the_wind(self):
        balloon = craft("weather-balloon")
        setup = usual_setup(balloon)
        with self.assertRaises(SandboxError):
            Sandbox(balloon, replace(setup, speed_m_s=1))
        box = Sandbox(balloon, replace(setup, wind_m_s=5, wind_from_deg=270))
        self.assertAlmostEqual(box.state.climb_m_s, 0)
        self.assertIsNone(box.pilot.hold_speed_m_s)
        self.assertIsNone(box.pilot.hold_heading_deg)
        airborne = box.advance(60)
        self.assertFalse(box.over)
        self.assertGreater(airborne.climb_m_s, 4)
        self.assertGreater(airborne.east_m, 260)
        self.assertLess(abs(airborne.north_m), 5)
        heavier = Sandbox(balloon, replace(setup, load_kg=0.5)).advance(60)
        self.assertTrue(0 < heavier.climb_m_s < airborne.climb_m_s)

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
        entries = json.loads(FLEET.read_text(encoding="utf-8"))["aircraft"]
        for entry in entries:
            with self.subTest(entry["key"]):
                stated = jsbsim_files.statement(entry["key"])
                self.assertEqual(entry["licence"], LICENCES[stated["licence"]])
                self.assertEqual(entry["not_to_be_sold"], stated["not_to_be_sold"])

        not_for_sale = sum(entry["not_to_be_sold"] for entry in entries)
        other_gpl = sum(
            entry["licence"].startswith("GPL-") and not entry["not_to_be_sold"] for entry in entries
        )
        docs = Path(__file__).resolve().parents[1] / "docs"
        summary = (
            f"Of the Sandbox's {len(entries)} aircraft models, {not_for_sale} have headers that say "
            f'"not to be sold", and {other_gpl} other model headers name the GPL.'
        )
        for document in ("next-steps.md", "knowledge-base/BOARD.md"):
            with self.subTest(document):
                self.assertIn(summary, (docs / document).read_text(encoding="utf-8"))

    def test_an_aircraft_is_found_by_its_key(self):
        concorde = craft("Concorde")
        self.assertEqual(concorde.name, "Concorde")
        self.assertEqual(concorde.settings, (("propulsion/fuel_freeze", 1),))
        self.assertIs(craft("Concorde"), concorde)
        with self.assertRaisesRegex(SandboxError, "no aircraft called Pegasus"):
            craft("Pegasus")


if __name__ == "__main__":
    unittest.main()
