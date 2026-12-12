"""Reusable, custom-painted widgets: buttons, toggles, graphs, toasts, ..."""

from __future__ import annotations

import math
from typing import Callable, Optional, Sequence

from PySide6.QtCore import (QEasingCurve, QEvent, QPointF, QPropertyAnimation, QRectF, QSize, Qt, QTimer,
                            QVariantAnimation, Signal)
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QBrush,
                           QRadialGradient)
from PySide6.QtWidgets import (QAbstractButton, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel,
                               QSpinBox, QDoubleSpinBox, QStackedWidget, QVBoxLayout, QWidget, QSizePolicy)

from ui import theme
from ui.icons import draw_icon
from ui.theme import lerp_color, qcolor


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def make_label(text: str = "", name: str = "", wrap: bool = False, parent: QWidget | None = None) -> QLabel:
    lab = QLabel(text, parent)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


class Card(QFrame):
    """Rounded, bordered surface."""

    def __init__(self, parent: QWidget | None = None, flat: bool = False):
        super().__init__(parent)
        self.setObjectName("CardFlat" if flat else "Card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)


def divider(parent: QWidget | None = None) -> QFrame:
    d = QFrame(parent)
    d.setObjectName("Divider")
    d.setFixedHeight(1)
    return d


# ---------------------------------------------------------------------------
# buttons
# ---------------------------------------------------------------------------

class HoverButton(QAbstractButton):
    """Button with an eased hover value in [0, 1] (``self._hover``)."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._hover = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_hover_value)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def _on_hover_value(self, v) -> None:
        self._hover = float(v)
        self.update()

    def _animate_to(self, target: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(target)
        self._anim.start()

    def enterEvent(self, e) -> None:  # noqa: N802
        if self.isEnabled():
            self._animate_to(1.0)
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:  # noqa: N802
        self._animate_to(0.0)
        super().leaveEvent(e)

    def changeEvent(self, e) -> None:  # noqa: N802
        if e.type() == QEvent.Type.EnabledChange and not self.isEnabled():
            self._anim.stop()
            self._hover = 0.0
        super().changeEvent(e)


_KINDS = {
    # kind: (bg, bg_hover, fg, border, border_hover)
    "primary": (theme.ACCENT, theme.ACCENT_HOVER, "#FFFFFF", None, None),
    "record": (theme.DANGER, theme.DANGER_HOVER, "#FFFFFF", None, None),
    "ghost": (theme.SURFACE_2, theme.SURFACE_3, theme.TEXT, theme.BORDER_STRONG, "#3A4251"),
    "subtle": ("#00000000", theme.SURFACE_2, theme.TEXT_DIM, None, None),
    "danger": (theme.SURFACE_2, "#2A1A1D", theme.DANGER, "#4A2A2F", "#7A3A41"),
    "emergency": ("#2A1519", "#3A1B20", "#FF7C86", "#7A2B33", theme.DANGER),
}


class ActionButton(HoverButton):
    """Rounded button with icon + label. Variants: primary, record, ghost, subtle, danger, emergency."""

    def __init__(self, text: str = "", icon_name: str = "", kind: str = "ghost", size: str = "md",
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._text = text
        self._icon = icon_name
        self._kind = kind
        self._size = size
        self._pulse = 0.0
        self._pulse_anim: Optional[QVariantAnimation] = None
        self._margin = 0
        self.setText(text)
        self._apply_metrics()

    # -- configuration ------------------------------------------------------
    def _apply_metrics(self) -> None:
        h = {"sm": 32, "md": 40, "lg": 52, "xl": 64}.get(self._size, 40)
        self._h = h
        self.setMinimumHeight(h + 2 * self._margin)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.updateGeometry()

    def set_kind(self, kind: str) -> None:
        self._kind = kind
        self.update()

    def set_label(self, text: str, icon_name: str | None = None) -> None:
        self._text = text
        self.setText(text)
        if icon_name is not None:
            self._icon = icon_name
        self.updateGeometry()
        self.update()

    def set_pulsing(self, on: bool) -> None:
        if on and self._pulse_anim is None:
            self._margin = 7
            self._apply_metrics()
            a = QVariantAnimation(self)
            a.setDuration(1500)
            a.setStartValue(0.0)
            a.setEndValue(1.0)
            a.setLoopCount(-1)
            a.setEasingCurve(QEasingCurve.Type.OutQuad)
            a.valueChanged.connect(self._on_pulse)
            a.start()
            self._pulse_anim = a
        elif not on and self._pulse_anim is not None:
            self._pulse_anim.stop()
            self._pulse_anim.deleteLater()
            self._pulse_anim = None
            self._pulse = 0.0
            self._margin = 0
            self._apply_metrics()
            self.update()

    def _on_pulse(self, v) -> None:
        self._pulse = float(v)
        self.update()

    # -- geometry -----------------------------------------------------------
    def sizeHint(self) -> QSize:  # noqa: N802
        fm = QFontMetrics(self._font())
        w = fm.horizontalAdvance(self._text) + 36 + (26 if self._icon else 0)
        if self._size == "xl":
            w += 30
        return QSize(max(w, 96) + 2 * self._margin, self._h + 2 * self._margin)

    def _font(self):
        size = {"sm": 9.5, "md": 10, "lg": 10.5, "xl": 12}.get(self._size, 10)
        f = theme.ui_font(size, QFont.Weight.DemiBold)
        if self._size in ("lg", "xl"):
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.8)
        return f

    # -- painting ------------------------------------------------------------
    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bg, bg_h, fg, border, border_h = _KINDS.get(self._kind, _KINDS["ghost"])
        enabled = self.isEnabled()
        m = self._margin
        body = QRectF(self.rect()).adjusted(m + 0.5, m + 0.5, -m - 0.5, -m - 0.5)
        radius = 12 if self._size in ("lg", "xl") else 10

        if self._pulse_anim is not None:
            t = self._pulse
            ring = QRectF(body).adjusted(-m * t, -m * t, m * t, m * t)
            c = qcolor(theme.DANGER, 0.55 * (1.0 - t))
            p.setPen(QPen(c, 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(ring, radius + m * t, radius + m * t)

        fill = lerp_color(QColor(bg), QColor(bg_h), self._hover)
        if self.isDown() and enabled:
            fill = fill.darker(112)
        p.setOpacity(1.0 if enabled else 0.38)
        if self._kind == "record":
            g = QLinearGradient(body.topLeft(), body.bottomLeft())
            g.setColorAt(0, fill.lighter(108))
            g.setColorAt(1, fill.darker(108))
            p.setBrush(QBrush(g))
        else:
            p.setBrush(fill)
        if border:
            p.setPen(QPen(lerp_color(QColor(border), QColor(border_h or border), self._hover), 1))
        else:
            p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(body, radius, radius)

        # content
        fm = QFontMetrics(self._font())
        icon_w = 18 if self._icon else 0
        gap = 8 if (self._icon and self._text) else 0
        text_w = fm.horizontalAdvance(self._text) if self._text else 0
        total = icon_w + gap + text_w
        x = body.center().x() - total / 2
        cy = body.center().y()
        col = QColor(fg)
        if self._kind == "subtle":
            col = lerp_color(QColor(theme.TEXT_DIM), QColor(theme.TEXT), self._hover)
        if self.hasFocus():
            p.setPen(QPen(qcolor(theme.ACCENT, 0.8), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(body.adjusted(-2, -2, 2, 2), radius + 2, radius + 2)
        if self._icon:
            draw_icon(p, self._icon, QRectF(x, cy - icon_w / 2, icon_w, icon_w), col)
            x += icon_w + gap
        if self._text:
            p.setFont(self._font())
            p.setPen(col)
            p.drawText(QRectF(x, body.top(), text_w + 2, body.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._text)


class IconButton(HoverButton):
    """Square, icon-only button."""

    def __init__(self, icon_name: str, tooltip: str = "", size: int = 32, color: str = theme.TEXT_DIM,
                 hover_color: str = theme.TEXT, parent: QWidget | None = None):
        super().__init__(parent)
        self._icon, self._color, self._hover_color = icon_name, color, hover_color
        self.setFixedSize(size, size)
        self.setToolTip(tooltip)

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qcolor(theme.SURFACE_3, self._hover if self.isEnabled() else 0))
        p.drawRoundedRect(QRectF(self.rect()), 8, 8)
        p.setOpacity(1.0 if self.isEnabled() else 0.35)
        col = lerp_color(QColor(self._color), QColor(self._hover_color), self._hover)
        s = self.width() * 0.56
        draw_icon(p, self._icon, QRectF((self.width() - s) / 2, (self.height() - s) / 2, s, s), col)


class NavButton(HoverButton):
    """Sidebar navigation entry."""

    def __init__(self, icon_name: str, text: str, parent: QWidget | None = None):
        super().__init__(parent)
        self._icon, self._text = icon_name, text
        self.setCheckable(True)
        self.setFixedHeight(40)
        self.setMinimumWidth(170)
        self._sel = 0.0
        self._sel_anim = QVariantAnimation(self)
        self._sel_anim.setDuration(180)
        self._sel_anim.valueChanged.connect(self._on_sel)
        self.toggled.connect(self._on_toggled)

    def _on_sel(self, v) -> None:
        self._sel = float(v)
        self.update()

    def _on_toggled(self, on: bool) -> None:
        self._sel_anim.stop()
        self._sel_anim.setStartValue(self._sel)
        self._sel_anim.setEndValue(1.0 if on else 0.0)
        self._sel_anim.start()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0, 0, 0, 0)
        bg = qcolor(theme.ACCENT, 0.14 * self._sel) if self._sel > 0.01 else qcolor(theme.SURFACE_3, 0.7 * self._hover)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(r, 9, 9)
        if self._sel > 0.01:
            p.setBrush(qcolor(theme.ACCENT, self._sel))
            p.drawRoundedRect(QRectF(0, 10, 3, r.height() - 20), 1.5, 1.5)
        col = lerp_color(lerp_color(QColor(theme.TEXT_DIM), QColor(theme.TEXT), self._hover),
                         QColor("#CFE0FF"), self._sel)
        icol = lerp_color(QColor(theme.TEXT_DIM), QColor(theme.ACCENT), self._sel)
        draw_icon(p, self._icon, QRectF(14, (r.height() - 18) / 2, 18, 18), icol)
        p.setPen(col)
        p.setFont(theme.ui_font(10.5, QFont.Weight.Medium))
        p.drawText(QRectF(44, 0, r.width() - 50, r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   self._text)


class ToggleSwitch(HoverButton):
    toggledByUser = Signal(bool)

    def __init__(self, checked: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(42, 24)
        self._pos = 1.0 if checked else 0.0
        self._slide = QVariantAnimation(self)
        self._slide.setDuration(170)
        self._slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._slide.valueChanged.connect(self._on_slide)
        self.toggled.connect(self._on_toggled)
        self.clicked.connect(lambda: self.toggledByUser.emit(self.isChecked()))

    def _on_slide(self, v) -> None:
        self._pos = float(v)
        self.update()

    def _on_toggled(self, on: bool) -> None:
        self._slide.stop()
        self._slide.setStartValue(self._pos)
        self._slide.setEndValue(1.0 if on else 0.0)
        self._slide.start()

    def set_checked_silent(self, on: bool) -> None:
        was = self.blockSignals(True)
        self.setChecked(on)
        self.blockSignals(was)
        self._slide.stop()
        self._pos = 1.0 if on else 0.0
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        off = QColor(theme.SURFACE_3)
        on = QColor(theme.ACCENT)
        p.setOpacity(1.0 if self.isEnabled() else 0.4)
        p.setPen(QPen(lerp_color(QColor(theme.BORDER_STRONG), on, self._pos), 1))
        p.setBrush(lerp_color(off, on, self._pos))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 8
        x = r.left() + 4 + (r.width() - d - 8) * self._pos
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(lerp_color(QColor(theme.TEXT_DIM), QColor("#FFFFFF"), self._pos))
        p.drawEllipse(QRectF(x, r.top() + 4, d, d))
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(qcolor(theme.ACCENT, 0.8), 1.5))
            p.drawRoundedRect(r.adjusted(-2, -2, 2, 2), r.height() / 2 + 2, r.height() / 2 + 2)


class SegmentedControl(QWidget):
    valueChanged = Signal(object)

    def __init__(self, options: Sequence[tuple[str, object]], parent: QWidget | None = None):
        super().__init__(parent)
        self._options = list(options)
        self._index = 0
        self._hl_x = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(190)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)
        self._hover = -1
        self.setFixedHeight(36)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(60 * len(self._options))

    def value(self):
        return self._options[self._index][1]

    def set_value(self, value, animate: bool = True) -> None:
        for i, (_, v) in enumerate(self._options):
            if v == value or (isinstance(v, float) and isinstance(value, (int, float)) and abs(v - value) < 1e-9):
                self._select(i, animate, emit=False)
                return

    def _seg_w(self) -> float:
        return (self.width() - 6) / max(1, len(self._options))

    def _select(self, i: int, animate: bool = True, emit: bool = True) -> None:
        if i == self._index and not emit:
            return
        changed = i != self._index
        self._index = i
        target = 3 + i * self._seg_w()
        if animate and self.isVisible():
            self._anim.stop()
            self._anim.setStartValue(self._hl_x)
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self._hl_x = target
            self.update()
        if emit and changed:
            self.valueChanged.emit(self.value())

    def _on_anim(self, v) -> None:
        self._hl_x = float(v)
        self.update()

    def resizeEvent(self, e) -> None:  # noqa: N802
        self._hl_x = 3 + self._index * self._seg_w()
        super().resizeEvent(e)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        if self.isEnabled():
            i = int((e.position().x() - 3) // max(1.0, self._seg_w()))
            self._select(max(0, min(len(self._options) - 1, i)))

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        i = int((e.position().x() - 3) // max(1.0, self._seg_w()))
        if i != self._hover:
            self._hover = i
            self.update()

    def leaveEvent(self, e) -> None:  # noqa: N802
        self._hover = -1
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(1.0 if self.isEnabled() else 0.45)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(theme.BORDER), 1))
        p.setBrush(QColor(theme.SURFACE_2))
        p.drawRoundedRect(r, 10, 10)
        w = self._seg_w()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.SURFACE_3))
        hl = QRectF(self._hl_x, 3, w, r.height() - 5)
        p.drawRoundedRect(hl, 8, 8)
        p.setPen(QPen(qcolor(theme.ACCENT, 0.7), 1))
        p.setBrush(qcolor(theme.ACCENT, 0.16))
        p.drawRoundedRect(hl, 8, 8)
        p.setFont(theme.ui_font(10, QFont.Weight.DemiBold))
        for i, (label, _) in enumerate(self._options):
            sel = i == self._index
            col = QColor("#CFE0FF") if sel else (QColor(theme.TEXT) if i == self._hover else QColor(theme.TEXT_DIM))
            p.setPen(col)
            p.drawText(QRectF(3 + i * w, 0, w, r.height()), Qt.AlignmentFlag.AlignCenter, label)


class Stepper(QWidget):
    """[-] value [+] numeric input."""

    valueChanged = Signal(object)

    def __init__(self, minimum: float, maximum: float, step: float = 1, decimals: int = 0, suffix: str = "",
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._is_float = decimals > 0
        self._spin = QDoubleSpinBox() if self._is_float else QSpinBox()
        if self._is_float:
            self._spin.setDecimals(decimals)
        self._spin.setRange(minimum, maximum)
        self._spin.setSingleStep(step)
        self._spin.setSuffix(suffix)
        self._spin.setButtonSymbols(self._spin.ButtonSymbols.NoButtons)
        self._spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._spin.setFont(theme.mono_font(10.5))
        self._spin.setFixedWidth(88)
        self._spin.setKeyboardTracking(False)
        self._minus = IconButton("minus", "", 28)
        self._plus = IconButton("plus", "", 28)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 3, 4, 3)
        lay.setSpacing(2)
        lay.addWidget(self._minus)
        lay.addWidget(self._spin)
        lay.addWidget(self._plus)
        self.setObjectName("CardFlat")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._minus.clicked.connect(lambda: self._spin.stepBy(-1))
        self._plus.clicked.connect(lambda: self._spin.stepBy(1))
        self._spin.valueChanged.connect(lambda v: self.valueChanged.emit(v))

    def value(self):
        return self._spin.value()

    def set_value(self, v) -> None:
        was = self._spin.blockSignals(True)
        self._spin.setValue(v)
        self._spin.blockSignals(was)

    def setRange(self, lo, hi) -> None:  # noqa: N802
        self._spin.setRange(lo, hi)


class Chip(QFrame):
    """Unused placeholder kept for API symmetry (filter chips are QPushButton#Chip)."""


# ---------------------------------------------------------------------------
# status + stats
# ---------------------------------------------------------------------------

class StatusBadge(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._text = "READY"
        self._color = QColor(theme.TEXT_DIM)
        self._pulse_on = False
        self._t = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(1300)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setLoopCount(-1)
        self._anim.valueChanged.connect(self._on_t)
        self.setFixedHeight(30)

    def _on_t(self, v) -> None:
        self._t = float(v)
        self.update()

    def set_status(self, text: str, color: str, pulse: bool = False) -> None:
        self._text = text.upper()
        self._color = QColor(color)
        if pulse and not self._pulse_on:
            self._anim.start()
        elif not pulse and self._pulse_on:
            self._anim.stop()
            self._t = 0.0
        self._pulse_on = pulse
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        f = theme.ui_font(9, QFont.Weight.Bold)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.0)
        return QSize(QFontMetrics(f).horizontalAdvance(self._text) + 48, 30)

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(self._color.red(), self._color.green(), self._color.blue(), 90), 1))
        p.setBrush(QColor(self._color.red(), self._color.green(), self._color.blue(), 28))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        cx, cy = 16, r.height() / 2 + 0.5
        if self._pulse_on:
            c = QColor(self._color)
            c.setAlphaF(0.5 * (1 - self._t))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            rad = 4 + 6 * self._t
            p.drawEllipse(QPointF(cx, cy), rad, rad)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._color)
        p.drawEllipse(QPointF(cx, cy), 4, 4)
        f = theme.ui_font(9, QFont.Weight.Bold)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.0)
        p.setFont(f)
        p.setPen(self._color.lighter(125))
        p.drawText(QRectF(28, 0, r.width() - 30, r.height()), Qt.AlignmentFlag.AlignVCenter, self._text)


class StatCard(Card):
    def __init__(self, title: str, icon_name: str, accent: str = theme.ACCENT, mono: bool = True,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._icon, self._accent = icon_name, QColor(accent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 12, 18, 12)
        lay.setSpacing(1)
        self._title = make_label(title.upper(), "Eyebrow")
        self._value = QLabel("-")
        self._value.setFont(theme.mono_font(21, QFont.Weight.DemiBold) if mono else theme.ui_font(18, QFont.Weight.DemiBold))
        self._sub = make_label("", "Faint")
        lay.addWidget(self._title)
        lay.addWidget(self._value)
        lay.addWidget(self._sub)
        self.setMinimumHeight(92)

    def set_value(self, text: str) -> None:
        if self._value.text() != text:
            self._value.setText(text)

    def set_sub(self, text: str) -> None:
        if self._sub.text() != text:
            self._sub.setText(text)

    def set_accent(self, color: str) -> None:
        self._accent = QColor(color)
        self._value.setStyleSheet(f"color: {color};" if color != theme.TEXT else "")

    def paintEvent(self, e) -> None:  # noqa: N802
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_icon(p, self._icon, QRectF(self.width() - 34, 14, 18, 18), qcolor(theme.TEXT_FAINT))


# ---------------------------------------------------------------------------
# activity graph
# ---------------------------------------------------------------------------

class ActivityGraph(QWidget):
    """Scrolling activity sparkline (events per bin) with a live LED."""

    BINS = 90
    BIN_SECONDS = 0.5

    def __init__(self, color: str = theme.ACCENT, parent: QWidget | None = None):
        super().__init__(parent)
        self._color = QColor(color)
        self._bins = [0.0] * self.BINS
        self._cur = 0.0
        self._live = False
        self._static = False
        self._led = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(int(self.BIN_SECONDS * 1000))
        self._timer.timeout.connect(self._roll)
        self._led_anim = QVariantAnimation(self)
        self._led_anim.setDuration(900)
        self._led_anim.setStartValue(1.0)
        self._led_anim.setEndValue(0.0)
        self._led_anim.valueChanged.connect(self._on_led)
        self.setMinimumHeight(110)

    def _on_led(self, v) -> None:
        self._led = float(v)
        self.update()

    def set_active(self, on: bool) -> None:
        if on and not self._static:
            self._timer.start()
        else:
            self._timer.stop()
            self._cur = 0.0
            self._live = False
            self.update()

    def add(self, n: float) -> None:
        if self._static:
            return
        self._cur += n
        self._live = True
        if self._led_anim.state() != QVariantAnimation.State.Running:
            self._led_anim.start()

    def reset(self) -> None:
        self._static = False
        self._bins = [0.0] * self.BINS
        self._cur = 0.0
        self.update()

    def set_static(self, values: Sequence[float]) -> None:
        """Show a fixed series (library preview / loaded recording)."""
        self._timer.stop()
        self._static = True
        vals = list(values) or [0.0]
        self._bins = vals
        self._live = False
        self.update()

    def _roll(self) -> None:
        self._bins.append(self._cur)
        del self._bins[0]
        self._live = self._cur > 0
        self._cur = 0.0
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 8, -2, -6)
        vals = self._bins + ([self._cur] if not self._static else [])
        n = len(vals)
        peak = max(6.0, max(vals) * 1.25) if vals else 6.0
        # grid
        p.setPen(QPen(QColor(theme.BORDER), 1, Qt.PenStyle.DotLine))
        for i in range(1, 4):
            y = r.top() + r.height() * i / 4
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        if n < 2:
            return
        step = r.width() / (n - 1)
        pts = [QPointF(r.left() + i * step, r.bottom() - (v / peak) * r.height() * 0.94) for i, v in enumerate(vals)]
        path = QPainterPath(pts[0])
        for a, b in zip(pts, pts[1:]):
            mid = (a.x() + b.x()) / 2
            path.cubicTo(QPointF(mid, a.y()), QPointF(mid, b.y()), b)
        area = QPainterPath(path)
        area.lineTo(r.right(), r.bottom())
        area.lineTo(r.left(), r.bottom())
        area.closeSubpath()
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        top = QColor(self._color)
        top.setAlphaF(0.34)
        bot = QColor(self._color)
        bot.setAlphaF(0.0)
        g.setColorAt(0, top)
        g.setColorAt(1, bot)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawPath(area)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(self._color, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(path)
        if self._live and not self._static:
            tip = pts[-1]
            glow = QRadialGradient(tip, 14)
            gc = QColor(self._color)
            gc.setAlphaF(0.45 * max(self._led, 0.25))
            glow.setColorAt(0, gc)
            gc.setAlphaF(0)
            glow.setColorAt(1, gc)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(glow))
            p.drawEllipse(tip, 14, 14)
            p.setBrush(QColor("#FFFFFF"))
            p.drawEllipse(tip, 3, 3)


class LiveDot(QWidget):
    """Small LED: grey when quiet, glows blue on activity."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(14, 14)
        self._v = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(600)
        self._anim.setStartValue(1.0)
        self._anim.setEndValue(0.0)
        self._anim.valueChanged.connect(self._on)
        self._base = QColor(theme.TEXT_FAINT)
        self._lit = QColor(theme.ACCENT)

    def _on(self, v) -> None:
        self._v = float(v)
        self.update()

    def pulse(self, color: str | None = None) -> None:
        if color:
            self._lit = QColor(color)
        self._anim.stop()
        self._anim.start()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = lerp_color(self._base, self._lit, self._v)
        if self._v > 0.02:
            g = QColor(self._lit)
            g.setAlphaF(0.4 * self._v)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(g)
            p.drawEllipse(QPointF(7, 7), 7, 7)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawEllipse(QPointF(7, 7), 3.6, 3.6)


# ---------------------------------------------------------------------------
# containers / transitions / toasts
# ---------------------------------------------------------------------------

class FadeStack(QStackedWidget):
    """QStackedWidget that fades the incoming page in."""

    def fade_to(self, index: int) -> None:
        if index == self.currentIndex():
            return
        self.setCurrentIndex(index)
        page = self.currentWidget()
        if page is None:
            return
        eff = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(eff)
        anim = QPropertyAnimation(eff, b"opacity", page)
        anim.setDuration(200)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.finished.connect(lambda: page.setGraphicsEffect(None))
        anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)


class _Toast(QFrame):
    def __init__(self, text: str, kind: str, parent: QWidget):
        super().__init__(parent)
        color = {"ok": theme.OK, "warn": theme.WARN, "error": theme.DANGER}.get(kind, theme.ACCENT)
        icon = {"ok": "check", "warn": "alert", "error": "alert"}.get(kind, "info")
        self.setObjectName("ToastBody")
        self.setStyleSheet(f"#ToastBody {{ background: {theme.SURFACE_3}; border: 1px solid {theme.BORDER_STRONG};"
                           f" border-radius: 12px; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 16, 10)
        lay.setSpacing(10)
        self._icon = icon
        self._color = QColor(color)
        spacer = QWidget()
        spacer.setFixedSize(18, 18)
        lay.addWidget(spacer)
        lab = QLabel(text)
        lab.setWordWrap(True)
        lab.setMaximumWidth(360)
        lay.addWidget(lab)
        self.adjustSize()

    def paintEvent(self, e) -> None:  # noqa: N802
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_icon(p, self._icon, QRectF(14, (self.height() - 18) / 2, 18, 18), self._color)


class ToastHost(QWidget):
    """Stacks short-lived notifications in the bottom-right of its parent."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._toasts: list[_Toast] = []
        parent.installEventFilter(self)
        self.raise_()

    def eventFilter(self, obj, ev):  # noqa: N802
        if obj is self.parent() and ev.type() == QEvent.Type.Resize:
            self._layout()
        return False

    def show_toast(self, text: str, kind: str = "info", msec: int = 3600) -> None:
        t = _Toast(text, kind, self.parent())
        t.adjustSize()
        eff = QGraphicsOpacityEffect(t)
        t.setGraphicsEffect(eff)
        eff.setOpacity(0.0)
        t.show()
        t.raise_()
        self._toasts.append(t)
        if len(self._toasts) > 4:
            self._dismiss(self._toasts[0])
        self._layout(animate_new=t)
        fade = QPropertyAnimation(eff, b"opacity", t)
        fade.setDuration(200)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
        QTimer.singleShot(msec, lambda: self._dismiss(t))

    def _dismiss(self, t: _Toast) -> None:
        if t not in self._toasts:
            return
        self._toasts.remove(t)
        eff = t.graphicsEffect()
        if eff is None:
            t.deleteLater()
            self._layout()
            return
        anim = QPropertyAnimation(eff, b"opacity", t)
        anim.setDuration(220)
        anim.setStartValue(eff.opacity())
        anim.setEndValue(0.0)
        anim.finished.connect(t.deleteLater)
        anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
        self._layout()

    def _layout(self, animate_new: Optional[_Toast] = None) -> None:
        par = self.parent()
        if par is None:
            return
        y = par.height() - 24
        for t in reversed(self._toasts):
            t.adjustSize()
            y -= t.height()
            target = QPointF(par.width() - t.width() - 24, y)
            if t is animate_new:
                t.move(int(target.x()) + 30, int(target.y()))
                a = QPropertyAnimation(t, b"pos", t)
                a.setDuration(240)
                a.setEasingCurve(QEasingCurve.Type.OutCubic)
                a.setStartValue(t.pos())
                a.setEndValue(target.toPoint())
                a.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
            else:
                a = QPropertyAnimation(t, b"pos", t)
                a.setDuration(200)
                a.setEasingCurve(QEasingCurve.Type.OutCubic)
                a.setStartValue(t.pos())
                a.setEndValue(target.toPoint())
                a.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
            y -= 8


def format_duration(seconds: float, tenths: bool = True) -> str:
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    if h:
        return f"{h}:{m:02d}:{int(s):02d}"
    if tenths:
        return f"{m:02d}:{s:04.1f}"
    return f"{m:02d}:{int(s):02d}"
