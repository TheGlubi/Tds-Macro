"""Original offline test range. The worker sees this window only through pixels."""
from __future__ import annotations

from dataclasses import dataclass, field
import time
import tkinter as tk
from PIL import Image, ImageDraw, ImageTk

from .visual import (
    MOCK_TOWER_TYPE,
    SIZE, STATES, SECONDARY, CONTROLS, POSITIONS, BG, PANEL, FG, DIM, AMBER, ERROR,
    FONT, paint_control, paint_flag, paint_number,
)

SCENARIOS = (
    "normal", "defeat", "vip", "vip-unavailable", "wrong-map", "wrong-config",
    "delay", "drop", "disconnect", "unknown", "unreadable", "unmanaged", "late",
)
COSTS = {"place": 100, "upgrade": 125, "caravan": 150, "consumable": 0}


@dataclass
class Range:
    scenario: str = "normal"
    state: str = "Lobby"
    wave: int = 1
    cash: int = 300
    selected: str = "None"
    towers: dict = field(default_factory=dict)
    map_name: str = "Mock Ridge"
    correct_config: bool = True
    track: str = "Green"
    targeting: str = "First"
    path: str = "Default"
    camera: str = "Main"
    auto_skip: bool = True
    stock: int = 2
    used: int = 0
    skipped: int = 0
    effect: int = 0
    disconnected: bool = False
    until: float = 0
    wave_at: float = 0
    cooldowns: dict = field(default_factory=dict)
    delay: tuple | None = None

    def __post_init__(self):
        if self.scenario not in SCENARIOS:
            raise ValueError("Unknown mock scenario.")
        if self.scenario == "unmanaged":
            self.state = "LeavingUnmanagedMatch"

    def ready(self, key, now, slot=None):
        slot = slot or self.selected
        allowed = ("C",) if key == "dj" else ("B", "D")
        return slot in allowed and slot in self.towers and now >= self.cooldowns.get((slot, key), 0)

    def finish(self, now):
        self.state = "Results"
        self.until = now + .3

    def start(self, now):
        self.state = "InMatch"
        self.wave_at = now
        self.wave = 24 if self.scenario == "late" else 1

    def update(self, now):
        if self.delay and now >= self.delay[0]:
            _, point = self.delay
            self.delay = None
            self.click(point, now, fault=False)
        if self.state == "Loading" and now >= self.until:
            self.state = "CameraAlignment"
        if self.state != "InMatch" or now - self.wave_at < 1.7 or self.delay:
            return
        self.wave_at = now
        if self.scenario == "disconnect" and self.wave == 2 and not self.disconnected:
            self.disconnected = True
            self.state = "Reconnecting"
        elif self.scenario == "unknown" and self.wave == 2:
            self.state = "Unknown"
        elif self.wave >= (40 if self.scenario == "late" else 7):
            self.finish(now)
        else:
            self.wave += 1
            self.cash = min(99999, self.cash + 175)

    def controls(self, now):
        match self.state:
            case "Lobby":
                return {"primary": ("Play", True)}
            case "SoloNavigation":
                return {"primary": ("Solo", True)}
            case "MapSelection":
                offered = self.scenario not in ("vip", "vip-unavailable", "wrong-map")
                return {"primary": ("Mock Ridge" if offered else "Other map", offered),
                        "alternate": ("VIP maps", True)}
            case "VIPMapSelection":
                return {"primary": ("Mock Ridge", self.scenario not in ("vip-unavailable", "wrong-map")),
                        "alternate": ("Return", True)}
            case "ModeAndModifiers":
                return {"primary": ("Confirm setup", True), "configure": ("Restore test setup", True)}
            case "CameraAlignment":
                return {"primary": ("Align camera", True)}
            case "MatchReady":
                return {"primary": ("Start match", True)}
            case "InMatch":
                level = self.towers.get(self.selected)
                return {
                    "upgrade": ("Upgrade  • 125", level is not None and level < 6 and self.cash >= COSTS["upgrade"]),
                    "sell": ("Sell", level is not None), "targeting": (f"Target: {self.targeting}", level is not None),
                    "call": ("Call to Arms", self.ready("call", now)),
                    "caravan": ("Caravan  • 150", self.ready("caravan", now) and self.cash >= COSTS["caravan"]),
                    "dj": ("DJ effect", self.ready("dj", now)), "track": (f"DJ: {self.track}", self.selected == "C"),
                    "consumable": ("Use supply", self.stock > 0),
                    "skip": ("Request skip", self.skipped != self.wave),
                    "auto_skip": (f"Auto skip: {'on' if self.auto_skip else 'off'}", True),
                    "camera": (f"View: {self.camera}", True), "leave": ("Leave test match", True),
                }
            case "Results":
                return {"primary": ("Play again", now >= self.until)}
            case "Reconnecting":
                return {"primary": ("Reconnect", True)}
            case "LeavingUnmanagedMatch":
                return {"primary": ("Leave and reset", True)}
        return {}

    def click(self, point, now, fault=True):
        x, y = point
        available = self.controls(now)
        control = next((name for name, box in CONTROLS.items()
                        if name in available and box[0] <= x <= box[2] and box[1] <= y <= box[3]), None)
        if control and not available[control][1]:
            return
        if control is None and self.state != "InMatch":
            return
        match self.state:
            case "Lobby":
                self.state = "SoloNavigation"
            case "SoloNavigation":
                self.state = "MapSelection"
            case "MapSelection":
                if control == "alternate":
                    self.state = "VIPMapSelection"
                else:
                    self.state = "ModeAndModifiers"
                    self.correct_config = self.scenario != "wrong-config"
            case "VIPMapSelection":
                if control == "alternate":
                    self.state = "MapSelection"
                else:
                    self.state = "ModeAndModifiers"
            case "ModeAndModifiers":
                if control == "configure":
                    self.correct_config = True
                elif self.correct_config:
                    self.state, self.until = "Loading", now + .6
            case "CameraAlignment":
                self.state = "MatchReady"
            case "MatchReady":
                self.start(now)
            case "Results" | "Reconnecting" | "LeavingUnmanagedMatch":
                reset = Range(self.scenario, state="Lobby", disconnected=self.disconnected)
                reset.state = "Lobby"
                self.__dict__.update(reset.__dict__)
            case "InMatch":
                self.match_click(point, control, now, fault)

    def match_click(self, point, control, now, fault):
        x, y = point
        slot = next((name for name, box in POSITIONS.items()
                     if box[0] <= x <= box[2] and box[1] <= y <= box[3]), None)
        purchase = control == "upgrade" or (slot is not None and slot not in self.towers)
        if purchase and fault and self.scenario == "drop":
            return
        if purchase and fault and self.scenario == "delay":
            self.delay = self.delay or (now + .65, point)
            return
        if slot:
            if slot not in self.towers and self.cash >= COSTS["place"]:
                self.cash -= COSTS["place"]
                self.towers[slot] = 0
            self.selected = slot if slot in self.towers else "None"
            return
        match control:
            case "upgrade":
                self.cash -= COSTS["upgrade"]
                self.towers[self.selected] += 1
                self.path = "Top"
            case "sell":
                del self.towers[self.selected]
                self.selected = "None"
            case "targeting":
                self.targeting = "Last" if self.targeting == "First" else "First"
            case "track":
                tracks = ("Green", "Red", "Purple")
                self.track = tracks[(tracks.index(self.track) + 1) % len(tracks)]
            case "call" | "caravan" | "dj":
                self.cooldowns[(self.selected, control)] = now + {"call": 4.5, "caravan": 4.0, "dj": 3.0}[control]
                self.effect = (self.effect + 1) % 100000
                self.cash -= COSTS.get(control, 0)
            case "skip":
                self.skipped = self.wave
            case "auto_skip":
                self.auto_skip = not self.auto_skip
            case "camera":
                self.camera = "Rear" if self.camera == "Main" else "Main"
            case "consumable":
                self.stock -= 1
                self.used += 1
            case "leave":
                self.state = "LeavingUnmanagedMatch"

    def render(self, now):
        image = Image.new("RGB", SIZE, BG)
        draw = ImageDraw.Draw(image)
        draw.rectangle((19, 20, 741, 485), outline=PANEL, width=2)
        draw.text((30, 60), "OFFLINE RANGE  /  " + self.state.upper(), font=FONT, fill=FG)
        if self.state in STATES:
            for x, color in ((36, STATES[self.state]), (54, SECONDARY[self.state]), (692, DIM), (738, DIM)):
                y = 482 if x == 738 else 44
                draw.rectangle((x-3, y-3, x+3, y+3), fill=color)
        if self.state == "ModeAndModifiers":
            draw.text((30, 128), "Mock Ridge / " + ("Solo / 2x / test loadout and modifiers" if self.correct_config else "Team / 1x / unexpected configuration"), font=FONT, fill=FG)
            paint_flag(draw, "map", self.map_name)
            paint_flag(draw, "mode", "Solo" if self.correct_config else "Team")
            paint_flag(draw, "speed", 2 if self.correct_config else 1)
            for key in ("modifiers", "loadout"):
                paint_flag(draw, key, "Mock set" if self.correct_config else "Wrong set")
        elif self.state == "InMatch":
            self.render_match(draw, now)
        elif self.state == "Results":
            result = "Defeat" if self.scenario == "defeat" else "Victory"
            draw.text((30, 123), f"{result}  /  Reward confirmed by the range", font=FONT,
                      fill=ERROR if result == "Defeat" else AMBER)
            paint_flag(draw, "result", result)
            paint_number(draw, "reward", 25 if result == "Defeat" else 100)
        else:
            text = {
                "Lobby": "Open the solo navigation to begin a test match.",
                "SoloNavigation": "Select a solo queue.",
                "MapSelection": "Review the offered maps first.",
                "VIPMapSelection": "Mock Ridge is available when the scenario permits it.",
                "Loading": "Preparing the test range.",
                "CameraAlignment": "Set the starting view.",
                "MatchReady": "Camera aligned. The match can begin.",
                "Reconnecting": "The mock connection was interrupted.",
                "LeavingUnmanagedMatch": "A match exists without an active session.",
                "Unknown": "Unclassified test screen. Automated input should stop.",
            }.get(self.state, "")
            draw.text((30, 122), text, font=FONT, fill=DIM)
        for key, (label, enabled) in self.controls(now).items():
            paint_control(draw, FONT, key, label, enabled)
        return image

    def render_match(self, draw, now):
        for x, label in ((30, "Wave"), (147, "Cash"), (300, "Enemies"), (415, "Guardian HP")):
            draw.text((x, 84), label, font=FONT, fill=DIM)
        paint_number(draw, "wave", self.wave)
        paint_number(draw, "cash", self.cash)
        paint_number(draw, "enemies", None if self.scenario == "unreadable" else 1 if self.wave % 2 else 3)
        paint_flag(draw, "guardian", self.wave == 39)
        paint_number(draw, "guardian_hp", 15000 if self.wave == 39 else None)
        draw.text((568, 133), f"Selected  /  {self.selected}", font=FONT, fill=FG)
        paint_flag(draw, "selected", self.selected)
        if self.selected in self.towers:
            paint_flag(draw, "selected_type", MOCK_TOWER_TYPE)
        paint_number(draw, "level", self.towers.get(self.selected))
        paint_flag(draw, "path", self.path)
        for slot, box in POSITIONS.items():
            draw.rounded_rectangle(box, radius=8, fill=PANEL, outline=AMBER if slot == self.selected else None)
            draw.text((box[0]+12, box[1]+10), f"Position {slot}", font=FONT, fill=FG)
            paint_flag(draw, f"tower_present_{slot}", slot in self.towers)
            paint_number(draw, f"tower_{slot}", self.towers.get(slot))
            for name in ("call", "caravan", "dj"):
                paint_flag(draw, f"{name}_ready_{slot}", self.ready(name, now, slot))
        for name in ("call", "caravan", "dj"):
            paint_flag(draw, f"{name}_ready", self.ready(name, now))
        for key in ("track", "targeting", "camera", "auto_skip"):
            paint_flag(draw, key, getattr(self, key))
        for x, label in ((38, "Stock"), (96, "Used"), (178, "Last skip"), (317, "Effect count")):
            draw.text((x, 427), label, font=FONT, fill=DIM)
        for key in ("stock", "used", "skipped", "effect"):
            paint_number(draw, key, getattr(self, key))


class RangeWindow:
    def __init__(self, root, scenario, recording=None, stop=None, pause=None, focus_lost=None):
        self.model = Range(scenario)
        self.window = tk.Toplevel(root)
        self.window.title("TDS Macro — Offline Range")
        self.window.resizable(False, False)
        self.canvas = tk.Canvas(self.window, width=SIZE[0], height=SIZE[1],
                                highlightthickness=0, borderwidth=0)
        self.canvas.pack()
        self.item = self.canvas.create_image(0, 0, anchor="nw")
        self.recording = recording
        self.canvas.bind("<ButtonRelease-1>", self.click)
        for key in ("Left","Right"):
            self.canvas.bind(f"<KeyPress-{key}>",self.camera_key)
        if focus_lost:
            self.canvas.bind("<FocusOut>",lambda _event: focus_lost())
        if stop:
            self.window.bind("<F8>", lambda _event: stop())
        if pause:
            self.window.bind("<F7>", lambda _event: pause())
        self.job = self.canvas.after(1, self.refresh)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.update_idletasks()

    def alive(self):
        return bool(self.window.winfo_exists())

    def bounds(self):
        x, y = self.canvas.winfo_rootx(), self.canvas.winfo_rooty()
        return x, y, x+self.canvas.winfo_width(), y+self.canvas.winfo_height()

    def click(self, event):
        now = time.monotonic()
        point = event.x, event.y
        if self.recording:
            self.recording(point, now, self.model.render(now), before=True)
        self.model.click(point, now)
        self.refresh_image(now)
        if self.recording:
            self.recording(point, now, self.model.render(now), before=False)

    def camera_key(self, event):
        now = time.monotonic()
        if self.model.state != "InMatch":
            return
        if self.recording:
            self.recording(None,now,self.model.render(now),before=True,key=event.keysym)
        left, top, right, bottom = CONTROLS["camera"]
        self.model.click(((left+right)//2,(top+bottom)//2),now)
        self.refresh_image(now)
        if self.recording:
            self.recording(None,now,self.model.render(now),before=False,key=event.keysym)

    def refresh_image(self, now):
        self.image = ImageTk.PhotoImage(self.model.render(now), master=self.canvas)
        self.canvas.itemconfigure(self.item, image=self.image)

    def refresh(self):
        now = time.monotonic()
        self.model.update(now)
        self.refresh_image(now)
        self.job = self.canvas.after(65, self.refresh)

    def close(self):
        if self.alive():
            self.canvas.after_cancel(self.job)
            self.window.destroy()
