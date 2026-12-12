"""Crash-recovery journal.

While a recording runs, the recorder periodically appends committed events to
``recovery/<id>.journal.jsonl`` (one JSON object per line, header first). On a
clean stop the journal is deleted. If AutoTrace is killed, crashes or the PC
loses power, the journal is still there at the next start and can be turned
back into a recording. A torn last line is tolerated.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Callable, Optional

from recorder.model import Event, Recording, local_stamp, utc_now_iso

log = logging.getLogger(__name__)

SUFFIX = ".journal.jsonl"


class RecoveryJournal:
    """Implements :class:`recorder.recorder.CheckpointSink`."""

    def __init__(self, directory_provider: Callable[[], Path]):
        self._dir_provider = directory_provider
        self._fh = None
        self._path: Optional[Path] = None
        self._lock = threading.Lock()

    @property
    def directory(self) -> Path:
        d = Path(self._dir_provider())
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def active_path(self) -> Optional[Path]:
        return self._path

    def begin(self, meta: dict) -> None:
        with self._lock:
            self._close_locked()
            self._path = self.directory / f"{meta['id']}{SUFFIX}"
            self._fh = open(self._path, "w", encoding="utf-8")
            self._fh.write(json.dumps({"autotrace_journal": 1, **meta}) + "\n")
            self._sync_locked()

    def write(self, events: list) -> None:
        with self._lock:
            if self._fh is None or not events:
                return
            self._fh.write("".join(json.dumps(e.to_dict(), separators=(",", ":")) + "\n" for e in events))
            self._sync_locked()

    def finish(self, keep: bool) -> None:
        with self._lock:
            path = self._path
            self._close_locked()
            self._path = None
            if not keep and path is not None:
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    log.warning("could not remove journal %s: %s", path, exc)

    def _sync_locked(self) -> None:
        self._fh.flush()
        try:
            os.fsync(self._fh.fileno())
        except OSError:
            pass

    def _close_locked(self) -> None:
        if self._fh is not None:
            try:
                self._fh.close()
            except OSError:
                pass
            self._fh = None


def find_orphans(directory: Path, ignore: Optional[Path] = None) -> list:
    """Journals left behind by an unexpected shutdown (oldest first)."""
    directory = Path(directory)
    out = [p for p in directory.glob(f"*{SUFFIX}") if ignore is None or p != ignore]
    out.sort(key=lambda p: p.stat().st_mtime)
    return out


def load_journal(path: Path) -> Optional[Recording]:
    """Rebuild a recording from a journal. Returns None if nothing usable inside."""
    path = Path(path)
    header = None
    events: list = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh):
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    break  # torn final write: keep what we have
                if i == 0:
                    if not isinstance(obj, dict) or "autotrace_journal" not in obj:
                        return None
                    header = obj
                    continue
                try:
                    events.append(Event.from_dict(obj))
                except ValueError:
                    continue
    except OSError as exc:
        log.warning("cannot read journal %s: %s", path, exc)
        return None
    if header is None or not events:
        return None
    screen = header.get("screen") or (0, 0)
    try:
        screen = (int(screen[0]), int(screen[1]))
    except (TypeError, ValueError, IndexError):
        screen = (0, 0)
    stamp = local_stamp(str(header.get("created_at", "")))
    rec = Recording(
        name=f"Recovered {stamp}".strip() if stamp else "Recovered recording",
        events=events,
        id=str(header.get("id") or ""),
        created_at=str(header.get("created_at", ""))[:40] or utc_now_iso(),
        mode="recovered",
        screen=screen,
    )
    if not rec.id or len(rec.id) < 8:
        import uuid
        rec.id = uuid.uuid4().hex
    rec.recompute()
    return rec
