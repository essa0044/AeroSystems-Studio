"""Export an existing Studio project as a descriptive SysML v2 text snapshot."""

import argparse
import sys
from pathlib import Path

from . import model
from .atomic_file import atomic_write
from .studies import _installed_evidence


EXPORT_VERSION = 1


def _literal(value: str) -> str:
    # Keep display names in strings so that arbitrary names never become model identifiers.
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return '"' + escaped.replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t") + '"'


def _text(name: str, value: str, indent: str) -> str:
    return f"{indent}attribute {name} : String = {_literal(value)};"


def _quantity(name: str, value: float, unit: str, indent: str) -> list[str]:
    return [
        f"{indent}attribute {name} : Real = {float(value)!r} {{",
        _text("unitSymbol", unit, indent + "    "),
        f"{indent}}}",
    ]


def _rating(name: str, parameter: dict, indent: str) -> list[str]:
    catalogue = parameter["catalogue"]
    body = indent + "    "
    lines = _quantity(name, parameter["installed_value"], catalogue["unit"], indent)
    lines[-1:-1] = [
        _text("installedBasis", parameter.get("basis", catalogue["status"]), body),
        f"{body}attribute catalogueValue : Real = {float(catalogue['value'])!r};",
        _text("catalogueBasis", catalogue["status"], body),
        _text("catalogueNote", catalogue["note"], body),
        _text("catalogueSourceUrl", catalogue["url"], body),
    ]
    if "note" in parameter:
        lines.insert(-1, _text("overrideNote", parameter["note"], body))
    return lines


def render(project: model.Project) -> str:
    """Render a validated project to stable SysML v2 textual notation."""
    model.validate(project)
    scope = "        "
    part_body = scope + "    "
    lines = [
        "package AeroSystemsStudioSnapshot {",
        "    private import ScalarValues::*;",
        "",
        "    part classroomProject {",
        _text("projectName", project.name, scope),
        _text("projectFingerprint", model.project_fingerprint(project), scope),
        f"{scope}attribute exportVersion : Integer = {EXPORT_VERSION};",
        f"{scope}attribute projectSchema : Integer = {model.project_data(project)['schema_version']};",
        f"{scope}attribute solverVersion : Integer = {model.SOLVER_VERSION};",
        *_quantity("emergencyEnduranceTarget", project.emergency_target_min, "min", scope),
        "",
        f"{scope}part systemsScenario {{",
        *_quantity("duration", project.scenario.duration_min, "min", part_body),
        *_quantity("ambientTemperature", project.scenario.ambient_c, "°C", part_body),
        _text("faultKind", project.scenario.fault, part_body),
        *_quantity("faultTime", project.scenario.fault_min, "min", part_body),
        f"{scope}}}",
    ]
    for index, (part, evidence) in enumerate(
        zip(project.components, _installed_evidence(project)), 1
    ):
        state = "true" if part.enabled else "false"
        lines.extend(
            [
                "",
                f"{scope}part equipment_{index:03d} {{",
                _text("installationId", part.id, part_body),
                _text("displayLabel", part.label, part_body),
                _text("catalogueKind", part.kind, part_body),
                _text("role", model.effective_spec(part).role, part_body),
                f"{part_body}attribute enabled : Boolean = {state};",
                _text("loadBus", part.load_bus, part_body),
                f"{part_body}attribute loadPriority : Integer = {part.load_priority};",
                _text("loadPhases", ", ".join(part.load_phases), part_body),
                _text("loadTimeBand", part.load_time_band, part_body),
                _text("catalogueSource", evidence["source"], part_body),
                _text("catalogueSourceUrl", evidence["url"], part_body),
            ]
        )
        for name, parameter in evidence["parameters"].items():
            lines.extend(_rating(name, parameter, part_body))
        lines.append(f"{scope}}}")
    return "\n".join([*lines, "    }", "}", ""])


def export(source: str | Path, destination: str | Path) -> None:
    """Read an existing project and atomically write its SysML snapshot."""
    source, destination = Path(source), Path(destination)
    if source.resolve() == destination.resolve() or (
        destination.exists() and source.samefile(destination)
    ):
        raise ValueError("Choose a SysML output path different from the source project.")
    try:
        project = model.load_project(source)
    except (TypeError, RecursionError, OverflowError) as exc:
        raise ValueError("Invalid project field type, range or nesting.") from exc
    content = render(project).encode("utf-8")
    with atomic_write(destination) as handle:
        handle.write(content)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="Existing Studio project JSON.")
    parser.add_argument("output", type=Path, help="Destination SysML v2 text file.")
    args = parser.parse_args(argv)
    try:
        export(args.project, args.output)
    except (OSError, ValueError) as exc:
        print(f"SysML export: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
