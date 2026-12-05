from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from tdsmacro.camera_calibration import ANCHORS, CameraCalibration, load_camera_frame
from tdsmacro.game_capture import Client, capture_burst
from tdsmacro.game_monitor import EvidenceBatch
from tdsmacro.operator import Evidence, SUPPORTED
from tdsmacro.profile import write_json
from tdsmacro.tds_dry_run import DryRun, Requirement, monitor_observation
from tdsmacro.tds_replay import replay
from tdsmacro.visual import Frame, Observation, Reading


RECT = (0, 0, *SUPPORTED.size)
MARKS = {ANCHORS[0]: (500, 400, 565, 465), ANCHORS[1]: (1000, 650, 1070, 720)}


def frame(image=None, index=1):
    image = image or Image.new("RGB", SUPPORTED.size)
    return Frame(index, float(index)*4, image, RECT)


def reading(frame, value):
    return Reading(value, frame.id, frame.timestamp, (0, 0, 1, 1), "test", 1.0)


def sample_image():
    image = Image.new("RGB", SUPPORTED.size, (70, 80, 90))
    draw = ImageDraw.Draw(image)
    for left, top, right, bottom in MARKS.values():
        for x in range(left+1, right-2, 8):
            draw.rectangle((x, top+1, x+3, bottom-2), fill=(230, 220, 180))
    return image


class PassiveStrategyTests(unittest.TestCase):
    def test_modal_tower_heading_and_price_do_not_bind_an_individual(self):
        current = frame()
        stale = frame(index=0)
        info = {key: Evidence(reading(current, value), "") for key, value in
                dict(wave=12, tower="Operator", level=0, quote=325, cash=600).items()}
        info["card"] = Evidence(reading(stale, "enabled"), "")
        obs = monitor_observation(current, info)
        self.assertEqual(obs.get("selected_type"), "Operator")
        self.assertEqual(obs.get("level"), 0)
        self.assertEqual(obs.get("panel_upgrade_price"), 325)
        self.assertIsNone(obs.get("panel_upgrade_card"))
        self.assertIsNone(obs.get("selected"))
        self.assertIsNone(obs.get("upgrade_price"))
        self.assertIsNone(obs.state)
        self.assertFalse(obs.buttons)

        dry_run = DryRun()
        with patch("tdsmacro.desktop.InputArbiter.send", side_effect=AssertionError("Input attempted")) as dispatch:
            plan = dry_run.observe(current, info, hud_only=True)
            dispatch.assert_not_called()
        self.assertIn("place-front_operator-01", plan.action)
        self.assertEqual(plan.observed_steps, 0)
        checks = {check.name: check for check in plan.requirements}
        self.assertEqual(checks["Slot evidence"].status, "Missing")
        self.assertEqual(checks["Match and setup"].status, "Missing")
        self.assertIn("Strategy slot: Unknown", checks["Selected panel"].detail)
        self.assertTrue(any("early-auto-skip" in rule for rule in plan.rules))

    def test_reconciliation_requires_slot_and_selected_instance(self):
        current = frame(sample_image())
        dry = DryRun()
        old = dry.profile["actions"][0]
        # Verify scheduler behavior with the reviewed unresolved guide details cleared
        # solely in this test. Shipped Teehee remains a draft.
        for action in dry.profile["actions"][:2]:
            action.pop("unresolved", None)
        slot = dry.profile["towers"][old["target"]]["placement"]
        other = dry.profile["towers"]["front_operator-02"]["placement"]
        dry.interface.placements[slot] = (825, 502)
        proof = {
            "state": "InMatch", "setup_verified": True, "wave": 3, "cash": 425,
            "selected_type": "Operator", "selected": other, "level": 0, "placement_mode": False,
        }
        obs = Observation(current, {key: reading(current, value) for key, value in proof.items()}, frozenset())
        camera = Requirement("Camera", "Observed", "Both test landmarks match.")
        self.assertIn(old["id"], dry.preview(obs, camera).action)
        self.assertFalse(dry.completed)

        obs.readings.update({key: reading(current, value) for key, value in {
            f"tower_present_{slot}": True, f"tower_type_{slot}": "Operator", f"tower_{slot}": 0,
        }.items()})
        plan = dry.preview(obs, camera)
        self.assertIn("place-front_operator-02", plan.action)
        self.assertEqual(plan.observed_steps, 1)
        upgrade = next(action for action in dry.profile["actions"]
                       if action["kind"] == "upgrade" and action["target"] == old["target"])
        checks, observed, _ = dry.task_checks(upgrade, obs)
        self.assertFalse(observed)
        self.assertTrue(any(check.name == "Tower instance" and check.status == "Missing" for check in checks))

    def test_replay_validates_sequence_and_uses_hud_only_gate(self):
        with TemporaryDirectory() as temp:
            client = Client(7, 42, RECT, RECT, 96, "", True)
            batch = EvidenceBatch(Path(temp))
            for i in range(1, 3):
                image = Image.new("RGB", SUPPORTED.size, (i, 0, 0))
                batch.add(frame(image, i), client, lambda: True)
            results = list(replay(batch.folder))
            self.assertEqual([item.name for item in results], ["sample-0001", "sample-0002"])
            self.assertEqual(results[0].seconds, 0)
            self.assertIn("HUD and panel crops only", next(item.detail for item in results[0].strategy.requirements
                                                            if item.name == "Camera"))
            self.assertEqual(list(replay(batch.folder, cancelled=lambda: True)), [])
            (batch.folder/"sample-0002.json").unlink()
            with self.assertRaisesRegex(ValueError, "matching sample"):
                list(replay(batch.folder))


class CameraTests(unittest.TestCase):
    def test_fixed_camera_checks_two_landmarks_and_persists_only_patches(self):
        image = sample_image()
        point = {"slot-a": (750, 480)}
        camera = CameraCalibration.from_frame(frame(image), MARKS, point, point)
        self.assertTrue(all(anchor.passed for anchor in camera.compare(frame(image))))
        shifted = image.copy()
        shifted.paste((70, 80, 90), MARKS[ANCHORS[0]])
        shifted.paste(image.crop(MARKS[ANCHORS[0]]), (504, 401))
        first, second = camera.compare(frame(shifted))
        self.assertFalse(first.passed)
        self.assertTrue(second.passed)
        self.assertIsNone(camera.compare(frame(Image.new("RGB", (100, 100)))))
        with TemporaryDirectory() as temp:
            path = Path(temp)/"cataclysm-camera.json"
            camera.save(path)
            restored = CameraCalibration.load(path, point)
            self.assertEqual(restored.placements, point)
            self.assertEqual([anchor.patch.size for anchor in restored.landmarks], [(65, 65), (70, 70)])
            with self.assertRaises(ValueError):
                CameraCalibration.load(path, {"a-different-slot"})

    def test_full_reference_rejects_unverified_fullscreen_and_flat_landmarks(self):
        with self.assertRaisesRegex(ValueError, "textured"):
            CameraCalibration.from_frame(frame(), MARKS, {}, ())
        with TemporaryDirectory() as temp:
            path = Path(temp)/"client.png"
            frame().image.save(path)
            metadata = dict(viewport=asdict(SUPPORTED), client_rect=RECT, client_fills_monitor=False)
            write_json(path.with_name("capture.json"), metadata)
            with self.assertRaisesRegex(ValueError, "verified fullscreen"):
                load_camera_frame(path)
            metadata["client_fills_monitor"] = True
            write_json(path.with_name("capture.json"), metadata)
            self.assertEqual(load_camera_frame(path).image.size, SUPPORTED.size)

    def test_burst_saves_completed_frame_and_stops_after_focus_failure(self):
        client = Client(7, 42, (0, 0, 20, 20), (0, 0, 20, 20), 96, "", True)

        class Source:
            calls = 0

            def foreground(self):
                self.calls += 1
                if self.calls > 2:
                    raise OSError("Roblox lost focus.")
                return client

        with TemporaryDirectory() as temp, patch("tdsmacro.game_capture.time.sleep"):
            image = Image.new("RGB", client.size)
            image.putpixel((0, 0), (80, 100, 120))
            _, saved, error = capture_burst(Path(temp), "camera-anchor", count=4, source=Source(),
                                            mode="fullscreen", language="en", scale=100, screenshot=lambda _: image)
            self.assertEqual(len(saved), 1)
            self.assertEqual(error, "Roblox lost focus.")
