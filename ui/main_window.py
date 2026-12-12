"""Main application window: sidebar navigation, pages, toasts, tray and overlay glue."""

from __future__ import annotations

import logging
from typing import Optional

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QButtonGroup, QHBoxLayout, QLabel, QMainWindow, QSystemTrayIcon,
                               QVBoxLayout, QWidget)

from common import winapi
from common.paths import APP_VERSION, resource_path
from recorder.model import local_stamp
from storage import load_journal
from ui import theme
from ui.controller import AppController, AppState
from ui.dashboard import DashboardPage
from ui.dialogs import ask_recovery, confirm
from ui.icons import draw_icon
from ui.library_page import LibraryPage
from ui.overlay import StatusOverlay
from ui.settings_page import SettingsPage
from ui.tray import AppTray
from ui.vdesk_page import VirtualDesktopPage
from ui.widgets import FadeStack, NavButton, ToastHost, make_label

log = logging.getLogger(__name__)


class _PrivacyChip(QWidget):
    """Footer badge: reassurance that everything stays on this PC."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedHeight(54)

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_icon(p, "shield", QRectF(4, 8, 18, 18), theme.qcolor(theme.OK))
        p.setPen(theme.qcolor(theme.TEXT_DIM))
        p.setFont(theme.ui_font(9.5, theme.QFont.Weight.Medium))
        p.drawText(QRectF(30, 4, self.width() - 34, 20), Qt.AlignmentFlag.AlignVCenter, "Local only")
        p.setPen(theme.qcolor(theme.TEXT_FAINT))
        p.setFont(theme.ui_font(8.5))
        p.drawText(QRectF(30, 22, self.width() - 34, 28), Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                   "Passwords are never recorded. No network access.")


class MainWindow(QMainWindow):
    def __init__(self, controller: AppController):
        super().__init__()
        self.c = controller
        self._quitting = False
        self._restore_after_play = False
        self._tray_hint_shown = False
        self.setWindowTitle("AutoTrace – Virtual desktop" if controller.is_sandbox_guest else "AutoTrace")
        self.setWindowIcon(QIcon(str(resource_path("assets", "icon.ico"))))
        self.resize(1240, 940)
        self.setMinimumSize(1020, 700)

        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- sidebar ------------------------------------------------------------
        side = QWidget()
        side.setObjectName("Sidebar")
        side.setFixedWidth(214)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(16, 20, 16, 14)
        sl.setSpacing(6)
        brand = QHBoxLayout()
        brand.setSpacing(10)
        logo = QLabel()
        px = QPixmap(str(resource_path("assets", "icon.png"))).scaled(
            34, 34, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        logo.setPixmap(px)
        logo.setFixedSize(34, 34)
        name_box = QVBoxLayout()
        name_box.setSpacing(0)
        nm = QLabel("AutoTrace")
        nm.setFont(theme.ui_font(12.5, theme.QFont.Weight.DemiBold))
        ver = make_label(f"v{APP_VERSION}", "Faint")
        name_box.addWidget(nm)
        name_box.addWidget(ver)
        brand.addWidget(logo)
        brand.addLayout(name_box)
        brand.addStretch(1)
        sl.addLayout(brand)
        sl.addSpacing(18)
        sl.addWidget(make_label("WORKSPACE", "Eyebrow"))
        sl.addSpacing(2)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav = []
        for i, (icon_name, label) in enumerate((("dashboard", "Dashboard"), ("library", "Library"),
                                                ("desktop", "Virtual desktop"), ("settings", "Settings"))):
            b = NavButton(icon_name, label)
            self.nav_group.addButton(b, i)
            sl.addWidget(b)
            self.nav.append(b)
        # inside the virtual desktop there is nothing to open: Windows Sandbox cannot nest
        self.nav[2].setVisible(not controller.is_sandbox_guest)
        sl.addStretch(1)
        sl.addWidget(_PrivacyChip())
        outer.addWidget(side)

        # ---- pages -----------------------------------------------------------------
        self.stack = FadeStack()
        self.dashboard = DashboardPage(controller)
        self.library = LibraryPage(controller)
        self.vdesk = VirtualDesktopPage(controller)
        self.settings_page = SettingsPage(controller)
        for page in (self.dashboard, self.library, self.vdesk, self.settings_page):
            self.stack.addWidget(page)
        outer.addWidget(self.stack, 1)
        self.nav_group.idClicked.connect(self.stack.fade_to)
        self.nav[0].setChecked(True)

        self.toasts = ToastHost(root)
        self.toasts.raise_()

        # ---- tray + overlay -----------------------------------------------------
        self.tray: Optional[AppTray] = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = AppTray(controller, self.show_window, self.quit_app, self)
            self.tray.show()
        self.overlay = StatusOverlay(controller)

        # ---- wiring --------------------------------------------------------------------
        controller.toast.connect(self._on_toast)
        controller.stateChanged.connect(self._on_state)
        controller.settings.on_change(self._on_settings_changed)
        self.library.playRequested.connect(self._play_from_library)
        self.library.loadRequested.connect(self._load_from_library)

    # ----------------------------------------------------------------- navigation
    def show_page(self, index: int) -> None:
        self.nav[index].setChecked(True)
        self.stack.fade_to(index)

    def _load_from_library(self, rid: str) -> None:
        if self.c.load_recording(rid):
            self.show_page(0)

    def _play_from_library(self, rid: str) -> None:
        if self.c.load_recording(rid):
            self.show_page(0)
            QTimer.singleShot(150, self.dashboard.request_play)

    # ------------------------------------------------------------------- feedback
    def _on_toast(self, text: str, kind: str) -> None:
        if self.isVisible() and not self.isMinimized():
            self.toasts.show_toast(text, kind)
        elif self.tray is not None and self.c.settings.data.general.notifications and kind in ("ok", "error", "warn"):
            icon = {"error": QSystemTrayIcon.MessageIcon.Critical, "warn": QSystemTrayIcon.MessageIcon.Warning}.get(
                kind, QSystemTrayIcon.MessageIcon.Information)
            self.tray.showMessage("AutoTrace", text, icon, 3500)

    def _on_settings_changed(self, section: str) -> None:
        self.dashboard.load_settings()
        self.overlay.settings_changed()

    def _on_state(self, state: str) -> None:
        st = AppState(state)
        playing = st in (AppState.COUNTDOWN, AppState.PLAYING)
        if playing and not self._restore_after_play and self.c.settings.data.playback.minimize_on_play \
                and self.isVisible() and not self.isMinimized():
            self._restore_after_play = True
            if self.tray is not None and self.c.settings.data.general.minimize_to_tray:
                self.hide()
            else:
                self.showMinimized()
        elif st == AppState.IDLE and self._restore_after_play:
            self._restore_after_play = False
            self.show_window()
        if st in (AppState.RECORDING,) and self.tray is not None and not self.isVisible() \
                and self.c.settings.data.general.notifications:
            self.tray.showMessage("AutoTrace is recording",
                                  "Your keyboard and mouse are being recorded. Stop from the tray icon or with "
                                  f"{self.c.settings.data.hotkeys.record_toggle}.",
                                  QSystemTrayIcon.MessageIcon.Warning, 3500)

    # ----------------------------------------------------------------- recovery
    def check_recovery(self) -> None:
        pending = self.c.pending_recoveries()
        if not pending:
            return
        items = []
        usable = []
        for path in pending:
            rec = load_journal(path)
            if rec is None:
                self.c.discard_recovery(path)
                continue
            items.append((path, rec.event_count, rec.duration, local_stamp(rec.created_at)))
            usable.append(path)
        if not usable:
            return
        if ask_recovery(self, items):
            n = sum(1 for p in usable if self.c.recover(p))
            if n:
                self.c.toast.emit(f"Recovered {n} recording{'s' if n != 1 else ''} into your library.", "ok")
        else:
            for p in usable:
                self.c.discard_recovery(p)

    # --------------------------------------------------------------- window logic
    def show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def showEvent(self, e) -> None:  # noqa: N802
        super().showEvent(e)
        winapi.style_window_chrome(int(self.winId()), (10, 11, 14), (231, 233, 237), (31, 35, 43))

    def changeEvent(self, e) -> None:  # noqa: N802
        super().changeEvent(e)
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.Type.WindowStateChange and self.isMinimized() and self.tray is not None \
                and self.c.settings.data.general.minimize_to_tray and not self._restore_after_play:
            QTimer.singleShot(0, self._hide_to_tray)

    def _hide_to_tray(self) -> None:
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.hide()
        self._tray_hint()

    def _tray_hint(self) -> None:
        if self.tray is not None and not self._tray_hint_shown and self.c.settings.data.general.notifications:
            self._tray_hint_shown = True
            self.tray.showMessage("AutoTrace is still running", "Open it again from the tray icon.",
                                  QSystemTrayIcon.MessageIcon.Information, 2500)

    def closeEvent(self, e) -> None:  # noqa: N802
        if self._quitting:
            e.accept()
            return
        if self.tray is not None and self.c.settings.data.general.close_to_tray:
            e.ignore()
            self.hide()
            self._tray_hint()
            return
        e.ignore()
        self.quit_app()

    def quit_app(self) -> None:
        if self._quitting:
            return
        if self.c.recorder.is_active:
            self.show_window()
            if not confirm(self, "Quit AutoTrace?", "A recording is in progress. It will be stopped and saved to "
                           "your library.", "Stop, save and quit"):
                return
        elif self.c.engine.is_active:
            self.c.engine.stop(wait=True)
        self._quitting = True
        self.c.shutdown()
        self.overlay.hide()
        if self.tray is not None:
            self.tray.hide()
        QApplication.quit()
