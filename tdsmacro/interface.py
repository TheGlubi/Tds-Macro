"""Engine contract for a visually verified interface and its runtime bindings."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Mapping

from .visual import Frame, Observation


@dataclass(frozen=True)
class Interface:
    calibration: str
    setup: Mapping
    placements: Mapping
    controls: Mapping
    costs: Mapping
    routes: Mapping
    transitions: Mapping
    observe: Callable[..., Observation]
    shortcuts: Mapping
    flow_variants: Callable
    ability_confirmation: Callable
    track_order: tuple[str, ...]
    setup_observed: Mapping | None = None
    dispatch_allowed: bool = False
    tower_transactions: object | None = None
    synthetic_tower_type: str | None = None

    def setup_errors(self, profile):
        if profile["setup"]["calibration"] != self.calibration:
            return ["Strategy calibration does not match the selected interface."]
        errors = [f"Unsupported setup {key}." for key,value in self.setup.items()
                  if profile["setup"].get(key) != value]
        errors.extend(f"Unbound placement {tower['placement']}." for tower in profile["towers"].values()
                      if tower["placement"] not in self.placements)
        return errors

    def routes_for(self, observation):
        return self.flow_variants(observation) or self.routes.get(observation.state)

    def expected_states(self, source, destination):
        return {destination, *self.shortcuts.get((source,destination), ())}

    def expected_tower_type(self, tower):
        return self.synthetic_tower_type or tower.get("type")

    def value(self, observation, placement, name):
        key = f"{name}_{placement}"
        if key in observation.readings:
            return observation.get(key)
        return observation.get(name)
