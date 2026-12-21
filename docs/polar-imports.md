# Polar imports (roadmap 4.3, part 2)

**Import polar…**, under **Use your own data** in the **Wing** step of Aerodynamics, reads XFOIL, XFLR5 and flow5 text polar files or a Studio NeuralFoil bridge and draws them on the measured E387 chart as a violet dashed line, with its own legend entry. **Clear polar** removes it. The reader is `read_polar(raw, name)` in `aerostudio/polar_import.py`, and the comparison is `compare_with_tunnel()` in the same file.

A computed polar is a model result, not a measurement. The overlay shows how far the model lies from the wind-tunnel polar; it does not say which of the two is right.

Once a polar is imported, **Section data** appears among the wing's inputs. Choosing **Imported polar (computed)** makes the wing study and the endurance chain use the polar instead of the tunnel data, within 10 % of its Reynolds number and inside its angles; the chain then labels the profile drag **model**, "Computed by XFOIL 6.99 at Re 200,000…". The [E387 wing study guide](aerodynamics-data.md#imported-polar-as-the-section-data) gives the rules and the reason for the tolerance, and the [endurance guide](endurance.md#worked-example-an-imported-polar) a worked example.

This guide is about airfoil section polars. For the drag polar of a complete aircraft, see [whole-aircraft polars](aircraft-polars.md).

## Formats and sources

Each layout was derived from the tool's own source code, not from sample files alone.

| Format | Recognised by | Columns | Source cited in the module |
| --- | --- | --- | --- |
| XFOIL polar save file (OPER, PACC) | first line `XFOIL Version x.y` | 6.97: `alpha CL CD CDp CM Top_Xtr Bot_Xtr`. 6.99 adds `Top_Itr Bot_Itr` and a second Ncrit | `iopol.f` `POLWRIT`, with the default columns of `xfoil.f` (`IPOL`, `JPOL`) and `PINDEX.INC` |
| XFLR5 polar text export | first line `xflr5 vx.y.z` | `alpha CL CD CDp Cm Top Xtr Bot Xtr Cpmin Chinge XCp`; a row has only 8 values when the transition columns were not computed | `Polar::ExportPolar` in XFLR5 6.10.04 |
| flow5 polar text export | first line `flow5 vx.yz` | as for XFLR5 | `Polar::exportPolar` in flow5 7.53, `Polar::exportToString` in 7.54 to 7.59 |

Where each layout was confirmed (checked on 14 December 2026; every routine was found and writes the layout the module reads):

| Tool and version | Repository | Commit | Files and routines |
| --- | --- | --- | --- |
| XFOIL 6.97 | [RobotLocomotion/xfoil](https://github.com/RobotLocomotion/xfoil), a CMake fork of Mark Drela's source | `d11a1544b53623c01bb3b0cceb5862311be0e1f8` | `src/iopol.f` `POLWRIT` (header line `Mach = ... Re = ... Ncrit = ...`, one Ncrit), `src/xfoil.f` (`VERSION = 6.97`, `IPOL` = alpha, CL, CD, CDp, CM and `JPOL` = transition), `src/PINDEX.INC` (names, `Top_` and `Bot_` prefixes on the side data) |
| XFOIL 6.99 | [nolankucd/Xfoil-for-Mac](https://github.com/nolankucd/Xfoil-for-Mac), a macOS fork of Drela's source | `bcf654079f0ad746be5d195fd417509068b5d57d` | the same three files: `VERSION = 6.99`, `POLWRIT` writes `ACRIT(1)` and `ACRIT(2)` in its `Ncrit =` line, `JPOL(2) = JTI` and `Itr` in `PINDEX.INC` add `Top_Itr` and `Bot_Itr` |
| XFLR5 6.10.04 | [subprotocol/xflr5](https://github.com/subprotocol/xflr5), a GitHub copy of the XFLR5 6.10 source (upstream is on SourceForge) | `dc0c97faf6ea7d156758dce10274146cee455c1f` | `xflr5-6.10/src/objects/Polar.cpp` `Polar::ExportPolar` (header text, the `xtrf` and `Ncrit` lines, and the transition columns written only when `m_XTr1[j] < 990`), `src/params.h` (`VERSIONNAME "xflr5 v6.10.04"`) |

All three are forks or copies, not the authors' own distributions: Drela publishes XFOIL as downloads at web.mit.edu/drela/Public/web/xfoil/ and XFLR5 is developed on SourceForge. If a fork's source ever differs from the release, the original release wins. flow5's layout was confirmed in its own repository and with the program itself ([below](#flow5-airfoil-polar-text)).

Fields kept: tool, tool version, airfoil name, Reynolds number, Mach number, Ncrit (one per side for XFOIL 6.99), forced transition locations (xtrf), and every point (alpha, CL, CD, CDp, CM, Top_Xtr, Bot_Xtr). The alpha range of the points is the validity range. The file name and SHA-256 are kept. Rows out of order are sorted, with a warning.

Studio leaves out a row whose CD is less than that of laminar flow along both sides of a flat plate, 2.656/√Re (Blasius), and a warning names the angles. XFOIL, which XFLR5 and flow5 contain, can settle on such a false solution: flow5 7.58 gave the E387 a CD of 0.0034 at Re 60,000 and −3.75°, where the plate has 0.0108. It did so in 11 of 200 polars computed for this guide, always at −2.5° or below. NeuralFoil's rows are all kept.

Refusals name the file and the line. Studio refuses: an unknown first line; files over 2 MB; a multi-element polar; a Reynolds number that varies with CL (type 2 or 3), because there is no single Re to compare at; Re = 0 (inviscid); a fixed-angle XFLR5 polar (Re sweep); the XFLR5 CSV export; unexpected columns; a repeated alpha; a CD that is not positive; a row with the wrong number of values; and a file with no rows, or with false solutions only. A Mach number that varies with CL is accepted with a warning.

## Comparison method

The measured side is the lab's interpolated E387 polar at the imported polar's Reynolds number (see [aerodynamics-data.md](aerodynamics-data.md)): cl linear in angle and drag interpolated in logarithms between the two bracketing tunnel runs. For each computed angle inside the measured curve's angle range, Studio takes computed minus measured CL and CD. Positive means the computed value is higher. It reports, for each of CL and CD, the mean difference and the difference of largest size with its angle. Nothing is compared outside the tunnel runs or outside the measured angles. The files give Re in thousands, so 459,000 counts as the run at 458,992.

Studio also compares the CD at the same CL, at 0.2, 0.4, 0.6, 0.8 and 1.0, as a percentage of the measured value. Between them the difference can be larger. This is what matters to a wing that must carry a given weight. At the same angle, too little drag in the middle of a polar and too much near the stall can cancel in the mean. Both sides are taken at the lowest angle that gives the lift. A CL that one side does not reach, or that lies in a jump of the measured curve, is left out.

Studio warns when the Reynolds number is outside the tunnel runs, when the computed and measured angles do not overlap (in both cases nothing is compared and the polar is still drawn), when the airfoil name does not mention E387, and when the measured curve is too steep to interpolate between two compared angles.

## Worked example

`examples/design-tools/e387-xfoil-polar-sample.txt` and `e387-xflr5-polar-sample.txt` are synthetic files written for Studio in each tool's layout. They are not XFOIL or XFLR5 output and have no physical meaning, so the numbers below show the method only.

| Sample | Re | Compared | CL, computed − measured | CD, computed − measured |
| --- | --- | --- | --- | --- |
| XFOIL 6.99, Ncrit 9, −5° to 12° | 200,000 (tunnel runs 199,604 and 299,856) | 14 angles, −3° to 10° | mean −0.0257, largest −0.0632 at 8° | mean −0.00289, largest −0.00833 at 10° |
| XFLR5 6.10.04, Ncrit 9, −2° to 12° | 300,000 (tunnel runs 299,856 and 458,992) | 25 angles, −2° to 10° | mean −0.0262, largest −0.0696 at 7.5° | mean −0.00196, largest −0.00795 at 10° |

Both were computed by running `compare_with_tunnel()` on the sample files.

`naca2412-flow5-polar.txt` is real output: flow5 7.58 computed it for the airfoil NACA 2412 at Re 200,000 and Ncrit 9. Over 28 angles from −3.5° to 10° its CL differs from the measured E387 polar by a mean of −0.0876 (largest −0.2225 at −3.5°) and its CD by a mean of −0.00162 (largest −0.00626 at 10°). Two airfoils are compared here, so this says nothing about flow5's accuracy, and Studio warns that the file does not mention E387.

## flow5 against the wind tunnel

On 17 December 2026 flow5 7.58 computed the E387 itself, from [UIUC's coordinates](https://m-selig.ae.illinois.edu/ads/coord/e387.dat), at the Reynolds numbers of the five tunnel runs. The polars are `e387-flow5-re060k.txt` to `e387-flow5-re459k.txt` in `examples/design-tools/`, with Ncrit 9, flow5's default, and 160 panels. The table gives computed minus measured CL at the measured angles, and the computed CD against the measured CD at the same CL. A dash marks the jump of the measured curve at Re 59,885, from CL 0.76 to 1.06.

| Re | CL at the same angle: mean, largest | CD at CL 0.2 | CD at CL 0.4 | CD at CL 0.6 | CD at CL 0.8 | CD at CL 1.0 |
| --- | --- | --- | --- | --- | --- | --- |
| 59,885 | +0.095, +0.333 at 7.1° | −4 % | −16 % | −40 % | – | – |
| 99,744 | +0.076, +0.116 at 6.2° | −14 % | −24 % | −33 % | −24 % | +1 % |
| 199,604 | +0.053, +0.080 at 6.2° | +0 % | −11 % | −14 % | −14 % | −12 % |
| 299,856 | +0.037, +0.055 at 4.2° | −2 % | −8 % | −10 % | −12 % | −13 % |
| 458,992 | +0.033, +0.043 at 2.0° | +0 % | −8 % | −9 % | −13 % | −13 % |

- **Drag at Re 200,000 and above:** 7 to 15 % too low at every CL from 0.3 to 1.0. The tunnel's four readings across the span differ by only 2 to 3 % (the median standard deviation of a row). The tunnel's total uncertainty is not in the data.
- **Drag at Re 60,000 and 100,000:** far too low in the middle of the polar, and worst between two columns of the table: by 55 % at Re 59,885 and CL 0.76, and by 34 % at Re 99,744 and CL 0.63. The measured drag rises steeply there, which is typical of a laminar separation bubble, and flow5 does not follow it. Do not size an aircraft with these two polars.
- **Drag near the stall** at Re 200,000 and above: too high at the same angle, by 23 to 30 % at the worst one, between 7° and 8.5°. This cancels the error in the middle, so the mean CD difference that Studio shows at Re 200,000 is only −0.0002.
- **Lift:** 0.03 to 0.05 too high on average at Re 200,000 and above. flow5 gives the same lift at an angle that is 0.3 to 0.8° smaller.

NeuralFoil, which learned from XFOIL, has a similar error for these coordinates and Ncrit 9: its drag is 10 to 17 % too low from CL 0.3 to 1.0 at Re 200,000.

**Ncrit decides much of this.** It sets how far disturbances grow before the flow turns turbulent. XFOIL's guide gives 9 for an average wind tunnel and 10 to 12 for a clean one, and UIUC's notes with the data call the turbulence of the tunnel minimal, without a number. The next table gives the lowest and the highest error of the CD at the same CL, from CL 0.3 to 1.0:

| Ncrit | Re 59,885 | Re 99,744 | Re 199,604 | Re 299,856 | Re 458,992 |
| --- | --- | --- | --- | --- | --- |
| 8 | −63 % to −21 % | −39 % to −7 % | −17 % to −11 % | −14 % to −9 % | −14 % to −3 % |
| 9 | −55 % to −11 % | −34 % to +1 % | −15 % to −9 % | −14 % to −8 % | −14 % to −7 % |
| 10 | −45 % to +0 % | −27 % to +11 % | −11 % to −7 % | −13 % to −6 % | −14 % to −7 % |
| 11 | −30 % to +18 % | −17 % to +27 % | −7 % to −4 % | −12 % to −5 % | −16 % to −5 % |
| 12 | +3 % to +52 % | +1 % to +52 % | −2 % to +0 % | −11 % to −2 % | −16 % to −4 % |

With Ncrit 12 (`e387-flow5-re200k-ncrit12.txt`) the drag at Re 200,000 is within 3 % of the tunnel's, though the lift stays too high. At Re 458,992 the drag is then still up to 16 % too low, and at the two lowest Reynolds numbers up to half too high. No value from 8 to 12 fits all five runs.

The default aircraft shows what this means for a design. At 15 m/s and Re 205,378 it flies 90.9 min with flow5's polar for Ncrit 9, 87.9 min with the one for Ncrit 12 and 87.7 min with the tunnel data ([worked example](endurance.md#worked-example-an-imported-polar)). Compute your own polar with both values to see how much your result depends on Ncrit. If you have measurements near your Reynolds number, use the value that fits them.

**Panels matter too.** UIUC's file has 61 points, which make 60 panels. The tables are for 160 panels on the same outline. With 60 panels and Ncrit 9 the drag at CL 1.0 and Re 458,992 is 39 % too high instead of 13 % too low, and flow5 finds no solution above 9°. Refine an airfoil before you analyse it, with **Foil → Active foil → Refine globally** or **Refine using XFoil** in flow5. A script (`flow5 -s`) ignores its own panel setting and uses the points of the file. With 200 or 240 panels the drag in the first table changes by 4 points or less.

The coordinates are those of the design. The wind-tunnel model may differ slightly from them, and the effect of that on the tables was not checked.

`python tools/flow5_e387.py path/to/flow5.exe path/to/e387.dat NEW_FOLDER` repeats the comparison with your flow5 in about 15 seconds. `--ncrit` and `--panels` set other values.

## Not supported

- **CSV polars from flow5, and its 3D operating-point exports**, such as stability results ([why](#flow5-airfoil-polar-text)). Export the airfoil polar as text.
- Blending two imported polars at different Reynolds numbers. One polar is used at a time, near its own Reynolds number.

## Studio NeuralFoil bridge

NeuralFoil is a Python library, not a native polar file format. Studio accepts a **Studio-owned** JSON bridge identified by `aerostudio.neuralfoil.v1`; this is not a NeuralFoil export format. The upstream [NeuralFoil README](https://github.com/peterdsharpe/NeuralFoil) documents `get_aero_from_dat_file` and its dictionary of arrays. [Its implementation](https://github.com/peterdsharpe/NeuralFoil/blob/master/neuralfoil/main.py) documents the inputs and output keys. The optional generator `tools/neuralfoil_bridge.py` calls that function and writes one row per requested angle. It requires separately installed NeuralFoil and AeroSandbox; the Studio application and importer do not. Example invocation, after installing NeuralFoil in a separate Python environment:

```text
python tools/neuralfoil_bridge.py path/to/e387.dat output.json
```

The script's deliberately fixed demo conditions are Reynolds 200,000, Ncrit 9, transition trips x/c 1 on each surface, xlarge network, and angles −4° through 10° at 1° intervals. Modify the script explicitly for another study. The library function used has no Mach input and is treated as incompressible, represented in Studio by Mach 0. Bridge rows carry alpha in degrees, dimensionless CL/CD/CM, dimensionless transition x/c and `analysis_confidence`. Pressure drag is unavailable and remains unknown, not zero. All output rows are retained, including low-confidence ones, and the importer shows the confidence range; confidence is a model indicator, not a calibrated probability or measured error. Non-finite, invalid, duplicate, or nonpositive-drag rows cause a clear refusal rather than being silently removed. The bridge records model and dependency versions, airfoil name, geometry SHA-256 and inputs. It does not preserve NeuralFoil's additional boundary-layer arrays, and does not provide a prediction interval or an experimental measurement.

`examples/design-tools/e387-neuralfoil-studio.json` is actual output from NeuralFoil 0.3.3 and AeroSandbox 4.2.10, generated with the script from [UIUC E387 coordinates](https://m-selig.ae.illinois.edu/ads/coord/e387.dat) (input bytes SHA-256 `98aa8a4076edbfd1c52e3a2d0cf17b1ef1cbc51ae5da3ab8e5361047b89ee523`). The JSON SHA-256 is `9519ebcfb1c80fe5a0fd38a06d5d4965c7c781f404c4c3a460b62f662f0d978f`. These are computed results; coordinate and wind-tunnel model geometry are not established as identical. The file is an example, not independent validation of NeuralFoil. Select it with **Import polar…** like other supported polars.

## flow5 airfoil polar text

Studio reads the text export of an airfoil polar with a fixed Reynolds number (type 1). Its first line is `flow5 v` and the version, and the rest is XFLR5's layout. [Polar::exportToString](https://github.com/techwinder/flow5/blob/66031cf70c57454f56dd2be7add6d682f87eedd1/flow5-lib/objects2d/foilobjects/polar.cpp), named `exportPolar` in 7.53, writes it with the same formats in the six releases from 7.53 (November 2025) to 7.58 (October 2026) and in the 7.59 source at commit `66031cf70c57454f56dd2be7add6d682f87eedd1`, which has not been released. Missing transitions are accepted and stay unknown.

On 17 December 2026 flow5 7.58 itself computed 30 polars, for two NACA airfoils at 15 Reynolds numbers, and Studio read each of them. On 18 December 2026 flow5 7.53 and 7.57 computed the same 30, and Studio read each of those too. `python tools/flow5_polars.py` repeats this with your flow5. [Its accuracy](#flow5-against-the-wind-tunnel) was checked with the E387. A later release is read as long as it keeps the layout; other headings are refused with the line.

CSV and data-only exports, polars with a varying Reynolds number or a fixed angle, and the binary project files (`.fl5` and `.xfl`) are refused. The files that flow5 7.53 wrote as CSV for airfoil polars held the text layout, so Studio read them.

The 7.59 `PlaneOpp::exportMainDataToString` writes an `NP.x(unit)` value and stability derivatives, but the inspected operating-point export does not supply all the reference area, span, chord and Mach that the existing neutral-point record needs. XFLR5 6.10.04 `Miarex.cpp` similarly writes XNP in its operating-point export without a complete explicit reference geometry. Neither format is accepted as a stability input; a plotted derivative or zero/default NP must not be treated as a verified neutral point. The separate 2D airfoil polar support does not imply 3D stability support.
