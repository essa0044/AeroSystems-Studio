import os
import tempfile
import unittest
import zipfile
from dataclasses import asdict, replace
from pathlib import Path
from xml.etree import ElementTree as ET

from aerostudio import dc_feeder, fmi_export


class FeederFmiTests(unittest.TestCase):
    def test_description_declares_real_inputs_and_outputs_with_units(self):
        root = ET.fromstring(fmi_export.model_description())
        self.assertEqual(root.get("fmiVersion"), "2.0")
        self.assertIsNotNone(root.find("CoSimulation"))
        declared = {unit.get("name") for unit in root.findall("./UnitDefinitions/Unit")}
        for variable in root.findall("./ModelVariables/ScalarVariable"):
            self.assertIn(variable.find("Real").get("unit"), declared)
        self.assertEqual(len(root.findall("./ModelStructure/Outputs/Unknown")), 8)

    @unittest.skipUnless(os.environ.get("AEROSTUDIO_FMI_HEADERS"), "FMI SDK headers not configured")
    def test_fmpy_validates_and_runs_two_settings(self):
        from fmpy import extract, read_model_description, simulate_fmu
        from fmpy.fmi1 import FMICallException
        from fmpy.simulation import instantiate_fmu
        from fmpy.validation import validate_fmu

        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "feeder.fmu"
            fmi_export.export(path, headers=Path(os.environ["AEROSTUDIO_FMI_HEADERS"]))
            self.assertEqual(validate_fmu(path), [])
            with zipfile.ZipFile(path) as archive:
                self.assertIn(fmi_export.binary_member(), archive.namelist())
                self.assertIn(
                    fmi_export.fingerprint().encode(), archive.read("resources/evidence.json")
                )
            for source_v, load_w in ((12.0, 9.52), (9.0, 28.0)):
                with self.subTest(source_v=source_v, load_w=load_w):
                    case = replace(fmi_export.REFERENCE_CASE, source_v=source_v, load_w=load_w)
                    expected = asdict(dc_feeder.calculate_feeder(case))
                    result = simulate_fmu(
                        path,
                        start_values={"source_v": source_v, "load_w": load_w},
                        start_time=0,
                        stop_time=1,
                        output_interval=0.2,
                        output=list(expected),
                    )
                    for field, value in expected.items():
                        self.assertAlmostEqual(result[field][-1], value, places=11)
            instance = instantiate_fmu(
                extract(path, unzipdir=str(Path(raw) / "expanded")),
                read_model_description(path),
                "CoSimulation",
            )
            try:
                for reference, value in ((0, 7.99), (1, 30.01), (0, float("nan"))):
                    with self.assertRaises(FMICallException):
                        instance.setReal([reference], [value])
                    instance.reset()
            finally:
                instance.freeInstance()
