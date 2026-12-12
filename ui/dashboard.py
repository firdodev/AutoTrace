"""Dashboard page: record / pause / stop / playback controls, live stats, timeline."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QModelIndex, Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QButtonGroup, QGridLayout, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QScrollArea, QStackedLayout, QVBoxLayout, QWidget)

from recorder.model import CLICK, IDLE, KEY_DOWN, MOVE, SCROLL, Recording
from ui import theme
from ui.controller import AppController, AppState
from ui.dialogs import confirm, prompt_text
from ui.timeline import TimelineFilter, TimelineModel, TimelineView
from ui.widgets import (ActionButton, ActivityGraph, Card, IconButton, LiveDot, SegmentedControl, StatCard,
                        StatusBadge, Stepper, ToggleSwitch, divider, format_duration, make_label)


class DashboardPage(QWidget):
    def __init__(self, controller: AppController, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.c = controller
        self._counts = {"clicks": 0, "keys": 0, "scrolls": 0, "moves": 0, "idle": 0.0, "idle_n": 0}
        self._idle_now = False
        self._privacy_note: Optional[str] = None
        self._follow = True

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

        # ---- header -------------------------------------------------------
        head = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title_box.addWidget(make_label("Dashboard", "H1"))
        title_box.addWidget(make_label("Record your workflow once, replay it any time.", "Dim"))
        head.addLayout(title_box)
        head.addStretch(1)
        self.badge = StatusBadge()
        head.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(head)

        # ---- control card ---------------------------------------------------
        card = Card()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(28, 18, 28, 16)
        cl.setSpacing(6)
        top = QHBoxLayout()
        self.name_btn = QPushButton("No recording loaded")
        self.name_btn.setObjectName("Link")
        self.name_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.name_btn.setToolTip("Click to rename this recording")
        self.name_btn.setStyleSheet(f"QPushButton {{ color: {theme.TEXT_DIM}; font-size: 13px; text-align: left; }}"
                                    f"QPushButton:hover {{ color: {theme.TEXT}; text-decoration: none; }}")
        self.name_btn.clicked.connect(self._rename_current)
        top.addWidget(self.name_btn)
        top.addStretch(1)
        auto_lbl = make_label("Automatic mode", "Dim")
        auto_lbl.setToolTip("Records continuously until you stop it, auto-saving as it goes.")
        self.auto_toggle = ToggleSwitch(False)
        self.auto_toggle.setToolTip("Records continuously until you stop it, auto-saving as it goes.\n"
                                    "Never starts by itself – you must switch it on.")
        top.addWidget(auto_lbl)
        top.addSpacing(8)
        top.addWidget(self.auto_toggle)
        cl.addLayout(top)

        self.timer_lbl = QLabel("00:00.0")
        self.timer_lbl.setFont(theme.mono_font(40, QFont.Weight.DemiBold))
        self.timer_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sub_lbl = make_label("Ready to record", "Dim")
        self.sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.addSpacing(6)
        cl.addWidget(self.timer_lbl)
        cl.addWidget(self.sub_lbl)
        cl.addSpacing(10)

        btns = QHBoxLayout()
        btns.setSpacing(12)
        btns.addStretch(1)
        self.rec_btn = ActionButton("RECORD", "record", "record", "xl")
        self.pause_btn = ActionButton("PAUSE", "pause", "ghost", "lg")
        self.stop_btn = ActionButton("STOP", "stop", "ghost", "lg")
        self.play_btn = ActionButton("PLAYBACK", "play", "primary", "lg")
        for b in (self.rec_btn, self.pause_btn, self.stop_btn, self.play_btn):
            btns.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
        btns.addStretch(1)
        cl.addLayout(btns)
        cl.addSpacing(8)
        self.hints = make_label("", "Faint")
        self.hints.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.addWidget(self.hints)
        root.addWidget(card)

        # ---- stats ----------------------------------------------------------
        stats = QHBoxLayout()
        stats.setSpacing(14)
        self.st_status = StatCard("Status", "bolt", mono=False)
        self.st_dur = StatCard("Duration", "stopwatch")
        self.st_act = StatCard("Actions", "cursor")
        self.st_idle = StatCard("Idle time", "moon", accent=theme.WARN)
        for s in (self.st_status, self.st_dur, self.st_act, self.st_idle):
            stats.addWidget(s, 1)
        root.addLayout(stats)

        # ---- activity + playback --------------------------------------------
        act = Card()
        al = QVBoxLayout(act)
        al.setContentsMargins(20, 16, 20, 14)
        ah = QHBoxLayout()
        ah.addWidget(make_label("Live activity", "H2"))
        self.led = LiveDot()
        ah.addSpacing(6)
        ah.addWidget(self.led)
        ah.addStretch(1)
        self.rate_lbl = make_label("", "Faint")
        ah.addWidget(self.rate_lbl)
        al.addLayout(ah)
        self.graph = ActivityGraph()
        self.graph.setMinimumHeight(90)
        al.addWidget(self.graph, 1)

        pb = Card()
        pl = QVBoxLayout(pb)
        pl.setContentsMargins(20, 16, 20, 18)
        pl.setSpacing(10)
        pl.addWidget(make_label("Playback", "H2"))
        row = QHBoxLayout()
        row.addWidget(make_label("Speed", "Dim"))
        row.addStretch(1)
        self.speed = SegmentedControl([("0.5×", 0.5), ("1×", 1.0), ("2×", 2.0), ("4×", 4.0)])
        row.addWidget(self.speed)
        pl.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(make_label("Repeat", "Dim"))
        row.addStretch(1)
        self.repeat = Stepper(1, 9999, 1, 0, "×")
        row.addWidget(self.repeat)
        pl.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(make_label("Loop until stopped", "Dim"))
        row.addStretch(1)
        self.loop = ToggleSwitch(False)
        row.addWidget(self.loop)
        pl.addLayout(row)
        self.prog = QProgressBar()
        self.prog.setRange(0, 1000)
        self.prog.setTextVisible(False)
        self.prog_lbl = make_label("Not playing", "Faint")
        pl.addWidget(self.prog)
        pl.addWidget(self.prog_lbl)
        self.emerg = ActionButton("EMERGENCY STOP", "stop", "emergency", "lg")
        pl.addWidget(self.emerg)

        # ---- timeline ----------------------------------------------------------
        tl = Card()
        tv = QVBoxLayout(tl)
        tv.setContentsMargins(20, 16, 20, 12)
        tv.setSpacing(10)
        th = QHBoxLayout()
        th.addWidget(make_label("Timeline", "H2"))
        self.tl_count = make_label("", "Faint")
        th.addSpacing(8)
        th.addWidget(self.tl_count)
        th.addStretch(1)
        self._chip_group = QButtonGroup(self)
        self._chip_group.setExclusive(False)
        self._chips: dict[str, QPushButton] = {}
        for key, label in (("clicks", "Clicks"), ("keys", "Keys"), ("scroll", "Scroll"), ("moves", "Moves"),
                           ("idle", "Idle / privacy")):
            chip = QPushButton(label)
            chip.setObjectName("Chip")
            chip.setCheckable(True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            self._chips[key] = chip
            self._chip_group.addButton(chip)
            th.addWidget(chip)
        tv.addLayout(th)
        tv.addWidget(divider())
        self.model = TimelineModel(self)
        self.proxy = TimelineFilter(self)
        self.proxy.setSourceModel(self.model)
        self.view = TimelineView()
        self.view.setModel(self.proxy)
        self.view.setMinimumHeight(260)
        self.empty = make_label("", "Dim")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        holder = QWidget()
        self._stack = QStackedLayout(holder)
        self._stack.addWidget(self.view)
        self._stack.addWidget(self.empty)
        tv.addWidget(holder, 1)
        lower = QHBoxLayout()
        lower.setSpacing(14)
        lower.addWidget(tl, 3)
        side = QVBoxLayout()
        side.setSpacing(14)
        side.addWidget(pb)
        side.addWidget(act, 1)
        lower.addLayout(side, 2)
        root.addLayout(lower, 1)

        for key, chip in self._chips.items():
            chip.setChecked(key in self.proxy.enabled())
            chip.toggled.connect(lambda on, k=key: self._on_chip(k, on))
        self.proxy.rowsInserted.connect(self._after_rows_inserted)
        for sig in (self.proxy.rowsRemoved, self.proxy.modelReset, self.proxy.layoutChanged):
            sig.connect(self._update_empty)
        self.view.verticalScrollBar().valueChanged.connect(self._on_scrolled)

        # ---- wiring -------------------------------------------------------------
        self.rec_btn.clicked.connect(lambda: self.c.start_recording("manual"))
        self.pause_btn.clicked.connect(self._on_pause)
        self.stop_btn.clicked.connect(self.c.stop_all)
        self.play_btn.clicked.connect(self.request_play)
        self.emerg.clicked.connect(self.c.emergency_stop)
        self.auto_toggle.toggledByUser.connect(self._on_auto_toggled)
        self.speed.valueChanged.connect(self.c.set_playback_speed)
        self.repeat.valueChanged.connect(lambda v: self.c.settings.update("playback", repeat_count=int(v)))
        self.loop.toggledByUser.connect(lambda on: self.c.settings.update("playback", loop=on))
        self.view.doubleClicked.connect(self._on_row_double_clicked)

        self.c.stateChanged.connect(self._on_state)
        self.c.statsChanged.connect(self._on_stats)
        self.c.eventsCommitted.connect(self._on_events)
        self.c.idleChanged.connect(self._on_idle)
        self.c.privacyChanged.connect(self._on_privacy)
        self.c.playbackProgress.connect(self._on_progress)
        self.c.playbackFinished.connect(lambda *_: self._reset_progress())
        self.c.currentChanged.connect(self._on_current)
        self.c.automaticChanged.connect(self.auto_toggle.set_checked_silent)

        self.load_settings()
        self._on_state(self.c.state.value)
        self._update_empty()

    # ------------------------------------------------------------- settings
    def load_settings(self) -> None:
        pb = self.c.settings.data.playback
        self.speed.set_value(pb.speed, animate=False)
        self.repeat.set_value(pb.repeat_count)
        self.loop.set_checked_silent(pb.loop)
        hk = self.c.settings.data.hotkeys
        self.hints.setText(f"Global shortcuts   {hk.record_toggle} record/stop   ·   {hk.pause_toggle} pause   ·   "
                           f"{hk.playback_toggle} play   ·   {hk.emergency_stop} emergency stop")

    # ---------------------------------------------------------------- actions
    def _on_pause(self) -> None:
        if self.c.state in (AppState.RECORDING, AppState.REC_PAUSED):
            self.c.toggle_pause_recording()
        else:
            self.c.toggle_pause_playback()

    def request_play(self) -> None:
        rec = self.c.current
        if rec is None:
            self.c.toast.emit("Record or load a recording first.", "warn")
            return
        mismatch = self.c.screen_mismatch(rec)
        if mismatch:
            (ow, oh), (nw, nh) = mismatch
            if not confirm(self.window(), "Screen size differs",
                           f"This recording was made on a {ow}×{oh} screen but the current screen is {nw}×{nh}. "
                           "Mouse positions may not land where you expect.", "Play anyway"):
                return
        self.c.play(rec)

    def _on_auto_toggled(self, on: bool) -> None:
        if on:
            ok = confirm(self.window(), "Start Automatic Mode?",
                         "Automatic Mode records your keyboard and mouse continuously until you stop it. "
                         "A red indicator stays visible the whole time, passwords are never captured, and "
                         "the session is auto-saved as it goes.\n\nStart recording now?", "Start recording")
            if not ok:
                self.auto_toggle.set_checked_silent(False)
                return
            self.c.set_automatic(True)
        else:
            self.c.set_automatic(False)

    def _rename_current(self) -> None:
        rec = self.c.current
        if rec is None:
            return
        name = prompt_text(self.window(), "Rename recording", "Name", rec.name)
        if name:
            self.c.rename_recording(rec.id, name)

    def _on_row_double_clicked(self, _ix: QModelIndex) -> None:
        pass

    # ------------------------------------------------------------ state sync
    def _on_state(self, state: str) -> None:
        st = AppState(state)
        recording = st == AppState.RECORDING
        rec_paused = st == AppState.REC_PAUSED
        playing = st in (AppState.PLAYING, AppState.PLAY_PAUSED, AppState.COUNTDOWN)
        idle = st == AppState.IDLE
        has_rec = self.c.current is not None and self.c.current.event_count > 0

        self.rec_btn.set_pulsing(recording)
        self.rec_btn.set_label("RECORDING" if (recording or rec_paused) else "RECORD")
        self.rec_btn.setEnabled(idle)
        self.pause_btn.setEnabled(not idle and st != AppState.COUNTDOWN)
        resume = st in (AppState.REC_PAUSED, AppState.PLAY_PAUSED)
        self.pause_btn.set_label("RESUME" if resume else "PAUSE", "play" if resume else "pause")
        self.stop_btn.setEnabled(not idle)
        self.play_btn.setEnabled(idle and has_rec)
        self.emerg.setEnabled(playing)
        self.auto_toggle.setEnabled(idle or self.c.automatic)
        self.speed.setEnabled(True)
        self.repeat.setEnabled(not playing)
        self.loop.setEnabled(not playing)

        label, color, pulse = {
            AppState.IDLE: ("Ready", theme.TEXT_DIM, False),
            AppState.RECORDING: ("Recording", theme.DANGER, True),
            AppState.REC_PAUSED: ("Paused", theme.WARN, False),
            AppState.COUNTDOWN: ("Starting", theme.ACCENT, True),
            AppState.PLAYING: ("Playing", theme.ACCENT, True),
            AppState.PLAY_PAUSED: ("Playback paused", theme.WARN, False),
        }[st]
        self.badge.set_status(label, color, pulse)
        self.st_status.set_value(label)
        self.st_status.set_accent(color if st != AppState.IDLE else theme.TEXT)
        self.st_status.set_sub({
            AppState.IDLE: "Waiting for you",
            AppState.RECORDING: "Automatic mode" if self.c.automatic else "Capturing input",
            AppState.REC_PAUSED: "Not capturing",
            AppState.COUNTDOWN: "Get ready…",
            AppState.PLAYING: "Replaying input",
            AppState.PLAY_PAUSED: "Held inputs released",
        }[st])

        if st == AppState.RECORDING and self._just_started():
            self._begin_live()
        self.graph.set_active(recording)
        if idle:
            self._idle_now = False
            self._privacy_note = None
            self._show_current_stats()
            self.sub_lbl.setText("Ready to record" if not has_rec else "Recording loaded – press Playback to replay it")
        elif recording:
            self.sub_lbl.setText("Recording – your keyboard and mouse are being captured")
        elif rec_paused:
            self.sub_lbl.setText("Paused – nothing is being captured")
        elif st == AppState.COUNTDOWN:
            self.sub_lbl.setText("Playback is about to start. Use the emergency stop to cancel.")
        elif playing:
            self.sub_lbl.setText("Playing back – hands off the keyboard and mouse")
        self.timer_lbl.setStyleSheet(f"color: {theme.DANGER};" if recording else
                                     (f"color: {theme.WARN};" if rec_paused else ""))
        self._prev_state = st

    def _just_started(self) -> bool:
        return getattr(self, "_prev_state", AppState.IDLE) == AppState.IDLE

    def _begin_live(self) -> None:
        self.model.clear()
        self._counts = {"clicks": 0, "keys": 0, "scrolls": 0, "moves": 0, "idle": 0.0, "idle_n": 0}
        self.graph.reset()
        self.timer_lbl.setText("00:00.0")
        self.st_dur.set_value("00:00.0")
        self.st_act.set_value("0")
        self.st_idle.set_value("0.0 s")
        self.name_btn.setText("Recording…")
        self._follow = True

    def _show_current_stats(self) -> None:
        rec = self.c.current
        if rec is None:
            self.timer_lbl.setText("00:00.0")
            self.st_dur.set_value("–")
            self.st_act.set_value("–")
            self.st_act.set_sub("")
            self.st_idle.set_value("–")
            self.st_idle.set_sub("")
            self.name_btn.setText("No recording loaded")
            self.rate_lbl.setText("")
            return
        self.timer_lbl.setText(format_duration(rec.duration))
        self.st_dur.set_value(format_duration(rec.duration))
        self.st_act.set_value(f"{rec.action_count:,}")
        idle = sum(e.duration for e in rec.events if e.type == IDLE)
        n = sum(1 for e in rec.events if e.type == IDLE)
        self.st_idle.set_value(f"{idle:.1f} s")
        self.st_idle.set_sub(f"{n} idle period{'s' if n != 1 else ''}")
        clicks = sum(1 for e in rec.events if e.type == CLICK and e.pressed)
        keys = sum(1 for e in rec.events if e.type == KEY_DOWN and not e.rep)
        scrolls = sum(1 for e in rec.events if e.type == SCROLL)
        self.st_act.set_sub(f"{clicks} clicks · {keys} keys · {scrolls} scrolls")
        self.name_btn.setText(rec.name)
        self.rate_lbl.setText(f"{rec.event_count:,} events")

    def _on_current(self, rec: Optional[Recording]) -> None:
        if self.c.state not in (AppState.IDLE,):
            return
        self.model.set_events(rec.events if rec else [])
        self._show_current_stats()
        if rec is not None:
            self.graph.set_static(_density(rec))
        else:
            self.graph.reset()
        self.play_btn.setEnabled(rec is not None and rec.event_count > 0 and self.c.state == AppState.IDLE)
        self.view.scroll_to_end() if rec else None
        self._update_empty()
        self.sub_lbl.setText("Recording loaded – press Playback to replay it" if rec else "Ready to record")

    # ------------------------------------------------------------ live updates
    def _on_stats(self, duration: float, actions: int, events: int) -> None:
        if self.c.state not in (AppState.RECORDING, AppState.REC_PAUSED):
            return
        self.timer_lbl.setText(format_duration(duration))
        self.st_dur.set_value(format_duration(duration))
        self.st_act.set_value(f"{actions:,}")
        c = self._counts
        self.st_act.set_sub(f"{c['clicks']} clicks · {c['keys']} keys · {c['scrolls']} scrolls")
        idle_total = c["idle"]
        self.st_idle.set_value(f"{idle_total:.1f} s")
        self.st_idle.set_sub("Idle right now" if self._idle_now else f"{c['idle_n']} idle period{'s' if c['idle_n'] != 1 else ''}")
        self.rate_lbl.setText(f"{events:,} events")
        self.tl_count.setText(f"{events:,} events")
        if self._idle_now:
            self.sub_lbl.setText("Idle – waiting for activity")
        elif self._privacy_note:
            self.sub_lbl.setText(f"Sensitive input skipped – {self._privacy_note}")
        elif self.c.state == AppState.RECORDING:
            self.sub_lbl.setText("Recording – your keyboard and mouse are being captured")

    def _on_events(self, batch: list) -> None:
        if not batch:
            return
        c = self._counts
        n_activity = 0
        for e in batch:
            t = e.type
            if t == CLICK and e.pressed:
                c["clicks"] += 1
            elif t == KEY_DOWN and not e.rep:
                c["keys"] += 1
            elif t == SCROLL:
                c["scrolls"] += 1
            elif t == MOVE:
                c["moves"] += 1
            elif t == IDLE:
                c["idle"] += e.duration
                c["idle_n"] += 1
                continue
            n_activity += 1
        if self.c.state in (AppState.RECORDING, AppState.REC_PAUSED):
            self.graph.add(n_activity)
            if n_activity:
                self.led.pulse(theme.ACCENT)
            was_bottom = self._follow or self.view.at_bottom()
            self.model.append(batch)
            if was_bottom:
                QTimer.singleShot(0, self.view.scroll_to_end)

    def _on_idle(self, idle: bool) -> None:
        self._idle_now = idle
        if idle:
            self.led.pulse(theme.WARN)

    def _on_privacy(self, reason) -> None:
        self._privacy_note = reason
        if reason:
            self.led.pulse(theme.DANGER)

    # ---------------------------------------------------------------- playback
    def _on_progress(self, p) -> None:
        if p.countdown:
            self.timer_lbl.setText(str(p.countdown))
            self.prog_lbl.setText(f"Starting in {p.countdown}…")
            self.prog.setValue(0)
            return
        frac = (p.position / p.duration) if p.duration > 0 else 1.0
        self.prog.setValue(int(max(0.0, min(1.0, frac)) * 1000))
        passes = "loop" if p.iterations == 0 else f"{p.iteration}/{p.iterations}"
        self.prog_lbl.setText(f"Pass {passes} · {format_duration(p.position, False)} / "
                              f"{format_duration(p.duration, False)} · {max(0, p.index + 1):,}/{p.total:,} events")
        self.timer_lbl.setText(format_duration(p.position))
        row = self._source_row_for_index(p.index)
        if row >= 0:
            self.model.set_current(row)
            ix = self.proxy.mapFromSource(self.model.index(row))
            if ix.isValid():
                self.view.scrollTo(ix, TimelineView.ScrollHint.PositionAtCenter)

    def _source_row_for_index(self, idx: int) -> int:
        return idx if 0 <= idx < self.model.count() else -1

    def _reset_progress(self) -> None:
        self.prog.setValue(0)
        self.prog_lbl.setText("Not playing")
        self.model.set_current(-1)
        self._show_current_stats()

    # --------------------------------------------------------------- timeline UI
    def _on_chip(self, key: str, on: bool) -> None:
        self.proxy.set_category(key, on)
        self._update_empty()

    def _after_rows_inserted(self, *_a) -> None:
        self._update_empty()

    def _on_scrolled(self, v: int) -> None:
        self._follow = self.view.at_bottom()

    def _update_empty(self, *_a) -> None:
        total = self.model.count()
        shown = self.proxy.rowCount()
        self.tl_count.setText(f"{total:,} events" + (f" · {shown:,} shown" if shown != total else ""))
        if shown:
            self._stack.setCurrentIndex(0)
            return
        self._stack.setCurrentIndex(1)
        if total:
            self.empty.setText("No events match the selected filters.")
        else:
            self.empty.setText("Nothing recorded yet.\nPress RECORD and use your PC – every action shows up here.")


def _density(rec: Recording, bins: int = 90) -> list:
    if not rec.events or rec.duration <= 0:
        return [0.0]
    out = [0.0] * bins
    for e in rec.events:
        if e.type in (IDLE,):
            continue
        i = min(bins - 1, int(e.t / rec.duration * bins))
        out[i] += 1
    return out
