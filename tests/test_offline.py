import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image, ImageDraw

from tdsmacro.calibration import Template, inspect
from tdsmacro.desktop import InputArbiter
from tdsmacro.engine import Engine, predicate
from tdsmacro.journal import Journal
from tdsmacro.mock import Range
from tdsmacro.mock_interface import MOCK_INTERFACE
from tdsmacro.profile import read_json, save_profile, validate
from tdsmacro.recorder import Recorder
from tdsmacro.tower_evidence import tower_at
from tdsmacro.visual import CONTROLS, NUMBERS, Frame, POSITIONS, SIZE, center, quantify_number, recognize

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT/"tdsmacro/profiles/offline-demo.json"
TEEHEE = ROOT/"tdsmacro/profiles/teehee-v1-commander.json"


class Harness:
    def __init__(self, directory, scenario="normal", repeat=False, profile=None, *,
                 interface=MOCK_INTERFACE, render=lambda image: image):
        self.scenario = scenario
        self.interface, self.render = interface, render
        self.model = Range(scenario)
        self.journal = Journal(directory)
        self.now = 250.0
        self.step_id = 0
        self.sent = []
        self.arbiter = InputArbiter(self)
        self.engine = Engine(profile or read_json(DEMO), self.arbiter, self.journal,
                             interface=interface, repeat=repeat, clock=lambda: self.now)

    def click(self, frame, point, stopped):
        if stopped():
            return False
        self.sent.append((self.now, frame.id, point))
        self.model.click(point, self.now)
        return True

    def tick(self, count=1):
        for _ in range(count):
            self.now += .13
            self.step_id += 1
            self.model.update(self.now)
            written = self.render(self.model.render(self.now))
            frame = Frame(self.step_id, self.now, written, (0, 0, *SIZE))
            self.engine.step(self.interface.observe(frame, now=self.now))
            if self.engine.done:
                return

    def complete(self, ticks=400):
        self.tick(ticks)
        return self.engine


class ProfileTests(unittest.TestCase):
    def test_round_trip_and_draft_block(self):
        with TemporaryDirectory() as directory:
            profile = read_json(DEMO)
            self.assertFalse(validate(profile, executable=True, calibration="mock-v1"))
            profile["name"] = "Edited offline plan"
            path = save_profile(Path(directory), profile)
            self.assertEqual(read_json(path), profile)
            profile["revision"] = 2
            save_profile(Path(directory), profile)
            self.assertEqual(read_json(path.with_suffix(".json.bak"))["revision"], 1)
            self.assertFalse(validate(read_json(TEEHEE)))
            self.assertTrue(validate(read_json(TEEHEE), executable=True, calibration="mock-v1"))

    def test_invalid_order_target_predicate_and_review(self):
        strategy = read_json(DEMO)
        strategy["actions"].reverse()
        strategy["actions"][-1]["target"] = "absent"
        strategy["actions"][-1]["when"] = {"field":"fake", "op":"gt", "value":1}
        strategy["actions"][-1]["review"] = "required"
        errors = " ".join(validate(strategy, executable=True, calibration="mock-v1"))
        for marker in ("dependency", "unknown tower", "unknown observation", "requires review"):
            self.assertIn(marker, errors)

    def test_import_cannot_escape_storage(self):
        with TemporaryDirectory() as temp:
            strategy = read_json(DEMO)
            strategy["id"] = "../../outside"
            with self.assertRaises(ValueError):
                save_profile(Path(temp), strategy)
            self.assertFalse(list(Path(temp).iterdir()))


class PixelTests(unittest.TestCase):
    def test_png_fixtures(self):
        expected = {"match-guardian.png":("InMatch",39,15000),
                    "guard-obscured.png":(None,None,None),
                    "cash-obscured.png":("InMatch",39,15000),
                    "wrong-map.png":("MapSelection",None,None),
                    "native-results.png":("Results",None,None),
                    "native-match.png":("InMatch",1,None)}
        for name, result in expected.items():
            with self.subTest(name=name), Image.open(ROOT/"tests/fixtures"/name) as image:
                frame = Frame(9, 100, image.convert("RGB"), (0,0,*image.size))
                obs = recognize(frame, now=100.04)
                self.assertEqual((obs.state, obs.get("wave"), obs.get("guardian_hp")), result)
                if name == "native-results.png":
                    self.assertEqual((obs.get("result"),obs.get("reward")), ("Victory",100))
                if name == "cash-obscured.png":
                    self.assertIsNone(obs.get("cash"))
                self.assertEqual(obs.readings["wave"].frame_id, 9)
                self.assertIsNone(recognize(frame, now=101).state)

    def test_passive_template_comparison(self):
        reference = Image.new("RGB",(20,20),"white")
        other = reference.copy()
        other.paste("black",(2,2,10,10))
        region = Template("anchor",(2,2,10,10))
        exact = Frame(1, 200, reference, (0,0,20,20))
        mismatch = Frame(2, 201, other, (0,0,20,20))
        wrong_size = Frame(3, 202, other.resize((16,16)), (0,0,16,16))
        self.assertTrue(inspect(reference,exact,(region,),now=200)["anchor"].value)
        self.assertFalse(inspect(reference,mismatch,(region,),now=201)["anchor"].value)
        self.assertIsNone(inspect(reference,wrong_size,(region,),now=202)["anchor"].value)
        self.assertIsNone(inspect(reference,exact,(region,),now=203)["anchor"].value)

    def test_numeric_bounds(self):
        self.assertEqual(quantify_number("15,000"), (15000,15000))
        self.assertIsNone(quantify_number("15K"))
        self.assertEqual(quantify_number("15K", step=1000), (14500,15499))
        self.assertEqual(quantify_number("14.999K", step=1), (14999,14999))
        self.assertEqual(quantify_number("15,001"), (15001,15001))
        self.assertIsNone(quantify_number("15,00"))

    def test_unknown_is_not_false_or_zero(self):
        condition = {"all":[{"field":"guardian","op":"eq","value":True},
                            {"field":"guardian_hp","op":"le","value":15000}]}
        for name,value,result in (("unknown",None,None),("above",15001,False),("exact",15000,True)):
            with self.subTest(name=name):
                fields = {"guardian":True,"guardian_hp":value}
                self.assertIs(predicate(condition, fields.get), result)
        wrong_enemy = {"guardian":False,"guardian_hp":15000}
        self.assertIs(predicate(condition, wrong_enemy.get), False)

    def test_recording_proposes_placement_and_requires_review(self):
        with TemporaryDirectory() as temp:
            recorder = Recorder(temp, read_json(DEMO))
            model = Range(state="InMatch")
            point = center(POSITIONS["A"])
            recorder.event(point, 200, model.render(200), before=True)
            model.click(point, 200.02)
            recorder.event(point, 200.02, model.render(200.02), before=False)
            entry = recorder.entries[0]
            self.assertEqual((entry["draft"]["kind"],entry["draft"]["target"]), ("place","scout"))
            self.assertEqual(entry["draft"]["review"], "required")
            self.assertTrue((recorder.directory/entry["after"]).is_file())

    def test_recording_zero_to_one_and_one_to_two_keep_displayed_levels(self):
        with TemporaryDirectory() as temp:
            recorder = Recorder(temp, read_json(DEMO))
            model = Range(state="InMatch", cash=500)
            placement = center(POSITIONS["A"])
            upgrade = center(CONTROLS["upgrade"])
            for moment, point in enumerate((placement,upgrade,upgrade),200):
                recorder.event(point,moment,model.render(moment),before=True)
                model.click(point,moment+.02)
                recorder.event(point,moment+.02,model.render(moment+.02),before=False)
            drafts = [entry["draft"] for entry in recorder.entries]
            self.assertEqual([draft["kind"] for draft in drafts],["place","upgrade","upgrade"])
            self.assertEqual([draft["params"].get("level") for draft in drafts],[None,1,2])
            self.assertEqual(drafts[0]["verify"],{"field":"tower_present","op":"eq","value":True})

    def test_mock_pixel_markers_distinguish_empty_zero_and_occluded(self):
        model = Range(state="InMatch")
        def observe(image):
            return recognize(Frame(1,200,image,(0,0,*SIZE)),now=200)
        self.assertIs(tower_at(observe(model.render(200)),"A").present,False)
        model.click(center(POSITIONS["A"]),200)
        image = model.render(200)
        occupied = tower_at(observe(image),"A")
        self.assertIs(occupied.present,True)
        self.assertEqual(occupied.level,0)
        x, y, digits = NUMBERS["tower_A"]
        ImageDraw.Draw(image).rectangle((x,y,x+digits*16,y+18),fill="black")
        self.assertIsNone(tower_at(observe(image),"A").present)


class ExecutionTests(unittest.TestCase):
    def run_case(self, scenario):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        handle = Harness(self.directory.name, scenario)
        handle.complete()
        return handle

    def test_both_outcomes_and_deduplication(self):
        for scenario,expected in (("normal","Victory"),("defeat","Defeat"),("vip","Victory"),
                                  ("unmanaged","Victory")):
            with self.subTest(scenario=scenario):
                h = self.run_case(scenario)
                records = h.journal.history()
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0]["outcome"], expected)
                self.assertEqual(h.engine.state, "Stopped")

    def test_unsafe_and_unknown_states_never_speculate(self):
        for scenario in ("wrong-map","wrong-config","vip-unavailable","unknown"):
            with self.subTest(scenario=scenario):
                h = self.run_case(scenario)
                self.assertEqual(h.engine.state, "BlockedUnknown" if scenario == "unknown" else "Faulted")
                if scenario == "wrong-config":
                    self.assertIn("Setup mismatch", h.engine.note)
                if scenario == "unknown":
                    self.assertLess(h.sent[-1][0], h.now-.8)

    def test_delayed_purchase_not_duplicated(self):
        h = self.run_case("delay")
        placements = [r for r in h.journal.feed(limit=500)
                      if r["action"] == "build-scout" and r["status"] == "sent"]
        self.assertEqual(len(placements), 1)
        self.assertEqual(h.engine.wins, 1)
        self.assertEqual(h.model.towers["A"], 3)

    def test_shared_sell_of_level_zero_requires_positive_absence_afterward(self):
        with TemporaryDirectory() as temp:
            data = read_json(DEMO)
            place = data["actions"][0]
            sell = dict(place,id="sell-scout",kind="sell",after=[place["id"]],
                        verify={"field":"tower_present","op":"eq","value":False})
            data["actions"], data["rules"] = [place,sell], []
            h = Harness(temp,profile=data)
            h.complete()
            rows = h.journal.feed(limit=400)
            self.assertIn("sell-scout",h.engine.completed)
            self.assertNotIn("A",h.model.towers)
            self.assertEqual(sum(row["status"]=="sent" and row["action"]=="sell-scout" for row in rows),1)

    def test_drop_marks_uncertain(self):
        h = self.run_case("drop")
        self.assertEqual(h.engine.state, "Faulted")
        self.assertIn("Could not verify build-scout", h.engine.note)
        sent = [r for r in h.journal.feed(limit=500) if r["action"] == "build-scout" and r["status"] == "sent"]
        self.assertEqual(len(sent),1)
        self.assertNotIn("A", h.model.towers)

    def test_generation_blocks_stale_click_and_pause(self):
        with TemporaryDirectory() as temp:
            h = Harness(temp, repeat=True)
            while h.engine.generation < 1 and not h.engine.done:
                h.tick()
            self.assertEqual(h.engine.generation, 1)
            frame = h.engine.last.frame
            self.assertFalse(h.arbiter.send(0, frame,(10,10)))
            h.arbiter.paused.set()
            before = len(h.sent)
            h.tick(5)
            self.assertEqual(len(h.sent), before)
            h.arbiter.paused.clear()
            h.tick(200)
            self.assertGreaterEqual(h.engine.generation, 2)

    def test_disconnect_fresh_match(self):
        h = self.run_case("disconnect")
        records = h.journal.history()
        self.assertEqual([match["outcome"] for match in records], ["Victory","Interrupted"])
        self.assertNotEqual(records[0]["generation"],records[1]["generation"])

    def test_late_waves_and_guardian_boundary(self):
        h = self.run_case("late")
        events = h.journal.feed(limit=2000)
        skip = [json.loads(row["details"])["wave"] for row in events if row["status"] == "sent"
                and row["action"] in ("one-enemy-skip","guardian-skip")]
        self.assertIn(39, skip)
        self.assertEqual(len(skip), len(set(skip)))
        self.assertTrue(set(skip) <= {26,27,28,29,30,31,32,33,34,36,38,39})

    def test_unknown_optional_skip_keeps_build_available(self):
        with TemporaryDirectory() as temp:
            def unreadable_enemies(image):
                x, y, digits = NUMBERS["enemies"]
                ImageDraw.Draw(image).rectangle((x,y,x+digits*16,y+18),fill="black")
                return image
            h = Harness(temp,"late",render=unreadable_enemies)
            h.complete()
            rows = h.journal.feed(limit=1000)
            self.assertTrue(any(row["status"] == "skipped" and row["action"] == "one-enemy-skip" for row in rows))
            self.assertTrue(any(row["status"] == "confirmed" and row["action"] == "caravan"
                                and json.loads(row["details"])["wave"] >= 26 for row in rows))

    def test_call_rotation_and_caravan_during_build(self):
        h = self.run_case("normal")
        rows = list(reversed(h.journal.feed(limit=400)))
        calls = [row for row in rows if row["status"] == "confirmed" and row["action"] in ("call","call-relief")]
        self.assertEqual([row["action"] for row in calls[:4]], ["call","call-relief","call","call-relief"])
        stamps = [json.loads(row["details"])["captured"] for row in calls]
        self.assertTrue(all(later-earlier >= 1.4 for earlier,later in zip(stamps,stamps[1:])))
        caravan = next(i for i,row in enumerate(rows) if row["status"] == "confirmed" and row["action"] == "caravan")
        build = next(i for i,row in enumerate(rows) if row["status"] == "confirmed" and row["action"] == "build-relief")
        self.assertLess(caravan, build)

    def test_live_flag_denied_at_dispatch(self):
        class Trap:
            def click(*_):
                raise AssertionError("A live backend must never be called.")
        arbiter = InputArbiter(Trap(), is_mock=False)
        for generation in (0,1,99):
            arbiter.generation = generation
            self.assertFalse(arbiter.send(generation, None, (0,0)))


if __name__ == "__main__":
    unittest.main()
