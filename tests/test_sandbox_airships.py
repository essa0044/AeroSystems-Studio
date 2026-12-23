"""The control law for the two airships (aerostudio/sandbox_airships.py)."""

import unittest

from aerostudio.sandbox import Sandbox, usual_setup
from aerostudio.sandbox_fleet import craft

KEYS = ("ZLT-NT", "Submarine_Scout")


def start(key, **changes):
    return Sandbox(craft(key), usual_setup(craft(key), **changes))


def ask(box, **wishes):
    for name, value in wishes.items():
        setattr(box.pilot, name, value)


def heading(box):
    """From -180 to 180 degrees, so that a turn to the left is negative."""
    return (box.state.heading_deg + 180) % 360 - 180


class AirshipTests(unittest.TestCase):
    def test_it_holds_what_it_starts_with_at_the_ends_of_the_ranges(self):
        for key in KEYS:
            (low, high, _), (slow, fast, _) = craft(key).altitude_m, craft(key).speed_m_s
            for height, speed in ((low, fast), (high, slow)):
                with self.subTest(key, height=height, speed=speed):
                    box = start(key, altitude_m=height, speed_m_s=speed)
                    box.advance(60)
                    self.assertEqual(box.over, "")
                    # At its slowest the fins of the Submarine Scout hardly steer it any more.
                    lazy = key == "Submarine_Scout" and speed == slow
                    self.assertAlmostEqual(box.state.altitude_m, height, delta=20 if lazy else 1)
                    self.assertAlmostEqual(box.state.airspeed_m_s, speed, delta=1 if lazy else 0.2)
                    self.assertAlmostEqual(heading(box), 0, delta=1)

    def test_a_flight_with_a_climb_a_turn_and_a_gust(self):
        for key in KEYS:
            with self.subTest(key):
                box = start(key)
                height, speed = box.setup.altitude_m, box.setup.speed_m_s
                box.advance(20)
                self.assertAlmostEqual(box.state.altitude_m, height, delta=1)
                self.assertAlmostEqual(box.state.airspeed_m_s, speed, delta=0.2)
                ask(box, hold_altitude_m=height + 15)
                box.advance(90)
                self.assertAlmostEqual(box.state.altitude_m, height + 15, delta=4)
                ask(box, hold_heading_deg=None, bank_deg=30)  # asks for a turn of 3° a second
                before = heading(box)
                box.advance(20)
                self.assertAlmostEqual(heading(box) - before, 55, delta=15)
                ask(box, hold_heading_deg=0.0, bank_deg=0.0)
                box.advance(60)
                self.assertAlmostEqual(heading(box), 0, delta=3)
                box.gust(up_m_s=3, from_right_m_s=3, length_s=5)
                box.advance(90)
                self.assertAlmostEqual(box.state.altitude_m, height + 15, delta=8)
                self.assertAlmostEqual(heading(box), 0, delta=3)
                self.assertLess(max(abs(state.pitch_deg) for state in box.history), 25)

    def test_the_nose_the_throttle_and_the_stick_work_without_the_holds(self):
        for key in KEYS:
            with self.subTest(key):
                box = start(key)
                ask(box, hold_altitude_m=None, hold_speed_m_s=None, pitch_deg=5, throttle=1.0)
                box.advance(30)
                self.assertGreater(box.state.airspeed_m_s, box.setup.speed_m_s + 1)
                self.assertAlmostEqual(box.state.pitch_deg, 5, delta=3)
                self.assertGreater(box.state.climb_m_s, 0.3)
                pitch, before = box.state.pitch_deg, heading(box)
                ask(box, direct=True, stick_pitch=1.0, rudder=1.0)
                box.advance(5)
                self.assertGreater(box.state.pitch_deg, pitch + 1)
                self.assertGreater(heading(box), before + 1)
                self.assertEqual((box.state.elevator, box.state.rudder), (1.0, 1.0))

    def test_it_floats_on_without_engines_and_they_start_again(self):
        for key in KEYS:
            with self.subTest(key):
                box = start(key)
                height, speed, thrust = (
                    box.setup.altitude_m,
                    box.setup.speed_m_s,
                    box.state.thrust_n,
                )
                box.fail()
                box.advance(40)
                self.assertFalse(any(box.state.engines))
                self.assertLess(abs(box.state.thrust_n), 0.05 * thrust)
                self.assertLess(box.state.airspeed_m_s, speed - 1)
                self.assertAlmostEqual(box.state.altitude_m, height, delta=10)
                box.restart()
                box.advance(60)
                self.assertTrue(all(box.state.engines))
                self.assertAlmostEqual(box.state.airspeed_m_s, speed, delta=0.5)

    def test_too_much_load_brings_the_submarine_scout_down(self):
        """Its hull stood across the air once and climbed, because the throttle stayed open."""
        box = start("Submarine_Scout")
        box.advance(60)
        self.assertAlmostEqual(box.state.altitude_m, 300, delta=2)
        box.carry(200)
        box.advance(300)
        self.assertRegex(box.over, "ground|Landed")
        self.assertLess(max(state.altitude_m for state in box.history), 330)

    def test_an_airship_that_the_wind_overtakes_comes_back_to_its_speed(self):
        """With the air from behind it opens the throttle. Its speed through the air is then a negative one."""
        box = start("ZLT-NT", speed_m_s=5)
        box.set_wind(25, 180)
        box.advance(90)
        self.assertAlmostEqual(box.state.airspeed_m_s, 5, delta=1.5)
        self.assertLess(abs(box.state.alpha_deg), 10)
        self.assertGreater(box.state.ground_speed_m_s, 28)


if __name__ == "__main__":
    unittest.main()
