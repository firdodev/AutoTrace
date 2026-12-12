"""The recording engine.

Completely independent from the GUI: it talks to the outside world through
plain callbacks and an optional *checkpoint sink* (used for crash recovery).

Pipeline
--------
``feed_*`` (hook threads)  ->  pending queue  ->  worker tick  ->  committed events

Every input is stamped with ``time.perf_counter()`` (monotonic, sub-microsecond)
the moment it arrives. Events then wait ``HOLD`` seconds in the pending queue so
the privacy checker can look at the focus state *around* each key press before
it is committed. Committing keeps strict timestamp order, so the sequence of
actions is preserved exactly.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Iterable, Optional, Protocol

from common import winapi
from recorder.keys import IGNORED_VKS, key_name
from recorder.model import (CLICK, IDLE, KEY_DOWN, KEY_UP, MOVE, REDACTED, SCROLL, Event,
                            Recording, default_name)
from recorder.privacy import PrivacyMonitor, Verdict

log = logging.getLogger(__name__)


class RecorderState(str, Enum):
    IDLE = "idle"
    RECORDING = "recording"
    PAUSED = "paused"


class CheckpointSink(Protocol):
    """Receives events while recording so a crash never loses the session."""

    def begin(self, meta: dict) -> None: ...
    def write(self, events: list) -> None: ...
    def finish(self, keep: bool) -> None: ...


@dataclass(frozen=True)
class RecorderStats:
    state: RecorderState
    duration: float
    actions: int
    events: int
    idle: bool
    mode: str


@dataclass(slots=True)
class _Pending:
    ts: float
    seq: int
    event: Event
    quick: Optional[Verdict] = None


_WAIT = object()


class Recorder:
    HOLD = 0.15                 # seconds an event waits before commit (privacy look-around)
    TICK = 0.02
    SUPPRESS_WINDOW = 0.6       # ignore hotkey keys right after start/resume
    REDACT_MARKER_GAP = 2.0
    TRIM_WINDOW = 1.5

    def __init__(self, get_settings: Callable[[], object], privacy: Optional[PrivacyMonitor] = None,
                 sink: Optional[CheckpointSink] = None, use_hooks: bool = True,
                 run_worker: bool = True, clock: Callable[[], float] = time.perf_counter,
                 screen_size: Callable[[], tuple] = winapi.primary_screen_size):
        self._settings = get_settings
        self._privacy = privacy
        self._sink = sink
        self._use_hooks = use_hooks
        self._run_worker = run_worker
        self._clock = clock
        self._screen_size = screen_size

        self._lock = threading.RLock()
        self._state = RecorderState.IDLE
        self._accepting = False
        self._hooks = None
        self._worker: Optional[threading.Thread] = None
        self._worker_stop = threading.Event()
        self._dispatch: "queue.SimpleQueue" = queue.SimpleQueue()
        self._cb_events: list = []
        self._cb_state: list = []
        self._cb_idle: list = []
        self._cb_privacy: list = []
        self._cb_error: list = []
        self._final_duration = 0.0
        self._reset("manual", None)

    # ------------------------------------------------------------------ setup
    def _reset(self, mode: str, name: Optional[str]) -> None:
        self._mode = mode
        self._name = name or default_name(mode)
        self._events: list = []
        self._pending: list = []
        self._seq = 0
        self._t0 = 0.0
        self._paused_total = 0.0
        self._pause_started = 0.0
        self._down: dict = {}                 # vk -> (sc, ext, name) for keys currently held
        self._last_pos: Optional[tuple] = None
        self._last_move_ts: Optional[float] = None
        self._coalesced: Optional[tuple] = None
        self._last_t = 0.0
        self._last_activity = 0.0
        self._idle_active = False
        self._idle_since = 0.0
        self._actions = 0
        self._saved_idx = 0
        self._last_autosave = 0.0
        self._last_redact_ts: Optional[float] = None
        self._privacy_flag = False
        self._last_privacy_ts = 0.0
        self._suppress: Optional[tuple] = None
        self._commit_out: list = []
        self._rec_id = ""
        self._created_at = ""

    def add_listener(self, on_events=None, on_state=None, on_idle=None, on_privacy=None, on_error=None) -> None:
        """Register callbacks (invoked from the recorder's worker thread)."""
        if on_events:
            self._cb_events.append(on_events)
        if on_state:
            self._cb_state.append(on_state)
        if on_idle:
            self._cb_idle.append(on_idle)
        if on_privacy:
            self._cb_privacy.append(on_privacy)
        if on_error:
            self._cb_error.append(on_error)

    # ------------------------------------------------------------- properties
    @property
    def state(self) -> RecorderState:
        return self._state

    @property
    def is_active(self) -> bool:
        return self._state != RecorderState.IDLE

    @property
    def ignore_injected(self) -> bool:
        return bool(self._settings().ignore_injected)

    @property
    def name(self) -> str:
        return self._name

    def stats(self) -> RecorderStats:
        with self._lock:
            if self._state == RecorderState.RECORDING:
                dur = self._rel(self._clock())
            elif self._state == RecorderState.PAUSED:
                dur = self._rel(self._pause_started)
            else:
                dur = self._final_duration
            return RecorderStats(self._state, max(0.0, dur), self._actions, len(self._events),
                                 self._idle_active, self._mode)

    # -------------------------------------------------------------- lifecycle
    def start(self, mode: str = "manual", name: Optional[str] = None,
              ignore_vks: Iterable[int] = ()) -> str:
        """Begin recording. *ignore_vks* are hotkey keys to drop for a moment."""
        import uuid
        with self._lock:
            if self._state != RecorderState.IDLE:
                raise RuntimeError("recorder is already running")
            self._reset(mode, name)
            self._rec_id = uuid.uuid4().hex
            from recorder.model import utc_now_iso
            self._created_at = utc_now_iso()
            now = self._clock()
            self._t0 = now
            self._last_activity = now
            self._last_autosave = now
            vks = frozenset(ignore_vks)
            if vks:
                self._suppress = (vks, now + self.SUPPRESS_WINDOW)
            self._state = RecorderState.RECORDING
            self._accepting = True
            self._final_duration = 0.0
        try:
            if self._privacy is not None:
                self._privacy.start()
            if self._sink is not None:
                try:
                    self._sink.begin({"id": self._rec_id, "name": self._name, "mode": mode,
                                      "created_at": self._created_at,
                                      "screen": list(self._screen_size())})
                except Exception:  # noqa: BLE001 - recovery is best effort
                    log.exception("checkpoint sink begin failed")
                    self._notify_error("Crash-recovery journal could not be created.")
            if self._use_hooks:
                from recorder.hooks import InputHooks
                self._hooks = InputHooks(self)
                self._hooks.start()
            if self._run_worker:
                self._worker_stop.clear()
                self._worker = threading.Thread(target=self._worker_loop, name="autotrace-recorder", daemon=True)
                self._worker.start()
        except Exception:
            with self._lock:
                self._accepting = False
                self._state = RecorderState.IDLE
            self._teardown_hooks()
            if self._privacy is not None:
                self._privacy.stop()
            if self._sink is not None:
                try:
                    self._sink.finish(False)
                except Exception:  # noqa: BLE001
                    pass
            raise
        self._emit("state", RecorderState.RECORDING)
        log.info("Recording started (%s)", mode)
        return self._rec_id

    def pause(self, trim_vks: Iterable[int] = ()) -> bool:
        with self._lock:
            if self._state != RecorderState.RECORDING:
                return False
            now = self._clock()
            self._flush_coalesced_locked(now)
            self._end_idle_locked(now)
            self._commit_locked(now, force=True)
            self._trim_tail_locked(frozenset(trim_vks), self._rel(now))
            self._pause_started = now
            self._coalesced = None
            self._state = RecorderState.PAUSED
        self._emit("state", RecorderState.PAUSED)
        return True

    def resume(self, ignore_vks: Iterable[int] = ()) -> bool:
        with self._lock:
            if self._state != RecorderState.PAUSED:
                return False
            now = self._clock()
            self._paused_total += now - self._pause_started
            self._last_activity = now
            self._last_move_ts = None
            self._coalesced = None
            vks = frozenset(ignore_vks)
            if vks:
                self._suppress = (vks, now + self.SUPPRESS_WINDOW)
            self._state = RecorderState.RECORDING
        self._emit("state", RecorderState.RECORDING)
        return True

    def stop(self, trim_vks: Iterable[int] = ()) -> Recording:
        """Stop recording and return the finished :class:`Recording`."""
        with self._lock:
            if self._state == RecorderState.IDLE:
                raise RuntimeError("recorder is not running")
            self._accepting = False
        self._teardown_hooks()
        self._stop_worker()
        with self._lock:
            end = self._clock() if self._state == RecorderState.RECORDING else self._pause_started
            self._flush_coalesced_locked(end)
            self._commit_locked(end, force=True)
            if self._idle_active:
                self._append_idle_locked(self._idle_since, end - self._idle_since)
                self._idle_active = False
            self._trim_tail_locked(frozenset(trim_vks), self._rel(end))
            duration = max(self._rel(end), self._last_t)
            self._balance_keys_locked(duration)
            rec = Recording(name=self._name, events=list(self._events), id=self._rec_id,
                            created_at=self._created_at, duration=round(duration, 6),
                            mode=self._mode, screen=tuple(self._screen_size()))
            rec.recompute()
            pending_batch = self._events[self._saved_idx:]
            self._saved_idx = len(self._events)
            self._final_duration = rec.duration
            self._state = RecorderState.IDLE
        if self._privacy is not None:
            self._privacy.stop()
        if self._sink is not None and pending_batch:
            self._safe_sink_write(pending_batch)
        self._emit("state", RecorderState.IDLE)
        self._drain_dispatch()
        log.info("Recording stopped: %d events, %.1fs", rec.event_count, rec.duration)
        return rec

    def flush_checkpoint(self) -> None:
        """Commit everything pending and write it to the sink now (used on abnormal exit)."""
        batch = None
        with self._lock:
            if self._state == RecorderState.IDLE or self._sink is None:
                return
            self._commit_locked(self._clock(), force=True)
            batch = self._events[self._saved_idx:]
            self._saved_idx = len(self._events)
        if batch:
            self._safe_sink_write(batch)

    def split(self) -> Optional[Recording]:
        """Close the current segment and keep recording into a new one (Automatic Mode)."""
        import uuid
        from recorder.model import utc_now_iso
        with self._lock:
            if self._state != RecorderState.RECORDING:
                return None
            now = self._clock()
            self._flush_coalesced_locked(now)
            self._end_idle_locked(now)
            self._commit_locked(now, force=True)
            duration = max(self._rel(now), self._last_t)
            self._balance_keys_locked(duration)
            rec = Recording(name=self._name, events=list(self._events), id=self._rec_id,
                            created_at=self._created_at, duration=round(duration, 6),
                            mode=self._mode, screen=tuple(self._screen_size()))
            rec.recompute()
            tail = self._events[self._saved_idx:]
            old_sink_needed = self._sink is not None
            # start the next segment
            mode = self._mode
            self._reset(mode, None)
            self._rec_id = uuid.uuid4().hex
            self._created_at = utc_now_iso()
            self._t0 = now
            self._last_activity = now
            self._last_autosave = now
            self._state = RecorderState.RECORDING
        if old_sink_needed:
            if tail:
                self._safe_sink_write(tail)
            try:
                self._sink.finish(False)  # type: ignore[union-attr]  # caller saves `rec` to the library
                self._sink.begin({"id": self._rec_id, "name": self._name, "mode": mode,  # type: ignore[union-attr]
                                  "created_at": self._created_at, "screen": list(self._screen_size())})
            except Exception:  # noqa: BLE001
                log.exception("checkpoint sink rotate failed")
        return rec

    # ----------------------------------------------------------------- inputs
    def feed_mouse_move(self, x: int, y: int, ts: Optional[float] = None) -> None:
        ts = self._clock() if ts is None else ts
        with self._lock:
            if not self._accepting or self._state != RecorderState.RECORDING:
                return
            s = self._settings()
            self._touch_activity_locked(ts)
            if not s.record_mouse_moves:
                return
            interval = 1.0 / max(1, int(s.move_hz))
            if self._last_move_ts is None or ts - self._last_move_ts >= interval:
                self._queue_move_locked(x, y, ts)
                self._coalesced = None
            else:
                self._coalesced = (x, y, ts)

    def feed_mouse_button(self, x: int, y: int, button: str, pressed: bool, ts: Optional[float] = None) -> None:
        ts = self._clock() if ts is None else ts
        if self._privacy is not None and self._privacy.mouse_blocked(x, y):
            return
        with self._lock:
            if not self._accepting or self._state != RecorderState.RECORDING:
                return
            self._touch_activity_locked(ts)
            self._flush_coalesced_locked(ts)
            ev = Event(t=self._rel(ts), type=CLICK, x=x, y=y, button=button, pressed=pressed)
            self._enqueue_locked(ts, ev)
            self._last_pos = (x, y)
        if pressed and self._privacy is not None:
            self._privacy.nudge()  # focus probably moved: re-sample right away

    def feed_scroll(self, x: int, y: int, dx: int, dy: int, ts: Optional[float] = None) -> None:
        ts = self._clock() if ts is None else ts
        if self._privacy is not None and self._privacy.mouse_blocked(x, y):
            return
        with self._lock:
            if not self._accepting or self._state != RecorderState.RECORDING:
                return
            s = self._settings()
            self._touch_activity_locked(ts)
            if not s.record_scroll:
                return
            self._flush_coalesced_locked(ts)
            self._enqueue_locked(ts, Event(t=self._rel(ts), type=SCROLL, x=x, y=y, dx=int(dx), dy=int(dy)))

    def feed_key(self, vk: int, sc: int, ext: bool, pressed: bool, ts: Optional[float] = None) -> None:
        if vk in IGNORED_VKS:
            return
        ts = self._clock() if ts is None else ts
        with self._lock:
            if not self._accepting or self._state != RecorderState.RECORDING:
                return
            if self._suppress is not None:
                vks, until = self._suppress
                if ts < until:
                    if vk in vks:
                        return
                else:
                    self._suppress = None
            s = self._settings()
            self._touch_activity_locked(ts)
            if not s.record_keyboard:
                return
            self._flush_coalesced_locked(ts)
            quick = self._privacy.quick_check() if (self._privacy is not None and pressed) else None
            ev = Event(t=self._rel(ts), type=KEY_DOWN if pressed else KEY_UP, vk=vk, sc=sc, ext=ext,
                       name=key_name(vk, ext))
            self._enqueue_locked(ts, ev, quick)
        if pressed and self._privacy is not None:
            self._privacy.nudge()

    # -------------------------------------------------------------- internals
    def _rel(self, ts: float) -> float:
        return ts - self._t0 - self._paused_total

    def _enqueue_locked(self, ts: float, ev: Event, quick: Optional[Verdict] = None) -> None:
        self._seq += 1
        self._pending.append(_Pending(ts, self._seq, ev, quick))

    def _touch_activity_locked(self, ts: float) -> None:
        if self._idle_active:
            self._end_idle_locked(ts)
        self._last_activity = ts

    def _end_idle_locked(self, ts: float) -> None:
        if not self._idle_active:
            return
        since = self._idle_since
        self._idle_active = False
        ev = Event(t=self._rel(since), type=IDLE, duration=max(0.0, ts - since))
        self._seq += 1
        self._pending.append(_Pending(since, self._seq, ev))
        self._emit("idle", False)

    def _append_idle_locked(self, since: float, duration: float) -> None:
        ev = Event(t=self._rel(since), type=IDLE, duration=max(0.0, duration))
        self._append_locked(ev)

    def _queue_move_locked(self, x: int, y: int, ts: float) -> None:
        if self._last_pos == (x, y):
            self._last_move_ts = ts
            return
        if self._privacy is not None and self._privacy.mouse_blocked(x, y):
            return
        self._enqueue_locked(ts, Event(t=self._rel(ts), type=MOVE, x=x, y=y))
        self._last_pos = (x, y)
        self._last_move_ts = ts

    def _flush_coalesced_locked(self, upto: float) -> None:
        if self._coalesced is not None:
            x, y, cts = self._coalesced
            self._coalesced = None
            self._queue_move_locked(x, y, cts)

    def _append_locked(self, ev: Event) -> None:
        ev.t = round(ev.t, 6)
        ev.dt = round(max(0.0, ev.t - self._last_t), 6)
        self._last_t = max(self._last_t, ev.t)
        self._events.append(ev)
        if ev.is_action:
            self._actions += 1
        self._commit_out.append(ev)

    def _decide_key_locked(self, p: _Pending, now: float, force: bool):
        ev = p.event
        if ev.type == KEY_UP:
            if ev.vk not in self._down:       # orphan release (its press was not recorded)
                return False
            del self._down[ev.vk]
            return True
        verdict = p.quick
        if verdict is None and self._privacy is not None:
            decided, verdict = self._privacy.verdict_for(p.ts, now)
            if not decided:
                if not force:
                    return _WAIT
                verdict = self._privacy.quick_check()
        if verdict is not None:
            if not verdict.silent:
                self._note_redaction_locked(ev, verdict, now)
            return False
        ev.rep = ev.vk in self._down
        self._down[ev.vk] = (ev.sc, ev.ext, ev.name)
        return True

    def _note_redaction_locked(self, ev: Event, verdict: Verdict, now: float) -> None:
        if self._last_redact_ts is None or now - self._last_redact_ts >= self.REDACT_MARKER_GAP:
            self._append_locked(Event(t=ev.t, type=REDACTED, reason=verdict.reason))
        self._last_redact_ts = now
        self._last_privacy_ts = now
        if not self._privacy_flag:
            self._privacy_flag = True
            self._emit("privacy", verdict.reason)

    def _commit_locked(self, now: float, force: bool = False) -> None:
        pend = self._pending
        if not pend:
            return
        pend.sort(key=lambda p: (p.ts, p.seq))
        self._commit_out = []
        n = 0
        for p in pend:
            if not force and now - p.ts < self.HOLD:
                break
            ev = p.event
            if ev.type in (KEY_DOWN, KEY_UP):
                res = self._decide_key_locked(p, now, force)
                if res is _WAIT:
                    break
                n += 1
                if not res:
                    continue
            else:
                n += 1
            self._append_locked(ev)
        del pend[:n]
        if self._commit_out:
            self._emit("events", self._commit_out)
            self._commit_out = []

    def _trim_tail_locked(self, trim_vks: frozenset, now_rel: float) -> None:
        """Remove the trailing hotkey key presses so they never end up in a macro."""
        if not trim_vks:
            return
        while self._events:
            e = self._events[-1]
            if e.type in (KEY_DOWN, KEY_UP) and e.vk in trim_vks and now_rel - e.t < self.TRIM_WINDOW:
                self._events.pop()
                if e.type == KEY_DOWN:
                    self._down.pop(e.vk, None)
                else:
                    self._down[e.vk] = (e.sc, e.ext, e.name)
                if e.is_action:
                    self._actions -= 1
            else:
                break
        self._saved_idx = min(self._saved_idx, len(self._events))
        self._last_t = self._events[-1].t if self._events else 0.0

    def _balance_keys_locked(self, duration: float) -> None:
        """Release every key still held so a replay can never leave one stuck."""
        for vk, (sc, ext, name) in sorted(self._down.items()):
            self._events.append(Event(t=round(duration, 6), type=KEY_UP, vk=vk, sc=sc, ext=ext, name=name))
        self._down.clear()

    # ----------------------------------------------------------------- worker
    def pump(self) -> None:
        """One worker iteration (public so tests can drive it deterministically)."""
        self._tick()
        self._drain_dispatch()

    def _worker_loop(self) -> None:
        while not self._worker_stop.wait(self.TICK):
            try:
                self.pump()
            except Exception:  # noqa: BLE001
                log.exception("recorder worker failed")

    def _stop_worker(self) -> None:
        self._worker_stop.set()
        w, self._worker = self._worker, None
        if w is not None and w is not threading.current_thread():
            w.join(timeout=2.0)

    def _teardown_hooks(self) -> None:
        h, self._hooks = self._hooks, None
        if h is not None:
            try:
                h.stop()
            except Exception:  # noqa: BLE001
                log.exception("stopping hooks failed")

    def _tick(self) -> None:
        batch = None
        with self._lock:
            now = self._clock()
            s = self._settings()
            if self._state == RecorderState.RECORDING:
                if self._coalesced is not None and self._last_move_ts is not None:
                    if now - self._last_move_ts >= 1.0 / max(1, int(s.move_hz)):
                        self._flush_coalesced_locked(now)
                if not self._idle_active and now - self._last_activity >= float(s.idle_threshold):
                    self._idle_active = True
                    self._idle_since = self._last_activity
                    self._emit("idle", True)
            self._commit_locked(now)
            if self._privacy_flag and now - self._last_privacy_ts > 1.5:
                self._privacy_flag = False
                self._emit("privacy", None)
            interval = int(s.autosave_interval)
            if (self._sink is not None and interval > 0 and self._state != RecorderState.IDLE
                    and now - self._last_autosave >= interval):
                self._last_autosave = now
                batch = self._events[self._saved_idx:]
                self._saved_idx = len(self._events)
        if batch:
            self._safe_sink_write(batch)

    def _safe_sink_write(self, batch: list) -> None:
        try:
            self._sink.write(batch)  # type: ignore[union-attr]
        except Exception:  # noqa: BLE001
            log.exception("checkpoint write failed")
            self._notify_error("Autosave failed - check free disk space.")

    # -------------------------------------------------------------- callbacks
    def _emit(self, kind: str, *args) -> None:
        self._dispatch.put((kind, args))

    def _notify_error(self, msg: str) -> None:
        self._emit("error", msg)

    def _drain_dispatch(self) -> None:
        table = {"events": self._cb_events, "state": self._cb_state, "idle": self._cb_idle,
                 "privacy": self._cb_privacy, "error": self._cb_error}
        while True:
            try:
                kind, args = self._dispatch.get_nowait()
            except queue.Empty:
                return
            for cb in list(table.get(kind, ())):
                try:
                    cb(*args)
                except Exception:  # noqa: BLE001
                    log.exception("recorder callback failed")
