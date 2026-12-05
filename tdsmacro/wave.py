"""Read the outlined TDS wave counter using masks from verified screenshots."""
from functools import lru_cache
import re

from .operator import (
    ASSETS, connected_glyphs, decode_alphabet, decode_mask, dice, ink_points,
    match_glyph, monitor_masks, white,
)
from .profile import read_json


WAVE_LABEL = (970, 42, 1027, 59)
WAVE_COUNTER = (915, 61, 1053, 99)


@lru_cache(maxsize=1)
def wave_masks():
    data = read_json(ASSETS / "wave-masks.json")
    alphabet = {key: [decode_mask(rows)] for key, rows in data["glyphs"].items()}
    for key, variants in decode_alphabet(monitor_masks()["wave"]).items():
        alphabet.setdefault(key, []).extend(variants)
    return decode_mask(data["label"]), alphabet


def cyan(pixel):
    r, g, b = pixel
    return r <= 55 and g >= 140 and b >= 170 and b-g >= 15 and g-r >= 100


def outlined_components(crop, ink=white):
    """Keep outlined white text while rejecting the white range ring behind it."""
    pixels = crop.load()
    components = []
    for group in connected_glyphs(ink_points(crop, ink)):
        if len(group) < 8:
            continue
        outline = 0
        perimeter = 0
        for x, y in group:
            probes = ((x-2, y), (x+2, y), (x, y-2), (x, y+2))
            outside = [(px, py) for px, py in probes if (px, py) not in group]
            if outside:
                perimeter += 1
                outline += any(0 <= px < crop.width and 0 <= py < crop.height
                               and max(pixels[px, py]) <= 85 for px, py in outside)
        if perimeter and outline / perimeter >= .5:
            components.append(group)
    return components


def read_wave(image):
    label, alphabet = wave_masks()
    label_crop = image.crop(WAVE_LABEL)
    bright = ink_points(label_crop, white)
    quality = dice(bright, label)
    if quality < .92:
        border = wave_label_outline()
        dark = ink_points(label_crop, lambda pixel: max(pixel) <= 85)
        # The outlined HUD label remains legible over nearby white map effects.
        quality = max(quality, min(len(bright & label)/len(label), len(dark & border)/len(border)))
    if quality < .92:
        return None, quality, "Wave label did not match."

    crop = image.crop(WAVE_COUNTER).convert("RGB")
    components = outlined_components(crop)
    cyan_run = outlined_components(crop, cyan)
    if cyan_run and components:
        return None, 0.0, "Wave text has conflicting color evidence."
    components = cyan_run or components
    if not components:
        return None, 0.0, "No outlined wave text was found."
    spans = [(min(x for x, _ in group), max(x for x, _ in group),
              min(y for _, y in group), max(y for _, y in group)) for group in components]
    if (any(left <= 0 or right >= crop.width-1 or top <= 0 or bottom >= crop.height-1
            for left, right, top, bottom in spans)
            or abs((spans[0][0]+spans[-1][1])/2 - (1000-WAVE_COUNTER[0])) > 7
            or any(not 2 <= current[0]-previous[1] <= 14 for previous, current in zip(spans, spans[1:]))):
        return None, 0.0, "Wave text is clipped or does not have the expected alignment."

    characters = []
    for component in components:
        char, score = match_glyph(component, alphabet, threshold=.89, margin=.055)
        quality = min(quality, score)
        if char is None:
            return None, quality, "Wave glyph is unsupported, clipped or ambiguous."
        characters.append(char)

    text = "".join(characters)
    if text == "--" and not cyan_run and all(16 <= span[2] <= 20 for span in spans):
        return "Pre-wave", quality, ""
    if re.fullmatch(r"(?:0|[1-9][0-9]?)/[1-9][0-9]?", text):
        slash = characters.index("/")
        tops, bottoms = zip(*[(top, bottom) for _, _, top, bottom in spans[:slash]+spans[slash+1:]])
        wave, total = map(int, text.split("/"))
        if (wave <= total and (not cyan_run or wave == total)
                and max(tops)-min(tops) <= 2 and max(bottoms)-min(bottoms) <= 2
                and 1 <= min(tops)-spans[slash][2] <= 6
                and 1 <= spans[slash][3]-max(bottoms) <= 6):
            return wave, quality, ""
    return None, quality, "Incomplete or inconsistent wave counter."


@lru_cache(maxsize=1)
def wave_label_outline():
    return decode_mask(monitor_masks()["wave_label_outline"])
