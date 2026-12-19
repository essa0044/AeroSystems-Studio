import copy
import json
import os
import stat
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path

from aerostudio import studies
from aerostudio.model import (
    AIRFRAME_CG_M,
    AIRFRAME_MASS_KG,
    CATALOG,
    LOAD_PHASES,
    SCHEMA_VERSION,
    Project,
    Scenario,
    analyze,
    default_project,
    effective_spec,
    legacy_project_data,
    load_project,
    make_component,
    model_inputs,
    project_data,
    project_fingerprint,
    project_from_data,
    save_project,
    saved_fields,
    simulate,
)

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def schema_2_data(project):
    """What the schema 2 writer saved: every field but the override note, which schema 3 added (SC-08), and the
    imported neutral point, which schema 4 added (roadmap 4.3)."""
    data = {"schema_version": 2, **asdict(project)}
    del data["imported_neutral_point"]
    del data["electric_aircraft"]
    for part in data["components"]:
        del part["override_note"]
    return data


def previous_save_bytes(project):
    """What save_project wrote before project_data() was factored out of it (3a8c1f6), as a fixed reference.

    A project without override notes must still save exactly this (review finding SC-08)."""
    payload = schema_2_data(project)
    return (json.dumps(payload, indent=2, allow_nan=False, ensure_ascii=False) + "\n").encode(
        "utf-8"
    )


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
        invalid = [
            ("avionics", "generation_w", 50),
            ("generator", "capacity_wh", 20),
            ("generator", "generation_w", -5),
            ("battery", "capacity_wh", float("inf")),
        ]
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
        self.assertAlmostEqual(
            analyze(project).cg_m - after.cg_m, CATALOG["avionics"].mass_kg / before.mass_kg
        )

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
        self.assertEqual(
            failed.samples[0].demand_w, nominal.samples[0].demand_w - CATALOG["cooling"].power_w
        )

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
        load_assignments = {
            part.kind: (part.load_bus, part.load_priority) for part in project.components
        }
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
                (
                    "float version",
                    edited(lambda d: d.update(schema_version=1.0)),
                    "Unsupported project file version",
                ),
                (
                    "future version",
                    edited(lambda d: d.update(schema_version=99)),
                    "schema version 99, newer than",
                ),
                ("extra key", edited(lambda d: d.update(extra=1)), "Unknown project field 'extra'"),
                (
                    "no scenario",
                    edited(lambda d: d.pop("scenario")),
                    "must specify a name, components, and a scenario",
                ),
                (
                    "components object",
                    edited(lambda d: d.update(components={})),
                    "Invalid component list",
                ),
                (
                    "501 components",
                    edited(lambda d: d.update(components=d["components"] * 100)),
                    "Invalid component list",
                ),
                (
                    "unknown field",
                    edited(lambda d: d["components"][0].update(colour="red")),
                    "Unknown field 'colour'",
                ),
                (
                    "unknown type",
                    edited(lambda d: d["components"][0].update(kind="warp_drive")),
                    "Unknown component type: 'warp_drive'",
                ),
                (
                    "duplicate ID",
                    edited(lambda d: d["components"][1].update(id=d["components"][0]["id"])),
                    "Duplicate component ID",
                ),
                (
                    "NaN station",
                    edited(lambda d: d["components"][0].update(station_m=float("nan"))),
                    r"Station \(m\) must be a number",
                ),
                (
                    "control character",
                    edited(lambda d: d.update(name="Bad\u0007name")),
                    "contains a control character",
                ),
                (
                    "empty name",
                    edited(lambda d: d.update(name="")),
                    "must contain 1–160 characters",
                ),
                (
                    "text connection",
                    edited(lambda d: d["components"][0].update(enabled="yes")),
                    "connection state must be true or false",
                ),
                (
                    "unknown fault",
                    edited(lambda d: d["scenario"].update(fault="Meteor strike")),
                    "Unknown fault: 'Meteor strike'",
                ),
                (
                    "scenario field",
                    edited(lambda d: d["scenario"].update(gusts=True)),
                    "Unknown scenario field 'gusts'",
                ),
                (
                    "capacity on a load",
                    edited(lambda d: avionics(d).update(capacity_wh=10)),
                    "has no battery capacity rating",
                ),
                (
                    "negative load",
                    edited(lambda d: avionics(d).update(power_w=-5)),
                    r"Installed load \(W\) must be a number from 0 to 100000",
                ),
                (
                    "text duration",
                    edited(lambda d: d["scenario"].update(duration_min="45")),
                    r"Duration \(min\) must be a number",
                ),
                (
                    "bad load bus",
                    edited(lambda d: avionics(d).update(load_bus="standby")),
                    "Unknown load bus",
                ),
                (
                    "boolean priority",
                    edited(lambda d: avionics(d).update(load_priority=True)),
                    "Load priority",
                ),
                (
                    "out of range priority",
                    edited(lambda d: avionics(d).update(load_priority=4)),
                    "Load priority",
                ),
                (
                    "invalid phase",
                    edited(lambda d: avionics(d).update(load_phases=[{}])),
                    "Load phases",
                ),
                (
                    "duplicate phase",
                    edited(lambda d: avionics(d).update(load_phases=["taxi", "taxi"])),
                    "Load phases",
                ),
                (
                    "text phases",
                    edited(lambda d: avionics(d).update(load_phases="cruise")),
                    "Load phases",
                ),
                (
                    "bad time band",
                    edited(lambda d: avionics(d).update(load_time_band="10s")),
                    "Unknown load time band",
                ),
                (
                    "boolean target",
                    edited(lambda d: d.update(emergency_target_min=True)),
                    "Emergency endurance target",
                ),
                (
                    "zero target",
                    edited(lambda d: d.update(emergency_target_min=0)),
                    "Emergency endurance target",
                ),
            ]
            for name, raw, reason in cases:
                with self.subTest(name):
                    path.write_bytes(raw)
                    with self.assertRaisesRegex(ValueError, reason):
                        load_project(path)


class LoadMessageTests(unittest.TestCase):
    """Load errors name the component and read plainly, and names may hold any visible character (SC-07)."""

    def setUp(self):
        self.data = project_data(default_project())
        self.data["components"][0]["id"] = "generator-1"
        self.data["components"][2]["id"] = "avionics-1"

    def message(self, change):
        data = copy.deepcopy(self.data)
        change(data)
        with self.assertRaises(ValueError) as caught:
            project_from_data(data)
        return str(caught.exception)

    def test_component_errors_name_the_component(self):
        avionics = "Component 3 (ID 'avionics-1', label 'Avionics computer'): "
        cases = [
            (
                lambda d: d["components"][2].update(station_m=9.5),
                avionics + "Station (m) must be a number from 0 to 8.0.",
            ),
            (
                lambda d: d["components"][2].update(power_w=-5),
                avionics + "Installed load (W) must be a number from 0 to 100000.",
            ),
            (
                lambda d: d["components"][2].update(kind="warp_drive"),
                avionics + "Unknown component type: 'warp_drive'",
            ),
            (
                lambda d: d["components"][2].update(label="Bad\u0007label"),
                "Component 3 (ID 'avionics-1', label 'Bad\\x07label'): Component label contains a control character.",
            ),
            (
                lambda d: d["components"][2].update(id="generator-1"),
                "Component 3 (ID 'generator-1', label 'Avionics computer'): Duplicate component ID, also used by "
                "component 1.",
            ),
            (
                lambda d: d["components"][2].update(id="x" * 500),
                f"Component 3 (ID '{'x' * 79}…', label 'Avionics computer'): Component ID must contain 1–80 characters.",
            ),
            (
                lambda d: d["components"][2].update(id=7),
                "Component 3 (label 'Avionics computer'): "
                "Component ID must contain 1–80 characters.",
            ),
            (lambda d: d["components"].__setitem__(2, []), "Component 3 must be an object."),
        ]
        for change, expected in cases:
            with self.subTest(expected):
                self.assertEqual(self.message(change), expected)

    def test_unknown_and_missing_fields_get_plain_messages(self):
        avionics = "Component 3 (ID 'avionics-1', label 'Avionics computer'): "
        schema_1 = project_data(default_project())
        schema_1.update(schema_version=1)
        del schema_1["emergency_target_min"]
        for part in schema_1["components"]:
            for key in ("load_bus", "load_priority", "load_phases", "load_time_band"):
                del part[key]
        project_from_data(schema_1)  # a valid schema 1 file

        def schema_1_file(change=lambda d: None, **extra):
            def replace_all(d):
                d.clear()
                d.update(copy.deepcopy(schema_1), **extra)
                change(d)

            return replace_all

        cases = [
            (
                lambda d: d["components"][2].update(colour="red"),
                avionics + "Unknown field 'colour'.",
            ),
            (
                lambda d: d["components"][2].pop("station_m"),
                avionics + "Missing field 'station_m'.",
            ),
            (lambda d: d["scenario"].update(gusts=True), "Unknown scenario field 'gusts'."),
            (lambda d: d.update(scenario=[]), "The scenario must be an object."),
            (lambda d: d.update(extra=1), "Unknown project field 'extra'."),
            (schema_1_file(extra=1), "Unknown project field 'extra'."),
            (
                schema_1_file(emergency_target_min=30),
                "Project field 'emergency_target_min' is not available in schema 1.",
            ),
            (
                schema_1_file(
                    lambda d: d["components"][0].update(id="generator-1", load_bus="main")
                ),
                "Component 1 (ID 'generator-1', label 'DC generator'): Field 'load_bus' is not available in schema 1.",
            ),
        ]
        for change, expected in cases:
            with self.subTest(expected):
                self.assertEqual(self.message(change), expected)

    def test_newer_and_older_schema_versions_are_told_apart(self):
        self.assertEqual(
            self.message(lambda d: d.update(schema_version=SCHEMA_VERSION + 1)),
            f"This project file has schema version {SCHEMA_VERSION + 1}, newer than this Studio reads "
            f"(1 to {SCHEMA_VERSION}). Open it in a newer version of Studio.",
        )
        self.assertEqual(
            self.message(lambda d: d.update(schema_version=0)),
            f"This project file has schema version 0, older than this Studio reads (1 to {SCHEMA_VERSION}).",
        )
        self.assertEqual(
            self.message(lambda d: d.update(schema_version="2")),
            "Unsupported project file version.",
        )

    def test_a_survey_scenario_names_the_survey_flight_workspace(self):
        """A survey scenario is a .json file too; opened as a project it got a project error with no hint (SHELL-21)."""
        scenario = json.loads(
            (EXAMPLES / "survey-crosswind-comparison.json").read_text(encoding="utf-8")
        )
        with self.assertRaises(ValueError) as caught:
            project_from_data(scenario)
        self.assertEqual(
            str(caught.exception),
            "This file is a survey scenario, not an aircraft project. Open it in "
            "the Survey flight workspace with Scenario → Open survey scenario…",
        )

    def test_names_are_checked_by_unicode_category(self):
        data = copy.deepcopy(self.data)
        data["name"] = "Survey\u00a0aircraft"
        data["components"][2]["label"] = "Avionics\u202fcomputer"
        project = project_from_data(data)
        self.assertEqual(
            (project.name, project.components[2].label),
            ("Survey\u00a0aircraft", "Avionics\u202fcomputer"),
        )
        # Control (Cc) and format (Cf) characters, surrogates and line or paragraph separators are still refused.
        for character in ("\u0007", "\n", "\u200b", "\u202e", "\ud800", "\u2028", "\u2029"):
            with self.subTest(hex(ord(character))):
                self.assertEqual(
                    self.message(lambda d: d.update(name=f"Bad{character}name")),
                    "Project name contains a control character.",
                )


class ProjectDataTests(unittest.TestCase):
    """project_data() and project_from_data() are the file format without the file (roadmap 3.1)."""

    def example_projects(self):
        paths = [
            path
            for path in sorted(EXAMPLES.glob("*.json"))
            if "components" in json.loads(path.read_text(encoding="utf-8-sig"))
        ]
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
                    self.assertEqual(project_data(project), schema_2_data(project))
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
            {**valid, "schema_version": SCHEMA_VERSION + 1},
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
        study = studies.run_study(project, studies.Recipe((20,), (10,)))
        self.assertEqual(project_fingerprint(project), study.fingerprint)
        project.components[0].label = "Renamed generator"
        self.assertNotEqual(project_fingerprint(project), "6621d00fe4")


class OverrideNoteTests(unittest.TestCase):
    """An optional note per component on its catalogue overrides, saved in schema 3 only when one exists (SC-08)."""

    NOTE = "Capacity from the cell maker's datasheet, rev. C, at 25 °C"

    def fixed_project(self):
        project = default_project()
        for index, part in enumerate(project.components, 1):
            part.id = f"part-{index}"
        return project

    def test_note_free_projects_keep_their_schema_2_bytes_and_fingerprints(self):
        example = EXAMPLES / "two-bus-survey.json"  # written by the schema 2 writer
        # Fingerprints recorded before schema 3; experiments and the inspector show the same one.
        cases = (
            (self.fixed_project(), "627cf921b1", None),
            (load_project(example), "4570da4983", example.read_bytes()),
        )
        with tempfile.TemporaryDirectory() as directory:
            for project, fingerprint, expected in cases:
                with self.subTest(project=project.name):
                    project.components = [
                        replace(part, override_note="") for part in project.components
                    ]
                    target = Path(directory) / "saved.json"
                    save_project(project, target)
                    self.assertEqual(target.read_bytes(), expected or previous_save_bytes(project))
                    data = schema_2_data(project)
                    self.assertEqual(
                        saved_fields(project),
                        (2, {k: v for k, v in data.items() if k != "schema_version"}),
                    )
                    self.assertEqual(project_fingerprint(project), fingerprint)
                    self.assertEqual(load_project(target), project)

    def test_a_note_saves_as_schema_3_only_where_it_exists_and_round_trips(self):
        project = self.fixed_project()
        project.components[1].override_note = self.NOTE
        data = project_data(project)
        self.assertEqual((data["schema_version"], SCHEMA_VERSION), (3, 5))
        self.assertEqual(
            [part.get("override_note") for part in data["components"]],
            [None, self.NOTE, None, None, None, None],
        )
        self.assertEqual(list(data["components"][1])[-1], "override_note")
        self.assertEqual(project_from_data(data), project)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "noted.json"
            save_project(project, target)
            self.assertEqual(
                json.loads(target.read_text(encoding="utf-8")), json.loads(json.dumps(data))
            )
            self.assertEqual(load_project(target), project)
        self.assertNotEqual(project_fingerprint(project), "627cf921b1")
        self.assertIsNone(legacy_project_data(project))
        project.components[1].override_note = ""
        self.assertEqual(project_data(project), schema_2_data(project))
        self.assertIsNotNone(legacy_project_data(project))

    def test_older_schemas_refuse_a_note_and_a_note_is_checked_like_a_name(self):
        schema_2 = project_data(self.fixed_project())
        self.assertEqual(schema_2["schema_version"], 2)
        schema_2["components"][0]["override_note"] = self.NOTE
        v1_fields = (
            "id",
            "kind",
            "label",
            "station_m",
            "enabled",
            "mass_kg",
            "power_w",
            "generation_w",
            "capacity_wh",
            "override_note",
        )
        schema_1 = {
            "schema_version": 1,
            "name": schema_2["name"],
            "scenario": schema_2["scenario"],
            "components": [
                {key: part[key] for key in v1_fields if key in part}
                for part in schema_2["components"]
            ],
        }
        for version, data in ((1, schema_1), (2, schema_2)):
            with self.subTest(version=version):
                with self.assertRaises(ValueError) as caught:
                    project_from_data(data)
                self.assertEqual(
                    str(caught.exception),
                    "Component 1 (ID 'part-1', label 'DC generator'): "
                    f"Field 'override_note' is not available in schema {version}.",
                )
        data = project_data(self.fixed_project())
        data["schema_version"] = 3
        data["components"][0]["override_note"] = ""
        self.assertEqual(project_from_data(data).components[0].override_note, "")
        for note, problem in (
            ("x" * 241, "Override note must contain 1–240 characters."),
            ("   ", "Override note must contain 1–240 characters."),
            (None, "Override note must contain 1–240 characters."),
            ("Bell\aline", "Override note contains a control character."),
        ):
            with self.subTest(note=note):
                data["components"][0]["override_note"] = note
                with self.assertRaises(ValueError) as caught:
                    project_from_data(data)
                self.assertEqual(
                    str(caught.exception),
                    f"Component 1 (ID 'part-1', label 'DC generator'): {problem}",
                )
        data["components"][0]["override_note"] = "x" * 240
        self.assertEqual(project_from_data(data).components[0].override_note, "x" * 240)


class AirframeGeometryTests(unittest.TestCase):
    """The assumed wing and tail behind the static margin (roadmap item 4.2, docs/static-margin.md)."""

    def test_assumed_wing_and_tail_fit_the_synthetic_airframe(self):
        from aerostudio import model

        self.assertLess(model.WING_LE_STATION_M, model.CG_FORWARD_LIMIT_M)
        self.assertGreater(model.WING_LE_STATION_M + model.WING_ROOT_CHORD_M, model.CG_AFT_LIMIT_M)
        self.assertGreater(
            model.HTAIL_LE_STATION_M, model.WING_LE_STATION_M + model.WING_ROOT_CHORD_M
        )
        self.assertLessEqual(
            model.HTAIL_LE_STATION_M + model.HTAIL_ROOT_CHORD_M, model.AIRFRAME_LENGTH_M
        )
        self.assertLess(model.HTAIL_SPAN_M, model.WING_SPAN_M)
        self.assertLessEqual(model.WING_TIP_CHORD_M, model.WING_ROOT_CHORD_M)
        self.assertLessEqual(model.HTAIL_TIP_CHORD_M, model.HTAIL_ROOT_CHORD_M)
        self.assertGreater(model.HTAIL_HEIGHT_M, 0)

    def test_geometry_stays_out_of_the_solver_inputs(self):
        """simulate() ignores the wing and tail, so study fingerprints and SOLVER_VERSION stay as they were."""
        constants = model_inputs(default_project())["constants"]
        self.assertFalse([key for key in constants if key.startswith(("wing", "htail"))])


if __name__ == "__main__":
    unittest.main()
