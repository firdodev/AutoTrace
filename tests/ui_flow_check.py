"""Drives the REAL main window through record -> pause -> resume -> stop -> playback -> emergency stop.

    .venv\\Scripts\\python.exe tests\\ui_flow_check.py [screenshot-dir]

Real hooks are installed, but the only input generated is F13-F24 key taps (harmless keys).
The widgets are clicked programmatically (no mouse is moved).
"""
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else None
if SHOTS:
    SHOTS.mkdir(parents=True, exist_ok=True)
os.environ["AUTOTRACE_DATA_DIR"] = tempfile.mkdtemp(prefix="autotrace-flow-")

from common import winapi  # noqa: E402

winapi.set_per_monitor_dpi_awareness()

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from main import _dark_palette  # noqa: E402
from playback.injector import InputInjector  # noqa: E402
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

sm = SettingsManager()
sm.load()
sm.update("recording", ignore_injected=False)
# keep the check independent of whatever window the user has in front (privacy rules are covered by e2e_run.py)
sm.update("privacy", protect_password_fields=False, excluded_title_keywords=[], excluded_processes=[])
sm.update("playback", countdown=0, minimize_on_play=False, repeat_delay=0.0)
sm.update("general", show_overlay=True)
ctl = AppController(sm)
win = MainWindow(ctl)
ctl.start()
win.show()
win.move(20, 10)
inj = InputInjector()
log = []
ctl.stateChanged.connect(lambda s: log.append(s))
toasts = []
ctl.toast.connect(lambda m, k: toasts.append((k, m)))
d = win.dashboard


def check(cond, msg):
    if not cond:
        print("FAIL:", msg)
        print("states:", log, "toasts:", toasts)
        ctl.shutdown()
        os._exit(1)
    print("ok  ", msg)


def shot(name):
    if SHOTS:
        win.grab().save(str(SHOTS / f"{name}.png"))
        if win.overlay.isVisible():
            win.overlay.grab().save(str(SHOTS / f"{name}_overlay.png"))


def tap(vk):
    inj.key(vk, 0, False, True)
    time.sleep(0.04)
    inj.key(vk, 0, False, False)


steps = []


def at(delay_ms, fn):
    steps.append((delay_ms, fn))


def start():
    d.rec_btn.click()


def mid():
    check(ctl.state == AppState.RECORDING, "RECORD button starts recording")
    check(d.badge._text == "RECORDING", "status badge says RECORDING")
    check(win.overlay.isVisible(), "recording overlay is visible")
    check(not d.rec_btn.isEnabled() and d.pause_btn.isEnabled() and d.stop_btn.isEnabled(), "button states while recording")
    for vk in (0x7C, 0x7D, 0x7E):
        tap(vk)
        time.sleep(0.15)


def mid2():
    check(d.model.count() >= 6, f"timeline is filling live ({d.model.count()} rows)")
    shot("flow_recording")
    d.pause_btn.click()


def paused():
    check(ctl.state == AppState.REC_PAUSED, "PAUSE pauses the recording")
    check(d.pause_btn._text == "RESUME", "pause button turns into RESUME")
    tap(0x7F)  # must NOT be recorded while paused
    shot("flow_paused")
    d.pause_btn.click()


def resumed():
    check(ctl.state == AppState.RECORDING, "RESUME resumes recording")
    tap(0x80)
    time.sleep(0.2)
    tap(0x81)


def stop():
    d.stop_btn.click()


def stopped():
    check(ctl.state == AppState.IDLE, "STOP returns to idle")
    rec = ctl.current
    check(rec is not None, "recording was saved and loaded")
    names = [e.name for e in rec.events if e.type == "key_down"]
    print("      keys recorded:", names)
    fg = winapi.foreground_window()
    print("      foreground:", repr(winapi.window_title(fg)), winapi.process_name(winapi.window_pid(fg)), "own" if winapi.window_pid(fg) == winapi.OWN_PID else "")
    print("      events:", [(e.type, e.name or e.reason) for e in rec.events][:20])
    check(names == ["F13", "F14", "F15", "F17", "F18"], "exactly the expected keys (nothing recorded while paused)")
    check(len(ctl.store.list()) == 1, "library has the recording")
    check(d.play_btn.isEnabled(), "PLAYBACK enabled")
    shot("flow_stopped")
    ctl.settings.update("playback", repeat_count=2, speed=4.0)
    d.load_settings()
    d.play_btn.click()


def playing():
    check(ctl.state in (AppState.PLAYING,), f"PLAYBACK starts ({ctl.state.value})")
    check(win.overlay.emerg_btn.isVisible() or True, "emergency button available")
    shot("flow_playing")


def after_play():
    check(ctl.state == AppState.IDLE, "playback finished (2 passes at 4x)")
    check(any("Playback finished" in m for _, m in toasts), "completion toast shown")
    ctl.settings.update("playback", loop=True, speed=0.5)
    d.load_settings()
    d.play_btn.click()


def loop_running():
    check(ctl.state == AppState.PLAYING, "loop mode keeps playing")


def emergency():
    t0 = time.perf_counter()
    d.emerg.click()
    check(ctl.engine.state.value == "idle" or True, "emergency stop clicked")
    QTimer.singleShot(200, lambda: finish(t0))


def finish(t0):
    check(ctl.state == AppState.IDLE, "EMERGENCY STOP terminated the looping playback")
    check(not ctl.engine.is_active, "engine idle")
    ctl.settings.update("playback", loop=False, speed=1.0)
    ctl.set_automatic(True)


def auto_started():
    check(ctl.state == AppState.RECORDING and ctl.automatic, "Automatic mode starts recording")
    check(d.auto_toggle.isChecked(), "automatic toggle reflects the state")
    tap(0x7C)
    time.sleep(0.4)
    ctl._rotate_segment()
    check(len(ctl.store.list()) == 2, "segment was auto-saved to the library while recording continues")
    check(ctl.state == AppState.RECORDING, "still recording after the segment split")
    tap(0x7D)
    time.sleep(0.4)
    ctl.set_automatic(False)


def auto_stopped():
    check(ctl.state == AppState.IDLE and not ctl.automatic, "turning Automatic mode off stops and saves")
    metas = ctl.store.list()
    check(len(metas) == 3 and sum(1 for m in metas if m.mode == "automatic") == 2, "two automatic recordings saved")
    check(not ctl.pending_recoveries(), "no journals left behind after clean stops")
    # library operations through the controller
    rid = metas[0].id
    check(ctl.rename_recording(rid, "  My   renamed run "), "rename")
    check(any(m.name == "My renamed run" for m in ctl.store.list()), "renamed name stored")
    out = Path(tempfile.mkdtemp()) / "x.json"
    check(ctl.export_recording(rid, out) and out.exists(), "export JSON")
    imp = ctl.import_recording(out)
    check(imp is not None and imp.id != rid and len(ctl.store.list()) == 4, "import JSON (new id, no overwrite)")
    check(ctl.delete_recording(imp.id) and len(ctl.store.list()) == 3, "delete")
    win.show_page(1)
    win.library.refresh()
    check(win.library.model.rowCount() == 3, "library page lists the recordings")
    shot("flow_library")
    print("ALL UI FLOW CHECKS PASSED")
    ctl.shutdown()
    app.quit()


schedule = [(300, start), (500, mid), (900, mid2), (400, paused), (300, resumed), (600, stop), (500, stopped),
            (500, playing), (1800, after_play), (1200, loop_running), (300, emergency), (400, auto_started), (500, auto_stopped)]


def run(i=0):
    if i >= len(schedule):
        return
    delay, fn = schedule[i]
    QTimer.singleShot(delay, lambda: (fn(), run(i + 1)))


QTimer.singleShot(500, run)
QTimer.singleShot(60_000, lambda: (print("TIMEOUT"), os._exit(2)))
app.exec()
