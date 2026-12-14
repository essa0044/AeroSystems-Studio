import csv
import io
import unittest
from dataclasses import replace
from math import cos, hypot, radians, tan

from aerostudio import survey
from aerostudio.survey_mission import (
    G_MPS2,
    LEG_COLUMNS,
    MissionCase,
    fly_mission,
    footprint_width_m,
    legs_csv,
    plan_mission,
    read_legs_csv,
    turn_power_w,
    turn_radius_m,
)

# Five lines 121 m apart under a 171 m turn diameter: a skip-2 pattern that stays quick to fly.
CASE = MissionCase(area_width_m=600.0, area_length_m=400.0, line_heading_deg=0.0, height_above_ground_m=150.0,
                   cross_track_fov_deg=60.0, sidelap_percent=30.0, airspeed_mps=22.0, max_bank_deg=30.0,
                   wind="Calm", strategy="Line tracking", cruise_power_w=500.0, induced_drag_fraction=0.4)


def circumradius(a, b, c):
    ab, bc, ca = hypot(b[0] - a[0], b[1] - a[1]), hypot(c[0] - b[0], c[1] - b[1]), hypot(a[0] - c[0], a[1] - c[1])
    area2 = abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
    return float("inf") if area2 < 1e-9 else ab * bc * ca / (2 * area2)


class MissionPlanTests(unittest.TestCase):
    def test_turn_radius_and_footprint_follow_the_formulas(self):
        for speed, bank in ((22.0, 30.0), (35.0, 45.0), (15.0, 10.0)):
            self.assertAlmostEqual(turn_radius_m(speed, bank), speed ** 2 / (G_MPS2 * tan(radians(bank))), 9)
        plan = plan_mission(CASE)
        self.assertAlmostEqual(plan.turn_radius_m, 22.0 ** 2 / (G_MPS2 * tan(radians(30.0))), 9)
        self.assertAlmostEqual(plan.footprint_m, 2 * 150.0 * tan(radians(30.0)), 9)
        self.assertAlmostEqual(footprint_width_m(150.0, 60.0), plan.footprint_m, 12)
        self.assertAlmostEqual(plan.spacing_m, plan.footprint_m * 0.7, 9)
        n = 1 / cos(radians(30.0))
        self.assertAlmostEqual(plan.turn_power_w, 500.0 * (1 + 0.4 * (n * n - 1)), 9)
        self.assertAlmostEqual(turn_power_w(500.0, 0.4, 30.0), plan.turn_power_w, 12)

    def test_lines_cover_the_whole_width(self):
        for width in (90.0, 600.0, 1234.5):
            plan = plan_mission(replace(CASE, area_width_m=width))
            across = sorted(line.across_m for line in plan.lines)
            self.assertLessEqual(across[0] - plan.footprint_m / 2, 1e-9)
            self.assertGreaterEqual(across[-1] + plan.footprint_m / 2, width - 1e-9)
            for a, b in zip(across, across[1:]):
                self.assertAlmostEqual(b - a, plan.spacing_m, 9)

    def test_spacing_below_two_radii_skips_lines_and_no_turn_is_tighter_than_the_radius(self):
        plan = plan_mission(CASE)
        self.assertLess(plan.spacing_m, 2 * plan.turn_radius_m)
        self.assertEqual(plan.skip, 2)
        self.assertEqual([line.number for line in plan.lines], [1, 3, 5, 2, 4])
        for turn in plan.turns:
            self.assertGreaterEqual(turn.span_m, 2 * plan.turn_radius_m - 1e-9)
            self.assertEqual(turn.kind, "U-turn")
            self.assertGreaterEqual(turn.radius_m, plan.turn_radius_m)
        result = fly_mission(CASE)
        turns = [path for path in result.paths if path.kind == "Turn"]
        self.assertEqual(len(turns), 4)
        for path in turns:
            points = path.points
            tightest = min(circumradius(*points[i:i + 3]) for i in range(len(points) - 2))
            self.assertGreaterEqual(tightest, plan.turn_radius_m * (1 - 1e-6))
        # Wider spacing than 2R flies the lines in order.
        wide = plan_mission(replace(CASE, sidelap_percent=0.0, max_bank_deg=60.0))
        self.assertEqual(wide.skip, 1)
        self.assertEqual([line.number for line in wide.lines], list(range(1, len(wide.lines) + 1)))

    def test_too_few_lines_to_skip_use_bulb_turns_of_the_same_radius(self):
        case = replace(CASE, area_width_m=300.0)
        plan = plan_mission(case)
        self.assertEqual([turn.kind for turn in plan.turns], ["Bulb turn"] * (len(plan.lines) - 1))
        result = fly_mission(case)
        self.assertEqual(result.coverage.coverage_percent, 100.0)
        for path in result.paths:
            if path.kind == "Turn":
                tightest = min(circumradius(*path.points[i:i + 3]) for i in range(len(path.points) - 2))
                self.assertGreaterEqual(tightest, plan.turn_radius_m * (1 - 1e-6))

    def test_bad_inputs_are_refused_with_plain_messages(self):
        for change, words in (
            ({"sidelap_percent": 100.0}, "Sidelap"),
            ({"sidelap_percent": -1.0}, "Sidelap"),
            ({"max_bank_deg": 80.0}, "bank"),
            ({"airspeed_mps": "fast"}, "airspeed"),
            ({"area_width_m": float("nan")}, "width"),
            ({"wind": "Gale"}, "wind"),
            ({"strategy": "Autopilot"}, "strategy"),
            ({"induced_drag_fraction": 1.5}, "induced"),
            ({"cruise_power_w": 0.0}, "power"),
            ({"line_heading_deg": 360.0}, "heading"),
            ({"height_above_ground_m": 20.0, "area_width_m": 2000.0, "sidelap_percent": 80.0}, "lines"),
        ):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, words):
                plan_mission(replace(CASE, **change))
        with self.assertRaisesRegex(ValueError, "mission"):
            plan_mission("not a case")


class MissionFlightTests(unittest.TestCase):
    def test_calm_air_covers_everything_for_any_sidelap(self):
        for sidelap, heading, strategy in ((0.0, 0.0, "Heading hold"), (30.0, 37.0, "Line tracking"),
                                           (0.0, 210.0, "Wind correction")):
            with self.subTest(sidelap=sidelap, heading=heading):
                result = fly_mission(replace(CASE, sidelap_percent=sidelap, line_heading_deg=heading,
                                             strategy=strategy))
                coverage = result.coverage
                self.assertEqual(coverage.coverage_percent, 100.0)
                self.assertEqual(coverage.gap_area_m2, 0.0)
                self.assertEqual(coverage.largest_gap_m2, 0.0)
                self.assertAlmostEqual(coverage.sidelap_min_percent, sidelap, 6)
                self.assertAlmostEqual(coverage.sidelap_mean_percent, sidelap, 6)
                self.assertLessEqual(coverage.cell_across_m, min(1.0, result.plan.footprint_m / 20))
                self.assertLessEqual(coverage.cell_along_m, min(1.0, result.plan.footprint_m / 20))

    def test_steady_crosswind_line_tracking_keeps_coverage_and_heading_hold_opens_gaps(self):
        windy = replace(CASE, wind="Steady crosswind")
        tracked = fly_mission(windy).coverage
        self.assertEqual(tracked.coverage_percent, 100.0)
        self.assertEqual(tracked.gap_area_m2, 0.0)
        held = fly_mission(replace(windy, strategy="Heading hold")).coverage
        self.assertLess(held.coverage_percent, 90.0)
        self.assertGreater(held.largest_gap_m2, 1000.0)
        self.assertGreaterEqual(held.gap_area_m2, held.largest_gap_m2)
        self.assertLess(held.sidelap_min_percent, 0.0)

    def test_head_and_tailwind_leg_times(self):
        # One line along the 6 m/s eastward wind: 090 deg has it behind, 270 deg ahead.
        for heading, ground_speed in ((90.0, 28.0), (270.0, 16.0)):
            with self.subTest(heading=heading):
                case = replace(CASE, area_width_m=100.0, line_heading_deg=heading, wind="Steady crosswind",
                               strategy="Heading hold")
                result = fly_mission(case)
                (leg,) = result.legs
                expected = result.plan.line_length_m / ground_speed
                self.assertLess(abs(leg.time_s - expected) / expected, 0.005)
                self.assertLess(abs(leg.ground_speed_mps - ground_speed) / ground_speed, 0.005)
                self.assertEqual(leg.direction, f"{heading:03.0f}°")
        # Every line of a multi-line mission alternates between the two ground speeds.
        result = fly_mission(replace(CASE, line_heading_deg=90.0, wind="Steady crosswind", strategy="Heading hold"))
        speeds = [leg.ground_speed_mps for leg in result.legs if leg.kind == "Line"]
        for speed, expected in zip(speeds, (28.0, 16.0) * 3):
            self.assertLess(abs(speed - expected) / expected, 0.005)

    def test_energy_is_time_times_power_and_totals_add_up(self):
        result = fly_mission(replace(CASE, wind="Variable wind"))
        plan = result.plan
        lines = [leg for leg in result.legs if leg.kind == "Line"]
        turns = [leg for leg in result.legs if leg.kind == "Turn"]
        self.assertEqual((len(lines), len(turns)), (5, 4))
        self.assertEqual([leg.kind for leg in result.legs], ["Line", "Turn"] * 4 + ["Line"])
        for leg in lines:
            self.assertAlmostEqual(leg.energy_wh, leg.time_s * 500.0 / 3600, 9)
            self.assertEqual(leg.mean_power_w, 500.0)
        for leg in turns:
            self.assertGreater(leg.mean_power_w, 500.0)
            self.assertLessEqual(leg.mean_power_w, plan.turn_power_w + 1e-9)
            self.assertAlmostEqual(leg.energy_wh, leg.time_s * leg.mean_power_w / 3600, 9)
        self.assertAlmostEqual(result.total_energy_wh, sum(leg.energy_wh for leg in result.legs), 9)
        self.assertAlmostEqual(result.total_energy_wh, result.line_energy_wh + result.turn_energy_wh, 9)
        self.assertAlmostEqual(result.total_time_s, sum(leg.time_s for leg in result.legs), 9)
        self.assertAlmostEqual(result.total_distance_m, sum(leg.ground_distance_m for leg in result.legs), 6)

    def test_lines_reuse_the_survey_lane_model(self):
        # One northbound line through the origin is the survey lab's solo lane, wind for wind.
        for wind in survey.WINDS:
            for strategy in survey.STRATEGIES:
                with self.subTest(wind=wind, strategy=strategy):
                    case = replace(CASE, area_width_m=100.0, wind=wind, strategy=strategy, airspeed_mps=35.0)
                    track = fly_mission(case).line_tracks[0]
                    reference = survey.run_survey(survey.SurveyCase(strategy, wind, "Solo", 35.0, 30)).tracks[0]
                    for mine, theirs in zip(track.samples[:30], reference.samples):
                        self.assertEqual(mine.time_s, theirs.time_s)
                        self.assertAlmostEqual(mine.cross_track_m, theirs.cross_track_m, 9)
                        self.assertAlmostEqual(mine.north_m, theirs.north_m, 9)
                        self.assertAlmostEqual(mine.heading_deg, theirs.heading_deg, 9)

    def test_legs_csv_round_trips_with_units_in_the_headers(self):
        result = fly_mission(replace(CASE, wind="Sheared crosswind"))
        text = legs_csv(result.legs)
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(tuple(rows[0]), LEG_COLUMNS)
        labels = {"leg_number", "kind", "line_number", "direction"}
        for column in LEG_COLUMNS:
            if column not in labels:
                self.assertRegex(column, r"_(deg|mps|m|s|w|wh)$")
        self.assertEqual(len(rows), len(result.legs) + 1)
        self.assertEqual(read_legs_csv(text), result.legs)
        self.assertEqual(rows[2][3], next(leg.direction for leg in result.legs if leg.kind == "Turn"))
        with self.assertRaisesRegex(ValueError, "legs"):
            read_legs_csv("time_s\n1\n")


if __name__ == "__main__":
    unittest.main()
