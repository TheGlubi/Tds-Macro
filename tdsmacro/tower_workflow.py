"""Visual transaction planning for a calibrated tower interface."""
from dataclasses import dataclass
from typing import Callable, Mapping

from .visual import Observation


@dataclass(frozen=True)
class TowerStep:
    label: str
    verify: Callable[[Observation], bool]
    control: str | None = None
    point: tuple[int, int] | None = None
    intermediate: bool = False
    move: bool = False
    price: int | None = None
    invalid: Callable[[Observation], bool] | None = None


class TowerWorkflow:
    def __init__(self, loadout_controls: Mapping[str, str], path_controls: Mapping[str, str]):
        self.loadout_controls = dict(loadout_controls)
        self.path_controls = dict(path_controls)

    def plan(self, task, tower, point, obs):
        """Return a guarded step, observed completion, or the missing evidence."""
        slot, tower_type = tower["placement"], tower["type"]
        kind, params = task["kind"], task["params"]

        def at_slot(fresh):
            return fresh.get(f"tower_type_{slot}") == tower_type and valid_level(fresh.get(f"tower_{slot}"))

        def selected(fresh):
            return (at_slot(fresh) and fresh.get("selected") == slot and fresh.get("selected_type") == tower_type
                    and fresh.get("level") == fresh.get(f"tower_{slot}") and fresh.get("placement_mode") is False)

        def armed(fresh):
            return fresh.get("placement_mode") is True and fresh.get("placement_type") == tower_type

        def preview(fresh):
            return armed(fresh) and fresh.get("placement_target") == slot and fresh.get("placement_legal") is True

        def wrong_mode(fresh):
            return (fresh.get("placement_mode") is True
                    and fresh.get("placement_type") not in (tower_type,None))

        def bad_preview(fresh):
            return (fresh.get("placement_mode") is False or wrong_mode(fresh)
                    or (fresh.get("placement_target") == slot and fresh.get("placement_legal") is False))

        def wrong_tower(fresh):
            return (fresh.get(f"tower_type_{slot}") not in (tower_type,None)
                    or fresh.get("placement_rejected") is True)

        def wrong_panel(fresh):
            return fresh.get("placement_mode") is True or fresh.get("selected") not in (slot,None)

        level, mode = obs.get(f"tower_{slot}"), obs.get("placement_mode")
        identity = obs.get(f"tower_type_{slot}")
        if mode is None:
            return "placement mode"
        if kind == "place":
            if at_slot(obs):
                return True if mode is False else "closed placement mode"
            if type(level) is not int or level != 0 or identity is not None:
                return "positively verified empty placement"
            if mode is False:
                control = self.loadout_controls.get(tower_type)
                if not control or obs.get(f"loadout_type_{control}") != tower_type:
                    return "correct visible loadout slot"
                price = obs.get(f"price_{control}")
                if not valid_price(price):
                    return "visible placement price"
                return TowerStep("select loadout",armed,control=control,price=price,intermediate=True,invalid=wrong_mode)
            if not armed(obs):
                return "armed tower type"
            if obs.get("placement_target") != slot:
                return TowerStep("preview placement",preview,point=point,move=True,intermediate=True,invalid=bad_preview)
            if not preview(obs):
                return "legal placement at the intended point"
            price = obs.get("placement_price")
            if not valid_price(price):
                return "current placement price"
            return TowerStep("place tower",lambda fresh: at_slot(fresh) and fresh.get("placement_mode") is False,
                             point=point,price=price,invalid=wrong_tower)

        if mode is not False or not at_slot(obs):
            return "correct tower identity and inactive placement mode"
        if not selected(obs):
            return TowerStep("select tower",selected,point=point,intermediate=kind != "select")
        if kind == "select":
            return True

        goal = params["level"]
        if goal == "max":
            goal = obs.get(f"max_level_{slot}")
        if not valid_level(goal):
            return "verified maximum level"
        path = params.get("path")
        if level >= goal:
            return True if path is None or obs.get("path") == path else "verified upgrade path"

        if obs.get("upgrade_level") != level+1:
            return "next upgrade level"
        if path and obs.get("upgrade_path") != path:
            control = self.path_controls.get(path)
            if not control:
                return "verified next upgrade path"
            return TowerStep("select upgrade path",
                             lambda fresh: selected(fresh) and fresh.get("level") == level
                             and fresh.get("upgrade_path") == path,
                             control=control,intermediate=True,invalid=wrong_panel)
        price = obs.get("upgrade_price")
        if not valid_price(price):
            return "visible upgrade price"

        def upgraded(fresh):
            return selected(fresh) and fresh.get("level") == level+1 and (not path or fresh.get("path") == path)

        return TowerStep("upgrade tower",upgraded,control="upgrade",price=price,intermediate=level+1 < goal,invalid=wrong_panel)


def valid_level(value):
    return type(value) is int and value >= 1


def valid_price(value):
    return type(value) is int and value >= 0
