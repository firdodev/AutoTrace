"""Global hotkeys.

Hotkeys are stored as portable Qt-style strings (``"Ctrl+Shift+F9"``) and
matched from a low-level keyboard hook. Synthetic (injected) key events are
ignored, so playback can never trigger – or be stopped by – a recorded hotkey,
while a real key press always can (that is what makes the emergency stop safe).
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Callable, Optional

from common import winapi

log = logging.getLogger(__name__)

MOD_VKS = {
    "ctrl": (0x11, 0xA2, 0xA3),
    "shift": (0x10, 0xA0, 0xA1),
    "alt": (0x12, 0xA4, 0xA5),
    "win": (0x5B, 0x5C),
}
ALL_MOD_VKS = frozenset(v for vks in MOD_VKS.values() for v in vks)

_MOD_ALIASES = {
    "ctrl": "ctrl", "control": "ctrl", "strg": "ctrl",
    "shift": "shift",
    "alt": "alt", "option": "alt",
    "win": "win", "meta": "win", "super": "win", "windows": "win",
}

_NAMED_KEYS = {
    "esc": 0x1B, "escape": 0x1B, "space": 0x20, "tab": 0x09, "return": 0x0D, "enter": 0x0D,
    "backspace": 0x08, "del": 0x2E, "delete": 0x2E, "ins": 0x2D, "insert": 0x2D,
    "home": 0x24, "end": 0x23, "pgup": 0x21, "pageup": 0x21, "pgdown": 0x22, "pagedown": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "pause": 0x13, "scrolllock": 0x91, "print": 0x2C, "printscreen": 0x2C, "sysreq": 0x2C,
}
_VK_TO_PORTABLE = {
    0x1B: "Esc", 0x20: "Space", 0x09: "Tab", 0x0D: "Return", 0x08: "Backspace", 0x2E: "Del",
    0x2D: "Ins", 0x24: "Home", 0x23: "End", 0x21: "PgUp", 0x22: "PgDown", 0x25: "Left",
    0x26: "Up", 0x27: "Right", 0x28: "Down", 0x13: "Pause", 0x91: "ScrollLock", 0x2C: "Print",
}


@dataclass(frozen=True)
class Hotkey:
    mods: frozenset
    vk: int

    def vks(self) -> frozenset:
        """Every virtual-key that is part of this combination (both L/R modifiers)."""
        out = {self.vk}
        for m in self.mods:
            out.update(MOD_VKS[m])
        return frozenset(out)

    def __str__(self) -> str:
        return format_hotkey(self)


def _key_to_vk(name: str) -> Optional[int]:
    n = name.strip().lower()
    if n in _NAMED_KEYS:
        return _NAMED_KEYS[n]
    if len(n) == 1 and "a" <= n <= "z":
        return ord(n.upper())
    if len(n) == 1 and "0" <= n <= "9":
        return ord(n)
    if n.startswith("f") and n[1:].isdigit() and 1 <= int(n[1:]) <= 24:
        return 0x6F + int(n[1:])
    return None


def parse_hotkey(text: str) -> Optional[Hotkey]:
    """Parse ``"Ctrl+Shift+F9"``; returns None when invalid / unsupported."""
    if not text:
        return None
    mods, key = set(), None
    for part in str(text).split("+"):
        p = part.strip()
        if not p:
            continue
        alias = _MOD_ALIASES.get(p.lower())
        if alias:
            mods.add(alias)
        elif key is None:
            key = _key_to_vk(p)
            if key is None:
                return None
        else:
            return None
    if key is None:
        return None
    return Hotkey(frozenset(mods), key)


def format_hotkey(hk: Hotkey) -> str:
    parts = [m.capitalize() if m != "ctrl" else "Ctrl" for m in ("ctrl", "shift", "alt", "win") if m in hk.mods]
    vk = hk.vk
    if vk in _VK_TO_PORTABLE:
        name = _VK_TO_PORTABLE[vk]
    elif 0x70 <= vk <= 0x87:
        name = f"F{vk - 0x6F}"
    elif 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        name = chr(vk)
    else:
        name = f"VK{vk:02X}"
    return "+".join(parts + [name])


class HotkeyManager:
    """Low-level keyboard hook that fires named actions for hotkey combos."""

    WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
    INJECTED_MASK = 0x10 | 0x02  # LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED

    def __init__(self, on_trigger: Callable[[str], None]):
        self._on_trigger = on_trigger
        self._bindings: dict[str, Hotkey] = {}
        self._lock = threading.Lock()
        self._listener = None
        self._held_main: set[int] = set()

    # -- configuration ------------------------------------------------------
    def configure(self, mapping: dict[str, str]) -> dict[str, str]:
        """Apply action->hotkey strings. Returns {action: error} for rejects."""
        errors: dict[str, str] = {}
        new: dict[str, Hotkey] = {}
        used: dict[Hotkey, str] = {}
        for action, text in mapping.items():
            hk = parse_hotkey(text)
            if hk is None:
                errors[action] = f"'{text}' is not a valid shortcut"
                continue
            if not hk.mods:
                # bare keys are allowed (e.g. F9) but never plain letters/digits/space
                if (0x30 <= hk.vk <= 0x39) or (0x41 <= hk.vk <= 0x5A) or hk.vk in (0x20, 0x0D, 0x08, 0x09):
                    errors[action] = "Typing keys need a modifier (Ctrl/Alt/Shift/Win)"
                    continue
            if hk in used:
                errors[action] = f"already used by '{used[hk]}'"
                continue
            used[hk] = action
            new[action] = hk
        with self._lock:
            self._bindings = new
        return errors

    def binding_vks(self) -> frozenset:
        with self._lock:
            out: set[int] = set()
            for hk in self._bindings.values():
                out |= hk.vks()
            return frozenset(out)

    # -- lifecycle ----------------------------------------------------------
    def start(self) -> None:
        if self._listener is not None:
            return
        from pynput import keyboard

        self._listener = keyboard.Listener(win32_event_filter=self._filter)
        self._listener.daemon = True
        self._listener.start()
        log.info("Hotkey hook started")

    def stop(self) -> None:
        lst, self._listener = self._listener, None
        if lst is not None:
            lst.stop()

    # -- hook ---------------------------------------------------------------
    def _filter(self, msg, data):
        try:
            if data.flags & self.INJECTED_MASK:
                return False
            vk = int(data.vkCode)
            if msg in (self.WM_KEYUP, self.WM_SYSKEYUP):
                self._held_main.discard(vk)
                return False
            if msg not in (self.WM_KEYDOWN, self.WM_SYSKEYDOWN):
                return False
            if vk in ALL_MOD_VKS:
                return False
            if vk in self._held_main:  # auto-repeat
                return False
            self._held_main.add(vk)
            with self._lock:
                bindings = list(self._bindings.items())
            for action, hk in bindings:
                if hk.vk != vk:
                    continue
                if self._mods_now() == hk.mods:
                    try:
                        self._on_trigger(action)
                    except Exception:  # noqa: BLE001
                        log.exception("hotkey callback failed")
                    break
        except Exception:  # noqa: BLE001 - never raise into the hook chain
            log.exception("hotkey filter failed")
        return False

    @staticmethod
    def _mods_now() -> frozenset:
        return frozenset(
            name for name, vks in MOD_VKS.items() if any(winapi.async_key_down(v) for v in vks)
        )
