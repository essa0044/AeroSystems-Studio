# Importing results from design tools

Studio can read stability results from two external vortex-lattice programs, AVL and VSPAERO, and use the neutral point they give for the [static margin](static-margin.md) of the synthetic airframe. This is the first part of roadmap item 4.3. Each import keeps its tool, version, run case, source file and SHA-256, and Studio warns when the run lies outside the range where its derivatives are valid.

The imported values describe whatever model the tool was given. They apply to the synthetic teaching airframe only as far as that model matches it. Consult the aircraft's approved data for real loading limits.

## Where Studio uses it

1. In **Configuration**, open **Stability and inertia**, choose **Import neutral point…** and pick the tool's output file.
2. The dialog shows the tool, the run case and the neutral point. **Sources and method** holds the rest of what the file says: the moment reference (AVL `Xref`, VSPAERO `Xcg_`), the reference area, chord and span, the flight condition and the derivatives. Neither format states the tool version or its length unit, so the dialog asks for both. It also asks for the station of the tool's origin in Studio.
3. The dialog converts the neutral point and the moment reference to Studio stations as you type, and repeats any validity warnings. **OK** stays disabled while the neutral point would lie outside the 8 m airframe.

The readout then shows both neutral points and says which one the margin uses, for example `Static margin +16.5 % MAC from the imported neutral point · imported 3.580 m (AVL 3.40, run 'cruise', Xnp 0.84 m) · Studio lattice 3.615 m`. The ▲ under the station scale marks the imported point. **Use Studio lattice** returns to the computed neutral point. **Explore model → Mass and balance** names the source at every depth: **Engineering** lists the tool's values, the source file and the warnings, and **Equations** shows the conversion and the tool's own formula.

## Supported formats

| Tool | Output | How it is written | Studio recognises it by |
| --- | --- | --- | --- |
| AVL | Stability-axis derivatives | `ST` command of the `OPER` menu, written by the subroutine `DERMATS` | the line `Vortex Lattice Output -- Total Forces` |
| VSPAERO | `<case>.stab` | a stability run (`-stab`), written by `CalculateStabilityDerivatives()` | a line that starts with `Sref_` |

Studio read each layout from the tool's source code:

- **AVL 3.32**, Mark Drela and Harold Youngren, from the mirror [RobotLocomotion/avl](https://github.com/RobotLocomotion/avl) at commit `b67837fa737afdf7a56655b044242619246b3ada`: `src/aoutput.f`, subroutines `OUTTOT` (FORMAT 200 to 221) and `DERMATS` (FORMAT 7004 to 8402); `src/aoper.f` for the `ST` command.
- **VSPAERO 7.2.2**, in [OpenVSP/OpenVSP](https://github.com/OpenVSP/OpenVSP) at commit `db456f703b28991c9fe269a393a297ef12c030aa` (OpenVSP 3.57.1): `src/vsp_aero/Solver/vspaero.C`, functions `FiniteDifference_StabilityAndControlSolve()` and `CalculateStabilityDerivatives()`; `src/vsp_aero/Solver/VSP_Solver.C`, `VSP_SOLVER::WriteCaseHeader()`.

| Field | AVL line | VSPAERO line |
| --- | --- | --- |
| Tool version | not written; entered in the dialog | not written; entered in the dialog |
| Run case or title | `Run case:` and `Configuration:` | the case name, which is the file's stem |
| Reference area, chord, span | `Sref =`, `Cref =`, `Bref =` | `Sref_`, `Cref_`, `Bref_` (units `Lunit^2`, `Lunit`) |
| Moment reference X | `Xref =` | `Xcg_` |
| Mach number, alpha, beta (°) | `Mach  =`, `Alpha =`, `Beta  =` | `Mach_`, `AoA_`, `Beta_` |
| CL | `CLtot =` | row `CL`, column `Total` |
| CLα, Cmα (per radian) | `CLa =`, `Cma =` | rows `CL` and `CMm`, column `Alpha` |
| Neutral point X | `Neutral point  Xnp =` | `X_np` |

Both tools compute the neutral point the same way: `Xnp = Xref − (Cmα / CLα) · cref`. AVL does it in `DERMATS` (`XNP = XYZREF(1) - CREF*CM_AL/CL_AL`), and VSPAERO as `X_np = SM · Cref_ + Xcg_`, with `SM = −CMm_α / CL_α`. Studio records the neutral point as `reported` when the file has the tool's line. If the line is missing but both derivatives are present, Studio derives it with the same formula, records it as `derived` and warns. When the file reports the point, Studio still derives it and warns if the two differ by more than 0.1 % of the reference chord, which is far more than the printed digits allow.

Neither file states a physical length unit. AVL prints lengths in whatever unit its geometry file used, and VSPAERO labels them only `Lunit`. Neither prints its version: AVL shows it only in its start-up banner, and VSPAERO only on the console. The dialog therefore asks for both. Both tools measure X aft, AVL in its geometry axes and VSPAERO in the OpenVSP model's axes. AVL's stability-axis orientation line changes the signs of some printed coefficients but not `Xref` or `Xnp`.

A file can hold more than one result. AVL's `ST` offers to append a new output to an existing file (`GETFILE` in `src/aoper.f`), and VSPAERO writes one block, each opening with a line of asterisks, for every Mach number, angle of attack and sideslip. For such a file, **Import neutral point…** first lists the results and asks which to use. Each entry gives the result's number, run case, Mach, alpha, beta and CL, and the line it starts on, for example `Result 2 of 3, run case 'climb', Mach 0.15, alpha 4°, beta 0°, CL 0.415, from line 68`. A result that Studio cannot read is listed as unreadable, with the reason, and is refused only if you choose it. **Cancel** leaves the project unchanged. A file with one result goes straight to the dialog, as before. The dialog's file line names the chosen result (`File runs.st, result 2`), its warnings say which result was read (`The file holds 3 AVL outputs; Studio read result 2 of 3, run case 'climb', …`), and the project keeps the choice.

## Refusals

Studio refuses a file, naming the file and, where there is one, the line, when:

- the file is over 2 MB;
- the format is unknown, or an AVL file has no `Stability-axis derivatives...` section, which means it was written by `FT` rather than `ST`;
- a required line is missing. With no neutral point and no `Cma =` (or `CMm`) line, the message says that the point cannot be derived either;
- a value is not a finite number: `NaN`, `Infinity`, `nan`, `inf`, or a Fortran field of asterisks, which AVL prints when a value does not fit;
- CLα is zero or negative, or the reference area, chord or span is not positive. A neutral point needs lift that grows with angle of attack.

## Converting to Studio stations

Studio stations are metres aft of the nose. With the length unit `u` in metres (m 1, cm 0.01, mm 0.001, in 0.0254, ft 0.3048, exact by definition) and the station `x_origin` of the tool's origin in Studio:

`x_NP = x_origin + X_np × u`

Moment references convert the same way, so the dialog's converted `Xref` shows whether the origin is right: a tool model with its moment reference at the empty airframe's CG should give 3.150 m. The static margin keeps Studio's own reference chord, the wing's MAC of 2.612 m, so `SM = (x_NP − x_CG) / c̄` as in the [static margin guide](static-margin.md).

## Validity warnings

| Warning | When | Why |
| --- | --- | --- |
| Mach number | Mach above 0.3 | Compressibility changes the derivatives, and Studio's own lattice is incompressible. |
| Angle of attack | \|alpha\| above 10° | Linear vortex-lattice derivatives lose validity as the wing nears stall. |
| Sideslip | \|beta\| above 5° | The derivatives describe a sideslipping aircraft. |
| Reference area, chord or span | more than 5 % from the synthetic wing's 28.60 m², 2.612 m MAC or 11.00 m span, after unit conversion | The tool modelled another wing, or the unit is wrong. |
| Neutral point | reported and derived values disagree, or the point is derived | The file may have been edited or cut short. |
| Several results | more than one output or case in the file | The file holds other results. The warning names the one you chose, for example result 2 of 3, with its run case, Mach, alpha, beta, CL and first line. |

The dialog also refuses a neutral point outside the 8 m airframe, which usually means a wrong unit or origin.

## Worked example

Two small samples in [`examples/design-tools/`](../examples/design-tools/) follow the tools' layouts exactly. Both were written for Studio, not by the tools, and say so: the AVL sample in its configuration title, the VSPAERO sample in a comment line at the top. Their numbers describe the synthetic wing and tail with a fuselage, which moves the neutral point forward of Studio's 3.615 m.

| Sample | Tool frame | Unit | Origin's station | Tool Xnp | Studio station | Empty airframe margin |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| [`avl-synthetic-airframe.st`](../examples/design-tools/avl-synthetic-airframe.st), run `cruise` | origin at the wing root leading edge | m | 2.740 m | 0.84 | 3.580 m | 16.5 % MAC |
| [`vspaero-synthetic-airframe.stab`](../examples/design-tools/vspaero-synthetic-airframe.stab) | origin at the nose | ft | 0 m | 11.7782 | 3.590 m | 16.8 % MAC |

1. In **Project → Open project…**, choose `cg-loading-bench.json` from the Examples folder. Its 69 kg test mass puts the CG on the 3.45 m aft limit, a margin of 6.3 % MAC with Studio's lattice.
2. Choose **Import neutral point…** and the AVL sample. Under **Sources and method** the dialog shows `AVL Xref 0.41`. Enter version `3.40`, keep the unit `m` and set the origin's station to 2.74 m. The preview reads `Xnp 0.84 m → 3.580 m aft of the nose` and `Xref 0.41 m → 3.150 m`, so the AVL moment reference sits on the empty airframe's CG, and no reference warning appears.
3. Choose **OK**. The margin becomes `(3.580 − 3.450) / 2.612 = 4.98 %` MAC. It is shown as +5.0 % but lies below 5 %, so the low-margin warning appears: the fuselage that AVL modelled costs 1.3 % MAC.
4. Import the VSPAERO sample with the unit `ft` and an origin at 0 m. `11.7782153 ft × 0.3048 = 3.590 m`, and the margin is 5.4 % MAC. With the unit left at `m`, the dialog warns that the reference area, chord and span differ from the synthetic wing and keeps **OK** disabled, because 11.78 m lies outside the airframe.
5. Choose **Use Studio lattice** to return to 3.615 m and 6.3 % MAC.

## In the project file

The import is saved as one optional field, `imported_neutral_point`, after `emergency_target_min`. It holds every field above, with the chosen `length_unit` and `tool_version`, the parsing warnings, and `origin_station_m`. When the file holds several results, it also holds `result_number`, the chosen result's place in the file, counted from 1. An import from a file with one result has no such key, so it saves byte for byte as before the choice existed. Studio checks the field when it opens the file and refuses an unknown tool or unit, a number that is not finite, a malformed SHA-256, a `result_number` that is not a whole number of at least 1, or a station outside the airframe.

A project with this field needs at least schema 4. A [shared electric aircraft](shared-aircraft.md) uses schema 5. Without either feature, the same schema 2 or 3 bytes and fingerprints are retained. Studio still reads schemas 1 to 3. An older Studio refuses a schema 4 file as newer than it reads. The import does not enter `simulate()`, so `SOLVER_VERSION` and study fingerprints are unchanged.

## Not yet supported

- For **2D airfoil polars**, use **Import polar…** in Aerodynamics, not **Import neutral point…**. See [supported polar layouts](polar-imports.md).

### XFLR5 and flow5 operating-point exports

Studio identifies the operating-point text and CSV layouts shown in the pinned
[XFLR5 6.10.04 `QMiarex::OnExportCurWOpp`](https://github.com/subprotocol/xflr5/blob/dc0c97faf6ea7d156758dce10274146cee455c1f/xflr5-6.10/src/miarex/Miarex.cpp)
and [flow5 7.59 `PlaneOpp::exportMainDataToString`](https://github.com/techwinder/flow5/blob/66031cf70c57454f56dd2be7add6d682f87eedd1/flow5-lib/objects3d/analysis3d/planeopp.cpp)
sources. XFLR5 includes an `XNP` field; flow5 includes `NP.x` beside its centre-of-pressure columns.
Neither inspected export supplies the complete reference geometry, pitching-moment reference and flight-condition
data that Studio's stability comparison requires. In particular, airspeed alone does not establish Mach;
the printed neutral point is not a substitute for the reference data or derivative conventions.

**Import neutral point…** names the recognized format and the missing context, then refuses the import without
changing the current comparison. Studio does not substitute its own wing geometry, assume Mach zero or import a
printed zero as a neutral point. For a comparison, export AVL stability derivatives with **ST**, or a VSPAERO
`.stab` file for the same aircraft and flight condition. A filename change, multi-case selection or the
working 2D polar import does not make these 3D files valid stability results. Other operating-point layouts and
binary project files are not supported.
- NeuralFoil results.
- AVL's body-axis derivatives (`SB`) and other AVL outputs, and VSPAERO's `.adjoint.stab`, `.aerocenter.stab`, `.polar` and `.history` files, whose layouts differ.
- Lateral and control derivatives. Studio reads only what the static margin needs.
