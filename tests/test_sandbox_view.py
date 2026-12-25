"""The Sandbox's picture of a flight: where the horizon is, what the cameras show, the instruments and the mouse."""

import math
import os
import unittest
from collections import deque
from contextlib import ExitStack
from itertools import product
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QPainter, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from aerostudio.sandbox_fleet import craft
from aerostudio.sandbox_shapes import shape_of
from aerostudio.sandbox_types import State
from aerostudio.sandbox_view import CAMERAS, EARTH, SandboxView, _thin
from tests.fonts import load_fonts

WIDTH, HEIGHT = 700, 420


def moment(**changes):
    """A state in steady flight, apart from what a test changes."""
    values = {
        "time_s": 0.0,
        "altitude_m": 500.0,
        "height_m": 400.0,
        "airspeed_m_s": 50.0,
        "true_airspeed_m_s": 51.0,
        "mach": 0.15,
        "ground_speed_m_s": 51.0,
        "climb_m_s": 0.0,
        "heading_deg": 40.0,
        "pitch_deg": 2.0,
        "bank_deg": 0.0,
        "alpha_deg": 2.0,
        "beta_deg": 0.0,
        "load_factor_g": 1.0,
        "north_m": 0.0,
        "east_m": 0.0,
        "mass_kg": 1000.0,
        "fuel_kg": 100.0,
        "thrust_n": 1000.0,
        "lift_n": 9810.0,
        "drag_n": 1000.0,
        "throttle": 0.6,
        "elevator": 0.0,
        "aileron": 0.0,
        "rudder": 0.0,
        "flaps": 0.0,
        "gear": 0.0,
        "engines": (True,),
    }
    return State(**values | changes)


def behind(state, count=200, turn_deg=0.0):
    """The way that led to a state, with the newest point last."""
    north, east, heading, points = state.north_m, state.east_m, state.heading_deg, []
    for _ in range(count):
        points.append((north, east, state.altitude_m))
        north -= 5 * math.cos(math.radians(heading))
        east -= 5 * math.sin(math.radians(heading))
        heading -= turn_deg
    return points[::-1]


class SandboxViewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        load_fonts()
        cls.shapes = {key: shape_of(craft(key)) for key in ("c172p", "c310", "A320", "ah1s")}

    def setUp(self):
        self.view = SandboxView()
        self.addCleanup(self.view.deleteLater)
        self.view.resize(WIDTH, HEIGHT)

    def paint(self, *left_out):
        """The picture as red, green and blue, without the parts that a test names."""
        image = QImage(self.view.size(), QImage.Format.Format_RGB32)
        with ExitStack() as stack:
            for part in left_out:
                stack.enter_context(mock.patch.object(SandboxView, f"_paint_{part}"))
            self.view.render(image)
        rows = np.frombuffer(image.constBits(), np.uint8)
        return rows.reshape(image.height(), image.width(), 4)[:, :, 2::-1].astype(int)

    def assert_same_picture(self, one, other):
        """The same but for rounding, which can move a colour by one of its 255 steps from one painting to the next."""
        self.assertLessEqual(np.abs(one - other).max(), 1)

    def scenery(self):
        """Only the land and the sky, without the haze that hides the line between them."""
        return self.paint("haze", "ladder", "instruments")

    def test_the_horizon_is_where_the_attitude_and_the_height_put_it(self):
        self.view.set_camera("cockpit")
        focal, middle = 1.3 * HEIGHT, (WIDTH / 2, 0.46 * HEIGHT)
        x, y = np.meshgrid(np.arange(5, WIDTH, 20) + 0.5, np.arange(5, HEIGHT, 15) + 0.5)
        right, up = x - middle[0], middle[1] - y
        for height, pitch, bank in (
            (50.0, 0.0, 0.0),
            (400.0, 10.0, 0.0),
            (400.0, -12.0, 30.0),
            (400.0, 5.0, -45.0),
            (2000.0, 3.0, 90.0),
            (400.0, 4.0, 180.0),
            (18_000.0, 0.0, 20.0),
            (400.0, 80.0, 0.0),
            (400.0, 90.0, 0.0),
            (400.0, -80.0, 0.0),
        ):
            with self.subTest(height=height, pitch=pitch, bank=bank):
                self.view.show_state(moment(height_m=height, pitch_deg=pitch, bank_deg=bank))
                picture = self.scenery()[y.astype(int), x.astype(int)]
                sky = picture[:, :, 2] > picture[:, :, 1]  # more blue than green
                # How high above level the line of sight through each point goes.
                climb, roll = math.radians(pitch), math.radians(bank)
                sight = focal * math.sin(climb) + math.cos(climb) * (
                    up * math.cos(roll) - right * math.sin(roll)
                )
                rise = np.arcsin(sight / np.sqrt(focal**2 + right**2 + up**2))
                edge = -math.acos(EARTH / (EARTH + height))
                clear = np.abs(rise - edge) > math.radians(0.35)
                np.testing.assert_array_equal(sky[clear], (rise > edge)[clear])
                self.assertGreater(clear.mean(), 0.9)

    def test_a_bank_to_the_right_lifts_the_right_end_of_the_horizon(self):
        self.view.set_camera("cockpit")
        for bank, ground_side in ((25.0, 1), (-25.0, -1)):
            self.view.show_state(moment(bank_deg=bank, pitch_deg=0.0))
            picture = self.scenery()[int(0.46 * HEIGHT)]
            for side in (-1, 1):
                red, green, blue = picture[WIDTH // 2 + 250 * side]
                self.assertEqual(green > blue, side == ground_side)

    def test_the_sky_darkens_with_height(self):
        self.view.set_camera("cockpit")
        brightness = []
        for height in (100.0, 9000.0, 30_000.0, 90_000.0):
            self.view.show_state(moment(height_m=height, pitch_deg=20.0))
            brightness.append(self.scenery()[5].mean())
        self.assertEqual(brightness, sorted(brightness, reverse=True))
        self.assertLess(brightness[-1], 0.5 * brightness[0])

    def test_runway_and_water_are_fixed_ground_references(self):
        self.view.set_camera("cockpit")
        self.view.show_state(moment(heading_deg=0.0, pitch_deg=-10.0, height_m=300.0))
        self.view.set_shape(self.shapes["c172p"])
        runway = self.scenery()
        camera = self.view._look()[0]
        points = np.array([(1200, 12, 0), (1200, 100, 0)])
        x, y, _ = camera.cast(points)
        centre, field = runway[y.astype(int), x.astype(int)]
        self.assertLess(np.ptp(centre), 10)
        self.assertGreater(np.ptp(field), 10)
        for key in ("Boeing314", "Short_S23"):
            self.view.set_shape(shape_of(craft(key)))
            water = self.scenery()
            self.assertGreater(np.mean(water[:, :, 2] > water[:, :, 1]), 0.3)
            self.assertGreater(np.abs(runway - water).mean(), 5)
        self.view.set_shape(self.shapes["c172p"])
        self.view.show_state(moment(heading_deg=0.0, pitch_deg=-10.0, height_m=300.0, east_m=-10))
        x, y, _ = self.view._look()[0].cast(points[:1])
        self.assertLess(np.ptp(self.scenery()[int(y[0]), int(x[0])]), 10)

    def test_runway_does_not_repeat_far_from_the_start(self):
        self.view.set_camera("cockpit")
        self.view.set_shape(self.shapes["c172p"])
        self.view.show_state(
            moment(north_m=131072.0, height_m=0.3, heading_deg=0.0, pitch_deg=-30.0)
        )
        picture = self.scenery()
        runway_colour = np.array([80, 84, 86])
        self.assertFalse((picture == runway_colour).all(axis=2).any())

    def test_runway_has_threshold_markings_at_both_ends(self):
        self.view.set_camera("cockpit")
        self.view.set_shape(self.shapes["c172p"])
        for north, heading, threshold in ((0.0, 0.0, 420.0), (3800.0, 180.0, 3380.0)):
            self.view.show_state(
                moment(north_m=north, height_m=100.0, heading_deg=heading, pitch_deg=-10.0)
            )
            x, y, _ = self.view._look()[0].cast(np.array([(threshold, 15.0, 0.0)]))
            colour = self.scenery()[int(y[0]), int(x[0])]
            self.assertGreater(colour.min(), 180)

    def test_the_land_stays_put_while_the_aircraft_passes(self):
        """The same places on the ground have the same colours one frame later, at 250 m/s."""
        frames = []
        for step in range(2):
            along = 5e5 + 250 / 30 * step
            self.view.show_state(moment(heading_deg=0.0, north_m=along, height_m=300.0))
            camera = self.view._look()[0]
            north, east = np.meshgrid(np.arange(150, 1500, 25.0), np.arange(-200, 200, 20.0))
            places = np.stack([5e5 + north.ravel(), east.ravel(), 0 * east.ravel()], axis=1)
            x, y, _ = camera.cast(places)
            inside = (x > 0) & (x < WIDTH) & (y > 0) & (y < HEIGHT)
            frames.append((self.scenery(), x, y, inside))
        (before, x0, y0, in0), (after, x1, y1, in1) = frames
        both = in0 & in1
        self.assertGreater(both.sum(), 300)
        old = before[y0[both].astype(int), x0[both].astype(int)]
        new = after[y1[both].astype(int), x1[both].astype(int)]
        self.assertLess(np.median(np.abs(old - new)), 5)
        self.assertGreater(old.std(), 10)  # and there is something to see

    def test_a_hairs_breadth_of_movement_changes_nothing(self):
        pictures = []
        for along in (0.0, 0.004):
            self.view.show_state(moment(north_m=along))
            pictures.append(self.scenery())
        self.assertLess(np.mean(np.abs(pictures[0] - pictures[1]) > 12), 0.002)

    def test_every_camera_shows_the_aircraft_the_right_way_round(self):
        self.view.set_shape(self.shapes["c172p"])
        state = moment(bank_deg=30.0, pitch_deg=5.0)
        for name in CAMERAS:
            self.view.set_camera(name)
            self.view.show_state(state, behind(state, turn_deg=2.0))
            camera, body, frame = self.view._look()
            nose, right_tip, left_tip = body + np.array([(-3, 0, 0), (0, 5, 0), (0, -5, 0)]) @ frame
            x, y, depth = camera.cast(np.array([nose, right_tip, left_tip, body]))
            if name == "chase":  # from behind, the right wing is on the right and down
                self.assertGreater(depth[0], depth[3])
                self.assertGreater(x[1], x[2])
                self.assertGreater(y[1], y[2])
            elif name == "side":  # from the right, the nose points to the right
                self.assertGreater(x[0], x[3])
                self.assertLess(depth[1], depth[2])
            else:
                self.assertAlmostEqual(np.linalg.norm(camera.place - body), 0, delta=3)
            with_all = self.paint()
            self.view.set_shape(None)
            without = self.paint()
            self.view.set_shape(self.shapes["c172p"])
            middle = np.s_[HEIGHT // 3 : 2 * HEIGHT // 3, WIDTH // 3 : 2 * WIDTH // 3]
            changed = np.mean(np.abs(with_all - without)[middle].max(axis=2) > 20)
            self.assertEqual(changed > 0.05, name != "cockpit")

    def test_the_chase_camera_swings_round_smoothly(self):
        def way():
            """The heading that the camera looks to."""
            ahead = self.view._look()[0].ahead
            return math.degrees(math.atan2(ahead[1], ahead[0])) % 360

        self.view.show_state(moment(heading_deg=350.0))
        self.assertAlmostEqual(way(), 350.0)
        seen = []
        for step in range(1, 91):
            self.view.show_state(moment(time_s=step / 30, heading_deg=20.0))
            seen.append((way() + 180) % 360)
        self.assertEqual(seen, sorted(seen))  # the short way, through north
        self.assertLess(max(b - a for a, b in zip(seen, seen[1:])), 2)
        self.assertAlmostEqual(seen[-1], 200.0, delta=0.5)
        self.view.show_state(moment(time_s=3.1, heading_deg=200.0, pitch_deg=90.0))
        self.assertAlmostEqual(way(), 20.0, delta=0.5)  # over the top of a loop it stays behind
        self.view.show_state(moment(heading_deg=120.0))  # time jumps back: another flight
        self.assertAlmostEqual(way(), 120.0)

    def test_the_camera_stays_above_the_ground(self):
        self.view.set_shape(self.shapes["A320"])
        self.view.show_state(moment(height_m=4.0))
        self.view._rise = -60.0
        for name in ("chase", "side"):
            self.view._name = name
            self.assertGreater(self.view._look()[0].place[2], 1)
            self.paint()
        self.view.set_camera("cockpit")
        self.view.show_state(moment(height_m=-3.0))
        self.assertGreater(self.view._look()[0].place[2], 0)
        self.paint()

    def test_near_the_ground_there_is_a_shadow(self):
        self.view.set_shape(self.shapes["c172p"])

        def darkened(height):
            self.view.show_state(moment(height_m=height, altitude_m=height, pitch_deg=0.0))
            full = self.paint("aircraft", "instruments")
            bare = self.paint("aircraft", "instruments", "shadow")
            return np.mean((bare - full).min(axis=2) > 10)

        low, high = darkened(5.0), darkened(5000.0)
        self.assertGreater(low, 0.01)
        self.assertEqual(high, 0)
        self.view._rise = -60.0  # from below there is no ground behind the aircraft
        self.assertEqual(darkened(60.0), 0)

    def test_the_shadow_has_no_holes(self):
        self.view.set_shape(self.shapes["c172p"])
        self.view.show_state(moment(height_m=5.0, altitude_m=5.0, pitch_deg=0.0))
        full, bare = (
            self.paint("aircraft", "instruments", "trail", "haze", *more)
            for more in ((), ("shadow",))
        )
        camera, body, frame = self.view._look()
        # Along the middle of the wing and of the body, which cover one another.
        places = [(0.0, y, 0.0) for y in np.linspace(-4.5, 4.5, 19)]
        places += [(x, 0.0, 0.0) for x in np.linspace(-1.5, 3.5, 11)]
        ground = (np.array(places) @ frame + body) * (1, 1, 0)
        x, y, _ = camera.cast(ground)
        dark = (bare - full)[y.astype(int), x.astype(int)].min(axis=1)
        self.assertGreater(dark.min(), 20)

    def test_a_stopped_propeller_shows_its_blades(self):
        self.view.set_shape(self.shapes["c310"])
        pictures = []
        for engines in ((True, True), (False, True), (False, False)):
            self.view.show_state(moment(engines=engines))
            pictures.append(self.paint())
        self.assertGreater(np.abs(pictures[0] - pictures[1]).max(), 20)
        self.assertGreater(np.abs(pictures[1] - pictures[2]).max(), 20)
        left = np.abs(pictures[0] - pictures[1])[:, WIDTH // 2 + 30 :]
        self.assertLessEqual(left[: HEIGHT // 2].max(), 1)  # the right engine runs on
        self.view.set_shape(self.shapes["ah1s"])
        rotors = []
        for engines in ((True,), (False,)):
            self.view.show_state(moment(engines=engines))
            rotors.append(self.paint())
        self.assert_same_picture(*rotors)  # the rotor turns on without the engine

    def test_the_gear_can_be_seen_only_when_it_is_down(self):
        self.view.set_shape(self.shapes["A320"])
        self.view.set_camera("side")
        pictures = []
        for gear in (0.0, 0.3, 1.0):
            self.view.show_state(moment(gear=gear))
            pictures.append(self.paint())
        self.assert_same_picture(pictures[0], pictures[1])
        self.assertGreater(np.abs(pictures[1] - pictures[2]).max(), 20)

    def test_the_trail_shows_the_way_so_far(self):
        self.view.set_shape(self.shapes["c172p"])
        state = moment()
        self.view.show_state(state, behind(state, turn_deg=1.5))
        with_trail = self.paint()
        self.view.show_state(state, [])
        self.assertGreater(np.mean((with_trail != self.paint()).any(axis=2)), 0.0005)

    def test_a_long_trail_keeps_few_points_and_always_the_same(self):
        flight = [(float(i), 0.0, 100.0) for i in range(18_000)]
        kept = _thin(flight)[:, 0]
        self.assertLess(len(kept), 1400)
        self.assertEqual(kept[-1], flight[-1][0])
        self.assertTrue((np.diff(kept[-150:]) == 1).all())
        self.assertEqual(kept[0], 0)
        later = _thin([*flight, (18_000.0, 0.0, 100.0)])[:, 0]
        self.assertGreater(len(np.intersect1d(kept, later)), len(kept) - 300)
        self.assertEqual(_thin(deque([(1, 2, 3), (4, 5, math.nan)])).tolist(), [[1, 2, 3]])
        self.assertEqual(_thin([]).shape, (0, 3))

    def test_the_instruments_speak_both_systems_of_units(self):
        state = moment(
            airspeed_m_s=100.0, height_m=1000.0, climb_m_s=-5.0, heading_deg=359.7, alpha_deg=4.25
        )
        self.view.show_state(state)
        expected = {
            "metric": [
                ("Speed, km/h", "360"),
                ("Height, m", "1,000"),
                ("Climb, m/s", "-5.0"),
            ],
            "aviation": [
                ("Speed, kt", "194"),
                ("Height, ft", "3,281"),
                ("Climb, ft/min", "-984"),
            ],
        }
        rest = [("Heading", "0° N"), ("Angle of attack", "4.2°"), ("Load factor", "1.0 g")]
        pictures = []
        for units, first in expected.items():
            self.view.set_units(units)
            shown = [(caption, value) for caption, value, _ in self.view._readings()]
            self.assertEqual(shown, first + rest)
            pictures.append(self.paint())
        self.assertGreater(np.abs(pictures[0] - pictures[1]).max(), 20)
        self.view.show_state(moment(climb_m_s=-0.002))
        self.assertEqual(self.view._readings()[2][1], "0")  # and not minus zero

    def test_balloon_readings_show_drift_without_wing_instruments(self):
        balloon = craft("weather-balloon")
        self.view.set_shape(shape_of(balloon))
        self.assertIn("ground speed", self.view.accessibleDescription())
        self.assertNotIn("angle of attack", self.view.accessibleDescription())
        self.view.show_state(
            moment(
                height_m=1000,
                climb_m_s=-5,
                ground_speed_m_s=10,
                north_m=-1200,
                east_m=2500,
                mach=0.9,
            )
        )
        expected = {
            "metric": [
                ("Height, m", "1,000"),
                ("Climb, m/s", "-5.0"),
                ("Ground speed, km/h", "36"),
                ("North, m", "-1,200"),
                ("East, m", "2,500"),
            ],
            "aviation": [
                ("Height, ft", "3,281"),
                ("Climb, ft/min", "-984"),
                ("Ground speed, kt", "19"),
                ("North, ft", "-3,937"),
                ("East, ft", "8,202"),
            ],
        }
        for units, values in expected.items():
            self.view.set_units(units)
            self.assertEqual(
                [(caption, value) for caption, value, _ in self.view._readings()], values
            )
            self.paint()
        self.view.show_state(moment(north_m=-0.01, east_m=math.nan))
        values = dict(row[:2] for row in self.view._readings())
        self.assertEqual(values["North, ft"], "0")
        self.assertEqual(values["East, ft"], "–")

    def test_the_mach_number_comes_with_fast_flight_and_stays_for_that_flight(self):
        def shown():
            return dict(reading[:2] for reading in self.view._readings()).get("Mach")

        shape = self.shapes["A320"]
        self.view.set_shape(shape)
        for time, mach, expected in (
            (0.0, 0.5, None),
            (1.0, 0.784, "0.78"),
            (2.0, 0.3, "0.30"),  # slower again, but the strip does not jump
            (2.0, 1.0, "1.00"),
            (3.0, math.nan, "–"),
            (1.0, 0.3, None),  # time goes back: another flight
            (2.0, math.nan, None),
            (3.0, math.inf, None),
            (4.0, 0.9, "0.90"),
        ):
            self.view.show_state(moment(time_s=time, mach=mach))
            self.assertEqual(shown(), expected, (time, mach))
        self.assertEqual([reading[0] for reading in self.view._readings()][1], "Mach")
        self.view.set_shape(shape)
        self.assertIsNone(shown())

    def test_the_angle_of_attack_means_nothing_in_a_hover(self):
        for speed, shown in ((0.4, "–"), (2.9, "–"), (3.0, "89.8°")):
            self.view.show_state(moment(airspeed_m_s=speed, alpha_deg=89.8))
            self.assertEqual(self.view._readings()[4][1], shown)

    def test_the_instruments_keep_to_one_line_below_the_aircraft_in_a_low_window(self):
        letters = self.view.fontMetrics()
        # Without any fonts, as offscreen on Windows, every letter is the same wide box.
        real = letters.horizontalAdvance("i") < letters.horizontalAdvance("W")
        self.view.set_shape(self.shapes["A320"])
        for units, mach in product(("metric", "aviation"), (0.3, 0.8)):
            self.view.set_units(units)
            self.view.set_shape(self.shapes["A320"])
            self.view.show_state(moment(gear=1.0, mach=mach))
            for width in (660, 320):  # the second is the narrowest that the picture gets
                self.view.resize(width, 230)
                strip = np.abs(self.paint() - self.paint("instruments")).max(axis=2) > 1
                rows = np.flatnonzero(strip.any(axis=1))
                self.assertLess(np.flatnonzero(strip.any(axis=0))[-1], width - 5)
                with mock.patch.object(QPainter, "drawText") as written:
                    self.paint()
                texts = [call.args[-1] for call in written.call_args_list]
                for caption, value, _ in self.view._readings():
                    self.assertIn(caption, texts)
                    self.assertIn(value, texts)
                if width == 320:
                    self.assertGreater(rows[-1] - rows[0], 60)
                elif real:
                    self.assertLess(rows[-1] - rows[0], 60)
                    plain = self.paint("instruments", "aircraft")
                    aircraft = np.abs(self.paint("instruments") - plain).max(axis=2) > 1
                    self.assertLess(np.flatnonzero(aircraft.any(axis=1))[-1], rows[0])

    def test_the_message_stays_until_it_is_taken_away(self):
        self.view.set_shape(self.shapes["c172p"])
        self.view.show_state(moment())
        before = self.paint()
        self.view.set_message("The flight has ended")
        self.assertGreater(np.abs(self.paint() - before).max(), 20)
        self.view.show_state(moment())
        self.assertGreater(np.abs(self.paint() - before).max(), 20)
        self.view.set_message("")
        self.assert_same_picture(self.paint(), before)

    def test_numbers_that_are_none_never_reach_the_painter(self):
        self.view.set_shape(self.shapes["c172p"])
        self.paint()  # before the first state
        self.assertEqual({value for _, value, _ in self.view._readings()}, {"–"})
        good = moment(time_s=5.0, north_m=700.0, bank_deg=12.0)
        self.view.show_state(good)
        pose = self.view._pose
        for bad in (math.nan, math.inf, -math.inf):
            names = [name for name in good.__dataclass_fields__ if name != "engines"]
            self.view.show_state(moment(**dict.fromkeys(names, bad)), [(bad, 0, 0), (1, 2, bad)])
            self.assertEqual(self.view._pose, pose)
            self.assertEqual({value for _, value, _ in self.view._readings()}, {"–"})
            for name in CAMERAS:
                self.view.set_camera(name)
                camera, body, frame = self.view._look()
                for value in (camera.place, camera.ahead, camera.up, body, frame):
                    self.assertTrue(np.isfinite(value).all())
                self.paint()

    def test_dragging_looks_round_the_aircraft_and_a_double_click_goes_back(self):
        self.view.set_shape(self.shapes["c172p"])
        self.view.show_state(moment())
        start, middle = self.paint(), QPoint(WIDTH // 2, HEIGHT // 2)
        QTest.mouseMove(self.view, middle)
        self.assert_same_picture(self.paint(), start)  # no button, no turn
        QTest.mousePress(self.view, Qt.MouseButton.LeftButton, pos=middle)
        self.assertEqual(self.view.cursor().shape(), Qt.CursorShape.ClosedHandCursor)
        QTest.mouseMove(self.view, middle + QPoint(200, 40))
        camera, body, frame = self.view._look()
        # Drag to the right, and what is near follows: the tail goes right, the nose left.
        x, _, _ = camera.cast(np.array([body + np.array([-3, 0, 0]) @ frame, body]))
        self.assertLess(x[0], x[1])
        QTest.mouseRelease(self.view, Qt.MouseButton.LeftButton, pos=middle + QPoint(200, 40))
        self.assertEqual(self.view.cursor().shape(), Qt.CursorShape.OpenHandCursor)
        self.assertGreater(np.abs(self.paint() - start).max(), 20)
        QTest.mouseDClick(self.view, Qt.MouseButton.LeftButton, pos=middle)
        self.assert_same_picture(self.paint(), start)

    def test_only_the_view_from_behind_can_be_dragged(self):
        self.view.set_camera("side")
        before = self.view._look()[0].place
        QTest.mousePress(self.view, Qt.MouseButton.LeftButton)
        QTest.mouseMove(self.view, QPoint(10, 10))
        QTest.mouseRelease(self.view, Qt.MouseButton.LeftButton)
        np.testing.assert_array_equal(self.view._look()[0].place, before)
        self.assertEqual(self.view.cursor().shape(), Qt.CursorShape.ArrowCursor)

    def turn_wheel(self, steps):
        """Whether the view took the turn, or left it to the page."""
        event = QWheelEvent(
            QPointF(300, 200),
            QPointF(300, 200),
            QPoint(),
            QPoint(0, 120 * steps),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        self.view.event(event)
        return event.isAccepted()

    def test_the_wheel_zooms_only_after_a_click_into_the_view(self):
        def distance():
            camera, body, _ = self.view._look()
            return np.linalg.norm(camera.place - body)

        start = distance()
        self.assertFalse(self.turn_wheel(1))
        self.assertEqual(distance(), start)
        with mock.patch.object(self.view, "hasFocus", return_value=True):
            self.assertTrue(self.turn_wheel(1))
            self.assertLess(distance(), start)
            for _ in range(30):
                self.turn_wheel(5)
            self.assertGreater(distance(), 1)
            for _ in range(30):
                self.turn_wheel(-5)
            self.assertLess(distance(), 100)
            self.view.set_camera("cockpit")
            self.assertFalse(self.turn_wheel(1))
        self.assertTrue(self.view.focusPolicy() & Qt.FocusPolicy.ClickFocus)
        self.assertNotEqual(self.view.focusPolicy(), Qt.FocusPolicy.WheelFocus)

    def test_a_thin_frame_shows_who_has_the_keyboard(self):
        self.view.show_state(moment())
        without = self.paint()
        with mock.patch.object(self.view, "hasFocus", return_value=True):
            changed = (self.paint() != without).any(axis=2)
        self.assertTrue(changed[0].all() and changed[:, -1].all())
        self.assertFalse(changed[3:-3, 3:-3].any())

    def test_what_a_screen_reader_says(self):
        self.assertEqual(self.view.accessibleName(), "Flight view")
        self.assertIn("speed, height", self.view.accessibleDescription())
        self.assertIn("Mach number", self.view.accessibleDescription())
        self.assertGreater(self.view.sizeHint().width(), 600)

    def test_unknown_names_are_refused(self):
        for choose in (self.view.set_camera, self.view.set_units):
            with self.assertRaises(ValueError):
                choose("upside down")

    def test_a_change_of_size_changes_the_picture_of_the_land(self):
        self.view.show_state(moment())
        for size in ((WIDTH, HEIGHT), (1330, 823), (320, 220)):
            self.view.resize(*size)
            self.view.event(QEvent(QEvent.Type.LayoutRequest))
            self.assertEqual(self.paint().shape[:2], size[::-1])


if __name__ == "__main__":
    unittest.main()
