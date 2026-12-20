import copy
import io
import json
import subprocess
import sys
import unittest
from dataclasses import asdict
from pathlib import Path

from aerostudio import lab_api, lab_mcp, model, stability_import, studies


ROOT = Path(__file__).resolve().parents[1]


class LabApiTests(unittest.TestCase):
    def setUp(self):
        self.project = model.default_project()
        self.data = model.project_data(self.project)

    def test_run_matches_solver_and_carries_units_and_sources(self):
        run = model.simulate(self.project)
        result = lab_api.invoke("run", {"project": self.data, "include_samples": True})
        self.assertEqual(result["summary"]["peak_temp_c"], run.peak_temp_c)
        self.assertEqual(result["samples"], [asdict(sample) for sample in run.samples])
        self.assertEqual(result["units"]["temp_c"], "°C")
        self.assertEqual(result["fingerprints"]["project"], model.project_fingerprint(self.project))
        self.assertEqual(
            result["fingerprints"]["study_model"], studies.model_fingerprint(self.project)
        )
        self.assertEqual(len(result["fingerprints"]["model_sha256"]), 64)
        self.assertTrue(result["evidence"]["equipment"])

    def test_compare_deltas_and_scenario_fingerprints(self):
        candidate = copy.deepcopy(self.data)
        candidate["scenario"]["ambient_c"] += 5
        comparison = lab_api.invoke("compare", {"baseline": self.data, "candidate": candidate})
        baseline, changed = comparison["baseline"], comparison["candidate"]
        self.assertEqual(
            comparison["delta"]["peak_temp_c"],
            changed["summary"]["peak_temp_c"] - baseline["summary"]["peak_temp_c"],
        )
        self.assertNotEqual(
            baseline["fingerprints"]["model_sha256"], changed["fingerprints"]["model_sha256"]
        )
        self.assertEqual(
            baseline["fingerprints"]["study_model"], changed["fingerprints"]["study_model"]
        )
        self.assertNotIn("samples", baseline)

    def test_charge_is_undefined_without_storage(self):
        project = model.default_project()
        project.components = [
            part for part in project.components if model.effective_spec(part).role != "storage"
        ]
        no_storage = model.project_data(project)
        comparison = lab_api.invoke(
            "compare", {"baseline": self.data, "candidate": no_storage, "include_samples": True}
        )
        self.assertTrue(comparison["baseline"]["storage_present"])
        self.assertFalse(comparison["candidate"]["storage_present"])
        self.assertIsNone(comparison["candidate"]["summary"]["final_soc_pct"])
        self.assertIsNone(comparison["delta"]["final_soc_pct"])
        self.assertEqual(comparison["delta_units"]["final_soc_pct"], "percentage points")
        self.assertTrue(comparison["candidate"]["samples"])
        self.assertTrue(
            all(sample["soc_pct"] is None for sample in comparison["candidate"]["samples"])
        )

    def test_evidence_matches_run_provenance(self):
        run = lab_api.invoke("run", {"project": self.data})
        evidence = lab_api.invoke("evidence", {"project": self.data})
        self.assertEqual(run["evidence"], evidence["evidence"])
        self.assertEqual(run["fingerprints"], evidence["fingerprints"])
        self.assertNotIn("summary", evidence)

    def test_project_override_keeps_catalogue_value_and_source(self):
        part = self.project.components[0]
        part.mass_kg = 123
        part.override_note = "Bench scale"
        result = lab_api.invoke("evidence", {"project": model.project_data(self.project)})
        mass = result["evidence"]["equipment"][0]["parameters"]["mass_kg"]
        self.assertEqual(mass["basis"], "project override")
        self.assertEqual(mass["installed_value"], 123)
        self.assertEqual(mass["note"], "Bench scale")
        self.assertEqual(mass["catalogue"]["unit"], "kg")
        self.assertNotEqual(mass["catalogue"]["value"], 123)

    def test_invalid_requests_are_refused(self):
        arguments = [
            {"project": self.data, "include_samples": 1},
            {"project": self.data, "path": "aircraft.json"},
            {"project": "aircraft.json"},
            {"project": {**self.data, "components": [None] * 501}},
            {"project": {**self.data, "scenario": {"duration_min": float("inf")}}},
        ]
        for value in arguments:
            with self.subTest(value=list(value)), self.assertRaises(ValueError):
                lab_api.invoke("run", value)

    def test_cli_uses_same_api_and_returns_json_for_bad_input(self):
        def call(raw):
            return subprocess.run(
                [sys.executable, "-m", "aerostudio.lab_api", "run"],
                cwd=ROOT,
                input=raw,
                capture_output=True,
                timeout=20,
            )

        args = {"project": self.data}
        output = call(json.dumps(args).encode())
        self.assertEqual(output.returncode, 0, output.stderr)
        self.assertEqual(json.loads(output.stdout), lab_api.invoke("run", args))
        for raw in (
            b"{",
            b'{"project":NaN}',
            b'{"project":1e999}',
            b'{"project":0,"project":1}',
            b" " * (lab_api.MAX_REQUEST_BYTES + 1),
        ):
            output = call(raw)
            self.assertEqual(output.returncode, 2)
            self.assertIn("error", json.loads(output.stdout))


class LabMcpTests(unittest.TestCase):
    def test_stdio_client_handshake_discover_call_and_error(self):
        def request(identifier, method, params):
            return {"jsonrpc": "2.0", "id": identifier, "method": method, "params": params}

        data = model.project_data(model.default_project())
        imported = stability_import.read_file(
            ROOT / "examples" / "design-tools" / "avl-synthetic-airframe.st"
        )
        malformed = {
            **data,
            "schema_version": 4,
            "imported_neutral_point": {
                **stability_import.record(imported, "m", 0),
                "length_unit": [],
            },
        }
        messages = [
            request(
                1,
                "initialize",
                {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1"},
                },
            ),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            request(2, "tools/list", {}),
            request(3, "tools/call", {"name": "run", "arguments": {"project": data}}),
            request(4, "tools/call", {"name": "run", "arguments": {"project": "local.json"}}),
            request(5, "tools/call", {"name": "unknown"}),
            request(6, "ping", {}),
            request(7, "tools/call", {"name": "run", "arguments": {"project": malformed}}),
            request(8, "tools/call", {"name": "evidence", "arguments": {"project": data}}),
        ]
        client_input = "".join(json.dumps(message) + "\n" for message in messages).encode()
        result = subprocess.run(
            [sys.executable, "-m", "aerostudio.lab_mcp"],
            cwd=ROOT,
            capture_output=True,
            input=client_input,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        replies = {reply["id"]: reply for reply in map(json.loads, result.stdout.splitlines())}
        self.assertEqual(set(replies), set(range(1, 9)))
        self.assertEqual(replies[1]["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual(
            {tool["name"] for tool in replies[2]["result"]["tools"]},
            {
                "run",
                "compare",
                "evidence",
                "endurance",
                "flight_power",
                "design_sweep",
                "design_search",
            },
        )
        self.assertEqual(
            replies[3]["result"]["structuredContent"], lab_api.invoke("run", {"project": data})
        )
        self.assertTrue(replies[4]["result"]["isError"])
        self.assertEqual(replies[5]["error"]["code"], -32602)
        self.assertEqual(replies[6]["result"], {})
        self.assertTrue(replies[7]["result"]["isError"])
        self.assertEqual(
            replies[8]["result"]["structuredContent"], lab_api.invoke("evidence", {"project": data})
        )

    def test_the_last_message_may_end_without_a_newline(self):
        def reply(data):
            output = io.BytesIO()
            lab_mcp.serve(io.BytesIO(data), output)
            return json.loads(output.getvalue())

        ping = b'{"jsonrpc":"2.0","id":7,"method":"ping"}'
        self.assertEqual(reply(ping), reply(ping + b"\n"))
        self.assertNotIn("error", reply(ping))
        longest = ping + b" " * (lab_api.MAX_REQUEST_BYTES - len(ping))
        self.assertEqual(reply(longest), reply(ping))
        cut = reply(ping[:-3])
        self.assertEqual(cut["error"]["code"], -32700)
        self.assertNotIn("at most", cut["error"]["message"])
        too_long = reply(b" " * lab_api.MAX_REQUEST_BYTES + b"1")
        self.assertIn(f"at most {lab_api.MAX_REQUEST_BYTES} bytes", too_long["error"]["message"])

    def test_stdio_recovers_after_oversized_and_malformed_messages(self):
        source = b"x" * (lab_api.MAX_REQUEST_BYTES + 50) + b"\n{\n"
        source += b'{"jsonrpc":"2.0","id":9,"method":"ping"}\n'
        result = subprocess.run(
            [sys.executable, "-m", "aerostudio.lab_mcp"],
            cwd=ROOT,
            capture_output=True,
            input=source,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        oversized, malformed, ping = map(json.loads, result.stdout.splitlines())
        self.assertEqual(oversized["error"]["code"], -32700)
        self.assertEqual(malformed["error"]["code"], -32700)
        self.assertEqual(ping, {"jsonrpc": "2.0", "id": 9, "result": {}})
