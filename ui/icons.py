"""Vector icons drawn with QPainter (no image assets, crisp at any DPI)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QBrush


def _pen(color: QColor, w: float = 1.7) -> QPen:
    p = QPen(color, w)
    p.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return p


def draw_icon(p: QPainter, name: str, rect: QRectF, color: QColor) -> None:
    """Draw icon *name* inside *rect* (square recommended). 24x24 design grid."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(rect.x(), rect.y())
    s = min(rect.width(), rect.height()) / 24.0
    p.scale(s, s)
    stroke = _pen(color)
    p.setPen(stroke)
    p.setBrush(Qt.BrushStyle.NoBrush)
    fill = QBrush(color)
    fn = _ICONS.get(name)
    if fn:
        fn(p, color, stroke, fill)
    p.restore()


def _record(p, c, st, fill):
    p.setPen(Qt.PenStyle.NoPen); p.setBrush(fill); p.drawEllipse(QPointF(12, 12), 6.5, 6.5)


def _pause(p, c, st, fill):
    p.setPen(Qt.PenStyle.NoPen); p.setBrush(fill)
    p.drawRoundedRect(QRectF(6.5, 5.5, 3.8, 13), 1.3, 1.3)
    p.drawRoundedRect(QRectF(13.7, 5.5, 3.8, 13), 1.3, 1.3)


def _stop(p, c, st, fill):
    p.setPen(Qt.PenStyle.NoPen); p.setBrush(fill); p.drawRoundedRect(QRectF(6, 6, 12, 12), 2.5, 2.5)


def _play(p, c, st, fill):
    path = QPainterPath()
    path.moveTo(8, 5.5); path.lineTo(18.5, 12); path.lineTo(8, 18.5); path.closeSubpath()
    p.setPen(_pen(c, 1.6)); p.setBrush(fill); p.drawPath(path)


def _dashboard(p, c, st, fill):
    for x, y, w, h in ((4, 4, 7, 9), (13, 4, 7, 5), (13, 11, 7, 9), (4, 15, 7, 5)):
        p.drawRoundedRect(QRectF(x, y, w, h), 2, 2)


def _library(p, c, st, fill):
    p.drawRoundedRect(QRectF(4, 4.5, 4.2, 15), 1.4, 1.4)
    p.drawRoundedRect(QRectF(9.9, 4.5, 4.2, 15), 1.4, 1.4)
    p.save(); p.translate(18, 5); p.rotate(-14)
    p.drawRoundedRect(QRectF(-2.1, 0, 4.2, 15), 1.4, 1.4); p.restore()


def _settings(p, c, st, fill):
    for y, kx in ((7, 9), (12, 15), (17, 8)):
        p.drawLine(QPointF(4, y), QPointF(20, y))
        p.setBrush(QBrush(QColor("#111318"))); p.drawEllipse(QPointF(kx, y), 2.2, 2.2); p.setBrush(Qt.BrushStyle.NoBrush)


def _trash(p, c, st, fill):
    p.drawLine(QPointF(5, 7), QPointF(19, 7)); p.drawLine(QPointF(9.5, 7), QPointF(10, 4.5))
    p.drawLine(QPointF(14.5, 7), QPointF(14, 4.5)); p.drawLine(QPointF(10, 4.5), QPointF(14, 4.5))
    path = QPainterPath(); path.moveTo(6.5, 7); path.lineTo(7.5, 19); path.quadTo(7.6, 20, 8.6, 20)
    path.lineTo(15.4, 20); path.quadTo(16.4, 20, 16.5, 19); path.lineTo(17.5, 7); p.drawPath(path)
    p.drawLine(QPointF(10.3, 10.5), QPointF(10.6, 16.5)); p.drawLine(QPointF(13.7, 10.5), QPointF(13.4, 16.5))


def _edit(p, c, st, fill):
    path = QPainterPath(); path.moveTo(5, 19); path.lineTo(5.8, 15.2); path.lineTo(15.8, 5.2)
    path.quadTo(16.6, 4.4, 17.4, 5.2); path.lineTo(18.8, 6.6); path.quadTo(19.6, 7.4, 18.8, 8.2)
    path.lineTo(8.8, 18.2); path.closeSubpath(); p.drawPath(path)
    p.drawLine(QPointF(14.2, 6.8), QPointF(17.2, 9.8))


def _export(p, c, st, fill):
    p.drawLine(QPointF(12, 15), QPointF(12, 4.5)); p.drawLine(QPointF(8.3, 8), QPointF(12, 4.5)); p.drawLine(QPointF(15.7, 8), QPointF(12, 4.5))
    path = QPainterPath(); path.moveTo(5, 13); path.lineTo(5, 18); path.quadTo(5, 19.5, 6.5, 19.5)
    path.lineTo(17.5, 19.5); path.quadTo(19, 19.5, 19, 18); path.lineTo(19, 13); p.drawPath(path)


def _import(p, c, st, fill):
    p.drawLine(QPointF(12, 4.5), QPointF(12, 15)); p.drawLine(QPointF(8.3, 11.5), QPointF(12, 15)); p.drawLine(QPointF(15.7, 11.5), QPointF(12, 15))
    path = QPainterPath(); path.moveTo(5, 13); path.lineTo(5, 18); path.quadTo(5, 19.5, 6.5, 19.5)
    path.lineTo(17.5, 19.5); path.quadTo(19, 19.5, 19, 18); path.lineTo(19, 13); p.drawPath(path)


def _search(p, c, st, fill):
    p.drawEllipse(QPointF(10.8, 10.8), 5.6, 5.6); p.drawLine(QPointF(15, 15), QPointF(19.5, 19.5))


def _clock(p, c, st, fill):
    p.drawEllipse(QPointF(12, 12), 8, 8); p.drawLine(QPointF(12, 7.5), QPointF(12, 12)); p.drawLine(QPointF(12, 12), QPointF(15.3, 14))


def _cursor(p, c, st, fill):
    path = QPainterPath(); path.moveTo(6, 4.5); path.lineTo(6, 18.5); path.lineTo(9.6, 15.2)
    path.lineTo(12.2, 20.2); path.lineTo(14.6, 19); path.lineTo(12, 14.2); path.lineTo(17, 14); path.closeSubpath()
    p.drawPath(path)


def _keyboard(p, c, st, fill):
    p.drawRoundedRect(QRectF(3, 6.5, 18, 11), 2.5, 2.5)
    p.setPen(Qt.PenStyle.NoPen); p.setBrush(fill)
    for x in (6.2, 9.4, 12.6, 15.8):
        p.drawEllipse(QPointF(x + 0.6, 10.2), 0.85, 0.85)
    p.drawRoundedRect(QRectF(8, 13.4, 8, 1.7), 0.8, 0.8)


def _wheel(p, c, st, fill):
    p.drawRoundedRect(QRectF(7, 3.5, 10, 17), 5, 5); p.drawLine(QPointF(12, 7.2), QPointF(12, 10.8))


def _moon(p, c, st, fill):
    path = QPainterPath(); path.moveTo(17.5, 14.5)
    path.arcTo(QRectF(5, 5, 14, 14), -40, 255)
    path.cubicTo(12, 8.5, 12.5, 14.5, 17.5, 14.5); p.drawPath(path)


def _shield(p, c, st, fill):
    path = QPainterPath(); path.moveTo(12, 3.8); path.lineTo(19, 6.4); path.lineTo(19, 12)
    path.cubicTo(19, 16.2, 15.8, 19.2, 12, 20.4); path.cubicTo(8.2, 19.2, 5, 16.2, 5, 12)
    path.lineTo(5, 6.4); path.closeSubpath(); p.drawPath(path)
    p.drawLine(QPointF(9, 12.2), QPointF(11.2, 14.4)); p.drawLine(QPointF(11.2, 14.4), QPointF(15.2, 9.8))


def _bolt(p, c, st, fill):
    path = QPainterPath(); path.moveTo(13.5, 3.5); path.lineTo(6.5, 13.5); path.lineTo(11.5, 13.5)
    path.lineTo(10.5, 20.5); path.lineTo(17.5, 10.2); path.lineTo(12.5, 10.2); path.closeSubpath()
    p.drawPath(path)


def _repeat(p, c, st, fill):
    path = QPainterPath(); path.moveTo(5, 12); path.lineTo(5, 10.5); path.quadTo(5, 8, 7.5, 8); path.lineTo(18, 8); p.drawPath(path)
    p.drawLine(QPointF(15.2, 5.3), QPointF(18, 8)); p.drawLine(QPointF(15.2, 10.7), QPointF(18, 8))
    path = QPainterPath(); path.moveTo(19, 12); path.lineTo(19, 13.5); path.quadTo(19, 16, 16.5, 16); path.lineTo(6, 16); p.drawPath(path)
    p.drawLine(QPointF(8.8, 13.3), QPointF(6, 16)); p.drawLine(QPointF(8.8, 18.7), QPointF(6, 16))


def _folder(p, c, st, fill):
    path = QPainterPath(); path.moveTo(4, 8); path.lineTo(4, 17.5); path.quadTo(4, 19, 5.5, 19); path.lineTo(18.5, 19)
    path.quadTo(20, 19, 20, 17.5); path.lineTo(20, 9.5); path.quadTo(20, 8, 18.5, 8); path.lineTo(11.5, 8)
    path.lineTo(10, 6); path.lineTo(5.5, 6); path.quadTo(4, 6, 4, 7.5); path.closeSubpath(); p.drawPath(path)


def _plus(p, c, st, fill):
    p.drawLine(QPointF(12, 5.5), QPointF(12, 18.5)); p.drawLine(QPointF(5.5, 12), QPointF(18.5, 12))


def _minus(p, c, st, fill):
    p.drawLine(QPointF(5.5, 12), QPointF(18.5, 12))


def _check(p, c, st, fill):
    p.setPen(_pen(c, 2.2)); p.drawLine(QPointF(5.5, 12.5), QPointF(10, 17)); p.drawLine(QPointF(10, 17), QPointF(18.5, 7.5))


def _alert(p, c, st, fill):
    path = QPainterPath(); path.moveTo(12, 4.5); path.lineTo(20.5, 19); path.lineTo(3.5, 19); path.closeSubpath()
    p.drawPath(path); p.drawLine(QPointF(12, 10), QPointF(12, 14))
    p.setPen(Qt.PenStyle.NoPen); p.setBrush(fill); p.drawEllipse(QPointF(12, 16.6), 0.95, 0.95)


def _info(p, c, st, fill):
    p.drawEllipse(QPointF(12, 12), 8.2, 8.2); p.drawLine(QPointF(12, 11), QPointF(12, 16))
    p.setPen(Qt.PenStyle.NoPen); p.setBrush(fill); p.drawEllipse(QPointF(12, 8.2), 1, 1)


def _refresh(p, c, st, fill):
    path = QPainterPath(); path.arcMoveTo(QRectF(5, 5, 14, 14), 40); path.arcTo(QRectF(5, 5, 14, 14), 40, 270); p.drawPath(path)
    p.drawLine(QPointF(17.6, 3.8), QPointF(17.6, 8.2)); p.drawLine(QPointF(17.6, 8.2), QPointF(13.2, 8.2))


def _close(p, c, st, fill):
    p.drawLine(QPointF(6.5, 6.5), QPointF(17.5, 17.5)); p.drawLine(QPointF(17.5, 6.5), QPointF(6.5, 17.5))


def _stopwatch(p, c, st, fill):
    p.drawEllipse(QPointF(12, 13.5), 7, 7); p.drawLine(QPointF(12, 13.5), QPointF(12, 9.8))
    p.drawLine(QPointF(10, 3.8), QPointF(14, 3.8)); p.drawLine(QPointF(12, 3.8), QPointF(12, 6.5))


def _emergency(p, c, st, fill):
    path = QPainterPath()
    for i in range(8):
        import math
        a = math.radians(22.5 + 45 * i)
        pt = QPointF(12 + 8.6 * math.cos(a), 12 + 8.6 * math.sin(a))
        path.moveTo(pt) if i == 0 else path.lineTo(pt)
    path.closeSubpath(); p.setPen(_pen(c, 1.6)); p.setBrush(fill); p.drawPath(path)
    p.setPen(_pen(QColor("#FFFFFF"), 1.9)); p.drawRoundedRect(QRectF(8.8, 8.8, 6.4, 6.4), 1, 1)


def _desktop(p, c, st, fill):
    p.drawRoundedRect(QRectF(3.5, 4.5, 17, 11.5), 2, 2)
    p.drawLine(QPointF(12, 16), QPointF(12, 19.5)); p.drawLine(QPointF(8, 19.5), QPointF(16, 19.5))
    p.setPen(Qt.PenStyle.NoPen); p.setBrush(fill)
    path = QPainterPath(); path.moveTo(10, 7.4); path.lineTo(10, 13.2); path.lineTo(11.5, 11.8)
    path.lineTo(12.6, 13.9); path.lineTo(13.6, 13.4); path.lineTo(12.5, 11.3); path.lineTo(14.5, 11.2)
    path.closeSubpath(); p.drawPath(path)


_ICONS = {
    "record": _record, "pause": _pause, "stop": _stop, "play": _play, "dashboard": _dashboard,
    "library": _library, "settings": _settings, "trash": _trash, "edit": _edit, "export": _export,
    "import": _import, "search": _search, "clock": _clock, "cursor": _cursor, "keyboard": _keyboard,
    "wheel": _wheel, "moon": _moon, "shield": _shield, "bolt": _bolt, "repeat": _repeat,
    "folder": _folder, "plus": _plus, "minus": _minus, "check": _check, "alert": _alert, "info": _info,
    "refresh": _refresh, "close": _close, "stopwatch": _stopwatch, "emergency": _emergency,
    "desktop": _desktop,
}


def icon(name: str, color: str | QColor = "#E7E9ED", size: int = 20) -> QIcon:
    col = QColor(color) if isinstance(color, str) else color
    ic = QIcon()
    for scale in (1, 2):
        px = QPixmap(size * scale, size * scale)
        px.fill(Qt.GlobalColor.transparent)
        p = QPainter(px)
        draw_icon(p, name, QRectF(0, 0, size * scale, size * scale), col)
        p.end()
        px.setDevicePixelRatio(scale)
        ic.addPixmap(px)
    return ic
