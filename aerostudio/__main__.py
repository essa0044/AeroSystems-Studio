import argparse
import sys
from pathlib import Path

from .workspaces import DEFAULT_WORKSPACE, START_WORKSPACE, WORKSPACES_BY_KEY


def main(*, on_ready=None):
    parser = argparse.ArgumentParser(description="AeroSystems Studio desktop workbench")
    parser.add_argument("project", nargs="?", type=Path, help="aircraft project JSON to open")
    parser.add_argument(
        "--workspace", choices=(*WORKSPACES_BY_KEY, "trainer"), help="workspace to open at startup"
    )
    args = parser.parse_args()

    from .crashes import install_crash_handler, install_log_handler

    install_crash_handler()
    install_log_handler()

    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication

    from .theme import apply_theme
    from .wheel_guard import install_wheel_guard
    from .window import Studio

    app = QApplication(sys.argv[:1])
    app.setApplicationName("AeroSystems Studio")
    apply_theme(app)
    install_wheel_guard(app)
    window = Studio()
    if args.project:
        window.open_project(args.project)
    window.show_workspace(
        args.workspace or (DEFAULT_WORKSPACE if args.project else START_WORKSPACE)
    )
    screen = app.primaryScreen().availableGeometry()
    window.resize(min(1330, screen.width() - 24), min(823, screen.height() - 45))
    window.show()
    if on_ready is not None:
        on_ready(app, window)
    status = app.exec()
    # JSBSim leaves a thread-local logger holding a Python object on every pool thread that ran a
    # flight. Join the pool's threads now, so that it is released before the interpreter shuts down.
    QThreadPool.globalInstance().waitForDone()
    return status


if __name__ == "__main__":
    sys.exit(main())
