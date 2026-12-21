"""Exercise the interchange commands and their failure behaviour without external tools."""

import io
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
import warnings
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aerostudio import fmi_export, jsbsim_export, sysml_export


def command(module, *args):
    """Run the actual module entry point with normal process arguments and captured text."""
    out, err = io.StringIO(), io.StringIO()
    with (
        patch.object(sys, "argv", [module, *map(str, args)]),
        redirect_stdout(out),
        redirect_stderr(err),
        warnings.catch_warnings(),
    ):
        warnings.filterwarnings(
            "ignore", message=r".*found in sys.modules after import.*", category=RuntimeWarning
        )
        try:
            runpy.run_module("aerostudio." + module, run_name="__main__")
        except SystemExit as exc:
            return exc.code, out.getvalue(), err.getvalue()
    return 0, out.getvalue(), err.getvalue()


class InterchangeCommands(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_sysml_cli_and_invalid_project_preserve_source(self):
        project = Path(__file__).resolve().parents[1] / "examples" / "survey-generator-outage.json"
        source = self.root / "source.json"
        source.write_bytes(project.read_bytes())
        target = self.root / "snapshot.sysml"
        self.assertEqual(command("sysml_export", source, target), (0, "", ""))
        self.assertIn("part equipment_001", target.read_text(encoding="utf-8"))
        self.assertEqual(command("sysml_export", source, source)[0], 2)
        self.assertEqual(source.read_bytes(), project.read_bytes())
        original = target.read_bytes()
        with patch.object(sysml_export.model, "load_project", side_effect=OverflowError):
            with self.assertRaisesRegex(ValueError, "field type"):
                sysml_export.export(source, target)
        self.assertEqual(target.read_bytes(), original)

    def test_fmi_prerequisites_and_compiler_errors_do_not_replace_an_existing_archive(self):
        target = self.root / "bench.fmu"
        target.write_bytes(b"previous")
        with patch.object(sys, "platform", "linux"):
            with self.assertRaisesRegex(ValueError, "Windows"):
                fmi_export.export(target, headers=self.root)
        with (
            patch.object(sys, "platform", "win32"),
            patch("platform.machine", return_value="AMD64"),
        ):
            with self.assertRaisesRegex(ValueError, "ending in"):
                fmi_export.export(target.with_suffix(".xml"), headers=self.root)
            code, _, err = command("fmi_export", target, "--headers", self.root)
            self.assertEqual(code, 2)
            self.assertIn("official FMI", err)
            for name in ("fmi2Functions.h", "fmi2FunctionTypes.h", "fmi2TypesPlatform.h"):
                (self.root / name).touch()
            with patch.object(
                subprocess,
                "run",
                return_value=subprocess.CompletedProcess([], 1, stderr="missing symbol"),
            ):
                with self.assertRaisesRegex(ValueError, "missing symbol"):
                    fmi_export.export(target, headers=self.root)
            self.assertEqual(target.read_bytes(), b"previous")

    def test_fmi_command_passes_generated_constants_and_packages_the_compiler_output(self):
        for name in ("fmi2Functions.h", "fmi2FunctionTypes.h", "fmi2TypesPlatform.h"):
            (self.root / name).touch()

        def compile_fixture(args, **kwargs):
            self.assertEqual(args[0], "test-cc")
            self.assertIn(str(self.root.resolve()), args)
            output = Path(args[args.index("-o") + 1])
            constants = (output.parent / "bench.h").read_text(encoding="ascii")
            self.assertIn("#define INSTANCE_GUID", constants)
            self.assertIn("#define SOURCE_V ", constants)
            output.write_bytes(b"compiled fixture")
            return subprocess.CompletedProcess(args, 0)

        target = self.root / "bench.fmu"
        with (
            patch.object(sys, "platform", "win32"),
            patch("platform.machine", return_value="AMD64"),
            patch.object(subprocess, "run", side_effect=compile_fixture),
        ):
            self.assertEqual(
                command("fmi_export", target, "--headers", self.root, "--compiler", "test-cc"),
                (0, "", ""),
            )
        with zipfile.ZipFile(target) as archive:
            self.assertEqual(archive.read(fmi_export.binary_member()), b"compiled fixture")
            self.assertEqual(
                json.loads(archive.read("resources/evidence.json"))["profile_sha256"],
                fmi_export.fingerprint(),
            )

    def test_export_checks_aircraft_structure_before_claiming_provenance(self):
        path = "aircraft/c172p/c172p.xml"
        source = jsbsim_export._read_model_data("c172p")[path]
        for old, new, message in (
            (b'name="Baggage"', b'name="Cargo"', "station"),
            (b'name="Baggage">', b'name="Baggage" >', "weight"),
            (b"<aerodynamics>", b"<aerodynamics >", "identified"),
        ):
            with (
                self.subTest(message=message),
                patch.object(
                    jsbsim_export, "_read_model_data", return_value={path: source.replace(old, new)}
                ),
            ):
                with self.assertRaisesRegex(ValueError, message):
                    jsbsim_export.aircraft_zip("c172p", 2)
        from xml.etree import ElementTree

        for xml, message in (
            ("<aircraft/>", "section"),
            ("<aircraft><aerodynamics/></aircraft>", "functions"),
        ):
            with self.assertRaisesRegex(ValueError, message):
                jsbsim_export._aerodynamics(ElementTree.fromstring(xml))
        with (
            patch.dict(sys.modules, {"jsbsim": None}),
            self.assertRaisesRegex(RuntimeError, "JSBSim dependency"),
        ):
            jsbsim_export.aircraft_zip("c172p", 0)
