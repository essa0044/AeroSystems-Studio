import csv
import io
import json
import math
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from aerostudio import model, studies


def samples(field, values):
    rows = []
    for t, value in values:
        fields = dict(time_min=t, temp_c=20, soc_pct=100, demand_w=0, supply_w=0, unserved_w=0)
        fields[field] = value
        rows.append(model.Sample(**fields))
    return rows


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
        study = studies.run_study(project, studies.Recipe((20,), (0, duration), "Generator outage", 250, 20))
        immediate, at_end = study.cases
        floor = next(w for w in immediate.intervals if w.condition == "soc_pct")
        exhausted = next(w for w in immediate.intervals if w.condition == "unserved_w")
        self.assertAlmostEqual(floor.start_min, 60 * capacity * .8 / demand)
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
        self.assertEqual(studies.intervals(steps, "unserved_w", 0), [studies.Interval("unserved_w", 1.3, 2.8)])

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
            target = Path(folder)/"study.zip"
            studies.export_study(study, target)
            with zipfile.ZipFile(target) as archive:
                self.assertEqual(rows_from_zip(archive, "cases.csv")[0]["final_soc_pct"], "")
                self.assertTrue(all(row["soc_pct"] == "" for row in rows_from_zip(archive,"samples.csv")))

    def test_csv_alignment_residuals_and_units(self):
        project = model.default_project()
        case = studies.run_study(project, studies.Recipe((20,), (0,))).cases[0]
        case.run.samples = samples("temp_c", [(0, 20), (1, 24), (2, 30)])
        with tempfile.TemporaryDirectory() as folder:
            csv_file = Path(folder)/"thermocouple.csv"
            csv_file.write_text("time_min,temp_c\n-1,15\n0,19\n0.5,20\n1.5,30\n2,30\n3,33\n", encoding="utf-8-sig")
            trace = studies.read_trace(csv_file, "temp_c")
            result = studies.match_trace(case, "temp_c", trace)
            self.assertEqual(result.excluded, 2)
            self.assertEqual([r[2] for r in result.rows], [20, 22, 27, 30])
            self.assertEqual([r[3] for r in result.rows], [1, 2, -3, 0])
            self.assertAlmostEqual(result.bias, 0)
            self.assertAlmostEqual(result.rmse, math.sqrt(14/4))
            for content in [
                "time_s,temp_c\n0,20\n1,21", "time_min,temp_f\n0,20\n1,21",
                "time_min,temp_c\n0,20\n0,21", "time_min,temp_c\n0,NaN\n1,21",
                "time_min,temp_c,temp_c\n0,1,1\n1,1,1",
            ]:
                with self.subTest(content=content), self.assertRaises(ValueError):
                    csv_file.write_text(content, encoding="utf-8")
                    studies.read_trace(csv_file, "temp_c")
            with self.assertRaises(ValueError):
                studies.match_trace(case, "temp_c", [(-1,15), (3,33)])
        case.run.samples = samples("unserved_w", [(0,0), (1,50), (2,70)])
        matched = studies.match_trace(case, "unserved_w", [(.5,0), (1,50), (1.8,50), (2,70)])
        self.assertEqual(matched.rmse, 0)

    def test_archive_cli_rerun_preserves_cases_and_checks_project_identity(self):
        project = model.default_project()
        study = studies.run_study(project, studies.Recipe((0,20), (0,10)))
        project.components.clear()
        project.name = "Later revision"
        case = study.cases[0]
        trace = [(0, case.run.samples[0].temp_c - 2), (.5, case.run.samples[1].temp_c - 2)]
        comparison = studies.match_trace(case, "temp_c", trace)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive, repeated = root/"study.zip", root/"repeat.zip"
            studies.export_study(study, archive, (case.key, "temp_c", comparison))
            with zipfile.ZipFile(archive) as original:
                for name in ("aircraft.json", "study.json", "bench.csv"):
                    (root/name).write_bytes(original.read(name))
                info = json.loads(original.read("comparison.json"))
                self.assertEqual(info["unit"], "°C")
                self.assertEqual(info["mean_model_minus_measured"], 2)
                self.assertEqual(len(rows_from_zip(original, "measurement_comparison.csv")), 2)
                command = [sys.executable, "-m", "aerostudio.studies", str(root/"aircraft.json"),
                           str(root/"study.json"), str(repeated)]
                output = subprocess.run(command, capture_output=True, timeout=30)
                self.assertEqual(output.returncode, 0, output.stderr)
                with zipfile.ZipFile(repeated) as rerun:
                    for name in ("cases.csv", "samples.csv", "intervals.csv", "installed_equipment.json",
                                 "comparison.json", "measurement_comparison.csv"):
                        self.assertEqual(original.read(name), rerun.read(name))
                before = repeated.read_bytes()
                loaded = model.load_project(root/"aircraft.json")
                self.assertNotEqual(loaded, project)
                loaded.name = "Edited after export"
                model.save_project(loaded, root/"aircraft.json")
                output = subprocess.run(command, capture_output=True, timeout=30)
                self.assertNotEqual(output.returncode, 0)
                self.assertEqual(repeated.read_bytes(), before)
