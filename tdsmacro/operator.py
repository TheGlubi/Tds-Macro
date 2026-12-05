"""Passive pixel reader for one calibrated TDS Operator viewport."""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from functools import lru_cache
from hashlib import file_digest
from itertools import groupby
import json
from pathlib import Path
import re
import time

from PIL import Image

from .calibration import Viewport
from .profile import read_json
from .visual import Frame, Reading


ASSETS = Path(__file__).with_name("operator_assets")
ANNOTATION = ASSETS / "viewport-correction.json"
SUPPORTED = Viewport((2560, 1440), 96, "fullscreen", "en", 100)
REGIONS = {
    "heading": (85, 461, 231, 494),
    "panel_anchor": (291, 440, 318, 480),
    "level_label": (33, 676, 77, 696),
    "level": (77, 676, 96, 696),
    "cash_anchor": (1507, 1363, 1521, 1381),
    "cash": (1533, 1365, 1617, 1386),
    "quote": (101, 790, 226, 821),
    "card_top": (240, 754, 267, 766),
    "card_bottom": (239, 815, 280, 826),
}


@dataclass(frozen=True)
class CaptureViewport:
    declared: Viewport
    effective: Viewport
    correction: str | None = None


def load_viewport(image_path, metadata_path, annotation_path=ANNOTATION):
    """A digest scopes the mode correction only. The pixel reader takes no paths or hashes."""
    try:
        meta = read_json(metadata_path)
        settings = meta["viewport"]
        declared = Viewport(tuple(settings["size"]), settings["dpi"], settings["mode"],
                            settings["language"], settings["ui_scale_percent"])
        rect = meta["client_rect"]
        if (len(rect) != 4 or any(type(n) is not int for n in rect)
                or (rect[2]-rect[0], rect[3]-rect[1]) != declared.size):
            raise ValueError("Client rectangle does not match the viewport size.")
    except (KeyError, TypeError) as error:
        raise ValueError("Capture JSON is missing viewport or client geometry.") from error
    if not annotation_path or declared.mode == SUPPORTED.mode:
        return CaptureViewport(declared, declared)
    annotation = read_json(annotation_path)
    if (not isinstance(annotation, dict) or annotation.get("schema_version") != 1
            or annotation.get("declared_mode") != "windowed" or annotation.get("effective_mode") != "fullscreen"
            or not isinstance(annotation.get("image_sha256"), list)
            or not isinstance(annotation.get("source"), str)):
        raise ValueError("Invalid fullscreen correction annotation.")
    if declared.mode == annotation["declared_mode"]:
        with image_path.open("rb") as image:
            digest = file_digest(image, "sha256").hexdigest()
        if digest in annotation["image_sha256"]:
            effective = Viewport(declared.size, declared.dpi, annotation["effective_mode"],
                                 declared.language, declared.ui_scale_percent)
            return CaptureViewport(declared, effective, annotation["source"])
    return CaptureViewport(declared, declared)


@dataclass(frozen=True)
class Evidence:
    reading: Reading
    reason: str


@dataclass(frozen=True)
class OperatorInspection:
    viewport: CaptureViewport
    fields: dict[str, Evidence]
    rejection: str | None

    def as_dict(self):
        return {**asdict(self), "dispatch_allowed": False}


@dataclass(frozen=True)
class PanelReference:
    name: str
    regions: dict[str, tuple[int, int, int, int]]
    anchors: dict[str, set]


def white(pixel):
    return min(pixel) > 183 and max(pixel)-min(pixel) < 30


def note_green(pixel):
    r,g,b = pixel
    return g >= 75 and g-r >= 18 and g-b >= 30


def quote_ink(pixel):
    r,g,b = pixel
    return ((g >= 170 and g-r >= 60 and g-b >= 85)
            or (r >= 175 and r-g >= 65 and r-b >= 65))


def ink_points(image, mask):
    rgb = image.convert("RGB")
    return {(index % rgb.width, index // rgb.width) for index,pixel in enumerate(rgb.get_flattened_data()) if mask(pixel)}


def dice(first, second):
    total = len(first)+len(second)
    return 2*len(first & second)/total if total else 0.0


def glyph_spans(points):
    columns = sorted({x for x,_ in points})
    for _, run in groupby(enumerate(columns), lambda item: item[1]-item[0]):
        group = [x for _,x in run]
        left, right = group[0], group[-1]+1
        yield left, right, {(x,y) for x,y in points if left <= x < right}


def connected_glyphs(points):
    remaining = set(points)
    groups = []
    while remaining:
        group = [remaining.pop()]
        for x, y in group:
            for neighbor in ((x-1, y), (x+1, y), (x, y-1), (x, y+1)):
                if neighbor in remaining:
                    remaining.remove(neighbor)
                    group.append(neighbor)
        groups.append(set(group))
    return sorted(groups, key=lambda group: min(x for x, _ in group))


def normalize(points):
    x0, y0 = min(x for x,_ in points), min(y for _,y in points)
    return {(x-x0,y-y0) for x,y in points}


def decode_mask(rows):
    return {(x,y) for y,row in enumerate(rows) for x,pixel in enumerate(row) if pixel == "1"}


@lru_cache(maxsize=1)
def monitor_masks():
    return read_json(ASSETS / "monitor-masks.json")


def decode_alphabet(data):
    return {key: [decode_mask(rows) for rows in variants] for key, variants in data.items()}


@lru_cache(maxsize=1)
def reference_masks():
    asset = read_json(ASSETS/"masks.json")
    anchors = {name:decode_mask(rows) for name,rows in asset["anchors"].items()}
    glyphs = {name: decode_alphabet(alphabet) for name, alphabet in asset["glyphs"].items()}
    return anchors, glyphs


def match_glyph(points, alphabet, threshold=.96, margin=.08):
    glyph = normalize(points)
    ranked = sorted(((max(dice(glyph, variant) for variant in variants), char)
                     for char, variants in alphabet.items()), reverse=True)
    if not ranked:
        return None, 0.0
    score, char = ranked[0]
    if score < threshold or (len(ranked) > 1 and score-ranked[1][0] < margin):
        return None, score
    return char, score


def read_number(image, field, glyphs, region=None):
    crop = image.crop(region or REGIONS[field]).convert("RGB")
    points = ink_points(crop, quote_ink if field == "quote" else white)
    spans = list(glyph_spans(points))
    if not spans:
        return None, 0.0, "No numeric ink in the reading region."
    x_min, x_max = {"level": (2, 4), "cash": (3, 5), "quote": (7, 12)}[field]
    if not x_min <= spans[0][0] <= x_max or spans[-1][1] >= crop.width-1:
        return None, 0.0, "Unexpected start position or clipped numeric field."
    if any(right[0]-left[1] > (4 if field == "cash" else 5) for left,right in zip(spans,spans[1:])):
        return None, 0.0, "A gap interrupts the numeric field."
    if any(y <= 0 or y >= crop.height-1 for _,y in points):
        return None, 0.0, "Numeric ink reaches the edge of the reading region."

    characters, quality = [], 1.0
    for _,_,group in spans:
        char, score = match_glyph(group, glyphs[field])
        if char is None:
            return None, score, "A glyph is incomplete, ambiguous or outside the reference alphabet."
        characters.append(char)
        quality = min(quality, score)

    # A clipped fill can leave its dark outline behind. Reject orphan strokes after the last glyph.
    if field != "level":
        pixels = crop.load()
        first_y, last_y = min(y for _,y in points), max(y for _,y in points)
        if any(sum(max(pixels[x,y]) <= 40 for y in range(first_y,last_y+1)) >= 4
               for x in range(spans[-1][1]+4, crop.width-1)):
            return None, quality, "Unmatched outline after the last glyph."
    text = "".join(characters)
    if field == "level":
        return (int(text),quality,"") if re.fullmatch(r"[0-9]", text) else (None,quality,"Unsupported displayed level.")
    if not re.fullmatch(r"\$(?:0|[1-9][0-9]{0,2}(?:,[0-9]{3})*)",text):
        return None,quality,"Incomplete currency or invalid comma grouping."
    return int(text[1:].replace(",","")),quality,""


def viewport_mismatches(frame, settings):
    mismatches = [key for key in ("size", "dpi", "mode", "language", "ui_scale_percent")
                  if getattr(settings, key) != getattr(SUPPORTED, key)]
    left, top, right, bottom = frame.bounds
    if frame.image.size != settings.size or (right-left, bottom-top) != settings.size:
        mismatches.append("image/client geometry")
    return mismatches


@lru_cache(maxsize=1)
def operator_reference():
    anchors, _ = reference_masks()
    return PanelReference("Operator", REGIONS, anchors)


def inspect_panels(frame, viewport, panels):
    """Read passive facts. There is no game state, selected slot, or dispatch in this result."""
    image = frame.image
    fields = {}

    def put(name, value, region, detector, quality, reason=""):
        fields[name] = Evidence(Reading(value,frame.id,frame.timestamp,region,detector,quality),reason)

    specs = {
        "tower": (REGIONS["heading"], "tds.heading.v1"),
        "level": (REGIONS["level"], "tds.glyph.level.v1"),
        "cash": (REGIONS["cash"], "tds.glyph.cash.v1"),
        "quote": (REGIONS["quote"], "tds.glyph.quote.v1"),
        "card": (REGIONS["card_top"], "tds.card.v1"),
        "cash_covers_quote": ((0,0,0,0), "tds.arithmetic.v1"),
    }
    mismatches = viewport_mismatches(frame, viewport.effective)
    if mismatches:
        reason = "Unsupported viewport: " + ", ".join(mismatches) + "."
        for name,(region,detector) in specs.items():
            put(name,None,region,detector,0.0,reason)
        return OperatorInspection(viewport,fields,reason)

    anchors, glyphs = reference_masks()

    def anchored(name, regions, references, mask=white):
        return dice(ink_points(image.crop(regions[name]), mask), references[name])

    candidates = [(min(anchored("heading", panel.regions, panel.anchors),
                       anchored("panel_anchor", panel.regions, panel.anchors)), panel) for panel in panels]
    matches = [(score, panel) for score, panel in candidates if score >= .96]
    selected = matches[0][1] if len(matches) == 1 else None
    panel_quality = max((score for score, _ in candidates), default=0.0)
    issue = "More than one tower panel matched." if matches else "No calibrated tower heading and panel marker matched."
    regions = selected.regions if selected else REGIONS
    put("tower", selected.name if selected else None, regions["heading"], specs["tower"][1], panel_quality,
        "" if selected else issue)

    cash_anchor = anchored("cash_anchor", REGIONS, anchors, note_green)
    level_anchor = anchored("level_label", regions, selected.anchors) if selected else 0.0
    gates = {
        "cash": (cash_anchor >= .94, cash_anchor, "Cash icon did not match."),
        "level": (selected and level_anchor >= .96, min(panel_quality,level_anchor), "Tower panel or Level label did not match."),
        "quote": (selected, panel_quality, "Tower panel did not match."),
    }
    for name,(verified,quality,reason) in gates.items():
        region = REGIONS["cash"] if name == "cash" else regions[name]
        if verified:
            value,score,issue = read_number(image, name, glyphs, region)
            put(name,value,region,specs[name][1],min(score,quality),issue)
        else:
            put(name,None,region,specs[name][1],quality,reason)

    swatches = [image.crop(regions[key]).convert("RGB").get_flattened_data()
                for key in ("card_top","card_bottom")]
    def fraction(predicate):
        return min(sum(predicate(pixel) for pixel in swatch)/len(swatch) for swatch in swatches)

    green = fraction(lambda p: 75 <= p[1] <= 190 and p[1]-p[0] >= 44 and p[1]-p[2] >= 30)
    gray = fraction(lambda p: 85 <= min(p) <= 200 and max(p)-min(p) <= 10)
    light = [sum(sum(pixel) for pixel in swatch)/(3*len(swatch)) for swatch in swatches]
    card = None
    if selected and light[0]-light[1] >= 16:
        card = "enabled" if green >= .95 else "disabled" if gray >= .95 else None
    put("card",card,regions["card_top"],specs["card"][1],max(green,gray) if selected else 0.0,
        "" if card else "A verified tower panel and matching card-color swatches are required.")

    cash, quote = (fields[name].reading for name in ("cash","quote"))
    known = cash.value is not None and quote.value is not None
    put("cash_covers_quote",cash.value >= quote.value if known else None,*specs["cash_covers_quote"],
        min(cash.quality,quote.quality) if known else 0.0,"" if known else "A verified balance and quote are required.")
    return OperatorInspection(viewport,fields,None)


def inspect_operator(frame, viewport):
    result = inspect_panels(frame, viewport, (operator_reference(),))
    fields = {"operator" if name == "tower" else name: evidence for name, evidence in result.fields.items()}
    return OperatorInspection(viewport, fields, result.rejection)


def inspect_file(image_path, metadata_path=None, annotation_path=ANNOTATION):
    viewport = load_viewport(image_path,metadata_path or image_path.with_name("capture.json"),annotation_path)
    with Image.open(image_path) as original:
        if original.width*original.height > 20_000_000:
            raise ValueError("Screenshot exceeds the image size limit.")
        image = original.convert("RGB")
    stamp = time.monotonic()
    return inspect_operator(Frame(1,stamp,image,(0,0,*image.size)),viewport)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image",type=Path)
    parser.add_argument("--metadata",type=Path)
    parser.add_argument("--annotation",type=Path,default=ANNOTATION)
    parser.add_argument("--uncorrected",action="store_true",help="Validate the raw capture mode without annotation.")
    args = parser.parse_args()
    try:
        result = inspect_file(args.image,args.metadata,None if args.uncorrected else args.annotation)
    except (OSError,ValueError,Image.DecompressionBombError) as error:
        parser.exit(1,f"{error}\n")
    print(json.dumps(result.as_dict(),indent=2))
    return int(result.rejection is not None)


if __name__ == "__main__":
    raise SystemExit(main())
