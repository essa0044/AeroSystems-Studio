"""Desktop help, installed versions and third-party notices."""

from importlib.metadata import PackageNotFoundError, version

from PySide6.QtCore import Qt, qVersion
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QMessageBox

from . import __version__
from .guides import Guides
from .tutor_panel import AskGuides


def install_help_menu(window):
    help_menu = window.menuBar().addMenu("&Help")
    guides = help_menu.addAction("Workspace guide")
    guides.setShortcut(QKeySequence(Qt.Key_F1))
    guides.triggered.connect(window.open_guides)
    ask = help_menu.addAction("Ask the guides…")
    ask.triggered.connect(lambda: _ask_guides(window))
    # Where the Home page's answer about the tutor is changed later
    tutor = help_menu.addAction("Set up the tutor…")
    tutor.triggered.connect(window.set_up_tutor)
    licences = help_menu.addAction("Licences and notices")
    licences.triggered.connect(lambda: Guides("Licences and notices", window).exec())
    help_menu.addSeparator()
    about = help_menu.addAction("About AeroSystems Studio")
    about.triggered.connect(lambda: _show_about(window))


def _ask_guides(window):
    dialog = AskGuides(window)
    dialog.exec()
    dialog.stop()  # exec() also returns, without closing the window, when the application quits


def _show_about(window):
    try:
        flight_version = version("jsbsim")
    except PackageNotFoundError:
        flight_version = "version unavailable"
    box = QMessageBox(window)
    box.setWindowTitle("About AeroSystems Studio")
    box.setTextFormat(Qt.PlainText)
    box.setText(f"AeroSystems Studio {__version__}\nJSBSim {flight_version} · Qt {qVersion()}")
    box.setInformativeText(
        "A desktop laboratory for aircraft systems, flight and mechanics.\n\n"
        "Qt, PySide6 and Shiboken © The Qt Company Ltd and contributors · LGPL 3\n"
        "JSBSim © Jon S. Berndt and contributors · LGPL 2.1\n"
        "See Help → Licences and notices for GPL and LGPL texts, library sources and replacement instructions."
    )
    box.exec()
