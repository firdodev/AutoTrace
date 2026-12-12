import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from settings.config import SettingsManager
from workspace import sandbox
from workspace.sandbox import AppLaunch, MappedFolder, SandboxOptions


@pytest.fixture
def fake_app(monkeypatch, tmp_path):
    app = AppLaunch((MappedFolder(tmp_path / "app", sandbox.GUEST_APP),),
                    (sandbox.GUEST_APP + r"\AutoTrace.exe",), sandbox.GUEST_APP + r"\AutoTrace.exe,0")
    monkeypatch.setattr(sandbox, "resolve_app", lambda root: app)
    return app


def test_wsb_is_valid_xml_and_escapes_paths(tmp_path):
    odd = tmp_path / "R&D <team>"
    folders = [MappedFolder(odd, sandbox.GUEST_RECORDINGS, False), MappedFolder(tmp_path, sandbox.GUEST_SETUP)]
    xml = sandbox.render_wsb(folders, SandboxOptions(memory_mb=6144, networking=False, gpu=True, clipboard=False))
    root = ET.fromstring(xml)
    assert root.findtext("MemoryInMB") == "6144"
    assert root.findtext("Networking") == "Disable" and root.findtext("VGpu") == "Enable"
    assert root.findtext("ClipboardRedirection") == "Disable"
    mapped = root.findall("MappedFolders/MappedFolder")
    assert mapped[0].findtext("HostFolder") == str(odd)
    assert mapped[0].findtext("ReadOnly") == "false" and mapped[1].findtext("ReadOnly") == "true"
    assert root.findtext("LogonCommand/Command").endswith(r"\setup\start.cmd")


def test_autotrace_cmd_sets_guest_environment():
    app = AppLaunch((), (r"C:\Py 3%\pythonw.exe", r"C:\AutoTrace\src\main.py"), "")
    text = sandbox.render_autotrace_cmd(app)
    assert 'set "AUTOTRACE_SANDBOX=1"' in text
    assert f'set "AUTOTRACE_DATA_DIR={sandbox.GUEST_DATA}"' in text
    assert f'set "AUTOTRACE_RECORDINGS_DIR={sandbox.GUEST_RECORDINGS}"' in text
    assert 'start "" "C:\\Py 3%%\\pythonw.exe" "C:\\AutoTrace\\src\\main.py"' in text


def test_prepare_writes_everything(fake_app, tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox, "find_chrome", lambda: tmp_path / "chrome")
    host_settings = tmp_path / "host_settings.json"
    host_settings.write_text(json.dumps({"consent_version": 1,
                                         "general": {"recordings_dir": "D:/mine", "start_minimized": True}}))
    rec_dir = tmp_path / "recs"
    wsb = sandbox.prepare(SandboxOptions(), rec_dir, host_settings)
    root = sandbox.sandbox_root()
    assert wsb == root / "AutoTrace.wsb" and wsb.exists()
    for name in ("start.cmd", "autotrace.cmd", "prepare.ps1"):
        assert (root / "setup" / name).exists()
    ps1 = (root / "setup" / "prepare.ps1").read_text(encoding="utf-8-sig")
    assert "robocopy" in ps1 and sandbox.GUEST_CHROME in ps1
    guests = {m.findtext("SandboxFolder"): m for m in ET.fromstring(wsb.read_text("utf-8")).iter("MappedFolder")}
    assert guests[sandbox.GUEST_RECORDINGS].findtext("HostFolder") == str(rec_dir)
    assert guests[sandbox.GUEST_RECORDINGS].findtext("ReadOnly") == "false"
    assert guests[sandbox.GUEST_DATA].findtext("ReadOnly") == "false"
    assert guests[sandbox.GUEST_CHROME_SRC].findtext("ReadOnly") == "true"
    assert guests[sandbox.GUEST_SETUP].findtext("ReadOnly") == "true"
    # guest settings are seeded once, without host-only values
    seeded = SettingsManager(root / "data" / "settings.json").load()
    assert seeded.consent_version == 1
    assert seeded.general.recordings_dir == "" and seeded.general.start_minimized is False


def test_prepare_without_chrome(fake_app, tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox, "find_chrome", lambda: None)
    wsb = sandbox.prepare(SandboxOptions(include_chrome=True), tmp_path / "recs")
    assert sandbox.GUEST_CHROME_SRC not in wsb.read_text("utf-8")
    assert "robocopy" not in (sandbox.sandbox_root() / "setup" / "prepare.ps1").read_text(encoding="utf-8-sig")


def test_stop_request_roundtrip(monkeypatch, tmp_path):
    # the guest's data folder *is* the host's sandbox\data folder (mapped); simulate that mapping
    monkeypatch.setattr(sandbox, "stop_flag_guest", sandbox.stop_flag_host)
    assert sandbox.take_stop_request() is False
    assert sandbox.request_stop() is True
    assert sandbox.take_stop_request() is True
    assert sandbox.take_stop_request() is False


def test_recordings_dir_override(monkeypatch, tmp_path):
    from common import paths
    monkeypatch.setenv("AUTOTRACE_RECORDINGS_DIR", str(tmp_path / "shared"))
    assert paths.default_recordings_dir() == tmp_path / "shared"
    assert (tmp_path / "shared").is_dir()


def test_resolve_app_from_source(tmp_path):
    launch = sandbox.resolve_app(tmp_path)
    assert launch.command and launch.folders
    guests = [f.guest for f in launch.folders]
    assert len(guests) == len(set(guests))


def test_running_check_does_not_crash():
    assert isinstance(sandbox.sandbox_running(), bool)
    assert isinstance(sandbox.sandbox_installed(), bool)
