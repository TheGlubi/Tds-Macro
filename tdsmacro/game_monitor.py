"""Background, viewport-gated game observation and optional local UI evidence."""
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import threading
import time
from uuid import uuid4

from PIL import Image

from .desktop import capture_pixels
from .game_capture import Client, WindowsCapture, capture_visible
from .operator import Evidence, SUPPORTED, viewport_mismatches
from .profile import write_bytes, write_json
from .tds_recognition import panel_readings
from .visual import Frame, Reading
from .wave import WAVE_COUNTER, read_wave


INTERVAL = .25
MAX_AGE = .8
EVIDENCE_INTERVAL = 3
EVIDENCE_LIMIT = 1200
EVIDENCE_BYTES = 192 * 1024**2
EVIDENCE_REGIONS = {
    "wave": (905, 33, 1057, 106),
    "cash": (1490, 1348, 1680, 1400),
    "tower_panel": (12, 430, 345, 846),
}
# The recording's voice overlay intersects the tower portrait. Keep only UI bands
# above and below it while preserving the existing crop map.
TOWER_PORTRAIT_BAND = (12, 497, 345, 663)


def redact_portrait(crop):
    x, y = EVIDENCE_REGIONS["tower_panel"][:2]
    left, top, right, bottom = TOWER_PORTRAIT_BAND
    crop.paste((0, 0, 0), (left-x, top-y, right-x, bottom-y))


def verify_client(client):
    if not client.fills_monitor or client.size != SUPPORTED.size or client.dpi != SUPPORTED.dpi:
        raise OSError("Unsupported viewport. Use fullscreen 2560 × 1440 at 100% Windows scaling.")


def interpret(frame):
    mismatches = viewport_mismatches(frame, SUPPORTED)
    if mismatches:
        raise ValueError("Unsupported viewport: " + ", ".join(mismatches) + ".")
    wave, quality, reason = read_wave(frame.image)
    return {**panel_readings(frame), "wave": Evidence(
        Reading(wave, frame.id, frame.timestamp, WAVE_COUNTER, "tds.glyph.wave.v1", quality), reason)}


@dataclass(frozen=True)
class MonitorView:
    status: str
    fields: dict[str, Evidence] | None = None
    client: Client | None = None
    captured_at: float = 0.0
    strategy: object | None = None


class EvidenceBatch:
    """Save small, mapped crops. The full client image is only kept in memory."""

    def __init__(self, parent):
        self.folder = parent / (datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:8])
        self.count = 0
        self.total_bytes = 0
        self.next_sample = 0.0
        self.closed = False
        self.digests = set()
        self.status = "Evidence armed. Waiting for the first valid Roblox frame."

    def add(self, frame, client, still_current):
        if self.closed or frame.timestamp < self.next_sample:
            return
        self.next_sample = frame.timestamp + EVIDENCE_INTERVAL
        regions = {}
        crops = []
        left = 0
        for name, box in EVIDENCE_REGIONS.items():
            crop = frame.image.crop(box)
            if name == "tower_panel":
                redact_portrait(crop)
            regions[name] = {"client_box": box, "image_box": (left, 0, left+crop.width, crop.height)}
            crops.append((crop, left))
            left += crop.width
        sheet = Image.new("RGB", (left, max(crop.height for crop, _ in crops)))
        for crop, x in crops:
            sheet.paste(crop, (x, 0))
        digest = sha256(sheet.tobytes()).digest()
        if digest in self.digests:
            return

        with BytesIO() as image:
            sheet.save(image, format="PNG", compress_level=3)
            data = image.getvalue()
        if self.count >= EVIDENCE_LIMIT or self.total_bytes + len(data) > EVIDENCE_BYTES:
            self.closed = True
            self.status = f"Evidence limit reached. {self.count} samples saved."
            return
        if not still_current():
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        stem = self.folder / f"sample-{self.count+1:04}"
        png = stem.with_suffix(".png")
        write_bytes(png, data)
        try:
            write_json(stem.with_suffix(".json"), {
                "schema_version": 1, "utc": datetime.now(timezone.utc).isoformat(),
                "viewport": asdict(SUPPORTED), "declared_settings": ["language", "ui_scale_percent"],
                "client_rect": client.rect, "monitor_rect": client.monitor_rect,
                "regions": regions, "image": png.name,
            })
        except OSError:
            png.unlink(missing_ok=True)
            raise
        self.count += 1
        self.total_bytes += len(data)
        self.digests.add(digest)
        self.status = f"{self.count} evidence samples saved locally."


class GameMonitor:
    def __init__(self, evidence_dir: Path | None = None, *, source_factory=WindowsCapture,
                 screenshot=capture_pixels, dry_run=None):
        self.source_factory = source_factory
        self.screenshot = screenshot
        self.dry_run = dry_run
        self.source = None
        self.batch = EvidenceBatch(evidence_dir) if evidence_dir is not None else None
        self.stop_event = threading.Event()
        self.latest = MonitorView("Waiting for Roblox Player to come to the foreground.")
        self.thread = threading.Thread(target=self.run, name="game-monitor", daemon=True)

    def stop(self):
        self.stop_event.set()

    def view(self, now=None):
        current = self.latest
        if self.stop_event.is_set():
            return MonitorView("Monitor stopped.")
        if current.client is None:
            return current
        if not self.source.is_foreground(current.client):
            paused = MonitorView("Capture suspended. Switch back to Roblox Player.")
            # Keep this frame invalid after focus returns, even before the next sample.
            if self.latest is current:
                self.latest = paused
            return paused
        if (time.monotonic() if now is None else now) - current.captured_at > MAX_AGE:
            return MonitorView("Waiting for a fresh capture.")
        return current

    def run(self):
        try:
            self.source = self.source_factory()
        except (OSError, AttributeError) as error:
            self.latest = MonitorView(str(error))
            return

        sequence = 0
        previous_client = None
        session_gap = False
        startup_absent = 0
        checked_at = -float("inf")
        while not self.stop_event.is_set():
            started = time.monotonic()
            try:
                client, stamp, image = capture_visible(self.source, self.screenshot, verify=verify_client)
                if self.dry_run and previous_client is not None and (client.handle, client.process_id) != (
                        previous_client.handle, previous_client.process_id):
                    self.dry_run.missing_client()
                previous_client = client
                session_gap = False
                startup_absent = 0
                sequence += 1
                frame = Frame(sequence, stamp, image, client.rect)
                fields = interpret(frame)
                strategy = self.dry_run.observe(frame, fields) if self.dry_run else None

                def still_current():
                    return (not self.stop_event.is_set() and time.monotonic()-stamp <= MAX_AGE
                            and self.source.is_foreground(client))

                if still_current():
                    self.latest = MonitorView("Capturing the focused Roblox client.", fields, client, stamp, strategy)
                    if self.batch and not self.batch.closed:
                        try:
                            self.batch.add(frame, client, still_current)
                        except OSError as error:
                            self.batch.closed = True
                            self.batch.status = f"Evidence saving stopped. {error}"
                else:
                    if self.dry_run:
                        self.dry_run.suspend()
                    self.latest = MonitorView("Waiting for a fresh, focused capture.")
            except (OSError, ValueError) as error:
                strategy = None
                if self.dry_run:
                    self.dry_run.suspend()
                    if previous_client is not None:
                        session_gap = session_gap or not self.source.still_exists(previous_client)
                        if session_gap:
                            strategy = self.dry_run.missing_client()
                    elif hasattr(self.source, "player_window_visible"):
                        if started - checked_at >= 1:
                            checked_at = started
                            absence = self.source.player_window_visible() is False
                            startup_absent = startup_absent + 1 if absence else 0
                        if startup_absent >= 2:
                            strategy = self.dry_run.missing_client()
                self.latest = MonitorView(str(error), strategy=strategy)
            self.stop_event.wait(max(0.0, INTERVAL - (time.monotonic()-started)))
