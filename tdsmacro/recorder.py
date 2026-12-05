"""Bounded offline click evidence and deterministic semantic draft conversion."""
from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4
from .visual import Frame, POSITIONS, recognize


class Recorder:
    def __init__(self, directory, profile):
        self.directory = Path(directory) / uuid4().hex
        self.directory.mkdir(parents=True)
        self.profile = profile
        self.entries = []
        self.before = None

    def event(self, point, timestamp, image, before):
        if len(self.entries) >= 60:
            return
        if before:
            self.before = (point, timestamp, image)
            return
        if self.before is None or self.before[0] != point:
            return
        first, self.before = self.before, None
        index = len(self.entries)+1
        original = recognize(Frame(index*2, first[1], first[2], (0, 0, *image.size)), now=first[1])
        after = recognize(Frame(index*2+1, timestamp, image, (0, 0, *image.size)), now=timestamp)
        (before_name, after_name) = (f"{index:02}-before.png", f"{index:02}-after.png")
        first[2].save(self.directory / before_name)
        image.save(self.directory / after_name)
        draft = self.convert(original, after)
        entry = {"id": index, "point": point, "monotonic": timestamp,
                 "before": before_name, "after": after_name, "state": after.state, "draft": draft}
        self.entries.append(entry)
        # Screenshots and original event remain reviewable when a draft is edited.
        with (self.directory / "events.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(entry) + "\n")

    def convert(self, before, after):
        if before.state != "InMatch" or after.state != "InMatch":
            return None
        slot = after.get("selected")
        if slot not in POSITIONS:
            return None
        targets = [name for name, tower in self.profile.get("towers", {}).items()
                   if tower.get("placement") == slot]
        if len(targets) != 1:
            return None
        old, new = before.get(f"tower_{slot}"), after.get(f"tower_{slot}")
        if old is None or new is None:
            return None
        if old == 0 and new == 1:
            kind, params = "place", {}
        elif old > 0 and new == old+1:
            kind, params = "upgrade", {"level":new}
        elif before.get("targeting") and after.get("targeting") != before.get("targeting"):
            kind, params = "targeting", {"value":after.get("targeting")}
        elif before.get("selected") != slot and new > 0:
            kind, params = "select", {}
        else:
            return None
        verify = {"field":"selected", "op":"eq", "value":slot}
        if kind == "upgrade":
            verify = {"all":[verify, {"field":"level","op":"ge","value":new}]}
        elif kind == "targeting":
            verify = {"all":[verify, {"field":"targeting","op":"eq","value":params["value"]}]}
        return {"id":f"recorded-{uuid4().hex[:8]}", "kind":kind, "target":targets[0], "params":params,
                "after":[], "when":{}, "verify":verify, "earliest":1, "latest":40, "timeout_ms":2500,
                "retry":"observe", "late":"stop", "review":"required"}
