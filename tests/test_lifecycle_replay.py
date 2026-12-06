from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from tdsmacro.camera_initialization import CameraInitialization
from tdsmacro.operator import SUPPORTED
from tdsmacro.profile import write_json
from tdsmacro.tds_lifecycle import Lifecycle, load_decoders
from tdsmacro.tds_ready import READY_REGIONS, read_ready, ready_masks
from tdsmacro.visual import Frame, Observation, Reading
from tdsmacro.evidence_view import PLANS
from tdsmacro.game_capture import SAMPLES
from tdsmacro.wave import WAVE_LABEL, wave_masks


SETUP = {"map": "Cataclysm", "mode": "Solo Fallen", "speed": 2, "loadout": ["Operator", "Commander"],
         "modifiers": ["A", "B", "C", "D", "E"], "excluded_modifiers": ["Limitation Makes Creativity"]}
PHASES = ("ClientReady", "Joining", "Lobby", "MapSelection", "VipSelection", "ModeAndModifiers",
          "Loading", "MatchReady", "InMatch", "Results", "Reconnecting")
BUTTONS = ("join_tds", "open_maps", "cataclysm", "vip", "vip_cataclysm", "select_solo", "vote_fallen",
           "configure_modifiers", "set_speed_2", "start", "ready", "play_again", "rejoin")


def sim_templates(directory):
    bundle = directory / "simulator"
    bundle.mkdir()
    states = {phase: [f"{phase}-title", f"{phase}-chrome"] for phase in PHASES}
    fields = {
        "MapSelection": {"ordinary_cataclysm": [
            {"value": True, "templates": ["ordinary-present"]},
            {"value": False, "templates": ["ordinary-absent"]}]},
        "ModeAndModifiers": {
            "map": [{"value": SETUP["map"], "templates": ["map-confirmed"]}],
            "loadout": [{"value": SETUP["loadout"], "templates": ["loadout-confirmed"]}],
            "solo": [{"value": True, "templates": ["solo-confirmed"]}],
            "difficulty": [{"value": "Fallen", "templates": ["fallen-confirmed"]}],
            "modifiers": [{"value": SETUP["modifiers"], "templates": ["modifiers-confirmed"]}],
            "excluded_modifiers": [{"value": SETUP["excluded_modifiers"], "templates": ["exclusion-confirmed"]}],
        },
        "MatchReady": {"speed": [{"value": 2, "templates": ["double"]}]},
        "Results": {
            "result": [{"value": "Victory", "templates": ["victory"]}, {"value": "Defeat", "templates": ["defeat"]}],
            "reward": [{"value": 42, "templates": ["reward"]}],
        },
    }
    buttons = {
        "ClientReady": {"join_tds": ["join_tds"]}, "Lobby": {"open_maps": ["open_maps"]},
        "MapSelection": {"vip": ["vip"], "cataclysm": ["cataclysm"]}, "VipSelection": {"vip_cataclysm": ["vip_cataclysm"]},
        "ModeAndModifiers": {control: [control] for control in BUTTONS[5:10]},
        "MatchReady": {"ready": ["ready"], "set_speed_2": ["set_speed_2"]},
        "Results": {"play_again": ["play_again"]}, "Reconnecting": {"rejoin": ["rejoin"]},
    }
    markers = [name for names in states.values() for name in names] + list(BUTTONS)
    markers.extend(variant["templates"][0] for group in fields.values() for variants in group.values() for variant in variants)
    regions = {name: (20+50*i, 300, 48+50*i, 328) for i, name in enumerate(["anchor-a", "anchor-b", *markers])}
    reference = Image.new("RGB", SUPPORTED.size)
    for box in regions.values():
        reference.paste((250, 250, 250), box)
    reference.save(bundle / "reference.png")
    viewport = asdict(SUPPORTED)
    viewport.pop("size")
    write_json(bundle / "calibration.json", {
        "schema_version": 1, "status": "draft", "size": SUPPORTED.size, "reference": "reference.png", "regions": regions,
        "points": {}, "runtime": {"id": "lifecycle-simulator", "viewport": viewport, "landmarks": ["anchor-a", "anchor-b"],
                                    "templates": markers},
        "lifecycle": {"states": states, "fields": fields, "buttons": buttons},
    })
    return states, regions


class LifecycleReplayTests(unittest.TestCase):
    def test_pixel_backed_join_setup_repeat_and_recovery(self):
        with TemporaryDirectory() as workspace, patch("tdsmacro.desktop.InputArbiter.send", side_effect=AssertionError("live input")) as send:
            root = Path(workspace)
            states, regions = sim_templates(root)
            lifecycle = Lifecycle(SETUP, load_decoders(root))
            frame_id = 0

            def show(state, *markers, frames=2):
                nonlocal frame_id
                image = Image.new("RGB", SUPPORTED.size)
                for marker in ("anchor-a", "anchor-b", *states[state], *markers):
                    image.paste((250, 250, 250), regions[marker])
                for _ in range(frames):
                    frame_id += 1
                    report = lifecycle.observe(Frame(frame_id, float(frame_id), image, (0, 0, *image.size)))
                return report

            self.assertEqual(lifecycle.missing_client().command, "launch_roblox")
            self.assertIsNone(show("ClientReady", "join_tds", frames=1).command)
            self.assertEqual(show("ClientReady", "join_tds").command, "join_tds")
            show("Joining")
            self.assertEqual(show("Lobby", "open_maps").command, "open_maps")
            self.assertIsNone(show("MapSelection", "vip").command)
            self.assertEqual(show("MapSelection", "ordinary-present", "cataclysm", "vip").command, "cataclysm")
            base = ("map-confirmed", "loadout-confirmed")
            self.assertEqual(show("ModeAndModifiers", *base, "select_solo").command, "select_solo")
            self.assertEqual(show("ModeAndModifiers", *base, "solo-confirmed", "vote_fallen").command, "vote_fallen")
            setup = (*base, "solo-confirmed", "fallen-confirmed")
            self.assertEqual(show("ModeAndModifiers", *setup, "configure_modifiers").command, "configure_modifiers")
            show("ModeAndModifiers", *setup, "modifiers-confirmed", "exclusion-confirmed")
            show("Loading")
            self.assertEqual(show("MatchReady", "set_speed_2").command, "set_speed_2")
            self.assertTrue(show("MatchReady", "double").setup_verified)
            self.assertTrue(show("InMatch").setup_verified)
            result = show("Results", "victory", "reward", "play_again")
            self.assertEqual((result.outcome, result.reward, result.command), ("Victory", 42, "play_again"))
            self.assertIsNone(show("Results", "victory", "defeat", "play_again").command)
            self.assertIsNone(show("Results", "defeat", "play_again").command)
            self.assertEqual(lifecycle.outcomes, {"Victory": 1, "Defeat": 0})
            show("Lobby")
            self.assertEqual(show("MapSelection", "ordinary-absent", "vip").command, "vip")
            self.assertEqual(show("VipSelection", "vip_cataclysm").command, "vip_cataclysm")
            show("ModeAndModifiers", *setup)
            self.assertFalse(show("InMatch").setup_verified)  # Short loading is allowed. Missing setup remains unknown.
            self.assertEqual(show("Results", "defeat", "play_again").outcome, "Defeat")
            self.assertEqual(show("Reconnecting", "rejoin").command, "rejoin")
            show("Joining")
            self.assertEqual(show("Lobby").state, "Lobby")
            send.assert_not_called()

    def test_bundled_ready_requires_pre_wave_and_unobscured_control(self):
        image = Image.new("RGB", SUPPORTED.size, (44, 40, 30))
        for box, points in zip(READY_REGIONS, ready_masks(), strict=True):
            for x, y in points:
                image.putpixel((box[0]+x, box[1]+y), (255, 255, 255))
        for probe in ((1282, 215), (1468, 212)):
            image.putpixel(probe, (43, 235, 0))
        labels, digits = wave_masks()
        points = [(x+WAVE_LABEL[0],y+WAVE_LABEL[1]) for x,y in labels]
        points.extend((x+left,y+79) for left in (991, 1004) for x,y in digits["-"][0])
        draw = ImageDraw.Draw(image)
        for x,y in points:
            draw.rectangle((x-1, y-1, x+1, y+1), fill=(0, 0, 0))
        for point in points:
            image.putpixel(point, (255, 255, 255))
        frame = Frame(1, 1., image, (0, 0, *image.size))
        self.assertEqual(read_ready(frame).state, "MatchReady")
        image.paste((0, 0, 0), READY_REGIONS[1])
        self.assertIsNone(read_ready(frame))

    def test_evidence_plans_have_valid_ordered_labels(self):
        for key in ("Lifecycle · ordinary", "Lifecycle · VIP fallback"):
            labels = PLANS[key].split(", ")
            self.assertTrue(all(label in SAMPLES for label in labels))
            self.assertLess(labels.index("map-confirmed"), labels.index("fallen-vote"))
            self.assertLess(labels.index("camera-spawn"), labels.index("camera-anchor"))
            self.assertEqual(labels[-3:], ["results", "play-again", "repeat-transition"])
            self.assertEqual(labels.count("modifier-after"), 5)

    def test_modifier_proposal_and_final_count_need_separate_evidence(self):
        life = Lifecycle(SETUP)
        values = {"map": "Cataclysm", "mode": "Solo Fallen", "speed": 2, "loadout": SETUP["loadout"],
                  "excluded_modifier_enabled": False, **{f"modifier_{i}": i != 3 for i in range(1, 6)}}

        def verify():
            readings = {key: Reading(value, 1, 1., (0, 0, 0, 0), "simulation", 1) for key, value in values.items()}
            return life.verify_setup(Observation(Frame(1, 1., None, (0, 0, *SUPPORTED.size)), readings,
                                                 frozenset(("modifier_3",))))

        self.assertEqual(verify()[3], "modifier_3")
        values["modifier_3"] = True
        self.assertFalse(verify()[0])  # Five selected rows are insufficient without knowing about any additional rows.
        values["modifier_count"] = 5
        self.assertTrue(verify()[0])
        values["modifier_count"] = 6
        self.assertFalse(verify()[0])


class CameraInitializationTests(unittest.TestCase):
    def test_offset_spawn_and_two_frame_registration(self):
        init = CameraInitialization("first")
        view = SimpleNamespace(get=lambda key: "spawn", buttons={"camera_overview"})
        reference = {"first": ("ground", 500, 600), "second": ("ground", 700, 600), "third": ("ground", 650, 780)}
        frame = lambda n: SimpleNamespace(id=n)
        registration = SimpleNamespace(points={"first": (600, 600)}, rejected={})
        proposal = init.assess(frame(1), reference, registration, view)
        self.assertEqual(proposal.command, "camera_overview")
        self.assertFalse(proposal.aligned)
        registration.points = {key: (x+8, y-5) for key, (_, x, y) in reference.items()}
        self.assertFalse(init.assess(frame(2), reference, registration, view).aligned)
        self.assertTrue(init.assess(frame(3), reference, registration, view).aligned)
        registration.points["first"] = 527, 600
        self.assertFalse(init.assess(frame(4), reference, registration, view).aligned)
        self.assertIsNone(init.previous)
