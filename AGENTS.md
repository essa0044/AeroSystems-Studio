# Development guide

AeroSystems Studio is a Python 3.12 desktop application for civilian aircraft systems experiments. Work from the repository root. Start the GUI with `python -m aerostudio` in the project virtual environment.

Before exploring the code, read the [knowledge base](docs/knowledge-base/INDEX.md). Before editing, claim your task on its [board](docs/knowledge-base/BOARD.md) so that parallel sessions do not take the same work.

- Keep aircraft configuration, systems calculations and project serialization in `aerostudio/model.py`. Qt views should consume the shared model so edits agree across design, architecture and experiment workspaces.
- Keep reference-aircraft integration in `aerostudio/flight.py`. The synthetic airframe uses distributed component stations. The C172P maps optional installed equipment to its upstream baggage station, and the J-3 Cub uses its upstream pilot and fuel load.
- Use explicit units on physical quantities, including in exported data. Document the source and assumptions for changes to model parameters.
- Keep catalogue evidence alongside every installed rating. Preserve the upstream terms and original measurements in `aerostudio/data/uiuc_e387/` when distributing the airfoil data. Update the model evidence register when the source or validity range changes.
- Preserve compatibility with supported project files. Use regression cases when changing simulation results, schema loading or fault timing. When a change alters `simulate()` results, increase `SOLVER_VERSION` in `aerostudio/model.py` so that repeated studies detect it. When a change alters `run_uncertainty()` results for the same inputs and seed, increase `ENSEMBLE_VERSION` in `aerostudio/uncertainty.py` so that prediction records detect it.
- Run `python tests/run_desktop_suite.py` in the project environment, as CI does. It shares one Qt application across the suite and waits for worker threads before exiting. For UI changes, also open the affected workspace and exercise the edited control.
- Use the workspace labels in `aerostudio/workspaces.py` and the real menu item names in tooltips, guides and the README. `tests/test_workspace_names.py` checks the tooltip and the README table.
- README screenshots come from `python tools/screenshots.py`. For a release, use the Windows check's `readme-screenshots-windows` artifact, so the images show the font users see.
- Follow the shared branch and review workflow in [CONTRIBUTING.md](CONTRIBUTING.md).

## Owner-approved release and formatting policy (2026-12-14)

- Use Semantic Versioning (MAJOR.MINOR.PATCH), with `v`-prefixed release tags. Remain in 0.x until stable; use minor releases for features and patch releases for compatible fixes. Keep solver and ensemble versions independent. Release only after passing CI, with changelog, installer and test evidence. Preserve project compatibility or provide migration. The historical v0.3.0 tag proposal at 4711275 remains subject to verification before tagging.
- Format Python with Ruff Format: 100-character lines, four-space indentation, double quotes and Python 3.12 target, as `ruff.toml` sets them. Run `python -m ruff format .` before you commit. CI enforces `python -m ruff format --check .` alongside lint. The initial formatting-only commit landed on 17 December 2026 and is listed in `.git-blame-ignore-revs`.
- The owner defers commercial licence drafting until the software is finished. Keep the existing proprietary licence, which lets people run the published Windows packages for evaluation and teaching, and the third-party notices; review redistribution obligations before distributing builds, and complete legal review before commercial release.
