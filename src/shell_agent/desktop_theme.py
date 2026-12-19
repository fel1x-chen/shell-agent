"""Fluent-inspired colors and widget styles for the desktop window."""
from string import Template

from PySide6.QtGui import QColor, QPalette


LIGHT = {
    "canvas": "#f3f4f7", "wash": "#e9eff7", "sidebar": "#edf0f5", "surface": "#ffffff",
    "field": "#f8f9fb", "edge": "#d9dee7", "control_edge": "#aeb9c8",
    "text": "#172033", "muted": "#435268", "disabled": "#56657a",
    "hover": "#edf2f8", "pressed": "#e1e9f4", "selection": "#dcecff",
    "accent": "#005fb8", "accent_hover": "#004f9c", "accent_pressed": "#004383",
    "on_accent": "#ffffff", "thumb": "#8a98a9",
    "code": "#eaf2fb", "code_text": "#1f3956",
    "success": "#e0f3e9", "success_text": "#135839",
    "warning": "#fff2d7", "warning_text": "#6c470d",
    "error": "#fceceb", "error_text": "#8a2723",
}

DARK = {
    "canvas": "#1c1e23", "wash": "#202834", "sidebar": "#1f2229", "surface": "#252932",
    "field": "#1c2027", "edge": "#393f4b", "control_edge": "#677486",
    "text": "#f3f5f9", "muted": "#c7d1e0", "disabled": "#afbbcc",
    "hover": "#303745", "pressed": "#3a4353", "selection": "#293e56",
    "accent": "#69c9ff", "accent_hover": "#91d9ff", "accent_pressed": "#47b6ef",
    "on_accent": "#092336", "thumb": "#748398",
    "code": "#293646", "code_text": "#d9edff",
    "success": "#183b32", "success_text": "#a4ebcc",
    "warning": "#3d301d", "warning_text": "#ffd997",
    "error": "#442a2e", "error_text": "#ffc2be",
}

THEMES = {"light": LIGHT, "dark": DARK}

STYLE = Template("""
QWidget { color: $text; font-size: 15px; }
QTextBrowser, QPlainTextEdit, QLineEdit { font-size: 16px; }
QMainWindow, QStatusBar, QDialog { background: $canvas; }
QWidget#workspace {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 $wash, stop:0.68 $canvas);
}
QFrame#sidebar { background: $sidebar; border-right: 1px solid $edge; }
QLabel#brand { font-size: 22px; font-weight: 650; }
QLabel#title { font-size: 28px; font-weight: 650; }
QLabel#heading { font-size: 18px; font-weight: 650; }
QLabel#muted { color: $muted; }

QListWidget#sessions { background: transparent; border: none; outline: 0; }
QListWidget#sessions::item { padding: 9px; border-left: 3px solid transparent; border-radius: 6px; }
QListWidget#sessions::item:hover { background: $hover; }
QListWidget#sessions::item:selected { background: $selection; border-left-color: $accent; color: $text; }

QFrame#runPanel, QTabWidget::pane { background: $surface; border: 1px solid $edge; border-radius: 10px; }
QWidget#page, QScrollArea { background: $surface; border-radius: 8px; }
QTabBar::tab { color: $muted; padding: 10px 16px; margin: 0 3px 4px 0; border-radius: 6px; }
QTabBar::tab:hover { background: $hover; }
QTabBar::tab:selected {
    background: $selection; color: $text; font-weight: 600;
    border-bottom: 2px solid $accent;
}

QPushButton {
    background: $surface; border: 1px solid $edge; border-bottom-color: $control_edge;
    border-radius: 6px; padding: 6px 10px;
}
QPushButton:hover { background: $hover; }
QPushButton:pressed { background: $pressed; }
QPushButton:focus { border-color: $accent; }
QPushButton#primary { background: $accent; color: $on_accent; border-color: $accent; font-weight: 600; }
QPushButton#primary:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#primary:pressed { background: $accent_pressed; border-color: $accent_pressed; }
QPushButton#primary:focus { border: 1px solid $text; }
QPushButton:disabled, QPushButton#primary:disabled {
    background: $hover; color: $disabled; border-color: $edge;
}

QFrame#themePicker { background: $sidebar; border: 1px solid $edge; border-radius: 8px; }
QPushButton#themeChoice {
    background: transparent; border: 1px solid transparent; border-radius: 5px;
    color: $muted; padding: 5px 12px;
}
QPushButton#themeChoice:hover { background: $hover; color: $text; }
QPushButton#themeChoice:checked { background: $surface; color: $text; border-color: $edge; font-weight: 600; }
QPushButton#themeChoice:focus { border-color: $accent; }

QLineEdit, QPlainTextEdit, QTextBrowser, QTreeWidget, QComboBox {
    background: $field; border: 1px solid $edge; border-radius: 7px; padding: 8px;
    selection-background-color: $selection; selection-color: $text;
}
QLineEdit { border-bottom-color: $control_edge; }
QTextBrowser#guide { background: $surface; border: none; padding: 6px; }
QComboBox QLineEdit { border: none; background: transparent; padding: 0; }
QComboBox QAbstractItemView {
    background: $surface; color: $text; border: 1px solid $edge;
    selection-background-color: $selection; selection-color: $text;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextBrowser:focus { border-color: $accent; }
QLineEdit:disabled, QPlainTextEdit:disabled, QCheckBox:disabled { color: $disabled; }
QCheckBox { spacing: 7px; }
QCheckBox::indicator:unchecked { background: $field; border: 1px solid $muted; border-radius: 3px; width: 15px; height: 15px; }
QGroupBox#permissions {
    border: 1px solid $edge; border-radius: 7px; margin-top: 9px; padding: 7px 2px 2px;
}
QGroupBox#permissions::title { subcontrol-origin: margin; left: 9px; padding: 0 4px; color: $muted; }
QGroupBox#permissions::title:disabled { color: $disabled; }
QPushButton#permission {
    background: $field; border: 1px solid $edge; border-radius: 6px;
    padding: 6px 4px; font-size: 14px;
}
QPushButton#permission:hover { background: $hover; }
QPushButton#permission:checked {
    background: $selection; color: $text; border: 1px solid $accent; font-weight: 600;
}
QPushButton#permission:focus { border-color: $accent; }
QTreeWidget::item { padding: 6px 4px; }
QTreeWidget::item:hover { background: $hover; }
QTreeWidget::item:selected { background: $selection; color: $text; }
QHeaderView { background: $field; }
QHeaderView::section { background: $hover; border: none; padding: 7px; font-weight: 600; }

QLabel#reviewPermissions { background: $code; color: $code_text; border-radius: 7px; padding: 8px; }
QLabel#reviewPermissions[host="true"] { background: $warning; color: $warning_text; }
QLabel#runFailure { background: $error; color: $error_text; border-radius: 7px; padding: 8px; }

QMenu, QToolTip { background: $surface; color: $text; border: 1px solid $edge; padding: 4px; }
QMenu::item { padding: 7px 15px; border-radius: 5px; }
QMenu::item:selected { background: $selection; }
QMenu::item:disabled { color: $disabled; }
QMessageBox, QInputDialog { background: $surface; }
QDialogButtonBox { background: transparent; }

QScrollBar:vertical { background: $field; width: 9px; margin: 2px 1px; }
QScrollBar:horizontal { background: $field; height: 9px; margin: 1px 2px; }
QScrollBar::handle { background: $thumb; border: 1px solid $field; border-radius: 4px; }
QScrollBar::handle:vertical { min-height: 24px; }
QScrollBar::handle:horizontal { min-width: 24px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QSplitter::handle { background: transparent; width: 12px; }
""")


def widget_palette(colors):
    palette = QPalette()
    for role, token in {
        "Window": "canvas", "WindowText": "text", "Base": "field", "AlternateBase": "hover",
        "Text": "text", "Button": "surface", "ButtonText": "text", "Link": "accent",
        "ToolTipBase": "surface", "ToolTipText": "text", "PlaceholderText": "muted",
        "Light": "surface", "Midlight": "edge", "Mid": "control_edge", "Dark": "control_edge",
        "Shadow": "control_edge", "Accent": "accent", "Highlight": "selection", "HighlightedText": "text",
    }.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(colors[token]))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(colors["disabled"]))
    return palette
