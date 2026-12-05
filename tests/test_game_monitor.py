from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFilter

from tdsmacro.game_capture import Client, capture_visible
from tdsmacro.game_monitor import EvidenceBatch, GameMonitor, MAX_AGE, TOWER_PORTRAIT_BAND, interpret, verify_client
from tdsmacro.operator import CaptureViewport, REGIONS, SUPPORTED, inspect_panels, operator_reference
from tdsmacro.profile import read_json
from tdsmacro.visual import Frame
from tdsmacro.wave import WAVE_COUNTER, WAVE_LABEL, read_wave, wave_masks


CLIENT = Client(7, 42, (0, 0, *SUPPORTED.size), (0, 0, *SUPPORTED.size), 96, "DISPLAY1", True)


def frame(image, timestamp=10):
    return Frame(1, timestamp, image, CLIENT.rect)


def paint(image, points, x, y):
    for px, py in points:
        image.putpixel((x+px, y+py), (255, 255, 255))


def counter(glyph=None):
    image = Image.new("RGB", SUPPORTED.size, (175, 126, 111))
    label, alphabet = wave_masks()
    paint(image, label, *WAVE_LABEL[:2])
    counter = Image.new("L", (WAVE_COUNTER[2]-WAVE_COUNTER[0], WAVE_COUNTER[3]-WAVE_COUNTER[1]))
    for char, left, top in (("3", 957, 70), ("/", 982, 66), ("4", 1005, 70), ("0", 1026, 70)):
        points = glyph if char == "3" and glyph is not None else alphabet[char][0]
        for x, y in points:
            counter.putpixel((left-WAVE_COUNTER[0]+x, top-WAVE_COUNTER[1]+y), 255)
    image.paste((40, 40, 40), WAVE_COUNTER, counter.filter(ImageFilter.MaxFilter(5)))
    image.paste((255, 255, 255), WAVE_COUNTER, counter)
    return image


class RecognitionTests(unittest.TestCase):
    def test_wave_reads_only_with_label_and_supported_unclipped_glyphs(self):
        image = counter()
        self.assertEqual(read_wave(image)[0], 3)
        fields = interpret(frame(image))
        self.assertEqual(fields["wave"].reading.value, 3)
        self.assertIsNone(fields["tower"].reading.value)

        covered = image.copy()
        ImageDraw.Draw(covered).rectangle(WAVE_LABEL, fill="black")
        self.assertIsNone(read_wave(covered)[0])
        ImageDraw.Draw(image).rectangle((1025, 62, 1051, 95), fill="black")
        self.assertIsNone(read_wave(image)[0])
        unknown = counter({(x, y) for x in range(16) for y in range(20)})
        self.assertIsNone(read_wave(unknown)[0])

    def test_panel_reference_reuses_shared_reader_and_rejects_ambiguous_identity(self):
        original = operator_reference()
        new = replace(original, name="Second reference")
        image = Image.new("RGB", SUPPORTED.size)
        for anchor in ("heading", "panel_anchor"):
            paint(image, new.anchors[anchor], *REGIONS[anchor][:2])
        viewport = CaptureViewport(SUPPORTED, SUPPORTED)
        single = inspect_panels(frame(image), viewport, (new,))
        self.assertEqual(single.fields["tower"].reading.value, "Second reference")
        ambiguous = inspect_panels(frame(image), viewport, (original, new))
        self.assertIsNone(ambiguous.fields["tower"].reading.value)
        self.assertIsNone(ambiguous.fields["quote"].reading.value)

    def test_original_wave_crops_and_cash_use_same_frame(self):
        root = os.environ.get("TDS_OPERATOR_FIXTURES")
        if root is None:
            self.skipTest("Original Operator screenshots are private.")
        expected = {"01-empty": ("Pre-wave", 720), "02-preview": ("Pre-wave", 720),
                    "03-level-0": ("Pre-wave", 420), "04-level-1": ("Pre-wave", 95),
                    "o5-level-2": (3, 578)}
        for name, pair in expected.items():
            with self.subTest(name=name), Image.open(Path(root) / name / "client.png") as image:
                fields = interpret(frame(image.convert("RGB")))
                self.assertEqual(tuple(fields[key].reading.value for key in ("wave", "cash")), pair)


class CaptureTests(unittest.TestCase):
    def test_invalid_client_is_rejected_before_screen_pixels_are_read(self):
        with patch("tdsmacro.game_monitor.capture_pixels") as grab:
            for client in (replace(CLIENT, dpi=120), replace(CLIENT, fills_monitor=False),
                           replace(CLIENT, rect=(0, 0, 1920, 1080))):
                with self.subTest(client=client), self.assertRaisesRegex(OSError, "Unsupported viewport"):
                    capture_visible(FakeSource(client), grab, verify=verify_client)
            grab.assert_not_called()

    def test_focus_loss_clears_readings_and_defers_capture_until_a_fresh_frame(self):
        source = FakeSource(CLIENT)
        image = counter()
        with patch("tdsmacro.desktop.InputArbiter.send") as dispatch:
            monitor = GameMonitor(source_factory=lambda: source, screenshot=lambda _: image)
            monitor.thread.start()
            try:
                first = wait_until(lambda: monitor.view().fields)
                source.focused.clear()
                self.assertIsNone(monitor.view().fields)
                # Simulate instant focus recovery before the worker takes another frame.
                source.focused.set()
                view = monitor.view()
                if view.fields:
                    self.assertGreater(view.fields["wave"].reading.frame_id, first["wave"].reading.frame_id)
                second = wait_until(lambda: monitor.view().fields)
                self.assertGreater(second["wave"].reading.frame_id, first["wave"].reading.frame_id)
                self.assertEqual(second["wave"].reading.value, 3)
                self.assertIsNone(monitor.view(now=time.monotonic()+MAX_AGE+1).fields)
                dispatch.assert_not_called()
            finally:
                monitor.stop()
                monitor.thread.join(2)
            self.assertFalse(monitor.thread.is_alive())

    def test_failed_capture_during_focus_switch_produces_no_batch(self):
        source = FakeSource(CLIENT)
        image = counter()
        def grab(_):
            source.focused.clear()
            return image

        with TemporaryDirectory() as temp:
            monitor = GameMonitor(Path(temp), source_factory=lambda: source, screenshot=grab)
            monitor.thread.start()
            try:
                wait_until(lambda: not source.focused.is_set())
                self.assertIsNone(monitor.view().fields)
            finally:
                monitor.stop()
                monitor.thread.join(2)
            self.assertEqual(list(Path(temp).iterdir()), [])

    def test_evidence_saves_only_mapped_local_crops_and_suppresses_identical_samples(self):
        with TemporaryDirectory() as temp:
            batch = EvidenceBatch(Path(temp))
            image = counter()
            # A marker elsewhere in the client must never appear in the evidence.
            image.putpixel((10, 160), (1, 254, 2))
            image.putpixel((60, 560), (1, 253, 2))
            batch.add(frame(image), CLIENT, lambda: True)
            batch.add(frame(image, 15), CLIENT, lambda: True)
            self.assertEqual(batch.count, 1)
            metadata = read_json(next(batch.folder.glob("*.json")))
            self.assertNotIn("process_id", metadata)
            self.assertNotIn("monitor_name", metadata)
            self.assertEqual(metadata["viewport"]["size"], list(SUPPORTED.size))
            expected = image.copy()
            expected.paste((0, 0, 0), TOWER_PORTRAIT_BAND)
            with Image.open(batch.folder / metadata["image"]) as saved:
                for region in metadata["regions"].values():
                    self.assertEqual(saved.crop(region["image_box"]).tobytes(),
                                     expected.crop(region["client_box"]).tobytes())
                self.assertNotIn((1, 254, 2), saved.get_flattened_data())
                self.assertNotIn((1, 253, 2), saved.get_flattened_data())
                self.assertLess(saved.width*saved.height, image.width*image.height)


class FakeSource:
    def __init__(self, client):
        self.client = client
        self.focused = threading.Event()
        self.focused.set()

    def foreground(self):
        if not self.focused.is_set():
            raise OSError("Roblox lost focus.")
        return self.client

    def is_foreground(self, client):
        return client == self.client and self.focused.is_set()


def wait_until(condition):
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        value = condition()
        if value:
            return value
        time.sleep(.01)
    raise AssertionError("Monitor did not update before the deadline.")
