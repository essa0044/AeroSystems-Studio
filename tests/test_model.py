import copy
import json
import os
import stat
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

from aerostudio import studies
from aerostudio.model import (
    AIRFRAME_CG_M, AIRFRAME_MASS_KG, CATALOG, LOAD_PHASES, SCHEMA_VERSION, Project, Scenario, analyze,
    default_project, effective_spec, load_project, make_component, project_data, project_fingerprint,
    project_from_data, save_project, simulate,
)

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def previous_save_bytes(project):
    """What save_project wrote before project_data() was factored out of it (3a8c1f6), as a fixed reference."""
    payload = {"schema_version": SCHEMA_VERSION, **asdict(project)}
    return (json.dumps(payload, indent=2, allow_nan=False, ensure_ascii=False) + "\n").encode("utf-8")


class ModelTests(unittest.TestCase):
    def test_installed_generation_and_storage(self):
        project = default_project()
        generator = next(c for c in project.components if c.kind == "generator")
        battery = next(c for c in project.components if c.kind == "battery")
        generator.generation_w = 300
        battery.capacity_wh = 45
        budget = analyze(project)
        self.assertEqual((budget.margin_w, budget.battery_wh), (-90, 45))
        run = simulate(project)
        self.assertAlmostEqual(run.energy_unserved_wh, 22.5)
        self.assertAlmostEqual(next(s.time_min for s in run.samples if s.soc_pct == 0), 30)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "overrides.json"
            save_project(project, path)
            self.assertEqual(project, load_project(path))
        battery.capacity_wh = 0
        self.assertEqual(effective_spec(battery).battery_limit_w, 0)
        self.assertEqual(simulate(project).samples[0].unserved_w, 90)
        generator.generation_w = 0
        self.assertEqual(analyze(project).supply_w, 0)

    def test_inapplicable_and_invalid_electrical_overrides(self):
        invalid = [("avionics", "generation_w", 50), ("generator", "capacity_wh", 20),
                   ("generator", "generation_w", -5), ("battery", "capacity_wh", float("inf"))]
        for kind, field, value in invalid:
            with self.subTest(kind=kind, field=field):
                component = make_component(kind)
                setattr(component, field, value)
                with self.assertRaises(ValueError):
                    analyze(Project("Invalid", [component]))

    def test_instance_overrides_update_budget_and_simulation(self):
        project = default_project()
        sensor = next(c for c in project.components if c.kind == "sensor")
        before = analyze(project)
        normal_run = simulate(project)
        sensor.mass_kg = 12.5
        sensor.power_w = 185
        self.assertEqual(effective_spec(sensor).mass_kg, 12.5)
        self.assertEqual(analyze(project).mass_kg, before.mass_kg + 5)
        self.assertEqual(analyze(project).load_w, before.load_w + 50)
        self.assertGreater(simulate(project).peak_temp_c, normal_run.peak_temp_c)
        self.assertEqual(CATALOG["sensor"].power_w, 135)
        sensor.power_w = 0
        self.assertEqual(simulate(project).samples[0].demand_w, before.load_w - 135)
        sensor.power_w = -1
        with self.assertRaises(ValueError):
            simulate(project)

    def test_load_older_project_without_instance_overrides(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.json"
            original = default_project()
            save_project(original, path)
            data = json.loads(path.read_text(encoding="utf-8"))
            for entry in data["components"]:
                for key in ("mass_kg", "power_w", "generation_w", "capacity_wh"):
                    del entry[key]
            path.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(load_project(path), original)

    def test_disconnect_preserves_installed_mass(self):
        project = default_project()
        before = analyze(project)
        computer = next(c for c in project.components if c.kind == "avionics")
        computer.enabled = False
        after = analyze(project)
        self.assertEqual(before.mass_kg, after.mass_kg)
        self.assertEqual(before.cg_m, after.cg_m)
        self.assertEqual(before.load_w - after.load_w, CATALOG["avionics"].power_w)
        computer.station_m += 1
        self.assertAlmostEqual(analyze(project).cg_m - after.cg_m,
                               CATALOG["avionics"].mass_kg / before.mass_kg)

    def test_generator_outage_and_battery_exhaustion(self):
        project = default_project()
        project.scenario = Scenario(60, 25, "Generator outage", 13.25)
        result = simulate(project)
        transition = next(s for s in result.samples if s.time_min == 13.25)
        self.assertEqual(transition.supply_w, 0)
        self.assertEqual(transition.soc_pct, 100)
        empty = next(s for s in result.samples if s.soc_pct == 0)
        self.assertAlmostEqual(empty.time_min, 13.25 + 180 / 390 * 60)
        self.assertAlmostEqual(result.energy_unserved_wh, 390 * (60 - 13.25) / 60 - 180)
        self.assertEqual(result.final_soc_pct, 0)
        times = [s.time_min for s in result.samples]
        self.assertEqual(times, sorted(set(times)))
        self.assertEqual(result, simulate(project))

    def test_load_sharing_with_limited_battery_power(self):
        kinds = ["battery"] + ["avionics"] * 6
        project = Project("Load test", [make_component(kind) for kind in kinds], Scenario(10))
        result = simulate(project)
        self.assertEqual(result.samples[0].unserved_w, 270)
        self.assertAlmostEqual(result.energy_unserved_wh, 270 / 6)
        self.assertAlmostEqual(result.final_soc_pct, (180 - 100) / 180 * 100)

    def test_cooling_loss_raises_temperature(self):
        project = default_project()
        nominal = simulate(project)
        project.scenario.fault = "Cooling failure"
        project.scenario.fault_min = 0
        failed = simulate(project)
        self.assertGreater(failed.peak_temp_c, nominal.peak_temp_c)
        self.assertEqual(failed.samples[0].demand_w, nominal.samples[0].demand_w - CATALOG["cooling"].power_w)

    def test_empty_airframe_has_no_power_or_heat(self):
        project = Project("Empty airframe")
        model = analyze(project)
        self.assertEqual(model.mass_kg, AIRFRAME_MASS_KG)
        self.assertEqual(model.cg_m, AIRFRAME_CG_M)
        run = simulate(project)
        self.assertEqual(run.peak_temp_c, project.scenario.ambient_c)
        self.assertEqual(run.energy_unserved_wh, 0)

    def test_project_round_trip_and_failed_save(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "research.json"
            original = default_project()
            save_project(original, path)
            self.assertEqual(load_project(path), original)
            invalid = load_project(path)
            invalid.components[0].station_m = float("nan")
            with self.assertRaises(ValueError):
                save_project(invalid, path)
            self.assertEqual(load_project(path), original)
            data = json.loads(path.read_text(encoding="utf-8"))
            data["schema_version"] = True
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_project(path)

    @unittest.skipUnless(os.name == "posix", "Windows files have no POSIX permission bits")
    def test_save_keeps_the_file_mode_and_a_new_file_follows_the_umask(self):
        """Saving used to leave every project owner-only (0600), unreadable to teammates (SC-09)."""
        self.addCleanup(os.umask, os.umask(0o027))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "shared.json"
            save_project(default_project(), path)
            self.assertEqual(oct(stat.S_IMODE(path.stat().st_mode)), "0o640")
            for mode in (0o644, 0o600):
                path.chmod(mode)
                save_project(default_project(), path)
                self.assertEqual(oct(stat.S_IMODE(path.stat().st_mode)), oct(mode))
            self.assertEqual(os.listdir(directory), ["shared.json"])

    def test_schema_one_migration_and_worksheet_round_trip(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        project = load_project(examples / "survey-generator-outage.json")
        original_run = simulate(project)
        self.assertEqual(project.emergency_target_min, 30)
        load_assignments = {part.kind: (part.load_bus, part.load_priority) for part in project.components}
        self.assertEqual(load_assignments["avionics"], ("essential", 1))
        self.assertEqual(load_assignments["radio"], ("essential", 1))
        self.assertEqual(load_assignments["cooling"], ("essential", 2))
        self.assertEqual(load_assignments["sensor"], ("main", 3))
        sensor = next(part for part in project.components if part.kind == "sensor")
        self.assertEqual((sensor.load_phases, sensor.load_time_band), (LOAD_PHASES, "continuous"))
        sensor.load_phases = ("cruise",)
        sensor.load_time_band = "5min"
        sensor.load_bus = "essential"
        sensor.load_priority = 2
        project.emergency_target_min = 42.5
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "worksheet.json"
            save_project(project, path)
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["schema_version"], 2)
            restored = load_project(path)
        self.assertEqual(restored, project)
        self.assertEqual(simulate(restored), original_run)


class ProjectLoaderTests(unittest.TestCase):
    """Malformed project files are rejected with a reason (review finding SC-04)."""

    def test_malformed_files_are_rejected_with_a_reason(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "shared.json"
            save_project(default_project(), path)
            valid = json.loads(path.read_text(encoding="utf-8"))

            def edited(change):
                data = copy.deepcopy(valid)
                change(data)
                return json.dumps(data).encode()

            def avionics(data):
                return next(part for part in data["components"] if part["kind"] == "avionics")

            cases = [
                ("not JSON", b"{", "valid UTF-8 JSON"),
                ("not UTF-8", b"\xff\xfe\x00", "valid UTF-8 JSON"),
                ("nested too deeply", b"[" * 200_000, "valid UTF-8 JSON"),
                ("over 2 MB", b" " * 2_000_001, "exceeds 2 MB"),
                ("a list", b"[]", "Unsupported project file version"),
                ("float version", edited(lambda d: d.update(schema_version=1.0)), "Unsupported project file version"),
                ("future version", edited(lambda d: d.update(schema_version=99)), "Unsupported project file version"),
                ("extra key", edited(lambda d: d.update(extra=1)), "must specify a name, components, and a scenario"),
                ("no scenario", edited(lambda d: d.pop("scenario")), "must specify a name, components, and a scenario"),
                ("components object", edited(lambda d: d.update(components={})), "Invalid component list"),
                ("501 components", edited(lambda d: d.update(components=d["components"] * 100)), "Invalid component list"),
                ("unknown field", edited(lambda d: d["components"][0].update(colour="red")),
                 "Invalid project field.*colour"),
                ("unknown type", edited(lambda d: d["components"][0].update(kind="warp_drive")),
                 "Unknown component type: 'warp_drive'"),
                ("duplicate ID", edited(lambda d: d["components"][1].update(id=d["components"][0]["id"])),
                 "Duplicate component ID"),
                ("NaN station", edited(lambda d: d["components"][0].update(station_m=float("nan"))),
                 r"Station \(m\) must be a number"),
                ("control character", edited(lambda d: d.update(name="Bad\u0007name")), "contains a control character"),
                ("empty name", edited(lambda d: d.update(name="")), "must contain 1–160 characters"),
                ("text connection", edited(lambda d: d["components"][0].update(enabled="yes")),
                 "connection state must be true or false"),
                ("unknown fault", edited(lambda d: d["scenario"].update(fault="Meteor strike")),
                 "Unknown fault: 'Meteor strike'"),
                ("scenario field", edited(lambda d: d["scenario"].update(gusts=True)), "Invalid project field.*gusts"),
                ("capacity on a load", edited(lambda d: avionics(d).update(capacity_wh=10)),
                 "has no battery capacity rating"),
                ("negative load", edited(lambda d: avionics(d).update(power_w=-5)),
                 r"Installed load \(W\) must be a number from 0 to 100000"),
                ("text duration", edited(lambda d: d["scenario"].update(duration_min="45")),
                 r"Duration \(min\) must be a number"),
                ("bad load bus", edited(lambda d: avionics(d).update(load_bus="standby")), "Unknown load bus"),
                ("boolean priority", edited(lambda d: avionics(d).update(load_priority=True)), "Load priority"),
                ("out of range priority", edited(lambda d: avionics(d).update(load_priority=4)), "Load priority"),
                ("invalid phase", edited(lambda d: avionics(d).update(load_phases=[{}])), "Load phases"),
                ("duplicate phase", edited(lambda d: avionics(d).update(load_phases=["taxi", "taxi"])), "Load phases"),
                ("text phases", edited(lambda d: avionics(d).update(load_phases="cruise")), "Load phases"),
                ("bad time band", edited(lambda d: avionics(d).update(load_time_band="10s")), "Unknown load time band"),
                ("boolean target", edited(lambda d: d.update(emergency_target_min=True)), "Emergency endurance target"),
                ("zero target", edited(lambda d: d.update(emergency_target_min=0)), "Emergency endurance target"),
            ]
            for name, raw, reason in cases:
                with self.subTest(name):
                    path.write_bytes(raw)
                    with self.assertRaisesRegex(ValueError, reason):
                        load_project(path)


class ProjectDataTests(unittest.TestCase):
    """project_data() and project_from_data() are the file format without the file (roadmap 3.1)."""

    def example_projects(self):
        paths = [path for path in sorted(EXAMPLES.glob("*.json"))
                 if "components" in json.loads(path.read_text(encoding="utf-8-sig"))]
        self.assertGreaterEqual(len(paths), 6)  # survey scenario files are not aircraft projects
        return paths

    def test_saving_every_example_matches_the_previous_writer_byte_for_byte(self):
        renamed = default_project()
        renamed.name = "Überflug — Ω 7"
        with tempfile.TemporaryDirectory() as directory:
            for source in [*self.example_projects(), None]:
                with self.subTest(example=source.name if source else "non-ASCII name"):
                    project = load_project(source) if source else renamed
                    target = Path(directory) / "saved.json"
                    save_project(project, target)
                    self.assertEqual(target.read_bytes(), previous_save_bytes(project))
                    self.assertEqual(project_data(project), {"schema_version": SCHEMA_VERSION, **asdict(project)})
                    self.assertEqual(load_project(target), project)

    def test_loading_data_matches_loading_the_file(self):
        for source in self.example_projects():
            with self.subTest(example=source.name):
                data = json.loads(source.read_text(encoding="utf-8-sig"))
                original = copy.deepcopy(data)
                self.assertEqual(project_from_data(data), load_project(source))
                self.assertEqual(data, original)
                project = load_project(source)
                self.assertEqual(project_from_data(project_data(project)), project)

    def test_malformed_data_gives_the_file_loader_reasons(self):
        valid = project_data(default_project())
        cases = [
            [],
            {**valid, "schema_version": 3},
            {key: value for key, value in valid.items() if key != "scenario"},
            {**valid, "components": [{**valid["components"][0], "colour": "red"}]},
            {**valid, "name": "Bad\u0007name"},
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "malformed.json"
            for data in cases:
                with self.subTest(data=str(data)[:60]):
                    path.write_text(json.dumps(data), encoding="utf-8")
                    with self.assertRaises(ValueError) as from_file:
                        load_project(path)
                    with self.assertRaises(ValueError) as from_data:
                        project_from_data(json.loads(json.dumps(data)))
                    self.assertEqual(str(from_data.exception), str(from_file.exception))

    def test_project_fingerprint_is_the_study_bundle_project_hash(self):
        project = load_project(EXAMPLES / "survey-generator-outage.json")
        self.assertEqual(project_fingerprint(project), "6621d00fe4")
        self.assertEqual(project_fingerprint(project), studies._project_fingerprint(asdict(project)))
        project.components[0].label = "Renamed generator"
        self.assertNotEqual(project_fingerprint(project), "6621d00fe4")


if __name__ == "__main__":
    unittest.main()
