"""User-triggered, foreground-checked Windows evidence sessions and local ZIP export."""
from __future__ import annotations

import ctypes as C
from ctypes import wintypes as W
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import re
import sys
from threading import Event, Thread
from uuid import uuid4
from zipfile import ZIP_STORED, ZipFile

from .game_capture import SAMPLES, WindowsCapture, capture_sample


HOTKEYS = {f"Ctrl+Shift+F{n}": 0x70+n-1 for n in range(9, 13)}
ZIP_LIMIT = 29_000_000
CAPTURE_ENTRY = re.compile(r"[0-9]{3}-([a-z][a-z-]*)")


class WindowsCaptureHotkey:
    """Register only the requested shortcut; never log keys or send input."""

    def __init__(self, key):
        if sys.platform != "win32":
            raise OSError("Capture hotkeys require Windows.")
        self.user = C.WinDLL("user32", use_last_error=True)
        self.user.RegisterHotKey.argtypes = [W.HWND, C.c_int, W.UINT, W.UINT]
        self.user.UnregisterHotKey.argtypes = [W.HWND, C.c_int]
        self.user.PeekMessageW.argtypes = [C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT]
        if not self.user.RegisterHotKey(None, 1, 0x4006, HOTKEYS[key]):
            raise OSError(f"Could not register {key}. Choose another shortcut.")
        if not self.user.RegisterHotKey(None, 2, 0x4007, HOTKEYS[key]):
            self.user.UnregisterHotKey(None, 1)
            raise OSError(f"Could not register Alt+{key} for skipping labels. Choose another shortcut.")

    def event(self):
        message = W.MSG()
        if self.user.PeekMessageW(C.byref(message), None, 0x0312, 0x0312, 1):
            return "skip" if message.wParam == 2 else "capture"
        return None

    def close(self):
        self.user.UnregisterHotKey(None, 2)
        self.user.UnregisterHotKey(None, 1)


@dataclass(frozen=True)
class CaptureProgress:
    saved: int
    total: int
    note: str


class EvidenceSession:
    def __init__(self, root, key, labels, *, mode="fullscreen", language="en", scale=100,
                 hotkey_factory=WindowsCaptureHotkey, source_factory=WindowsCapture, save=capture_sample):
        self.labels = tuple(labels)
        if not 1 <= len(self.labels) <= 120 or any(label not in SAMPLES for label in self.labels):
            raise ValueError("Choose 1–120 known evidence labels, in capture order.")
        if key not in HOTKEYS:
            raise ValueError("Choose a listed capture shortcut.")
        self.folder = root / ("session-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:8])
        self.options = {"mode": mode, "language": language, "scale": scale}
        self.key, self.hotkey_factory, self.source_factory, self.save = key, hotkey_factory, source_factory, save
        self.progress = CaptureProgress(0, len(labels), "Registering the shortcut.")
        self.stop_event = Event()
        self.thread = Thread(target=self.run, name="evidence-hotkey", daemon=True)

    def stop(self):
        self.stop_event.set()

    def run(self):
        shortcut = None
        saved = skipped = 0
        total = len(self.labels)
        try:
            source = self.source_factory()
            shortcut = self.hotkey_factory(self.key)
            for number, label in enumerate(self.labels):
                self.progress = CaptureProgress(saved, total, f"{self.key} saves {label} ({number+1}/{total}).")
                while not self.stop_event.wait(.025):
                    event = shortcut.event()
                    if event is None:
                        continue
                    if event == "skip":
                        skipped += 1
                        break
                    try:
                        self.save(self.folder, label, source=source, sequence=number+1, **self.options)
                    except (OSError, ValueError) as error:
                        self.progress = CaptureProgress(saved, total, f"{error} Still waiting for {label}.")
                        continue
                    saved += 1
                    break
                else:
                    self.progress = CaptureProgress(saved, total, "Capture session stopped.")
                    return
            self.progress = CaptureProgress(saved, total, f"Capture session complete. {skipped} labels skipped.")
        except (OSError, ValueError, AttributeError) as error:
            self.progress = CaptureProgress(saved, total, str(error))
        finally:
            if shortcut is not None:
                shortcut.close()


def export_session(source: Path, destination: Path, *, limit=ZIP_LIMIT):
    """Keep each capture pair together and verify every independently extractable ZIP."""
    limit = min(limit, ZIP_LIMIT)
    groups, current, total = [], [], 22
    for capture in sorted(source.iterdir()):
        match = CAPTURE_ENTRY.fullmatch(capture.name)
        if not match or match[1] not in SAMPLES or not capture.is_dir() or capture.is_symlink():
            continue
        pair = [capture / name for name in ("client.png", "capture.json")]
        if not all(path.is_file() and not path.is_symlink() for path in pair):
            raise ValueError(f"Incomplete capture pair in {capture.name}.")
        size = 0
        for path in pair:
            name_bytes = len(str(path.relative_to(source)).encode("utf-8"))
            size += path.stat().st_size + 76 + 2*name_bytes + 64
        if size+22 >= limit:
            raise ValueError(f"{capture.name} alone is too large for an evidence ZIP.")
        if total+size >= limit:
            groups.append(current)
            current, total = [], 22
        current.extend(pair)
        total += size
    if current:
        groups.append(current)
    if not groups:
        raise ValueError("The session has no complete captures.")
    output = destination / (source.name + "-export-" + uuid4().hex[:6])
    output.mkdir()
    try:
        for index, group in enumerate(groups, start=1):
            archive = output / f"{source.name}-part-{index:02d}.zip"
            with ZipFile(archive, "w", ZIP_STORED, allowZip64=False) as target:
                for path in group:
                    target.write(path, path.relative_to(source).as_posix())
            if archive.stat().st_size >= limit:
                raise ValueError("An exported ZIP exceeded the size limit.")
    except (OSError, ValueError):
        for archive in output.glob("*.zip"):
            archive.unlink(missing_ok=True)
        output.rmdir()
        raise
    return output, len(groups)
