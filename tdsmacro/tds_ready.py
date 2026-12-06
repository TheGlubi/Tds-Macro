"""Recognition of the stationary TDS pre-match Ready prompt."""
from functools import lru_cache

from .operator import ASSETS, SUPPORTED, decode_mask, dice, ink_points, viewport_mismatches, white
from .profile import read_json
from .visual import Observation, Reading
from .wave import read_wave


READY_REGIONS = ((1099, 208, 1238, 244), (1333, 242, 1433, 273), (1083, 247, 1250, 275))


@lru_cache(maxsize=1)
def ready_masks():
    return tuple(decode_mask(rows) for rows in read_json(ASSETS / "ready-masks.json"))


def read_ready(frame):
    if viewport_mismatches(frame, SUPPORTED):
        return None
    image = frame.image
    scores = [dice(ink_points(image.crop(box), white), reference)
              for box, reference in zip(READY_REGIONS, ready_masks(), strict=True)]
    if min(scores) < .96:
        return None
    for point in ((1282, 215), (1468, 212)):
        r, g, b = image.getpixel(point)[:3]
        if not (g >= 180 and g-r >= 140 and g-b >= 140):
            return None
    wave, confidence, _ = read_wave(image)
    if wave != "Pre-wave":
        return None
    bounds = (1083, 208, 1470, 275)
    state = Reading("MatchReady", frame.id, frame.timestamp, bounds, "tds.ready.v1", min(*scores, confidence))
    return Observation(frame, {"state": state}, frozenset(("ready",)))
