"""AutoTrace - transparent, user-controlled keyboard & mouse recorder / player for Windows."""

from __future__ import annotations

import sys

# Must run before Qt or pyautogui are imported: one DPI mode for recording *and* playback.
from common import winapi

winapi.set_per_monitor_dpi_awareness()

from PySide6.QtCore import QLockFile, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QIcon, QPalette  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from common.log import setup_logging  # noqa: E402
from common.paths import APP_NAME, app_data_dir, resource_path  # noqa: E402
from settings import CONSENT_VERSION, SettingsManager  # noqa: E402
from ui import theme  # noqa: E402
from ui.controller import AppController  # noqa: E402
from ui.dialogs import ConsentDialog  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402


def _dark_palette() -> QPalette:
    pal = QPalette()
    roles = {
        QPalette.ColorRole.Window: theme.BG, QPalette.ColorRole.WindowText: theme.TEXT,
        QPalette.ColorRole.Base: theme.SURFACE_2, QPalette.ColorRole.AlternateBase: theme.SURFACE,
        QPalette.ColorRole.Text: theme.TEXT, QPalette.ColorRole.Button: theme.SURFACE_2,
        QPalette.ColorRole.ButtonText: theme.TEXT, QPalette.ColorRole.ToolTipBase: theme.SURFACE_3,
        QPalette.ColorRole.ToolTipText: theme.TEXT, QPalette.ColorRole.Highlight: theme.ACCENT,
        QPalette.ColorRole.HighlightedText: "#FFFFFF", QPalette.ColorRole.PlaceholderText: theme.TEXT_FAINT,
        QPalette.ColorRole.Link: theme.ACCENT,
    }
    for role, value in roles.items():
        pal.setColor(role, QColor(value))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(theme.TEXT_FAINT))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(theme.TEXT_FAINT))
    return pal


def _selftest() -> int:
    """`AutoTrace.exe --selftest`: verifies every native dependency loads (used to check frozen builds)."""
    lines, ok = [], True

    def check(name, fn):
        nonlocal ok
        try:
            lines.append(f"ok    {name}: {fn()}")
        except Exception as exc:  # noqa: BLE001
            ok = False
            lines.append(f"FAIL  {name}: {exc!r}")

    def uia():
        from recorder.uia import UiaPasswordProbe
        probe = UiaPasswordProbe()
        try:
            return "available" if probe.open() else "unavailable"
        finally:
            probe.close()

    def injector():
        from playback.injector import InputInjector
        InputInjector()
        return "pyautogui + SendInput ready"

    def hooks():
        from pynput import keyboard, mouse
        keyboard.Listener(win32_event_filter=lambda m, d: False)
        mouse.Listener(win32_event_filter=lambda m, d: False)
        return "pynput win32 backends loaded"

    check("uia", uia)
    check("injector", injector)
    check("hooks", hooks)
    check("screen", lambda: winapi.primary_screen_size())

    def virtual_desktop():
        from workspace import sandbox
        return (f"layout={sandbox.app_layout()}, sandbox_installed={sandbox.sandbox_installed()}, "
                f"chrome={'found' if sandbox.find_chrome() else 'not found'}")

    check("virtual_desktop", virtual_desktop)
    out = app_data_dir() / "selftest.txt"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    if "--selftest" in argv:
        return _selftest()
    setup_logging()
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)  # lives in the tray when the window is closed
    app.setWindowIcon(QIcon(str(resource_path("assets", "icon.ico"))))
    app.setStyle("Fusion")
    theme.init_fonts()
    app.setPalette(_dark_palette())
    app.setFont(theme.ui_font(10))
    app.setStyleSheet(theme.stylesheet())

    # one instance only: two recorders fighting over the same hooks would be confusing
    lock = QLockFile(str(app_data_dir() / "autotrace.lock"))
    if not lock.tryLock(150):
        QMessageBox.information(None, APP_NAME, "AutoTrace is already running.\nLook for its icon in the system tray.")
        return 0

    settings = SettingsManager()
    settings.load()

    if settings.data.consent_version < CONSENT_VERSION:
        if ConsentDialog().exec() != ConsentDialog.DialogCode.Accepted:
            return 0
        settings.set_consent(CONSENT_VERSION)

    controller = AppController(settings)
    window = MainWindow(controller)
    controller.start()
    app.aboutToQuit.connect(controller.shutdown)

    previous_hook = sys.excepthook

    def _hook(exc_type, exc, tb):
        previous_hook(exc_type, exc, tb)
        controller.emergency_flush()  # keep what has been recorded so far

    sys.excepthook = _hook

    start_hidden = "--minimized" in argv or (settings.data.general.start_minimized and window.tray is not None)
    if not start_hidden:
        window.show()
    QTimer.singleShot(600, window.check_recovery)
    code = app.exec()
    lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
