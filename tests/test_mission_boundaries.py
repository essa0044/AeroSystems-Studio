"""Regression cases for mission rejection, single passes and track alignment."""

import unittest
from dataclasses import replace
from unittest.mock import patch

import numpy as np

from aerostudio import endurance, mission_energy as energy, survey_mission as survey
from tests.test_mission_energy import EXAMPLE, desktop_design
from tests.test_survey_mission import position_log


class MissionBoundaries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.design = desktop_design()
        cls.one = survey.fly_mission(replace(EXAMPLE, area_width_m=100, wind="Calm"))

    def test_whole_flight_parameters_reject_invalid_geometry_or_reserve(self):
        for values in (
            {"landing_reserve_min": -1},
            {"descent_mps": 0},
            {"home_east_m": float("inf")},
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                energy.WholeFlight(**values)
        with self.assertRaisesRegex(ValueError, "whole-flight"):
            energy.mission_energy(self.one, self.design, flight={})
        with self.assertRaisesRegex(energy.EnergyRefused, "true airspeed"):
            energy._extra_legs(self.one, self.design, 10, energy.WholeFlight(climb_mps=10), 0)
        self.assertIs(energy._canonical(np.bool_(False)), False)

    def test_excess_drag_returns_the_original_reason(self):
        limits, reason = energy.flown_range(replace(self.design, parasite_drag_area_m2=0.2))
        self.assertIsNone(limits)
        self.assertNotEqual(reason, "")
        self.assertIn(reason, energy.describe_ranges(limits, reason))

    def test_wind_can_block_progress_or_leave_a_climb_over_home(self):
        with patch.object(energy.survey, "wind_mps", return_value=(0, 35)):
            with self.assertRaisesRegex(energy.EnergyRefused, "prevents progress"):
                energy._way(self.one, energy.WholeFlight(), 15, True)
        result = survey.fly_mission(replace(EXAMPLE, wind="Variable wind"))
        x, y = result.paths[0].points[0]
        flight = energy.WholeFlight(home_east_m=x + 1, home_north_m=y)
        duration, distance, level, level_time = energy._way(result, flight, 15, True)
        self.assertAlmostEqual(duration, EXAMPLE.height_above_ground_m / flight.climb_mps)
        self.assertGreater(distance, 1)
        self.assertEqual((level, level_time), (0, 0))

    def test_single_pass_needs_no_turn_power_and_exposes_a_truncated_curve(self):
        discharge = energy.discharge

        def short_curve(design, power):
            return replace(discharge(design, power), cutoff_reached=False)

        with patch.object(energy, "discharge", side_effect=short_curve):
            result = energy.mission_energy(self.one, self.design)
        self.assertEqual(len(result.legs), 1)
        self.assertTrue(any("where the data end" in w for w in result.warnings))
        with self.assertRaises(KeyError):
            result.row("Unmeasured")
        with patch.object(energy, "discharge", side_effect=[None, endurance.Refused("test curve")]):
            with self.assertRaisesRegex(energy.EnergyRefused, "mean battery power"):
                energy.mission_energy(self.one, self.design)

    def test_unsuitable_sampling_density_and_wind_bound(self):
        with patch.dict(survey.WIND_PEAK_EAST_MPS, {EXAMPLE.wind: EXAMPLE.airspeed_mps}):
            with self.assertRaisesRegex(ValueError, "not below"):
                survey.plan_mission(EXAMPLE)
        with patch.object(survey, "_cell_m", return_value=100):
            with self.assertRaisesRegex(ValueError, "too narrow"):
                survey.plan_mission(EXAMPLE)
        order, kind = survey._order(7, 3)
        self.assertEqual(sorted(order), list(range(7)))
        self.assertIn("racetrack", kind)
        self.assertTrue(all(abs(i - j) >= 3 for i, j in zip(order, order[1:])))

    def test_no_progress_times_out_and_a_zero_turn_does_not_move(self):
        plan = survey.plan_mission(replace(EXAMPLE, strategy="Wind correction"))
        frame = (1, 0, 0, (1, 0), (0, 1))
        with (
            patch.object(survey, "lane_velocity", return_value=(0, 0, 0, 0)),
            patch.object(survey, "STEP_S", 600),
        ):
            with self.assertRaisesRegex(ValueError, "could not finish"):
                survey._fly_line(plan, frame, 0, 0, 0)
        turn = replace(plan.turns[0], segments=(("arc", 1, 0),))
        result = survey._fly_turn(plan, turn, 0, (2, 3, 0), 5, lambda *args: (0, 0))
        self.assertEqual(result[:2], ((2, 3, 0), 5))
        self.assertEqual(result[-1], 0)
        self.assertEqual(survey._captured(plan, [], [], frame, 0), ((), None))

    def test_log_aligns_only_overlapping_position_timestamps(self):
        log = position_log([0, 1, 2, 3], [2, 4, 6, 8], [0, 2, 4, 6])
        east, north = log.signals
        north = replace(north, times_s=(0.5, 2.5), values=(1.0, 5.0))
        times, x, y, _ = survey.log_positions(replace(log, signals=(east, north)))
        np.testing.assert_array_equal(times, [1, 2])
        np.testing.assert_array_equal(x, [4, 6])
        np.testing.assert_allclose(y, [2, 4])
        self.assertFalse(survey._leads_across([0, 1, 2, 3]))
        with self.assertRaisesRegex(ValueError, "wrong number"):
            survey.read_legs_csv(",".join(survey.LEG_COLUMNS) + "\n1,2\n")

    def test_crosswise_segment_must_lie_in_the_capture_band(self):
        for along, count in ((10.0, 1), (-1e6, 0)):
            swaths = survey._log_swaths(
                self.one.plan, np.array([0.0, 5.0]), np.array([along, along]), [0], np.array([True])
            )
            self.assertEqual(len(swaths), count)
