"""Glue between the GUI-independent engines and the Qt widgets.

All engine callbacks arrive on worker/hook threads; they are turned into Qt
signals here so every widget only ever runs on the GUI thread, and the hook
threads are never blocked by the interface.
"""

from __future__ import annotations

import logging
import queue
from enum import Enum
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal

from common import winapi
from common.paths import default_recordings_dir, recordings_dir_override, recovery_dir, settings_file
from playback import PlaybackEngine, PlaybackOptions, PlaybackState
from recorder import PrivacyMonitor, Recorder, RecorderState
from recorder.model import Recording
from settings import SettingsManager
from settings.hotkeys import HotkeyManager
from storage import (LibraryError, RecordingMeta, RecordingStore, RecoveryJournal, find_orphans,
                     load_journal)
from workspace import sandbox

log = logging.getLogger(__name__)


class AppState(str, Enum):
    IDLE = "idle"
    RECORDING = "recording"
    REC_PAUSED = "rec_paused"
    COUNTDOWN = "countdown"
    PLAYING = "playing"
    PLAY_PAUSED = "play_paused"


class AppController(QObject):
    stateChanged = Signal(str)
    statsChanged = Signal(float, int, int)        # duration, actions, events
    eventsCommitted = Signal(list)
    idleChanged = Signal(bool)
    privacyChanged = Signal(object)               # reason (str) or None
    playbackProgress = Signal(object)
    playbackFinished = Signal(str, object)        # reason, error
    currentChanged = Signal(object)               # Recording | None
    recordingSaved = Signal(object)               # RecordingMeta
    libraryChanged = Signal()
    automaticChanged = Signal(bool)
    toast = Signal(str, str)                      # message, kind

    # thread -> GUI bridges
    _recStateSig = Signal(object)
    _playStateSig = Signal(object)
    _idleSig = Signal(bool)
    _privacySig = Signal(object)
    _progressSig = Signal(object)
    _finishedSig = Signal(str, object)
    _hotkeySig = Signal(str)
    _errorSig = Signal(str)

    def __init__(self, settings: SettingsManager, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.settings = settings
        self.store = RecordingStore(self._recordings_dir)
        self.journal = RecoveryJournal(recovery_dir)
        self.privacy = PrivacyMonitor(lambda: self.settings.data.privacy)
        self.recorder = Recorder(lambda: self.settings.data.recording, privacy=self.privacy, sink=self.journal)
        self.engine = PlaybackEngine()
        self.hotkeys = HotkeyManager(self._hotkeySig.emit)
        self.current: Optional[Recording] = None
        self.automatic = False
        self._state = AppState.IDLE
        self._ev_q: "queue.SimpleQueue" = queue.SimpleQueue()
        self._shut_down = False
        self._seg_check = 0

        self.recorder.add_listener(
            on_events=self._ev_q.put,
            on_state=self._recStateSig.emit,
            on_idle=self._idleSig.emit,
            on_privacy=self._privacySig.emit,
            on_error=self._errorSig.emit,
        )
        self.engine.add_listener(
            on_progress=self._progressSig.emit,
            on_state=self._playStateSig.emit,
            on_finished=self._finishedSig.emit,
        )
        self._recStateSig.connect(lambda _s: self._refresh_state())
        self._playStateSig.connect(lambda _s: self._refresh_state())
        self._idleSig.connect(self.idleChanged)
        self._privacySig.connect(self.privacyChanged)
        self._progressSig.connect(self.playbackProgress)
        self._finishedSig.connect(self._on_playback_finished)
        self._hotkeySig.connect(self._handle_hotkey)
        self._errorSig.connect(lambda m: self.toast.emit(m, "error"))

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(100)
        self._tick_timer.timeout.connect(self._tick)

        # True inside the virtual desktop (Windows Sandbox guest)
        self.is_sandbox_guest = sandbox.is_guest()
        self._guest_poll = 0
        if self.is_sandbox_guest:
            sandbox.take_stop_request()  # drop a stale request from an earlier session

        # Recordings made inside the virtual desktop land in the same folder; refresh the
        # library when files appear there instead of waiting for the page to be reopened.
        self._lib_watch = QFileSystemWatcher(self)
        self._lib_debounce = QTimer(self)
        self._lib_debounce.setSingleShot(True)
        self._lib_debounce.setInterval(700)
        self._lib_debounce.timeout.connect(self.libraryChanged)
        self._lib_watch.directoryChanged.connect(lambda _p: self._lib_debounce.start())
        self.libraryChanged.connect(self._watch_library)

    # ----------------------------------------------------------------- setup
    def _recordings_dir(self) -> Path:
        override = recordings_dir_override()
        if override is not None:
            return override
        custom = self.settings.data.general.recordings_dir.strip()
        if custom:
            try:
                p = Path(custom)
                p.mkdir(parents=True, exist_ok=True)
                return p
            except OSError:
                log.warning("recordings folder %s unusable; falling back to default", custom)
        return default_recordings_dir()

    def start(self) -> None:
        self.apply_hotkeys()
        try:
            self.hotkeys.start()
        except Exception:  # noqa: BLE001
            log.exception("hotkey hook failed")
            self.toast.emit("Global hotkeys are unavailable on this system.", "warn")
        self._tick_timer.start()
        self._watch_library()

    def _watch_library(self) -> None:
        try:
            target = str(self.store.directory)
        except OSError:
            return
        current = self._lib_watch.directories()
        if current != [target]:
            if current:
                self._lib_watch.removePaths(current)
            self._lib_watch.addPath(target)

    def apply_hotkeys(self) -> dict:
        hk = self.settings.data.hotkeys
        errors = self.hotkeys.configure({
            "record_toggle": hk.record_toggle, "pause_toggle": hk.pause_toggle,
            "playback_toggle": hk.playback_toggle, "emergency_stop": hk.emergency_stop,
        })
        for action, msg in errors.items():
            self.toast.emit(f"Shortcut for {action.replace('_', ' ')}: {msg}", "warn")
        return errors

    # ----------------------------------------------------------------- state
    @property
    def state(self) -> AppState:
        return self._state

    def _compute_state(self) -> AppState:
        p, r = self.engine.state, self.recorder.state
        if p == PlaybackState.COUNTDOWN:
            return AppState.COUNTDOWN
        if p == PlaybackState.PLAYING:
            return AppState.PLAYING
        if p == PlaybackState.PAUSED:
            return AppState.PLAY_PAUSED
        if r == RecorderState.RECORDING:
            return AppState.RECORDING
        if r == RecorderState.PAUSED:
            return AppState.REC_PAUSED
        return AppState.IDLE

    def _refresh_state(self) -> None:
        new = self._compute_state()
        if new != self._state:
            self._state = new
            self.stateChanged.emit(new.value)
        if new == AppState.IDLE and self.automatic:
            self.automatic = False
            self.automaticChanged.emit(False)

    def _hotkey_vks(self) -> frozenset:
        return self.hotkeys.binding_vks()

    # ------------------------------------------------------------- recording
    def start_recording(self, mode: str = "manual") -> bool:
        if self._state != AppState.IDLE:
            return False
        try:
            self.recorder.start(mode=mode, ignore_vks=self._hotkey_vks())
        except Exception as exc:  # noqa: BLE001
            log.exception("could not start recording")
            self.toast.emit(f"Could not start recording: {exc}", "error")
            return False
        self.automatic = mode == "automatic"
        if self.automatic:
            self.automaticChanged.emit(True)
        self._refresh_state()
        return True

    def set_automatic(self, enabled: bool) -> None:
        if enabled:
            if self._state == AppState.IDLE:
                self.start_recording("automatic")
            else:
                self.automaticChanged.emit(self.automatic)
        elif self.automatic and self.recorder.is_active:
            self.stop_recording()

    def toggle_pause_recording(self) -> None:
        if self.recorder.state == RecorderState.RECORDING:
            self.recorder.pause(trim_vks=self._hotkey_vks())
        elif self.recorder.state == RecorderState.PAUSED:
            self.recorder.resume(ignore_vks=self._hotkey_vks())
        self._refresh_state()

    def stop_recording(self) -> Optional[Recording]:
        if not self.recorder.is_active:
            return None
        try:
            rec = self.recorder.stop(trim_vks=self._hotkey_vks())
        except Exception as exc:  # noqa: BLE001
            log.exception("stop failed")
            self.toast.emit(f"Stopping failed: {exc}", "error")
            self._refresh_state()
            return None
        self._refresh_state()
        self._store_finished(rec)
        return rec

    def _store_finished(self, rec: Recording, *, quiet: bool = False) -> None:
        if rec.event_count == 0:
            self.journal.finish(False)
            if not quiet:
                self.toast.emit("Nothing was recorded.", "warn")
            self.currentChanged.emit(self.current)  # restore the timeline of the loaded recording
            return
        try:
            meta = self.store.save(rec)
        except LibraryError as exc:
            self.journal.finish(True)  # keep the journal: it can be recovered next launch
            self.toast.emit(f"Could not save the recording: {exc}", "error")
            return
        self.journal.finish(False)
        self.current = rec
        self.currentChanged.emit(rec)
        self.recordingSaved.emit(meta)
        self.libraryChanged.emit()
        if not quiet:
            self.toast.emit(f"Saved “{rec.name}” – {rec.action_count} actions", "ok")

    def _rotate_segment(self) -> None:
        seg = self.recorder.split()
        if seg is None:
            return
        if seg.event_count:
            try:
                meta = self.store.save(seg)
                self.recordingSaved.emit(meta)
                self.libraryChanged.emit()
                self.toast.emit(f"Automatic mode saved a segment ({seg.action_count} actions).", "info")
            except LibraryError as exc:
                self.toast.emit(f"Could not save segment: {exc}", "error")

    # -------------------------------------------------------------- playback
    def screen_mismatch(self, rec: Recording) -> Optional[tuple]:
        now = tuple(winapi.primary_screen_size())
        old = tuple(rec.screen or (0, 0))
        if old[0] and old[1] and old != now:
            return old, now
        return None

    def play(self, rec: Optional[Recording] = None) -> bool:
        if self._state != AppState.IDLE:
            return False
        rec = rec or self.current
        if rec is None or rec.event_count == 0:
            self.toast.emit("Record or load something first.", "warn")
            return False
        if rec is not self.current:
            self.current = rec
            self.currentChanged.emit(rec)
        s = self.settings.data.playback
        opts = PlaybackOptions(speed=s.speed, repeat=s.repeat_count, loop=s.loop, repeat_delay=s.repeat_delay,
                               countdown=s.countdown, compress_idle=s.compress_idle, idle_cap=s.idle_cap)
        ok = self.engine.play(rec, opts)
        self._refresh_state()
        return ok

    def toggle_pause_playback(self) -> None:
        self.engine.toggle_pause()
        self._refresh_state()

    def emergency_stop(self) -> None:
        """Terminate playback right now (button, overlay, tray and global hotkey).

        On the host this also reaches AutoTrace inside the virtual desktop."""
        if self.engine.is_active:
            self.engine.stop()
            return
        if not self.is_sandbox_guest and self.stop_virtual_desktop_playback(quiet_if_closed=True):
            return
        self.toast.emit("Nothing is playing.", "info")

    # -------------------------------------------------------- virtual desktop
    def open_virtual_desktop(self) -> bool:
        s = self.settings.data.sandbox
        opts = sandbox.SandboxOptions(memory_mb=s.memory_gb * 1024, networking=s.networking, gpu=s.gpu,
                                      clipboard=s.clipboard, include_chrome=s.include_chrome)
        try:
            sandbox.launch(opts, self._recordings_dir(), settings_file())
        except sandbox.SandboxError as exc:
            self.toast.emit(str(exc), "error")
            return False
        except Exception as exc:  # noqa: BLE001
            log.exception("virtual desktop launch failed")
            self.toast.emit(f"Could not open the virtual desktop: {exc}", "error")
            return False
        self.toast.emit("Starting the virtual desktop. AutoTrace opens inside it in a few seconds.", "ok")
        return True

    def stop_virtual_desktop_playback(self, quiet_if_closed: bool = False) -> bool:
        """Ask AutoTrace inside the virtual desktop to stop playback. False if it is not open."""
        if not sandbox.sandbox_running():
            if not quiet_if_closed:
                self.toast.emit("The virtual desktop is not open.", "info")
            return False
        if sandbox.request_stop():
            self.toast.emit("Stop sent to the virtual desktop.", "info")
            return True
        self.toast.emit("Could not reach the virtual desktop.", "error")
        return False

    def stop_all(self) -> None:
        if self.engine.is_active:
            self.engine.stop()
        elif self.recorder.is_active:
            self.stop_recording()

    def set_playback_speed(self, speed: float) -> None:
        self.settings.update("playback", speed=speed)
        self.engine.set_speed(speed)

    def _on_playback_finished(self, reason: str, error) -> None:
        self._refresh_state()
        self.playbackFinished.emit(reason, error)
        if reason == "error":
            self.toast.emit(f"Playback failed: {error}", "error")
        elif reason == "completed":
            self.toast.emit("Playback finished.", "ok")
        else:
            self.toast.emit("Playback stopped.", "info")

    # ---------------------------------------------------------------- hotkeys
    def _handle_hotkey(self, action: str) -> None:
        st = self._state
        if action == "emergency_stop":
            self.emergency_stop()
        elif action == "record_toggle":
            if st == AppState.IDLE:
                self.start_recording("manual")
            elif st in (AppState.RECORDING, AppState.REC_PAUSED):
                self.stop_recording()
        elif action == "pause_toggle":
            if st in (AppState.RECORDING, AppState.REC_PAUSED):
                self.toggle_pause_recording()
            elif st in (AppState.PLAYING, AppState.PLAY_PAUSED, AppState.COUNTDOWN):
                self.toggle_pause_playback()
        elif action == "playback_toggle":
            if st == AppState.IDLE:
                self.play()
            elif st in (AppState.PLAYING, AppState.PLAY_PAUSED, AppState.COUNTDOWN):
                self.emergency_stop()

    # ---------------------------------------------------------------- library
    def library(self) -> list:
        try:
            return self.store.list()
        except Exception:  # noqa: BLE001
            log.exception("library listing failed")
            return []

    def load_recording(self, rid: str) -> Optional[Recording]:
        try:
            rec = self.store.load(rid)
        except LibraryError as exc:
            self.toast.emit(str(exc), "error")
            self.libraryChanged.emit()
            return None
        self.current = rec
        self.currentChanged.emit(rec)
        return rec

    def rename_recording(self, rid: str, name: str) -> bool:
        try:
            self.store.rename(rid, name)
        except LibraryError as exc:
            self.toast.emit(str(exc), "error")
            return False
        if self.current is not None and self.current.id == rid:
            self.current.name = " ".join(name.split())
            self.currentChanged.emit(self.current)
        self.libraryChanged.emit()
        return True

    def delete_recording(self, rid: str) -> bool:
        try:
            self.store.delete(rid)
        except LibraryError as exc:
            self.toast.emit(str(exc), "error")
            return False
        if self.current is not None and self.current.id == rid:
            self.current = None
            self.currentChanged.emit(None)
        self.libraryChanged.emit()
        self.toast.emit("Recording deleted.", "info")
        return True

    def export_recording(self, rid: str, path: Path) -> bool:
        try:
            self.store.export_to(rid, path)
        except LibraryError as exc:
            self.toast.emit(str(exc), "error")
            return False
        self.toast.emit(f"Exported to {Path(path).name}", "ok")
        return True

    def import_recording(self, path: Path) -> Optional[RecordingMeta]:
        try:
            meta = self.store.import_from(path)
        except LibraryError as exc:
            self.toast.emit(str(exc), "error")
            return None
        self.libraryChanged.emit()
        self.toast.emit(f"Imported “{meta.name}”", "ok")
        return meta

    # --------------------------------------------------------------- recovery
    def pending_recoveries(self) -> list:
        try:
            return find_orphans(recovery_dir(), ignore=self.journal.active_path)
        except OSError:
            return []

    def recover(self, path: Path) -> Optional[RecordingMeta]:
        rec = load_journal(path)
        if rec is None:
            self.discard_recovery(path)
            return None
        try:
            if self.store._path(rec.id).exists():  # already saved before the crash happened
                import uuid
                rec.id = uuid.uuid4().hex
            meta = self.store.save(rec)
        except LibraryError as exc:
            self.toast.emit(f"Could not recover: {exc}", "error")
            return None
        self.discard_recovery(path)
        self.libraryChanged.emit()
        return meta

    def discard_recovery(self, path: Path) -> None:
        try:
            Path(path).unlink()
        except OSError:
            pass

    # ------------------------------------------------------------------- tick
    def _tick(self) -> None:
        if self.is_sandbox_guest:
            self._guest_poll += 1
            if self._guest_poll >= 3:
                self._guest_poll = 0
                if sandbox.take_stop_request() and self.engine.is_active:
                    log.info("stop requested by the host")
                    self.engine.stop()
        batch: list = []
        while True:
            try:
                batch.extend(self._ev_q.get_nowait())
            except queue.Empty:
                break
        if batch:
            self.eventsCommitted.emit(batch)
        s = self.recorder.stats()
        if s.state != RecorderState.IDLE:
            self.statsChanged.emit(s.duration, s.actions, s.events)
            self._seg_check += 1
            if self.automatic and self._seg_check >= 50 and s.state == RecorderState.RECORDING:
                self._seg_check = 0
                minutes = self.settings.data.recording.auto_segment_minutes
                if minutes > 0 and s.duration >= minutes * 60:
                    self._rotate_segment()

    # --------------------------------------------------------------- shutdown
    def emergency_flush(self) -> None:
        """Best-effort: persist whatever is recorded (called on crash / forced exit)."""
        try:
            self.recorder.flush_checkpoint()
        except Exception:  # noqa: BLE001
            log.exception("emergency flush failed")

    def shutdown(self) -> None:
        if self._shut_down:
            return
        self._shut_down = True
        self._tick_timer.stop()
        try:
            self.engine.stop(wait=True, timeout=2.0)
        except Exception:  # noqa: BLE001
            log.exception("engine stop failed")
        if self.recorder.is_active:
            try:
                rec = self.recorder.stop(trim_vks=self._hotkey_vks())
                self._store_finished(rec, quiet=True)
            except Exception:  # noqa: BLE001
                log.exception("final save failed; journal kept for recovery")
        self.hotkeys.stop()
        self.privacy.stop()
        self.settings.save()
