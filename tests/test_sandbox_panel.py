"""The Sandbox page: flying by button, slider and key, changing the aircraft, comparing, and one's own aircraft."""

import csv
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QPushButton, QWidget

from aerostudio import __version__, sandbox_builder, sandbox_panel
from aerostudio.sandbox import MILSPEC, SEVERE_FT_S
from aerostudio.sandbox_chart import EMPTY, FlightChart, as_csv
from aerostudio.sandbox_controls import Dial, Flow
from aerostudio.sandbox_experiments import CHARTS, EXPERIMENTS
from aerostudio.sandbox_panel import SandboxPanel, say_load, say_turbulence, step_of
from aerostudio.sandbox_types import SandboxError
from aerostudio.sandbox_units import UNITS, say_heading, say_side
from aerostudio.theme import CHART_AMBER, CHART_TEAL

KEY = Qt.Key


class ControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_a_dial_says_its_value_and_only_reports_what_the_person_does(self):
        dial, moves = Dial("Height", 100, 300, 10, lambda value: f"{value:g} m"), []
        dial.moved.connect(moves.append)
        dial.put(200)
        self.assertEqual((dial.value, dial.reading.text(), moves), (200, "200 m", []))
        self.assertEqual(dial.slider.accessibleDescription(), "200 m")
        dial.slider.triggerAction(dial.slider.SliderAction.SliderSingleStepAdd)
        self.assertEqual(moves, [210])
        dial.slider.setSliderDown(True)  # the person has it in hand, so the program leaves it alone
        dial.put(300)
        self.assertEqual(dial.value, 210)
        dial.slider.setSliderDown(False)
        dial.say = lambda value: f"{3 * value:g} ft"
        dial.refresh()
        self.assertEqual(dial.reading.text(), "630 ft")

    def test_a_flow_has_as_many_columns_as_fit(self):
        flow = Flow(least=100, most=3)
        parts = [flow.add(QPushButton(str(number))) for number in range(4)]
        flow.show()
        self.addCleanup(flow.deleteLater)

        def across():
            self.app.processEvents()
            return len({part.x() for part in parts if part.isVisible()})

        for width, columns in ((110, 1), (250, 2), (1000, 3)):
            flow.resize(width, 300)
            self.assertEqual(across(), columns, width)
        flow.show_only(parts[1:2])
        self.app.processEvents()
        self.assertEqual([part.isVisible() for part in parts], [False, True, False, False])

    def test_numbers_are_said_in_words_and_units(self):
        metric, aviation = UNITS["metric"], UNITS["aviation"]
        self.assertEqual(metric.say_speed(50), "180 km/h")
        self.assertEqual(aviation.say_speed(50), "97 kt")
        self.assertEqual(aviation.say_height(1000), "3,281 ft")
        self.assertEqual(
            (metric.say_climb(2.54), aviation.say_climb(2.54)), ("2.5 m/s", "500 ft/min")
        )
        self.assertEqual([say_heading(x) for x in (0, 359.7, 95, 315)][1], "0° north")
        self.assertEqual(say_heading(95), "95° east")
        self.assertEqual(say_side(-12.2, "°", "left", "right", "level"), "12° left")
        self.assertEqual(say_side(0.3, "°", "left", "right", "level"), "level")
        self.assertEqual([say_load(x) for x in (0, 0.25, 1500)], ["none", "0.25 kg", "1,500 kg"])
        self.assertEqual(say_turbulence(2 / 3), "moderate")
        self.assertEqual([step_of(x) for x in (1.5, 850, 2000, 64_000)], [0.01, 5, 20, 500])


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(patch.object(sandbox_builder, "saved", return_value=()))
        self.page = SandboxPanel()
        self.host = QWidget()  # a window around it, which the page itself is never
        self.page.setParent(self.host)
        self.addCleanup(self.host.deleteLater)
        self.open()

    def open(self, width=1100, height=640):
        self.host.resize(width, height)
        self.page.resize(width, height)
        self.host.show()
        self.page.timer.stop()  # the tests move the clock
        self.app.processEvents()

    @property
    def flight(self):
        return self.page.flight

    def fly(self, seconds):
        for _ in range(round(seconds / 0.1)):
            self.page.fly_on(0.1)

    def button(self, name):
        found = [b for b in self.page.findChildren(QPushButton) if b.text() == name]
        return next((b for b in found if b.isVisible()), found[0])

    def experiment(self, key):
        experiment = next(each for each in EXPERIMENTS if each.key == key)
        self.page.try_buttons[experiment].click()
        self.page.timer.stop()

    def green(self):
        return [
            b.text()
            for b in self.page.findChildren(QPushButton)
            if b.isVisible() and b.property("role") == "primary"
        ]

    def test_it_loads_nothing_until_it_shows_and_flies_only_in_sight(self):
        page = SandboxPanel()
        self.addCleanup(page.deleteLater)
        self.assertIsNone(page.flight)
        page.show()
        self.assertEqual(page.flight.craft.key, "c172p")
        self.assertTrue(page.timer.isActive())
        self.assertIs(page.focusWidget(), page.view)
        with patch.object(page.clock, "restart", return_value=40):
            page.timer.timeout.emit()
        self.assertAlmostEqual(page.flight.time_s, 0.04, delta=0.01)
        page.pause.click()
        self.assertEqual((page.pause.text(), page.timer.isActive()), ("Fly on", False))
        page.pause.click()
        page.steps.show_step("Compare")  # the chart takes the picture's place
        self.assertFalse(page.timer.isActive())
        self.assertFalse(page.pause.isVisible() or page.again.isVisible())
        page.steps.show_step("Try")
        self.assertTrue(page.timer.isActive())
        page.hide()
        self.assertFalse(page.timer.isActive())

    def test_the_picture_stands_beside_its_controls_or_above_them(self):
        page = self.page

        def corners():
            self.app.processEvents()
            return [w.mapTo(page, w.rect().topLeft()) for w in (page.view, page.steps)]

        view, steps = corners()
        self.assertGreater(steps.x(), view.x() + 300)
        self.open(660, 470)
        view, steps = corners()
        self.assertGreater(steps.y(), view.y() + 100)

    def test_a_button_does_an_experiment_and_says_what_came_of_it(self):
        page = self.page
        self.assertEqual(self.green(), ["Cut the power"])
        self.assertFalse(page.ignite.isVisible())
        self.experiment("engines")
        self.assertRegex(page.notice.text(), r"power goes off.* The result follows here\.$")
        self.assertFalse(page.notice.font().bold())
        self.fly(100)
        self.assertIsNone(page.run)
        self.assertRegex(page.notice.text(), r"glides \d")
        self.assertTrue(page.notice.font().bold())
        self.assertTrue(page.ignite.isVisible())
        self.assertEqual(page.ignite.text(), "Start the engine")
        page.ignite.click()
        self.assertEqual(page.notice.text(), "The engine runs again.")
        self.fly(1)
        self.assertEqual(self.flight.state.engines, (True,))
        self.assertFalse(page.ignite.isVisible())

    def test_nobody_has_to_wait_for_the_result(self):
        page = self.page
        self.assertFalse(page.ahead.isVisible())
        for name in ("engines", "stall"):
            self.experiment(name)
            self.fly(1)
            self.assertTrue(page.ahead.isVisible())
            self.assertFalse(page.ignite.isVisible())
            page.ahead.click()
            self.assertIsNone(page.run)
            self.assertTrue(page.notice.font().bold())
            self.assertFalse(page.ahead.isVisible())
            self.assertIs(page.view._state, self.flight.state)
        self.assertRegex(page.notice.text(), "The wing gave up")
        self.assertIsNone(QApplication.overrideCursor())

    def test_whoever_moves_a_control_ends_the_experiment(self):
        page = self.page
        self.experiment("storm")
        self.fly(8)
        page.hands["flaps"].slider.triggerAction(
            page.hands["flaps"].slider.SliderAction.SliderToMaximum
        )
        self.assertIsNone(page.run)
        self.assertEqual(page.notice.text(), "You have the controls.")
        self.fly(8)
        self.assertGreater(self.flight.state.flaps, 0.5)

    def test_flaps_say_when_the_airliner_needs_to_slow_down(self):
        page = self.page
        page.choose("A320")
        page.timer.stop()
        page.steps.show_step("Fly")
        dial = page.hands["flaps"]
        dial.slider.setValue(dial.slider.maximum())
        self.assertIn("360 km/h", dial.reading.text())
        self.fly(1)
        self.assertEqual(self.flight.state.flaps, 0)
        page.scale.setCurrentIndex(page.scale.findData("aviation"))
        self.assertIn("194 kt", dial.slider.accessibleDescription())
        page.direct.click()
        self.assertEqual(dial.reading.text(), "100 %")
        self.fly(1)
        self.assertGreater(self.flight.state.flaps, 0)

    def test_an_experiment_that_lets_go_of_the_stick_shows_it(self):
        page = self.page
        page.steps.show_step("Fly")
        self.experiment("let_go")
        page.steps.show_step("Fly")
        seen = False
        for _ in range(1500):
            page.fly_on(0.1)
            seen = seen or page.direct.isChecked()
            if page.run is None:
                break
        self.assertTrue(seen)
        self.assertFalse(page.direct.isChecked())
        self.assertTrue(page.held[0].isVisible())

    def test_the_autopilot_holds_or_hands_over(self):
        page = self.page
        page.steps.show_step("Fly")
        height, speed, heading = page.held
        pilot = self.flight.pilot
        height.target.slider.setValue(height.target.slider.value() + 5)
        self.assertEqual(pilot.hold_altitude_m, height.target.value)
        self.fly(30)
        self.assertAlmostEqual(self.flight.state.altitude_m, height.target.value, delta=10)
        self.assertFalse(height.hand.isVisible())
        height.hold.click()
        self.assertIsNone(pilot.hold_altitude_m)
        self.assertAlmostEqual(pilot.pitch_deg, self.flight.state.pitch_deg)
        self.assertTrue(height.hand.isVisible())
        self.assertFalse(height.target.isVisible())
        height.hold.click()
        self.assertAlmostEqual(pilot.hold_altitude_m, self.flight.state.altitude_m)
        for held in (speed, heading):
            held.hold.click()
        self.assertEqual((pilot.hold_speed_m_s, pilot.hold_heading_deg), (None, None))
        self.assertAlmostEqual(pilot.throttle, self.flight.state.throttle)

    def test_the_arrow_keys_turn_and_climb_and_let_go_steadily(self):
        page, view = self.page, self.page.view
        pilot = self.flight.pilot

        def hold(key, seconds):
            QTest.keyPress(view, key)
            for _ in range(round(seconds / 0.05)):
                page._steer(0.05)
                page.fly_on(0.05)
            QTest.keyRelease(view, key)

        hold(KEY.Key_Left, 5)
        self.assertLess(self.flight.state.bank_deg, -20)
        self.assertEqual(pilot.bank_deg, 0)
        for _ in range(200):
            page._steer(0.05)
            page.fly_on(0.05)
        self.assertAlmostEqual(self.flight.state.bank_deg, 0, delta=2)
        self.assertIsNotNone(pilot.hold_heading_deg)
        self.assertGreater(self.flight.state.heading_deg, 270)  # it has turned left
        start = self.flight.state.altitude_m
        hold(KEY.Key_Up, 5)
        self.assertGreater(self.flight.state.altitude_m, start + 5)
        self.assertGreater(pilot.hold_altitude_m, start + 5)
        hold(KEY.Key_S, 2)
        self.assertIsNone(pilot.hold_speed_m_s)
        self.assertLess(pilot.throttle, 0.3)
        QTest.keyPress(view, KEY.Key_D)
        page._steer(0.05)
        self.assertEqual(pilot.rudder, 1.0)
        QTest.keyRelease(view, KEY.Key_D)
        self.assertEqual(pilot.rudder, 0.0)

    def test_a_click_leaves_the_keys_with_the_picture(self):
        page = self.page
        page.view.setFocus()

        def click(control):
            QTest.mouseClick(control, Qt.MouseButton.LeftButton)
            page.timer.stop()
            return self.host.focusWidget()

        page.steps.show_step("Fly")
        for control in (page.again, page.direct, page.held[1].hold, page.hands["rudder"].slider):
            self.assertIs(click(control), page.view)
        page.steps.show_step("Compare")
        page.steps.show_step("Try")
        self.assertIs(self.host.focusWidget(), page.view)
        for control in (page.steps.bar, *page.tries.parts, page.aircraft):
            self.assertTrue(control.focusPolicy() & Qt.FocusPolicy.TabFocus)
        page.steps.bar.setFocus(Qt.FocusReason.TabFocusReason)
        QTest.keyClick(page.steps.bar, KEY.Key_Right)
        self.assertEqual(page.steps.current(), "Fly")
        self.assertIs(self.host.focusWidget(), page.steps.bar)

    def test_other_keys_go_their_own_way(self):
        page, view = self.page, self.page.view
        self.assertTrue(page.flying)
        QTest.keyClick(view, KEY.Key_Space)
        self.assertFalse(page.flying)
        QTest.keyClick(view, KEY.Key_Q)
        self.assertEqual(page.down, set())
        QTest.keyPress(view, KEY.Key_Right)
        self.assertEqual(page.down, {KEY.Key_Right})
        QApplication.sendEvent(page, QEvent(QEvent.Type.WindowDeactivate))
        self.assertEqual(page.down, set())  # the window would not hear of its release

    def test_without_help_the_keys_and_sliders_move_the_stick(self):
        page, view = self.page, self.page.view
        page.steps.show_step("Fly")
        pilot = self.flight.pilot
        page.direct.click()
        self.assertTrue(pilot.direct)
        self.assertTrue(page.hands["stick_pitch"].isVisible())
        self.assertFalse(page.held[0].isVisible())
        self.assertTrue(page.held[1].isVisible())  # the throttle still holds the speed
        QTest.keyPress(view, KEY.Key_Right)
        self.assertEqual(pilot.stick_roll, 0.6)
        page._steer(0.05)
        self.fly(1)
        self.assertGreater(self.flight.state.bank_deg, 3)
        QTest.keyRelease(view, KEY.Key_Right)
        self.assertEqual(pilot.stick_roll, 0.0)
        page.direct.click()
        self.assertFalse(page.hands["stick_pitch"].isVisible())
        self.assertIsNotNone(pilot.hold_altitude_m)
        self.fly(20)
        self.assertAlmostEqual(self.flight.state.bank_deg, 0, delta=3)

    def test_every_family_of_aircraft_has_its_own_controls(self):
        page = self.page
        page.steps.show_step("Fly")
        for key, holds, hand in (
            ("SGS", (False, True, True), "pitch_deg"),
            ("F450", (True, True, True), "pitch_deg"),
            ("A320", (True, True, True), "throttle"),
        ):
            with self.subTest(key=key):
                page.choose(key)
                page.timer.stop()
                self.app.processEvents()
                self.assertEqual(self.flight.craft.key, key)
                self.assertEqual(tuple(held.isVisible() for held in page.held), holds)
                self.assertIs(page.held[1].hand, page.hands[hand])
                self.assertEqual(page.gear.isVisible(), self.flight.craft.gear)
        page.gear.click()
        self.fly(20)
        self.assertGreater(self.flight.state.gear, 0.9)

    def test_a_free_balloon_has_no_steering_or_launch_speed(self):
        page = self.page
        page.choose("weather-balloon")
        page.timer.stop()
        page.steps.show_step("Fly")
        self.app.processEvents()
        self.assertFalse(any(held.isVisible() for held in page.held))
        self.assertFalse(page.direct.isVisible() or page.hands["rudder"].isVisible())
        QTest.keyPress(page.view, KEY.Key_A)
        self.assertFalse(page.down)
        QTest.keyRelease(page.view, KEY.Key_A)
        page.steps.show_step("Change")
        page.change_rows[0].toggle.click()
        self.assertTrue(page.changes["altitude_m"].isVisible())
        self.assertTrue(page.changes["load_kg"].isVisible())
        self.assertFalse(page.changes["speed_m_s"].isVisible())
        page.changes["wind_from_deg"].slider.setValue(54)  # 270° from the west
        page.changes["wind_m_s"].slider.setValue(5)
        page.steps.show_step("Compare")
        page.other.setCurrentIndex(page.other.findData(""))
        page.what.setCurrentIndex(page.what.findText("Drift"))
        page.compare_button.click()
        self.assertEqual(page.quantity.currentData(), "East")
        windy, calm = page.compared
        exported = list(csv.DictReader(as_csv(page.compared).splitlines()))
        self.assertEqual({row["experiment"] for row in exported}, {"drift"})
        self.assertEqual(float(exported[0]["wind_target_m_s"]), 5)
        self.assertEqual(float(exported[0]["wind_from_deg"]), 270)
        self.assertEqual(float(exported[-1]["wind_target_m_s"]), 0)
        self.assertEqual(exported[-1]["wind_from_deg"], "")
        self.assertEqual(exported[-1]["design_json"], "")
        self.assertEqual(exported[-1]["studio_version"], __version__)
        self.assertTrue(exported[-1]["jsbsim_version"])
        self.assertGreater(windy.values["East"][0], 275)
        self.assertLess(abs(calm.values["East"][0]), 1)
        page.steps.show_step("Change")
        page.choose("minisgs")
        page.timer.stop()
        self.assertTrue(page.changes["speed_m_s"].isVisible())
        page.steps.show_step("Fly")
        self.assertTrue(page.direct.isVisible() and page.hands["rudder"].isVisible())

    def test_a_drone_leans_forward_with_the_up_key_and_climbs_with_w(self):
        page, view = self.page, self.page.view
        page.choose("F450")
        page.timer.stop()
        pilot = self.flight.pilot
        for key, reached in (
            (KEY.Key_Up, lambda: self.flight.state.ground_speed_m_s > 1),
            (KEY.Key_W, lambda: self.flight.state.climb_m_s > 0.5),
        ):
            QTest.keyPress(view, key)
            for _ in range(30):
                page._steer(0.05)
                page.fly_on(0.05)
            self.assertTrue(reached(), key)
            QTest.keyRelease(view, key)
        self.assertIsNotNone(pilot.hold_altitude_m)
        self.assertIsNotNone(pilot.hold_speed_m_s)

    def test_changes_act_at_once_and_can_be_undone(self):
        page = self.page
        page.steps.show_step("Change")
        self.assertFalse(page.undo.isVisible())
        for name, value in (
            ("wing", 1.5),
            ("load_kg", 100),
            ("wind_m_s", 10),
            ("wind_from_deg", 90),
        ):
            dial = page.changes[name]
            dial.slider.setValue(round((value - dial.least) / dial.step))
            self.assertAlmostEqual(getattr(page.setup(), name), value)
        self.assertTrue(page.undo.isVisible())
        mass = self.flight.state.mass_kg
        self.fly(8)
        self.assertAlmostEqual(self.flight.state.mass_kg, mass + 100, delta=3)
        # Measure the steady crosswind before a platform-dependent turbulent gust can oppose it.
        self.assertAlmostEqual(self.flight.now.east, -10)
        self.assertLess(self.flight.state.east_m, -10)
        turbulence = f"{MILSPEC}/windspeed_at_20ft_AGL-fps"
        page.changes["turbulence"].slider.setValue(1)
        self.assertAlmostEqual(page.setup().turbulence, 1 / 3)
        self.assertAlmostEqual(self.flight.fdm[turbulence], SEVERE_FT_S / 3)
        flight = self.flight
        page.again.click()
        page.timer.stop()
        self.assertIsNot(self.flight, flight)
        self.assertEqual(self.flight.setup, page.setup())
        self.assertAlmostEqual(self.flight.state.mass_kg, mass + 100, delta=3)
        page.undo.click()
        self.assertFalse(page.undo.isVisible())
        self.assertEqual(self.flight.fdm[turbulence], 0)
        self.assertEqual(page.changes["wing"].reading.text(), "100 %")
        self.fly(3)
        self.assertAlmostEqual(self.flight.state.mass_kg, mass, delta=3)
        height = page.changes["altitude_m"]
        height.slider.setValue(height.slider.maximum())
        self.assertAlmostEqual(self.flight.state.altitude_m, 1000, delta=20)  # not before the next
        page.again.click()
        page.timer.stop()
        self.assertAlmostEqual(self.flight.state.altitude_m, 2000, delta=2)

    def test_what_cannot_fly_is_said_and_the_flight_goes_on(self):
        page, flight = self.page, self.flight
        with patch.object(sandbox_panel, "Sandbox", side_effect=SandboxError("It is too heavy.")):
            page.again.click()
            self.assertEqual(page.notice.text(), "It is too heavy.")
            page.choose("A320")
        self.assertIs(self.flight, flight)
        self.assertEqual(page.aircraft.currentData(), "c172p")

    def test_the_end_of_a_flight_asks_for_a_new_one(self):
        page = self.page
        self.flight.pilot.hold_altitude_m = None
        self.flight.pilot.pitch_deg = -20
        page.pace.setCurrentIndex(page.pace.findData(10))
        self.assertEqual(page.rate, 10)
        for _ in range(100):
            page.fly_on(1)
        self.assertRegex(page.notice.text(), "ground")
        self.assertEqual(self.green(), ["Start again"])
        self.assertFalse(page.pause.isVisible())
        ended = self.flight
        self.experiment("gust")  # it begins again by itself
        self.assertIsNot(self.flight, ended)
        self.assertIsNotNone(page.run)
        self.assertEqual(self.green(), ["Cut the power"])

    def test_two_aircraft_do_the_same_and_lie_side_by_side(self):
        page = self.page
        page.steps.show_step("Compare")
        self.assertEqual(page.other.currentData(), "SGS")
        self.assertEqual(page.other.findData("c172p"), -1)  # no use without a change
        self.assertFalse(page.table.isVisible())
        page.other.setCurrentIndex(page.other.findData("A320"))
        page.what.setCurrentIndex(page.what.findText("Climb"))
        page.compare_button.click()
        self.assertEqual([f.craft.key for f in page.compared], ["c172p", "A320"])
        self.assertIn("Airbus A320", page.outcome.text())
        self.assertGreaterEqual(page.table.rowCount(), 1)
        self.assertRegex(page.table.item(0, 1).text(), r"\d .*m")
        self.assertEqual(page.quantity.currentData(), "Height")
        self.assertEqual(page.chart.title, "Height from the start (m)")
        page.quantity.setCurrentIndex(page.quantity.findData("Speed"))
        self.assertEqual(page.chart.title, "Speed (km/h)")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "two.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                page.save_compared.click()
            with path.open(encoding="utf-8-sig", newline="") as file:
                found = {row["flight"] for row in csv.DictReader(file)}
        self.assertEqual(found, {flight.label for flight in page.compared})
        page.scale.setCurrentIndex(1)  # a comparison would mix the units, so it goes
        self.assertEqual(page.compared, ())
        self.assertIs(self.flight.units, UNITS["aviation"])
        self.assertFalse(page.table.isVisible())
        self.assertIn("kt", page.hands["hold_speed_m_s"].reading.text())

    def test_trainer_step_uses_fixed_settings_only_for_the_two_trainers(self):
        page = self.page
        page.changes["wind_m_s"].slider.setValue(5)
        page.steps.show_step("Compare")
        name = "Trainer throttle step"
        self.assertEqual(page.what.findText(name), -1)
        page.other.setCurrentIndex(page.other.findData("J3Cub"))
        page.what.setCurrentIndex(page.what.findText(name))
        self.assertTrue(page.trainer_note.isVisible())
        self.assertIn("calm", page.trainer_note.text())
        page.scale.setCurrentIndex(page.scale.findData("aviation"))
        page.compare_button.click()
        self.assertEqual([f.craft.key for f in page.compared], ["c172p", "J3Cub"])
        self.assertEqual(page.quantity.currentData(), "Height")
        self.assertEqual(page.chart.title, "Height from the start (ft)")
        self.assertEqual(page.table.item(0, 1).text(), "-270 ft")
        self.assertEqual(page.table.item(0, 2).text(), "-122 ft")
        self.assertEqual(page.setup().wind_m_s, 5)
        self.assertEqual(self.flight.time_s, 0)
        rows = list(csv.DictReader(as_csv(page.compared).splitlines()))
        self.assertEqual(len(rows), 802)
        self.assertEqual(rows[400]["time_s"], "40")
        self.assertEqual({row["experiment"] for row in rows}, {"trainer_step"})
        self.assertEqual({row["aircraft_key"] for row in rows}, {"c172p", "J3Cub"})
        self.assertEqual(float(rows[0]["wind_target_m_s"]), 0)
        self.assertEqual(rows[0]["wind_ramp_end_s"], "")
        page.what.setCurrentIndex(page.what.findText("Trainer crosswind"))
        self.assertIn("10 kt", page.trainer_note.text())
        page.compare_button.click()
        self.assertEqual(page.quantity.currentData(), "Bank")
        self.assertEqual(page.compared[0].values["East"][1], "ft")
        rows = list(csv.DictReader(as_csv(page.compared).splitlines()))
        for row in (rows[0], rows[-1]):
            self.assertEqual(row["experiment"], "trainer_wind")
            self.assertEqual(row["experiment_name"], "Trainer crosswind")
            self.assertAlmostEqual(float(row["wind_target_m_s"]), 10 * 1852 / 3600, places=5)
            self.assertEqual(row["wind_from_deg"], "270")
            self.assertEqual((row["wind_ramp_start_s"], row["wind_ramp_end_s"]), ("5", "10"))
            self.assertAlmostEqual(float(row["start_altitude_m"]), 914.4, places=3)
        self.assertEqual(page.setup().wind_m_s, 5)
        self.assertEqual(self.flight.time_s, 0)
        with patch("aerostudio.sandbox_experiments.run_flight", side_effect=ValueError("No trim.")):
            page.compare_button.click()
        self.assertIn("No trim.", page.outcome.text())
        self.assertFalse(page.compared)
        page.other.setCurrentIndex(page.other.findData("A320"))
        self.assertFalse(page.trainer_note.isVisible())
        self.assertEqual(page.what.findText(name), -1)
        self.assertEqual(page.what.findText("Trainer crosswind"), -1)

    def test_comparison_results_clear_only_when_inputs_change(self):
        page = self.page
        page.steps.show_step("Compare")
        page.other.setCurrentIndex(page.other.findData("J3Cub"))
        page.what.setCurrentIndex(page.what.findText("Trainer throttle step"))
        page.compare_button.click()
        original = page.compared
        self.assertTrue(original)

        page.steps.show_step("Change")
        page.steps.show_step("Compare")
        self.assertIs(page.compared, original)
        self.assertTrue(page.save_compared.isVisible())

        def assert_cleared():
            self.assertFalse(page.compared)
            self.assertFalse(page.table.isVisible())
            self.assertFalse(page.save_compared.isVisible())
            self.assertEqual(page.outcome.text(), "")
            self.assertEqual(page.chart.accessibleDescription(), EMPTY)

        page.what.setCurrentIndex(page.what.findText("Trainer crosswind"))
        self.assertIn("10 kt", page.trainer_note.text())
        assert_cleared()

        page.what.setCurrentIndex(page.what.findText("Drift"))
        page.compare_button.click()
        page.other.setCurrentIndex(page.other.findData("c172r"))
        self.assertEqual(page.what.currentText(), "Drift")
        assert_cleared()

        page.compare_button.click()
        page.steps.show_step("Change")
        page.changes["wind_m_s"].slider.setValue(5)
        page.steps.show_step("Compare")
        assert_cleared()

        page.compare_button.click()
        page.steps.show_step("Change")
        page.undo_changes()
        page.steps.show_step("Compare")
        assert_cleared()

        page.compare_button.click()
        page.choose("c182")
        assert_cleared()

    def test_a_changed_aircraft_meets_itself_as_built(self):
        page = self.page
        wing = page.changes["wing"]
        wing.slider.setValue(wing.slider.maximum())
        page.steps.show_step("Compare")
        self.assertEqual(page.other.currentText(), "The same as built")
        page.what.setCurrentIndex(page.what.findText("Hit a gust"))
        page.compare_button.click()
        changed, built = page.compared
        self.assertEqual((changed.craft.key, built.craft.key), ("c172p", "c172p"))
        self.assertIn("changed", changed.label)
        self.assertIn("as built", built.label)
        self.assertGreater(
            max(state.load_factor_g for state in changed.history),
            max(state.load_factor_g for state in built.history),
        )
        with patch.object(sandbox_panel, "fly", side_effect=SandboxError("It cannot fly.")):
            page.compare_button.click()
        self.assertEqual((page.compared, page.outcome.text()), ([], "It cannot fly."))

    def test_a_flight_is_saved_as_a_table(self):
        page = self.page
        page.steps.show_step("Fly")
        self.fly(2)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "flight.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                page.save_flight.click()
            rows = list(csv.DictReader(path.read_text(encoding="utf-8-sig").splitlines()))
            self.assertEqual(len(rows), 21)
            self.assertNotIn("experiment", rows[0])
            self.assertEqual((rows[0]["time_s"], rows[-1]["engines"]), ("0", "1"))
            missing = str(Path(folder) / "none" / "flight.csv")
            with (
                patch.object(QFileDialog, "getSaveFileName", return_value=(missing, "")),
                patch.object(sandbox_panel, "warn") as warned,
            ):
                page.save_flight.click()
            warned.assert_called_once()
        with (
            patch.object(QFileDialog, "getSaveFileName", return_value=("", "")),
            patch.object(sandbox_panel, "save_csv") as saved,
        ):
            page.save_flight.click()
        saved.assert_not_called()

    def test_an_aircraft_of_ones_own_joins_the_list_and_flies_until_it_is_deleted(self):
        page = self.page
        design = replace(sandbox_builder.STARTS[2], name="My aircraft")

        class Dialog:
            DialogCode = sandbox_panel.BuildDialog.DialogCode
            DELETED = sandbox_panel.BuildDialog.DELETED
            answer = DialogCode.Accepted

            def __init__(self, parent, known):
                self.known = known

            def exec(self):
                return self.answer

            def design(self):
                return design

            def deleteLater(self):
                pass

        with (
            patch.object(sandbox_panel, "BuildDialog", Dialog),
            patch.object(sandbox_builder, "save", side_effect=OSError("The disk is full.")),
            patch.object(sandbox_panel, "warn") as warned,
        ):
            page.build.click()
            warned.assert_called_once()
            self.assertIn("The disk is full.", warned.call_args.args[2])
            page.timer.stop()
            self.assertEqual(self.flight.craft.name, "My aircraft")
            self.assertEqual(page.aircraft.currentText(), "My aircraft")
            self.fly(10)
            self.assertEqual(self.flight.over, "")
            flight, Dialog.answer = self.flight, Dialog.DialogCode.Rejected
            page.build.click()
            self.assertIs(self.flight, flight)
            Dialog.answer = Dialog.DELETED
            with patch.object(
                sandbox_builder, "forget", side_effect=(PermissionError, None)
            ) as gone:
                page.build.click()
                self.assertIn("could not delete My aircraft", warned.call_args.args[2])
                self.assertIs(self.flight, flight)
                page.build.click()
                gone.assert_called_with("My aircraft")
            page.timer.stop()
            self.assertEqual(self.flight.craft.key, "c172p")
            self.assertEqual(page.aircraft.findText("My aircraft"), -1)
        with patch.object(sandbox_builder, "saved", return_value=(design,)):
            again = SandboxPanel()
            self.addCleanup(again.deleteLater)
            again.show()
            self.assertGreaterEqual(again.aircraft.findText("My aircraft"), 0)
            again.hide()

    def test_the_view_follows_the_lists_under_it(self):
        page = self.page
        with patch.object(page.view, "set_camera") as turned:
            page.camera.setCurrentIndex(page.camera.findData("cockpit"))
        turned.assert_called_once_with("cockpit")

    def test_the_sources_name_the_model_and_its_limits(self):
        page = self.page
        text = page.about.text()
        self.assertIn(self.flight.craft.name, text)
        self.assertIn("never to plan a real flight", text)
        page.choose("Boeing314")
        page.timer.stop()
        self.assertIn("licence", page.about.text())


class ChartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_comparison_keeps_the_design_that_flew_even_after_a_same_name_edit(self):
        from aerostudio.sandbox import Sandbox, usual_setup
        from aerostudio.sandbox_experiments import Comparison, Flight

        with tempfile.TemporaryDirectory() as folder:
            original = replace(sandbox_builder.STARTS[2], name="A, B")
            model = sandbox_builder.build(original, folder)
            box = Sandbox(model, usual_setup(model))
            box.advance(1)
            run = Flight(
                model.name, model, tuple(box.history), "", {}, Comparison(EXPERIMENTS[0], box.setup)
            )
            edited = sandbox_builder.build(replace(original, sweep_deg=11.0), folder)
            self.assertEqual(model.key, edited.key)
            self.assertNotEqual(model.design_json, edited.design_json)
            fake = SimpleNamespace(frozen=True, executable=str(Path(folder) / "Studio.exe"))
            info = Path(folder) / "Build information.txt"

            def row():
                return next(csv.DictReader(as_csv([run]).splitlines()))

            with patch("aerostudio.sandbox_chart.sys", fake):
                self.assertEqual(row()["studio_build"], "")
                info.write_text("invalid version", encoding="utf-8")
                self.assertEqual(row()["studio_commit"], "")
                info.write_text(
                    f"AeroSystems Studio {__version__}\nBuild 42\nCommit {'a' * 40}\nWindows x64\n",
                    encoding="utf-8-sig",
                )
                saved = row()
            self.assertEqual((saved["studio_build"], saved["studio_commit"]), ("42", "a" * 40))
            self.assertEqual(sandbox_builder.Design(**json.loads(saved["design_json"])), original)

    def test_two_flights_are_two_lines_and_no_flight_is_a_hint(self):
        from aerostudio.sandbox import Sandbox, usual_setup
        from aerostudio.sandbox_experiments import Comparison, Flight
        from aerostudio.sandbox_fleet import craft

        cessna = craft("c172p")
        flights = []
        for name, climb in (("up", 5), ("down", -5)):
            box = Sandbox(cessna, usual_setup(cessna))
            box.pilot.hold_altitude_m = None
            box.pilot.pitch_deg = climb
            box.advance(20)
            flights.append(Flight(name, cessna, tuple(box.history), "", {}))
        chart = FlightChart()
        self.addCleanup(chart.deleteLater)
        chart.resize(500, 300)

        def colours():
            image = chart.grab().toImage()
            found = set()
            for x in range(0, image.width(), 1):
                for y in range(0, image.height(), 1):
                    found.add(QColor(image.pixel(x, y)).name())
            return found & {CHART_TEAL, CHART_AMBER}

        chart.clear()
        self.assertEqual((colours(), chart.accessibleDescription()), (set(), EMPTY))
        title, _, value = CHARTS["Height"]
        chart.show_flights(flights, title, "m", value)
        self.assertEqual(colours(), {CHART_TEAL, CHART_AMBER})
        self.assertIn("up: from ", chart.accessibleDescription())
        lines = as_csv(flights).splitlines()
        self.assertEqual(len(lines), 1 + sum(len(flight.history) for flight in flights))
        self.assertIn("altitude_m", lines[0])
        # A manually assembled table may mix a free flight and a comparison.
        mixed = [flights[0], replace(flights[1], comparison=Comparison(EXPERIMENTS[0], box.setup))]
        rows = list(csv.DictReader(as_csv(mixed).splitlines()))
        self.assertEqual(rows[0]["experiment"], "")
        self.assertEqual(rows[-1]["experiment"], EXPERIMENTS[0].key)
        self.assertNotIn(None, rows[0])


if __name__ == "__main__":
    unittest.main()
