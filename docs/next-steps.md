# Next steps

Last updated 12 December 2026. This page is the hand-off for everyone working on Studio: where the work is, how to pick up a task, and what to do next, in order. The [roadmap](roadmap.md) holds the full plan and the log of review findings. The [changelog](../CHANGELOG.md) lists every change made so far.

## Where the work is

| Branch | State |
| --- | --- |
| `claude/roadmap-phase-1` | **Active. Start new work from here.** It contains the two branches below plus the Phase 1 fixes in the changelog. All 145 tests pass. Not yet merged into `main`. |
| `codex/engineering-workbench` | The base of the active branch (4711275), already contained in it. |
| `codex/flight-exploration` | Already contained in the active branch. |
| `main` | Still at 327063c, behind every branch above. Merging waits for the owner (see the last section). |
| `claude/wip-flight-turn` | Superseded. Its work, checked and corrected, landed on the active branch in f24d012 and 30d355f. Do not build on it. |

## How to pick up a task

1. Take one task from the list below and say so in the team's issue or chat, so that two people do not take the same one.
2. Branch from the active branch:
   ```bash
   git fetch origin
   git switch -c fix/stall-margin origin/claude/roadmap-phase-1
   ```
3. Follow [AGENTS.md](../AGENTS.md): physical quantities carry units, parameter changes cite a source, result changes get regression tests, and a change to `simulate()` results increases `SOLVER_VERSION`.
4. Write the test first and check that it fails without your change. Then run the whole suite from the repository root:
   ```bash
   python -m unittest discover -s tests -v
   ```
   For a UI change, also open the workspace and use the control you changed.
5. In the same commit, update the changelog, and change the finding's status in the roadmap's review log and in its entry in the [code review](review-2026-12.md).
6. Push your branch and open a pull request into `claude/roadmap-phase-1`. Once that branch is merged, target `main` as [CONTRIBUTING.md](../CONTRIBUTING.md) describes.

## Next tasks, in order

### 1. Stall margin for the wing study (ENG-AERO-4)

*Where:* `aerostudio/aero_lab.py` (`solve`), `aerostudio/aero_lab_panel.py`, `tests/test_aero_lab.py`.

*Problem.* Level-lift mode accepts any lift coefficient up to the last measured point. With the default wing (aspect ratio 10), 6.8 kg solves at C<sub>L</sub> 1.2097 against a data maximum of 1.2180, and nothing warns. On an untwisted rectangular wing the centre of the span carries more than the average: a Glauert lifting-line solve gives a peak local c<sub>l</sub>/C<sub>L</sub> of 1.167, 1.134, 1.109 and 1.061 at aspect ratios 4, 6.67, 10 and 25. At 6.5 kg the root section already runs near c<sub>l</sub> 1.28, above every measurement.

*To do.* Apply the planform's peak-c<sub>l</sub>/C<sub>L</sub> factor, from a small lifting-line solve or the factors above. Require the peak local c<sub>l</sub> to stay inside the measured data, and report a stall margin, such as the speed over the speed at the end of the data. The inspector should also say that lifting line gives e = 0.918 for induced drag but 0.813 for the lift slope, while the lab uses one input e for both.

*Check.* 6.8 kg on the default wing is no longer a normal solution. The margin is 1.0 at the end of the data. The factors match the lifting-line values above within 0.005.

### 2. Theme and accessibility (SHELL-03 to SHELL-06)

*Where:* `aerostudio/theme.py` and the shared field factories; tests in `tests/test_theme.py`.

- **Disabled states (SHELL-03).** Disabled inputs render pixel-identical to enabled ones, for example Fault onset in the Systems lab when Fault is None. `palette.setColor(role, color)` without a colour group also overwrites the Disabled group. Give the Disabled group its own colours and add `:disabled` rules for `QLineEdit`, `QComboBox`, `QAbstractSpinBox` and `QCheckBox`. Removing the global `QWidget` colour rule alone does not fix it.
- **Spin boxes, borders and checkboxes (SHELL-04).** Restyling the spin-box border removes Fusion's arrows. Style `::up-button`, `::down-button`, `::up-arrow` and `::down-arrow`, or stop restyling the border. Darken input borders from `#beccd1` (1.65:1 on white) to about `#7f949b` (3.2:1), and give the checkbox indicator an outline of at least 3:1.
- **Focus and names (SHELL-05).** Add a visible `QPushButton:focus` outline: focus on primary buttons such as **Run scenario** is invisible. 17 of 56 inputs have no accessible name: Systems lab 5, Trade studies 7, Cessna flight 2, Aerodynamics 2 and the Configuration parts list. Set names, or `QLabel.setBuddy`, in the shared field factories.
- **Dark mode (SHELL-06).** `apply_theme` sets 11 palette roles and takes the rest from the operating system, so under Windows dark mode guide links render pale cyan on white (1.3:1). Pin the light scheme with `app.styleHints().setColorScheme(Qt.ColorScheme.Light)` and set every role, including `Link`, `LinkVisited`, `PlaceholderText` and the bevel roles.

*Check.* Offscreen grabs differ between enabled and disabled inputs and between focused and unfocused buttons. A walk over every workspace finds an accessible name for every input. With an emulated dark base palette, links keep at least 4.5:1 contrast.

### 3. Structures pass criteria (ENG-STR-1)

*Where:* `aerostudio/structures_panel.py`, its material data and `docs/structures-data.md`.

*Problem.* The cue says "The geometry passes the lab's slenderness and small-deflection screens" for beams stressed beyond yield or deep enough to buckle sideways. A 304 steel beam 600 × 5 × 20 mm with 25 kg reaches 445.5 MPa. A 5052 aluminium beam 300 × 5 × 20 mm reaches 221 MPa. A 5052 beam 1000 × 5 × 60 mm carries 245 N against a lateral-torsional buckling load of 207 N.

*To do.* Add a yield or proof stress, with temper and a cited source, for each material: 5052-H32 about 193 MPa, 304 annealed about 205–230 MPa, and POM-C with a note on creep. Show the safety factor σ<sub>y</sub>/σ and flag it below 1.5. Add the lateral-torsional buckling check for a tip-loaded cantilever, P<sub>cr</sub> = 4.013 √(E I<sub>y</sub> G J) / L², for deep, narrow sections. Reword the cue to name the failure modes it does not check.

*Check.* None of the three beams above is reported as passing. The safety factor and the buckling load match hand calculations.

### 4. Model versions in survey scenario files (FS-6)

*Where:* `save_scenario` and `open_scenario` in `aerostudio/survey_panel.py`.

Scenario files store only their type, schema version and the two cases, and reopening one silently recomputes. Store the Studio version, a model block (8 s heading response, 1 s step, wind-law version) and the expected peak and RMS cross-track errors. Warn when a reopened file's results differ. Files without the block must still open.

### 5. The rest of the shell work (1.6)

A page registry instead of numeric workspace indices (SHELL-10); a Help menu with About, licences and F1 guides; a crash dialog and log.

### 6. Release groundwork (1.7), after the licence decision

`pyproject.toml` and an entry point; third-party notices for the UIUC data (GPL-2.0), PySide6 and Qt (LGPL-3.0), JSBSim (LGPL-2.1) and NumPy (BSD-3); guides that load from inside the package (SHELL-08); and a PyInstaller build with a start-up smoke test, lint and coverage in CI (SHELL-11).

### 7. Evidence-weighted uncertainty (1.2)

Turn each input's evidence basis into an uncertainty and propagate it through the systems solver with a seeded Monte Carlo run. The roadmap row lists the acceptance checks.

### Smaller open items

Five chart classes duplicate about 300 lines (SHELL-09), and `science.py` calls private model functions (SHELL-10). The roadmap's review log lists the remaining low-severity findings.

## Decisions for the owner

1. **Licence** for Studio's own code. It blocks packaging and any release. The UIUC airfoil data stays under GPL-2.0 and the UIUC terms either way.
2. **Merging.** Fast-forward `main` to `codex/engineering-workbench` and tag v0.3.0, as the roadmap proposes. Then review `claude/roadmap-phase-1` as a pull request into `main`.
3. **Clean-up.** Delete the superseded branch `claude/wip-flight-turn`.
