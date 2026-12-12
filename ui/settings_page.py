"""Settings page. Every control writes straight through to the SettingsManager."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit, QPlainTextEdit,
                               QScrollArea, QSlider, QVBoxLayout, QWidget)

from common.paths import app_data_dir, default_recordings_dir
from settings.config import DEFAULT_EXCLUDED_PROCESSES, DEFAULT_TITLE_KEYWORDS, HotkeySettings
from settings.hotkeys import format_hotkey, parse_hotkey
from ui import theme
from ui.controller import AppController
from ui.dialogs import confirm
from ui.widgets import ActionButton, Card, SegmentedControl, Stepper, ToggleSwitch, divider, make_label


class SettingRow(QWidget):
    def __init__(self, title: str, description: str, control: QWidget, parent: Optional[QWidget] = None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 10, 0, 10)
        lay.setSpacing(20)
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(make_label(title))
        if description:
            text.addWidget(make_label(description, "Faint", wrap=True))
        lay.addLayout(text, 1)
        lay.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)


class SettingsPage(QWidget):
    def __init__(self, controller: AppController, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.c = controller
        self.s = controller.settings
        self._loading = False
        self._binders: list[Callable[[], None]] = []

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

        head = QHBoxLayout()
        tb = QVBoxLayout()
        tb.setSpacing(2)
        tb.addWidget(make_label("Settings", "H1"))
        tb.addWidget(make_label("Changes are saved and applied immediately.", "Dim"))
        head.addLayout(tb)
        head.addStretch(1)
        reset = ActionButton("Reset to defaults", "refresh", "ghost")
        reset.clicked.connect(self._reset_all)
        head.addWidget(reset, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(head)

        # ---- recording ---------------------------------------------------------
        card, lay = self._card("Recording", "How input is captured.")
        self.move_slider = QSlider(Qt.Orientation.Horizontal)
        self.move_slider.setRange(5, 240)
        self.move_slider.setFixedWidth(180)
        self.move_val = QLabel()
        self.move_val.setFont(theme.mono_font(10.5))
        self.move_val.setFixedWidth(64)
        self.move_val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        box = QWidget()
        bl = QHBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(self.move_slider)
        bl.addWidget(self.move_val)
        self.move_slider.valueChanged.connect(self._on_move_hz)
        self._binders.append(self._load_move_hz)
        lay.addWidget(SettingRow("Mouse movement frequency",
                                 "Maximum cursor samples per second. Lower values give smaller files; "
                                 "identical positions are never stored twice.", box))
        lay.addWidget(divider())
        lay.addWidget(self._stepper_row("Idle detection threshold", "Seconds without keyboard or mouse activity "
                                        "before an idle period is marked.", "recording", "idle_threshold",
                                        Stepper(0.5, 3600, 0.5, 1, " s")))
        lay.addWidget(divider())
        lay.addWidget(self._stepper_row("Autosave interval", "How often a crash-recovery checkpoint is written "
                                        "while recording. 0 turns it off.", "recording", "autosave_interval",
                                        Stepper(0, 3600, 5, 0, " s"), integer=True))
        lay.addWidget(divider())
        lay.addWidget(self._stepper_row("Automatic mode segment length", "Automatic mode saves a finished segment "
                                        "to the library and keeps going. 0 = one single recording.",
                                        "recording", "auto_segment_minutes", Stepper(0, 720, 5, 0, " min"),
                                        integer=True))
        lay.addWidget(divider())
        lay.addWidget(self._toggle_row("Record mouse movement", "Cursor positions between clicks.",
                                       "recording", "record_mouse_moves"))
        lay.addWidget(self._toggle_row("Record scrolling", "Mouse wheel and touchpad scrolling.",
                                       "recording", "record_scroll"))
        lay.addWidget(self._toggle_row("Record keyboard", "Key presses and releases (never in sensitive fields).",
                                       "recording", "record_keyboard"))
        lay.addWidget(self._toggle_row("Ignore synthetic input", "Skips input generated by other programs "
                                       "(and by AutoTrace's own playback).", "recording", "ignore_injected"))
        root.addWidget(card)

        # ---- playback ----------------------------------------------------------
        card, lay = self._card("Playback", "Defaults used when a recording is replayed.")
        self.speed = SegmentedControl([("0.5×", 0.5), ("1×", 1.0), ("2×", 2.0), ("4×", 4.0)])
        self.speed.valueChanged.connect(lambda v: self.c.set_playback_speed(float(v)))
        self._binders.append(lambda: self.speed.set_value(self.s.data.playback.speed, animate=False))
        lay.addWidget(SettingRow("Playback speed", "Original waiting times are scaled by this factor.", self.speed))
        lay.addWidget(divider())
        lay.addWidget(self._stepper_row("Repeat", "How many times to replay the recording.", "playback",
                                        "repeat_count", Stepper(1, 100000, 1, 0, "×"), integer=True))
        lay.addWidget(self._toggle_row("Loop until stopped", "Overrides the repeat count. Stop with the emergency "
                                       "shortcut or button.", "playback", "loop"))
        lay.addWidget(divider())
        lay.addWidget(self._stepper_row("Pause between repeats", "", "playback", "repeat_delay",
                                        Stepper(0, 3600, 0.5, 1, " s")))
        lay.addWidget(divider())
        lay.addWidget(self._stepper_row("Countdown before playback", "Gives you time to get your hands off the "
                                        "keyboard. Stoppable at any moment.", "playback", "countdown",
                                        Stepper(0, 30, 1, 0, " s"), integer=True))
        lay.addWidget(self._toggle_row("Minimize while playing", "Moves AutoTrace out of the way during playback.",
                                       "playback", "minimize_on_play"))
        lay.addWidget(self._toggle_row("Shorten long idle gaps", "Caps waiting periods longer than the value below.",
                                       "playback", "compress_idle"))
        lay.addWidget(self._stepper_row("Longest idle gap", "", "playback", "idle_cap",
                                        Stepper(0.1, 3600, 0.5, 1, " s")))
        root.addWidget(card)

        # ---- general -----------------------------------------------------------
        card, lay = self._card("General", "Window, tray and storage.")
        lay.addWidget(self._toggle_row("Minimize to system tray", "Hide the window in the tray when minimized.",
                                       "general", "minimize_to_tray"))
        lay.addWidget(self._toggle_row("Closing the window keeps AutoTrace running in the tray",
                                       "Otherwise the close button quits (and saves any recording).",
                                       "general", "close_to_tray"))
        lay.addWidget(self._toggle_row("Show status overlay", "Floating indicator while recording or playing. "
                                       "Strongly recommended.", "general", "show_overlay"))
        lay.addWidget(self._toggle_row("Tray notifications", "", "general", "notifications"))
        lay.addWidget(divider())
        self.dir_edit = QLineEdit()
        self.dir_edit.setReadOnly(True)
        self.dir_edit.setFixedWidth(260)
        browse = ActionButton("Browse", "folder", "ghost", "sm")
        reset_dir = ActionButton("Default", "", "subtle", "sm")
        browse.clicked.connect(self._browse_dir)
        reset_dir.clicked.connect(lambda: self._set_dir(""))
        dbox = QWidget()
        dl = QHBoxLayout(dbox)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(8)
        for w in (self.dir_edit, browse, reset_dir):
            dl.addWidget(w)
        lay.addWidget(SettingRow("Recordings folder", "Where recordings are stored as JSON files.", dbox))
        self._binders.append(lambda: self.dir_edit.setText(self.s.data.general.recordings_dir or str(default_recordings_dir())))
        root.addWidget(card)

        # ---- hotkeys -----------------------------------------------------------
        card, lay = self._card("Keyboard shortcuts", "Global – they work in any application. Click a box and press the keys.")
        self._hk_edits: dict[str, QKeySequenceEdit] = {}
        for key, title, desc in (
            ("record_toggle", "Start / stop recording", ""),
            ("pause_toggle", "Pause / resume", "Works for both recording and playback."),
            ("playback_toggle", "Start / stop playback", ""),
            ("emergency_stop", "Emergency stop", "Immediately terminates playback. Real key presses only."),
        ):
            lay.addWidget(self._hotkey_row(key, title, desc))
            if key != "emergency_stop":
                lay.addWidget(divider())
        root.addWidget(card)

        # ---- privacy -----------------------------------------------------------
        card, lay = self._card("Privacy & sensitive input", "What AutoTrace refuses to record.")
        lay.addWidget(self._toggle_row("Protect password fields", "Keystrokes are dropped while a password field "
                                       "has focus (Windows controls, browsers, WPF, UWP, Electron).",
                                       "privacy", "protect_password_fields"))
        lay.addWidget(divider())
        self.proc_edit = QPlainTextEdit()
        self.proc_edit.setFixedHeight(104)
        self.proc_edit.setPlaceholderText("one executable per line, e.g. keepass.exe")
        lay.addWidget(self._list_block("Excluded applications",
                                       "Nothing typed or clicked in these programs is recorded.", self.proc_edit))
        self.kw_edit = QPlainTextEdit()
        self.kw_edit.setFixedHeight(104)
        self.kw_edit.setPlaceholderText("one phrase per line, e.g. sign in")
        lay.addWidget(self._list_block("Sensitive window titles",
                                       "Typing is skipped while the active window's title contains any of these.",
                                       self.kw_edit))
        self._list_timer = QTimer(self)
        self._list_timer.setSingleShot(True)
        self._list_timer.setInterval(600)
        self._list_timer.timeout.connect(self._save_lists)
        self.proc_edit.textChanged.connect(self._list_timer.start)
        self.kw_edit.textChanged.connect(self._list_timer.start)
        self._binders.append(self._load_lists)
        note = Card(flat=True)
        nl = QVBoxLayout(note)
        nl.setContentsMargins(16, 12, 16, 12)
        nl.addWidget(make_label(
            "AutoTrace never records the clipboard, screen contents, or other Windows users' sessions, never "
            "uses the network, and never starts with Windows. Windows' secure desktop (UAC prompts, lock screen, "
            "Ctrl+Alt+Del) is invisible to it by design. Elevated applications can only be recorded if "
            "AutoTrace is run as administrator.", "Faint", wrap=True))
        lay.addWidget(note)
        root.addWidget(card)

        # ---- about ---------------------------------------------------------------
        card, lay = self._card("About", "")
        from common.paths import APP_VERSION
        open_btn = ActionButton("Open data folder", "folder", "ghost", "sm")
        open_btn.clicked.connect(lambda: os.startfile(str(app_data_dir())))  # noqa: S606
        lay.addWidget(SettingRow(f"AutoTrace {APP_VERSION}", "Settings, logs and crash-recovery data live in "
                                 f"{app_data_dir()}", open_btn))
        root.addWidget(card)
        root.addStretch(1)

        self.load()

    # ------------------------------------------------------------------ builders
    def _card(self, title: str, subtitle: str) -> tuple[Card, QVBoxLayout]:
        card = Card()
        lay = QVBoxLayout(card)
        lay.setContentsMargins(24, 18, 24, 12)
        lay.setSpacing(0)
        lay.addWidget(make_label(title, "H2"))
        if subtitle:
            sub = make_label(subtitle, "Faint", wrap=True)
            lay.addWidget(sub)
        lay.addSpacing(6)
        return card, lay

    def _toggle_row(self, title: str, desc: str, section: str, key: str) -> SettingRow:
        tog = ToggleSwitch(False)
        tog.toggledByUser.connect(lambda on: self._write(section, key, bool(on)))
        self._binders.append(lambda: tog.set_checked_silent(bool(getattr(getattr(self.s.data, section), key))))
        return SettingRow(title, desc, tog)

    def _stepper_row(self, title: str, desc: str, section: str, key: str, stepper: Stepper,
                     integer: bool = False) -> SettingRow:
        stepper.valueChanged.connect(lambda v: self._write(section, key, int(v) if integer else float(v)))
        self._binders.append(lambda: stepper.set_value(getattr(getattr(self.s.data, section), key)))
        return SettingRow(title, desc, stepper)

    def _list_block(self, title: str, desc: str, edit: QPlainTextEdit) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 10, 0, 10)
        lay.setSpacing(6)
        lay.addWidget(make_label(title))
        lay.addWidget(make_label(desc, "Faint", wrap=True))
        lay.addWidget(edit)
        return w

    def _hotkey_row(self, key: str, title: str, desc: str) -> SettingRow:
        edit = QKeySequenceEdit()
        edit.setMaximumSequenceLength(1)
        edit.setFixedWidth(190)
        edit.editingFinished.connect(lambda k=key, e=edit: self._on_hotkey(k, e))
        reset = ActionButton("Reset", "", "subtle", "sm")
        reset.clicked.connect(lambda _=False, k=key: self._reset_hotkey(k))
        box = QWidget()
        bl = QHBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(6)
        bl.addWidget(edit)
        bl.addWidget(reset)
        self._hk_edits[key] = edit
        self._binders.append(lambda: self._set_hotkey_text(key))
        return SettingRow(title, desc, box)

    # --------------------------------------------------------------------- sync
    def load(self) -> None:
        self._loading = True
        try:
            for b in self._binders:
                b()
        finally:
            self._loading = False

    @staticmethod
    def _silent(widget, value) -> None:
        was = widget.blockSignals(True)
        widget.setValue(value)
        widget.blockSignals(was)

    def _write(self, section: str, key: str, value) -> None:
        if self._loading:
            return
        self.s.update(section, **{key: value})

    def _load_move_hz(self) -> None:
        v = self.s.data.recording.move_hz
        self._silent(self.move_slider, v)
        self.move_val.setText(f"{v} Hz")

    def _on_move_hz(self, v: int) -> None:
        self.move_val.setText(f"{v} Hz")
        self._write("recording", "move_hz", int(v))

    # ------------------------------------------------------------------- hotkeys
    def _set_hotkey_text(self, key: str) -> None:
        text = getattr(self.s.data.hotkeys, key)
        self._hk_edits[key].setKeySequence(QKeySequence(text))

    def _on_hotkey(self, key: str, edit: QKeySequenceEdit) -> None:
        if self._loading:
            return
        seq = edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        hk = parse_hotkey(seq)
        error = None
        if hk is None:
            error = "That key combination is not supported for a global shortcut."
        elif not hk.mods and ((0x30 <= hk.vk <= 0x39) or (0x41 <= hk.vk <= 0x5A) or hk.vk in (0x20, 0x0D, 0x08, 0x09)):
            error = "Typing keys need Ctrl, Alt, Shift or Win as well."
        else:
            for other in ("record_toggle", "pause_toggle", "playback_toggle", "emergency_stop"):
                if other != key and parse_hotkey(getattr(self.s.data.hotkeys, other)) == hk:
                    error = f"Already used by “{other.replace('_', ' ')}”."
        if error:
            self.c.toast.emit(error, "warn")
            self._set_hotkey_text(key)
            return
        self.s.update("hotkeys", **{key: format_hotkey(hk)})
        self.c.apply_hotkeys()
        self.c.toast.emit(f"Shortcut set to {format_hotkey(hk)}", "ok")

    def _reset_hotkey(self, key: str) -> None:
        default = getattr(HotkeySettings(), key)
        self.s.update("hotkeys", **{key: default})
        self._set_hotkey_text(key)
        self.c.apply_hotkeys()

    # ---------------------------------------------------------------- list edits
    def _load_lists(self) -> None:
        for edit, items in ((self.proc_edit, self.s.data.privacy.excluded_processes),
                            (self.kw_edit, self.s.data.privacy.excluded_title_keywords)):
            was = edit.blockSignals(True)
            edit.setPlainText("\n".join(items))
            edit.blockSignals(was)

    def _save_lists(self) -> None:
        procs = [ln.strip() for ln in self.proc_edit.toPlainText().splitlines() if ln.strip()]
        kws = [ln.strip() for ln in self.kw_edit.toPlainText().splitlines() if ln.strip()]
        self.s.update("privacy", excluded_processes=procs, excluded_title_keywords=kws)

    # ------------------------------------------------------------------- storage
    def _browse_dir(self) -> None:
        start = self.s.data.general.recordings_dir or str(default_recordings_dir())
        d = QFileDialog.getExistingDirectory(self.window(), "Choose recordings folder", start)
        if d:
            self._set_dir(d)

    def _set_dir(self, path: str) -> None:
        self.s.update("general", recordings_dir=path)
        self.dir_edit.setText(path or str(default_recordings_dir()))
        self.c.libraryChanged.emit()

    def _reset_all(self) -> None:
        if confirm(self.window(), "Reset all settings?", "Every option returns to its default value. "
                   "Your recordings are not affected.", "Reset", danger=True):
            self.s.reset()
            self.load()
            self.c.apply_hotkeys()
            self.c.set_playback_speed(self.s.data.playback.speed)
            self.c.libraryChanged.emit()
