# Headless Systems lab and Aerodynamics

Run the same electrical and thermal model as the **Systems lab** workspace through
the CLI or a local MCP client. The same interface can replay an [Aerodynamics
experiment](flight-power.md#save-and-reopen-an-experiment) without opening the
desktop app. [Systems model evidence and assumptions](model-evidence.md#systems-lab-and-trade-studies)

## Requests

| Operation | Required arguments | Optional arguments |
| --- | --- | --- |
| `run` | `project`, an inline Studio project object | `include_samples` |
| `compare` | `baseline` and `candidate`, two inline Studio project objects | `include_samples` |
| `evidence` | `project`, an inline Studio project object | |
| `endurance` | `experiment`, a complete saved Aerodynamics experiment | |
| `flight_power` | `experiment`, a complete saved Aerodynamics experiment | |
| `design_sweep` | `experiment`, a complete saved Aerodynamics experiment | |
| `design_search` | `experiment` with a completed bounded design search | |

`include_samples` defaults to false. Set it to true for the solver's time series.
Projects use the same schema versions, installation limits and scenario ranges as
the desktop app. The request limit is 1 MiB of UTF-8 JSON, including the JSON-RPC
envelope for MCP. An explicit local `.aero` file on the CLI can use the desktop's
64 MiB limit. Duplicate object keys and non-finite numbers are refused. So is an
experiment that nests lists or objects more than 64 deep; Studio saves them 7 deep.

## Command line

Run from the project environment. Put the operation arguments in a JSON file
and pass its path, or feed the same JSON to standard input. For example, this
PowerShell pipeline reads the shipped outage project and wraps it as a request.

```powershell
@{project = (Get-Content examples/survey-generator-outage.json -Raw | ConvertFrom-Json);
  include_samples = $true} | ConvertTo-Json -Depth 20 -Compress |
  python -m aerostudio.lab_api run
```

```text
python -m aerostudio.lab_api compare comparison-request.json
python -m aerostudio.lab_api evidence evidence-request.json
```

For Aerodynamics, save an experiment from the workspace. Each command reads
the file you name and prints one JSON object. The file stays unchanged.

```text
python -m aerostudio.lab_api endurance experiment.aero
python -m aerostudio.lab_api flight_power experiment.aero
python -m aerostudio.lab_api design_sweep experiment.aero
python -m aerostudio.lab_api design_search experiment.aero
```

Standard input also accepts the experiment JSON itself or the same
`experiment` argument object as MCP.

Successful requests exit 0. An unreadable request file, invalid request,
refused project, bad checksum or failure to reproduce a saved result writes
an object with an `error` message and exits 2. A model refusal at a particular
airspeed is a valid result. Check `status` and `refusal` before using its numbers.

## MCP client

Configure the client to launch the project environment's Python interpreter
with arguments `["-m", "aerostudio.lab_mcp"]` over stdio. Install Studio into
that interpreter or use the repository root as the process working directory.
The server uses the MCP 2025-11-25 handshake and advertises the seven operations
as read-only tools. Pass the same argument objects as for the CLI. A successful
tool call returns the result in `structuredContent` and as serialized JSON in
`content`. A refused project returns a tool error with a message. The client
supplies all project or experiment data inline. The server exposes no path arguments,
command execution or network transport.
[Lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)
· [Stdio transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports#stdio)

For Aerodynamics, send the complete `.aero` JSON object under `experiment`,
including its version and checksum. Clients that reformat numbers can send
the original UTF-8 file contents as a JSON string under the same key. This
preserves distinctions such as `1.0` and `1` that affect the checksum. For
example, a Python client can construct the arguments as follows.

```python
from pathlib import Path

arguments = {"experiment": Path("experiment.aero").read_text(encoding="utf-8-sig")}
```

The client reads its own file. The server treats source names in the experiment
as labels. A saved log can include measured signals and source names. Review
these before sending the experiment to a client. Use the CLI for files too
large for a single MCP message.

## Aerodynamics results

Each operation checks the experiment checksum and accepts version 1 or 2.
Version 1 has all optional limits off. `experiment_sha256` identifies the
saved contents. `verified` lists the saved results this operation reproduced.
Each operation checks its part of the experiment, leaving the other workspaces,
display settings and unrelated results unchecked. A checksum alone cannot
prove the source of a measurement or when a prediction was made.

- `endurance` returns the [chain](endurance.md) at the saved airspeed, including
  its `summary` and `steps` with units, basis and source. Each point in `sweep`
  carries its own result or refusal. The best endurance and range speeds
  come from the chain's ordinary speed sweep. Drive checks are reported
  separately. Use `design_sweep` or `design_search` to enforce the optional limits.
  If the experiment contains `endurance_band`, the same seed, spread and draw
  count reproduce the [bands](uncertainty.md#electric-endurance-bands) and refusal counts.
- `flight_power` returns the [flight comparison](flight-power.md) with its
  per-speed errors, fit and withheld predictions. A bundled flight uses its
  published aircraft. A missing log gives `status` of `no_log`. The separate
  `validation` result, when present, replays the frozen prediction, the flight A
  fit and any flight B test. Flight B is scored without refitting. If it
  [repeats flight A](flight-power.md#test-a-prediction-on-a-second-flight),
  `warnings` says that the test is not independent. It also says when Studio has
  corrected a bundled aircraft's data since the file was saved, in which case
  `comparison` holds the new figures. A missing measurement or
  unsupported prediction is `null`. `measurement_notes` lists the
  [evidence checks](matched-flight-validation.md#automatic-checks-in-050), which
  change no score.
- `design_sweep` returns the [grid](design-sweeps.md) in row order. The
  `inputs` list names the two quantities and units for each row's `values`
  and for `best_values`. Each design gives its evaluated performance, limit
  violations, warnings or model refusal. For an infeasible design the displayed
  flight shows the best speed before applying limits, or the chosen fixed
  speed. Its violations apply to that speed. If no design qualifies, `status`
  is `no_feasible_design` and `best_values` is `null`. A saved draft with valid
  values runs once and returns `fresh_run` set to true and an empty `verified`
  list. An unfinished draft returns `status` of `draft` and the reason.

- `design_search` repeats the full [bounded search](design-sweeps.md#search-between-the-entered-bounds)
  and compares the result with the saved record. Methods 2 and 3 record each restart
  in `starts`, including the first design, best design and number of new evaluations.
  An exhaustive run has no restarts. Method 3 makes none with 10 or fewer designs, or
  when every design but the last two was refused. Earlier method 1 files omit this field.
  Opening the desktop file checks
  the reported designs only. The `score` field ranks larger values first.
  Endurance is in minutes and range in km. Negate the score for mass in kg or
  power in W. A missing search is an error.

## Systems results

- `api_version` identifies the result format and `solver_version` identifies the
  model. `units` maps each summary, sample and scenario field with a physical
  quantity to its unit. Equipment parameter units are in the catalogue records.
- Each project result includes the existing Studio `project` and `study_model`
  fingerprints plus a `model_sha256` for the canonical `model_inputs()` object.
  The SHA-256 covers effective ratings, solver constants, solver version, and the
  complete electrical and thermal scenario including fault, onset and ambient
  temperature. The study fingerprint follows the study recipe convention, where
  the model fingerprint uses only the scenario duration.
- `evidence` identifies the model assumptions, validity limits, scenario and
  installed sources. Changed ratings carry the `project override` basis and any
  supplied note. Runs include battery range warnings when applicable.
- `run` returns peak bay temperature (°C), unserved energy (Wh) and final
  state of charge (%), with optional event-aware samples. `evidence` returns
  provenance and fingerprints without executing a run.
- Each project result reports `storage_present`. If enabled installed storage
  capacity is zero, charge values are `null` in the summary and samples.
- `compare` returns each run with its own evidence and fingerprints, plus
  candidate minus baseline for each summary quantity. The final state of charge
  delta is in percentage points and is `null` if either case has no storage.
  Deltas compare the two complete runs,
  even if their durations differ. For a controlled comparison, keep the same
  duration and change only the scenario input you are testing.
