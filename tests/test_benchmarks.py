"""Roadmap 8.6: Studio against a spreadsheet and a MATLAB-language script (tools/benchmarks.py).

CI has neither LibreOffice nor GNU Octave. These tests check Studio's side, the scoring, the workbooks, the
scripts and the recorded outputs against docs/benchmarks.md. The comparators run again only where the
recorded versions are installed.
"""

import csv
import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from math import ulp
from pathlib import Path
from unittest.mock import patch

from aerostudio import cyclone, measurement_checks
from tools import benchmarks as b

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "benchmarks.md"


def text(path) -> str:
    """A committed text file as git stores it, whatever line endings the checkout gave it."""
    return Path(path).read_bytes().decode("utf-8").replace("\r\n", "\n")


class StudioSideTests(unittest.TestCase):
    def test_cyclone_points_are_studios_own_report(self):
        output = b.studio(b.CASES["cyclone-drive"])
        report = cyclone.check("test")
        s = b.score(output.points)
        self.assertEqual((s.points, s.supported, s.rejected), (87, 70, (("airspeed", 17),)))
        self.assertEqual((s.bias, s.rmse), (report.bias_w, report.rmse_w))
        self.assertEqual([p.key for p in output.points], [str(n) for n in range(87)])

    def test_x8_predictions_give_studios_clip_errors(self):
        output = b.studio(b.CASES["x8-voltage"])
        clips = measurement_checks.x8_clips()
        ohms = measurement_checks.resistance(clips)
        self.assertEqual(output.summary["resistance_ohm"], ohms)
        withheld = [c for c in clips if c.split == "validation"]
        self.assertEqual(len(withheld), 4)
        for clip in withheld:
            own = [p for p in output.points if p.key.startswith(clip.name + ":")]
            self.assertEqual(len(own), len(clip.voltage_v))
            first = [p for p in own if p.predicted is None]
            self.assertEqual(len(first), measurement_checks.SAMPLES_PER_SECOND)
            self.assertEqual({p.reason for p in first}, {"reference"})
            errors = measurement_checks.voltage_errors(clip, ohms)
            self.assertAlmostEqual(
                b.score(own).rmse * 1000, errors["x8_voltage_rmse_mv"], places=10
            )
        self.assertEqual(len(output.points), sum(len(c.voltage_v) for c in withheld))

    def test_inputs_are_the_registered_files_with_their_hashes(self):
        for case in b.CASES.values():
            for item in b.inputs(case):
                self.assertEqual(b.sha256(ROOT / item["path"]), item["sha256"])
                self.assertEqual(item["dataset"], case.dataset)
            self.assertTrue(b.attribution(case)["citation"])
        with patch.object(b, "sha256", return_value="0" * 64), self.assertRaises(ValueError):
            b.inputs(b.CASES["cyclone-drive"])

    def test_studio_command_prints_the_case(self):
        out = io.StringIO()
        with redirect_stdout(out):
            b.main(["studio", "--case", "cyclone-drive"])
        found = json.loads(out.getvalue())
        self.assertEqual((found["points"], found["supported"]), (87, 70))
        self.assertEqual(found["rejected"], {"airspeed": 17})


class ScoreTests(unittest.TestCase):
    def test_errors_are_predicted_minus_measured_with_reasons_counted(self):
        points = [
            b.Point("a", 10, 11),
            b.Point("b", 10, 7),
            b.Point("c", 5, None, "airspeed"),
            b.Point("d", 5, None, "rpm"),
            b.Point("e", 5, None, "airspeed"),
        ]
        s = b.score(points)
        self.assertEqual((s.points, s.supported), (5, 2))
        self.assertEqual(s.rejected, (("airspeed", 2), ("rpm", 1)))
        self.assertEqual((s.bias, s.rmse, s.largest), (-1, 5**0.5, 3))
        with self.assertRaises(ValueError):
            b.score(points[2:])

    def test_agreement_finds_the_largest_difference_and_other_support(self):
        reference = [b.Point("a", 1, 2.0), b.Point("b", 1, None, "rpm"), b.Point("c", 1, 3.0)]
        other = [b.Point("a", 1, 2.5), b.Point("b", 1, 4.0), b.Point("c", 1, 3.0)]
        self.assertEqual(b.agreement(other, reference), (0.5, ("b",)))
        relabelled = [b.Point("a", 1, 2.0), b.Point("b", 1, None, "airspeed"), b.Point("c", 1, 3.0)]
        self.assertEqual(b.agreement(relabelled, reference), (0.0, ("b",)))
        with self.assertRaises(ValueError):
            b.agreement(other[:2], reference)

    def test_statistics_use_the_points_every_tool_supports(self):
        one = b.Output("one", (b.Point("a", 1, 1.0), b.Point("b", 1, 2.0)), {})
        two = b.Output("two", (b.Point("a", 1, 1.0), b.Point("b", 1, None, "rpm")), {})
        self.assertEqual(b.common([one, two]), {"a"})

    def test_a_tool_whose_own_summary_disagrees_with_its_points_is_found(self):
        case = b.CASES["cyclone-drive"]
        points = (b.Point("0", 10, 11), b.Point("1", 10, None, "airspeed"))
        honest = {"supported": "1", "rejected_airspeed": "1", "bias_w": "1", "rmse_w": "1"}
        self.assertEqual(
            max(b.own_summary_differences(case, b.Output("t", points, honest)).values()), 0
        )
        wrong = dict(honest, rmse_w="1.5")
        found = b.own_summary_differences(case, b.Output("t", points, wrong))
        self.assertGreater(found["rmse_w"], b.SUMMARY_TOLERANCE)


class WorkbookTests(unittest.TestCase):
    def test_committed_workbook_is_the_generated_one_and_stores_no_result(self):
        case = b.CASES["cyclone-drive"]
        generated = b.cyclone_workbook()
        self.assertEqual(text(b.workbook_path(case)), generated)
        self.assertEqual(b.formula_cells(generated), (806, 0))
        self.assertIn("table:formula='of:=INFO(\"release\")'", generated)
        for item in b.inputs(case):
            self.assertIn(item["sha256"], generated)
        self.assertIn(case.licence, generated)

    def test_recorded_workbooks_are_the_generated_ones(self):
        runs = b.record()
        for key, case in b.CASES.items():
            generated = b.WORKBOOKS[key]()
            entry = runs["cases"][key]["workbook"]
            self.assertEqual(hashlib.sha256(generated.encode("utf-8")).hexdigest(), entry["sha256"])
            self.assertEqual(b.formula_cells(generated), (entry["formula_cells"], 0))
            self.assertEqual(entry["stored_results"], 0)
            self.assertEqual(entry["path"] is not None, case.committed)
        self.assertFalse((b.BENCHMARKS / "x8-voltage.fods").exists())

    def test_doubled_copy_changes_only_the_measurements(self):
        for make in b.WORKBOOKS.values():
            original, doubled = make(), make(2)
            self.assertNotEqual(original, doubled)
            self.assertEqual(b.formula_cells(original), b.formula_cells(doubled))
            self.assertIn("Every measured value multiplied by 2", doubled)

    def test_a_workbook_that_stores_a_result_is_refused_before_libreoffice_runs(self):
        stale = b._document(b.STALE)
        self.assertEqual(b.formula_cells(stale), (2, 2))
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(b, "_run") as program,
            self.assertRaises(ValueError),
        ):
            b.recalculate(stale, Path(folder), "stale")
        program.assert_not_called()


class ScriptTests(unittest.TestCase):
    def test_scripts_are_plain_matlab(self):
        for case in b.CASES.values():
            script = b.script_path(case)
            self.assertEqual(b.matlab_problems(text(script)), [], script.name)
            self.assertIn(f"function {case.script}(", text(script))

    def test_octave_only_syntax_and_functions_are_found(self):
        script = (
            "function f(x)\n"
            "y = x'; % it's a transpose\n"
            "z = 'it''s'; printf('%d', y);\n"
            "if y != 1, y = 2; endif\n"
            'q = "a"; # b\n'
            "v = [1 2](1);\n"
            "w = columns(x);\n"
            "end\n"
        )
        problems = b.matlab_problems(script)
        for found in ("printf()", "!", "endif", '"', "#", "](", "columns()"):
            self.assertTrue(any(p.endswith(found) for p in problems), found)
        self.assertFalse([p for p in problems if p.startswith("line 2:")])

    def test_recorded_scripts_are_the_committed_ones(self):
        runs = b.record()
        for key, case in b.CASES.items():
            entry = runs["cases"][key]["script"]
            self.assertEqual(entry["sha256"], b.sha256(b.script_path(case)))
            self.assertEqual(ROOT / entry["path"], b.script_path(case))

    def test_textscan_reads_are_counted_in_units_in_the_last_place(self):
        case = b.CASES["cyclone-drive"]
        nudged = float(b.table(case.files[0])[1][3])

        def octave(code, folder):
            for n, path in enumerate(case.files):
                rows = [[float(v) for v in row] for row in b.table(path)[1:]]
                if n == 0:
                    rows[0][3] = nudged + 2 * ulp(nudged)
                lines = (",".join(repr(v) for v in row) for row in rows)
                (folder / f"{n}.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
            return 0.0

        with tempfile.TemporaryDirectory() as folder, patch.object(b, "_octave", octave):
            found = b.textscan_reads(case, Path(folder))
        self.assertEqual(found, {"numbers": 400, "not_nearest_double": 1, "largest_ulps": 2})


class RecordedOutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = b.record()

    def test_record_names_versions_inputs_and_attribution(self):
        self.assertEqual(self.runs["format"], b.FORMAT)
        self.assertTrue(self.runs["studio"]["version"])
        self.assertEqual(self.runs["repeats"], b.REPEATS)
        self.assertEqual(self.runs["unavailable"], list(b.UNAVAILABLE))
        self.assertEqual(set(self.runs["cases"]), set(b.CASES))
        for key, case in b.CASES.items():
            entry = self.runs["cases"][key]
            self.assertEqual(entry["inputs"], b.inputs(case))
            self.assertEqual(entry["attribution"], b.attribution(case))
            self.assertEqual(set(entry["runs"]), set(b.TOOLS))
            calc, script = entry["runs"]["libreoffice"], entry["runs"]["octave"]
            self.assertEqual(calc["version"], "24.2.7.2")
            self.assertIn(calc["summary"]["build"], calc["version_output"])
            self.assertEqual(script["version"], "8.4.0")
            self.assertEqual(script["summary"]["interpreter"], "GNU Octave 8.4.0")
            for item in (entry["studio"], calc, script):
                self.assertEqual(len(item["machine_seconds_each"]), b.REPEATS)
                self.assertGreater(item["machine_seconds"], 0)

    def test_outputs_agree_with_studio_and_with_their_own_summaries(self):
        for key, case in b.CASES.items():
            reference = b.studio(case)
            for tool, item in self.runs["cases"][key]["runs"].items():
                output = b.recorded(case, tool, self.runs)
                differences = b.own_summary_differences(case, output)
                self.assertGreaterEqual(len(differences), 3)
                self.assertLessEqual(max(differences.values()), b.SUMMARY_TOLERANCE, (key, tool))
                largest, differ = b.agreement(output.points, reference.points)
                self.assertEqual((differ, item["points_supported_differently"]), ((), []))
                self.assertLess(largest, 1e-9)  # a nanowatt or a nanovolt
                self.assertEqual(f"{largest:.1e}", f"{item['largest_difference_from_studio']:.1e}")

    def test_points_files_list_every_point_in_studios_order(self):
        for key, case in b.CASES.items():
            keys = [p.key for p in b.studio(case).points]
            for tool in b.TOOLS:
                path = b.result_path(case, tool)
                self.assertEqual(
                    self.runs["cases"][key]["runs"][tool]["points"],
                    path.relative_to(ROOT).as_posix(),
                )
                rows = list(csv.reader(io.StringIO(text(path))))
                self.assertEqual(rows[0][:3], ["key", "predicted", "reason"])
                self.assertEqual([r[0] for r in rows[1:]], keys)

    def test_libreoffice_kept_a_stored_text_result_and_recalculated_a_number(self):
        found = self.runs["libreoffice_stored_results"]
        self.assertEqual(found["number"]["read"], found["number"]["calculated"])
        self.assertEqual(found["text"]["read"], found["text"]["stored"])

    def test_guide_holds_the_tables_of_the_recorded_outputs(self):
        guide = text(GUIDE)
        for name, table in b.tables(self.runs).items():
            self.assertIn(table, guide, name)


def installed(finder, recorded):
    """Whether the comparator is installed in the version that made the record."""
    program = finder()
    return bool(program) and recorded in b.version(program)


@unittest.skipUnless(installed(b.soffice, "24.2.7.2"), "LibreOffice 24.2.7.2 is not installed")
class LibreOfficeRerunTests(unittest.TestCase):
    def test_recalculation_gives_the_recorded_outputs(self):
        runs = b.record()
        with tempfile.TemporaryDirectory() as folder:
            for key, case in b.CASES.items():
                output, _ = b.spreadsheet(case, Path(folder) / key)
                self.assertEqual(b.points_text(output), text(b.result_path(case, "libreoffice")))
                self.assertEqual(
                    output.summary, runs["cases"][key]["runs"]["libreoffice"]["summary"]
                )
            self.assertEqual(
                b.stored_results(Path(folder) / "stored"), runs["libreoffice_stored_results"]
            )


@unittest.skipUnless(installed(b.octave, "8.4.0"), "GNU Octave 8.4.0 is not installed")
class OctaveRerunTests(unittest.TestCase):
    def test_scripts_give_the_recorded_outputs(self):
        runs = b.record()
        with tempfile.TemporaryDirectory() as folder:
            for key, case in b.CASES.items():
                output, raw, _ = b.matlab_language(case, Path(folder) / key)
                saved = b.points_text(output, b.probe(raw) or None)
                self.assertEqual(saved, text(b.result_path(case, "octave")))
                item = runs["cases"][key]["runs"]["octave"]
                self.assertEqual(output.summary, item["summary"])
                self.assertEqual(
                    b.textscan_reads(case, Path(folder) / f"{key}-read"), item["textscan"]
                )

    def test_octave_refuses_its_own_operators_in_a_script(self):
        case = b.CASES["cyclone-drive"]
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "cyclone_drive.m"
            script.write_text(
                text(b.script_path(case)).replace("~isnan", "!isnan"), encoding="utf-8"
            )
            with (
                patch.object(b, "BENCHMARKS", Path(folder)),
                patch.object(b, "matlab_problems", return_value=[]),
            ):
                with self.assertRaises(RuntimeError) as raised:
                    b.run_octave(case, Path(folder), ["a", "b", "c", "d"])
        self.assertIn("language extension", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
