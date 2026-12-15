# Headless Systems lab

Run the same electrical and thermal model as the **Systems lab** workspace through
the CLI or a local MCP client. Both interfaces use Studio's versioned project
format and catalogue. [Model evidence and assumptions](model-evidence.md#systems-lab-and-trade-studies)

## Requests

| Operation | Required arguments | Optional arguments |
| --- | --- | --- |
| `run` | `project`, an inline Studio project object | `include_samples` |
| `compare` | `baseline` and `candidate`, two inline Studio project objects | `include_samples` |
| `evidence` | `project`, an inline Studio project object | |

`include_samples` defaults to false. Set it to true for the solver's time series.
Projects use the same schema versions, installation limits and scenario ranges as
the desktop app. The request limit is 1 MiB of UTF-8 JSON, including the JSON-RPC
envelope for MCP. Duplicate object keys and non-finite numbers are refused.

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

Successful requests write one JSON object to stdout and exit 0. An unreadable
request file, invalid request or refused project writes an object with an
`error` message and exits 2.

## MCP client

Configure the client to launch the project environment's Python interpreter
with arguments `["-m", "aerostudio.lab_mcp"]` over stdio. Install Studio into
that interpreter or use the repository root as the process working directory.
The server uses the MCP 2025-11-25 handshake and advertises the three operations
as read-only tools. Pass the same argument objects as for the CLI. A successful
tool call returns the result in `structuredContent` and as serialized JSON in
`content`. A refused project returns a tool error with a message. The client
supplies all project data inline. The server exposes no path arguments,
command execution or network transport.
[Lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)
· [Stdio transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports#stdio)

## Results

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
