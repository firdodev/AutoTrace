# AutoTrace

A transparent, user-controlled **keyboard and mouse recorder and player for Windows 10/11**.
Record a workflow once, save it, and replay it at 0.5×–4× speed, repeated or looped.

* Python · PySide6 (GUI) · pynput (recording) · pyautogui (playback) · JSON storage · PyInstaller
* Dark, Linear/Raycast-style interface with a blue accent, live timeline and activity graph
* Local only: no network access, no telemetry, nothing starts with Windows, no administrator rights needed

---

## Install & run

Requires Windows 10/11 and Python **3.11 or newer** (3.12/3.13 work too – the code uses no version-specific features).

```powershell
cd D:\Projects\macrorecorder
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Shortcut: double-click **`run.bat`** – it creates the virtual environment on first use and starts the app.

### Build a standalone `.exe`

```powershell
.\build.ps1            # runs the unit tests, then -> dist\AutoTrace.exe  (single file)
.\build.ps1 -OneDir    # -> dist\AutoTrace\AutoTrace.exe  (folder, starts faster)
```

---

## Using AutoTrace

| Button | What it does |
|---|---|
| **RECORD** | Starts recording your keyboard and mouse. A red badge, the floating overlay and the red tray icon show it is active. |
| **PAUSE / RESUME** | Pauses recording (the pause is cut out of the timeline) or playback. |
| **STOP** | Stops and **saves** the recording to the library, or stops playback. |
| **PLAYBACK** | Replays the loaded recording using the speed / repeat / loop settings on the right. |
| **EMERGENCY STOP** | Terminates playback immediately and releases every key and mouse button. |

Default global shortcuts (change them in *Settings → Keyboard shortcuts*):

| Shortcut | Action |
|---|---|
| `Ctrl+Shift+F9` | Start / stop recording |
| `Ctrl+Shift+F10` | Pause / resume (recording or playback) |
| `Ctrl+Shift+F11` | Start / stop playback |
| `Ctrl+Shift+F12` | **Emergency stop** |

Shortcut key presses are never written into your recordings, and *synthetic* key presses (a replay) can never trigger a shortcut – only real keys do, so the emergency stop always works.

### Dashboard
Live timer, action counter, status, idle time, a live activity graph and a **timeline** of every event (filter by clicks, keys, scroll, moves, idle/privacy). While a recording plays back, the current event is highlighted in the timeline. Click the recording name to rename it.

### Automatic Mode
Switch on *Automatic mode* (and confirm) to record continuously until you stop it. It is **never** started automatically. It tracks idle periods, auto-saves a crash-recovery journal, and every *N* minutes (default 30) saves a finished segment to the library and keeps going.

### Library
Search, sort, rename, delete, see duration / action count / date, **load** a recording on the dashboard, **play** it directly, and **export / import** `.json` files.

### Virtual desktop (replay without touching your cursor)
Windows has one cursor per desktop session, so normal playback takes over your mouse. The **Virtual desktop** page
opens a separate Windows desktop in a window (Windows Sandbox, included with Windows 10/11 Pro). AutoTrace starts
inside it automatically, and your installed Chrome is copied in and opened. Record and replay with the AutoTrace
*inside* that window: its playback moves only the virtual desktop's cursor, so you can keep working on your own
desktop meanwhile.

* **First time**: click *Turn on Windows Sandbox*, approve the administrator prompt, wait until its window says it
  is done, and restart Windows. Virtualization must be enabled in the BIOS.
* **Shared library**: the recordings folder is shared, so recordings made inside appear in your library and the
  other way round. The AutoTrace inside keeps its own settings in `%APPDATA%\AutoTrace\sandbox\data`.
* **Emergency stop**: your emergency shortcut on your own desktop also stops playback inside the virtual desktop
  (and so does the *Stop playback inside* button).
* **Keep in mind**: don't minimize the virtual desktop window while a macro plays (other windows in front of it are
  fine); keep your mouse off that window while it plays; replay at the window size you recorded at; everything
  inside (Chrome logins, downloads) is erased when you close it. Only one virtual desktop can be open at a time.

### Settings
Mouse-movement frequency · idle threshold · autosave interval · default speed / repeat / loop / countdown · minimize to tray · recordings folder · keyboard shortcuts · privacy exclusions.

---

## Privacy & safety

AutoTrace is built so that it is always obvious when it is recording, and so that it does not capture secrets.

* **Explicit consent**: a first-run notice must be accepted. Recording only starts when you press Record, use the shortcut, or switch on Automatic Mode. It is not registered to start with Windows.
* **Always visible**: status badge, floating always-on-top overlay (with Pause / Stop) and a red tray icon.
* **Passwords are not recorded.** Keystrokes are dropped while
  * a password field has focus – classic Win32 `ES_PASSWORD` controls *and* any control that reports `IsPassword` through UI Automation (browsers, WPF, UWP, Electron, Qt…),
  * the foreground app is on the exclusion list (KeePass, 1Password, Bitwarden … – editable),
  * the window title contains a sensitive phrase (`password`, `sign in`, `login`, `credential`, … – editable).

  Only a content-free *“sensitive input skipped”* marker is stored (no character count). Key presses are held for ~150 ms and checked against focus state taken *before and after* the press, so typing the instant a field gains focus is still caught; if the checker ever stalls, keys are dropped (fail closed).
* Mouse input over AutoTrace's own windows or over an excluded app is ignored. The clipboard and screen contents are never captured.
* Data stays on this PC in `%APPDATA%\AutoTrace` (recordings are plain, readable JSON). The app never uses the network.
* Only the current Windows user's own session is observed; no administrator rights are requested.

Limits you should know about:

* Windows' secure desktop (UAC prompts, lock screen, Ctrl+Alt+Del) and *elevated* windows are invisible to a non-elevated app. That is a Windows security boundary; run AutoTrace as administrator only if you deliberately want to record elevated apps.
* Password-field detection relies on the target application exposing accessibility information. A custom-drawn field that does not (some games, remote-desktop windows, canvases) cannot be detected – add such apps to the exclusion list.
* Playback is real input injection: it types and clicks wherever the recording says. Use the countdown, keep the emergency shortcut in mind, and don't replay recordings you don't trust (imported files are validated and can only contain mouse / key events, but those events can still do anything you could do by hand).

---

## How it works

```
main.py                 entry point (DPI awareness, single instance, consent, recovery prompt)
common/                 paths, Win32 bindings (ctypes), logging
recorder/               GUI-independent recording engine
  hooks.py                pynput low-level hooks (raw vk/scancode, injected flag, raw wheel deltas)
  recorder.py             monotonic timestamps, move throttle/dedupe, pause, idle, trim hotkeys, autosave, split
  privacy.py, uia.py      sensitive-input detection (Win32 + UI Automation via ctypes COM)
  model.py, keys.py       Event / Recording (validated JSON), key names
playback/               GUI-independent playback engine
  engine.py               virtual-clock scheduler: pause/resume, speed, repeat/loop, instant stop
  injector.py             pyautogui for mouse, SendInput for keys (scan codes, extended keys)
storage/                library.py (atomic JSON files + index, import/export), journal.py (crash recovery)
settings/               config.py (validated settings), hotkeys.py (global shortcuts)
workspace/              sandbox.py: virtual desktop (Windows Sandbox .wsb + logon scripts, host->guest stop)
ui/                     PySide6 interface (theme, custom-painted widgets, pages, overlay, tray, controller)
assets/                 icon.png / icon.ico (generate_icons.py)
tests/                  unit tests + end-to-end checks
```

* **Timing**: events are stamped with `time.perf_counter()` on arrival; playback schedules every event against an absolute virtual clock, so there is no cumulative drift, pauses and speed changes just re-base the clock, and `stop()` wakes the worker instantly.
* **Threads**: two hook threads → recorder worker → Qt signals → GUI. Playback runs on its own thread. The hook callbacks only append to a queue under a short lock.
* **Mouse moves**: sampled at the configured frequency, identical consecutive positions are never stored, and the final resting position is always kept.
* **Never stuck**: replay tracks every key/button it presses and releases them on pause, stop, error and exit; recordings are balanced so a held key always gets a release.
* **Crash recovery**: the recorder appends committed events to `%APPDATA%\AutoTrace\recovery\<id>.journal.jsonl` every *autosave interval*. After a crash or power loss, the next start offers to restore it (torn last lines are tolerated).

### Recording format (JSON)

```json
{
  "format": "autotrace-recording", "version": 1,
  "id": "…", "name": "Invoice export", "created_at": "2026-12-07T21:30:00+00:00",
  "duration": 12.43, "event_count": 214, "action_count": 31, "mode": "manual", "screen": [1920, 1080],
  "events": [
    {"t": 0.512, "dt": 0.512, "type": "move",   "x": 640, "y": 360},
    {"t": 0.731, "dt": 0.219, "type": "click",  "x": 640, "y": 360, "button": "left", "pressed": true},
    {"t": 1.204, "dt": 0.473, "type": "key_down","vk": 72, "sc": 35, "name": "H"},
    {"t": 2.011, "dt": 0.807, "type": "scroll", "x": 640, "y": 360, "dx": 0, "dy": -120},
    {"t": 6.9,   "dt": 4.889, "type": "idle",   "duration": 4.8},
    {"t": 7.0,   "dt": 0.1,   "type": "redacted","reason": "password field"}
  ]
}
```

`t` = seconds since the start (pauses excluded), `dt` = seconds since the previous event, wheel deltas are raw (120 = one notch).

---

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q          # 46 unit tests (fake clock / fake injector, no real input)
```

Manual end-to-end checks that use the **real** hooks and input injection (they only touch a sandbox window or harmless F13–F24 keys):

```powershell
.\.venv\Scripts\python.exe tests\manual_hook_check.py     # hook + cursor replay timing
.\.venv\Scripts\python.exe tests\e2e_run.py               # record/replay against a sandbox window incl. a password field
.\.venv\Scripts\python.exe tests\crash_recovery_check.py  # kill the process mid-recording, recover it
.\.venv\Scripts\python.exe tests\ui_flow_check.py         # drives the real window: record/pause/stop/play/loop/emergency stop
```

## Troubleshooting

* *Nothing is recorded in one particular app* – it is probably running elevated. Run AutoTrace as administrator for that session, or accept the limitation.
* *Clicks land in the wrong place on replay* – the screen resolution/scale differs from when the recording was made; AutoTrace warns about a different screen size before playing.
* *The virtual desktop window stays black or Chrome is slow* – turn *Graphics acceleration* off or on in the
  Virtual desktop options. Chrome appears 10–40 seconds after the desktop, while it is being copied in.
* *A shortcut does nothing* – another program may have claimed it; pick a different one in Settings. Logs are in `%APPDATA%\AutoTrace\logs\autotrace.log`.
