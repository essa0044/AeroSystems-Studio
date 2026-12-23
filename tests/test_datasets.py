"""Dataset registry (roadmap 3.4, part 1; the registry half of review finding ENG-AERO-7)."""

import copy
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from aerostudio import datasets
from aerostudio.workspaces import WORKSPACES

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "datasets.md"
NOTICES = ROOT / "docs" / "third-party-notices.md"


class RegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entries = datasets.registry()
        cls.raw = json.loads(datasets.REGISTRY.read_text(encoding="utf-8"))

    def test_bundled_datasets_are_registered(self):
        self.assertEqual(
            [entry["id"] for entry in self.entries],
            [
                "uiuc-e387",
                "nasa-rw3",
                "agm-battery-ratings",
                "equipment-catalogue",
                "px4-ulog-sample",
                "uiuc-sa7035",
                "dmegc-discharge",
                "poplar-cantilever",
                "uiuc-apc-12x8",
                "uiuc-apc-4991",
                "external-lifepo4-bench",
                "atlantiksolar-flights",
                "uiuc-cam-11x10",
                "skywalker-x8-flight",
                "nasa-rw4-to-rw6",
                "nasa-random-loads",
                "cyclone-drive",
                "southampton-drive",
                "mit-controls",
                "x8-2023-voltage",
                "atlantiksolar-monitors",
                "sandbox-fleet",
            ],
        )

    def test_every_hash_matches(self):
        self.assertEqual(datasets.verify(), [])

    def test_every_data_file_is_registered(self):
        registered = {
            item["path"] for entry in self.entries for item in entry["files"] if "path" in item
        }
        self.assertNotIn("aerostudio/data/registry.json", registered)
        for folder in ("aerostudio/data", "tests/data"):
            for path in (ROOT / folder).rglob("*"):
                name = path.relative_to(ROOT).as_posix()
                if (
                    path.is_file()
                    and name not in datasets.INDEXES
                    and "__pycache__" not in path.parts
                ):
                    with self.subTest(path=path):
                        self.assertIn(name, registered)
        self.assertEqual(datasets.unregistered(), [])

    def test_withheld_errors_recompute_to_their_stated_precision(self):
        for entry in self.entries:
            recomputed = datasets.withheld_error(entry["id"])
            if entry["withheld"] is None:
                self.assertIsNone(recomputed)
                self.assertTrue(entry["withheld_reason"].strip())
                continue
            self.assertEqual(len(recomputed), len(entry["withheld"]))
            for check, value in zip(entry["withheld"], recomputed):
                with self.subTest(
                    entry=entry["id"], condition=check["condition"], statistic=check["statistic"]
                ):
                    self.assertLessEqual(abs(value - check["error"]), check["precision"] / 2 + 1e-9)

    def test_endurance_band_widths_match_registered_withheld_errors(self):
        from math import sqrt

        from aerostudio import endurance_uncertainty as bands

        section = [
            check
            for check in datasets.entry("uiuc-e387", self.entries)["withheld"]
            if check["statistic"] == "section_drag_rmse_percent"
        ]
        self.assertEqual(tuple(check["inputs"]["reynolds"] for check in section), bands.SECTION_RE)
        self.assertEqual(
            tuple(round(check["error"] / 100, 3) for check in section), bands.SECTION_RMS
        )
        charge = [
            check
            for check in datasets.entry("nasa-random-loads", self.entries)["withheld"]
            if check["statistic"] == "load_charge_rmse_percent"
        ]
        self.assertEqual(len(charge), 1)
        self.assertEqual(charge[0]["inputs"], {"cell": "RW3", "discharges": 6})
        self.assertAlmostEqual(sqrt(3) * charge[0]["error"] / 100, bands.NASA_CHARGE_WIDTH)

    def test_equal_lift_and_charge_checks_reject_changed_support(self):
        with self.assertRaisesRegex(datasets.RegistryError, "both sides"):
            datasets._section_equal_lift(None, {"reynolds": 59885, "supported_points": 1})
        from aerostudio import aero_lab, cell_loads

        with self.assertRaisesRegex(datasets.RegistryError, "supported E387"):
            datasets._section_equal_lift(
                aero_lab.polar_curve, {"reynolds": 99744, "supported_points": 1}
            )
        with self.assertRaisesRegex(datasets.RegistryError, "discharges"):
            datasets._load_charge_rms(cell_loads.checks, {"cell": "RW3", "discharges": 1})

    def test_stored_errors_are_the_published_ones(self):
        errors = {
            entry["id"]: [check["error"] for check in entry["withheld"] or ()]
            for entry in self.entries
        }
        # The Aerodynamics inspector's hold-out text (ENG-TEST-1), to two decimals.
        self.assertEqual(errors["uiuc-e387"], [-0.67, 10.91, 26.8, 10.1, 6.8])
        self.assertEqual(errors["uiuc-sa7035"], [-1.21, 4.06])
        self.assertEqual(
            errors["dmegc-discharge"],
            [
                33.67,
                23.03,
                26.33,
                16.90,
                25.33,
                16.94,
                46.67,
                29.02,
                32.31,
                22.08,
                26.29,
                16.83,
                24.95,
                16.63,
                46.90,
                29.13,
            ],
        )
        self.assertEqual(errors["poplar-cantilever"], [-48.20])
        self.assertEqual(errors["uiuc-apc-12x8"], [0.000030, -0.000209, -0.000310, -0.000249])
        # The last one is the 1.6 % of docs/uncertainty.md, "Electric endurance bands".
        self.assertEqual(errors["uiuc-apc-4991"], [0.004836, 0.002301, 1.64])
        self.assertEqual(errors["external-lifepo4-bench"], [-0.105, 2.107])
        # docs/flight-power.md, "Measured flights".
        self.assertEqual(
            errors["atlantiksolar-flights"],
            [
                17.8,
                2.61,
                13.7,
                2.83,
                2.6,
                -3.5,
                -0.3,
                -18.5,
                -9.8,
                0.2,
                -9.3,
                -0.1,
                0.2,
                -16.6,
                -8.2,
            ],
        )
        self.assertEqual(errors["uiuc-cam-11x10"], [0.001329, 0.000351, 0.001305, 0.000629])
        self.assertEqual(errors["skywalker-x8-flight"], [-23.9, 8.7])
        self.assertEqual(errors["cyclone-drive"], [-0.185, 1.846, 0.643, 4.095])
        self.assertEqual(errors["southampton-drive"], [37.833, 50.535, 56.671, 64.252])
        self.assertEqual(errors["mit-controls"], [69.5, 1.30065, 81.5, 2.2552, -65, -1.46255])
        self.assertEqual(
            errors["x8-2023-voltage"], [33.68, 81.35, 26.50, 80.27, 28.22, 110.73, 34.76, 139.18]
        )
        self.assertEqual(
            errors["atlantiksolar-monitors"], [0.459, 0.49, 0.464, 0.486, 0.577, 0.595]
        )
        # docs/measured-battery-lab.md instructor values: steps 945 and 5 against step 3.
        self.assertEqual(errors["nasa-rw3"], [235.99, 31.8, 21.51, 4.4])
        self.assertEqual(errors["nasa-rw4-to-rw6"], [110.35, 20.6, 140.86, 24.5, 287.06, 55.7])
        # docs/endurance.md, "The cell away from 1.00 A".
        self.assertEqual(
            errors["nasa-random-loads"], [23.0, 3.5, 26.1, 6.3, 30.4, 7.7, 82.6, 32.0, 4.6]
        )
        # docs/battery-data.md, "Rate model and held-out comparisons".
        self.assertEqual(errors["agm-battery-ratings"], [-0.28, -2.51, -0.17, -0.24])
        self.assertEqual(errors["equipment-catalogue"], [])
        self.assertEqual(errors["px4-ulog-sample"], [])

    def test_terms_links_resolve_to_notice_headings(self):
        headings = re.findall(
            r"^#{1,6} (.+?)\s*$", NOTICES.read_text(encoding="utf-8"), re.MULTILINE
        )
        anchors = {datasets.anchor(heading) for heading in headings}
        self.assertIn("studios-own-code", anchors)
        for entry in self.entries:
            with self.subTest(entry=entry["id"]):
                path, _, anchor = entry["terms"]["notice"].partition("#")
                self.assertEqual(path, "docs/third-party-notices.md")
                self.assertIn(anchor, anchors)

    def test_intermediate_apc_run_is_independent_of_the_two_model_sweeps(self):
        from aerostudio import endurance

        held = datasets.entry("uiuc-apc-4991", self.entries)
        path = ROOT / held["files"][0]["path"]
        self.assertEqual(path.name, "apce_12x8_0625od_4991.txt")
        observed = endurance.read_uiuc_propeller(path.read_bytes(), path.name)
        model = endurance.apc_reference_propeller()
        self.assertNotIn(observed.sha256, {model.low.sha256, model.high.sha256})
        self.assertEqual(model.speed_range_rpm, (3026, 6024))
        low, high = model.advance_ratio_range
        inside = [j for j in observed.knots() if low <= j <= high]
        self.assertEqual((len(observed.knots()), len(inside)), (16, 6))
        self.assertEqual((inside[0], inside[-1]), (0.355113, 0.473468))
        ct, cp, power = datasets.withheld_error(held["id"])
        self.assertAlmostEqual(ct, 0.0048360975725, places=12)
        self.assertAlmostEqual(cp, 0.0023008763033, places=12)
        # Shaft power at equal thrust, in percent; the ratio does not depend on the air density.
        self.assertAlmostEqual(power, 1.642879161989, places=10)

    def test_checkout_only_propeller_is_required_in_source_and_skipped_when_not_installed(self):
        held = datasets.entry("uiuc-apc-4991", self.entries)
        with tempfile.TemporaryDirectory() as folder:
            missing = datasets.verify([held], root=Path(folder))
            self.assertEqual(missing[0].found, "missing")
            with mock.patch.object(datasets.resources, "bundle", return_value=Path(folder)):
                self.assertEqual(datasets.verify([held])[0].found, "not installed")
        with (
            mock.patch.object(datasets, "registry", return_value=[held]),
            mock.patch.object(
                datasets, "verify", return_value=[missing[0]._replace(found="not installed")]
            ),
            mock.patch.object(datasets, "unregistered", return_value=[]),
            mock.patch.object(datasets, "withheld_error") as compute,
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(datasets.main([]), 0)
            compute.assert_not_called()
            self.assertIn("not installed", output.getvalue())

    def test_workspace_labels_exist(self):
        labels = {workspace.label for workspace in WORKSPACES}
        for entry in self.entries:
            with self.subTest(entry=entry["id"]):
                self.assertLessEqual(set(entry["workspaces"]), labels)

    def test_registry_refuses_unknown_and_missing_fields(self):
        cases = (
            (lambda data: data.update(extra=1), r"^registry: unknown field 'extra'"),
            (
                lambda data: data["datasets"][0].update(colour="red"),
                r"^uiuc-e387: unknown field 'colour'",
            ),
            (lambda data: data["datasets"][1].pop("terms"), r"^nasa-rw3: missing field 'terms'"),
            (
                lambda data: data["datasets"][1]["terms"].pop("notice"),
                r"^nasa-rw3: terms: missing field 'notice'",
            ),
            (
                lambda data: data["datasets"][1]["withheld"][0].update(note="x"),
                r"^nasa-rw3: withheld\[0\]: unknown field 'note'",
            ),
            (
                lambda data: data["datasets"][0]["files"][0].pop("sha256"),
                r"^uiuc-e387: files\[0\]: missing field 'sha256'",
            ),
            (
                lambda data: data["datasets"][3].pop("withheld_reason"),
                r"^equipment-catalogue: missing field 'withheld_reason'",
            ),
            (
                lambda data: data["datasets"][0].update(withheld_reason="none"),
                r"^uiuc-e387: unknown field 'withheld_reason'",
            ),
            (
                lambda data: data["datasets"][2]["withheld"][0].update(function="os.system"),
                r"^agm-battery-ratings: withheld\[0\]: unknown function 'os.system'",
            ),
            (
                lambda data: data["datasets"][2]["withheld"][0].update(statistic="cutoff_error_s"),
                r"^agm-battery-ratings: withheld\[0\]: .* gives no statistic 'cutoff_error_s'",
            ),
            (
                lambda data: data["datasets"][2]["withheld"][0]["inputs"].pop("profile"),
                r"^agm-battery-ratings: withheld\[0\]: inputs must be",
            ),
            (
                lambda data: data["datasets"][1]["withheld"][0].update(error=235.987),
                r"^nasa-rw3: withheld\[0\]: error must be rounded to its precision",
            ),
            (
                lambda data: data["datasets"][0]["workspaces"].append("Wind tunnel"),
                r"^uiuc-e387: unknown workspace label 'Wind tunnel'",
            ),
            (
                lambda data: data["datasets"][0]["terms"].update(notice="README.md#licence"),
                r"^uiuc-e387: terms notice must link a section of docs/third-party-notices.md",
            ),
            (
                lambda data: data["datasets"][2]["files"][0].update(code="os:system"),
                r"^agm-battery-ratings: files\[0\]: code must be",
            ),
            (
                lambda data: data["datasets"][4]["files"].append(
                    dict(data["datasets"][0]["files"][0])
                ),
                r"^px4-ulog-sample: files\[2\]: aerostudio/data/uiuc_e387/E387C.DRG is registered twice",
            ),
            (
                lambda data: data["datasets"][1].update(evidence="hearsay"),
                r"^nasa-rw3: evidence must be one of",
            ),
        )
        for change, message in cases:
            data = copy.deepcopy(self.raw)
            change(data)
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(datasets.RegistryError, message),
            ):
                datasets.validate(data)

    def test_verify_reports_changed_and_missing_files_and_ignores_crlf_checkouts(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for entry in self.entries:
                for item in entry["files"]:
                    if "path" in item:
                        (root / item["path"]).parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(ROOT / item["path"], root / item["path"])
            self.assertEqual(datasets.verify(root=root), [])
            licence = root / "tests" / "data" / "pyulog" / "LICENSE"
            # A Windows text checkout. The copy may already be one (CI on Windows), so go through LF first.
            licence.write_bytes(
                licence.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            )
            self.assertEqual(datasets.verify(root=root), [])
            (root / "aerostudio" / "data" / "equipment.json").write_bytes(b"{}")
            (root / "aerostudio" / "data" / "uiuc_e387" / "GPL.TXT").unlink()
            (root / "tests" / "data" / "stray.csv").write_text("time_s\n0\n", encoding="utf-8")
            self.assertEqual(
                [(item.entry, item.location, item.found) for item in datasets.verify(root=root)],
                [
                    ("uiuc-e387", "aerostudio/data/uiuc_e387/GPL.TXT", "missing"),
                    (
                        "equipment-catalogue",
                        "aerostudio/data/equipment.json",
                        hashlib.sha256(b"{}").hexdigest(),
                    ),
                ],
            )
            self.assertEqual(datasets.unregistered(root=root), ["tests/data/stray.csv"])

    def test_code_locations_resolve(self):
        broken = copy.deepcopy(self.entries[2])
        broken["files"][0]["code"] = "aerostudio.battery:NO_SUCH_PROFILES"
        self.assertEqual(
            datasets.verify([broken]),
            [
                datasets.Mismatch(
                    "agm-battery-ratings",
                    "aerostudio.battery:NO_SUCH_PROFILES",
                    "defined",
                    "missing",
                )
            ],
        )

    def test_installed_missing_test_fixture_is_distinct_from_missing_runtime(self):
        from aerostudio import resources

        test = datasets.entry("px4-ulog-sample", self.entries)
        runtime = datasets.entry("dmegc-discharge", self.entries)
        with mock.patch.object(resources, "path", side_effect=resources.NotInstalled("fixture")):
            found = datasets.verify([test, runtime])
        self.assertEqual(len(found), len(test["files"]) + len(runtime["files"]))
        self.assertTrue(all(x.found == "not installed" for x in found if x.entry == test["id"]))
        self.assertTrue(all(x.found == "missing" for x in found if x.entry == runtime["id"]))
        omitted = [x for x in found if x.entry == test["id"]]
        with (
            redirect_stdout(io.StringIO()) as output,
            mock.patch.object(datasets, "verify", return_value=omitted),
        ):
            self.assertEqual(datasets.main([]), 0)
        self.assertIn("not installed", output.getvalue())
        with (
            redirect_stdout(io.StringIO()) as output,
            mock.patch.object(datasets, "verify", return_value=found),
        ):
            self.assertEqual(datasets.main([]), 1)
        self.assertIn("not installed", output.getvalue())
        with tempfile.TemporaryDirectory() as root:
            self.assertTrue(
                all(x.found == "missing" for x in datasets.verify([test], root=Path(root)))
            )
            with mock.patch.object(resources, "bundle", return_value=Path(root)):
                frozen = datasets.verify([test, runtime])
            self.assertTrue(
                all(x.found == "not installed" for x in frozen if x.entry == test["id"])
            )
            self.assertTrue(all(x.found == "missing" for x in frozen if x.entry == runtime["id"]))

    def test_bad_runtime_file_skips_its_holdout_and_checks_others(self):
        bad = datasets.Mismatch(
            "nasa-rw3", "aerostudio/data/measured-battery-reference.csv", "expected", "missing"
        )
        original = datasets.withheld_error

        def guarded(entry_id, entries=None):
            if entry_id == "nasa-rw3":
                self.fail("must not read missing runtime data")
            return original(entry_id, entries)

        with (
            mock.patch.object(datasets, "verify", return_value=[bad]),
            mock.patch.object(datasets, "withheld_error", side_effect=guarded),
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(datasets.main([]), 1)
        self.assertIn("Withheld errors not recomputed", out.getvalue())
        self.assertIn("tip_error_percent", out.getvalue())

    def test_command_prints_the_table_and_fails_on_a_mismatch(self):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(datasets.main([]), 0)
        for entry in self.entries:
            self.assertIn(entry["id"], out.getvalue())
        self.assertIn("recomputed -0.6712", out.getvalue())
        bad = [
            datasets.Mismatch(
                "nasa-rw3", "aerostudio/data/measured-battery-reference.csv", "0" * 64, "missing"
            )
        ]
        with (
            mock.patch.object(datasets, "verify", return_value=bad),
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(datasets.main([]), 1)
        self.assertIn("measured-battery-reference.csv: expected 0000", out.getvalue())
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(datasets.main(["--markdown"]), 0)
        self.assertEqual(out.getvalue().strip(), datasets.markdown_table())

    def test_module_runs_from_the_command_line(self):
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        done = subprocess.run(
            [sys.executable, "-m", "aerostudio.datasets"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("px4-ulog-sample", done.stdout)

    def test_guide_table_matches_the_registry(self):
        self.assertIn(datasets.markdown_table(), GUIDE.read_text(encoding="utf-8"))

    def test_guide_names_the_workspaces_without_a_measured_comparison(self):
        missing = datasets.workspaces_without_measured_comparison()
        for label in ("Aerodynamics", "Measured battery", "Experiments"):
            self.assertNotIn(label, missing)
        self.assertNotIn("Structures", missing)
        section = GUIDE.read_text(encoding="utf-8").split(
            "## Workspaces without a measured comparison", 1
        )[1]
        self.assertEqual(
            set(re.findall(r"\*\*(.+?)\*\*", section.split("\n## ", 1)[0])), set(missing)
        )

    def test_guide_lists_the_wanted_datasets(self):
        section = (
            GUIDE.read_text(encoding="utf-8").split("## Wanted datasets", 1)[1].split("\n## ", 1)[0]
        )
        for name in (
            "Second UIUC airfoil",
            "Battery runs at several loads",
            "Controlled bench recording",
            "Cantilever load–deflection series",
            "Public flight logs",
        ):
            self.assertIn(f"**{name}.**", section)

    def test_windows_build_ships_the_registry(self):
        spec = (ROOT / "tools" / "windows" / "studio.spec").read_text(encoding="utf-8")
        self.assertIn('"aerostudio/data"', spec)
        self.assertEqual(datasets.REGISTRY.parent, ROOT / "aerostudio" / "data")


if __name__ == "__main__":
    unittest.main()
