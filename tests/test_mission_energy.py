"""Survey mission energy from the Electric endurance chain (roadmap item 7.3)."""

import csv
import io
import unittest
from dataclasses import replace
from math import cos, hypot, radians, sin, sqrt
from pathlib import Path

import numpy as np

from aerostudio import __version__, cell_profile, endurance, flight_battery, measured_import, survey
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
    def test_whole_flight_adds_legs_and_landing_reserve(self):
        design = desktop_design()
        result = fly_mission(EXAMPLE)
        flight = me.WholeFlight()
        energy = me.mission_energy(result, design, flight=flight)
        self.assertEqual([leg.kind for leg in energy.legs[:2]], ["Climb", "Way out"])
        self.assertEqual(
            [leg.kind for leg in energy.legs[-3:]], ["Way back", "Descent", "Landing reserve"]
        )
        self.assertEqual(
            [leg.leg_number for leg in energy.legs], list(range(1, len(energy.legs) + 1))
        )
        self.assertAlmostEqual(energy.total_time_s, sum(leg.time_s for leg in energy.legs))
        self.assertAlmostEqual(energy.required_energy_wh, sum(leg.energy_wh for leg in energy.legs))
        self.assertEqual(energy.legs[-1].time_s, 300.0)
        self.assertAlmostEqual(energy.legs[-1].energy_wh, energy.level_power_w * 300 / 3600)

    def test_whole_flight_climb_work_and_constant_wind_ways(self):
        design = desktop_design()
        for wind in ("Calm", "Steady crosswind"):
            result = fly_mission(replace(EXAMPLE, wind=wind))
            flight = me.WholeFlight(home_east_m=-4000, home_north_m=-1000, climb_mps=1.5)
            e = me.mission_energy(result, design, 3, flight=flight)
            climb, out = e.legs[:2]
            back, descent, reserve = e.legs[-3:]
            drag = endurance.drag(
                design.wing,
                15,
                design.parasite_drag_area_m2,
                design.section_polar,
                design.aircraft_polar,
            ).total_drag_n
            climb_s = EXAMPLE.height_above_ground_m / 1.5
            self.assertAlmostEqual(climb.time_s, climb_s)
            # The mechanical work divided by pack-to-propulsive efficiency equals battery work.
            propulsive = drag * 15 + design.wing.mass_kg * 9.80665 * 1.5
            power = me._flight_power(design, 15, 1.5, 0)[0]
            efficiency = propulsive / power
            expected = (
                design.wing.mass_kg * 9.80665 * EXAMPLE.height_above_ground_m + drag * 15 * climb_s
            ) / efficiency / 3600 + 3 * climb_s / 3600
            self.assertAlmostEqual(climb.energy_wh, expected, places=10)
            for leg in (out, back):
                if leg.time_s:
                    self.assertGreater(leg.ground_distance_m, 0)
                    self.assertAlmostEqual(leg.energy_wh, e.level_power_w * leg.time_s / 3600)
            if wind == "Calm":
                home = (flight.home_east_m, flight.home_north_m)
                distance = hypot(
                    home[0] - result.paths[0].points[0][0], home[1] - result.paths[0].points[0][1]
                )
                self.assertAlmostEqual(climb.ground_distance_m, sqrt(15**2 - 1.5**2) * climb_s)
                self.assertAlmostEqual(out.time_s, (distance - climb.ground_distance_m) / 15)
            self.assertAlmostEqual(reserve.energy_wh, e.level_power_w * 5 / 60)
            self.assertAlmostEqual(e.mean_power_w, e.required_energy_wh * 3600 / e.total_time_s)
            self.assertAlmostEqual(e.reserve_wh, e.usable_energy_wh - e.required_energy_wh)
            self.assertEqual(descent.kind, "Descent")

    def test_whole_flight_variable_wind_matches_fine_integration(self):
        for wind in ("Variable wind", "Sheared crosswind"):
            result = fly_mission(replace(EXAMPLE, wind=wind, line_heading_deg=37))
            flight = me.WholeFlight(home_east_m=-4000, home_north_m=-1000, climb_mps=1.5)
            e = me.mission_energy(result, desktop_design(), flight=flight)
            # Independent 0.02 s integration of the outbound way, from the first line backwards.
            psi = radians(37)
            ce, se = cos(psi), sin(psi)
            point = result.paths[0].points[0]
            home = (
                flight.home_east_m * ce - flight.home_north_m * se,
                flight.home_east_m * se + flight.home_north_m * ce,
            )
            distance = hypot(home[0] - point[0], home[1] - point[1])
            ue = ((home[0] - point[0]) * ce + (home[1] - point[1]) * se) / distance
            un = (-(home[0] - point[0]) * se + (home[1] - point[1]) * ce) / distance
            east0 = (point[0] - EXAMPLE.area_width_m / 2) * ce + (
                point[1] - EXAMPLE.area_length_m / 2
            ) * se
            t = d = 0.0
            for duration, horizontal in (
                (e.legs[1].time_s, 15),
                (e.legs[0].time_s, sqrt(15**2 - 1.5**2)),
            ):
                left = duration
                while left > 1e-8:
                    dt = min(0.02, left)
                    east, north = survey.wind_mps(wind, -t, east0 + d * ue)
                    cross, along = east * un - north * ue, -east * ue - north * un
                    d += (sqrt(horizontal**2 - cross**2) + along) * dt
                    t += dt
                    left -= dt
            self.assertAlmostEqual(d, distance, delta=0.15)

    def test_short_way_climbs_in_circles_and_reserve_can_run_out(self):
        result = fly_mission(EXAMPLE)
        p = result.paths[0].points[0]
        flight = me.WholeFlight(home_east_m=p[0], home_north_m=p[1], landing_reserve_min=0)
        e = me.mission_energy(result, desktop_design(), flight=flight)
        self.assertEqual(e.legs[1].time_s, 0)
        self.assertAlmostEqual(e.legs[0].ground_distance_m, sqrt(15**2 - 1) * 200)
        flight = replace(flight, landing_reserve_min=e.reserve_min + 2)
        e = me.mission_energy(result, desktop_design(), flight=flight)
        self.assertTrue(e.insufficient)
        self.assertIn("gets home", e.shortfall)
        self.assertIn("landing reserve", e.shortfall)

    def test_climb_limits_and_descent_power(self):
        design = desktop_design()
        for d, speed, rate, limit, allowed in (
            (design, 15, 1.7, "cells", 1.6),
            (design, 18, 1.4, "propeller data", 1.3),
            (replace(design, series_cells=3, parallel_cells=8), 15, 1.7, "motor voltage", 1.6),
        ):
            with self.subTest(limit=limit):
                with self.assertRaises(me.EnergyRefused) as caught:
                    me._whole_powers(d, speed, me.WholeFlight(climb_mps=rate), 0)
                self.assertIn(limit, str(caught.exception))
                self.assertIn(f"{allowed:.1f} m/s", str(caught.exception))
                me._whole_powers(d, speed, me.WholeFlight(climb_mps=allowed), 0)
        with self.assertRaisesRegex(me.EnergyRefused, "No climb rate"):
            me._whole_powers(design, 20.4, me.WholeFlight(climb_mps=0.1), 0)
        powered, glide = me._flight_power(design, 15, -0.5, 2)
        self.assertGreater(powered, 2)
        self.assertEqual(me._flight_power(design, 15, -1.1, 2)[0], 2)
        self.assertEqual(me._flight_power(design, 15, -1.1, 0)[0], 0)
        with self.assertRaisesRegex(me.EnergyRefused, "Glide at 1.1 m/s"):
            me._whole_powers(
                endurance.EnduranceCase(parallel_cells=6), 15, me.WholeFlight(descent_mps=0.9), 0
            )

    def test_a_battery_measured_in_flight_limits_the_climb_at_its_lowest_voltage(self):
        # endurance.chain() gives a battery measured in flight no cutoff: its motor has the lowest voltage of that
        # battery's discharge at the power. This design's motor needs 9.67 V for 1.7 m/s, more than three of the
        # chain's own cells give at their 3.20 V cutoff, so only the flight's battery can tell whether it climbs.
        curve = endurance.reference_cell_curve()
        design = replace(desktop_design(), series_cells=3, parallel_cells=8)
        self.assertEqual(me._flight_power(design, 15, 1.7, 0)[0][0], "motor voltage")
        for shift_v, climbs in ((0.3, True), (0.0, False)):
            battery = flight_battery.FlightBattery(
                "cell",
                "0" * 64,
                (1, 1),
                7200.0,
                curve.charge_ah,
                curve.voltage_v + shift_v,
                curve.current_a,
                endurance.CELL_RESISTANCE_OHM,
                (0.5, 4.0),
                0.0,
            )
            flown = replace(design, cell_profile=battery)
            with self.subTest(shift_v=shift_v):
                endurance.chain(flown, 15)
                power, _ = me._flight_power(flown, 15, 1.7, 0)
                if climbs:
                    self.assertIsInstance(power, float)
                else:
                    self.assertEqual(power[0], "motor voltage")
                    self.assertIn("that the pack holds at the end of the discharge", power[1])

    def test_whole_flight_off_has_identical_csv(self):
        result = fly_mission(EXAMPLE)
        design = desktop_design()
        self.assertEqual(
            me.energy_csv(me.mission_energy(result, design)),
            me.energy_csv(me.mission_energy(result, design, flight=None)),
        )
        e = me.mission_energy(result, design, flight=me.WholeFlight())
        rows = list(csv.DictReader(io.StringIO(me.energy_csv(e))))
        self.assertEqual(rows[0]["line_number"], "")
        self.assertEqual(rows[0]["vertical_rate_mps"], "1.0")
        self.assertEqual(rows[-2]["vertical_rate_mps"], "-1.0")
        self.assertEqual(rows[0]["flight_home_east_m"], "-5000.0")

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
