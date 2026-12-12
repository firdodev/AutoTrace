"""UI smoke test: builds the real window, drives it, and saves screenshots.

    .venv\\Scripts\\python.exe tests\\ui_smoke.py [outdir]

Uses an isolated data dir. No global input hooks are installed unless recording starts
(and this script never starts recording with real hooks).
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="autotrace-shots-"))
OUT.mkdir(parents=True, exist_ok=True)
os.environ["AUTOTRACE_DATA_DIR"] = tempfile.mkdtemp(prefix="autotrace-ui-")

from common import winapi  # noqa: E402

winapi.set_per_monitor_dpi_awareness()

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from main import _dark_palette  # noqa: E402
from recorder.model import CLICK, IDLE, KEY_DOWN, KEY_UP, MOVE, REDACTED, SCROLL, Event, Recording  # noqa: E402
from settings import SettingsManager  # noqa: E402
from ui import theme  # noqa: E402
from ui.controller import AppController, AppState  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402

app = QApplication(sys.argv)
app.setStyle("Fusion")
theme.init_fonts()
app.setPalette(_dark_palette())
app.setFont(theme.ui_font(10))
app.setStyleSheet(theme.stylesheet())

settings = SettingsManager()
settings.load()
ctl = AppController(settings)
win = MainWindow(ctl)


def demo(name: str, shift: float = 0.0) -> Recording:
    ev = []
    t = 0.2
    for i in range(60):
        ev.append(Event(t=t, type=MOVE, x=200 + i * 9, y=300 + (i % 9) * 11))
        t += 0.02
    ev.append(Event(t=t, type=CLICK, x=740, y=380, button="left", pressed=True)); t += 0.07
    ev.append(Event(t=t, type=CLICK, x=740, y=380, button="left", pressed=False)); t += 0.5
    for ch, vk in (("H", 0x48), ("E", 0x45), ("L", 0x4C), ("L", 0x4C), ("O", 0x4F)):
        ev.append(Event(t=t, type=KEY_DOWN, vk=vk, sc=0x20, name=ch)); t += 0.06
        ev.append(Event(t=t, type=KEY_UP, vk=vk, sc=0x20, name=ch)); t += 0.1
    ev.append(Event(t=t, type=REDACTED, reason="password field")); t += 1.2
    ev.append(Event(t=t, type=SCROLL, x=740, y=380, dy=-240)); t += 0.4
    ev.append(Event(t=t, type=IDLE, duration=4.2)); t += 4.2
    ev.append(Event(t=t, type=SCROLL, x=740, y=380, dy=120)); t += 0.3
    r = Recording(name=name, events=ev, screen=tuple(winapi.primary_screen_size()), duration=t + 0.2)
    r.recompute()
    return r


for n in ("Invoice export routine", "Morning standup setup", "Photo batch rename"):
    ctl.store.save(demo(n))
ctl.libraryChanged.emit()

steps = []


def shot(name):
    def f():
        win.grab().save(str(OUT / f"{name}.png"))
        print("shot", name)
    return f


def go():
    win.show()
    win.move(20, 10)


def s_dash():
    rec = ctl.store.list()[0]
    ctl.load_recording(rec.id)


def s_lib():
    win.show_page(1)


def s_lib_sel():
    win.library.table.selectRow(0)


def s_vdesk():
    win.show_page(2)


def s_set():
    win.show_page(3)


def s_toast():
    win.show_page(0)
    ctl.toast.emit("Saved “Invoice export routine” – 12 actions", "ok")


def s_overlay():
    win.overlay._set_mode("recording", theme.DANGER, "REC", True)
    win.overlay.detail.setText("42 actions")
    win.overlay.timer.setText("00:12.4")
    win.overlay.show()
    win.overlay.adjustSize()
    win.overlay.grab().save(str(OUT / "overlay.png"))
    win.overlay.hide()
    print("shot overlay")


def s_done():
    app.quit()


seq = [go, shot("00_start"), s_dash, shot("01_dashboard_loaded"), s_lib, s_lib_sel, shot("02_library"), s_vdesk,
       shot("02b_virtual_desktop"), s_set, shot("03_settings"), s_toast, shot("04_toast"), s_overlay, s_done]
delay = 450


def run_next(i=0):
    if i >= len(seq):
        return
    seq[i]()
    QTimer.singleShot(delay, lambda: run_next(i + 1))


QTimer.singleShot(200, run_next)
app.exec()
print("screenshots in", OUT)
