"""Passive TDS lifecycle with debounced, evidence-gated observations."""
from dataclasses import dataclass

from .calibration import Binding, SemanticDecoder
from .operator import SUPPORTED
from .profile import read_json


# Player availability is supplied separately from screen recognition.
TRANSITIONS = {
    "Lobby": {"Joining", "MapSelection", "VipSelection", "ModeAndModifiers", "Loading"},
    "Joining": {"Lobby", "Loading"},
    "MapSelection": {"Lobby", "VipSelection", "ModeAndModifiers", "Loading"},
    "VipSelection": {"Lobby", "MapSelection", "ModeAndModifiers", "Loading"},
    "ModeAndModifiers": {"Lobby", "MapSelection", "Loading", "MatchReady", "InMatch"},
    "Loading": {"Lobby", "MatchReady", "InMatch"},
    "MatchReady": {"Loading", "InMatch", "Lobby"},
    "InMatch": {"Results", "Lobby", "Reconnecting"},
    "Results": {"Lobby", "Loading", "MatchReady", "InMatch"},
    "Reconnecting": {"Joining", "Lobby", "Loading"},
}
SCREEN_ACTIONS = {
    "Joining": ("Observe TDS join", "Need a recognizable join or lobby screen."),
    "Lobby": ("Open ordinary map selection", "Need the visible ordinary map-selection control."),
    "MapSelection": ("Inspect the ordinary map choices", "Need visible Cataclysm or positive evidence it is unavailable."),
    "VipSelection": ("Inspect VIP map choices", "Need the VIP Cataclysm entry and positive ordinary-menu absence."),
    "ModeAndModifiers": ("Verify match setup", "Need Cataclysm, Solo Fallen, 2×, the exact loadout and the five approved modifier states."),
    "Loading": ("Observe match loading", "Need Match Ready or confirmed In Match after loading."),
    "MatchReady": ("Verify camera and match commencement", "Need an aligned camera and confirmed match start."),
    "InMatch": ("Evaluate Teehee construction", "Waiting for verified match setup, camera and slot evidence."),
    "Results": ("Verify outcome and Play Again", "Need a readable victory or defeat, reward and Play Again control."),
    "Reconnecting": ("Wait for a fresh TDS join", "Need a recognized lobby or loading transition after disconnect."),
}
CONTROLS = frozenset(("open_maps", "cataclysm", "vip", "vip_cataclysm", "start", "play_again"))
FIELDS = frozenset(("map", "mode", "speed", "loadout", "modifiers", "excluded_modifiers",
                    "ordinary_cataclysm", "result", "reward"))


def load_decoders(folder):
    paths = sorted(folder.glob("*/calibration.json"))
    if len(paths) > 40:
        raise ValueError("Use up to 40 lifecycle template bundles.")
    decoders = [load_decoder(path) for path in paths]

    def observe(frame):
        results = [obs for decode in decoders if (obs := decode(frame)) is not None and obs.state is not None]
        # Ambiguous screen templates withhold the entire observation.
        return results[0] if len(results) == 1 else None

    return observe if decoders else None


def load_decoder(path):
    """Load user-reviewed screen templates without any dispatch or input bindings."""
    data = read_json(path)
    binding = Binding.load(path)
    if binding.viewport != SUPPORTED or binding.controls or binding.tower_transactions:
        raise ValueError("Lifecycle templates need the supported viewport and no input bindings.")
    known = {item.name for item in binding.templates}
    spec = data.get("lifecycle")
    if not isinstance(spec, dict):
        raise ValueError("The calibration needs lifecycle declarations.")
    states = spec.get("states")
    fields, buttons = spec.get("fields", {}), spec.get("buttons", {})
    if not isinstance(states, dict) or not states or states.keys()-TRANSITIONS.keys():
        raise ValueError("Unknown lifecycle screen name.")

    def regions(names, minimum=1):
        if (not isinstance(names, list) or len(names) < minimum
                or any(not isinstance(name, str) or name not in known for name in names)
                or len(set(names)) != len(names)):
            raise ValueError("Declare distinct existing templates for each lifecycle recognition.")
        return names

    for names in states.values():
        regions(names, 2)
    if (not isinstance(fields, dict) or not isinstance(buttons, dict)
            or fields.keys()-states.keys() or buttons.keys()-states.keys()):
        raise ValueError("Lifecycle fields and controls must belong to a declared screen.")
    typed = {}
    for state, items in fields.items():
        if not isinstance(items, dict) or items.keys()-FIELDS:
            raise ValueError("Unknown lifecycle field.")
        typed[state] = {}
        for field, variants in items.items():
            if not isinstance(variants, list) or not variants:
                raise ValueError("Lifecycle fields need known value alternatives.")
            choices = {}
            for variant in variants:
                value, evidence = variant["value"], regions(variant["templates"])
                if field in ("loadout", "modifiers", "excluded_modifiers"):
                    if not isinstance(value, list) or not all(isinstance(word, str) and word for word in value) or len(value) != len(set(value)):
                        raise ValueError("Expected a unique list of visible names.")
                    value = tuple(value)
                elif field in ("speed", "reward"):
                    if type(value) is not int or value < 0:
                        raise ValueError("Expected an observed numeric value.")
                elif field == "ordinary_cataclysm":
                    if type(value) is not bool:
                        raise ValueError("Expected positive evidence for availability or absence.")
                elif not isinstance(value, str) or not value:
                    raise ValueError("Expected an observed screen label.")
                if value in choices:
                    raise ValueError("Repeated lifecycle field alternative.")
                choices[value] = evidence
            typed[state][field] = choices
    for items in buttons.values():
        if not isinstance(items, dict) or items.keys()-CONTROLS:
            raise ValueError("Unknown lifecycle control.")
        for names in items.values():
            regions(names)
    decoder = SemanticDecoder(states, typed, buttons)

    def observe(frame):
        evidence = binding.observe(frame, SUPPORTED, now=frame.timestamp)
        return decoder(frame, evidence) if evidence is not None else None

    return observe


@dataclass(frozen=True)
class LifecycleReport:
    state: str
    proposal: str
    evidence: str
    setup_verified: bool = False
    outcome: str | None = None
    reward: int | None = None


class Lifecycle:
    def __init__(self, setup, decode=None):
        self.setup, self.decode = setup, decode
        self.current = self.pending = self.last = None
        self.setup_verified = False
        self.setup_facts = {}
        self.ordinary_available = None
        self.result_recorded = False
        self.outcomes = {"Victory": 0, "Defeat": 0}

    def missing_client(self):
        self.current = self.pending = self.last = None
        self.setup_verified = False
        self.setup_facts.clear()
        self.ordinary_available = None
        self.result_recorded = False
        return LifecycleReport("Client unavailable", "Launch Roblox and join TDS",
                               "The previously verified Roblox window disappeared. Exit, crash and restart are not distinguished.")

    def suspend(self):
        self.pending = None
        self.setup_verified = False
        self.setup_facts.clear()
        self.ordinary_available = None

    def observe(self, frame):
        observation = self.decode(frame) if self.decode else None
        return self.step(observation)

    def step(self, obs):
        phase = obs.state if obs else None
        if phase not in SCREEN_ACTIONS:
            self.pending = None
            return LifecycleReport("Unknown", "Check Roblox and verify the TDS screen",
                                   "Need calibrated screen landmarks. HUD numbers alone do not verify match commencement.")
        if self.last == obs.frame.id:
            return LifecycleReport("Checking", "Observe another frame", "Repeated frame supplies no additional evidence.")
        self.last = obs.frame.id
        if self.pending != phase:
            self.pending = phase
            return LifecycleReport("Checking", f"Confirm {phase}", "Need two consecutive matching observations.")
        if self.current and phase != self.current and phase not in TRANSITIONS[self.current] and phase != "Reconnecting":
            return LifecycleReport("Unknown transition", f"Verify {phase}", f"Transition from {self.current} is unsupported.")
        previous, self.current = self.current, phase
        if phase in ("Lobby", "Reconnecting") or previous == "Results" and phase != previous:
            self.setup_verified = False
            self.setup_facts.clear()
            self.ordinary_available = None
            self.result_recorded = False
        action, evidence = SCREEN_ACTIONS[phase]
        if phase == "Lobby" and "open_maps" in obs.buttons:
            action, evidence = "Propose ordinary map selection", "Ordinary map control observed."
        elif phase == "MapSelection":
            self.ordinary_available = obs.get("ordinary_cataclysm")
            if self.ordinary_available is True and "cataclysm" in obs.buttons:
                action, evidence = "Propose Cataclysm from the ordinary list", "Cataclysm entry observed."
            elif self.ordinary_available is False and "vip" in obs.buttons:
                action, evidence = "Propose VIP fallback", "Ordinary Cataclysm positively unavailable and VIP control observed."
        elif phase == "VipSelection" and self.ordinary_available is False and "vip_cataclysm" in obs.buttons:
            action, evidence = "Propose Cataclysm through VIP", "Ordinary absence and the VIP entry are both verified."
        elif phase == "ModeAndModifiers":
            self.setup_verified, action, evidence = self.verify_setup(obs)
        elif phase == "Results":
            outcome = obs.get("result")
            if outcome in self.outcomes:
                reward = obs.get("reward")
                reward = reward if type(reward) is int and reward >= 0 else None
                if not self.result_recorded:
                    self.outcomes[outcome] += 1
                    self.result_recorded = True
                if "play_again" in obs.buttons:
                    action = "Propose Play Again"
                return LifecycleReport(phase, action, f"{outcome} observed. Reward {reward if reward is not None else 'unknown'}.",
                                       outcome=outcome, reward=reward)
        return LifecycleReport(phase, action, evidence, self.setup_verified and phase in ("MatchReady", "InMatch"))

    def verify_setup(self, obs):
        approved = self.setup["modifiers"]
        for key in ("map", "mode", "speed", "loadout", "modifiers", "excluded_modifiers"):
            value = obs.get(key)
            if value is not None:
                self.setup_facts[key] = value
        observed = self.setup_facts.get
        checks = {
            "map": observed("map") == self.setup["map"],
            "Fallen mode": observed("mode") == self.setup["mode"],
            "2× speed": observed("speed") == self.setup["speed"],
            "loadout": isinstance(observed("loadout"), (list, tuple)) and set(observed("loadout")) == set(self.setup["loadout"]),
            "five approved modifiers": len(approved) == 5 and isinstance(observed("modifiers"), (list, tuple))
                                        and set(observed("modifiers")) == set(approved),
            "excluded modifier": isinstance(observed("excluded_modifiers"), (list, tuple))
                                 and set(self.setup["excluded_modifiers"]) <= set(observed("excluded_modifiers")),
        }
        for item, action in (("map", "Confirm Cataclysm"), ("loadout", "Verify the five equipped towers"),
                             ("Fallen mode", "Verify vote for Solo Fallen"),
                             ("five approved modifiers", "Verify the five guide modifiers"),
                             ("excluded modifier", "Verify excluded modifier"), ("2× speed", "Verify 2× speed")):
            if not checks[item]:
                return False, action, "Waiting for verified " + item + "."
        return True, "Propose starting the verified match" if "start" in obs.buttons else "Observe match start", "All setup settings match."
