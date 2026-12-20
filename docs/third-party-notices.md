# Licences and notices

## Studio's own code

AeroSystems Studio's own code, documentation and examples are proprietary and all rights are reserved under [LICENSE](../LICENSE), in the repository root and in the Windows build. LICENSE lets you run the published Windows packages to evaluate Studio, or to teach or learn with it. Everything listed below keeps its own licence, and LICENSE does not restrict the rights those licences give you.

## Third-party notices

The following notices identify the data and software used in the desktop checkout and its portable Windows package. The [dataset registry](datasets.md) records each bundled data file's SHA-256, source and terms, and links each dataset to its section below.

## Library sources and replacement

The Windows distribution uses Qt, PySide6 and Shiboken under LGPL 3 and JSBSim under LGPL 2.1. Copyright in Qt and Qt for Python belongs to The Qt Company Ltd and other contributors. JSBSim includes work by Jon S. Berndt and contributors, including the Python bindings by James Goppert and Bertrand Coconnier.

1. On the [Releases page](https://github.com/essa0044/AeroSystems-Studio/releases), select the version matching **Build information.txt**. Download the **-library-sources.zip** asset with the same commit prefix as the application. This is free of charge. The archive contains the unchanged sources of Qt Base, Qt SVG, Qt Image Formats, Qt for Python (including Shiboken) and JSBSim. `Sources.txt` names their upstream locations and SHA-256 digests. The archives include the upstream build files.
2. In an extracted copy of the portable ZIP, close Studio. The Python files, extensions and DLLs for these libraries are separate under `_internal/PySide6`, `_internal/shiboken6` and `_internal/jsbsim`. Replace them with interface-compatible builds for CPython 3.12 and Windows x64, keeping the names, directories and plugins together. Use a matching set of Qt and binding libraries. Start **AeroSystems Studio.exe** in that copy. No signing key or installer is needed. A fresh extraction restores the supplied versions.
3. See `_internal/licenses/Qt` for the GNU GPL and LGPL 3 texts and `_internal/jsbsim/LICENSE.txt` for LGPL 2.1. The wheels' own commercial notices are preserved separately. This build uses the open-source terms. `_internal/licenses/Library-notices.txt` carries the component notices, including the FreeType Project, Independent JPEG Group, HarfBuzz and the Apache 2.0 text for OpenSSL 3. The Python licence file includes libffi.

The Studio permission explicitly allows modification of the combined work for your own use and reverse engineering to debug those modifications. The restrictions on passing Studio to others do not apply to third-party material under its own licence.

## Wind-tunnel measurements

The Eppler E387 measurements in `aerostudio/data/uiuc_e387/E387C.DRG` were produced by the UIUC Low-Speed Airfoil Test Program. They are from *Summary of Low-Speed Airfoil Data*, volume 3, by Christopher A. Lyon, Andy P. Broeren, Philippe Giguère, Ashok Gopalarathnam and Michael S. Selig. The archive supplies GPL version 2 and accompanying conditions on attribution, copying and distribution. The original measurements and all three accompanying notices are available offline. [Original measurements](../aerostudio/data/uiuc_e387/E387C.DRG) · [Copyright and use conditions](../aerostudio/data/uiuc_e387/README03.TXT) · [GPL text](../aerostudio/data/uiuc_e387/GPL.TXT) · [UIUC manifesto](../aerostudio/data/uiuc_e387/MANIFEST.TXT) · [UIUC archive](https://m-selig.ae.illinois.edu/pd.html)

The clean SA7035 runs were also produced by the UIUC Low-Speed Airfoil Test Program and published in the same volume. The original measurements, GPL text, copyright notice and manifesto are available together offline. [SA7035 measurements](../aerostudio/data/uiuc_sa7035/SA7035.DRG) · [Copyright and use conditions](../aerostudio/data/uiuc_sa7035/README03.TXT) · [Published SA7035 data](https://m-selig.ae.illinois.edu/pd/pub/lsat/vol3/SA7035.DRG)

## DMEGC cell measurements

The multi-load comparison uses time, current, voltage and surface-temperature samples from the authors’ Exp25_R1 through Exp25_R4 experimental files. The authors release their dataset under the MIT licence. Studio includes the copyright and permission notice with the extracted measurements. [Dataset and authors’ citation](https://github.com/Silencefrog9305/Digital-Twins-for-Battery-Using-CTA-MTL/tree/fdc2b6f0504e5f8a34a688b80c62ae5051a4f378) · [Bundled notice](../aerostudio/data/dmegc/LICENSE) · [Extraction and comparison](battery-load-check.md)

## Battery-discharge measurements

The measured battery lab includes three discharges of lithium-ion cell RW3 and one each of RW4, RW5 and RW6. The endurance chain's cell resistance comes from RW3's first six discharges under random loads, and the same six of the other cells test it. All are extracted from NASA Ames Research Center's *Randomized Battery Usage Data Set*, Part 2, by Brian Bole, Chetan S. Kulkarni and Matthew Daigle. The NASA catalog identifies the data as public and links to the U.S. government works policy. The bundled CSVs preserve the voltage, current and cell-temperature samples and express time relative to the first sample of each run. Of the random loads they keep every tenth sample and add the charge drawn. Bundled measurements: [RW3](../aerostudio/data/measured-battery-reference.csv), [RW4 to RW6](../aerostudio/data/measured-battery-cells.csv), [random loads](../aerostudio/data/measured-battery-loads.csv) · [Provenance and archive checksums](measured-battery-lab.md#archive-provenance-and-reuse) · [NASA catalog and terms](https://data.nasa.gov/dataset/randomized-battery-usage-2-room-temperature-random-walk) · [U.S. government works policy](https://www.usa.gov/government-works) · [Companion paper](https://doi.org/10.36001/phmconf.2014.v6i1.2490)

## External LiFePO4 discharge recordings

The three derived discharge CSVs reproduce time, terminal voltage, current and the temperature channel from the PHET discharge workbooks in *Data for fast-charging of lithium iron phosphate battery with ohmic-drop compensation method* by Yann Bultel, Mohd Hilmi Noh, Pierre-Xavier Thivel and Christine Lefrou. Recherche Data Gouv released version 1 on 5 November 2024 under Etalab Open Licence 2.0. Time is relative to each recording's first row and current is expressed in amperes, positive on discharge. [Source and attribution](https://doi.org/10.57745/IZDE4Q) · [Etalab Open Licence 2.0](https://spdx.org/licenses/etalab-2.0.html) · [Empirical comparison and workbook checksums](controlled-bench.md)

## Poplar cantilever measurements

The two transcribed P-orientation load cases and dimensions are from Tables 1–3 of *Plywood Cantilever Deflection* by Alma Žiga and Josip Kačmarčik (2023). Studio reports its own comparison. Credit the authors and retain the CC BY 4.0 terms when sharing these data. [Article](https://doi.org/10.5552/drvind.2023.0053) · [Bundled notice](../aerostudio/data/poplar/LICENSE.txt) · [Calculation](cantilever-check.md)

## Propeller performance data

The bundled 3026 and 6024 rpm APC Thin Electric 12×8 sweeps, the six 3990 to 6040 rpm Aero-Naut CAM folding 11×10 sweeps from Volume 3 and the additional APC 12×6 and 12×8 tables in the repository’s [source intake](https://github.com/essa0044/AeroSystems-Studio/blob/main/validation-source-intake/README.md#uiuc-apc-thin-electric-12x6-and-12x8-propeller-tables) are from the UIUC Propeller Database. The authors granted Essa Ahmad permission in December 2026 to bundle the database's tables, on condition that the database is cited.

J.B. Brandt, R.W. Deters, G.K. Ananda, O.D. Dantsker and M.S. Selig, *UIUC Propeller Database*, Vols 1–4, University of Illinois at Urbana-Champaign, Department of Aerospace Engineering, retrieved December 2026 from https://m-selig.ae.illinois.edu/props/propDB.html.

## Cyclone drive

© 2025 E. Ntouros, P. Kelley and E. Smeur. [Data and Code for Unmanned Aerial Vehicles airspeed estimation using propeller feedback](https://doi.org/10.4121/8bcecbac-5478-4595-b629-4378feac6dcb), TU Delft. The [source repository](https://github.com/tudelft/propeller_airspeed_sensor/tree/6db5cc19327f0d6c31a4e51783a442704007dbc3#license) places the measurements under [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/). The same licence applies to the three derived measurement tables. The [archive record](https://data.4tu.nl/datasets/8bcecbac-5478-4595-b629-4378feac6dcb) lists GPL-3.0 at project level. Studio uses the GitHub data files under their explicit file-specific terms. No author endorsement is implied.

Studio's `tools/cyclone.py` selects steady tunnel intervals from `wt.mat`, corrects the probe offset in `test.mat` and `training.mat`, computes simultaneous voltage times current and averages the samples. The resulting `cyclone_tunnel.csv`, `cyclone_flight.csv` and `cyclone_training.csv` are in `aerostudio/data/measured_flights/`. Studio independently implements the [electrical comparison](cyclone.md). No upstream software is bundled.

## Measured flights

The [flight power check](flight-power.md#measured-flights) shows four measured flights. `tools/measured_flights.py` makes their tables in `aerostudio/data/measured_flights/` from the published files.

**AtlantikSolar.** Philipp Oettershagen and colleagues of ETH Zurich published both AtlantikSolar flights. `atlantiksolar-power-curve.csv` holds the 20 points of Figure 13 of *Design of small hand-launched solar-powered UAVs: From concept study to a multi-day world endurance record flight*, Journal of Field Robotics 34(7), 2017, read from the figure. `atlantiksolar-dawn.csv` holds seven averages that Studio calculated from the log of the 81-hour flight, the *AtlantikSolar 81-hour solar-powered flight dataset*, ETH Zurich, 2015. `atlantiksolar-nights.csv` holds one-minute averages of three nights of the same log. ETH Zurich publishes that log as *In Copyright – Non-Commercial Use Permitted* and has allowed Studio's owner to use all of it, as the owner reported on 16 December 2026. Studio includes numbers with their source, and neither the log itself nor the figure. On 19 December 2026 the owner reported commercial permission for Studio. The public terms of the source remain as published. [Paper](https://doi.org/10.1002/rob.21717) · [Log](https://doi.org/10.3929/ethz-c-000787517) · [Terms of the log](http://rightsstatements.org/page/InC-NC/1.0/)

**Skywalker X8.** `skywalker-x8.csv` and `ntnu-cam-14x8.txt` come from *Flight-Test System Identification of Leading-Edge Rime-Ice Effects on a Small Fixed-Wing UAV* by Bogdan Løw-Hansen, Richard Hann and Markus Jürgen Lindner, NTNU, DataverseNO, 2026. The data set's README gives CC BY 4.0 and its repository page CC0 1.0; Studio follows CC BY 4.0. The measurements were changed: the 53 manoeuvres without ice were put one after another, averaged over one second and converted to degrees and rpm, and the two polynomials of the propeller were written out as a table. [Data set](https://doi.org/10.18710/NNHVBP) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

## Measurement checks

Studio's owner reported the project permissions on 19 December 2026. They apply to Studio. The separate replies are private and this notice does not grant further rights. The [methods and scope](measurement-checks.md) describe all six sources.

- **University of Southampton.** Laminn McLay, Adrian Weishaeupl and Andras Sobester, [Steps towards mixed energy optimisation of Uncrewed Aerial Vehicles, part 1](https://doi.org/10.5258/SOTON/D3042), 2024, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Studio selected windows and calculated mean indicated speed, rpm and channel 2 power from all three flight files for `southampton-drive.csv`.
- **MIT.** Rakesh Kumar, [Lifetime Battery Cycle Data For Extreme Operating Conditions](https://dspace.mit.edu/entities/product/d007ce76-05e7-4fb5-abc5-7172bb61c254), 2019. The owner reports permission to redistribute battery data. Studio extracted durations and discharge endpoints from nine control runs in `mit-controls.csv`.
- **NTNU.** Bogdan Løw-Hansen and Richard Hann, [System identification campaign - Skywalker X8 UAV](https://doi.org/10.18710/U4TLYV), DataverseNO, 2024, [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/). Studio kept the time, current and voltage of 17 manoeuvres in `x8-2023-voltage.csv`.
- **ETH Zurich.** `atlantiksolar-monitors.csv` contains ten-minute averages of simultaneous pack and bus powers. The source and terms are in [Measured flights](#measured-flights).
- **UIUC and TU Delft.** The owner reports confirmation for Volume 3 and the Cyclone data. See [Propeller performance data](#propeller-performance-data) and [Cyclone drive](#cyclone-drive).

## PX4 flight-log sample

The tests read `tests/data/pyulog/sample_px4_events.ulg`, a PX4 ULog log from the test data of pyulog, copyright (c) 2016 PX4 Pro Drone Autopilot, under the BSD 3-Clause licence, whose text is beside it. The file is unchanged: 1 563 146 bytes with SHA-256 `4b43a23a7b7f649004facba5c7835d800bbc8cc13e71cbc96678d971451e3d7e`, as published at pyulog commit `5512a1a0cfd4eb91b3cf966990da20a0fc57912f`. [Sample at that commit](https://github.com/PX4/pyulog/blob/5512a1a0cfd4eb91b3cf966990da20a0fc57912f/test/sample_px4_events.ulg) · [Licence text](../tests/data/pyulog/LICENSE) · [pyulog](https://github.com/PX4/pyulog) · [Provenance](measured-data.md#the-px4-sample)

## Installed dependencies

- **Qt, PySide6 Essentials and shiboken6** provide the desktop interface and Python bindings. The pinned PySide6 Essentials and shiboken6 wheels list LGPL-3.0-only, GPL-2.0-only or GPL-3.0-only. Qt documents the licensing of its modules and bundled third-party components separately. The Windows package keeps the shared libraries on disk in `_internal` and includes the licence texts in `_internal/licenses`. [Qt for Python licences](https://doc.qt.io/qtforpython-6/licenses.html) · [PySide6 and shiboken6 source](https://code.qt.io/cgit/pyside/pyside-setup.git/tag/?h=v6.12.1) · [Qt licensing](https://doc.qt.io/qt-6/licensing.html) · [Qt base source](https://github.com/qt/qtbase/tree/v6.12.1) · [Qt SVG source](https://github.com/qt/qtsvg/tree/v6.12.1)
- **JSBSim** supplies the flight dynamics engine and the Cessna 172P and Piper J-3 Cub models. The distribution includes the GNU Lesser General Public License version 2.1 text and the GeographicLib and libexpat notices. Model files also carry their own attribution. [Engine source and licence](https://github.com/JSBSim-Team/jsbsim/tree/v1.3.3) · [C172P model](https://github.com/JSBSim-Team/jsbsim/blob/v1.3.3/aircraft/c172p/c172p.xml) · [J-3 Cub model](https://github.com/JSBSim-Team/jsbsim/blob/v1.3.3/aircraft/J3Cub/J3Cub.xml)
- **NumPy** uses the BSD 3-Clause licence. Its binary distributions include additional component licences and notices, which are supplied in the installed distribution’s licences directory. [NumPy licence](https://numpy.org/doc/stable/license.html)
- **PyBaMM** (optional, not in the Windows build) uses the BSD 3-Clause licence. The `pybamm` extra installs it from PyPI with pybtex (MIT), which formats the citations that PyBaMM reports, and with their own dependencies, such as CasADi (LGPL-3.0 or later) and SciPy (BSD 3-Clause), which keep their own licences. Studio does not distribute them. [PyBaMM 26.12.1.0](https://pypi.org/project/pybamm/26.12.1.0/) · [Guide](pybamm-cells.md)
- **setuptools** 80.9.0 supplies files collected by the Windows freezer. The package includes its [upstream licence](https://github.com/pypa/setuptools/blob/v80.9.0/LICENSE) in `_internal/licenses/setuptools/licenses`. The `_vendor` folder under `licenses/setuptools` preserves notices for bundled dependencies, including packaging. The presence of a notice does not mean Studio imports that module.
- The Windows package includes **CPython** and the **PyInstaller** bootloader. The corresponding licence files accompany the package. [CPython licence](https://github.com/python/cpython/blob/v3.12.10/LICENSE) · [PyInstaller licence and bootloader exception](https://pyinstaller.org/en/v6.22.3/license.html)

## Windows runtime and installer

The Windows 10 and 11 packages use the system Universal C Runtime and API sets. They include release versions of the Microsoft Visual C++ runtime files (`msvcp140*` and `vcruntime140*`) from the [Visual Studio 2022 redistributable directory](https://learn.microsoft.com/en-us/visualstudio/releases/2022/redistribution). The package records their original names and hashes in `_internal/licenses/Microsoft-runtime.json`. The [Microsoft runtime terms](../LICENSE) apply to those files. See Microsoft’s [Visual C++ redistribution guidance](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files?view=msvc-170) and [Universal CRT deployment guidance](https://learn.microsoft.com/en-us/cpp/windows/universal-crt-deployment?view=msvc-170).

The installer uses [Inno Setup](https://jrsoftware.org/isinfo.php). See the [Inno Setup licence](https://jrsoftware.org/files/is/license.txt) for the installer engine’s terms. The portable ZIP runs without the installer.
