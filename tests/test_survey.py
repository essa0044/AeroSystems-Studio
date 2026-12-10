import math
import unittest
from dataclasses import replace

from aerostudio.survey import SurveyCase, run_survey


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
        self.assertAlmostEqual(last.heading_deg, 360 - math.degrees(math.asin(6/35)))

    def test_calm_cases_match(self):
        case = SurveyCase(wind="Calm")
        self.assertEqual(run_survey(case).tracks,
                         run_survey(replace(case, strategy="Wind correction")).tracks)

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
        self.assertAlmostEqual(end.heading_deg, 360 - math.degrees(math.asin(6/35)), places=3)
        self.assertGreater(end.cross_track_m, 40)
        self.assertLess(end.cross_track_m, 55)

    def test_sheared_wind_changes_lateral_spacing(self):
        case = SurveyCase(layout="Line abreast", wind="Sheared crosswind")
        a, b = run_survey(case).tracks
        self.assertGreater(b.samples[0].wind_east_mps, a.samples[0].wind_east_mps)
        self.assertGreater(b.samples[-1].east_m - a.samples[-1].east_m, case.spacing_m)
        corrected = run_survey(replace(case, strategy="Wind correction"))
        self.assertAlmostEqual(corrected.max_cross_track_m, 0)

    def test_invalid_inputs(self):
        for overrides in [{"airspeed_mps": float("nan")}, {"duration_s": 9}, {"duration_s": True},
                          {"spacing_m": 2}, {"wind": "Unknown"}, {"layout": "Unknown"},
                          {"strategy": "Unknown"}]:
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                run_survey(SurveyCase(**overrides))


if __name__ == "__main__":
    unittest.main()
