import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from aerostudio import model, sysml_export


ROOT = Path(__file__).resolve().parents[1]


class SysMLExportTests(unittest.TestCase):
    def test_project_and_configuration_evidence_are_preserved(self):
        project = model.default_project()
        part = project.components[0]
        part.mass_kg = 123
        part.override_note = "Bench scale"
        part.enabled = False
        text = sysml_export.render(project)
        self.assertEqual(text, sysml_export.render(project))
        self.assertIn(model.project_fingerprint(project), text)
        self.assertIn("part equipment_001 {", text)
        self.assertIn("attribute enabled : Boolean = false;", text)
        self.assertIn("attribute mass_kg : Real = 123.0 {", text)
        self.assertIn('attribute unitSymbol : String = "kg";', text)
        self.assertIn('attribute installedBasis : String = "project override";', text)
        self.assertIn('attribute overrideNote : String = "Bench scale";', text)

    def test_names_are_string_literals_and_duplicate_labels_are_allowed(self):
        project = model.default_project()
        project.name = 'Kid\'s "Lab" \\ */ { 東京 }'
        project.components[0].label = project.components[1].label = project.name
        text = sysml_export.render(project)
        self.assertEqual(text.count('Kid\'s \\"Lab\\" \\\\ */ { 東京 }'), 3)
        self.assertIn("part equipment_001 {", text)
        self.assertIn("part equipment_002 {", text)

    def test_cli_exports_old_schema_and_protects_existing_output_on_invalid_input(self):
        source = ROOT / "examples" / "survey-generator-outage.json"
        with tempfile.TemporaryDirectory() as raw:
            target = Path(raw) / "snapshot.sysml"
            command = [sys.executable, "-m", "aerostudio.sysml_export"]
            done = subprocess.run(
                [*command, str(source), str(target)], cwd=ROOT, capture_output=True, timeout=20
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            expected = sysml_export.render(model.load_project(source)).encode("utf-8")
            self.assertEqual(target.read_bytes(), expected)
            bad = Path(raw) / "bad.json"
            bad.write_text("{", encoding="utf-8")
            refused = subprocess.run(
                [*command, str(bad), str(target)], cwd=ROOT, capture_output=True, timeout=20
            )
            self.assertEqual(refused.returncode, 2)
            self.assertNotIn(b"Traceback", refused.stderr)
            self.assertEqual(target.read_bytes(), expected)

    def test_project_cannot_be_its_own_output(self):
        project = model.default_project()
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "project.json"
            model.save_project(project, path)
            original = path.read_bytes()
            with self.assertRaisesRegex(ValueError, "different from the source"):
                sysml_export.export(path, path)
            self.assertEqual(path.read_bytes(), original)

    @unittest.skipUnless(os.environ.get("AEROSTUDIO_SYSML_VALIDATOR"), "OpenSysML not configured")
    def test_open_sysml_strict_validation(self):
        legacy = model.load_project(ROOT / "examples" / "survey-generator-outage.json")
        escaped = model.default_project()
        escaped.name = 'Kid\'s "Lab" \\ */ { 東京 }'
        escaped.components[0].label = escaped.name
        escaped.components[0].override_note = escaped.name
        escaped.components[0].mass_kg = 1e-8
        escaped.scenario.ambient_c = -18.5
        for project in (legacy, escaped, model.Project("Empty bench")):
            with self.subTest(project=project.name), tempfile.TemporaryDirectory() as raw:
                path = Path(raw) / "snapshot.sysml"
                path.write_bytes(sysml_export.render(project).encode("utf-8"))
                verified = subprocess.run(
                    [
                        os.environ["AEROSTUDIO_SYSML_VALIDATOR"],
                        "-no-record-cache",
                        "-strict",
                        "-validate",
                        str(path),
                    ],
                    capture_output=True,
                    timeout=30,
                    encoding="utf-8",
                )
                self.assertEqual(verified.returncode, 0, verified.stdout + verified.stderr)
