# SysML v2 project snapshot

Export an existing Studio project to a UTF-8 SysML v2 text file from the
project environment.

```text
python -m aerostudio.sysml_export examples/survey-generator-outage.json snapshot.sysml
```

The CLI accepts the same saved project schemas as the desktop. It returns 0 after
writing the snapshot or 2 with an error on stderr. A refused export preserves any
existing destination. Use a destination separate from the source project.

## What the snapshot records

- The `AeroSystemsStudioSnapshot` package contains a classroom project, its
  configured electrical and thermal scenario, and one part per installed
  item. Each part keeps the original installation ID, label, role, enabled
  state and load assignment. Internally generated part names keep labels
  with punctuation, duplicate text or Unicode valid as string values.
- Each rating keeps its installed magnitude with an explicit `unitSymbol`.
  The snapshot uses scalar magnitudes and unit labels from Studio so readers
  can recover the original numeric inputs, including watt-hours, degrees
  Celsius and fractions. The unit labels are descriptive strings.
- Each rating carries its installed evidence basis, the catalogue value,
  catalogue basis, source URL and note. A changed value is marked
  `project override`; any recorded override note travels with it.
- `projectFingerprint` is the same ten-character identifier used in Studio
  studies. `projectSchema` is the version a current Studio save of the
  loaded project needs, so a migrated project can report a newer version
  than its source file. `exportVersion` identifies this text layout and
  `solverVersion` identifies the Studio solver associated with the settings.

This is a descriptive exchange of configured equipment and scenario settings.
It carries neither the solver nor its result traces. Studio continues to use
its JSON project for editing and simulation.

## Independent validation

The exporter uses SysML v2 part and attribute usages with KerML
`ScalarValues` types. OpenSysML v0.13.0 strict validation covers the shipped
schema-1 outage example, a project with an empty equipment list and a project
with quoted and non-ASCII names. With an OpenSysML CLI available, set
`AEROSTUDIO_SYSML_VALIDATOR` to its executable path and run
`python -m unittest tests.test_sysml_export`.
[OMG SysML v2.0 language specification](https://www.omg.org/spec/SysML/2.0/Language/PDF)
· [OpenSysML v0.13.0](https://github.com/Open-MBEE/OpenSysML/releases/tag/v0.13.0)
