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
from tdsmacro.visual import Frame, Observation, Reading


class TowerTransactionTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.now = 100.0
        self.frame = 0
        self.input = []
        self.fields = {
            "state":"InMatch","wave":1,"cash":500,"tower_A":0,"placement_mode":False,
            "loadout_type_operator":"Operator","price_operator":100,
        }
        profile = read_json(DEMO)
        place, upgrade = profile["actions"][:2]
        place["verify"] = {"field":"tower_level","op":"ge","value":1}
        upgrade["params"] = {"level":2,"path":"Top"}
        upgrade["verify"] = {"field":"tower_level","op":"eq","value":2}
        profile["actions"],profile["rules"] = [place,upgrade],[]
        profile["towers"] = {"scout":{"type":"Operator","placement":"A"}}
        self.interface = replace(MOCK_INTERFACE,
            controls={**MOCK_INTERFACE.controls,"operator":(5,5),"top":(12,5)},
            tower_transactions=TowerWorkflow({"Operator":"operator"},{"Top":"top"}))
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
        self.engine.step(Observation(frame,readings,frozenset(("operator","upgrade","top"))))

    def arm(self):
        self.step()
        self.step()
        self.step(placement_mode=True,placement_type="Operator")
        self.step()

    def place(self):
        self.arm()
        self.step(placement_target="A",placement_legal=True,placement_price=100)
        self.step()
        self.step(tower_A=1,tower_type_A="Operator",placement_mode=False,
                  selected="B",selected_type="Operator",level=1)

    def test_placement_and_upgrade_check_every_hop(self):
        self.place()
        pos = self.interface.placements["A"]
        self.assertEqual(self.input,[("click",(5,5)),("move",pos),("click",pos)])
        self.step()
        self.assertEqual(self.input[-1],("click",pos))
        self.step(selected="A",selected_type="Operator",level=1,upgrade_level=2,upgrade_path="Default")
        self.step()
        self.assertEqual(self.input[-1],("click",(12,5)))
        self.step(upgrade_path="Top",upgrade_price=700)
        self.step()
        self.assertEqual(len(self.input),5)
        self.step(upgrade_price=200)
        self.assertEqual(self.input[-1],("click",self.interface.controls["upgrade"]))
        self.step(tower_A=2,level=2,path="Top")
        self.assertEqual(self.engine.completed,{"build-scout","upgrade-scout"})

    def test_illegal_preview_does_not_submit_purchase(self):
        self.arm()
        self.step(placement_target="A",placement_legal=False,placement_price=100)
        self.assertEqual(len(self.input),2)
        self.assertTrue(self.engine.done)

    def test_wrong_tower_after_click_cannot_confirm_placement(self):
        self.arm()
        self.step(placement_target="A",placement_legal=True,placement_price=100)
        self.step()
        self.step(tower_A=1,tower_type_A="Shotgunner",placement_mode=False)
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
