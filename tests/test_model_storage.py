import json

import pytest

from recorder.model import CLICK, IDLE, KEY_DOWN, KEY_UP, MOVE, SCROLL, Event, Recording
from storage import LibraryError, RecordingStore, RecoveryJournal, find_orphans, load_journal


def sample_recording(name="demo"):
    evs = [
        Event(t=0.10, type=MOVE, x=10, y=20),
        Event(t=0.20, type=CLICK, x=10, y=20, button="left", pressed=True),
        Event(t=0.25, type=CLICK, x=10, y=20, button="left", pressed=False),
        Event(t=0.40, type=KEY_DOWN, vk=0x41, sc=0x1E, name="A"),
        Event(t=0.45, type=KEY_UP, vk=0x41, sc=0x1E, name="A"),
        Event(t=0.50, type=SCROLL, x=10, y=20, dx=0, dy=-120),
        Event(t=4.00, type=IDLE, duration=3.5),
    ]
    rec = Recording(name=name, events=evs, duration=4.2, screen=(1920, 1080))
    rec.recompute()
    return rec


def test_event_roundtrip_and_counts():
    rec = sample_recording()
    again = Recording.from_dict(json.loads(json.dumps(rec.to_dict())))
    assert again.event_count == 7
    assert again.action_count == 3  # click down, key down, scroll
    assert [e.type for e in again.events] == [e.type for e in rec.events]
    assert again.events[1].dt == pytest.approx(0.10)
    assert again.duration >= 4.0


@pytest.mark.parametrize("bad", [
    {"format": "other", "version": 1, "events": []},
    {"format": "autotrace-recording", "version": 99, "events": []},
    {"format": "autotrace-recording", "version": 1, "events": "nope"},
    {"format": "autotrace-recording", "version": 1, "events": [{"type": "exec", "t": 0}]},
    {"format": "autotrace-recording", "version": 1, "events": [{"type": "key_down", "t": 0, "vk": 9999}]},
    {"format": "autotrace-recording", "version": 1, "events": [{"type": "click", "t": 0, "x": 1, "y": 1, "button": "foo"}]},
])
def test_validation_rejects_bad_files(bad):
    with pytest.raises(ValueError):
        Recording.from_dict(bad)


def test_store_crud_import_export(tmp_path):
    store = RecordingStore(lambda: tmp_path / "lib")
    rec = sample_recording("first")
    meta = store.save(rec)
    assert meta.action_count == 3
    assert [m.name for m in store.list()] == ["first"]

    store.rename(rec.id, "  renamed   twice ")
    assert store.list()[0].name == "renamed twice"
    assert store.load(rec.id).event_count == 7

    out = store.export_to(rec.id, tmp_path / "out.json")
    imported = store.import_from(out)
    assert imported.id != rec.id          # never overwrites an existing recording
    assert len(store.list()) == 2

    store.delete(rec.id)
    assert [m.id for m in store.list()] == [imported.id]
    with pytest.raises(LibraryError):
        store.load(rec.id)


def test_store_rejects_garbage_and_traversal(tmp_path):
    store = RecordingStore(lambda: tmp_path / "lib")
    junk = tmp_path / "junk.json"
    junk.write_text("{not json", encoding="utf-8")
    with pytest.raises(LibraryError):
        store.import_from(junk)
    with pytest.raises(LibraryError):
        store.load("../../etc/passwd")


def test_journal_recovery_survives_torn_write(tmp_path):
    j = RecoveryJournal(lambda: tmp_path)
    rec = sample_recording()
    j.begin({"id": rec.id, "name": "x", "mode": "manual", "created_at": rec.created_at, "screen": [1920, 1080]})
    j.write(rec.events[:4])
    j.write(rec.events[4:])
    path = j.active_path
    j.finish(keep=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write('{"t": 9.0, "type": "mov')   # simulated crash mid-write
    orphans = find_orphans(tmp_path)
    assert orphans == [path]
    back = load_journal(path)
    assert back is not None and back.event_count == 7 and back.mode == "recovered"

    j.begin({"id": "a" * 16, "name": "y", "mode": "manual", "created_at": rec.created_at})
    j.finish(keep=False)
    assert len(find_orphans(tmp_path)) == 1
