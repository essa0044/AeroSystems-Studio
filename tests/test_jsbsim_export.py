import hashlib
import io
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from math import isfinite
from pathlib import Path
from unittest.mock import patch

import jsbsim

from aerostudio import jsbsim_export as export
from aerostudio.flight import KG_PER_LB, TRAINERS


class TrainerExportTests(unittest.TestCase):
    def test_deterministic_zip_and_source_for_each_aerodynamic_expression(self):
        for model in TRAINERS:
            with self.subTest(model=model):
                payload = 42.2 if model == "c172p" else 0
                data = export.aircraft_zip(model, payload)
                self.assertEqual(export.aircraft_zip(model, payload), data)
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    evidence = json.loads(archive.read("provenance.json"))
                    path = evidence["aircraft_xml"]
                    exported_xml = archive.read(path)
                    source = (Path(jsbsim.__file__).resolve().parent / path).read_bytes()
                    self.assertIn(b"provenance.json", exported_xml)
                    self.assertEqual(evidence["aerodynamic_source"], TRAINERS[model].source)
                    self.assertEqual(
                        evidence["upstream_aircraft_sha256"], hashlib.sha256(source).hexdigest()
                    )
                    original = ET.fromstring(source)
                    written = ET.fromstring(exported_xml)
                    self.assertEqual(
                        ET.tostring(original.find("aerodynamics")),
                        ET.tostring(written.find("aerodynamics")),
                    )
                    expected = original.findall(".//aerodynamics//function[@name]")
                    ledger = evidence["aerodynamics"]
                    self.assertEqual(
                        {row["function"] for row in ledger}, {fn.get("name") for fn in expected}
                    )
                    self.assertEqual(len(ledger), len(expected))
                    for fn, row in zip(expected, ledger, strict=True):
                        canonical = ET.canonicalize(
                            ET.tostring(fn, encoding="unicode"), strip_text=True
                        )
                        self.assertEqual(
                            row["expression_sha256"], hashlib.sha256(canonical.encode()).hexdigest()
                        )
                        self.assertEqual(
                            len(row["lookup_table_sha256"]), len(fn.findall(".//table"))
                        )
                    self.assertEqual(evidence["loading"]["payload_kg"], payload)
                    self.assertTrue(
                        evidence["exported_files"]["LICENSE.txt"]["upstream"].endswith("/COPYING")
                    )
                    for name, metadata in evidence["exported_files"].items():
                        self.assertEqual(
                            metadata["sha256"], hashlib.sha256(archive.read(name)).hexdigest()
                        )
                        if name != path:
                            self.assertEqual(
                                archive.read(name),
                                (Path(jsbsim.__file__).resolve().parent / name).read_bytes(),
                            )

    def initialized(self, directory, model, runtime_payload=None):
        fdm = jsbsim.FGFDMExec(str(directory))
        fdm.set_debug_level(0)
        self.assertTrue(fdm.load_model(model))
        if runtime_payload is not None:
            fdm["inertia/pointmass-weight-lbs[4]"] = runtime_payload / KG_PER_LB
        fdm.disable_output()
        fdm.set_dt(1 / 60)
        profile = TRAINERS[model]
        for prop, value in {
            "h-sl-ft": profile.altitude_ft[2],
            "terrain-elevation-ft": 0,
            "lat-geod-deg": 37,
            "long-gc-deg": -120,
            "vc-kts": profile.airspeed_kcas[2],
            "psi-true-deg": 0,
            "gamma-deg": 0,
        }.items():
            fdm[f"ic/{prop}"] = value
        self.assertTrue(fdm.run_ic())
        fdm.get_propulsion().init_running(-1)
        fdm.do_trim(1)
        return fdm

    def test_clean_extraction_loads_and_matches_reference_mass_cg_inertia_and_cruise(self):
        inertia = (
            "weight-lbs",
            "cg-x-in",
            "cg-y-in",
            "cg-z-in",
            "ixx-slugs_ft2",
            "iyy-slugs_ft2",
            "izz-slugs_ft2",
            "ixy-slugs_ft2",
            "ixz-slugs_ft2",
            "iyz-slugs_ft2",
        )
        reference = Path(jsbsim.__file__).resolve().parent
        for model, payload in (("c172p", 0), ("c172p", 42.2), ("J3Cub", 0)):
            with (
                self.subTest(model=model, payload=payload),
                tempfile.TemporaryDirectory() as folder,
            ):
                with zipfile.ZipFile(io.BytesIO(export.aircraft_zip(model, payload))) as archive:
                    archive.extractall(folder)
                exported = self.initialized(folder, model)
                original = self.initialized(
                    reference, model, runtime_payload=payload if model == "c172p" else None
                )
                try:
                    for prop in inertia:
                        value = exported[f"inertia/{prop}"]
                        self.assertTrue(isfinite(value), prop)
                        self.assertAlmostEqual(
                            value, original[f"inertia/{prop}"], places=8, msg=prop
                        )
                    for _ in range(120):
                        self.assertTrue(exported.run())
                        self.assertTrue(original.run())
                    for prop in (
                        "position/h-sl-ft",
                        "velocities/vc-kts",
                        "attitude/theta-deg",
                        "attitude/phi-deg",
                    ):
                        self.assertAlmostEqual(exported[prop], original[prop], places=7, msg=prop)
                finally:
                    # Drop both FDM objects before a Windows temporary directory is removed.
                    del exported, original

    def test_refusals_do_not_replace_existing_file(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "trainer.zip"
            target.write_bytes(b"previous")
            cases = (
                ("unsupported", 0),
                ("J3Cub", 1),
                ("c172p", -1),
                ("c172p", 55),
                ("c172p", float("nan")),
                ("c172p", "5"),
            )
            for model, payload in cases:
                with self.subTest(model=model, payload=payload), self.assertRaises(ValueError):
                    export.save_aircraft(target, model, payload)
            with (
                patch.object(jsbsim, "__version__", "invalid"),
                self.assertRaisesRegex(ValueError, "reviewed JSBSim"),
            ):
                export.save_aircraft(target, "c172p", 0)
            with patch.object(export, "_sha", return_value="not reviewed"):
                with self.assertRaisesRegex(ValueError, "differs from the reviewed version"):
                    export.save_aircraft(target, "c172p", 0)
            self.assertEqual(target.read_bytes(), b"previous")
            export.save_aircraft(target, "c172p", 54)
            self.assertTrue(zipfile.is_zipfile(target))
