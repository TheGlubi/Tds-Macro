"""Passive template inspection for a stationary reference and current viewport."""
from __future__ import annotations

from dataclasses import dataclass
from time import monotonic

from PIL import ImageChops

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
