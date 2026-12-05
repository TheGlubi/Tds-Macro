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


def normalize(points):
    x0, y0 = min(x for x,_ in points), min(y for _,y in points)
    return {(x-x0,y-y0) for x,y in points}


@lru_cache(maxsize=1)
def reference_masks():
    def decode(rows):
        return {(x,y) for y,row in enumerate(rows) for x,pixel in enumerate(row) if pixel == "1"}
    asset = read_json(ASSETS/"masks.json")
    anchors = {name:decode(rows) for name,rows in asset["anchors"].items()}
    glyphs = {name:{symbol:[decode(rows) for rows in variants] for symbol,variants in alphabet.items()}
              for name,alphabet in asset["glyphs"].items()}
    return anchors, glyphs


def read_number(image, field, glyphs):
    region = REGIONS[field]
    crop = image.crop(region)
    points = ink_points(crop, quote_ink if field == "quote" else white)
    spans = list(glyph_spans(points))
    if not spans:
        return None, 0.0, "No numeric ink in the reading region."
    x_min, x_max = {"level":(79,81), "cash":(1536,1538), "quote":(108,113)}[field]
    if not x_min <= spans[0][0]+region[0] <= x_max or spans[-1][1] >= crop.width-1:
        return None, 0.0, "Unexpected start position or clipped numeric field."
    if any(right[0]-left[1] > (4 if field == "cash" else 5) for left,right in zip(spans,spans[1:])):
        return None, 0.0, "A gap interrupts the numeric field."
    if any(y <= 0 or y >= crop.height-1 for _,y in points):
        return None, 0.0, "Numeric ink reaches the edge of the reading region."

    characters, quality = [], 1.0
    for _,_,group in spans:
        glyph = normalize(group)
        ranked = sorted(((max(dice(glyph,variant) for variant in variants),char)
                         for char,variants in glyphs[field].items()), reverse=True)
        score, char = ranked[0]
        if score < .96 or (len(ranked) > 1 and score-ranked[1][0] < .08):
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
        return (int(text),quality,"") if text in ("0","1","2") else (None,quality,"Unsupported displayed level.")
    if not re.fullmatch(r"\$(?:0|[1-9][0-9]{0,2}(?:,[0-9]{3})*)",text):
        return None,quality,"Incomplete currency or invalid comma grouping."
    return int(text[1:].replace(",","")),quality,""


def inspect_operator(frame, viewport):
    """Read passive facts. There is no game state, selected slot, or dispatch in this result."""
    image = frame.image
    fields = {}

    def put(name, value, region, detector, quality, reason=""):
        fields[name] = Evidence(Reading(value,frame.id,frame.timestamp,region,detector,quality),reason)

    specs = {
        "operator": (REGIONS["heading"], "operator.heading.v1"),
        "level": (REGIONS["level"], "operator.glyph.level.v1"),
        "cash": (REGIONS["cash"], "operator.glyph.cash.v1"),
        "quote": (REGIONS["quote"], "operator.glyph.quote.v1"),
        "card": (REGIONS["card_top"], "operator.card.v1"),
        "cash_covers_quote": ((0,0,0,0), "operator.arithmetic.v1"),
    }
    settings = viewport.effective
    mismatches = [key for key in ("size","dpi","mode","language","ui_scale_percent")
                  if getattr(settings,key) != getattr(SUPPORTED,key)]
    frame_size = (frame.bounds[2]-frame.bounds[0],frame.bounds[3]-frame.bounds[1])
    if image.size != settings.size or frame_size != settings.size:
        mismatches.append("image/client geometry")
    if mismatches:
        reason = "Unsupported viewport: " + ", ".join(mismatches) + "."
        for name,(region,detector) in specs.items():
            put(name,None,region,detector,0.0,reason)
        return OperatorInspection(viewport,fields,reason)

    anchors, glyphs = reference_masks()

    def anchored(name, mask=white):
        return dice(ink_points(image.crop(REGIONS[name]),mask),anchors[name])

    operator_quality = min(anchored("heading"),anchored("panel_anchor"))
    operator = operator_quality >= .96
    put("operator","Operator" if operator else None,*specs["operator"],operator_quality,
        "" if operator else "Operator heading and panel marker were not both verified.")

    cash_anchor = anchored("cash_anchor",note_green)
    level_anchor = anchored("level_label")
    gates = {
        "cash": (cash_anchor >= .94, cash_anchor, "Cash icon did not match."),
        "level": (operator and level_anchor >= .96, min(operator_quality,level_anchor), "Operator panel or Level label did not match."),
        "quote": (operator, operator_quality, "Operator panel did not match."),
    }
    for name,(verified,quality,reason) in gates.items():
        if verified:
            value,score,issue = read_number(image,name,glyphs)
            put(name,value,*specs[name],min(score,quality),issue)
        else:
            put(name,None,*specs[name],quality,reason)

    swatches = [image.crop(REGIONS[key]).convert("RGB").get_flattened_data()
                for key in ("card_top","card_bottom")]
    def fraction(predicate):
        return min(sum(predicate(pixel) for pixel in swatch)/len(swatch) for swatch in swatches)

    green = fraction(lambda p: 75 <= p[1] <= 190 and p[1]-p[0] >= 44 and p[1]-p[2] >= 30)
    gray = fraction(lambda p: 85 <= min(p) <= 200 and max(p)-min(p) <= 10)
    light = [sum(sum(pixel) for pixel in swatch)/(3*len(swatch)) for swatch in swatches]
    card = None
    if operator and light[0]-light[1] >= 16:
        card = "enabled" if green >= .95 else "disabled" if gray >= .95 else None
    put("card",card,*specs["card"],max(green,gray) if operator else 0.0,
        "" if card else "Verified Operator panel and matching card-color swatches required.")

    cash, quote = (fields[name].reading for name in ("cash","quote"))
    known = cash.value is not None and quote.value is not None
    put("cash_covers_quote",cash.value >= quote.value if known else None,*specs["cash_covers_quote"],
        min(cash.quality,quote.quality) if known else 0.0,"" if known else "A verified balance and quote are required.")
    return OperatorInspection(viewport,fields,None)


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
