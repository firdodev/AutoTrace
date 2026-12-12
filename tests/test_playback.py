"""Playback engine tests using a fake injector (no real input is generated)."""

import threading
import time

import pytest

from playback.engine import PlaybackEngine, PlaybackOptions, PlaybackState, _schedule
from recorder.model import CLICK, IDLE, KEY_DOWN, KEY_UP, MOVE, Event, Recording


class FakeInjector:
    def __init__(self):
        self.log = []          # (perf_counter, action, args)
        self.held_keys = {}
        self.held_buttons = []
        self.released = False

    def _rec(self, *a): self.log.append((time.perf_counter(), *a))
    def move(self, x, y): self._rec("move", x, y)
    def button(self, n, p, x, y):
        self._rec("button", n, p, x, y)
        (self.held_buttons.append(n) if p else self.held_buttons.remove(n))
    def scroll(self, dx, dy, x=None, y=None): self._rec("scroll", dx, dy)
    def key(self, vk, sc, ext, p):
        self._rec("key", vk, p)
        (self.held_keys.__setitem__(vk, (sc, ext)) if p else self.held_keys.pop(vk, None))
    def snapshot(self): return (dict(self.held_keys), list(self.held_buttons))
    def release_all(self):
        held = self.snapshot()
        self.released = True
        self.held_keys.clear(); self.held_buttons.clear()
        self._rec("release_all")
        from playback.injector import HeldState
        return HeldState(held[0], held[1])
    def restore(self, held):
        for vk, (sc, ext) in held.keys.items():
            self.key(vk, sc, ext, True)


def rec_of(*events):
    r = Recording(name="t", events=list(events))
    r.recompute()
    return r


def run(engine, rec, **opts):
    done = threading.Event()
    result = {}
    engine.add_listener(on_finished=lambda reason, err: (result.update(reason=reason, err=err), done.set()))
    assert engine.play(rec, PlaybackOptions(**opts))
    return done, result


def make_engine():
    inj = FakeInjector()
    return PlaybackEngine(lambda: inj), inj


def timings(inj, action="move"):
    return [e[0] for e in inj.log if e[1] == action]


def test_original_timing_preserved():
    eng, inj = make_engine()
    rec = rec_of(Event(t=0.0, type=MOVE, x=1, y=1), Event(t=0.2, type=MOVE, x=2, y=2), Event(t=0.5, type=MOVE, x=3, y=3))
    done, res = run(eng, rec, repeat_delay=0)
    assert done.wait(3) and res["reason"] == "completed"
    t = timings(inj)
    assert t[1] - t[0] == pytest.approx(0.2, abs=0.04)
    assert t[2] - t[0] == pytest.approx(0.5, abs=0.04)


@pytest.mark.parametrize("speed,expected", [(0.5, 0.8), (2.0, 0.2), (4.0, 0.1)])
def test_speed_scaling(speed, expected):
    eng, inj = make_engine()
    rec = rec_of(Event(t=0.0, type=MOVE, x=1, y=1), Event(t=0.4, type=MOVE, x=2, y=2))
    done, _ = run(eng, rec, speed=speed)
    assert done.wait(3)
    t = timings(inj)
    assert t[1] - t[0] == pytest.approx(expected, abs=0.05)


def test_repeat_count_and_events_are_executed_in_order():
    eng, inj = make_engine()
    rec = rec_of(Event(t=0.0, type=KEY_DOWN, vk=0x41, sc=30), Event(t=0.02, type=KEY_UP, vk=0x41, sc=30),
                 Event(t=0.03, type=CLICK, x=5, y=6, button="left", pressed=True),
                 Event(t=0.04, type=CLICK, x=5, y=6, button="left", pressed=False),
                 Event(t=1.0, type=IDLE, duration=0.9))
    done, res = run(eng, rec, repeat=3, repeat_delay=0.0)
    assert done.wait(3) and res["reason"] == "completed"
    seq = [(e[1], *e[2:]) for e in inj.log if e[1] in ("key", "button")]
    assert seq == [("key", 0x41, True), ("key", 0x41, False),
                   ("button", "left", True, 5, 6), ("button", "left", False, 5, 6)] * 3


def test_loop_runs_until_stopped_and_stop_is_immediate():
    eng, inj = make_engine()
    rec = rec_of(Event(t=0.0, type=KEY_DOWN, vk=0x41), Event(t=5.0, type=KEY_UP, vk=0x41))
    done, res = run(eng, rec, loop=True, repeat_delay=0.0)
    time.sleep(0.15)
    assert eng.state == PlaybackState.PLAYING
    t0 = time.perf_counter()
    eng.stop()
    assert done.wait(1.0)
    assert time.perf_counter() - t0 < 0.2                  # woke from a 5 s wait right away
    assert res["reason"] == "stopped"
    assert inj.released and not inj.held_keys              # the held key was released
    assert eng.state == PlaybackState.IDLE


def test_pause_resume_freezes_timeline_and_releases_held_input():
    eng, inj = make_engine()
    rec = rec_of(Event(t=0.0, type=KEY_DOWN, vk=0x11, sc=29), Event(t=0.3, type=KEY_UP, vk=0x11, sc=29))
    done, _ = run(eng, rec)
    time.sleep(0.1)
    assert eng.pause() and eng.state == PlaybackState.PAUSED
    time.sleep(0.4)                                        # longer than the whole remaining recording
    assert not done.is_set()
    assert not inj.held_keys                               # ctrl was let go while paused
    eng.resume()
    assert done.wait(2)
    downs = [e for e in inj.log if e[1] == "key" and e[3] is True]
    assert len(downs) == 2                                 # original press + re-press on resume
    ups = [e for e in inj.log if e[1] == "key" and e[3] is False]
    assert ups[-1][0] - downs[0][0] >= 0.45                # remaining 0.2 s ran *after* the pause


def test_countdown_then_play_and_stop_during_countdown():
    eng, inj = make_engine()
    rec = rec_of(Event(t=0.0, type=MOVE, x=1, y=1))
    done, res = run(eng, rec, countdown=5)
    time.sleep(0.1)
    assert eng.state == PlaybackState.COUNTDOWN
    eng.stop()
    assert done.wait(1) and res["reason"] == "stopped"
    assert not timings(inj)                                # nothing was injected


def test_speed_change_midway():
    eng, inj = make_engine()
    rec = rec_of(Event(t=0.0, type=MOVE, x=1, y=1), Event(t=2.0, type=MOVE, x=2, y=2))
    done, _ = run(eng, rec)
    time.sleep(0.2)
    eng.set_speed(4.0)
    assert done.wait(2)
    t = timings(inj)
    assert t[1] - t[0] < 0.9                               # 2 s at 1x would be >2 s


def test_idle_compression_schedule():
    evs = [Event(t=0.0, type=MOVE), Event(t=10.0, type=MOVE), Event(t=10.5, type=MOVE)]
    times, length = _schedule(evs, PlaybackOptions(compress_idle=True, idle_cap=2.0))
    assert times == pytest.approx([0.0, 2.0, 2.5]) and length == pytest.approx(2.5)
    times, _ = _schedule(evs, PlaybackOptions())
    assert times == [0.0, 10.0, 10.5]


def test_injector_error_is_reported_and_input_released():
    class Boom(FakeInjector):
        def move(self, x, y): raise RuntimeError("boom")
    inj = Boom()
    eng = PlaybackEngine(lambda: inj)
    rec = rec_of(Event(t=0.0, type=KEY_DOWN, vk=0x41), Event(t=0.01, type=MOVE, x=1, y=1))
    done, res = run(eng, rec)
    assert done.wait(2) and res["reason"] == "error" and "boom" in res["err"]
    assert not inj.held_keys
