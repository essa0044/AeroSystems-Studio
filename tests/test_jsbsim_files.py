"""The files of the jsbsim package that the Windows package carries (aerostudio/jsbsim_files.py)."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aerostudio import jsbsim_files
from tests.test_packaging import package_smoke

# Between them: shared engines, engines and systems of their own, system files of JSBSim's
# systems/ folder, files split off the model, an autopilot named by file= and licence comments.
KEYS = ("737", "F450", "J3Cub", "Short_S23", "ZLT-NT", "ah1s", "c172p", "c310", "p51d")
NOTICES = Path(__file__).resolve().parent.parent / "docs" / "third-party-notices.md"


class JsbsimFilesTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def copy(self, key):
        """A package that holds only the files of one aircraft."""
        for name in jsbsim_files.needed(key):
            target = self.folder / "jsbsim" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(jsbsim_files.root() / name, target)

    def test_the_named_files_are_enough_to_load_each_aircraft(self):
        for key in KEYS:
            self.copy(key)
        self.assertEqual(package_smoke().aircraft_problems(self.folder, KEYS), [])

    def test_needed_follows_the_names_that_a_model_gives(self):
        self.assertEqual(
            jsbsim_files.needed("c172p"),
            ["aircraft/c172p/c172p.xml", "engine/eng_io320.xml", "engine/prop_75in2f.xml"],
        )
        self.assertLessEqual(
            {"aircraft/ah1s/Engines/ah1s_rotor.xml", "systems/rpm_governor.xml"},
            set(jsbsim_files.needed("ah1s")),
        )
        self.assertIn("aircraft/c310/c310ap.xml", jsbsim_files.needed("c310"))

    def test_a_file_that_a_model_names_and_nobody_has_is_an_error(self):
        home = self.folder / "aircraft" / "x"
        home.mkdir(parents=True)
        (home / "x.xml").write_text('<fdm_config><system file="gone"/></fdm_config>')
        with mock.patch.object(jsbsim_files, "root", return_value=self.folder):
            with self.assertRaisesRegex(FileNotFoundError, "gone.xml"):
                jsbsim_files.needed("x")

    def test_the_package_check_names_an_aircraft_that_does_not_load(self):
        self.copy("c172p")
        (self.folder / "jsbsim" / "engine" / "eng_io320.xml").unlink()
        smoke = package_smoke()
        for key in ("c172p", "737"):
            problems = smoke.aircraft_problems(self.folder, [key])
            self.assertEqual(len(problems), 1, problems)
            self.assertIn(f"The aircraft {key} does not load", problems[0])

    def test_the_trainer_aircraft_are_always_packaged(self):
        fleet = self.folder / "fleet.json"
        fleet.write_text(json.dumps({"aircraft": [{"key": "737"}, {"key": "c172p"}]}))
        self.assertEqual(jsbsim_files.packaged(fleet), ["737", "J3Cub", "c172p"])

    def test_statement_gives_licence_and_authors_as_the_headers_do(self):
        for key, licence, authors in (
            ("737", "GPL, no version given", ["Dave Culp", "Aeromatic"]),
            ("ZLT-NT", "GPL 2 or later", ["Anders Gidenstam"]),
            ("c172p", None, ["Unknown"]),
            ("Concorde", "GPL, no version given", ["Aero-Matic v 0.71"]),
            ("L410", None, ["Jiri Javurek", "Jon Berndt (conversion to v2.0 only)"]),
        ):
            with self.subTest(key):
                stated = jsbsim_files.statement(key)
                self.assertEqual((stated["licence"], stated["authors"]), (licence, authors))
        self.assertTrue(jsbsim_files.statement("c172p")["not_to_be_sold"])
        self.assertFalse(jsbsim_files.statement("J3Cub")["not_to_be_sold"])
        parts = {part["file"]: part for part in jsbsim_files.statement("ZLT-NT")["parts"]}
        self.assertEqual(parts["systems/airship-mooring.xml"]["licence"], "LGPL 2.1 or later")
        self.assertEqual(parts["engine/propHO-V373-D.xml"]["licence"], "GPL 2 or later")

    def test_other_licence_elements_are_quoted_as_written(self):
        model = self.folder / "model.xml"
        for element, licence in (
            ('<license licenseName="GPL v2+"/>', "GPL 2 or later"),
            ("<license><licenseName>CC0</licenseName></license>", "CC0"),
        ):
            model.write_text(f"<fdm_config><fileheader>{element}</fileheader></fdm_config>")
            self.assertEqual(jsbsim_files._licence(model), licence)

    def test_the_notices_repeat_what_every_packaged_model_states(self):
        section = NOTICES.read_text(encoding="utf-8").split("## Aircraft models")[1]
        section = section.split("\n## ")[0]
        # Until the lead's list exists, this module's own aircraft stand in for it.
        keys = jsbsim_files.packaged() if jsbsim_files.FLEET.is_file() else KEYS
        for key in keys:
            stated = jsbsim_files.statement(key)
            row = next(line for line in section.splitlines() if line.startswith(f"| `{key}` |"))
            with self.subTest(key):
                self.assertIn(f"| {stated['licence'] or 'none stated'} |", row)
                sold = "yes" if stated["not_to_be_sold"] else "no"
                self.assertTrue(row.endswith(f"| {sold} |"), row)
                for part in [stated, *stated["parts"]]:
                    for author in part["authors"]:
                        self.assertIn(author, section)
                    shared = part.get("file", "").startswith(("engine/", "systems/"))
                    if shared and part["licence"]:
                        self.assertIn(f"`{part['file']}`", section)


if __name__ == "__main__":
    unittest.main()
