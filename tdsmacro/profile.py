"""Validated JSON strategy data and atomic local storage."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import tempfile
from uuid import uuid4

ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$")
KINDS = {
    "place", "upgrade", "select", "targeting", "ability", "track",
    "consumable", "skip", "wait", "camera", "sell", "auto_skip",
}
TARGET_KINDS = {"place", "upgrade", "select", "targeting", "ability", "track", "sell"}
FIELDS = {
    "wave", "cash", "enemies", "guardian_hp", "selected", "level", "ready",
    "caravan_ready", "call_ready", "dj_ready", "track", "targeting", "camera",
    "auto_skip", "map", "mode", "speed", "modifiers", "loadout", "path",
    "stock", "used", "skipped", "effect", "guardian", "completed", "tower_present", "tower_level", "tower_max", "purple_needed",
}
MAX_PROFILE = 512_000


def integer(value, low, high):
    return type(value) is int and low <= value <= high


def identifier(value):
    return isinstance(value, str) and ID.fullmatch(value) is not None


def read_json(path: Path, limit=MAX_PROFILE):
    with path.open("rb") as source:
        raw = source.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("File exceeds the import size limit.")
    return json.loads(raw)


def write_json(path: Path, value, *, backup=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()
    if backup and path.exists():
        write_bytes(path.with_suffix(path.suffix + ".bak"), path.read_bytes())
    write_bytes(path, payload)


def write_bytes(path, payload):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def new_profile():
    return {
        "schema_version": 1, "id": uuid4().hex, "revision": 1,
        "name": "New strategy", "provenance": "Manual",
        "setup": {"map": "Mock Ridge", "mode": "Solo", "speed": 2, "loadout": [],
                  "modifiers": [], "calibration": "mock-v1", "consumables": {}},
        "towers": {}, "actions": [], "rules": [], "unresolved": [],
    }


def predicate_errors(condition, label, depth=0):
    if not isinstance(condition, dict) or depth > 8:
        return [f"{label}: invalid or excessively nested condition."]
    if not condition:
        return []
    for group in ("all", "any"):
        if group in condition:
            children = condition[group]
            if set(condition) != {group} or not isinstance(children, list) or not 1 <= len(children) <= 24:
                return [f"{label}: {group} requires 1–24 conditions."]
            return [error for child in children for error in predicate_errors(child, label, depth + 1)]
    field = condition.get("field")
    operation = condition.get("op")
    value = condition.get("value")
    if not isinstance(field, str) or field not in FIELDS or operation not in ("eq", "ge", "le", "in"):
        return [f"{label}: unknown observation field or operator."]
    if set(condition) != {"field", "op", "value"}:
        return [f"{label}: a predicate needs field, op and value."]
    if operation in ("ge", "le") and type(value) is not int:
        return [f"{label}: comparison requires an integer."]
    if operation == "in" and (not isinstance(value, list) or len(value) > 100):
        return [f"{label}: in requires a bounded list."]
    if field == "completed" and (operation != "eq" or not identifier(value)):
        return [f"{label}: completed requires an action ID and eq."]
    return []


def completed_references(condition):
    if condition.get("field") == "completed":
        yield condition["value"]
    for key in ("all", "any"):
        for child in condition.get(key, []):
            yield from completed_references(child)


def validate(data, *, executable=False, calibration=None):
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        return ["Expected strategy schema version 1."]
    errors = []
    if not identifier(data.get("id")) or not integer(data.get("revision"), 1, 10**9):
        errors.append("Invalid strategy ID or revision.")
    if not isinstance(data.get("name"), str) or not data["name"].strip() or len(data["name"]) > 100:
        errors.append("Provide a strategy name of 1–100 characters.")
    setup = data.get("setup")
    if not isinstance(setup, dict):
        return errors + ["Missing setup."]
    if not all(isinstance(setup.get(key), str) and setup[key] for key in ("map", "mode", "calibration")):
        errors.append("Setup requires map, mode and a calibration ID.")
    if not integer(setup.get("speed"), 1, 2):
        errors.append("Speed must be 1 or 2.")
    for field in ("loadout", "modifiers"):
        items = setup.get(field)
        if not isinstance(items, list) or len(items) > 16 or not all(isinstance(item, str) and item for item in items):
            errors.append(f"Setup {field} must be a list of names.")
        elif len(set(items)) != len(items):
            errors.append(f"Setup {field} contains duplicate names.")
    limits = setup.get("consumables")
    if not isinstance(limits, dict) or not all(identifier(name) and integer(limit, 0, 100) for name, limit in limits.items()):
        errors.append("Consumables require named limits between 0 and 100.")
        limits = {}
    towers = data.get("towers")
    if not isinstance(towers, dict) or len(towers) > 128:
        return errors + ["Invalid tower list."]
    for name, tower in towers.items():
        if (not identifier(name) or not isinstance(tower, dict) or not isinstance(tower.get("type"), str)
                or not identifier(tower.get("placement"))):
            errors.append(f"Invalid tower or placement reference for {name}.")
    available = set()
    ids = set()
    for collection in ("actions", "rules"):
        entries = data.get(collection)
        if not isinstance(entries, list) or len(entries) > 600:
            errors.append(f"Invalid {collection} list.")
            continue
        for item in entries:
            if not isinstance(item, dict) or not identifier(item.get("id")):
                errors.append(f"Invalid entry in {collection}.")
                continue
            name, kind, target = item["id"], item.get("kind"), item.get("target")
            if name in ids:
                errors.append(f"Duplicate action {name}.")
            ids.add(name)
            if not isinstance(kind, str) or kind not in KINDS:
                errors.append(f"{name}: unsupported action kind.")
            elif kind in TARGET_KINDS and (not identifier(target) or target not in towers):
                errors.append(f"{name}: unknown tower {target!r}.")
            if kind == "consumable" and (not identifier(target) or not limits.get(target)):
                errors.append(f"{name}: consumable has no positive limit.")
            params = item.get("params")
            if not isinstance(params, dict):
                errors.append(f"{name}: params must be an object.")
            elif kind == "upgrade" and not (integer(params.get("level"), 1, 10) or params.get("level") == "max"
                                                or (params.get("level") is None and item.get("unresolved"))):
                errors.append(f"{name}: target level must be 1–10.")
            elif kind == "track" and params.get("value") not in ("Green", "Red", "Purple"):
                errors.append(f"{name}: invalid DJ track.")
            elif kind == "targeting" and params.get("value") not in ("First", "Last"):
                errors.append(f"{name}: invalid targeting mode.")
            elif kind == "auto_skip" and type(params.get("value")) is not bool:
                errors.append(f"{name}: auto-skip requires a boolean.")
            deps = item.get("after", [])
            if not isinstance(deps, list) or any(not identifier(dep) or dep not in available for dep in deps):
                errors.append(f"{name}: dependency is missing, cyclic or ordered after its action.")
            for field in ("when", "verify"):
                condition = item.get(field)
                problems = predicate_errors(condition, f"{name} {field}")
                errors.extend(problems)
                if not problems and any(ref not in available for ref in completed_references(condition)):
                    errors.append(f"{name} {field}: completion reference must precede the action.")
            if not item.get("verify"):
                errors.append(f"{name}: expected outcome is required.")
            first, last = item.get("earliest", 1), item.get("latest", 40)
            if not integer(first, 1, 999) or not integer(last, 1, 999) or first > last:
                errors.append(f"{name}: invalid wave window.")
            if not integer(item.get("timeout_ms"), 100, 60_000):
                errors.append(f"{name}: invalid timeout.")
            if item.get("retry") not in ("observe", "never") or item.get("late") not in ("stop", "skip"):
                errors.append(f"{name}: invalid retry or late policy.")
            unresolved_item = item.get("unresolved")
            if unresolved_item is not None and (not isinstance(unresolved_item, str) or not unresolved_item.strip()):
                errors.append(f"{name}: unresolved details require a reason.")
            elif executable and unresolved_item:
                errors.append(f"{name}: {unresolved_item}")
            if collection == "rules" and (
                not integer(item.get("priority"), 0, 100)
                or (not integer(item.get("cooldown_ms"), 0, 3_600_000)
                    and not (item.get("cooldown_ms") is None and unresolved_item))
            ):
                errors.append(f"{name}: recurring rules require priority and cooldown.")
            if "once" in item and (collection != "rules" or type(item["once"]) is not bool):
                errors.append(f"{name}: once is a boolean for rules.")
            if executable and item.get("review") == "required":
                errors.append(f"{name}: recording requires review.")
            if item.get("rotation") is not None and (
                collection != "rules" or kind != "ability" or not identifier(item["rotation"])
                or (not integer(item.get("spacing_ms"), 100, 600_000)
                    and not (item.get("spacing_ms") is None and unresolved_item))
            ):
                errors.append(f"{name}: ability rotation requires a named group and spacing.")
            if collection == "actions":
                available.add(name)
    unresolved = data.get("unresolved")
    if not isinstance(unresolved, list) or not all(isinstance(issue, str) for issue in unresolved):
        errors.append("Unresolved details must be a list of strings.")
    elif executable:
        errors.extend(unresolved)
    if executable and setup.get("calibration") != calibration:
        errors.append("Strategy calibration does not match the capture target.")
    return errors


def save_profile(directory, data):
    errors = validate(data)
    if errors:
        raise ValueError("\n".join(errors))
    path = directory / f"{data['id']}.json"
    write_json(path, data, backup=True)
    return path
