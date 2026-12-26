"""Design tokens, QSS and embedded SVG icons for the Studio UI."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

COLORS = {
    "bg": "#16191e",
    "surface": "#20242c",
    "surface_alt": "#292f39",
    "surface_high": "#323946",
    "border": "#3b4351",
    "text": "#ece7df",
    "muted": "#9aa3b2",
    "accent": "#e8a33d",
    "accent_dark": "#a86f1f",
    "danger": "#e06c65",
    "warning": "#e0b24d",
    "success": "#6fbf8f",
    "music": "#e8a33d",
    "narration": "#4fb3a5",
    "ambient": "#86a873",
    "sfx": "#e07863",
    "stem": "#7f8da3",
    "other": "#7f8da3",
}

ROLE_COLORS = {
    "music": COLORS["music"],
    "narration": COLORS["narration"],
    "ambient": COLORS["ambient"],
    "sfx": COLORS["sfx"],
    "stem": COLORS["stem"],
    "other": COLORS["other"],
}

LICENCE_COLORS = {
    "allowed": COLORS["success"],
    "conditional": COLORS["warning"],
    "not_allowed": COLORS["danger"],
    "unknown": COLORS["warning"],
    "unresolved": COLORS["danger"],
}

_SVG_BODIES = {
    "play": '<path d="M5 3 L13 8 L5 13 Z" fill="{color}"/>',
    "stop": '<rect x="4" y="4" width="8" height="8" rx="1" fill="{color}"/>',
    "add": '<path d="M8 3 V13 M3 8 H13" stroke="{color}" stroke-width="1.8" fill="none"/>',
    "remove": '<path d="M3 8 H13" stroke="{color}" stroke-width="1.8" fill="none"/>',
    "open": '<path d="M2 5 H7 L9 3 H14 V6 H4 L2 13 Z" fill="{color}"/>',
    "save": '<path d="M3 2 H11 L14 5 V14 H3 Z M5 2 V6 H11 V2 M5 14 V9 H11 V14" fill="{color}"/>',
    "import": '<path d="M8 2 V10 M5 7 L8 10 L11 7 M3 12 V14 H13 V12" stroke="{color}" stroke-width="1.6" fill="none"/>',
    "undo": '<path d="M5 5 H10 A3 3 0 0 1 10 11 H4 M5 5 L7 3 M5 5 L7 7" stroke="{color}" stroke-width="1.6" fill="none"/>',
    "redo": '<path d="M11 5 H6 A3 3 0 0 0 6 11 H12 M11 5 L9 3 M11 5 L9 7" stroke="{color}" stroke-width="1.6" fill="none"/>',
    "zoom_in": '<circle cx="7" cy="7" r="4" stroke="{color}" stroke-width="1.5" fill="none"/><path d="M10 10 L14 14 M5 7 H9 M7 5 V9" stroke="{color}" stroke-width="1.5"/>',
    "zoom_out": '<circle cx="7" cy="7" r="4" stroke="{color}" stroke-width="1.5" fill="none"/><path d="M10 10 L14 14 M5 7 H9" stroke="{color}" stroke-width="1.5"/>',
    "library": '<path d="M3 3 H6 V13 H3 Z M7 3 H10 V13 H7 Z M11 4 L14 5 L12 13 L11 13 Z" fill="{color}"/>',
    "track": '<path d="M2 4 H14 M2 8 H14 M2 12 H14" stroke="{color}" stroke-width="1.4" fill="none"/>',
    "app": '<rect x="1" y="1" width="14" height="14" rx="3" fill="#20242c"/><path d="M4 11 V5 L8 9 L12 5 V11" stroke="#e8a33d" stroke-width="1.8" fill="none"/>',
}


def make_icon(name: str, color: str | None = None, size: int = 16) -> QIcon:
    """Render a small embedded SVG into a QIcon (no external assets/fonts)."""
    body = _SVG_BODIES.get(name, _SVG_BODIES["app"])
    body = body.format(color=color or COLORS["text"])
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" '
        f'viewBox="0 0 16 16">{body}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    if not renderer.isValid():
        return QIcon()
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return QIcon(pixmap)


def app_icon() -> QIcon:
    icon = make_icon("app", size=64)
    return icon


def stylesheet() -> str:
    c = COLORS
    return f"""
    QMainWindow, QWidget {{
        background-color: {c['bg']};
        color: {c['text']};
        font-family: "Segoe UI", "Noto Sans", sans-serif;
        font-size: 10pt;
    }}
    QMenuBar {{ background-color: {c['surface']}; color: {c['text']}; border-bottom: 1px solid {c['border']}; }}
    QMenuBar::item:selected {{ background-color: {c['surface_high']}; }}
    QMenu {{ background-color: {c['surface']}; color: {c['text']}; border: 1px solid {c['border']}; padding: 4px; }}
    QMenu::item:selected {{ background-color: {c['surface_high']}; }}
    QToolBar {{ background-color: {c['surface']}; border: none; border-bottom: 1px solid {c['border']}; spacing: 6px; padding: 4px; }}
    QToolButton, QPushButton {{
        background-color: {c['surface_alt']};
        color: {c['text']};
        border: 1px solid {c['border']};
        border-radius: 5px;
        padding: 5px 10px;
    }}
    QToolButton:hover, QPushButton:hover {{ background-color: {c['surface_high']}; border-color: {c['accent_dark']}; }}
    QToolButton:disabled, QPushButton:disabled {{ color: {c['muted']}; background-color: {c['surface']}; border-color: {c['surface_alt']}; }}
    QToolButton:checked, QPushButton:checked {{ background-color: {c['accent_dark']}; border-color: {c['accent']}; }}
    QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
        background-color: {c['bg']};
        color: {c['text']};
        border: 1px solid {c['border']};
        border-radius: 4px;
        padding: 4px 6px;
        selection-background-color: {c['accent_dark']};
    }}
    QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {c['accent']}; }}
    QLineEdit:read-only {{ color: {c['muted']}; background-color: {c['surface']}; }}
    QComboBox QAbstractItemView {{ background-color: {c['surface']}; color: {c['text']}; border: 1px solid {c['border']}; }}
    QListWidget, QScrollArea, QFrame#Panel {{ background-color: {c['surface']}; border: 1px solid {c['border']}; border-radius: 6px; }}
    QListWidget::item {{ padding: 6px; border-bottom: 1px solid {c['surface_alt']}; }}
    QListWidget::item:selected {{ background-color: {c['surface_high']}; border-left: 3px solid {c['accent']}; }}
    QScrollBar:horizontal, QScrollBar:vertical {{ background: {c['bg']}; width: 13px; height: 13px; margin: 0; }}
    QScrollBar::handle:horizontal, QScrollBar::handle:vertical {{ background: {c['surface_high']}; border-radius: 5px; min-width: 24px; min-height: 24px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QLabel#SectionHeading {{ font-size: 11pt; font-weight: 600; color: {c['text']}; padding-top: 6px; }}
    QLabel#Muted, QLabel#HelperText {{ color: {c['muted']}; font-size: 9pt; }}
    QLabel#AccentBadge {{ color: {c['accent']}; font-weight: 600; }}
    QLabel#DangerBadge {{ color: {c['danger']}; font-weight: 600; }}
    QLabel#StatusBar {{ background-color: {c['surface']}; color: {c['muted']}; border-top: 1px solid {c['border']}; padding: 4px 8px; }}
    QGroupBox {{ border: 1px solid {c['border']}; border-radius: 5px; margin-top: 10px; padding-top: 10px; }}
    QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px; color: {c['muted']}; }}
    QSplitter::handle {{ background-color: {c['border']}; width: 1px; height: 1px; }}
    QCheckBox {{ spacing: 6px; }}
    """
