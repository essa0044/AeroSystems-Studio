import csv
import io
import json
import math
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from aerostudio import model, studies

ROOT = Path(__file__).resolve().parents[1]  # the study CLI starts here, so any directory works


def samples(field, values):
    rows = []
    for t, value in values:
        fields = dict(time_min=t, temp_c=20, soc_pct=100, demand_w=0, supply_w=0, unserved_w=0)
        fields[field] = value
        rows.append(model.Sample(**fields))
    return rows


def balanced_bus(storage=("battery",)):
    """The review's SC-06 bus: loads that add up to 4.1450000000000005 W against a panel set to 4.145 W."""
    kinds = ("sensirion_scd30", "trig_ty91", "rpi_camera_3", "victron_bluesolar_40w", *storage)
    parts = [model.make_component(kind) for kind in kinds]
    parts[1].power_w = 14 * 0.2  # 2.8000000000000003 W
    parts[3].generation_w = 4.145
    return model.Project("Balanced bus", parts, model.Scenario(60, 20, "None", 0))


def limit_residue():
    """Loads of 0.2 + 16.1 + 43.7 W, which add up to 60.00000000000001 W, beside the 25 Ah AGM's 60 W limit."""
    parts = [model.make_component("generator"), model.make_component("victron_agm_25ah")]
    for power in (0.2, 16.1, 43.7):
        parts.append(model.make_component("sensor"))
        parts[-1].power_w = power
    return model.Project("Limit residue", parts, model.Scenario(120, 20, "None", 0))


def rows_from_zip(archive, name):
    return list(csv.DictReader(io.StringIO(archive.read(name).decode("utf-8"))))


class StudyTests(unittest.TestCase):
    def test_nominal_and_fault_limits_and_end_time_onset(self):
        project = model.default_project()
        demand = model.analyze(project).load_w
        capacity = model.analyze(project).battery_wh
        duration = project.scenario.duration_min
        nominal = studies.run_study(project, studies.Recipe((15, 25), (2, 4), "None", 250, 20))
        self.assertEqual(len(nominal.cases), 2)
        self.assertTrue(all(not case.intervals for case in nominal.cases))
        study = studies.run_study(
            project, studies.Recipe((20,), (0, duration), "Generator outage", 250, 20)
        )
        immediate, at_end = study.cases
        floor = next(w for w in immediate.intervals if w.condition == "soc_pct")
        exhausted = next(w for w in immediate.intervals if w.condition == "unserved_w")
        self.assertAlmostEqual(floor.start_min, 60 * capacity * 0.8 / demand)
        self.assertAlmostEqual(exhausted.start_min, 60 * capacity / demand)
        self.assertAlmostEqual(immediate.run.energy_unserved_wh, demand * duration / 60 - capacity)
        self.assertEqual(floor.end_min, duration)
        self.assertEqual(at_end.intervals, ())
        self.assertEqual(at_end.run.energy_unserved_wh, 0)

    def test_linear_crossings_and_piecewise_constant_unserved_demand(self):
        temps = samples("temp_c", [(0, 25), (2, 35), (4, 25), (5, 30)])
        self.assertEqual(studies.intervals(temps, "temp_c", 30), [studies.Interval("temp_c", 1, 3)])
        equal = samples("soc_pct", [(0, 21), (1, 20), (2, 20)])
        self.assertEqual(studies.intervals(equal, "soc_pct", 20), [])
        steps = samples("unserved_w", [(0, 0), (1.3, 10), (2.1, 20), (2.8, 0), (3, 10)])
        self.assertEqual(
            studies.intervals(steps, "unserved_w", 0), [studies.Interval("unserved_w", 1.3, 2.8)]
        )

    def test_a_rounding_residue_of_unserved_demand_opens_no_interval(self):
        # Review finding SC-06: residues up to the balance tolerance, such as the 8.88e-16 W of a bus balanced to
        # rounding, are not unserved demand; twice the tolerance is.
        residue = samples("unserved_w", [(0, 8.881784197001252e-16), (30, 1e-9), (60, 0)])
        self.assertEqual(studies.intervals(residue, "unserved_w", 0), [])
        steps = samples("unserved_w", [(0, 1e-9), (30, 2e-9), (45, 0), (60, 0)])
        self.assertEqual(
            studies.intervals(steps, "unserved_w", 0), [studies.Interval("unserved_w", 30, 45)]
        )

    def test_a_deficit_over_the_battery_limit_by_a_residue_opens_no_interval(self):
        # In an outage the pack's 60 W limit leaves 7.1e-15 W of the 60.00000000000001 W unserved, 0.00 Wh in
        # the table, and there is no unserved interval (review finding SC-06).
        case = studies.run_study(limit_residue(), studies.Recipe((20,), (0,))).cases[0]
        self.assertEqual({s.unserved_w for s in case.run.samples}, {7.105427357601002e-15})
        self.assertLess(case.run.energy_unserved_wh, 1e-13)
        self.assertEqual(case.intervals, ())

    def test_absent_storage_marks_csv_missing_and_prevents_charge_comparison(self):
        project = model.default_project()
        for component in project.components:
            if component.kind == "battery":
                component.enabled = False
        study = studies.run_study(project, studies.Recipe((20,), (1,)))
        case = study.cases[0]
        self.assertFalse(case.has_storage)
        self.assertNotIn("soc_pct", [w.condition for w in case.intervals])
        with self.assertRaisesRegex(ValueError, "battery"):
            studies.match_trace(case, "soc_pct", [(0, 0), (1, 0)])
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "study.zip"
            studies.export_study(study, target)
            with zipfile.ZipFile(target) as archive:
                self.assertEqual(rows_from_zip(archive, "cases.csv")[0]["final_soc_pct"], "")
                self.assertTrue(
                    all(row["soc_pct"] == "" for row in rows_from_zip(archive, "samples.csv"))
                )

    def test_csv_alignment_residuals_and_units(self):
        project = model.default_project()
        case = studies.run_study(project, studies.Recipe((20,), (0,))).cases[0]
        case.run.samples = samples("temp_c", [(0, 20), (1, 24), (2, 30)])
        with tempfile.TemporaryDirectory() as folder:
            csv_file = Path(folder) / "thermocouple.csv"
            csv_file.write_text(
                "time_min,temp_c\n-1,15\n0,19\n0.5,20\n1.5,30\n2,30\n3,33\n", encoding="utf-8-sig"
            )
            trace = studies.read_trace(csv_file, "temp_c")
            result = studies.match_trace(case, "temp_c", trace)
            self.assertEqual(result.excluded, 2)
            self.assertEqual([r[2] for r in result.rows], [20, 22, 27, 30])
            self.assertEqual([r[3] for r in result.rows], [1, 2, -3, 0])
            self.assertAlmostEqual(result.bias, 0)
            self.assertAlmostEqual(result.rmse, math.sqrt(14 / 4))
            for content in [
                "time_s,temp_c\n0,20\n1,21",
                "time_min,temp_f\n0,20\n1,21",
                "time_min,temp_c\n0,20\n0,21",
                "time_min,temp_c\n0,NaN\n1,21",
                "time_min,temp_c,temp_c\n0,1,1\n1,1,1",
            ]:
                with self.subTest(content=content), self.assertRaises(ValueError):
                    csv_file.write_text(content, encoding="utf-8")
                    studies.read_trace(csv_file, "temp_c")
            with self.assertRaises(ValueError):
                studies.match_trace(case, "temp_c", [(-1, 15), (3, 33)])
        case.run.samples = samples("unserved_w", [(0, 0), (1, 50), (2, 70)])
        matched = studies.match_trace(case, "unserved_w", [(0.5, 0), (1, 50), (1.8, 50), (2, 70)])
        self.assertEqual(matched.rmse, 0)

    def test_archive_cli_rerun_preserves_cases_and_checks_project_identity(self):
        project = model.default_project()
        study = studies.run_study(project, studies.Recipe((0, 20), (0, 10)))
        project.components.clear()
        project.name = "Later revision"
        case = study.cases[0]
        trace = [(0, case.run.samples[0].temp_c - 2), (0.5, case.run.samples[1].temp_c - 2)]
        comparison = studies.match_trace(case, "temp_c", trace)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive, repeated = root / "study.zip", root / "repeat.zip"
            studies.export_study(study, archive, (case.key, "temp_c", comparison))
            with zipfile.ZipFile(archive) as original:
                for name in ("aircraft.json", "study.json", "bench.csv"):
                    (root / name).write_bytes(original.read(name))
                info = json.loads(original.read("comparison.json"))
                self.assertEqual(info["unit"], "°C")
                self.assertEqual(info["mean_model_minus_measured"], 2)
                self.assertEqual(len(rows_from_zip(original, "measurement_comparison.csv")), 2)
                command = [
                    sys.executable,
                    "-m",
                    "aerostudio.studies",
                    str(root / "aircraft.json"),
                    str(root / "study.json"),
                    str(repeated),
                ]
                output = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=30)
                self.assertEqual(output.returncode, 0, output.stderr)
                with zipfile.ZipFile(repeated) as rerun:
                    for name in (
                        "cases.csv",
                        "samples.csv",
                        "intervals.csv",
                        "installed_equipment.json",
                        "comparison.json",
                        "measurement_comparison.csv",
                    ):
                        self.assertEqual(original.read(name), rerun.read(name))
                before = repeated.read_bytes()
                loaded = model.load_project(root / "aircraft.json")
                self.assertNotEqual(loaded, project)
                loaded.name = "Edited after export"
                model.save_project(loaded, root / "aircraft.json")
                output = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=30)
                self.assertNotEqual(output.returncode, 0)
                self.assertEqual(repeated.read_bytes(), before)

    @unittest.skipUnless(os.name == "posix", "Windows files have no POSIX permission bits")
    def test_export_keeps_the_file_mode_and_a_new_file_follows_the_umask(self):
        """Exporting used to leave every study ZIP owner-only (0600), unreadable to teammates (SC-09)."""
        study = studies.run_study(model.default_project(), studies.Recipe((20,), (1,)))
        self.addCleanup(os.umask, os.umask(0o027))
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "study.zip"
            studies.export_study(study, target)
            self.assertEqual(oct(stat.S_IMODE(target.stat().st_mode)), "0o640")
            for mode in (0o644, 0o600):
                target.chmod(mode)
                studies.export_study(study, target)
                self.assertEqual(oct(stat.S_IMODE(target.stat().st_mode)), oct(mode))
            self.assertEqual(os.listdir(folder), ["study.zip"])

    def test_every_entry_is_a_regular_file_readable_by_everyone(self):
        """CPython stored each entry as 0600, so a bundle unzipped on Linux or macOS was its owner's alone (SC-09)."""
        study = studies.run_study(model.default_project(), studies.Recipe((20,), (10,)))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            studies.export_study(study, root / "study.zip")
            with zipfile.ZipFile(root / "study.zip") as archive:
                for info in archive.infolist():
                    with self.subTest(info.filename):
                        self.assertEqual(
                            (info.create_system, oct(info.external_attr >> 16)), (3, "0o100644")
                        )
                        self.assertEqual(info.compress_type, zipfile.ZIP_DEFLATED)
                # Timestamps are as before: the JSON files carry the export time, the CSV files 1980-01-01.
                self.assertEqual(archive.getinfo("cases.csv").date_time, (1980, 1, 1, 0, 0, 0))
                self.assertGreater(archive.getinfo("study.json").date_time, (1980, 1, 1, 0, 0, 0))
                archive.extractall(root)
            argv = [
                "aerostudio.studies",
                str(root / "aircraft.json"),
                str(root / "study.json"),
                str(root / "repeat.zip"),
            ]
            with (
                patch.object(sys, "argv", argv),
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
            ):
                studies.main()
            with (
                zipfile.ZipFile(root / "study.zip") as original,
                zipfile.ZipFile(root / "repeat.zip") as repeat,
            ):
                self.assertEqual(original.read("cases.csv"), repeat.read("cases.csv"))
                self.assertEqual(oct(repeat.getinfo("cases.csv").external_attr >> 16), "0o100644")


class TraceImportTests(unittest.TestCase):
    """Logger and spreadsheet traces import, and a rejected file says why (review finding SC-03)."""

    def read(self, data, field="temp_c"):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "trace.csv"
            path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
            return studies.read_trace(path, field)

    def test_common_spreadsheet_and_logger_files_import(self):
        cases = {
            "Excel trailing empty columns and rows": "time_min,temp_c,,\r\n0,20,,\r\n1.5,21.5,,\r\n,,,\r\n",
            "semicolons and decimal commas": "time_min;temp_c\n0;20\n1,5;21,5\n",
            "tabs": "time_min\ttemp_c\n0\t20\n1.5\t21.5\n",
            "spaces after commas": "time_min, temp_c\n0, 20\n1.5, 21.5\n",
            "comment lines": "# logger v2, 1 Hz\n# bay sensor B\ntime_min,temp_c\n0,20\n# door opened\n1.5,21.5\n",
            "quoted names and a notes column": '"time_min","temp_c",\n0,20,start\n1.5,21.5,\n',
            "Excel Unicode Text": "time_min\ttemp_c\r\n0\t20\r\n1.5\t21.5\r\n".encode("utf-16"),
            # German or French Windows writes decimal commas (SC-10)
            "Excel Unicode Text with decimal commas": "time_min\ttemp_c\r\n0\t20\r\n1,5\t21,5\r\n".encode(
                "utf-16"
            ),
            "tabs and decimal commas": "time_min\ttemp_c\n0\t20\n1,5\t21,5\n",
        }
        for name, data in cases.items():
            with self.subTest(name):
                # (time_min, temp_c) pairs: minutes and °C
                self.assertEqual(self.read(data), [(0, 20), (1.5, 21.5)])

    def test_tab_file_takes_one_decimal_mark_from_all_its_numbers(self):
        """1,234 alone could be 1234 or 1.234; another number in the file decides (SC-10)."""
        cases = {
            "a later decimal comma": (
                "time_min\ttemp_c\n0\t1,234\n1\t21,5\n",
                [(0, 1.234), (1, 21.5)],
            ),
            "a whole part of 0": (
                "time_min\ttemp_c\n0\t20\n0,125\t20,125\n",
                [(0, 20), (0.125, 20.125)],
            ),
            "a whole part of -0": (
                "time_min\ttemp_c\n0\t-1,250\n1\t-0,875\n",
                [(0, -1.25), (1, -0.875)],
            ),
        }
        for name, (data, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.read(data), expected)

    def test_semicolon_file_takes_one_decimal_mark(self):
        """Beside decimal commas, 1.234 most likely means 1234, so mixed marks are rejected (SC-17)."""
        with self.assertRaises(ValueError) as caught:
            self.read("time_min;unserved_w\n0,5;0\n1;1.234\n", "unserved_w")
        self.assertEqual(
            str(caught.exception),
            "The trace mixes '.' and ',' in its numbers: '0,5' on CSV line 2 and '1.234' on CSV line 3. "
            "Use one decimal mark throughout, without thousands separators.",
        )
        cases = {
            "decimal commas": ("time_min;unserved_w\n0,5;0\n1;1,234\n", [(0.5, 0), (1, 1.234)]),
            "decimal points": ("time_min;unserved_w\n0.5;0\n1;1.234\n", [(0.5, 0), (1, 1.234)]),
            "a '.' outside the imported columns": (
                "time_min;unserved_w;note\n0,5;0;v1.2\n1;12,5;\n",
                [(0.5, 0), (1, 12.5)],
            ),
        }
        for name, (data, expected) in cases.items():
            with self.subTest(name):
                # (time_min, unserved_w) pairs: minutes and watts, read as before
                self.assertEqual(self.read(data, "unserved_w"), expected)

    def test_rejected_files_say_what_is_wrong(self):
        cases = {
            "Windows code page": (
                "time_min,temp_c,note\n0,20,25\xb0C\n1,21,\n".encode("cp1252"),
                "not UTF-8 text: byte 29 is 0xB0",
            ),
            "UTF-16 without a byte-order mark": (
                "time_min,temp_c\n0,20\n1,21\n".encode("utf-16-le"),
                "UTF-16 text without a byte-order mark",
            ),
            "seconds": (
                "time_s,temp_c\n0,20\n60,21\n",
                "its header row has time_s, temp_c. Convert time_s to minutes",
            ),
            "another channel": (
                "time_min;temp_f\n0;68\n1;70\n",
                "needs columns named time_min and temp_c; its header row has time_min, temp_f.",
            ),
            "decimal commas between commas": (
                "time_min,temp_c\n0,5,20,3\n1,0,21,0\n",
                "Line 2 has more values than the header has columns. If the file "
                "uses decimal commas, separate its columns with semicolons.",
            ),
            "repeated column": (
                "time_min,temp_c,temp_c\n0,1,1\n1,1,1\n",
                "names temp_c more than once",
            ),
            "empty value": (
                "time_min,temp_c\n0,20\n1,\n",
                "Expected a number for temp_c on CSV line 3, found an empty cell.",
            ),
            "a tab file whose comma could separate thousands": (
                "time_min\ttemp_c\n0\t20\n1\t1,234\n",
                "On CSV line 3, temp_c is '1,234', which could mean 1234 or 1.234. Remove any thousands "
                "separators. If the comma is the decimal mark, save the file with semicolons as the separator.",
            ),
            "decimal points and commas in a tab file": (
                "time_min\ttemp_c\n0\t20.5\n1\t21,5\n",
                "The trace mixes '.' and ',' in its numbers: '20.5' on CSV line 2 and '21,5' on CSV line 3. "
                "Use one decimal mark throughout, without thousands separators.",
            ),
            "a thousands separator beside decimal points in a tab file": (
                "time_min\ttemp_c\n0.5\t20\n1\t1,234\n",
                "The trace mixes '.' and ',' in its numbers: '0.5' on CSV line 2 and '1,234' on CSV line 3.",
            ),
            "bad quoting": ('time_min,temp_c\n0,"20"x\n1,21\n', "CSV line 2 could not be read"),
        }
        for name, (data, message) in cases.items():
            with self.subTest(name):
                with self.assertRaises(ValueError) as caught:
                    self.read(data)
                self.assertIn(message, str(caught.exception))


class ModelFingerprintTests(unittest.TestCase):
    """A repeated study detects a changed catalogue or solver (review findings SC-01 and SHELL-14)."""

    def test_fingerprint_follows_the_model_not_names_or_formatting(self):
        project = model.default_project()
        base = studies.model_fingerprint(project)
        cosmetic = deepcopy(project)
        cosmetic.name = "Renamed aircraft"
        cosmetic.components[0].label, cosmetic.components[0].id = "Renamed part", "renamed-id"
        # 45 written as an integer, and scenario fields that every study case overrides
        cosmetic.scenario = replace(
            cosmetic.scenario, duration_min=45, ambient_c=-5, fault="Cooling failure", fault_min=3
        )
        self.assertEqual(studies.model_fingerprint(cosmetic), base)

        def changed(edit):
            edited = deepcopy(project)
            edit(edited)
            return studies.model_fingerprint(edited)

        avionics = model.CATALOG["avionics"]
        for name, fingerprint in [
            (
                "duration",
                changed(lambda p: setattr(p, "scenario", replace(p.scenario, duration_min=60))),
            ),
            (
                "connection",
                changed(lambda p: setattr(p.components[0], "enabled", not p.components[0].enabled)),
            ),
            ("installed rating", changed(lambda p: setattr(p.components[2], "power_w", 150.0))),
        ]:
            with self.subTest(name):
                self.assertNotEqual(fingerprint, base)
        with patch.dict(model.CATALOG, {"avionics": replace(avionics, power_w=150.0)}):
            self.assertNotEqual(studies.model_fingerprint(project), base)
        with patch.object(model, "THERMAL_CAPACITY_J_K", 12000.0):
            self.assertNotEqual(studies.model_fingerprint(project), base)
        with patch.object(model, "SOLVER_VERSION", model.SOLVER_VERSION + 1):
            self.assertNotEqual(studies.model_fingerprint(project), base)

    def export_and_rerun(
        self,
        edit_settings=None,
        edit_cases=None,
        edit_aircraft=None,
        *,
        project=None,
        solver=None,
        export_catalog=None,
        edit_cases_text=None,
        **changes,
    ):
        """Export a study, extract it, then repeat it with the model changed.

        The study is of `project`, by default the default project, exported with the catalogue patched by
        `export_catalog` and fingerprinted as solver version `solver` would have, by default the current one.
        `edit_cases_text` changes the text of cases.csv, as a hand edit that the CSV writer would not make can.
        Returns the exit code, stderr and stdout, and whether the repeat was written.
        """
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with (
                patch.object(model, "SOLVER_VERSION", solver or model.SOLVER_VERSION),
                patch.dict(model.CATALOG, export_catalog or {}),
            ):
                study = studies.run_study(
                    project or model.default_project(), studies.Recipe((20,), (10,))
                )
                studies.export_study(study, root / "study.zip")
            with zipfile.ZipFile(root / "study.zip") as archive:
                archive.extractall(root)
            if edit_settings:
                settings = json.loads((root / "study.json").read_text(encoding="utf-8"))
                edit_settings(settings)
                (root / "study.json").write_text(json.dumps(settings), encoding="utf-8")
            if edit_aircraft:
                project = model.load_project(root / "aircraft.json")
                edit_aircraft(project)
                model.save_project(project, root / "aircraft.json")
            if edit_cases:
                with open(root / "cases.csv", encoding="utf-8", newline="") as file:
                    rows = list(csv.DictReader(file))
                edit_cases(rows)
                with open(root / "cases.csv", "w", encoding="utf-8", newline="") as file:
                    writer = csv.DictWriter(file, fieldnames=list(rows[0]))
                    writer.writeheader()
                    writer.writerows(rows)
            if edit_cases_text:
                cases = root / "cases.csv"
                cases.write_text(
                    edit_cases_text(cases.read_text(encoding="utf-8")), encoding="utf-8"
                )
            argv = [
                "aerostudio.studies",
                str(root / "aircraft.json"),
                str(root / "study.json"),
                str(root / "repeat.zip"),
            ]
            stderr, stdout = io.StringIO(), io.StringIO()
            with patch.object(sys, "argv", argv), redirect_stderr(stderr), redirect_stdout(stdout):
                with (
                    patch.dict(model.CATALOG, changes.get("catalog", {})),
                    patch.object(
                        model,
                        "THERMAL_CAPACITY_J_K",
                        changes.get("capacity", model.THERMAL_CAPACITY_J_K),
                    ),
                ):
                    try:
                        studies.main()
                        code = 0
                    except SystemExit as exit:
                        code = exit.code
            return code, stderr.getvalue(), stdout.getvalue(), (root / "repeat.zip").exists()

    def test_repeat_says_when_an_exported_case_cannot_be_compared(self):
        # A row shorter than its header stopped the command with a Python type error after it had written the repeat,
        # and NaN after the first column was never the largest difference, so it reported an exact match (R8-05).
        def short_row(text):
            header, row, *rest = text.splitlines()
            return "\n".join([header, row.partition(",")[0], *rest]) + "\n"

        for edit in (
            {"edit_cases_text": short_row},
            {"edit_cases": lambda rows: rows[0].update(energy_unserved_wh="nan")},
            {"edit_cases": lambda rows: rows[0].update(peak_temp_c="inf")},
        ):
            with self.subTest(edit=edit):
                code, message, output, written = self.export_and_rerun(**edit)
                self.assertEqual((code, message, written), (0, "", True))
                self.assertIn(
                    "The exported cases.csv could not be compared with the repeated cases.", output
                )

    def test_repeat_refuses_changed_catalogue_ratings_and_names_them(self):
        avionics = model.CATALOG["avionics"]
        code, message, _, written = self.export_and_rerun(
            catalog={"avionics": replace(avionics, power_w=150.0)}
        )
        self.assertEqual(code, 2)
        self.assertFalse(written)
        self.assertIn("Equipment ratings, solver constants or the solver version differ", message)
        self.assertIn("Avionics computer power_w: 145 -> 150 W", message)

    def test_repeat_says_whether_an_edited_aircraft_changes_the_results(self):
        def rename(project):
            project.name = "Renamed aircraft"
            project.components[0].label = "Renamed generator"
            project.scenario = replace(project.scenario, ambient_c=-5.0)

        code, message, _, written = self.export_and_rerun(edit_aircraft=rename)
        self.assertEqual((code, written), (2, False))
        self.assertIn("but not in anything the results depend on", message)

        def rerate(project):
            avionics = next(part for part in project.components if part.kind == "avionics")
            avionics.power_w = 150.0

        code, message, _, written = self.export_and_rerun(edit_aircraft=rerate)
        self.assertEqual((code, written), (2, False))
        self.assertIn("Aircraft configuration differs from the exported study.", message)
        self.assertIn("Avionics computer power_w: 145 -> 150 W", message)

    def test_repeat_names_a_rating_that_moved_in_its_last_digits(self):
        # SC-06 rounded the TY91's 14 V × 0.2 A from 2.8000000000000003 W to 2.8 W, both 2.8 with :g.
        project = model.default_project()
        project.components.append(model.make_component("trig_ty91"))
        noisy = replace(model.CATALOG["trig_ty91"], power_w=14 * 0.2)
        code, message, _, written = self.export_and_rerun(
            project=project, export_catalog={"trig_ty91": noisy}
        )
        self.assertEqual((code, written), (2, False))
        self.assertIn("Trig TY91 VHF radio power_w: 2.8000000000000003 -> 2.8 W", message)

    def test_repeat_accepts_a_solver_2_study_that_solver_3_repeats_exactly(self):
        # Solver 3 changed results only where rounding residues meet its balance tolerance (review finding SC-06).
        code, message, output, written = self.export_and_rerun(solver=2)
        self.assertEqual((code, written), (0, True))
        self.assertEqual(
            message,
            "Note: Solver 2 was used to export this study. Its results match the current solver.\n",
        )
        self.assertIn("The repeated case matches the exported cases.csv exactly.", output)

    def test_repeat_refuses_an_earlier_solver_study_that_rounding_residues_change(self):
        # The review's SC-06 bus: loads that add up to 4.1450000000000005 W against a 4.145 W panel, before the
        # outage at 10 min. Solvers 1 and 2 had a battery flow for the residue; solver 3 has none.
        # The second residue is unmet demand beside a battery limit after the outage, for which intervals() of
        # solver 2 opened an interval.
        legacy = studies.model_fingerprint(balanced_bus(), legacy=True)
        for name, project, solver, edit in (
            ("solver 2", balanced_bus(), 2, None),
            (
                "solver 1",
                balanced_bus(),
                1,
                lambda settings: settings.update(model_fingerprint=legacy),
            ),
            (
                "before fingerprints",
                balanced_bus(),
                1,
                lambda settings: settings.pop("model_fingerprint"),
            ),
            ("limit residue", limit_residue(), 2, None),
        ):
            with self.subTest(name):
                code, message, _, written = self.export_and_rerun(
                    edit, project=project, solver=None if edit else solver
                )
                self.assertEqual((code, written), (2, False))
                self.assertEqual(
                    message,
                    "The study's results cannot be repeated because solver 3 ignores rounding residues of up to "
                    "1e-09 W in the bus balance and in unserved demand (review finding SC-06), which changes its "
                    f"solver {solver} results in C01. Run a new study to use the current solver.\n",
                )

    def test_repeat_refuses_changed_solver_constants(self):
        code, message, _, written = self.export_and_rerun(capacity=12000.0)
        self.assertEqual(code, 2)
        self.assertFalse(written)
        self.assertIn("solver constants", message)

    def test_repeat_notes_an_older_bundle_or_another_version(self):
        code, message, _, written = self.export_and_rerun(lambda s: s.pop("model_fingerprint"))
        self.assertEqual((code, written), (0, True))
        self.assertIn("exported before model fingerprints", message)
        code, message, _, written = self.export_and_rerun(
            lambda s: s.update(studio_version="9.9.9")
        )
        self.assertEqual((code, written), (0, True))
        self.assertIn("exported by Studio 9.9.9", message)
        code, message, _, written = self.export_and_rerun()
        self.assertEqual((code, message, written), (0, "", True))

    def test_repeat_historical_schema_one_study(self):
        examples = ROOT / "examples"
        # These hashes and results come from running the schema 1 exporter on the original example.
        settings = {
            "format": "aerostudio.study.v1",
            "studio_version": "0.3.0",
            "project_hash": "0fe468dff9",
            "model_fingerprint": "7e0c241c25",
            "recipe": {
                "ambient_c": [20],
                "fault_min": [10],
                "fault": "Generator outage",
                "max_temp_c": 45,
                "min_soc_pct": 20,
            },
        }
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            aircraft = root / "aircraft.json"
            aircraft.write_bytes((examples / "survey-nominal.json").read_bytes())
            config = root / "study.json"
            config.write_text(json.dumps(settings), encoding="utf-8")
            output = root / "repeat.zip"
            argv = ["aerostudio.studies", str(aircraft), str(config), str(output)]
            with (
                patch.object(sys, "argv", argv),
                redirect_stderr(io.StringIO()),
                redirect_stdout(io.StringIO()),
            ):
                studies.main()
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(json.loads(archive.read("aircraft.json"))["schema_version"], 2)
                self.assertEqual(
                    json.loads(archive.read("study.json"))["aircraft_schema_version"], 2
                )
                (case,) = csv.DictReader(archive.read("cases.csv").decode().splitlines())
                self.assertAlmostEqual(float(case["peak_temp_c"]), 35.40526094757427)
                self.assertAlmostEqual(float(case["energy_unserved_wh"]), 47.5)

            project = model.load_project(aircraft)
            project.emergency_target_min = 42.5
            model.save_project(project, aircraft)
            with patch.object(sys, "argv", argv), redirect_stderr(io.StringIO()) as errors:
                with self.assertRaises(SystemExit) as failure:
                    studies.main()
            self.assertEqual(failure.exception.code, 2)
            self.assertIn("load worksheet settings", errors.getvalue())

    def test_repeat_reports_how_closely_it_matches_the_exported_cases(self):
        code, _, output, _ = self.export_and_rerun()
        self.assertEqual(code, 0)
        self.assertIn("The repeated case matches the exported cases.csv exactly.", output)

        def warmer(rows):
            rows[0]["peak_temp_c"] = str(float(rows[0]["peak_temp_c"]) + 0.5)

        code, _, output, _ = self.export_and_rerun(edit_cases=warmer)
        self.assertEqual(code, 0)
        self.assertIn(
            "Largest difference from the exported cases.csv: 0.5 °C in C01 peak_temp_c.", output
        )


class OverrideEvidenceTests(unittest.TestCase):
    """Exported evidence marks the values that the project supplies, not the catalogue (review finding SC-08)."""

    def setUp(self):
        project = model.default_project()
        display = model.make_component("dynon_sv_d700")
        # The review's case: 30 W in place of Dynon's 25.2 W. The display also moves aft of its
        # catalogue station, and its mass is typed in as the catalogue's own 1.09 kg.
        display.power_w, display.station_m, display.mass_kg = 30.0, 3.0, 1.09
        project.components.append(display)
        self.study = studies.run_study(project, studies.Recipe((20,), (10,)))

    def test_export_marks_installed_values_that_differ_from_the_catalogue(self):
        with tempfile.TemporaryDirectory() as folder:
            studies.export_study(self.study, Path(folder) / "study.zip")
            with zipfile.ZipFile(Path(folder) / "study.zip") as archive:
                evidence = json.loads(archive.read("installed_equipment.json"))
        marked = {
            (entry["kind"], key)
            for entry in evidence
            for key, item in entry["parameters"].items()
            if "basis" in item
        }
        self.assertEqual(marked, {("dynon_sv_d700", "power_w"), ("dynon_sv_d700", "station_m")})
        power = evidence[-1]["parameters"]["power_w"]
        self.assertEqual(list(power), ["installed_value", "basis", "catalogue"])
        self.assertEqual((power["installed_value"], power["basis"]), (30.0, "project override"))
        self.assertEqual(
            (power["catalogue"]["value"], power["catalogue"]["status"]), (25.2, "derived")
        )

    def noted_study(self, note):
        project = deepcopy(self.study.aircraft)
        project.components[-1].override_note = note
        return studies.run_study(project, studies.Recipe((20,), (10,)))

    def test_evidence_carries_the_note_beside_each_project_override(self):
        note = "Measured at 28 V on the bench, 12 May"
        with tempfile.TemporaryDirectory() as folder:
            studies.export_study(self.noted_study(note), Path(folder) / "study.zip")
            with zipfile.ZipFile(Path(folder) / "study.zip") as archive:
                evidence = json.loads(archive.read("installed_equipment.json"))
        noted = {
            (entry["kind"], key)
            for entry in evidence
            for key, item in entry["parameters"].items()
            if "note" in item
        }
        self.assertEqual(noted, {("dynon_sv_d700", "power_w"), ("dynon_sv_d700", "station_m")})
        power = evidence[-1]["parameters"]["power_w"]
        self.assertEqual(list(power), ["installed_value", "basis", "note", "catalogue"])
        self.assertEqual((power["basis"], power["note"]), ("project override", note))
        self.assertEqual(
            list(evidence[-1]["parameters"]["mass_kg"]), ["installed_value", "catalogue"]
        )

    def test_schema_2_and_schema_3_bundles_both_repeat(self):
        """A note-free bundle stays schema 2 with its old project hash; a noted one is schema 3 (SC-08)."""
        for note, schema in (("", 2), ("Bench run, 12 May", 3)):
            study = self.noted_study(note)
            with self.subTest(schema=schema), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                studies.export_study(study, root / "study.zip")
                with zipfile.ZipFile(root / "study.zip") as archive:
                    archive.extractall(root)
                settings = json.loads((root / "study.json").read_text(encoding="utf-8"))
                aircraft = json.loads((root / "aircraft.json").read_text(encoding="utf-8"))
                self.assertEqual(
                    (settings["aircraft_schema_version"], aircraft["schema_version"]),
                    (schema, schema),
                )
                self.assertEqual(
                    [part.get("override_note") for part in aircraft["components"]][-1], note or None
                )
                self.assertEqual(
                    settings["project_hash"], model.project_fingerprint(study.aircraft)
                )
                if not note:
                    self.assertEqual(
                        settings["project_hash"], model.project_fingerprint(self.study.aircraft)
                    )
                argv = [
                    "aerostudio.studies",
                    str(root / "aircraft.json"),
                    str(root / "study.json"),
                    str(root / "repeat.zip"),
                ]
                with (
                    patch.object(sys, "argv", argv),
                    redirect_stderr(io.StringIO()) as notes,
                    redirect_stdout(io.StringIO()) as report,
                ):
                    studies.main()
                self.assertEqual(notes.getvalue(), "")
                self.assertIn(
                    "The repeated case matches the exported cases.csv exactly.", report.getvalue()
                )

    def test_a_bundle_exported_before_the_marker_still_repeats(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            studies.export_study(self.study, root / "study.zip")
            with zipfile.ZipFile(root / "study.zip") as archive:
                archive.extractall(root)
            # The evidence as Studio wrote it before SC-08: the same records with no "basis" key.
            evidence = json.loads((root / "installed_equipment.json").read_text(encoding="utf-8"))
            for entry in evidence:
                for item in entry["parameters"].values():
                    item.pop("basis", None)
            (root / "installed_equipment.json").write_text(json.dumps(evidence), encoding="utf-8")
            argv = [
                "aerostudio.studies",
                str(root / "aircraft.json"),
                str(root / "study.json"),
                str(root / "repeat.zip"),
            ]
            with (
                patch.object(sys, "argv", argv),
                redirect_stderr(io.StringIO()) as notes,
                redirect_stdout(io.StringIO()) as report,
            ):
                studies.main()
            self.assertEqual(notes.getvalue(), "")
            self.assertIn(
                "The repeated case matches the exported cases.csv exactly.", report.getvalue()
            )
            with zipfile.ZipFile(root / "repeat.zip") as archive:
                repeated = json.loads(archive.read("installed_equipment.json"))
            self.assertEqual(repeated[-1]["parameters"]["power_w"].get("basis"), "project override")
            # The runner still names a changed catalogue rating from the older evidence file.
            avionics = replace(model.CATALOG["avionics"], power_w=150.0)
            with (
                patch.object(sys, "argv", argv),
                patch.dict(model.CATALOG, {"avionics": avionics}),
                redirect_stderr(io.StringIO()) as errors,
                self.assertRaises(SystemExit),
            ):
                studies.main()
            self.assertIn("Avionics computer power_w: 145 -> 150 W", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
