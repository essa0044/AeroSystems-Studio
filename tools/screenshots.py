"""Render the README screenshots from the real Studio window (review finding SHELL-12).

    python tools/screenshots.py [--out DIR] [--only NAME ...] [--font-dir DIR]

Runs on Qt's offscreen platform, needs no network and writes only the PNG files in --out (default docs/). The window
uses a new settings file, never the user's own (aerostudio/settings.py).
For release images that show the font Windows users see, use the Windows check's
`readme-screenshots-windows` artifact (see CONTRIBUTING.md).
"""

import argparse
import os
import sys
from pathlib import Path
from time import sleep

ROOT = Path(__file__).resolve().parents[1]
# name: (workspace key, window size). The Cessna window is tall enough to show the whole altitude chart.
SHOTS = {
    "sandbox.png": ("sandbox", (1440, 900)),
    "airfoil-lab.png": ("aerodynamics", (1440, 900)),
    "cessna-replay.png": ("cessna", (1440, 1080)),
}
REPLAY_SECONDS = (
    30  # the shot shows the default 40 s run at this sample, mid-descent in the right turn
)
SANDBOX = ("A320", "Turn steeply", 22)  # the aircraft, the button and the seconds after it


def render(names, out):
    """Render the named shots into `out` and return the written paths and the UI font family.

    It applies the Studio theme to the application, so run it in its own process, as main() does.
    """
    from PySide6.QtCore import QThreadPool
    from PySide6.QtGui import QFontInfo
    from PySide6.QtWidgets import QApplication

    from aerostudio.theme import apply_theme
    from aerostudio.window import Studio

    app = QApplication.instance() or QApplication([])
    app.setApplicationName("AeroSystems Studio")
    apply_theme(app)
    if not QFontInfo(app.font()).family():
        raise RuntimeError(
            "no UI font is available, so the images would have no text; pass --font-dir"
        )
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    window = Studio()
    window.show()
    written = []
    family = None
    try:
        for name in names:
            key, size = SHOTS[name]
            window.resize(*size)
            window.show_workspace(key)
            app.processEvents()
            if name == "sandbox.png":
                aircraft, chosen, seconds = SANDBOX
                panel = window.sandbox
                panel.choose(aircraft)
                next(b for b in panel.tries.parts if b.text() == chosen).click()
                panel.timer.stop()  # so that the image does not depend on the speed of this computer
                panel.fly_on(seconds)
            if name == "cessna-replay.png":
                panel = window.flight
                for _ in range(1500):  # up to 30 s for the default C172P run
                    app.processEvents()
                    if panel.job is None and panel.first_visit is False:
                        break
                    sleep(0.02)
                if panel.job is not None:
                    raise RuntimeError("the default flight did not finish")
                replay = panel.replay
                replay.pause()  # stop the clock so that the image does not depend on timing
                replay.slider.setValue(REPLAY_SECONDS * 1000)  # the slider's own seek path
            if app.focusWidget():
                app.focusWidget().clearFocus()  # Home, which nobody left with a click here
            app.processEvents()
            path = out / name
            if not window.grab().save(str(path), "PNG"):
                raise RuntimeError(f"could not write {path}")
            written.append(path)
        family = QFontInfo(app.font()).family()
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()
        # As aerostudio/__main__.py does (SHELL-23): join the pool threads that ran the flight, so that JSBSim's
        # thread-local logger is released before the interpreter shuts down. Without this, Python crashes at exit.
        QThreadPool.globalInstance().waitForDone()
    return written, family


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--out", type=Path, default=ROOT / "docs", help="output directory (default: docs/)"
    )
    parser.add_argument(
        "--only",
        nargs="+",
        choices=sorted(SHOTS),
        metavar="NAME",
        help="render only these files: " + ", ".join(sorted(SHOTS)),
    )
    parser.add_argument(
        "--font-dir",
        type=Path,
        help="folder of fonts for the offscreen platform on Windows, which defaults to the Windows fonts "
        "(sets QT_QPA_FONTDIR; Linux finds fonts through fontconfig)",
    )
    args = parser.parse_args(argv)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if args.font_dir:
        os.environ["QT_QPA_FONTDIR"] = str(args.font_dir)
    elif sys.platform == "win32" and os.environ["QT_QPA_PLATFORM"] == "offscreen":
        # On Windows the offscreen platform reads fonts only from QT_QPA_FONTDIR, not from the system, so without
        # this every label would render without text. Use the fonts that Windows users have.
        os.environ.setdefault(
            "QT_QPA_FONTDIR", str(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts")
        )
    sys.path.insert(0, str(ROOT))
    from aerostudio import settings

    # A new settings file, so that the user's own is never read or written
    with settings.temporary():
        written, family = render(args.only or list(SHOTS), args.out)
    for path in written:
        print(f"wrote {path}")
    print(f"UI font: {family}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
