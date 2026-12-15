# FMI 2.0 DC feeder bench

Export the Studio DC feeder worked example as a Windows x64 Functional Mock-up
Unit (FMU). The archive contains an FMI 2.0 Co-Simulation model description,
a runnable Windows DLL and a machine-readable evidence record. Co-Simulation
transport lets an importer change the two inputs at communication points. The
model itself is a static electrical operating point with no time integration.
[FMI 2.0.4 specification and headers](https://github.com/modelica/fmi-standard/tree/v2.0.4)
· [Studio feeder equation and assumptions](dc-feeder.md)

## Build the FMU

Use the Studio project environment or Python installation of Studio on Windows x64, a native MinGW-w64
`gcc` with its static runtime archives, and the three official FMI 2.0.4
C headers from the release's `headers` directory. Put those headers in one
local directory. The exporter builds offline from Studio's bundled C adapter.
The importer needs a Windows x64 FMI 2.0
Co-Simulation host.

```powershell
python -m aerostudio.fmi_export bench.fmu --headers path/to/fmi-2.0.4/headers
```

Use `--compiler path/to/gcc.exe` if MinGW-w64 is outside PATH. Normal
Studio use needs neither a compiler nor FMI tooling.

## Inputs and outputs

| Input | Unit | Range | Start |
| --- | --- | --- | --- |
| `source_v` | V | 8–20 | 12 |
| `load_w` | W | 0–30 | 9.52 |

The 5 V rail, 80% converter efficiency, 1 m one-way copper route,
approximately 0.34483 mm² conductor area and 5% drop budget are fixed.
The area gives the worked example's 0.10 Ω loop. The electrical model
uses the high-voltage operating point of a constant-power regulated
load. The bounds stay on the solvable branch, and the binary refuses
out-of-range or non-finite inputs. The results are loop resistance,
source and load currents, converter input voltage, source power, wire
and converter losses, and minimum area for the drop budget. Each
variable declares its unit in the FMI metadata.

The profile assumes copper resistivity at 20 °C and fixed converter
efficiency. It represents the two-conductor DC branch only. The archive's
`resources/evidence.json` records the fixed conditions, limits, model
source, copper evidence and profile SHA-256. The fingerprint covers the
profile metadata and C adapter and is also recorded in the XML description.

## Independent check

With FMPy installed in a validation environment, set
`AEROSTUDIO_FMI_HEADERS` to the official headers directory and run
`python -m unittest tests.test_fmi_export` on Windows x64.
FMPy 0.3.26 validates the XML and runs the emitted DLL at 12 V / 9.52 W
and 9 V / 28 W. The test compares all eight outputs against Studio's
Python feeder calculation. [FMI validation tools](https://fmi-standard.org/validation/)
