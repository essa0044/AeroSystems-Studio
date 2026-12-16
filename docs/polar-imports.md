# Polar imports (roadmap 4.3, part 2)

**Import polar…** in the Aerodynamics toolbar reads XFOIL, XFLR5 and flow5 7.59 text polar files or a Studio NeuralFoil bridge and draws them on the measured E387 chart as a violet dashed line, with its own legend entry. **Clear polar** removes it. The reader is `read_polar(raw, name)` in `aerostudio/polar_import.py`, and the comparison is `compare_with_tunnel()` in the same file.

A computed polar is a model result, not a measurement. The overlay shows how far the model lies from the wind-tunnel polar; it does not say which of the two is right.

Once a polar is imported, **Section data** appears beside **Import polar…**. Choosing **Imported polar (computed)** makes the wing study and the endurance chain use the polar instead of the tunnel data, within 10 % of its Reynolds number and inside its angles; the chain then labels the profile drag **model**, "Computed by XFOIL 6.99 at Re 200,000…". The [E387 wing study guide](aerodynamics-data.md#imported-polar-as-the-section-data) gives the rules and the reason for the tolerance, and the [endurance guide](endurance.md#worked-example-an-imported-polar) a worked example.

This guide is about airfoil section polars. For the drag polar of a complete aircraft, see [whole-aircraft polars](aircraft-polars.md).

## Formats and sources

Each layout was derived from the tool's own source code, not from sample files alone.

| Format | Recognised by | Columns | Source cited in the module |
| --- | --- | --- | --- |
| XFOIL polar save file (OPER, PACC) | first line `XFOIL Version x.y` | 6.97: `alpha CL CD CDp CM Top_Xtr Bot_Xtr`. 6.99 adds `Top_Itr Bot_Itr` and a second Ncrit | `iopol.f` `POLWRIT`, with the default columns of `xfoil.f` (`IPOL`, `JPOL`) and `PINDEX.INC` |
| XFLR5 polar text export | first line `xflr5 vx.y.z` | `alpha CL CD CDp Cm Top Xtr Bot Xtr Cpmin Chinge XCp`; a row has only 8 values when the transition columns were not computed | `Polar::ExportPolar` in XFLR5 6.10.04 |

Where each layout was confirmed (checked on 14 December 2026; every routine was found and writes the layout the module reads):

| Tool and version | Repository | Commit | Files and routines |
| --- | --- | --- | --- |
| XFOIL 6.97 | [RobotLocomotion/xfoil](https://github.com/RobotLocomotion/xfoil), a CMake fork of Mark Drela's source | `d11a1544b53623c01bb3b0cceb5862311be0e1f8` | `src/iopol.f` `POLWRIT` (header line `Mach = ... Re = ... Ncrit = ...`, one Ncrit), `src/xfoil.f` (`VERSION = 6.97`, `IPOL` = alpha, CL, CD, CDp, CM and `JPOL` = transition), `src/PINDEX.INC` (names, `Top_` and `Bot_` prefixes on the side data) |
| XFOIL 6.99 | [nolankucd/Xfoil-for-Mac](https://github.com/nolankucd/Xfoil-for-Mac), a macOS fork of Drela's source | `bcf654079f0ad746be5d195fd417509068b5d57d` | the same three files: `VERSION = 6.99`, `POLWRIT` writes `ACRIT(1)` and `ACRIT(2)` in its `Ncrit =` line, `JPOL(2) = JTI` and `Itr` in `PINDEX.INC` add `Top_Itr` and `Bot_Itr` |
| XFLR5 6.10.04 | [subprotocol/xflr5](https://github.com/subprotocol/xflr5), a GitHub copy of the XFLR5 6.10 source (upstream is on SourceForge) | `dc0c97faf6ea7d156758dce10274146cee455c1f` | `xflr5-6.10/src/objects/Polar.cpp` `Polar::ExportPolar` (header text, the `xtrf` and `Ncrit` lines, and the transition columns written only when `m_XTr1[j] < 990`), `src/params.h` (`VERSIONNAME "xflr5 v6.10.04"`) |

All three are forks or copies, not the authors' own distributions: Drela publishes XFOIL as downloads at web.mit.edu/drela/Public/web/xfoil/ and XFLR5 is developed on SourceForge. If a fork's source ever differs from the release, the original release wins.

Fields kept: tool, tool version, airfoil name, Reynolds number, Mach number, Ncrit (one per side for XFOIL 6.99), forced transition locations (xtrf), and every point (alpha, CL, CD, CDp, CM, Top_Xtr, Bot_Xtr). The alpha range of the points is the validity range. The file name and SHA-256 are kept. Rows out of order are sorted, with a warning.

Refusals name the file and the line. Studio refuses: an unknown first line; files over 2 MB; a multi-element polar; a Reynolds number that varies with CL (type 2 or 3), because there is no single Re to compare at; Re = 0 (inviscid); a fixed-angle XFLR5 polar (Re sweep); the XFLR5 CSV export; unexpected columns; a repeated alpha; a CD that is not positive; a row with the wrong number of values; and a file with no rows. A Mach number that varies with CL is accepted with a warning.

## Comparison method

The measured side is the lab's interpolated E387 polar at the imported polar's Reynolds number (see [aerodynamics-data.md](aerodynamics-data.md)): cl linear in angle and drag interpolated in logarithms between the two bracketing tunnel runs. For each computed angle inside the measured curve's angle range, Studio takes computed minus measured CL and CD. Positive means the computed value is higher. It reports, for each of CL and CD, the mean difference and the difference of largest size with its angle. Nothing is compared outside the tunnel runs or outside the measured angles.

Studio warns when the Reynolds number is outside the tunnel runs, when the computed and measured angles do not overlap (in both cases nothing is compared and the polar is still drawn), when the airfoil name does not mention E387, and when the measured curve is too steep to interpolate between two compared angles.

## Worked example

`examples/design-tools/e387-xfoil-polar-sample.txt` and `e387-xflr5-polar-sample.txt` are synthetic files written for Studio in each tool's layout. They are not XFOIL or XFLR5 output and have no physical meaning, so the numbers below show the method only.

| Sample | Re | Compared | CL, computed − measured | CD, computed − measured |
| --- | --- | --- | --- | --- |
| XFOIL 6.99, Ncrit 9, −5° to 12° | 200,000 (tunnel runs 199,604 and 299,856) | 14 angles, −3° to 10° | mean −0.0257, largest −0.0632 at 8° | mean −0.00289, largest −0.00833 at 10° |
| XFLR5 6.10.04, Ncrit 9, −2° to 12° | 300,000 (tunnel runs 299,856 and 458,992) | 25 angles, −2° to 10° | mean −0.0262, largest −0.0696 at 7.5° | mean −0.00196, largest −0.00795 at 10° |

Both were computed by running `compare_with_tunnel()` on the sample files.

## Not supported

- **flow5 stability files and other versions.** The 7.59 source-grounded 2D text polar is supported; 3D operating-point exports and other versions are not.
- Blending two imported polars at different Reynolds numbers. One polar is used at a time, near its own Reynolds number.

## Studio NeuralFoil bridge

NeuralFoil is a Python library, not a native polar file format. Studio accepts a **Studio-owned** JSON bridge identified by `aerostudio.neuralfoil.v1`; this is not a NeuralFoil export format. The upstream [NeuralFoil README](https://github.com/peterdsharpe/NeuralFoil) documents `get_aero_from_dat_file` and its dictionary of arrays. [Its implementation](https://github.com/peterdsharpe/NeuralFoil/blob/master/neuralfoil/main.py) documents the inputs and output keys. The optional generator `tools/neuralfoil_bridge.py` calls that function and writes one row per requested angle. It requires separately installed NeuralFoil and AeroSandbox; the Studio application and importer do not. Example invocation, after installing NeuralFoil in a separate Python environment:

```text
python tools/neuralfoil_bridge.py path/to/e387.dat output.json
```

The script's deliberately fixed demo conditions are Reynolds 200,000, Ncrit 9, transition trips x/c 1 on each surface, xlarge network, and angles −4° through 10° at 1° intervals. Modify the script explicitly for another study. The library function used has no Mach input and is treated as incompressible, represented in Studio by Mach 0. Bridge rows carry alpha in degrees, dimensionless CL/CD/CM, dimensionless transition x/c and `analysis_confidence`. Pressure drag is unavailable and remains unknown, not zero. All output rows are retained, including low-confidence ones, and the importer shows the confidence range; confidence is a model indicator, not a calibrated probability or measured error. Non-finite, invalid, duplicate, or nonpositive-drag rows cause a clear refusal rather than being silently removed. The bridge records model and dependency versions, airfoil name, geometry SHA-256 and inputs. It does not preserve NeuralFoil's additional boundary-layer arrays, and does not provide a prediction interval or an experimental measurement.

`examples/design-tools/e387-neuralfoil-studio.json` is actual output from NeuralFoil 0.3.3 and AeroSandbox 4.2.10, generated with the script from [UIUC E387 coordinates](https://m-selig.ae.illinois.edu/ads/coord/e387.dat) (input bytes SHA-256 `98aa8a4076edbfd1c52e3a2d0cf17b1ef1cbc51ae5da3ab8e5361047b89ee523`). The JSON SHA-256 is `9519ebcfb1c80fe5a0fd38a06d5d4965c7c781f404c4c3a460b62f662f0d978f`. These are computed results; coordinate and wind-tunnel model geometry are not established as identical. The file is an example, not independent validation of NeuralFoil. Select it with **Import polar…** like other supported polars.

flow5 documents a binary `.xfl` exchange with XFLR5 but no sufficiently verified standalone text layout was found. Studio does not claim to read flow5 output; an XFLR5 text export separately produced after an appropriate exchange can be imported under the existing XFLR5 rules.
## flow5 7.59 airfoil polar text

Studio also reads the fixed-Reynolds-number text export from flow5 source version 7.59. The implementation is grounded in the upstream [Polar::exportToString](https://github.com/techwinder/flow5/blob/66031cf70c57454f56dd2be7add6d682f87eedd1/flow5-lib/objects2d/foilobjects/polar.cpp) and [versionName](https://github.com/techwinder/flow5/blob/66031cf70c57454f56dd2be7add6d682f87eedd1/flow5-lib/utils/fl5core.cpp) at commit `66031cf70c57454f56dd2be7add6d682f87eedd1`, whose `fl5core.h` declares 7.59. The first line is `flow5 v7.59`; its full text header, fixed-Re columns and optional transition values match the XFLR5 text layout already handled by Studio. Files with missing transitions are accepted, retaining them as unknown. CSV, data-only exports, variable-Re or fixed-angle sweeps, and other flow5 versions are refused; no native binary `.xfl` project is read. Tests reconstruct this layout from the upstream formatting code with synthetic values; they are not claimed as generated output from a running flow5 executable. Source version 7.59 is a source snapshot, not a claim about a released binary.

The 7.59 `PlaneOpp::exportMainDataToString` writes an `NP.x(unit)` value and stability derivatives, but the inspected operating-point export does not supply all the reference area, span, chord and Mach that the existing neutral-point record needs. XFLR5 6.10.04 `Miarex.cpp` similarly writes XNP in its operating-point export without a complete explicit reference geometry. Neither format is accepted as a stability input; a plotted derivative or zero/default NP must not be treated as a verified neutral point. The separate 2D airfoil polar support does not imply 3D stability support.
