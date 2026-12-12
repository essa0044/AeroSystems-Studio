import math
import unittest

from aerostudio.flight import FlightCase, run_flight

EARTH_RADIUS_M = 6371008.8  # mean radius; ample for drifts of a few hundred metres
DEFAULT_EQUIPMENT_KG = 42.2  # the default aircraft's installed equipment, carried at the baggage station


def east_m(result):
    """East displacement over the run, from the change in longitude."""
    start, end = result.samples[0], result.samples[-1]
    return (math.radians(end.longitude_deg - start.longitude_deg) * EARTH_RADIUS_M
            * math.cos(math.radians(start.latitude_deg)))


def signed_heading(degrees):
    """Heading as -180 to 180 degrees, so that small turns either side of north compare simply."""
    return (degrees + 180) % 360 - 180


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


class GoldenFlightTests(unittest.TestCase):
    """Reference results from JSBSim 1.3.3 (review finding FS-3).

    A JSBSim upgrade, a changed wind convention or a changed trim would otherwise alter results
    unnoticed. The tolerances allow for floating-point differences between platforms.
    """

    def test_default_throttle_reduction_descends_in_a_gentle_right_turn(self):
        # Ailerons and rudder stay at their cruise-trim positions, so the power change rolls and yaws
        # the aircraft (review finding FS-1). Measured: -255.7 ft, heading 31.7 deg, bank +8.6 deg, 334 m east.
        result = run_flight(FlightCase(payload_kg=DEFAULT_EQUIPMENT_KG))
        start, end = result.samples[0], result.samples[-1]
        self.assertAlmostEqual(end.altitude_ft - start.altitude_ft, -255.7, delta=5)
        self.assertAlmostEqual(end.heading_deg, 31.7, delta=2)
        self.assertAlmostEqual(end.bank_deg, 8.6, delta=1.5)
        self.assertAlmostEqual(east_m(result), 334, delta=25)

    def test_held_trim_flies_straight_and_level_in_calm_air(self):
        # Measured over 90 s: +0.5 ft, 1.6 m west, heading 359.9 deg.
        result = run_flight(FlightCase(payload_kg=DEFAULT_EQUIPMENT_KG, duration_s=90, power_step=False))
        start, end = result.samples[0], result.samples[-1]
        self.assertLess(abs(end.altitude_ft - start.altitude_ft), 1)
        self.assertLess(abs(east_m(result)), 5)
        self.assertLess(abs(signed_heading(end.heading_deg)), 0.5)

    def test_wind_toward_the_east_carries_the_aircraft_east(self):
        # Measured over 90 s: 367 m east, while the aircraft weathervanes up to 7.5 deg into the wind.
        result = run_flight(FlightCase(payload_kg=DEFAULT_EQUIPMENT_KG, duration_s=90, power_step=False,
                                       crosswind_kt=15))
        longitudes = [s.longitude_deg for s in result.samples[5:]]  # from the start of the wind ramp
        self.assertEqual(longitudes, sorted(set(longitudes)))
        self.assertGreater(east_m(result), 300)
        self.assertAlmostEqual(east_m(result), 367, delta=25)
        self.assertAlmostEqual(min(signed_heading(s.heading_deg) for s in result.samples), -7.5, delta=1)


if __name__ == "__main__":
    unittest.main()
