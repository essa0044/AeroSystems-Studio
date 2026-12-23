"""Render docs/sandbox.gif, the README's animation, from flights in the real Sandbox.

    python tools/sandbox_clip.py [--out FILE]

Each scene picks an aircraft on the Sandbox page, presses a button and flies on for a moment. The window runs on Qt's
offscreen platform with a new settings file, never the user's own. ffmpeg (https://ffmpeg.org) puts the pictures
together, so it has to be installed.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIZE = (1180, 660)  # of the window, in pixels
FRAMES_A_SECOND = 10
# The aircraft, the button (or none), the seconds after it when the scene opens, its length in seconds, and the view.
SCENES = (
    ("c172p", "Cut the power", 2.0, 2.0, "side"),
    ("A320", "Turn steeply", 9.0, 2.0, "chase"),
    ("ah1s", "Turn steeply", 7.0, 1.8, "chase"),
    ("f16", "Turn steeply", 12.0, 2.0, "chase"),
    ("ZLT-NT", "", 2.0, 1.6, "side"),
    ("Boeing314", "Fly into a storm", 12.0, 2.0, "chase"),
)


def frames(folder):
    """Fly the scenes and write one picture after another."""
    from PySide6.QtWidgets import QApplication

    from aerostudio.theme import apply_theme
    from aerostudio.window import Studio

    app = QApplication.instance() or QApplication([])
    app.setApplicationName("AeroSystems Studio")
    apply_theme(app)
    window = Studio()
    window.resize(*SIZE)
    window.show()
    window.show_workspace("sandbox")
    panel, number = window.sandbox, 0
    for aircraft, chosen, start, length, camera in SCENES:
        panel.choose(aircraft)
        panel.camera.setCurrentIndex(panel.camera.findData(camera))
        for control in panel.tries.parts:
            if control.text() == chosen:
                control.click()
        panel.timer.stop()  # the pictures follow the flight's time, not this computer's
        panel.fly_on(start)
        for _ in range(round(length * FRAMES_A_SECOND)):
            panel.fly_on(1 / FRAMES_A_SECOND)
            app.processEvents()
            window.grab().save(str(folder / f"{number:04d}.png"))
            number += 1
    window.close()
    window.deleteLater()
    app.processEvents()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "sandbox.gif")
    args = parser.parse_args(argv)
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        parser.error("ffmpeg is not installed")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory() as folder:
        os.environ["AEROSTUDIO_SETTINGS"] = str(Path(folder) / "settings.ini")
        frames(Path(folder))
        pictures = str(Path(folder) / "%04d.png")
        colours = "split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];[b][p]paletteuse=dither=none"
        command = [ffmpeg, "-v", "error", "-y", "-framerate", str(FRAMES_A_SECOND), "-i", pictures]
        subprocess.run([*command, "-vf", colours, "-loop", "0", str(args.out)], check=True)
    print(f"wrote {args.out}, {args.out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
