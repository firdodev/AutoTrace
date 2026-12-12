"""Small, typed ctypes layer over the Win32 calls AutoTrace needs.

Private ``WinDLL`` instances are used (not ``ctypes.windll``) so that the
argtypes set here never leak into other libraries such as pyautogui.
"""

from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Optional

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
try:
    dwmapi = ctypes.WinDLL("dwmapi")
except OSError:  # pragma: no cover - very old Windows
    dwmapi = None

HWND = wintypes.HWND

# --------------------------------------------------------------------------
# Prototypes
# --------------------------------------------------------------------------


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", HWND),
        ("hwndFocus", HWND),
        ("hwndCapture", HWND),
        ("hwndMenuOwner", HWND),
        ("hwndMoveSize", HWND),
        ("hwndCaret", HWND),
        ("rcCaret", wintypes.RECT),
    ]


user32.GetForegroundWindow.restype = HWND
user32.GetForegroundWindow.argtypes = []
user32.GetWindowThreadProcessId.argtypes = [HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(GUITHREADINFO)]
user32.GetGUIThreadInfo.restype = wintypes.BOOL
user32.GetClassNameW.argtypes = [HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowLongW.argtypes = [HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = HWND
user32.GetAncestor.argtypes = [HWND, wintypes.UINT]
user32.GetAncestor.restype = HWND
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetCursorPos.restype = wintypes.BOOL

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

GWL_STYLE = -16
ES_PASSWORD = 0x0020
GA_ROOT = 2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

SM_CXSCREEN, SM_CYSCREEN = 0, 1
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79

OWN_PID = os.getpid()


# --------------------------------------------------------------------------
# DPI
# --------------------------------------------------------------------------


def set_per_monitor_dpi_awareness() -> None:
    """Make the whole process Per-Monitor-v2 DPI aware.

    Must run before Qt or pyautogui are imported so recording (pynput) and
    playback (pyautogui) both use physical pixel coordinates.
    """
    try:
        fn = ctypes.WinDLL("user32").SetProcessDpiAwarenessContext
        fn.argtypes = [ctypes.c_void_p]
        fn.restype = wintypes.BOOL
        if fn(ctypes.c_void_p(-4)):
            return
    except (AttributeError, OSError):
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        try:
            ctypes.WinDLL("user32").SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def virtual_screen() -> tuple[int, int, int, int]:
    """(left, top, width, height) of the whole virtual desktop in physical px."""
    return (
        user32.GetSystemMetrics(SM_XVIRTUALSCREEN),
        user32.GetSystemMetrics(SM_YVIRTUALSCREEN),
        user32.GetSystemMetrics(SM_CXVIRTUALSCREEN),
        user32.GetSystemMetrics(SM_CYVIRTUALSCREEN),
    )


def primary_screen_size() -> tuple[int, int]:
    return user32.GetSystemMetrics(SM_CXSCREEN), user32.GetSystemMetrics(SM_CYSCREEN)


def cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


# --------------------------------------------------------------------------
# Process / window inspection
# --------------------------------------------------------------------------

_proc_cache: dict[int, tuple[str, float]] = {}
_proc_lock = threading.Lock()
_PROC_TTL = 30.0


def process_name(pid: int) -> str:
    """Lower-case executable name for *pid* ('' when it cannot be queried)."""
    if pid <= 0:
        return ""
    now = time.monotonic()
    with _proc_lock:
        hit = _proc_cache.get(pid)
        if hit and now - hit[1] < _PROC_TTL:
            return hit[0]
    name = ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if handle:
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(len(buf))
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                name = os.path.basename(buf.value).lower()
        finally:
            kernel32.CloseHandle(handle)
    with _proc_lock:
        if len(_proc_cache) > 512:
            _proc_cache.clear()
        _proc_cache[pid] = (name, now)
    return name


def window_pid(hwnd) -> int:
    if not hwnd:
        return 0
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def window_thread_and_pid(hwnd) -> tuple[int, int]:
    if not hwnd:
        return 0, 0
    pid = wintypes.DWORD(0)
    tid = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(tid), int(pid.value)


def window_title(hwnd) -> str:
    if not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, len(buf))
    return buf.value


def window_class(hwnd) -> str:
    if not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, len(buf))
    return buf.value


def foreground_window():
    return user32.GetForegroundWindow()


def pid_at_point(x: int, y: int) -> int:
    """PID owning the top-level window under screen point (x, y)."""
    hwnd = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    if not hwnd:
        return 0
    return window_pid(hwnd)


@dataclass(frozen=True)
class FocusInfo:
    foreground: int
    pid: int
    focus_hwnd: int
    focus_class: str
    is_win32_password: bool


def focus_info() -> Optional[FocusInfo]:
    """Cheap snapshot of the foreground window and its focused control.

    Detects classic Win32 ``EDIT``/``RichEdit`` controls with ES_PASSWORD.
    Safe to call from a low-level hook thread (no cross-process messaging).
    """
    fg = user32.GetForegroundWindow()
    if not fg:
        return None
    tid, pid = window_thread_and_pid(fg)
    gti = GUITHREADINFO()
    gti.cbSize = ctypes.sizeof(GUITHREADINFO)
    focus = fg
    if user32.GetGUIThreadInfo(tid, ctypes.byref(gti)) and gti.hwndFocus:
        focus = gti.hwndFocus
    cls = ""
    is_pw = False
    style = user32.GetWindowLongW(focus, GWL_STYLE)
    if style & ES_PASSWORD:
        cls = window_class(focus)
        low = cls.lower()
        is_pw = "edit" in low or "text" in low
    return FocusInfo(int(fg or 0), pid, int(focus or 0), cls, is_pw)


def async_key_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


# --------------------------------------------------------------------------
# Window chrome (dark title bar on Windows 11 / 10 20H1+)
# --------------------------------------------------------------------------

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36


def _dwm_set(hwnd: int, attr: int, value: int) -> bool:
    if dwmapi is None or not hwnd:
        return False
    try:
        val = ctypes.c_int(value)
        res = dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd), ctypes.c_uint(attr), ctypes.byref(val), ctypes.sizeof(val))
        return res == 0
    except OSError:
        return False


def style_window_chrome(hwnd: int, caption_rgb: tuple[int, int, int], text_rgb: tuple[int, int, int],
                        border_rgb: Optional[tuple[int, int, int]] = None) -> None:
    def colorref(rgb):
        r, g, b = rgb
        return r | (g << 8) | (b << 16)

    _dwm_set(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, 1)
    _dwm_set(hwnd, DWMWA_CAPTION_COLOR, colorref(caption_rgb))
    _dwm_set(hwnd, DWMWA_TEXT_COLOR, colorref(text_rgb))
    if border_rgb:
        _dwm_set(hwnd, DWMWA_BORDER_COLOR, colorref(border_rgb))
