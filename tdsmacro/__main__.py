"""Portable entry point with diagnostics before GUI dependencies load."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys
import tempfile


def configure_logging():
    home = Path.home()
    base = (Path(os.environ.get("LOCALAPPDATA") or home) / "TDS Macro" if sys.platform == "win32"
            else Path(os.environ.get("XDG_STATE_HOME") or home / ".local/state") / "tds-macro")
    for directory in (base, Path(tempfile.gettempdir()) / "tds-macro"):
        try:
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / "startup.log"
            handler = RotatingFileHandler(path, maxBytes=256_000, backupCount=2, encoding="utf-8")
        except OSError:
            continue
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                            handlers=[handler])
        return path
    logging.basicConfig(level=logging.INFO)
    return None


def launch():
    path = configure_logging()
    try:
        logging.info("Starting TDS Macro on %s with Python %s", sys.platform, sys.version.split()[0])
        from .app import main
        main()
    except Exception:
        logging.exception("Application startup or runtime failed")
        message = f"TDS Macro could not start. Diagnostic log: {path}" if path else "TDS Macro could not start or write a log."
        if sys.stderr is not None:
            print(message, file=sys.stderr)
        elif sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, message, "TDS Macro", 0x10)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(launch())
