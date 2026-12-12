"""Filesystem locations used by AutoTrace.

All user data lives under ``%APPDATA%\\AutoTrace`` (override with the
``AUTOTRACE_DATA_DIR`` environment variable, which the test-suite uses).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "AutoTrace"
APP_VERSION = "1.0.0"
RECORDING_FORMAT = "autotrace-recording"
RECORDING_FORMAT_VERSION = 1


def base_dir() -> Path:
    """Directory that contains bundled resources (works frozen and unfrozen)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def resource_path(*parts: str) -> Path:
    return base_dir().joinpath(*parts)


def app_data_dir() -> Path:
    override = os.environ.get("AUTOTRACE_DATA_DIR")
    if override:
        root = Path(override)
    else:
        appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        root = Path(appdata) / APP_NAME
    root.mkdir(parents=True, exist_ok=True)
    return root


def _sub(name: str) -> Path:
    p = app_data_dir() / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def recordings_dir_override() -> Path | None:
    """``AUTOTRACE_RECORDINGS_DIR`` (set inside the virtual desktop: the shared library folder)."""
    override = os.environ.get("AUTOTRACE_RECORDINGS_DIR")
    if not override:
        return None
    p = Path(override)
    p.mkdir(parents=True, exist_ok=True)
    return p


def default_recordings_dir() -> Path:
    return recordings_dir_override() or _sub("recordings")


def recovery_dir() -> Path:
    return _sub("recovery")


def logs_dir() -> Path:
    return _sub("logs")


def settings_file() -> Path:
    return app_data_dir() / "settings.json"
