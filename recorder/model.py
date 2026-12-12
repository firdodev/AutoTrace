"""Data model for recorded input: :class:`Event` and :class:`Recording`.

The JSON shape is deliberately flat and forgiving. Everything that comes from
disk (library files, imports, crash journals) goes through the validating
``from_dict`` constructors, so a hand-edited or hostile file can never inject
anything other than plain numbers and short strings.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

from common.paths import APP_VERSION, RECORDING_FORMAT, RECORDING_FORMAT_VERSION

# event types -------------------------------------------------------------
MOVE = "move"
CLICK = "click"
SCROLL = "scroll"
KEY_DOWN = "key_down"
KEY_UP = "key_up"
IDLE = "idle"
REDACTED = "redacted"

EVENT_TYPES = (MOVE, CLICK, SCROLL, KEY_DOWN, KEY_UP, IDLE, REDACTED)
BUTTONS = ("left", "right", "middle", "x1", "x2")
WHEEL_DELTA = 120

MAX_EVENTS = 5_000_000
COORD_LIMIT = 200_000
NAME_LIMIT = 120


@dataclass(slots=True)
class Event:
    t: float                       # seconds since recording start (pauses excluded)
    type: str
    dt: float = 0.0                # seconds since the previous event
    x: Optional[int] = None
    y: Optional[int] = None
    button: Optional[str] = None
    pressed: Optional[bool] = None
    dx: int = 0                    # raw wheel delta, 120 == one notch
    dy: int = 0
    vk: Optional[int] = None
    sc: int = 0
    ext: bool = False
    name: str = ""
    rep: bool = False              # keyboard auto-repeat
    duration: float = 0.0          # idle length (seconds)
    reason: str = ""               # redaction reason

    # -- classification -------------------------------------------------
    @property
    def is_action(self) -> bool:
        """Counts as a user "action": button press, key press, wheel tick."""
        if self.type == CLICK:
            return bool(self.pressed)
        if self.type == KEY_DOWN:
            return not self.rep
        return self.type == SCROLL

    # -- serialisation --------------------------------------------------
    def to_dict(self) -> dict:
        d: dict[str, Any] = {"t": round(self.t, 6), "dt": round(self.dt, 6), "type": self.type}
        ty = self.type
        if ty == MOVE:
            d["x"], d["y"] = self.x, self.y
        elif ty == CLICK:
            d.update(x=self.x, y=self.y, button=self.button, pressed=bool(self.pressed))
        elif ty == SCROLL:
            d.update(x=self.x, y=self.y, dx=self.dx, dy=self.dy)
        elif ty in (KEY_DOWN, KEY_UP):
            d.update(vk=self.vk, sc=self.sc, name=self.name)
            if self.ext:
                d["ext"] = True
            if self.rep:
                d["rep"] = True
        elif ty == IDLE:
            d["duration"] = round(self.duration, 6)
        elif ty == REDACTED:
            d["reason"] = self.reason
        return d

    @staticmethod
    def from_dict(d: Any) -> "Event":
        if not isinstance(d, dict):
            raise ValueError("event must be an object")
        ty = d.get("type")
        if ty not in EVENT_TYPES:
            raise ValueError(f"unknown event type: {ty!r}")
        t = _num(d.get("t"), 0.0, 0.0, 10_000_000.0)
        ev = Event(t=t, type=ty, dt=_num(d.get("dt"), 0.0, 0.0, 10_000_000.0))
        if ty in (MOVE, CLICK, SCROLL):
            ev.x = int(_num(d.get("x"), 0, -COORD_LIMIT, COORD_LIMIT))
            ev.y = int(_num(d.get("y"), 0, -COORD_LIMIT, COORD_LIMIT))
        if ty == CLICK:
            btn = d.get("button")
            if btn not in BUTTONS:
                raise ValueError(f"unknown mouse button: {btn!r}")
            ev.button = btn
            ev.pressed = bool(d.get("pressed"))
        elif ty == SCROLL:
            ev.dx = int(_num(d.get("dx"), 0, -1_000_000, 1_000_000))
            ev.dy = int(_num(d.get("dy"), 0, -1_000_000, 1_000_000))
        elif ty in (KEY_DOWN, KEY_UP):
            vk = d.get("vk")
            if not isinstance(vk, (int, float)) or isinstance(vk, bool) or not 1 <= int(vk) <= 254:
                raise ValueError(f"invalid virtual-key code: {vk!r}")
            ev.vk = int(vk)
            ev.sc = int(_num(d.get("sc"), 0, 0, 0x1FF))
            ev.ext = bool(d.get("ext", False))
            ev.rep = bool(d.get("rep", False))
            ev.name = str(d.get("name", ""))[:32]
        elif ty == IDLE:
            ev.duration = _num(d.get("duration"), 0.0, 0.0, 10_000_000.0)
        elif ty == REDACTED:
            ev.reason = str(d.get("reason", ""))[:80]
        return ev


def _num(v: Any, default, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return default
    if v != v:  # NaN
        return default
    return max(lo, min(hi, v))


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def local_stamp(iso: str) -> str:
    """'2026-12-07 22:29' in local time from a stored UTC ISO timestamp ('' when unparsable)."""
    try:
        return datetime.fromisoformat(iso).astimezone().strftime("%Y-%m-%d %H:%M")
    except (ValueError, TypeError):
        return ""


def default_name(mode: str = "manual") -> str:
    prefix = "Auto session" if mode == "automatic" else "Recording"
    return f"{prefix} {datetime.now():%Y-%m-%d %H:%M}"


@dataclass
class Recording:
    name: str
    events: list = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: str = field(default_factory=utc_now_iso)
    duration: float = 0.0
    mode: str = "manual"           # manual | automatic | recovered | imported
    screen: tuple = (0, 0)         # (width, height) of the primary screen when recorded
    app_version: str = APP_VERSION

    # -- derived stats --------------------------------------------------
    @property
    def event_count(self) -> int:
        return len(self.events)

    @property
    def action_count(self) -> int:
        return sum(1 for e in self.events if e.is_action)

    def recompute(self) -> None:
        """Re-sort by time, rebuild ``dt`` and make ``duration`` consistent."""
        self.events.sort(key=lambda e: e.t)
        prev = 0.0
        for e in self.events:
            e.dt = max(0.0, e.t - prev)
            prev = e.t
        last = self.events[-1].t if self.events else 0.0
        self.duration = max(self.duration, last)

    # -- serialisation --------------------------------------------------
    def meta_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "created_at": self.created_at,
            "duration": round(self.duration, 3),
            "event_count": self.event_count,
            "action_count": self.action_count,
            "mode": self.mode,
            "screen": list(self.screen),
            "app_version": self.app_version,
        }

    def to_dict(self) -> dict:
        d: dict[str, Any] = {"format": RECORDING_FORMAT, "version": RECORDING_FORMAT_VERSION}
        d.update(self.meta_dict())
        d["events"] = [e.to_dict() for e in self.events]
        return d

    @staticmethod
    def from_dict(d: Any, *, new_id: bool = False) -> "Recording":
        if not isinstance(d, dict):
            raise ValueError("recording must be a JSON object")
        if d.get("format") != RECORDING_FORMAT:
            raise ValueError("not an AutoTrace recording (missing format marker)")
        ver = d.get("version")
        if not isinstance(ver, int) or ver < 1 or ver > RECORDING_FORMAT_VERSION:
            raise ValueError(f"unsupported recording version: {ver!r}")
        raw = d.get("events")
        if not isinstance(raw, list):
            raise ValueError("recording has no event list")
        if len(raw) > MAX_EVENTS:
            raise ValueError("recording is too large")
        events = [Event.from_dict(e) for e in raw]
        rid = d.get("id")
        if new_id or not isinstance(rid, str) or not _valid_id(rid):
            rid = uuid.uuid4().hex
        screen = d.get("screen") or (0, 0)
        try:
            screen = (int(screen[0]), int(screen[1]))
        except (TypeError, ValueError, IndexError):
            screen = (0, 0)
        rec = Recording(
            name=str(d.get("name") or "Untitled")[:NAME_LIMIT].strip() or "Untitled",
            events=events,
            id=rid,
            created_at=str(d.get("created_at") or utc_now_iso())[:40],
            duration=_num(d.get("duration"), 0.0, 0.0, 10_000_000.0),
            mode=str(d.get("mode") or "manual")[:20],
            screen=screen,
            app_version=str(d.get("app_version") or "")[:20],
        )
        rec.recompute()
        return rec


def _valid_id(s: str) -> bool:
    return 8 <= len(s) <= 64 and all(c.isalnum() or c in "-_" for c in s)


def summarize(events: Iterable[Event]) -> dict:
    """Counts per event type – handy for the UI and tests."""
    out: dict[str, int] = {}
    for e in events:
        out[e.type] = out.get(e.type, 0) + 1
    return out
