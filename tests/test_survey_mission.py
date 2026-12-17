import csv
import io
import re
import unittest
from dataclasses import replace
from math import cos, degrees, hypot, radians, sin, tan
from pathlib import Path

import numpy as np

from aerostudio import survey
from aerostudio.measured_data import Dataset, Signal
from aerostudio.measured_import import east_north, import_file, radii
from aerostudio.survey_mission import (
    G_MPS2,
    LEG_COLUMNS,
    LOG_COLUMNS,
    MissionCase,
    anchor_from_settings,
    compare_log,
    fly_mission,
    footprint_width_m,
    legs_csv,
    log_comparison_csv,
    log_positions,
    mission_case_from_settings,
    mission_settings,
    plan_frame,
    plan_mission,
    read_legs_csv,
    turn_power_w,
    turn_radius_m,
)

# Five lines 121 m apart under a 171 m turn diameter: a skip-2 pattern that stays quick to fly.
CASE = MissionCase(
    area_width_m=600.0,
    area_length_m=400.0,
    line_heading_deg=0.0,
    height_above_ground_m=150.0,
    cross_track_fov_deg=60.0,
    sidelap_percent=30.0,
    airspeed_mps=22.0,
    max_bank_deg=30.0,
    wind="Calm",
    strategy="Line tracking",
    cruise_power_w=500.0,
    induced_drag_fraction=0.4,
)


def circumradius(a, b, c):
    ab, bc, ca = (
        hypot(b[0] - a[0], b[1] - a[1]),
        hypot(c[0] - b[0], c[1] - b[1]),
        hypot(a[0] - c[0], a[1] - c[1]),
    )
    area2 = abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
    return float("inf") if area2 < 1e-9 else ab * bc * ca / (2 * area2)


class MissionPlanTests(unittest.TestCase):
    def test_turn_radius_and_footprint_follow_the_formulas(self):
        for speed, bank in ((22.0, 30.0), (35.0, 45.0), (15.0, 10.0)):
            self.assertAlmostEqual(
                turn_radius_m(speed, bank), speed**2 / (G_MPS2 * tan(radians(bank))), 9
            )
        plan = plan_mission(CASE)
        self.assertAlmostEqual(plan.turn_radius_m, 22.0**2 / (G_MPS2 * tan(radians(30.0))), 9)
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
            tightest = min(circumradius(*points[i : i + 3]) for i in range(len(points) - 2))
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
                tightest = min(
                    circumradius(*path.points[i : i + 3]) for i in range(len(path.points) - 2)
                )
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
            (
                {"height_above_ground_m": 20.0, "area_width_m": 2000.0, "sidelap_percent": 80.0},
                "lines",
            ),
        ):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, words):
                plan_mission(replace(CASE, **change))
        with self.assertRaisesRegex(ValueError, "mission"):
            plan_mission("not a case")


class MissionFlightTests(unittest.TestCase):
    def test_calm_air_covers_everything_for_any_sidelap(self):
        for sidelap, heading, strategy in (
            (0.0, 0.0, "Heading hold"),
            (30.0, 37.0, "Line tracking"),
            (0.0, 210.0, "Wind correction"),
        ):
            with self.subTest(sidelap=sidelap, heading=heading):
                result = fly_mission(
                    replace(
                        CASE, sidelap_percent=sidelap, line_heading_deg=heading, strategy=strategy
                    )
                )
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
                case = replace(
                    CASE,
                    area_width_m=100.0,
                    line_heading_deg=heading,
                    wind="Steady crosswind",
                    strategy="Heading hold",
                )
                result = fly_mission(case)
                (leg,) = result.legs
                expected = result.plan.line_length_m / ground_speed
                self.assertLess(abs(leg.time_s - expected) / expected, 0.005)
                self.assertLess(abs(leg.ground_speed_mps - ground_speed) / ground_speed, 0.005)
                self.assertEqual(leg.direction, f"{heading:03.0f}°")
        # Every line of a multi-line mission alternates between the two ground speeds.
        result = fly_mission(
            replace(CASE, line_heading_deg=90.0, wind="Steady crosswind", strategy="Heading hold")
        )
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
        self.assertAlmostEqual(
            result.total_energy_wh, result.line_energy_wh + result.turn_energy_wh, 9
        )
        self.assertAlmostEqual(result.total_time_s, sum(leg.time_s for leg in result.legs), 9)
        self.assertAlmostEqual(
            result.total_distance_m, sum(leg.ground_distance_m for leg in result.legs), 6
        )

    def test_lines_reuse_the_survey_lane_model(self):
        # One northbound line through the origin is the survey lab's solo lane, wind for wind.
        for wind in survey.WINDS:
            for strategy in survey.STRATEGIES:
                with self.subTest(wind=wind, strategy=strategy):
                    case = replace(
                        CASE, area_width_m=100.0, wind=wind, strategy=strategy, airspeed_mps=35.0
                    )
                    track = fly_mission(case).line_tracks[0]
                    reference = survey.run_survey(
                        survey.SurveyCase(strategy, wind, "Solo", 35.0, 30)
                    ).tracks[0]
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
        self.assertEqual(
            rows[2][3], next(leg.direction for leg in result.legs if leg.kind == "Turn")
        )
        with self.assertRaisesRegex(ValueError, "legs"):
            read_legs_csv("time_s\n1\n")


SAMPLE = Path(__file__).parent.parent / "examples" / "measured" / "survey-mission-flown.gpx"
ANCHOR = (45.0, -30.0)  # the sample's plan origin: the area's south-west corner


def position_log(times, east, north, origin=ANCHOR, name="track.gpx"):
    """A dataset of position fixes, east and north (m) of `origin`, as the GPX reader gives them."""
    signals = [
        Signal(signal, "m", "measured", tuple(times), tuple(values), "trkpt", "Test fixes.")
        for signal, values in (("east_m", east), ("north_m", north))
    ]
    return Dataset(
        name,
        "0" * 64,
        "gpx",
        1,
        tuple(signals),
        (("origin_latitude_deg", repr(origin[0])), ("origin_longitude_deg", repr(origin[1]))),
    )


def offset_point(origin, east_m, north_m):
    """The latitude and longitude east_m east and north_m north of origin on its local plane (east_north inverted)."""
    meridional, prime_vertical = radii(origin[0])
    return (
        origin[0] + degrees(north_m / meridional),
        origin[1] + degrees(east_m / (prime_vertical * cos(radians(origin[0])))),
    )


def flown_log(result, turns=False):
    """The simulated flight as a log, a fix per line sample, east and north of ANCHOR: plan_frame() inverted.

    This is the review's perfect-log check (M-1). With turns, every point of each turn between is a fix too."""
    psi = radians(result.plan.case.line_heading_deg)
    lines = [path for path in result.paths if path.kind == "Line"]
    turn_paths = [path for path in result.paths if path.kind == "Turn"]
    times, points = [], []
    for index, (track, path) in enumerate(zip(result.line_tracks, lines)):
        times += [sample.time_s for sample in track.samples]
        points += path.points
        if turns and index < len(turn_paths):
            inner = turn_paths[index].points[1:-1]  # its ends are the lines' own end and start
            span = np.linspace(
                track.samples[-1].time_s,
                result.line_tracks[index + 1].samples[0].time_s,
                len(inner) + 2,
            )
            times += span[1:-1].tolist()
            points += inner
    across, along = np.array(points).T
    return position_log(
        times,
        (across * cos(psi) + along * sin(psi)).tolist(),
        (along * cos(psi) - across * sin(psi)).tolist(),
    )


class ScenarioSettingsTests(unittest.TestCase):
    def test_mission_settings_round_trip(self):
        for case in (
            CASE,
            MissionCase(),
            replace(CASE, line_heading_deg=359.5, wind="Variable wind"),
        ):
            self.assertEqual(mission_case_from_settings(mission_settings(case)), case)
        settings = {**mission_settings(CASE), "area_width_m": 600}
        self.assertEqual(mission_case_from_settings(settings), CASE)

    def test_refusals_name_the_field(self):
        good = mission_settings(CASE)
        for name, settings, field in (
            (
                "missing",
                {key: value for key, value in good.items() if key != "strategy"},
                "mission.strategy",
            ),
            ("unknown", {**good, "colour": "red"}, "mission.colour"),
            ("text number", {**good, "airspeed_mps": "22"}, "mission.airspeed_mps"),
            ("boolean", {**good, "sidelap_percent": True}, "mission.sidelap_percent"),
            ("not finite", {**good, "cruise_power_w": float("nan")}, "mission.cruise_power_w"),
            ("out of range", {**good, "area_width_m": 10.0}, "mission.area_width_m"),
            ("heading", {**good, "line_heading_deg": 360.0}, "mission.line_heading_deg"),
            ("wind", {**good, "wind": "Gale"}, "mission.wind"),
            ("strategy", {**good, "strategy": ["Line tracking"]}, "mission.strategy"),
        ):
            with self.subTest(name), self.assertRaisesRegex(ValueError, field.replace(".", r"\.")):
                mission_case_from_settings(settings)
        with self.assertRaisesRegex(ValueError, r"\(mission\)"):
            mission_case_from_settings([1])

    def test_anchor_settings(self):
        self.assertIsNone(anchor_from_settings(None))
        self.assertEqual(
            anchor_from_settings({"latitude_deg": 45, "longitude_deg": -30.5}), (45.0, -30.5)
        )
        for settings in (
            {"latitude_deg": 91, "longitude_deg": 0},
            {"latitude_deg": 0},
            [45, -30],
            {"latitude_deg": 0, "longitude_deg": float("inf")},
        ):
            with (
                self.subTest(settings=settings),
                self.assertRaisesRegex(ValueError, "mission_anchor"),
            ):
                anchor_from_settings(settings)


def legs(*points, step=24.27):
    """Fixes every `step` m along straight legs through the points, the first and last included."""
    fixes = [points[0]]
    for start, end in zip(points, points[1:]):
        count = max(1, round(hypot(end[0] - start[0], end[1] - start[1]) / step))
        fixes += [
            (start[0] + (end[0] - start[0]) * k / count, start[1] + (end[1] - start[1]) * k / count)
            for k in range(1, count + 1)
        ]
    return fixes


def parked(across, along, seconds=600):
    """A receiver at rest: its position wanders by a few metres, over some seconds to minutes."""
    return [
        (
            across + 3 * sin(t / 41) + 1.5 * sin(t / 7) + 0.4 * sin(1.9 * t),
            along + 3 * sin(t / 37 + 1) + 1.5 * sin(t / 6 + 2) + 0.4 * sin(2.3 * t),
        )
        for t in range(seconds)
    ]


class LogComparisonTests(unittest.TestCase):
    """Compare with flight log…: measured fixes against the plan and the simulated flight."""

    def test_anchor_math(self):
        origin = offset_point(ANCHOR, 50.0, 100.0)
        self.assertTrue(
            all(abs(a - b) < 1e-9 for a, b in zip(east_north(*ANCHOR, *origin), (50.0, 100.0)))
        )
        for heading, across, along in (
            (0.0, (50.0, 60.0), (100.0, 100.0)),
            (90.0, (-100.0, -100.0), (50.0, 60.0)),
            (180.0, (-50.0, -60.0), (-100.0, -100.0)),
        ):
            with self.subTest(heading=heading):
                got = plan_frame(
                    replace(CASE, line_heading_deg=heading), ANCHOR, origin, [0.0, 10.0], [0.0, 0.0]
                )
                for values, expected in zip(got, (across, along)):
                    self.assertTrue(
                        all(abs(a - b) < 1e-9 for a, b in zip(values, expected)), (heading, got)
                    )
        # A turn keeps distances, and the anchor itself is the plan's origin.
        c, u = plan_frame(
            replace(CASE, line_heading_deg=30.0), ANCHOR, ANCHOR, [0.0, 30.0], [0.0, 40.0]
        )
        self.assertEqual((c[0], u[0]), (0.0, 0.0))
        self.assertAlmostEqual(hypot(c[1], u[1]), 50.0, places=9)
        self.assertAlmostEqual(c[1], 30 * cos(radians(30)) - 40 * sin(radians(30)), places=9)

    def test_a_track_on_the_plan_has_no_error_and_the_plans_coverage(self):
        result = fly_mission(CASE)  # calm air: every line flown on the plan
        lines = [
            (track, path)
            for track, path in zip(
                result.line_tracks, (p for p in result.paths if p.kind == "Line")
            )
        ]
        times = [s.time_s for track, _ in lines for s in track.samples]
        east = [point[0] for _, path in lines for point in path.points]
        north = [point[1] for _, path in lines for point in path.points]
        comparison = compare_log(result, position_log(times, east, north), ANCHOR)
        self.assertEqual(comparison.on_lines, len(times))
        self.assertEqual(comparison.dropouts, len(result.plan.turns))  # no fixes in the turns
        for item in (*comparison.lines, comparison.total):
            self.assertLess(item.logged_max_m, 1e-6)
            self.assertLess(item.logged_rms_m, 1e-6)
        for item, leg in zip(
            comparison.lines,
            sorted(
                (leg for leg in result.legs if leg.kind == "Line"), key=lambda leg: leg.line_number
            ),
        ):
            self.assertEqual(item.simulated_max_m, leg.peak_cross_track_m)
            self.assertAlmostEqual(item.simulated_time_s, leg.time_s, places=9)
        self.assertEqual(comparison.coverage.coverage_percent, 100.0)
        self.assertTrue(np.array_equal(comparison.coverage.covered, result.coverage.covered))
        self.assertAlmostEqual(
            comparison.coverage.sidelap_min_percent, CASE.sidelap_percent, places=6
        )
        self.assertAlmostEqual(
            comparison.coverage.sidelap_mean_percent, CASE.sidelap_percent, places=6
        )
        self.assertIs(comparison.simulated, result.coverage)

    def test_a_perfect_log_of_the_simulated_flight_gives_the_simulated_columns(self):
        # Review M-1: after a turn in wind a line starts up to 157 m off its centre. Its run-in must stay on its own
        # line, and both columns must use the same window: from the line's run-in start to its run-out end.
        for name, case in (
            ("default", MissionCase()),
            ("030° in crosswind", MissionCase(line_heading_deg=30.0)),
        ):
            with self.subTest(name):
                result = fly_mission(case)
                plan = result.plan
                comparison = compare_log(result, flown_log(result), ANCHOR)
                numbers = [line.number for line in plan.lines]
                outside = 0
                for item in comparison.lines:
                    samples = result.line_tracks[numbers.index(item.line_number)].samples
                    kept = [s for s in samples if -1e-6 <= s.north_m <= plan.line_length_m + 1e-6]
                    errors = np.array([s.cross_track_m for s in kept])
                    outside += len(samples) - len(kept)
                    self.assertEqual(item.logged_fixes, len(kept), item.line_number)
                    for simulated, logged, expected in (
                        (item.simulated_max_m, item.logged_max_m, np.abs(errors).max()),
                        (item.simulated_rms_m, item.logged_rms_m, np.sqrt(np.mean(errors**2))),
                        (item.simulated_mean_m, item.logged_mean_m, errors.mean()),
                        (
                            item.simulated_time_s,
                            item.logged_time_s,
                            kept[-1].time_s - kept[0].time_s,
                        ),
                    ):
                        self.assertAlmostEqual(
                            simulated, expected, delta=1e-9, msg=item.line_number
                        )
                        self.assertAlmostEqual(logged, expected, delta=1e-6, msg=item.line_number)
                for name_ in ("max", "rms", "mean"):
                    self.assertAlmostEqual(
                        getattr(comparison.total, f"logged_{name_}_m"),
                        getattr(comparison.total, f"simulated_{name_}_m"),
                        delta=1e-6,
                    )
                total = comparison.total
                self.assertEqual(comparison.on_lines, total.logged_fixes)
                self.assertEqual(
                    total.logged_fixes
                    + total.excluded_turn
                    + total.excluded_outside
                    + total.excluded_unmatched,
                    comparison.fixes,
                )
                self.assertEqual(total.excluded_unmatched, 0)
                self.assertEqual((total.excluded_turn, total.excluded_outside), (0, outside))
                self.assertEqual(sum(item.excluded_outside for item in comparison.lines), outside)
                if (
                    name == "default"
                ):  # the review's line 2: 157.02 m simulated against 75.45 m logged before the fix
                    self.assertAlmostEqual(comparison.lines[1].logged_max_m, 157.02, delta=0.01)
                if name.startswith(
                    "030"
                ):  # some lines start before their run-in: the window matters
                    self.assertGreater(outside, 0)
        # With its turns as fixes too, a turn point counts only inside a line's window, on the run toward that line
        # (where the turn ended past the run-in start); every other turn point is left out.
        result = fly_mission(MissionCase())
        plain, full = (
            compare_log(result, flown_log(result, turns), ANCHOR) for turns in (False, True)
        )
        reach = result.plan.capture_margin_m + result.plan.run_in_m
        inner = [
            along for path in result.paths if path.kind == "Turn" for _, along in path.points[1:-1]
        ]
        inside = sum(-reach <= along <= result.plan.case.area_length_m + reach for along in inner)
        self.assertEqual(full.on_lines, plain.on_lines + inside)
        self.assertEqual(
            full.total.excluded_turn + full.total.excluded_outside,
            plain.total.excluded_outside + len(inner) - inside,
        )
        self.assertEqual(sum(item.excluded_turn for item in full.lines), full.total.excluded_turn)
        self.assertGreater(full.total.excluded_turn, 0)
        self.assertEqual(full.total.excluded_unmatched, 0)

    def test_the_biased_sample_gives_its_3_m_bias(self):
        result = fly_mission(MissionCase())
        dataset = import_file(SAMPLE)
        comparison = compare_log(result, dataset, ANCHOR)
        self.assertEqual((comparison.fixes, comparison.dropouts), (534, 1))
        for item in (*comparison.lines, comparison.total):
            with self.subTest(line=item.line_number):
                for value in (item.logged_max_m, item.logged_rms_m, item.logged_mean_m):
                    self.assertAlmostEqual(
                        value, 3.0, delta=0.002
                    )  # right of the planned direction
        self.assertEqual([item.logged_fixes for item in comparison.lines], [92, 92, 87, 92, 92])
        # The other 79 fixes are in its turns (51) or on its runs past the lines' ends (28); none is unmatched.
        total = comparison.total
        self.assertEqual(
            (total.excluded_turn, total.excluded_outside, total.excluded_unmatched), (51, 28, 0)
        )
        self.assertEqual({item.logged_time_s for item in comparison.lines}, {91.0})
        # The dropout leaves the strip only line 3 covers, 98.4 m wide, open for 6 s at 24.27 m/s.
        coverage = comparison.coverage
        self.assertAlmostEqual(coverage.gap_area_m2, 98.37 * 6 * 24.2693, delta=200)
        self.assertEqual(coverage.largest_gap_m2, coverage.gap_area_m2)
        # Neighbours flown in opposite directions lose or gain 6 m of overlap: 2.6 % of the footprint.
        self.assertAlmostEqual(
            coverage.sidelap_min_percent, 30 - 600 / result.plan.footprint_m, delta=0.01
        )
        self.assertEqual(comparison.simulated, result.coverage)
        text = log_comparison_csv(comparison)
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(tuple(rows[0]), LOG_COLUMNS)
        self.assertTrue(
            all(re.search(r"_(m|s|m2|percent|count)$", name) for name in LOG_COLUMNS[1:])
        )
        self.assertEqual([row[0] for row in rows[1:]], ["1", "2", "3", "4", "5", "all"])
        self.assertEqual(
            float(rows[-1][LOG_COLUMNS.index("logged_coverage_percent")]), coverage.coverage_percent
        )
        self.assertEqual(rows[1][LOG_COLUMNS.index("logged_coverage_percent")], "")
        self.assertEqual(
            [row[LOG_COLUMNS.index("excluded_unmatched_count")] for row in rows[1:]],
            [""] * 5 + ["0"],
        )
        self.assertEqual(rows[-1][LOG_COLUMNS.index("excluded_turn_count")], "51")

    def compare_sample(self, before=(), after=(), line_3_across=397.0):
        """The sample compared with its plan, with more fixes before and after its own, one a second.

        The added fixes are (across, along) points in m. The sample flies line 3 at 397 m across, 3 m right of it."""
        times, east, north, origin = log_positions(import_file(SAMPLE))
        across, along = plan_frame(MissionCase(), ANCHOR, origin, east, north)
        across = np.where(np.abs(across - 397.0) < 1, line_3_across, across)
        points = [*before, *zip(across.tolist(), along.tolist()), *after]
        end = len(before) + times[-1] + 1
        seconds = [
            *range(len(before)),
            *(len(before) + times),
            *(end + k for k in range(len(after))),
        ]
        log = position_log(  # lines at 000°: across is east, along is north
            [float(second) for second in seconds],
            [float(point[0]) for point in points],
            [float(point[1]) for point in points],
        )
        comparison = compare_log(self.default_result, log, ANCHOR)
        # Every fix is counted once: on a line, or with the reason why it is on none.
        total = comparison.total
        self.assertEqual(
            total.logged_fixes
            + total.excluded_turn
            + total.excluded_outside
            + total.excluded_unmatched,
            len(points),
        )
        return comparison

    def assert_same_lines(self, comparison, expected, numbers=(1, 2, 3, 4, 5)):
        for item, plain in zip(comparison.lines, expected.lines):
            if item.line_number in numbers:
                self.assertEqual(item.logged_fixes, plain.logged_fixes, item.line_number)
                for name in ("logged_max_m", "logged_rms_m", "logged_mean_m", "logged_time_s"):
                    self.assertAlmostEqual(
                        getattr(item, name), getattr(plain, name), places=6, msg=item.line_number
                    )

    def test_the_ways_out_and_home_and_a_parked_aircraft_count_on_no_line(self):
        # ArduPlane's simulator flew the exported plan with a landing added in QGroundControl (17 December 2026).
        # Its way home ran 74 m beside line 3, flown the same way, and counted there: an error of 136.5 m instead
        # of 28.5 m, and 160 s on the line instead of 92 s. A parked receiver's wander made short runs on line 1.
        self.default_result = fly_mission(MissionCase())
        plain = self.compare_sample()
        self.assertEqual([item.logged_fixes for item in plain.lines], [92, 92, 87, 92, 92])
        up, down = (564.66, 1700.0), (79.66, -700.0)  # straight on after line 4 and before line 1
        landing = legs(up, (800.0, 1700.0), (800.0, 500.0), (390.0, 500.0))  # in to line 3's centre
        for name, before, after in (
            ("home beside line 3", [], legs(up, (474.0, 1700.0), (450.0, 40.0), (0.0, 0.0))),
            ("home across line 2", [], legs(up, (564.0, 1750.0), (0.0, 0.0))),
            ("home all along line 3", [], legs(up, (462.0, 1700.0), (462.0, -900.0))),
            ("out beside line 4", legs((640.0, -600.0), (640.0, 0.0), (200.0, -700.0), down), []),
            ("parked at the anchor", [*parked(0.0, 0.0), *legs((0.0, -700.0), down)], []),
            ("parked by line 1", [*parked(60.0, 100.0), *legs((60.0, -700.0), down)], []),
            ("parked after the landing", [], [*landing, *parked(390.0, 500.0)]),
        ):
            with self.subTest(name):
                comparison = self.compare_sample(before, after)
                self.assert_same_lines(comparison, plain)
                self.assertTrue(np.array_equal(comparison.coverage.covered, plain.coverage.covered))

    def test_short_pieces_of_a_line_between_dropouts_count(self):
        # A fix every 0.2 s, with 2 s lost after every third: each piece is 9.7 m long, half of the shortest straight
        # run. Together they still make up two whole lines.
        result = fly_mission(MissionCase())
        plan = result.plan
        low = -plan.capture_margin_m - plan.run_in_m
        high = low + plan.line_length_m
        one, two = plan.lines[:2]  # flown northward, then southward
        path = legs(
            (one.across_m, low),
            (one.across_m, high),
            (two.across_m, high),
            (two.across_m, low),
            step=4.854,
        )
        kept = [k for k in range(len(path)) if k % 13 < 3]
        log = position_log(
            [0.2 * k for k in kept], [path[k][0] for k in kept], [path[k][1] for k in kept]
        )
        comparison = compare_log(result, log, ANCHOR)
        on_a_line = plan.line_length_m / 4.854  # steps of 0.2 s
        self.assertGreater(comparison.dropouts, 2 * on_a_line / 13)
        for line in (one, two):
            item = comparison.lines[line.number - 1]
            self.assertAlmostEqual(item.logged_fixes, on_a_line * 3 / 13, delta=4)
            # The time before a line's first fix and after its last is lost, up to 2.2 s at each end.
            self.assertAlmostEqual(item.logged_time_s, on_a_line * 0.2, delta=5)
            self.assertAlmostEqual(item.logged_max_m, 0.0, places=6)

    def test_a_line_flown_again_counts_again(self):
        # The sample's dropout on line 3 leaves a gap. Line 3 (across 400 m, flown southward) flown again closes it.
        self.default_result = fly_mission(MissionCase())
        plain = self.compare_sample()
        self.assertAlmostEqual(plain.coverage.coverage_percent, 98.21, delta=0.01)

        def line_3_again(across):
            return legs((564.66, 1700.0), (across, 1700.0), (across, -700.0))

        again = self.compare_sample(after=line_3_again(405.0))
        self.assert_same_lines(again, plain, (1, 2, 4, 5))
        self.assertAlmostEqual(again.lines[2].logged_fixes, 87 + 92, delta=1)
        self.assertAlmostEqual(again.lines[2].logged_max_m, 5.0, places=6)
        self.assertEqual(again.coverage.coverage_percent, 100.0)
        # 60 m off, more than a quarter of the 161.7 m spacing, it does not: the nearer pass counts alone...
        self.assert_same_lines(self.compare_sample(after=line_3_again(460.0)), plain)
        # ... and so it does when the first pass was the one 60 m off.
        astray = self.compare_sample(line_3_across=460.0)
        self.assertAlmostEqual(astray.lines[2].logged_max_m, 60.0, delta=0.01)
        replaced = self.compare_sample(after=line_3_again(405.0), line_3_across=460.0)
        self.assertAlmostEqual(replaced.lines[2].logged_fixes, 92, delta=1)
        self.assertAlmostEqual(replaced.lines[2].logged_max_m, 5.0, places=6)
        # The dropout cuts line 3 in two. Both pieces count, however far off, and a way home nearer to the line's
        # centre takes neither away: it runs beside a part of the line only.
        self.assertEqual(astray.lines[2].logged_fixes, 87)
        home = legs((564.66, 1700.0), (350.0, 1700.0), (350.0, 40.0), (0.0, 0.0))
        self.assert_same_lines(self.compare_sample(after=home, line_3_across=460.0), astray)

    def test_refusals(self):
        result = fly_mission(CASE)
        line = result.plan.lines[0]
        with self.assertRaisesRegex(ValueError, "no position signals"):
            compare_log(
                result,
                Dataset(
                    "bench.csv",
                    "0" * 64,
                    "csv",
                    1,
                    (Signal("voltage_v", "V", "measured", (0.0, 1.0), (4.1, 4.0), "V"),),
                ),
            )
        with self.assertRaisesRegex(ValueError, "origin"):
            compare_log(result, replace(position_log([0, 1], [0, 1], [0, 1]), metadata=()))
        times = [float(t) for t in range(40)]
        along_line = [10.0 * t for t in range(40)]
        on_line = position_log(times, [line.across_m] * 40, along_line)
        self.assertEqual(compare_log(result, on_line, ANCHOR).on_lines, 40)
        # Flown against its planned direction, the same run matches no line: no line flown that way lies within s/2.
        against = position_log(times, [line.across_m] * 40, along_line[::-1])
        with self.assertRaisesRegex(ValueError, "too short to assess: 0 of its 40 fixes"):
            compare_log(result, against, ANCHOR)
        far = offset_point(ANCHOR, -5000.0, 0.0)
        with self.assertRaisesRegex(
            ValueError, "lies entirely outside the survey area.*nearest fix is 4,"
        ):
            compare_log(result, on_line, far)
        short = position_log(times[:9], [line.across_m] * 9, along_line[:9])
        with self.assertRaisesRegex(ValueError, "too short to assess: 9 of its 9 fixes"):
            compare_log(result, short, ANCHOR)


if __name__ == "__main__":
    unittest.main()
