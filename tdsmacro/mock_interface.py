"""Bindings for the synthetic test range."""
from .interface import Interface
from .mock import COSTS
from .visual import MOCK_TOWER_TYPE, CONTROLS, POSITIONS, center, recognize


def map_route(observation):
    if observation.state == "MapSelection":
        return ("primary", "ModeAndModifiers") if "primary" in observation.buttons else ("alternate", "VIPMapSelection")
    return None


def confirm_ability(before, after, name, slot):
    count = before.get("effect")
    return (count is not None and after.get("selected") == slot
            and after.get("effect") == (count+1) % 100000
            and after.get(f"{name}_ready_{slot}") is False)


MOCK_INTERFACE = Interface(
    calibration="mock-v1",
    setup={"map":"Mock Ridge", "mode":"Solo", "speed":2, "loadout":["Mock set"], "modifiers":["Mock set"]},
    placements={name:center(bounds) for name,bounds in POSITIONS.items()},
    controls={name:center(bounds) for name,bounds in CONTROLS.items()},
    costs=COSTS,
    routes={
        "Lobby":("primary","SoloNavigation"), "SoloNavigation":("primary","MapSelection"),
        "VIPMapSelection":("primary","ModeAndModifiers"),
        "ModeAndModifiers":("primary","Loading"),
        "CameraAlignment":("primary","MatchReady"), "MatchReady":("primary","InMatch"),
        "Results":("primary","Lobby"), "Reconnecting":("primary","Lobby"),
        "LeavingUnmanagedMatch":("primary","Lobby"),
    },
    transitions={
        "Lobby":{"SoloNavigation"}, "SoloNavigation":{"MapSelection"},
        "MapSelection":{"ModeAndModifiers","VIPMapSelection"}, "VIPMapSelection":{"ModeAndModifiers"},
        "ModeAndModifiers":{"Loading"}, "Loading":{"CameraAlignment"}, "CameraAlignment":{"MatchReady"},
        "MatchReady":{"InMatch"}, "InMatch":{"Results","LeavingUnmanagedMatch"},
        "Results":{"Lobby"}, "Reconnecting":{"Lobby"}, "LeavingUnmanagedMatch":{"Lobby"},
    },
    observe=recognize,
    shortcuts={("ModeAndModifiers","Loading"):("CameraAlignment",)},
    flow_variants=map_route,
    ability_confirmation=confirm_ability,
    track_order=("Green","Red","Purple"),
    dispatch_allowed=True,
    synthetic_tower_type=MOCK_TOWER_TYPE,
    setup_observed={"loadout":"Mock set","modifiers":"Mock set"},
)
