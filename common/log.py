"""Logging setup: rotating file in %APPDATA%\\AutoTrace\\logs plus stderr."""

from __future__ import annotations

import logging
import logging.handlers
import sys
import threading

from common.paths import logs_dir

_configured = False


def setup_logging(level: int = logging.INFO) -> None:
    global _configured
    if _configured:
        return
    _configured = True
    root = logging.getLogger()
    root.setLevel(level)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(threadName)s %(name)s: %(message)s")
    try:
        fh = logging.handlers.RotatingFileHandler(
            logs_dir() / "autotrace.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError:
        pass
    if sys.stderr is not None:
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(fmt)
        root.addHandler(sh)

    def _excepthook(exc_type, exc, tb):
        logging.getLogger("autotrace").critical("Unhandled exception", exc_info=(exc_type, exc, tb))

    def _thread_hook(args):
        logging.getLogger("autotrace").critical(
            "Unhandled exception in thread %s", args.thread.name if args.thread else "?",
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = _excepthook
    threading.excepthook = _thread_hook
