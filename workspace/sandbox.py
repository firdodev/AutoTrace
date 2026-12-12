"""Virtual desktop: run AutoTrace (and Chrome) inside Windows Sandbox.

Windows has one cursor and one keyboard focus per desktop session, so a replay
that has to leave the user's own cursor alone needs a session of its own.
Windows Sandbox provides exactly that: a lightweight, disposable Windows VM
shown in an ordinary window, with its own cursor, keyboard focus and desktop.

How AutoTrace uses it
---------------------
* The host writes a ``.wsb`` configuration and opens it. The sandbox maps a few
  host folders and runs ``setup\\start.cmd`` at logon, which starts AutoTrace
  inside the sandbox and (optionally) copies the host's Chrome into it.
* Inside the sandbox AutoTrace is the normal app; it only knows it is a guest
  through ``AUTOTRACE_SANDBOX=1``. Its playback uses ``SendInput`` as usual, but
  that now moves the *sandbox's* cursor, never the host's.
* The recordings folder is shared read-write, so recordings made inside the
  virtual desktop show up in the host library and vice versa.
* The host can ask the guest to stop playback by creating ``control\\stop`` in
  the guest's data folder (the host's emergency stop does this).

Host layout (``%APPDATA%\\AutoTrace\\sandbox``)::

    AutoTrace.wsb   generated configuration (rewritten on every launch)
    setup\\          start.cmd, autotrace.cmd, prepare.ps1   -> C:\\AutoTrace\\setup (read-only)
    data\\           the guest's own settings, logs, recovery -> C:\\AutoTrace\\data
    app\\            copy of a one-file AutoTrace.exe        -> C:\\AutoTrace\\app (read-only)
"""

from __future__ import annotations

import base64
import ctypes
import json
import logging
import os
import shutil
import sys
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from xml.sax.saxutils import escape as _xml

from common.paths import app_data_dir

log = logging.getLogger(__name__)

ENV_FLAG = "AUTOTRACE_SANDBOX"

GUEST_ROOT = r"C:\AutoTrace"
GUEST_APP = GUEST_ROOT + r"\app"
GUEST_SRC = GUEST_ROOT + r"\src"
GUEST_VENV = GUEST_ROOT + r"\venv"
GUEST_DATA = GUEST_ROOT + r"\data"
GUEST_RECORDINGS = GUEST_ROOT + r"\recordings"
GUEST_SETUP = GUEST_ROOT + r"\setup"
GUEST_CHROME_SRC = GUEST_ROOT + r"\chrome-src"
GUEST_CHROME = r"C:\Chrome"

FEATURE_NAME = "Containers-DisposableClientVM"
CLIENT_PROCESSES = frozenset({"windowssandbox.exe", "windowssandboxclient.exe",
                              "windowssandboxremotesession.exe"})
CHROME_FLAGS = "--no-first-run --no-default-browser-check --start-maximized"


class SandboxError(Exception):
    """User-presentable problem preparing or launching the virtual desktop."""


@dataclass(frozen=True)
class MappedFolder:
    host: Path
    guest: str
    read_only: bool = True


@dataclass(frozen=True)
class AppLaunch:
    folders: tuple            # MappedFolder, ...
    command: tuple            # guest executable + arguments
    icon: str                 # guest path for the desktop shortcut icon


@dataclass(frozen=True)
class SandboxOptions:
    memory_mb: int = 4096
    networking: bool = True
    gpu: bool = True
    clipboard: bool = True
    include_chrome: bool = True


# --------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------

def is_guest() -> bool:
    """True when this AutoTrace instance runs inside the virtual desktop."""
    return os.environ.get(ENV_FLAG) == "1"


def sandbox_root() -> Path:
    p = app_data_dir() / "sandbox"
    p.mkdir(parents=True, exist_ok=True)
    return p


def sandbox_installed() -> bool:
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    if Path(sysroot, "System32", "WindowsSandbox.exe").exists():
        return True
    return shutil.which("wsb") is not None


def find_chrome() -> Optional[Path]:
    """Folder that holds the host's chrome.exe (system or per-user install)."""
    for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        root = os.environ.get(var)
        if root:
            d = Path(root, "Google", "Chrome", "Application")
            if (d / "chrome.exe").exists():
                return d
    return None


# --------------------------------------------------------------------------
# running state (Toolhelp snapshot, no extra dependencies)
# --------------------------------------------------------------------------

class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
_k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
_k32.Process32FirstW.restype = wintypes.BOOL
_k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
_k32.Process32NextW.restype = wintypes.BOOL
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.CloseHandle.restype = wintypes.BOOL
_TH32CS_SNAPPROCESS = 0x00000002
_INVALID_HANDLE = wintypes.HANDLE(-1).value


def _process_names() -> set:
    names: set = set()
    snap = _k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snap or snap == _INVALID_HANDLE:
        return names
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            names.add(entry.szExeFile.lower())
            ok = _k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snap)
    return names


def sandbox_running() -> bool:
    return bool(_process_names() & CLIENT_PROCESSES)


# --------------------------------------------------------------------------
# turning the Windows feature on (needs administrator rights + a restart)
# --------------------------------------------------------------------------

_ENABLE_SCRIPT = (
    "$Host.UI.RawUI.WindowTitle = 'AutoTrace - turning on Windows Sandbox'\n"
    "Write-Host 'Turning on Windows Sandbox. This can take a few minutes...'\n"
    "try {\n"
    f"  Enable-WindowsOptionalFeature -Online -FeatureName {FEATURE_NAME} -All -NoRestart -ErrorAction Stop | Out-Null\n"
    "  Write-Host ''\n"
    "  Write-Host 'Done. Restart Windows to finish, then open AutoTrace > Virtual desktop.' -ForegroundColor Green\n"
    "} catch {\n"
    "  Write-Host ''\n"
    "  Write-Host ('Could not turn on Windows Sandbox: ' + $_) -ForegroundColor Red\n"
    "  Write-Host 'It needs Windows 10/11 Pro, Enterprise or Education and virtualization enabled in the BIOS.'\n"
    "}\n"
    "Read-Host 'Press Enter to close'\n"
)


def enable_feature() -> bool:
    """Ask Windows (UAC prompt) to enable the Windows Sandbox feature. False if refused."""
    encoded = base64.b64encode(_ENABLE_SCRIPT.encode("utf-16-le")).decode("ascii")
    shell32 = ctypes.WinDLL("shell32")
    shell32.ShellExecuteW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                      wintypes.LPCWSTR, ctypes.c_int]
    shell32.ShellExecuteW.restype = ctypes.c_void_p
    rc = shell32.ShellExecuteW(None, "runas", "powershell.exe",
                               f"-NoProfile -ExecutionPolicy Bypass -EncodedCommand {encoded}", None, 1)
    return (rc or 0) > 32


# --------------------------------------------------------------------------
# which AutoTrace runs inside the sandbox
# --------------------------------------------------------------------------

def _sync_copy(src: Path, dst: Path) -> None:
    try:
        s = src.stat()
        if dst.exists():
            d = dst.stat()
            if d.st_size == s.st_size and int(d.st_mtime) == int(s.st_mtime):
                return
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    except OSError as exc:
        if not dst.exists():
            raise SandboxError(f"Could not copy AutoTrace for the virtual desktop: {exc}") from exc
        log.warning("keeping the previous sandbox copy of AutoTrace: %s", exc)


def _exe_launch(exe: Path, onefile: bool, root: Path) -> AppLaunch:
    if onefile:
        # copy only the exe, so its folder (Downloads, Desktop...) is not exposed to the sandbox
        _sync_copy(exe, root / "app" / "AutoTrace.exe")
        guest = GUEST_APP + r"\AutoTrace.exe"
        return AppLaunch((MappedFolder(root / "app", GUEST_APP),), (guest,), guest + ",0")
    guest = GUEST_APP + "\\" + exe.name
    return AppLaunch((MappedFolder(exe.parent, GUEST_APP),), (guest,), guest + ",0")


def _source_launch(project: Path) -> Optional[AppLaunch]:
    """Run the same source tree inside the sandbox. The base interpreter is mapped at its
    original path so the virtual environment's ``pyvenv.cfg`` still points at it."""
    base = Path(sys.base_prefix).resolve()
    if base.drive.upper() != "C:" or "windowsapps" in str(base).lower() or not (base / "pythonw.exe").exists():
        return None
    if not (project / "main.py").exists():
        return None
    folders = [MappedFolder(project, GUEST_SRC), MappedFolder(base, str(base))]
    prefix = Path(sys.prefix).resolve()
    if prefix != base:
        if not (prefix / "Scripts" / "pythonw.exe").exists():
            return None
        try:
            python = GUEST_SRC + "\\" + str(prefix.relative_to(project)) + r"\Scripts\pythonw.exe"
        except ValueError:
            folders.append(MappedFolder(prefix, GUEST_VENV))
            python = GUEST_VENV + r"\Scripts\pythonw.exe"
    else:
        python = str(base / "pythonw.exe")
    return AppLaunch(tuple(folders), (python, GUEST_SRC + r"\main.py"), GUEST_SRC + r"\assets\icon.ico")


def app_layout() -> str:
    """'onefile', 'onedir' (PyInstaller builds) or 'source'."""
    if not getattr(sys, "frozen", False):
        return "source"
    exe = Path(sys.executable).resolve()
    bundle = Path(getattr(sys, "_MEIPASS", exe.parent)).resolve()
    return "onedir" if bundle == exe.parent or exe.parent in bundle.parents else "onefile"


def resolve_app(root: Path) -> AppLaunch:
    layout = app_layout()
    if layout != "source":
        return _exe_launch(Path(sys.executable).resolve(), layout == "onefile", root)
    project = Path(__file__).resolve().parent.parent
    launch = _source_launch(project)
    if launch is not None:
        return launch
    if (project / "dist" / "AutoTrace.exe").exists():
        return _exe_launch(project / "dist" / "AutoTrace.exe", True, root)
    if (project / "dist" / "AutoTrace" / "AutoTrace.exe").exists():
        return _exe_launch(project / "dist" / "AutoTrace" / "AutoTrace.exe", False, root)
    raise SandboxError("AutoTrace cannot be started inside the virtual desktop from this Python installation. "
                       "Build AutoTrace.exe first (build.ps1) and try again.")


# --------------------------------------------------------------------------
# generated files
# --------------------------------------------------------------------------

def render_wsb(folders, opts: SandboxOptions) -> str:
    def onoff(flag: bool) -> str:
        return "Enable" if flag else "Disable"

    out = [
        "<Configuration>",
        f"  <VGpu>{onoff(opts.gpu)}</VGpu>",
        f"  <Networking>{onoff(opts.networking)}</Networking>",
        f"  <ClipboardRedirection>{onoff(opts.clipboard)}</ClipboardRedirection>",
        "  <AudioInput>Disable</AudioInput>",
        "  <VideoInput>Disable</VideoInput>",
        "  <PrinterRedirection>Disable</PrinterRedirection>",
        f"  <MemoryInMB>{int(opts.memory_mb)}</MemoryInMB>",
        "  <MappedFolders>",
    ]
    for f in folders:
        out += [
            "    <MappedFolder>",
            f"      <HostFolder>{_xml(str(f.host))}</HostFolder>",
            f"      <SandboxFolder>{_xml(f.guest)}</SandboxFolder>",
            f"      <ReadOnly>{'true' if f.read_only else 'false'}</ReadOnly>",
            "    </MappedFolder>",
        ]
    out += [
        "  </MappedFolders>",
        "  <LogonCommand>",
        f"    <Command>cmd.exe /c {GUEST_SETUP}\\start.cmd</Command>",
        "  </LogonCommand>",
        "</Configuration>",
        "",
    ]
    return "\n".join(out)


def _cmd_quote(s: str) -> str:
    return '"' + s.replace("%", "%%") + '"'


def render_autotrace_cmd(app: AppLaunch) -> str:
    return "\r\n".join([
        "@echo off",
        "chcp 65001 >nul",
        "rem Generated by AutoTrace: starts AutoTrace inside the virtual desktop.",
        f'set "{ENV_FLAG}=1"',
        f'set "AUTOTRACE_DATA_DIR={GUEST_DATA}"',
        f'set "AUTOTRACE_RECORDINGS_DIR={GUEST_RECORDINGS}"',
        'set "PYTHONDONTWRITEBYTECODE=1"',
        'start "" ' + " ".join(_cmd_quote(part) for part in app.command),
        "",
    ])


def render_start_cmd() -> str:
    return "\r\n".join([
        "@echo off",
        "rem Generated by AutoTrace: runs once when the virtual desktop starts.",
        f'call "{GUEST_SETUP}\\autotrace.cmd"',
        f'powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{GUEST_SETUP}\\prepare.ps1"',
        "",
    ])


def _ps(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def render_prepare_ps1(app: AppLaunch, with_chrome: bool) -> str:
    lines = [
        "# Generated by AutoTrace: desktop shortcuts and Chrome inside the virtual desktop.",
        "$ErrorActionPreference = 'Continue'",
        "$desktop = [Environment]::GetFolderPath('Desktop')",
        "$shell = New-Object -ComObject WScript.Shell",
        "function New-Shortcut($name, $target, $arguments, $icon, $workdir, $style) {",
        "    $lnk = $shell.CreateShortcut((Join-Path $desktop ($name + '.lnk')))",
        "    $lnk.TargetPath = $target",
        "    if ($arguments) { $lnk.Arguments = $arguments }",
        "    if ($icon) { $lnk.IconLocation = $icon }",
        "    if ($workdir) { $lnk.WorkingDirectory = $workdir }",
        "    $lnk.WindowStyle = $style",
        "    $lnk.Save()",
        "}",
        f"New-Shortcut 'AutoTrace' {_ps(GUEST_SETUP + chr(92) + 'autotrace.cmd')} '' {_ps(app.icon)} "
        f"{_ps(GUEST_SETUP)} 7",
    ]
    if with_chrome:
        lines += [
            "# Chrome is copied to the sandbox's own disk; running it straight from a mapped folder is unreliable.",
            f"$src = {_ps(GUEST_CHROME_SRC)}",
            f"$dst = {_ps(GUEST_CHROME)}",
            "if (Test-Path (Join-Path $src 'chrome.exe')) {",
            "    robocopy $src $dst /E /MT:16 /R:1 /W:1 /XD SetupMetrics /NFL /NDL /NJH /NJS /NP | Out-Null",
            "    $exe = Join-Path $dst 'chrome.exe'",
            "    if (Test-Path $exe) {",
            f"        New-Shortcut 'Google Chrome' $exe {_ps(CHROME_FLAGS)} ($exe + ',0') $dst 1",
            f"        Start-Process -FilePath $exe -ArgumentList {_ps(CHROME_FLAGS)}",
            "    }",
            "}",
        ]
    return "\r\n".join(lines) + "\r\n"


def _seed_guest_settings(host_settings: Optional[Path], guest_settings: Path) -> None:
    """First launch only: start the guest with the host's preferences (incl. the accepted
    first-run notice), minus anything that would not make sense inside the sandbox."""
    if guest_settings.exists() or host_settings is None or not host_settings.exists():
        return
    try:
        data = json.loads(host_settings.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return
        general = data.get("general") if isinstance(data.get("general"), dict) else {}
        general.update(recordings_dir="", start_minimized=False)
        data["general"] = general
        guest_settings.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except (OSError, ValueError) as exc:
        log.warning("could not seed sandbox settings: %s", exc)


def prepare(opts: SandboxOptions, recordings_dir: Path, host_settings: Optional[Path] = None) -> Path:
    """Write every file the sandbox needs; returns the ``.wsb`` path."""
    root = sandbox_root()
    setup, data = root / "setup", root / "data"
    for d in (setup, data, Path(recordings_dir)):
        d.mkdir(parents=True, exist_ok=True)
    app = resolve_app(root)
    folders = list(app.folders) + [
        MappedFolder(setup, GUEST_SETUP, True),
        MappedFolder(data, GUEST_DATA, False),
        MappedFolder(Path(recordings_dir), GUEST_RECORDINGS, False),
    ]
    chrome = find_chrome() if opts.include_chrome else None
    if chrome is not None:
        folders.append(MappedFolder(chrome, GUEST_CHROME_SRC, True))
    _seed_guest_settings(host_settings, data / "settings.json")
    _clear(stop_flag_host())
    try:
        (setup / "autotrace.cmd").write_text(render_autotrace_cmd(app), encoding="utf-8", newline="")
        (setup / "start.cmd").write_text(render_start_cmd(), encoding="utf-8", newline="")
        (setup / "prepare.ps1").write_text(render_prepare_ps1(app, chrome is not None), encoding="utf-8-sig",
                                           newline="")
        wsb = root / "AutoTrace.wsb"
        wsb.write_text(render_wsb(folders, opts), encoding="utf-8")
    except OSError as exc:
        raise SandboxError(f"Could not write the virtual desktop configuration: {exc}") from exc
    return wsb


def launch(opts: SandboxOptions, recordings_dir: Path, host_settings: Optional[Path] = None) -> Path:
    if not sandbox_installed():
        raise SandboxError("Windows Sandbox is not turned on yet.")
    if sandbox_running():
        raise SandboxError("The virtual desktop is already open. Windows allows only one at a time.")
    wsb = prepare(opts, recordings_dir, host_settings)
    try:
        os.startfile(str(wsb))  # noqa: S606 - opens with Windows Sandbox
    except OSError as exc:
        raise SandboxError(f"Windows Sandbox did not start: {exc}") from exc
    log.info("virtual desktop launched with %s", wsb)
    return wsb


# --------------------------------------------------------------------------
# host -> guest stop request
# --------------------------------------------------------------------------

def stop_flag_host() -> Path:
    return sandbox_root() / "data" / "control" / "stop"


def stop_flag_guest() -> Path:
    return app_data_dir() / "control" / "stop"


def _clear(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        log.warning("could not remove %s: %s", path, exc)


def request_stop() -> bool:
    """Host side: ask AutoTrace inside the virtual desktop to stop playback."""
    flag = stop_flag_host()
    try:
        flag.parent.mkdir(parents=True, exist_ok=True)
        flag.write_text("stop", encoding="ascii")
        return True
    except OSError as exc:
        log.warning("could not write stop request: %s", exc)
        return False


def take_stop_request() -> bool:
    """Guest side: True (once) when the host asked for a stop."""
    flag = stop_flag_guest()
    if not flag.exists():
        return False
    _clear(flag)
    return True
