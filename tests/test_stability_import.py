"""Imported AVL and VSPAERO stability results and the imported neutral point (roadmap item 4.3, part 1)."""

import hashlib
import json
import math
import tempfile
import unittest
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox

from aerostudio import model, stability
from aerostudio import stability_import as si
from aerostudio.editor import Editor, NeutralPointDialog
from aerostudio.science import ModelInspector

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "examples" / "design-tools"
AVL = SAMPLES / "avl-synthetic-airframe.st"
VSP = SAMPLES / "vspaero-synthetic-airframe.stab"


def read(path, old=None, new=""):
    """Read a sample, with one exact substitution that must exist."""
    text = path.read_text(encoding="ascii")
    if old is not None:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return si.read_stability(text.encode("ascii"), path.name)


def without_lines(path, *needles):
    lines = [
        line
        for line in path.read_text(encoding="ascii").splitlines(True)
        if not any(n in line for n in needles)
    ]
    return "".join(lines).encode("ascii")


def substituted(text, *pairs):
    """text with exact substitutions, each of which must occur once."""
    for old, new in pairs:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


AVL_TEXT = AVL.read_text(encoding="ascii")
VSP_TEXT = VSP.read_text(encoding="ascii")
VSP_CASE = VSP_TEXT.index("*****")  # each VSPAERO case opens with a line of asterisks
CLIMB = (
    ("Run case: cruise", "Run case: climb "),
    ("Alpha =   2.00000", "Alpha =   4.00000"),
    ("CLtot =   0.27712", "CLtot =   0.41500"),
)
DASH = (
    ("Run case: cruise", "Run case: dash  "),
    ("Mach  =     0.150", "Mach  =     0.250"),
    ("Alpha =   2.00000", "Alpha =   1.00000"),
    ("CLtot =   0.27712", "CLtot =   0.20000"),
)
ALPHA_4 = (
    ("AoA_                    2.0000000", "AoA_                    4.0000000"),
    ("CL        0.2725000", "CL        0.4185000"),
)
MACH_25 = (("Mach_                   0.1500000", "Mach_                   0.2500000"),)


def avl_runs(*runs):
    """AVL ST outputs appended to one file, as its OPER menu offers: the sample once per run, with substitutions."""
    return "".join(substituted(AVL_TEXT, *pairs) for pairs in runs).encode("ascii")


def vsp_cases(*cases):
    """A .stab file with several cases: the sample's case, from its asterisks, once per case, with substitutions."""
    return (
        VSP_TEXT[:VSP_CASE] + "".join(substituted(VSP_TEXT[VSP_CASE:], *pairs) for pairs in cases)
    ).encode()


class ReadStabilityTests(unittest.TestCase):
    def test_avl_sample_gives_every_field(self):
        raw = AVL.read_bytes()
        self.assertEqual(
            si.read_stability(raw, AVL.name),
            si.StabilityResult(
                tool="AVL",
                tool_version="",
                title="Synthetic airframe, sample written for AeroSystems Studio",
                run_case="cruise",
                length_unit="",
                reference_area=28.6,
                reference_chord=2.612,
                reference_span=11.0,
                reference_x=0.41,
                mach=0.15,
                alpha_deg=2.0,
                beta_deg=0.0,
                cl=0.27712,
                cl_alpha_per_rad=4.205,
                cm_alpha_per_rad=-0.692247,
                neutral_point_x=0.84,
                neutral_point_method="reported",
                source_name=AVL.name,
                source_sha256=hashlib.sha256(raw).hexdigest(),
                warnings=(),
            ),
        )

    def test_vspaero_sample_gives_every_field(self):
        raw = VSP.read_bytes()
        self.assertEqual(
            si.read_stability(raw, VSP.name),
            si.StabilityResult(
                tool="VSPAERO",
                tool_version="",
                title="",
                run_case="vspaero-synthetic-airframe",
                length_unit="",
                reference_area=307.8478379,
                reference_chord=8.5695538,
                reference_span=36.0892388,
                reference_x=10.3346457,
                mach=0.15,
                alpha_deg=2.0,
                beta_deg=0.0,
                cl=0.2725,
                cl_alpha_per_rad=4.18,
                cm_alpha_per_rad=-0.7041348,
                neutral_point_x=11.7782153,
                neutral_point_method="reported",
                source_name=VSP.name,
                source_sha256=hashlib.sha256(raw).hexdigest(),
                warnings=(),
            ),
        )

    def test_result_is_frozen_and_samples_say_they_were_written_for_studio(self):
        with self.assertRaises(FrozenInstanceError):
            read(AVL).neutral_point_x = 1.0
        self.assertIn("written for AeroSystems Studio", AVL.read_text(encoding="ascii"))
        self.assertIn("written for AeroSystems Studio", VSP.read_text(encoding="ascii"))

    def test_derived_neutral_point_matches_the_reported_one(self):
        for path, line in ((AVL, "Neutral point  Xnp ="), (VSP, "X_np ")):
            with self.subTest(path=path.name):
                reported = read(path)
                derived = si.derive_neutral_point(
                    reported.reference_x,
                    reported.reference_chord,
                    reported.cl_alpha_per_rad,
                    reported.cm_alpha_per_rad,
                )
                self.assertAlmostEqual(derived, reported.neutral_point_x, delta=1e-6)
                result = si.read_stability(without_lines(path, line), path.name)
                self.assertEqual(result.neutral_point_method, "derived")
                self.assertEqual(result.neutral_point_x, derived)
                self.assertIn("derived Xnp = Xref − (Cmα/CLα)·cref", result.warnings[0])

    def test_refusals_name_the_line(self):
        cases = (
            (
                "no neutral point or Cma",
                lambda: si.read_stability(without_lines(AVL, "Neutral point", "Cma ="), AVL.name),
                r"no neutral point .*Neutral point.*'Cma ='",
            ),
            (
                "no CLa",
                lambda: si.read_stability(without_lines(AVL, "CLa ="), AVL.name),
                r"no 'CLa =' line",
            ),
            (
                "no CMm row",
                lambda: si.read_stability(without_lines(VSP, "CMm  "), VSP.name),
                r"no 'CMm \(Alpha\)'",
            ),
            (
                "NaN",
                lambda: read(AVL, "Cma =  -0.692247", "Cma =        NaN"),
                r"line 41: 'Cma =' .*finite.*'NaN'",
            ),
            (
                "overflow",
                lambda: read(AVL, "CLa =   4.205000", "CLa =***********"),
                r"line 38: 'CLa =' .*not a number",
            ),
            (
                "nan",
                lambda: read(
                    VSP, "X_np                   11.7782153", "X_np                          nan"
                ),
                r"line 57: 'X_np' .*finite",
            ),
            (
                "CLa <= 0",
                lambda: read(AVL, "CLa =   4.205000", "CLa =  -4.205000"),
                r"line 38: 'CLa =' .*positive",
            ),
            (
                "CLa = 0",
                lambda: read(VSP, "    4.1800000    0.0000000", "    0.0000000    0.0000000"),
                r"line 46: 'CL \(Alpha\)' .*positive",
            ),
            (
                "over 2 MB",
                lambda: si.read_stability(AVL.read_bytes() + b" " * si.MAX_BYTES, AVL.name),
                r"2 MB",
            ),
            (
                "unknown",
                lambda: si.read_stability(b"alpha,cl\n2,0.3\n", "polar.csv"),
                r"polar\.csv: unknown format",
            ),
            (
                "forces only",
                lambda: si.read_stability(without_lines(AVL, "Stability-axis"), AVL.name),
                r"'Stability-axis derivatives\.\.\.'.*ST",
            ),
        )
        for name, call, pattern in cases:
            with self.subTest(name), self.assertRaisesRegex(ValueError, pattern):
                call()

    def test_validity_warnings(self):
        cases = (
            (AVL, "Mach  =     0.150", "Mach  =     0.450", "Mach 0.45 is above 0.3"),
            (AVL, "Alpha =   2.00000", "Alpha =  12.00000", "Alpha 12° is beyond ±10°"),
            (
                VSP,
                "Beta_                   0.0000000",
                "Beta_                  -8.0000000",
                "Beta -8° is beyond ±5°",
            ),
            (
                AVL,
                "Xnp =   0.840000",
                "Xnp =   0.900000",
                "Line 64: the reported neutral point 0.9 differs",
            ),
        )
        for path, old, new, warning in cases:
            with self.subTest(warning):
                warnings = read(path, old, new).warnings
                self.assertEqual(len(warnings), 1)
                self.assertTrue(warnings[0].startswith(warning), warnings)
        doubled = VSP.read_text(encoding="ascii") * 2
        self.assertIn("holds 2 cases", si.read_stability(doubled.encode(), VSP.name).warnings[0])
        doubled = AVL.read_text(encoding="ascii") * 2
        self.assertIn(
            "holds 2 AVL outputs", si.read_stability(doubled.encode(), AVL.name).warnings[0]
        )

    def test_reference_warnings_compare_with_the_synthetic_wing_in_metres(self):
        self.assertEqual(si.reference_warnings(read(AVL), "m"), ())
        self.assertEqual(si.reference_warnings(read(VSP), "ft"), ())
        for result, unit in ((read(AVL), "ft"), (read(VSP), "m")):
            warnings = si.reference_warnings(result, unit)
            self.assertEqual([w.split(" ", 2)[1] for w in warnings], ["area", "chord", "span"])
        chord = si.reference_warnings(replace(read(AVL), reference_chord=2.9), "m")
        self.assertEqual(
            chord,
            (
                "Reference chord 2.9 m differs from the synthetic wing's mean aerodynamic chord "
                "2.612 m by 11 %, more than 5 %.",
            ),
        )


# Synthetic excerpts from XFLR5 OnExportCurWOpp and flow5 PlaneOpp::exportMainDataToString.
XFLR5_OPPOINT = b"xflr5 v6.10.04\n\nTrainer\nT7\nQInf  =  24 m/s\nXNP   =  0.000000\n"
FLOW5_HEADERS = ("CP.x(m)", "CP.y(m)", "CP.z(m)", "NP.x(m)")


class UnsupportedOperatingPointTests(unittest.TestCase):
    def test_text_and_csv_operating_points_get_specific_refusals(self):
        for tool, name, raw in (
            ("XFLR5", "trainer.txt", XFLR5_OPPOINT),
            ("XFLR5", "trainer.csv", XFLR5_OPPOINT.replace(b"XNP   =  ", b"XNP=, ")),
            *(
                (
                    "flow5",
                    "trainer.data",
                    (
                        "Trainer\nT7\n\n" + sep.join(FLOW5_HEADERS) + sep.strip() + "\n0 0 0 0\n"
                    ).encode(),
                )
                for sep in ("  ", ", ", "; ", "\t")
            ),
        ):
            for reader in (si.results, si.read_stability):
                with self.subTest(tool=tool, reader=reader.__name__, raw=raw):
                    with self.assertRaises(ValueError) as raised:
                        reader(raw, name)
                    message = str(raised.exception)
                    for part in (
                        name,
                        tool,
                        "operating-point export",
                        "reference area",
                        "chord",
                        "span",
                        "pitching-moment reference",
                        "Mach",
                        "AVL",
                        "VSPAERO",
                    ):
                        self.assertIn(part, message)

    def test_foil_polar_and_unlabelled_single_neutral_point_stay_unknown(self):
        for raw in (
            b"xflr5 v6.10.04\nalpha CL CD Cm\n",
            b"flow5 v7.59\nalpha CL CD Cm\n",
            b"XNP = 0.2\n",
            b"NP.x(m)\n",
        ):
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(ValueError, "unknown format"):
                    si.read_stability(raw, "not-a-stability-result.txt")


class SeveralResultsTests(unittest.TestCase):
    """A file that holds several results: AVL outputs appended by ST, or VSPAERO cases (roadmap 4.3)."""

    def test_results_describe_each_result_and_the_line_it_starts_on(self):
        self.assertEqual(
            si.results(avl_runs((), CLIMB, DASH), "runs.st"),
            (
                "Result 1 of 3, run case 'cruise', Mach 0.15, alpha 2°, beta 0°, CL 0.27712, from line 2",
                "Result 2 of 3, run case 'climb', Mach 0.15, alpha 4°, beta 0°, CL 0.415, from line 68",
                "Result 3 of 3, run case 'dash', Mach 0.25, alpha 1°, beta 0°, CL 0.2, from line 134",
            ),
        )
        self.assertEqual(
            si.results(vsp_cases((), ALPHA_4), "cases.stab"),
            (
                "Result 1 of 2, run case 'cases', Mach 0.15, alpha 2°, beta 0°, CL 0.2725, from line 3",
                "Result 2 of 2, run case 'cases', Mach 0.15, alpha 4°, beta 0°, CL 0.4185, from line 61",
            ),
        )
        self.assertEqual(
            si.results(AVL.read_bytes(), AVL.name),
            (
                "Result 1 of 1, run case 'cruise', Mach 0.15, alpha 2°, beta 0°, CL 0.27712, from line 2",
            ),
        )
        with self.assertRaisesRegex(ValueError, r"polar\.csv: unknown format"):
            si.results(b"alpha,cl\n2,0.3\n", "polar.csv")

    def test_choosing_result_2_gives_its_values_and_the_file_hash(self):
        held = {
            "runs.st": "3 AVL outputs",
            "cases.stab": "3 cases, one for each Mach number, angle of attack and sideslip",
        }
        for raw, name, alone in (
            (avl_runs((), CLIMB, DASH), "runs.st", avl_runs(CLIMB)),
            (vsp_cases((), ALPHA_4, MACH_25), "cases.stab", vsp_cases(ALPHA_4)),
        ):
            with self.subTest(name):
                chosen = si.read_stability(raw, name, 1)
                description = si.results(raw, name)[1]
                self.assertEqual(
                    chosen,
                    replace(
                        si.read_stability(alone, name),
                        result_number=2,
                        source_sha256=hashlib.sha256(raw).hexdigest(),
                        warnings=(f"The file holds {held[name]}; Studio read r{description[1:]}.",),
                    ),
                )
                self.assertEqual((chosen.alpha_deg, chosen.result_number), (4.0, 2))
                self.assertIn("read result 2 of 3, run case ", chosen.warnings[0])
                first = si.read_stability(
                    raw, name
                )  # a caller that passes no index reads the first, as before
                self.assertEqual(
                    (first, first.result_number, first.alpha_deg),
                    (si.read_stability(raw, name, 0), 1, 2),
                )
                self.assertIn("read result 1 of 3", first.warnings[0])
        self.assertEqual(
            si.read_stability(AVL.read_bytes(), AVL.name, 0).result_number, 0
        )  # one result: no number
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "runs.st"
            path.write_bytes(avl_runs((), CLIMB))
            self.assertEqual(
                si.read_file(path, 1), si.read_stability(path.read_bytes(), path.name, 1)
            )
            self.assertEqual(si.read_file(path), si.read_stability(path.read_bytes(), path.name))

    def test_a_malformed_result_refuses_only_when_chosen(self):
        raw = avl_runs((), CLIMB, (("CLa =   4.205000", "CLa =***********"),))
        listed = si.results(raw, "runs.st")
        self.assertEqual(
            listed[2],
            "Result 3 of 3, from line 134: unreadable. runs.st, line 170: 'CLa =' is not a "
            "number ('***********').",
        )
        self.assertTrue(listed[1].startswith("Result 2 of 3, run case 'climb'"))
        self.assertEqual(si.read_stability(raw, "runs.st", 1).run_case, "climb")
        with self.assertRaisesRegex(ValueError, r"^runs\.st, line 170: 'CLa =' is not a number"):
            si.read_stability(raw, "runs.st", 2)
        for index in (3, -1):
            with self.assertRaisesRegex(
                ValueError, r"^runs\.st holds 3 results; there is no result "
            ):
                si.read_stability(raw, "runs.st", index)
        cases = vsp_cases(
            (),
            (("AoA_                    2.0000000 deg", "AoA_                    2.0000000 rad"),),
        )
        self.assertEqual(
            si.results(cases, "cases.stab")[1],
            "Result 2 of 2, from line 61: unreadable. cases.stab, line 71: AoA_ is not in degrees.",
        )
        self.assertEqual(si.read_stability(cases, "cases.stab").alpha_deg, 2.0)
        with self.assertRaisesRegex(ValueError, r"line 71: AoA_ is not in degrees"):
            si.read_stability(cases, "cases.stab", 1)


class ConversionTests(unittest.TestCase):
    def test_unit_and_origin_offset_give_studio_stations(self):
        self.assertAlmostEqual(si.to_station(0.84, "m", 2.74), 3.58, places=12)
        self.assertAlmostEqual(si.to_station(11.7782153, "ft", 0.0), 3.59, places=7)
        self.assertAlmostEqual(si.to_station(100, "in", 0.5), 3.04, places=12)
        self.assertAlmostEqual(si.to_station(84, "cm", 2.74), 3.58, places=12)
        self.assertAlmostEqual(si.to_station(840, "mm", 2.74), 3.58, places=12)
        self.assertEqual(si.UNITS, {"m": 1.0, "cm": 0.01, "mm": 0.001, "in": 0.0254, "ft": 0.3048})

    def test_record_round_trips_and_is_checked(self):
        record = si.record(read(AVL), "m", 2.74, " 3.40 ")
        imported = si.from_record(json.loads(json.dumps(record)))
        self.assertAlmostEqual(imported.station_m, 3.58, places=12)
        self.assertEqual((imported.result.tool_version, imported.result.length_unit), ("3.40", "m"))
        self.assertEqual(imported.source(), "AVL 3.40, run 'cruise', Xnp 0.84 m")
        self.assertEqual(
            si.from_record(record).result, replace(read(AVL), tool_version="3.40", length_unit="m")
        )
        bad = (
            (("length_unit", "furlong"), r"length unit"),
            (("origin_station_m", math.inf), r"finite"),
            (("origin_station_m", 20.0), r"outside the 8 m airframe"),
            (("cl_alpha_per_rad", 0.0), r"positive"),
            (("source_sha256", "abc"), r"SHA-256"),
            (("tool", "XFOIL"), r"tool"),
            (("colour", "red"), r"unknown"),
            (("warnings", "none"), r"warnings"),
            (("title", "a\x00b"), r"control"),
        )
        for (key, value), pattern in bad:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, pattern):
                si.from_record({**record, key: value})
        with self.assertRaisesRegex(ValueError, r"missing field 'mach'"):
            si.from_record({key: value for key, value in record.items() if key != "mach"})


# Fingerprints and saved-file SHA-256 prefixes recorded before the imported neutral point existed.
EXAMPLE_HASHES = {
    "battery-temperature-bench.json": ("679d4e1a18", "2e026f76ea93223b"),
    "cg-loading-bench.json": ("6c6e68e346", "e130be2d3ee110aa"),
    "instrumentation-bench.json": ("39bbb5980d", "eb5fe20fb2f0d85e"),
    "survey-generator-outage.json": ("6621d00fe4", "4ae1b0dbdfa7a094"),
    "survey-nominal.json": ("8c6f028a2c", "ece62945425fd16b"),
    "two-bus-survey.json": ("4570da4983", "31a83c2f558239e4"),
}


class ProjectFileTests(unittest.TestCase):
    def saved(self, project):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "saved.json"
            model.save_project(project, target)
            return target.read_bytes(), model.load_project(target)

    def test_projects_without_the_field_save_and_hash_as_before(self):
        for name, (fingerprint, saved) in EXAMPLE_HASHES.items():
            with self.subTest(name):
                project = model.load_project(ROOT / "examples" / name)
                self.assertIsNone(project.imported_neutral_point)
                raw, again = self.saved(project)
                self.assertEqual(model.project_fingerprint(project), fingerprint)
                self.assertEqual(hashlib.sha256(raw).hexdigest()[:16], saved)
                self.assertNotIn(b"imported_neutral_point", raw)
                self.assertEqual(again, project)
        self.assertEqual(
            self.saved(model.load_project(ROOT / "examples" / "two-bus-survey.json"))[0],
            (ROOT / "examples" / "two-bus-survey.json").read_bytes(),
        )

    def test_the_import_saves_as_schema_4_and_round_trips(self):
        project = model.load_project(ROOT / "examples" / "cg-loading-bench.json")
        plain_inputs = model.model_inputs(project)
        project.imported_neutral_point = si.record(read(VSP), "ft", 0.0, "7.2.2")
        data = model.project_data(project)
        self.assertEqual(
            (data["schema_version"], model.SCHEMA_VERSION, model.SOLVER_VERSION), (4, 5, 3)
        )
        self.assertEqual(list(data)[-1], "imported_neutral_point")
        raw, again = self.saved(project)
        self.assertEqual(again, project)
        self.assertEqual(json.loads(raw)["imported_neutral_point"]["length_unit"], "ft")
        self.assertNotEqual(
            model.project_fingerprint(project), EXAMPLE_HASHES["cg-loading-bench.json"][0]
        )
        self.assertEqual(model.model_inputs(project), plain_inputs)  # simulate() never sees it
        self.assertIsNone(model.legacy_project_data(project))
        older = {**data, "schema_version": 3}
        with self.assertRaisesRegex(
            ValueError, r"'imported_neutral_point' is not available in schema 3"
        ):
            model.project_from_data(older)
        broken = json.loads(json.dumps(data))
        broken["imported_neutral_point"]["length_unit"] = "furlong"
        with self.assertRaisesRegex(ValueError, r"Imported neutral point: .*length unit"):
            model.project_from_data(broken)
        project.imported_neutral_point = None
        self.assertEqual(
            model.project_fingerprint(project), EXAMPLE_HASHES["cg-loading-bench.json"][0]
        )

    def test_a_saved_schema_4_project_keeps_its_bytes(self):
        # cg-loading-bench.json with each sample's neutral point: unit, origin, version, fingerprint and the saved
        # file's SHA-256, recorded before a result could be chosen from a file that holds several.
        saves = (
            (
                AVL,
                "m",
                2.74,
                "3.40",
                "b28edae0c0",
                "d635caba87b114bd89430ae026590581f07b4984792cfe36420b4997809e1e50",
            ),
            (
                VSP,
                "ft",
                0.0,
                "7.2.2",
                "328cf4c4da",
                "370be318078abb3293df5c8ed7639fabd140444f468742e16f33ae8875fd26a1",
            ),
        )
        for path, unit, origin, version, fingerprint, digest in saves:
            with self.subTest(path.name):
                project = model.load_project(ROOT / "examples" / "cg-loading-bench.json")
                # The reference hashes were made from LF input; Windows checkouts can use CRLF.
                project.imported_neutral_point = si.record(read(path), unit, origin, version)
                raw, again = self.saved(project)
                self.assertEqual(
                    (model.project_fingerprint(project), hashlib.sha256(raw).hexdigest()),
                    (fingerprint, digest),
                )
                self.assertNotIn(b"result_number", raw)
                self.assertEqual(
                    self.saved(again)[0], raw
                )  # reopened and saved again, byte for byte

    def test_a_chosen_result_saves_its_number_and_round_trips(self):
        raw = avl_runs((), CLIMB, DASH)
        chosen = si.read_stability(raw, "runs.st", 1)
        project = model.load_project(ROOT / "examples" / "cg-loading-bench.json")
        project.imported_neutral_point = si.record(chosen, "m", 2.74, "3.40")
        saved, again = self.saved(project)
        self.assertEqual(again, project)
        self.assertEqual(json.loads(saved)["schema_version"], 4)
        self.assertEqual(json.loads(saved)["imported_neutral_point"]["result_number"], 2)
        imported = si.project_import(again)
        self.assertEqual(imported.result, replace(chosen, tool_version="3.40", length_unit="m"))
        self.assertEqual(imported.source(), "AVL 3.40, result 2, run 'climb', Xnp 0.84 m")
        self.assertIn("Studio read result 2 of 3, run case 'climb'", imported.result.warnings[0])
        for value in (0, -1, 1.5, True, "2", None):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ValueError, r"'result_number' must be a whole"),
            ):
                si.from_record({**project.imported_neutral_point, "result_number": value})


class ConfigurationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def editor(self):
        editor = Editor()
        self.addCleanup(editor.deleteLater)
        editor.bind(model.Project("Static margin", []))
        return editor

    def test_old_static_margin_values_are_unchanged(self):
        editor = self.editor()
        self.assertEqual(
            editor.static_margin.text(), "Static margin +17.8 % MAC · neutral point 3.615 m"
        )
        self.assertTrue(editor.use_lattice.isHidden())
        lattice = stability.airframe().neutral_point_m
        for cg, shown in ((2.85, 29.3), (3.15, 17.8), (3.45, 6.3)):
            self.assertEqual(round(100 * stability.static_margin(cg), 1), shown)
            self.assertEqual(stability.static_margin(cg, lattice), stability.static_margin(cg))

    def test_import_shows_both_neutral_points_and_reverts_to_the_lattice(self):
        editor = self.editor()
        changes = []
        editor.changed.connect(lambda: changes.append(True))

        def accept(dialog):
            dialog.version.setText("3.40")
            dialog.offset.setValue(2.74)
            return QDialog.DialogCode.Accepted

        with (
            patch("aerostudio.editor.QFileDialog.getOpenFileName", return_value=(str(AVL), "")),
            patch.object(NeutralPointDialog, "exec", accept),
        ):
            editor.import_button.click()
        self.assertEqual(changes, [True])
        self.assertEqual(
            editor.static_margin.text(),
            "Static margin +16.5 % MAC from the imported neutral point · imported 3.580 m "
            "(AVL 3.40, run 'cruise', Xnp 0.84 m) · Studio lattice 3.615 m",
        )
        self.assertAlmostEqual(editor.cg_envelope.neutral_point_m, 3.58, places=12)
        self.assertIn(editor.static_margin.text(), editor.cg_envelope.accessibleDescription())
        self.assertFalse(editor.use_lattice.isHidden())
        self.assertEqual(editor.project.imported_neutral_point["source_name"], AVL.name)

        editor.use_lattice.click()
        self.assertEqual(changes, [True, True])
        self.assertIsNone(editor.project.imported_neutral_point)
        self.assertEqual(
            editor.static_margin.text(), "Static margin +17.8 % MAC · neutral point 3.615 m"
        )
        self.assertTrue(editor.use_lattice.isHidden())

    def test_a_refused_file_leaves_the_project_unchanged(self):
        editor = self.editor()
        with tempfile.TemporaryDirectory() as directory:
            junk = Path(directory) / "polar.csv"
            junk.write_text("alpha,cl\n", encoding="ascii")
            with (
                patch(
                    "aerostudio.editor.QFileDialog.getOpenFileName", return_value=(str(junk), "")
                ),
                patch("aerostudio.editor.QMessageBox.warning") as warning,
            ):
                editor.import_neutral_point()
        self.assertIn("unknown format", warning.call_args.args[2])
        self.assertIsNone(editor.project.imported_neutral_point)

    def test_operating_point_refusal_preserves_the_active_neutral_point(self):
        editor = self.editor()
        editor.project.imported_neutral_point = si.record(
            si.read_file(AVL), "m", 2.74, tool_version="3.40"
        )
        editor.refresh()
        old = editor.project.imported_neutral_point.copy()
        changes = []
        editor.changed.connect(lambda: changes.append(True))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trainer.txt"
            path.write_bytes(XFLR5_OPPOINT)
            with (
                patch("aerostudio.editor.QMessageBox.warning") as warning,
                patch("aerostudio.editor.NeutralPointDialog") as dialog,
            ):
                editor.import_neutral_point(path)
        self.assertIn("XFLR5 operating-point export", warning.call_args.args[2])
        dialog.assert_not_called()
        self.assertEqual(editor.project.imported_neutral_point, old)
        self.assertEqual(changes, [])

    def test_a_file_with_several_results_asks_which_to_use(self):
        editor = self.editor()
        changes, shown = [], []
        editor.changed.connect(lambda: changes.append(True))

        def accept(dialog):
            shown.append((dialog.summary.text(), dialog.evidence.text()))
            dialog.offset.setValue(2.74)
            return QDialog.DialogCode.Accepted

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "runs.st"
            path.write_bytes(avl_runs((), CLIMB, DASH))
            with (
                patch("aerostudio.editor.QInputDialog.getItem", return_value=("", False)) as ask,
                patch.object(NeutralPointDialog, "exec", accept),
            ):
                editor.import_neutral_point(str(path))  # Cancel changes nothing
            self.assertEqual(ask.call_args.args[3], list(si.results(path.read_bytes(), "runs.st")))
            self.assertIn("runs.st holds 3 results", ask.call_args.args[2])
            self.assertEqual(
                (shown, changes, editor.project.imported_neutral_point), ([], [], None)
            )
            with (
                patch(
                    "aerostudio.editor.QInputDialog.getItem",
                    side_effect=lambda *args: (args[3][1], True),
                ),
                patch.object(NeutralPointDialog, "exec", accept),
            ):
                editor.import_neutral_point(str(path))
        self.assertEqual(changes, [True])
        self.assertIn(
            "Warning: The file holds 3 AVL outputs; Studio read result 2 of 3, run case 'climb'",
            shown[0][0],
        )
        self.assertIn("File runs.st, result 2 · SHA-256", shown[0][1])
        record = editor.project.imported_neutral_point
        self.assertEqual(
            (record["result_number"], record["run_case"], record["alpha_deg"]), (2, "climb", 4.0)
        )
        self.assertIn("(AVL, result 2, run 'climb', Xnp 0.84 m)", editor.static_margin.text())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            model.save_project(editor.project, path)
            reopened = model.load_project(path)
            editor.bind(reopened)
            self.assertEqual(editor.project.imported_neutral_point, record)
            self.assertIn("result 2, run 'climb'", editor.static_margin.text())
        with (
            patch("aerostudio.editor.QInputDialog.getItem") as ask,
            patch.object(NeutralPointDialog, "exec", accept),
        ):
            editor.import_neutral_point(str(AVL))  # one result: straight to the dialog, as before
        ask.assert_not_called()
        self.assertNotIn("result_number", editor.project.imported_neutral_point)
        self.assertEqual(changes, [True, True])

    def test_dialog_shows_xref_converts_and_refuses_stations_outside_the_airframe(self):
        dialog = NeutralPointDialog(read(AVL))
        self.addCleanup(dialog.deleteLater)
        ok = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.assertIn("Neutral point Xnp 0.84, reported by AVL", dialog.summary.text())
        self.assertIn("AVL Xref 0.41", dialog.evidence.text())
        self.assertIn("The file does not state the AVL version", dialog.summary.text())
        self.assertEqual(dialog.unit.currentText(), "m")
        dialog.offset.setValue(2.74)
        self.assertIn("Xnp 0.84 m → 3.580 m aft of the nose", dialog.preview.text())
        self.assertIn("Xref 0.41 m → 3.150 m", dialog.preview.text())
        self.assertTrue(ok.isEnabled())
        dialog.unit.setCurrentText("ft")
        self.assertIn("Reference chord", dialog.preview.text())
        dialog.unit.setCurrentText("m")
        dialog.offset.setValue(30.0)
        self.assertFalse(ok.isEnabled())
        self.assertIn("outside the 8 m airframe", dialog.preview.text())


class ExploreModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def texts(self, project):
        dialog = ModelInspector(project, mode="balance")
        self.addCleanup(dialog.deleteLater)
        texts = []
        for depth in range(3):
            dialog.depth_tabs.setCurrentIndex(depth)
            texts.append(dialog.browser.toPlainText())
        return texts

    def test_mass_and_balance_names_the_neutral_point_source(self):
        overview, engineering, equations = self.texts(model.Project("Lattice", []))
        self.assertIn("3.615 m aft of the nose, from Studio's vortex lattice", overview)
        self.assertIn("Studio vortex lattice", engineering)
        project = model.Project("Imported", [])
        project.imported_neutral_point = si.record(read(AVL), "m", 2.74, "3.40")
        overview, engineering, equations = self.texts(project)
        self.assertIn("16.5 % MAC", overview)
        self.assertIn("3.58 m aft of the nose, imported from AVL 3.40, run 'cruise'", overview)
        self.assertIn("Studio's own vortex lattice puts it at 3.615 m", overview)
        for text in (
            "Imported: AVL 3.40, run 'cruise', Xnp 0.84 m",
            "avl-synthetic-airframe.st",
            "Studio lattice neutral point",
            "reported by AVL",
        ):
            self.assertIn(text, engineering)
        self.assertIn("xNP = xorigin + Xnp × u = 2.74 m + 0.84 × 1 m = 3.58 m", equations)
        self.assertIn("SM = (xNP − xCG) / c̄ = (3.58 − 3.15) m / 2.612 m = 16.5 % MAC", equations)


if __name__ == "__main__":
    unittest.main()
