"""Read the outlined TDS wave counter using masks from verified screenshots."""
from functools import lru_cache
import re

from .operator import ASSETS, decode_mask, dice, ink_points, match_glyph, white
from .profile import read_json


WAVE_LABEL = (970, 42, 1027, 59)
WAVE_COUNTER = (915, 61, 1053, 99)


@lru_cache(maxsize=1)
def wave_masks():
    data = read_json(ASSETS / "wave-masks.json")
    return decode_mask(data["label"]), {key: [decode_mask(rows)] for key, rows in data["glyphs"].items()}


def outlined_components(crop):
    """Keep outlined white text while rejecting the white range ring behind it."""
    pixels = crop.load()
    remaining = ink_points(crop, white)
    components = []
    while remaining:
        seed = remaining.pop()
        group = [seed]
        for x, y in group:
            for neighbor in ((x-1, y), (x+1, y), (x, y-1), (x, y+1)):
                if neighbor in remaining:
                    remaining.remove(neighbor)
                    group.append(neighbor)
        if len(group) < 8:
            continue
        boundary = set(group)
        outline = 0
        perimeter = 0
        for x, y in group:
            probes = ((x-2, y), (x+2, y), (x, y-2), (x, y+2))
            outside = [(px, py) for px, py in probes if (px, py) not in boundary]
            if outside:
                perimeter += 1
                outline += any(0 <= px < crop.width and 0 <= py < crop.height
                               and max(pixels[px, py]) <= 85 for px, py in outside)
        if perimeter and outline / perimeter >= .5:
            components.append(boundary)
    return sorted(components, key=lambda group: min(x for x, _ in group))


def read_wave(image):
    label, alphabet = wave_masks()
    quality = dice(ink_points(image.crop(WAVE_LABEL), white), label)
    if quality < .96:
        return None, quality, "Wave label did not match."

    crop = image.crop(WAVE_COUNTER).convert("RGB")
    components = outlined_components(crop)
    if not components:
        return None, 0.0, "No outlined wave text was found."
    spans = [(min(x for x, _ in group), max(x for x, _ in group),
              min(y for _, y in group), max(y for _, y in group)) for group in components]
    if (any(left <= 0 or right >= crop.width-1 or top <= 0 or bottom >= crop.height-1
            for left, right, top, bottom in spans)
            or abs((spans[0][0]+spans[-1][1])/2 - (1000-WAVE_COUNTER[0])) > 5
            or any(not 2 <= current[0]-previous[1] <= 14 for previous, current in zip(spans, spans[1:]))):
        return None, 0.0, "Wave text is clipped or does not have the expected alignment."

    characters = []
    for component, (_, _, top, bottom) in zip(components, spans):
        char, score = match_glyph(component, alphabet)
        quality = min(quality, score)
        expected_top, expected_bottom = {"-": (18, 22), "/": (5, 31)}.get(char, (9, 28))
        if char is None or abs(top-expected_top) > 2 or abs(bottom-expected_bottom) > 2:
            return None, quality, "Wave glyph is unsupported, clipped or ambiguous."
        characters.append(char)

    text = "".join(characters)
    if text == "--":
        return "Pre-wave", quality, ""
    if re.fullmatch(r"[1-9][0-9]?/[1-9][0-9]?", text):
        wave, total = map(int, text.split("/"))
        if wave <= total:
            return wave, quality, ""
    return None, quality, "Incomplete or inconsistent wave counter."
