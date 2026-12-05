"""Pixel-driven reconciliation, scheduling, and safe match lifetime."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import threading
import time
from uuid import uuid4

from .profile import validate
from .tower_evidence import selected_tower, tower_at, valid_level
from .visual import NumberRange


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
    if isinstance(result, NumberRange):
        if op == "in":
            matches = {value for value in expected if type(value) is int and result.lower <= value <= result.upper}
            return False if not matches else True if len(matches) == result.upper-result.lower+1 else None
        if type(expected) is not int:
            return False
        if op == "eq":
            return False if not result.lower <= expected <= result.upper else True if result.lower == result.upper else None
        if op == "ge":
            return True if result.lower >= expected else False if result.upper < expected else None
        return True if result.upper <= expected else False if result.lower > expected else None
    if op == "eq":
        return result == expected
    if op == "in":
        return result in expected
    if type(result) is int:
        return result >= expected if op == "ge" else result <= expected
    return False


def ordered_rules(profile, rotation_used):
    return sorted(profile["rules"], key=lambda rule: (-rule["priority"], rotation_used.get(rule["id"], -1)))


def next_construction(profile, completed, skipped):
    return next((task for task in profile["actions"] if task["id"] not in completed and task["id"] not in skipped), None)


def task_window(task, wave):
    if type(wave) is not int:
        return "unknown"
    if wave < task.get("earliest", 1):
        return "early"
    if wave > task.get("latest", 40):
        return "late"
    return "open"


def missing_dependencies(task, completed):
    return tuple(name for name in task.get("after", ()) if name not in completed)


def strategy_value(interface, profile, completed, observation, task, name):
    if name == "completed":
        return completed
    tower = profile["towers"].get(task.get("target"), {})
    placement = tower.get("placement")
    if name in ("tower_present", "tower_level", "tower_max"):
        evidence = tower_at(observation, placement)
        if name == "tower_present" and evidence.present is False:
            return False
        if not evidence.matches(interface.expected_tower_type(tower)):
            return None
        if name == "tower_present":
            return True
        if name == "tower_level":
            return evidence.level
        maximum = observation.get(f"max_level_{placement}")
        return evidence.level == maximum if valid_level(maximum) else None
    return interface.value(observation, placement, name)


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
    invalid: object = None


class Engine:
    def __init__(self, profile, arbiter, journal, *, interface, repeat=True, clock=time.monotonic):
        self.interface = interface
        arbiter.interface_allowed = interface.dispatch_allowed
        errors = validate(profile, executable=True, calibration=interface.calibration)
        if not errors:
            errors.extend(interface.setup_errors(profile))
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
        self.transaction = None
        self.skipped_actions = set()
        self.rule_after = {}
        self.rotation_after = {}
        self.rotation_used = {}
        self.skip_waves = set()
        self.consumables = {}
        self.field_wait = {}
        self.manage_match = False
        self.aligned_generation = None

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
        self.transaction = None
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
            if self.transaction:
                self.stop("Screen became unknown during a multi-step action.", "BlockedUnknown", observation)
                return False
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
            expected = self.pending and self.pending.verify(observation)
            shortcut = expected and any(source == self.current and state in destinations
                                        for (source, _), destinations in self.interface.shortcuts.items())
            transitions = self.interface.transitions
            reconnect = state == "Reconnecting" and state in self.interface.routes and self.current in transitions
            if self.current and state not in transitions.get(self.current, set()) and not (shortcut or reconnect):
                self.stop(f"Unexpected screen transition from {self.current} to {state}.", "Faulted", observation)
                return False
            previous = self.current
            if previous == "InMatch":
                self.transaction = None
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
            reason = self.arbiter.failure
            self.stop(reason or "Stopped by the user.", "Faulted" if reason else "Stopped", observation)
            return
        if self.arbiter.paused.is_set():
            self.input_blocked_since = None
            self.unknown_since = None
            self.candidate = None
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
            if task.invalid and task.invalid(observation):
                self.stop(f"Contradictory evidence during {task.name}.", "Faulted", observation)
            elif observation.frame.id > task.frame_id and task.verify(observation):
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
               seconds=2, wave_scoped=False, retryable=False, move=False, invalid=None):
        if self.arbiter.cancelled():
            return False
        if self.input_blocked_since is None:
            self.record(name, "planned", observation, point=point)
        if not self.arbiter.send(self.generation, observation.frame, point, move=move):
            if self.arbiter.cancelled():
                self.record(name, "cancelled", observation, point=point)
                return False
            self.note = "Input withheld. Bring the target window to the foreground."
            if self.input_blocked_since is None:
                self.input_blocked_since = self.clock()
                self.record(name, "withheld", observation, point=point, reason="Window, focus or frame check failed")
            elif self.clock()-self.input_blocked_since > 3:
                self.stop("Target focus or geometry could not be verified.", "Faulted", observation)
            return False
        self.input_blocked_since = None
        self.pending = Pending(name, self.clock()+seconds, observation.frame.id, check, commit,
                               observation.get("wave"), wave_scoped, retryable, invalid)
        self.record(name, "sent", observation, point=point)
        self.note = f"Verifying {name}."
        return True

    def flow(self, obs, now, button, next_state, *, observed=None, finish=lambda: None):
        if button in obs.buttons and button in self.interface.controls:
            states = self.interface.expected_states(obs.state, next_state)
            check = observed or (lambda fresh: fresh.state in states)
            self.submit(obs, f"{obs.state} → {next_state}", self.interface.controls[button], check,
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
        route = self.interface.routes_for(obs)
        if route is None:
            self.stop(f"No verified route for {state}.", "Faulted", obs)
            return
        button, dest = route
        if state == "ModeAndModifiers":
            expected = self.interface.setup | (self.interface.setup_observed or {})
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
        if self.transaction:
            task, recurring, deadline = self.transaction
            if now >= deadline:
                self.stop(f"Multi-step action {task['id']} did not complete.", "Faulted", obs)
                return
            if not self.evaluate(task, obs, now, recurring=recurring):
                flow = self.interface.tower_transactions
                if flow and task["kind"] == "place" and obs.get("placement_mode") is not False:
                    self.stop(f"Placement evidence changed during {task['id']}.", "Faulted", obs)
                else:
                    self.transaction = None
            return
        wave = obs.get("wave")
        if wave is None:
            self.required_unknown("wave", now, obs)
            return
        self.field_wait.pop("wave", None)
        for item in ordered_rules(self.profile, self.rotation_used):
            if self.evaluate(item, obs, now, recurring=True):
                return
        item = next_construction(self.profile, self.completed, self.skipped_actions)
        if item is not None:
            self.evaluate(item, obs, now)
        else:
            self.note = "Build complete. Observing waves and recurring rules."

    def required_unknown(self, label, now, obs):
        self.note = f"Waiting for required evidence for {label}."
        if now - self.field_wait.setdefault(label, now) > 2.5:
            self.stop(f"Required evidence remained unreadable for {label}.", "Faulted", obs)

    def value_for(self, observation, task, name):
        return strategy_value(self.interface, self.profile, self.completed, observation, task, name)

    def evaluate(self, task, obs, now, recurring=False):
        name, kind, target = task["id"], task["kind"], task.get("target")
        rotation = task.get("rotation")
        once = task.get("once", False)
        if name in self.completed:
            return False
        lookup = lambda key: self.value_for(obs, task, key)
        wave = obs.get("wave")
        window = task_window(task, wave)
        if window == "unknown":
            return False
        if window != "open":
            if not recurring and window == "late":
                if task["late"] == "skip":
                    self.skipped_actions.add(name)
                    self.record(name, "skipped", obs, reason="Wave window expired")
                else:
                    self.stop(f"Wave window expired for {name}.", "Faulted", obs)
                return True
            if not recurring:
                self.note = f"{name} waits for wave {task.get('earliest', 1)}."
            return False
        if (missing_dependencies(task, self.completed) or self.rule_after.get(name, 0) > now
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
            self.transaction = None
            if recurring and not once:
                current = self.clock()
                self.rule_after[name] = current + task["cooldown_ms"]/1000
                if rotation:
                    self.rotation_used[name] = current
                    self.rotation_after[rotation] = current + task["spacing_ms"]/1000
            else:
                self.completed.add(name)
            if kind == "consumable":
                self.consumables[target] = self.consumables.get(target, 0)+1

        self.intermediate = False
        performed = self.action(task, obs, commit, recurring and not once)
        if performed and self.intermediate and self.transaction is None:
            self.transaction = (task, recurring, now + max(8, 4*task["timeout_ms"]/1000))
        return performed

    def action(self, task, obs, commit, recurring):
        name, kind, target = task["id"], task["kind"], task.get("target")
        params = task["params"]
        tower = self.profile["towers"].get(target, {})
        slot = tower.get("placement")
        expected_type = self.interface.expected_tower_type(tower)
        evidence = tower_at(obs, slot)
        level = evidence.level
        value = params.get("value")
        target_level = params.get("level")
        if self.interface.tower_transactions and kind in ("place", "select", "upgrade"):
            return self.bound_tower_action(task, obs, commit)
        if kind == "upgrade" and target_level == "max":
            target_level = obs.get(f"max_level_{slot}")
            if not valid_level(target_level):
                self.required_unknown(f"{name} maximum level", self.clock(), obs)
                return False
        button, point = None, None
        mandatory = lambda fresh: True
        follow = commit

        def exact_state(key, expected):
            return lambda fresh: fresh.get(key) == expected

        def present(fresh):
            return tower_at(fresh, slot).matches(expected_type)

        def selected(fresh):
            return selected_tower(fresh, slot, expected_type)

        if kind in ("place", "upgrade", "select", "sell", "targeting", "ability", "track"):
            if evidence.present is None:
                if not recurring:
                    self.required_unknown(f"{name} tower", self.clock(), obs)
                return False
            self.field_wait.pop(f"{name} tower", None)
            if evidence.present and not present(obs):
                self.stop(f"Unexpected tower type at {target}.", "Faulted", obs)
                return True
        if kind == "place":
            point, mandatory = self.interface.placements[slot], present
            if evidence.present and not selected(obs) and predicate(
                task["verify"], lambda key: self.value_for(obs, task, key)
            ) is not True:
                return self.select(slot, obs, name, selected)
            if evidence.present is False and not self.affordable(obs, "place", name):
                return False
        elif kind in ("upgrade", "sell", "select", "targeting"):
            if kind == "sell":
                mandatory = lambda fresh: tower_at(fresh, slot).present is False
            if evidence.present is False:
                if kind != "sell":
                    self.stop(f"Expected tower {target} is absent.", "Faulted", obs)
                    return True
            elif kind == "upgrade" and level >= target_level:
                if not params.get("path") or (selected(obs) and obs.get("path") == params["path"]):
                    mandatory = lambda fresh: present(fresh) and tower_at(fresh, slot).level >= target_level
                elif not selected(obs):
                    return self.select(slot, obs, name, selected)
                else:
                    self.stop(f"Tower {target} has the wrong upgrade path.", "Faulted", obs)
                    return True
            elif not selected(obs) and kind != "select":
                return self.select(slot, obs, name, selected)
            elif kind == "select":
                point, mandatory = self.interface.placements[slot], selected
            elif kind == "upgrade":
                if not self.affordable(obs, "upgrade", name):
                    return False
                button = "upgrade"
                mandatory = lambda fresh: selected(fresh) and tower_at(fresh, slot).level == level+1
                if level+1 < target_level:
                    return self.send_action(task, obs, button, None, mandatory, lambda: None, interim=True)
            elif kind == "sell":
                button = "sell"
            else:
                button, mandatory = "targeting", lambda fresh: selected(fresh) and fresh.get("targeting") == value
        elif kind == "ability":
            button = params.get("ability")
            if button not in ("call", "caravan", "dj"):
                self.stop(f"Unsupported ability for {name}.", "Faulted", obs)
                return True
            ready = f"{button}_ready"
            if evidence.present is False or self.value_for(obs, task, ready) is not True:
                return False
            if button == "caravan" and not self.affordable(obs, "caravan", name):
                return False
            if not selected(obs):
                return self.select(slot, obs, name, selected)
            mandatory = lambda fresh: selected(fresh) and self.interface.ability_confirmation(obs, fresh, button, slot)
        elif kind == "track":
            if evidence.present is False:
                return False

            def observed_track(frame):
                return self.value_for(frame, task, "track")

            track = observed_track(obs)
            button, mandatory = "track", lambda fresh: present(fresh) and observed_track(fresh) == value
            if track != value:
                if not selected(obs):
                    return self.select(slot, obs, name, selected)
                modes = self.interface.track_order
                if track not in modes or value not in modes:
                    self.required_unknown(f"{name} track", self.clock(), obs)
                    return False
                next_track = modes[(modes.index(track)+1) % len(modes)]
                if next_track != value:
                    return self.send_action(task, obs, button, None,
                                            lambda fresh: selected(fresh) and observed_track(fresh) == next_track,
                                            lambda: None, interim=True)
                mandatory = lambda fresh: selected(fresh) and observed_track(fresh) == value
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

    def bound_tower_action(self, task, obs, commit):
        tower = self.profile["towers"][task["target"]]
        point = self.interface.placements[tower["placement"]]
        plan = self.interface.tower_transactions.plan(task, tower, point, obs)
        name = task["id"]

        def outcome(fresh):
            return predicate(task["verify"], lambda key: self.value_for(fresh, task, key)) is True

        if plan is True and outcome(obs):
            self.record(name,"confirmed",obs,reason="Desired tower state already verified")
            commit()
            return True
        if isinstance(plan,str) or plan is True:
            self.required_unknown(f"{name}: {plan if isinstance(plan,str) else 'outcome'}",self.clock(),obs)
            return False
        if plan.price is not None and not self.affordable(obs, None, name, quoted=plan.price):
            return False
        if plan.control is not None and (plan.control not in self.interface.controls or plan.control not in obs.buttons):
            self.required_unknown(f"{name}: {plan.control}",self.clock(),obs)
            return False
        destination = plan.point if plan.control is None else self.interface.controls[plan.control]

        def verified(fresh):
            return fresh.state == "InMatch" and plan.verify(fresh) and (plan.intermediate or outcome(fresh))

        sent = self.submit(obs,f"{name}: {plan.label}" if plan.intermediate else name,destination,verified,
                           (lambda: None) if plan.intermediate else commit,seconds=task["timeout_ms"]/1000,
                           move=plan.move,invalid=plan.invalid)
        self.intermediate = sent and plan.intermediate
        return sent

    def affordable(self, obs, key, name, *, quoted=None):
        cash = obs.get("cash")
        if isinstance(cash, NumberRange):
            cash = cash.lower
        if type(cash) is not int:
            cash = None
        quoted_cost = quoted if quoted is not None else obs.get(f"cost_{key}")
        cost = quoted_cost if type(quoted_cost) is int and quoted_cost >= 0 else self.interface.costs.get(key)
        if cost is None:
            self.required_unknown(f"{name} cost", self.clock(), obs)
            return False
        if cash is None:
            self.required_unknown(f"{name} cash", self.clock(), obs)
        elif cash < cost:
            self.note = f"{name} waits for {cost} cash."
            self.field_wait.pop(f"{name} cash", None)
        return cash is not None and cash >= cost

    def select(self, slot, obs, name, verify):
        sent = self.submit(obs, f"{name}: select {slot}", self.interface.placements[slot],
                           lambda fresh: fresh.state == "InMatch" and verify(fresh))
        self.intermediate = sent
        return sent

    def send_action(self, task, obs, button, point, verify, commit, interim=False):
        name, kind = task["id"], task["kind"]
        if point is None and (button not in obs.buttons or button not in self.interface.controls):
            self.required_unknown(f"{name} control", self.clock(), obs)
            return False
        point = point or self.interface.controls[button]
        if self.submit(obs, name + (" (step)" if interim else ""), point, verify, commit,
                       seconds=task["timeout_ms"]/1000, wave_scoped=kind == "skip"):
            if kind == "skip":
                self.skip_waves.add(obs.get("wave"))
            self.intermediate = interim
            return True
        return False


def native_listener():
    import sys
    from .desktop import Windows, X11
    return Windows() if sys.platform == "win32" else X11()


class Worker(threading.Thread):
    def __init__(self, engine, desktop, *, listener=native_listener):
        super().__init__(daemon=True, name="strategy-worker")
        self.engine, self.desktop, self.listener = engine, desktop, listener
        self.capture_health = (-1, None)
        self.arbiter = engine.arbiter
        self.arbiter.listener_required = True
        self.arbiter.listener_ready.clear()
        self.edge_stop = threading.Event()
        self.initialized = threading.Event()
        self.hotkey = threading.Thread(target=self.watch_hotkey, daemon=True, name="emergency-stop")

    def watch_hotkey(self):
        native = None
        try:
            native = self.listener()
            while not self.edge_stop.is_set() and not self.arbiter.stopped.is_set():
                if native.hot_stop():
                    self.arbiter.stop()
                    break
                self.arbiter.listener_ready.set()
                self.initialized.set()
                self.edge_stop.wait(.025)
        except Exception as error:
            self.arbiter.fail(f"Emergency-stop listener failed: {error}")
        finally:
            self.arbiter.listener_ready.clear()
            if not self.edge_stop.is_set() and not self.arbiter.stopped.is_set():
                self.arbiter.fail("Emergency-stop listener exited unexpectedly.")
            self.initialized.set()
            if not self.edge_stop.is_set():
                try:
                    self.arbiter.cleanup()
                except Exception as error:
                    self.arbiter.fail(f"{self.arbiter.failure or 'Emergency stop'}. Input cleanup failed: {error}")
            if native:
                native.close()

    def run(self):
        error = None
        try:
            self.hotkey.start()
            if not self.initialized.wait(2):
                self.arbiter.fail("Emergency-stop listener initialization timed out.")
            while not self.engine.done and not self.arbiter.stopped.is_set():
                if self.arbiter.paused.is_set():
                    self.arbiter.cleanup()
                frame = self.desktop.capture()
                if frame is None:
                    error = "Desktop target closed."
                    break
                self.capture_health = (frame.id, frame.timestamp)
                self.engine.step(self.engine.interface.observe(frame))
                self.arbiter.stopped.wait(.07)
        except Exception as caught:
            self.arbiter.fail(f"Capture or execution failed: {caught}")
        finally:
            self.arbiter.stop()
            self.edge_stop.set()
            if self.hotkey.ident is not None:
                self.hotkey.join(.3)
            try:
                self.arbiter.close_backend(self.desktop)
            except Exception as caught:
                self.arbiter.fail(f"{self.arbiter.failure or 'Shutdown'}. Input cleanup failed: {caught}")
            failure = self.arbiter.failure
            if failure and self.engine.done:
                self.engine.state, self.engine.note = "Faulted", failure
                self.engine.record("session", "Faulted", self.engine.last, reason=failure)
            elif not self.engine.done:
                self.engine.stop(failure or error or "Stopped by the user.",
                                 "Faulted" if failure else "Stopped", self.engine.last)
