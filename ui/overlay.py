"""Always-on-top status pill: the unmistakable "recording / playing" indicator.

It never takes keyboard focus, can be dragged anywhere, and offers Pause / Stop
while recording and an EMERGENCY STOP while playing back.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from ui import theme
from ui.controller import AppController, AppState
from ui.theme import qcolor
from ui.widgets import ActionButton, IconButton, format_duration


class StatusOverlay(QWidget):
    def __init__(self, controller: AppController):
        super().__init__(None)
        self.c = controller
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("AutoTrace status")
        self._mode = "idle"
        self._drag: QPoint | None = None
        self._pulse = 0.0
        self._color = QColor(theme.DANGER)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(1200)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setLoopCount(-1)
        self._anim.valueChanged.connect(self._on_pulse)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(34, 8, 10, 8)
        lay.setSpacing(10)
        self.label = QLabel("REC")
        self.label.setFont(theme.ui_font(9.5, theme.QFont.Weight.Bold))
        self.timer = QLabel("00:00.0")
        self.timer.setFont(theme.mono_font(11, theme.QFont.Weight.DemiBold))
        self.detail = QLabel("")
        self.detail.setObjectName("Dim")
        self.pause_btn = IconButton("pause", "Pause / resume", 28)
        self.stop_btn = IconButton("stop", "Stop", 28, color=theme.DANGER, hover_color=theme.DANGER_HOVER)
        self.emerg_btn = ActionButton("EMERGENCY STOP", "stop", "emergency", "sm")
        for w in (self.label, self.timer, self.detail, self.pause_btn, self.stop_btn, self.emerg_btn):
            lay.addWidget(w)
        self.pause_btn.clicked.connect(self._on_pause)
        self.stop_btn.clicked.connect(self.c.stop_recording)
        self.emerg_btn.clicked.connect(self.c.emergency_stop)

        self.c.stateChanged.connect(self._on_state)
        self.c.statsChanged.connect(self._on_stats)
        self.c.playbackProgress.connect(self._on_progress)
        self.c.privacyChanged.connect(self._on_privacy)
        self._privacy_reason: str | None = None
        self._on_state(self.c.state.value)

    # ------------------------------------------------------------------ logic
    def _on_pause(self) -> None:
        if self.c.state in (AppState.RECORDING, AppState.REC_PAUSED):
            self.c.toggle_pause_recording()
        else:
            self.c.toggle_pause_playback()

    def _on_state(self, state: str) -> None:
        st = AppState(state)
        rec = st in (AppState.RECORDING, AppState.REC_PAUSED)
        play = st in (AppState.PLAYING, AppState.PLAY_PAUSED, AppState.COUNTDOWN)
        self.stop_btn.setVisible(rec)
        self.pause_btn.setVisible(rec or st in (AppState.PLAYING, AppState.PLAY_PAUSED))
        self.emerg_btn.setVisible(play)
        self.detail.setVisible(True)
        if st == AppState.RECORDING:
            self._set_mode("recording", theme.DANGER, "REC", True)
            self.detail.setText("Recording" + (" (automatic)" if self.c.automatic else ""))
        elif st == AppState.REC_PAUSED:
            self._set_mode("paused", theme.WARN, "PAUSED", False)
            self.detail.setText("Recording paused")
        elif st == AppState.COUNTDOWN:
            self._set_mode("countdown", theme.ACCENT, "STARTING", True)
            self.detail.setText("Playback starts soon")
        elif st == AppState.PLAYING:
            self._set_mode("playing", theme.ACCENT, "PLAY", True)
            self.detail.setText("Playing")
        elif st == AppState.PLAY_PAUSED:
            self._set_mode("play_paused", theme.WARN, "PAUSED", False)
            self.detail.setText("Playback paused")
        else:
            self._set_mode("idle", theme.TEXT_DIM, "", False)
            self.hide()
            return
        self._reposition_if_needed()
        self._show_if_enabled()

    def _set_mode(self, mode: str, color: str, label: str, pulse: bool) -> None:
        self._mode = mode
        self._color = QColor(color)
        self.label.setText(label)
        self.label.setStyleSheet(f"color: {QColor(color).lighter(125).name()};")
        self.timer.setText("00:00.0")
        self._privacy_reason = None
        if pulse:
            self._anim.start()
        else:
            self._anim.stop()
            self._pulse = 0.0
        self.adjustSize()
        self.update()

    def _show_if_enabled(self) -> None:
        if self.c.settings.data.general.show_overlay and self._mode != "idle":
            if not self.isVisible():
                self.show()
            self.raise_()

    def _on_stats(self, duration: float, actions: int, events: int) -> None:
        if self._mode in ("recording", "paused"):
            self.timer.setText(format_duration(duration))
            if self._privacy_reason:
                self.detail.setText(f"Sensitive input skipped")
            else:
                self.detail.setText(f"{actions:,} actions" + (" · automatic" if self.c.automatic else ""))
            self.adjustSize()

    def _on_privacy(self, reason) -> None:
        self._privacy_reason = reason

    def _on_progress(self, p) -> None:
        if self._mode in ("playing", "play_paused", "countdown"):
            if p.countdown:
                self.timer.setText(f"{p.countdown}")
                self.detail.setText("Starting… press the emergency stop to cancel")
            else:
                self.timer.setText(format_duration(p.position))
                its = f" · pass {p.iteration}/{p.iterations}" if p.iterations != 1 else ""
                if p.iterations == 0:
                    its = f" · pass {p.iteration} (loop)"
                self.detail.setText(f"{min(p.index + 1, p.total)}/{p.total} events{its}")
            self.adjustSize()

    def settings_changed(self) -> None:
        if not self.c.settings.data.general.show_overlay:
            self.hide()
        else:
            self._show_if_enabled()

    # --------------------------------------------------------------- geometry
    def _reposition_if_needed(self) -> None:
        if getattr(self, "_placed", False):
            return
        self._placed = True
        self.adjustSize()
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self.move(screen.center().x() - self.width() // 2, screen.top() + 16)

    def sizeHint(self):  # noqa: N802
        s = super().sizeHint()
        return s.expandedTo(s.__class__(260, 46))

    # --------------------------------------------------------------- painting
    def _on_pulse(self, v) -> None:
        self._pulse = float(v)
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(qcolor(self._color.name(), 0.55), 1.2))
        p.setBrush(QColor(13, 14, 18, 236))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        cx, cy = 20.0, r.height() / 2 + 1
        if self._anim.state() == QVariantAnimation.State.Running:
            c = QColor(self._color)
            c.setAlphaF(0.5 * (1 - self._pulse))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            rad = 5 + 8 * self._pulse
            p.drawEllipse(QPointF(cx, cy), rad, rad)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._color)
        p.drawEllipse(QPointF(cx, cy), 5, 5)

    # ----------------------------------------------------------------- dragging
    def mousePressEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        if self._drag is not None:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, _e) -> None:  # noqa: N802
        self._drag = None
