"""Completed search and uncertainty runs travel with an Aerodynamics experiment."""

import json
import unittest
from unittest.mock import patch

from aerostudio import aero_experiment as ex
from aerostudio import design_search, endurance, endurance_uncertainty, lab_api
from tests.test_aero_api import experiment, invoke


def completed(*, method=None):
    # Build independent fixtures in the format emitted by the desktop.
    body = experiment(run=False)
    controls, results = (body["data"][key] for key in ("controls", "results"))
    case = endurance.EnduranceCase()
    version = {} if method is None else {"version": method}
    band = endurance_uncertainty.run(case, 15.0, seed=3, draws=8, spread=0, **version)
    controls["endurance_band"] = {
        key: band.to_dict()[key] for key in ("version", "seed", "draws", "spread")
    }
    results["endurance_band"] = band.to_dict()
    spec = design_search.SearchSpec(
        axes=(design_search.SearchAxis("parallel_cells", 2, 3),),
        speed_m_s=15.0,
        designs=2,
        seed=7,
        **version,
        cell_mass_kg=controls["design_sweep"]["cell_mass_kg"],
        wing_mass_kg_per_m2=controls["design_sweep"]["wing_mass_kg_per_m2"],
    )
    controls["design_search"] = spec.to_dict()
    results["design_search"] = design_search.run_search(case, spec).to_dict()
    return json.loads(json.dumps(body, allow_nan=False))


class ExtensionTests(unittest.TestCase):
    def test_headless_recomputes_complete_search_and_band(self):
        body = completed()
        saved = body["data"]["results"]
        response = invoke("endurance", body)
        self.assertIn("endurance_band", response["verified"])
        self.assertEqual(response["endurance_band"], saved["endurance_band"])
        fresh = json.loads(lab_api.json_text(invoke("design_search", body)))
        self.assertEqual(fresh["design_search"], saved["design_search"])
        self.assertTrue(fresh["design_search"]["exhaustive"])
        self.assertEqual(fresh["design_search"]["tried"], 2)
        self.assertIn("design_search", fresh["verified"])
        self.assertEqual(invoke("flight_power", body)["status"], "no_log")

    def test_saved_methods_replay_independently_of_current_defaults(self):
        for version in (1, 2):
            with self.subTest(version=version):
                body = completed(method=version)
                expected = body["data"]["results"]
                for operation, key in (
                    ("endurance", "endurance_band"),
                    ("design_search", "design_search"),
                ):
                    actual = json.loads(lab_api.json_text(invoke(operation, body)))[key]
                    self.assertEqual(actual["version"], version)
                    self.assertEqual(actual, expected[key])
                self.assertEqual("starts" in expected["design_search"], version == 2)

    def test_old_saves_remain_optional_and_search_requires_a_saved_request(self):
        for version in (ex.V1, ex.FORMAT):
            body = experiment(version=version, run=False)
            self.assertNotIn("endurance_band", invoke("endurance", body))
            with self.assertRaisesRegex(ValueError, "saved design search"):
                invoke("design_search", body)

    def test_both_halves_of_each_extension_are_required(self):
        body = completed()
        for key in ("endurance_band", "design_search"):
            for group in ("controls", "results"):
                with self.subTest(key=key, group=group):
                    part = body["data"][group]
                    original = part.pop(key)
                    with self.assertRaisesRegex(ValueError, key):
                        invoke("endurance", body)
                    part[key] = original

    def test_edits_with_a_new_checksum_still_fail(self):
        body = completed()
        data = body["data"]
        band, search = data["controls"]["endurance_band"], data["controls"]["design_search"]
        for operation, target, key, value in (
            ("endurance", band, "draws", 10**8),
            ("endurance", band, "version", True),
            ("endurance", band, "seed", 22),
            ("endurance", data["results"]["endurance_band"], "accepted", 0),
            ("design_search", search, "cell_mass_kg", 0.099),
            ("design_search", search, "designs", 10**8),
            ("design_search", search, "unexpected", 0),
            ("design_search", data["results"]["design_search"], "tried", 1),
        ):
            with (
                self.subTest(key=key),
                patch.dict(target, {key: value}),
                self.assertRaises(ValueError),
            ):
                invoke(operation, body)
