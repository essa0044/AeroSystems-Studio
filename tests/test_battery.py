import math
import unittest
from dataclasses import replace

from aerostudio.battery import BATTERY_PROFILES, battery_profile_for_catalogue_id, evaluate_battery


class BatteryEvidenceTests(unittest.TestCase):
    def test_only_supported_catalogue_ids_receive_profiles(self):
        for profile in BATTERY_PROFILES:
            with self.subTest(profile=profile.id):
                self.assertIs(battery_profile_for_catalogue_id(profile.id), profile)
        for catalogue_id in (None, "", "battery", "unknown"):
            self.assertIsNone(battery_profile_for_catalogue_id(catalogue_id))

    def test_reproduces_fit_ratings_and_checks_unused_points(self):
        expected_held_out_h = {
            "victron_agm_15ah": 9.9715211948,
            "victron_agm_25ah": 9.7488025602,
            "victron_agm_38ah": 9.9832099078,
            "cspower_cs12_15": 7.9807824967,
        }
        for profile in BATTERY_PROFILES:
            for rate in profile.rates:
                with self.subTest(profile=profile.id, current_a=rate.current_a):
                    estimate = evaluate_battery(profile, rate.current_a)
                    self.assertFalse(estimate.warnings)
                    if rate.used_for_fit:
                        self.assertAlmostEqual(estimate.runtime_h, rate.duration_h)
                    else:
                        self.assertAlmostEqual(estimate.runtime_h, expected_held_out_h[profile.id])
                        self.assertLess(abs(estimate.runtime_h / rate.duration_h - 1), 0.03)

    def test_fit_does_not_depend_on_declared_rate_order(self):
        for profile in BATTERY_PROFILES:
            with self.subTest(profile=profile.id):
                # The shipped rates are declared in ascending current, so sorting changes no result.
                self.assertEqual(
                    profile.fit_rates, tuple(rate for rate in profile.rates if rate.used_for_fit)
                )
                reversed_profile = replace(profile, rates=profile.rates[::-1])
                self.assertEqual(reversed_profile.peukert_exponents, profile.peukert_exponents)
                fit_range = [
                    (fit[0].current_a, fit[-1].current_a)
                    for fit in (reversed_profile.fit_rates, profile.fit_rates)
                ]
                self.assertEqual(fit_range[0], fit_range[1])
                for current in (
                    0,
                    *(rate.current_a for rate in profile.rates),
                    2 * profile.rates[-1].current_a,
                ):
                    self.assertEqual(
                        evaluate_battery(reversed_profile, current),
                        evaluate_battery(profile, current),
                    )

    def test_rate_shapes_and_out_of_range_bounds(self):
        for profile in BATTERY_PROFILES:
            with self.subTest(profile=profile.id):
                low, high = profile.rates[0], profile.rates[-1]
                middle = evaluate_battery(profile, (low.current_a + high.current_a) / 2)
                self.assertGreater(middle.available_capacity_ah, high.capacity_ah)
                self.assertLess(middle.available_capacity_ah, low.capacity_ah)
                below = evaluate_battery(profile, low.current_a / 2)
                above = evaluate_battery(profile, high.current_a * 2)
                self.assertAlmostEqual(below.available_capacity_ah, low.capacity_ah)
                self.assertAlmostEqual(below.runtime_h, low.duration_h * 2)
                self.assertAlmostEqual(above.available_capacity_ah, high.capacity_ah)
                self.assertAlmostEqual(above.runtime_h, high.duration_h / 2)
                self.assertTrue(below.warnings and above.warnings)
                self.assertIn("runtime may be overestimated", " ".join(above.warnings))
                self.assertEqual(below.warnings, above.warnings)
                idle = evaluate_battery(profile, 0)
                self.assertIsNone(idle.runtime_h)
                self.assertAlmostEqual(idle.available_capacity_ah, low.capacity_ah)
                self.assertFalse(idle.warnings)

    def test_temperature_uses_pack_specific_data_and_limit(self):
        cspower = battery_profile_for_catalogue_id("cspower_cs12_15")
        for temperature, minutes in ((-15, 390), (0, 510), (12.5, 555), (25, 600), (40, 612)):
            with self.subTest(temperature=temperature):
                estimate = evaluate_battery(cspower, 1.38, temperature)
                self.assertAlmostEqual(estimate.runtime_h * 60, minutes)
                self.assertFalse(estimate.warnings)
        for extreme, boundary in ((-40, -15), (50, 40)):
            estimate = evaluate_battery(cspower, 1.38, extreme)
            self.assertEqual(
                estimate.runtime_h, evaluate_battery(cspower, 1.38, boundary).runtime_h
            )
            self.assertTrue(estimate.warnings)
        victron = battery_profile_for_catalogue_id("victron_agm_15ah")
        self.assertIsNone(victron.reference_temperature_c)
        self.assertFalse(victron.temperature_points)
        cold = evaluate_battery(victron, 1.4, 0)
        self.assertEqual(cold.runtime_h, evaluate_battery(victron, 1.4).runtime_h)
        self.assertTrue(cold.warnings)

    def test_rejects_nonphysical_and_nonfinite_inputs(self):
        profile = BATTERY_PROFILES[0]
        for current in (-1, math.inf, math.nan):
            with self.assertRaises(ValueError):
                evaluate_battery(profile, current)
        for temperature in (-math.inf, math.inf, math.nan):
            with self.assertRaises(ValueError):
                evaluate_battery(profile, 1, temperature)
