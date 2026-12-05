"""Pixel-driven reconciliation, scheduling, and safe match lifetime."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import threading
import time
from uuid import uuid4

from .mock import COSTS
from .profile import validate
from .visual import CONTROLS, POSITIONS, center, recognize


ROUTES = {
    "Lobby": ("primary", "SoloNavigation"), "SoloNavigation": ("primary", "MapSelection"),
    "VIPMapSelection": ("primary", "ModeAndModifiers"),
    "ModeAndModifiers": ("primary", "Loading"),
    "CameraAlignment": ("primary", "MatchReady"), "MatchReady": ("primary", "InMatch"),
    "Results": ("primary", "Lobby"), "Reconnecting": ("primary", "Lobby"),
    "LeavingUnmanagedMatch": ("primary", "Lobby"),
}
TRANSITIONS = {
    "Lobby": {"SoloNavigation"},
    "SoloNavigation": {"MapSelection"},
    "MapSelection": {"ModeAndModifiers", "VIPMapSelection"},
    "VIPMapSelection": {"ModeAndModifiers"},
    "ModeAndModifiers": {"Loading"},
    "Loading": {"CameraAlignment"},
    "CameraAlignment": {"MatchReady"},
    "MatchReady": {"InMatch"},
    "InMatch": {"Results", "Reconnecting", "LeavingUnmanagedMatch"},
    "Results": {"Lobby"},
    "Reconnecting": {"Lobby"},
    "LeavingUnmanagedMatch": {"Lobby"},
}
EXPECTED_SETUP = {
    "map": "Mock Ridge", "mode": "Solo", "speed": 2,
    "loadout": ["Mock set"], "modifiers": ["Mock set"], "calibration": "mock-v1",
}


def predicate(condition, field):
    """True, false and unknown stay distinct through boolean groups."""
    if not condition:
        return True
    for group in ("all", "any"):
        if group in condition:
            values = [predicate(child, field) for child in condition[group]]
            decision = group == "any"
            if any(value is decision for value in values):
                return decision
            return None if None in values else not decision
    name, op, expected = condition["field"], condition["op"], condition["value"]
    result = field(name)
    if result is None:
        return None
    if name == "completed":
        return expected in result
    if op == "eq":
        return result == expected
    if op == "in":
        return result in expected
    if type(result) is int:
        return result >= expected if op == "ge" else result <= expected
    return False


@dataclass
class Pending:
    name: str
    deadline: float
    frame_id: int
    verify: object
    commit: object
    wave: int | None = None
    wave_scoped: bool = False
    retryable: bool = False


class Engine:
    def __init__(self, profile, arbiter, journal, *, repeat=True, clock=time.monotonic):
        errors = validate(profile, executable=True, calibration="mock-v1")
        config = profile.get("setup", {})
        if any(config.get(key) != value for key, value in EXPECTED_SETUP.items()):
            errors.append("This profile does not match the mock map, loadout, modifiers, speed or calibration.")
        if any(tower.get("placement") not in POSITIONS for tower in profile.get("towers", {}).values()):
            errors.append("Tower points must refer to positions A–D for the mock calibration.")
        if errors:
            raise ValueError("\n".join(errors))
        self.profile = deepcopy(profile)
        self.version = f"{profile['id']}@{profile['revision']}"
        self.arbiter, self.journal, self.repeat, self.clock = arbiter, journal, repeat, clock
        self.session = uuid4().hex[:16]
        self.started = clock()
        self.state = "Preconditions"
        self.note = "Waiting for fresh screenshots."
        self.last = None
        self.candidate = None
        self.current = None
        self.state_since = self.started
        self.unknown_since = None
        self.last_frame = -1
        self.match_time = None
        self.reconnects = 0
        self.retry_at = 0
        self.input_blocked_since = None
        self.generation = 0
        self.wins = self.losses = self.interrupted = self.coins = self.rewards = 0
        self.done = False
        self.reset_match()

    def reset_match(self):
        self.pending = None
        self.match_time = None
        self.completed = set()
        self.skipped_actions = set()
        self.rule_after = {}
        self.rotation_after = {}
        self.rotation_used = {}
        self.skip_waves = set()
        self.consumables = {}
        self.field_wait = {}
        self.manage_match = False

    def record(self, name, state, observation=None, **details):
        if observation:
            details.update(frame=observation.frame.id, captured=observation.frame.timestamp,
                           wave=observation.get("wave"))
        self.journal.event(self.session, self.generation, self.version, name, state, details)

    def stop(self, note, reason="Stopped", observation=None):
        if self.done:
            return
        self.arbiter.stop()
        self.done = True
        self.state, self.note = reason, note
        if self.pending:
            self.record(self.pending.name, "uncertain", observation, reason=note)
            self.pending = None
        if self.match_time is not None:
            self.result("Interrupted", None, observation, note)
        self.record("session", reason, observation, reason=note)

    def result(self, outcome, reward, observation, reason=""):
        if self.match_time is None:
            return
        evidence = self.journal.save_evidence(self.session, self.generation, observation.frame) if observation else None
        self.journal.match(self.session, self.generation, self.version, outcome,
                           self.clock()-self.match_time, reward, {"reason": reason, "image": evidence})
        self.wins += outcome == "Victory"
        self.losses += outcome == "Defeat"
        self.interrupted += outcome == "Interrupted"
        if reward is not None:
            self.coins += reward
            self.rewards += 1
        self.match_time = None

    def accept_state(self, observation, now):
        state = observation.state
        if state is None:
            self.candidate = None
            self.unknown_since = now if self.unknown_since is None else self.unknown_since
            self.note = "Screen unknown. Waiting without input."
            if now-self.unknown_since >= 1.0:
                self.stop("No recognized screen after the transition grace period.", "BlockedUnknown", observation)
            return False
        self.unknown_since = None
        if self.candidate != state:
            self.candidate = state
            return False
        if state != self.current:
            if self.current and state not in TRANSITIONS.get(self.current, set()):
                self.stop(f"Unexpected screen transition from {self.current} to {state}.", "Faulted", observation)
                return False
            previous = self.current
            self.current, self.state_since = state, now
            if previous == "InMatch" and state != "InMatch" and self.pending:
                self.record(self.pending.name, "uncertain", observation, reason="Match screen ended before confirmation")
                self.pending = None
            self.record("screen", state, observation)
            if state == "Reconnecting":
                self.reconnects += 1
                self.retry_at = now + min(15, .5 * 2**min(5, self.reconnects-1))
                self.result("Interrupted", None, observation, "Recognized disconnect")
                if self.pending:
                    self.record(self.pending.name, "uncertain", observation, reason="Disconnected")
                    self.pending = None
            elif state == "InMatch" and self.manage_match:
                self.generation += 1
                self.arbiter.generation = self.generation
                self.match_time = now
            elif state == "Lobby":
                pending = self.pending
                self.reset_match()
                self.pending = pending
        self.state = state
        return True

    def step(self, observation):
        if self.done:
            return
        now = self.clock()
        if self.arbiter.stopped.is_set():
            self.stop("Stopped by the user.", observation=observation)
            return
        if self.arbiter.paused.is_set():
            self.input_blocked_since = None
            self.unknown_since = None
            self.state, self.note = "Paused", "Resume will recheck the current screen and prerequisites."
            return
        if observation.frame.id <= self.last_frame:
            return
        self.last_frame = observation.frame.id
        self.last = observation
        if not self.accept_state(observation, now):
            return
        if self.pending:
            task = self.pending
            if observation.frame.id > task.frame_id and task.verify(observation):
                self.pending = None
                self.record(task.name, "confirmed", observation)
                task.commit()
            elif task.wave_scoped and observation.get("wave") not in (None, task.wave):
                self.record(task.name, "uncertain", observation, reason="Wave changed after request")
                self.pending = None
            elif now >= task.deadline:
                self.record(task.name, "uncertain", observation, reason="Confirmation timed out")
                self.pending = None
                if task.retryable and observation.state == "Reconnecting":
                    self.reconnects += 1
                    self.retry_at = now + min(15, .5 * 2**min(5, self.reconnects-1))
                else:
                    self.stop(f"Could not verify {task.name}. Inspect the screen before restarting.", "Faulted", observation)
            return
        if observation.state == "InMatch" and self.manage_match:
            self.schedule(observation, now)
        elif observation.state == "InMatch":
            self.flow(observation, now, "leave", "LeavingUnmanagedMatch")
        else:
            self.route(observation, now)

    def submit(self, observation, name, point, check, commit=lambda: None, *,
               seconds=2, wave_scoped=False, retryable=False):
        if self.arbiter.cancelled():
            return False
        if self.input_blocked_since is None:
            self.record(name, "planned", observation, point=point)
        if not self.arbiter.send(self.generation, observation.frame, point):
            if self.arbiter.cancelled():
                self.record(name, "cancelled", observation, point=point)
                return False
            self.note = "Input withheld. Bring the offline range to the foreground."
            if self.input_blocked_since is None:
                self.input_blocked_since = self.clock()
                self.record(name, "withheld", observation, point=point, reason="Window, focus or frame check failed")
            elif self.clock()-self.input_blocked_since > 3:
                self.stop("Offline range focus or geometry could not be verified.", "Faulted", observation)
            return False
        self.input_blocked_since = None
        self.pending = Pending(name, self.clock()+seconds, observation.frame.id, check, commit,
                               observation.get("wave"), wave_scoped, retryable)
        self.record(name, "sent", observation, point=point)
        self.note = f"Verifying {name}."
        return True

    def flow(self, obs, now, button, next_state, *, observed=None, finish=lambda: None):
        if button in obs.buttons:
            check = observed or (lambda fresh: fresh.state == next_state or
                                 (next_state == "Loading" and fresh.state == "CameraAlignment"))
            self.submit(obs, f"{obs.state} → {next_state}", center(CONTROLS[button]), check,
                        finish, seconds=2.5, retryable=obs.state == "Reconnecting")
        elif now-self.state_since >= 3:
            self.stop(f"Expected control unavailable on {obs.state}.", "Faulted", obs)
        else:
            self.note = f"Waiting for a verified control on {obs.state}."

    def route(self, obs, now):
        state = obs.state
        if state == "Loading":
            self.note = "Waiting for the loading screen to clear."
            if now-self.state_since > 10:
                self.stop("Loading did not complete.", "Faulted", obs)
            return
        if state == "Results":
            outcome = obs.get("result")
            if not outcome:
                if now-self.state_since > 2:
                    self.stop("Could not read the match result.", "Faulted", obs)
                return
            reward = obs.get("reward")
            self.result(outcome, reward, obs)
            if not self.repeat:
                self.stop(f"{outcome}. Match complete.", observation=obs)
                return
        if state == "Reconnecting" and now < self.retry_at:
            self.note = f"Reconnect {self.reconnects} in {self.retry_at-now:.1f} s."
            return
        if state == "MapSelection":
            button, dest = ("primary", "ModeAndModifiers") if "primary" in obs.buttons else ("alternate", "VIPMapSelection")
        else:
            button, dest = ROUTES[state]
        if state == "ModeAndModifiers":
            expected = {"map": "Mock Ridge", "mode": "Solo", "speed": 2,
                        "modifiers": "Mock set", "loadout": "Mock set"}
            mismatches = [key for key,value in expected.items() if obs.get(key) != value]
            if mismatches:
                self.stop(f"Setup mismatch in {', '.join(mismatches)}.", "Faulted", obs)
                return
        if state == "MatchReady":
            if self.previous_aligned():
                self.manage_match = True
            else:
                self.stop("No verified camera alignment in this session.", "Faulted", obs)
                return
        self.flow(obs, now, button, dest, finish=self.aligned if state == "CameraAlignment" else lambda: None)

    def aligned(self):
        self.aligned_generation = self.generation

    def previous_aligned(self):
        return getattr(self, "aligned_generation", None) == self.generation

    def schedule(self, obs, now):
        wave = obs.get("wave")
        if wave is None:
            self.required_unknown("wave", now, obs)
            return
        self.field_wait.pop("wave", None)
        for item in sorted(self.profile["rules"], key=lambda rule:
                           (-rule["priority"], self.rotation_used.get(rule["id"], -1))):
            if self.evaluate(item, obs, now, recurring=True):
                return
        for item in self.profile["actions"]:
            if item["id"] not in self.completed and item["id"] not in self.skipped_actions:
                self.evaluate(item, obs, now)
                return
        self.note = "Build complete. Observing waves and recurring rules."

    def required_unknown(self, label, now, obs):
        self.note = f"Waiting for required evidence for {label}."
        if now - self.field_wait.setdefault(label, now) > 2.5:
            self.stop(f"Required evidence remained unreadable for {label}.", "Faulted", obs)

    def value_for(self, observation, task, name):
        if name == "completed":
            return self.completed
        if name in ("call_ready", "caravan_ready", "dj_ready"):
            tower = self.profile["towers"].get(task.get("target"), {})
            key = f"{name}_{tower.get('placement')}"
            if key in observation.readings:
                return observation.get(key)
        return observation.get(name)

    def evaluate(self, task, obs, now, recurring=False):
        name, kind, target = task["id"], task["kind"], task.get("target")
        params = task["params"]
        rotation = task.get("rotation")
        lookup = lambda key: self.value_for(obs, task, key)
        wave = obs.get("wave")
        if not task.get("earliest", 1) <= wave <= task.get("latest", 40):
            if not recurring and wave > task.get("latest", 40):
                if task["late"] == "skip":
                    self.skipped_actions.add(name)
                    self.record(name, "skipped", obs, reason="Wave window expired")
                else:
                    self.stop(f"Wave window expired for {name}.", "Faulted", obs)
                return True
            if not recurring:
                self.note = f"{name} waits for wave {task.get('earliest', 1)}."
            return False
        if (not set(task.get("after", ())) <= self.completed or self.rule_after.get(name, 0) > now
                or self.rotation_after.get(rotation, 0) > now):
            return False
        # A skipped action must not satisfy a dependent action.
        when = predicate(task["when"], lookup)
        if kind == "skip" and wave in self.skip_waves:
            if not recurring:
                self.skipped_actions.add(name)
            return False
        if kind == "skip" and when is None:
            self.skip_waves.add(wave)
            self.record(name, "skipped", obs, reason="Optional skip evidence unreadable")
            if not recurring:
                self.skipped_actions.add(name)
            return False
        if when is not True:
            if when is None and not recurring:
                self.required_unknown(name, now, obs)
            elif not recurring:
                self.field_wait.pop(name, None)
                self.note = f"Waiting for the prerequisites of {name}."
            return False

        def commit():
            if recurring:
                current = self.clock()
                self.rule_after[name] = current + task["cooldown_ms"]/1000
                if rotation:
                    self.rotation_used[name] = current
                    self.rotation_after[rotation] = current + task["spacing_ms"]/1000
            else:
                self.completed.add(name)
            if kind == "consumable":
                self.consumables[target] = self.consumables.get(target, 0)+1

        return self.action(task, obs, commit, recurring)

    def action(self, task, obs, commit, recurring):
        name, kind, target = task["id"], task["kind"], task.get("target")
        params = task["params"]
        slot = self.profile["towers"].get(target, {}).get("placement")
        level = obs.get(f"tower_{slot}")
        selected = obs.get("selected")
        value = params.get("value")
        button, point = None, None
        mandatory = lambda fresh: True
        follow = commit

        def exact_state(key, expected):
            return lambda fresh: fresh.get(key) == expected

        if kind in ("place", "upgrade", "select", "sell", "targeting") and level is None:
            self.required_unknown(f"{name} tower", self.clock(), obs)
            return False
        self.field_wait.pop(f"{name} tower", None)
        if kind == "place":
            point, mandatory = center(POSITIONS[slot]), lambda fresh: (fresh.get(f"tower_{slot}") or 0) >= 1
            if level and selected != slot and predicate(task["verify"], lambda key: obs.get(key)) is not True:
                return self.select(slot, obs, name)
            if level == 0 and not self.affordable(obs, "place", name):
                return False
        elif kind in ("upgrade", "sell", "select", "targeting"):
            if kind == "sell" and level == 0:
                mandatory = exact_state(f"tower_{slot}", 0)
            elif level == 0:
                self.stop(f"Expected tower {target} is absent.", "Faulted", obs)
                return True
            elif kind == "upgrade" and level >= params["level"]:
                if not params.get("path") or (selected == slot and obs.get("path") == params["path"]):
                    mandatory = lambda fresh: (fresh.get(f"tower_{slot}") or 0) >= params["level"]
                elif selected != slot:
                    return self.select(slot, obs, name)
                else:
                    self.stop(f"Tower {target} has the wrong upgrade path.", "Faulted", obs)
                    return True
            elif selected != slot and kind != "select":
                return self.select(slot, obs, name)
            elif kind == "select":
                point, mandatory = center(POSITIONS[slot]), exact_state("selected", slot)
            elif kind == "upgrade":
                if not self.affordable(obs, "upgrade", name):
                    return False
                button = "upgrade"
                mandatory = lambda fresh: fresh.get("selected") == slot and (fresh.get(f"tower_{slot}") or 0) == level+1
                if level+1 < params["level"]:
                    follow = lambda: None
                    return self.send_action(task, obs, button, None, mandatory, follow, interim=True)
            elif kind == "sell":
                button, mandatory = "sell", exact_state(f"tower_{slot}", 0)
            else:
                button, mandatory = "targeting", exact_state("targeting", value)
        elif kind == "ability":
            button = params.get("ability")
            if button not in ("call", "caravan", "dj"):
                self.stop(f"Unsupported ability for {name}.", "Faulted", obs)
                return True
            effect = obs.get("effect")
            ready = f"{button}_ready"
            if not level or effect is None or self.value_for(obs, task, ready) is not True:
                return False
            if button == "caravan" and not self.affordable(obs, "caravan", name):
                return False
            if selected != slot:
                return self.select(slot, obs, name)
            mandatory = lambda fresh: (fresh.get("selected") == slot
                                       and fresh.get("effect") == (effect+1) % 100000
                                       and self.value_for(fresh, task, ready) is False)
        elif kind == "track":
            if not level:
                return False
            if selected != slot:
                return self.select(slot, obs, name)
            button, mandatory = "track", exact_state("track", value)
            modes = ("Green", "Red", "Purple")
            track = obs.get("track")
            if track and track != value and modes[(modes.index(track)+1) % 3] != value:
                next_track = modes[(modes.index(track)+1) % 3]
                return self.send_action(task, obs, button, None, exact_state("track", next_track),
                                        lambda: None, interim=True)
        elif kind == "skip":
            button, mandatory = "skip", exact_state("skipped", obs.get("wave"))
            if mandatory(obs):
                self.skip_waves.add(obs.get("wave"))
        elif kind == "camera":
            button, mandatory = "camera", exact_state("camera", value)
        elif kind == "auto_skip":
            button, mandatory = "auto_skip", exact_state("auto_skip", value)
        elif kind == "consumable":
            used = obs.get("used")
            if used is None or (obs.get("stock") or 0) == 0:
                return False
            if self.consumables.get(target, 0) >= self.profile["setup"]["consumables"][target]:
                self.stop(f"Consumable limit reached for {target}.", "Faulted", obs)
                return True
            button, mandatory = "consumable", exact_state("used", used+1)
        elif kind == "wait":
            mandatory = lambda fresh: True

        def verifier(fresh):
            return fresh.state == "InMatch" and mandatory(fresh) and predicate(task["verify"], lambda key:
                self.value_for(fresh, task, key)) is True

        if kind not in ("ability", "consumable") and verifier(obs):
            if not recurring:
                self.record(name, "confirmed", obs, reason="Desired state already verified")
            follow()
            return not recurring
        # For state-setting actions, never toggle away from an already matching state.
        if kind not in ("ability", "consumable", "wait") and mandatory(obs):
            self.required_unknown(f"{name} outcome", self.clock(), obs)
            return False
        if kind == "wait":
            self.note = f"Waiting to verify {name}."
            return False
        return self.send_action(task, obs, button, point, verifier, follow)

    def affordable(self, obs, key, name):
        cash = obs.get("cash")
        if cash is None:
            self.required_unknown(f"{name} cash", self.clock(), obs)
        elif cash < COSTS[key]:
            self.note = f"{name} waits for {COSTS[key]} cash."
            self.field_wait.pop(f"{name} cash", None)
        return cash is not None and cash >= COSTS[key]

    def select(self, slot, obs, name):
        return self.submit(obs, f"{name}: select {slot}", center(POSITIONS[slot]), lambda fresh: fresh.get("selected") == slot)

    def send_action(self, task, obs, button, point, verify, commit, interim=False):
        name, kind = task["id"], task["kind"]
        if point is None and button not in obs.buttons:
            self.required_unknown(f"{name} control", self.clock(), obs)
            return False
        point = point or center(CONTROLS[button])
        if self.submit(obs, name + (" (step)" if interim else ""), point, verify, commit,
                       seconds=task["timeout_ms"]/1000, wave_scoped=kind == "skip"):
            if kind == "skip":
                self.skip_waves.add(obs.get("wave"))
            return True
        return False


class Worker(threading.Thread):
    def __init__(self, engine, desktop):
        super().__init__(daemon=True, name="strategy-worker")
        self.engine = engine
        self.desktop = desktop
        self.edge_stop = threading.Event()
        self.hotkey = threading.Thread(target=self.watch_hotkey, daemon=True, name="emergency-stop")

    def watch_hotkey(self):
        from .desktop import Windows, X11
        import sys
        native = None
        try:
            native = Windows() if sys.platform == "win32" else X11()
            while not self.edge_stop.wait(.025):
                if native.hot_stop():
                    self.engine.arbiter.stop()
                    break
        finally:
            if native:
                native.close()

    def run(self):
        self.hotkey.start()
        try:
            while not self.engine.done:
                if self.engine.arbiter.stopped.is_set():
                    self.engine.stop("Stopped by the user.", observation=self.engine.last)
                    break
                frame = self.desktop.capture()
                if frame is None:
                    self.engine.stop("Offline range is closed.")
                    break
                self.engine.step(recognize(frame))
                self.engine.arbiter.stopped.wait(.07)
        except Exception as error:
            self.engine.stop(f"Capture or execution failed: {error}", "Faulted", self.engine.last)
        finally:
            self.edge_stop.set()
            self.hotkey.join(.3)
            self.desktop.close()
