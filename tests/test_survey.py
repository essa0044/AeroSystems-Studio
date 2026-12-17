import math
import unittest
from dataclasses import replace

from unittest.mock import patch

from aerostudio import survey
from aerostudio.survey import (
    COMPARISON_COLUMNS,
    STRATEGIES,
    WINDS,
    SurveyCase,
    compare_strategies,
    comparison_rows,
    lane_metrics,
    run_survey,
    settling_dwell_s,
)


class SurveyTests(unittest.TestCase):
    def test_steady_wind_against_closed_form(self):
        case = SurveyCase()
        held = run_survey(case)
        last = held.tracks[0].samples[-1]
        self.assertEqual(last.east_m, 6 * 90)
        self.assertEqual(last.north_m, 35 * 90)
        self.assertEqual(last.heading_deg, 0.0)
        self.assertAlmostEqual(last.groundspeed_mps, math.hypot(35, 6))
        self.assertAlmostEqual(held.rms_cross_track_m, 6 * math.sqrt(90 * 181 / 6))
        corrected = run_survey(replace(case, strategy="Wind correction"))
        last = corrected.tracks[0].samples[-1]
        self.assertEqual(corrected.max_cross_track_m, 0)
        self.assertAlmostEqual(last.north_m, math.sqrt(35**2 - 6**2) * 90)
        self.assertAlmostEqual(last.heading_deg, 360 - math.degrees(math.asin(6 / 35)))

    def test_calm_cases_match(self):
        case = SurveyCase(wind="Calm")
        self.assertEqual(
            run_survey(case).tracks, run_survey(replace(case, strategy="Wind correction")).tracks
        )

    def test_variable_wind_is_reproducible_and_preserves_vector_sum(self):
        case = SurveyCase(wind="Variable wind", strategy="Wind correction")
        run = run_survey(case)
        self.assertEqual(run, run_survey(case))
        samples = run.tracks[0].samples
        self.assertGreater(len({round(s.heading_deg) for s in samples}), 2)
        for s in samples:
            h = math.radians(s.heading_deg)
            vx = s.airspeed_mps * math.sin(h) + s.wind_east_mps
            vy = s.airspeed_mps * math.cos(h) + s.wind_north_mps
            self.assertAlmostEqual(vx, 0)
            self.assertAlmostEqual(s.groundspeed_mps, math.hypot(vx, vy))
        self.assertEqual(run.rms_cross_track_m, 0)

    def test_multiple_survey_tracks_preserve_initial_offsets(self):
        for layout, fore_aft in (("Line abreast", 0), ("Staggered", -50)):
            with self.subTest(layout=layout):
                result = run_survey(SurveyCase(layout=layout, wind="Variable wind"))
                for left, right in zip(*(t.samples for t in result.tracks)):
                    self.assertAlmostEqual(right.east_m - left.east_m, 100)
                    self.assertAlmostEqual(right.north_m - left.north_m, fore_aft)
                    self.assertAlmostEqual(right.cross_track_m, right.east_m - 50)

    def test_gradual_correction_leaves_a_transient_offset(self):
        run = run_survey(SurveyCase(strategy="Gradual wind correction"))
        start, end = run.tracks[0].samples[0], run.tracks[0].samples[-1]
        self.assertEqual(start.heading_deg, 0)
        self.assertAlmostEqual(end.heading_deg, 360 - math.degrees(math.asin(6 / 35)), places=3)
        # Closed form: drift = V_w * (t - tau * (1 - exp(-t/tau))) at 90 s is 47.801 m (FS-9).
        self.assertAlmostEqual(end.cross_track_m, 47.80, delta=0.01)

    def test_sheared_wind_changes_lateral_spacing(self):
        case = SurveyCase(layout="Line abreast", wind="Sheared crosswind")
        a, b = run_survey(case).tracks
        self.assertGreater(b.samples[0].wind_east_mps, a.samples[0].wind_east_mps)
        self.assertGreater(b.samples[-1].east_m - a.samples[-1].east_m, case.spacing_m)
        corrected = run_survey(replace(case, strategy="Wind correction"))
        self.assertAlmostEqual(corrected.max_cross_track_m, 0)

    def test_invalid_inputs(self):
        for overrides in [
            {"airspeed_mps": float("nan")},
            {"duration_s": 9},
            {"duration_s": True},
            {"spacing_m": 2},
            {"wind": "Unknown"},
            {"layout": "Unknown"},
            {"strategy": "Unknown"},
        ]:
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                run_survey(SurveyCase(**overrides))


def rk4_reference(case, dt=0.05):
    """Independent fourth-order Runge-Kutta solution of the steering equations in survey.py."""
    speed, response = case.airspeed_mps, survey.HEADING_RESPONSE_S
    lookahead, limit = survey.LINE_LOOKAHEAD_M, math.radians(survey.MAX_TURN_RATE_DEG_S)

    def rates(t, east, heading):
        wind_east, wind_north = survey._wind(case.wind, t, east)
        crab = math.asin(-wind_east / speed)
        if case.strategy == "Heading hold":
            heading, turn = 0.0, 0.0
        elif case.strategy == "Wind correction":
            heading, turn = crab, 0.0
        elif case.strategy == "Gradual wind correction":
            turn = (crab - heading) / response
        else:
            turn = max(
                -limit, min(limit, (crab + math.atan2(-east, lookahead) - heading) / response)
            )
        east_speed = (
            0.0 if case.strategy == "Wind correction" else speed * math.sin(heading) + wind_east
        )
        return east_speed, speed * math.cos(heading) + wind_north, turn

    state, positions = (0.0, 0.0, 0.0), [(0.0, 0.0)]
    for second in range(case.duration_s):
        for k in range(round(1 / dt)):
            t, (east, _north, heading) = second + k * dt, state
            k1 = rates(t, east, heading)
            k2 = rates(t + dt / 2, east + dt / 2 * k1[0], heading + dt / 2 * k1[2])
            k3 = rates(t + dt / 2, east + dt / 2 * k2[0], heading + dt / 2 * k2[2])
            k4 = rates(t + dt, east + dt * k3[0], heading + dt * k3[2])
            state = tuple(
                x + dt / 6 * (a + 2 * b + 2 * c + d) for x, a, b, c, d in zip(state, k1, k2, k3, k4)
            )
        positions.append(state[:2])
    return positions


class SteeringComparisonTests(unittest.TestCase):
    """README next step 2: compare the steering methods side by side."""

    def test_every_strategy_and_wind_matches_a_runge_kutta_reference(self):
        for strategy in STRATEGIES:
            for wind in WINDS:
                case = SurveyCase(strategy, wind, "Solo", duration_s=300)
                samples = run_survey(case).tracks[0].samples
                error = max(
                    math.hypot(s.east_m - e, s.north_m - n)
                    for s, (e, n) in zip(samples, rk4_reference(case))
                )
                self.assertLess(error, 0.1, f"{strategy}, {wind}")

    def test_calm_air_tracks_coincide_for_every_strategy(self):
        results = compare_strategies(SurveyCase(wind="Calm", layout="Line abreast"))
        self.assertEqual(tuple(results), STRATEGIES)
        reference = [
            [(s.east_m, s.north_m) for s in t.samples] for t in results["Heading hold"].tracks
        ]
        for strategy, result in results.items():
            self.assertEqual(
                [[(s.east_m, s.north_m) for s in t.samples] for t in result.tracks],
                reference,
                strategy,
            )

    def test_readme_acceptance_in_a_steady_crosswind(self):
        results = compare_strategies(
            SurveyCase(wind="Steady crosswind", airspeed_mps=35, duration_s=90)
        )
        metrics = {name: lane_metrics(result.tracks[0], 30.0) for name, result in results.items()}
        self.assertAlmostEqual(metrics["Heading hold"].final_m, 540.0, places=9)
        self.assertEqual(metrics["Wind correction"].peak_abs_m, 0.0)
        self.assertAlmostEqual(metrics["Gradual wind correction"].final_m, 47.80, delta=0.01)
        self.assertLess(abs(metrics["Line tracking"].final_m), 5.0)

    def test_line_tracking_returns_to_the_lane(self):
        for wind in ("Steady crosswind", "Sheared crosswind"):
            for track in run_survey(SurveyCase("Line tracking", wind, "Line abreast")).tracks:
                metrics = lane_metrics(track, 10.0)
                self.assertIsNotNone(metrics.settling_time_s, f"{wind}, {track.name}")
                self.assertLess(metrics.settling_time_s, 20.0)
                self.assertLess(abs(metrics.final_m), 5.0)

    def test_an_oscillating_error_is_not_settled_by_where_the_run_ends(self):
        # Line tracking in variable wind at 15 m/s swings about 24 m either side once a minute. Without
        # a dwell, runs of 240, 270 and 300 s counted as settled at 235.2, 265.9 and 295.2 s.
        for duration in (240, 250, 270, 300):
            track = run_survey(
                SurveyCase("Line tracking", "Variable wind", airspeed_mps=15, duration_s=duration)
            ).tracks[0]
            for dwell in (survey.SETTLE_DWELL_S, settling_dwell_s("Variable wind")):
                self.assertIsNone(
                    lane_metrics(track, 10.0, dwell).settling_time_s, (duration, dwell)
                )

    def test_variable_wind_needs_a_full_cycle_inside_the_band(self):
        self.assertEqual(settling_dwell_s("Steady crosswind"), 16.0)
        self.assertEqual(settling_dwell_s("Variable wind"), 180.0)
        # Gradual wind correction at 15 m/s re-enters a 50 m band at 206.5 s and leaves it again at 258.4 s.
        # A 250 s run must not count it as settled, although it has been inside for 43.5 s.
        track = run_survey(
            SurveyCase("Gradual wind correction", "Variable wind", airspeed_mps=15, duration_s=250)
        ).tracks[0]
        metrics = lane_metrics(track, 50.0, settling_dwell_s("Variable wind"))
        self.assertIsNone(metrics.settling_time_s)
        self.assertAlmostEqual(metrics.inside_since_s, 206.5, delta=0.05)
        self.assertIsNotNone(
            lane_metrics(track, 50.0).settling_time_s
        )  # the 16 s dwell alone is fooled
        # Line tracking at 35 m/s enters a 20 m band at 13.9 s and stays inside to 300 s.
        long = run_survey(SurveyCase("Line tracking", "Variable wind", duration_s=300)).tracks[0]
        self.assertAlmostEqual(lane_metrics(long, 20.0, 180.0).settling_time_s, 13.9, delta=0.05)
        short = lane_metrics(
            run_survey(SurveyCase("Line tracking", "Variable wind")).tracks[0], 20.0, 180.0
        )
        self.assertIsNone(short.settling_time_s)  # a 90 s run cannot show a full cycle
        self.assertAlmostEqual(short.inside_since_s, 13.9, delta=0.05)
        for bad in (-1.0, float("nan"), "16"):
            with self.assertRaises(ValueError):
                lane_metrics(long, 20.0, bad)

    def test_lane_metrics_against_hand_calculation(self):
        # Heading hold in a steady 6 m/s crosswind drifts 6 m east every second.
        track = run_survey(SurveyCase()).tracks[0]
        metrics = lane_metrics(track, 30.0)
        self.assertAlmostEqual(metrics.peak_abs_m, 540.0)
        self.assertAlmostEqual(metrics.rms_m, 6 * math.sqrt(sum(t * t for t in range(91)) / 91))
        self.assertAlmostEqual(metrics.time_outside_s, 85.0)  # 30 m is crossed at 5 s
        self.assertIsNone(metrics.settling_time_s)
        self.assertAlmostEqual(metrics.mean_ground_speed_mps, math.hypot(35, 6))
        self.assertAlmostEqual(metrics.along_track_m, 35 * 90)
        held = lane_metrics(run_survey(SurveyCase("Wind correction")).tracks[0], 30.0)
        self.assertEqual((held.time_outside_s, held.settling_time_s), (0.0, 0.0))
        for bad in (0, -1, float("nan"), "5"):
            with self.assertRaises(ValueError):
                lane_metrics(track, bad)

    def test_comparison_rows_cover_every_strategy_aircraft_and_second(self):
        case = SurveyCase(layout="Staggered", duration_s=60)
        rows = comparison_rows(compare_strategies(case))
        self.assertEqual(len(rows), len(STRATEGIES) * 2 * (case.duration_s + 1))
        self.assertTrue(all(len(row) == len(COMPARISON_COLUMNS) for row in rows))
        self.assertEqual({row[0] for row in rows}, set(STRATEGIES))

    def test_per_aircraft_metrics_sit_beside_the_unchanged_pooled_values(self):
        # FS-7: sheared wind, heading hold, line abreast at 180 m. The pooled values were captured
        # before the per-aircraft ones were added and must not change.
        result = run_survey(
            SurveyCase(wind="Sheared crosswind", layout="Line abreast", spacing_m=180)
        )
        self.assertEqual(result.max_cross_track_m, 710.2178429775452)
        self.assertEqual(result.rms_cross_track_m, 362.0025614282848)
        self.assertEqual(len(result.track_max_cross_track_m), 2)
        self.assertAlmostEqual(result.track_max_cross_track_m[0], 584.687, places=3)
        self.assertAlmostEqual(result.track_max_cross_track_m[1], 710.218, places=3)
        self.assertAlmostEqual(result.track_rms_cross_track_m[0], 308.5, delta=0.05)
        self.assertAlmostEqual(result.track_rms_cross_track_m[1], 408.5, delta=0.05)
        self.assertEqual(max(result.track_max_cross_track_m), result.max_cross_track_m)
        for track, peak, rms in zip(
            result.tracks, result.track_max_cross_track_m, result.track_rms_cross_track_m
        ):
            metrics = lane_metrics(track, 30.0)
            self.assertAlmostEqual(peak, metrics.peak_abs_m)
            self.assertAlmostEqual(rms, metrics.rms_m)
        pooled = math.sqrt(sum(r * r for r in result.track_rms_cross_track_m) / 2)
        self.assertAlmostEqual(pooled, result.rms_cross_track_m)  # equal sample counts
        solo = run_survey(SurveyCase(wind="Sheared crosswind"))
        self.assertEqual(solo.track_max_cross_track_m, (solo.max_cross_track_m,))
        self.assertEqual(solo.track_rms_cross_track_m, (solo.rms_cross_track_m,))

    def test_comparison_csv_keeps_its_columns_and_appends_per_aircraft_ones(self):
        legacy = (
            "strategy",
            "aircraft",
            "time_s",
            "east_m",
            "north_m",
            "heading_deg",
            "wind_east_mps",
            "wind_north_mps",
            "cross_track_m",
        )
        self.assertEqual(COMPARISON_COLUMNS[:9], legacy)
        self.assertEqual(
            COMPARISON_COLUMNS[9:], ("aircraft_peak_cross_track_m", "aircraft_rms_cross_track_m")
        )
        results = compare_strategies(
            SurveyCase(layout="Line abreast", wind="Sheared crosswind", duration_s=60)
        )
        rows = comparison_rows(results)
        index = 0
        for strategy, result in results.items():
            for track, peak, rms in zip(
                result.tracks, result.track_max_cross_track_m, result.track_rms_cross_track_m
            ):
                for s in track.samples:
                    self.assertEqual(
                        rows[index][:9],
                        (
                            strategy,
                            track.name,
                            s.time_s,
                            s.east_m,
                            s.north_m,
                            s.heading_deg,
                            s.wind_east_mps,
                            s.wind_north_mps,
                            s.cross_track_m,
                        ),
                    )
                    self.assertEqual(rows[index][9:], (peak, rms))
                    index += 1
        self.assertEqual(index, len(rows))

    def test_the_wind_law_version_is_recorded_with_scenarios(self):
        self.assertEqual(survey.model_parameters()["wind_law_version"], survey.WIND_LAW_VERSION)

    def test_wind_at_or_above_airspeed_is_rejected(self):
        with patch.dict(survey.WIND_PEAK_EAST_MPS, {"Steady crosswind": 35.0}):
            with self.assertRaisesRegex(ValueError, "not below"):
                run_survey(SurveyCase(airspeed_mps=35))
        with self.assertRaises(ValueError):
            survey._crab_angle(36.0, 35.0)


if __name__ == "__main__":
    unittest.main()
