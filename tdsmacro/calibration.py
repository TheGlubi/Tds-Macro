"""Passive template inspection for a stationary reference and current viewport."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from time import monotonic

from PIL import Image, ImageChops

from .profile import read_json
from .visual import Frame, Reading


@dataclass(frozen=True)
class Template:
    name: str
    bounds: tuple[int, int, int, int]
    threshold: float = .96


def bounds_are_valid(box, size):
    left, top, right, bottom = box
    return 0 <= left < right <= size[0] and 0 <= top < bottom <= size[1]


def contrast_score(reference, current):
    if reference.size != current.size or not reference.width or not reference.height:
        return None
    difference = ImageChops.difference(reference.convert("RGB"), current.convert("RGB"))
    weighted_sum = sum((index % 256) * count for index, count in enumerate(difference.histogram()))
    return 1 - weighted_sum / (255*3*reference.width*reference.height)


def inspect(reference, frame: Frame, templates: tuple[Template, ...], *, now=None):
    now = monotonic() if now is None else now
    compatible = frame.image.size == reference.size and 0 <= now-frame.timestamp <= .35
    readings = {}
    for template in templates:
        region = template.bounds
        valid = compatible and bounds_are_valid(region, reference.size)
        score = contrast_score(reference.crop(region),frame.image.crop(region)) if valid else None
        readings[template.name] = Reading(
            value=None if score is None else score >= template.threshold,
            frame_id=frame.id, timestamp=frame.timestamp, region=region,
            detector="calibration.region.v1", quality=score if score is not None else 0.0,
        )
    return readings


def restore_draft(path: Path):
    data = read_json(path)
    if not isinstance(data, dict) or data.get("schema_version") != 1 or data.get("status") != "draft":
        raise ValueError("Expected a version 1 calibration draft.")
    image_name = data.get("reference")
    if image_name != "reference.png":
        raise ValueError("A draft must reference its adjacent reference.png.")
    image_path = (path.parent / image_name).resolve()
    if image_path.parent != path.parent.resolve():
        raise ValueError("The reference screenshot must be inside the draft folder.")
    with Image.open(image_path) as source:
        if source.width*source.height > 20_000_000 or list(source.size) != data.get("size"):
            raise ValueError("Reference screenshot dimensions do not match the draft.")
        image = source.convert("RGB")
    points = markers(data.get("points"), 2)
    regions = markers(data.get("regions"), 4)
    if len(points)+len(regions) > 64:
        raise ValueError("A calibration draft supports up to 64 named markers.")
    if any(not 0 <= x < image.width or not 0 <= y < image.height for x,y in points.values()):
        raise ValueError("A reference point falls outside the screenshot.")
    if any(not bounds_are_valid(box,image.size) for box in regions.values()):
        raise ValueError("A reference region falls outside the screenshot.")
    return image, points, regions


def markers(values, length):
    if not isinstance(values, dict):
        raise ValueError("Expected named calibration markers.")
    result = {}
    for name, coordinates in values.items():
        if (not 1 <= len(name) <= 80 or not isinstance(coordinates,list) or len(coordinates) != length
                or any(type(number) is not int for number in coordinates)):
            raise ValueError("Invalid calibration marker.")
        result[name] = tuple(coordinates)
    return result


@dataclass(frozen=True)
class Viewport:
    size: tuple[int, int]
    dpi: int
    mode: str
    language: str
    ui_scale_percent: int

    def __post_init__(self):
        if (len(self.size) != 2 or any(type(n) is not int or not 1 <= n <= 8192 for n in self.size)
                or type(self.dpi) is not int or not 48 <= self.dpi <= 480
                or self.mode not in ("windowed", "fullscreen")
                or not isinstance(self.language, str) or not 1 <= len(self.language) <= 24
                or type(self.ui_scale_percent) is not int or not 25 <= self.ui_scale_percent <= 400):
            raise ValueError("Invalid viewport size, DPI, window mode, language or UI scale.")


@dataclass(frozen=True)
class Binding:
    id: str
    viewport: Viewport
    reference: Image.Image
    landmarks: tuple[Template, ...]
    templates: tuple[Template, ...]
    points: dict
    regions: dict
    controls: dict
    tower_transactions: object = None

    @classmethod
    def load(cls, path):
        from .profile import identifier
        data = read_json(path)
        reference, points, regions = restore_draft(path)
        bindings = data.get("runtime")
        if not isinstance(bindings, dict) or not identifier(bindings.get("id")):
            raise ValueError("Bind the draft to a named runtime calibration first.")
        try:
            viewport = Viewport(tuple(data["size"]), **bindings["viewport"])
        except (KeyError, TypeError) as error:
            raise ValueError("Runtime calibration needs explicit viewport settings.") from error

        def group(key, minimum):
            values = bindings.get(key)
            if (not isinstance(values, list) or len(values) < minimum
                    or any(not isinstance(name, str) or name not in regions for name in values)
                    or len(values) != len(set(values))):
                raise ValueError(f"Bind at least {minimum} distinct named regions as {key}.")
            return tuple(Template(name, regions[name]) for name in values)

        anchors = group("landmarks", 2)
        templates = group("templates", 1)
        first, second = (item.bounds for item in anchors[:2])
        if max(first[0],second[0]) < min(first[2],second[2]) and max(first[1],second[1]) < min(first[3],second[3]):
            raise ValueError("Choose separate, non-overlapping landmark regions.")
        if set(t.name for t in anchors) & set(t.name for t in templates):
            raise ValueError("Landmarks and observation templates must use distinct regions.")
        controls = bindings.get("controls", {})
        if not isinstance(controls, dict) or any(not identifier(key) or not isinstance(name, str) or name not in points
                                                  for key,name in controls.items()):
            raise ValueError("Controls must bind semantic names to named points.")
        from .tower_workflow import TowerWorkflow
        workflow = None
        requested = bindings.get("tower_workflow")
        if requested is not None:
            if not isinstance(requested,dict):
                raise ValueError("Tower workflow must bind loadout and path control maps.")
            maps = (requested.get("loadout",{}),requested.get("paths",{}))
            for mapping in maps:
                if (not isinstance(mapping,dict) or any(not key or not isinstance(value,str) or value not in controls
                                                        for key,value in mapping.items())):
                    raise ValueError("Tower workflow names must reference calibrated controls.")
            if not maps[0] or "upgrade" not in controls:
                raise ValueError("Tower workflow needs a loadout mapping and a calibrated upgrade control.")
            workflow = TowerWorkflow(*maps)
        return cls(bindings["id"], viewport, reference, anchors, templates,
                   points, regions, {key: points[name] for key,name in controls.items()}, workflow)

    def observe(self, frame, viewport, *, now=None):
        """Reject mismatched geometry and missing or mismatched landmark evidence."""
        if (viewport != self.viewport or frame.image.size != self.viewport.size
                or (frame.bounds[2]-frame.bounds[0],frame.bounds[3]-frame.bounds[1]) != self.viewport.size):
            return None
        landmarks = inspect(self.reference, frame, self.landmarks, now=now)
        if not all(reading.value is True for reading in landmarks.values()):
            return None
        return inspect(self.reference, frame, self.templates, now=now)

    def bind(self, interface, viewport, read_observation):
        """Adapt a supported interface with validated runtime data and a semantic decoder."""
        from dataclasses import replace
        from .visual import Observation

        def observe(frame):
            readings = self.observe(frame, viewport())
            if readings is None:
                return Observation(frame, {}, frozenset())
            return read_observation(frame, readings)

        return replace(interface, calibration=self.id, placements=self.points,
                       controls=self.controls, observe=observe, dispatch_allowed=False, synthetic_tower_type=None,
                       tower_transactions=self.tower_transactions or interface.tower_transactions)


class SemanticDecoder:
    """Map calibrated screenshot evidence to engine readings without sending input."""

    def __init__(self, states, fields, buttons):
        self.states = states
        self.fields = fields
        self.buttons = buttons

    def __call__(self, frame, evidence):
        from .visual import Observation
        values = {}

        def choose(choices):
            matches = []
            for value, names in choices.items():
                readings = [evidence.get(name) for name in names]
                if readings and all(reading is not None and reading.value is True for reading in readings):
                    matches.append((value, readings))
            if len(matches) != 1:
                return Reading(None,frame.id,frame.timestamp,(0,0,*frame.image.size),"calibration.semantic.v1",0)
            value, readings = matches[0]
            boxes = [reading.region for reading in readings]
            region = (min(box[0] for box in boxes),min(box[1] for box in boxes),
                      max(box[2] for box in boxes),max(box[3] for box in boxes))
            return Reading(value,frame.id,frame.timestamp,region,"calibration.semantic.v1",
                           min(reading.quality for reading in readings))

        values["state"] = choose(self.states)
        state = values["state"].value
        visible = set()
        if state is not None:
            for field, choices in self.fields.get(state, {}).items():
                values[field] = choose(choices)
            for control, regions in self.buttons.get(state, {}).items():
                if regions and all(name in evidence and evidence[name].value is True for name in regions):
                    visible.add(control)
        return Observation(frame,values,frozenset(visible))
