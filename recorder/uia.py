"""Minimal UI Automation probe: "is the focused control a password field?".

Implemented with raw COM vtable calls through ctypes so it needs no generated
type-library wrappers (which are awkward to ship inside a PyInstaller build).

Must be created and used from a single thread that has initialised COM.
"""

from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes

log = logging.getLogger(__name__)

ole32 = ctypes.WinDLL("ole32")
oleaut32 = ctypes.WinDLL("oleaut32")

S_OK = 0
CLSCTX_INPROC_SERVER = 1
COINIT_MULTITHREADED = 0x0
VT_BOOL = 11
UIA_IS_PASSWORD_PROPERTY_ID = 30019


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def parse(cls, text: str) -> "GUID":
        import uuid
        u = uuid.UUID(text)
        b = u.bytes_le
        g = cls()
        ctypes.memmove(ctypes.byref(g), b, 16)
        return g


class VARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                ("r3", ctypes.c_ushort), ("data", ctypes.c_byte * 16)]


ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
ole32.CoInitializeEx.restype = ctypes.c_long
ole32.CoUninitialize.argtypes = []
ole32.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p, wintypes.DWORD,
                                   ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
ole32.CoCreateInstance.restype = ctypes.c_long
oleaut32.VariantClear.argtypes = [ctypes.POINTER(VARIANT)]
oleaut32.VariantClear.restype = ctypes.c_long

CLSID_CUIAutomation = GUID.parse("ff48dba4-60ef-4201-aa87-54103eef594e")
IID_IUIAutomation = GUID.parse("30cbe57d-d9d0-452a-ab13-7ac5ac4825ee")

_RELEASE = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
_GET_FOCUSED = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))
_GET_PROP = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(VARIANT))


def _method(obj: ctypes.c_void_p, index: int, proto):
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))
    return proto(vtbl[0][index])


class UiaPasswordProbe:
    """Call :meth:`open` once on the polling thread, then :meth:`focused_is_password`."""

    def __init__(self) -> None:
        self._auto = ctypes.c_void_p()
        self._com_inited = False
        self.available = False

    def open(self) -> bool:
        try:
            hr = ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
            self._com_inited = hr in (0, 1)  # S_OK / S_FALSE
            hr = ole32.CoCreateInstance(ctypes.byref(CLSID_CUIAutomation), None, CLSCTX_INPROC_SERVER,
                                        ctypes.byref(IID_IUIAutomation), ctypes.byref(self._auto))
            self.available = hr == S_OK and bool(self._auto)
        except OSError:
            self.available = False
        if not self.available:
            log.warning("UI Automation unavailable; password-field detection limited to Win32 controls")
        return self.available

    def close(self) -> None:
        try:
            if self._auto:
                _method(self._auto, 2, _RELEASE)(self._auto)
                self._auto = ctypes.c_void_p()
        finally:
            self.available = False
            if self._com_inited:
                ole32.CoUninitialize()
                self._com_inited = False

    def focused_is_password(self) -> bool:
        """True when the UIA-focused element reports IsPassword."""
        if not self.available:
            return False
        elem = ctypes.c_void_p()
        try:
            hr = _method(self._auto, 8, _GET_FOCUSED)(self._auto, ctypes.byref(elem))  # GetFocusedElement
            if hr != S_OK or not elem:
                return False
            var = VARIANT()
            try:
                hr = _method(elem, 10, _GET_PROP)(  # GetCurrentPropertyValue
                    elem, UIA_IS_PASSWORD_PROPERTY_ID, ctypes.byref(var))
                if hr == S_OK and var.vt == VT_BOOL:
                    return ctypes.c_short.from_buffer(var.data).value != 0
                return False
            finally:
                oleaut32.VariantClear(ctypes.byref(var))
                _method(elem, 2, _RELEASE)(elem)
        except OSError:
            return False
