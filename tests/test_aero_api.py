"""Replay a saved Aerodynamics experiment without importing any Qt module."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import patch

from aerostudio import (
    __version__,
    aero_codec,
    aero_experiment as ex,
    aero_lab,
    design_sweep,
    drive_limits,
    endurance,
    flight_power,
    flight_validation,
    lab_api,
    lab_mcp,
    measured_flights,
    measured_import,
)
from tests.test_flight_power import sample_log
from tests.test_flight_validation import table

ROOT = Path(__file__).resolve().parents[1]
# Studio 0.4.1 wrote it with the Skywalker X8 on screen, when it assumed 1.6 A of no-load current for the motor.
EARLIER = ROOT / "tests" / "fixtures" / "experiment-x8-0.4.1.aero"


def experiment(*, version=ex.FORMAT, run=True, speed=15.0, flight="", limit=None):
    """Build what the desktop records using the model directly, independently of the adapter."""
    case = endurance.EnduranceCase()
    drive = drive_limits.DriveLimits()
    limits = design_sweep.Limits(max_mass_kg=limit)
    settings = flight_power.Settings()
    controls = {
        "case": aero_codec.encode(case),
        "wing": aero_codec.encode(case.wing),
        "overlay": None,
        "channel": "cl",
        "inspector": False,
        "chain_speed_m_s": speed,
        "wing_parasite_m2": None,
        "unlocked_diameter_m": None,
        "assumed_motor": None,
        "design_sweep": {
            "inputs": ["area_m2", "parallel_cells"],
            "values": ["0.4,0.6", "3"],
            "airspeed": "endurance",
            "cell_mass_kg": 0.046,
            "wing_mass_kg_per_m2": 1.0,
            "view": 0,
            "recalculate": run,
        },
    }
    source = {
        "own": None,
        "own_settings": aero_codec.encode(settings),
        "selected": None,
        "settings": aero_codec.encode(settings),
    }
    check = None
    if flight == "own":
        file = ROOT / "examples" / "measured" / "flight-power.csv"
        log = flight_power.read_log(measured_import.import_file(file))
        # Stored file names are labels, including names that do not exist on this machine.
        log = replace(log, source_name="not-on-this-machine.csv")
        source["own"] = ex.flight_source(log)
        check = flight_power.check(log, case)
    elif flight:
        f = measured_flights.flight(flight)
        source.update(
            selected=ex.flight_source(f.log, f.key), settings=aero_codec.encode(f.settings)
        )
        check = flight_power.check(f.log, f.case, f.settings)
    sweep = endurance.sweep(case)
    try:
        chain = endurance.chain(case, speed)
    except endurance.Refused:
        chain = None
    grid = (
        design_sweep.sweep(case, "area_m2", (0.4, 0.6), "parallel_cells", (3,), limits=limits)
        if run
        else None
    )
    results = ex.outcomes(aero_lab.solve(case.wing), chain, sweep, grid, check)
    if version != ex.V1:
        controls["drive_limits"] = asdict(drive)
        controls["design_sweep"].update(objective="auto", limits=asdict(limits))
        results["optimisation"] = ex.optimisation(case, drive, chain, sweep, grid)
    return {
        "format": version,
        "studio": __version__,
        "data": {"controls": controls, "flight": source, "validation": None, "results": results},
    }


def signed(body):
    return {**body, "sha256": ex.fingerprint(body)}


def invoke(name, body):
    return lab_api.invoke(name, {"experiment": signed(body)})


class AeroApiTests(unittest.TestCase):
    def test_endurance_chain_and_each_speed_match_saved_values_and_report_evidence(self):
        body = experiment()
        result = invoke("endurance", body)
        self.assertEqual(result["summary"], body["data"]["results"]["chain"])
        self.assertEqual(len(result["sweep"]), 61)
        self.assertTrue(result["sweep"][0]["refusal"])
        self.assertEqual(
            result["steps"],
            [asdict(s) for s in endurance.chain(endurance.EnduranceCase(), 15).steps],
        )
        self.assertEqual(result["units"]["pack_power_w"], "W")
        self.assertEqual(result["best_endurance_speed_m_s"], 11.5)
        self.assertIn("optimisation.airspeeds", result["verified"])
        self.assertEqual(result["experiment_sha256"], ex.fingerprint(body))
        self.assertEqual(result, json.loads(lab_api.json_text(result)))

    def test_model_refusal_and_no_log_are_results(self):
        body = experiment(speed=6)
        result = invoke("endurance", body)
        self.assertEqual(result["status"], "refused")
        self.assertTrue(result["refusal"])
        self.assertIsNone(result["summary"])
        self.assertEqual(invoke("flight_power", body)["status"], "no_log")

    def test_custom_comparison_and_independent_transfer_are_distinct(self):
        body = experiment(flight="own")
        a = measured_flights.flight("atlantiksolar-curve")
        b = measured_flights.flight("atlantiksolar-dawn")
        frozen = flight_validation.freeze(a.case, a.settings, a.key)
        first = flight_validation.calibrate(frozen, a.log, a.key)
        record = flight_validation.test_flight(first, b.log, b.key)
        body["data"]["validation"] = ex.validation_data(record)
        result = invoke("flight_power", body)
        self.assertEqual(result["comparison"]["count"], 4)
        self.assertEqual(result["comparison"]["source_name"], "not-on-this-machine.csv")
        self.assertIn("averaged table", " ".join(result["measurement_notes"]))
        self.assertAlmostEqual(result["validation"]["predicted"]["rmse_w"], 2.894, places=3)
        body["data"]["validation"]["scores"]["predicted"]["count"] = 0
        with self.assertRaisesRegex(ValueError, "reproduce"):
            invoke("flight_power", body)

    def test_a_flight_b_that_repeats_flight_a_comes_with_a_warning(self):
        body = experiment()
        settings = flight_power.Settings(avionics_power_w=5)
        frozen = flight_validation.freeze(endurance.EnduranceCase(), settings)
        first = flight_validation.calibrate(frozen, sample_log())
        copy = replace(sample_log(), source_name="copy.csv", source_sha256="0" * 64)
        warning = "Flight B has the same measured battery power as flight A. It is not an independent test."
        for log, warnings in ((copy, [warning]), (table("15,100,360,0.2,15\n"), [])):
            with self.subTest(log.source_name):
                record = flight_validation.test_flight(first, log, replay=True)
                body["data"]["validation"] = ex.validation_data(record)
                result = invoke("flight_power", body)
                self.assertEqual(result["warnings"], warnings)
                self.assertEqual(result["validation"]["predicted"]["count"], record.predicted.count)

    def test_bundled_flight_uses_its_own_aircraft_and_finite_wire_values(self):
        body = experiment(flight="atlantiksolar-curve")
        result = invoke("flight_power", body)
        self.assertEqual(result["aircraft"], "atlantiksolar-curve")
        self.assertEqual(result["comparison"]["drag_area_m2"], 0.0116)
        self.assertIsNone(result["comparison"]["points"][0]["voltage_v"])
        self.assertEqual(json.loads(lab_api.json_text(result)), result)

    def test_a_comparison_saved_before_a_correction_of_its_aircraft_comes_with_a_warning(self):
        body = json.loads(EARLIER.read_bytes())
        del body["sha256"]
        saved = body["data"]["results"]["comparison"]
        self.assertAlmostEqual(saved["bias_w"], -46.153, places=3)
        result = invoke("flight_power", body)
        usual = invoke("flight_power", experiment(flight="skywalker-x8"))["warnings"]
        self.assertEqual(result["verified"], ["comparison"])
        self.assertEqual(
            result["warnings"], [*usual, measured_flights.CORRECTED["skywalker-x8"][1]]
        )
        self.assertAlmostEqual(result["comparison"]["bias_w"], -42.805, places=3)
        saved["bias_w"] += 0.001
        with self.assertRaisesRegex(ValueError, "reproduce"):
            invoke("flight_power", body)

    def test_grid_verifies_limits_and_retains_failed_designs(self):
        body = experiment(limit=3.6)
        result = invoke("design_sweep", body)
        self.assertEqual(result["best_values"], [0.4, 3])
        self.assertEqual(result["limits"]["max_mass_kg"], 3.6)
        self.assertFalse(result["designs"][1]["feasible"])
        self.assertIn("kg", result["designs"][1]["violations"][0])
        self.assertEqual(
            invoke("design_sweep", experiment(limit=1))["status"], "no_feasible_design"
        )

    def test_legacy_and_draft(self):
        body = experiment(version=ex.V1)
        result = invoke("design_sweep", body)
        self.assertEqual(result["best_values"], [0.6, 3])
        self.assertEqual(result["verified"], ["designs"])
        self.assertIsNone(invoke("endurance", body)["drive_limits"]["max_motor_a"])
        draft = experiment(run=False)
        self.assertTrue(invoke("design_sweep", draft)["fresh_run"])
        draft["data"]["controls"]["design_sweep"]["values"][0] = "0.4,"
        result = invoke("design_sweep", draft)
        self.assertEqual(result["status"], "draft")
        self.assertTrue(result["refusal"])

    def test_mismatch_refused_even_when_outer_checksum_recomputed(self):
        body = experiment()
        results = body["data"]["results"]
        results["chain"]["range_km"] = 0
        results["optimisation"]["best_values"] = None
        results["comparison"] = {"count": 1}
        for name in ("endurance", "design_sweep", "flight_power"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "reproduce"):
                invoke(name, body)

    def test_inputs_and_optional_controls_are_strict(self):
        body = experiment()
        c = body["data"]["controls"]
        for target, key, value, name in (
            (c, "chain_speed_m_s", True, "endurance"),
            (c["case"], "motors", False, "endurance"),
            (c["drive_limits"], "motor_k_per_w", 1e200, "endurance"),
            (c["design_sweep"], "recalculate", 1, "design_sweep"),
            (c["design_sweep"], "objective", [], "design_sweep"),
            (c["design_sweep"], "values", ["1," * 300, "1"], "design_sweep"),
            (body["data"]["flight"], "settings", {}, "flight_power"),
        ):
            with (
                self.subTest(key=key),
                patch.dict(target, {key: value}),
                self.assertRaises(ValueError),
            ):
                invoke(name, body)

    def test_cli_file_and_inline_match_without_qt(self):
        envelope = signed(experiment(run=False))
        expected = lab_api.invoke("endurance", {"experiment": envelope})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "experiment.aero"
            raw = json.dumps(envelope).encode()
            path.write_bytes(raw)
            for args, input_data in (
                ([str(path)], b""),
                ([], json.dumps({"experiment": envelope}).encode()),
            ):
                process = subprocess.run(
                    [sys.executable, "-m", "aerostudio.lab_api", "endurance", *args],
                    input=input_data,
                    capture_output=True,
                    cwd=ROOT,
                    timeout=30,
                )
                self.assertEqual(process.returncode, 0, process.stderr)
                self.assertEqual(json.loads(process.stdout), expected)
            code = (
                "import sys; from aerostudio import lab_api, lab_mcp; "
                "rc=lab_api.main(['endurance',sys.argv[1]]); "
                "assert not any(k.startswith('PySide6') for k in sys.modules); sys.exit(rc)"
            )
            path.write_bytes(raw.replace(b'"sha256": "', b'"sha256": "changed'))
            invalid = subprocess.run(
                [sys.executable, "-c", code, str(path)], capture_output=True, cwd=ROOT, timeout=30
            )
            self.assertEqual(invalid.returncode, 2, invalid.stderr)
            self.assertIn("checksum", json.loads(invalid.stdout)["error"])

    def test_stdio_accepts_only_inline_data_and_recovers_after_errors(self):
        body = signed(experiment(run=False))
        args = [
            {"experiment": "anything.aero"},
            {"experiment": body, "path": "x"},
            {"experiment": {**body, "sha256": "0" * 64}},
            {"experiment": '{"format":1,"format":2}'},
            {"experiment": body},
            {"experiment": json.dumps(body)},
        ]
        messages = [
            {
                "jsonrpc": "2.0",
                "id": 0,
                "method": "initialize",
                "params": {
                    "protocolVersion": lab_mcp.PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            *(
                {
                    "jsonrpc": "2.0",
                    "id": i,
                    "method": "tools/call",
                    "params": {"name": "endurance", "arguments": a},
                }
                for i, a in enumerate(args, 1)
            ),
        ]
        output = io.BytesIO()
        data = b"".join((json.dumps(x) + "\n").encode() for x in messages)
        lab_mcp.serve(io.BytesIO(data), output)
        calls = [json.loads(line)["result"] for line in output.getvalue().splitlines()[1:]]
        self.assertEqual([x["isError"] for x in calls], [True, True, True, True, False, False])
        self.assertEqual(calls[-1]["structuredContent"], lab_api.invoke("endurance", args[-1]))
        self.assertEqual(calls[-2]["structuredContent"], calls[-1]["structuredContent"])

    def test_explicit_file_has_the_desktop_size_limit_and_stdin_stays_bounded(self):
        body = signed(experiment(run=False))
        raw = b" " * lab_api.MAX_REQUEST_BYTES + json.dumps(body).encode()
        with self.assertRaisesRegex(ValueError, "exceeds"):
            lab_api.parse_json(raw)
        with self.assertRaisesRegex(ValueError, "exceeds"):
            lab_api.invoke("endurance", {"experiment": raw.decode()})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "experiment.aero"
            path.write_bytes(b"\xef\xbb\xbf" + raw)
            with patch("sys.stdout", new_callable=io.StringIO) as out:
                status = lab_api.main(["endurance", str(path)])
            self.assertEqual(status, 0)
            self.assertEqual(
                json.loads(out.getvalue())["summary"], body["data"]["results"]["chain"]
            )
            with patch.object(ex, "MAX_BYTES", 200), patch("sys.stdout", new_callable=io.StringIO):
                self.assertEqual(lab_api.main(["endurance", str(path)]), 2)

    def test_invalid_frozen_fields_and_drive_outcomes_refused_before_scoring(self):
        body = experiment()
        controls = body["data"]["controls"]
        controls["wing"]["mass_kg"] = 4
        with self.assertRaisesRegex(ValueError, "wing"):
            invoke("endurance", body)
        controls["wing"]["mass_kg"] = 3.5
        body["data"]["results"]["optimisation"]["operating_point"]["motor_a"] = 0
        with self.assertRaisesRegex(ValueError, "reproduce"):
            invoke("endurance", body)
