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
