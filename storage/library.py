"""Recording library: one JSON file per recording plus a small metadata index.

* Writes are atomic (temp file + ``os.replace``), so a crash can never leave a
  half-written recording behind.
* ``index.json`` caches metadata so the library lists instantly even with many
  large recordings; it is rebuilt automatically when files change on disk.
* Import validates everything through :meth:`Recording.from_dict`.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from recorder.model import NAME_LIMIT, Recording

log = logging.getLogger(__name__)

MAX_IMPORT_BYTES = 256 * 1024 * 1024
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


class LibraryError(Exception):
    """User-presentable storage error."""


@dataclass
class RecordingMeta:
    id: str
    name: str
    created_at: str
    duration: float
    event_count: int
    action_count: int
    mode: str
    screen: tuple
    size_bytes: int = 0

    @staticmethod
    def from_recording(rec: Recording, size: int = 0) -> "RecordingMeta":
        return RecordingMeta(rec.id, rec.name, rec.created_at, rec.duration, rec.event_count,
                             rec.action_count, rec.mode, tuple(rec.screen), size)

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "created_at": self.created_at,
                "duration": self.duration, "event_count": self.event_count,
                "action_count": self.action_count, "mode": self.mode,
                "screen": list(self.screen), "size_bytes": self.size_bytes}

    @staticmethod
    def from_dict(d: dict) -> "RecordingMeta":
        screen = d.get("screen") or (0, 0)
        return RecordingMeta(str(d["id"]), str(d.get("name", "Untitled")), str(d.get("created_at", "")),
                             float(d.get("duration", 0.0)), int(d.get("event_count", 0)),
                             int(d.get("action_count", 0)), str(d.get("mode", "manual")),
                             (int(screen[0]), int(screen[1])), int(d.get("size_bytes", 0)))


def atomic_write_text(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


class RecordingStore:
    """CRUD + import/export for recordings in a directory."""

    def __init__(self, directory_provider: Callable[[], Path]):
        self._dir_provider = directory_provider
        self._lock = threading.RLock()

    # -- paths --------------------------------------------------------------
    @property
    def directory(self) -> Path:
        d = Path(self._dir_provider())
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _path(self, rid: str) -> Path:
        if not _SAFE_ID.match(rid):
            raise LibraryError("Invalid recording id")
        return self.directory / f"{rid}.json"

    @property
    def _index_path(self) -> Path:
        return self.directory / "index.json"

    # -- index ----------------------------------------------------------------
    def _read_index(self) -> dict:
        try:
            raw = json.loads(self._index_path.read_text(encoding="utf-8"))
            return {k: v for k, v in raw.get("items", {}).items() if isinstance(v, dict)}
        except (OSError, ValueError, AttributeError):
            return {}

    def _write_index(self, items: dict) -> None:
        try:
            atomic_write_text(self._index_path, json.dumps({"items": items}, separators=(",", ":")))
        except OSError as exc:
            log.warning("could not write library index: %s", exc)

    def list(self) -> list:
        """Metadata for every recording, newest first (re-indexing changed files)."""
        with self._lock:
            index = self._read_index()
            files = {p.stem: p for p in self.directory.glob("*.json") if p.name != "index.json"
                     and _SAFE_ID.match(p.stem)}
            changed = False
            for rid in list(index):
                if rid not in files:
                    del index[rid]
                    changed = True
            for rid, p in files.items():
                try:
                    st = p.stat()
                except OSError:
                    continue
                entry = index.get(rid)
                if entry and entry.get("_mtime") == st.st_mtime_ns and entry.get("size_bytes") == st.st_size:
                    continue
                try:
                    rec = self._load_file(p)
                except LibraryError as exc:
                    log.warning("skipping unreadable recording %s: %s", p.name, exc)
                    index.pop(rid, None)
                    continue
                meta = RecordingMeta.from_recording(rec, st.st_size).to_dict()
                meta["_mtime"] = st.st_mtime_ns
                index[rid] = meta
                changed = True
            if changed:
                self._write_index(index)
            metas = []
            for entry in index.values():
                try:
                    metas.append(RecordingMeta.from_dict(entry))
                except (KeyError, TypeError, ValueError):
                    continue
            metas.sort(key=lambda m: m.created_at, reverse=True)
            return metas

    # -- load / save --------------------------------------------------------
    def _load_file(self, path: Path, *, new_id: bool = False) -> Recording:
        try:
            if path.stat().st_size > MAX_IMPORT_BYTES:
                raise LibraryError("File is too large to be an AutoTrace recording")
            data = json.loads(path.read_text(encoding="utf-8"))
            return Recording.from_dict(data, new_id=new_id)
        except LibraryError:
            raise
        except (OSError, ValueError, RecursionError) as exc:
            raise LibraryError(f"Not a valid AutoTrace recording: {exc}") from exc

    def load(self, rid: str) -> Recording:
        with self._lock:
            path = self._path(rid)
            if not path.exists():
                raise LibraryError("Recording no longer exists")
            rec = self._load_file(path)
            rec.id = rid
            return rec

    def save(self, rec: Recording) -> RecordingMeta:
        with self._lock:
            path = self._path(rec.id)
            try:
                atomic_write_text(path, json.dumps(rec.to_dict(), separators=(",", ":")))
            except OSError as exc:
                raise LibraryError(f"Could not save recording: {exc}") from exc
            st = path.stat()
            index = self._read_index()
            meta = RecordingMeta.from_recording(rec, st.st_size)
            entry = meta.to_dict()
            entry["_mtime"] = st.st_mtime_ns
            index[rec.id] = entry
            self._write_index(index)
            return meta

    def rename(self, rid: str, new_name: str) -> RecordingMeta:
        name = " ".join(str(new_name).split())[:NAME_LIMIT]
        if not name:
            raise LibraryError("Name cannot be empty")
        with self._lock:
            rec = self.load(rid)
            rec.name = name
            return self.save(rec)

    def delete(self, rid: str) -> None:
        with self._lock:
            path = self._path(rid)
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                raise LibraryError(f"Could not delete recording: {exc}") from exc
            index = self._read_index()
            if index.pop(rid, None) is not None:
                self._write_index(index)

    # -- import / export ------------------------------------------------------
    def export_to(self, rid: str, destination: Path) -> Path:
        rec = self.load(rid)
        dest = Path(destination)
        try:
            atomic_write_text(dest, json.dumps(rec.to_dict(), indent=1))
        except OSError as exc:
            raise LibraryError(f"Could not export: {exc}") from exc
        return dest

    def import_from(self, source: Path) -> RecordingMeta:
        """Validate and add an external JSON file; never overwrites existing items."""
        rec = self._load_file(Path(source), new_id=False)
        with self._lock:
            if self._path(rec.id).exists():
                import uuid
                rec.id = uuid.uuid4().hex
            if rec.mode == "manual":
                rec.mode = "imported"
            return self.save(rec)
