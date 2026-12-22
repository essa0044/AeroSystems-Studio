import html
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QDir, Qt
from PySide6.QtGui import QFont, QColor, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton, QFrame, QVBoxLayout


# Inter is the design font but is not bundled. A missing family silently falls back to whatever
# Qt matches first (Tahoma on Windows, a symbol font offscreen), so use the first installed one.
UI_FONTS = ("Inter", "Segoe UI", "Helvetica Neue", "Cantarell", "Noto Sans", "DejaVu Sans", "Arial")


def ui_font(size=10):
    installed = set(QFontDatabase.families())
    for family in UI_FONTS:
        if family in installed:
            return QFont(family, size)
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont)
    font.setPointSize(size)
    return font


def sized_font(base, points):
    """A copy of a widget's font at another point size, so painted text follows the interface font."""
    font = QFont(base)
    font.setPointSizeF(points)
    return font


def signed(value, digits=1):
    """Signed readout that never shows a negative zero."""
    value = round(value, digits) or 0.0
    return f"{value:+.{digits}f}"


def bearing(degrees, pad=False):
    """Compass reading in [0, 360) after rounding, so 359.96° reads 0.0°."""
    value = round(degrees % 360, 1) % 360 or 0.0
    return f"{value:05.1f}" if pad else f"{value:.1f}"


@dataclass(frozen=True)
class ChartStyle:
    """Colours around a chart's data: surface, grid, plot frame and zero line, tick labels, axis titles, cursor."""

    background: str
    grid: str
    frame: str
    ink: str
    title: str
    cursor: str


# Every chart uses the light style (review finding SHELL-09), except the survey error chart: its lines are the
# survey map's strategy colours, chosen for the dark map, and three of them fall below 3:1 on white.
CHART = ChartStyle("#ffffff", "#dce6e8", "#9fb1b8", "#46616a", "#172d37", "#46616a")
CHART_DARK = ChartStyle("#122430", "#29414d", "#5d7682", "#c4d2da", "#c4d2da", "#d2dfe5")
# Series colours on the light style, named as the chart captions describe them; each reaches 3:1 on white.
CHART_TEAL = "#087b73"  # the current run or selected case
CHART_AMBER = "#bc6b29"  # a baseline, previous run or measurement
CHART_GREY = "#7d949f"  # other cases and a second measured run
CHART_LIMIT = "#c85a6e"  # dashed limit lines
CHART_SHADE = (236, 120, 92, 60)  # translucent coral over ranges the data cannot support


def plain_tooltip(text):
    """Tooltip markup that shows text exactly as written, so names from files are never read as markup."""
    return "<p style='white-space:pre'>" + html.escape(text).replace("\n", "<br>") + "</p>"


def warn(parent, title, text):
    """Show a warning with its text exactly as written, never interpreted as markup."""
    box = QMessageBox(QMessageBox.Icon.Warning, title, text, QMessageBox.StandardButton.Ok, parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    return box.exec()


def label(text="", role=""):
    widget = QLabel(text)
    widget.setProperty("role", role)
    return widget


def caption(text, control):
    """A field caption that names its control for screen readers (review finding SHELL-05)."""
    widget = label(text, "muted")
    widget.setBuddy(control)
    return widget


def button(text, callback, role=""):
    widget = QPushButton(text)
    widget.setProperty("role", role)
    widget.clicked.connect(callback)
    return widget


def card():
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 13, 16, 14)
    layout.setSpacing(9)
    return frame, layout


ASSETS = Path(__file__).with_name(
    "assets"
)  # spin-box arrows and the checkbox tick, found as "aerostudio:<name>"

# Every role is set in every colour group, so nothing is taken from the operating system's colour scheme
# (review finding SHELL-06): under Windows dark mode the old partial palette kept pale cyan links on white.
# Link and placeholder text reach 6.4:1 and 4.8:1 on white.
PALETTE = {
    QPalette.Window: "#eff3f5",
    QPalette.WindowText: "#172d37",
    QPalette.Base: "#ffffff",
    QPalette.AlternateBase: "#f3f6f7",
    QPalette.Text: "#172d37",
    QPalette.PlaceholderText: "#62767e",
    QPalette.Button: "#ffffff",
    QPalette.ButtonText: "#172d37",
    QPalette.BrightText: "#ffffff",
    QPalette.Highlight: "#127267",
    QPalette.HighlightedText: "#ffffff",
    QPalette.Accent: "#127267",
    QPalette.Link: "#0f6b62",
    QPalette.LinkVisited: "#5a4a86",
    QPalette.ToolTipBase: "#ffffff",
    QPalette.ToolTipText: "#152d38",
    QPalette.Light: "#ffffff",
    QPalette.Midlight: "#e4ebed",
    QPalette.Mid: "#b3c2c7",
    QPalette.Dark: "#7f949b",
    QPalette.Shadow: "#3f5359",
}
# Disabled controls get muted text and a tinted field (SHELL-03). QPalette.setColor without a colour group
# used to copy the enabled colours into the Disabled group, so disabled inputs looked editable.
DISABLED = {
    QPalette.WindowText: "#8a9ba1",
    QPalette.Text: "#8a9ba1",
    QPalette.ButtonText: "#8a9ba1",
    QPalette.PlaceholderText: "#a9b6ba",
    QPalette.Base: "#f1f4f5",
    QPalette.Button: "#eef2f3",
    QPalette.Highlight: "#9db8b4",
    QPalette.Link: "#8a9ba1",
    QPalette.LinkVisited: "#8a9ba1",
}


def theme_palette():
    palette = QPalette()
    for group in (QPalette.Active, QPalette.Inactive, QPalette.Disabled):
        for role, color in PALETTE.items():
            palette.setColor(
                group,
                role,
                QColor(DISABLED.get(role, color) if group == QPalette.Disabled else color),
            )
    return palette


def apply_theme(app: QApplication):
    app.setStyle("Fusion")
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)  # until Studio has a dark theme
    app.setPalette(theme_palette())
    app.setFont(ui_font())
    QDir.setSearchPaths("aerostudio", [str(ASSETS)])
    app.setStyleSheet("""
        QMainWindow, QStackedWidget {background: #eff3f5;}
        QWidget {color: #172e38;}
        QFrame#rail {background: #102a36;}
        QFrame#card {background: #ffffff; border: 1px solid #d5e0e2; border-radius: 9px;}
        QLabel[role="brand"] {color: #ffffff; font-size: 19px; font-weight: 700;}
        QLabel[role="railText"] {color: #acc3ca; font-size: 12px;}
        QLabel[role="title"] {font-size: 26px; font-weight: 700;}
        QLabel[role="section"] {font-size: 16px; font-weight: 650;}
        QLabel[role="metric"] {font-size: 23px; font-weight: 650; color:#123e44;}
        QLabel[role="muted"] {color: #506975; font-size: 12px;}
        QLabel[role="eyebrow"] {color: #21756c; font-size: 11px; font-weight: 700;}
        QLabel[role="step"] {background:#e4f3ef; color:#123e44; border-radius:12px; padding:4px 12px;
                     font-weight:600;}
        QLabel[role="notice"] {background:#e2edf0; color:#2b4650; border-radius:5px; padding:7px 10px;}
        QLabel[role="warning"] {background:#fdf2e3; color:#6b3a10; border-radius:5px; padding:7px 10px;}
        QPushButton {background: #ffffff; border: 1px solid #bdcdd0; border-radius: 5px;
                     padding: 6px 12px; font-weight: 550;}
        QPushButton:hover {background:#e8f3f1; border-color:#81a9a5;}
        QPushButton:pressed {background:#c9e6df;}
        QPushButton[role="primary"] {background:#11675e; color:white; border-color:#11675e;}
        QPushButton[role="primary"]:hover {background:#0b584e;}
        QPushButton[role="nav"] {text-align:left; color:#c6d8dd; border:0;
                     padding:6px 12px; background:transparent;}
        QPushButton[role="nav"]:hover, QPushButton[role="group"]:hover {background:#1b3c48;}
        QPushButton[role="nav"]:checked {color:white; background:#24514f;}
        QPushButton[role="nav"][nested="true"] {padding-left:28px; font-weight:400;}
        QPushButton[role="group"] {text-align:left; color:#c6d8dd; border:0; font-weight:600;
                     padding:7px 8px; background:transparent;}
        QPushButton[role="group"][current="true"] {color:white;}
        QPushButton:focus {border:2px solid #168376; padding:5px 11px;}
        QPushButton[role="primary"]:focus {border-color:#052a26;}
        QPushButton[role="nav"]:focus {border:1px solid #7fd8c9; padding:5px 11px;}
        QPushButton[role="nav"][nested="true"]:focus {padding-left:27px;}
        QPushButton[role="group"]:focus {border:1px solid #7fd8c9; padding:6px 7px;}
        QToolButton[role="disclosure"] {border:1px solid transparent; border-radius:5px; background:transparent;
                     color:#1d5a55; font-weight:600; padding:4px 8px 4px 0;}
        QToolButton[role="disclosure"]:hover {background:#e8f3f1;}
        QToolButton[role="disclosure"]:focus {border-color:#168376;}
        QToolButton[role="disclosure"]:disabled {color:#89999e;}
        QTabBar::tab {background:transparent; color:#506975; border:0; border-bottom:3px solid transparent;
                     padding:7px 4px; margin-right:20px; font-weight:600;}
        QTabBar::tab:hover {color:#11675e;}
        QTabBar::tab:selected {color:#123e44; border-bottom-color:#11675e;}
        QTabBar::tab:focus {color:#0b584e; border-bottom-color:#168376; text-decoration:underline;}
        QPushButton:disabled {background:#e8edef; color:#89999e; border-color:#d6dfe1;}
        QLineEdit, QComboBox, QAbstractSpinBox {background:white;
                     border:1px solid #7f949b; border-radius:4px; padding:4px;}
        QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus {border-color:#168376;}
        QComboBox {padding-right:24px;}
        QComboBox::drop-down {subcontrol-origin:padding; subcontrol-position:top right; width:21px;
                     background:#f1f5f6; border-left:1px solid #c9d4d7;
                     border-top-right-radius:3px; border-bottom-right-radius:3px;}
        QComboBox::drop-down:hover {background:#dfeceb;}
        QComboBox::down-arrow {image:url(aerostudio:arrow-down.svg); width:9px; height:9px;}
        QComboBox::down-arrow:disabled {image:url(aerostudio:arrow-down-disabled.svg);}
        QAbstractSpinBox {padding-right:22px;}
        QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {subcontrol-origin:padding; width:19px;
                     background:#f1f5f6; border-left:1px solid #c9d4d7;}
        QAbstractSpinBox::up-button {subcontrol-position:top right; border-top-right-radius:3px;}
        QAbstractSpinBox::down-button {subcontrol-position:bottom right; border-bottom-right-radius:3px;
                     border-top:1px solid #dbe3e5;}
        QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {background:#dfeceb;}
        QAbstractSpinBox::up-button:pressed, QAbstractSpinBox::down-button:pressed {background:#c9e6df;}
        QAbstractSpinBox::up-arrow {image:url(aerostudio:arrow-up.svg); width:9px; height:9px;}
        QAbstractSpinBox::down-arrow {image:url(aerostudio:arrow-down.svg); width:9px; height:9px;}
        QAbstractSpinBox::up-arrow:disabled, QAbstractSpinBox::up-arrow:off {image:url(aerostudio:arrow-up-disabled.svg);}
        QAbstractSpinBox::down-arrow:disabled, QAbstractSpinBox::down-arrow:off {image:url(aerostudio:arrow-down-disabled.svg);}
        QCheckBox::indicator {width:14px; height:14px; border:1px solid #6d838b; border-radius:3px; background:white;}
        QCheckBox::indicator:hover {border-color:#168376;}
        QCheckBox::indicator:checked {background:#127267; border-color:#127267; image:url(aerostudio:check.svg);}
        QListWidget, QTableView {background:white; border:1px solid #d8e1e4;
                     border-radius:4px; gridline-color:#e0e8e9; outline:0;}
        QListWidget:focus, QTableView:focus {border-color:#168376;}
        QListWidget::item {padding:5px;}
        QListWidget::item:selected, QTableView::item:selected {color:#143f3c; background:#d5ede7;}
        QHeaderView::section {background:#edf3f3; color:#49616a; border:0;
                             border-bottom:1px solid #d6e1e3; padding:6px; font-size:12px;}
        QTableCornerButton::section {background:#edf3f3; border:0; border-bottom:1px solid #d6e1e3;}
        QStatusBar {color:#48636b; background:#e4edee;}
        QSplitter::handle {background:transparent;}
        QWidget:disabled {color:#8a9ba1;}
        QLineEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled {background:#f1f4f5; border-color:#ccd6d9;}
        QAbstractSpinBox::up-button:disabled, QAbstractSpinBox::down-button:disabled,
        QComboBox::drop-down:disabled {background:#eef2f3;}
        QCheckBox::indicator:disabled {background:#f1f4f5; border-color:#c3cdd0;}
        QCheckBox::indicator:checked:disabled {background:#9db8b4; border-color:#9db8b4;}
    """)
