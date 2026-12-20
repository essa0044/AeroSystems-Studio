import json
import unittest
from dataclasses import replace
from math import sqrt

from aerostudio import aero_experiment, datasets, endurance, endurance_uncertainty as eu


class EnduranceUncertaintyTests(unittest.TestCase):
    def test_method_1_golden_replay_and_method_2_thermal_width(self):
        from aerostudio import drive_limits

        case = endurance.EnduranceCase()
        old = eu.run(case, 15, draws=8, seed=57, version=1)
        self.assertEqual(
            old.fingerprint, "ef83dfbcd34f83bf5e600942dd6967c88b8c28135b61dec9b0c45c9fe3a4ea8b"
        )
        self.assertEqual(old.bands["motor_temperature_c"].p05, 43.00246685649972)
        self.assertNotIn("motor_thermal", {i.key for i in old.inputs})
        self.assertEqual(eu.replay(case, eu.BandResult.from_dict(old.to_dict())), old)
        limits = drive_limits.DriveLimits(motor_k_per_w=5)
        new = eu.run(case, 15, draws=8, seed=57, limits=limits)
        self.assertEqual(new.version, 2)
        thermal = {i.key: i for i in new.inputs}["motor_thermal"]
        self.assertEqual(
            (thermal.nominal, thermal.lower, thermal.upper, thermal.unit), (5, 4, 6, "K/W")
        )
        self.assertEqual(eu.replay(case, eu.BandResult.from_dict(new.to_dict())), new)
        self.assertNotEqual(new.fingerprint, eu.fingerprint(case, 15, limits, version=1))
        new_default = eu.run(case, 15, draws=8, seed=57)
        for key in ("endurance_min", "range_km", "pack_power_w"):
            self.assertEqual(new_default.bands[key].p05, old.bands[key].p05)
            self.assertEqual(new_default.bands[key].p95, old.bands[key].p95)
        self.assertNotEqual(
            new_default.bands["motor_temperature_c"], old.bands["motor_temperature_c"]
        )

    def test_unsupported_method_rejected(self):
        case = endurance.EnduranceCase()
        for version in (0, 3, True, "1"):
            with self.subTest(version=version), self.assertRaises(ValueError):
                eu.run(case, 15, draws=1, version=version)
        saved = eu.run(case, 15, draws=1).to_dict()
        saved["version"] = 3
        with self.assertRaises(ValueError):
            eu.BandResult.from_dict(saved)

    def test_seed_zero_and_round_trip(self):
        case = endurance.EnduranceCase()
        nominal = endurance.chain(case, 15)
        result = eu.run(case, 15, draws=8, seed=3, spread=0)
        self.assertEqual(result.bands["endurance_min"].p05, nominal.endurance_min)
        self.assertEqual(result, eu.BandResult.from_dict(result.to_dict()))
        self.assertEqual(result, eu.replay(case, result))
        self.assertEqual(result, eu.run(case, 15, draws=8, seed=3, spread=0))
        with self.assertRaises(ValueError):
            eu.replay(replace(case, motors=2), result)

    def test_cancel_and_refusals(self):
        case = endurance.EnduranceCase()
        with self.assertRaises(eu.Cancelled):
            eu.run(case, 15, draws=4, cancelled=lambda: True)
        result = eu.run(case, 1, draws=4)
        self.assertEqual(result.refused, 4)
        self.assertIsNone(result.bands["endurance_min"].p05)

    def test_fitted_temperature_unavailable(self):
        result = eu.run(endurance.EnduranceCase(), 15, draws=4)
        self.assertEqual(result.refused + result.accepted, 4)
        self.assertIsNotNone(result.bands["pack_power_w"].p05)

    def test_bad_settings_rejected(self):
        for settings in (
            dict(draws=True),
            dict(draws=eu.MAX_DRAWS + 1),
            dict(seed=-1),
            dict(seed=2**64),
            dict(spread=float("nan")),
            dict(spread=4),
        ):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                eu.run(endurance.EnduranceCase(), 15, **settings)
        saved = eu.run(endurance.EnduranceCase(), 15, draws=2).to_dict()
        saved["accepted"] = True
        with self.assertRaises(ValueError):
            eu.BandResult.from_dict(saved)

    def test_measured_flights_expose_coverage_limits(self):
        from aerostudio import measured_flights

        for key in ("atlantiksolar-nights", "skywalker-x8"):
            flight = measured_flights.flight(key)
            for point in measured_flights.result(key).points:
                case = replace(
                    flight.case, wing=replace(flight.case.wing, altitude_m=point.altitude_m)
                )
                result = eu.run(case, point.airspeed_m_s, draws=128)
                band = result.bands["pack_power_w"]
                low = band.p05 + flight.settings.avionics_power_w
                high = band.p95 + flight.settings.avionics_power_w
                if key == "skywalker-x8":
                    # The published drag estimate misses the measured power even with these priors.
                    self.assertGreater(point.measured_power_w, high)
                else:
                    self.assertLess(low, point.measured_power_w + 2)
                    self.assertGreater(high, point.measured_power_w)

    def test_motor_fit_temperature_unavailable(self):
        from aerostudio import endurance
        from pathlib import Path
        from aerostudio import measured_import

        path = (
            Path(__file__).resolve().parents[1] / "examples" / "measured" / "thrust-stand-sweep.csv"
        )
        fit = endurance.fit_thrust_stand(measured_import.import_file(path), 0.30)
        case = replace(endurance.EnduranceCase(), motor_fit=fit)
        result = eu.run(case, 15, draws=4)
        self.assertIsNone(result.bands["motor_temperature_c"].p05)
        self.assertNotIn("motor_thermal", {i.key for i in result.inputs})

    def test_huge_integer_speed_is_rejected(self):
        with self.assertRaises(ValueError):
            eu.run(endurance.EnduranceCase(), 10**400, draws=1)

    def test_whole_aircraft_inputs_exclude_span_efficiency(self):
        from aerostudio.drag_coefficients import DragCoefficients

        polar = DragCoefficients(
            0.03, 0.05, 0.4, (0.1, 1.5), (10, 25), 0, "Estimated", "Test coefficients"
        )
        case = replace(endurance.EnduranceCase(), aircraft_polar=polar)
        inputs = {i.key: i for i in eu.assumptions(case, 15)}
        self.assertNotIn("span", inputs)
        self.assertEqual(inputs["parasite"].unit, "m²")
        self.assertEqual(inputs["kv"].unit, "rpm/V")
        result = eu.run(case, 15, draws=4)
        self.assertEqual(result, eu.BandResult.from_dict(result.to_dict()))

    def test_input_widths_follow_their_evidence(self):
        inputs = {i.key: i for i in eu.assumptions(endurance.EnduranceCase(), 15)}
        bounds = {key: (i.lower, i.upper) for key, i in inputs.items()}
        # docs/uncertainty.md, "Electric endurance bands": ±20 % where nothing was measured, ±0.10 of span
        # efficiency, ±0.05 of controller efficiency up to 1, and √3 × 4.6 % of NASA RW3's charge.
        for key, nominal in (("parasite", 0.006), ("ct", 1), ("cp", 1), ("kv", 700), ("i0", 0.6)):
            with self.subTest(key=key):
                self.assertAlmostEqual(bounds[key][0], 0.8 * nominal, places=12)
                self.assertAlmostEqual(bounds[key][1], 1.2 * nominal, places=12)
        self.assertEqual(bounds["span"], (0.85 - 0.10, 0.85 + 0.10))
        self.assertEqual(bounds["controller"], (0.95 - 0.05, 1.0))
        self.assertEqual(bounds["charge"], (1 - sqrt(3) * 0.046, 1 + sqrt(3) * 0.046))
        # The E387 equal-lift RMS at the default wing's Reynolds number, about 17 %.
        self.assertAlmostEqual(inputs["section"].upper - 1, 0.1709, places=4)
        self.assertEqual(inputs["section"].basis, "E387 equal-lift withheld RMS")
        apc = replace(endurance.EnduranceCase(), propeller=endurance.apc_reference_propeller())
        shaft = {i.key: i for i in eu.assumptions(apc, 15)}["shaft"]
        self.assertEqual(
            (shaft.lower, shaft.upper), (1 - eu.APC_POWER_WIDTH, 1 + eu.APC_POWER_WIDTH)
        )
        self.assertEqual(shaft.basis, "APC equal-thrust withheld RMS")

    def test_the_propeller_width_is_the_registered_error(self):
        # A changed register entry must change the band's version too, so the two are tied here.
        (check,) = [
            check
            for check in datasets.entry("uiuc-apc-4991")["withheld"]
            if check["statistic"] == "propeller_power_rmse_percent"
        ]
        self.assertEqual((check["error"], check["unit"]), (1.64, "%"))
        self.assertEqual(eu.APC_POWER_WIDTH, sqrt(3) * round(check["error"] / 100, 3))

    def test_refusals_that_differ_only_in_their_numbers_are_counted_together(self):
        # 900 rpm/V on two cells is short of voltage in about a quarter of the draws, each by its own amount.
        case = replace(
            endurance.EnduranceCase(), series_cells=2, parallel_cells=8, motor_kv_rpm_per_v=900
        )
        result = eu.run(case, 15, draws=32, seed=3)
        self.assertEqual((result.refused, len(result.refusals)), (9, 9))
        groups = eu.refusal_groups(result.refusals)
        self.assertEqual([(draws, reasons) for _, draws, reasons in groups], [(8, 8), (1, 1)])
        self.assertTrue(groups[0][0].startswith("The motor needs 6.48 V, more than the 6.40 V"))
        self.assertIn("exceeds the momentum-theory limit", groups[1][0])
        # Each draw keeps its own numbers in the result.
        self.assertEqual(sum(count for _, count in result.refusals), 9)

    def test_a_saved_band_with_corrected_wording_still_replays(self):
        case = replace(
            endurance.EnduranceCase(), series_cells=2, parallel_cells=8, motor_kv_rpm_per_v=900
        )
        result = eu.run(case, 15, draws=32, seed=3)
        options = {
            "version": result.version,
            "draws": result.draws,
            "seed": result.seed,
            "spread": result.spread,
        }
        text = json.dumps(result.to_dict())
        self.assertIn("choose a higher Kv", text)
        for written, opens in (("choose a lower Kv", True), ("choose a bigger Kv", False)):
            saved = json.loads(text.replace("choose a higher Kv", written))
            with self.subTest(written=written):
                if opens:
                    fresh = aero_experiment.replay_band(case, 15, result.limits, options, saved)
                    self.assertEqual(fresh, result)
                else:
                    with self.assertRaisesRegex(
                        ValueError, "cannot reproduce the saved experiment"
                    ):
                        aero_experiment.replay_band(case, 15, result.limits, options, saved)
