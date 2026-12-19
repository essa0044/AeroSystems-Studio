"""JSBSim aircraft from an Aerodynamics workspace design (roadmap 5.3); see docs/jsbsim-airframe.md."""

import hashlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import replace
from math import pi, radians, sin
from pathlib import Path
from unittest.mock import patch

import numpy as np

from aerostudio import aero_codec, aero_experiment, endurance
from aerostudio import aero_lab as aero
from aerostudio import jsbsim_airframe as airframe

ROOT = Path(__file__).resolve().parents[1]
AIRCRAFT = f"aircraft/{airframe.MODEL}/{airframe.MODEL}.xml"
FILES = [
    AIRCRAFT,
    f"engine/{airframe.ENGINE}.xml",
    f"engine/{airframe.PROPELLER}.xml",
    "README.txt",
    "provenance.json",
]
LABEL = re.compile(r"Basis: (measured|model|assumed)\. Source: \S")
MESSAGES = re.compile(
    r"(?i)unknown|missing|not found|cannot|could not|error|warning|ignored|invalid|does not exist"
)


NUMBER = re.compile(r"-?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?")


def assert_same_bundle(test, a, b):
    """The same files, text and numbers; a number may differ only in its 7th significant digit.

    Another process can round a last-bit difference in floating point the other way (the chain's
    iterations stop within a tolerance), so only the bundle made in the same process is byte-equal."""
    first, second = (zipfile.ZipFile(io.BytesIO(raw)) for raw in (a, b))
    test.assertEqual(first.namelist(), second.namelist())
    for name in first.namelist():
        x, y = (z.read(name).decode("utf-8") for z in (first, second))
        if x == y:
            continue
        test.assertEqual(NUMBER.sub("#", x), NUMBER.sub("#", y), name)
        values = [[float(n) for n in NUMBER.findall(text)] for text in (x, y)]
        np.testing.assert_allclose(values[0], values[1], rtol=2e-6, atol=1e-12, err_msg=name)


def save_experiment(path, design):
    """A saved Aerodynamics experiment holding only the controls that the generator reads."""
    controls = {
        "case": aero_codec.encode(design.case),
        "chain_speed_m_s": design.cruise_speed_m_s,
    }
    data = {"controls": controls, "flight": None, "validation": None, "results": {}}
    aero_experiment.save(path, data)


def run_module(*args):
    return subprocess.run(
        [sys.executable, "-m", "aerostudio.jsbsim_airframe", *map(str, args)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )


class DefaultDesignTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.design = airframe.default_design()
        cls.raw = airframe.bundle(cls.design)
        cls.folder = tempfile.TemporaryDirectory()
        cls.root = Path(cls.folder.name)
        with zipfile.ZipFile(io.BytesIO(cls.raw)) as archive:
            archive.extractall(cls.root)
        cls.record = json.loads((cls.root / "provenance.json").read_text("utf-8"))
        cls.chain = endurance.chain(cls.design.case, cls.design.cruise_speed_m_s)
        cls.fdm, cls.trim = airframe.trim(cls.root)
        cls.flight = airframe.free_flight(cls.fdm)

    @classmethod
    def tearDownClass(cls):
        del cls.fdm
        cls.folder.cleanup()

    def table(self, name):
        return next(t for t in self.record["tables"] if t["name"] == name)

    def test_bundle_loads_in_jsbsim_without_messages(self):
        self.assertEqual(sorted(zipfile.ZipFile(io.BytesIO(self.raw)).namelist()), sorted(FILES))
        code = (
            "import jsbsim, sys; fdm = jsbsim.FGFDMExec(sys.argv[1]); "
            "print('loaded', fdm.load_model(sys.argv[2]))"
        )
        run = subprocess.run(
            [sys.executable, "-c", code, str(self.root), airframe.MODEL],
            capture_output=True,
            text=True,
            timeout=120,
        )
        output = run.stdout + run.stderr
        self.assertEqual(run.returncode, 0, output)
        self.assertIn("loaded True", output)
        self.assertIsNone(MESSAGES.search(output), output)

    def test_cruise_trim_lies_inside_the_lift_table_and_the_elevator_limits(self):
        alpha = [row[0] for row in self.table("CL")["rows"]]
        self.assertLess(alpha[0], self.trim.alpha_deg)
        self.assertLess(self.trim.alpha_deg, alpha[-1])
        self.assertAlmostEqual(
            self.trim.alpha_deg, self.record["chain_point"]["geometric_alpha_deg"], delta=0.1
        )
        low, high = airframe.ELEVATOR_DEG
        self.assertTrue(low < self.trim.elevator_deg < high, self.trim)
        self.assertLess(abs(self.trim.elevator_deg), 0.5)  # rigged for the cruise point
        self.assertTrue(0 < self.trim.throttle < 1, self.trim)

    def test_trim_agrees_with_the_endurance_chain(self):
        design = self.record["design"]
        q_pa = 0.5 * aero.atmosphere(0).density_kg_m3 * 15.0**2
        weight_n = design["mass_kg"] * aero.G
        self.assertAlmostEqual(
            self.trim.lift_coefficient / (weight_n / (q_pa * design["reference_area_m2"])),
            1,
            delta=0.01,
        )
        # The 0.5 % that JSBSim's CL falls short is the thrust's share of the weight, T sin(alpha).
        lift_n = self.trim.lift_coefficient * q_pa * design["reference_area_m2"]
        thrust_share_n = self.trim.thrust_n * sin(radians(self.trim.alpha_deg))
        self.assertAlmostEqual((lift_n + thrust_share_n) / weight_n, 1, delta=0.002)
        self.assertAlmostEqual(self.trim.drag_n / self.chain.value("Thrust"), 1, delta=0.02)
        self.assertAlmostEqual(
            self.trim.speed_rpm / self.chain.value("Propeller speed"), 1, delta=0.03
        )
        self.assertAlmostEqual(
            self.trim.shaft_power_w / self.chain.value("Shaft power"), 1, delta=0.03
        )

    def test_free_flight_after_a_doublet_stays_bounded_and_matches_the_short_period(self):
        t, alpha, q, _, _, phi, _, speed, altitude = self.flight.T
        self.assertAlmostEqual(t[-1], 30, delta=0.01)
        self.assertTrue(np.all(np.isfinite(self.flight)))
        early, late = (t > 1) & (t <= 10), t > 20
        self.assertLess(np.sqrt(np.mean(q[late] ** 2)), 0.25 * np.sqrt(np.mean(q[early] ** 2)))
        self.assertLess(np.ptp(speed[late]), np.ptp(speed[early]))
        self.assertLess(np.degrees(np.abs(alpha - alpha[0])).max(), 3)
        self.assertLess(np.degrees(np.abs(phi)).max(), 1)
        self.assertLess(np.abs(altitude - altitude[0]).max(), 5)
        omega, zeta = airframe.short_period(self.flight)
        estimate = self.record["short_period_estimate"]
        self.assertAlmostEqual(omega / estimate["natural_frequency_rad_s"], 1, delta=0.1)
        self.assertAlmostEqual(zeta, estimate["damping_ratio"], delta=0.1)

    def test_every_function_table_and_value_names_its_basis_and_source(self):
        aircraft = ET.fromstring((self.root / AIRCRAFT).read_bytes())
        functions = aircraft.findall("aerodynamics//function")
        self.assertEqual(len(functions), 23)
        for function in functions:
            self.assertRegex(function.findtext("description") or "", LABEL, function.get("name"))
        elements = [
            *aircraft.find("metrics"),
            *aircraft.find("mass_balance"),
            *ET.parse(self.root / f"engine/{airframe.ENGINE}.xml").getroot(),
            *ET.parse(self.root / f"engine/{airframe.PROPELLER}.xml").getroot(),
        ]
        for before, element in zip(elements, elements[1:]):
            if element.tag != "description":
                self.assertEqual(before.tag, "description", element.tag)
                self.assertRegex(before.text, LABEL, element.tag)
        for item in self.record["values"] + self.record["tables"]:
            self.assertIn(item["basis"], endurance.BASES, item["name"])
            self.assertTrue(item["source"].strip(), item["name"])
            self.assertIn("unit" if "value" in item else "columns", item)
        bases = {v["name"]: v["basis"] for v in self.record["values"] + self.record["tables"]}
        self.assertEqual(bases["CD profile"], "measured")  # the E387 tunnel runs
        self.assertEqual(bases["C_THRUST"], "measured")  # the UIUC APC 12x8
        self.assertEqual(bases["Mass"], "measured")
        self.assertEqual(bases["CL"], "model")
        self.assertEqual(bases["Cm_alpha"], "model")
        self.assertEqual(bases["Horizontal tail area"], "assumed")
        self.assertIn("Brandt, R. W. Deters", self.table("C_THRUST")["source"])
        self.assertIsNone(self.record["experiment_sha256"])
        with zipfile.ZipFile(io.BytesIO(self.raw)) as archive:
            for name, digest in self.record["files"].items():
                self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(), digest)

    def test_the_default_design_keeps_jsbsims_own_step_rate(self):
        self.assertEqual(self.record["time_step"]["steps_per_second"], 120)
        readme = (self.root / "README.txt").read_text("utf-8")
        self.assertIn("fdm.set_dt(1 / 120)", readme)

    def test_static_margin_sets_the_cg_and_cm_alpha(self):
        values = {v["name"]: v["value"] for v in airframe.airframe(self.design, 0.05)["values"]}
        self.assertAlmostEqual(
            values["Cm_alpha"], -0.05 * values["CL_alpha (lattice, wing and tail)"], places=9
        )
        self.assertAlmostEqual(values["Neutral point"] - values["CG"], 0.05 * 0.2, places=12)

    def test_a_saved_experiment_gives_the_same_bundle_except_its_hash(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "experiment.json"
            save_experiment(path, self.design)
            loaded = airframe.load_design(path)
            self.assertEqual(
                loaded.experiment_sha256, hashlib.sha256(path.read_bytes()).hexdigest()
            )
        raw = airframe.bundle(loaded)
        memory, saved = (zipfile.ZipFile(io.BytesIO(b)) for b in (self.raw, raw))
        self.assertEqual(memory.namelist(), saved.namelist())
        for name in memory.namelist():
            if name != "provenance.json":
                self.assertEqual(memory.read(name), saved.read(name), name)
        old, new = (json.loads(z.read("provenance.json")) for z in (memory, saved))
        self.assertIsNone(old.pop("experiment_sha256"))
        self.assertEqual(new.pop("experiment_sha256"), loaded.experiment_sha256)
        self.assertEqual(old, new)
        self.assertEqual(airframe.bundle(replace(loaded, experiment_sha256=None)), self.raw)

    def test_last_bit_noise_does_not_change_the_provenance(self):
        # On Windows CI the command line's bundle differed from the test process's own in
        # provenance.json alone: same length, other digits. Floating point can differ in its last
        # bits between processes, and the JSON wrote every float in full; it now writes 7
        # significant digits, as the XML does.
        def noisy(value):
            if (
                isinstance(value, float) and value
            ):  # an exact zero, such as the altitude, stays zero
                return float(np.nextafter(value, np.inf))
            if isinstance(value, dict):
                return {key: noisy(item) for key, item in value.items()}
            if isinstance(value, (list, tuple)):
                return [noisy(item) for item in value]
            return value

        record = airframe.airframe(self.design)
        self.assertNotEqual(noisy(record), record)
        self.assertEqual(
            airframe._provenance_json(noisy(record)), airframe._provenance_json(record)
        )
        with zipfile.ZipFile(io.BytesIO(self.raw)) as archive:
            saved = json.loads(archive.read("provenance.json"))
        self.assertEqual(saved, json.loads(airframe._provenance_json(saved)))  # already rounded

    def test_plain_refusals(self):
        with self.assertRaisesRegex(airframe.Refused, "endurance chain refuses the cruise point"):
            airframe.bundle(replace(self.design, cruise_speed_m_s=8.0))  # the wing runs out of lift
        short = endurance.PropellerTable(
            "Short table", (0.1, 0.2, 0.3), (0.12, 0.11, 0.10), (0.06, 0.058, 0.055), "0" * 64
        )
        with self.assertRaisesRegex(airframe.Refused, "propeller has no data at the advance ratio"):
            airframe.bundle(replace(self.design, case=replace(self.design.case, propeller=short)))
        with self.assertRaisesRegex(airframe.Refused, "trim angle of attack would be outside"):
            airframe.trim(self.root, speed_m_s=9.0)

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            run = run_module("--default", folder / "default.zip")
            self.assertEqual(run.returncode, 0, run.stderr)
            assert_same_bundle(self, (folder / "default.zip").read_bytes(), self.raw)
            save_experiment(folder / "slow.json", replace(self.design, cruise_speed_m_s=8.0))
            run = run_module(folder / "slow.json", folder / "slow.zip")
            self.assertEqual(run.returncode, 1)
            self.assertIn("endurance chain refuses the cruise point", run.stderr)
            self.assertFalse((folder / "slow.zip").exists())


class RollRecorder:
    """An FGFDMExec that keeps the roll rate after every step."""

    def __init__(self, fdm):
        self.fdm, self.roll_rad_s = fdm, []
        self.get_delta_t = fdm.get_delta_t

    def __getitem__(self, name):
        return self.fdm[name]

    def __setitem__(self, name, value):
        self.fdm[name] = value

    def run(self):
        self.fdm.run()
        self.roll_rad_s.append(abs(self.fdm["velocities/p-rad_sec"]))


class OtherDesignsTest(unittest.TestCase):
    """Designs that JSBSim could not trim, from 1,800 random ones within the panel's ranges. The first two were spun to
    infinity by the motor's start from rest. Two had a wrong downwash from the lattice of wing and tail. One motor is so
    strong that the trim's try of full throttle stopped the propeller for good. One aircraft is so light that its roll
    rate grew at each of JSBSim's 120 steps per second. The last, small and heavy, spun to infinity at full throttle: the
    propeller inertia that the trim needs turned every pitch into yaw."""

    DESIGNS = {  # cruise speed, wing study, endurance inputs, with the measured propeller
        "motor start, aspect ratio 4.89": (
            16.1,
            {
                "altitude_m": 416.5,
                "chord_m": 0.2448,
                "area_m2": 0.2929,
                "mass_kg": 3.7152,
                "span_efficiency": 1.0,
            },
            {
                "parasite_drag_area_m2": 0.00648,
                "motor_kv_rpm_per_v": 682.5,
                "motor_no_load_current_a": 0.75123,
                "motor_resistance_ohm": 0.1033,
                "controller_efficiency": 0.76078,
                "series_cells": 4,
                "parallel_cells": 3,
            },
            True,
        ),
        "motor start, aspect ratio 4.22": (
            14.1,
            {
                "altitude_m": 424.8,
                "chord_m": 0.2465,
                "area_m2": 0.2567,
                "mass_kg": 2.5223,
                "span_efficiency": 0.6915,
            },
            {
                "parasite_drag_area_m2": 0.0071,
                "motor_kv_rpm_per_v": 810.8,
                "motor_no_load_current_a": 0.42374,
                "motor_resistance_ohm": 0.09566,
                "controller_efficiency": 0.88697,
                "series_cells": 4,
                "parallel_cells": 3,
            },
            True,
        ),
        "downwash, aspect ratio 10.59": (
            11.4,
            {
                "altitude_m": 513.1,
                "chord_m": 0.2221,
                "area_m2": 0.5226,
                "mass_kg": 3.0525,
                "span_efficiency": 1.0,
            },
            {
                "parasite_drag_area_m2": 0.00529,
                "propeller_diameter_m": 0.37243,
                "motor_kv_rpm_per_v": 703.0,
                "motor_no_load_current_a": 0.4513,
                "motor_resistance_ohm": 0.10635,
                "controller_efficiency": 0.88851,
                "series_cells": 2,
                "parallel_cells": 4,
            },
            False,
        ),
        "downwash, aspect ratio 4.08": (
            21.9,
            {
                "altitude_m": 526.0,
                "chord_m": 0.2718,
                "area_m2": 0.3014,
                "mass_kg": 4.1522,
                "span_efficiency": 0.6229,
            },
            {
                "parasite_drag_area_m2": 0.00504,
                "propeller_diameter_m": 0.30256,
                "motor_kv_rpm_per_v": 766.8,
                "motor_no_load_current_a": 0.65854,
                "motor_resistance_ohm": 0.14702,
                "controller_efficiency": 0.98854,
                "series_cells": 6,
                "parallel_cells": 4,
            },
            False,
        ),
        "motor of 86 times the cruise power": (
            6.7,
            {
                "altitude_m": 3575.7,
                "chord_m": 0.5112,
                "area_m2": 4.0678,
                "mass_kg": 2.0625,
                "span_efficiency": 0.8271,
            },
            {
                "parasite_drag_area_m2": 0.02904,
                "propeller_diameter_m": 0.3048,
                "motor_kv_rpm_per_v": 804.8,
                "motor_no_load_current_a": 3.00353,
                "motor_resistance_ohm": 0.40069,
                "controller_efficiency": 0.95146,
                "series_cells": 16,
                "parallel_cells": 11,
            },
            False,
        ),
        "0.35 kg on each square metre of wing": (
            7.3,
            {
                "altitude_m": 941.6,
                "chord_m": 0.5055,
                "area_m2": 3.4352,
                "mass_kg": 1.2,
                "span_efficiency": 0.612,
            },
            {
                "parasite_drag_area_m2": 0.006,
                "propeller_diameter_m": 0.596,
                "motor_kv_rpm_per_v": 1278.8,
                "motor_no_load_current_a": 0.64,
                "motor_resistance_ohm": 0.1005,
                "controller_efficiency": 0.95,
                "series_cells": 16,
                "parallel_cells": 2,
            },
            False,
        ),
        "27 kg on each square metre, large propeller": (
            23.2,
            {
                "altitude_m": 679.7,
                "chord_m": 0.1807,
                "area_m2": 0.1543,
                "mass_kg": 4.154,
                "span_efficiency": 0.832,
            },
            {
                "parasite_drag_area_m2": 0.006,
                "propeller_diameter_m": 0.468,
                "motor_kv_rpm_per_v": 628.3,
                "motor_no_load_current_a": 1.09,
                "motor_resistance_ohm": 0.0183,
                "controller_efficiency": 0.95,
                "series_cells": 9,
                "parallel_cells": 20,
            },
            False,
        ),
    }

    def design(self, name):
        speed, wing, inputs, measured = self.DESIGNS[name]
        default = airframe.default_design().case
        case = replace(default, wing=replace(default.wing, **wing), **inputs)
        return airframe.Design(case if measured else replace(case, propeller=None), speed)

    def extracted(self, name):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        raw = airframe.bundle(self.design(name))
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            archive.extractall(folder.name)
            return folder.name, json.loads(archive.read("provenance.json"))

    def test_every_design_trims_at_the_chains_cruise_point_and_flies_on(self):
        for name in self.DESIGNS:
            with self.subTest(name):
                folder, record = self.extracted(name)
                values = {v["name"]: v["value"] for v in record["values"]}
                downwash = values["Cm_alphadot"] / values["Cmq"]
                self.assertTrue(0.2 < downwash < 0.6, downwash)
                fdm, point = airframe.trim(folder)
                chain = record["chain_point"]
                self.assertAlmostEqual(point.drag_n / chain["drag_n"], 1, delta=0.035)
                self.assertAlmostEqual(point.speed_rpm / chain["speed_rpm"], 1, delta=0.03)
                flight = airframe.free_flight(fdm, seconds=5)
                self.assertTrue(np.all(np.isfinite(flight)))
                self.assertLess(np.degrees(np.ptp(flight[:, 1])), 6)  # alpha, after a doublet
                del fdm

    def test_the_inertia_added_for_the_trim_does_not_turn_the_airframe(self):
        # A turning propeller makes a yaw rate pitch the aircraft and a pitch rate yaw it: I omega r and -I omega q.
        import jsbsim

        for name in self.DESIGNS:
            with self.subTest(name):
                folder, record = self.extracted(name)
                values = {v["name"]: v["value"] for v in record["values"]}
                propeller = airframe.PROPELLER_MASS_KG * values["Propeller diameter"] ** 2 / 12
                self.assertGreater(values["Propeller and rotor inertia"], 1.5 * propeller)
                fdm, point = airframe.trim(folder)
                system = jsbsim.FGLinearization(fdm)
                states = [str(state).lower() for state in system.x_names]
                q, r = states.index("q"), states.index("r")
                matrix = np.array(system.system_matrix)
                motions = [states.index(state) for state in ("alpha", "q", "beta", "p", "r", "phi")]
                roots = np.linalg.eigvals(matrix[np.ix_(motions, motions)])
                least = max(abs(s) ** 2 / (-2 * s.real) for s in roots if s.real < 0)
                self.assertAlmostEqual(
                    record["time_step"]["least_at_cruise"] / least, 1, delta=0.05
                )
                turning = propeller * point.speed_rpm * pi / 30
                self.assertAlmostEqual(matrix[q, r] * values["Iyy"] / turning, 1, delta=0.02)
                self.assertAlmostEqual(-matrix[r, q] * values["Izz"] / turning, 1, delta=0.02)
                del fdm, system

    def test_every_design_survives_full_throttle(self):
        for name in self.DESIGNS:
            with self.subTest(name):
                folder, record = self.extracted(name)
                fdm, _ = airframe.trim(folder)
                fdm["fcs/throttle-cmd-norm"] = 1
                angles = []
                for _ in range(8 * record["time_step"]["steps_per_second"]):
                    fdm.run()
                    angles.append(
                        [
                            fdm[name]
                            for name in ("aero/alpha-deg", "aero/beta-deg", "velocities/vt-fps")
                        ]
                    )
                angles = np.array(angles)
                self.assertTrue(np.all(np.isfinite(angles)))
                self.assertLess(np.abs(angles[:, :2]).max(), 30)
                step, speed = record["time_step"], record["design"]["cruise_speed_m_s"]
                fastest = angles[:, 2].max() * 0.3048
                self.assertLess(fastest, 1.05 * step["top_speed_m_s"])  # it may dive a little
                self.assertGreaterEqual(
                    step["steps_per_second"],
                    2 * step["least_at_cruise"] * step["top_speed_m_s"] / speed,
                )
                del fdm

    def test_a_light_aircraft_gets_the_steps_that_its_roll_damping_needs(self):
        folder, record = self.extracted("0.35 kg on each square metre of wing")
        step = record["time_step"]
        # JSBSim's roll rate after one step is 1 - damping / steps per second of what it was.
        fdm = airframe.open_bundle(folder)
        self.assertAlmostEqual(1 / fdm.get_delta_t(), step["steps_per_second"], places=6)
        chain = record["chain_point"]
        for name, value in {
            "h-sl-ft": 941.6 / 0.3048,
            "vt-fps": 7.3 / 0.3048,
            "alpha-deg": chain["geometric_alpha_deg"],
            "p-rad_sec": 0.2,
        }.items():
            fdm[f"ic/{name}"] = value
        fdm.run_ic()
        before = fdm["velocities/p-rad_sec"]
        fdm.run()
        damping = (1 - fdm["velocities/p-rad_sec"] / before) * step["steps_per_second"]
        self.assertAlmostEqual(damping / (2 * step["least_at_cruise"]), 1, delta=0.02)
        self.assertGreater(damping, 2 * 120)  # it diverges at JSBSim's own 120 steps per second
        # At full throttle the aircraft flies faster, and the damping grows with the speed.
        fdm, point = airframe.trim(folder)
        fdm["fcs/throttle-cmd-norm"] = 1
        speed = []
        for _ in range(5 * step["steps_per_second"]):
            fdm.run()
            speed.append(fdm["velocities/vt-fps"] * 0.3048)
        self.assertTrue(np.all(np.isfinite(speed)))
        faster = max(speed) / point.speed_m_s
        self.assertGreater(faster, 1.5)
        self.assertLessEqual(2 * step["least_at_cruise"] * faster, step["steps_per_second"])

    def test_a_polar_row_without_viscous_drag_still_gives_a_step_rate(self):
        # An imported polar may hold such a row, and level flight then has no top speed from drag.
        design = self.design("motor start, aspect ratio 4.22")
        design = replace(design, case=replace(design.case, parasite_drag_area_m2=0.0))
        clean = [(0.02, 0.0, 0.0001), (0.5, 0.01, 0.02), (1.0, 0.02, 0.08)]
        with patch.object(airframe, "_drag_tables", return_value=clean):
            step = airframe.airframe(design)["time_step"]
        self.assertTrue(1 < step["top_speed_m_s"] < 100, step)
        self.assertEqual(step["steps_per_second"] % 120, 0)

    def test_a_bundle_from_before_the_step_rate_was_recorded_still_opens(self):
        folder, record = self.extracted("motor start, aspect ratio 4.22")
        self.assertEqual(record.pop("time_step")["steps_per_second"], 120)
        (Path(folder) / "provenance.json").write_text(json.dumps(record), "utf-8")
        fdm, _ = airframe.trim(folder)
        self.assertAlmostEqual(1 / fdm.get_delta_t(), 120, places=6)

    def test_an_aircraft_too_light_for_jsbsims_trim_is_refused(self):
        # JSBSim cannot trim these. Near the limit that is a matter of luck: it trims the second with 2 g less.
        default = airframe.default_design().case
        for speed, mass_kg, chord_m, aspect_ratio, altitude_m in (
            (15.0, 0.053, 0.2, 10, 0.0),
            (18.0, 0.0636, 0.2, 20, 3000.0),
            (18.0, 0.0259, 0.15, 12, 0.0),
        ):
            with self.subTest(mass_kg=mass_kg), tempfile.TemporaryDirectory() as folder:
                wing = replace(
                    default.wing,
                    chord_m=chord_m,
                    area_m2=aspect_ratio * chord_m**2,
                    altitude_m=altitude_m,
                )

                def bundle(mass_kg, wing=wing, speed=speed):
                    case = replace(default, wing=replace(wing, mass_kg=mass_kg))
                    case = replace(case, series_cells=8, parallel_cells=8)
                    return airframe.bundle(airframe.Design(case, speed))

                with self.assertRaisesRegex(airframe.Refused, "too light for its wing") as caught:
                    bundle(mass_kg)
                named = float(re.search(r"from ([\d.]+) kg", str(caught.exception))[1])
                self.assertTrue(mass_kg < named < 2 * mass_kg, named)
                with zipfile.ZipFile(io.BytesIO(bundle(named))) as archive:
                    archive.extractall(folder)
                fdm, point = airframe.trim(folder)  # JSBSim trims the mass that the message names
                self.assertLess(abs(point.elevator_deg), 1)
                del fdm

    def test_the_motor_starts_without_rolling_the_aircraft(self):
        # From rest JSBSim puts the motor's power / 0.01 rad/s on the airframe as torque: hundreds of
        # rad/s of roll for the cruise power at once.
        folder, record = self.extracted("motor start, aspect ratio 4.22")
        fdm = airframe.open_bundle(folder)
        for name, value in {"h-sl-ft": 1394, "vt-fps": 14.1 / 0.3048, "gamma-deg": 0}.items():
            fdm[f"ic/{name}"] = value
        fdm.run_ic()
        watched = RollRecorder(fdm)
        airframe.spin_up(watched, record)
        self.assertLess(max(watched.roll_rad_s), 1)
        self.assertAlmostEqual(
            fdm["propulsion/engine/propeller-rpm"] / record["chain_point"]["speed_rpm"],
            1,
            delta=0.3,
        )

    def test_the_readmes_commands_give_the_same_trim(self):
        for name in (
            "motor start, aspect ratio 4.89",
            "downwash, aspect ratio 10.59",
            "motor of 86 times the cruise power",
            "0.35 kg on each square metre of wing",
        ):
            with self.subTest(name):
                folder, _ = self.extracted(name)
                readme = (Path(folder) / "README.txt").read_text("utf-8")
                code = "\n".join(
                    line[4:] for line in readme.splitlines() if line.startswith("    ")
                )
                self.assertIn('r"path/to/extracted/directory"', code)
                names = {}
                exec(code.replace('r"path/to/extracted/directory"', repr(folder)), names)
                fdm, point = airframe.trim(folder)
                # It starts at the equator, where gravity is 0.3 % lower than at trim()'s 45 degrees.
                self.assertAlmostEqual(names["fdm"]["aero/alpha-deg"], point.alpha_deg, delta=0.05)
                self.assertAlmostEqual(
                    names["fdm"]["fcs/throttle-cmd-norm"], point.throttle, delta=0.005
                )
                del fdm, names


if __name__ == "__main__":
    unittest.main()
