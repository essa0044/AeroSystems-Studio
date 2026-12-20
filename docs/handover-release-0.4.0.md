# Handover: release v0.4.0 and the v0.3.0 marker tag

Written on 20 December 2026, when work on the release paused. On that day Essa asked for both steps: push `v0.3.0` as a marker tag at 4711275, and publish v0.4.0 as a public GitHub release.

**Neither is done.** GitHub has no tags and no releases. Of the release texts, only the licence has been changed, on this branch.

## Done

- All work up to d9e6c96 is on `main`. The full test suite passed on 16aca74 (1,701 tests, 11 skipped); the two later commits change texts only. GitHub passed d9e6c96: [tests](https://github.com/essa0044/AeroSystems-Studio/actions/runs/50582056139) and [Windows package](https://github.com/essa0044/AeroSystems-Studio/actions/runs/50582056099).
- The release rules and both workflows were read. The steps below follow from them.
- This branch restores the original line endings of `validation-source-intake/flight-idf-ds-speedybee-plan/upstream-Readme.md`, which 227f048 had changed by accident.
- This branch adds a permission to run Studio to `LICENSE` and to the texts that describe the licence.

Bring these two commits to `main` with the release. Leave this note out.

## Left to do, in this order

1. **Agree on a quiet moment.** Three other tasks were started at the same time: uncertainty bands for endurance, the whole flight in survey energy, and an optimiser over more than two inputs. All three are paused too, with no code on `main`, so the release need not wait for them: see the notes on [the bands](handover-endurance-bands.md), [the whole flight](handover-whole-flight-energy.md) and [the optimiser](handover-design-search.md). If one of them has been claimed again, release either before its code lands or after it is finished and tested. Claim the release on the [board](knowledge-base/BOARD.md).
2. **Make the release commit.** The Windows package carries the changelog and the guides, so these texts must be right in the commit that gets built.
   - `CHANGELOG.md`: join "Unreleased" and "0.4.0 (candidate)" into one "0.4.0" section with its date, newest entries first under Added, Fixed and Tests. Replace the sentence that says the entry is not a published release. Add a line on the permission to run Studio. Leave a new, empty "Unreleased" section on top.
   - `README.md` (two places), `docs/windows-download.md`, `docs/lab-deployment.md` and `docs/first-use-trial.md` send people to the Actions tab, which needs a GitHub account. Point them to the [Releases page](https://github.com/essa0044/AeroSystems-Studio/releases). In `README.md`, also say who may run Studio, with a link to `LICENSE`.
   - `docs/roadmap.md` still says that public distribution awaits a commercial licence. Its owner decisions, decision 2 in `docs/next-steps.md`, the release line in `AGENTS.md` and the `main` row under "Needs Essa" on the board also describe the time before the release.
   - The two README screenshots date from 13 December. `AGENTS.md` asks for the `readme-screenshots-windows` files of a **Check Studio** run, which GitHub keeps for 14 days.
   - Then run `python -m aerostudio.tutor --build-manifest`, and in `docs/knowledge-base` run `kg.py anchors --fix` and `kg.py build --strict`. Run Ruff and the tests `test_tutor`, `test_resources`, `test_packaging`, `test_workspace_names`, `test_datasets` and `test_flight_battery`.
3. **Push it to `main`** and wait until **Check Studio** and **Package Studio for Windows** pass on exactly that commit. `CONTRIBUTING.md` suggests starting **Check Studio on macOS** by hand before a release.
4. **Check the package before anyone can download it.** `AGENTS.md` asks for a review of the redistribution obligations. Compare `_internal/licenses` in the ZIP with the [third-party notices](third-party-notices.md). This has not been done. One point for the lawyer: section 6 of the LGPL 2.1, which covers JSBSim, asks that a program's terms allow changes for the user's own use and reverse engineering to debug them.
5. **Push the tags**, both annotated.
   - `v0.3.0` at 4711275. Suggested message: "Marker of the reviewed version of 10 December 2026, not a release. This commit never passed CI: its Ubuntu tests passed and then crashed at exit (SHELL-23), which cancelled the Windows job (SHELL-24). It has no changelog and no Windows package."
   - `v0.4.0` at the release commit.
   - Every pushed tag starts **Check Studio**. For `v0.3.0` it runs the old tests and will probably fail again. That says nothing about the current version.
6. **Publish the release.** On GitHub choose **Releases → Draft a new release**, select `v0.4.0` and attach three files from that commit's package run: the ZIP, the `-setup.exe` and the `-SHA256SUMS.txt`. Leave out `deployment-check-older-build-setup.exe`. Compare the SHA-256 values, then publish.
   - The notes should name the commit, the two passed runs, Windows x64, that the files are unsigned and Windows may warn, and the licence.
7. **Afterwards,** open the page without signing in and download a file. Update the board, the roadmap and the next steps.

## Permission to run Studio

Until now `LICENSE` gave nobody the right to use Studio without a written agreement. Essa decided on 20 December 2026 that the release includes a permission for evaluation and teaching. [LICENSE](../LICENSE) on this branch holds the draft. Commercial work, installing Studio on an institution's shared or managed computers, and passing the packages on still need a written agreement. That keeps room for the paid pilots (8.9).

Essa still has to confirm the wording before the release. It takes effect with the first package on the Releases page, and cannot easily be taken back for a version that people have already downloaded.
