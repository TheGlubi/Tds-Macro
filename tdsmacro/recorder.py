"""Bounded offline click evidence and deterministic semantic draft conversion."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from uuid import uuid4
from .mock_interface import MOCK_INTERFACE
from .tower_evidence import selected_tower, tower_at
from .visual import Frame


@dataclass(frozen=True)
class FocusedEvent:
    target: int
    focus_epoch: int
    kind: str
    control: str
    point: tuple[int, int] | None = None
    foreground: bool = False
    injected: bool = True
    accepts_text: bool = True


NON_TEXT_KEYS = frozenset(("Left", "Right", "Up", "Down", "Page_Up", "Page_Down", "Home", "End"))


class Recorder:
    def __init__(self, directory, profile, *, interface=MOCK_INTERFACE, target=None):
        self.directory = Path(directory) / uuid4().hex
        self.directory.mkdir(parents=True)
        self.profile = profile
        self.interface, self.target = interface, target
        self.entries = []
        self.before = None

    def discard(self):
        self.before = None

    def event(self, point, timestamp, image, before, *, key=None):
        """Owned mock event source. Game sources must use the focused-event contract."""
        if self.target is not None:
            return
        event = FocusedEvent(0, 0, "keyboard" if key else "mouse", key or "left", point, foreground=True,
                             injected=False, accepts_text=False)
        self.capture(event, Frame(len(self.entries)*2+int(not before),timestamp,image,(0,0,*image.size)),
                     before=before)

    def capture(self, event, frame, *, before):
        if (len(self.entries) >= 60 or event.target != (self.target if self.target is not None else 0)
                or not event.foreground or event.injected or event.accepts_text
                or not ((event.kind == "keyboard" and event.control in NON_TEXT_KEYS and event.point is None)
                        or (event.kind == "mouse" and event.control == "left" and event.point is not None
                            and 0 <= event.point[0] < frame.image.width and 0 <= event.point[1] < frame.image.height))):
            self.discard()
            return
        if self.target is None and self.interface is MOCK_INTERFACE:
            observation = MOCK_INTERFACE.observe(frame, now=frame.timestamp)
        else:
            observation = self.interface.observe(frame)
        if self.target is not None and observation.state != "InMatch":
            self.discard()
            return
        if before:
            self.before = (event, observation)
            return
        first, self.before = self.before, None
        if (first is None or first[0] != event or frame.id <= first[1].frame.id
                or not 0 <= frame.timestamp-first[1].frame.timestamp <= 2):
            return
        original = first[1]
        index = len(self.entries)+1
        before_name, after_name = f"{index:02}-before.png", f"{index:02}-after.png"
        original.frame.image.save(self.directory / before_name)
        frame.image.save(self.directory / after_name)
        draft = self.convert(original, observation)
        entry = {"id":index, "point":event.point, "kind":event.kind, "control":event.control,
                 "monotonic":frame.timestamp, "before":before_name, "after":after_name,
                 "state":observation.state, "draft":draft}
        self.entries.append(entry)
        with (self.directory / "events.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(entry) + "\n")

    def convert(self, before, after):
        if before.state != "InMatch" or after.state != "InMatch":
            return None
        camera = after.get("camera")
        if before.get("camera") and camera and camera != before.get("camera"):
            return self.draft("camera", None, {"value":camera}, {"field":"camera","op":"eq","value":camera})
        slot = after.get("selected")
        if slot not in self.interface.placements:
            return None
        targets = [name for name, tower in self.profile.get("towers", {}).items()
                   if tower.get("placement") == slot]
        if len(targets) != 1:
            return None
        target = targets[0]
        expected_type = self.interface.expected_tower_type(self.profile["towers"][target])
        old, new = tower_at(before, slot), tower_at(after, slot)
        if not selected_tower(after, slot, expected_type):
            return None
        if old.present is False and new.level == 0:
            return self.draft("place", target, {}, {"field":"tower_present","op":"eq","value":True})
        if not old.matches(expected_type):
            return None
        if new.level == old.level+1 and selected_tower(before, slot, expected_type):
            kind, params = "upgrade", {"level":new.level}
        elif new.level == old.level and selected_tower(before, slot, expected_type) and (
            before.get("targeting") and after.get("targeting") != before.get("targeting")
        ):
            kind, params = "targeting", {"value":after.get("targeting")}
        elif new.level == old.level and before.get("selected") not in (None, slot):
            kind, params = "select", {}
        else:
            return None
        verify = {"field":"selected", "op":"eq", "value":slot}
        if kind == "upgrade":
            verify = {"all":[verify, {"field":"tower_level","op":"ge","value":new.level}]}
        elif kind == "targeting":
            verify = {"all":[verify, {"field":"targeting","op":"eq","value":params["value"]}]}
        return self.draft(kind, targets[0], params, verify)

    @staticmethod
    def draft(kind, target, params, verify):
        return {"id":f"recorded-{uuid4().hex[:8]}", "kind":kind, "target":target, "params":params,
                "after":[], "when":{}, "verify":verify, "earliest":1, "latest":40, "timeout_ms":2500,
                "retry":"observe", "late":"stop", "review":"required"}
