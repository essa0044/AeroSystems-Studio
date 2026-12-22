# Import OpenVSP reference geometry

In **Aerodynamics**, choose **Project → Import OpenVSP geometry…** and open a `.vsp3` file. Choose the length unit used to build the model (m, mm, cm, ft or in). If the aircraft has several wings, choose one by name and ID. Check that you picked the intended lifting surface.

The preview shows the rectangular wing that Studio can represent, and **Sources and method** the values of the file. **Apply wing** sets the planform area and the chord calculated as area divided by span. The preview includes any change in span caused by rounding the area and chord to three decimal places. Values outside the desktop inputs or the supported aspect ratios of 4 to 25 cannot be applied. A wing just inside these limits may fall outside them once the area and chord are rounded, and the message then says so.

Studio keeps the mean aerodynamic chord (MAC) as a reference. It leaves the section data and propulsion assumptions in place. The equivalent rectangle does not reproduce sweep, twist, dihedral or a three-dimensional flow solution.

## Optional mass and centre of gravity

Open **Mass properties**, choose **Load MassProps report…** and select an OpenVSP `_MassProps.txt` report. Specify kg, g, lbm or slug. The CG coordinates use the model length unit. Check that the [Mass Properties analysis](https://www.nasa.gov/reference/openvsp-mass-analysis/) included the intended aircraft, equipment and load. Studio cannot verify that the two files belong together.

The total mass replaces **Supported mass** only if you tick the box. The centre of gravity stays in the OpenVSP coordinate frame, converted to metres. Studio leaves the project datum and component stations untouched.

Save the Aerodynamics experiment to keep the source names, SHA-256 hashes, declared units and reference values. The note records the original import even after you edit the wing. **Clear reference** removes the note and its stored provenance while keeping the current inputs.

## Supported files

- Studio reads [OpenVSP XML versions 4 and 5](https://github.com/OpenVSP/OpenVSP/blob/db456f703b28991c9fe269a393a297ef12c030aa/src/geom_core/Vehicle.h#L53-L54) in UTF-8. Limits are 8 MiB, 150,000 elements, 64 levels and 64 wings. Document type declarations are refused. No model scripts or linked files are run.
- Each Wing must provide its name, ID, `TotalArea` and `TotalSpan`. These [planform totals](https://github.com/OpenVSP/OpenVSP/blob/db456f703b28991c9fe269a393a297ef12c030aa/src/geom_core/WingGeom.cpp#L2692-L2706) already include symmetry. Studio uses the planform span even when the projected span differs. The section spans and areas must add up to both totals, allowing a mirrored pair. If they do not, the file does not hold what OpenVSP saves, for example because another program changed it: open the model in OpenVSP and save it again. A pointed tip, with a tip chord of zero, is accepted.
- Studio prefers a saved `MAC`. Without it, Studio computes a trapezoidal planform reference from the nominal sections. Each section of span b, root chord r and tip chord t contributes b(r² + rt + t²)/3 to the integral of squared chord. Divide the sum by the area of those sections. The first cross-section is the root station. Edges must be unblended and adjacent chords must agree. This reference omits the detailed surface curves used by [OpenVSP’s MAC calculation](https://github.com/OpenVSP/OpenVSP/blob/db456f703b28991c9fe269a393a297ef12c030aa/src/geom_core/WingGeom.cpp#L2750-L2773).
- The [Mass Properties text export](https://github.com/OpenVSP/OpenVSP/blob/db456f703b28991c9fe269a393a297ef12c030aa/src/geom_core/ResultsMgr.cpp#L1607-L1688) must be a single UTF-8 report up to 1 MiB without leading mesh warnings. A positive total mass and three CG coordinates must agree with the repeated Totals row.

## Worked check

OpenVSP’s [wing.vsp3 test file](https://github.com/OpenVSP/OpenVSP/blob/db456f703b28991c9fe269a393a297ef12c030aa/src/test/py/tests/wing.vsp3) gives area 78 and span 40 in model units. Choosing feet for this example gives 7.24644 m², 12.192 m span and a trapezoidal MAC of 0.643988 m. The rounded Studio inputs are 7.246 m² and 0.594 m chord.
