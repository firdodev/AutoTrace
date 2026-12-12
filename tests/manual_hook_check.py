"""Manual integration check with the REAL hooks and REAL injection.

Taps F24 (a key nothing uses) and replays a short cursor path. Run from the repo root:

    .venv\\Scripts\\python.exe tests\\manual_hook_check.py

Note: SetCursorPos (what pyautogui uses) does not raise low-level mouse hooks, so
*injected* moves are not observable by the recorder - real hardware moves always
are. Moves are therefore verified here by polling GetCursorPos during playback.
"""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common import winapi  # noqa: E402

winapi.set_per_monitor_dpi_awareness()

from playback import PlaybackEngine, PlaybackOptions  # noqa: E402
from playback.injector import InputInjector  # noqa: E402
from recorder import PrivacyMonitor, Recorder  # noqa: E402
from recorder.model import Event, Recording  # noqa: E402
from settings.config import AppSettings  # noqa: E402

cfg = AppSettings()
cfg.recording.ignore_injected = False      # we are injecting the input ourselves
cfg.recording.move_hz = 120

privacy = PrivacyMonitor(lambda: cfg.privacy)
rec = Recorder(lambda: cfg.recording, privacy=privacy)
inj = InputInjector()
start_pos = winapi.cursor_pos()
print("virtual screen", winapi.virtual_screen(), "start cursor", start_pos)

# ---- 1. real keyboard hook sees injected F24 --------------------------------
rec.start()
time.sleep(0.3)
inj.key(0x87, 0, False, True)
time.sleep(0.05)
inj.key(0x87, 0, False, False)
time.sleep(0.4)
out = rec.stop()
keys = [(e.type, e.vk, e.name) for e in out.events if e.type in ("key_down", "key_up")]
print("recorded", out.event_count, "events; keys:", keys)
assert [k[1] for k in keys] == [0x87, 0x87], "F24 not captured"

# ---- 2. replay a cursor path, verify by polling -----------------------------
pts = [(300, 300), (420, 360), (500, 500), (350, 450)]
path = Recording(name="t", events=[Event(t=i * 0.3, type="move", x=x, y=y) for i, (x, y) in enumerate(pts)])
path.recompute()
samples = []
stop_s = threading.Event()


def sampler():
    t0 = time.perf_counter()
    while not stop_s.is_set():
        samples.append((time.perf_counter() - t0, winapi.cursor_pos()))
        time.sleep(0.004)


th = threading.Thread(target=sampler)
th.start()
eng = PlaybackEngine()
done = []
eng.add_listener(on_finished=lambda r, e: done.append((r, e)))
eng.play(path, PlaybackOptions(speed=2.0, repeat_delay=0))
while not done:
    time.sleep(0.02)
time.sleep(0.1)
stop_s.set()
th.join()
print("replay result:", done[0])
first = {}
for t, p in samples:
    first.setdefault(p, t)
for p in pts:
    print("  reached", p, "at", round(first.get(p, -1), 3))
assert all(p in first for p in pts), "cursor path wrong"
gap = first[pts[-1]] - first[pts[0]]
print("path time at 2x:", round(gap, 3), "(expected ~0.45)")
assert 0.35 < gap < 0.6
winapi.user32.SetCursorPos(*start_pos)
print("OK")
