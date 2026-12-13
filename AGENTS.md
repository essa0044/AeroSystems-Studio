# Development guide

AeroSystems Studio is a Python 3.12 desktop application for civilian aircraft systems experiments. Work from the repository root. Start the GUI with `python -m aerostudio` in the project virtual environment.

Before exploring the code, read the [knowledge base](docs/knowledge-base/INDEX.md). Before editing, claim your task on its [board](docs/knowledge-base/BOARD.md) so that parallel sessions do not take the same work.

- Keep aircraft configuration, systems calculations and project serialization in `aerostudio/model.py`. Qt views should consume the shared model so edits agree across design, architecture and experiment workspaces.
- Keep reference-aircraft integration in `aerostudio/flight.py`. The synthetic airframe uses distributed component stations. The C172P maps optional installed equipment to its upstream baggage station, and the J-3 Cub uses its upstream pilot and fuel load.
- Use explicit units on physical quantities, including in exported data. Document the source and assumptions for changes to model parameters.
- Keep catalogue evidence alongside every installed rating. Preserve the upstream terms and original measurements in `aerostudio/data/uiuc_e387/` when distributing the airfoil data. Update the model evidence register when the source or validity range changes.
- Preserve compatibility with supported project files. Use regression cases when changing simulation results, schema loading or fault timing. When a change alters `simulate()` results, increase `SOLVER_VERSION` in `aerostudio/model.py` so that repeated studies detect it.
- Run `python -m unittest discover -s tests -v` in the project environment. For UI changes, also open the affected workspace and exercise the edited control.
- Follow the shared branch and review workflow in [CONTRIBUTING.md](CONTRIBUTING.md).
