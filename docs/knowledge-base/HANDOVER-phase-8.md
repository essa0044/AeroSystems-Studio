# Phase 8 handover, 19 December 2026

The orchestrator session stopped near its usage limit. This branch, `handover/phase-8-wip`, holds the uncommitted work of three agents. It is one commit on top of `main` at a37a30e. No CI has run on it.

## Already on main

- **8.3 Instructor workspace:** fd826e5 and 3577225. CI is green, and the board row is in Done.

## Unfinished work on this branch

Take one task at a time. Land each task's files from this branch, then commit them to `main`:

```bash
git fetch origin handover/phase-8-wip
git checkout origin/handover/phase-8-wip -- <that task's files>
```

Before you commit, run:

- `.venv/bin/python -m ruff format` on the task's files, then `.venv/bin/python -m ruff check .`
- the full suite: `QT_QPA_PLATFORM=offscreen .venv/bin/python tests/run_desktop_suite.py`
- `.venv/bin/python docs/knowledge-base/kg.py build --strict`
- `.venv/bin/python -m aerostudio.tutor --check-manifest`

Then update the board row. Each task's claim row on `main` names its handle.

### 8.8 Installer for managed computers (engineering half): nearly done

- **Files:**
  - `.github/workflows/windows-package.yml`
  - `tools/windows/`: `studio.iss`, `build_installer.ps1`, `deploy_check.ps1`, `sign.ps1` and `package_smoke.py`
  - `tests/test_packaging.py`
  - `docs/lab-deployment.md` and `docs/windows-download.md`
  - the README's download paragraph
  - its bookkeeping: CHANGELOG, the 8.8 row and paragraph in roadmap, next-steps, and the KB cards `modules.md`, `tests.md` and `INDEX.md`. Every bookkeeping change on this branch belongs to 8.8.
- **Status:**
  - The agent reported that the full suite passed (1,568 tests). test_packaging passes (15 tests).
  - The new Windows jobs have never run on CI: the installer build, `deploy-installer` (silent install, smoke test, upgrade, uninstall that keeps user data) and `signing-rehearsal` (a throwaway certificate). Signing with the owner's certificate is skipped while the secrets are absent.
- **Left to do:**
  1. Review the workflow diff.
  2. Commit to `main`.
  3. Watch **Package Studio for Windows** and **Check Studio** until every job is green, fixing failures in new commits.
  4. Move the board row to Done.
- **Needs Essa:**
  - a code-signing certificate, plus the repository secrets `WINDOWS_SIGNING_PFX_BASE64` and `WINDOWS_SIGNING_PASSWORD`;
  - the licence review (Inno Setup and the bundled third-party notices);
  - the evaluation terms.

### 8.6 Compare established tools (first slice): code and guide written, bookkeeping not done

- **Files:**
  - `tools/benchmarks.py`
  - `benchmarks/`: `cyclone-drive.fods`, `cyclone_drive.m`, `x8_voltage.m` and `results/`
  - `docs/benchmarks.md`
  - `tests/test_benchmarks.py`
- **Status:**
  - test_benchmarks passes (24 tests).
  - On the Cyclone drive, the MATLAB-language script under GNU Octave 8.4.0 reproduced Studio: 70 of 87 seconds, bias −0.18545 W, RMSE 1.84599 W, the same 17 airspeed rejections, and a largest difference of 1.3e-13 W.
  - The workbook is recalculated by LibreOffice 24.2.7.2.
  - Re-runs need `soffice`, and Octave (installed with `apt-get install octave`). CI has neither, so it skips them.
  - MATLAB itself, eCalc and human task time are reported as unavailable. Task time comes from 8.7.
- **Left to do:**
  1. Check the tables in `docs/benchmarks.md` against `benchmarks/results/`, including the Skywalker X8 voltage case.
  2. Run the full suite.
  3. Bookkeeping: CHANGELOG, a link in the roadmap's 8.6 row, next-steps and the KB cards.
  4. Commit and move the board row to Done.

### 8.4 Grade Aerodynamics experiments: grading written, panel and guide unfinished

- **Files:**
  - `aerostudio/grader.py`: the `.aero` deliverable and its per-check rows
  - `tests/test_grader_aero.py`
  - `examples/assignment-aero.json`
  - `aerostudio/instructor_panel.py`: the new deliverable option, half-edited
- **Status:**
  - test_grader_aero (22) and test_grader (31) pass.
  - test_instructor_panel has one failure: `test_controls_have_the_names_screen_readers_announce` still expects the old deliverable checkboxes. If the new option is right, add `Aerodynamics experiment (.aero)` there, then finish the panel edit.
- **Left to do:**
  1. Finish the panel.
  2. Write a `docs/grader.md` section on `.aero` submissions: the checks, what missing, mismatch and error mean, and that an experiment has no per-student values in this slice.
  3. Run the full suite.
  4. Bookkeeping, commit, and move the board row to Done.
- **Claims:** `aero_experiment`, `aero_api` and the Aerodynamics panels stay read-only. They are claimed by `claude-review-phase7`.

## Phase 8 work not started

- **8.7 Supervised trials:** write the protocol and an anonymised observation template once 8.1 and 8.2 (claimed by `codex-experiments`) land. The trials themselves need participants.
- **8.5 Characterise one aircraft:** needs matched measured geometry, mass, propulsion, battery and an independent flight.
- **8.9 Three paid pilots:** owner.
- **The 8.8 owner half:** signing, licences and terms.

## Owner items carried over

- **The 1.7 and 7.7 first-use trial:** on a clean Windows PC.
- **The v0.3.0 tag:** the push was refused with a 403.
- **The v0.4.0 release.**
- **Old branch deletions.**
- **Licence reviews:**
  - AtlantikSolar (non-commercial)
  - UIUC airfoil data (GPL)
  - the scope of the propeller permission
  - the Aero-Naut table
  - the MIT archive
  - LGPL

## Knowledge base

The 8 stale `jsbsim_airframe` anchors in `modules.md` are left to `claude-review-phase7`, which claims that card.
