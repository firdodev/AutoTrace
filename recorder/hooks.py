"""Low-level mouse + keyboard hooks (pynput) feeding a :class:`Recorder`.

pynput's own callbacks are bypassed: its ``win32_event_filter`` receives the raw
``MSLLHOOKSTRUCT`` / ``KBDLLHOOKSTRUCT`` so we get

* exact virtual-key, scan-code and extended-key information,
* un-quantised wheel deltas (pynput rounds high-resolution wheels to 0),
* the injected flag (to ignore synthetic input),
* and no ``ToUnicode`` calls that could disturb dead-key / IME state.

The filter always returns ``False`` so pynput does no further processing, and it
never suppresses events: the user's input reaches applications untouched.
"""

from __future__ import annotations

import ctypes
import logging
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from recorder.recorder import Recorder

log = logging.getLogger(__name__)

WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0201, 0x0202
WM_RBUTTONDOWN, WM_RBUTTONUP = 0x0204, 0x0205
WM_MBUTTONDOWN, WM_MBUTTONUP = 0x0207, 0x0208
WM_MOUSEWHEEL, WM_XBUTTONDOWN, WM_XBUTTONUP, WM_MOUSEHWHEEL = 0x020A, 0x020B, 0x020C, 0x020E
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x0100, 0x0101, 0x0104, 0x0105

_BUTTONS = {
    WM_LBUTTONDOWN: ("left", True), WM_LBUTTONUP: ("left", False),
    WM_RBUTTONDOWN: ("right", True), WM_RBUTTONUP: ("right", False),
    WM_MBUTTONDOWN: ("middle", True), WM_MBUTTONUP: ("middle", False),
}
_MOUSE_INJECTED = 0x01 | 0x02       # LLMHF_INJECTED | LLMHF_LOWER_IL_INJECTED
_KEY_INJECTED = 0x10 | 0x02         # LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED
_KEY_EXTENDED = 0x01


class InputHooks:
    """Owns the two pynput listeners and forwards raw events to the recorder."""

    def __init__(self, recorder: "Recorder"):
        self._rec = recorder
        self._mouse = None
        self._keyboard = None

    def start(self) -> None:
        from pynput import keyboard, mouse

        self._mouse = mouse.Listener(win32_event_filter=self._mouse_filter)
        self._keyboard = keyboard.Listener(win32_event_filter=self._key_filter)
        for lst in (self._mouse, self._keyboard):
            lst.daemon = True
            lst.start()
        for lst in (self._mouse, self._keyboard):
            lst.wait()  # block until the hook is actually installed
        log.info("Input hooks installed")

    def stop(self) -> None:
        for lst in (self._mouse, self._keyboard):
            if lst is not None:
                lst.stop()
        for lst in (self._mouse, self._keyboard):
            if lst is not None and lst.is_alive():
                lst.join(timeout=2.0)
        self._mouse = self._keyboard = None

    @property
    def running(self) -> bool:
        return bool(self._mouse and self._mouse.is_alive() and self._keyboard and self._keyboard.is_alive())

    # -- filters (run on the hook threads; must be fast and must never raise) --
    def _mouse_filter(self, msg, data):
        try:
            ts = time.perf_counter()
            rec = self._rec
            if rec.ignore_injected and (data.flags & _MOUSE_INJECTED):
                return False
            x, y = int(data.pt.x), int(data.pt.y)
            if msg == WM_MOUSEMOVE:
                rec.feed_mouse_move(x, y, ts)
            elif msg in _BUTTONS:
                button, pressed = _BUTTONS[msg]
                rec.feed_mouse_button(x, y, button, pressed, ts)
            elif msg in (WM_XBUTTONDOWN, WM_XBUTTONUP):
                which = (data.mouseData >> 16) & 0xFFFF
                button = "x1" if which == 1 else "x2"
                rec.feed_mouse_button(x, y, button, msg == WM_XBUTTONDOWN, ts)
            elif msg in (WM_MOUSEWHEEL, WM_MOUSEHWHEEL):
                delta = ctypes.c_short((data.mouseData >> 16) & 0xFFFF).value
                if msg == WM_MOUSEWHEEL:
                    rec.feed_scroll(x, y, 0, delta, ts)
                else:
                    rec.feed_scroll(x, y, delta, 0, ts)
        except Exception:  # noqa: BLE001
            log.exception("mouse hook failed")
        return False

    def _key_filter(self, msg, data):
        try:
            ts = time.perf_counter()
            rec = self._rec
            if rec.ignore_injected and (data.flags & _KEY_INJECTED):
                return False
            if msg in (WM_KEYDOWN, WM_SYSKEYDOWN):
                pressed = True
            elif msg in (WM_KEYUP, WM_SYSKEYUP):
                pressed = False
            else:
                return False
            rec.feed_key(int(data.vkCode), int(data.scanCode), bool(data.flags & _KEY_EXTENDED), pressed, ts)
        except Exception:  # noqa: BLE001
            log.exception("keyboard hook failed")
        return False
