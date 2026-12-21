"""Registry integrity and replay failure checks for measured evidence."""

import contextlib
import copy
import io
import json
import runpy
import tempfile
import unittest
import warnings
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from aerostudio import datasets, endurance


class RegistryEvidenceTests(unittest.TestCase):
    def test_bad_registry_values(self):
        raw = json.loads(datasets.REGISTRY.read_text(encoding="utf-8"))
        entry = raw["datasets"][0]
        for change, message in (
            ({"format": "unknown"}, "format must be"),
            ({"datasets": []}, "datasets must be a non-empty list"),
            ({"datasets": [None]}, "expected an object"),
            ({"datasets": [{**entry, "id": "Bad ID"}]}, "id must be unique"),
            ({"datasets": [{**entry, "title": ""}]}, "non-empty text"),
            ({"datasets": [{**entry, "files": []}]}, "files must be a non-empty list"),
            (
                {"datasets": [{**entry, "files": [{**entry["files"][0], "path": "../bad"}]}]},
                "repository path",
            ),
            (
                {"datasets": [{**entry, "files": [{**entry["files"][0], "sha256": "bad"}]}]},
                "64 lowercase hexadecimal",
            ),
            (
                {"datasets": [{**entry, "files": [{**entry["files"][0], "role": "wrong"}]}]},
                "role must be",
            ),
            (
                {
                    "datasets": [
                        {**entry, "source": {**entry["source"], "urls": ["http://example.test"]}}
                    ]
                },
                "https URLs",
            ),
            ({"datasets": [{**entry, "quantities": []}]}, "quantities must be a non-empty list"),
            ({"datasets": [{**entry, "workspaces": "wrong"}]}, "workspaces must be a list"),
            ({"datasets": [{**entry, "withheld": []}]}, "withheld must be a non-empty list"),
        ):
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(datasets.RegistryError, message),
            ):
                datasets.validate({**raw, **change})
        bad = copy.deepcopy(raw)
        bad["datasets"][0]["withheld"][0]["error"] = True
        with self.assertRaisesRegex(datasets.RegistryError, "finite number"):
            datasets.validate(bad)

    def test_missing_registry_and_unknown_id(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(datasets.RegistryError, "cannot read"):
                datasets.registry(Path(folder) / "missing.json")
        with self.assertRaises(KeyError):
            datasets.entry("none")
        with (
            patch.object(datasets, "registry", side_effect=datasets.RegistryError("bad JSON")),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(datasets.main([]), 1)
        self.assertIn("Registry error: bad JSON", output.getvalue())

    def test_registry_replay_checks_unchanged_inputs(self):
        with self.assertRaisesRegex(datasets.RegistryError, "update the registry"):
            datasets._airfoil_holdout(None, {"reynolds": 1, "alpha_deg": 0})
        with self.assertRaisesRegex(datasets.RegistryError, "rating withheld"):
            datasets._withheld_rating(None, {"profile": "missing", "duration_h": 42})
        model = endurance.apc_reference_propeller()
        inputs = {"rpm": 4991, "supported_rows": 6}
        with self.assertRaisesRegex(datasets.RegistryError, "strictly between"):
            datasets._propeller_sweep(lambda: model, {**inputs, "rpm": 4000})
        held_path = datasets.resources.path(datasets.APC_VALIDATION)
        held = endurance.read_uiuc_propeller(held_path.read_bytes(), held_path.name)
        # If a changed model claims to be fitted from the withheld run, the comparison must refuse it.
        duplicate = replace(model, low=replace(model.low, sha256=held.sha256))
        with self.assertRaisesRegex(datasets.RegistryError, "part of the model"):
            datasets._propeller_sweep(lambda: duplicate, inputs)
        with self.assertRaisesRegex(datasets.RegistryError, "supported rows"):
            datasets._propeller_sweep(lambda: model, {**inputs, "supported_rows": 1})
        with patch.object(endurance, "propeller_point", side_effect=endurance.Refused("bad input")):
            with self.assertRaisesRegex(datasets.RegistryError, "refuses a supported row"):
                datasets._propeller_sweep(lambda: model, inputs)

    def test_unavailable_data_folder_and_recompute_error_are_reported(self):
        with patch.object(datasets.resources, "path", side_effect=OSError("not installed")):
            self.assertEqual(datasets.unregistered(datasets.registry()), [])
        entry = datasets.entry("uiuc-e387")
        with (
            patch.object(datasets, "registry", return_value=[entry]),
            patch.object(datasets, "verify", return_value=[]),
            patch.object(datasets, "withheld_error", side_effect=ValueError("changed recording")),
            patch.object(datasets, "unregistered", return_value=["unexpected.csv"]),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(datasets.main([]), 1)
        self.assertIn("changed recording", output.getvalue())
        self.assertIn("Unregistered file: unexpected.csv", output.getvalue())

    def test_registry_command_line_markdown(self):
        raw_output = io.BytesIO()
        with (
            warnings.catch_warnings(),
            contextlib.redirect_stdout(io.TextIOWrapper(raw_output, encoding="ascii")) as output,
        ):
            warnings.filterwarnings(
                "ignore", category=RuntimeWarning, message=".*found in sys.modules.*"
            )
            with (
                patch("sys.argv", ["datasets", "--markdown"]),
                self.assertRaises(SystemExit) as exc,
            ):
                runpy.run_module("aerostudio.datasets", run_name="__main__")
            self.assertEqual(exc.exception.code, 0)
        output.flush()
        self.assertIn(b"UIUC", raw_output.getvalue())
