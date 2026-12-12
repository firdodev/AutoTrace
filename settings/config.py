"""Persistent, validated application settings (no GUI dependency)."""

from __future__ import annotations

import copy
import json
import logging
import os
import threading
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from common.paths import settings_file

log = logging.getLogger(__name__)

SETTINGS_VERSION = 1

PLAYBACK_SPEEDS = (0.5, 1.0, 2.0, 4.0)


def _m(lo=None, hi=None, choices=None):
    return {"min": lo, "max": hi, "choices": choices}


@dataclass
class RecordingSettings:
    move_hz: int = field(default=60, metadata=_m(5, 240))
    idle_threshold: float = field(default=3.0, metadata=_m(0.5, 3600.0))
    autosave_interval: int = field(default=30, metadata=_m(0, 3600))  # seconds, 0 = off
    record_mouse_moves: bool = True
    record_scroll: bool = True
    record_keyboard: bool = True
    ignore_injected: bool = True  # never record synthetic input (incl. our own playback)
    auto_segment_minutes: int = field(default=30, metadata=_m(0, 720))  # Automatic Mode


@dataclass
class PlaybackSettings:
    speed: float = field(default=1.0, metadata=_m(0.1, 16.0))
    repeat_count: int = field(default=1, metadata=_m(1, 100000))
    loop: bool = False
    repeat_delay: float = field(default=0.5, metadata=_m(0.0, 3600.0))
    countdown: int = field(default=3, metadata=_m(0, 30))
    minimize_on_play: bool = True
    compress_idle: bool = False
    idle_cap: float = field(default=2.0, metadata=_m(0.1, 3600.0))


@dataclass
class GeneralSettings:
    minimize_to_tray: bool = True
    close_to_tray: bool = True
    start_minimized: bool = False
    show_overlay: bool = True
    notifications: bool = True
    recordings_dir: str = ""  # empty = default %APPDATA% location


@dataclass
class HotkeySettings:
    record_toggle: str = "Ctrl+Shift+F9"
    pause_toggle: str = "Ctrl+Shift+F10"
    playback_toggle: str = "Ctrl+Shift+F11"
    emergency_stop: str = "Ctrl+Shift+F12"


DEFAULT_EXCLUDED_PROCESSES = [
    "keepass.exe", "keepassxc.exe", "1password.exe", "bitwarden.exe", "lastpass.exe",
    "dashlane.exe", "enpass.exe", "nordpass.exe", "roboform.exe", "credentialuibroker.exe",
]

DEFAULT_TITLE_KEYWORDS = [
    "password", "passcode", "passphrase", "sign in", "log in", "login", "credential",
    "authenticat", "verification code", "security code", "recovery key", "2fa",
]


@dataclass
class PrivacySettings:
    protect_password_fields: bool = True
    excluded_processes: list = field(default_factory=lambda: list(DEFAULT_EXCLUDED_PROCESSES))
    excluded_title_keywords: list = field(default_factory=lambda: list(DEFAULT_TITLE_KEYWORDS))


@dataclass
class SandboxSettings:
    """Virtual desktop (Windows Sandbox) options."""
    memory_gb: int = field(default=4, metadata=_m(2, 64))
    include_chrome: bool = True    # copy the host's Chrome into the virtual desktop
    networking: bool = True
    gpu: bool = True
    clipboard: bool = True


@dataclass
class AppSettings:
    recording: RecordingSettings = field(default_factory=RecordingSettings)
    playback: PlaybackSettings = field(default_factory=PlaybackSettings)
    general: GeneralSettings = field(default_factory=GeneralSettings)
    hotkeys: HotkeySettings = field(default_factory=HotkeySettings)
    privacy: PrivacySettings = field(default_factory=PrivacySettings)
    sandbox: SandboxSettings = field(default_factory=SandboxSettings)
    consent_version: int = 0  # >= CONSENT_VERSION once the user accepted the first-run notice
    version: int = SETTINGS_VERSION


CONSENT_VERSION = 1


# --------------------------------------------------------------------------
# (de)serialisation with coercion + clamping
# --------------------------------------------------------------------------

def _coerce(value: Any, default: Any, meta: dict) -> Any:
    try:
        if isinstance(default, bool):
            if isinstance(value, bool):
                return value
            if isinstance(value, (int, float)):
                return bool(value)
            return default
        if isinstance(default, int):
            v = int(value)
        elif isinstance(default, float):
            v = float(value)
            if v != v or v in (float("inf"), float("-inf")):
                return default
        elif isinstance(default, str):
            return str(value)[:2048]
        elif isinstance(default, list):
            if not isinstance(value, list):
                return list(default)
            out, seen = [], set()
            for item in value:
                s = str(item).strip()
                if s and s.lower() not in seen:
                    seen.add(s.lower())
                    out.append(s[:200])
            return out[:500]
        else:
            return default
    except (TypeError, ValueError):
        return default
    lo, hi = meta.get("min"), meta.get("max")
    if lo is not None:
        v = max(lo, v)
    if hi is not None:
        v = min(hi, v)
    return v


def _section_from_dict(cls, data: Any):
    obj = cls()
    if not isinstance(data, dict):
        return obj
    for f in fields(cls):
        if f.name in data:
            default = getattr(obj, f.name)
            setattr(obj, f.name, _coerce(data[f.name], default, f.metadata or {}))
    return obj


def settings_from_dict(data: Any) -> AppSettings:
    s = AppSettings()
    if not isinstance(data, dict):
        return s
    s.recording = _section_from_dict(RecordingSettings, data.get("recording"))
    s.playback = _section_from_dict(PlaybackSettings, data.get("playback"))
    s.general = _section_from_dict(GeneralSettings, data.get("general"))
    s.hotkeys = _section_from_dict(HotkeySettings, data.get("hotkeys"))
    s.privacy = _section_from_dict(PrivacySettings, data.get("privacy"))
    s.sandbox = _section_from_dict(SandboxSettings, data.get("sandbox"))
    try:
        s.consent_version = int(data.get("consent_version", 0))
    except (TypeError, ValueError):
        s.consent_version = 0
    return s


def settings_to_dict(s: AppSettings) -> dict:
    def conv(o):
        if is_dataclass(o):
            return {f.name: conv(getattr(o, f.name)) for f in fields(o)}
        if isinstance(o, list):
            return list(o)
        return o

    return conv(s)


# --------------------------------------------------------------------------
# Manager
# --------------------------------------------------------------------------

ChangeCallback = Callable[[str], None]


class SettingsManager:
    """Thread-safe load/save/update with change notification."""

    SECTIONS = ("recording", "playback", "general", "hotkeys", "privacy", "sandbox")

    def __init__(self, path: Optional[Path] = None):
        self._path = Path(path) if path else settings_file()
        self._lock = threading.RLock()
        self.data = AppSettings()
        self._listeners: list[ChangeCallback] = []

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> AppSettings:
        with self._lock:
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                self.data = settings_from_dict(raw)
            except FileNotFoundError:
                self.data = AppSettings()
            except (OSError, ValueError) as exc:
                log.warning("Settings file unreadable (%s); using defaults", exc)
                try:
                    os.replace(self._path, self._path.with_suffix(".json.bak"))
                except OSError:
                    pass
                self.data = AppSettings()
            return self.data

    def save(self) -> None:
        with self._lock:
            payload = json.dumps(settings_to_dict(self.data), indent=2)
            tmp = self._path.with_suffix(".json.tmp")
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with open(tmp, "w", encoding="utf-8") as fh:
                    fh.write(payload)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp, self._path)
            except OSError as exc:
                log.error("Could not save settings: %s", exc)

    def snapshot(self) -> AppSettings:
        with self._lock:
            return copy.deepcopy(self.data)

    def on_change(self, cb: ChangeCallback) -> None:
        self._listeners.append(cb)

    def update(self, section: str, **values: Any) -> None:
        """Replace values inside one section (validated) and persist."""
        if section not in self.SECTIONS:
            raise KeyError(section)
        with self._lock:
            current = getattr(self.data, section)
            merged = settings_to_dict_section(current)
            merged.update(values)
            new = _section_from_dict(type(current), merged)
            setattr(self.data, section, new)  # atomic swap for readers
            self.save()
        self._notify(section)

    def set_consent(self, version: int) -> None:
        with self._lock:
            self.data.consent_version = version
            self.save()

    def reset(self, section: Optional[str] = None) -> None:
        with self._lock:
            if section is None:
                self.data = AppSettings(consent_version=self.data.consent_version)
            else:
                setattr(self.data, section, type(getattr(self.data, section))())
            self.save()
        self._notify(section or "all")

    def _notify(self, section: str) -> None:
        for cb in list(self._listeners):
            try:
                cb(section)
            except Exception:  # noqa: BLE001 - listeners must not break settings
                log.exception("settings listener failed")


def settings_to_dict_section(section) -> dict:
    return {f.name: getattr(section, f.name) for f in fields(section)}
