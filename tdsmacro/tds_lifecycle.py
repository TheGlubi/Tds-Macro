"""Passive TDS lifecycle with debounced, evidence-gated observations."""
from dataclasses import dataclass, replace

from .calibration import Binding, SemanticDecoder
from .operator import SUPPORTED
from .profile import read_json
from .camera_initialization import CAMERA_CONTROLS, CAMERA_STAGES
from .visual import Observation


# Player availability is supplied separately from screen recognition.
TRANSITIONS = {
    "ClientReady": {"Joining", "Lobby"},
    "Lobby": {"Joining", "MapSelection", "VipSelection", "ModeAndModifiers", "Loading"},
    "Joining": {"Lobby", "Loading"},
    "MapSelection": {"Lobby", "VipSelection", "ModeAndModifiers", "Loading"},
    "VipSelection": {"Lobby", "MapSelection", "ModeAndModifiers", "Loading"},
    "ModeAndModifiers": {"Lobby", "MapSelection", "Loading", "MatchReady", "InMatch"},
    "Loading": {"Lobby", "MatchReady", "InMatch"},
    "MatchReady": {"Loading", "InMatch", "Lobby"},
    "InMatch": {"Results", "Lobby", "Reconnecting"},
    "Results": {"Lobby", "Loading", "MatchReady", "InMatch"},
    "Reconnecting": {"ClientReady", "Joining", "Lobby", "Loading"},
}
SCREEN_ACTIONS = {
    "ClientReady": ("Verify the TDS entry point", "Need a verified TDS join control in the Roblox client."),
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
CONTROLS = frozenset(("join_tds", "open_maps", "cataclysm", "vip", "vip_cataclysm", "start", "ready",
                      "select_solo", "vote_fallen", "configure_modifiers", "set_speed_2", "play_again",
                      "rejoin", "disable_excluded_modifier")) | CAMERA_CONTROLS
MODIFIER_FIELDS = tuple(f"modifier_{index}" for index in range(1, 6))
CONTROLS |= frozenset(MODIFIER_FIELDS)
FIELDS = frozenset(("map", "mode", "solo", "difficulty", "speed", "loadout", "modifiers", "excluded_modifiers",
                    "ordinary_cataclysm", "result", "reward", "camera_stage", "modifier_count",
                    "excluded_modifier_enabled")) | frozenset(MODIFIER_FIELDS)
FLAGS = frozenset(("ordinary_cataclysm", "solo", "excluded_modifier_enabled", *MODIFIER_FIELDS))


def load_decoders(folder):
    paths = sorted(folder.glob("*/calibration.json"))
    if len(paths) > 40:
        raise ValueError("Use up to 40 lifecycle template bundles.")
    decoders = [load_decoder(path) for path in paths]

    def observe(frame):
        results = [obs for decode in decoders if (obs := decode(frame)) is not None and obs.state is not None]
        if not results:
            return None
        if len({obs.state for obs in results}) != 1:
            return Observation(frame, {}, frozenset())
        readings, conflicts = {}, set()
        for obs in results:
            for key, value in obs.readings.items():
                if value.value is None:
                    readings.setdefault(key, value)
                    continue
                if key in readings and readings[key].value is not None and readings[key].value != value.value:
                    conflicts.add(key)
                readings[key] = value
        return Observation(frame, {key: replace(value, value=None, quality=0) if key in conflicts else value
                                   for key, value in readings.items()},
                           frozenset().union(*(obs.buttons for obs in results)))

    return observe if decoders else None


def approved_modifier_names(path, setup):
    data = read_json(path)
    references = setup["modifier_references"]
    if not isinstance(data, dict) or set(data) != set(references):
        raise ValueError("Provide the five reviewed guide-icon names, keyed by their profile descriptions.")
    names = [data[key] for key in references]
    if (any(not isinstance(name, str) or not name or name != name.strip() for name in names)
            or len(set(names)) != 5 or set(names) & set(setup["excluded_modifiers"])):
        raise ValueError("The five modifier names must be distinct and exclude Limitation Makes Creativity.")
    return names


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
                elif field in ("speed", "reward", "modifier_count"):
                    if type(value) is not int or value < 0:
                        raise ValueError("Expected an observed numeric value.")
                elif field in FLAGS:
                    if type(value) is not bool:
                        raise ValueError("Expected positive evidence for availability or absence.")
                elif not isinstance(value, str) or not value:
                    raise ValueError("Expected an observed screen label.")
                if field == "camera_stage" and value not in CAMERA_STAGES:
                    raise ValueError("Unknown camera initialization stage.")
                if field == "result" and value not in ("Victory", "Defeat"):
                    raise ValueError("A result template needs Victory or Defeat.")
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
    command: str | None = None
    observation: Observation | None = None


class Lifecycle:
    def __init__(self, setup, decode=None):
        self.setup, self.decode = setup, decode
        self.current = self.pending = self.last = self.previous_observation = None
        self.entered_at = None
        self.setup_verified = False
        self.setup_facts = {}
        self.ordinary_available = None
        self.outcome = None
        self.outcomes = {"Victory": 0, "Defeat": 0}

    def missing_client(self):
        self.current = self.last = self.entered_at = self.outcome = None
        self.suspend()
        return LifecycleReport("Client unavailable", "Launch Roblox and join TDS",
                               "No supported Roblox Player window is visible. Launch remains a passive proposal.",
                               command="launch_roblox")

    def suspend(self):
        self.pending = self.previous_observation = None
        self.setup_verified = False
        self.setup_facts.clear()
        self.ordinary_available = None

    def recognize(self, frame):
        from .tds_ready import read_ready
        observation = self.decode(frame) if self.decode else None
        return read_ready(frame) if observation is None else observation

    def observe(self, frame):
        return self.step(self.recognize(frame))

    def step(self, obs):
        phase = obs.state if obs else None
        if phase not in SCREEN_ACTIONS:
            self.pending = self.previous_observation = None
            return LifecycleReport("Unknown", "Check Roblox and verify the TDS screen",
                                   "Need calibrated screen landmarks. HUD numbers alone do not verify match commencement.")
        if self.last is not None and obs.frame.id <= self.last:
            return LifecycleReport("Checking", "Observe another frame", "Repeated frame supplies no additional evidence.")
        self.last = obs.frame.id
        prior = self.previous_observation
        self.previous_observation = obs
        if self.pending != phase:
            self.pending = phase
            return LifecycleReport("Checking", f"Confirm {phase}", "Need two consecutive matching observations.")
        if self.current and phase != self.current and phase not in TRANSITIONS[self.current] and phase != "Reconnecting":
            return LifecycleReport("Unknown transition", f"Verify {phase}", f"Transition from {self.current} is unsupported.")
        obs = Observation(obs.frame, {key: value if prior and prior.get(key) == value.value else
                                     replace(value, value=None, quality=0) for key, value in obs.readings.items()},
                          obs.buttons & prior.buttons if prior else frozenset())
        previous, self.current = self.current, phase
        if phase != previous:
            self.entered_at = obs.frame.timestamp
        if (phase in ("Lobby", "ClientReady", "Reconnecting") or previous == "Results" and phase != previous
                or previous == "ModeAndModifiers" and phase == "MapSelection"):
            self.setup_verified = False
            self.setup_facts.clear()
            self.ordinary_available = None
            self.outcome = None
        action, evidence = SCREEN_ACTIONS[phase]
        command = None
        if phase == "ClientReady" and "join_tds" in obs.buttons:
            action, evidence, command = "Propose joining TDS", "The verified TDS entry control is visible.", "join_tds"
        elif phase == "Lobby" and "open_maps" in obs.buttons:
            action, evidence = "Propose ordinary map selection", "Ordinary map control observed."
            command = "open_maps"
        elif phase == "MapSelection":
            self.ordinary_available = obs.get("ordinary_cataclysm")
            if self.ordinary_available is True and "cataclysm" in obs.buttons:
                action, evidence = "Propose Cataclysm from the ordinary list", "Cataclysm entry observed."
                command = "cataclysm"
            elif self.ordinary_available is False and "vip" in obs.buttons:
                action, evidence = "Propose VIP fallback", "Ordinary Cataclysm positively unavailable and VIP control observed."
                command = "vip"
        elif phase == "VipSelection" and self.ordinary_available is False and "vip_cataclysm" in obs.buttons:
            action, evidence = "Propose Cataclysm through VIP", "Ordinary absence and the VIP entry are both verified."
            command = "vip_cataclysm"
        elif phase == "ModeAndModifiers":
            self.setup_verified, action, evidence, command = self.verify_setup(obs)
        elif phase in ("MatchReady", "InMatch"):
            self.setup_verified, setup_action, setup_evidence, setup_command = self.verify_setup(obs)
            if not self.setup_verified:
                evidence = setup_evidence
                if setup_command is not None:
                    action, command = setup_action, setup_command
        elif phase == "Loading" and obs.frame.timestamp - self.entered_at >= 45:
            action = "Inspect prolonged loading"
            evidence = "Loading persisted for at least 45 seconds. A recovery proposal needs positive disconnect or window loss evidence."
        elif phase == "Reconnecting" and "rejoin" in obs.buttons:
            action, evidence, command = "Propose rejoining TDS", "The disconnect and rejoin control are verified.", "rejoin"
        elif phase == "Results":
            outcome = obs.get("result")
            if outcome in self.outcomes:
                reward = obs.get("reward")
                reward = reward if type(reward) is int and reward >= 0 else None
                if self.outcome is None:
                    self.outcomes[outcome] += 1
                    self.outcome = outcome
                if self.outcome != outcome:
                    return LifecycleReport(phase, "Wait for consistent results", "The result conflicts with the recorded match outcome.")
                if "play_again" in obs.buttons:
                    action = "Propose Play Again"
                    command = "play_again"
                return LifecycleReport(phase, action, f"{outcome} observed. Reward {reward if reward is not None else 'unknown'}.",
                                       outcome=outcome, reward=reward, command=command, observation=obs)
        return LifecycleReport(phase, action, evidence, self.setup_verified and phase in ("MatchReady", "InMatch"),
                               command=command, observation=obs)

    def verify_setup(self, obs):
        approved = self.setup["modifiers"]
        for key in ("map", "mode", "solo", "difficulty", "speed", "loadout", "modifiers", "excluded_modifiers",
                    "excluded_modifier_enabled", "modifier_count", *MODIFIER_FIELDS):
            value = obs.get(key)
            if value is not None:
                self.setup_facts[key] = value
            elif key in obs.readings:
                self.setup_facts.pop(key, None)
        observed = self.setup_facts.get
        modifiers = observed("modifiers")
        selected_flags = [observed(key) for key in MODIFIER_FIELDS]
        intended = (isinstance(modifiers, (list, tuple)) and set(modifiers) == set(approved)
                    or modifiers is None and observed("modifier_count") == 5 and all(flag is True for flag in selected_flags))
        excluded = observed("excluded_modifiers")
        excluded_flag = observed("excluded_modifier_enabled")
        checks = {
            "map": observed("map") == self.setup["map"],
            "Solo mode": observed("solo") is True or observed("solo") is None and observed("mode") == self.setup["mode"],
            "Fallen vote": observed("difficulty") == "Fallen" or observed("difficulty") is None and observed("mode") == self.setup["mode"],
            "2× speed": observed("speed") == self.setup["speed"],
            "loadout": isinstance(observed("loadout"), (list, tuple)) and set(observed("loadout")) == set(self.setup["loadout"]),
            "five approved modifiers": len(approved) == 5 and intended and False not in selected_flags,
            "excluded modifier": excluded_flag is False or excluded_flag is None and isinstance(excluded, (list, tuple))
                                 and set(self.setup["excluded_modifiers"]) <= set(excluded),
        }
        for item, action, command in (("map", "Confirm Cataclysm", None), ("loadout", "Verify the five equipped towers", None),
                                     ("Solo mode", "Select Solo mode", "select_solo"),
                                     ("Fallen vote", "Vote for Fallen", "vote_fallen"),
                                     ("five approved modifiers", "Configure the five guide modifiers", "configure_modifiers"),
                                     ("excluded modifier", "Verify excluded modifier", None),
                                     ("2× speed", "Set 2× speed", "set_speed_2")):
            if not checks[item]:
                evidence = f"Waiting for verified {item}."
                if item == "five approved modifiers" and len(approved) != 5:
                    return False, action, "The five approved modifier names still need review.", None
                if item == "five approved modifiers":
                    for key, name in zip(MODIFIER_FIELDS, approved, strict=True):
                        if observed(key) is False and key in obs.buttons:
                            return False, f"Select {name}", "Modifier row and unselected appearance observed.", key
                if item == "excluded modifier" and excluded_flag is True and "disable_excluded_modifier" in obs.buttons:
                    return False, "Deselect Limitation Makes Creativity", "Excluded modifier is visibly selected.", "disable_excluded_modifier"
                return False, action, evidence, command if command in obs.buttons else None
        start = "start" in obs.buttons
        return True, "Propose starting the verified match" if start else "Observe match start", "All setup settings match.", "start" if start else None
