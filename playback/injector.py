"""Input injection.

* Mouse movement, buttons and the vertical wheel go through **pyautogui**.
* Keyboard events use ``SendInput`` with the recorded virtual-key *and* scan code
  plus the extended-key flag. pyautogui's keyboard layer cannot do that (it only
  knows character names and sends no scan codes), which breaks arrows, Home/End,
  right-hand Ctrl/Alt, the Windows key and international layouts.
* Horizontal wheel and the X1/X2 side buttons are not supported by pyautogui on
  Windows, so they also use ``SendInput``.

The injector remembers everything that is currently held down so playback can
always release it (pause, stop, errors), leaving no key or button stuck.
"""

from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes
from dataclasses import dataclass, field

from common.winapi import user32 as _user32

log = logging.getLogger(__name__)

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP = 0x0001, 0x0002
MOUSEEVENTF_XDOWN, MOUSEEVENTF_XUP, MOUSEEVENTF_HWHEEL = 0x0080, 0x0100, 0x1000
ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUT_UNION)]


_user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
_user32.SendInput.restype = wintypes.UINT
_user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
_user32.SetCursorPos.restype = wintypes.BOOL


def _send(inp: INPUT) -> bool:
    return _user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) == 1


@dataclass
class HeldState:
    keys: dict = field(default_factory=dict)      # vk -> (scan, extended)
    buttons: list = field(default_factory=list)   # button names


class InputInjector:
    """Thin façade used by the playback engine (and replaced by a fake in tests)."""

    def __init__(self) -> None:
        import pyautogui

        pyautogui.FAILSAFE = False      # AutoTrace has its own emergency stop
        pyautogui.PAUSE = 0
        pyautogui.MINIMUM_DURATION = 0
        pyautogui.MINIMUM_SLEEP = 0
        self._pg = pyautogui
        self.held_keys: dict[int, tuple[int, bool]] = {}
        self.held_buttons: list[str] = []
        self._pos: tuple[int, int] | None = None

    # -- mouse ------------------------------------------------------------
    def move(self, x: int, y: int) -> None:
        if self._pos != (x, y):
            self._pg.moveTo(int(x), int(y), _pause=False)
            self._pos = (int(x), int(y))

    def button(self, name: str, pressed: bool, x: int, y: int) -> None:
        self.move(x, y)
        if name in ("left", "right", "middle"):
            if pressed:
                self._pg.mouseDown(button=name, _pause=False)
            else:
                self._pg.mouseUp(button=name, _pause=False)
        elif name in ("x1", "x2"):
            inp = INPUT(type=INPUT_MOUSE)
            inp.mi = MOUSEINPUT(0, 0, 1 if name == "x1" else 2,
                                MOUSEEVENTF_XDOWN if pressed else MOUSEEVENTF_XUP, 0, 0)
            _send(inp)
        else:
            return
        if pressed:
            if name not in self.held_buttons:
                self.held_buttons.append(name)
        elif name in self.held_buttons:
            self.held_buttons.remove(name)

    def scroll(self, dx: int, dy: int, x: int | None = None, y: int | None = None) -> None:
        if x is not None and y is not None:
            self.move(x, y)
        if dy:
            self._pg.scroll(int(dy), _pause=False)
        if dx:
            inp = INPUT(type=INPUT_MOUSE)
            inp.mi = MOUSEINPUT(0, 0, int(dx) & 0xFFFFFFFF, MOUSEEVENTF_HWHEEL, 0, 0)
            _send(inp)

    # -- keyboard ---------------------------------------------------------
    def key(self, vk: int, scan: int, extended: bool, pressed: bool) -> None:
        if not scan:
            scan = _user32.MapVirtualKeyW(vk, 0)
        flags = (KEYEVENTF_EXTENDEDKEY if extended else 0) | (0 if pressed else KEYEVENTF_KEYUP)
        inp = INPUT(type=INPUT_KEYBOARD)
        inp.ki = KEYBDINPUT(vk, scan & 0xFFFF, flags, 0, 0)
        _send(inp)
        if pressed:
            self.held_keys[vk] = (scan, extended)
        else:
            self.held_keys.pop(vk, None)

    # -- housekeeping -----------------------------------------------------
    def snapshot(self) -> HeldState:
        return HeldState(dict(self.held_keys), list(self.held_buttons))

    def release_all(self) -> HeldState:
        """Release every held key/button; returns what was held."""
        held = self.snapshot()
        for name in list(self.held_buttons):
            try:
                self.button(name, False, *(self._pos or (0, 0)))
            except Exception:  # noqa: BLE001
                log.exception("releasing button %s failed", name)
        for vk, (scan, ext) in list(self.held_keys.items()):
            try:
                self.key(vk, scan, ext, False)
            except Exception:  # noqa: BLE001
                log.exception("releasing key %s failed", vk)
        self.held_keys.clear()
        self.held_buttons.clear()
        return held

    def restore(self, held: HeldState) -> None:
        for vk, (scan, ext) in held.keys.items():
            self.key(vk, scan, ext, True)
        for name in held.buttons:
            self.button(name, True, *(self._pos or (0, 0)))
