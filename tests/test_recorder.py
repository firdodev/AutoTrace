"""Deterministic recorder tests: a fake clock + feed_* calls (no real hooks)."""

import pytest

from recorder.model import CLICK, IDLE, KEY_DOWN, KEY_UP, MOVE, REDACTED, SCROLL
from recorder.privacy import Verdict
from recorder.recorder import Recorder, RecorderState
from settings.config import RecordingSettings


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, s):
        self.now += s


class FakePrivacy:
    """Verdict source controlled by the test."""

    def __init__(self):
        self.sensitive = None  # Verdict | None
        self.blocked_points = set()
        self.started = self.stopped = False

    def start(self): self.started = True
    def stop(self): self.stopped = True
    def nudge(self): pass
    def quick_check(self): return None
    def mouse_blocked(self, x, y): return Verdict("own", "x", True) if (x, y) in self.blocked_points else None

    def verdict_for(self, ts, now):
        return True, self.sensitive


class Sink:
    def __init__(self): self.meta = None; self.batches = []; self.kept = None
    def begin(self, meta): self.meta = meta
    def write(self, events): self.batches.append(list(events))
    def finish(self, keep): self.kept = keep


def make(settings=None, privacy=None, sink=None):
    clock = Clock()
    s = settings or RecordingSettings()
    rec = Recorder(lambda: s, privacy=privacy, sink=sink, use_hooks=False, run_worker=False,
                   clock=clock, screen_size=lambda: (1920, 1080))
    return rec, clock, s


def settle(rec, clock, seconds=0.3):
    clock.advance(seconds)
    rec.pump()


def test_timestamps_order_and_deltas():
    rec, clock, _ = make()
    rec.start()
    clock.advance(0.5); rec.feed_mouse_button(5, 5, "left", True)
    clock.advance(0.1); rec.feed_mouse_button(5, 5, "left", False)
    clock.advance(0.25); rec.feed_key(0x41, 0x1E, False, True)
    clock.advance(0.05); rec.feed_key(0x41, 0x1E, False, False)
    settle(rec, clock)
    out = rec.stop()
    types = [e.type for e in out.events]
    assert types == [CLICK, CLICK, KEY_DOWN, KEY_UP]
    assert [e.t for e in out.events] == pytest.approx([0.5, 0.6, 0.85, 0.9])
    assert [e.dt for e in out.events] == pytest.approx([0.5, 0.1, 0.25, 0.05])
    assert out.action_count == 2


def test_mouse_moves_throttled_deduped_and_last_position_kept():
    rec, clock, s = make()
    s.move_hz = 10           # one move per 100 ms
    rec.start()
    for i in range(1, 41):   # 1 kHz burst for 40 ms in a row, same spot repeated too
        clock.advance(0.001)
        rec.feed_mouse_move(100 + i, 50)
    clock.advance(0.001); rec.feed_mouse_move(140, 50)   # duplicate of last position
    settle(rec, clock, 0.4)  # tick flushes the coalesced final position
    out = rec.stop()
    moves = [e for e in out.events if e.type == MOVE]
    assert 1 <= len(moves) <= 3
    assert (moves[-1].x, moves[-1].y) == (140, 50)       # final resting position is never lost
    assert len({(m.x, m.y) for m in moves}) == len(moves)  # no duplicates


def test_pause_removes_gap_from_timeline():
    rec, clock, _ = make()
    rec.start()
    clock.advance(1.0); rec.feed_mouse_button(1, 1, "left", True)
    clock.advance(0.1); rec.feed_mouse_button(1, 1, "left", False)
    settle(rec, clock)
    assert rec.pause()
    assert rec.state == RecorderState.PAUSED
    clock.advance(30.0)
    rec.feed_mouse_button(9, 9, "left", True)            # ignored while paused
    assert rec.resume()
    clock.advance(0.5); rec.feed_mouse_button(2, 2, "right", True)
    settle(rec, clock)
    out = rec.stop()
    clicks = [e for e in out.events if e.type == CLICK]
    assert len(clicks) == 3
    assert clicks[-1].t == pytest.approx(1.1 + 0.3 + 0.5, abs=1e-6)   # 30 s pause excluded


def test_idle_period_is_recorded():
    rec, clock, s = make()
    s.idle_threshold = 2.0
    rec.start()
    clock.advance(0.1); rec.feed_mouse_button(1, 1, "left", True)
    clock.advance(2.5); rec.pump()
    assert rec.stats().idle is True
    clock.advance(1.5); rec.feed_mouse_button(1, 1, "left", False)
    settle(rec, clock)
    out = rec.stop()
    idle = [e for e in out.events if e.type == IDLE]
    assert len(idle) == 1
    assert idle[0].duration == pytest.approx(4.0, abs=0.01)
    assert [e.type for e in out.events] == [CLICK, IDLE, CLICK]


def test_trailing_idle_closed_on_stop():
    rec, clock, s = make()
    s.idle_threshold = 1.0
    rec.start()
    clock.advance(0.1); rec.feed_scroll(0, 0, 0, -120)
    clock.advance(3.0); rec.pump()
    out = rec.stop()
    assert out.events[-1].type == IDLE and out.events[-1].duration == pytest.approx(3.0, abs=0.01)
    assert out.duration == pytest.approx(3.1, abs=0.01)


def test_sensitive_keystrokes_dropped_but_timing_marker_kept():
    privacy = FakePrivacy()
    rec, clock, _ = make(privacy=privacy)
    rec.start()
    clock.advance(0.1); rec.feed_key(0x41, 0x1E, False, True); rec.feed_key(0x41, 0x1E, False, False)
    settle(rec, clock)
    privacy.sensitive = Verdict("field", "password field")
    for vk in (0x50, 0x41, 0x53, 0x53):
        clock.advance(0.05); rec.feed_key(vk, 0, False, True)
        clock.advance(0.02); rec.feed_key(vk, 0, False, False)
    settle(rec, clock)
    privacy.sensitive = None
    clock.advance(0.1); rec.feed_key(0x42, 0x30, False, True); rec.feed_key(0x42, 0x30, False, False)
    settle(rec, clock)
    out = rec.stop()
    keys = [e.vk for e in out.events if e.type in (KEY_DOWN, KEY_UP)]
    assert keys == [0x41, 0x41, 0x42, 0x42]               # nothing from the password field
    markers = [e for e in out.events if e.type == REDACTED]
    assert len(markers) == 1 and markers[0].reason == "password field"
    assert privacy.started and privacy.stopped


def test_own_window_and_excluded_mouse_ignored():
    privacy = FakePrivacy()
    privacy.blocked_points.add((7, 7))
    rec, clock, _ = make(privacy=privacy)
    rec.start()
    clock.advance(0.1); rec.feed_mouse_button(7, 7, "left", True)    # on an AutoTrace window
    clock.advance(0.1); rec.feed_mouse_button(8, 8, "left", True)
    settle(rec, clock)
    out = rec.stop()
    assert [(e.x, e.y) for e in out.events if e.type == CLICK] == [(8, 8)]


def test_hotkey_presses_trimmed_and_held_keys_released():
    rec, clock, _ = make()
    rec.start()
    clock.advance(0.2); rec.feed_mouse_button(3, 3, "left", True)
    clock.advance(0.1); rec.feed_mouse_button(3, 3, "left", False)
    clock.advance(0.3)
    rec.feed_key(0x10, 0x2A, False, True)                 # Shift held while recording (kept, then released)
    clock.advance(0.05); rec.feed_key(0x11, 0x1D, False, True)    # Ctrl   } hotkey
    clock.advance(0.01); rec.feed_key(0x78, 0x43, False, True)    # F9     } (press only)
    settle(rec, clock)
    out = rec.stop(trim_vks={0x11, 0x78})
    keys = [(e.type, e.vk) for e in out.events if e.type in (KEY_DOWN, KEY_UP)]
    assert (KEY_DOWN, 0x78) not in keys and (KEY_DOWN, 0x11) not in keys
    assert keys == [(KEY_DOWN, 0x10), (KEY_UP, 0x10)]     # shift got a balancing release


def test_start_hotkey_keys_are_ignored_briefly():
    rec, clock, _ = make()
    rec.start(ignore_vks={0x11, 0x78})
    clock.advance(0.01); rec.feed_key(0x78, 0, False, True)
    clock.advance(0.01); rec.feed_key(0x78, 0, False, False)
    clock.advance(0.9);  rec.feed_key(0x78, 0, False, True)       # window expired: recorded
    settle(rec, clock)
    out = rec.stop(trim_vks=())
    assert [e.type for e in out.events if e.type in (KEY_DOWN, KEY_UP)] == [KEY_DOWN, KEY_UP]  # + balance


def test_key_repeat_flagged_and_orphan_release_dropped():
    rec, clock, _ = make()
    rec.start()
    clock.advance(0.1); rec.feed_key(0x41, 0x1E, False, False)    # release of a key pressed before recording
    for _ in range(3):
        clock.advance(0.03); rec.feed_key(0x42, 0x30, False, True)
    clock.advance(0.03); rec.feed_key(0x42, 0x30, False, False)
    settle(rec, clock)
    out = rec.stop()
    ev = [e for e in out.events if e.type in (KEY_DOWN, KEY_UP)]
    assert [e.type for e in ev] == [KEY_DOWN, KEY_DOWN, KEY_DOWN, KEY_UP]
    assert [e.rep for e in ev[:3]] == [False, True, True]
    assert out.action_count == 1


def test_autosave_and_stop_write_everything_to_sink_and_split():
    sink = Sink()
    rec, clock, s = make(sink=sink)
    s.autosave_interval = 5
    s.idle_threshold = 100.0
    rec.start()
    assert sink.meta and sink.meta["mode"] == "manual"
    clock.advance(1); rec.feed_mouse_button(1, 1, "left", True)
    clock.advance(0.1); rec.feed_mouse_button(1, 1, "left", False)
    clock.advance(6); rec.pump()                          # autosave tick
    assert sum(len(b) for b in sink.batches) == 2
    clock.advance(0.5); rec.feed_scroll(1, 1, 0, 120)
    seg = rec.split()
    assert seg is not None and seg.event_count == 3
    assert rec.state == RecorderState.RECORDING and rec.stats().events == 0
    clock.advance(0.5); rec.feed_scroll(1, 1, 0, -120)
    settle(rec, clock)
    out = rec.stop()
    assert out.event_count == 1 and out.events[0].t == pytest.approx(0.5)
    assert out.id != seg.id


def test_settings_disable_inputs():
    rec, clock, s = make()
    s.record_mouse_moves = False; s.record_scroll = False; s.record_keyboard = False
    rec.start()
    clock.advance(0.1)
    rec.feed_mouse_move(1, 1); rec.feed_scroll(1, 1, 0, 120); rec.feed_key(0x41, 0, False, True)
    rec.feed_mouse_button(1, 1, "left", True)
    settle(rec, clock)
    out = rec.stop()
    assert [e.type for e in out.events] == [CLICK]
