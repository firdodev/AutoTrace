"""Playback engine: replays a :class:`Recording` on a background thread.

Timing
------
Events are scheduled against a *virtual clock*: ``position = base + (now - wall) * speed``.
Targets are absolute offsets from the start of the recording, so there is no
cumulative drift, original waiting times are preserved, and changing speed or
pausing just re-bases the clock.

Stopping
--------
``stop()`` sets an event that every wait observes, so the worker wakes up
immediately, and the worker releases every key/button it still holds on the way
out (also after an error).
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional

from recorder.model import CLICK, KEY_DOWN, KEY_UP, MOVE, SCROLL, Recording

log = logging.getLogger(__name__)

PLAYABLE = (MOVE, CLICK, SCROLL, KEY_DOWN, KEY_UP)


class PlaybackState(str, Enum):
    IDLE = "idle"
    COUNTDOWN = "countdown"
    PLAYING = "playing"
    PAUSED = "paused"


@dataclass
class PlaybackOptions:
    speed: float = 1.0
    repeat: int = 1
    loop: bool = False
    repeat_delay: float = 0.5
    countdown: int = 0
    compress_idle: bool = False
    idle_cap: float = 2.0


@dataclass(frozen=True)
class PlaybackProgress:
    state: PlaybackState
    iteration: int            # 1-based
    iterations: int           # 0 = endless loop
    index: int                # index into the *recording's* event list of the last executed event
    total: int                # number of playable events
    position: float           # virtual seconds into the current pass
    duration: float           # length of the current pass (idle compression applied)
    countdown: int = 0


class _Stopped(Exception):
    pass


class PlaybackEngine:
    def __init__(self, injector_factory: Optional[Callable[[], object]] = None,
                 clock: Callable[[], float] = time.perf_counter):
        self._factory = injector_factory
        self._clock = clock
        self._lock = threading.RLock()
        self._thread: Optional[threading.Thread] = None
        self._state = PlaybackState.IDLE
        self._stop = threading.Event()
        self._run = threading.Event()      # set = running, cleared = paused
        self._wake = threading.Event()
        self._speed = 1.0
        self._inj = None
        self._cb_progress: list = []
        self._cb_state: list = []
        self._cb_finished: list = []
        self._last_progress = 0.0

    # -- callbacks (invoked on the playback thread / caller thread of pause()) --
    def add_listener(self, on_progress=None, on_state=None, on_finished=None) -> None:
        if on_progress:
            self._cb_progress.append(on_progress)
        if on_state:
            self._cb_state.append(on_state)
        if on_finished:
            self._cb_finished.append(on_finished)

    @property
    def state(self) -> PlaybackState:
        return self._state

    @property
    def is_active(self) -> bool:
        return self._state != PlaybackState.IDLE

    @property
    def speed(self) -> float:
        return self._speed

    # -- control ----------------------------------------------------------------
    def play(self, rec: Recording, options: Optional[PlaybackOptions] = None) -> bool:
        opts = options or PlaybackOptions()
        with self._lock:
            if self._state != PlaybackState.IDLE:
                return False
            self._stop.clear()
            self._run.set()
            self._wake.clear()
            self._speed = max(0.05, float(opts.speed))
            self._state = PlaybackState.COUNTDOWN if opts.countdown > 0 else PlaybackState.PLAYING
            self._thread = threading.Thread(target=self._thread_main, args=(rec, opts),
                                            name="autotrace-playback", daemon=True)
        self._fire_state(self._state)
        self._thread.start()
        return True

    def pause(self) -> bool:
        with self._lock:
            if self._state not in (PlaybackState.PLAYING, PlaybackState.COUNTDOWN):
                return False
            self._run.clear()
            self._state = PlaybackState.PAUSED
        self._wake.set()
        self._fire_state(PlaybackState.PAUSED)
        return True

    def resume(self) -> bool:
        with self._lock:
            if self._state != PlaybackState.PAUSED:
                return False
            self._state = PlaybackState.PLAYING
            self._run.set()
        self._wake.set()
        self._fire_state(PlaybackState.PLAYING)
        return True

    def toggle_pause(self) -> None:
        if self._state == PlaybackState.PAUSED:
            self.resume()
        else:
            self.pause()

    def stop(self, wait: bool = False, timeout: float = 3.0) -> None:
        """Terminate playback immediately (safe to call from any thread)."""
        self._stop.set()
        self._run.set()
        self._wake.set()
        t = self._thread
        if wait and t is not None and t is not threading.current_thread():
            t.join(timeout)

    def set_speed(self, speed: float) -> None:
        self._speed = max(0.05, min(64.0, float(speed)))
        self._wake.set()

    # -- worker ------------------------------------------------------------------
    def _thread_main(self, rec: Recording, opts: PlaybackOptions) -> None:
        reason, error = "completed", None
        inj = None
        try:
            inj = self._factory() if self._factory else _default_injector()
            self._inj = inj
            events = [(i, e) for i, e in enumerate(rec.events) if e.type in PLAYABLE]
            times, length = _schedule([e for _, e in events], opts)
            if opts.countdown > 0:
                for remaining in range(int(opts.countdown), 0, -1):
                    self._progress(PlaybackProgress(self._state, 1, _iterations(opts), -1, len(events),
                                                    0.0, length, remaining), force=True)
                    self._sleep(1.0)
                with self._lock:
                    if self._state == PlaybackState.COUNTDOWN:
                        self._state = PlaybackState.PLAYING
                self._fire_state(PlaybackState.PLAYING)
            iteration = 0
            while True:
                iteration += 1
                self._play_pass(inj, events, times, length, iteration, opts)
                if not opts.loop and iteration >= max(1, opts.repeat):
                    break
                if opts.repeat_delay > 0:
                    self._sleep(opts.repeat_delay)
        except _Stopped:
            reason = "stopped"
        except Exception as exc:  # noqa: BLE001
            log.exception("playback failed")
            reason, error = "error", str(exc)
        finally:
            try:
                if inj is not None:
                    inj.release_all()
            except Exception:  # noqa: BLE001
                log.exception("final release failed")
            with self._lock:
                self._state = PlaybackState.IDLE
                self._inj = None
            self._fire_state(PlaybackState.IDLE)
            for cb in list(self._cb_finished):
                try:
                    cb(reason, error)
                except Exception:  # noqa: BLE001
                    log.exception("finished callback failed")

    def _play_pass(self, inj, events, times, length, iteration, opts) -> None:
        clock = self._clock
        total = len(events)
        iterations = _iterations(opts)
        speed = self._speed
        base_t, base_wall = 0.0, clock()
        self._progress(PlaybackProgress(self._state, iteration, iterations, -1, total, 0.0, length), force=True)
        for n, (idx, ev) in enumerate(events):
            target = times[n]
            while True:
                paused_for = self._gate(inj)
                if paused_for:
                    base_wall += paused_for
                if self._speed != speed:            # speed changed: re-base the virtual clock
                    now = clock()
                    base_t += (now - base_wall) * speed
                    base_wall, speed = now, self._speed
                remaining = target - (base_t + (clock() - base_wall) * speed)
                if remaining <= 0:
                    break
                self._wake.wait(remaining / speed)
                self._wake.clear()
            self._execute(inj, ev)
            self._progress(PlaybackProgress(self._state, iteration, iterations, idx, total,
                                            base_t + (clock() - base_wall) * speed, length))
        self._progress(PlaybackProgress(self._state, iteration, iterations, events[-1][0] if events else -1,
                                        total, length, length), force=True)

    def _execute(self, inj, ev) -> None:
        t = ev.type
        if t == MOVE:
            inj.move(ev.x, ev.y)
        elif t == CLICK:
            inj.button(ev.button, bool(ev.pressed), ev.x, ev.y)
        elif t == SCROLL:
            inj.scroll(ev.dx, ev.dy, ev.x, ev.y)
        elif t == KEY_DOWN:
            inj.key(ev.vk, ev.sc, ev.ext, True)
        elif t == KEY_UP:
            inj.key(ev.vk, ev.sc, ev.ext, False)

    def _gate(self, inj) -> float:
        """Block while paused (releasing held input). Returns seconds spent paused."""
        paused_for = 0.0
        while True:
            if self._stop.is_set():
                raise _Stopped()
            if self._run.is_set():
                return paused_for
            held = inj.release_all()
            t0 = self._clock()
            self._run.wait()
            paused_for += self._clock() - t0
            if self._stop.is_set():
                raise _Stopped()
            inj.restore(held)

    def _sleep(self, seconds: float) -> None:
        """Pausable, instantly-stoppable sleep (real time; not scaled by speed)."""
        end = self._clock() + seconds
        while True:
            paused_for = self._gate(self._inj)
            end += paused_for
            remaining = end - self._clock()
            if remaining <= 0:
                return
            self._wake.wait(remaining)
            self._wake.clear()

    # -- notifications -------------------------------------------------------------
    def _progress(self, p: PlaybackProgress, force: bool = False) -> None:
        now = self._clock()
        if not force and now - self._last_progress < 0.05:
            return
        self._last_progress = now
        for cb in list(self._cb_progress):
            try:
                cb(p)
            except Exception:  # noqa: BLE001
                log.exception("progress callback failed")

    def _fire_state(self, state: PlaybackState) -> None:
        for cb in list(self._cb_state):
            try:
                cb(state)
            except Exception:  # noqa: BLE001
                log.exception("state callback failed")


def _iterations(opts: PlaybackOptions) -> int:
    return 0 if opts.loop else max(1, int(opts.repeat))


def _default_injector():
    from playback.injector import InputInjector
    return InputInjector()


def _schedule(events: list, opts: PlaybackOptions) -> tuple[list, float]:
    """Absolute playback offsets (optionally with long idle gaps compressed)."""
    times: list[float] = []
    shift, prev = 0.0, 0.0
    for e in events:
        gap = e.t - prev
        if opts.compress_idle and gap > opts.idle_cap:
            shift += gap - opts.idle_cap
        times.append(max(0.0, e.t - shift))
        prev = e.t
    return times, (times[-1] if times else 0.0)
