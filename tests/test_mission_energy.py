"""Survey mission energy from the Electric endurance chain (roadmap item 7.3)."""

import csv
import io
import unittest
from dataclasses import replace
from math import cos, radians
from pathlib import Path

import numpy as np

from aerostudio import __version__, cell_profile, endurance, measured_import
from aerostudio import mission_energy as me
from aerostudio.survey_mission import (
    LEG_COLUMNS,
    MissionCase,
    MissionLeg,
    fly_mission,
    legs_csv,
    read_legs_csv,
)

MEASURED = Path(__file__).resolve().parents[1] / "examples" / "measured"


def desktop_design():
    """The design that the Aerodynamics workspace's Electric endurance chain gives by default: the measured APC 12×8
    preset at its own diameter, every other input at EnduranceCase's default (test_survey_panel checks the card)."""
    apc = endurance.apc_reference_propeller()
    return endurance.EnduranceCase(propeller=apc, propeller_diameter_m=apc.diameter_m)


def fitted_profile():
    datasets = [
        measured_import.read_csv(path.read_bytes(), path.name)
        for path in (MEASURED / f"cell-discharge-{amps}a.csv" for amps in (1, 2, 4))
    ]
    return cell_profile.fit_datasets(datasets, 3.0)


# The guide's worked examples (docs/survey-missions.md, "Energy from the Electric endurance chain").
EXAMPLE = MissionCase(airspeed_mps=15.0)
SHORT = MissionCase(
    airspeed_mps=15.0, area_width_m=2000.0, area_length_m=3000.0, height_above_ground_m=60.0
)


class MissionEnergyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.design = desktop_design()
        cls.result = fly_mission(EXAMPLE)
        cls.energy = me.mission_energy(cls.result, cls.design)

    def test_a_constant_speed_line_takes_its_power_times_its_duration(self):
        e = self.energy
        lines = [leg for leg in e.legs if leg.kind == "Line"]
        self.assertTrue(lines)
        for leg in lines:
            self.assertEqual(leg.bank_time_s, 0.0)
            self.assertAlmostEqual(leg.energy_wh, e.level_power_w * leg.time_s / 3600, places=12)
            self.assertAlmostEqual(leg.mean_power_w, e.level_power_w, places=9)

    def test_level_power_is_the_chains_pack_power_plus_the_auxiliary_load(self):
        pack = endurance.chain(self.design, 15.0).value("Pack power")
        self.assertAlmostEqual(self.energy.level_power_w, pack, places=12)
        loaded = me.mission_energy(self.result, self.design, 25.0)
        self.assertAlmostEqual(loaded.level_power_w, pack + 25.0, places=12)
        self.assertAlmostEqual(
            loaded.required_energy_wh - self.energy.required_energy_wh,
            25.0 * self.result.total_time_s / 3600,
            places=9,
        )
        self.assertEqual(loaded.row("Auxiliary load").basis, "assumed")
        self.assertEqual(loaded.row("Level power").value, loaded.level_power_w)

    def test_turn_power_is_the_chain_at_n_times_the_weight(self):
        n = 1 / cos(radians(EXAMPLE.max_bank_deg))
        self.assertAlmostEqual(self.energy.load_factor, n, places=12)
        wing = replace(self.design.wing, mass_kg=self.design.wing.mass_kg * n)
        pack = endurance.chain(replace(self.design, wing=wing), 15.0).value("Pack power")
        self.assertAlmostEqual(self.energy.turn_power_w, pack, places=12)
        self.assertGreater(self.energy.turn_power_w, self.energy.level_power_w)
        self.assertIn("n = 1.1547", self.energy.row("Turn power").source)

    def test_a_turn_leg_splits_into_its_bank_time_and_the_rest(self):
        e = self.energy
        turns = [(leg, flown) for leg, flown in zip(e.legs, self.result.legs) if leg.kind == "Turn"]
        self.assertTrue(turns)
        for leg, flown in turns:
            self.assertGreater(leg.bank_time_s, 0)
            self.assertLessEqual(leg.bank_time_s, leg.time_s + 1e-9)
            self.assertEqual(leg.bank_time_s, flown.bank_time_s)
            expected = e.turn_power_w * leg.bank_time_s + e.level_power_w * (
                leg.time_s - leg.bank_time_s
            )
            self.assertAlmostEqual(leg.energy_wh, expected / 3600, places=12)
        self.assertAlmostEqual(e.required_energy_wh, e.line_energy_wh + e.turn_energy_wh, places=9)
        self.assertAlmostEqual(e.legs[-1].cumulative_energy_wh, e.required_energy_wh, places=9)

    def test_the_assumed_turn_power_is_unchanged_by_the_bank_time(self):
        # The assumed source still prices the arc at the k_i law and the straight at cruise power.
        plan = self.result.plan
        for leg in self.result.legs:
            if leg.kind == "Turn":
                straight = leg.time_s - leg.bank_time_s
                expected = (
                    plan.turn_power_w * leg.bank_time_s + EXAMPLE.cruise_power_w * straight
                ) / 3600
                self.assertAlmostEqual(leg.energy_wh, expected, places=9)

    def test_the_guides_example(self):
        e = self.energy
        self.assertEqual(e.flown_range_mps, (11.5, 20.5))
        self.assertEqual(len(e.legs), 9)
        self.assertAlmostEqual(e.total_time_s / 60, 12.49, places=2)
        self.assertAlmostEqual(e.level_power_w, 60.09, places=2)
        self.assertAlmostEqual(e.turn_power_w, 67.04, places=2)
        self.assertAlmostEqual(e.required_energy_wh, 12.58, places=2)
        self.assertAlmostEqual(e.mean_power_w, 60.44, places=2)
        self.assertAlmostEqual(e.usable_energy_wh, 87.84, places=2)
        self.assertAlmostEqual(e.reserve_wh, 75.26, places=2)
        self.assertAlmostEqual(100 * e.reserve_fraction, 85.7, places=1)
        self.assertAlmostEqual(e.reserve_min, 75.1, places=1)
        self.assertFalse(e.insufficient)
        self.assertEqual(e.shortfall, "")
        self.assertEqual(e.row("Usable energy").basis, "measured")
        self.assertEqual(e.design_sha256[:12], me.design_fingerprint(self.design)[:12])
        self.assertAlmostEqual(e.line_energy_wh, 11.51, places=2)
        self.assertAlmostEqual(e.turn_energy_wh, 1.07, places=2)
        turns = [leg for leg in e.legs if leg.kind == "Turn"]
        self.assertAlmostEqual(sum(leg.bank_time_s for leg in turns), 37.7, places=1)
        self.assertAlmostEqual(sum(leg.time_s for leg in turns), 59.6, places=1)
        self.assertAlmostEqual(self.result.total_distance_m / 1000, 10.48, places=2)
        self.assertAlmostEqual(self.result.total_energy_wh, 125.7, places=1)  # the assumed 600 W
        self.assertAlmostEqual(self.design.wing.mass_kg * e.load_factor, 4.04, places=2)

    def test_the_default_missions_airspeed_is_refused_with_the_ranges(self):
        with self.assertRaises(me.EnergyRefused) as caught:
            me.mission_energy(fly_mission(MissionCase()), self.design)
        text = str(caught.exception)
        self.assertIn("25.0 m/s", text)
        self.assertIn("The design flies from 11.5 to 20.5 m/s", text)
        self.assertIn("the survey flies from 15 to 75 m/s", text)
        # A turn at the 30° bank limit flies from 12.5 to 20.0 m/s, so the speeds to set end at 20.0 m/s.
        self.assertIn(
            "in a turn at the 30° bank limit (n = 1.155) it flies from 12.5 to 20.0 m/s", text
        )
        self.assertIn("set the true airspeed between 15.0 and 20.0 m/s", text)
        self.assertIn("APC", text)  # the chain's own reason
        self.assertIsInstance(caught.exception, ValueError)

    def test_the_top_of_the_level_range_is_refused_for_the_turns(self):
        # Level flight reaches 20.5 m/s, but a 30° turn has no propeller operating point there.
        level = endurance.chain(self.design, 20.5)
        self.assertGreater(level.value("Pack power"), 0)
        with self.assertRaises(me.EnergyRefused) as caught:
            me.mission_energy(fly_mission(MissionCase(airspeed_mps=20.5)), self.design)
        text = str(caught.exception)
        self.assertIn("30° bank limit needs a lift of n = 1.155", text)
        self.assertIn("APC", text)  # the chain's own reason
        self.assertIn("set the true airspeed between 15.0 and 20.0 m/s", text)
        self.assertNotIn("higher airspeed", text)
        e = me.mission_energy(fly_mission(MissionCase(airspeed_mps=20.0)), self.design)
        self.assertFalse(e.insufficient)
        # Without turns, the level range alone is named.
        self.assertIn("between 15.0 and 20.5 m/s", me.describe_ranges((11.5, 20.5)))

    def test_ranges_that_do_not_overlap_say_so(self):
        self.assertIn("do not overlap", me.describe_ranges((6.0, 12.0)))
        self.assertIn(
            "do not overlap", me.describe_ranges((11.5, 20.5), "", (30, 1.155, (6.0, 12.0), ""))
        )
        self.assertIn(
            "flies at no airspeed: choose a smaller bank limit",
            me.describe_ranges((11.5, 20.5), "", (60, 2.0, None, "")),
        )
        self.assertIsNone(me.shared_range((6.0, 12.0)))
        self.assertEqual(me.shared_range((11.5, 20.5)), (15.0, 20.5))

    def test_a_mission_too_large_for_the_pack_is_flagged_and_names_the_leg(self):
        e = me.mission_energy(fly_mission(SHORT), self.design)
        self.assertTrue(e.insufficient)
        self.assertLess(e.reserve_wh, 0)
        leg = next(leg for leg in e.legs if leg.leg_number == e.shortfall_leg)
        self.assertGreater(leg.cumulative_energy_wh, e.usable_energy_wh)
        self.assertLessEqual(leg.cumulative_energy_wh - leg.energy_wh, e.usable_energy_wh)
        start = sum(other.time_s for other in e.legs if other.leg_number < leg.leg_number)
        self.assertTrue(start <= e.shortfall_time_s <= start + leg.time_s)
        self.assertIn(f"leg {leg.leg_number}", e.shortfall)
        self.assertIn(f"{e.shortfall_time_s / 60:.1f} min into the mission", e.shortfall)
        self.assertTrue(e.shortfall.startswith("Insufficient energy"))
        # The guide's second example.
        self.assertAlmostEqual(e.total_time_s / 60, 195.5, places=1)
        self.assertAlmostEqual(e.required_energy_wh, 196.5, places=1)
        self.assertAlmostEqual(e.usable_energy_wh, 87.8, places=1)
        self.assertEqual(e.shortfall_leg, 37)
        self.assertEqual(len(e.legs), 2 * 41 - 1)
        self.assertAlmostEqual(e.mean_power_w, 60.31, places=2)
        self.assertAlmostEqual(e.reserve_wh, -108.7, places=1)
        self.assertIn("leg 37 (line 37), 87.4 min into the mission", e.shortfall)
        self.assertAlmostEqual(e.shortfall_time_s / 60, 87.4, places=1)

    def test_usable_energy_is_the_batterys_discharge_at_the_mean_power(self):
        e = self.energy
        rw3 = endurance.constant_power_discharge(
            e.mean_power_w,
            self.design.series_cells,
            self.design.parallel_cells,
            endurance.reference_cell_curve(),
        )
        self.assertAlmostEqual(e.usable_energy_wh, rw3.pack_energy_wh, places=12)
        self.assertAlmostEqual(e.mean_power_w, e.required_energy_wh * 3600 / e.total_time_s)
        profile = fitted_profile()
        fitted = replace(self.design, cell_profile=profile)
        f = me.mission_energy(self.result, fitted)
        direct = endurance.profile_discharge(
            f.mean_power_w, fitted.series_cells, fitted.parallel_cells, profile
        )
        self.assertAlmostEqual(f.usable_energy_wh, direct.pack_energy_wh, places=12)
        self.assertNotAlmostEqual(f.usable_energy_wh, e.usable_energy_wh, places=3)
        self.assertEqual(
            f.row("Usable energy").basis, endurance.chain(fitted, 15.0).step("Endurance").basis
        )
        self.assertNotEqual(f.design_sha256, e.design_sha256)
        self.assertIn(profile.label, f.row("Usable energy").source)

    def test_the_auxiliary_load_must_be_a_finite_number_not_below_zero(self):
        for value in (-1.0, float("nan"), float("inf"), "5", True, np.float64("nan")):
            with self.subTest(value=value), self.assertRaises(ValueError) as caught:
                me.mission_energy(self.result, self.design, value)
            self.assertIn("auxiliary load", str(caught.exception))
            self.assertNotIsInstance(caught.exception, me.EnergyRefused)

    def test_a_numpy_auxiliary_load_is_a_number(self):
        for value in (np.float64(3.0), np.int64(3), 3):
            with self.subTest(value=value):
                e = me.mission_energy(self.result, self.design, value)
                self.assertEqual(e.auxiliary_power_w, 3.0)
                self.assertIsInstance(e.auxiliary_power_w, float)

    def test_an_auxiliary_load_beyond_the_cells_is_refused(self):
        with self.assertRaises(me.EnergyRefused) as caught:
            me.mission_energy(self.result, self.design, 200.0)
        self.assertIn("in level flight", str(caught.exception))
        self.assertIn("4.0 A", str(caught.exception))

    def test_a_turn_the_wing_cannot_hold_is_refused(self):
        steep = fly_mission(replace(EXAMPLE, max_bank_deg=60.0))
        with self.assertRaises(me.EnergyRefused) as caught:
            me.mission_energy(steep, self.design)
        text = str(caught.exception)
        self.assertIn("60° bank limit", text)
        self.assertIn("n = 2.000", text)
        self.assertIn("15.0 m/s", text)
        self.assertIn("wing data", text)  # the chain's reason
        # The speeds where both level flight and the 60° turns fly, and the smaller bank limit.
        self.assertIn(
            "in a turn at the 60° bank limit (n = 2.000) it flies from 16.0 to 18.5 m/s", text
        )
        self.assertIn("set the true airspeed between 16.0 and 18.5 m/s", text)
        self.assertIn("A smaller bank limit", text)

    def test_energy_csv_has_units_the_fingerprint_and_the_assumptions(self):
        e = self.energy
        rows = list(csv.DictReader(io.StringIO(me.energy_csv(e))))
        self.assertEqual(len(rows), len(e.legs))
        header = list(rows[0])
        self.assertEqual(tuple(header[: len(me.LEG_COLUMNS)]), me.LEG_COLUMNS)
        for name in (*me.LEG_COLUMNS[4:], "level_power_w", "turn_power_w", "usable_energy_wh"):
            self.assertRegex(name, r"_(s|m|w|wh|min|fraction|mps|deg)$")
        for name in ("reserve_wh", "reserve_fraction", "reserve_min", "auxiliary_power_w"):
            self.assertIn(name, header)
        first = rows[0]
        self.assertEqual(first["design_sha256"], e.design_sha256)
        self.assertEqual(len(first["design_sha256"]), 64)
        self.assertEqual(first["energy_version"], str(me.ENERGY_VERSION))
        self.assertEqual(first["studio_version"], __version__)
        self.assertEqual(first["power_source"], me.CHAIN_SOURCE)
        self.assertEqual(first["design_mass_kg"], "3.5")
        self.assertEqual(first["insufficient_energy"], "no")
        for assumption in me.ASSUMPTIONS:
            self.assertIn(assumption, first["assumptions"])
        self.assertEqual(first["usable_energy_basis"], "measured")
        self.assertAlmostEqual(float(rows[-1]["cumulative_energy_wh"]), e.required_energy_wh)
        self.assertEqual(float(first["energy_wh"]), e.legs[0].energy_wh)  # every digit kept

    def test_the_csv_names_the_sources_of_a_linked_design_and_its_load(self):
        source = "Rated power of the camera"
        e = me.mission_energy(
            self.result,
            self.design,
            4.0,
            auxiliary_source=source,
            provenance={"design_source": "A project", "equipment_mass_kg": 0.15},
        )
        row = e.row("Auxiliary load")
        self.assertEqual((row.value, row.basis, row.source), (4.0, "assumed", source))
        linked = list(csv.DictReader(io.StringIO(me.energy_csv(e))))
        for leg in linked:
            self.assertEqual(leg["auxiliary_load_source"], source)
            self.assertEqual(
                (leg["design_source"], leg["equipment_mass_kg"]), ("A project", "0.15")
            )
        # Without them the row, the columns and every number stay as they were.
        plain = me.mission_energy(self.result, self.design, 4.0)
        self.assertEqual(
            plain.row("Auxiliary load").source, "Entered by the user, constant over the mission"
        )
        rows = list(csv.DictReader(io.StringIO(me.energy_csv(plain))))
        self.assertEqual(set(linked[0]) - set(rows[0]), {"design_source", "equipment_mass_kg"})
        for leg, other in zip(rows, linked, strict=True):
            changed = {name for name in leg if leg[name] != other[name]}
            self.assertEqual(changed, {"auxiliary_load_source"})

    def test_the_fingerprint_follows_the_design(self):
        a = me.design_fingerprint(self.design)
        self.assertEqual(a, me.design_fingerprint(desktop_design()))
        # Canonical: an int and an equal float (a spin box's 0.0 altitude) give the same fingerprint.
        floats = replace(self.design, wing=replace(self.design.wing, altitude_m=0.0))
        ints = replace(self.design, wing=replace(self.design.wing, altitude_m=0))
        self.assertEqual(floats, ints)
        self.assertEqual(me.design_fingerprint(floats), me.design_fingerprint(ints))
        self.assertEqual(me.design_fingerprint(floats), a)
        numpy = replace(self.design, wing=replace(self.design.wing, mass_kg=np.float64(3.5)))
        self.assertEqual(me.design_fingerprint(numpy), a)
        self.assertNotEqual(a, me.design_fingerprint(replace(self.design, parallel_cells=4)))
        self.assertEqual(len(a), 64)

    def test_mission_legs_and_their_csv_are_unchanged(self):
        legs = self.result.legs
        turn = next(leg for leg in legs if leg.kind == "Turn")
        self.assertGreater(turn.bank_time_s, 0)
        self.assertEqual(turn, replace(turn, bank_time_s=0.0))  # not compared
        text = legs_csv(legs)
        self.assertEqual(text.splitlines()[0], ",".join(LEG_COLUMNS))
        self.assertEqual(read_legs_csv(text), legs)
        self.assertEqual(len(next(csv.reader(io.StringIO(text.splitlines()[1])))), len(LEG_COLUMNS))
        self.assertEqual(
            MissionLeg(1, "Line", 1, "000°", 0.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.1).bank_time_s, 0.0
        )

    def test_a_mission_needs_a_flown_result_and_a_design(self):
        with self.assertRaises(ValueError):
            me.mission_energy(EXAMPLE, self.design)
        with self.assertRaises(ValueError):
            me.mission_energy(self.result, EXAMPLE)


if __name__ == "__main__":
    unittest.main()
