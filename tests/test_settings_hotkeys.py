import json

from settings.config import SettingsManager, settings_from_dict
from settings.hotkeys import HotkeyManager, format_hotkey, parse_hotkey


def test_settings_validation_and_roundtrip(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({
        "recording": {"move_hz": 99999, "idle_threshold": "abc", "autosave_interval": -5},
        "playback": {"speed": 0, "repeat_count": 0, "loop": "yes"},
        "privacy": {"excluded_processes": ["A.exe", "a.EXE", "", 5]},
        "hotkeys": {"record_toggle": "Ctrl+Alt+R"},
    }), encoding="utf-8")
    m = SettingsManager(path)
    s = m.load()
    assert s.recording.move_hz == 240 and s.recording.idle_threshold == 3.0 and s.recording.autosave_interval == 0
    assert s.playback.speed == 0.1 and s.playback.repeat_count == 1 and s.playback.loop is False
    assert s.privacy.excluded_processes == ["A.exe", "5"]
    assert s.hotkeys.record_toggle == "Ctrl+Alt+R"

    seen = []
    m.on_change(seen.append)
    m.update("playback", speed=2.0, loop=True)
    assert seen == ["playback"]
    again = SettingsManager(path); again.load()
    assert again.data.playback.speed == 2.0 and again.data.playback.loop is True


def test_corrupt_settings_fall_back_to_defaults(tmp_path):
    path = tmp_path / "s.json"
    path.write_text("{{{", encoding="utf-8")
    m = SettingsManager(path)
    assert m.load().recording.move_hz == 60
    assert (tmp_path / "s.json.bak").exists()


def test_hotkey_parse_format():
    hk = parse_hotkey("Ctrl+Shift+F9")
    assert hk and hk.vk == 0x78 and hk.mods == {"ctrl", "shift"}
    assert format_hotkey(hk) == "Ctrl+Shift+F9"
    assert 0x11 in hk.vks() and 0xA2 in hk.vks() and 0x78 in hk.vks()
    assert parse_hotkey("Ctrl+Alt+Del").vk == 0x2E
    assert parse_hotkey("") is None and parse_hotkey("Ctrl+") is None and parse_hotkey("A+B") is None


def test_hotkey_manager_rejects_bad_and_duplicate():
    mgr = HotkeyManager(lambda a: None)
    errs = mgr.configure({"a": "F9", "b": "F9", "c": "A", "d": "nonsense", "e": "Ctrl+F10"})
    assert set(errs) == {"b", "c", "d"}
    assert 0x78 in mgr.binding_vks()


class _Data:
    def __init__(self, vk, flags=0):
        self.vkCode, self.flags = vk, flags


def test_hotkey_filter_fires_on_real_keys_only(monkeypatch):
    fired = []
    mgr = HotkeyManager(fired.append)
    assert not mgr.configure({"record_toggle": "Ctrl+Shift+F9", "emergency_stop": "Ctrl+Shift+F12"})
    monkeypatch.setattr(HotkeyManager, "_mods_now", staticmethod(lambda: frozenset({"ctrl", "shift"})))

    assert mgr._filter(0x100, _Data(0x78)) is False          # F9 down -> fires
    assert fired == ["record_toggle"]
    mgr._filter(0x100, _Data(0x78))                          # auto-repeat -> ignored
    assert fired == ["record_toggle"]
    mgr._filter(0x101, _Data(0x78))                          # release
    mgr._filter(0x100, _Data(0x7B, flags=0x10))              # injected F12 (e.g. from a replay) -> ignored
    assert fired == ["record_toggle"]
    mgr._filter(0x100, _Data(0x7B))                          # real F12 -> emergency stop
    assert fired == ["record_toggle", "emergency_stop"]

    monkeypatch.setattr(HotkeyManager, "_mods_now", staticmethod(lambda: frozenset({"ctrl"})))
    mgr._filter(0x101, _Data(0x7B))
    mgr._filter(0x100, _Data(0x7B))                          # modifiers don't match exactly -> ignored
    assert fired == ["record_toggle", "emergency_stop"]
