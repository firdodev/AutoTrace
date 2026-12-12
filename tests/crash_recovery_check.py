"""Crash-recovery check through the real controller (real hooks, harmless F13-F24 keys only).

    .venv\\Scripts\\python.exe tests\\crash_recovery_check.py
"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def child(data_dir: str) -> None:
    os.environ["AUTOTRACE_DATA_DIR"] = data_dir
    from common import winapi
    winapi.set_per_monitor_dpi_awareness()
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from playback.injector import InputInjector
    from settings import SettingsManager
    from ui.controller import AppController

    app = QApplication([])
    sm = SettingsManager()
    sm.load()
    sm.update("recording", ignore_injected=False, autosave_interval=5)
    ctl = AppController(sm)
    ctl.start()
    inj = InputInjector()

    def go():
        assert ctl.start_recording("manual")
        for i in range(8):
            vk = 0x7C + i                       # F13..F20
            inj.key(vk, 0, False, True)
            time.sleep(0.05)
            inj.key(vk, 0, False, False)
            time.sleep(0.4)
        time.sleep(6.5)                          # allow the 5 s autosave to fire
        print("child: simulating crash", flush=True)
        os._exit(3)                              # no shutdown, no stop(): like a power loss

    QTimer.singleShot(300, go)
    app.exec()


def main() -> None:
    if len(sys.argv) > 2 and sys.argv[1] == "--child":
        child(sys.argv[2])
        return
    data = tempfile.mkdtemp(prefix="autotrace-crash-")
    r = subprocess.run([sys.executable, __file__, "--child", data], capture_output=True, text=True, timeout=60)
    print(r.stdout.strip(), "| child exit code:", r.returncode)
    assert r.returncode == 3, r.stderr

    os.environ["AUTOTRACE_DATA_DIR"] = data
    from PySide6.QtWidgets import QApplication
    from settings import SettingsManager
    from ui.controller import AppController

    app = QApplication([])
    sm = SettingsManager()
    sm.load()
    ctl = AppController(sm)
    pending = ctl.pending_recoveries()
    print("orphaned journals:", [p.name for p in pending])
    assert len(pending) == 1
    meta = ctl.recover(pending[0])
    assert meta is not None
    rec = ctl.store.load(meta.id)
    keys = [e.name for e in rec.events if e.type == "key_down"]
    print("recovered:", meta.name, "-", rec.event_count, "events, key presses:", keys)
    assert len(keys) >= 5, "autosave should have captured at least the first keys"
    assert not ctl.pending_recoveries()
    print("CRASH RECOVERY OK")


if __name__ == "__main__":
    main()
