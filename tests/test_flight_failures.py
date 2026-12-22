"""Exercise flight and design limits before accepting a trace or writing a bundle."""

import json
import sys
import tempfile
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch

import jsbsim

from aerostudio import aero_codec, aero_experiment, endurance, flight
from aerostudio import jsbsim_airframe as aircraft
from tests.test_interchange_commands import command


class TrainerRefusals(unittest.TestCase):
    def test_bad_reference_settings_fail_before_engine_start(self):
        for kwargs, reason in (
            ({"aircraft": "unregistered"}, "Unknown"),
            ({"duration_s": 15.5}, "whole number"),
            ({"crosswind_kt": 16}, "wind target"),
        ):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, reason):
                flight.run_flight(flight.FlightCase(**kwargs))
        with (
            patch.dict(sys.modules, {"jsbsim": None}),
            self.assertRaisesRegex(RuntimeError, "JSBSim dependency"),
        ):
            flight.run_flight(flight.FlightCase())

    def test_reference_engine_failures_do_not_return_partial_results(self):
        for stage, kind, message in (
            ("load_model", RuntimeError, "Unable to load"),
            ("run_ic", RuntimeError, "initialize"),
            ("do_trim", ValueError, "did not converge"),
            ("run", RuntimeError, "stopped"),
            ("nonfinite", ValueError, "non-finite"),
            ("ground", ValueError, "ground"),
        ):
            with self.subTest(stage=stage), patch.object(jsbsim, "FGFDMExec") as factory:
                fdm = factory.return_value
                fdm.__getitem__.return_value = float("nan") if stage == "nonfinite" else 0
                if stage == "do_trim":
                    fdm.do_trim.side_effect = RuntimeError("no equilibrium")
                elif stage in ("load_model", "run_ic", "run"):
                    getattr(fdm, stage).return_value = False
                with self.assertRaisesRegex(kind, message):
                    flight.run_flight(flight.FlightCase())


class AircraftLimits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.design = aircraft.default_design()
        cls.case = cls.design.case
        cls.speed = cls.design.cruise_speed_m_s

    def test_bad_experiment_controls_and_cli_source_selection(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "design.aero"
            target = Path(raw) / "aircraft.zip"
            for controls, reason in (
                ({}, "no design and airspeed"),
                ({"case": aero_codec.encode(self.case), "chain_speed_m_s": 0}, "between 1 and 60"),
            ):
                aero_experiment.save(
                    path, {"controls": controls, "flight": None, "validation": None, "results": {}}
                )
                with self.assertRaisesRegex(ValueError, reason):
                    aircraft.load_design(path)
            self.assertEqual(command("jsbsim_airframe", target)[0], 2)
            code, _, err = command("jsbsim_airframe", path, target)
            self.assertEqual(code, 1)
            self.assertIn("Not written", err)
            self.assertFalse(target.exists())
            code, out, _ = command("jsbsim_airframe", "--default", target)
            self.assertEqual(code, 0)
            self.assertIn("shaft power", out)
            with zipfile.ZipFile(target) as bundle:
                self.assertEqual(
                    json.loads(bundle.read("provenance.json"))["design"]["cruise_speed_m_s"],
                    self.speed,
                )

    def test_design_must_be_supported_at_the_selected_point(self):
        with self.assertRaisesRegex(ValueError, "static margin"):
            aircraft.airframe(self.design, 0.5)
        with self.assertRaisesRegex(aircraft.Refused, "one motor"):
            aircraft.airframe(replace(self.design, case=replace(self.case, motors=2)))
        with patch.object(endurance, "propeller_share", side_effect=endurance.Refused("no thrust")):
            with self.assertRaisesRegex(aircraft.Refused, "no thrust"):
                aircraft.airframe(self.design)
        with patch.object(aircraft.aero, "solve", side_effect=ValueError("incomplete section")):
            with self.assertRaisesRegex(aircraft.Refused, "no lift curve"):
                aircraft._lift_curve(self.case, self.speed)
        with patch.object(endurance, "drag", side_effect=endurance.Refused("unsupported")):
            self.assertEqual(aircraft._drag_tables(self.case, self.speed, 0.5, 0.4, 0.2), [])

    def test_inconsistent_airframe_inputs_refuse_extrapolation(self):
        cruise = aircraft._cruise(self.case, self.speed)
        with patch.object(aircraft, "_cruise", return_value=cruise):
            polar = MagicMock(area_m2=self.case.wing.area_m2 * 2)
            with self.assertRaisesRegex(aircraft.Refused, "reference area"):
                aircraft.airframe(
                    replace(self.design, case=replace(self.case, aircraft_polar=polar))
                )
            wing, _, lift = aircraft._lift_curve(self.case, self.speed)
            with patch.object(aircraft, "_lift_curve", return_value=(wing, [80, 90], lift)):
                with self.assertRaisesRegex(aircraft.Refused, "angle"):
                    aircraft.airframe(self.design)
            with patch.object(endurance, "MAX_CELL_CURRENT_A", 0):
                with self.assertRaisesRegex(aircraft.Refused, "pack's limits"):
                    aircraft.airframe(self.design)

    def test_trim_refusals_do_not_escape_as_valid_points(self):
        with tempfile.TemporaryDirectory() as raw:
            record = aircraft.airframe(self.design)
            (Path(raw) / "provenance.json").write_text(json.dumps(record), encoding="utf-8")
            with patch.object(jsbsim, "FGFDMExec") as factory:
                factory.return_value.load_model.return_value = False
                with self.assertRaisesRegex(RuntimeError, "could not load"):
                    aircraft.open_bundle(raw)
            with patch.object(aircraft, "open_bundle") as opened, patch.object(aircraft, "spin_up"):
                engine = opened.return_value

                def reject_trim(key, value):
                    if key == "simulation/do_simple_trim":
                        raise jsbsim.TrimFailureError("diverged")

                engine.__setitem__.side_effect = reject_trim
                with self.assertRaisesRegex(aircraft.Refused, "could not trim"):
                    aircraft.trim(raw)
                engine.__setitem__.side_effect = None
                point = aircraft.TrimPoint(
                    self.speed,
                    0,
                    record["chain_point"]["geometric_alpha_deg"],
                    0,
                    0.5,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                )
                for kwargs, message in (
                    ({"alpha_deg": 170}, "angle"),
                    ({"elevator_deg": 170}, "elevator"),
                    ({"throttle": 1.1}, "shaft power"),
                ):
                    with (
                        self.subTest(kwargs=kwargs),
                        patch.object(aircraft, "_point", return_value=replace(point, **kwargs)),
                    ):
                        with self.assertRaisesRegex(aircraft.Refused, message):
                            aircraft.trim(raw)
