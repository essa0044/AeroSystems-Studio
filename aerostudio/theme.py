import html

from PySide6.QtCore import Qt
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


def apply_theme(app: QApplication):
    app.setStyle("Fusion")
    palette = QPalette()
    for role, color in [(QPalette.Window, "#eff3f5"), (QPalette.Base, "#ffffff"),
                        (QPalette.AlternateBase, "#f3f6f7"), (QPalette.Text, "#172d37"),
                        (QPalette.WindowText, "#172d37"), (QPalette.ButtonText, "#172d37"),
                        (QPalette.Button, "#ffffff"), (QPalette.Highlight, "#127267"),
                        (QPalette.HighlightedText, "#ffffff"), (QPalette.ToolTipBase, "#ffffff"),
                        (QPalette.ToolTipText, "#152d38")]:
        palette.setColor(role, QColor(color))
    app.setPalette(palette)
    app.setFont(ui_font())
    app.setStyleSheet("""
        QMainWindow, QStackedWidget {background: #eff3f5;}
        QWidget {color: #172e38;}
        QFrame#rail {background: #102a36;}
        QFrame#card {background: #ffffff; border: 1px solid #d5e0e2; border-radius: 9px;}
        QLabel[role="brand"] {color: #ffffff; font-size: 19px; font-weight: 700;}
        QLabel[role="railText"] {color: #acc3ca; font-size: 12px;}
        QLabel[role="railGroup"] {color: #8fb1b9; font-size: 11px; font-weight: 700;}
        QLabel[role="title"] {font-size: 26px; font-weight: 700;}
        QLabel[role="section"] {font-size: 16px; font-weight: 650;}
        QLabel[role="metric"] {font-size: 23px; font-weight: 650; color:#123e44;}
        QLabel[role="muted"] {color: #506975; font-size: 12px;}
        QLabel[role="eyebrow"] {color: #21756c; font-size: 11px; font-weight: 700;}
        QPushButton {background: #ffffff; border: 1px solid #bdcdd0; border-radius: 5px;
                     padding: 6px 12px; font-weight: 550;}
        QPushButton:hover {background:#e8f3f1; border-color:#81a9a5;}
        QPushButton:pressed {background:#c9e6df;}
        QPushButton[role="primary"] {background:#11675e; color:white; border-color:#11675e;}
        QPushButton[role="primary"]:hover {background:#0b584e;}
        QPushButton[role="nav"] {text-align:left; color:#c6d8dd; border:0;
                     padding:10px 12px; background:transparent;}
        QPushButton[role="nav"]:hover {background:#1b3c48;}
        QPushButton[role="nav"]:checked {color:white; background:#24514f;}
        QPushButton:disabled {background:#e8edef; color:#89999e; border-color:#d6dfe1;}
        QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox {background:white;
                     border:1px solid #beccd1; border-radius:4px; padding:4px;}
        QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus, QSpinBox:focus {border-color:#168376;}
        QListWidget, QTableWidget {background:white; border:1px solid #d8e1e4;
                     border-radius:4px; gridline-color:#e0e8e9; outline:0;}
        QListWidget::item {padding:5px;}
        QListWidget::item:selected, QTableWidget::item:selected {color:#143f3c; background:#d5ede7;}
        QHeaderView::section {background:#edf3f3; color:#49616a; border:0;
                             border-bottom:1px solid #d6e1e3; padding:6px; font-size:12px;}
        QStatusBar {color:#48636b; background:#e4edee;}
        QSplitter::handle {background:transparent;}
    """)
