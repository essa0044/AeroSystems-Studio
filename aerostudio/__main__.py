import argparse
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from .theme import apply_theme
from .window import Studio


def main():
    parser = argparse.ArgumentParser(description="AeroSystems Studio desktop workbench")
    parser.add_argument("project", nargs="?", type=Path, help="aircraft project JSON to open")
    workspaces = ("configuration", "architecture", "systems", "cessna", "survey",
                  "library", "studies", "aerodynamics", "structures")
    parser.add_argument("--workspace", choices=workspaces, default=workspaces[0],
                        help="workspace to open at startup")
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("AeroSystems Studio")
    apply_theme(app)
    window = Studio()
    if args.project:
        window.open_project(args.project)
    window.show_page(workspaces.index(args.workspace))
    screen = app.primaryScreen().availableGeometry()
    window.resize(min(1330, screen.width() - 24), min(823, screen.height() - 45))
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
