"""The experiments of the Sandbox and what they say (aerostudio/sandbox_experiments.py)."""

import unittest
from functools import cache
from math import cos, pi, radians, tan
from unittest import mock

from aerostudio import sandbox_experiments as module
from aerostudio.flight import FlightCase, run_flight
from aerostudio.sandbox import SEVERE_FT_S, Sandbox, usual_setup
from aerostudio.sandbox_experiments import CHARTS, EXPERIMENTS, Run, chart_for, fitting, fly
from aerostudio.sandbox_fleet import craft, fleet
from aerostudio.sandbox_units import UNITS

G = 9.80665
WIND = "atmosphere/turbulence/milspec/windspeed_at_20ft_AGL-fps"


def experiment(key):
    return next(each for each in EXPERIMENTS if each.key == key)


@cache
def flown(name, key, units="metric", **changes):
    """A whole flight from the usual start with one experiment. Tests that ask for the same one share it."""
    one = craft(name)
    return fly(experiment(key), one, usual_setup(one, **changes), name, UNITS[units])


def fly_on(box, run, seconds, step_s=0.1):
    end = box.time_s + seconds
    while box.time_s < end and not run.done:
        box.advance(step_s)
        run.step()


def under_way(name, key, seconds, prepare=None):
    """An experiment that has been running for some seconds, with its Sandbox."""
    one = craft(name)
    box = Sandbox(one, usual_setup(one))
    if prepare:
        prepare(box)
    run = Run(experiment(key), box)
    fly_on(box, run, seconds)
    return box, run


def low(box):
    """Put it 30 m above the ground, which is lower than any flight starts."""
    box.fdm["position/h-sl-ft"] = 100.0
    box.advance(0.1)


class TableTests(unittest.TestCase):
    """What the page builds its buttons and charts from."""

    def test_names_and_texts_fit_on_the_buttons(self):
        self.assertEqual(len({each.key for each in EXPERIMENTS}), len(EXPERIMENTS))
        for each in EXPERIMENTS:
            with self.subTest(each.key):
                self.assertLessEqual(len(each.name), 22)
                self.assertLessEqual(len(each.about), 90)
                self.assertIn(chart_for(each), CHARTS)

    def test_every_aircraft_gets_what_makes_sense_for_it(self):
        def keys(name):
            return {each.key for each in fitting(craft(name))}

        for one in fleet():
            with self.subTest(one.key):
                able = fitting(one)
                self.assertGreaterEqual(len(able), 3)
                self.assertTrue(all(any(each is known for known in EXPERIMENTS) for each in able))
        self.assertTrue({"engines", "stall", "top_speed"} <= keys("c172p"))
        self.assertFalse({"one_engine", "glide", "rising_air", "propeller"} & keys("c172p"))
        self.assertIn("one_engine", keys("c310"))
        self.assertTrue({"glide", "rising_air"} <= keys("sgs126"))
        self.assertFalse({"engines", "climb", "top_speed"} & keys("sgs126"))
        self.assertNotIn("top_speed", keys("A320"))
        self.assertFalse({"stall", "let_go", "turn", "rising_air"} & keys("Shuttle"))
        self.assertEqual(keys("F450"), {"engines", "propeller", "climb", "storm", "drift"})
        self.assertEqual(keys("ah1s"), {"engines", "gust", "turn", "storm", "let_go", "drift"})
        self.assertEqual(
            keys("ZLT-NT"), {"engines", "gust", "circle", "top_speed", "storm", "drift"}
        )
        self.assertEqual(keys("weather-balloon"), {"gust", "drift", "rising_air"})
        self.assertIn("drift", keys("minisgs"))

    def test_charts_draw_the_flight(self):
        history = flown("c172p", "climb").history
        first, last = history[0], history[-1]
        for title, (_, unit, value) in CHARTS.items():
            with self.subTest(title):
                self.assertTrue(unit)
                self.assertIsInstance(value(last, first), float)
        higher = CHARTS["Height"][2]
        self.assertEqual(higher(first, first), 0)
        self.assertAlmostEqual(higher(last, first), last.altitude_m - first.altitude_m)

    def test_numbers_and_distances_read_well(self):
        said = [module.short(value) for value in (4.26, 9.96, 1234.5, -0.04)]
        self.assertEqual(said, ["4.3", "10", "1,234", "0.0"])
        self.assertEqual(module.far(UNITS["metric"], 640), "640 m")
        self.assertEqual(module.far(UNITS["metric"], 1500), "1.5 km")
        self.assertEqual(module.far(UNITS["aviation"], 1852), "1.0 nautical miles")


class AnswerTests(unittest.TestCase):
    """The answers agree with a textbook, and the sentences say them."""

    def fly(self, name, key, *said, **changes):
        """The flight and its numbers, after a look at what every experiment has to keep to."""
        flight = flown(name, key, **changes)
        self.assertLessEqual(flight.history[-1].time_s, experiment(key).most_s + 0.1)
        for text in said:
            self.assertIn(text, flight.result)
        return flight, {title: value for title, (value, _) in flight.values.items()}

    def test_drift_counts_one_minute_from_the_current_position(self):
        each = craft("c172r")
        box = Sandbox(each, usual_setup(each, wind_m_s=5, wind_from_deg=270))
        start = box.advance(10)
        run = Run(experiment("drift"), box)
        fly_on(box, run, 60.1)
        self.assertTrue(run.done)
        self.assertAlmostEqual(run.values["East"][0], 300, delta=5)
        for axis in ("North", "East"):
            self.assertAlmostEqual(run.values[axis][0], CHARTS[axis][2](box.state, start))

    def test_a_balloon_can_drift_west_in_feet_and_ride_rising_air(self):
        flight, values = self.fly(
            "weather-balloon", "drift", "west", units="aviation", wind_m_s=5, wind_from_deg=90
        )
        self.assertEqual(flight.values["East"][1], "ft")
        self.assertTrue(-1000 < values["East"] < -850)
        self.assertGreater(values["Height change"], 1000)
        _, gust = self.fly("weather-balloon", "gust")
        self.assertGreater(gust["Lifted by"], 0)
        _, rising = self.fly("weather-balloon", "rising_air")
        self.assertGreater(rising["Height gained"], values["Height change"] * 0.3048 + 50)

    def test_trainer_comparison_matches_the_cruise_replay_every_second(self):
        for key, speed in (("c172p", 95), ("J3Cub", 65)):
            with self.subTest(key=key):
                flight = module.trainer_step(craft(key), UNITS["aviation"])
                case = FlightCase(aircraft=key, altitude_ft=3000, airspeed_kcas=speed)
                reference = run_flight(case)
                self.assertEqual(len(flight.history), 401)
                for state, sample in zip(flight.history[::10], reference.samples, strict=True):
                    self.assertEqual(state.time_s, sample.time_s)
                    self.assertAlmostEqual(state.altitude_m, sample.altitude_ft * 0.3048)
                    self.assertAlmostEqual(state.airspeed_m_s, sample.airspeed_kcas * 1852 / 3600)
                    self.assertAlmostEqual(state.bank_deg, sample.bank_deg)
                    self.assertAlmostEqual(state.throttle, sample.throttle)
                first, last = flight.history[0], flight.history[-1]
                self.assertAlmostEqual(flight.history[50].throttle, first.throttle)
                self.assertAlmostEqual(flight.history[51].throttle, first.throttle - 0.15)
                self.assertAlmostEqual(first.mass_kg, reference.mass_kg)
                self.assertEqual((first.north_m, first.east_m), (0, 0))
                self.assertGreater(last.north_m, 1000)
                self.assertEqual(last.engines, (True,))
                self.assertEqual(flight.values["Speed change"][1], "kt")

    def test_trainer_crosswind_uses_the_same_ramp_and_trim_as_trainer_flight(self):
        for key, speed in (("c172p", 95), ("J3Cub", 65)):
            with self.subTest(key=key):
                flight = module.trainer_comparison(craft(key), UNITS["metric"], module.TRAINER_WIND)
                case = FlightCase(
                    aircraft=key,
                    altitude_ft=3000,
                    airspeed_kcas=speed,
                    power_step=False,
                    crosswind_kt=10,
                )
                reference = run_flight(case)
                for state, sample in zip(flight.history[::10], reference.samples, strict=True):
                    self.assertAlmostEqual(state.bank_deg, sample.bank_deg)
                    self.assertAlmostEqual(state.heading_deg, sample.heading_deg)
                    self.assertAlmostEqual(state.throttle, flight.history[0].throttle)
                peak = max(abs(s.bank_deg) for s in flight.history)
                self.assertEqual(flight.values["Peak bank"], (peak, "°"))
                self.assertEqual(flight.values["East"], (flight.history[-1].east_m, "m"))

    def test_a_steep_turn_doubles_the_weight(self):
        flight, values = self.fly(
            "c172p", "turn", "°, the wing carries 2.0 times the weight.", " m across."
        )
        self.assertAlmostEqual(values["Bank"], 60, delta=1)
        self.assertAlmostEqual(values["Load"], 1 / cos(radians(values["Bank"])), delta=0.1)
        speed = flight.history[-1].true_airspeed_m_s
        across = 2 * speed**2 / (G * tan(radians(values["Bank"])))
        self.assertAlmostEqual(values["Circle across"] / across, 1, delta=0.08)
        self.assertAlmostEqual(values["Time for a circle"], pi * across / speed, delta=1.5)

    def test_a_turn_ends_where_the_stick_does(self):
        _, values = self.fly("sgs233", "turn", " It lost ")
        self.assertLess(values["Bank"], 55)
        self.assertAlmostEqual(values["Load"], 1 / cos(radians(values["Bank"])), delta=0.15)
        self.assertGreater(values["Height lost"], 10)

    def test_a_wing_glides_as_far_as_its_lift_and_drag_allow(self):
        ratios = []
        for name, key in (("c172p", "engines"), ("SGS", "glide")):
            with self.subTest(name):
                flight, values = self.fly(name, key, " times as far as it comes down", "From here")
                last = flight.history[-1]
                self.assertFalse(any(last.engines))
                ratios.append(values["Glide ratio"])
                self.assertAlmostEqual(ratios[-1] * last.drag_n / last.lift_n, 1, delta=0.1)
        self.assertGreater(ratios[1], 2 * ratios[0])  # the glider is much better at it

    def test_a_glide_may_end_on_the_ground(self):
        for name, prepare in (("c172p", low), ("ah1s", None)):
            with self.subTest(name):
                box, run = under_way(name, "engines", 90, prepare)
                self.assertTrue(box.over)
                self.assertRegex(run.result, r"^It glides [\d.]+ times as far as it comes down")
                self.assertTrue(run.result.endswith(box.over))
                self.assertNotIn("From here", run.result)

    def test_a_drone_without_power_falls(self):
        flight, _ = self.fly("F450", "engines", "It does not glide. It fell 30 m in ", "Hit the")
        falling = [state.time_s for state in flight.history if not any(state.engines)]
        # Air holds it back a little.
        self.assertAlmostEqual(falling[-1] - falling[0], (2 * 30 / G) ** 0.5, delta=0.4)

    def test_an_airship_floats_on_without_power(self):
        for name in ("ZLT-NT", "Submarine_Scout"):
            with self.subTest(name):
                flight, values = self.fly(name, "engines", "Its gas keeps it up. After 55 s it is ")
                higher = -55 * values["Sink"]
                self.assertLess(abs(higher), 30)
                way = " m higher " if higher > 0 else " m lower "
                self.assertIn(
                    "at the same height" if abs(higher) < 0.5 else way,
                    flight.result,
                )
                self.assertLess(
                    flight.history[-1].airspeed_m_s, 0.8 * flight.history[0].airspeed_m_s
                )

    def test_three_propellers_cannot_carry_a_drone(self):
        _, values = self.fly(
            "F450", "propeller", "Three propellers cannot keep it level.", "Hit the"
        )
        self.assertGreater(values["Tipped by"], 45)
        flight, values = self.fly("F450", "propeller", "Three propellers", altitude_m=500.0)
        self.assertNotIn("Hit the", flight.result)
        self.assertGreater(values["Height lost"], 30)

    def test_the_nose_swings_to_the_engine_that_stopped(self):
        _, values = self.fly("c310", "one_engine", "° to the left.", ", but it sinks at ")
        self.assertGreater(values["Rudder needed"], 1)
        _, values = self.fly(
            "F4N", "one_engine", " to the left.", ", and the others hold the height."
        )
        self.assertAlmostEqual(values["Climb"], 0, delta=0.5)

    def test_a_gust_loads_a_light_aircraft_more(self):
        _, light = self.fly("c172p", "gust", "The wing carried ", " and the gust lifted it by ")
        _, heavy = self.fly("B747", "gust", "The wing carried ")
        self.assertGreater(light["Highest load"], heavy["Highest load"] + 0.5)
        self.assertGreater(heavy["Highest load"], 1.2)
        self.assertLess(light["Lifted by"], 10)
        self.fly("ZLT-NT", "gust", "The hull carried ")
        _, glider = self.fly("x24b", "gust")
        self.assertLess(glider["Lifted by"], 20)  # it sinks by 45 m a second all the while

    def test_a_wing_stalls_near_its_published_speed(self):
        flight, values = self.fly("c172p", "stall", "The wing gave up at ", " until it flew on.")
        self.assertAlmostEqual(values["Lowest speed"] / 3.6, 25.2, delta=2.5)  # 49 kt
        self.assertGreater(values["Height lost"], 10)
        self.assertGreater(max(state.alpha_deg for state in flight.history), 14)
        self.assertGreater(flight.history[-1].airspeed_m_s, 1.2 * values["Lowest speed"] / 3.6)

    def test_some_run_out_of_stick_before_the_wing_stalls(self):
        self.fly(
            "J3Cub", "stall", "It did not stall, but at ", " could not hold its height any more."
        )

    def test_the_pc7_can_use_the_rest_of_the_stick_to_stall(self):
        flight, values = self.fly("pc7", "stall", "The wing gave up at ", " until it flew on.")
        self.assertGreater(max(state.elevator for state in flight.history), 0.8)
        self.assertGreater(max(state.alpha_deg for state in flight.history), 14)
        self.assertGreater(flight.history[-1].airspeed_m_s, 1.2 * values["Lowest speed"] / 3.6)

    def test_the_sprite_can_fly_through_the_storm_and_settle_again(self):
        self.assertIn(experiment("storm"), fitting(craft("SGS")))
        box, run = under_way("SGS", "storm", 80)
        self.assertTrue(run.done)
        self.assertIn("Largest bank", run.values)
        self.assertFalse(box.over)
        after = box.advance(60)
        self.assertLess(abs(after.alpha_deg), 8)
        self.assertGreater(after.climb_m_s, -3)

    def test_a_wing_may_still_hold_the_height_when_time_is_up(self):
        one = craft("c182")
        with mock.patch.object(module, "SLOWING_S", 4.0):
            flight = fly(experiment("stall"), one, usual_setup(one), "")
        self.assertRegex(
            flight.result, r"^It did not stall\. At \d+ km/h it still held its height\.$"
        )

    def test_the_camel_stalls_with_its_engine_off_and_starts_it_again(self):
        flight, _ = self.fly("Camel", "stall", "The wing gave up at ")
        self.assertTrue(any(not any(state.engines) for state in flight.history))
        self.assertEqual(flight.history[-1].engines, (True,))

    def test_an_airship_turns_in_a_wide_circle(self):
        flight, values = self.fly("ZLT-NT", "circle", "A full circle takes ", " m across.")
        speed = pi * values["Circle across"] / values["Time for a circle"]
        self.assertAlmostEqual(speed / flight.history[-1].true_airspeed_m_s, 1, delta=0.15)

    def test_the_top_speed_is_where_drag_eats_the_thrust(self):
        flight, values = self.fly(
            "c172p", "top_speed", "At full throttle it reaches ", " level flight."
        )
        last = flight.history[-1]
        self.assertAlmostEqual(last.thrust_n / last.drag_n, 1, delta=0.1)
        self.assertAlmostEqual(values["Times the speed of sound"], last.mach, delta=0.01)
        self.fly("f16", "top_speed", ", faster than sound. It was still speeding up.")

    def test_a_climb_turns_spare_thrust_into_height(self):
        flight, values = self.fly("c172p", "climb", "At full throttle it climbs at ")
        last = flight.history[-1]
        spare = (last.thrust_n - last.drag_n) * last.true_airspeed_m_s / (last.mass_kg * G)
        self.assertAlmostEqual(values["Climb"], spare, delta=0.7)
        self.assertAlmostEqual(last.airspeed_m_s, flight.history[0].airspeed_m_s, delta=2)
        _, values = self.fly("F450", "climb", "At full throttle it climbs at ")
        self.assertGreater(values["Climb"], 5)

    def test_a_storm_shakes_the_aircraft(self):
        _, values = self.fly("c172p", "storm", "The load on the wing jumped between ")
        self.assertGreater(values["Highest load"], 1.3)
        self.assertLess(values["Lowest load"], 0.7)
        self.assertGreater(values["Largest bank"], 3)
        self.fly("ZLT-NT", "storm", "The storm carried it up and down by ")

    def test_most_fly_on_steadily_when_nobody_holds_the_stick(self):
        came = "It came back to steady flight by itself within two minutes."
        _, values = self.fly("c172p", "let_go", came)
        self.assertLess(values["Bank at the end"], 5)
        self.fly("SGS", "let_go", came, " At the end its height still swung by ")
        self.fly("ah1s", "let_go", came)

    def test_some_do_not(self):
        lost = "It did not come back to steady flight by itself. After "
        _, values = self.fly("c182", "let_go", lost, " it banked ", " and sank at ")
        self.assertGreater(values["Bank at the end"], 5)
        self.fly("F4N", "let_go", lost, " it climbed at ")

    def test_a_good_glider_gains_height_in_rising_air(self):
        _, values = self.fly(
            "sgs126", "rising_air", "In the rising air it climbed at ", " and gained "
        )
        self.assertGreater(values["Height gained"], 0)
        self.fly("sgs233", "rising_air", " and lost ")


class RunTests(unittest.TestCase):
    """A run in a flight that is under way already and goes on afterwards."""

    def test_sentences_and_values_come_in_the_units_of_the_person(self):
        metric, aviation = flown("c172p", "turn"), flown("c172p", "turn", "aviation")
        self.assertIn(" nautical miles across.", aviation.result)
        across, unit = aviation.values["Circle across"]
        self.assertEqual(unit, "ft")
        self.assertAlmostEqual(across * 0.3048, metric.values["Circle across"][0], delta=0.01)
        self.assertEqual(metric.values.keys(), aviation.values.keys())
        fallen = flown("F450", "engines", "aviation").result
        self.assertRegex(fallen, r"It fell 98 ft in .* Hit the ground at \d+ kt, ")

    def test_the_frames_of_the_page_do_not_change_the_answer(self):
        for name, key in (("J3Cub", "stall"), ("sgs233", "turn")):
            with self.subTest(key):
                one = craft(name)
                box = Sandbox(one, usual_setup(one))
                run = Run(experiment(key), box)
                fly_on(box, run, 300, step_s=0.031)
                for title, (value, _) in flown(name, key).values.items():
                    self.assertAlmostEqual(run.values[title][0] / value, 1, delta=0.1, msg=title)

    def test_it_starts_from_whatever_the_flight_is_doing(self):
        def by_hand(box):
            """The engine off, nothing held, and the stick to one side."""
            box.fail()
            wishes = dict.fromkeys(("hold_altitude_m", "hold_speed_m_s", "hold_heading_deg"))
            module.ask(box, direct=True, stick_roll=0.1, **wishes)
            for _ in range(20):
                box.advance(0.1)

        box, run = under_way("c172p", "climb", 90, by_hand)
        self.assertEqual(box.state.engines, (True,))
        usual, _ = flown("c172p", "climb").values["Climb"]
        self.assertAlmostEqual(run.values["Climb"][0], usual, delta=0.5)

    def test_afterwards_the_pilot_flies_steadily(self):
        for name, key in (("c172p", "turn"), ("Camel", "stall")):
            with self.subTest(name):
                box, run = under_way(name, key, 300)
                self.assertTrue(run.done)
                self.assertFalse(box.pilot.direct)
                for held in ("hold_altitude_m", "hold_speed_m_s", "hold_heading_deg"):
                    self.assertIsNotNone(getattr(box.pilot, held))
                for _ in range(600):
                    box.advance(0.1)
                self.assertFalse(box.over)
                self.assertAlmostEqual(box.state.bank_deg, 0, delta=3)
                self.assertAlmostEqual(box.state.climb_m_s, 0, delta=1)

    def test_taking_over_puts_back_what_the_run_has_changed(self):
        # The initial turbulence can keep steady() waiting for its full 30 s.
        # At 31 s we are inside the 45 s storm, even if it started immediately.
        box, run = under_way("c172p", "storm", 31, lambda box: box.set_turbulence(0.3))
        self.assertFalse(run.done)
        self.assertAlmostEqual(box.fdm[WIND], SEVERE_FT_S)
        run.stop()
        self.assertAlmostEqual(box.fdm[WIND], 0.3 * SEVERE_FT_S)
        self.assertEqual((run.done, run.result, run.values), (True, "", {}))

        box, run = under_way("c172p", "let_go", 20)
        self.assertTrue(box.pilot.direct)
        run.stop()
        pilot = box.pilot
        self.assertFalse(pilot.direct)
        self.assertEqual((pilot.stick_pitch, pilot.stick_roll, pilot.rudder), (0, 0, 0))

        for name, key, seconds in (("c310", "one_engine", 15), ("F450", "propeller", 3)):
            with self.subTest(key):
                box, run = under_way(name, key, seconds)
                self.assertFalse(all(box.state.engines))
                run.stop()
                box.advance(0.1)
                self.assertTrue(all(box.state.engines))
                run.step()  # the page may still call it
                self.assertEqual(run.result, "")

    def test_a_flight_may_end_before_there_is_an_answer(self):
        box, run = under_way("SGS", "turn", 300, low)
        self.assertTrue(box.over)
        self.assertTrue(run.done)
        self.assertEqual(run.result, f"The flight ended before there was an answer. {box.over}")
        self.assertEqual(run.values, {})


if __name__ == "__main__":
    unittest.main()
