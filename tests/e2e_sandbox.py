"""Tiny stand-alone Qt window used by tests/e2e_run.py as a safe target for injected input.

Usage: e2e_sandbox.py <state.json> <cmd-file>
Writes its widget geometry + contents to <state.json> every 100 ms; a line "reset" or "quit"
in <cmd-file> clears the fields or closes the window.
"""
import ctypes
import json
import os
import sys
from pathlib import Path

ctypes.WinDLL("user32").SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))

from PySide6.QtCore import QTimer, Qt  # noqa: E402
from PySide6.QtWidgets import (QApplication, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget)  # noqa: E402

state_path, cmd_path = Path(sys.argv[1]), Path(sys.argv[2])
title = sys.argv[3] if len(sys.argv) > 3 else "AutoTrace E2E Sandbox"

app = QApplication(sys.argv)
w = QWidget()
w.setWindowTitle(title)
w.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
w.setGeometry(300, 220, 520, 300)
lay = QVBoxLayout(w)
plain = QLineEdit()
plain.setPlaceholderText("plain text")
secret = QLineEdit()
secret.setEchoMode(QLineEdit.EchoMode.Password)
secret.setPlaceholderText("password")
btn = QPushButton("Click me")
lab = QLabel("clicks: 0")
for x in (plain, secret, btn, lab):
    lay.addWidget(x)
clicks = {"n": 0}


def on_click():
    clicks["n"] += 1
    lab.setText(f"clicks: {clicks['n']}")


btn.clicked.connect(on_click)


def center(widget):
    g = widget.mapToGlobal(widget.rect().center())
    dpr = widget.devicePixelRatioF()
    return [int(g.x() * dpr), int(g.y() * dpr)]


def tick():
    if cmd_path.exists():
        cmd = cmd_path.read_text().strip()
        cmd_path.unlink()
        if cmd == "quit":
            app.quit()
            return
        if cmd == "reset":
            plain.clear()
            secret.clear()
            clicks["n"] = 0
            lab.setText("clicks: 0")
            plain.setFocus()
    state = {
        "pid": os.getpid(), "plain": plain.text(), "secret": secret.text(), "clicks": clicks["n"],
        "plain_pos": center(plain), "secret_pos": center(secret), "button_pos": center(btn),
        "active": w.isActiveWindow(), "ready": True,
    }
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    os.replace(tmp, state_path)


t = QTimer()
t.timeout.connect(tick)
t.start(100)
QTimer.singleShot(90_000, app.quit)   # safety net
w.show()
w.activateWindow()
sys.exit(app.exec())
