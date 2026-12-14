# Polar imports (roadmap 4.3, part 2)

**Import polar…** in the Aerodynamics toolbar reads an XFOIL or XFLR5 polar file and draws it on the measured E387 chart as a violet dashed line, with its own legend entry. **Clear polar** removes it. The reader is `read_polar(raw, name)` in `aerostudio/polar_import.py`, and the comparison is `compare_with_tunnel()` in the same file.

A computed polar is a model result, not a measurement. The overlay shows how far the model lies from the wind-tunnel polar; it does not say which of the two is right.

Once a polar is imported, **Section data** appears beside **Import polar…**. Choosing **Imported polar (computed)** makes the wing study and the endurance chain use the polar instead of the tunnel data, within 10 % of its Reynolds number and inside its angles; the chain then labels the profile drag **model**, "Computed by XFOIL 6.99 at Re 200,000…". The [E387 wing study guide](aerodynamics-data.md#imported-polar-as-the-section-data) gives the rules and the reason for the tolerance, and the [endurance guide](endurance.md#worked-example-an-imported-polar) a worked example.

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

- **flow5.** Its export format is unconfirmed, so no reader exists.
- **NeuralFoil.** It has no file format of its own; it is a Python library that returns arrays.
- Blending two imported polars at different Reynolds numbers. One polar is used at a time, near its own Reynolds number.
