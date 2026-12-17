"""Start Studio from a source checkout through its desktop entry point, then quit (review finding SHELL-11).

The packaged build's --package-smoke check (tools/windows/package_smoke.py) runs only inside the frozen
Windows application. This is its source counterpart for CI on every platform. It opens the two-bus example in
Survey flight, as `python -m aerostudio examples/two-bus-survey.json --workspace survey` does, shows every
workspace and quits. It fails if start-up raises, the window does not open as asked, or an exception reaches
Studio's crash handler, which in offscreen runs only logs it.
"""

import os
import sys
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "two-bus-survey.json"


def main():
    sys.path.insert(0, str(ROOT))
    from PySide6.QtCore import QTimer

    from aerostudio import __version__
    from aerostudio import __main__ as studio
    from aerostudio.workspaces import WORKSPACES

    errors = []
    print_exception = sys.excepthook

    def record(*exc_info):
        errors.append(exc_info[1])
        print_exception(*exc_info)

    # Studio's crash handler logs each exception, then passes it on to the hook it replaced.
    sys.excepthook = record
    sys.argv[1:] = [str(EXAMPLE), "--workspace", "survey"]

    def on_ready(app, window):
        def check():
            try:
                assert window.isVisible()
                assert window.current_workspace.key == "survey", window.current_workspace.key
                assert window.path == EXAMPLE, window.path
                assert window.project.name == "Two-bus survey aircraft", window.project.name
                assert __version__ in window.windowTitle(), window.windowTitle()
                for workspace in WORKSPACES:
                    window.show_workspace(workspace.key)
                    app.processEvents()
                    assert window.pages.currentWidget().isVisible(), workspace.key
            except Exception:
                traceback.print_exc()
                app.exit(1)
            else:
                print(
                    f"Studio {__version__} opened {len(WORKSPACES)} workspaces on the {app.platformName()} "
                    "platform.",
                    flush=True,
                )
                app.exit(0)

        QTimer.singleShot(0, check)

    status = studio.main(on_ready=on_ready)
    if errors:
        print(
            f"{len(errors)} exception(s) reached Studio's crash handler; see the tracebacks above.",
            file=sys.stderr,
        )
        return status or 1
    return status


if __name__ == "__main__":
    sys.exit(main())
