from copy import deepcopy
from tempfile import TemporaryDirectory
import unittest

from test_offline import DEMO, TEEHEE, Harness
from tdsmacro.mock_interface import MOCK_INTERFACE
from tdsmacro.profile import read_json


class DjTransactionTests(unittest.TestCase):
    def run_wave(self, initial_track):
        source = read_json(TEEHEE)
        demo = read_json(DEMO)
        dj, caravan = (deepcopy(next(rule for rule in source["rules"] if rule["id"] == name))
                       for name in ("dj-red", "support-caravan-1"))
        # The mock has a known recovery window. Leave the shipped Caravan timing unresolved.
        caravan.pop("unresolved")
        caravan["cooldown_ms"] = 3000
        demo["towers"] = {"dj-01":{"type":"DJ Booth","placement":"C"},
                          "commander-01":{"type":"Commander","placement":"B"},
                          "scout":{"type":"Operator","placement":"A"}}
        seed = deepcopy(demo["actions"][0])
        demo["actions"] = [dict(seed,id="place-dj-01",target="dj-01",verify={"field":"selected","op":"eq","value":"C"}),
                           dict(seed,id="place-commander-01",target="commander-01",
                                verify={"field":"selected","op":"eq","value":"B"}),
                           seed]
        demo["rules"] = [dj, caravan]
        with TemporaryDirectory() as directory:
            h = Harness(directory, profile=demo)
            h.model.state, h.model.track, h.model.wave, h.model.wave_at = "InMatch",initial_track,25,h.now+50
            h.model.cash, h.model.selected = 600, "A"
            h.model.towers.update({"B":2, "C":3})
            h.engine.manage_match = True
            h.engine.completed.update(("place-dj-01","place-commander-01"))
            h.tick(16)
            confirmed = [event["action"] for event in reversed(h.journal.feed())
                         if event["status"] == "confirmed"]
            self.assertEqual(confirmed.count("dj-red"), 1)
            self.assertIn("support-caravan-1", confirmed)
            self.assertIn("build-scout", confirmed)
            self.assertLess(confirmed.index("support-caravan-1"), confirmed.index("build-scout"))
            points = [entry[2] for entry in h.sent]
            self.assertEqual(points.count(MOCK_INTERFACE.placements["B"]),1)
            self.assertEqual(points.count(MOCK_INTERFACE.placements["C"]),int(initial_track != "Red"))
            self.assertEqual(h.model.track,"Red")

    def test_actual_teehee_rule_already_red_leaves_commander_selection_alone(self):
        self.run_wave("Red")

    def test_actual_teehee_rule_completes_multistep_track_change_once(self):
        self.run_wave("Purple")
