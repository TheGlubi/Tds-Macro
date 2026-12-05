"""Normalize slot evidence independently of the game's displayed upgrade level."""
from dataclasses import dataclass


@dataclass(frozen=True)
class TowerEvidence:
    present: bool | None
    tower_type: str | None = None
    level: int | None = None

    def matches(self, expected_type):
        return self.present is True and self.tower_type == expected_type


def valid_level(value):
    return type(value) is int and value >= 0


def tower_at(observation, slot):
    present = observation.get(f"tower_present_{slot}")
    tower_type = observation.get(f"tower_type_{slot}")
    level = observation.get(f"tower_{slot}")
    if present is False and tower_type is None and level is None:
        return TowerEvidence(False)
    if present is True and isinstance(tower_type, str) and tower_type.strip() and valid_level(level):
        return TowerEvidence(True, tower_type, level)
    return TowerEvidence(None)


def selected_tower(observation, slot, expected_type):
    tower = tower_at(observation, slot)
    panel_level = observation.get("level")
    return (tower.matches(expected_type) and observation.get("selected") == slot
            and observation.get("selected_type") == expected_type and valid_level(panel_level)
            and panel_level == tower.level)
