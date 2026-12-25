"""The control law for everything with a wing (aerostudio/sandbox_wing.py)."""

import unittest

from aerostudio.sandbox_fleet import craft, fleet
from aerostudio.sandbox_model import FT_PER_M, KT_PER_M_S, Model
from aerostudio.sandbox_types import Pilot, Setup
from aerostudio.sandbox_wing import Wing, flap_command


class Flight:
    """An aircraft after its usual start, flown by the law alone, without the rest of the Sandbox."""

    def __init__(self, key, altitude_m=None):
        self.craft = craft(key)
        self.start_m = altitude_m or self.craft.altitude_m[2]
        self.start_m_s = self.craft.speed_m_s[2]
        self.fdm = Model(self.craft).fdm
        self.law = Wing(self.fdm, self.craft)
        self.law.begin(Setup(self.start_m, self.start_m_s))
        self.pilot = Pilot(
            hold_altitude_m=self.start_m if self.craft.engines else None,
            hold_speed_m_s=self.start_m_s,
            hold_heading_deg=0.0,
        )

    def fly(self, seconds):
        """Fly on and return the load factors on the way."""
        step, loads = self.fdm.get_delta_t(), []
        for _ in range(round(seconds / step)):
            self.law.steer(self.pilot, step)
            self.fdm.run()
            loads.append(self.fdm["accelerations/Nz"])
        return loads

    def let_go(self, **wishes):
        """Hold nothing and ask for this instead."""
        self.pilot = Pilot(**wishes)

    @property
    def height_m(self):
        return self.fdm["position/h-sl-ft"] / FT_PER_M

    @property
    def speed_m_s(self):
        return self.fdm["velocities/vc-kts"] / KT_PER_M_S

    def angle(self, name):
        return self.fdm[f"attitude/{name}-deg"]


class WingTests(unittest.TestCase):
    def test_every_winged_aircraft_holds_its_usual_start_and_turns(self):
        for each in fleet():
            if each.law != "wing":
                continue
            with self.subTest(each.key):
                flight = Flight(each.key)
                flight.fly(4)
                self.assertEqual(flight.law.running(), (True,) * each.engines)
                if each.engines:
                    self.assertAlmostEqual(flight.height_m, flight.start_m, delta=10)
                self.assertAlmostEqual(flight.speed_m_s, flight.start_m_s, delta=1)
                self.assertAlmostEqual(flight.angle("phi"), 0, delta=2)
                flight.pilot.hold_heading_deg, flight.pilot.bank_deg = None, 30.0
                flight.fly(10)
                self.assertAlmostEqual(flight.angle("phi"), 30, delta=3)
                self.check_parts(flight)

    def check_parts(self, flight):
        """The page has a switch for each of these, and some models only pretend to have them."""
        fdm, pilot = flight.fdm, flight.pilot
        if flight.craft.speedbrake:
            drag, pilot.speedbrake = fdm["forces/fwx-aero-lbs"], 1.0
            flight.fly(3)
            self.assertGreater(fdm["forces/fwx-aero-lbs"], 1.1 * drag)
            pilot.speedbrake = 0.0
        if flight.craft.gear:
            pilot.gear_down = True
            flight.fly(6)
            self.assertGreater(fdm["gear/gear-pos-norm"], 0.2)
        if flight.craft.flaps:
            alpha, pilot.flaps = fdm["aero/alpha-deg"], 1.0
            if flight.craft.kind == "Airliners":
                flight.fly(2)
                self.assertEqual(fdm["fcs/flap-cmd-norm"], 0)
                self.assertEqual(fdm["fcs/flap-pos-norm"], 0)
                # Direct flight still exercises the aircraft's own full flap travel.
                pilot.direct = True
                flight.fly(0.5)
                self.assertEqual(fdm["fcs/flap-cmd-norm"], 1)
                self.assertGreater(fdm["fcs/flap-pos-norm"], 0)
                return
            flight.fly(20)
            self.assertLess(fdm["aero/alpha-deg"], alpha - 0.5)

    def test_airliner_flaps_follow_measured_speed_and_can_always_retract(self):
        flight = Flight("A320")
        pilot, fdm = flight.pilot, flight.fdm
        pilot.flaps = 1.0
        pilot.hold_speed_m_s = 98
        flight.fly(1)
        self.assertEqual(fdm["fcs/flap-cmd-norm"], 0)
        flight.fly(120)
        self.assertAlmostEqual(fdm["fcs/flap-pos-norm"], 1.0, delta=0.01)
        pilot.flaps = 0.0
        flight.fly(26)  # the A320 model takes 24 seconds to travel the full range
        self.assertAlmostEqual(fdm["fcs/flap-pos-norm"], 0, delta=0.01)

    def test_accelerating_limits_further_extension_without_retracting_for_the_pilot(self):
        liner = craft("A320")
        self.assertAlmostEqual(flap_command(liner, False, 1, 0, 112.5), 0.5)
        self.assertEqual(flap_command(liner, False, 1, 0.6, 145), 0.6)
        self.assertEqual(flap_command(liner, False, 0.1, 0.6, 145), 0.1)
        self.assertEqual(flap_command(liner, True, 1, 0, 145), 1)

    def test_it_goes_to_another_height_speed_and_heading(self):
        flight = Flight("c172p")
        flight.pilot.hold_altitude_m += 30
        flight.pilot.hold_speed_m_s = 45.0
        flight.pilot.hold_heading_deg = 340.0  # to the left, which is the shorter way
        flight.fly(3)
        self.assertLess(flight.angle("phi"), -5)
        flight.fly(57)
        self.assertAlmostEqual(flight.height_m, flight.start_m + 30, delta=2)
        self.assertAlmostEqual(flight.speed_m_s, 45, delta=0.5)
        self.assertAlmostEqual(flight.angle("psi"), 340, delta=1)

    def test_far_too_fast_it_closes_the_throttle_and_lifts_the_nose(self):
        flight = Flight("c172p")
        flight.pilot.hold_speed_m_s = 40.0
        flight.fly(3)
        self.assertEqual(flight.law.throttle, 0.0)
        self.assertGreater(flight.height_m, flight.start_m)
        flight.fly(40)
        self.assertAlmostEqual(flight.speed_m_s, 40, delta=0.5)
        self.assertAlmostEqual(flight.height_m, flight.start_m, delta=2)

    def test_the_pilot_can_set_the_nose_the_bank_and_the_throttle(self):
        flight = Flight("c172p")
        flight.let_go(pitch_deg=6.0, bank_deg=-20.0, throttle=0.9)
        flight.fly(8)
        self.assertAlmostEqual(flight.angle("theta"), 6, delta=1)
        self.assertAlmostEqual(flight.angle("phi"), -20, delta=2)
        self.assertEqual(flight.fdm["fcs/throttle-cmd-norm[0]"], 0.9)

    def test_the_stick_moves_the_controls_and_nothing_else_does(self):
        flight = Flight("c172p")
        flight.let_go(direct=True, stick_pitch=0.3, stick_roll=0.4, rudder=0.5)
        flight.fly(0.3)
        for found, wished in zip(flight.law.stick(), (0.3, 0.4, 0.5), strict=True):
            self.assertAlmostEqual(found, wished)
        for axis in "pqr":  # right wing down, nose up, nose right
            self.assertGreater(flight.fdm[f"velocities/{axis}-rad_sec"], 0.02)

    def test_a_control_without_effect_only_does_what_the_pilot_says(self):
        flight = Flight("c172p")
        flight.law.effect["rudder"] = 0.0
        flight.pilot.rudder = 0.5
        flight.fly(0.1)
        self.assertEqual(flight.law.stick()[2], 0.5)

    def test_taking_over_a_deep_stall_releases_the_stick_and_restores_the_glide(self):
        flight = Flight("SGS")
        flight.let_go(direct=True, stick_pitch=1.0)
        flight.fly(8)
        self.assertGreater(flight.fdm["aero/alpha-deg"], 35)
        self.assertEqual(flight.law.stick()[0], 1)
        flight.let_go(hold_speed_m_s=flight.start_m_s, hold_heading_deg=0)
        flight.fly(30)
        self.assertLess(abs(flight.fdm["aero/alpha-deg"]), 8)
        self.assertAlmostEqual(flight.speed_m_s, flight.start_m_s, delta=3)
        self.assertGreater(flight.height_m, flight.start_m - 250)

    def test_without_any_engine_it_glides_steadily_and_climbs_back_later(self):
        flight = Flight("A320")
        for number in range(2):
            flight.law.fail(number)
        flight.fly(20)
        loads = flight.fly(10)
        self.assertGreater(min(loads), 0.95)
        self.assertLess(max(loads), 1.05)
        self.assertAlmostEqual(flight.speed_m_s, flight.start_m_s, delta=1)
        self.assertLess(flight.height_m, flight.start_m - 200)
        flight.law.restart()
        flight.fly(60)
        self.assertEqual(flight.law.running(), (True, True))
        self.assertAlmostEqual(flight.height_m, flight.start_m, delta=10)
        self.assertAlmostEqual(flight.speed_m_s, flight.start_m_s, delta=1)

    def test_without_engine_and_held_speed_the_pilot_sets_the_nose(self):
        for key in ("SGS", "c172p"):
            with self.subTest(key):
                flight = Flight(key)
                for number in range(flight.craft.engines):
                    flight.law.fail(number)
                flight.let_go(pitch_deg=-6.0)
                flight.fly(8)
                self.assertAlmostEqual(flight.angle("theta"), -6, delta=1)

    def test_with_one_engine_the_twin_otter_keeps_its_speed(self):
        flight = Flight("DHC6")
        flight.law.fail(0)
        flight.fly(40)
        self.assertEqual(flight.law.running(), (False, True))
        self.assertAlmostEqual(flight.speed_m_s, flight.start_m_s, delta=1)
        self.assertAlmostEqual((flight.angle("psi") + 180) % 360 - 180, 0, delta=3)

    def test_a_failed_engine_starts_again_and_the_others_run_on(self):
        for key in ("Boeing314", "pa28", "c310", "f16", "pc7"):
            with self.subTest(key):
                flight = Flight(key)
                flight.law.fail(0)
                flight.fly(3)
                self.assertFalse(flight.law.running()[0])
                flight.law.restart()
                flight.fly(3)
                self.assertTrue(all(flight.law.running()))

    def test_the_mixture_follows_the_height_unless_the_aircraft_has_its_own(self):
        flight = Flight("c172p", 2000)
        flight.fly(1.5)
        ratio = flight.fdm["atmosphere/P-psf"] / 2116.2
        self.assertLess(ratio, 0.8)
        self.assertAlmostEqual(flight.fdm["fcs/mixture-cmd-norm[0]"], 1.15 * ratio, places=3)
        flight = Flight("c310")
        flight.fly(1.5)
        self.assertEqual(flight.fdm["fcs/mixture-cmd-norm[0]"], 1.0)


if __name__ == "__main__":
    unittest.main()
