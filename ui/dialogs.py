"""Styled modal dialogs: consent, recovery, confirm, rename."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget)

from ui import theme
from ui.widgets import ActionButton, Card, divider, make_label, format_duration


class _BaseDialog(QDialog):
    def __init__(self, parent: QWidget | None, title: str, width: int = 480):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(width)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(26, 24, 26, 22)
        self.body.setSpacing(14)

    def showEvent(self, e) -> None:  # noqa: N802
        super().showEvent(e)
        from common.winapi import style_window_chrome
        style_window_chrome(int(self.winId()), (10, 11, 14), (231, 233, 237), (31, 35, 43))


def confirm(parent: QWidget | None, title: str, text: str, accept: str = "Confirm", danger: bool = False,
            reject: str = "Cancel") -> bool:
    dlg = _BaseDialog(parent, title, 440)
    dlg.body.addWidget(make_label(title, "H2"))
    dlg.body.addWidget(make_label(text, "Dim", wrap=True))
    row = QHBoxLayout()
    row.addStretch(1)
    cancel = ActionButton(reject, "", "ghost")
    ok = ActionButton(accept, "", "danger" if danger else "primary")
    cancel.clicked.connect(dlg.reject)
    ok.clicked.connect(dlg.accept)
    row.addWidget(cancel)
    row.addWidget(ok)
    dlg.body.addSpacing(6)
    dlg.body.addLayout(row)
    ok.setFocus()
    return dlg.exec() == QDialog.DialogCode.Accepted


def prompt_text(parent: QWidget | None, title: str, label: str, value: str = "", accept: str = "Save") -> str | None:
    dlg = _BaseDialog(parent, title, 420)
    dlg.body.addWidget(make_label(title, "H2"))
    dlg.body.addWidget(make_label(label, "Dim"))
    edit = QLineEdit(value)
    edit.setMaxLength(120)
    edit.selectAll()
    dlg.body.addWidget(edit)
    row = QHBoxLayout()
    row.addStretch(1)
    cancel = ActionButton("Cancel", "", "ghost")
    ok = ActionButton(accept, "", "primary")
    cancel.clicked.connect(dlg.reject)
    ok.clicked.connect(dlg.accept)
    edit.returnPressed.connect(dlg.accept)
    row.addWidget(cancel)
    row.addWidget(ok)
    dlg.body.addSpacing(4)
    dlg.body.addLayout(row)
    edit.setFocus()
    if dlg.exec() == QDialog.DialogCode.Accepted:
        text = " ".join(edit.text().split())
        return text or None
    return None


class ConsentDialog(_BaseDialog):
    """First-run notice. Recording never happens without this being accepted."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent, "Welcome to AutoTrace", 560)
        self.body.addWidget(make_label("Before you start", "H1"))
        self.body.addWidget(make_label(
            "AutoTrace records your own keyboard and mouse activity so you can replay it later. "
            "It only works when you tell it to.", "Dim", wrap=True))
        card = Card(flat=True)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(9)
        lay.addWidget(make_label("What happens", "Eyebrow"))
        for text in (
            "Recording starts only when you press Record, use the shortcut, or switch on Automatic Mode.",
            "A red indicator is always visible while recording: the status badge, a floating overlay and the tray icon.",
            "Password fields, password managers and credential prompts are never recorded. Only a “sensitive input skipped” marker is kept.",
            "Recordings stay on this PC as plain JSON files. AutoTrace never uses the network.",
            "Nothing starts with Windows, and no administrator rights are required.",
        ):
            row = QLabel("•  " + text)
            row.setWordWrap(True)
            lay.addWidget(row)
        self.body.addWidget(card)
        self.check = QCheckBox("I understand and want to use AutoTrace to record my own activity")
        self.body.addWidget(self.check)
        row = QHBoxLayout()
        row.addStretch(1)
        quit_btn = ActionButton("Quit", "", "ghost")
        self.go = ActionButton("Continue", "check", "primary")
        self.go.setEnabled(False)
        self.check.toggled.connect(self.go.setEnabled)
        quit_btn.clicked.connect(self.reject)
        self.go.clicked.connect(self.accept)
        row.addWidget(quit_btn)
        row.addWidget(self.go)
        self.body.addLayout(row)


def ask_recovery(parent: QWidget | None, items: Sequence[tuple[Path, int, float, str]]) -> bool:
    """Ask whether to restore unsaved recordings. items: (path, events, duration, started)."""
    dlg = _BaseDialog(parent, "Recover unsaved recordings", 500)
    dlg.body.addWidget(make_label("AutoTrace closed unexpectedly", "H1"))
    dlg.body.addWidget(make_label(
        "These recordings were being captured when the app stopped. You can restore them into your library.",
        "Dim", wrap=True))
    card = Card(flat=True)
    lay = QVBoxLayout(card)
    lay.setContentsMargins(16, 12, 16, 12)
    lay.setSpacing(8)
    for _path, events, duration, started in items[:6]:
        lab = QLabel(f"<b>{started or 'Unknown start'}</b>  ·  {events:,} events  ·  {format_duration(duration, False)}")
        lay.addWidget(lab)
    if len(items) > 6:
        lay.addWidget(make_label(f"and {len(items) - 6} more", "Faint"))
    dlg.body.addWidget(card)
    row = QHBoxLayout()
    row.addStretch(1)
    discard = ActionButton("Discard", "", "danger")
    recover = ActionButton("Recover", "refresh", "primary")
    discard.clicked.connect(dlg.reject)
    recover.clicked.connect(dlg.accept)
    row.addWidget(discard)
    row.addWidget(recover)
    dlg.body.addLayout(row)
    recover.setFocus()
    return dlg.exec() == QDialog.DialogCode.Accepted
