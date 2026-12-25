import math
import unittest
from dataclasses import replace

from aerostudio.flight import (
    AILERON_LIMIT_NORM,
    DT_HZ,
    FlightCase,
    WingsLevelHold,
    comparison_case,
    run_flight,
)

EARTH_RADIUS_M = 6371008.8  # mean radius; ample for drifts of a few hundred metres
M_S_PER_KT = 1852 / 3600
DEFAULT_EQUIPMENT_KG = (
    42.2  # the default aircraft's installed equipment, carried at the baggage station
)


def east_m(result):
    """East displacement over the run, from the change in longitude."""
    start, end = result.samples[0], result.samples[-1]
    return (
        math.radians(end.longitude_deg - start.longitude_deg)
        * EARTH_RADIUS_M
        * math.cos(math.radians(start.latitude_deg))
    )


def signed_heading(degrees):
    """Heading as -180 to 180 degrees, so that small turns either side of north compare simply."""
    return (degrees + 180) % 360 - 180


class ReferenceFlightTests(unittest.TestCase):
    def test_comparison_cases_use_stock_loading_and_each_trainers_cruise_speed(self):
        for aircraft, airspeed in (("c172p", 95), ("J3Cub", 65)):
            with self.subTest(aircraft=aircraft):
                self.assertEqual(
                    comparison_case(aircraft),
                    FlightCase(
                        aircraft=aircraft,
                        altitude_ft=3000,
                        airspeed_kcas=airspeed,
                        duration_s=40,
                        payload_kg=0.0,
                        power_step=True,
                        crosswind_kt=0,
                        wings_level=False,
                    ),
                )
        with self.assertRaisesRegex(ValueError, "Unknown reference aircraft"):
            comparison_case("unknown")

    def test_comparison_observer_sees_trim_and_every_step_without_changing_results(self):
        for aircraft in ("c172p", "J3Cub"):
            with self.subTest(aircraft=aircraft):
                case = comparison_case(aircraft)
                observations = []

                def observe(fdm, step):
                    observations.append((step, fdm.get_sim_time(), fdm["fcs/throttle-cmd-norm"]))

                result = run_flight(case, observe_step=observe)
                self.assertEqual(result, run_flight(case))
                self.assertEqual(
                    [step for step, _, _ in observations], list(range(case.duration_s * DT_HZ + 1))
                )
                for step, time_s, _ in observations:
                    self.assertAlmostEqual(time_s, step / DT_HZ, places=8)
                throttle = observations[0][2]
                self.assertGreater(throttle, 0.15)
                self.assertEqual(observations[5 * DT_HZ][2], throttle)
                self.assertAlmostEqual(observations[5 * DT_HZ + 1][2], throttle - 0.15)
                self.assertAlmostEqual(observations[-1][2], throttle - 0.15)

    def test_cub_has_its_own_trim_mass_and_supported_controls(self):
        case = FlightCase(aircraft="J3Cub", altitude_ft=3000, airspeed_kcas=65, power_step=False)
        held = run_flight(case)
        self.assertAlmostEqual(held.mass_kg, 438.72, delta=0.02)
        self.assertAlmostEqual(held.cg_y_in, 0)
        self.assertAlmostEqual(held.samples[-1].altitude_ft, 3000, delta=2)
        self.assertAlmostEqual(held.samples[-1].airspeed_kcas, 65, delta=0.1)
        stepped = run_flight(replace(case, power_step=True))
        self.assertAlmostEqual(stepped.samples[5].throttle, stepped.samples[0].throttle)
        self.assertAlmostEqual(stepped.samples[6].throttle, stepped.samples[0].throttle - 0.15)
        self.assertAlmostEqual(stepped.samples[-1].altitude_ft, 2877.6, delta=2)
        self.assertAlmostEqual(stepped.samples[-1].bank_deg, 5.95, delta=0.15)
        for change, message in (
            ({"payload_kg": 1}, "no equipment loading station"),
            ({"wings_level": True}, "Cessna 172P only"),
            ({"airspeed_kcas": 95}, "60–67 KCAS"),
        ):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                run_flight(replace(case, **change))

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
        self.assertAlmostEqual(
            loaded.samples[6].throttle, loaded.samples[0].throttle - 0.15, places=6
        )
        self.assertLess(loaded.samples[-1].altitude_ft, loaded.samples[0].altitude_ft - 5)

    def test_out_of_range_baggage_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "54 kg"):
            run_flight(FlightCase(payload_kg=55))

    def test_recorded_wind_and_aerodynamic_measurements(self):
        flight = run_flight(FlightCase(duration_s=15, crosswind_kt=10))
        for i, kt in ((0, 0), (5, 0), (7, 4), (10, 10), (15, 10)):
            self.assertAlmostEqual(flight.samples[i].east_wind_kt, kt, places=5)
        for s in flight.samples:
            calculated = 0.5 * s.density_kg_m3 * s.true_airspeed_m_s**2
            self.assertAlmostEqual(calculated, s.dynamic_pressure_pa, delta=0.01)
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
        result = run_flight(
            FlightCase(payload_kg=DEFAULT_EQUIPMENT_KG, duration_s=90, power_step=False)
        )
        start, end = result.samples[0], result.samples[-1]
        self.assertLess(abs(end.altitude_ft - start.altitude_ft), 1)
        self.assertLess(abs(east_m(result)), 5)
        self.assertLess(abs(signed_heading(end.heading_deg)), 0.5)

    def test_wind_toward_the_east_carries_the_aircraft_east(self):
        # Measured over 90 s: 367 m east, while the aircraft weathervanes up to 7.5 deg into the wind.
        result = run_flight(
            FlightCase(
                payload_kg=DEFAULT_EQUIPMENT_KG, duration_s=90, power_step=False, crosswind_kt=15
            )
        )
        longitudes = [
            s.longitude_deg for s in result.samples[5:]
        ]  # from the start of the wind ramp
        self.assertEqual(longitudes, sorted(set(longitudes)))
        self.assertGreater(east_m(result), 300)
        self.assertAlmostEqual(east_m(result), 367, delta=25)
        self.assertAlmostEqual(
            min(signed_heading(s.heading_deg) for s in result.samples), -7.5, delta=1
        )


class LateralFlightTests(unittest.TestCase):
    """Channels and the optional wings-level hold that explain the default turn (review finding FS-1)."""

    def test_sample_times_are_exact_whole_seconds(self):
        # Times used to accumulate 1/60 s steps, giving values such as 6.9999999999999805 (FS-5).
        result = run_flight(FlightCase(duration_s=15, power_step=False))
        self.assertEqual([s.time_s for s in result.samples], [float(t) for t in range(16)])

    def test_trim_holds_right_aileron_against_torque_and_the_left_seat_pilot(self):
        result = run_flight(FlightCase(payload_kg=DEFAULT_EQUIPMENT_KG))
        self.assertAlmostEqual(
            result.cg_y_in, -1.28, delta=0.01
        )  # the 180 lb pilot sits 14 in left
        trim = result.samples[0].aileron_cmd_norm
        self.assertAlmostEqual(trim, 0.036, delta=0.002)  # positive rolls right
        self.assertEqual({s.aileron_cmd_norm for s in result.samples}, {trim})  # held throughout
        for s in result.samples:  # in calm air the ground track follows the heading
            self.assertLess(abs(signed_heading(s.ground_track_deg - s.heading_deg)), 0.2)
            self.assertLess(abs(s.sideslip_deg), 0.5)

    def test_ground_track_and_sideslip_obey_the_wind_triangle(self):
        result = run_flight(
            FlightCase(
                payload_kg=DEFAULT_EQUIPMENT_KG, duration_s=90, power_step=False, crosswind_kt=15
            )
        )
        for s in result.samples[
            5:
        ]:  # from the start of the wind ramp, while the aircraft weathervanes
            # Positive sideslip means the airflow arrives from the right, so the aircraft moves through
            # the air along its heading plus the sideslip angle. Measured agreement: within 0.03 deg.
            airspeed_kt = s.true_airspeed_m_s / M_S_PER_KT
            through_air = math.radians(s.heading_deg + s.sideslip_deg)
            expected = math.degrees(
                math.atan2(
                    airspeed_kt * math.sin(through_air) + s.east_wind_kt,
                    airspeed_kt * math.cos(through_air),
                )
            )
            self.assertAlmostEqual(signed_heading(s.ground_track_deg - expected), 0, delta=0.1)
        end = result.samples[-1]  # drift angle: asin(15 kt / 100.7 kt) = 8.6 deg
        self.assertAlmostEqual(
            signed_heading(end.ground_track_deg - end.heading_deg), 8.5, delta=0.5
        )

    def test_wings_level_hold_removes_the_turn(self):
        free = run_flight(FlightCase(payload_kg=DEFAULT_EQUIPMENT_KG))
        held = run_flight(FlightCase(payload_kg=DEFAULT_EQUIPMENT_KG, wings_level=True))
        self.assertGreater(free.samples[-1].heading_deg, 25)
        self.assertLess(max(abs(s.bank_deg) for s in held.samples), 0.2)  # measured peak 0.14 deg
        self.assertLess(abs(held.samples[-1].bank_deg), 0.01)
        self.assertLess(abs(signed_heading(held.samples[-1].heading_deg)), 1.5)  # measured 0.55 deg
        commands = [s.aileron_cmd_norm for s in held.samples]
        self.assertGreater(max(commands) - min(commands), 0.001)
        self.assertAlmostEqual(
            held.samples[-1].altitude_ft - held.samples[0].altitude_ft, -244.5, delta=5
        )

    def test_wings_level_hold_does_not_wind_up_at_its_limit(self):
        hold = WingsLevelHold(trim_command=0.0)
        for _ in range(10 * DT_HZ):  # 10 s at 60 deg of left bank saturates the command
            self.assertEqual(hold.command(-60.0), AILERON_LIMIT_NORM)
        self.assertEqual(hold.integral_deg_s, 0.0)
        self.assertEqual(hold.command(0.0), 0.0)  # recovers at once, with no stored integral
        self.assertEqual(hold.command(60.0), -AILERON_LIMIT_NORM)


if __name__ == "__main__":
    unittest.main()
