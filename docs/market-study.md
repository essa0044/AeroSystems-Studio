# Market study

*December 2026. Four research passes, one for each market segment, surveyed 69 tools: their prices, licences, platforms, strengths, weaknesses and sources. They also gathered user pain points, recent trends and unserved needs. This page keeps those findings; the [roadmap](roadmap.md) turns them into a plan. Prices, dates and figures are reported as the sources gave them when the research was done. Items marked "possibly stale" rest on older sources. The [research limits](#research-limits) section lists the claims that rest only on search-result snippets.*

## Summary

**Who the users are.** Engineering students and instructors in aircraft design, systems and flight-mechanics courses; student design teams such as AIAA Design/Build/Fly, SAE Aero Design and UAV competitions; and small teams that size electric aircraft or plan survey flights.

**What exists.** Four kinds of tool, which rarely connect:

1. Single-discipline solvers that students already use: XFOIL, AVL, XFLR5 and its successor flow5, OpenVSP/VSPAERO, and JSBSim.
2. Code-first frameworks: RCAIDE, AeroSandbox and NeuralFoil, OpenConcept, NASA Aviary and PyBaMM. They are powerful, but users must write code.
3. Commercial suites with capped or paid student editions: MATLAB/Simulink, Dymola, Amesim, Twin Builder, Capital Load Analyzer, AAA and RDS.
4. Closed calculators, mission planners and log viewers: eCalc, QGroundControl, Mission Planner, UgCS, DJI Pilot 2, Flight Review and PlotJuggler.

**What nobody offers.** No surveyed tool records where each input number came from, couples aerodynamics with power, energy, heat and the mission behind a student-friendly interface, and scores its predictions against the user's own measurements. Validation is mostly one tool checked against another, such as NeuralFoil against XFOIL or Aviary against GASP and FLOPS. Mission planners assume still air, and log viewers display flights without scoring a model against them.

**Why now.**

- The AIAA Design/Build/Fly 2026–27 rules score a prediction methodology that states capabilities and uncertainties, and a comparison of test results with predictions. No common student tool supports either.
- Licences are unstable. MATLAB student licences have been annual-only since January 2026. XFLR5 was marked abandoned after its final release in June 2026, and flow5 became GPL in January 2026. CEASIOMpy moved to a proprietary licence. PIX4Dcapture Pro was retired in July 2025 and Gazebo Classic reached end of life in January 2025.
- Only 16–17 % of engineers report high trust in AI output for simulation set-up and verification (IoT Analytics, September 2026). Universities restrict cloud AI for controlled data, which favours offline tools.
- In the United States, the FCC Covered List has blocked new DJI drone authorizations since December 2025. That pushes teams towards open autopilots and vendor-neutral planning.

**Position.** Studio can be the open, offline evidence workbench for aircraft systems: predict, test, reconcile. It should integrate established solvers rather than re-implement them, and compete on provenance, coupling and validation.

## Opportunities for Studio

Consolidated across the four segments and ranked by fit and effort. The roadmap column names the [roadmap](roadmap.md) item that addresses each one.

| Rank | Opportunity | Evidence of demand | Roadmap |
| --- | --- | --- | --- |
| 1 | Predictions with stated uncertainty, reconciled with tests | Design/Build/Fly 2026–27 scoring; NASA-STD-7009B credibility guidance; instructors' concern about black-box trust and unsupervised lab reports | 1.2 and Phase 3 |
| 2 | Steering and guidance scored in wind | Planners assume still air; log tools never score a model against a flight | 1.1, done |
| 3 | Teaching-grade electrical load analysis | Load analysis lives in spreadsheets or enterprise tools; the AC 43.13-1B 80 % rule is explicitly not a load analysis | 2.1 |
| 4 | Provenance for every input | No surveyed tool records data provenance; calculators publish neither accuracy figures nor data sources | Catalogue evidence (exists) and 1.2 |
| 5 | Battery realism with citations | Open sizing tools use lookup tables; PyBaMM ships cited parameter sets | 2.2 |
| 6 | Bring-your-own data from bench rigs and flight logs | Log viewers do not score models; ArduPilot GSoC 2026 proposals fit SITL models from logs and check them on held-out windows | 3.2 and 3.3 |
| 7 | Electric endurance chain with measured propeller data | eCalc states ±10–15 % accuracy as a closed tool; the UIUC propeller database is public | 4.1 |
| 8 | Importers for established solvers | XFLR5/flow5, AVL and VSPAERO results without re-implementation; the OpenVSP Python API ships for Python 3.11 and 3.13 but not 3.12 | 4.3 |
| 9 | An agent-safe interface where agents propose and Studio verifies | Agents run simulation cases without solving them correctly (FEABench); low trust in AI for verification | 5.1 |
| 10 | An offline student release | Capped student editions, licence servers and cloud restrictions | 1.7 |

## Aircraft design and aerodynamics

*Scope: Aircraft conceptual design and aerodynamic analysis tools for students, hobbyists, small UAV teams and educators.*

This segment is still a patchwork of three kinds of tool. First, free solvers that each cover one discipline: XFOIL, AVL, XFLR5 (now flow5), OpenVSP/VSPAERO, Tornado, MachUpX and DATCOM. Second, Python/OpenMDAO frameworks that are driven by writing code: AeroSandbox/NeuralFoil, RCAIDE, OpenAeroStruct/OpenConcept and NASA Aviary. Third, closed Windows suites sold by quote: RDSwin, AAA and Simcenter Flightstream.

What changed in 2025-26:
- XFLR5 was marked Abandoned after v6.62 (Jun 2026), while flow5 became GPL on 1 Jan 2026.
- CEASIOMpy switched to a proprietary licence. FlightStream moved from Research in Flight to Altair (2024) and then to Siemens.
- New arrivals: XFOIL running in the browser (Flexcompute Foil, Mar 2026), ML surrogates (NeuralFoil, Luminary Shift-Wing), and LLM agents that drive OpenAeroStruct and similar tools.
- OpenVSP releases fast (3.45 to 3.57 in 16 months) and VSPAERO results shift between versions. Its Python API ships only for Python 3.11 and 3.13, not Studio's 3.12.

Almost no tool links aerodynamics to power, energy, thermal, CG and mission behind a student-friendly GUI. RCAIDE (AGPL, with a new PyQt6 GUI) and OpenConcept (code only) come closest. eCalc covers hobby electric drives, but as a closed black box with a stated accuracy of +/-10-15%.

Validation is mostly one tool checked against another (NeuralFoil vs XFOIL, Aviary vs GASP/FLOPS) or claimed by the vendor. No tool records where the numbers it consumes came from.

Studio's opening is to be the evidence layer:
- import outside results with their provenance and validity range;
- score predictions against measured data, holding one condition back;
- link aero to equipment-driven CG and static margin, and to electric endurance;
- ship reproducible, offline Windows lab bundles under a clear licence.

### Tools

| Tool | Vendor | Price and licence | Platforms | Open source | Relevance to Studio |
| --- | --- | --- | --- | --- | --- |
| **OpenVSP + VSPAERO** | NASA open-source project (led by Rob McDonald); VSPAERO by David Kinney, NASA Ames | Free; NASA Open Source Agreement (NOSA) | Windows, macOS (Intel/ARM), Ubuntu 24.04/26.04 | Yes | Overlaps Studio's 3D aircraft view and wing lift/drag estimate only. Studio should not rebuild geometry. It should import VSPAERO polar/stability outputs as 'computed' evidence, tagged with OpenVSP version and settings, then run CG, power, thermal and mission on top. Studio's pinned runs and config hash fix VSPAERO's overwrite and version-drift problems. Use file import rather than the API, because Studio runs on Python 3.12. |
| **XFLR5** | André Deperrois (techwinder) | Free; GPLv3 | Windows, macOS, Linux | Yes | Overlaps Studio's airfoil interpolation, wing estimate and CG. With XFLR5 frozen, an importer for XFLR5 polar/plane exports would let students carry their existing work into Studio. Imported data would be labelled 'computed (XFOIL-based), Re range X' and sit beside the measured UIUC data. |
| **flow5** | André Deperrois / Vic-Aéro (techwinder) | Free since v7.53 (1 Jan 2026), GPLv3; earlier versions needed paid licences (beta subscriptions, later permanent licences) | Windows, macOS, Linux (Qt) | Yes | Same overlap as XFLR5, with stronger 3D. Could be an optional engine: Studio would run the GPL program as a separate process for wing/plane polars and derivatives, then judge them against measured data. Studio competes on evidence and systems coupling, not on the solver. |
| **XFOIL** | Mark Drela & Harold Youngren (MIT) | Free; GPL | Unix/Win32 source; Windows binary 6.99; third-party macOS build | Yes | Studio already holds measured UIUC E387 polars, which are exactly what XFOIL predictions should be checked against. Add XFOIL or NeuralFoil as an optional prediction layer. Show the residuals by Reynolds number, with one condition withheld. |
| **AVL (Athena Vortex Lattice)** | Mark Drela & Harold Youngren (MIT) | Free; GPL | Windows exe (3.52); 3.40b exes for macOS Intel/ARM and Linux (graphics need XQuartz/libX11); Fortran/C source | Yes | AVL's mass file mirrors Studio's equipment list (station, mass). Studio could write AVL geometry and mass decks from its configuration and read back the neutral point and derivatives. That gives a static margin that updates as equipment moves, with the AVL version and deck hash recorded. |
| **SUAVE / RCAIDE (+ RCAIDE-GUI)** | Stanford ADL (SUAVE); LEADS lab, UIUC (RCAIDE) | Free; SUAVE LGPL-2.1, RCAIDE AGPL-3.0, RCAIDE-GUI MIT | Windows, macOS, Linux (Python >=3.10) | Yes | Studio's closest peer: aircraft, energy network, thermal and mission in Python with a Qt desktop GUI. Studio differs through per-field provenance, a measured-vs-assumed register, explanations at three depths, bench-CSV residuals and a student-sized scope. Learn from RCAIDE's mission-segment library and energy-closure checks, but do not copy AGPL code. |
| **AeroSandbox + NeuralFoil** | Peter Sharpe (MIT) | Free; MIT | Cross-platform Python (>=3.10, pip) | Yes | Overlaps Studio's aero estimates and beam structures. NeuralFoil (MIT, pip-installable) is an easy optional dependency that would give Studio a fast prediction layer to score against the measured E387 points. Studio can be the GUI and evidence layer that AeroSandbox users lack. |
| **Simcenter Flightstream (formerly FlightStream)** | Siemens (via Altair, which acquired Research in Flight in 2024); resold by DARcorporation | Commercial, price on request (CodeMeter licensing; $500 transfer dongle via DARcorp); student edition downloadable from Altair (terms not public) | Windows 64-bit (per reseller requirements) | No | Higher-fidelity aero than Studio, so little overlap. Studio could accept its exported coefficients as 'computed, commercial solver' evidence. Lesson: publish a validation page per case, as the vendor does, but with open data. |
| **RDSwin (Professional / Student)** | Daniel Raymer, Conceptual Research Corp. / Aircraft Design Research LLC; Student edition sold by AIAA | Student: low price via AIAA (one retailer listing $119.85, possibly stale); Pro: one-time permanent licence or yearly lease, price by phone | Windows | No | Overlaps mass/CG and sizing teaching. Studio can be the open, exportable alternative with provenance-tagged data, aimed at small electric aircraft, which RDS-Student does not cover. |
| **DARcorporation AAA (Advanced Aircraft Analysis)** | DARcorporation | Price on request; educational discounts (2019 brochure, possibly stale); CodeMeter licences, $500 dongle | Windows 10+ | No | Overlaps CG envelope and classical sizing. Studio can do the CG envelope from the actual equipment list with provenance and open methods. Copy AAA's habit of citing textbook chapters, but add measured-vs-assumed flags. |
| **OpenAeroStruct / OpenMDAO (+ OpenConcept)** | University of Michigan MDO Lab; NASA Glenn (OpenMDAO) | Free: OpenMDAO Apache-2.0, OpenAeroStruct Apache-2.0 (per README), OpenConcept MIT | Cross-platform Python (OpenMDAO requires >=3.10) | Yes | OpenConcept is the closest open analogue to Studio's electrical + thermal time-step solver coupled to a mission. Studio differs by being interactive, explaining itself (model inspector) and comparing against measured data. Learn: analytic derivatives for trade studies; consider an OpenMDAO-compatible export of Studio models. |
| **Tornado VLM** | Tomas Melin (KTH origins; RedHammer) | GPL (closed commercial licence available); requires paid MATLAB | MATLAB (any OS with a MATLAB licence) | Yes | Minimal: Studio is Python and needs no MATLAB. Lesson: a simple VLM with derivatives is valued in teaching, so Studio could include a transparent VLM that the model inspector explains at the Equations level. |
| **MachUpX (+ MachUp web)** | Utah State University AeroLab | Free; MIT | Cross-platform Python; the older MachUp ran in any browser (2016, stale) | Yes | Overlaps Studio's rectangular-wing lift estimate. Studio could add a numerical lifting-line option (MIT-licensed) and compare it with measured finite-wing data. |
| **Digital DATCOM (+ DATCOM+ / Aeromatic for JSBSim)** | USAF (McDonnell Douglas, 1978); public-domain distribution by PDAS | Free; public domain | Fortran source (any OS with gfortran) | Yes | Relevant to Studio's JSBSim flight workspace. Studio could generate JSBSim aero tables from its own provenance-tagged data instead of DATCOM/Aeromatic guesses, labelling the source of every coefficient. |
| **CEASIOMpy** | CFS Engineering | Since 2026 proprietary: free for academic/evaluation use, licence needed for commercial/HPC/cloud; v1.x remains the legacy open-source version | Linux and macOS native; Windows only via Docker or an online version | No | Little direct overlap. Lesson: educators need a stable licence, so Studio should choose and publish an explicit licence (it currently has none). |
| **NASA Aviary (2024-26 newcomer)** | NASA (OpenMDAO team) | Free; Apache-2.0 | Windows, Linux | Yes | Overlaps mission/energy analysis. Copy Aviary's explicit choice of method family, but show which method produced each number. Could also serve as an optional cross-check engine. |
| **Flexcompute Foil (2026 newcomer)** | Flexcompute | Free, no account; solver core GPL (flexcompute/flexfoil); web UI proprietary | Web browser (incl. mobile); runs on the user's machine | No | Raises the bar for airfoil usability. Studio should not compete on raw polars; it should compete on measured-vs-predicted comparison, provenance and system coupling, and could import Foil's exports. |
| **eCalc** | eCalc (ecalc.ch) | Freemium: demo with reduced functions and a random 20% of the component database; paid private membership; team/university by quote | Web | No | Strong overlap with Studio's power/energy/thermal and CG for small electric aircraft. Studio's opening is an evidence-first eCalc: open equations, measured prop and battery curves (e.g., the UIUC propeller database) and bench-CSV residuals. |
| **AI-assisted design wave (Luminary Shift-Wing, Neural Concept copilot, LLM agents)** | Luminary Cloud; Neural Concept; research groups (UMich/HKUST, Chalmers); startups such as Lakeside AI | Shift-Wing model and dataset free for non-commercial use (CC-BY-NC), commercial licence otherwise; Neural Concept enterprise; research code varies | Cloud/web; Hugging Face | No | Studio's deterministic solvers and evidence register could serve as the 'verified tool layer' an agent calls. An optional local agent interface would only report numbers from Studio runs, each with provenance. |

<details>
<summary>Strengths, weaknesses, audience and sources for each tool</summary>

#### OpenVSP + VSPAERO

*Parametric aircraft geometry + potential-flow aero (VLM/panel, stability derivatives).* Audience: Students, DBF/UAV teams, NASA/industry conceptual design. Learning curve moderate-to-steep (component hierarchy, sets, reference values); NASA Ground School material.

Strengths:

- Whole-aircraft parametric geometry with mass/area properties and many export formats; the standard geometry tool for student teams
- VSPAERO v7 (OpenVSP 3.45, Jul 2025): mixed thick/thin surfaces, hand-coded adjoint, implicit wake, stall model; stability derivatives
- Python/C++/AngelScript API; very active (3.57.0 posted 22 Nov 2026; 3.57.1 on download page)

Weaknesses:

- Setup mistakes give plausible-looking wrong answers: a student glider model returned L/D ~0.23 and negative drag because its thick/thin sets were wrong (Nov 2025)
- Python API wheels only for Python 3.11 and 3.13; recurring install/import problems (degen_geom thread, May 2026)
- Fast releases shift results (3.45 notes ask users to repeat validation studies); rerunning with the same model name overwrites results; v7 tutorials not yet published
- No power/energy/thermal or mission simulation; viscous drag only via separate parasite-drag tool; validation lives in workshop slides, not in-app

Sources: [openvsp.org](https://openvsp.org/blogs/?p=763) · [openvsp.org](https://openvsp.org/download.php) · [openvsp.org](https://openvsp.org/blogs/) · [nasa.gov](https://www.nasa.gov/reference/openvsp-vspaero-basics) · [groups.google.com](https://groups.google.com/g/openvsp/c/EBBsnBLsAvU) · [groups.google.com](https://groups.google.com/g/openvsp/c/ZnoeajplqCQ) · [en.wikipedia.org](https://en.wikipedia.org/wiki/OpenVSP)

#### XFLR5

*Airfoil (XFOIL) + wing/plane LLT/VLM/panel analysis with stability (legacy).* Audience: Model-aircraft hobbyists, students and courses (e.g., Notre Dame XFLR5 tutorial, Fall 2024). Easy GUI start, but the aerodynamics (Re, transition, convergence) gets hard quickly.

Strengths:

- One GUI chain from foil polars to wing/plane analysis to stability (T7) with point masses; huge tutorial base
- Low-Reynolds focus suits small UAVs and sailplanes

Weaknesses:

- Marked 'Abandoned' on SourceForge; final v6.62 (last update 30 Jun 2026); website now points to flow5
- Beginners get stuck in stability analysis: graphs stay empty until foil polars exist (Reddit, Aug 2025)
- Viscous drag interpolated from 2D polars can differ strongly from CFD; XFLR5 and XFOIL can converge differently because of floating-point differences
- No scripting API, no power/energy/thermal, masses typed by hand, exported polars carry no provenance

Sources: [sourceforge.net](https://sourceforge.net/projects/xflr5/) · [reddit.com](https://www.reddit.com/r/AerospaceEngineering/comments/1mque1i/uav_stability_analysis/) · [amslaurea.unibo.it](https://amslaurea.unibo.it/id/eprint/29062/3/ALLEGATO_1-TESI-GIACOMO-_PIERINI-Guidelines_XFLR5.pdf) · [simscale.com](https://www.simscale.com/forum/t/xflr5-vs-cfd/82854) · [www3.nd.edu](https://www3.nd.edu/~prumbach/XFLR5_Tutorial_AME40451_FA2024.pdf)

#### flow5

*Potential-flow solver (VLM/panels) with XFoil and stability; wings, planes, hydrofoils, sails.* Audience: Former XFLR5 users, UAV and sail/hydrofoil designers. Moderate learning curve; online docs 'under construction'.

Strengths:

- XFLR5's successor (v7): NURBS fuselages, STEP/STL/OBJ import and Gmsh meshing (v7.57, Jun 2026), multithreaded
- On-the-fly XFoil viscous drag in 3D runs; AVL-type controls; stability derivatives and root-locus modes (v7.50, Feb 2025)
- Modeller and solver split out into a library with an API (v7.54+)

Weaknesses:

- API heavily refactored in 2026 and still changing; no documented Python binding
- Small community (~259 GitHub stars); documentation incomplete
- No systems, mission or measured-data comparison features

Sources: [flow5.tech](https://flow5.tech/flow5.html) · [flow5.tech](https://flow5.tech/docs/releasenotes.html) · [github.com](https://github.com/techwinder/flow5) · [sourceforge.net](https://sourceforge.net/projects/flow5.mirror/) · [news.ycombinator.com](https://news.ycombinator.com/item?id=46451124)

#### XFOIL

*2D airfoil panel method + integral boundary layer; analysis and inverse design.* Audience: The universal reference for students, researchers and hobbyists. Steep learning curve (menu-driven console; you manage convergence yourself).

Strengths:

- De-facto low-Re airfoil polar tool: transition, separation bubbles, inverse design
- Embedded in XFLR5, flow5 and AeroSandbox; NeuralFoil was trained on it
- Still maintained: v6.996 dated 1 Jan 2026

Weaknesses:

- Viscous runs fail at low Re, heavy separation or large alpha jumps; users must step alpha, re-initialise and raise iterations
- X11 graphics; trouble on Apple Silicon; results passed around as bare text files
- Airfoil-only; no 3D, systems or mission link; validation left to the user

Sources: [web.mit.edu](https://web.mit.edu/drela/Public/web/xfoil/) · [v0xnihili.github.io](https://v0xnihili.github.io/xfoil-docs/caveats) · [flexcompute.com](https://flexcompute.com/blog/flexfoil) · [arxiv.org](https://arxiv.org/abs/2503.16323)

#### AVL (Athena Vortex Lattice)

*Extended vortex lattice + slender body; trim and eigenmode flight-dynamics analysis.* Audience: Student design teams (DBF), UAV designers, flight-dynamics courses. Steep: keyword text files and console menus.

Strengths:

- Stability/control derivatives, constrained trim, eigenmodes and system matrices; optional mass/inertia file
- Fast and the usual tool for tail sizing and static margin; still updated (3.52, 3 Sep 2025)

Weaknesses:

- Rigid, inviscid, subsonic Prandtl-Glauert only; profile drag must be supplied by the user
- Text-file workflow; newest version only as a Windows binary; X11 needed elsewhere
- Mass file built by hand; no power/thermal; no provenance or measured comparison

Sources: [web.mit.edu](https://web.mit.edu/drela/Public/web/avl/)

#### SUAVE / RCAIDE (+ RCAIDE-GUI)

*Python multi-fidelity conceptual design + mission analysis with energy networks.* Audience: Graduate researchers and advanced students. Code-first with a steep learning curve; the new GUI lowers the barrier.

Strengths:

- RCAIDE 1.5.0 (Jul 2026): powertrain solver that enforces energy closure across electrical, thermal and mechanical domains; batteries and fuel; 30+ mission segments; weights, CG, inertia; noise and emissions
- RCAIDE-GUI 1.2.0 (PyQt6, Jul 2026): component tree with 3D preview, configurations, mission setup and simulation
- VnV folder with validation regressions (CRM lift R2 0.96, drag 0.94)

Weaknesses:

- SUAVE effectively superseded at 2.5.x; RCAIDE went from 0.3 to 1.5 in ~19 months, so its API keeps changing
- AGPL makes it hard to reuse inside other distributed apps
- Batteries modelled with chemistry lookup tables (electrochemical models are on the roadmap); validation reported only in aggregate, with no per-input provenance; small community

Sources: [pypi.org](https://pypi.org/project/RCAIDE-LEADS/) · [pypi.org](https://pypi.org/project/RCAIDE-GUI/) · [github.com](https://github.com/leadsgroup/RCAIDE_LEADS) · [docs.rcaide.leadsresearchgroup.com](https://www.docs.rcaide.leadsresearchgroup.com/) · [suave.stanford.edu](https://suave.stanford.edu/) · [github.com](https://github.com/suavecode/SUAVE)

#### AeroSandbox + NeuralFoil

*Differentiable Python design-optimization library; ML airfoil surrogate.* Audience: Python-literate grad students and researchers; hard for non-programmers.

Strengths:

- Built for optimization, with automatic differentiation: VLM, nonlinear lifting line, XFoil link, propulsion, structures, mass budgets, trajectory/mission
- NeuralFoil 0.3.3 (Jul 2026): trained on ~8M XFOIL runs; 8-1000x faster than XFOIL at equal accuracy
- Active (AeroSandbox 4.2.10, Jul 2026)

Weaknesses:

- Code-only; newcomers with little programming experience struggle to start
- NeuralFoil is validated against XFOIL, not experiment, so it inherits XFOIL's assumptions
- Loose semantic versioning; no GUI, provenance tagging or thermal systems

Sources: [github.com](https://github.com/peterdsharpe/AeroSandbox) · [pypi.org](https://pypi.org/project/aerosandbox/) · [arxiv.org](https://arxiv.org/abs/2503.16323) · [pypi.org](https://pypi.org/project/NeuralFoil/) · [github.com](https://github.com/peterdsharpe/AeroSandbox/discussions/108)

#### Simcenter Flightstream (formerly FlightStream)

*Commercial viscous-coupled surface-vorticity panel solver.* Audience: Industry, defence, universities; student edition through an Altair account. Moderate learning curve (CAD import to surface mesh).

Strengths:

- Full-vehicle results in minutes from surface meshes; propellers, high-lift devices, VTOL transitions, aeroelastic coupling
- Stability & Control toolbox, solver sweeper and API scripting
- Vendor validation examples against wind-tunnel data (e.g., Cessna 210 drag polar)

Weaknesses:

- Two ownership changes since 2024; opaque pricing
- Student-licence friction (activation/reset threads on Altair forums)
- Validation is the vendor's own claim; no energy/thermal systems or mission link

Sources: [siemens.com](https://www.siemens.com/en-us/products/simcenter/fluids-thermal-simulation/flightstream/) · [altair.com](https://altair.com/newsroom/news-releases/altair-acquires-research-in-flight-forging-a-new-path-for-aerodynamic-analysis) · [darcorp.com](https://darcorp.com/flightstream-aerodynamics-software) · [it.engr.ncsu.edu](https://it.engr.ncsu.edu/software/catalog/flightstream) · [community.altair.com](https://community.altair.com/discussion/66972/student-license-computer-bricked-couldnt-remove-my-student-license)

#### RDSwin (Professional / Student)

*Commercial conceptual design: layout CAD, aero, weights, propulsion, sizing, performance, cost.* Audience: Students using Raymer's textbook (Student); practising designers (Pro). Moderate learning curve, aligned with the textbook.

Strengths:

- Complete sizing loop tied to a leading textbook; same methods as Pro; free upgrade to V14
- Makes students run parametric trades themselves, on purpose (teaching value)

Weaknesses:

- Student edition lacks 33 Pro features (custom airfoils, optimizer, carpet plots, data export); fixed constants; true airspeed only
- Licence forbids lab/multi-user installs; Windows only; no scripting API
- Historical-correlation methods; no electric power or thermal systems; no per-output provenance

Sources: [aircraftdesign.com](https://aircraftdesign.com/rdswin-student/) · [aircraftdesign.com](https://aircraftdesign.com/?p=276) · [aircraftdesign.com](https://aircraftdesign.com/?p=321) · [aircraftspruce.com](https://www.aircraftspruce.com/catalog/pnpages/13-04238.php)

#### DARcorporation AAA (Advanced Aircraft Analysis)

*Commercial preliminary design suite (Roskam-textbook methods): weight sizing, drag polars, S&C, performance, loads, cost.* Audience: University labs, small manufacturers, military. Steep learning curve (many modules).

Strengths:

- Broadest classical coverage: CG envelopes, moments of inertia, flying-qualities checks against FAR/MIL, V-n diagrams, cost
- Methods traced to chapters of the Roskam textbooks

Weaknesses:

- Opaque pricing; Windows only; dongle/CodeMeter licensing
- S&C modules mainly subsonic (up to ~M0.7); semi-empirical; no electric power or thermal modelling
- Website offers marketing claims rather than published validation data

Sources: [darcorp.com](https://darcorp.com/advanced-aircraft-analysis-software/) · [darcorp.com](https://www.darcorp.com/wp-content/uploads/2019/05/AAA-Brochure-1.pdf)

#### OpenAeroStruct / OpenMDAO (+ OpenConcept)

*Gradient-based MDO framework; VLM + 1D FEM aerostructures; electric-aircraft conceptual design (OpenConcept).* Audience: Graduate students, MDO courses, researchers. Steep learning curve (OpenMDAO concepts); code only.

Strengths:

- Coupled-adjoint derivatives make optimization efficient; very active (OAS 2.12.2 Dec 2026, OpenMDAO 3.45.2 and OpenConcept 1.3.0 Oct 2026)
- OpenConcept models hybrid/electric propulsion with detailed thermal management and mission analysis
- Increasingly driven by LLM agents (2025 multi-agent OpenAeroStruct framework)

Weaknesses:

- No GUI; needs MDO literacy
- Testing centres on optimization correctness, not measured data; no per-input provenance

Sources: [raw.githubusercontent.com](https://raw.githubusercontent.com/mdolab/OpenAeroStruct/main/README.md) · [pypi.org](https://pypi.org/project/openaerostruct/) · [pypi.org](https://pypi.org/project/openmdao/) · [github.com](https://github.com/mdolab/openconcept) · [pypi.org](https://pypi.org/project/openconcept/) · [deepblue.lib.umich.edu](https://deepblue.lib.umich.edu/items/02757539-02a2-4afa-9de9-4cd6d600eaf3)

#### Tornado VLM

*MATLAB vortex-lattice code for conceptual design and teaching.* Audience: Universities with MATLAB; educators. Moderate learning curve (text menu or batch mode).

Strengths:

- Fast derivatives for a wide range of thin-plate geometries; batch mode; long academic use; v136.7

Weaknesses:

- Tied to proprietary MATLAB, which limits use (noted in a 2018 ICAS paper)
- Linear thin-plate aero only; no viscous, systems or mission link; dated distribution site

Sources: [tornado.redhammer.se](http://tornado.redhammer.se/) · [icas.org](https://www.icas.org/icas_archive/ICAS2018/data/papers/ICAS2018_0846_paper.pdf)

#### MachUpX (+ MachUp web)

*Python general numerical lifting-line (Goates-Hunsaker method).* Audience: Students and researchers who want fast nonlinear lifting-line. Moderate learning curve (JSON inputs + Python).

Strengths:

- Fast, accurate lifting-line for general wing geometry; geared to flight mechanics; ReadTheDocs docs

Weaknesses:

- Low activity: last commit 23 May 2024; no tagged releases
- No GUI, systems or mission link; validation is in papers, not in the tool

Sources: [github.com](https://github.com/usuaero/MachUpX) · [github.com](https://github.com/usuaero/MachUpX/commits/master) · [engineering.usu.edu](https://engineering.usu.edu/news/main-feed/2016/machup.php)

#### Digital DATCOM (+ DATCOM+ / Aeromatic for JSBSim)

*Empirical stability and control derivative estimation.* Audience: Flight-sim modellers and students needing quick derivatives. Steep: Fortran namelist input, units in ft/deg.

Strengths:

- Static and dynamic derivatives for wing-body-tail configurations; accepts experimental data as input; DATCOM+ writes JSBSim XML; MATLAB can import its output
- PDAS updated the code to compile warning-free (Sep 2025)

Weaknesses:

- Unsupported by the USAF; fuselage treated as a body of revolution; no rudder and no three-surface configurations; accuracy falls at high alpha
- Cryptic input; the community calls auto-generated JSBSim models (Aeromatic) inaccurate

Sources: [pdas.com](https://www.pdas.com/datcomdownload.html) · [pdas.com](https://www.pdas.com/whatsnew.html) · [en.wikipedia.org](https://en.wikipedia.org/wiki/United_States_Air_Force_Stability_and_Control_Digital_DATCOM) · [github.com](https://github.com/JSBSim-Team/aeromatic) · [github.com](https://github.com/Outerra/anteworld/wiki/JSBSim-&-Aeromatic)

#### CEASIOMpy

*CPACS-based conceptual design workflow (AVL, SU2 CFD, surrogate models, static stability, structures).* Audience: Researchers and students in European projects. Steep learning curve (conda, CPACS, external solvers).

Strengths:

- Multi-fidelity chain from CPACS geometry to AVL and SU2; surrogate training; GUI; CI-tested

Weaknesses:

- 2026 licence change creates uncertainty for long-term teaching use
- No native Windows; heavy install; no energy/thermal systems

Sources: [github.com](https://github.com/cfsengineering/CEASIOMpy)

#### NASA Aviary (2024-26 newcomer)

*Open aircraft sizing and mission optimization (GASP/FLOPS methods), hybrid-electric capable.* Audience: Senior design courses, NASA, industry partners. Code-first Python/OpenMDAO.

Strengths:

- 1.0.1 released Jul 2026; switch between legacy NASA method families; 2DOF or energy-state missions; external subsystems; hybrid-electric
- Outputs checked against GASP/FLOPS; large automated test suite

Weaknesses:

- Airliner heritage; less suited to small UAVs; no student GUI
- 'Validation' means agreeing with legacy codes, not with measurements

Sources: [github.com](https://github.com/openmdao/Aviary) · [software.nasa.gov](https://software.nasa.gov/software/LEW-20538-1) · [pypi.org](https://pypi.org/project/aviary/)

#### Flexcompute Foil (2026 newcomer)

*Browser-based XFOIL reimplementation (Rust compiled to WebAssembly).* Audience: Students, hobbyists and engineers who want instant airfoil polars. Low learning curve.

Strengths:

- No install; real-time polars and flow visualisation; local SQL history of past runs
- 365 tests against the original Fortran output; Drela endorsement reported

Weaknesses:

- Checked against XFOIL output, not experiment
- New (Mar 2026), airfoil-only, proprietary UI from a CFD vendor

Sources: [flexcompute.com](https://flexcompute.com/blog/flexfoil) · [github.com](https://github.com/flexcompute/flexfoil)

#### eCalc

*Web calculators for electric drives (fixed-wing, multirotor, EDF) with performance, CG, weight & balance, mission planner.* Audience: RC hobbyists, UAV teams, university courses. Low learning curve.

Strengths:

- 16,000+ motor/battery/prop components; motor-overheating guidance; cgCalc and w&bCalc; mission planner (V8)
- Links propulsion, battery and flight time for small electric aircraft, which the aero tools leave out

Weaknesses:

- Stated accuracy only +/-10% (propCalc) to +/-15% (xcopterCalc); black-box models with no per-value sources
- Component database behind a paywall; no export of assumptions; no bench-data comparison

Sources: [ecalc.ch](https://ecalc.ch/) · [ecalc.ch](https://ecalc.ch/xcoptercalc.php) · [ecalc.ch](https://ecalc.ch/release.htm) · [nd.edu](https://www.nd.edu/~ame40462/eCalc_LiPo_12x6.pdf)

#### AI-assisted design wave (Luminary Shift-Wing, Neural Concept copilot, LLM agents)

*ML surrogates and LLM agents that drive physics tools.* Audience: Industry (e.g., Otto Aviation, Leonardo) and researchers; little aimed at students

Strengths:

- Shift-Wing (Jul 2025): transonic wing model trained on thousands of CFD variants of the NASA CRM wing-body; claims ~2% Cd error on in-distribution cases
- Agents run OpenAeroStruct and similar tools from natural language; DUCTILE (Mar 2026) got correct results over 10 repeated runs by delegating to verified tools

Weaknesses:

- Accuracy claimed only for in-distribution cases; non-commercial licences; enterprise pricing
- Engineers carry a heavy supervision load; provenance is rarely explicit (Lakeside AI claims a provenance trail, based on a search snippet only)

Sources: [gamesbeat.com](https://gamesbeat.com/luminary-cloud-releases-shift-wing-physics-ai-model-for-aerospace-engineers/) · [huggingface.co](https://huggingface.co/datasets/luminary-shift/Wing) · [ainonline.com](https://www.ainonline.com/aviation-news/futureflight/2026-01-12/neural-concept-launches-ai-design-copilot) · [deepblue.lib.umich.edu](https://deepblue.lib.umich.edu/items/02757539-02a2-4afa-9de9-4cd6d600eaf3) · [arxiv.org](https://arxiv.org/abs/2603.10249) · [arxiv.org](https://arxiv.org/pdf/2504.08981) · [lakesideai.dev](https://lakesideai.dev/)

</details>

### User pain points

- XFLR5, the default student tool, was marked Abandoned after v6.62 (30 Jun 2026). Its successor flow5 has online docs 'under construction' and an API refactored in 2026. *Who:* Students, hobbyists, instructors with XFLR5-based course material. *Sources:* [sourceforge.net](https://sourceforge.net/projects/xflr5/) · [flow5.tech](https://flow5.tech/flow5.html) · [flow5.tech](https://flow5.tech/docs/releasenotes.html)
- Setup choices give plausible but wrong VSPAERO results: a school glider model returned L/D ~0.23 and negative drag until its thick/thin sets were fixed. *Who:* Student OpenVSP users. *Sources:* [groups.google.com](https://groups.google.com/g/openvsp/c/EBBsnBLsAvU) (Nov 2025)
- Rerunning VSPAERO under the same name overwrites earlier results; coefficients normalised by different reference values cause confusion; tutorials for VSPAERO v7 are not yet available. *Who:* OpenVSP users and educators. *Sources:* [nasa.gov](https://www.nasa.gov/reference/openvsp-vspaero-basics)
- Solver updates change answers: the OpenVSP 3.45 release told users to repeat earlier VSPAERO validation studies. *Who:* Teams reusing earlier VSPAERO results. *Sources:* [openvsp.org](https://openvsp.org/blogs/?p=763)
- The OpenVSP Python API ships only for Python 3.11 and 3.13, and import errors keep coming up (degen_geom, May 2026). *Who:* Students scripting OpenVSP; integrators on other Python versions. *Sources:* [openvsp.org](https://openvsp.org/download.php) · [groups.google.com](https://groups.google.com/g/openvsp/c/ZnoeajplqCQ)
- Students get stuck in XFLR5 stability analysis (empty graphs) until they learn that foil polars must be computed first. *Who:* Student UAV teams. *Sources:* [reddit.com](https://www.reddit.com/r/AerospaceEngineering/comments/1mque1i/uav_stability_analysis/) (Aug 2025 · content seen via search snippet)
- XFOIL viscous runs fail at low Re, under heavy separation or with large alpha steps; XFLR5 can converge differently from XFOIL because of floating-point differences. *Who:* Low-Re airfoil analysts. *Sources:* [v0xnihili.github.io](https://v0xnihili.github.io/xfoil-docs/caveats) · [amslaurea.unibo.it](https://amslaurea.unibo.it/id/eprint/29062/3/ALLEGATO_1-TESI-GIACOMO-_PIERINI-Guidelines_XFLR5.pdf)
- XFOIL is a 1980s console program; X11 is troublesome on Apple Silicon; results are shared by copying text files around. *Who:* Mac users; students sharing results. *Sources:* [flexcompute.com](https://flexcompute.com/blog/flexfoil)
- XFLR5 drag disagrees with CFD, and forum advice falls back to 'compare with experimental data'. The thread dates from 2018 and may be stale. *Who:* Hobby designers checking drag. *Sources:* [simscale.com](https://www.simscale.com/forum/t/xflr5-vs-cfd/82854)
- Code-first frameworks overwhelm newcomers with little programming experience, while XFLR5 is too slow for large wing sweeps. *Who:* Undergraduates. *Sources:* [github.com](https://github.com/peterdsharpe/AeroSandbox/discussions/108)
- Commercial suites hide prices, run only on Windows and use CodeMeter dongles; student licences get stuck after a PC rebuild. *Who:* Students, small teams, university IT. *Sources:* [darcorp.com](https://darcorp.com/advanced-aircraft-analysis-software/) · [darcorp.com](https://darcorp.com/flightstream-aerodynamics-software) · [community.altair.com](https://community.altair.com/discussion/66972/student-license-computer-bricked-couldnt-remove-my-student-license)
- The RDSwin-Student licence forbids lab/multi-user installs, and the Student edition drops 33 Pro features (custom airfoils, optimizer, data export). *Who:* Instructors running computer labs. *Sources:* [aircraftdesign.com](https://aircraftdesign.com/?p=276)
- Licence instability: CEASIOMpy switched to a proprietary licence in 2026, and it has no native Windows install. *Who:* Educators planning multi-year courses; Windows users. *Sources:* [github.com](https://github.com/cfsengineering/CEASIOMpy)
- ML airfoil surrogates are validated against XFOIL, so agreeing with them does not mean agreeing with experiment. *Who:* Students adopting AI tools. *Sources:* [arxiv.org](https://arxiv.org/abs/2503.16323)
- Hobby electric-drive calculators are black boxes with a stated accuracy of +/-10-15%; the free demo uses a random 20% of the component database. *Who:* RC hobbyists, UAV teams. *Sources:* [ecalc.ch](https://ecalc.ch/) · [ecalc.ch](https://ecalc.ch/xcoptercalc.php)
- Auto-generated JSBSim flight models (Aeromatic) are 'not recommended' because they are inaccurate. *Who:* Students moving from design to flight simulation. *Sources:* [github.com](https://github.com/Outerra/anteworld/wiki/JSBSim-&-Aeromatic)

### Trends

- **Licences swinging both ways: some tools open up while others close or consolidate.** flow5 went GPLv3 on 1 Jan 2026 and XFLR5 was marked Abandoned after v6.62 (30 Jun 2026). CEASIOMpy moved to a proprietary licence in 2026. FlightStream went from Research in Flight to Altair (announced 1 May 2024) and is now Siemens Simcenter Flightstream 26.1. *Sources:* [flow5.tech](https://flow5.tech/docs/releasenotes.html) · [sourceforge.net](https://sourceforge.net/projects/xflr5/) · [github.com](https://github.com/cfsengineering/CEASIOMpy) · [altair.com](https://altair.com/newsroom/news-releases/altair-acquires-research-in-flight-forging-a-new-path-for-aerodynamic-analysis) · [siemens.com](https://www.siemens.com/en-us/products/simcenter/fluids-thermal-simulation/flightstream/)
- **Classic solvers moving into the browser.** Flexcompute Foil (Mar 2026) ports XFOIL to Rust/WebAssembly, free, computed locally; WebXFOIL compiles the original Fortran to WASM; CEASIOMpy sends Windows users to an online version. *Sources:* [flexcompute.com](https://flexcompute.com/blog/flexfoil) · [github.com](https://github.com/PR-DC/WebXFOIL) · [github.com](https://github.com/cfsengineering/CEASIOMpy)
- **ML surrogates trained on, and validated against, the classical codes they imitate.** NeuralFoil was trained on ~8M XFOIL runs and is validated against XFOIL; it now ships with AeroSandbox. Luminary Shift-Wing (Jul 2025) was trained on CFD runs and claims ~2% Cd error in-distribution, under a non-commercial licence. *Sources:* [arxiv.org](https://arxiv.org/abs/2503.16323) · [gamesbeat.com](https://gamesbeat.com/luminary-cloud-releases-shift-wing-physics-ai-model-for-aerospace-engineers/) · [huggingface.co](https://huggingface.co/datasets/luminary-shift/Wing)
- **LLM agents orchestrating verified engineering tools.** A multi-agent framework drives OpenAeroStruct (2025); AGENT generates UAV designs (Apr 2025); DUCTILE (Mar 2026) pairs LLM orchestration with verified deterministic tools under engineer supervision; Neural Concept launched an AI design copilot (Jan 2026). *Sources:* [deepblue.lib.umich.edu](https://deepblue.lib.umich.edu/items/02757539-02a2-4afa-9de9-4cd6d600eaf3) · [arxiv.org](https://arxiv.org/pdf/2504.08981) · [arxiv.org](https://arxiv.org/abs/2603.10249) · [ainonline.com](https://www.ainonline.com/aviation-news/futureflight/2026-01-12/neural-concept-launches-ai-design-copilot)
- **Open frameworks adding electrified systems, thermal models and desktop GUIs.** RCAIDE 1.5 (Jul 2026) enforces energy closure across domains and now has a PyQt6 GUI; OpenConcept 1.3 includes thermal management; Aviary 1.0.1 (Jul 2026) handles hybrid-electric aircraft; FAST-OAD CS23-HE published in J. Aircraft (2025); UMich FAST (MATLAB, 2025). *Sources:* [pypi.org](https://pypi.org/project/RCAIDE-LEADS/) · [pypi.org](https://pypi.org/project/RCAIDE-GUI/) · [github.com](https://github.com/mdolab/openconcept) · [software.nasa.gov](https://software.nasa.gov/software/LEW-20538-1) · [isae-supaero.fr](https://www.isae-supaero.fr/en/news/isae-supaero-makes-its-fast-oad-ga-open-source-software-available-to-the) · [arxiv.org](https://arxiv.org/abs/2502.08688)
- **Fast release cadence that shifts results.** OpenVSP went from 3.45 (Jul 2025; VSPAERO rewrite, users told to repeat validation studies) to 3.57 (Nov 2026). RCAIDE went from 0.3 to 1.5 in ~19 months. flow5's API was refactored in 2026. *Sources:* [openvsp.org](https://openvsp.org/blogs/?p=763) · [openvsp.org](https://openvsp.org/blogs/) · [pypi.org](https://pypi.org/project/RCAIDE-LEADS/) · [flow5.tech](https://flow5.tech/docs/releasenotes.html)
- **Validation is still mostly one tool against another; open measured datasets are old and scattered.** NeuralFoil is checked against XFOIL, Aviary against GASP/FLOPS, and RCAIDE reports aggregate R2 on the NASA CRM; Flightstream and AAA rely on vendor claims. The UIUC propeller database was last updated in 2022. *Sources:* [arxiv.org](https://arxiv.org/abs/2503.16323) · [github.com](https://github.com/openmdao/Aviary) · [github.com](https://github.com/leadsgroup/RCAIDE_LEADS) · [m-selig.ae.illinois.edu](https://m-selig.ae.illinois.edu/props/propDB.html)

### Unserved needs

| Opportunity | Why it is unserved | Fit with Studio | Effort |
| --- | --- | --- | --- |
| Importer for external aero results that tags provenance and warns when a point leaves the data's valid range (XFOIL/NeuralFoil/XFLR5/flow5 polars; AVL and VSPAERO stability outputs) | Every solver exports bare text. VSPAERO overwrites reruns and OpenVSP 3.45 asked users to redo validation. No tool records the tool version, settings, Re/alpha range, or whether the numbers it consumes are measured or computed. | Extends Studio's per-field provenance and model evidence register to imported data, and warns when a mission or trade-study point leaves the imported Re/alpha/Mach range. Low risk: it only parses files, with no GPL linking. | M |
| Predicted-vs-measured scoreboard for airfoils and wings, with error on a withheld condition | Browser XFOIL (Flexcompute Foil) and NeuralFoil validate against XFOIL output, not experiment, so students rarely see how far predictions miss real data. | Delivers README next step 3. Reuse the bench-CSV residual tools (bias, RMSE) on UIUC E387 plus a second airfoil, add optional NeuralFoil/XFOIL predictions, withhold one Re and report the prediction error. | M |
| Static margin and CG envelope driven by the equipment list (neutral point from a built-in VLM or imported from AVL/flow5/VSPAERO) | XFLR5 and AVL need masses typed by hand; AAA and RDS CG envelopes are closed and Windows-licensed; teams bridge the gap with spreadsheets. | Studio already computes longitudinal CG from component stations. Adding the neutral point gives a live static margin as batteries and payload move, plus a 'can it trim?' check, with provenance on every input. | M |
| Evidence-first endurance chain for small electric aircraft: drag polar -> power required -> measured propeller data -> motor/ESC losses -> measured battery discharge -> thermal node | eCalc is closed, quotes +/-10-15% accuracy and paywalls its component database; RCAIDE and OpenConcept are code-first research frameworks; aero tools ignore energy altogether. | Builds on Studio's electrical + thermal time-step solver, fault cases and trade matrix. The UIUC propeller database (measured, citable) and the README's planned battery curves supply the evidence. Endurance is reported with assumed-vs-measured labels. | L |
| Uncertainty bands derived from the evidence register | Design tools give single-point estimates and eCalc quotes one blanket tolerance; no tool turns 'assumed' vs 'measured' labels into ranges. | Attach ranges to assumed fields and sweep or Monte-Carlo them through the existing trade-study runner, showing bands on endurance, static margin and temperature. | M |
| Reproducible lab bundles that cover external tools too (input decks, binary hashes, tool versions), with a regression report | OpenVSP, RCAIDE and flow5 change quickly, and the OpenVSP Python API is pinned to particular Python versions. No tool lets an instructor re-run a class's analyses and see what changed. | Extends the existing configuration hash, ZIP export and headless re-runner (python -m aerostudio.studies) to external runs. Strong for grading and reproducibility. | M |
| 'Method ladder' teaching module: one wing analysed by Prandtl LLT, numerical LLT, VLM, an empirical DATCOM-style method and measured data | Each tool teaches one method; VSPAERO v7 tutorials are missing; XFLR5 is frozen. Beginners cannot tell setup errors from the limits of a method. | The model inspector (Overview/Engineering/Equations) and offline guides are built for this: show each method's assumptions and where it breaks down. | M |
| Offline Windows student release that can optionally bundle GPL engines (AVL 3.52, XFOIL 6.99) as separate executables behind form-based inputs | AVL and XFOIL are console-driven and need X11 outside Windows; CEASIOMpy has no native Windows install; RDS-Student forbids lab installs; commercial tools need dongles and quotes. | Matches README step 4 and Launch Studio.cmd. Run the engines as subprocesses (keeping GPL notices and source links) and parse their outputs into the evidence register. Studio must choose its own licence first. | M |
| JSBSim model export from a Studio configuration, with provenance for each coefficient | The community calls Aeromatic output inaccurate, and DATCOM+ JSBSim output dates from 2004. No generator records where each coefficient came from. | Studio already runs JSBSim 1.3.3. Exporting mass, CG, inertia and aero tables with source comments closes the loop from design to flight honestly. | L |
| Local agent interface (CLI/MCP) that exposes Studio's deterministic solvers and evidence register | AI design tools are enterprise/cloud products or non-commercial-licensed, and claim accuracy only in-distribution. Research such as DUCTILE shows agents need verified tools and human supervision. | The headless runner and model inspector already form a verified tool layer. An agent could only report numbers produced by Studio runs, each with its provenance, which gives educators a trustworthy AI story. | L |
| A clear open licence for Studio plus licence and citation metadata for each dataset | CEASIOMpy went proprietary in 2026, FlightStream changed owners twice and RCAIDE is AGPL; educators want stable terms. | Studio has no LICENSE file. Choosing a licence and showing dataset citations (e.g., the citation the UIUC propeller database asks for) is a prerequisite for course adoption and a natural extension of its provenance theme. | S |

## Aircraft systems, power and propulsion sizing

*Scope: Aircraft systems, electrical power/thermal, battery and propulsion sizing, and MBSE tools.*

Landscape. The tools in this segment fall into six groups:
- Dynamic system simulators: Simulink/Simscape, Dymola, Modelon Impact, OpenModelica, Wolfram System Modeler, Amesim, GT-SUITE and Twin Builder.
- Wiring (EWIS) and electrical load analysis (ELA) tools: Siemens Capital Load Analyzer, Zuken E3.series, Oliver Wyman ELM, Airbus's in-house ELAN, and a new open-source Python ELA tool.
- Model-based systems engineering (MBSE): Cameo/CATIA Magic, Capella and SysML v2 tools.
- Code-first open sizing for electric and hybrid aircraft: RCAIDE/SUAVE, NASA Aviary and NDARC, OpenConcept and FAST-GA.
- Battery libraries: PyBaMM and BLAST-Lite.
- Hobby electric-propulsion calculators: eCalc, MotoCalc and Flyeval.

Professional tools are strong but expensive, priced by quote, or capped for students. MATLAB student licences have been annual-only since January 2026, and Twin Builder Student is capped at 15 components. The open tools are code-first.

Almost none of these tools links three things together: where component data came from, flight or mission profiles, and checks against measurements. Vendor examples use unnamed manufacturer parameters and show no test data. The calculators publish no accuracy figures. The open sizing tools check their aerodynamics against wind-tunnel data, but model batteries with lookup tables.

How a real ELA is done:
- Every load is listed per bus (AC or DC; main, essential, emergency/battery).
- It is listed per operating condition: ground/maintenance, engine start, taxi, takeoff/climb, cruise, descent/landing and emergency.
- Loads are split into the MIL-E-7016F time bands: 5 seconds, 5 minutes and continuous.
- Average and peak demand is compared with generator, TRU (transformer-rectifier unit) and battery capacity in three states: normal, abnormal (a source has failed) and emergency, including load shedding.
- An emergency battery analysis gives the time remaining on battery.

The civil regulatory basis:
- ASTM F2490-20 is the guide for doing an ELA. It excludes electric propulsion loads.
- 14 CFR 23.2525 (and the CS-23 equivalent) requires essential loads to stay powered after any single failure. The older rule 23.1353(h) required the battery to carry essential loads for 30 or 60 minutes.
- FAR/CS 25.1351(d) requires at least 5 minutes of safe VFR flight without normal electrical power.
- AC 43.13-1B chapter 11 covers alterations to existing aircraft. Its rule of keeping continuous load near 80% of generator output is explicitly not an ELA.

MIL-E-7016F and AC 43.13-1B predate 2024 but are still used. The certification ELA is a living baseline that is updated with every modification, and it is often still kept in spreadsheets.

Student tools are far from this. They model one ideal bus, with no phase or time-band tables, no essential or emergency buses, no failure cases and no battery endurance checks. Studio is unusually close already: its components carry provenance, it has faults and a time-step solver. A teaching-grade ELA with evidence for each load, coupling to flight phases, and validation on held-out data is the strongest white space.

**Regulatory and guidance references:**

- MIL-E-7016F: [mil-spec.tpub.com](https://mil-spec.tpub.com/MIL-E/MIL-E-7016F/MIL-E-7016F00011.htm)
- ASTM F2490-20: [store.astm.org](https://store.astm.org/f2490-20.html)
- 14 CFR 23.2525: [law.cornell.edu](https://www.law.cornell.edu/cfr/text/14/23.2525)
- 14 CFR 23.1353(h): [govinfo.gov](https://www.govinfo.gov/content/pkg/CFR-2011-title14-vol1/pdf/CFR-2011-title14-vol1-sec23-1353.pdf)
- 14 CFR 25.1351: [law.cornell.edu](https://www.law.cornell.edu/cfr/text/14/25.1351)
- CS-25: [easa.europa.eu](https://www.easa.europa.eu/en/document-library/easy-access-rules/online-publications/easy-access-rules-large-aeroplanes-cs-25?page=43)
- AC 43.13-1B paras 11-35 and 11-36: [landseaskyspace.com](https://www.landseaskyspace.com/ac4313/11-36.html)
- CASA AC 21-38: [casa.gov.au](https://www.casa.gov.au/node/55070)

### Tools

| Tool | Vendor | Price and licence | Platforms | Open source | Relevance to Studio |
| --- | --- | --- | --- | --- | --- |
| **MATLAB/Simulink + Simscape Electrical/Battery + Aerospace Blockset** | MathWorks | Student Suite is annual-only since 1 Jan 2026 (~US$119/yr; EUR 85 in DE) and includes Simulink, Simscape, Simscape Electrical; Aerospace Blockset and Aerospace Toolbox are extra add-ons (EUR 21 each); perpetual Student/Home discontinued; commercial/campus licences quote-based. | Windows, macOS, Linux desktop; MATLAB Online | No | High with the systems lab (electrical + thermal time-step, faults) and electric range sizing. Studio cannot match fidelity but can win on zero cost/offline use, per-parameter provenance and explained equations; FMU interop would let students cross-check Studio against Simscape models. |
| **Dymola + aerospace Modelica libraries (EPS, Systems Cooling, Battery, Flight Dynamics)** | Dassault Systemes (CATIA) | Quote-only. Perpetual licences with optional ~20%/yr maintenance from year 2 (reseller); academic Learn/Innovate packages and heavily discounted 25-seat classroom bundles; each library licensed separately; no public prices. | Desktop (Windows, Linux) | No | Studio's DC bus + generator-outage + cooling-failure lab is a tiny, transparent subset of EPS/Systems Cooling. Studio can be the explainable on-ramp (model inspector, evidence register) and exchange FMUs with Dymola models. |
| **Modelon Impact (+ Modelon Library Suite)** | Modelon AB (independent of Dassault) | Subscription priced by named users, API-connected apps and extra cores (cloud compute included); Base and Pro editions; Pro includes all 16 commercial libraries (aerospace ones 'on request'); free evaluation for qualified prospects; no public academic price. | Browser via Modelon Managed Cloud, or self-managed server | No | Its 'apps for non-experts' resemble Studio's guided workspaces. Studio differentiates with offline use, open equations and provenance; could borrow the idea of packaged lab 'apps' with locked parameters. |
| **OpenModelica** | Open Source Modelica Consortium (OSMC) | Free; OSMC Public License | Windows, Linux, macOS, Docker/VM; in-browser playground experiments (WebAssembly) | Yes | Best open companion: Studio could export its bus/thermal networks as Modelica text or call OpenModelica for cross-checks, giving students a path to professional modelling without licences. |
| **Wolfram System Modeler** | Wolfram Research | Student annual, semester, monthly and prepaid 4-year plans (prices not shown on official page; a third-party listing cites ~US$202/yr, unverified); commercial/academic separate. | Desktop (Windows/macOS/Linux); works with Mathematica | No | Similar 'compute and explain' ethos. Studio wins on aircraft-specific workflows and provenance; could borrow computable-notebook style for lab guides. |
| **Simcenter Amesim** | Siemens Digital Industries Software | Free Student Edition with no expiry (models watermarked, cannot open in commercial versions); commercial and academic bundles quote-based. | Windows (Student Edition) | No | Studio's single-node thermal + electrical lab is a simplified Amesim-style model. Studio can be the explained, provenance-first prequel; Amesim Student is a natural next step. |
| **Siemens Capital (Capital Load Analyzer; Capital Electra X / X Panel Designer)** | Siemens Digital Industries Software | Enterprise Capital quote-only; X Panel Designer 30-day trial, Essentials ~US$93/month per Capterra (unverified); no student path found for Load Analyzer. | Enterprise desktop/server; Electra X (now X Panel Designer) cloud-native, offline Capital Electra desktop | No | The professional version of Studio's bus diagram + margin. Studio can teach the same phase-by-phase ELA logic transparently, with per-load provenance, at zero cost. |
| **Zuken E3.series** | Zuken | Entry ~EUR 90/month (third-party listing); E3.series 365 subscription limited to 15 sheets; full version perpetual or subscription; University Program for institutions only; free student licences seen only via a 2022 competition (stale). | Windows desktop; browser E3.CloudViewer; free E3.viewer | No | Low today (Studio has no wiring). Studio could teach wire sizing/voltage drop and protection with provenance, preparing students for E3/Capital. |
| **Ansys Twin Builder / SCADE / STK** | Ansys (Synopsys subsidiary since 17 Jul 2025) | Free student downloads: Electronics Desktop Student incl. Twin Builder (15-component cap, restricted Twin/FMU export, licence to 31 Jul 2027); SCADE One Student (licence to 31 Mar 2027); STK free base model discontinued after v12.2 (free Viewer only, per partner page Nov 2024); commercial quote-based. | Windows desktop (student editions) | No | Twin Builder overlaps the systems lab; STK loosely overlaps survey/mission replay. Studio can be the uncapped, open educational alternative. |
| **GT-SUITE (+ GT-AutoLion)** | Gamma Technologies | Quote-based; discounted academic versions for institutions; campus terms vary (one campus limits it to Automotive Engineering; another to on-campus coursework/PhD). | Desktop (Windows) | No | Thermal side of the systems lab (cooling failure). Studio can teach avionics/fuel heat-sink concepts with sourced parameters and simple multi-node models. |
| **Aviation ELA tools (Oliver Wyman ELM, Airbus ELAN, Codarra ELA, open-source loadAnalysis, spreadsheets)** | Various | ELM licensed to airlines/cargo operators (quote); Airbus ELAN in-house; loadAnalysis free (licence not stated); ASTM F2490-20 guide US$72. | Enterprise software, in-house tools, spreadsheets; loadAnalysis is a Python 3.12/FastAPI web app | No | Very high with the electrical architecture workspace. loadAnalysis shares Studio's stack but has no stated licence (so no reuse without permission); Studio's provenance and dynamic solver are the differentiators. |
| **eCalc (propCalc, xcopterCalc, setupFinder, perfCalc...) and other RC calculators (MotoCalc, Drive Calculator, Flyeval)** | eCalc (CH); MotoCalc; Drive Calculator; Flyeval (Beihang University Reliable Flight Control group) | eCalc: free demo (reduced functions, 20% random database), paid private membership, quotes for university/commercial/API; MotoCalc US$39 after 30-day trial; Flyeval web, no price shown; Drive Calculator historically free (site unreachable during research). | eCalc and Flyeval web; MotoCalc Windows (XP-10); Drive Calculator Windows (unverified) | No | Overlaps battery/motor sizing and CG. Studio's bench-CSV comparison and provenance could produce an 'evidence-graded' calculator that reports prediction error, which none of these do. |
| **PyBaMM and BLAST-Lite (open battery modelling)** | PyBaMM open-source team; NREL (now NLR) | Free; both BSD-3-Clause | Python on Windows/macOS/Linux; BLAST-Lite also MATLAB | Yes | Directly serves README step 3 (discharge curves at several loads). Studio can wrap PyBaMM as its cell model, import citations into provenance fields, and use BLAST-Lite for capacity fade over repeated missions. |
| **Cameo Systems Modeler / CATIA Magic** | Dassault Systemes (No Magic) | Quote-only; Simulation Toolkit, Paramagic and Merge plugins cost extra; FLEXnet floating licences; academic route via EduSpace/training (no public academic price). | Cross-platform Java desktop; Teamwork Cloud server; 3DEXPERIENCE integration | No | Studio's configuration + evidence register is a lightweight traceable model. Exporting SysML v2 text would let student work flow into CATIA Magic/SysON while Studio keeps the physics and evidence. |
| **Eclipse Capella (Arcadia) and open SysML v2 tools (SysON, OMG Pilot Implementation)** | Eclipse Foundation, Obeo, CEA List; OMG SysML v2 team | Free open source; Obeo sells support and a SysON enterprise edition | Capella desktop Windows/Linux/macOS (x86_64 and aarch64); SysON web; Pilot via Jupyter kernel and Eclipse editors | Yes | Low-moderate. Studio could emit SysML v2 textual models (parts, ports, attributes with units, requirement checks) to act as the physics-plus-evidence backend for open MBSE courses. |
| **Electrified-aircraft sizing frameworks (RCAIDE/SUAVE, NASA Aviary and NDARC, OpenConcept, FAST-GA)** | UIUC LEADS (RCAIDE), Stanford (SUAVE), NASA, U. Michigan MDO Lab (OpenConcept), ISAE-SUPAERO (FAST-GA) | Free: RCAIDE AGPL-3.0, SUAVE LGPL-2.1, OpenConcept MIT, FAST-GA GPL-3.0, Aviary NASA open-source licence; NDARC via NASA Software Usage Agreement (foreign access academic only). | Python (cross-platform); NDARC executables under NASA agreement | Yes | Overlaps Studio's aerodynamics (ISA, E387 polars, level flight), CG and survey missions. Studio can be the GUI/teaching layer with provenance and measured validation that these research codes lack, possibly importing their sizing outputs. |

<details>
<summary>Strengths, weaknesses, audience and sources for each tool</summary>

#### MATLAB/Simulink + Simscape Electrical/Battery + Aerospace Blockset

*Multi-domain dynamic system simulation / model-based design.* Audience: Industry model-based design teams, universities with campus licences, students

Strengths:

- Ready aircraft power models: half-aircraft AC network with generator, TRU and DC bus; phasor mode runs whole flight cycles and harmonic studies (File Exchange 44124).
- Hybrid/more-electric aircraft model (v2.0, R2025b) with real-time runs and FMU export; doc example sizes electric aircraft (E-Fan, Pipistrel presets) via battery/payload sweeps for range and endurance.
- eVTOL battery-pack example adds module cooling plates; UAV Toolbox example sweeps battery size 300-3000 Wh over an urban VTOL mission.

Weaknesses:

- Examples rely on unnamed 'manufacturer-specific' cell parameters and show no comparison with test data.
- Realistic aircraft examples need 5-7 products (Simscape Battery/Driveline/Fluids, Aerospace Blockset); Aerospace Blockset is not in the Student Suite.
- No ELA-style tables (bus x phase x time band) or certification-style reports; power needs come from simulation runs.
- Students now pay every year; perpetual option removed.

Sources: [mathworks.com](https://www.mathworks.com/matlabcentral/fileexchange/44124-aircraft-power-network-in-simscape-electrical) · [mathworks.com](https://www.mathworks.com/matlabcentral/fileexchange/75289-more-electric-aircraft-in-simscape) · [mathworks.com](https://www.mathworks.com/help/sps/ug/model-electric-aircraft-in-simscape.html) · [mathworks.com](https://www.mathworks.com/help/sps/ug/electric-aircraft-vtol-battery-pack.html) · [au.mathworks.com](https://au.mathworks.com/help/uav/ug/uav-battery-sizing-for-mission-urban-environment.html) · [mathworks.com](https://www.mathworks.com/store/products/student/ML) · [fr.mathworks.com](https://fr.mathworks.com/matlabcentral/discussions/general/886260)

#### Dymola + aerospace Modelica libraries (EPS, Systems Cooling, Battery, Flight Dynamics)

*Modelica multi-domain system simulation.* Audience: Aerospace/automotive OEMs and suppliers, research labs (e.g., DLR), universities

Strengths:

- Aerospace library set: Aviation Systems, EPS, Systems Cooling, Flight Dynamics, Battery, Brushless DC Drives, Fluid Power, Hydrogen.
- EPS library covers DC and 800 Hz AC networks, phasor/dynamic-phasor and real-time runs, fault triggering and reconfiguration; HF generators and solid-state power distribution units.
- Systems Cooling library models airframe thermal management from avionics cold plates to cabin air; academic precedent (DLR MEA HVDC study, RPI Boeing 747 distribution model with FMI).

Weaknesses:

- Opaque pricing; libraries add cost one by one.
- Vendor pages make no empirical validation claims; validation burden falls on users.
- Requires Modelica expertise; not a guided teaching tool.

Sources: [3ds.com](https://www.3ds.com/products/catia/dymola/solutions-aerospace-defense) · [3ds.com](https://www.3ds.com/assets/invest/2026-06/3ds_2024_dymola_brochure_epsl_a4-1.pdf) · [3ds.com](https://www.3ds.com/assets/invest/2026-06/catia-dymola-systems-cooling-library-flyer.pdf) · [claytex.com](https://www.claytex.com/tech-blog/dymola-and-modelica-library-toolbox-licensing-options/) · [claytex.com](https://www.claytex.com/applications/academia/) · [core.ac.uk](https://core.ac.uk/download/31010421.pdf) · [sites.ecse.rpi.edu](https://sites.ecse.rpi.edu/~vanfrl/documents/publications/conference/2020/CP176_SKLVHN_Modelica_BoeingPowerSystem.pdf)

#### Modelon Impact (+ Modelon Library Suite)

*Cloud/self-hosted Modelica platform with aircraft libraries.* Audience: Industrial simulation teams; some academia

Strengths:

- Aircraft libraries (2026.1): Aircraft Dynamics 1.15, Environmental Control 4.1, Fuel System 6.1, Jet Propulsion 2.12, plus Electrification 2.2, Liquid Cooling, Vapor Cycle, Heat Exchanger.
- Browser collaboration, JupyterLab and REST APIs, FMU import/export, shareable apps for non-experts.

Weaknesses:

- Aerospace libraries only on request for Pro; pricing opaque.
- Needs cloud/server; not an offline student desktop tool.

Sources: [help.modelon.com](https://help.modelon.com/latest/applications/modelon_libraries/modelon_libraries_overview/) · [modelon.com](https://modelon.com/impact/)

#### OpenModelica

*Open-source Modelica environment.* Audience: Students, researchers, SMEs

Strengths:

- Free full Modelica toolchain (OMEdit, FMI co-simulation) able to run Modelica Standard Library electrical/thermal models.
- Active cadence: 1.26.0 (Dec 2025), 1.27.x stable (Jul-Oct 2026), 1.28 beta (Dec 2026); OMEdit moving to Qt6 and the browser.
- Used as an external solver by Cameo, so it bridges MBSE and physics.

Weaknesses:

- Aerospace system libraries (EPS, ECS, fuel) are mostly commercial (Dymola/Modelon).
- Patch releases fixing OMEdit crashes and incorrect code generation (1.26.1) signal robustness gaps.

Sources: [github.com](https://github.com/OpenModelica/OpenModelica/releases) · [openmodelica.org](https://openmodelica.org/news/openmodelica-1.26.0/) · [openmodelica.org](https://openmodelica.org/news/openmodelica-1.26.1/) · [3ds.com](https://www.3ds.com/products/catia/no-magic/cameo-systems-modeler)

#### Wolfram System Modeler

*Modelica environment tied to Wolfram Language.* Audience: Educators, students, Mathematica users

Strengths:

- Modelica Standard Library built in, FMI export/import, optimized simulation executables.
- Strong notebook-based analysis and flexible student terms (semester/monthly).

Weaknesses:

- Aircraft-system library ecosystem thinner than Dymola/Modelon.
- Student desktop limited to 4 cores; recurring subscription.

Sources: [wolfram.com](https://www.wolfram.com/system-modeler/pricing/students/) · [us.fitgap.com](https://us.fitgap.com/products/012715/wolfram-systemmodeler)

#### Simcenter Amesim

*1D multi-physics system simulation (hydraulic, pneumatic, thermal, electrical).* Audience: Aerospace/automotive system engineers; students

Strengths:

- Free non-expiring student edition with mechanical, signal, hydraulic, pneumatic, thermal and electrical libraries, tutorials and demos.
- Industrial 1D standard that pairs with Siemens Capital for electrical design.

Weaknesses:

- Student models watermarked and non-transferable; Windows-only; download page still lists Vista-10.
- No aircraft-specific electrical content visible in the student edition.

Sources: [resources.sw.siemens.com](https://resources.sw.siemens.com/en-US/download-simcenter-amesim-student-edition) · [blogs.sw.siemens.com](https://blogs.sw.siemens.com/simcenter/the-simcenter-amesim-student-edition-gets-revamped-download-it/)

#### Siemens Capital (Capital Load Analyzer; Capital Electra X / X Panel Designer)

*EWIS/electrical design with automated electrical load analysis.* Audience: Aircraft OEM / tier-1 electrical and EWIS engineers

Strengths:

- Load Analyzer pulls design data from the electrical digital twin and analyses each generator, rectifier, battery and bus per flight phase (takeoff, ascent, cruise, descent, landing), incl. emergency load shedding and failure modes.
- Manages single-line diagrams, operation scenarios, compliance per configuration/variant and custom report templates.

Weaknesses:

- Enterprise-only; tied to Capital's data model.
- White paper cites no specific regulations and offers unsupported 'industry-first' savings claims.

Sources: [resources.sw.siemens.com](https://resources.sw.siemens.com/en-US/white-paper-electrical-load-analysis-in-aircraft-electrical-systems/) · [resources.sw.siemens.com](https://resources.sw.siemens.com/en-US/video-load-analyzer/) · [plm.sw.siemens.com](https://plm.sw.siemens.com/en-US/capital/products/capital-electra-x/pricing) · [capterra.com](https://www.capterra.com/p/201130/Electra-Cloud/)

#### Zuken E3.series

*Electrical, wire-harness and cabinet CAD (EWIS design).* Audience: Harness/cabinet designers in aerospace, automotive, industrial

Strengths:

- Functional design to schematics, formboards and manufacturing docs; Harness Builder module.
- 2026 release added 70+ enhancements (variants, cloud viewer); E3.series 2027 announced Sep 2026.

Weaknesses:

- Reviewer: 'too many configurable parts', very complex.
- No individual student licences; evaluations only in North America.
- No evidence of flight-phase ELA features.

Sources: [zuken.com](https://www.zuken.com/en/resource/e3-series-release-2027/) · [zuken.com](https://www.zuken.com/us/blog/whats-new-in-e3-series-2026-for-electrical-design/) · [zuken.com](https://www.zuken.com/en/university) · [zuken.com](https://www.zuken.com/us/test-drive-zuken-software/) · [zuken.com](https://www.zuken.com/us/e3series-faq/) · [sourceforge.net](https://sourceforge.net/software/product/E3.series/) · [capterra.co.uk](https://www.capterra.co.uk/reviews/179966/e3-series)

#### Ansys Twin Builder / SCADE / STK

*System simulation and digital twins; safety-critical embedded software; mission/flight scenario analysis.* Audience: Aerospace/defense industry, universities

Strengths:

- Twin Builder: multi-domain system models plus reduced-order models from 3D physics.
- SCADE KCG code generator qualified for DO-178C/DO-330 TQL-1 (commercial).
- STK: mission/flight scenario analysis with academic teaching bundles.

Weaknesses:

- 15-component student cap rules out whole-aircraft power systems; FMU export restricted.
- Post-merger integration (first combined capabilities expected 1H 2026) adds licensing uncertainty.
- Free STK tier removed.

Sources: [news.synopsys.com](https://news.synopsys.com/2025-07-17-Synopsys-Completes-Acquisition-of-Ansys) · [ansys.com](https://www.ansys.com/en-in/academic/students/ansys-electronics-desktop-student) · [ansys.com](https://ansys.com/academic/students/ansys-scade-student) · [ansys.com](https://www.ansys.com/products/embedded-software/ansys-scade-suite) · [lsas-tec.freshdesk.com](https://lsas-tec.freshdesk.com/support/solutions/articles/150000140879-free-stk-options) · [agi.com](https://www.agi.com/about/EAP)

#### GT-SUITE (+ GT-AutoLion)

*Multi-physics system simulation (thermal, fluids, electrical, battery).* Audience: Automotive and aerospace thermal/propulsion engineers; universities

Strengths:

- Aerospace coverage: electric/hybrid/turbine propulsion, fuel systems, 3D cabin ECS, landing gear, cryogenics; CAD-to-1D conversion.
- Aircraft thermal-load example: avionics-bay heat rejected via vapour cycle into fuel as heat sink.
- GT-AutoLion electrochemical battery modelling.

Weaknesses:

- Student access depends on institutional deals with restrictive terms.
- Aerospace pages do not mention mission profiles or measured-data calibration.

Sources: [gtisoft.com](https://www.gtisoft.com/aerospace) · [gtisoft.com](https://www.gtisoft.com/managing-aircraft-thermal-loads-in-gt-suite) · [gtisoft.com](https://www.gtisoft.com/academic-program) · [ccit.clemson.edu](https://ccit.clemson.edu/individual-licenses/?id=342&l=1) · [workflow.engin.umich.edu](https://workflow.engin.umich.edu/software/4343)

#### Aviation ELA tools (Oliver Wyman ELM, Airbus ELAN, Codarra ELA, open-source loadAnalysis, spreadsheets)

*Electrical load analysis for certification and continued airworthiness.* Audience: OEM electrical engineers, airline/MRO engineering, STC holders, avionics installers

Strengths:

- ELM maintains a living ELA for operators as aircraft are modified, recording loads per flight phase.
- Codarra package (per an older Linkoping thesis) follows MIL-E-7016F and visualises phases and loss-of-power cases.
- loadAnalysis (2026): JSON aircraft model with AC/DC buses, sources, TRUs, contactors and loads in transient/short-term/continuous bands; failure scenarios; fails any case with an unpowered essential load.

Weaknesses:

- Commercial tools are opaque and priced for airlines/OEMs; spreadsheets still common.
- Static summations only: no time-domain battery/thermal behaviour; loadAnalysis does no automatic reconfiguration and disclaims certification use.
- ASTM F2490-20 excludes electric propulsive loads.

Sources: [oliverwyman.com](https://www.oliverwyman.com/vector/capabilities/digital-services-products/electrical-load-analysis.html) · [diva-portal.org](http://www.diva-portal.org/smash/get/diva2:874888/FULLTEXT01) · [github.com](https://github.com/truffio/loadAnalysis) · [store.astm.org](https://store.astm.org/f2490-20.html) · [resources.sw.siemens.com](https://resources.sw.siemens.com/en-US/white-paper-electrical-load-analysis-in-aircraft-electrical-systems/)

#### eCalc (propCalc, xcopterCalc, setupFinder, perfCalc...) and other RC calculators (MotoCalc, Drive Calculator, Flyeval)

*Electric propulsion sizing for RC aircraft and multirotors.* Audience: Hobbyists, student UAV / design-build-fly teams, small drone makers

Strengths:

- eCalc: >16,000 components, frequent database updates, calculators for fixed wing, multirotor, EDF, performance, CG/neutral point (cgCalc) and prop performance (bladeCalc). No 'setupCalc' listed; setupFinder exists.
- Flyeval: hover time, payload, max speed, wind resistance; exports control-model parameters as XML; offers calibrated and formula-only algorithms.
- MotoCalc: wizard-driven setup selection and flight-time prediction at low cost.

Weaknesses:

- No quantified accuracy or validation published; data sourcing for motors/props/batteries not described.
- Flyeval warns its formula-only algorithm may deviate from real results.
- MotoCalc dated (copyright 2021, Windows XP-10); closed databases; no avionics/ELA.

Sources: [ecalc.ch](https://www.ecalc.ch/) · [motocalc.com](http://www.motocalc.com/) · [flyeval.com](https://flyeval.com/) · [flyeval.com](https://flyeval.com/paper/) · [drivecalc.de](http://www.drivecalc.de/)

#### PyBaMM and BLAST-Lite (open battery modelling)

*Battery electrochemical simulation and degradation/lifetime models.* Audience: Battery researchers, students, system engineers

Strengths:

- PyBaMM: physics models (e.g., DFN), experiment API with step strings (CC/CV/rest), print_citations(), parameter sets carrying literature citations (Chen2020 LG M50, Marquis2019 Kokam), custom sets via entry points; monthly CalVer releases (26.12.0.0 on 8 Dec 2026).
- BLAST-Lite: degradation models identified from public lab ageing data for LFP, NMC, NCA, LMO and more, driven by SOC and temperature time series; life distributions.

Weaknesses:

- Code-only; no aircraft mission GUI.
- Some PyBaMM parameter values are example/fitted and not representative of a real cell.
- BLAST-Lite extrapolates 1-3-year tests to 10+ years (authors: treat as qualitative); no cell-to-cell variation; pack life may be 20-30% shorter; EV/stationary focus.

Sources: [github.com](https://github.com/pybamm-team/PyBaMM) · [pypi.org](https://pypi.org/project/pybamm/) · [docs.pybamm.org](https://docs.pybamm.org/en/latest/source/api/parameters/parameter_sets.html) · [github.com](https://github.com/NREL/BLAST-Lite)

#### Cameo Systems Modeler / CATIA Magic

*MBSE (SysML v1 and v2) with simulation.* Audience: Aerospace/defense systems engineers; MBSE courses

Strengths:

- Industry SysML workhorse: requirements, traceability matrices, Teamwork Cloud versioning.
- Simulation Toolkit solves constraints (mass, power, etc.) with MATLAB, Mathematica, OpenModelica solvers.
- CATIA Magic SysML v2 with two-way text/diagram sync; 2026x early-experience programme.

Weaknesses:

- Paid add-ons for simulation and trade studies; opaque pricing.
- Power/mass budgets are parametric roll-ups; physics and measured evidence live in external tools.

Sources: [3ds.com](https://www.3ds.com/products/catia/no-magic/cameo-systems-modeler) · [3ds.com](https://www.3ds.com/products/catia/catia-magic)

#### Eclipse Capella (Arcadia) and open SysML v2 tools (SysON, OMG Pilot Implementation)

*Open-source MBSE.* Audience: Systems engineering students, SMEs, research and aero/defence teams

Strengths:

- Capella: guided Arcadia method; add-ons for requirements, collaboration, safety; current 7.1.1 builds.
- SysML v2 formally adopted by OMG on 30 Jun 2025 (ISO-bound edits Mar 2026); release repo ships Jupyter kernel, Eclipse editors and libraries.
- SysON 2026.11: web SysML v2 modeller with textual notation import/export and 'Capella for SysON'.

Weaknesses:

- Capella is Arcadia-specific, not SysML; native Capella exchange with SysON not yet available.
- SysON evolving fast; features may change between 8-week releases.
- No built-in physics or evidence linkage.

Sources: [mbse-capella.org](https://mbse-capella.org/) · [github.com](https://github.com/eclipse-capella/capella/releases) · [github.com](https://github.com/Systems-Modeling/SysML-v2-Release) · [mbse-syson.org](https://mbse-syson.org/)

#### Electrified-aircraft sizing frameworks (RCAIDE/SUAVE, NASA Aviary and NDARC, OpenConcept, FAST-GA)

*Conceptual sizing and mission analysis for hybrid-electric/eVTOL.* Audience: Researchers, graduate students, senior design courses

Strengths:

- RCAIDE: closed-loop powertrain network solver across electrical/thermal/mechanical domains with battery SOC, 30+ mission segments, noise/emissions; aero validated vs NASA CRM wind-tunnel data (R2 0.96 lift, 0.94 drag).
- Aviary (OpenMDAO, FLOPS/GASP methods, 2DOF and energy-state missions) is used in senior design courses; OpenConcept handles electric propulsion with detailed thermal management (250+ hybrid light-twin configs).
- NDARC sizes helicopters, tiltrotors, multicopters; NASA Ames publishes UAM concepts with electric, hybrid and turbo-electric propulsion.

Weaknesses:

- Code-first, steep learning curve, no GUI.
- RCAIDE batteries use chemistry lookup tables (physics/thermal battery models on roadmap); FAST-GA ships only conventional ICE models.
- Aviary 'under active development' - releases may break models; NDARC access restricted.

Sources: [github.com](https://github.com/leadsgroup/RCAIDE_LEADS) · [github.com](https://github.com/suavecode/SUAVE) · [github.com](https://github.com/OpenMDAO/Aviary) · [github.com](https://github.com/mdolab/openconcept) · [github.com](https://github.com/supaero-aircraft-design/FAST-GA) · [rotorcraft.arc.nasa.gov](https://rotorcraft.arc.nasa.gov/ndarc/) · [ntrs.nasa.gov](https://ntrs.nasa.gov/citations/20180003381)

</details>

### User pain points

- Perpetual student/home MATLAB licences ended on 1 Jan 2026. Students now pay ~US$119 every year with no maintenance-style option, and some users say they will switch to Python. *Who:* Students, hobbyists. *Sources:* [fr.mathworks.com](https://fr.mathworks.com/matlabcentral/discussions/general/886260)
- The aircraft-relevant MathWorks examples need products outside the Student Suite: Aerospace Blockset, Aerospace Toolbox, Simscape Battery/Driveline/Fluids. *Who:* Students, educators. *Sources:* [mathworks.com](https://www.mathworks.com/store/products/student/ML)
- ELA is largely manual, kept in spreadsheets or in-house tools that are disconnected from design data, so design changes are hard to track (vendor claim). *Who:* OEM/STC electrical engineers. *Sources:* [resources.sw.siemens.com](https://resources.sw.siemens.com/en-US/white-paper-electrical-load-analysis-in-aircraft-electrical-systems/)
- Per-system load data sits in proprietary manufacturer ELA documents, so research and teaching have no public datasets. *Who:* Researchers, educators. *Sources:* [mdpi.com](https://www.mdpi.com/2226-4310/11/12/958)
- AC 43.13-1B's 80% continuous-load rule is only a rule of thumb, and it leaves 'approximately 80%' for the technician to interpret (the commentary dates from 2004 and may be stale). *Who:* Avionics installers, A&P mechanics, owners. *Sources:* [raanz.org.nz](https://raanz.org.nz/techproject/FAA%20AC43.13%20b/Chapter%2011.pdf) · [aea.net](http://aea.net/avionicsnews/anarchives/ttdec04.pdf)
- Free student editions are capped or locked. Twin Builder Student allows at most 15 components and restricts FMU export. Amesim Student models are watermarked and Windows-only. The free STK base model was discontinued after v12.2. *Who:* Students. *Sources:* [ansys.com](https://www.ansys.com/en-in/academic/students/ansys-electronics-desktop-student) · [resources.sw.siemens.com](https://resources.sw.siemens.com/en-US/download-simcenter-amesim-student-edition) · [lsas-tec.freshdesk.com](https://lsas-tec.freshdesk.com/support/solutions/articles/150000140879-free-stk-options)
- Harness CAD is hard to learn: one reviewer says E3.series has too many configurable parts and is very complex. There are no individual student licences, and evaluations are North America-only. *Who:* Harness designers, students. *Sources:* [capterra.co.uk](https://www.capterra.co.uk/reviews/179966/e3-series) · [zuken.com](https://www.zuken.com/us/test-drive-zuken-software/)
- RC/drone calculators publish neither accuracy figures nor data provenance. eCalc's free demo uses a 20% random database, and Flyeval warns that its formula-only algorithm can deviate from real results. *Who:* Hobbyists, student UAV teams. *Sources:* [ecalc.ch](https://www.ecalc.ch/) · [flyeval.com](https://flyeval.com/)
- Battery parameter sets mix measured values with example or fitted values that are not representative of a real cell. *Who:* Battery modellers, students. *Sources:* [docs.pybamm.org](https://docs.pybamm.org/en/latest/source/api/parameters/parameter_sets.html)
- Battery life models are trained on 1-3-year tests but extrapolated to more than 10 years, so the authors advise treating them as qualitative. Pack life may be 20-30% shorter than cell life. *Who:* Battery/system engineers. *Sources:* [github.com](https://github.com/NREL/BLAST-Lite)
- Open eVTOL/hybrid sizing tools still model batteries with chemistry lookup tables; physics and thermal battery models are only on the roadmap. *Who:* Researchers, graduate students. *Sources:* [github.com](https://github.com/leadsgroup/RCAIDE_LEADS)
- NASA's NDARC requires a Software Usage Agreement, and outside the US only academic institutions can get access. *Who:* Non-US teams, SMEs. *Sources:* [rotorcraft.arc.nasa.gov](https://rotorcraft.arc.nasa.gov/ndarc/)
- Commercial Modelica and MBSE pricing is opaque. Dymola academic prices are quote-only, Modelon's aerospace libraries are 'on request' for Pro users, and Cameo's simulation and trade-study plugins cost extra. *Who:* Educators, small teams. *Sources:* [claytex.com](https://www.claytex.com/tech-blog/dymola-and-modelica-library-toolbox-licensing-options/) · [help.modelon.com](https://help.modelon.com/latest/applications/modelon_libraries/modelon_libraries_overview/) · [3ds.com](https://www.3ds.com/products/catia/no-magic/cameo-systems-modeler)
- Fast-moving open tools break models: Aviary says new releases may require model updates, and SysON features may change between its 8-week releases. *Who:* Course instructors, researchers. *Sources:* [github.com](https://github.com/OpenMDAO/Aviary) · [mbse-syson.org](https://mbse-syson.org/)
- Campus GT-SUITE licences can be restricted by department (e.g., Automotive Engineering only). *Who:* Aerospace students. *Sources:* [ccit.clemson.edu](https://ccit.clemson.edu/individual-licenses/?id=342&l=1)

### Trends

- **Student licensing is shifting to subscriptions.** MathWorks ended perpetual Student/Home licences on 1 Jan 2026; the Student Suite is now ~US$119/yr, and commenters say they will move to Python or Julia. *Sources:* [fr.mathworks.com](https://fr.mathworks.com/matlabcentral/discussions/general/886260)
- **SysML v2 is a formal standard and tools are racing to support it.** OMG formally adopted KerML 1.0, SysML 2.0 and the API 1.0 on 30 Jun 2025. CATIA Magic claims full SysML v2 with text/diagram sync (2026x early programme). SysON 2026.11 is a web modeller, and Capella is moving to SysML v2 via Capella for SysON. *Sources:* [github.com](https://github.com/Systems-Modeling/SysML-v2-Release)
- **ELA is moving from spreadsheets to digital-thread automation.** Siemens says ELA is still mostly manual in spreadsheets. Its Load Analyzer derives per-phase ELA from the wiring digital twin, and Oliver Wyman's ELM keeps living ELAs for operators. *Sources:* [resources.sw.siemens.com](https://resources.sw.siemens.com/en-US/white-paper-electrical-load-analysis-in-aircraft-electrical-systems/)
- **Open-source Python tools are spreading in ELA and aircraft sizing.** A 2026 open-source ELA tool (Python 3.12, MIL-E-7016F summation) has appeared. RCAIDE, Aviary, OpenConcept and FAST-GA all build on Python/OpenMDAO. *Sources:* [github.com](https://github.com/truffio/loadAnalysis)
- **System modelling is moving into the browser and the cloud.** Modelon Impact runs in the cloud. OpenModelica 1.27/1.28 adds a browser playground and WebAssembly OMEdit experiments. SysON is web-based, and Capital Electra X is cloud-native. *Sources:* [github.com](https://github.com/OpenModelica/OpenModelica/releases)
- **Simulation software vendors are consolidating.** Synopsys closed its Ansys acquisition on 17 Jul 2025 and expects integrated capabilities in 1H 2026. No Magic now sits inside CATIA Magic. *Sources:* [news.synopsys.com](https://news.synopsys.com/2025-07-17-Synopsys-Completes-Acquisition-of-Ansys)
- **Open battery modelling is maturing and builds in citations.** PyBaMM ships monthly releases (26.12.0.0 on 8 Dec 2026) with print_citations() and cited parameter sets. BLAST-Lite publishes degradation models fitted to public ageing data. *Sources:* [pypi.org](https://pypi.org/project/pybamm/)
- **eVTOL certification raises battery and power-distribution rigour while ELA standards lag.** SC-VTOL covers power generation, storage and distribution (VTOL.2525) and adds a means of compliance for propulsion-battery thermal runaway, using DO-311A as a baseline. ASTM F2490-20 still excludes electric propulsion loads. *Sources:* [store.astm.org](https://store.astm.org/f2490-20.html)
- **Vendor 'virtual twin' examples rarely show validation against measurements.** The MathWorks electric aircraft and eVTOL examples show no test-data comparison and use unnamed manufacturer cell parameters. Dymola's aerospace page makes no empirical claims. *Sources:* [mathworks.com](https://www.mathworks.com/help/sps/ug/electric-aircraft-vtol-battery-pack.html)
- **Desktop hobby calculators are stagnating while web calculators keep growing.** MotoCalc's page shows copyright 2021 and lists Windows XP-10, and Drive Calculator's site could not be reached. eCalc keeps adding calculators (bladeCalc in 2024) and updating its database. *Sources:* [ecalc.ch](https://www.ecalc.ch/)

### Unserved needs

| Opportunity | Why it is unserved | Fit with Studio | Effort |
| --- | --- | --- | --- |
| Teaching-grade ELA module: - load tables per bus, flight phase and time band (5 s / 5 min / continuous) - main, essential, emergency and battery buses - contactor failure scenarios and an 'essential load unpowered' check - emergency battery endurance with a load-shed timeline - a separate AC 43.13-1B 80% check, labelled 'not an ELA' Every load value carries provenance: datasheet, measured or assumed. | Commercial ELA tools (Capital Load Analyzer, ELM) are enterprise-only and tied to proprietary wiring data. Simulink and Modelica produce dynamics, not ELA tables. The new open-source ELA tool is a static sum with no provenance and no time-domain coupling, and industry still keeps many ELAs in spreadsheets. | Directly extends the equipment library (power demand, bus connection), the DC bus margin view, the generator-outage fault and the evidence register. Following the ASTM F2490 / MIL-E-7016F structure teaches students the real deliverable. | M |
| Mission-phase coupling: derive phase schedules and duty cycles (taxi to landing; landing light, pitot heat, flaps) from the JSBSim C172 replay or survey missions, run the electrical-thermal solver, and plot dynamic battery state of charge and temperature against the static ELA bands. | ELA tools are static, RC calculators ignore avionics loads, and vendor examples use abstract flight cycles with unnamed parameters. | Reuses the Cessna flight, survey flight and systems-lab code; shows Studio's cross-workspace integration. | M |
| Evidence-graded electric-propulsion sizing: a motor/prop/battery calculator for UAVs and light electric aircraft that shows each input's provenance and a held-out prediction error from bench CSVs (static thrust and current, discharge at several C-rates). | eCalc, MotoCalc and Flyeval publish no quantified validation and no data sources; Flyeval itself warns its formula model can deviate. | Trade studies already compute bias, RMSE and residuals against bench CSVs, and README step 3 already plans validation with one condition withheld. | M |
| PyBaMM/BLAST-Lite bridge: optional cell models (equivalent-circuit or SPMe) whose parameter-set citations flow into Studio's provenance fields, plus BLAST-Lite capacity fade over repeated survey missions, with its 'qualitative' caveat entered automatically in the evidence register. | Both are code libraries with no aircraft-mission GUI; the commercial equivalents need Simscape Battery or GT-AutoLion licences. | Same Python stack, and the BSD-3 licences are permissive. Fills the battery-curve dataset gap in the README. | M |
| Electric-propulsion power and essential-bus survival module: a high-voltage propulsion bus, a DC-DC converter and a low-voltage avionics bus; checks reserve energy at landing and essential-load endurance after source failures; adds a battery thermal-runaway evidence checklist that cites SC-VTOL guidance and DO-311A. | ASTM F2490-20 excludes electric propulsion loads. Open sizing tools track energy but not whether essential buses stay powered. Certification-grade tools are proprietary. | Builds on the ELA module and the battery model; the regulatory references slot into the evidence register. | L |
| FMI interoperability: export Studio's electrical-thermal network as an FMU, and import FMUs from OpenModelica, Dymola or Simscape to compare against the same bench data in trade studies. | Professional tools exchange FMUs, but free tiers restrict export (Twin Builder Student), and no open, evidence-first host compares FMUs against measurements. | The trade-study matrix, baseline pinning and configuration hash already support side-by-side, reproducible runs. | L |
| Requirement-to-evidence traceability with SysML v2 text export: parts, ports, attributes with units, and requirement checks linked to runs and measured data, readable by SysON, the OMG pilot implementation or CATIA Magic. | SysML v2 became formal in June 2025, but the open tools are still maturing, Cameo charges extra for simulation, and Capella is Arcadia-only. None ties requirements to runnable physics plus measured evidence for students. | The model evidence register and configuration hash are a natural traceability backbone; positions Studio inside MBSE courses. | L |
| Wire sizing and circuit-protection checker: wire gauge, voltage drop and breaker size per load, using AC 43.13-1B chapter 11 wire-rating guidance, with wire lengths taken from component stations in the 3D configuration. | Harness CAD (E3.series, Capital) is complex and licensed to companies or institutions; student tools ignore wiring entirely. | Stations and bus connections already exist, so this adds realism to the electrical architecture at low cost. | M |
| Classroom ELA assignment packs with headless autograding (e.g., add a display or autopilot to a C172 and prove the battery still carries essential loads for 30 minutes). | Real ELA data is proprietary, commercial tools have no curricula or autograding, and open tools lack teaching material. | Uses the existing headless re-runner, configuration hash and offline lab guides. | S |
| A free, offline, versioned Windows student release with an explicit licence, positioned as a no-licence-server option for introductory aircraft-systems courses. | MATLAB moved students to annual subscriptions, Amesim Student is Windows-only and watermarked, Twin Builder Student is capped at 15 components, and Dymola, Modelon and Cameo prices are quote-only. | This is README step 4. It needs packaging and a licence choice, since the repo has no LICENSE file today. | M |

## Flight simulation, mission planning and flight data

*Scope: Flight simulation, autonomy/SITL, mission and survey planning, and flight-data analysis.*

The tools in this segment fall into three groups that don't connect. (1) Physics and simulation engines: JSBSim, FlightGear, X-Plane, MSFS 2024, ArduPilot/PX4 SITL, and photoreal simulators (Project AirSim, Isaac Sim/Pegasus). Several can simulate wind and turbulence, but none scores guidance or survey quality. (2) Planners: QGroundControl, Mission Planner, UgCS and DJI Pilot 2. They work out overlap and flight time from camera geometry and set speeds, assuming still air. Wind is left to rules of thumb such as more sidelap, flying crosswind, or distance-based triggering. Energy planning is at most battery-swap splitting (UgCS), distance-only return-to-home triggers (DJI, PX4), or a community request (ArduPilot). (3) Log tools: UAV Log Viewer, Flight Review, PlotJuggler, Foxglove, MAVExplorer and the QGC 5.1 Log Viewer. Each shows logs one at a time and never scores a simulation against a flight. MATLAB UAV Toolbox comes closest to an end-to-end workflow, but it needs several paid products and its wind example compares paths only by eye. Market churn adds pressure. The FCC Covered List has blocked new DJI drone authorizations in the US since Dec 2025. PIX4Dcapture Pro was retired in Jul 2025. Gazebo Classic reached end of life in Jan 2025, AirSim has split into successor forks, Foxglove closed its source in 2024, and Isaac Sim needs an RTX 4080-class GPU. Users want open, stable, offline tools. Studio's opening is an evidence-first 'survey-in-wind lab' on an ordinary Windows laptop: a steering-law comparison scored on cross-track error, wind-aware overlap and energy predictions, and import of ULog/DataFlash logs to compare simulated and flown missions.

### Tools

| Tool | Vendor | Price and licence | Platforms | Open source | Relevance to Studio |
| --- | --- | --- | --- | --- | --- |
| **JSBSim** | JSBSim Team (community) | Free; LGPL-2.1 (library/Python), BSD (MATLAB S-function), MIT (Unreal plugin) | Windows, Linux, macOS (C++ library, CLI, Python wheels for 3.10-3.15) | Yes | High overlap: Studio already embeds jsbsim 1.3.3 for the C172P replay. What Studio could do: expose FGWinds turbulence and gust settings as experiment inputs with recorded sources, and add a small-UAV JSBSim model so survey steering can be checked against full 6-DoF dynamics. |
| **FlightGear** | FlightGear project (volunteers) | Free; GPL | Windows, macOS, Linux | Yes | Medium-low overlap: the 3D aircraft view and flight replay. What Studio could learn: the open property interface for scripted runs. Studio should stay lighter and put its effort into explained, quantitative results rather than visuals. |
| **X-Plane 12 (with Plane Maker)** | Laminar Research | Home about US$79.99. Universities and companies must buy a Pro licence: US$1,000 digital or US$1,250 USB key, one per computer | Windows, macOS, Linux | No | Medium overlap: Plane Maker parallels Studio's aircraft-configuration workspace. Where Studio can do better: show the source and uncertainty of every derived aero number, and run free on lab PCs. |
| **Microsoft Flight Simulator 2024** | Microsoft / Asobo Studio | Standard €79.99 on Steam; Deluxe to Aviator editions €109.99-219.99 | Windows, Xbox Series X\|S, PlayStation 5 (since 8 Dec 2025) | No | Low overlap: only the look and feel of flight replay. What Studio could learn: its guided mission and career structure motivates users. Studio could package lab guides as graded missions while keeping its models transparent. |
| **ArduPilot SITL** | ArduPilot project | Free; GPLv3 | Linux native (sim_vehicle.py); Windows via Mission Planner simulation or WSL; external simulator backends | Yes | High overlap for survey and fault experiments. Where Studio can do better: run several steering laws on identical wind seeds and score them, and export Studio scenarios as SITL parameter files so students can confirm results on real flight code. |
| **PX4 SITL with Gazebo (and SIH)** | PX4 / Dronecode (Linux Foundation) | Free; BSD-3 (PX4), Apache-2.0 (Gazebo) | Ubuntu 22.04/24.04 primary; macOS Apple Silicon; Windows via WSL2; Docker images for v1.18 | Yes | High overlap on steering and battery-reserve topics. What Studio could learn: add an NPFG-style law (handling wind stronger than airspeed) as a fourth steering method, and offer headless runs like SIH. Where Studio can do better: a Windows experience with nothing to install by hand. |
| **Project AirSim / Colosseum** | IAMAI Consulting (Project AirSim, inherited from Microsoft); Codex Laboratories (Colosseum) | Free; MIT (IAMAI sells enterprise support) | Project AirSim: Ubuntu 22.04, Windows 11, limited macOS (headless runtime); Unreal Engine 5.2/5.7/5.8. Colosseum: UE5 | Yes | Low-medium overlap. What Studio could learn: a deterministic step() API for repeatable experiments, and hosting JSBSim inside a larger simulator. Studio's edge: it runs on ordinary laptops and explains its metrics. |
| **NVIDIA Isaac Sim + Pegasus Simulator** | NVIDIA (Isaac Sim); Pegasus Simulator community | Free; Isaac Sim open-sourced under Apache-2.0 from 5.0; Pegasus BSD-3. Hardware costs are high | Windows 11 or Ubuntu 22.04/24.04 (Pegasus lists Ubuntu 22.04) | Yes | Minimal overlap; the contrast is that Studio runs on any student laptop. Studio could borrow the digital-twin framing for positioning but should stay deliberately lightweight. |
| **MATLAB/Simulink UAV Toolbox** | MathWorks | MATLAB + Simulink individual licence from US$940/yr (pricing page). UAV Toolbox add-on US$29 (student) or US$49 (home). Wind simulation also needs Aerospace Toolbox | Windows, macOS, Linux | No | Highest functional overlap (survey, wind, guidance, logs). Where Studio can do better: a free, opinionated end-to-end 'survey-in-wind' workflow with quantitative metrics and recorded sources, without licence stacking. |
| **Mission Planner** | ArduPilot community | Free; GPLv3 (C#/.NET) | Windows (official); Linux via Mono (partial); macOS experimental; Android | Yes | Medium-high overlap (survey transects, logs). What Studio could learn: distance-based triggering as the default, and a camera database. Where Studio can do better: show before flight how wind changes the overlap and flight time actually achieved. |
| **QGroundControl** | Dronecode / Linux Foundation | Free; dual-licensed Apache-2.0 / GPL-3.0 | Windows, macOS, Linux, Android, iOS | Yes | Medium-high overlap (survey layouts, log viewing). What Studio could adopt: .plan import/export for interchange. Where Studio can do better: wind-aware predictions of overlap, time and energy with the assumptions stated. |
| **UgCS** | SPH Engineering | UgCS Open free (for testing); PRO US$1,090 perpetual or US$790/yr; EXPERT US$1,890 perpetual (adds LiDAR); Enterprise custom | Windows 10/11, macOS 10.13+ | No | Medium overlap (survey planning). What Studio could learn: battery-swap-point planning and route export to many vendors. Where Studio can do better: show how wind and battery state move the swap points. |
| **DJI Pilot 2 / DJI Terra** | DJI | Pilot 2 comes with DJI enterprise drones. Terra (third-party price snapshot, Sep 2026): Standard about US$1,850/yr or US$5,280 perpetual; Flagship about US$3,700/yr or US$10,580 | Pilot 2: DJI enterprise controllers (Android). Terra: Windows PC | No | Medium overlap (survey outcomes). Where Studio can do better: explain the physics that black-box planners hide, and offer vendor-neutral planning that survives regulatory shifts. |
| **PIX4Dcapture Pro (discontinued)** | Pix4D | Not applicable: retired 31 Jul 2025 | iOS/Android (removed from app stores) | No | Medium overlap historically. Lesson: when a vendor exits, its users are stranded, which makes Studio's open scenario JSON and offline operation selling points. Pix4D now points users to UgCS, Drone Harmony and Map Pilot Pro. |
| **UAV Log Viewer** | ArduPilot community | Free; GPL-3.0 | Web (plot.ardupilot.org) or self-built static site | Yes | Medium overlap (replay and plots). What Studio could learn: preset plot bundles organised around questions. Where Studio can do better: compare a flown log against a Studio prediction. |
| **PX4 Flight Review** | PX4 / Dronecode | Free; BSD-3 | Web (review.px4.io) or self-hosted with Docker | Yes | Medium overlap (explanations similar to Studio's model inspector). What Studio could learn: a standard health-check report. Opportunity: its public CC-BY logs could seed validation datasets. |
| **PlotJuggler** | Davide Faconti / community | Free; MPL-2.0 (the browser build is GPL-3.0) | Windows, macOS (Apple Silicon), Linux, browser build | Yes | Medium overlap (Studio's CSV export and plots). What Studio could learn: saved layouts. Where Studio can do better: export CSV/MCAP that opens straight in PlotJuggler, while Studio supplies the aviation meaning. |
| **Foxglove** | Foxglove Technologies | Free (3 users, 10 GB); Pro US$20/mo plus US$42 per user beyond 3; academic free (.edu/.ac email); Enterprise custom | Web and desktop app | No | Low-medium overlap. What Studio could learn: MCAP as an interchange format, and a free academic tier to drive adoption. Where Studio can do better: offline, account-free analysis that explains its results. |
| **MAVExplorer (MAVProxy/pymavlink)** | ArduPilot community | Free; open source (MAVProxy, GPLv3) | Windows (MAVProxy installer), Linux, macOS (pip) | Yes | Medium overlap (the Equations depth of Studio's inspector). What Studio could learn: signals defined by expressions. Studio could ship ready-made derived-signal recipes with their sources recorded, e.g. the wind triangle reconstructed from logs. |

<details>
<summary>Strengths, weaknesses, audience and sources for each tool</summary>

#### JSBSim

*Open flight-dynamics engine (FDM).* Audience: FDM and simulation researchers, autopilot SITL developers, reinforcement-learning researchers

Strengths:

- Nonlinear 6-DoF dynamics with aircraft defined in XML; 1976 standard atmosphere and WGS84 earth model
- Wind: Dryden turbulence (Milspec/Tustin, MIL-F-8785C parameters) plus 1-cosine discrete gusts (FGWinds)
- Shared engine behind FlightGear, ArduPilot, PX4, Paparazzi and Project AirSim SITL
- Installs with pip; v1.3.3 published on PyPI on 16 Oct 2026

Weaknesses:

- No GUI or teaching layer; the online manual is still under construction (the PDF reference is legacy)
- Fidelity depends entirely on user-supplied aero tables; no built-in validation workflow
- No mission/survey planning, energy budgeting or log comparison

Sources: [raw.githubusercontent.com](https://raw.githubusercontent.com/JSBSim-Team/jsbsim/master/README.md) · [pypi.org](https://pypi.org/project/jsbsim/) · [jsbsim-team.github.io](https://jsbsim-team.github.io/jsbsim/classJSBSim_1_1FGWinds.html)

#### FlightGear

*Open-source flight simulator.* Audience: Hobbyists, educators, researchers who need a free visual simulator; visual front end for autopilot SITL

Strengths:

- Choice of flight models: JSBSim (with turbulence models) or geometry-based YASim
- 2024.1 stable line (Feb 2025; 2024.1.7 on 14 Aug 2026): dynamic shadows, OpenXR VR preview, World Scenery 3.0 preview
- Scriptable property tree, so runs can be driven by external scripts

Weaknesses:

- Slow major releases: 2020.3 was only replaced in 2025, and 2024.1 gets modest updates while a new renderer is built
- Legacy flight models (LaRCSim, UIUC) are slated for removal
- No mission planning, energy model or simulation-vs-log validation

Sources: [flightgear.org](https://www.flightgear.org/blog/release-2024-1-1/) · [flightgear.org](https://www.flightgear.org/blog/release-2024-1-7/) · [flightgear.org](https://www.flightgear.org/blog/release-2024-1-2/)

#### X-Plane 12 (with Plane Maker)

*Commercial flight simulator with aircraft designer.* Audience: Simulator pilots, flight schools (FAA-certifiable setups), universities, hobby aircraft designers

Strengths:

- Blade-element flight model; Plane Maker builds aircraft from geometry
- Pro licence unlocks the checks needed for FAA certification (with certified hardware), detailed failures and playback
- Modest minimum hardware (8 GB RAM, Vulkan GPU with 2 GB VRAM)

Weaknesses:

- Results are only as good as the geometry and polars entered; I found no published validation for UAVs
- Universities pay Pro prices; the digital Pro licence needs a permanent internet connection
- No survey planning, energy budgeting or log-validation workflow; the licence help page dates from 2020 (possibly stale)

Sources: [x-plane.com](https://www.x-plane.com/pro/) · [x-plane.helpscoutdocs.com](https://x-plane.helpscoutdocs.com/article/25-what-license-do-i-need) · [flyawaysimulation.com](https://flyawaysimulation.com/ask/answers/x-plane-12-cost-editions-add-ons/) · [flyawaysimulation.com](https://flyawaysimulation.com/ask/answers/is-x-plane-realistic/)

#### Microsoft Flight Simulator 2024

*Consumer flight simulator (familiarization and training aid).* Audience: Enthusiasts; student pilots using it for familiarization

Strengths:

- Photoreal streamed world with live weather; career mode with certification courses
- Steady stream of sim and world updates through 2026

Weaknesses:

- Not approved for flight training, and there is no commercial or professional licence (users have asked for one)
- Closed, unvalidated flight model; depends on online streaming (queues and loading failures at launch)
- Mixed Steam reviews: 59% positive overall

Sources: [en.wikipedia.org](https://en.wikipedia.org/wiki/Microsoft_Flight_Simulator_2024) · [store.steampowered.com](https://store.steampowered.com/app/2537590/Microsoft_Flight_Simulator_2024/) · [flightsimulator.com](https://www.flightsimulator.com/guide/new-flight-simmer-guide/) · [forums.flightsimulator.com](https://forums.flightsimulator.com/t/allow-license-for-commercial-flight-simulator-providers/705097)

#### ArduPilot SITL

*Autopilot software-in-the-loop simulation.* Audience: Autopilot developers, integrators, university UAV teams

Strengths:

- Runs the real flight code for every vehicle type; built-in physics or JSBSim, RealFlight, X-Plane or Gazebo backends
- Wind and faults set by parameters (SIM_WIND_DIR/SPD/TURB, GPS/RC loss, vibration); SIM_SPEEDUP for faster runs
- Replay re-runs the EKF on replay-enabled logs; a Lua example adds a wind-aware plane failsafe
- 4.7.0 stable (22 Jul 2026) includes EKF3 wind-estimate fixes

Weaknesses:

- SITL wind parameters are not passed to Gazebo; turbulence is thinly documented
- Generic vehicle models: how well results transfer depends on the model, and building models from logs is manual (GSoC 2026 proposals)
- Validation: one autopilot law per run, and no tool to overlay or score SITL against flight logs

Sources: [ardupilot.org](https://ardupilot.org/dev/docs/SITL_simulation_parameters.html) · [ardupilot.org](https://ardupilot.org/dev/docs/sitl-with-jsbsim.html) · [ardupilot.org](https://ardupilot.org/dev/docs/simulation-2.html) · [ardupilot.org](https://ardupilot.org/dev/docs/testing-with-replay.html) · [ardupilot.org](https://ardupilot.org/planner/docs/mission-planner-simulation.html) · [discuss.ardupilot.org](https://discuss.ardupilot.org/t/no-change-in-behaviour-after-setting-wind-in-sitl/55930) · [discuss.ardupilot.org](https://discuss.ardupilot.org/t/plane-4-7-0-released/144663)

#### PX4 SITL with Gazebo (and SIH)

*Autopilot SITL with robotics simulator.* Audience: Autonomy and robotics developers, ROS 2 users, research labs

Strengths:

- Gazebo (Harmonic) is the default; headless SIH for fast or CI runs; simulator runs in lockstep with PX4
- Wind through windy worlds and plugins (mean, maximum, gusts)
- NPFG fixed-wing guidance (since v1.14) handles wind stronger than airspeed; v1.18 adds Guided Course mode and a low-battery return based on distance home

Weaknesses:

- Setup friction: Harmonic dependency and plugin errors, Wayland workarounds, and a WSL guide written for Gazebo Classic
- Gazebo Classic was downgraded to community support and reached end of life, forcing migrations
- Wind effects are hard to see without tuning; no survey-quality or guidance-comparison metrics; validation is manual

Sources: [docs.px4.io](https://docs.px4.io/main/en/simulation/) · [docs.px4.io](https://docs.px4.io/main/en/releases/1.18.html) · [discuss.px4.io](https://discuss.px4.io/t/unable-to-simulate-wind-via-make-px4-sitl-gz-x500-windy/45696) · [discuss.px4.io](https://discuss.px4.io/t/px4-dev-call-january-12-2022/25689) · [docs.px4.io](https://docs.px4.io/main/en/dev_setup/dev_env_windows_wsl.html)

#### Project AirSim / Colosseum

*Photoreal autonomy simulators (successors to AirSim).* Audience: Perception and autonomy researchers, AI training, industry and defence R&D

Strengths:

- Photoreal UE5 sensors or a headless runtime; Python API with step() control
- PX4 SITL/HITL and ArduPilot SITL; physics options: fast model, JSBSim fixed-wing (Cessna 310, Skywalker X8), Simulink
- Colosseum keeps the original AirSim API alive on UE5

Weaknesses:

- Microsoft discontinued AirSim (announced 2022, possibly stale) and later Project AirSim; the community is split across forks
- Unreal builds are resource-intensive; PX4 docs call the setup 'not trivial'
- No documented wind or battery models; no survey or log-validation features

Sources: [github.com](https://github.com/iamaisim/ProjectAirSim) · [microsoft.github.io](https://microsoft.github.io/AirSim/) · [GitHub.com](https://GitHub.com/CodexLabsLLC/Colosseum) · [docs.px4.io](https://docs.px4.io/main/en/simulation/community_supported_simulators.html)

#### NVIDIA Isaac Sim + Pegasus Simulator

*GPU photoreal robotics simulator with drone extension.* Audience: Vision and AI autonomy researchers, digital-twin teams

Strengths:

- RTX-rendered cameras and lidar for perception and synthetic data
- Pegasus adds PX4 (and experimental ArduPilot) multirotor SITL, multiple vehicles and Python control (v5.1.0, Oct 2025)

Weaknesses:

- Minimum hardware is an RTX 4080 with 16 GB VRAM plus 32 GB RAM; Windows 10 is not supported
- Multirotors only; no wind, aero or battery modelling described
- Version churn: Pegasus lags Isaac Sim releases, and frame rate collapses once sensors are added

Sources: [github.com](https://github.com/PegasusSimulator/PegasusSimulator) · [docs.isaacsim.omniverse.nvidia.com](https://docs.isaacsim.omniverse.nvidia.com/latest/installation/requirements.html) · [developer.nvidia.com](https://developer.nvidia.com/isaac/sim) · [forums.developer.nvidia.com](https://forums.developer.nvidia.com/t/low-simulation-performance-with-multiple-sensors-in-multi-agent-simulation/325225)

#### MATLAB/Simulink UAV Toolbox

*Commercial UAV design, simulation and log-analysis toolbox.* Audience: University courses, aerospace and UAV engineers, research labs

Strengths:

- Coverage planner (polygon decomposition, choice of solvers) that exports waypoints to ground-station plan files
- Wind objects (R2024a): steady wind, 1-cosine gust, MIL-F-8785C Von Karman turbulence
- Flight Log Analyzer (ULog, TLOG, ArduPilot BIN) and aero parameter estimation from logs, reported as RMSE (R2026b example)
- ArduPilot and PX4 SITL co-simulation tutorials

Weaknesses:

- Licences stack up: the wind example needs UAV Toolbox, Aerospace Blockset, Aerospace Toolbox and Simulink
- The wind example compares paths only by eye (no cross-track metric), and the coverage planner ignores wind
- The Log Analyzer documentation mentions no multi-log or simulated-vs-flown overlay

Sources: [mathworks.com](https://www.mathworks.com/help/uav/ug/Simulate-UAV-Waypoint-Following-Different-Wind-Conditions.html) · [mathworks.com](https://www.mathworks.com/help/uav/release-notes-R2024a.html) · [mathworks.com](https://www.mathworks.com/help/uav/ref/flightloganalyzer-app.html) · [mathworks.com](https://www.mathworks.com/help/uav/ref/uavcoverageplanner.html) · [ch.mathworks.com](https://ch.mathworks.com/help/uav/ug/aero-dynamic-estimation-using-flight-log-data.html) · [mathworks.com](https://www.mathworks.com/pricing-licensing) · [mathworks.com](https://www.mathworks.com/store/products/student/new)

#### Mission Planner

*Ground control station (ArduPilot).* Audience: ArduPilot hobbyists, integrators, survey operators

Strengths:

- Survey (Grid) tool that triggers the camera by distance (DO_SET_CAM_TRIGG_DIST), which avoids frontlap drift from time-based shots
- Firmware loading, tuning, SITL launch, and DataFlash/telemetry log download and review

Weaknesses:

- Officially Windows-only; Mono builds crash or lack functions
- Wind/energy: survey statistics assume still air; wind is handled by manually adding overshoot or overlap
- Validation: no overlay of simulated vs flown missions

Sources: [ardupilot.org](https://ardupilot.org/planner/docs/mission-planner-overview.html) · [github.com](https://github.com/ArduPilot/MissionPlanner) · [ardupilot.org](https://ardupilot.org/planner/docs/mission-planner-installation.html) · [ardupilot.org](https://ardupilot.org/planner/docs/common-camera-control-and-auto-missions-in-mission-planner.html)

#### QGroundControl

*Ground control station (PX4 and ArduPilot).* Audience: PX4 and ArduPilot users, educators, commercial integrators

Strengths:

- Survey pattern: camera-based front and side overlap, GSD, grid angle, turnaround distance, terrain following, 90° refly, hover-and-capture
- v5.1: Mission Status panel (terrain profile, distance, time) and a unified Log Viewer for .bin, .ulg and .tlog
- Open .plan JSON mission format

Weaknesses:

- Wind/energy: overlap and time estimates use the speeds you enter; the docs don't mention wind, and the battery-change estimate is undocumented
- The Log Viewer opens one log at a time and has no simulation comparison

Sources: [docs.qgroundcontrol.com](https://docs.qgroundcontrol.com/master/en/qgc-user-guide/plan_view/pattern_survey.html) · [docs.qgroundcontrol.com](https://docs.qgroundcontrol.com/master/en/qgc-user-guide/plan_view/plan_view.html) · [docs.qgroundcontrol.com](https://docs.qgroundcontrol.com/master/en/qgc-user-guide/analyze_view/log_viewer.html) · [docs.qgroundcontrol.com](https://docs.qgroundcontrol.com/Stable_V5.1/en/qgc-user-guide/getting_started/whats_new.html) · [github.com](https://github.com/mavlink/qgroundcontrol)

#### UgCS

*Commercial multi-vendor mission-planning desktop.* Audience: Survey and inspection professionals, LiDAR and geophysics operators

Strengths:

- Supports 100+ platforms: DJI, ArduPilot, PX4, Autel, Freefly, Blue UAS
- Photogrammetry, corridor and LiDAR patterns; Smart AGL terrain following with DEM/DSM import; works offline
- Energy: splits long missions by battery life and places battery-swap points automatically

Weaknesses:

- Wind is not mentioned in the product or planning docs
- Too costly for most students; closed source
- No simulation-vs-log validation

Sources: [sphengineering.com](https://www.sphengineering.com/flight-planning/ugcs) · [shop.sphengineering.com](https://shop.sphengineering.com/products/ugcs-pro-perpetual) · [shop.sphengineering.com](https://shop.sphengineering.com/products/ugcs-expert-perpetual) · [manuals-ugcs.sphengineering.com](https://manuals-ugcs.sphengineering.com/docs/installation) · [manuals-ugcs.sphengineering.com](https://manuals-ugcs.sphengineering.com/docs/flight-planning-tools)

#### DJI Pilot 2 / DJI Terra

*Drone-maker flight-planning app plus desktop mapping suite.* Audience: Enterprise survey, construction, utilities, public safety

Strengths:

- Area, linear and waypoint routes; Smart Oblique capture; terrain follow from a DSM or in real time
- Aircraft, camera and processing chain integrated end to end (Terra v5 renamed its tiers Standard and Flagship)

Weaknesses:

- Wind/energy: only an aircraft wind-resistance spec; users report the low-battery RTH trigger ignores wind (older forum posts)
- Closed ecosystem. In the US the FCC Covered List has blocked new DJI authorizations since 22 Dec 2025, and a components rule applies from 13 Oct 2026
- No simulation or validation path

Sources: [help.propelleraero.com](https://help.propelleraero.com/hc/en-us/articles/19384883356439-How-to-Plan-a-Terrain-Follow-Mission-with-DJI-Pilot-2) · [enterprise.dji.com](https://enterprise.dji.com/geospatial/urban-planning) · [dronebundle.com](https://dronebundle.com/blog/dji-terra) · [store.dji.com](https://store.dji.com/product/dji-terra-subscription) · [dronedj.com](https://dronedj.com/2026/10/15/fcc-dji-ban-pentagon-letters/) · [mavicpilots.com](https://mavicpilots.com/threads/scenario-2-low-battery-long-distance-and-the-wind-shifts.24755/page-2)

#### PIX4Dcapture Pro (discontinued)

*Mobile flight-planning app (retired).* Audience: Photogrammetry users feeding PIX4D processing

Strengths:

- Was a multi-brand capture app: grid, double-grid, orbit and tower missions with terrain awareness

Weaknesses:

- Discontinued: no updates, and basemap, offline maps and terrain awareness are disabled; Pix4D advises against further use for safety
- Wind/energy: no wind-aware planning documented

Sources: [support.pix4d.com](https://support.pix4d.com/hc/en-us/articles/10507353973277-Licensing-model-PIX4Dcapture-Pro) · [pix-pro.com](https://www.pix-pro.com/pixpro-vs-pix4d) · [pix4d.com](https://pix4d.com/blog/pix4dcapture-pro-mission-planner)

#### UAV Log Viewer

*Browser flight-log viewer (ArduPilot).* Audience: ArduPilot pilots and developers

Strengths:

- Drag-and-drop .bin and .tlog logs; preset plot bundles; 3D flight replay (Cesium)

Weaknesses:

- ArduPilot formats only; 3D view needs a Cesium ion token
- Built around one log at a time; no simulation overlay or residual metrics; 126 open issues

Sources: [ardupilot.org](https://ardupilot.org/copter/docs/common-uavlogviewer.html) · [github.com](https://github.com/ArduPilot/UAVLogViewer)

#### PX4 Flight Review

*Web flight-log review service.* Audience: PX4 users diagnosing tuning and vibration, and sharing logs for forum support

Strengths:

- Auto-generated plots and 3D replay; checks vibration, PID tuning, controller saturation and GPS noise
- Shareable links; a private self-hosted server can decrypt logs on upload

Weaknesses:

- ULog only; one log per report; no simulation comparison
- Privacy: optional public sharing under CC-BY, logs may contain location data, and encrypted logs are barred from the public server

Sources: [github.com](https://github.com/PX4/flight_review) · [review.px4.io](https://review.px4.io/upload) · [docs.px4.io](https://docs.px4.io/main/en/getting_started/flight_reporting)

#### PlotJuggler

*Time-series visualisation (desktop and browser).* Audience: Robotics and drone developers, ROS users

Strengths:

- Reads ULog, CSV, MCAP and Parquet; ArduPilot DataFlash plugin; live streaming over MQTT, UDP and ROS 2
- Transforms (derivative, integral, FFT) and saved layouts; v4 adds a plugin for AI coding agents

Weaknesses:

- General-purpose: no flight concepts such as the wind triangle, and no survey metrics
- Plugin build and install friction; aligning simulated and real data is manual; PX4 logs with hundreds of topics are slow to navigate

Sources: [github.com](https://github.com/facontidavide/PlotJuggler) · [github.com](https://github.com/ArduPilot/plotjuggler-apbin-plugins) · [discuss.ardupilot.org](https://discuss.ardupilot.org/t/plotjuggler-vs-uav-log-viewer/117569) · [discuss.px4.io](https://discuss.px4.io/t/hands-on-experience-sharing-with-plotjuggler-the-open-source-flight-control-log-analysis-powerhouse/44583)

#### Foxglove

*Commercial robotics data platform and visualiser.* Audience: Robotics and drone companies, autonomy teams, academia

Strengths:

- Native PX4 ULog, MCAP and ROS support; 3D scenes, plots, gauges and camera panels
- Team data management; now marketed as an 'agentic' data platform for physical AI

Weaknesses:

- The open-source Studio edition was discontinued in 2024 (the Lichtblick fork continues under MPL-2.0)
- Cloud- and account-centric; MAVLink/DataFlash not mentioned; no simulated-vs-real features

Sources: [foxglove.dev](https://foxglove.dev/pricing) · [foxglove.dev](https://foxglove.dev/solutions/drone) · [discourse.openrobotics.org](https://discourse.openrobotics.org/t/foxglove-2-0-integrated-ui-new-pricing-and-open-source-changes/36583) · [raw.githubusercontent.com](https://raw.githubusercontent.com/lichtblick-suite/lichtblick/develop/LICENSE)

#### MAVExplorer (MAVProxy/pymavlink)

*Command-line and GUI log explorer.* Audience: ArduPilot developers and advanced users

Strengths:

- Predefined graphs, arbitrary Python expressions, data filters (e.g. GPS.Spd>4), flight-mode selection, map coloured by flight mode, graphs defined in XML

Weaknesses:

- Command-driven, with a learning curve; docs partly dated (macOS steps use Python 2.7 paths)
- Built around one log at a time; no simulation comparison

Sources: [ardupilot.org](https://ardupilot.org/dev/docs/using-mavexplorer-for-log-analysis.html)

</details>

### User pain points

- Frontlap swings with wind direction: about half as many photos downwind and nearly double into wind, as ground speed varied from about 18 to 30 mph (older thread, likely pre-2024) *Who:* Survey pilots using time-based camera triggers. *Sources:* [forum.dronedeploy.com](https://forum.dronedeploy.com/t/using-dronedeploy-in-windy-conditions-tip-feedback/4605)
- Survey overlap and mission time come from the speeds entered; the docs never mention wind, and the 'batteries required' estimate is unexplained *Who:* Mission planners using QGroundControl. *Sources:* [docs.qgroundcontrol.com](https://docs.qgroundcontrol.com/master/en/qgc-user-guide/plan_view/plan_view.html)
- Only rules of thumb exist (e.g. at least 40% sidelap because light UAS rotate in wind); a 2025 EGU review found guidance on flight direction relative to wind still unsettled *Who:* Mapping practitioners and educators. *Sources:* [meetingorganizer.copernicus.org](https://meetingorganizer.copernicus.org/EGU25/EGU25-18572.html) · [e-education.psu.edu](https://www.e-education.psu.edu/geog892/node/657)
- Low-battery RTH reportedly triggers on distance and altitude without accounting for wind, so headwind returns can run short (older posts, possibly stale) *Who:* DJI pilots. *Sources:* [mavicpilots.com](https://mavicpilots.com/threads/scenario-2-low-battery-long-distance-and-the-wind-shifts.24755/page-2)
- No built-in battery failsafe that accounts for energy or distance; developers agreed in Apr 2024, but the partner Lua script was still unavailable in May 2025 *Who:* ArduPilot Copter users. *Sources:* [discuss.ardupilot.org](https://discuss.ardupilot.org/t/feature-needed-distance-altitude-intelligent-battery-failsafe/116177)
- Gazebo Harmonic SITL fails on missing dependencies or plugins, Wayland needs workarounds, and the WSL guide targets Gazebo Classic *Who:* PX4 newcomers and students. *Sources:* [discuss.px4.io](https://discuss.px4.io/t/getting-started-gazebo-dependencies-missing/47755)
- Gazebo Classic's end of life (Jan 2025) forced migrations of plugins and worlds, plus a move to ROS 2 *Who:* Robotics simulation users. *Sources:* [gazebosim.org](https://gazebosim.org/docs/all/gazebo_classic_migration/)
- Isaac Sim crashes on a 6 GB-VRAM laptop; NVIDIA staff confirmed insufficient VRAM and the intern moved to cloud GPUs (Jun 2026) *Who:* Students and interns on laptops. *Sources:* [forums.developer.nvidia.com](https://forums.developer.nvidia.com/t/isaac-sim-5-x-and-4-5-wont-run-on-quadro-rtx-3000-6-gb-vram-recommended-path-for-internship/372141)
- Pegasus on Isaac Sim dropped to about 12 FPS with a single drone once cameras and lidar were added (Feb 2025) *Who:* Multi-drone researchers. *Sources:* [forums.developer.nvidia.com](https://forums.developer.nvidia.com/t/low-simulation-performance-with-multiple-sensors-in-multi-agent-simulation/325225)
- Mission Planner officially runs only on Windows; Mono builds crash or lack functions, and macOS has no stable build *Who:* Linux/macOS users in the ArduPilot ecosystem. *Sources:* [ardupilot.org](https://ardupilot.org/planner/docs/mission-planner-installation.html)
- Logs hold hundreds of uORB topics, finding signals can take hours, and cross-domain faults need electrical, control and motion data viewed in sync (Mar 2025) *Who:* PX4 log analysts. *Sources:* [discuss.px4.io](https://discuss.px4.io/t/hands-on-experience-sharing-with-plotjuggler-the-open-source-flight-control-log-analysis-powerhouse/44583)
- The PlotJuggler DataFlash plugin was hard to build and install: snap vs native installs, missing CMake config files (May 2024) *Who:* ArduPilot developers. *Sources:* [discuss.ardupilot.org](https://discuss.ardupilot.org/t/plotjuggler-vs-uav-log-viewer/117569)
- Flight Review's public sharing is under CC-BY, logs may contain location data, and encrypted logs cannot use the public server *Who:* Privacy-conscious operators. *Sources:* [review.px4.io](https://review.px4.io/upload)
- Foxglove discontinued its open-source Studio (2024), raising lock-in worries and producing forks such as Lichtblick *Who:* Open-source robotics community. *Sources:* [discourse.openrobotics.org](https://discourse.openrobotics.org/t/foxglove-2-0-integrated-ui-new-pricing-and-open-source-changes/36583)
- The app was withdrawn: no updates, basemap and terrain awareness disabled, and users told to stop using it for safety *Who:* PIX4Dcapture Pro users. *Sources:* [support.pix4d.com](https://support.pix4d.com/hc/en-us/articles/10507353973277-Licensing-model-PIX4Dcapture-Pro)
- How well SITL transfers to the real aircraft depends on the model; validating SITL-derived parameters needs so much real-vs-sim testing that it 'defeats the purpose' *Who:* Fixed-wing SITL users. *Sources:* [discuss.ardupilot.org](https://discuss.ardupilot.org/t/horizon-hobby-hobbyzone-aeroscout-aircraft/91599)
- Creating accurate SITL models is a manual process (GSoC 2026 proposal) *Who:* Developers building SITL vehicle models. *Sources:* [discuss.ardupilot.org](https://discuss.ardupilot.org/t/gsoc-2026-proposal-sitl-model-generation-from-flight-data/142963)
- The wind waypoint example needs four paid products and compares trajectories only visually *Who:* MATLAB learners. *Sources:* [mathworks.com](https://www.mathworks.com/help/uav/ug/Simulate-UAV-Waypoint-Following-Different-Wind-Conditions.html)
- No commercial licence exists for MSFS, so businesses cannot legally use it *Who:* Commercial simulator and training providers. *Sources:* [forums.flightsimulator.com](https://forums.flightsimulator.com/t/allow-license-for-commercial-flight-simulator-providers/705097)
- SITL wind parameters are ignored when Gazebo is the backend, so wind must be edited in the world file (older thread, possibly stale) *Who:* ArduPilot + Gazebo users. *Sources:* [discuss.ardupilot.org](https://discuss.ardupilot.org/t/no-change-in-behaviour-after-setting-wind-in-sitl/55930)

### Trends

- **US policy is squeezing DJI, which favours open autopilots and vendor-neutral planners.** The FCC added foreign-made drones and components to its Covered List on 22 Dec 2025, blocking new authorizations. A rule on logic-bearing components applies from 13 Oct 2026. DJI's petition was still unresolved in Oct 2026. *Sources:* [dronedj.com](https://dronedj.com/2026/10/15/fcc-dji-ban-pentagon-letters/) · [droneintelligence.ai](https://droneintelligence.ai/insights/fcc-logic-bearing-component-rule)
- **Capture apps are consolidating: Pix4D has left flight planning.** PIX4Dcapture Pro was retired on 31 Jul 2025 and removed from both app stores. Pix4D now lists UgCS, Drone Harmony and Map Pilot Pro instead. *Sources:* [pix-pro.com](https://www.pix-pro.com/pixpro-vs-pix4d)
- **Simulator platforms keep changing, and users are tired of migrating.** Gazebo Classic reached end of life at the end of Jan 2025 (Harmonic is supported until Sep 2028), and PX4 downgraded Classic to community support. AirSim was discontinued and split into Project AirSim (MIT, maintained by IAMAI) and the Colosseum fork. *Sources:* [therobotreport.com](https://www.therobotreport.com/gazebo-classic-robotics-simulator-reaches-end-of-life/)
- **Photoreal simulators are now open source but need expensive hardware.** Isaac Sim has been Apache-2.0 since 5.0, yet the current minimum is an RTX 4080 with 16 GB VRAM and 32 GB RAM. An intern with a 6 GB GPU was steered to the cloud (Jun 2026). *Sources:* [docs.isaacsim.omniverse.nvidia.com](https://docs.isaacsim.omniverse.nvidia.com/latest/installation/requirements.html)
- **Fitting simulation models from flight logs to close the sim-to-real gap.** ArduPilot GSoC 2026 proposals aim to build SITL models from .bin logs and check them on held-out log windows. MathWorks' R2026b example tunes aero coefficients to a ULog and reports RMSE. *Sources:* [discuss.ardupilot.org](https://discuss.ardupilot.org/t/gsoc-2026-proposal-sitl-model-generation-from-flight-data-aashrith-bandaru/143078)
- **Log analysis is moving into ground stations, browsers and AI agents.** QGC 5.1 added a unified Log Viewer. PlotJuggler 4 has a browser build and a plugin for AI coding agents. Foxglove markets an 'agentic' platform, and PX4 docs list Roboto (AI-assisted analysis) and a VS Code ULog viewer. *Sources:* [docs.px4.io](https://docs.px4.io/main/en/log/flight_log_analysis.html)
- **Autopilots are gaining wind-aware guidance while planners stay blind to wind.** PX4's NPFG regulates against wind stronger than airspeed, and v1.18 adds Guided Course mode. ArduPilot 4.7 fixed EKF3 wind estimation. Meanwhile the QGC survey docs and UgCS docs never mention wind. *Sources:* [docs.px4.io](https://docs.px4.io/main/en/releases/1.18.html)
- **Energy-aware return logic is arriving piecemeal.** PX4 v1.18 returns home on low battery based on the distance home. ArduPilot developers backed an energy-aware failsafe in 2024, but the partner script is not public. A wind-aware plane failsafe exists only as a Lua example. Users report DJI's RTH trigger ignores wind. *Sources:* [discuss.ardupilot.org](https://discuss.ardupilot.org/t/feature-needed-distance-altitude-intelligent-battery-failsafe/116177)
- **Open flight-dynamics engines have become ordinary Python dependencies.** JSBSim 1.3.3 (Oct 2026) ships wheels for Python 3.10-3.15, including free-threaded builds. Project AirSim embeds JSBSim for its fixed-wing aircraft. *Sources:* [pypi.org](https://pypi.org/project/jsbsim/)
- **New ground stations add weather briefings and multi-drone surveys.** ArduDeck beta 1.1 (Sep 2026) offers a pre-flight briefing with winds aloft and splits one coverage plan across a fleet of drones. *Sources:* [discuss.ardupilot.org](https://discuss.ardupilot.org/t/ardudeck-beta-1-1-released-map-first-cockpit-swarm-surveys-panorama-capture-a-hud-on-your-radio/145413)

### Unserved needs

| Opportunity | Why it is unserved | Fit with Studio | Effort |
| --- | --- | --- | --- |
| Steering-law comparison: run heading hold, ideal crab, gradual correction, plus L1- and NPFG-style laws, on identical seeded wind fields. Plot cross-track error, track-angle error and bank demand over time beside the replay. Score RMS and peak cross-track error, % of time outside the sidelap margin, coverage gaps, flight time and energy. | SITL runs one autopilot law per run and scores nothing. Ground stations don't evaluate guidance at all. MATLAB's wind example compares paths only by eye and needs four paid products. | Directly implements README next step 2. It reuses the survey workspace, baseline pinning and the trade-study matrix, and the Equations level of the model inspector can show each law. | M |
| Wind-aware survey-quality predictor. From wind, airspeed, heading and camera, compute crab angle, footprint rotation and effective sidelap; frontlap as ground speed changes, for time vs distance triggering; motion blur vs shutter speed; time per leg. Then recommend line orientation and speed. | QGC, Mission Planner, UgCS and DJI compute overlap from camera geometry in still air, so practitioners fall back on rules of thumb. Academic wind-aware coverage planning (Loughborough, c.2017, pre-2024) never reached mainstream planners. | Extends the existing survey layouts and wind fields. The evidence register can mark which quantities are geometric and which are assumed. | M |
| Energy and reserve under wind. Estimate power per leg from airspeed and ground speed, including headwind, tailwind and turns, using battery discharge curves at several loads. Show the point of no return and whether the reserve rule is met, and compare against autopilot RTH logic (distance-only vs wind-aware). | QGC's battery estimate is undocumented, DJI's RTH reportedly ignores wind, ArduPilot's energy-aware failsafe is still only a request, and UgCS places battery swaps without considering wind. | Connects the Systems lab electrical solver and the planned battery datasets (README step 3) to survey flight; strong teaching value. | M |
| Compare simulated and flown missions. Import ArduPilot .bin/.tlog (pymavlink) and PX4 .ulg (pyulog) logs and extract track, EKF wind, airspeed and battery data. Re-simulate the same transects with the logged wind, align by along-track distance, and report bias, RMSE and residuals for cross-track error, ground speed and energy, keeping some legs back for testing. | Log viewers (UAV Log Viewer, Flight Review, QGC, PlotJuggler) display logs but never score a model against them. MATLAB can, but it is paid. ArduPilot's GSoC 2026 proposals show the demand is unmet. | Extends Studio's bench-CSV comparison (bias, RMSE, residuals) and evidence register to flight data; the headless re-runner makes validation reproducible. | L |
| Mission interchange and SITL bridge. Import and export QGC .plan and Mission Planner waypoint files. Generate SITL wind and fault parameter sets (SIM_WIND_*) plus a run script, so students can fly the same scenario on real autopilot code and bring the log back for comparison. | No planner links a planning-level quality model to SITL runs and the returning log. MATLAB's exportWaypointsPlan is behind a paywall. | A cheap bridge that makes Studio the analysis hub rather than a competing ground station. | S |
| Turbulence and gust Monte Carlo studies of coverage risk. Sweep wind speed, wind direction, steering method and Dryden turbulence seed, and report the probability of a sidelap gap and the intervals where cross-track error crosses its threshold. | SITL offers turbulence settings (SIM_WIND_TURB) but no batch statistics. MATLAB turbulence needs Aerospace Toolbox. Planners ignore turbulence entirely. | Reuses the trade-study matrix, ZIP export and the re-runner that checks the configuration hash. | M |
| Signal provenance on log import. Label each signal as measured (GNSS, airspeed, current), estimated (EKF wind, state of charge) or commanded, with sensor and uncertainty notes, and fill the evidence register automatically. | Every log tool presents all fields as equal. PX4 users wade through hundreds of topics, and EKF wind estimates are often treated as ground truth. | A pure expression of Studio's measured-vs-assumed theme, at small scope. | S |
| Fidelity ladder: run survey steering on a kinematic model, a point-mass model and a JSBSim 6-DoF small-UAV model, and show where the conclusions change. | JSBSim has no teaching GUI, SITL+JSBSim setups are Linux-centric, and photoreal simulators ignore wind and energy. | Studio already ships JSBSim 1.3.3, and the model inspector can explain the differences between models. | L |
| Open validation benchmark: a curated pack of permissively licensed real survey flights (e.g. public CC-BY Flight Review logs), with some legs withheld, reporting prediction error for steering, ground speed and energy. | Public logs exist but are unlabelled and unscored; there is no benchmark for guidance on surveys in wind. | Matches README step 3, which proposes withholding one condition per dataset to report prediction error. | M |
| A Windows student release that needs no GPU and no WSL, bundled with lab guides on the wind triangle, crab angle, coverage and energy. | PX4/Gazebo needs Ubuntu or WSL, Isaac Sim needs RTX 4080-class GPUs, X-Plane Pro costs universities US$1,000 per seat, and MSFS has no licence for institutional use. | README step 4 (versioned Windows release); 'Launch Studio.cmd' already removes most install friction. | S |

## Engineering education and AI in engineering software

*Scope: Aerospace engineering education & student design teams, plus 2025-2026 trends (AI in engineering software).*

Aerospace teaching runs on three layers. (1) Lab hardware sold by quote, with vendor software: Quanser Aero 2 with its QLabs virtual twin, and TecQuipment tunnels with free VDAS software. (2) Commercial tools given to students free or cheaply, but capped, online-only or licence-bound: Ansys Student (128K nodes / 1M cells, Windows only), MATLAB Online (20 h/month free), SimScale (1,000 core-hours) and Labster (from $5k/yr). (3) Free tools that student teams actually use: XFLR5/flow5, OpenVSP, AeroSandbox and the NASA Glenn simulators, plus closed calculators such as eCalc (±10%). None of them links a team's predictions to its own measurements with provenance. AIAA DBF 2026-27 now scores exactly that: a 'methodology for prediction of airplane performance (include capabilities and uncertainties)', and 'compare test results to predictions and explain any differences'. What makes a lab credible is cross-checking: hand calculation, then simulation, then experiment (Waterloo/Ansys, ASEE 2026). It also helps to predict before testing and do inquiry instead of confirming theory, to state uncertainty openly (NASA-STD-7009B), and to keep evidence of the process that can be checked, since GenAI erodes unsupervised lab reports. Instructors and students value low cost, running on a student laptop, real data, and automatic assessment. They complain about licences and caps, learning curves, black boxes, missing measured data, irreproducible notebooks, the grading burden, and losing team knowledge between cohorts. AI that is genuinely useful: copilots grounded in vendor docs or the open model (MATLAB/Simulink Copilot, Ansys Engineering Copilot), and tutors constrained to expert-written solutions (Harvard RCT, 2025). AI that is still hype: '1000x' physics-AI and autonomous 'validated' agents. Independent benchmarks show surrogates failing out of distribution (NeurIPS ML4CFD) and agents that run cases without solving them correctly (FEABench). Only 16-17% of engineers trust AI output for simulation set-up or V&V (IoT Analytics, Sept 2026). An open, offline, evidence-first workbench is well placed to own two niches: 'predict, test, reconcile' and 'explainable, assessable lab'.

### Tools

| Tool | Vendor | Price and licence | Platforms | Open source | Relevance to Studio |
| --- | --- | --- | --- | --- | --- |
| **Quanser Aero 2 + QLabs Virtual Aero 2** | Quanser | Quote only. QLabs Virtual is a 12-month multi-seat subscription. MATLAB licences extra | Benchtop rig (USB/embedded interface). QLabs Virtual: Windows 10+, needs MATLAB/Simulink R2022a+ (works with Python 3) | No | Both offer guided labs comparing model and measurement. Learn from: paired physical and virtual workbooks mapped to ABET outcomes. Do better: free, MATLAB-free analysis with an evidence trail, and import Aero 2 logs to compare against Studio's models. |
| **TecQuipment aerodynamics benches + VDAS / VDAS e-lab** | TecQuipment (UK) | Hardware quote only. VDAS software free for unlimited users. e-lab annual licences (1, 5 or unlimited experiments), priced on quote | Hardware + PC software (VDAS). VDAS e-lab is cloud-based for remote participation | No | A complement, not a competitor. Studio could import VDAS exports and test its E387, rectangular-wing and cantilever predictions against students' own tunnel or bench runs, adding residuals, uncertainty and evidence notes. |
| **Labster** | Labster (Denmark) | Institutional annual plans from US$5,000/yr, bookstore pay-per-course, or campus licences | Web (desktop, laptop, tablet). Integrates with Canvas, Blackboard, D2L and Moodle | No | Learn from: LMS-ready assessment, analytics and instructor dashboards. Do better: real engineering models with open equations, measured datasets and reproducible studies instead of scripted quizzes. |
| **MATLAB Online, Onramps and MATLAB/Simulink Copilot** | MathWorks | Onramps free with an account. MATLAB Online basic free for 20 h/month (15-min compute cap). Campus-wide licences are common. Copilot comes via individual licence (price not published), campus/institute licences, or bring-your-own API key | Windows/macOS/Linux desktop; MATLAB Online in the browser | No | Learn from: Onramp-style step-by-step tasks with automatic checks, and an assistant grounded in documentation. Do better: free, offline, inspectable aircraft-systems models with no licence server. |
| **Ansys Student + Ansys Innovation Courses** | Ansys (part of Synopsys) | Free for verified students, on a renewable 12-month lease. Limits: 128K nodes/elements (structural), 1M cells (fluids). Courses free. Engineering Copilot needs an AnsysGPT AI+ licence (not in the free student version, per an Ansys forum reply) | Windows 10/11 64-bit only; about 50 GB disk | No | Studio can be the hand-calculation and evidence step before and after Ansys (hand calc, then Ansys, then measurement), matching Waterloo's three-tier framework. Learn from: packaging lessons as course + quiz + badge. |
| **NASA Glenn Beginner's Guide to Aeronautics + simulators (FoilSim, EngineSim, TunnelSim, RangeGames)** | NASA Glenn Research Center | Free, public domain; simulation source code on GitHub (per the Guide's site) | Web. Mostly legacy Java applets (downloadable), with some JavaScript ports such as FoilSim III JS | Yes | Overlaps Studio's atmosphere and airfoil pages. Studio can be the undergraduate next step: just as simple, but adding UIUC measured data, uncertainty, validity ranges and evidence notes. |
| **AeroSandbox (and Jupyter design-course books, e.g., Purdue AAE 451)** | Open source (Peter Sharpe, from an MIT thesis); Purdue CODE Lab | Free (AeroSandbox is MIT-licensed); Purdue book is open online | Python >=3.10, cross-platform; Jupyter notebooks | Yes | Overlaps design estimates. Studio can offer a GUI path with guidance and evidence tracking for students not ready to code, and interoperate (geometry import/export, optional AeroSandbox backend). |
| **XFLR5 / flow5** | Open-source project (developer 'techwinder') | Free, GPLv3. flow5 (XFLR5 v7) open-sourced on 1 Jan 2026 | Windows/macOS/Linux | Yes | Rather than re-implementing it, Studio should import XFLR5/flow5 polars and plot them against UIUC measured data and students' test data, showing where vortex-lattice and XFOIL results diverge. |
| **OpenVSP + VSPAERO** | NASA (open-source community) | Free; NASA Open Source Agreement | Windows/macOS/Linux | Yes | Studio's configuration and CG workspace could import OpenVSP geometry (e.g., an exported mesh) while adding systems, energy, thermal and evidence layers on top. |
| **eCalc (propCalc, xcopterCalc)** | eCalc (Switzerland) | Freemium; paid membership for full functionality (current prices not found; membership system updated Aug 2025) | Web / mobile browser | No | Overlaps directly with Studio's power and energy budgets. Do better: transparent models, measured versus computed propeller data, and DBF-style 100 Wh energy checks with provenance. |
| **SimScale (incl. Engineering AI agent, Physics AI)** | SimScale (Germany) | Free Academic Plan: 1,000 core hours, excludes the LBM, PWC, multi-purpose, electromagnetics, SPH and Marc solvers. Academic Sponsorship Plan for competition teams. Enterprise on quote. AI agent free on every plan, with a credit allowance (autumn 2026) | Web (Windows/macOS/Linux/Chromebook) | No | Overlaps trade studies at higher fidelity. Studio wins on offline, explainable low-order models with provenance. Learn from its agent UX, but tie every AI action to verifiable, hash-checked outputs. |
| **Ansys SimAI** | Ansys (part of Synopsys) | Enterprise, price not published; not part of the student offering | Cloud SaaS | No | Indirect. Studio can teach how such surrogates behave (training range, held-out cases) using its own trade-study runs. |
| **Siemens Simcenter PhysicsAI, Design Copilot NX, Industrial Copilot (incl. Altair physicsAI)** | Siemens Digital Industries Software (acquired Altair Mar 2025, ~US$10B) | Commercial. Students can download NX and Simcenter free after verification; Xcelerator Academy training is free for students | Windows/Linux desktop + cloud | No | Indirect. Copy the honest pattern (similarity/confidence flags and a 'verify with a solver' stance) and apply it to Studio's low-order models and data ranges. |
| **PhysicsX Ai.rplane / LGM-Aero (and peer Neural Concept)** | PhysicsX (UK); Neural Concept (Switzerland) | Ai.rplane free; otherwise enterprise. PhysicsX raised $135M (Jun 2025) and a $300M Series C (2026, ~$2.4B valuation); Neural Concept raised a $100M Series C (Dec 2025) | Web demonstrator (airplane.physicsx.ai); enterprise platforms | No | Overlaps instant-feedback design exploration. Studio's counter-position: every number shows its equation, data source and validity range. Such demos could feed a lab on judging AI predictions. |
| **LLM simulation agents: Navier AI and open-source Foam-Agent** | Navier AI (YC W24, US); Foam-Agent (academic open source) | Navier is commercial (~$5.6M seed); Foam-Agent is open-source research code | Web platform (Navier); Python framework exposing tools over MCP (Foam-Agent) |  | Studio could expose its headless runner as agent tools while acting as the checker: config hash, provenance, and sanity and data checks on every study an agent proposes. |

<details>
<summary>Strengths, weaknesses, audience and sources for each tool</summary>

#### Quanser Aero 2 + QLabs Virtual Aero 2

*Lab hardware + virtual twin (aerospace controls).* Audience: Undergraduate controls / aerospace dynamics labs, blended and distance courses

Strengths:

- ABET-aligned instructor and student workbooks (system ID, state-space, LQR, Kalman/LQG, gain scheduling)
- Real encoder + IMU measurements on a reconfigurable rig (1-DOF, 2-DOF helicopter, half-quadrotor)
- Virtual twin marketed as behaving like the hardware, so students can practise before the lab

Weaknesses:

- Opaque pricing, hardware cost and lab space
- Twin is Windows-only and needs MATLAB/Simulink licences
- Covers rig control, not aircraft systems, energy or thermal behaviour. Twin fidelity is only vendor-stated

Sources: [quanser.com](https://quanser.com/products/aero-2) · [quanser.com](https://quanser.com/products/qlabs-virtual-aero-2)

#### TecQuipment aerodynamics benches + VDAS / VDAS e-lab

*Teaching wind tunnels + data acquisition software.* Audience: University aero/mechanical teaching labs

Strengths:

- Measured lift, drag and pressure from 3-component balances in 300-600 mm tunnels
- One consistent VDAS interface across 90+ products, free to install
- Remote e-lab supports blended teaching

Weaknesses:

- Capital and maintenance cost; pricing only on quote
- Captures data but has no model-versus-measurement reasoning or provenance
- Data stays in the vendor workflow and is rarely tied back to a design model

Sources: [tecquipment.com](https://www.tecquipment.com/assets/documents/downloads/Introduction-to-VDAS.pdf) · [tecquipment.com](https://www.tecquipment.com/vdas/vdas-e-lab) · [tecquipment.com](https://tecquipment.com/aerodynamics/subsonic-wind-tunnels) · [rgu.ac.uk](https://www.rgu.ac.uk/study/choose-rgu/facilities/engineering-facilities/wind-tunnel)

#### Labster

*Gamified virtual lab simulations.* Audience: High school and introductory university STEM

Strengths:

- 300+ simulations with auto-graded low-stakes quizzes and an assignment builder
- LMS gradebook integration, analytics, SOC 2 compliance
- Low logistics: no equipment or lab scheduling

Weaknesses:

- No aerospace titles found. Engineering content is thin (18 simulations in its engineering-design collection)
- Scripted, closed simulations rather than inspectable models or real data
- Reported technical problems (University of Toronto review, 2020, possibly stale: over half of students had issues) and quote-based pricing

Sources: [labster.com](https://www.labster.com/pricing) · [labster.com](https://www.labster.com/simulations) · [labster.com](https://www.labster.com/skills/engineering-design-optimization) · [edtech.engineering.utoronto.ca](https://edtech.engineering.utoronto.ca/?p=22964)

#### MATLAB Online, Onramps and MATLAB/Simulink Copilot

*Technical computing, self-paced courseware, AI assistants.* Audience: Nearly all aerospace curricula, from students to professionals

Strengths:

- Free interactive Onramps with automatically checked tasks
- MATLAB Copilot (Oct 2025) and Simulink Copilot (R2026a, Apr 2026) answer from MathWorks docs and the open model. MathWorks says user data is not used for training
- MATLAB MCP Server (Oct 2025) lets external AI agents run MATLAB code and tests

Weaknesses:

- Cost after graduation and toolbox paywalls push users to Python or Octave
- Copilot services need internet, an account and maintenance; not available in China or in MATLAB Grader
- Aerospace-specific training is paid; Simulink blocks can act as black boxes

Sources: [au.mathworks.com](https://au.mathworks.com/help/simulink/slref/simulinkonramp.html) · [mathworks.com](https://www.mathworks.com/learn/training/online-courses-faq.html) · [au.mathworks.com](https://au.mathworks.com/products/matlab-online/matlab-online-versions.html) · [mathworks.com](https://www.mathworks.com/products/matlab-copilot/faq.html) · [mathworks.com](https://www.mathworks.com/support/requirements/matlab-copilot.html) · [businesswire.com](https://www.businesswire.com/news/home/20251007878567/en/MathWorks-Launches-Generative-AI-powered-MATLAB-Copilot-to-Boost-Productivity-and-Accelerate-Development-for-Engineers-Scientists-and-Researchers) · [businesswire.com](https://www.businesswire.com/news/home/20260427271191/en/MathWorks-Brings-Trusted-AI-to-Embedded-Systems-Development-in-MATLAB-and-Simulink-Release-2026a) · [github.com](https://github.com/matlab/matlab-mcp-server) · [mathworks.com](https://www.mathworks.com/matlabcentral/answers/457933-validity-student-s-license)

#### Ansys Student + Ansys Innovation Courses

*Free student CAE edition + free online courses.* Audience: Undergraduate and graduate students, educators, design teams

Strengths:

- Industry-standard Fluent, Mechanical and Discovery
- Free courses with videos, homework, quizzes and badges (e.g., Cornell 'Flow over an Airfoil', NACA 0012 Fluent workshop)
- Vendor-university work on experimentally validated case studies (Waterloo, ASEE 2026)

Weaknesses:

- Mesh caps block realistic aircraft CFD; heavy, Windows-only install
- Black-box risk for novices
- AI copilot not available to free-edition students

Sources: [ansys.synopsys.com](https://ansys.synopsys.com/academic/students/ansys-student) · [innovationspace.ansys.com](https://innovationspace.ansys.com/product/flow-over-an-airfoil/) · [innovationspace.ansys.com](https://innovationspace.ansys.com/forum/forums/topic/limitations-to-student-license) · [innovationspace.ansys.com](https://innovationspace.ansys.com/forum/?p=458492) · [ansys.com](https://www.ansys.com/blog/work-faster-smarter-with-ansys-engineering-copilot)

#### NASA Glenn Beginner's Guide to Aeronautics + simulators (FoilSim, EngineSim, TunnelSim, RangeGames)

*Free educational web textbook and simulators.* Audience: Middle school to early undergraduate

Strengths:

- Trusted, free and widely used, with about 200 teacher activities
- Simple interactive models: airfoil lift/drag, jet engine design and test modes, wind-tunnel design
- Guide website refreshed (page updated Oct 2026) with simulation source on GitHub

Weaknesses:

- Many programs are legacy Java applets; the software page was last updated May 2021
- Idealised theory with little measured data shown and no validity limits
- Little assessment beyond RangeGames recording answers

Sources: [grc.nasa.gov](https://www.grc.nasa.gov/www/k-12/freesoftware_page.htm) · [grc.nasa.gov](https://www.grc.nasa.gov/WWW/K-12/airplane/FoilElemJS/FoilSim.html) · [www1.grc.nasa.gov](https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/)

#### AeroSandbox (and Jupyter design-course books, e.g., Purdue AAE 451)

*Python library for differentiable aircraft design and optimisation; notebook courseware.* Audience: Upper-level students who can code, researchers, design teams

Strengths:

- Differentiable aero, structures, propulsion and trajectory models plus vortex-lattice; fast optimisation
- Actively maintained (v4.2.10, July 2026; ~1.4k GitHub stars) with notebook tutorials
- Purdue AAE 451 Jupyter Book (2025) walks from sizing through stability to cost in Python

Weaknesses:

- Needs programming and optimisation skills; no GUI
- No visible validation or provenance record; the licence only disclaims warranty
- Notebook workflows are hard to reproduce and to grade

Sources: [github.com](https://github.com/peterdsharpe/AeroSandbox) · [pypi.org](https://pypi.org/project/AeroSandbox/) · [dspace.mit.edu](https://dspace.mit.edu/handle/1721.1/131194) · [computationaldesignlab.github.io](https://computationaldesignlab.github.io/aircraft-design/intro.html)

#### XFLR5 / flow5

*Airfoil analysis (XFOIL) + wing/plane vortex-lattice and panel analysis, stability.* Audience: SAE Aero Design and DBF teams, aero courses

Strengths:

- Standard tool in student reports for airfoil selection, wing loading and stability
- Fast, free and taught in courses (e.g., Notre Dame tutorial, Fall 2024)
- flow5 is the actively developed successor; API stabilisation targeted for end of 2026

Weaknesses:

- Weak on complex bodies and component interference (Team Pegasus moved to SimScale for this)
- Vortex-lattice results omit parasite and fuselage drag, so they need CFD or test correction
- No test-data import, uncertainty or provenance

Sources: [sourceforge.net](https://sourceforge.net/projects/xflr5/) · [sourceforge.net](https://sourceforge.net/projects/flow5.mirror/) · [sourceforge.net](https://sourceforge.net/u/techwinder/activity) · [simscale.com](https://www.simscale.com/blog/student-success-story-team-pegasus/) · [webthesis.biblio.polito.it](https://webthesis.biblio.polito.it/15521/1/tesi.pdf) · [www3.nd.edu](https://www3.nd.edu/~prumbach/XFLR5_Tutorial_AME40451_FA2024.pdf) · [web1.eng.famu.fsu.edu](https://web1.eng.famu.fsu.edu/me/senior_design/2021/team507/docs_pdfs/ConfPaper.pdf)

#### OpenVSP + VSPAERO

*Parametric aircraft geometry + potential-flow aerodynamics.* Audience: Capstone design courses, researchers, student teams

Strengths:

- Fast parametric geometry for concept layouts
- Major VSPAERO v7 overhaul in OpenVSP 3.45.0 (July 2025)
- Annual online workshop with recordings; listed in capstone tool guides (Virginia Tech, Aug 2024)

Weaknesses:

- Potential-flow limits, and large version changes (release notes say to 'tread carefully')
- Learning curve for novices
- No measured-data comparison or evidence tracking

Sources: [openvsp.org](https://openvsp.org/blogs/?p=763) · [nasa.gov](https://www.nasa.gov/reference/openvsp-vspaero-basics) · [en.wikipedia.org](https://en.wikipedia.org/wiki/OpenVSP) · [aoe.vt.edu](https://aoe.vt.edu/content/dam/aoe_vt_edu/people/faculty/praj/avd-fundamentals/A9%20-%20Use%20of%20Software%20Tools.pdf)

#### eCalc (propCalc, xcopterCalc)

*Web calculator for electric propulsion.* Audience: RC/UAV hobbyists, DBF and SAE teams, design courses

Strengths:

- Quick motor/ESC/battery/propeller matching from a large component database
- Used for student propulsion sizing (WPI project report, Notre Dame course printouts)
- States its accuracy band (±10% propCalc, ±15% xcopterCalc)

Weaknesses:

- Closed models with no equations or per-value provenance
- Data given 'without guarantee', so teams still need thrust-stand tests
- Users dislike paying a subscription for preliminary sizing

Sources: [ecalc.ch](https://www.ecalc.ch/motorcalc.php) · [ecalc.ch](https://ecalc.ch/release.htm) · [intofpv.com](https://intofpv.com/archive/index.php/thread-27441.html) · [nd.edu](https://www.nd.edu/~ame40462/eCalc_LiPo_12x6.pdf) · [digital.wpi.edu](https://digital.wpi.edu/downloads/vm40xv17h?locale=en)

#### SimScale (incl. Engineering AI agent, Physics AI)

*Browser-based CFD/FEA/thermal + AI agent.* Audience: Students, competition teams, SMEs, enterprises

Strengths:

- No install and collaborative; student teams turn to it when XFLR5 falls short
- Engineering AI agent (opened to its 900k+ community in Aug 2026) cleans geometry and sets up and runs simulations from prompts
- Physics AI trains on imported simulation data

Weaknesses:

- Needs internet and an account; core-hour caps; data leaves campus
- Claims a 'validated output report' but does not disclose the validation method or confidence
- Novices may accept agent set-ups without checking them

Sources: [simscale.com](https://www.simscale.com/academic-program/) · [simscale.com](https://www.simscale.com/press/engineering-ai-agent-open-to-community/) · [simscale.com](https://www.simscale.com/blog/whats-new-simscale-autumn-2026/) · [simscale.com](https://www.simscale.com/blog/student-success-story-team-pegasus/)

#### Ansys SimAI

*Cloud physics-AI surrogate platform.* Audience: Industrial simulation teams

Strengths:

- Builds geometry-independent surrogates from typically 30-100 earlier simulations (Ansys or other tools)
- Training time adjustable from 1 to 5 days; datasets over 15 TB supported (2026 R1)
- A customer reports more than 10x speed-up (Sumitomo Riko, Oct 2025, vendor release)

Weaknesses:

- 'Accuracy comparable to full-fidelity simulation' is a vendor claim; no independent benchmark found
- Needs prior high-fidelity data and is risky outside its training range
- Expensive and cloud-only; out of reach for most classrooms

Sources: [ansys.com](https://www.ansys.com/products/simai) · [investor.synopsys.com](https://investor.synopsys.com/news/news-details/2025/Ansys-2025-R2-Enables-Next-Level-Productivity-by-Leveraging-AI-Smart-Automation-and-Broader-On-Demand-Capabilities-Solutions/default.aspx) · [ansys.com](https://www.ansys.com/news-center/press-releases/10-8-25-ansys-ai-accelerates-sim-for-sumitomo-riko)

#### Siemens Simcenter PhysicsAI, Design Copilot NX, Industrial Copilot (incl. Altair physicsAI)

*CAE suite with deep-learning surrogates and LLM copilots.* Audience: Industry; students through the academic programme

Strengths:

- PhysicsAI across Simcenter plus a Generate module (July 2026)
- Altair physicsAI flags designs unlike its training geometries and says it does not aim for solver-level accuracy
- Design Copilot NX (2025) answers natural-language questions to help users learn the CAD tool

Weaknesses:

- 'Up to 1,000x faster' is a vendor claim
- Enterprise complexity and licensing; whether student editions include the AI features is unconfirmed
- Launch material describes no explainability or validation procedure

Sources: [news.siemens.com](https://news.siemens.com/fr-ca/siemens-simcenter-summer-2026/) · [machinedesign.com](https://www.machinedesign.com/automation-iiot/news/55277904/siemens-siemens-completes-10-billion-acquisition-of-altair-engineering) · [community.altair.com](https://community.altair.com/discussion/33338/13-frequently-asked-questions-about-altair-physicsai) · [siemens.com](https://www.siemens.com/en-us/academic/offering/) · [news.siemens.com](https://news.siemens.com/fr-ca/siemens-designcenter-nx-summer-2025/) · [press.siemens.com](https://press.siemens.com/global/en/pressrelease/siemens-introduces-ai-agents-industrial-automation)

#### PhysicsX Ai.rplane / LGM-Aero (and peer Neural Concept)

*Large physics models / AI-native engineering; free public aircraft demonstrator.* Audience: Enterprise engineering; students exploring the free demo

Strengths:

- Sub-second estimates of aerodynamics, stability and stress for generated shapes
- LGM-Aero trained on 25M+ geometries using Simcenter STAR-CCM+ and Nastran data
- Engaging, instant exploration of design options

Weaknesses:

- No independent accuracy data; described as a demonstrator (Dec 2024)
- Training range and validity limits are not disclosed
- Cloud-based and aimed at enterprises

Sources: [news.siemens.com](https://news.siemens.com/en-us/siemens-physicsx/) · [globenewswire.com](https://www.globenewswire.com/news-release/2025/06/23/3103708/0/en/PhysicsX-Raises-135M-Series-B) · [thenextweb.com](https://thenextweb.com/news/physicsx-temasek-300m-series-c-ai-simulation) · [tech.eu](https://tech.eu/2025/12/18/neural-concept-raises-100m-to-scale-ai-native-engineering/)

#### LLM simulation agents: Navier AI and open-source Foam-Agent

*AI agents that set up and run OpenFOAM CFD.* Audience: CFD engineers, researchers

Strengths:

- Agents handle geometry clean-up, meshing, solver settings and cloud/HPC jobs
- Foam-Agent reports that 88.2% of 110 OpenFOAM cases ran to completion (vs 55.5% for MetaOpenFOAM)
- MCP lets general-purpose agents call simulation tools

Weaknesses:

- 'Success' means the case ran, not that the physics is right. In FEABench, no LLM or agent fully and correctly solved any FEA problem
- Benchmarks are self-reported
- Novices cannot spot set-ups that look plausible but are wrong

Sources: [ycombinator.com](https://ycombinator.com/companies/navier-ai) · [arxiv.org](https://arxiv.org/abs/2505.04997v1) · [neurips.cc](https://neurips.cc/virtual/2025/122973) · [arxiv.org](https://arxiv.org/abs/2504.06260v1) · [arxiv.org](https://arxiv.org/html/2509.20374v2)

</details>

### User pain points

- Licence cost after graduation and toolbox paywalls; the student licence has no upgrade path, pushing users to Python/Octave *Who:* Students, graduates, small teams. *Sources:* [mathworks.com](https://www.mathworks.com/matlabcentral/answers/457933-validity-student-s-license) · [physicsforums.com](https://www.physicsforums.com/threads/switching-from-matlab-easier-programming-language.982435/)
- Free student CAE is capped (128K nodes, 1M cells), expires yearly, and is Windows-only with a heavy install; users hit the cell limits *Who:* Students, design teams. *Sources:* [ansys.synopsys.com](https://ansys.synopsys.com/academic/students/ansys-student) · [innovationspace.ansys.com](https://innovationspace.ansys.com/forum/forums/topic/limitations-to-student-license)
- AI features are locked out of free and student editions or need paid maintenance plus internet *Who:* Students. *Sources:* [innovationspace.ansys.com](https://innovationspace.ansys.com/forum/?p=458492) · [mathworks.com](https://www.mathworks.com/support/requirements/matlab-copilot.html)
- Students over-trust black-box or visually compelling simulation output and accept it without questioning assumptions *Who:* Instructors. *Sources:* [peer.asee.org](https://peer.asee.org/work-in-progress-trust-in-simulation-aided-design-building-pedagogical-credibility-through-experimentally-validated-ansys-workflows.pdf) · [peer.asee.org](https://peer.asee.org/process-simulation-failure-as-a-learning-tool) (2004, possibly stale) · [aoe.vt.edu](https://aoe.vt.edu/content/dam/aoe_vt_edu/people/faculty/praj/avd-fundamentals/A9%20-%20Use%20of%20Software%20Tools.pdf)
- Low-order aero tools mislead on complex configurations: XFLR5 was inadequate for intricate bodies and interference, and vortex-lattice drag omits parasite and fuselage drag *Who:* SAE Aero Design and DBF teams. *Sources:* [simscale.com](https://www.simscale.com/blog/student-success-story-team-pegasus/) · [webthesis.biblio.polito.it](https://webthesis.biblio.polito.it/15521/1/tesi.pdf)
- Propulsion calculators are closed and approximate (±10-15%, data 'without guarantee'), and users resent the subscription *Who:* DBF/RC teams. *Sources:* [ecalc.ch](https://www.ecalc.ch/motorcalc.php) · [intofpv.com](https://intofpv.com/archive/index.php/thread-27441.html)
- Computed data can pass for measured data: APC propeller files are vortex-theory estimates best used comparatively, anchored to test data *Who:* Student teams doing propulsion sizing. *Sources:* [apcprop.com](https://www.apcprop.com/?p=231) · [m-selig.ae.illinois.edu](https://m-selig.ae.illinois.edu/props/propDB.html)
- Competitions require prediction methods with uncertainties and a reconciliation of tests with predictions, yet no common student tool supports either *Who:* DBF teams and advisors. *Sources:* [aiaa.org](https://aiaa.org/wp-content/uploads/2026/10/DBF-2027-Rules-Final.pdf)
- Virtual lab technical problems (over half of students reported issues in one review; laggy, freezes on school laptops) *Who:* Students, instructors. *Sources:* [edtech.engineering.utoronto.ca](https://edtech.engineering.utoronto.ca/?p=22964) (2020, possibly stale) · [trustpilot.com](https://www.trustpilot.com/review/labster.com?page=2)
- Virtual labs cannot fully replace hands-on labs, and confirmatory 'verify the theory' labs show no measurable learning benefit *Who:* Instructors, departments. *Sources:* [pmc.ncbi.nlm.nih.gov](https://pmc.ncbi.nlm.nih.gov/articles/PMC11684589/) · [physicstoday.aip.org](https://physicstoday.aip.org/features/introductory-physics-labs-we-can-do-better) (2018, foundational)
- Lab hardware and virtual twins are quote-only, and twins need MATLAB plus Windows *Who:* Departments with tight budgets. *Sources:* [quanser.com](https://quanser.com/products/qlabs-virtual-aero-2) · [tecquipment.com](https://www.tecquipment.com/vdas/vdas-e-lab)
- Computational student work rarely reproduces: in a large GitHub study only ~4.9% of notebooks gave the same results (~15% with alternative cell orders) *Who:* Instructors, graders, researchers. *Sources:* [link.springer.com](https://link.springer.com/10.1007/s10664-021-09961-9) (2019-2021, possibly stale) · [arxiv.org](https://arxiv.org/pdf/2509.23645)
- Design knowledge is lost between team cohorts; knowledge bases go unused, leading to repeated work *Who:* Student design teams. *Sources:* [hpi.de](https://hpi.de/dtrp/projekte/projekte-201819/the-time-capsule-transferring-design-knowledge-across-temporal-team-of-teams.html) (2018-19, possibly stale)
- GenAI undermines unsupervised lab reports, and grading them is already a burden for instructors and TAs *Who:* Instructors, TAs. *Sources:* [researchers.westernsydney.edu.au](https://researchers.westernsydney.edu.au/en/publications/assessment-integrity-and-validity-in-the-teaching-laboratory-adap/) · [peer.asee.org](https://peer.asee.org/exploring-the-capability-of-generative-ai-as-an-engineering-lab-report-assessment-assisting-tool)
- Engineers don't trust AI output they can't check, so graduates need verification skills *Who:* Industry practitioners and employers. *Sources:* [iot-analytics.com](https://iot-analytics.com/the-ai-trust-gap-in-design-and-engineering-software/)
- Cloud-only tools clash with university data policies and connectivity limits *Who:* Aerospace departments, labs with sensitive projects. *Sources:* [tech.msu.edu](https://tech.msu.edu/about/guidelines-policies/generative-ai)
- Favourite free simulators are ageing Java applets (page last updated 2021) with idealised models *Who:* Teachers, intro students. *Sources:* [grc.nasa.gov](https://www.grc.nasa.gov/www/k-12/freesoftware_page.htm)

### Trends

- **LLM copilots are now built into mainstream engineering tools, answering from vendor docs and the user's open model.** MATLAB Copilot launched Oct 2025 and Simulink Copilot with R2026a (Apr 2026). Ansys Engineering Copilot is in Discovery and Mechanical 2025 R2 but needs an AnsysGPT AI+ licence. COMSOL 6.3's chatbot needs the user's own OpenAI API key and runs on Windows only. Siemens added Design Copilot NX (2025). Most need internet and paid licences, and free student editions often lack them. *Sources:* [businesswire.com](https://www.businesswire.com/news/home/20260427271191/en/MathWorks-Brings-Trusted-AI-to-Embedded-Systems-Development-in-MATLAB-and-Simulink-Release-2026a) · [ansys.com](https://www.ansys.com/blog/work-faster-smarter-with-ansys-engineering-copilot) · [comsol.com](https://www.comsol.com/blogs/using-the-chatbot-window-in-comsol-multiphysics)
- **Physics-AI surrogates are sold with bold speed claims, while vendors themselves hedge on accuracy.** SimAI needs typically 30-100 earlier simulations. Simcenter PhysicsAI claims 'up to 1,000x' (July 2026). SimScale Physics AI trains on imported data (Sept 2026). Altair's own FAQ says physicsAI does not aim for solver-level accuracy and final designs should be checked with a solver. *Sources:* [ansys.com](https://www.ansys.com/products/simai) · [news.siemens.com](https://news.siemens.com/fr-ca/siemens-simcenter-summer-2026/) · [community.altair.com](https://community.altair.com/discussion/33338/13-frequently-asked-questions-about-altair-physicsai)
- **Independent benchmarks show ML surrogates still fail outside their training range.** NeurIPS 2024 ML4CFD (about 240 teams, 103 training samples): a non-deep-learning method (MMGP) won. Generalising to unseen geometries and conditions remained the core challenge, and small boundary-layer errors grew into lift and drag errors. *Sources:* [arxiv.org](https://arxiv.org/html/2506.08516v1)
- **Agents that automate simulation went mainstream in 2025-2026, but a case that runs is not a case that is right.** SimScale opened its Engineering AI agent to 900k+ users (Aug 2026) and made it free on every plan. Synera raised a $40M Series B (Apr 2026) to orchestrate 80+ CAx tools for customers including Airbus and NASA (company-stated). Navier AI runs agents on OpenFOAM. Foam-Agent's 88.2% figure counts cases that ran. In FEABench, no model fully solved any FEA problem. *Sources:* [simscale.com](https://www.simscale.com/press/engineering-ai-agent-open-to-community/) · [synera.io](https://synera.io/press/synera-raises-40m-series-b-to-scale-agentic-ai-engineering-for-global-manufacturers) · [arxiv.org](https://arxiv.org/abs/2504.06260v1)
- **Big funding rounds and consolidation, with offerings aimed at enterprises rather than education.** PhysicsX: $135M (Jun 2025), then $300M (2026, ~$2.4B valuation). Neural Concept: $100M (Dec 2025). Siemens closed its ~$10B Altair acquisition (Mar 2025), and Ansys now trades as 'part of Synopsys'. LEAP 71's Noyron model has produced hot-fired 20 kN methalox engines. *Sources:* [globenewswire.com](https://www.globenewswire.com/news-release/2025/06/23/3103708/0/en/PhysicsX-Raises-135M-Series-B) · [tech.eu](https://tech.eu/2025/12/18/neural-concept-raises-100m-to-scale-ai-native-engineering/) · [3dprintingindustry.com](https://3dprintingindustry.com/news/leap-71-tests-ai-generated-20-kn-methalox-rocket-engines-247520/)
- **Engineers' trust in AI output stays low; they ask for results they can check and understand.** IoT Analytics (Sept 2026, 120 manufacturers): high trust was 17% for AI-generated simulation inputs and meshing and 16% for V&V, and no more than 3% fully trust AI for any task. 61% say more transparency and explainability would raise trust. In SimScale's 2025 survey, only 3% reported significant AI gains. *Sources:* [iot-analytics.com](https://iot-analytics.com/the-ai-trust-gap-in-design-and-engineering-software/) · [simscale.com](https://www.simscale.com/research-reports/state-of-engineering-ai-2025/)
- **AI tutoring works when constrained and grounded in expert content, and fails without process controls.** Harvard RCT (Scientific Reports, Jun 2025): a GPT-4 tutor working from pre-written expert solutions and step-by-step scaffolding produced gains of 0.73-1.3 SD (one institution). An Argentine hydrology course's unconstrained ChatGPT tutor led to a 0% pass rate and 65% similarity; after a redesign requiring the exported chat and a checkable numerical task, the median rose to 88/100. At Trinity College Dublin, students rated an AI teaching assistant 4.22/5 for usefulness but 2.78/5 for preferring it to humans. *Sources:* [pmc.ncbi.nlm.nih.gov](https://pmc.ncbi.nlm.nih.gov/articles/PMC12179260/) · [arxiv.org](https://arxiv.org/abs/2510.22279) · [arxiv.org](https://arxiv.org/html/2604.04670v1)
- **Lab assessment is being redesigned for GenAI, favouring checkable process evidence and reconciling predictions with tests.** European Journal of Engineering Education (2025, 134 staff surveyed): unsupervised lab reports are high-risk. An ASEE 2025 pilot tested ChatGPT/Copilot as lab-report grading assistants. The DBF 2026-27 rubric awards points for prediction methods with uncertainties (Preliminary Design, 20 pts) and for comparing tests with predictions (Performance Results, 10 pts). *Sources:* [researchers.westernsydney.edu.au](https://researchers.westernsydney.edu.au/en/publications/assessment-integrity-and-validity-in-the-teaching-laboratory-adap/) · [peer.asee.org](https://peer.asee.org/exploring-the-capability-of-generative-ai-as-an-engineering-lab-report-assessment-assisting-tool) · [aiaa.org](https://aiaa.org/wp-content/uploads/2026/10/DBF-2027-Rules-Final.pdf)
- **Credibility comes from cross-checking analysis, simulation and experiment.** Waterloo/Ansys (ASEE 2026): a hand calculation, then exploratory simulation, then a physical experiment; 800+ participants reported more confidence with no drop in engagement with analytical methods. A Virginia Tech capstone module (Aug 2024) calls 'validated code' a misnomer and stresses V&V. NASA-STD-7009B (Mar 2024) requires a best estimate, an uncertainty statement, a credibility score and caveats. *Sources:* [peer.asee.org](https://peer.asee.org/work-in-progress-trust-in-simulation-aided-design-building-pedagogical-credibility-through-experimentally-validated-ansys-workflows.pdf) · [aoe.vt.edu](https://aoe.vt.edu/content/dam/aoe_vt_edu/people/faculty/praj/avd-fundamentals/A9%20-%20Use%20of%20Software%20Tools.pdf) · [standards.nasa.gov](https://standards.nasa.gov/sites/default/files/standards/NASA/B/1/NASA-STD-7009B-Final-3-5-2024.pdf)
- **Open and code-first tools are refreshing the student toolset.** OpenVSP 3.45 overhauled VSPAERO (Jul 2025). flow5 (XFLR5 v7) went open source under GPLv3 (Jan 2026). AeroSandbox reached 4.2.10 (Jul 2026). Purdue published its AAE 451 Jupyter Book (2025). LEAP 71 open-sourced its PicoGK geometry kernel (Apache-2.0). NASA's Beginner's Guide put its simulation source on GitHub. *Sources:* [openvsp.org](https://openvsp.org/blogs/?p=763) · [sourceforge.net](https://sourceforge.net/projects/flow5.mirror/) · [github.com](https://github.com/leap71/PicoGK)
- **Evidence backs hybrid physical-plus-virtual labs, not replacing physical labs.** A PLOS ONE meta-analysis (Dec 2024) found virtual labs effective (Hedges' g = 0.686) but unable to completely replace hands-on labs. Vendors pair rigs with twins or remote access (Quanser QLabs, TecQuipment VDAS e-lab, LabsLand remote hardware priced per student per semester). *Sources:* [pmc.ncbi.nlm.nih.gov](https://pmc.ncbi.nlm.nih.gov/articles/PMC11684589/) · [labsland.com](https://labsland.com/en/pricing/)
- **University data rules limit cloud AI, which favours offline tools.** Michigan State says to strictly avoid GenAI for ITAR/EAR/CUI data. The University of Maine System says such data must never be entered into AI tools. UCF allows only tools bound to its own tenant. MathWorks Copilot services need internet and are unavailable in China. *Sources:* [tech.msu.edu](https://tech.msu.edu/about/guidelines-policies/generative-ai) · [mathworks.com](https://www.mathworks.com/support/requirements/matlab-copilot.html)
- **Which AI is useful and which is hype (synthesis).** Useful now: copilots grounded in docs and models for code and set-up; surrogates for pre-screening inside their training range; tutors that scaffold from expert-written solutions. Still hype: 'zero-shot' or '1000x' physics with no error bars, 'validated' reports with undisclosed validation, and agents judged on whether cases run. The common gap is checkable, explainable output. *Sources:* [arxiv.org](https://arxiv.org/html/2506.08516v1) · [arxiv.org](https://arxiv.org/abs/2504.06260v1) · [iot-analytics.com](https://iot-analytics.com/the-ai-trust-gap-in-design-and-engineering-software/)

### Unserved needs

| Opportunity | Why it is unserved | Fit with Studio | Effort |
| --- | --- | --- | --- |
| 'Predict, test, reconcile' competition kit. Teams log a pre-test prediction with stated uncertainty from Studio models, import thrust-stand, battery or flight-log CSVs, and get report-ready predicted-vs-measured plots, bias/RMSE and a 'differences and improvements' table mapped to the DBF Preliminary Design and Performance Results rubric items. | XFLR5, eCalc and OpenVSP make predictions but never take in test data; Quanser and TecQuipment measure but never connect to a team's design model. DBF now explicitly scores this reconciliation. | Builds directly on the bench-CSV comparison (bias, RMSE, residuals), pinned baselines, ZIP export and the provenance theme. | M |
| An offline 'explain this number' tutor grounded in Studio itself. An optional LLM (local model or the user's own key) answers only from Studio's equations, model-inspector text, evidence register and catalogue provenance. It cites equation IDs and data rows, scaffolds step by step, refuses off-scope questions, and saves the transcript into the study package for assessment. | Vendor copilots help with code and docs, need cloud accounts and paid licences, and are often missing from student editions. RCT gains came from expert-written content and step-by-step scaffolding, which generic chatbots lack. | The model inspector already explains samples at Overview/Engineering/Equations depth, and the evidence register already lists assumptions and validating measurements, making both a ready retrieval corpus. | L |
| Verifiable submission bundles plus a grader CLI. Students submit signed study packages; instructors re-run them in batch through the headless runner, check rubric tolerances (e.g., threshold-crossing time, RMSE) and flag duplicated configurations. Parameters can be randomised per student. | Notebook work rarely reproduces, Labster-style auto-grading checks quiz answers rather than engineering results, nbgrader only handles code, and GenAI makes unsupervised reports unreliable. | The config hash and headless re-runner (python -m aerostudio.studies) already exist, so little new UI is needed. | M |
| A credibility scorecard on every result (a light version of NASA-STD-7009B): best estimate, uncertainty band, credibility levels (verification, validation, input pedigree, history of use) and caveats, shown beside outputs and in exports. Warn when inputs leave the measured range (e.g., a Reynolds number outside the E387 data). | Commercial CAE and AI outputs carry 'validated' labels or speed claims with no stated confidence, while surveys say engineers want transparent, checkable results. | The evidence register and per-field provenance already hold the inputs, so this is mostly presentation work. | S |
| A measured propulsion and battery evidence pack. Ship curated, licence-checked datasets (UIUC propeller tests, including Vol. 4 on APC electric props; Sandia Battery Archive discharge curves) beside computed sources (APC estimates, eCalc-style models). Report prediction error on one held-out condition per dataset, and add a DBF 100 Wh energy-budget check. | eCalc is closed, APC files are estimates, and no student tool shows computed and measured data side by side with provenance. | Matches README next steps 1 and 3, the electrical bus and storage model, and the equipment library's provenance fields. | M |
| A 'surrogate honesty' lab. Students fit a small surrogate (e.g., a Gaussian process) to Studio's own trade-study runs, then test it on held-out and out-of-range cases with a similarity/confidence flag, to see what physics-AI claims mean in practice. | Surrogates are sold to enterprises, and independent results (ML4CFD) show they fail out of range, but no classroom tool lets students experience this safely. | The trade-study matrix (up to 64 cases) and threshold metrics already produce labelled data, and numpy is already a dependency. | M |
| Bring-your-own-lab-data adapters: import profiles for TecQuipment VDAS exports, Quanser Aero 2 logs, common thrust-stand CSVs and autopilot flight logs, mapped to Studio's comparison format with units and provenance recorded. | Hardware vendors keep analysis inside their own or MATLAB workflows, and teams with cheap benches have no evidence workflow at all. | Reuses the bench-CSV comparison and the value/unit/source/condition provenance model. It complements the hardware vendors rather than competing with them. | M |
| Instructor authoring with built-in checkpoints. Instructors write lab guides with 'predict first' prompts, numeric answers graded within a tolerance, per-student random parameters and reflection questions (e.g., which assumption dominates the error), then export a gradebook CSV; LMS/LTI integration could follow. | Labster has assessment but closed simulations; Ansys and NASA content has little assessment; research shows confirmatory labs teach little, so labs need inquiry-style decision points. | Offline lab guides already exist, and the evidence register supplies authentic 'which measurement would validate this' questions. | M |
| A team design log for continuity between cohorts: a versioned history of decisions, trade studies, test data and provenance that new members inherit, exportable as report appendices. | Student-team knowledge bases go unused, and analysis tools don't capture design rationale. | Config hashing, pinned baselines and scenario JSON already provide the foundation. | M |
| An undergraduate successor to the NASA Glenn simulators: a FoilSim-simple page that overlays thin-airfoil and finite-wing theory on UIUC E387 measurements, shades the validity range, and includes a 'where does the theory break?' exercise and an atmosphere explorer. | The NASA programs are ageing Java applets with idealised models, while AeroSandbox and XFLR5 are too heavy for a first encounter. | The aerodynamics workspace already has the 1976 standard atmosphere, 76 E387 points across five Reynolds numbers, and a level-flight solver. | S |
| An agent-safe automation interface (MCP-style): expose headless studies as tools (run, compare with data, fetch evidence) so outside AI agents can drive Studio, with every output returned with its config hash, provenance and credibility level. Agents propose; Studio verifies. | Agentic CFD tools measure whether cases run, not whether they are correct (Foam-Agent, FEABench). The MATLAB MCP Server shows the demand. | The headless re-runner and hash checks already exist. This makes Studio AI-ready while staying offline-first. | M |
| An offline, account-free, versioned student release: a signed Windows installer (plus a Linux build) with pinned dependencies, a LICENSE file and sample datasets; no login and no telemetry, so it suits locked-down or data-sensitive labs. | MATLAB Copilot, SimScale and Labster need accounts and internet; Ansys Student is Windows-only and expires yearly; universities restrict cloud AI for controlled data. | This is README next step 4. CI already runs on windows-latest and ubuntu-24.04, and the Launch Studio.cmd venv approach exists. | M |
| Steering-method comparison as a controls lab with no hardware: side-by-side cross-track error, settling and energy metrics for the three survey steering methods under identical wind, with predict-first questions. A free complement to Quanser-style controls labs. | Controls rigs need hardware plus MATLAB, and flight simulators rarely provide guided comparisons of metrics. | This is README next step 2. The survey-flight workspace already has the three methods, four wind fields and baseline pinning. | S |

## Research limits

Each research pass had a fixed search and page-fetch budget. Where a budget ran out, the pass recorded which claims rest only on search-result snippets rather than fetched pages:

- **Aircraft design and aerodynamics.** The shared web-search budget and the fetch quota ran out near the end. A few claims rest only on search snippets: the Lakeside AI site (it would not load), the Reddit XFLR5 thread, eCalc's accuracy figures, the PDAS Sept-2025 DATCOM update, the RDS-Student price, the note that Tornado's MATLAB dependency limits use, and the Altair student-licence thread.
- **Aircraft systems, power and propulsion sizing.** The shared web-search budget ran out, and then the fetch quota was used up. Drive Calculator's site could not be reached, and few forum threads could be read. The pain points therefore rely mostly on vendor pages, reviews, regulatory text and one MATLAB Central discussion.
- **Flight simulation, mission planning and flight data.** The shared web-search budget ran out near the end. A few details rely on search-result snippets rather than fetched pages: the Loughborough paper's year, the PSU sidelap guidance, the content of the DroneDeploy forum thread, and the source of the DJI Terra prices.

Prices and release dates change often; check a source before relying on a figure for a purchase or a course decision.
