"""Shared passive reader for the calibrated English TDS HUD and tower panels."""
from __future__ import annotations

from functools import lru_cache
import re

from PIL import Image

from .operator import (
    Evidence, REGIONS, connected_glyphs, decode_alphabet, decode_mask, dice,
    glyph_spans, ink_points, match_glyph, monitor_masks, normalize, note_green,
    reference_masks, white,
)
from .visual import Reading


HEADING = (55, 458, 266, 496)
PANEL_MARKER = (276, 430, 332, 495)
CASH = (1533, 1367, 1610, 1384)
LEVEL = (32, 676, 113, 698)
QUOTE = (101, 789, 215, 820)
MAX_LABEL = (50, 771, 272, 800)
CURRENCY = re.compile(r"\$(?:0|[1-9][0-9]{0,2}(?:,[0-9]{3})*)")


def move(box, dy):
    left, top, right, bottom = box
    return left, top+dy, right, bottom+dy


def blue_rim(pixel):
    r, g, b = pixel
    return b >= 145 and g >= 99 and b-g >= 29 and g-r >= 42


def level_ink(pixel):
    r, g, b = pixel
    return r >= 145 and b >= 145 and g >= 185 and abs(r-b) <= 30 and g-min(r,b) <= 105


def affordable_ink(pixel):
    r, g, b = pixel
    return g >= 170 and g-r >= 105 and b <= 46


def unaffordable_ink(pixel):
    r, g, b = pixel
    return r >= 175 and r-g >= 65 and r-b >= 65


def quote_ink(pixel):
    return affordable_ink(pixel) or unaffordable_ink(pixel)


def groups_for_number(crop, mask):
    return [group for group in connected_glyphs(ink_points(crop, mask)) if len(group) >= 4]


def bounds(group):
    xs, ys = zip(*group)
    return min(xs), min(ys), max(xs), max(ys)


def currency(crop, alphabet, *, price=False):
    groups = groups_for_number(crop, quote_ink if price else white)
    if len(groups) < 2:
        return None, 0.0, "A complete currency amount was not visible."
    boxes = [bounds(group) for group in groups]
    first_x, first_y, _, _ = boxes[0]
    start_x, start_y, max_gap = ((6, 30), (3, 9), 5) if price else ((2, 5), (2, 3), 3)
    if (not start_x[0] <= first_x <= start_x[1] or not start_y[0] <= first_y <= start_y[1]
            or any(left == 0 or top == 0 or right >= crop.width-1 or bottom >= crop.height-1
                   for left, top, right, bottom in boxes)
            or any(not -1 <= right[0]-left[2]-1 <= max_gap for left, right in zip(boxes, boxes[1:]))):
        return None, 0.0, "Currency ink was clipped, shifted or interrupted."

    chars = []
    quality = 1.0
    for group, (_, top, _, _) in zip(groups, boxes):
        char, score = match_glyph(group, alphabet, threshold=.89 if price else .90, margin=.055)
        expected_offset = {",": (11, 15) if price else (8, 10), "$": (0, 0)}.get(
            char, (2, 4) if price else (0, 2))
        quality = min(quality, score)
        if char is None or not expected_offset[0] <= top-first_y <= expected_offset[1]:
            return None, quality, "The currency glyph or its baseline was ambiguous."
        chars.append(char)

    text = "".join(chars)
    if not CURRENCY.fullmatch(text):
        return None, quality, "Currency syntax or comma grouping did not match."

    # A covered last glyph may leave an outline immediately after the visible amount.
    pixels = crop.load()
    right = boxes[-1][2]
    last_bottom = max(box[3] for box in boxes)
    if any(sum(max(pixels[x, y]) <= 40 for y in range(first_y, last_bottom+1)) >= (7 if price else 5)
           for x in range(right+(4 if price else 3), min(right+(15 if price else 9), crop.width-1))):
        return None, quality, "An unmatched outline followed the last currency glyph."
    return int(text[1:].replace(",", "")), quality, ""


@lru_cache(maxsize=1)
def references():
    data = monitor_masks()
    anchors, legacy = reference_masks()
    numeric = {}
    for name, alphabet in data["numeric"].items():
        numeric[name] = decode_alphabet(alphabet)
        for key, variants in legacy[name].items():
            numeric[name].setdefault(key, []).extend(variants)
    return (anchors["cash_anchor"], numeric, decode_alphabet(data["headings"]),
            decode_alphabet(data["markers"]), decode_alphabet(data["labels"]))


def tower_panel(image, heads, markers):
    marker = ink_points(image.crop(PANEL_MARKER), blue_rim)
    scores = {layout: max(dice(marker, reference) for reference in variants)
              for layout, variants in markers.items()}
    layout = max(scores, key=scores.get)
    strength = scores[layout]
    dy = -11 if layout == "tall" else 0
    if strength < .72:
        return None, 0, strength, "No intact calibrated tower-panel marker was visible."
    zone = move(HEADING, dy)
    heading = ink_points(image.crop(zone), white)
    if not heading:
        return None, 0, 0.0, "The tower heading was missing or obstructed."
    left, top, right, bottom = bounds(heading)
    if not (8 <= left <= 53 and 3 <= top <= 14 and right < zone[2]-zone[0]-1 and bottom < zone[3]-zone[1]-1):
        return None, 0, 0.0, "The tower heading was clipped, shifted or obstructed."
    tower, quality = match_glyph(heading, heads, threshold=.94, margin=.12)
    return tower, dy, min(quality, strength), "" if tower else "The tower heading did not match."


def tower_level(image, dy, alphabet, templates):
    points = ink_points(image.crop(move(LEVEL, dy)), level_ink)
    spans = list(glyph_spans(points))
    if len(spans) != 7 or not 3 <= spans[0][0] <= 24 or spans[-1][1] >= LEVEL[2]-LEVEL[0]:
        return None, 0.0, "The Level label or displayed digit was incomplete."
    label = normalize(set().union(*(span[2] for span in spans[:-1])))
    quality = max(dice(label, variant) for variant in templates)
    digit = spans[-1][2]
    _, top, _, bottom = bounds(digit)
    if quality < .90 or not 3 <= top <= 11 or not 8 <= bottom-top <= 11:
        return None, quality, "The Level label or digit was displaced."
    char, score = match_glyph(digit, alphabet, threshold=.91, margin=.07)
    return (int(char) if char is not None else None, min(score, quality),
            "" if char is not None else "The displayed level glyph was ambiguous.")


def signature(points, width, height):
    x0, y0, right, bottom = bounds(points)
    bitmap = Image.new("1", (right-x0+1, bottom-y0+1))
    for x, y in points:
        bitmap.putpixel((x-x0, y-y0), 1)
    bitmap = bitmap.resize((width, height))
    return {(i % width, i // width) for i, value in enumerate(bitmap.get_flattened_data()) if value}


def maxed(image, dy, variants):
    # A tall DJ panel moves the upgrade row down even though its heading moves up.
    zone = move(MAX_LABEL, -dy)
    text = ink_points(image.crop(zone), white)
    if not text:
        return 0.0
    left, top, right, bottom = bounds(text)
    if not (8 <= left <= 27 and 176 <= right-left <= 202 and 17 <= bottom-top <= 25
            and 0 < top and bottom < zone[3]-zone[1]-1):
        return 0.0
    return max(dice(signature(text, 192, 24), variant) for variant in variants)


def card_swatch(image, dy, color, *, gradient=True):
    zones = (move((268, 755, 280, 763), -dy), move((268, 809, 280, 817), -dy))
    samples = [image.crop(zone).get_flattened_data() for zone in zones]
    fraction = min(sum(color(pixel) for pixel in pixels)/len(pixels) for pixels in samples)
    light = [sum(sum(pixel) for pixel in pixels)/(3*len(pixels)) for pixels in samples]
    return fraction if not gradient or light[0]-light[1] >= 8 else 0.0


def green_card(pixel):
    r, g, b = pixel
    return 75 <= g <= 200 and g-r >= 44 and g-b >= 30


def gray_card(pixel):
    return 85 <= min(pixel) <= 200 and max(pixel)-min(pixel) <= 10


def panel_readings(frame):
    cash_anchor, numeric, headings, markers, labels = references()
    image = frame.image
    fields = {}

    def put(name, region, value, quality, reason=""):
        fields[name] = Evidence(Reading(value, frame.id, frame.timestamp, region, f"tds.{name}.v2", quality), reason)

    icon = dice(ink_points(image.crop(REGIONS["cash_anchor"]), note_green), cash_anchor)
    cash, score, reason = (currency(image.crop(CASH), numeric["cash"]) if icon >= .87
                           else (None, 0.0, "Cash HUD icon did not match."))
    put("cash", CASH, cash, min(icon, score), reason)

    tower, dy, identity, issue = tower_panel(image, headings, markers)
    put("tower", move(HEADING, dy), tower, identity, issue)
    level_box = move(LEVEL, dy)
    quote_box = move(QUOTE, -dy)
    if tower is None:
        for key, region in (("level", level_box), ("quote", quote_box), ("card", quote_box),
                            ("cash_covers_quote", (0, 0, 0, 0))):
            put(key, region, None, 0.0, "A verified tower panel is required.")
        return fields

    level, score, reason = tower_level(image, dy, numeric["level"], labels["level"])
    put("level", level_box, level, min(identity, score), reason)
    maximum = maxed(image, dy, labels["max"])
    gray = card_swatch(image, dy, gray_card)
    green = card_swatch(image, dy, green_card)
    crop = image.crop(quote_box)
    quote, quality, issue = currency(crop, numeric["quote"], price=True)
    card, card_quality = None, 0.0
    max_background = card_swatch(image, dy, green_card, gradient=False) if maximum >= .82 else 0.0
    if max_background >= .90 and quote is None:
        card, card_quality = "fully upgraded", min(maximum, max_background)
        issue = "The tower displays Fully Upgraded! and has no next price."
    elif quote is not None:
        red = bool(ink_points(crop, unaffordable_ink))
        colored_green = bool(ink_points(crop, affordable_ink))
        if gray >= .94 and red and not colored_green:
            card, card_quality = "disabled", gray
        elif green >= .94 and colored_green and not red:
            card, card_quality = "enabled", green
        else:
            quote, quality, issue = None, 0.0, "The price and upgrade card did not agree."
    put("quote", quote_box, quote, min(identity, quality), issue)
    card_box = move(MAX_LABEL, -dy) if card == "fully upgraded" else move(REGIONS["card_top"], -dy)
    put("card", card_box, card, min(identity, card_quality), "" if card else "No reliable upgrade-card state was visible.")
    known_prices = cash is not None and quote is not None
    put("cash_covers_quote", (0, 0, 0, 0), cash >= quote if known_prices else None,
        min(fields["cash"].reading.quality, fields["quote"].reading.quality) if known_prices else 0.0,
        "" if known_prices else "A verified cash balance and next price are required.")
    return fields
