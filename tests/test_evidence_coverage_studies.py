"""Study replay rejects invalid recipes and checks older solver results."""

import contextlib
import io
import json
import runpy
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest.mock import patch

from aerostudio import model, studies
from tests.test_studies import balanced_bus, samples


class StudyEvidenceTests(unittest.TestCase):
    def test_bad_recipe_and_channel_boundaries(self):
        project = model.default_project()
        for recipe, error in (
            (studies.Recipe((), (0,)), "1–8 distinct"),
            (studies.Recipe((90,), (0,)), "must be between"),
            (studies.Recipe((20, 20), (0,)), "repeated value"),
            (studies.Recipe((20,), (0,), "wrong"), "Unknown fault"),
            (studies.Recipe((20,), (0,), max_temp_c=300), "Temperature limit"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                studies.run_study(project, recipe)
        repeated = samples("temp_c", [(0, 40), (0, 40), (1, 40)])
        self.assertEqual(
            studies.intervals(repeated, "temp_c", 30), [studies.Interval("temp_c", 0, 1)]
        )
        with self.assertRaisesRegex(ValueError, "Unknown study channel"):
            studies.intervals(repeated, "invalid", 0)
        with self.assertRaisesRegex(ValueError, "Unknown measurement channel"):
            studies.parse_trace(b"", "invalid")
        with self.assertRaisesRegex(ValueError, "Unknown measurement channel"):
            studies.read_trace("missing.csv", "invalid")
        with self.assertRaisesRegex(ValueError, "Trace exceeds"):
            with patch.object(studies, "MAX_TRACE_BYTES", 2):
                studies.parse_trace(b"abc", "temp_c")
        with self.assertRaisesRegex(ValueError, "Charge on line"):
            studies.parse_trace(b"time_min,soc_pct\n0,100\n1,101\n", "soc_pct")
        with self.assertRaisesRegex(ValueError, "Unknown measurement channel"):
            studies.match_run_trace(model.simulate(project), "invalid", [], has_storage=True)

    def test_settings_validate_and_bench_case_must_exist(self):
        project = model.default_project()
        study = studies.run_study(project, studies.Recipe((20,), (0,)))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "study.zip"
            studies.export_study(study, path)
            with zipfile.ZipFile(path) as archive:
                settings = json.loads(archive.read("study.json"))
            for change, error in (
                ({"format": "old"}, "Unsupported study format"),
                ({"aircraft_schema_version": True}, "Unsupported study aircraft file version"),
                ({"recipe": {"ambient_c": [20]}}, "recipe must be an object"),
                ({"bench_trace": {"case": "A1", "channel": "invalid"}}, "bench_trace must name"),
                ({"bench_trace": {"case": "unknown", "channel": "temp_c"}}, "unknown case"),
            ):
                with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                    studies.repeat_study({**settings, **change}, project)

    def test_legacy_replay_checks_real_battery_behavior(self):
        simple = model.default_project()
        study = studies.run_study(simple, studies.Recipe((20,), (0,)))
        self.assertTrue(studies._legacy_results_match(study))
        self.assertEqual(studies._solver_change(study, 1), "")
        self.assertIn(
            "ignores rounding residues",
            studies._solver_change(
                studies.run_study(balanced_bus(), studies.Recipe((20,), (0,))), 2
            ),
        )
        rated = model.Project(
            "AGM",
            [model.make_component("victron_agm_25ah"), model.make_component("sensor")],
            model.Scenario(300, 20, "None", 0),
        )
        rated.components[-1].power_w = 55
        changed = studies.run_study(rated, studies.Recipe((20,), (0,), "None"))
        self.assertFalse(studies._legacy_results_match(changed))
        self.assertIn("battery profiles change", studies._solver_change(changed, 1))

    def test_cli_report_with_bench_and_mismatched_cases(self):
        project = model.Project(
            "No battery", [model.make_component("generator")], model.Scenario(2, 20, "None", 0)
        )
        study = studies.run_study(project, studies.Recipe((20,), (0,), "None"))
        case = study.cases[0]
        comparison = studies.match_trace(case, "temp_c", [(0, 20), (1, 20)])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "study.zip"
            studies.export_study(study, path, (case.key, "temp_c", comparison))
            with zipfile.ZipFile(path) as archive:
                for name in ("aircraft.json", "study.json", "bench.csv", "cases.csv"):
                    (root / name).write_bytes(archive.read(name))
            summary = root / "cases.csv"
            self.assertIn("matches", studies._reproduction_report(summary, study))
            original = summary.read_text(encoding="utf-8-sig")
            summary.write_text(
                original + original.splitlines()[1].replace(case.key, "extra") + "\n",
                encoding="utf-8",
            )
            self.assertIn("lists cases", studies._reproduction_report(summary, study))
            summary.write_text("wrong\nvalue\n", encoding="utf-8")
            self.assertIn("could not be compared", studies._reproduction_report(summary, study))
            summary.write_text(original, encoding="utf-8")
            args = [
                "studies",
                str(root / "aircraft.json"),
                str(root / "study.json"),
                str(root / "repeat.zip"),
            ]
            with (
                warnings.catch_warnings(),
                patch("sys.argv", args),
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                warnings.filterwarnings(
                    "ignore", category=RuntimeWarning, message=".*found in sys.modules.*"
                )
                runpy.run_module("aerostudio.studies", run_name="__main__")
            self.assertTrue((root / "repeat.zip").exists())
            self.assertIn("matches", output.getvalue())
            args[-1] = str(root / "bench.csv")
            with (
                patch("sys.argv", args),
                contextlib.redirect_stderr(io.StringIO()) as output,
                self.assertRaises(SystemExit) as exc,
            ):
                studies.main()
            self.assertNotEqual(exc.exception.code, 0)
            self.assertIn("distinct from the inputs", output.getvalue())
            (root / "study.json").write_text("{}{", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "not valid UTF-8 JSON"):
                studies._read_json(root / "study.json")

    def test_csv_and_rating_display_replay_failures(self):
        with self.assertRaisesRegex(ValueError, "could not be read"):
            studies.parse_trace(b'time_min,temp_c\n0,20\n1,"unterminated', "temp_c")
        project = model.default_project()
        original = studies._installed_evidence(project)
        original[0]["parameters"]["mass_kg"]["installed_value"] = "not recorded"
        self.assertIn("not recorded", studies._changed_ratings(lambda: original, project)[0])
        study = studies.run_study(project, studies.Recipe((20,), (0,)))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "study.zip"
            studies.export_study(study, path)
            with zipfile.ZipFile(path) as archive:
                settings = json.loads(archive.read("study.json"))
        settings["bench_trace"] = {"case": study.cases[0].key, "channel": "temp_c"}
        with self.assertRaisesRegex(ValueError, "bench trace is missing"):
            studies.repeat_study(settings, project)

    def test_legacy_replay_collapses_ulp_grid_duplicates_and_checks_all_samples(self):
        from dataclasses import replace

        project = model.Project(
            "AGM charging",
            [model.make_component("victron_agm_25ah"), model.make_component("generator")],
            model.Scenario(2, 20, "None", 0),
        )
        study = studies.run_study(project, studies.Recipe((20,), (0,), "None"))
        case = study.cases[0]
        self.assertTrue(case.run.battery_flows_w)
        self.assertTrue(studies._legacy_results_match(study))
        first = case.run.samples[1]
        # An older grid reported two states one ulp apart. The right-hand state was authoritative.
        case.run.samples.insert(1, replace(first, time_min=first.time_min - 1e-15, temp_c=-30))
        self.assertTrue(studies._legacy_results_match(study))
        case.run.samples[2] = replace(first, temp_c=-30)
        self.assertFalse(studies._legacy_results_match(study))

    def test_trace_requires_two_samples(self):
        with self.assertRaisesRegex(ValueError, "at least two measured samples"):
            studies.parse_trace(b"time_min,temp_c\n0,20\n", "temp_c")
