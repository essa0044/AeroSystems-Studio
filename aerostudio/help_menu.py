"""Desktop help, installed versions and third-party notices."""

from importlib.metadata import PackageNotFoundError, version

from PySide6.QtCore import Qt, qVersion
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QMessageBox

from . import __version__
from .guides import Guides


def install_help_menu(window):
    help_menu = window.menuBar().addMenu("&Help")
    guides = help_menu.addAction("Workspace guide")
    guides.setShortcut(QKeySequence(Qt.Key_F1))
    guides.triggered.connect(window.open_guides)
    licences = help_menu.addAction("Licences and notices")
    licences.triggered.connect(lambda: Guides("Licences and notices", window).exec())
    help_menu.addSeparator()
    about = help_menu.addAction("About AeroSystems Studio")
    about.triggered.connect(lambda: _show_about(window))


def _show_about(window):
    try:
        flight_version = version("jsbsim")
    except PackageNotFoundError:
        flight_version = "version unavailable"
    box = QMessageBox(window)
    box.setWindowTitle("About AeroSystems Studio")
    box.setTextFormat(Qt.PlainText)
    box.setText(f"AeroSystems Studio {__version__}\nJSBSim {flight_version} · Qt {qVersion()}")
    box.setInformativeText("A desktop laboratory for aircraft systems, flight and mechanics.")
    box.exec()
