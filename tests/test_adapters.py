from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest

from PIL import Image, ImageOps

from test_offline import DEMO, TEEHEE, Harness
from tdsmacro.calibration import Binding, SemanticDecoder
from tdsmacro.engine import predicate
from tdsmacro.mock import Range
from tdsmacro.mock_interface import MOCK_INTERFACE
from tdsmacro.profile import read_json, validate, write_json
from tdsmacro.recorder import FocusedEvent, Recorder
from tdsmacro.visual import Frame, NumberRange, Reading, SIZE, recognize


class AdapterTests(unittest.TestCase):
    def test_engine_with_different_geometry_and_setup_aliases(self):
        width = SIZE[0]

        def mirror_points(points):
            return {name:(width-1-x,y) for name,(x,y) in points.items()}

        def observe(frame, now=None):
            # Test a second visual layout while preserving the same semantic evidence.
            obs = recognize(replace(frame,image=ImageOps.mirror(frame.image)), now=now)
            obs.frame = frame
            return obs

        alt = replace(MOCK_INTERFACE, calibration="mirror-v1", controls=mirror_points(MOCK_INTERFACE.controls),
                      placements=mirror_points(MOCK_INTERFACE.placements), observe=observe)
        profile = read_json(DEMO)
        profile["setup"]["calibration"] = "mirror-v1"
        with TemporaryDirectory() as temp:
            class MirroredHarness(Harness):
                def click(self, frame, point, stopped):
                    return super().click(frame,(width-1-point[0],point[1]),stopped)

            h = MirroredHarness(temp,profile=profile,interface=alt,render=ImageOps.mirror)
            self.assertEqual(h.complete().wins,1)

    def test_runtime_binding_validates_viewport_and_landmarks(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            reference = Image.new("RGB",(30,20),"white")
            reference.save(root/"reference.png")
            config = {
                "schema_version":1, "status":"draft","reference":"reference.png","size":[30,20],
                "points":{"a":[5,10]}, "regions":{"corner1":[0,0,5,5],"corner2":[25,15,30,20],"hud":[8,8,16,12]},
                "runtime":{"id":"local-v1","viewport":{"dpi":96,"mode":"windowed","language":"en","ui_scale_percent":100},
                           "landmarks":["corner1","corner2"],"templates":["hud"],"controls":{"primary":"a"}},
            }
            path = root/"calibration.json"
            write_json(path,config)
            binding = Binding.load(path)
            self.assertEqual(binding.controls,{"primary":(5,10)})
            frame = Frame(2,0,reference,(20,30,50,50))
            self.assertTrue(binding.observe(frame,binding.viewport,now=0)["hud"].value)
            self.assertIsNone(binding.observe(frame,replace(binding.viewport,dpi=120),now=0))
            occluded = reference.copy()
            occluded.paste("black",(0,0,5,5))
            self.assertIsNone(binding.observe(replace(frame,image=occluded),binding.viewport,now=0))
            runtime = binding.bind(MOCK_INTERFACE,lambda: binding.viewport,lambda frame,evidence: None)
            self.assertFalse(runtime.dispatch_allowed)
            config["runtime"]["controls"]["primary"] = "missing"
            write_json(path,config)
            with self.assertRaisesRegex(ValueError,"named points"):
                Binding.load(path)

    def test_passive_decoder_requires_unambiguous_multi_region_evidence(self):
        frame = Frame(1,0,Image.new("RGB",(20,20)),(0,0,20,20))
        def cue(on):
            return Reading(on,1,0,(1,1,3,3),"fixture",.99)
        decoder = SemanticDecoder({"Ready":("header","hud"),"Menu":("header","menu")},
                                  {"Ready":{"wave":{25:("wave25",)}}},{"Ready":{"start":("start",)}})
        evidence = {"header":cue(True),"hud":cue(True),"menu":cue(False),"wave25":cue(True),"start":cue(True)}
        observation = decoder(frame,evidence)
        self.assertEqual((observation.state,observation.get("wave"),observation.buttons),("Ready",25,{"start"}))
        evidence["menu"] = cue(True)
        self.assertIsNone(decoder(frame,evidence).state)
        evidence.pop("header")
        self.assertFalse(decoder(frame,evidence).buttons)

    def test_interval_requires_entire_guardian_hp_below_limit(self):
        test = {"field":"guardian_hp","op":"le","value":15000}
        self.assertTrue(predicate(test,lambda _: NumberRange(14900,15000)))
        self.assertIsNone(predicate(test,lambda _: NumberRange(14500,15499)))
        self.assertFalse(predicate(test,lambda _: NumberRange(15001,15499)))

    def test_teehee_profile_encodes_construction_and_blocks_unresolved_timing(self):
        data = read_json(TEEHEE)
        self.assertEqual(validate(data),[])
        self.assertEqual(data["setup"]["consumables"],{})
        self.assertEqual(len([action for action in data["actions"] if action["kind"]=="place"]),30)
        self.assertGreater(len([action for action in data["actions"] if action["kind"]=="upgrade"]),40)
        calls = [rule for rule in data["rules"] if rule.get("rotation")=="call-to-arms"]
        self.assertEqual(len(calls),3)
        self.assertTrue(all(rule["spacing_ms"] is None and rule["unresolved"] for rule in calls))
        self.assertTrue({"dj-green-ability","dj-red-ability","dj-red"} <= {rule["id"] for rule in data["rules"]})
        self.assertTrue(validate(data,executable=True,calibration="teehee-pending"))


class RecorderTests(unittest.TestCase):
    def test_focus_epoch_injected_text_and_foreign_events_discard_evidence(self):
        with TemporaryDirectory() as temp:
            recorder = Recorder(temp, read_json(DEMO),target=42)
            now = time.monotonic()
            model = Range(state="InMatch",wave_at=now)
            before = Frame(1,now,model.render(now),(0,0,*SIZE))
            model.camera = "Rear"
            after = Frame(2,time.monotonic(),model.render(now),(0,0,*SIZE))
            event = FocusedEvent(42,7,"keyboard","Left",foreground=True,injected=False,accepts_text=False)
            for bad in (replace(event,target=2),replace(event,focus_epoch=8),replace(event,injected=True),
                        replace(event,foreground=False),replace(event,accepts_text=True),replace(event,control="a")):
                recorder.capture(event,before,before=True)
                recorder.capture(bad,after,before=False)
                self.assertEqual(recorder.entries,[])
            recorder.capture(event,before,before=True)
            recorder.capture(event,after,before=False)
            self.assertEqual(recorder.entries[0]["draft"]["kind"],"camera")
            self.assertEqual(recorder.entries[0]["draft"]["review"],"required")
