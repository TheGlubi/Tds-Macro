from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from test_offline import DEMO
from tdsmacro.desktop import InputArbiter
from tdsmacro.engine import Engine
from tdsmacro.journal import Journal
from tdsmacro.mock_interface import MOCK_INTERFACE
from tdsmacro.profile import read_json
from tdsmacro.tower_workflow import TowerWorkflow
from tdsmacro.tower_evidence import tower_at
from tdsmacro.visual import Frame, Observation, Reading


class TowerTransactionTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.now = 100.0
        self.frame = 0
        self.input = []
        self.fields = {
            "state":"InMatch","wave":1,"cash":500,"tower_present_A":False,"placement_mode":False,
            "loadout_type_operator":"Operator","price_operator":100,
        }
        profile = read_json(DEMO)
        place, upgrade = profile["actions"][:2]
        place["verify"] = {"field":"tower_present","op":"eq","value":True}
        upgrade["params"] = {"level":2,"path":"Top"}
        upgrade["verify"] = {"field":"tower_level","op":"eq","value":2}
        profile["actions"],profile["rules"] = [place,upgrade],[]
        profile["towers"] = {"scout":{"type":"Operator","placement":"A"}}
        self.interface = replace(MOCK_INTERFACE,
            controls={**MOCK_INTERFACE.controls,"operator":(5,5),"top":(12,5)},
            synthetic_tower_type=None, tower_transactions=TowerWorkflow({"Operator":"operator"},{"Top":"top"}))
        self.arbiter = InputArbiter(self)
        self.engine = Engine(profile,self.arbiter,Journal(Path(directory.name)),interface=self.interface,
                             clock=lambda: self.now)
        self.engine.manage_match = True

    def click(self, frame, point, stopped):
        self.input.append(("click",point))
        return True

    def move(self, frame, point, stopped):
        self.input.append(("move",point))
        return True

    def step(self, **fields):
        self.fields.update(fields)
        self.now += .11
        self.frame += 1
        frame = Frame(self.frame,self.now,Image.new("RGB",(760,500)),(0,0,760,500))
        readings = {key:Reading(value,self.frame,self.now,(0,0,1,1),"test",1) for key,value in self.fields.items()}
        obs = Observation(frame,readings,frozenset(("operator","upgrade","top")))
        self.engine.step(obs)
        return obs

    def arm(self):
        self.step()
        self.step()
        self.step(placement_mode=True,placement_type="Operator")
        self.step()

    def place(self):
        self.arm()
        self.step(placement_target="A",placement_legal=True,placement_price=100)
        self.step()
        return self.step(tower_present_A=True,tower_A=0,tower_type_A="Operator",placement_mode=False,
                         selected="B",selected_type="Operator",level=1)

    def test_intended_level_zero_tower_confirms_placement(self):
        observation = self.place()
        position = self.interface.placements["A"]
        self.assertEqual(self.input,[("click",(5,5)),("move",position),("click",position)])
        self.assertEqual(self.engine.completed,{"build-scout"})
        action = self.engine.profile["actions"][0]
        self.assertIs(self.engine.value_for(observation,action,"tower_present"),True)
        self.assertEqual(self.engine.value_for(observation,action,"tower_level"),0)

    def select_level_zero(self):
        self.place()
        self.step()
        self.assertEqual(self.input[-1],("click",self.interface.placements["A"]))
        self.step(selected="A",selected_type="Operator",level=0,upgrade_level=1,upgrade_path="Default")
        self.step()
        self.assertEqual(self.input[-1],("click",(12,5)))

    def test_level_zero_can_be_selected_and_upgraded_to_level_one(self):
        upgrade = self.engine.profile["actions"][1]
        upgrade["params"]["level"] = 1
        upgrade["verify"]["value"] = 1
        self.select_level_zero()
        self.step(upgrade_path="Top",upgrade_price=200)
        self.step()
        self.assertEqual(self.input[-1],("click",self.interface.controls["upgrade"]))
        self.step(tower_A=1,level=1,path="Top")
        self.assertIn("upgrade-scout",self.engine.completed)
        self.assertEqual(self.fields["tower_A"],1)

    def test_target_two_reaches_displayed_two_and_waits_for_valid_price(self):
        self.select_level_zero()
        self.step(upgrade_path="Top",upgrade_price=700)
        self.step()
        self.assertEqual(len(self.input),5)
        self.step(upgrade_price=200)
        self.assertEqual(self.input[-1],("click",self.interface.controls["upgrade"]))
        self.step(tower_A=1,level=1,path="Top",upgrade_level=2)
        self.assertNotIn("upgrade-scout",self.engine.completed)
        self.step()
        self.assertEqual(self.input[-1],("click",self.interface.controls["upgrade"]))
        self.step(tower_A=2,level=2,path="Top")
        self.assertEqual(self.engine.completed,{"build-scout","upgrade-scout"})
        self.step()
        self.assertEqual(self.input.count(("click",self.interface.controls["upgrade"])),2)

    def test_unknown_occupancy_identity_or_level_does_not_confirm_presence_or_absence(self):
        inputs = (
            {"tower_present_A":None,"tower_A":0,"tower_type_A":None},
            {"tower_present_A":True,"tower_A":0,"tower_type_A":None},
            {"tower_present_A":True,"tower_A":None,"tower_type_A":"Operator"},
            {"tower_present_A":False,"tower_A":0,"tower_type_A":None},
        )
        for readings in inputs:
            with self.subTest(readings=readings):
                obs = self.step(**readings)
                self.step()
                self.assertIsNone(tower_at(obs,"A").present)
                action = self.engine.profile["actions"][0]
                self.assertIsNone(self.engine.value_for(obs,action,"tower_present"))
                self.assertIsNone(self.engine.value_for(obs,action,"tower_level"))
                self.assertEqual(self.input,[])
                self.assertEqual(self.engine.completed,set())
        empty = self.step(tower_present_A=False,tower_A=None,tower_type_A=None)
        self.assertIs(tower_at(empty,"A").present,False)

    def test_illegal_preview_does_not_submit_purchase(self):
        self.arm()
        self.step(placement_target="A",placement_legal=False,placement_price=100)
        self.assertEqual(len(self.input),2)
        self.assertTrue(self.engine.done)

    def test_wrong_tower_after_click_cannot_confirm_placement(self):
        self.arm()
        self.step(placement_target="A",placement_legal=True,placement_price=100)
        self.step()
        self.step(tower_present_A=True,tower_A=0,tower_type_A="Shotgunner",placement_mode=False)
        self.assertEqual(len(self.input),3)
        self.assertNotIn("build-scout",self.engine.completed)
        self.assertTrue(self.engine.done)

    def test_unknown_screen_and_emergency_stop_cancel_reserved_action(self):
        for stop in (True,False):
            with self.subTest(stop=stop):
                self.setUp()
                self.arm()
                if stop:
                    self.arbiter.stop()
                    self.step(placement_target="A",placement_legal=True)
                else:
                    self.step(state=None)
                self.assertEqual(len(self.input),2)
                self.assertTrue(self.engine.done)
                self.assertIsNone(self.engine.transaction)
