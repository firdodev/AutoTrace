"""Virtual desktop page: run AutoTrace and Chrome inside Windows Sandbox.

Playback inside the virtual desktop moves only the sandbox's own cursor, so the
user can keep working on their real desktop while a macro runs.
"""

from __future__ import annotations

import time
from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from ui import theme
from ui.controller import AppController
from ui.dialogs import confirm
from ui.settings_page import SettingRow
from ui.widgets import ActionButton, Card, StatusBadge, Stepper, ToggleSwitch, divider, make_label
from workspace import sandbox

STARTUP_GRACE = 90.0  # seconds the page shows "Starting" while Windows boots the sandbox


class VirtualDesktopPage(QWidget):
    def __init__(self, controller: AppController, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.c = controller
        self.s = controller.settings
        self._enable_requested = False
        self._starting_until = 0.0
        self._loading = False

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        host = QWidget()
        scroll.setWidget(host)
        root = QVBoxLayout(host)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(18)

        head = QVBoxLayout()
        head.setSpacing(2)
        head.addWidget(make_label("Virtual desktop", "H1"))
        head.addWidget(make_label("A separate Windows desktop with its own cursor and keyboard. Macros replay "
                                  "inside it while you keep using your PC.", "Dim", wrap=True))
        root.addLayout(head)

        # ---- status ------------------------------------------------------------
        card = Card()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(24, 20, 24, 20)
        cl.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(make_label("Windows Sandbox", "H2"))
        top.addStretch(1)
        self.badge = StatusBadge()
        top.addWidget(self.badge)
        cl.addLayout(top)
        self.status_text = make_label("", "Dim", wrap=True)
        cl.addWidget(self.status_text)
        cl.addSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.primary = ActionButton("Open virtual desktop", "desktop", "primary", "lg")
        self.primary.clicked.connect(self._on_primary)
        self.stop_btn = ActionButton("Stop playback inside", "emergency", "ghost", "lg")
        self.stop_btn.clicked.connect(lambda: self.c.stop_virtual_desktop_playback())
        row.addWidget(self.primary)
        row.addWidget(self.stop_btn)
        row.addStretch(1)
        cl.addLayout(row)
        root.addWidget(card)

        # ---- how it works ------------------------------------------------------
        card, lay = self._card("How it works", "")
        for n, title, text in (
            ("1", "Open the virtual desktop",
             "A window with a fresh Windows desktop appears. AutoTrace starts inside it, and so does Chrome."),
            ("2", "Record and replay inside that window",
             "Use the AutoTrace that runs in the virtual desktop. Its playback moves only the virtual "
             "desktop's cursor, never yours."),
            ("3", "Keep working on your own desktop",
             "Recordings saved inside appear in your library here, and recordings from here can be played "
             "inside."),
        ):
            lay.addWidget(self._step(n, title, text))
        root.addWidget(card)

        # ---- options -----------------------------------------------------------
        card, lay = self._card("Options", "Used the next time the virtual desktop opens.")
        self.memory = Stepper(2, 64, 1, 0, " GB")
        self.memory.valueChanged.connect(lambda v: self._write(memory_gb=int(v)))
        lay.addWidget(SettingRow("Memory", "RAM the virtual desktop may use. 4 GB is enough for Chrome and "
                                 "AutoTrace.", self.memory))
        lay.addWidget(divider())
        chrome_dir = sandbox.find_chrome()
        chrome_desc = ("Copies your installed Chrome (about 500 MB) into the virtual desktop when it starts. "
                       "Your Chrome profile, logins and passwords are not copied."
                       if chrome_dir else
                       "Chrome was not found on this PC. Microsoft Edge is available inside anyway.")
        self.chrome = self._toggle("include_chrome")
        self.chrome.setEnabled(chrome_dir is not None)
        lay.addWidget(SettingRow("Bring Chrome along", chrome_desc, self.chrome))
        self.net = self._toggle("networking")
        lay.addWidget(SettingRow("Internet access", "Turn off to run macros fully offline.", self.net))
        self.gpu = self._toggle("gpu")
        lay.addWidget(SettingRow("Graphics acceleration", "Smoother Chrome. Turn off if the window stays black.",
                                 self.gpu))
        self.clip = self._toggle("clipboard")
        lay.addWidget(SettingRow("Shared clipboard", "Copy and paste between your desktop and the virtual one.",
                                 self.clip))
        root.addWidget(card)

        # ---- good to know ------------------------------------------------------
        card, lay = self._card("Good to know", "")
        self.tips = make_label("", "Faint", wrap=True)
        self.tips.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.tips)
        root.addWidget(card)
        root.addStretch(1)

        self._poll = QTimer(self)
        self._poll.setInterval(2000)
        self._poll.timeout.connect(self._refresh_status)

        self.load()
        self._refresh_status()

    # ------------------------------------------------------------------ builders
    def _card(self, title: str, subtitle: str) -> tuple[Card, QVBoxLayout]:
        card = Card()
        lay = QVBoxLayout(card)
        lay.setContentsMargins(24, 18, 24, 16)
        lay.setSpacing(0)
        lay.addWidget(make_label(title, "H2"))
        if subtitle:
            lay.addWidget(make_label(subtitle, "Faint", wrap=True))
        lay.addSpacing(8)
        return card, lay

    def _step(self, number: str, title: str, text: str) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 8, 0, 8)
        lay.setSpacing(14)
        num = make_label(number)
        num.setFixedSize(26, 26)
        num.setAlignment(Qt.AlignmentFlag.AlignCenter)
        num.setFont(theme.mono_font(10))
        num.setStyleSheet(f"background:{theme.SURFACE_3}; color:{theme.ACCENT}; border-radius:13px;")
        lay.addWidget(num, 0, Qt.AlignmentFlag.AlignTop)
        box = QVBoxLayout()
        box.setSpacing(2)
        box.addWidget(make_label(title))
        box.addWidget(make_label(text, "Faint", wrap=True))
        lay.addLayout(box, 1)
        return w

    def _toggle(self, key: str) -> ToggleSwitch:
        tog = ToggleSwitch(False)
        tog.toggledByUser.connect(lambda on, k=key: self._write(**{k: bool(on)}))
        return tog

    # --------------------------------------------------------------------- sync
    def load(self) -> None:
        self._loading = True
        try:
            sb = self.s.data.sandbox
            self.memory.set_value(sb.memory_gb)
            self.chrome.set_checked_silent(sb.include_chrome and self.chrome.isEnabled())
            self.net.set_checked_silent(sb.networking)
            self.gpu.set_checked_silent(sb.gpu)
            self.clip.set_checked_silent(sb.clipboard)
            stop_key = self.s.data.hotkeys.emergency_stop
            tips = (
                "Don't minimize the virtual desktop window while a macro plays. Other windows in front of "
                "it are fine.",
                "Keep your mouse off the virtual desktop window while it plays: moving over it moves its "
                "cursor too.",
                "Replay at the window size you recorded at. Resizing the window changes the screen size inside.",
                f"Your emergency stop ({stop_key}) on your own desktop also stops playback inside.",
                "Everything inside is erased when you close the window: Chrome logins, downloads and "
                "installed apps. Recordings are kept.",
            )
            self.tips.setText("".join(f"<p style='margin:0 0 8px 0'>•&nbsp; {t}</p>" for t in tips))
        finally:
            self._loading = False

    def _write(self, **values) -> None:
        if not self._loading:
            self.s.update("sandbox", **values)

    # ------------------------------------------------------------------- status
    def _refresh_status(self) -> None:
        installed = sandbox.sandbox_installed()
        running = installed and sandbox.sandbox_running()
        if running:
            self._starting_until = 0.0
        starting = not running and time.monotonic() < self._starting_until
        self.stop_btn.setEnabled(running)
        if not installed:
            if self._enable_requested:
                self.badge.set_status("Restart needed", theme.WARN)
                self.status_text.setText("Approve the Windows prompt and wait until its window says it is done. "
                                         "Then restart your PC and come back here.")
            else:
                self.badge.set_status("Not turned on", theme.WARN)
                self.status_text.setText("Windows Sandbox is part of Windows 11 Pro but is off by default. "
                                         "Turning it on needs administrator permission and one restart.")
            self.primary.set_label("Turn on Windows Sandbox", "shield")
            self.primary.setEnabled(True)
        elif running:
            self.badge.set_status("Running", theme.OK, pulse=True)
            self.status_text.setText("The virtual desktop is open. Use the AutoTrace window inside it to record "
                                     "and replay.")
            self.primary.set_label("Open", "desktop")
            self.primary.setEnabled(False)
        elif starting:
            self.badge.set_status("Starting", theme.ACCENT, pulse=True)
            self.status_text.setText("Windows is starting the virtual desktop. This takes about 10–30 seconds.")
            self.primary.set_label("Starting…", "desktop")
            self.primary.setEnabled(False)
        else:
            self.badge.set_status("Ready", theme.TEXT_DIM)
            self.status_text.setText("Opens a clean Windows desktop in a window. AutoTrace starts inside it "
                                     "automatically.")
            self.primary.set_label("Open virtual desktop", "desktop")
            self.primary.setEnabled(True)

    def _on_primary(self) -> None:
        if not sandbox.sandbox_installed():
            if confirm(self.window(), "Turn on Windows Sandbox?",
                       "Windows asks for administrator permission and then turns on the Windows Sandbox "
                       "feature. You need to restart your PC afterwards.", "Continue"):
                if sandbox.enable_feature():
                    self._enable_requested = True
                    self.c.toast.emit("Follow the Windows window that opened, then restart your PC.", "info")
                else:
                    self.c.toast.emit("Windows Sandbox was not turned on: permission was not given.", "warn")
            self._refresh_status()
            return
        if self.c.open_virtual_desktop():
            self._starting_until = time.monotonic() + STARTUP_GRACE
        self._refresh_status()

    # ---------------------------------------------------------------- lifecycle
    def showEvent(self, e) -> None:  # noqa: N802
        super().showEvent(e)
        self.load()
        self._refresh_status()
        self._poll.start()

    def hideEvent(self, e) -> None:  # noqa: N802
        super().hideEvent(e)
        self._poll.stop()
