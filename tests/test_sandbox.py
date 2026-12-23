"""One flight in the Sandbox (aerostudio/sandbox.py), and the types and units that its parts share."""

import unittest
from dataclasses import astuple, replace
from math import hypot, isfinite, nan, sqrt
from unittest.mock import patch

from aerostudio import sandbox
from aerostudio.sandbox import FT_PER_M, Sandbox, landing, usual_setup
from aerostudio.sandbox_fleet import craft
from aerostudio.sandbox_types import Law, SandboxError
from aerostudio.sandbox_units import UNITS, say_heading, say_share, say_side

G = 9.80665


def start(key, **changes):
    return Sandbox(craft(key), usual_setup(craft(key), **changes))


def changed_in_the_air(key, seconds=40, **changes):
    box = start(key)
    box.change(**changes)
    box.advance(seconds)
    return box


class StartTests(unittest.TestCase):
    def test_a_start_outside_the_ranges_is_refused_in_the_units_of_the_page(self):
        cessna = craft("c172p")
        for changes, units, said in (
            ({"altitude_m": 10}, "metric", "between 300 m and 2,000 m here"),
            ({"speed_m_s": nan}, "metric", "between 137 km/h and 198 km/h here"),
            ({"speed_m_s": 90}, "aviation", "between 74 kt and 107 kt here"),
        ):
            with self.subTest(changes), self.assertRaisesRegex(SandboxError, said):
                Sandbox(cessna, usual_setup(cessna, **changes), UNITS[units])

    def test_a_start_that_cannot_be_flown_is_refused_with_advice(self):
        for key, changes in (
            ("c172p", {"wing": 0.5, "load_kg": 1700}),  # about three times its weight
            ("SGS", {"wing": 0.5}),  # sinks flat in a deep stall, at just the right speed
            ("F450", {"power": 0.0}),
            ("c172p", {"wing": nan}),  # from inside JSBSim
        ):
            with (
                self.subTest(key, **changes),
                self.assertRaisesRegex(SandboxError, "^With these changes .* Take some of them"),
            ):
                start(key, **changes)
        fast = replace(craft("F450"), speed_m_s=(0, 60, 0))
        with self.assertRaisesRegex(SandboxError, "^The F450 .* Start at another height or speed"):
            Sandbox(fast, usual_setup(fast, speed_m_s=60))

    def test_a_law_must_say_how_it_flies(self):
        law = Law(None, craft("SGS"))
        for method in (law.begin, law.stick):
            with self.subTest(method.__name__), self.assertRaises(NotImplementedError):
                method(*(None,) * (method == law.begin))
        with self.assertRaises(NotImplementedError):
            law.steer(None, 0.1)


class PhysicsTests(unittest.TestCase):
    def assert_steady(self, state):
        self.assertAlmostEqual(state.lift_n / (state.mass_kg * G), 1, delta=0.01)
        self.assertAlmostEqual(state.load_factor_g, 1, delta=0.01)

    def test_a_bigger_wing_carries_the_same_weight_at_a_smaller_angle(self):
        usual = start("c172p").state
        for state in (
            start("c172p", wing=1.5).state,
            changed_in_the_air("c172p", wing=1.5).state,
        ):
            self.assert_steady(state)
            self.assertAlmostEqual(state.airspeed_m_s, usual.airspeed_m_s, delta=0.2)
            self.assertLess(state.alpha_deg, usual.alpha_deg - 1)

    def test_twice_the_drag_needs_twice_the_thrust(self):
        usual = start("f16").state
        self.assertAlmostEqual(usual.thrust_n / usual.drag_n, 1, delta=0.01)
        for state in (start("f16", drag=2.0).state, changed_in_the_air("f16", drag=2.0).state):
            self.assertAlmostEqual(state.thrust_n / usual.thrust_n, 2, delta=0.03)
            self.assertAlmostEqual(state.drag_n / usual.drag_n, 2, delta=0.03)
            self.assertAlmostEqual(state.altitude_m, usual.altitude_m, delta=2)

    def test_stronger_engines_give_the_same_thrust_at_less_throttle(self):
        usual = start("c172p").state
        for state in (
            start("c172p", power=1.5).state,
            changed_in_the_air("c172p", power=1.5).state,
        ):
            self.assertAlmostEqual(state.thrust_n / usual.thrust_n, 1, delta=0.02)
            self.assertLess(state.throttle, usual.throttle - 0.05)

    def test_without_power_a_fast_jet_glides_at_its_speed(self):
        box = changed_in_the_air("f16", 30, power=0.0)
        self.assertEqual(box.state.thrust_n, 0)
        self.assertLess(box.state.climb_m_s, -20)
        self.assertAlmostEqual(box.state.airspeed_m_s, box.setup.speed_m_s, delta=5)

    def test_a_load_needs_more_lift_and_can_be_let_go(self):
        usual = start("A320").state
        box = start("A320", load_kg=12_000)
        self.assertAlmostEqual(box.state.mass_kg, usual.mass_kg + 12_000, delta=200)
        self.assertGreater(box.state.alpha_deg, usual.alpha_deg + 0.5)
        self.assert_steady(box.state)
        box.carry(0)
        box.advance(0.1)
        self.assertAlmostEqual(box.state.mass_kg, usual.mass_kg, delta=200)

    def test_with_the_balance_aft_the_elevator_pulls_less(self):
        front, usual, aft = (
            start("Boeing314", balance=balance).state.elevator for balance in (-0.05, 0.0, 0.05)
        )
        self.assertGreater(front, usual + 0.03)
        self.assertLess(aft, usual - 0.03)


class AirTests(unittest.TestCase):
    def test_a_wind_changes_the_way_over_the_ground_and_not_the_airspeed(self):
        for from_deg, faster in ((0, -10), (180, 10)):
            in_the_air = start("c172p")
            in_the_air.set_wind(10, from_deg)
            in_the_air.advance(60)
            for box in (start("c172p", wind_m_s=10, wind_from_deg=from_deg), in_the_air):
                state = box.state
                self.assertAlmostEqual(state.airspeed_m_s, box.setup.speed_m_s, delta=0.2)
                over_ground = state.ground_speed_m_s - state.true_airspeed_m_s
                self.assertAlmostEqual(over_ground, faster, delta=0.2)
        box = start("Boeing314", wind_m_s=10, wind_from_deg=90)
        box.advance(20)
        self.assertAlmostEqual(box.state.east_m, -200, delta=5)
        self.assertAlmostEqual(box.state.heading_deg, 0, delta=1)

    def test_a_strong_wind_from_behind_does_not_stall_a_slow_glider(self):
        least = craft("SGS").speed_m_s[0]
        in_the_air = start("SGS", speed_m_s=least)
        in_the_air.set_wind(25, 180)
        in_the_air.advance(60)
        for box in (start("SGS", speed_m_s=least, wind_m_s=25, wind_from_deg=180), in_the_air):
            self.assertAlmostEqual(box.state.airspeed_m_s, least, delta=0.5)
            self.assertGreater(box.state.climb_m_s, -2)
            self.assertAlmostEqual(
                box.state.ground_speed_m_s - box.state.true_airspeed_m_s, 25, delta=0.5
            )

    def test_a_gust_comes_from_the_right_and_lifts(self):
        box = start("c172p")
        box.pilot.hold_heading_deg = 90
        box.advance(40)  # right is where the right wing points, whatever the heading
        self.assertAlmostEqual(box.state.heading_deg, 90, delta=2)
        box.gust(from_right_m_s=5)
        box.advance(2)
        self.assertGreater(max(state.beta_deg for state in box.history[-20:]), 3)
        self.assertGreater(min(state.beta_deg for state in box.history[-20:]), -3)
        box.advance(20)
        calm = box.state
        box.gust(up_m_s=5)
        box.advance(2)
        self.assertGreater(max(state.load_factor_g for state in box.history[-20:]), 1.5)
        self.assertGreater(box.state.altitude_m, calm.altitude_m + 1)
        self.assertEqual(box.fdm["atmosphere/gust-down-fps"], 0)  # it has gone

    def rough(self, key, share, seconds):
        """The root mean square of the vertical wind in ft/s, and the loads."""
        box, wind = start(key, turbulence=share), []
        for _ in range(round(seconds * 10)):
            box.advance(0.1)
            wind.append(box.fdm["atmosphere/total-wind-down-fps"])
        loads = [state.load_factor_g for state in box.history]
        return sqrt(sum(each**2 for each in wind) / len(wind)), max(loads) - min(loads)

    def test_turbulence_is_as_strong_as_the_standard_says(self):
        """Below 1000 ft, MIL-F-8785C has a tenth of the wind at 20 ft: 25 ft/s for light, 75 for severe."""
        low = replace(craft("c172p"), altitude_m=(100, 300, 300))
        self.assertLessEqual(low.altitude_m[2] * FT_PER_M, 1000)
        for share, wanted in ((1 / 3, 2.5), (1.0, 7.5)):
            found, _ = self.rough("c172p", share, 150)
            self.assertAlmostEqual(found / wanted, 1, delta=0.2)
        (light, bumps), (severe, shocks) = (self.rough("A320", share, 40) for share in (1 / 3, 1))
        self.assertGreater(light, 0.5)
        self.assertGreater(severe, 4 * light)
        self.assertGreater(bumps, 0.05)
        self.assertGreater(shocks, 4 * bumps)

    def test_the_dial_of_the_page_gives_light_moderate_and_severe(self):
        box = start("F450")
        for share, severity in ((1 / 3, 3), (0.67, 4), (2 / 3, 4), (1, 6), (5, 6)):
            box.set_turbulence(share)
            self.assertEqual(box.fdm[f"{sandbox.MILSPEC}/severity"], severity)
        self.assertEqual(box.fdm[f"{sandbox.MILSPEC}/windspeed_at_20ft_AGL-fps"], 75)
        box.advance(1)
        self.assertNotEqual(box.fdm["atmosphere/total-wind-down-fps"], 0)
        box.set_turbulence(0)
        box.advance(1)
        self.assertEqual(box.fdm["atmosphere/total-wind-down-fps"], 0)


class FlightTests(unittest.TestCase):
    def test_the_same_start_and_wishes_give_the_same_flight(self):
        def fly(key, pieces):
            box = start(key, turbulence=1.0, wind_m_s=5)
            for seconds in pieces:
                box.advance(seconds)
            box.change(drag=1.5)
            box.gust(up_m_s=3, from_right_m_s=2)
            box.advance(5)
            return box.history

        for key in ("c172p", "f16", "F450"):
            with self.subTest(key):
                self.assertEqual(fly(key, (5,)), fly(key, (1, 0.5, 2.5, 1)))

    def test_there_are_ten_records_a_second_whatever_the_steps(self):
        box, flown = start("c172p"), 0.0
        for seconds in (*(0.033,) * 40, 0.25, 0.004, 1.0, 0.75):
            box.advance(seconds)
            flown += seconds
            self.assertEqual(box.state.time_s, box.time_s)  # never one from before
            self.assertAlmostEqual(box.time_s, flown, delta=box.step_s + 1e-9)
        times = [state.time_s for state in box.history]
        self.assertEqual(len(times), 1 + int(box.time_s / sandbox.RECORD_S + 1e-6))
        for number, time_s in enumerate(times):
            self.assertAlmostEqual(time_s, number * sandbox.RECORD_S)

    def test_a_long_flight_keeps_fewer_records_at_equal_distances(self):
        box = start("F450")
        with patch.object(sandbox, "MOST_RECORDS", 40):
            for _ in range(300):
                box.advance(0.1)
                self.assertLess(len(box.history), 40)
        times = [state.time_s for state in box.history]
        steps = [after - before for before, after in zip(times, times[1:])]
        self.assertAlmostEqual(min(steps), max(steps))
        self.assertEqual(times[0], 0)
        self.assertGreater(times[-1], 28)

    def test_a_flight_ends_at_the_ground_and_then_stands_still(self):
        box = start("c172p", altitude_m=300)
        pilot = box.pilot
        pilot.hold_altitude_m = pilot.hold_speed_m_s = None
        pilot.pitch_deg, pilot.throttle = -30, 0
        box.advance(60)
        end, records = box.state, len(box.history)
        self.assertRegex(box.over, r"^Hit the ground at \d+ km/h, sinking at \d+\.\d m/s\.$")
        self.assertLess(end.height_m, 3)
        self.assertIs(box.history[-1], end)
        self.assertLess(box.history[-2].time_s, end.time_s)
        self.assertIs(box.advance(10), end)
        self.assertEqual((len(box.history), box.time_s), (records, end.time_s))

    def test_a_soft_landing_is_called_one(self):
        box = start("F450", altitude_m=2)
        box.pilot.hold_altitude_m = 0
        box.advance(30)
        self.assertRegex(box.over, r"^Landed softly, at 0\.\d m/s downwards\.$")

    def test_every_way_to_meet_the_ground_has_its_sentence(self):
        airliner, metric = craft("A320"), UNITS["metric"]
        good = replace(
            start("F450").state,
            climb_m_s=-1,
            pitch_deg=4,
            gear=1.0,
            airspeed_m_s=75,
            ground_speed_m_s=80,
        )
        for changes, said in (
            ({}, "Landed softly, at 1.0 m/s downwards."),
            ({"climb_m_s": 0.1}, "Landed softly, at 0.0 m/s downwards."),
            (
                {"climb_m_s": -2.5},
                "Landed hard, at 2.5 m/s downwards. A real aircraft would need a check.",
            ),
            (
                {"airspeed_m_s": 150},
                "Touched down at 540 km/h. That is too fast for a landing, because at this speed it "
                "still flies.",
            ),
            ({"gear": 0.0}, "Down without landing gear, at 288 km/h."),
            ({"pitch_deg": -8}, "Touched the ground nose first."),
            ({"pitch_deg": 25}, "Touched the ground tail first."),
            ({"bank_deg": -15}, "Touched the ground on its side."),
            (
                {"climb_m_s": -60, "bank_deg": 40},
                "Hit the ground at 360 km/h, sinking at 60.0 m/s.",
            ),
        ):
            with self.subTest(changes):
                self.assertEqual(landing(airliner, replace(good, **changes), metric), said)
        fast = replace(good, airspeed_m_s=150)
        self.assertIn("softly", landing(craft("ZLT-NT"), fast, metric))  # no wing carries it
        self.assertEqual(
            landing(airliner, replace(good, climb_m_s=-60), UNITS["aviation"]),
            "Hit the ground at 194 kt, sinking at 11,811 ft/min.",
        )

    def test_a_model_that_loses_its_numbers_ends_the_flight_with_a_sentence(self):
        for key, harm in (
            ("c172p", lambda box: box.change(wing=nan)),
            ("c172p", lambda box: box.gust(up_m_s=1e6)),  # once took this for a soft landing
            ("F450", lambda box: box.set_wind(nan, 0)),
        ):
            box = start(key)
            box.advance(1)
            harm(box)
            box.advance(20)
            self.assertIn("cannot go on from here", box.over)
            self.assertTrue(all(isfinite(value) for value in astuple(box.state)[:-1]))
            self.assertIs(box.history[-1], box.state)


class EngineTests(unittest.TestCase):
    def test_all_engines_stop_and_start_again(self):
        """Pistons, one of them hard to start again, a jet and a pair of turboprops."""
        for key in ("c172p", "pa28", "f16", "DHC6"):
            with self.subTest(key):
                box = start(key)
                usual = box.state
                box.fail()
                box.advance(10)
                self.assertFalse(any(box.state.engines))
                self.assertLess(abs(box.state.thrust_n), 0.02 * usual.thrust_n)
                box.restart()
                box.advance(60)
                self.assertTrue(all(box.state.engines))
                self.assertAlmostEqual(box.state.altitude_m, usual.altitude_m, delta=10)

    def test_one_engine_of_several_stops_and_starts_while_the_others_run(self):
        box = start("Boeing314")
        usual = box.state

        def thrusts():
            return [box.fdm[f"propulsion/engine[{number}]/thrust-lbs"] for number in range(4)]

        box.fail(1)
        box.advance(15)
        self.assertEqual(box.state.engines, (True, False, True, True))
        stopped, *others = sorted(thrusts())
        self.assertAlmostEqual(stopped, 0, delta=10)
        self.assertGreater(min(others), usual.thrust_n / 5)
        box.restart()
        box.advance(60)
        self.assertEqual(box.state.engines, (True,) * 4)
        self.assertAlmostEqual(max(thrusts()), min(thrusts()), delta=10)
        self.assertAlmostEqual(box.state.altitude_m, usual.altitude_m, delta=3)


class UnitTests(unittest.TestCase):
    def test_numbers_are_said_in_the_units_that_the_person_chose(self):
        metric, aviation = UNITS["metric"], UNITS["aviation"]
        self.assertEqual(
            (metric.say_speed(50), metric.say_height(1500), metric.say_climb(-2.04)),
            ("180 km/h", "1,500 m", "-2.0 m/s"),
        )
        self.assertEqual(
            (aviation.say_speed(50), aviation.say_height(1500), aviation.say_climb(-2.04)),
            ("97 kt", "4,921 ft", "-402 ft/min"),
        )

    def test_headings_sides_and_shares(self):
        self.assertEqual(
            [say_heading(value) for value in (0, 44.6, 337.6, 359.7, -90)],
            ["0° north", "45° north-east", "338° north", "0° north", "270° west"],
        )
        self.assertEqual(
            [say_side(value, "°", "left", "right", "level") for value in (-20, 5.2, 0.3)],
            ["20° left", "5° right", "level"],
        )
        self.assertEqual(say_share(1.05), "105 %")


if __name__ == "__main__":
    unittest.main()
