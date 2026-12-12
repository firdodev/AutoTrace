"""Timeline of recorded events: model, filter proxy, delegate and view."""

from __future__ import annotations

from typing import Iterable, Optional

from PySide6.QtCore import (QAbstractListModel, QModelIndex, QRectF, QSize, QSortFilterProxyModel, Qt)
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QAbstractItemView, QListView, QStyle, QStyledItemDelegate

from recorder.model import CLICK, IDLE, KEY_DOWN, KEY_UP, MOVE, REDACTED, SCROLL, Event
from ui import theme
from ui.icons import draw_icon
from ui.theme import qcolor

EventRole = Qt.ItemDataRole.UserRole + 1
MAX_ROWS = 250_000

CATEGORIES = {
    "clicks": (CLICK,),
    "keys": (KEY_DOWN, KEY_UP),
    "scroll": (SCROLL,),
    "moves": (MOVE,),
    "idle": (IDLE, REDACTED),
}

_STYLE = {
    MOVE: ("cursor", theme.TEXT_DIM, "Move"),
    CLICK: ("cursor", theme.ACCENT, "Click"),
    SCROLL: ("wheel", theme.VIOLET, "Scroll"),
    KEY_DOWN: ("keyboard", theme.OK, "Key down"),
    KEY_UP: ("keyboard", "#6FA88D", "Key up"),
    IDLE: ("moon", theme.WARN, "Idle"),
    REDACTED: ("shield", theme.DANGER, "Private"),
}


def describe(ev: Event) -> tuple[str, str]:
    """(title, detail) text for one event."""
    ty = ev.type
    if ty == MOVE:
        return "Move", f"to ({ev.x}, {ev.y})"
    if ty == CLICK:
        btn = {"left": "Left", "right": "Right", "middle": "Middle", "x1": "Back", "x2": "Forward"}.get(ev.button, ev.button)
        return f"{btn} button {'down' if ev.pressed else 'up'}", f"at ({ev.x}, {ev.y})"
    if ty == SCROLL:
        if ev.dy:
            n = abs(ev.dy) / 120
            return "Scroll " + ("up" if ev.dy > 0 else "down"), f"{n:g} notch{'es' if n != 1 else ''} at ({ev.x}, {ev.y})"
        n = abs(ev.dx) / 120
        return "Scroll " + ("right" if ev.dx > 0 else "left"), f"{n:g} notch{'es' if n != 1 else ''} at ({ev.x}, {ev.y})"
    if ty == KEY_DOWN:
        return ("Key repeat" if ev.rep else "Key down"), ev.name
    if ty == KEY_UP:
        return "Key up", ev.name
    if ty == IDLE:
        return "Idle", f"{ev.duration:.1f} s with no keyboard or mouse activity"
    if ty == REDACTED:
        return "Sensitive input skipped", f"not recorded ({ev.reason})"
    return ty, ""


def fmt_time(t: float) -> str:
    m = int(t // 60)
    return f"{m:02d}:{t - 60 * m:06.3f}"


class TimelineModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._events: list[Event] = []
        self._current = -1

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._events)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._events):
            return None
        ev = self._events[index.row()]
        if role == EventRole:
            return ev
        if role == Qt.ItemDataRole.DisplayRole:
            return " ".join(describe(ev))
        return None

    def event_at(self, row: int) -> Optional[Event]:
        return self._events[row] if 0 <= row < len(self._events) else None

    def set_events(self, events: Iterable[Event]) -> None:
        self.beginResetModel()
        self._events = list(events)[-MAX_ROWS:]
        self._current = -1
        self.endResetModel()

    def append(self, events: list) -> None:
        if not events:
            return
        overflow = len(self._events) + len(events) - MAX_ROWS
        if overflow > 0:
            self.beginRemoveRows(QModelIndex(), 0, overflow - 1)
            del self._events[:overflow]
            self.endRemoveRows()
            self._current = max(-1, self._current - overflow)
        first = len(self._events)
        self.beginInsertRows(QModelIndex(), first, first + len(events) - 1)
        self._events.extend(events)
        self.endInsertRows()

    def clear(self) -> None:
        self.set_events([])

    def count(self) -> int:
        return len(self._events)

    def set_current(self, row: int) -> None:
        old, self._current = self._current, row
        for r in (old, row):
            if 0 <= r < len(self._events):
                ix = self.index(r)
                self.dataChanged.emit(ix, ix)

    @property
    def current_row(self) -> int:
        return self._current


class TimelineFilter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._enabled = {"clicks", "keys", "scroll", "idle"}  # mouse-move rows are off by default
        self.setDynamicSortFilter(False)

    def set_category(self, name: str, on: bool) -> None:
        (self._enabled.add if on else self._enabled.discard)(name)
        self.invalidateFilter()

    def enabled(self) -> set:
        return set(self._enabled)

    def filterAcceptsRow(self, row: int, parent: QModelIndex) -> bool:  # noqa: N802
        ev = self.sourceModel().event_at(row)
        if ev is None:
            return False
        for name in self._enabled:
            if ev.type in CATEGORIES[name]:
                return True
        return False


class TimelineDelegate(QStyledItemDelegate):
    ROW_H = 44

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(option.rect.width(), self.ROW_H)

    def paint(self, p: QPainter, option, index) -> None:  # noqa: N802
        ev: Event = index.data(EventRole)
        if ev is None:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(option.rect).adjusted(6, 2, -6, -2)
        playing = False
        model = index.model()
        src = model.mapToSource(index) if hasattr(model, "mapToSource") else index
        playing = src.row() == src.model().current_row
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if playing:
            p.setPen(QPen(qcolor(theme.ACCENT, 0.5), 1))
            p.setBrush(qcolor(theme.ACCENT, 0.16))
            p.drawRoundedRect(r, 8, 8)
        elif selected or hovered:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qcolor(theme.SURFACE_3, 0.9 if selected else 0.55))
            p.drawRoundedRect(r, 8, 8)

        icon_name, color, _ = _STYLE.get(ev.type, ("info", theme.TEXT_DIM, ev.type))
        col = QColor(color)
        chip = QRectF(r.left() + 8, r.center().y() - 12, 24, 24)
        p.setPen(Qt.PenStyle.NoPen)
        chip_c = QColor(col)
        chip_c.setAlphaF(0.16)
        p.setBrush(chip_c)
        p.drawRoundedRect(chip, 7, 7)
        draw_icon(p, icon_name, chip.adjusted(4, 4, -4, -4), col)

        title, detail = describe(ev)
        p.setFont(theme.ui_font(10, QFont.Weight.DemiBold))
        p.setPen(QColor(theme.TEXT))
        fm = p.fontMetrics()
        tx = chip.right() + 12
        tw = fm.horizontalAdvance(title)
        p.drawText(QRectF(tx, r.top(), tw + 4, r.height()), Qt.AlignmentFlag.AlignVCenter, title)
        p.setFont(theme.ui_font(10))
        p.setPen(QColor(theme.TEXT_DIM))
        right_w = 150
        p.drawText(QRectF(tx + tw + 12, r.top(), r.right() - (tx + tw + 12) - right_w, r.height()),
                   Qt.AlignmentFlag.AlignVCenter, p.fontMetrics().elidedText(
                       detail, Qt.TextElideMode.ElideRight, int(r.right() - (tx + tw + 12) - right_w)))
        p.setFont(theme.mono_font(9.5))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(r.right() - right_w, r.top() + 2, right_w - 10, r.height() / 2),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom, fmt_time(ev.t))
        p.setPen(QColor(theme.TEXT_FAINT))
        p.setFont(theme.mono_font(8.5))
        p.drawText(QRectF(r.right() - right_w, r.center().y(), right_w - 10, r.height() / 2),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop, f"+{ev.dt:.3f}s")
        p.restore()


class TimelineView(QListView):
    """List with sticky auto-scroll while live recording."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setItemDelegate(TimelineDelegate(self))
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setMouseTracking(True)
        self.setFrameShape(QListView.Shape.NoFrame)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.follow = True

    def at_bottom(self) -> bool:
        sb = self.verticalScrollBar()
        return sb.value() >= sb.maximum() - 4

    def scroll_to_end(self) -> None:
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())
