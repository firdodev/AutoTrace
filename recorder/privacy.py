"""Sensitive-input protection.

AutoTrace never stores what is typed into password fields, password-manager
windows, or windows whose title looks like a credential prompt.

How it works
------------
* ``quick_check`` is a few Win32 calls (foreground window, process name, title,
  ES_PASSWORD style of the focused control). It is cheap enough for a
  low-level hook thread.
* A background poller additionally asks UI Automation whether the focused
  element ``IsPassword`` (covers browsers, WPF, UWP, Electron ...).
* Key events are held for a short window before being committed. At commit
  time the verdict is taken from poller samples taken *before and after* the
  key press, so typing into a field the instant it receives focus is still
  caught. If the checker stalls, keys are dropped (fail closed).

Dropped keystrokes leave only a content-free ``redacted`` marker.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Optional

from common import winapi
from recorder.uia import UiaPasswordProbe

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Verdict:
    kind: str          # own | app | title | field | unavailable
    reason: str
    drop_all: bool = False   # also drop mouse input (excluded applications)

    @property
    def silent(self) -> bool:
        """Own-window input is dropped without leaving a 'redacted' marker."""
        return self.kind == "own"


class PrivacyMonitor:
    POLL_INTERVAL = 0.03
    HARD_CAP = 0.6       # max time a key event waits for a verdict
    STALE_AFTER = 1.0    # poller considered stalled after this long without a sample

    def __init__(self, get_config: Callable[[], object], use_uia: bool = True,
                 clock: Callable[[], float] = time.perf_counter):
        self._get_config = get_config
        self._use_uia = use_uia
        self._clock = clock
        self._samples: deque = deque(maxlen=1024)
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._cfg_obj = None
        self._procs: frozenset = frozenset()
        self._keywords: tuple = ()
        self._protect_fields = True

    # -- configuration cache ---------------------------------------------
    def _cfg(self):
        cfg = self._get_config()
        if cfg is not self._cfg_obj:
            self._procs = frozenset(str(p).strip().lower() for p in cfg.excluded_processes if str(p).strip())
            self._keywords = tuple(str(k).strip().lower() for k in cfg.excluded_title_keywords if str(k).strip())
            self._protect_fields = bool(cfg.protect_password_fields)
            self._cfg_obj = cfg
        return cfg

    # -- lifecycle ----------------------------------------------------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._samples.clear()
        self._thread = threading.Thread(target=self._run, name="autotrace-privacy", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        t, self._thread = self._thread, None
        if t and t is not threading.current_thread():
            t.join(timeout=2.0)

    def nudge(self) -> None:
        """Ask the poller to sample again right now (focus probably changed)."""
        self._wake.set()

    # -- checks -------------------------------------------------------------
    def quick_check(self) -> Optional[Verdict]:
        """Cheap, hook-thread-safe verdict for the current foreground window."""
        self._cfg()
        info = winapi.focus_info()
        if info is None:
            return None
        if info.pid == winapi.OWN_PID:
            return Verdict("own", "AutoTrace window", True)
        name = winapi.process_name(info.pid)
        if name and name in self._procs:
            return Verdict("app", f"excluded application ({name})", True)
        if self._keywords:
            title = winapi.window_title(info.foreground).lower()
            if title and any(k in title for k in self._keywords):
                return Verdict("title", "sensitive window title", False)
        if self._protect_fields and info.is_win32_password:
            return Verdict("field", "password field", False)
        return None

    def mouse_blocked(self, x: int, y: int) -> Optional[Verdict]:
        """Mouse input over AutoTrace itself or an excluded application is ignored."""
        pid = winapi.pid_at_point(x, y)
        if pid == winapi.OWN_PID:
            return Verdict("own", "AutoTrace window", True)
        if pid and self._procs:
            name = winapi.process_name(pid)
            if name and name in self._procs:
                return Verdict("app", f"excluded application ({name})", True)
        return None

    def verdict_for(self, ts: float, now: float) -> tuple[bool, Optional[Verdict]]:
        """Decide whether a key press at *ts* must be dropped.

        Returns ``(decided, verdict)``; ``decided`` is False while we still
        wait for a poller sample taken after the key press.
        """
        samples = list(self._samples)
        before = after = None
        for s in samples:
            if s[0] >= ts:
                after = s
                break
            before = s
        if after is None:
            alive = self._thread is not None and self._thread.is_alive()
            if alive and now - ts < self.HARD_CAP:
                return False, None
            if alive:
                last_end = samples[-1][1] if samples else None
                if last_end is None or now - last_end > self.STALE_AFTER:
                    return True, Verdict("unavailable", "privacy check unavailable")
            return True, (before[2] if before else None)
        return True, after[2] or (before[2] if before else None)

    # -- poller -------------------------------------------------------------
    def _run(self) -> None:
        probe = UiaPasswordProbe() if self._use_uia else None
        if probe is not None:
            probe.open()
        try:
            while not self._stop.is_set():
                t0 = self._clock()
                verdict = None
                try:
                    verdict = self.quick_check()
                    if verdict is None and self._protect_fields and probe is not None and probe.available:
                        if probe.focused_is_password():
                            verdict = Verdict("field", "password field")
                except Exception:  # noqa: BLE001
                    log.exception("privacy poll failed")
                self._samples.append((t0, self._clock(), verdict))
                self._wake.wait(self.POLL_INTERVAL)
                self._wake.clear()
        finally:
            if probe is not None:
                probe.close()
