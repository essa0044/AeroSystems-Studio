"""The control laws for the helicopter and the drone (aerostudio/sandbox_rotors.py)."""

import unittest
from math import hypot

from aerostudio.sandbox import Sandbox, usual_setup
from aerostudio.sandbox_fleet import craft

KEYS = ("ah1s", "F450")


def start(key, **changes):
    return Sandbox(craft(key), usual_setup(craft(key), **changes))


def ask(box, **wishes):
    for name, value in wishes.items():
        setattr(box.pilot, name, value)


def heading(box):
    """From -180 to 180 degrees, so that a turn to the left is negative."""
    return (box.state.heading_deg + 180) % 360 - 180


class RotorTests(unittest.TestCase):
    def assert_holds(self, box, height_m=None, speed_m_s=None, delta=0.5):
        state, setup = box.state, box.setup
        self.assertEqual(box.over, "")
        height_m = setup.altitude_m if height_m is None else height_m
        speed_m_s = setup.speed_m_s if speed_m_s is None else speed_m_s
        self.assertAlmostEqual(state.altitude_m, height_m, delta=delta)
        self.assertAlmostEqual(state.airspeed_m_s, speed_m_s, delta=delta)
        self.assertAlmostEqual(heading(box), 0, delta=1)

    def test_height_speed_and_heading_are_held_at_the_ends_of_the_ranges(self):
        for key in KEYS:
            for height in craft(key).altitude_m[:2]:
                for speed in craft(key).speed_m_s[:2]:
                    with self.subTest(key, height=height, speed=speed):
                        box = start(key, altitude_m=height, speed_m_s=speed)
                        box.advance(20)
                        self.assert_holds(box)

    def test_a_gust_is_survived(self):
        for key in KEYS:
            with self.subTest(key):
                box = start(key)
                box.gust(up_m_s=5, from_right_m_s=8, length_s=3)
                box.advance(3)
                self.assertGreater(max(abs(state.bank_deg) for state in box.history), 2)
                self.assertLess(max(abs(state.bank_deg) for state in box.history), 45)
                box.advance(30)
                self.assert_holds(box)

    def test_bank_and_climb_wishes_are_followed(self):
        for key, bank in (("ah1s", 20), ("F450", 10)):
            for side in (1, -1):
                with self.subTest(key, side=side):
                    box = start(key)
                    higher = box.setup.altitude_m + 20
                    ask(box, hold_altitude_m=higher, hold_heading_deg=None, bank_deg=side * bank)
                    box.advance(20)
                    self.assertAlmostEqual(box.state.bank_deg, side * bank, delta=2)
                    self.assertAlmostEqual(box.state.altitude_m, higher, delta=1)
                    self.assertGreater(side * box.state.east_m, 50)
                    ask(box, bank_deg=0)
                    box.advance(20)
                    self.assertAlmostEqual(box.state.bank_deg, 0, delta=3)

    def test_the_nose_sets_the_speed_and_the_throttle_the_climb_without_the_holds(self):
        for key in KEYS:
            with self.subTest(key):
                box = start(key, speed_m_s=10)
                ask(box, hold_speed_m_s=None, pitch_deg=-8)
                box.advance(6)
                self.assertGreater(box.state.airspeed_m_s, 13)
                ask(box, pitch_deg=8)
                box.advance(8)
                self.assertLess(box.state.airspeed_m_s, 11)
                box = start(key)
                ask(box, hold_altitude_m=None, throttle=box.pilot.throttle + 0.1)
                box.advance(5)
                self.assertGreater(box.state.climb_m_s, 1)

    def test_the_pedals_turn_a_hover(self):
        for key in KEYS:
            box = start(key, speed_m_s=0)
            ask(box, hold_heading_deg=None, rudder=0.5)
            box.advance(3)
            self.assertGreater(heading(box), 20)

    def test_the_stick_alone_moves_it(self):
        for key in KEYS:
            with self.subTest(key):
                box = start(key)
                before, before_heading = box.state, heading(box)
                ask(box, direct=True, stick_pitch=0.2, stick_roll=0.2, rudder=0.3)
                box.advance(1)
                self.assertGreater(box.state.pitch_deg, before.pitch_deg + 1)
                self.assertGreater(box.state.bank_deg, before.bank_deg + 1)
                self.assertGreater(heading(box), before_heading + 1)
                before = box.state
                ask(box, stick_pitch=0, stick_roll=0, rudder=0, throttle=0.9)
                box.advance(1)
                self.assertGreater(box.state.climb_m_s, before.climb_m_s + 1)

    def test_more_or_less_power_pulls_along_the_rotors(self):
        """Not along the nose, which would drive them forwards or back."""
        for key in KEYS:
            in_the_air = start(key, altitude_m=300)
            usual = in_the_air.state
            in_the_air.change(power=1.5)
            for box, side in ((start(key, altitude_m=300, power=0.7), 1), (in_the_air, -1)):
                with self.subTest(key, side=side):
                    box.advance(30)
                    self.assert_holds(box)
                    self.assertGreater(side * (box.state.throttle - usual.throttle), 0.05)
                    self.assertAlmostEqual(box.state.thrust_n / usual.thrust_n, 1, delta=0.02)
            in_the_air.change(power=0.4)  # too little: it sinks where it is
            weak = in_the_air.advance(12)
            self.assertLess(weak.climb_m_s, -1)
            self.assertAlmostEqual(weak.ground_speed_m_s, usual.ground_speed_m_s, delta=1.5)
            self.assertLess(max(abs(state.bank_deg) for state in in_the_air.history), 6)

    def test_a_hover_stays_over_its_place_in_a_wind_from_any_side(self):
        for key, speed, sides in (("ah1s", 15, (90,)), ("F450", 25, (0, 90, 270))):
            for from_deg in sides:
                with self.subTest(key, from_deg=from_deg):
                    box = start(key, speed_m_s=0, wind_m_s=speed, wind_from_deg=from_deg)
                    box.advance(20)
                    self.assertLess(hypot(box.state.north_m, box.state.east_m), 3)
                    self.assertAlmostEqual(box.state.true_airspeed_m_s, speed, delta=1)

    def test_the_helicopter_comes_down_softly_without_its_engine(self):
        box = start("ah1s")
        box.fail()
        box.advance(5)
        self.assertEqual(box.state.engines, (False,))
        self.assertLess(box.state.climb_m_s, -3)
        box.advance(90)
        self.assertRegex(box.over, "^Landed ")

    def test_the_engine_of_the_helicopter_starts_again(self):
        box = start("ah1s")
        box.fail()
        box.advance(10)
        box.restart()
        self.assertEqual(box.advance(60).engines, (True,))
        self.assert_holds(box)

    def test_the_drone_needs_all_its_motors(self):
        box = start("F450")
        box.fail(0)
        self.assertEqual(box.advance(0.2).engines, (False, True, True, True))
        box.restart()  # at once, before it has tipped over
        self.assertEqual(box.advance(20).engines, (True,) * 4)
        self.assert_holds(box)
        box.fail(0)
        box.advance(10)
        self.assertRegex(box.over, "^Hit the ground ")


if __name__ == "__main__":
    unittest.main()
