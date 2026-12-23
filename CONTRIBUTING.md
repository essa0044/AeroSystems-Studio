# Working together

Use one shared GitHub repository and one local clone per person. For a private repository, the owner invites the other contributor from the repository settings under **Collaborators**. Each person signs in to GitHub with their own account.

## Start a change

Everyone works from `main`. Claim a task on the [board](docs/knowledge-base/BOARD.md), then share tested commits directly on `main`. Follow the [hand-off](docs/next-steps.md#how-to-pick-up-a-task) for the active workflow. For a change that needs review before it lands, use the feature-branch example below.

1. Choose a GitHub issue with a concrete outcome. Assign it to yourself so the other contributor can work independently. For example, one person can improve the electrical model while the other works on viewport selection.
2. On your computer, clone the repository using the URL under GitHub’s **Code** button. Open the clone in Codex or Claude Code. The root agent guides point both tools to the same development instructions.
3. Start from the latest shared code and create a branch. This example uses a temperature-plot change.

```bash
git switch main
git pull --ff-only
git switch -c feature/temperature-plot
```

## Review and merge

Keep the change focused on the issue. Run the relevant tests and try the affected desktop workflow. Review your diff, commit the intended files and push your branch.

```bash
git diff
git status
git push -u origin HEAD
```

Open a pull request targeting `main`. Describe the behavior, include your verification steps, and link the issue. For GUI changes, a screenshot helps the reviewer reproduce the same state. The other contributor reviews the PR, resolves questions with the author, and merges it when ready. Both contributors can then pull the updated `main`.

Decisions that affect both contributors belong in the repository or issue discussion so both assistants can see them. Commit source and intentionally shared examples. Keep each machine’s virtual environment, local credentials, and personal simulation outputs outside commits.

## Development setup

Follow the [launch instructions](README.md#download-or-run-from-source). Run the unit suite from the repository root with the project environment active.

```bash
python tests/run_desktop_suite.py
```

CI also starts Studio from source on Windows and Ubuntu. The check opens the two-bus example in Survey flight, shows every workspace and quits. It fails if start-up raises or an exception reaches the crash handler. Run it the same way locally:

```bash
python tests/startup_smoke.py
```

A separate workflow, Check Studio on macOS (`.github/workflows/macos.yml`), runs the same test suite on macOS with Python 3.12 and Qt's offscreen platform. It has no push trigger: start it by hand from the repository's Actions tab (choose the workflow, then Run workflow), for example before a release. On a private repository, macOS runners use ten times as many minutes as Linux runners.

### Installing with pip

`pyproject.toml` (setuptools, version from `aerostudio.__version__`) makes the repository installable: `python -m pip install -e .` installs Studio and its dependencies, with lower bounds, and adds a `aerosystems-studio` launcher that runs `aerostudio.__main__:main`. `requirements.txt` stays the pinned set that CI installs. Keep the two in step: `tests/test_packaging.py` checks that they name the same packages and that each pin satisfies its lower bound. The package data globs cover `aerostudio/data/**` and `aerostudio/assets/**`, and the wheel carries `docs/*.md` and `examples/**` as the data packages `aerostudio._docs` and `aerostudio._examples`. Name a file outside the package, such as a guide or an example, by its repository path and find it with `aerostudio.resources.path()`, for example `resources.path("examples/battery-temperature-bench.json")`: it looks in the Windows build, a source checkout or an installed wheel, while a path built from `__file__` misses the file in an installed wheel. The **wheel** job in CI installs the wheel in a fresh virtual environment and opens every guide and its local links from it. The licence is all rights reserved (`LICENSE`), so there is no open-source classifier.

### README screenshots

The three README images, `docs/sandbox.png`, `docs/airfoil-lab.png` and `docs/cessna-replay.png`, are rendered from the real Studio window on Qt's offscreen platform, not captured by hand. From the repository root with the project environment active, run `python tools/screenshots.py`. It writes all three to `docs/`, 1440 pixels wide (the replay is taller, so its altitude chart fits), and prints the UI font it used. `--out DIR` changes the folder, `--only NAME` renders one image, and `--font-dir DIR` sets `QT_QPA_FONTDIR`, the font folder that Qt's offscreen platform reads on Windows (by default the Windows fonts; Linux finds fonts through fontconfig). A local run uses your machine's fonts, and the script refuses to render if no font is available. The Windows job of the Check Studio workflow also renders the images and uploads them as the `readme-screenshots-windows` artifact (kept for 14 days), which shows Segoe UI, the font Windows users see. Download that artifact, copy the PNGs into `docs/` and commit them. Check that the alt text in `README.md` still describes each image.

The animation at the top of the README, `docs/sandbox.gif`, comes from `python tools/sandbox_clip.py`, which flies the real Sandbox in the same way. It needs [ffmpeg](https://ffmpeg.org). Its scenes are listed at the top of the script.

### Lint and format

CI checks the code with [ruff](https://docs.astral.sh/ruff/) in a separate Ubuntu job. `ruff.toml` selects ruff's long-standing default rules, pycodestyle errors E4, E7 and E9 and Pyflakes F. They catch syntax errors, undefined names, unused imports and variables, and similar slips. The same job checks the layout of the code with Ruff Format: lines of up to 100 characters and double quotes, as Essa decided (`AGENTS.md`). Run both from the repository root before you push:

```bash
python -m pip install -r requirements-dev.txt
python -m ruff check .
python -m ruff format .
```

The last command rewrites files that differ from the format; CI runs it with `--check`, which only reports them. If you moved code, also run `python docs/knowledge-base/kg.py anchors --fix`, which corrects the line numbers in the knowledge base.

One commit on 17 December 2026 reformatted every file. GitHub's blame view skips it because it is listed in `.git-blame-ignore-revs`. For `git blame` on your computer, run `git config blame.ignoreRevsFile .git-blame-ignore-revs` once.

`requirements-dev.txt` pins the ruff version that CI uses. You get the same result as CI, and a new ruff release, which can add or change checks, cannot fail a build until someone updates the pin. Studio and its Windows package do not use ruff, so it stays out of `requirements.txt`.

### Coverage

[Coverage.py](https://coverage.readthedocs.io/) measures executable lines in the `aerostudio` package. Windows and Ubuntu each require at least 99%. The combined job requires **100% with zero missed statements** from the same commit. It uploads the HTML and JSON reports in `statement-coverage` even if that threshold is missed. Separate results remain visible for each operating system. This measures statement execution. Assertions, review and independent measurements still establish whether results are correct.

```bash
python -m pip install -r requirements-dev.txt
python -X faulthandler -m coverage run tests/run_desktop_suite.py
python -m coverage report -m --precision=3
```

The Windows job runs the [FMI simulation](docs/fmi-export.md) with FMPy, a C compiler and verified headers. The Ubuntu coverage job enables [PyBaMM](docs/pybamm-cells.md). The regular Ubuntu suite also runs without those extras. The pinned tool uses `sys.monitoring` on Python 3.12 to include Qt worker threads. To reproduce the union, obtain `coverage-windows` and `coverage-ubuntu` from the same run, place their databases at the repository root as `.coverage.windows` and `.coverage.ubuntu`, and run `python -m coverage combine` followed by `python -m coverage report -m --fail-under=100`. The path mapping joins the same files across systems. Exercise missing behaviour and assert outcomes. Keep platform skips visible and do not omit a file to meet the threshold.
