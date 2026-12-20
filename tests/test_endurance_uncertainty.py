import unittest
from dataclasses import replace

from aerostudio import endurance, endurance_uncertainty as eu


class EnduranceUncertaintyTests(unittest.TestCase):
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
