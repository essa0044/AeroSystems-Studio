# Next steps

Last updated 12 December 2026. This page is the hand-off for everyone working on Studio: where the work is, how to pick up a task, and what to do next, in order. The [roadmap](roadmap.md) holds the full plan and the log of review findings. The [changelog](../CHANGELOG.md) lists every change made so far.

## Where the work is

| Branch | State |
| --- | --- |
| `claude/roadmap-phase-1` | **Shared working branch.** It contains the two branches below, the Phase 1 work and the Phase 2 electrical load worksheet. |
| `codex/engineering-workbench` | The base of the active branch (4711275), already contained in it. |
| `codex/flight-exploration` | Already contained in the active branch. |
| `main` | Still at 327063c, behind every branch above. Merging waits for the owner (see the last section). |
| `claude/wip-flight-turn` | Superseded. Its work, checked and corrected, landed on the active branch in f24d012 and 30d355f. Do not build on it. |

## How to pick up a task

1. Take one task from the list below and say so in the team's issue or chat, so that two people do not take the same one.
2. Bring your local copy of the shared branch up to date before editing.
   ```bash
   git switch claude/roadmap-phase-1
   git pull --ff-only origin claude/roadmap-phase-1
   ```
3. Follow [AGENTS.md](../AGENTS.md): physical quantities carry units, parameter changes cite a source, result changes get regression tests, and a change to `simulate()` results increases `SOLVER_VERSION`.
4. Write the test first and check that it fails without your change. Then run the whole suite from the repository root:
   ```bash
   python tests/run_desktop_suite.py
   ```
   For a UI change, also open the workspace and use the control you changed.
5. In the same commit, update the changelog, and change the finding's status in the roadmap's review log and in its entry in the [code review](review-2026-12.md).
6. Push tested commits directly with `git push origin claude/roadmap-phase-1` so both contributors see the latest work. If the remote has advanced, fetch, integrate your teammate’s commits, and rerun the tests before pushing.

## Next tasks, in order

Done since this page was first written: the wing study's speed margin (ENG-AERO-4, db6f3f0); disabled states, spin-box arrows, outline contrast and a complete palette (SHELL-03, SHELL-04, SHELL-06, c4a2677); button focus rings and accessible names for every input (SHELL-05, 90002e7); yield, safety-factor and lateral-torsional buckling checks with sourced strengths in the structures lab (ENG-STR-1, 66dc88b).

The shared branch includes the survey scenario version check (FS-6) and the desktop shell work through commit `f3f339f`. Exercise them by saving and reopening a Survey flight scenario and pressing F1 in each workspace. The Help menu includes the third-party notices.

### 1. Release groundwork (1.7), after the licence decision

`pyproject.toml` and an entry point; include the [third-party notices](third-party-notices.md) and required licence texts in the build; guides that load from inside the package (SHELL-08); package data that includes `aerostudio/assets/` (the theme's arrows and tick) and `aerostudio/data/`; and a PyInstaller build with a start-up smoke test, lint and coverage in CI (SHELL-11).

### 2. Bus voltage, current and converter losses (2.3)

Start with an instrument on a 5 V rail supplied from a nominal 12 V source. Show load current, source current, converter loss and wire voltage drop. Check each result against a hand calculation and identify which efficiencies, wire lengths and return paths were assumed. The existing battery bench gives a reproducible 12 V reference case. [Phase 2 scope](roadmap.md#phase-2--systems-realism)

## Recently completed

**Battery performance (2.2)** fits three Victron AGM models to their rated discharge currents and adds a CSPower pack with published temperature factors. The electrical worksheet, systems time history and trade studies share the battery calculation. The outstanding validation task is to compare predictions against an independently recorded discharge trace at a documented load, cutoff and pack temperature. [Battery bench and held-out checks](battery-data.md)

**Electrical load analysis (2.1)** adds equipment schedules, seven flight phases, three duration bands and individual generator or battery failures. The two-generator example serves 255 W of essential loads after any single source failure in cruise. Schema 1 aircraft open with editable defaults. [Run the hand calculation](electrical-loads.md)

**Systems uncertainty (1.2)** runs seeded ensembles from the Uncertainty workspace and ranks the input measurements for each outcome. The shipped outage guide uses 512 draws with seed 57. [Reproduce the example](uncertainty.md)

The workspace registry, project-change notification and public model functions for the equation inspector complete SHELL-10. The duplicated chart code (SHELL-09) and the other open findings are tracked in the [review log](roadmap.md).

## Decisions for the owner

1. **Licence** for Studio's own code. It blocks packaging and any release. The UIUC airfoil data stays under GPL-2.0 and the UIUC terms either way.
2. **Merging.** Fast-forward `main` to `codex/engineering-workbench` and tag v0.3.0, as the roadmap proposes. Then review `claude/roadmap-phase-1` as a pull request into `main`.
3. **Clean-up.** Delete the superseded branch `claude/wip-flight-turn`.
