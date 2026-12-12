"""Design tokens + global stylesheet (dark, Linear/Raycast-inspired, blue accent)."""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QFontDatabase

# surfaces
BG = "#0A0B0E"
SIDEBAR = "#0D0E12"
SURFACE = "#111318"
SURFACE_2 = "#16191F"
SURFACE_3 = "#1C2028"
BORDER = "#1F232B"
BORDER_STRONG = "#2B313C"

# text
TEXT = "#E7E9ED"
TEXT_DIM = "#9AA1AD"
TEXT_FAINT = "#646B77"

# accents
ACCENT = "#4C8DFF"
ACCENT_HOVER = "#6AA2FF"
ACCENT_PRESSED = "#3B79E6"
DANGER = "#EF4F5B"
DANGER_HOVER = "#FF6A74"
WARN = "#F5A623"
OK = "#2FCB84"
VIOLET = "#9B8CFF"

RADIUS = 14

FONT_UI_CANDIDATES = ("Segoe UI Variable Text", "Segoe UI Variable", "Inter", "Segoe UI")
FONT_MONO_CANDIDATES = ("Cascadia Mono", "Cascadia Code", "JetBrains Mono", "Consolas")

_ui_family = "Segoe UI"
_mono_family = "Consolas"


def qcolor(value: str, alpha: float = 1.0) -> QColor:
    c = QColor(value)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


def lerp_color(a: QColor, b: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
        round(a.alpha() + (b.alpha() - a.alpha()) * t),
    )


def init_fonts() -> None:
    global _ui_family, _mono_family
    families = set(QFontDatabase.families())
    _ui_family = next((f for f in FONT_UI_CANDIDATES if f in families), "Segoe UI")
    _mono_family = next((f for f in FONT_MONO_CANDIDATES if f in families), "Consolas")


def ui_font(size: float = 10.0, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    f = QFont(_ui_family)
    f.setPointSizeF(size)
    f.setWeight(weight)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


def mono_font(size: float = 10.0, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    f = QFont(_mono_family)
    f.setPointSizeF(size)
    f.setWeight(weight)
    f.setStyleHint(QFont.StyleHint.Monospace)
    return f


def ui_family() -> str:
    return _ui_family


def mono_family() -> str:
    return _mono_family


def stylesheet() -> str:
    return f"""
* {{ outline: none; }}
QWidget {{ color: {TEXT}; }}
QMainWindow, QDialog {{ background: {BG}; }}
QWidget#Root {{ background: {BG}; }}
QWidget#Sidebar {{ background: {SIDEBAR}; border-right: 1px solid {BORDER}; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QToolTip {{ background: {SURFACE_3}; color: {TEXT}; border: 1px solid {BORDER_STRONG};
           border-radius: 8px; padding: 6px 9px; }}

QFrame#Card {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: {RADIUS}px; }}
QFrame#CardFlat {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 10px; }}
QFrame#Divider {{ background: {BORDER}; border: none; max-height: 1px; min-height: 1px; }}

QLabel {{ background: transparent; }}
QLabel#H1 {{ font-size: 22px; font-weight: 600; }}
QLabel#H2 {{ font-size: 14px; font-weight: 600; }}
QLabel#Dim {{ color: {TEXT_DIM}; }}
QLabel#Faint {{ color: {TEXT_FAINT}; font-size: 12px; }}
QLabel#Eyebrow {{ color: {TEXT_FAINT}; font-size: 11px; font-weight: 600; letter-spacing: 1px; }}

QLineEdit, QPlainTextEdit, QKeySequenceEdit > QLineEdit {{
    background: {SURFACE_2}; border: 1px solid {BORDER_STRONG}; border-radius: 9px;
    padding: 7px 10px; selection-background-color: {ACCENT}; selection-color: white; }}
QLineEdit:focus, QPlainTextEdit:focus {{ border: 1px solid {ACCENT}; }}
QLineEdit:disabled {{ color: {TEXT_FAINT}; }}
QPlainTextEdit {{ padding: 8px 10px; }}
QSpinBox, QDoubleSpinBox {{ background: transparent; border: none; padding: 0 4px;
    selection-background-color: {ACCENT}; }}

QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {BORDER_STRONG}; border-radius: 4px; min-height: 32px; margin: 0 2px; }}
QScrollBar::handle:vertical:hover {{ background: #3B4352; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {BORDER_STRONG}; border-radius: 4px; min-width: 32px; margin: 2px 0; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QListView {{ background: transparent; border: none; }}
QListView::item {{ border: none; }}

QTableView {{ background: transparent; border: none; gridline-color: transparent;
    selection-background-color: transparent; alternate-background-color: transparent; }}
QTableView::item {{ padding: 0 12px; border: none; border-bottom: 1px solid {BORDER}; }}
QTableView::item:selected {{ background: rgba(76,141,255,0.14); color: {TEXT}; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{ background: transparent; color: {TEXT_FAINT}; border: none;
    border-bottom: 1px solid {BORDER}; padding: 8px 12px; font-size: 11px; font-weight: 600; }}
QTableCornerButton::section {{ background: transparent; border: none; }}

QMenu {{ background: {SURFACE_2}; border: 1px solid {BORDER_STRONG}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 7px 26px 7px 14px; border-radius: 7px; }}
QMenu::item:selected {{ background: rgba(76,141,255,0.18); }}
QMenu::item:disabled {{ color: {TEXT_FAINT}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 5px 8px; }}

QProgressBar {{ background: {SURFACE_3}; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}

QSlider::groove:horizontal {{ height: 4px; background: {SURFACE_3}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: #FFFFFF; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QSlider::handle:horizontal:hover {{ background: #DCE8FF; }}

QPushButton#Chip {{ background: {SURFACE_2}; border: 1px solid {BORDER}; color: {TEXT_DIM};
    border-radius: 13px; padding: 4px 12px; font-size: 12px; }}
QPushButton#Chip:hover {{ border-color: {BORDER_STRONG}; color: {TEXT}; }}
QPushButton#Chip:checked {{ background: rgba(76,141,255,0.16); border-color: rgba(76,141,255,0.55); color: #BFD6FF; }}

QPushButton#Link {{ background: transparent; border: none; color: {ACCENT}; padding: 2px 4px; }}
QPushButton#Link:hover {{ color: {ACCENT_HOVER}; text-decoration: underline; }}

QCheckBox {{ spacing: 10px; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 5px; border: 1px solid {BORDER_STRONG};
    background: {SURFACE_2}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}

QKeySequenceEdit {{ background: transparent; }}
"""
