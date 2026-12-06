"""Read-only Teehee strategy evaluation from semantic TDS observations."""
from dataclasses import dataclass, replace
from pathlib import Path

from .camera_initialization import CameraInitialization
from .engine import missing_dependencies, next_construction, ordered_rules, predicate, strategy_value, task_window
from .interface import Interface
from .profile import read_json, validate
from .tds_lifecycle import Lifecycle, MODIFIER_FIELDS
from .tower_evidence import selected_tower, tower_at, valid_level
from .tower_workflow import TowerStep, TowerWorkflow, valid_price
from .visual import Observation, Reading


TEEHEE_PATH = Path(__file__).with_name("profiles") / "teehee-v1-commander.json"
MONITOR_FIELDS = {
    "wave": "wave", "cash": "cash", "tower": "selected_type", "level": "level",
    "quote": "panel_upgrade_price", "card": "panel_upgrade_card",
    "cash_covers_quote": "panel_cash_covers_quote",
}


def monitor_observation(frame, monitor_fields=None):
    """Retain panel facts as panel facts, including the panel's unbound quote."""
    if monitor_fields is None:
        from .game_monitor import interpret
        monitor_fields = interpret(frame)
    readings = {}
    for display, key in MONITOR_FIELDS.items():
        evidence = monitor_fields.get(display)
        if evidence is not None:
            reading = evidence.reading
            if reading.frame_id == frame.id and reading.timestamp == frame.timestamp and reading.value is not None:
                readings[key] = reading
    return Observation(frame, readings, frozenset())


@dataclass(frozen=True)
class Requirement:
    name: str
    status: str
    detail: str


@dataclass(frozen=True)
class DryRunReport:
    action: str
    reason: str
    requirements: tuple[Requirement, ...] = ()
    rules: tuple[str, ...] = ()
    observed_steps: int = 0


def describe(value):
    if value is None:
        return "Unknown"
    if type(value) is bool:
        return "Yes" if value else "No"
    if isinstance(value, (tuple, list)):
        return ", ".join(map(str, value))
    return str(value)


def conditions(condition, lookup):
    for group in ("all", "any"):
        if group in condition:
            joiner = " AND " if group == "all" else " OR "
            return joiner.join(
                f"({conditions(part, lookup)})" for part in condition[group])
    field, op, expected = condition["field"], condition["op"], condition["value"]
    relation = {"eq": "=", "in": "in", "ge": "≥", "le": "≤"}[op]
    return f"{field} {relation} {describe(expected)} (observed {describe(lookup(field))})"


class DryRun:
    """Uses the engine's task order and evidence predicates without an input arbiter."""

    def __init__(self, camera=None, *, camera_issue=None, lifecycle_decoder=None, lifecycle_issue=None,
                 approved_modifiers=None):
        self.profile = read_json(TEEHEE_PATH)
        if errors := validate(self.profile):
            raise ValueError("\n".join(errors))
        self.camera = camera
        self.camera_issue = camera_issue
        if approved_modifiers is not None:
            self.profile["setup"]["modifiers"] = approved_modifiers
        self.lifecycle = Lifecycle(self.profile["setup"], lifecycle_decoder)
        self.lifecycle_issue = lifecycle_issue
        self.interface = Interface(
            calibration=self.profile["setup"]["calibration"], setup={},
            placements=getattr(camera, "placements", {}).copy(), controls={}, costs={}, routes={},
            transitions={}, observe=monitor_observation, shortcuts={}, flow_variants=lambda obs: None,
            ability_confirmation=lambda *args: False, track_order=(), tower_transactions=TowerWorkflow({}, {}),
        )
        self.completed = set()
        opening = self.profile["actions"][0]["target"]
        self.camera_init = CameraInitialization(self.profile["towers"][opening]["placement"])

    def observe(self, frame, fields, *, hud_only=False):
        obs = self.interface.observe(frame, fields)
        lifecycle = self.lifecycle.observe(frame) if not hud_only else self.lifecycle.step(None)
        screen = Requirement(f"Lifecycle · {lifecycle.state}", "Observed" if lifecycle.setup_verified else "Waiting",
                             f"{lifecycle.proposal}. {self.lifecycle_issue or lifecycle.evidence}")
        if lifecycle.state in ("MatchReady", "InMatch") and lifecycle.command in (
                "set_speed_2", "select_solo", "vote_fallen", "configure_modifiers", "disable_excluded_modifier", *MODIFIER_FIELDS):
            return DryRunReport(lifecycle.proposal, lifecycle.evidence, (screen,))
        if lifecycle.state in ("ClientReady", "Lobby", "Joining", "MapSelection", "VipSelection", "ModeAndModifiers",
                               "Loading", "Results", "Reconnecting"):
            self.camera_init.reset()
            if lifecycle.state in ("Lobby", "Results", "Reconnecting"):
                self.completed.clear()
            return DryRunReport(lifecycle.proposal, lifecycle.evidence, (screen,), observed_steps=len(self.completed))
        if lifecycle.state == "InMatch":
            for name, value in (("state", "InMatch"), ("setup_verified", lifecycle.setup_verified)):
                obs.readings[name] = Reading(value, frame.id, frame.timestamp, (0, 0, 0, 0), "tds.lifecycle", 1.0)
        camera_plan = None
        if hud_only:
            alignment = Requirement("Camera", "Missing", "This recording contains HUD and panel crops only.")
        elif self.camera is None:
            alignment = Requirement("Camera", "Missing", self.camera_issue or "Save a Cataclysm camera reference in Calibration.")
        elif hasattr(self.camera, "register"):
            registered = self.camera.register(frame)
            self.interface.placements.clear()
            self.interface.placements.update(registered.points)
            camera_plan = self.camera_init.assess(frame, self.camera.marks, registered, lifecycle.observation)
            alignment = Requirement("Camera", "Observed" if camera_plan.aligned else "Waiting",
                                    f"{camera_plan.message}. {camera_plan.reason} "
                                    f"{len(registered.points)} marks registered · {len(registered.rejected)} withheld.")
        else:
            scores = self.camera.compare(frame)
            if scores is None:
                alignment = Requirement("Camera", "Missing", "Viewport does not match the saved reference.")
            elif all(score.passed for score in scores):
                alignment = Requirement("Camera", "Observed", "Both saved world landmarks match this frame.")
            else:
                missed = ", ".join(score.name for score in scores if not score.passed)
                alignment = Requirement("Camera", "Waiting", f"Restore the manual camera view. Mismatch: {missed}.")
        plan = self.preview(obs, alignment)
        if lifecycle.state == "MatchReady":
            if alignment.status == "Observed" and lifecycle.setup_verified and "ready" in lifecycle.observation.buttons:
                return DryRunReport("Propose pressing Ready", "Setup and build camera are verified. Await a distinct match-start screen.",
                                    (screen, alignment))
            heading = camera_plan.message if camera_plan and not camera_plan.aligned else lifecycle.proposal
            reason = ("Verify Cataclysm, Solo, Fallen, modifiers and 2× first." if alignment.status == "Observed"
                      and not lifecycle.setup_verified else alignment.detail)
            return DryRunReport(heading, reason, (screen, alignment))
        return replace(plan, requirements=(screen, *plan.requirements))

    def missing_client(self):
        self.completed.clear()
        self.camera_init.reset()
        report = self.lifecycle.missing_client()
        return DryRunReport(report.proposal, report.evidence, (Requirement("Lifecycle", "Waiting", report.state),))

    def suspend(self):
        self.lifecycle.suspend()
        self.camera_init.reset()
        self.completed.clear()

    def preview(self, obs, alignment):
        phase = obs.state
        if phase in ("Lobby", "Reconnecting", "Results"):
            self.completed.clear()
        wave, cash = obs.get("wave"), obs.get("cash")
        has_hud = phase == "InMatch" or any(obs.get(field) is not None for field in MONITOR_FIELDS.values())
        if not has_hud:
            return DryRunReport("Verify lobby, map and match setup",
                                "Waiting for a recognized game state or a verified TDS HUD.", (
                Requirement("Screen", "Missing", "Lobby, setup, loading, victory and defeat need screen bindings."),
                Requirement("Expected setup", "Missing", "Cataclysm · Solo Fallen · 2× · five towers and modifiers."),
                alignment,
            ), observed_steps=len(self.completed))

        setup_ok = (phase == "InMatch" and obs.get("setup_verified") is True)
        checks = (
            Requirement("Match and setup", "Observed" if setup_ok else "Missing",
                        "Cataclysm · Solo Fallen · 2× · configured loadout and five guide modifiers."),
            alignment,
            Requirement("HUD", "Observed" if type(wave) is int and type(cash) is int else "Waiting",
                        f"Wave {describe(wave)} · cash {describe(cash)}."),
            Requirement("Selected panel", "Observed" if obs.get("selected_type") else "Unknown",
                        f"{describe(obs.get('selected_type'))} · level {describe(obs.get('level'))} · "
                        f"price {describe(obs.get('panel_upgrade_price'))}. "
                        f"Strategy slot: {describe(obs.get('selected'))}."),
        )
        can_reconcile = setup_ok and alignment.status == "Observed"
        rules = []
        first_rule = None
        for task in ordered_rules(self.profile, {}):
            if task["id"] in self.completed or task_window(task, wave) != "open":
                continue
            details, observed, step = self.task_checks(task, obs)
            waits = [item.detail for item in details if item.status != "Observed"]
            if can_reconcile and observed and not waits and task.get("once"):
                self.completed.add(task["id"])
            elif not observed:
                if step and not waits and first_rule is None:
                    first_rule = (task, details, step)
                else:
                    synopsis = " · ".join(waits[:2]) if waits else "Waiting for verified recurring action evidence."
                    rules.append(f"{task['id']} — {synopsis}")

        if first_rule is not None:
            task, details, step = first_rule
        else:
            task = next_construction(self.profile, self.completed, set())
            details, step = (), None
            while task is not None:
                details, observed, step = self.task_checks(task, obs)
                if not (can_reconcile and observed and all(item.status == "Observed" for item in details)):
                    break
                self.completed.add(task["id"])
                task = next_construction(self.profile, self.completed, set())
        if task is None:
            return DryRunReport("Observe waves and Teehee recurring rules", "No unconfirmed construction step.",
                                checks, tuple(rules), len(self.completed))

        tower = self.profile["towers"].get(task.get("target"))
        target = f" · {tower['type']} ({task['target']})" if tower else ""
        title = f"{task['id']}{target}"
        if step:
            title += f" · {step}"
        reason = next((item.detail for item in (*details, *checks[:2]) if item.status != "Observed"),
                      "Prerequisites observed. This is a passive proposal.")
        return DryRunReport(title, reason, (*checks, *details), tuple(rules), len(self.completed))

    def task_checks(self, task, obs):
        details = []
        kind, params = task["kind"], task["params"]
        tower = self.profile["towers"].get(task.get("target"))
        lookup = lambda key: strategy_value(self.interface, self.profile, self.completed, obs, task, key)
        window = task_window(task, obs.get("wave"))
        wave_note = f"Strategy window is waves {task.get('earliest', 1)}–{task.get('latest', 40)}."
        if window == "late":
            wave_note += " The window expired without a verified completion."
        elif window in ("early", "unknown"):
            wave_note += " Waiting for an eligible, verified wave."
        details.append(Requirement("Wave window", "Observed" if window == "open" else "Waiting", wave_note))
        if dependencies := missing_dependencies(task, self.completed):
            details.append(Requirement("Dependencies", "Missing", "Confirm " + ", ".join(dependencies) + "."))
        if task["when"]:
            result = predicate(task["when"], lookup)
            details.append(Requirement("Conditions", "Observed" if result is True else "Missing" if result is None else "Waiting",
                                       conditions(task["when"], lookup)))

        step = None
        observed = False
        if kind in ("place", "select", "upgrade") and tower:
            slot = tower["placement"]
            point = self.interface.placements.get(slot)
            evidence = tower_at(obs, slot)
            details.append(Requirement("Placement marker", "Observed" if point else "Missing",
                                       f"{task['target']} at {point}." if point else f"Mark {task['target']} in Cataclysm calibration."))
            if kind == "place":
                details.append(Requirement("Slot evidence", "Observed" if evidence.present is False or evidence.matches(tower["type"]) else "Missing",
                                           "Confirm the named slot is empty or holds the intended tower."))
            else:
                correct = selected_tower(obs, slot, tower["type"])
                details.append(Requirement("Tower instance", "Observed" if correct else "Missing",
                                           "Verify the selected tower belongs to this exact slot. A matching heading only identifies type."))
            plan = self.interface.tower_transactions.plan(task, tower, point, obs)
            if isinstance(plan, TowerStep):
                step = plan.label
                if plan.price is not None:
                    cash = obs.get("cash")
                    details.append(Requirement("Affordability", "Observed" if type(cash) is int and cash >= plan.price else "Waiting",
                                               f"Visible price {plan.price:,}, cash {describe(cash)}."))
                if plan.control and plan.control not in obs.buttons:
                    details.append(Requirement("Visible control", "Missing", f"Verify {plan.control}."))
            elif plan is not True:
                details.append(Requirement("Tower transaction", "Missing", f"Verify {plan}."))
            observed = plan is True and predicate(task["verify"], lookup) is True
            if kind == "place" and not observed:
                details.append(Requirement("Placement evidence", "Missing",
                                           "Need visible loadout identity and price, the armed type, and a legal preview at this point."))
            if kind == "upgrade" and params.get("path") and obs.get("path") != params["path"]:
                details.append(Requirement("Upgrade path", "Missing", f"Verify path {params['path']} from the visible panel."))
        elif kind in ("ability", "track", "targeting"):
            slot = tower["placement"]
            selected = selected_tower(obs, slot, tower["type"])
            control = params["ability"] if kind == "ability" else kind
            if kind == "track":
                observed = tower_at(obs, slot).matches(tower["type"]) and predicate(task["verify"], lookup) is True
            details.append(Requirement("Tower instance", "Observed" if selected or observed else "Missing",
                                       f"Verify the intended {task['target']} by slot."))
            if not observed:
                details.append(Requirement("Control and effect", "Observed" if control in obs.buttons else "Missing",
                                           f"Verify {control} availability and its visual confirmation."))
                step = control if control in obs.buttons else None
            if kind == "ability" and control == "caravan":
                cost = obs.get("cost_caravan")
                cash = obs.get("cash")
                ready = valid_price(cost) and type(cash) is int and cash >= cost
                details.append(Requirement("Caravan price", "Observed" if ready else "Missing",
                                           f"Current visible price {describe(cost)}, cash {describe(cash)}."))
        elif kind in ("auto_skip", "skip"):
            if kind == "skip" and predicate(task["when"], lookup) is None:
                details.append(Requirement("Conditional skip", "Waiting", "Optional skip withheld because its evidence is unknown."))
            elif kind in obs.buttons:
                step = kind
            else:
                details.append(Requirement("Visible control", "Missing", f"Verify {kind}."))
        if task.get("unresolved"):
            details.append(Requirement("Guide detail", "Unresolved", task["unresolved"]))
        elif kind == "upgrade" and not valid_level(params.get("level")) and params.get("level") != "max":
            details.append(Requirement("Target level", "Unresolved", "The guide does not establish an upgrade level."))
        return tuple(details), observed, step
