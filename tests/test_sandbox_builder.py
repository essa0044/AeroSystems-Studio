"""An aircraft from a few numbers: it flies in JSBSim as estimated, and the warnings are true and so is their advice."""

import itertools
import json
import random
import re
import tempfile
import unittest
from dataclasses import replace
from math import atan, degrees, exp, isfinite, log, sqrt
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

import jsbsim

from aerostudio import sandbox_builder, settings
from aerostudio.sandbox import Sandbox, usual_setup
from aerostudio.sandbox_builder import (
    DESIGN_KINDS,
    LIMITS,
    STARTS,
    Design,
    _Airframe,
    build,
    check,
    estimate,
    forget,
    save,
    saved,
)
from aerostudio.sandbox_types import SandboxError

GLIDER, ULTRALIGHT, LIGHT, SAILPLANE, BIZJET, AIRLINER = STARTS
FT_PER_M, KT_PER_M_S, N_PER_LBF = 1 / 0.3048, 3600 / 1852, 4.4482216


def some_design(number):
    """A design of any size, whose wing and engines are in some proportion to its mass."""
    dice = random.Random(number)

    def between(least, most):
        return exp(dice.uniform(log(least), log(most)))

    kind = DESIGN_KINDS[number % 3]
    mass, engines = between(1, 400_000), dice.randint(1, 4)
    area = max(0.05, min(900, mass / (25 * (mass / 10) ** 0.27 * between(0.4, 2.0))))
    span = max(0.5, min(90, sqrt(dice.uniform(4, 30 if kind == "Glider" else 14) * area)))
    return Design(
        f"Number {number}",
        kind,
        span,
        area,
        mass,
        dice.choice((0.0, dice.uniform(0, 45))),
        engines,
        min(12_000, mass * between(0.05, 0.35) / engines),
        min(500_000, 9.81 * mass * between(0.15, 0.7) / engines),
        between(0.6, 1.7),
        dice.uniform(5, 45),
    )


class BuilderTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def load(self, design):
        """The design in JSBSim, which finds all files under one root folder."""
        craft = build(design, self.folder)
        fdm = jsbsim.FGFDMExec(str(self.folder))
        fdm.set_debug_level(0)
        self.assertTrue(fdm.load_model(craft.key))
        return craft, fdm

    def start(self, design):
        """Steady flight with the elevator centred, which is what the tail is set for. Return the craft and JSBSim."""
        craft, fdm = self.load(design)
        frame = _Airframe(design)
        speed = min(craft.speed_m_s[1], max(craft.speed_m_s[0], frame.usual))
        height = craft.altitude_m[2]
        true = sandbox_builder._true(speed, height)
        drag = frame.drag(true, height)
        fdm["ic/h-sl-ft"], fdm["ic/vc-kts"] = height * FT_PER_M, speed * KT_PER_M_S
        fdm["ic/alpha-deg"] = 1.0
        if craft.engines:
            need = drag / (craft.engines * frame.thrust(true, height))
            for number in range(craft.engines):
                fdm[f"fcs/throttle-cmd-norm[{number}]"] = need
        else:
            fdm["ic/gamma-deg"] = -degrees(atan(drag / frame.weight))
        fdm.run_ic()
        fdm.get_propulsion().init_running(-1)
        if craft.engines:
            fdm.do_trim(1)
        else:
            self.balance(fdm)
        return craft, fdm

    def balance(self, fdm):
        """Trim a glider, which JSBSim cannot: the elevator against the pitching, the angle of attack for the lift."""
        for _ in range(12):
            missing = 1 - fdm["forces/fwz-aero-lbs"] / fdm["inertia/weight-lbs"]
            fdm["ic/alpha-deg"] += 5 * missing
            fdm.run_ic()
            before = fdm["accelerations/qdot-rad_sec2"]
            fdm["fcs/elevator-cmd-norm"] += 0.01
            fdm.run_ic()
            slope = (fdm["accelerations/qdot-rad_sec2"] - before) / 0.01
            fdm["fcs/elevator-cmd-norm"] -= 0.01 + before / slope
            fdm.run_ic()

    def stays_up(self, design, seconds=20.0):
        """Fly hands off, but for a small push each way on the elevator and the ailerons. Return what went wrong."""
        craft, fdm = self.start(design)
        elevator, pitch, alpha = (
            fdm[name] for name in ("fcs/elevator-cmd-norm", "attitude/theta-deg", "aero/alpha-deg")
        )
        push = min(1.0, max(0.1, 5 * design.span_m * KT_PER_M_S / fdm["velocities/vc-kts"]))
        step = fdm.get_delta_t()
        for number in range(int(seconds / step)):
            time = number * step
            shares = [
                1
                if since <= time < since + push
                else -1
                if since + push <= time < since + 2 * push
                else 0
                for since in (1.0, 5.0)
            ]
            fdm["fcs/elevator-cmd-norm"] = elevator - 0.1 * shares[0]
            fdm["fcs/aileron-cmd-norm"] = 0.15 * shares[1]
            fdm.run()
            off = {
                "bank": abs(fdm["attitude/phi-deg"]) / 60,
                "pitch": abs(fdm["attitude/theta-deg"] - pitch) / 30,
                "angle of attack": abs(fdm["aero/alpha-deg"] - alpha) / 12,
                "sideslip": abs(fdm["aero/beta-deg"]) / 25,
            }
            wrong = [name for name, share in off.items() if not share < 1]
            if wrong:
                return f"{wrong} after {time:.1f} s"
        return ""

    def test_the_starting_points_fly_as_estimated(self):
        for design in STARTS:
            with self.subTest(design.name):
                self.assertEqual(check(design), ())
                craft, fdm = self.start(design)
                self.assertEqual((craft.kind, craft.law), ("Your own", "wing"))
                self.assertAlmostEqual(fdm["forces/fwz-aero-lbs"] / fdm["inertia/weight-lbs"], 1, 1)
                self.assertLess(abs(fdm["fcs/elevator-cmd-norm"]), 0.1)
                frame, speed = _Airframe(design), fdm["velocities/vt-fps"] / FT_PER_M
                height = craft.altitude_m[2]
                back = sandbox_builder._air(height)[0] / 2 * speed**2 * frame.windmill
                drag = frame.drag(speed, height) + back
                self.assertAlmostEqual(fdm["forces/fwx-aero-lbs"] * N_PER_LBF / drag, 1, delta=0.03)
                self.assertEqual(self.stays_up(design), "")

    def test_random_designs_without_a_warning_fly(self):
        fine = [design for design in map(some_design, range(60)) if not check(design)]
        self.assertGreater(len(fine), 30)
        for design in fine:
            with self.subTest(design.name):
                self.assertEqual(self.stays_up(design), "")

    def test_a_design_with_a_warning_does_go_wrong(self):
        self.assertIn("pitch", self.stays_up(replace(LIGHT, balance=60.0)))

    def test_it_comes_near_real_aircraft(self):
        cessna = Design("Cessna 172P", DESIGN_KINDS[1], 10.97, 16.17, 1089, 0, 1, 119.3)
        glider = Design("Schweizer 2-33A", DESIGN_KINDS[0], 15.54, 20.39, 472)
        learjet = Design("Learjet 35A", DESIGN_KINDS[2], 12.04, 23.53, 8300, 13, 2, 0, 15_570)
        boeing = Design("Boeing 737-800", DESIGN_KINDS[2], 34.32, 124.6, 79_010, 25, 2, 0, 121_400)
        for design, what, published, share in (  # the table in the module's docstring
            (cessna, "stall_m_s", 26.2, 0.05),
            (cessna, "top_m_s", 63.3, 0.05),
            (cessna, "climb_m_s", 3.56, 0.10),
            (cessna, "glide", 9.0, 0.20),
            (glider, "stall_m_s", 16.1, 0.05),
            (glider, "glide", 22.25, 0.30),
            (learjet, "climb_m_s", 23.0, 0.05),
            (boeing, "glide", 17.7, 0.05),
        ):
            with self.subTest(design.name, what=what):
                value = getattr(estimate(design), what)
                self.assertAlmostEqual(value / published, 1, delta=share)
        for design, height, published in ((learjet, 7620, 242.3), (boeing, 10_668, 243.2)):
            speeds = [
                speed for speed in range(150, 300) if _Airframe(design).spare(speed, height) > 0
            ]
            self.assertAlmostEqual(speeds[-1] / published, 1, delta=0.05)

    def test_the_sandbox_flies_them(self):
        for design in STARTS:
            with self.subTest(design.name):
                craft = build(design, self.folder)
                least, most, usual = craft.altitude_m
                self.assertTrue(least <= usual <= most)
                box = Sandbox(craft, usual_setup(craft))
                box.advance(5)
                self.assertEqual(box.over, "")
                self.assertAlmostEqual(box.state.airspeed_m_s, craft.speed_m_s[2], delta=2)

    def test_jsbsim_finds_the_files_by_three_paths_as_well(self):
        craft = build(AIRLINER, self.folder)
        fdm = jsbsim.FGFDMExec(None)
        fdm.set_debug_level(0)
        fdm.set_aircraft_path(str(self.folder / "aircraft"))
        fdm.set_engine_path(str(self.folder / "engine"))
        fdm.set_systems_path(str(self.folder / "systems"))
        self.assertTrue(fdm.load_model(craft.key))
        self.assertAlmostEqual(fdm["metrics/bw-ft"], 34.3 * FT_PER_M, 3)

    def test_engines_give_half_their_thrust_at_half_throttle_and_none_when_stopped(self):
        craft, fdm = self.start(AIRLINER)
        thrust = []
        for lever in (1.0, 0.5):
            for number in range(craft.engines):
                fdm[f"fcs/throttle-cmd-norm[{number}]"] = lever
            for _ in range(1200):
                fdm.run()
            thrust.append(fdm["propulsion/engine[1]/thrust-lbs"])
        self.assertAlmostEqual(thrust[1] / thrust[0], 0.5, delta=0.05)
        fdm["propulsion/cutoff_cmd"] = 1
        fdm.run()
        self.assertEqual(fdm["propulsion/engine[1]/thrust-lbs"], 0)

    def test_the_advice_works(self):
        for design, starts, field, pattern in (
            (
                replace(LIGHT, mass_kg=20_000.0),
                "It weighs so much",
                "wing_area_m2",
                r"least ([\d,.]+) m²",
            ),
            (
                replace(LIGHT, mass_kg=20_000.0),
                "It weighs so much",
                "mass_kg",
                r"most ([\d,.]+) kg",
            ),
            (
                replace(LIGHT, mass_kg=5.0),
                "It weighs so little",
                "wing_area_m2",
                r"most ([\d,.]+) m²",
            ),
            (replace(LIGHT, mass_kg=5.0), "It weighs so little", "mass_kg", r"least ([\d,.]+) kg"),
            (
                replace(LIGHT, span_m=30.0),
                "The wing is 56 times",
                "wing_area_m2",
                r"of ([\d,.]+) m²",
            ),
            (
                replace(LIGHT, balance=60.0),
                "The balance is at 60 %",
                "balance",
                r"balance to (\d+) %",
            ),
            (replace(LIGHT, balance=50.0), "The balance is at 50 %", "tail", r"tail of ([\d.]+)"),
            (replace(LIGHT, balance=44.0), "The balance is at 44 %", "tail", r"tail of ([\d.]+)"),
            (
                replace(LIGHT, tail=0.4, balance=15.0),
                "The tail is too small",
                "tail",
                r"tail of ([\d.]+)",
            ),
            (
                replace(LIGHT, power_kw_each=20.0),
                "The engine is too weak",
                "power_kw_each",
                r"about ([\d,.]+) kW",
            ),
            (
                replace(LIGHT, power_kw_each=4000.0),
                "The power pushes",
                "power_kw_each",
                r"([\d,.]+) kW would",
            ),
            (
                replace(AIRLINER, thrust_n_each=20_000.0),
                "The engines are too weak",
                "thrust_n_each",
                r"about ([\d,.]+) N",
            ),
        ):
            with self.subTest(starts, field=field):
                said = [text for text in check(design) if text.startswith(starts)]
                self.assertEqual(len(said), 1, check(design))
                value = float(re.search(pattern, said[0])[1].replace(",", "").rstrip("."))
                better = check(replace(design, **{field: value}))
                self.assertEqual([text for text in better if text[:12] == starts[:12]], [])

    def test_other_warnings(self):
        for design, *words in (
            (replace(LIGHT, balance=0.0, tail=0.35), "The nose is so heavy"),
            (replace(LIGHT, engines=0), "no engine with any power", "kW"),
            (replace(LIGHT, balance=80.0, tail=0.3), "it will tip over"),
            (replace(AIRLINER, thrust_n_each=500_000.0), "the speed of sound"),
            (replace(LIGHT, mass_kg=400_000.0), "at any speed", "Make it lighter, too."),
            (replace(SAILPLANE, tail=0.7, mass_kg=20_000.0), "swings wider and wider"),
            (replace(LIGHT, span_m=5.0, wing_area_m2=30.0, tail=0.3), "does not come back"),
        ):
            with self.subTest(words):
                for word in words:
                    self.assertIn(word, " ".join(check(design)))

    def test_any_numbers_within_the_limits_give_a_file_without_gaps(self):
        corners = list(itertools.product(DESIGN_KINDS, *LIMITS.values()))
        for kind, *values in random.Random(1).sample(corners, 60):
            design = Design("Corner", kind, *values)
            with self.subTest(design=design):
                check(design)
                found = [value for value in vars(estimate(design)).values() if value is not None]
                self.assertTrue(all(map(isfinite, found)))
                craft = build(design, self.folder)
                text = (self.folder / "aircraft" / craft.key / f"{craft.key}.xml").read_text()
                self.assertNotRegex(text, r"\b(nan|inf)\b")
                self.assertTrue(0 < craft.speed_m_s[0] <= craft.speed_m_s[2] <= craft.speed_m_s[1])

    def test_numbers_outside_the_limits_are_refused_in_words(self):
        for change, words in (
            ({"span_m": 200.0}, "The span in metres must be from 0.5 to 90."),
            ({"mass_kg": float("nan")}, "The mass in kilograms must be from 1 to 400,000."),
            ({"engines": 10**400}, "The number of engines must be from 0 to 4."),
            ({"kind": "Rocket"}, "Choose one of these kinds: Glider, Propeller aircraft, Jet."),
            ({"engines": 1.5}, "The number of engines must be a whole number."),
            ({"name": "  "}, "Give the aircraft a name."),
        ):
            with self.subTest(change), self.assertRaises(SandboxError) as caught:
                replace(LIGHT, **change)
            self.assertEqual(str(caught.exception), words)

    def test_names_keep_apart_and_are_never_read_as_markup(self):
        names = ("Möwe", "Mäwe", 'A <b> & "c"', "a_b", "a b")
        crafts = [build(replace(GLIDER, name=name), self.folder) for name in names]
        self.assertEqual(len({craft.key for craft in crafts}), len(names))
        for craft, name in zip(crafts, names):
            path = self.folder / "aircraft" / craft.key / f"{craft.key}.xml"
            self.assertEqual(ElementTree.parse(path).getroot().get("name"), name)


class SavedDesignTests(unittest.TestCase):
    def setUp(self):
        self.shelf = self.enterContext(settings.temporary()).parent / "aircraft"

    def test_designs_are_kept_replaced_and_forgotten(self):
        self.assertEqual(saved(), ())
        save(LIGHT)
        save(AIRLINER)
        save(replace(LIGHT, mass_kg=900.0))
        self.assertEqual(saved(), (AIRLINER, replace(LIGHT, mass_kg=900.0)))
        forget("Light aircraft")
        forget("Never built")
        self.assertEqual(saved(), (AIRLINER,))

    def test_damaged_and_foreign_files_are_left_out(self):
        save(SAILPLANE)
        (good,) = self.shelf.glob("*.json")
        for number, text in enumerate(
            (
                "",
                "{",
                "[1]",
                "{}",
                '{"name": 3}',
                "[" * 100_000,
                good.read_text().replace("16.0", "900"),
            )
        ):
            (self.shelf / f"{number}.json").write_text(text)
        (self.shelf / "copy.json").write_text(good.read_text())
        (self.shelf / "folder.json").mkdir()
        values = json.loads(good.read_text())
        for name, change in (
            ("more", {"wheels": 3}),
            ("wide", {"span_m": 10**400}),  # more than a float can hold
            ("many", {"engines": 10**400}),
            ("endless", {"mass_kg": float("inf")}),
        ):
            (self.shelf / f"{name}.json").write_text(json.dumps(values | change))
        self.assertEqual(saved(), (SAILPLANE,))

    def test_a_folder_that_cannot_be_written_is_named(self):
        with (
            patch.object(sandbox_builder, "atomic_write", side_effect=PermissionError),
            self.assertRaisesRegex(OSError, "Studio could not save the aircraft in .*aircraft"),
        ):
            save(LIGHT)


if __name__ == "__main__":
    unittest.main()
