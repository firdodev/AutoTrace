"""Recording library page: browse, rename, delete, export/import, load and replay."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from PySide6.QtCore import (QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, Signal)
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QStackedLayout, QTableView, QVBoxLayout, QWidget)

from storage import RecordingMeta
from ui import theme
from ui.controller import AppController, AppState
from ui.dashboard import _density
from ui.dialogs import confirm, prompt_text
from ui.widgets import ActionButton, ActivityGraph, Card, IconButton, divider, format_duration, make_label

SortRole = Qt.ItemDataRole.UserRole + 5


def local_time(iso: str) -> str:
    try:
        dt = datetime.fromisoformat(iso)
        return dt.astimezone().strftime("%b %d, %Y  %H:%M")
    except (ValueError, TypeError):
        return iso or "–"


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"


class LibraryModel(QAbstractTableModel):
    HEADERS = ("NAME", "RECORDED", "DURATION", "ACTIONS")

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: list[RecordingMeta] = []

    def set_items(self, items: list) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()

    def meta_at(self, row: int) -> Optional[RecordingMeta]:
        return self._items[row] if 0 <= row < len(self._items) else None

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._items)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.HEADERS[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        m = self.meta_at(index.row())
        if m is None:
            return None
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return m.name
            if col == 1:
                return local_time(m.created_at)
            if col == 2:
                return format_duration(m.duration, False)
            return f"{m.action_count:,}"
        if role == SortRole:
            return (m.name.lower(), m.created_at, m.duration, m.action_count)[col]
        if role == Qt.ItemDataRole.TextAlignmentRole and col >= 2:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ForegroundRole and col > 0:
            from PySide6.QtGui import QColor
            return QColor(theme.TEXT_DIM)
        if role == Qt.ItemDataRole.FontRole and col >= 2:
            return theme.mono_font(10)
        return None


class LibraryPage(QWidget):
    playRequested = Signal(str)
    loadRequested = Signal(str)

    def __init__(self, controller: AppController, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.c = controller
        self._selected: Optional[str] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(18)

        head = QHBoxLayout()
        tb = QVBoxLayout()
        tb.setSpacing(2)
        tb.addWidget(make_label("Library", "H1"))
        self.subtitle = make_label("", "Dim")
        tb.addWidget(self.subtitle)
        head.addLayout(tb)
        head.addStretch(1)
        self.import_btn = ActionButton("Import JSON", "import", "ghost")
        head.addWidget(self.import_btn, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(16)
        root.addLayout(body, 1)

        # ---- list card ------------------------------------------------------
        left = Card()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(16, 14, 16, 10)
        ll.setSpacing(10)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search recordings…")
        self.search.setClearButtonEnabled(True)
        ll.addWidget(self.search)
        self.model = LibraryModel(self)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(SortRole)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.proxy.setFilterKeyColumn(0)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, w in ((1, 158), (2, 84), (3, 76)):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(col, w)
        self.table.horizontalHeader().setHighlightSections(False)
        self.table.setMouseTracking(True)
        self.table.sortByColumn(1, Qt.SortOrder.DescendingOrder)
        self.empty = make_label("No recordings yet.\nRecord something on the Dashboard, or import a JSON file.", "Dim")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        holder = QWidget()
        self._stack = QStackedLayout(holder)
        self._stack.addWidget(self.table)
        self._stack.addWidget(self.empty)
        ll.addWidget(holder, 1)
        body.addWidget(left, 3)

        # ---- detail card ------------------------------------------------------
        right = Card()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(22, 20, 22, 20)
        rl.setSpacing(12)
        self.d_empty = make_label("Select a recording to see its details.", "Dim")
        self.d_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.d_panel = QWidget()
        dl = QVBoxLayout(self.d_panel)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(12)
        self.d_name = make_label("", "H1", wrap=True)
        self.d_name.setStyleSheet("font-size: 18px;")
        dl.addWidget(self.d_name)
        self.graph = ActivityGraph()
        self.graph.setMinimumHeight(86)
        self.graph.setMaximumHeight(96)
        dl.addWidget(self.graph)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        self._vals: dict[str, QLabel] = {}
        for r, key in enumerate(("Recorded", "Duration", "Actions", "Events", "Screen", "Source", "File size")):
            grid.addWidget(make_label(key, "Dim"), r, 0)
            v = QLabel("")
            v.setAlignment(Qt.AlignmentFlag.AlignRight)
            self._vals[key] = v
            grid.addWidget(v, r, 1)
        grid.setColumnStretch(1, 1)
        dl.addLayout(grid)
        dl.addSpacing(4)
        dl.addWidget(divider())
        self.play_btn = ActionButton("Play", "play", "primary", "lg")
        self.load_btn = ActionButton("Load on dashboard", "dashboard", "ghost")
        dl.addWidget(self.play_btn)
        dl.addWidget(self.load_btn)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.rename_btn = ActionButton("Rename", "edit", "ghost", "sm")
        self.export_btn = ActionButton("Export", "export", "ghost", "sm")
        self.delete_btn = ActionButton("Delete", "trash", "danger", "sm")
        for b in (self.rename_btn, self.export_btn, self.delete_btn):
            row.addWidget(b)
        dl.addLayout(row)
        dl.addStretch(1)
        rl.addWidget(self.d_empty)
        rl.addWidget(self.d_panel)
        self.d_panel.hide()
        right.setMinimumWidth(320)
        right.setMaximumWidth(350)
        body.addWidget(right, 0)

        # ---- wiring -----------------------------------------------------------
        self.search.textChanged.connect(self.proxy.setFilterFixedString)
        self.table.selectionModel().selectionChanged.connect(self._on_selection)
        self.table.doubleClicked.connect(lambda _ix: self._load())
        self.import_btn.clicked.connect(self._import)
        self.play_btn.clicked.connect(lambda: self._selected and self.playRequested.emit(self._selected))
        self.load_btn.clicked.connect(self._load)
        self.rename_btn.clicked.connect(self._rename)
        self.export_btn.clicked.connect(self._export)
        self.delete_btn.clicked.connect(self._delete)
        self.c.libraryChanged.connect(self.refresh)
        self.c.stateChanged.connect(self._on_state)
        self.refresh()

    # ------------------------------------------------------------------ data
    def refresh(self) -> None:
        keep = self._selected
        items = self.c.library()
        self.model.set_items(items)
        n = len(items)
        total_actions = sum(m.action_count for m in items)
        self.subtitle.setText(f"{n} recording{'s' if n != 1 else ''} · {total_actions:,} actions saved locally"
                              if n else "Your saved recordings live here.")
        self._stack.setCurrentIndex(0 if n else 1)
        if keep:
            for r in range(self.proxy.rowCount()):
                m = self.model.meta_at(self.proxy.mapToSource(self.proxy.index(r, 0)).row())
                if m and m.id == keep:
                    self.table.selectRow(r)
                    break
            else:
                self._set_selected(None)
        else:
            self._set_selected(None)

    def showEvent(self, e) -> None:  # noqa: N802
        super().showEvent(e)
        self.refresh()

    def _current_meta(self) -> Optional[RecordingMeta]:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        return self.model.meta_at(self.proxy.mapToSource(rows[0]).row())

    def _on_selection(self, *_a) -> None:
        m = self._current_meta()
        self._set_selected(m.id if m else None, m)

    def _set_selected(self, rid: Optional[str], meta: Optional[RecordingMeta] = None) -> None:
        self._selected = rid
        self.d_empty.setVisible(rid is None)
        self.d_panel.setVisible(rid is not None)
        if rid is None:
            return
        if meta is None:
            meta = next((m for m in self.c.library() if m.id == rid), None)
            if meta is None:
                return
        self.d_name.setText(meta.name)
        self._vals["Recorded"].setText(local_time(meta.created_at))
        self._vals["Duration"].setText(format_duration(meta.duration, False))
        self._vals["Actions"].setText(f"{meta.action_count:,}")
        self._vals["Events"].setText(f"{meta.event_count:,}")
        self._vals["Screen"].setText(f"{meta.screen[0]} × {meta.screen[1]}" if meta.screen[0] else "–")
        self._vals["Source"].setText({"manual": "Manual recording", "automatic": "Automatic mode",
                                      "recovered": "Recovered", "imported": "Imported"}.get(meta.mode, meta.mode))
        self._vals["File size"].setText(human_size(meta.size_bytes))
        try:
            rec = self.c.store.load(meta.id)
            self.graph.set_static(_density(rec))
        except Exception:  # noqa: BLE001
            self.graph.set_static([0.0])
        self._on_state(self.c.state.value)

    def _on_state(self, state: str) -> None:
        idle = AppState(state) == AppState.IDLE
        self.play_btn.setEnabled(idle and self._selected is not None)
        self.load_btn.setEnabled(idle and self._selected is not None)

    # --------------------------------------------------------------- actions
    def _load(self) -> None:
        if self._selected and self.c.state == AppState.IDLE:
            self.loadRequested.emit(self._selected)

    def _rename(self) -> None:
        m = self._current_meta()
        if not m:
            return
        name = prompt_text(self.window(), "Rename recording", "Name", m.name)
        if name:
            self.c.rename_recording(m.id, name)

    def _delete(self) -> None:
        m = self._current_meta()
        if not m:
            return
        if confirm(self.window(), "Delete recording?", f"“{m.name}” will be permanently deleted from this PC.",
                   "Delete", danger=True):
            self.c.delete_recording(m.id)

    def _export(self) -> None:
        m = self._current_meta()
        if not m:
            return
        safe = re.sub(r"[^\w\- .]+", "_", m.name).strip() or "recording"
        path, _ = QFileDialog.getSaveFileName(self.window(), "Export recording", str(Path.home() / f"{safe}.json"),
                                              "AutoTrace recording (*.json)")
        if path:
            self.c.export_recording(m.id, Path(path))

    def _import(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self.window(), "Import recordings", str(Path.home()),
                                                "AutoTrace recording (*.json)")
        for p in paths:
            self.c.import_recording(Path(p))
