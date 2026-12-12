"""End-to-end check: real hooks + real injection against tests/e2e_sandbox.py.

    .venv\\Scripts\\python.exe tests\\e2e_run.py

Records typing/clicking in the sandbox (including a password field), verifies the
password keystrokes were NOT recorded, then replays and verifies the sandbox ends
up in the same state. Aborts if the sandbox is not the foreground window.
"""
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from common import winapi  # noqa: E402

winapi.set_per_monitor_dpi_awareness()

from playback import PlaybackEngine, PlaybackOptions  # noqa: E402
from playback.injector import InputInjector  # noqa: E402
from recorder import PrivacyMonitor, Recorder  # noqa: E402
from settings.config import AppSettings  # noqa: E402

TITLE = sys.argv[1] if len(sys.argv) > 1 else "AutoTrace E2E Sandbox"
tmp = Path(tempfile.mkdtemp(prefix="autotrace-e2e-"))
state_f, cmd_f = tmp / "state.json", tmp / "cmd.txt"
proc = subprocess.Popen([sys.executable, str(ROOT / "tests" / "e2e_sandbox.py"), str(state_f), str(cmd_f), TITLE])


def state():
    for _ in range(50):
        try:
            return json.loads(state_f.read_text())
        except (OSError, ValueError):
            time.sleep(0.05)
    raise RuntimeError("no sandbox state")


def wait_ready():
    for _ in range(100):
        if state_f.exists() and state().get("ready"):
            return
        time.sleep(0.1)
    raise RuntimeError("sandbox did not start")


def key_press(inj, text):
    for ch in text.lower():
        vk = ord(ch.upper())
        inj.key(vk, 0, False, True)
        time.sleep(0.03)
        inj.key(vk, 0, False, False)
        time.sleep(0.04)


def fail(msg):
    print("FAIL:", msg)
    cmd_f.write_text("quit")
    time.sleep(0.5)
    proc.kill()
    sys.exit(1)


try:
    wait_ready()
    time.sleep(0.5)
    st = state()
    inj = InputInjector()
    cfg = AppSettings()
    cfg.recording.ignore_injected = False
    cfg.recording.move_hz = 120

    # focus the sandbox with a real click on its plain field
    inj.button("left", True, *st["plain_pos"])
    inj.button("left", False, *st["plain_pos"])
    time.sleep(0.4)
    if winapi.window_pid(winapi.foreground_window()) != st["pid"]:
        fail("sandbox is not the foreground window - not typing anything")
    cmd_f.write_text("reset")
    time.sleep(0.4)

    privacy = PrivacyMonitor(lambda: cfg.privacy)
    rec = Recorder(lambda: cfg.recording, privacy=privacy)
    rec.start()
    time.sleep(0.4)

    def step():
        if winapi.window_pid(winapi.foreground_window()) != st["pid"]:
            fail("focus left the sandbox mid-test")

    inj.button("left", True, *st["plain_pos"]); time.sleep(0.05); inj.button("left", False, *st["plain_pos"]); time.sleep(0.3)
    step(); key_press(inj, "hello"); time.sleep(0.3)
    inj.button("left", True, *st["button_pos"]); time.sleep(0.05); inj.button("left", False, *st["button_pos"]); time.sleep(0.3)
    inj.button("left", True, *st["button_pos"]); time.sleep(0.05); inj.button("left", False, *st["button_pos"]); time.sleep(0.3)
    inj.button("left", True, *st["secret_pos"]); time.sleep(0.05); inj.button("left", False, *st["secret_pos"]); time.sleep(0.5)
    step(); key_press(inj, "hunter"); time.sleep(0.4)          # <- must never be recorded
    inj.button("left", True, *st["plain_pos"]); time.sleep(0.05); inj.button("left", False, *st["plain_pos"]); time.sleep(0.5)
    step(); key_press(inj, "world"); time.sleep(0.6)
    out = rec.stop()

    s1 = state()
    print("sandbox after recording:", {k: s1[k] for k in ("plain", "secret", "clicks")})
    keys = [e for e in out.events if e.type == "key_down"]
    typed = "".join(e.name.lower() for e in keys)
    print("recorded", out.event_count, "events; key presses recorded:", repr(typed))
    print("event types:", sorted({e.type for e in out.events}))
    print("redaction markers:", [e.reason for e in out.events if e.type == "redacted"])
    if s1["plain"] != "helloworld" or s1["secret"] != "hunter" or s1["clicks"] != 2:
        fail(f"sandbox state unexpected during recording: {s1}")
    if typed != "helloworld":
        fail(f"recorded keys differ from expectation (password leak or missing keys): {typed!r}")
    if not any(e.type == "redacted" for e in out.events):
        fail("no redaction marker recorded")

    # --- replay ---------------------------------------------------------------
    cmd_f.write_text("reset")
    time.sleep(0.6)
    inj.button("left", True, *st["plain_pos"]); inj.button("left", False, *st["plain_pos"]); time.sleep(0.3)
    cmd_f.write_text("reset")
    time.sleep(0.5)
    eng = PlaybackEngine()
    done = []
    eng.add_listener(on_finished=lambda r, e: done.append((r, e)))
    t0 = time.perf_counter()
    eng.play(out, PlaybackOptions(speed=2.0, repeat_delay=0))
    while not done and time.perf_counter() - t0 < 30:
        time.sleep(0.05)
    time.sleep(0.5)   # let the sandbox process its queue and write its state file
    s2 = state()
    print("replay:", done, "in", round(time.perf_counter() - t0, 2), "s (recording was", round(out.duration, 2), "s at 2x)")
    print("sandbox after replay:", {k: s2[k] for k in ("plain", "secret", "clicks")})
    if not done or done[0][0] != "completed":
        fail(f"playback did not complete: {done}")
    if s2["plain"] != "helloworld" or s2["clicks"] != 2 or s2["secret"] != "":
        fail(f"replay result differs: {s2}")
    print("E2E OK")
finally:
    try:
        cmd_f.write_text("quit")
        time.sleep(0.4)
    except OSError:
        pass
    if proc.poll() is None:
        proc.kill()
