import unittest

from aerostudio.flight import FlightCase, run_flight


class ReferenceFlightTests(unittest.TestCase):
    def test_cruise_trim_maintains_requested_speed_and_altitude(self):
        case = FlightCase(duration_s=25, power_step=False)
        result = run_flight(case)
        self.assertEqual(len(result.samples), case.duration_s + 1)
        self.assertAlmostEqual(result.samples[0].airspeed_kcas, case.airspeed_kcas, places=4)
        self.assertAlmostEqual(result.samples[-1].time_s, case.duration_s, places=6)
        self.assertLess(abs(result.samples[-1].altitude_ft - case.altitude_ft), 2)
        self.assertLess(abs(result.samples[-1].airspeed_kcas - case.airspeed_kcas), 0.1)

    def test_installed_weight_and_throttle_step_reach_reference_model(self):
        empty = run_flight(FlightCase(duration_s=15))
        loaded = run_flight(FlightCase(payload_kg=10, duration_s=15))
        self.assertAlmostEqual(loaded.mass_kg - empty.mass_kg, 10, places=5)
        self.assertGreater(loaded.cg_in, empty.cg_in)
        self.assertAlmostEqual(loaded.samples[5].throttle, loaded.samples[0].throttle, places=6)
        self.assertAlmostEqual(loaded.samples[6].throttle, loaded.samples[0].throttle - 0.15, places=6)
        self.assertLess(loaded.samples[-1].altitude_ft, loaded.samples[0].altitude_ft - 5)

    def test_out_of_range_baggage_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "54 kg"):
            run_flight(FlightCase(payload_kg=55))

    def test_recorded_wind_and_aerodynamic_measurements(self):
        flight = run_flight(FlightCase(duration_s=15, crosswind_kt=10))
        for i, kt in ((0, 0), (5, 0), (7, 4), (10, 10), (15, 10)):
            self.assertAlmostEqual(flight.samples[i].east_wind_kt, kt, places=5)
        for s in flight.samples:
            calculated = 0.5 * s.density_kg_m3 * s.true_airspeed_m_s ** 2
            self.assertAlmostEqual(calculated, s.dynamic_pressure_pa, delta=.01)
            self.assertGreaterEqual(s.heading_deg, 0)
            self.assertLess(s.heading_deg, 360)
        self.assertGreater(flight.samples[-1].latitude_deg, flight.samples[0].latitude_deg)
