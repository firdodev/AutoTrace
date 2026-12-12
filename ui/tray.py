"""System-tray icon whose colour always reflects the current state."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from common.paths import resource_path
from ui import theme
from ui.controller import AppController, AppState


def _tinted(base: QPixmap, dot: str | None) -> QIcon:
    px = QPixmap(base)
    if dot:
        p = QPainter(px)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        d = px.width() * 0.42
        r = QRectF(px.width() - d - 1, px.height() - d - 1, d, d)
        p.setBrush(QColor("#0A0B0E"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(r.adjusted(-2, -2, 2, 2))
        p.setBrush(QColor(dot))
        p.drawEllipse(r)
        p.end()
    return QIcon(px)


class AppTray(QSystemTrayIcon):
    def __init__(self, controller: AppController, show_window, quit_app, parent=None):
        super().__init__(parent)
        self.c = controller
        base = QPixmap(str(resource_path("assets", "icon.png"))).scaled(
            64, 64, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self._icons = {
            "idle": _tinted(base, None),
            "rec": _tinted(base, theme.DANGER),
            "paused": _tinted(base, theme.WARN),
            "play": _tinted(base, theme.OK),
        }
        self.setIcon(self._icons["idle"])
        self.setToolTip("AutoTrace")

        menu = QMenu()
        self.act_show = QAction("Open AutoTrace", menu)
        self.act_record = QAction("Start recording", menu)
        self.act_pause = QAction("Pause recording", menu)
        self.act_play = QAction("Play last recording", menu)
        self.act_stop = QAction("EMERGENCY STOP playback", menu)
        self.act_quit = QAction("Quit", menu)
        for a in (self.act_show,):
            menu.addAction(a)
        menu.addSeparator()
        for a in (self.act_record, self.act_pause, self.act_play, self.act_stop):
            menu.addAction(a)
        menu.addSeparator()
        menu.addAction(self.act_quit)
        self.setContextMenu(menu)
        self._menu = menu

        self.act_show.triggered.connect(show_window)
        self.act_quit.triggered.connect(quit_app)
        self.act_record.triggered.connect(self._toggle_record)
        self.act_pause.triggered.connect(self._toggle_pause)
        self.act_play.triggered.connect(lambda: self.c.play())
        self.act_stop.triggered.connect(self.c.emergency_stop)
        self.activated.connect(lambda reason: show_window()
                               if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                                             QSystemTrayIcon.ActivationReason.DoubleClick) else None)
        self.c.stateChanged.connect(self._on_state)
        self._on_state(self.c.state.value)

    def _toggle_record(self) -> None:
        if self.c.state == AppState.IDLE:
            self.c.start_recording("manual")
        elif self.c.state in (AppState.RECORDING, AppState.REC_PAUSED):
            self.c.stop_recording()

    def _toggle_pause(self) -> None:
        if self.c.state in (AppState.RECORDING, AppState.REC_PAUSED):
            self.c.toggle_pause_recording()
        elif self.c.state in (AppState.PLAYING, AppState.PLAY_PAUSED):
            self.c.toggle_pause_playback()

    def _on_state(self, state: str) -> None:
        st = AppState(state)
        idle = st == AppState.IDLE
        recording = st in (AppState.RECORDING, AppState.REC_PAUSED)
        playing = st in (AppState.PLAYING, AppState.PLAY_PAUSED, AppState.COUNTDOWN)
        key, tip = "idle", "AutoTrace – ready"
        if st == AppState.RECORDING:
            key, tip = "rec", "AutoTrace – RECORDING"
        elif st == AppState.REC_PAUSED:
            key, tip = "paused", "AutoTrace – recording paused"
        elif st in (AppState.PLAYING, AppState.COUNTDOWN):
            key, tip = "play", "AutoTrace – playing back"
        elif st == AppState.PLAY_PAUSED:
            key, tip = "paused", "AutoTrace – playback paused"
        self.setIcon(self._icons[key])
        self.setToolTip(tip)
        self.act_record.setText("Start recording" if idle else "Stop recording")
        self.act_record.setEnabled(idle or recording)
        self.act_pause.setEnabled(recording or st in (AppState.PLAYING, AppState.PLAY_PAUSED))
        self.act_pause.setText("Resume" if st in (AppState.REC_PAUSED, AppState.PLAY_PAUSED) else "Pause")
        self.act_play.setEnabled(idle and self.c.current is not None)
        self.act_stop.setEnabled(playing)
