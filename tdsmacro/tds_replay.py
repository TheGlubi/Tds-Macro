"""Replay Game Monitor sample pairs locally through the passive strategy reader."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime
import json
from pathlib import Path
import re

from PIL import Image

from .game_monitor import EVIDENCE_LIMIT, EVIDENCE_REGIONS, redact_portrait, interpret
from .operator import SUPPORTED
from .profile import read_json
from .tds_dry_run import DryRun, DryRunReport
from .visual import Frame


SAMPLE = re.compile(r"sample-[0-9]{4}")
SHEET_SIZE = (sum(box[2]-box[0] for box in EVIDENCE_REGIONS.values()),
              max(box[3]-box[1] for box in EVIDENCE_REGIONS.values()))


def read_sample(folder, sample):
    if not SAMPLE.fullmatch(sample):
        raise ValueError("Expected a Game Monitor sample name.")
    metadata = read_json(folder / f"{sample}.json")
    settings = asdict(SUPPORTED)
    settings["size"] = list(SUPPORTED.size)
    if metadata["schema_version"] != 1 or metadata["viewport"] != settings:
        raise ValueError(f"{sample} uses unsupported capture settings.")
    if metadata["image"] != f"{sample}.png":
        raise ValueError(f"{sample} has an unexpected image name.")
    rect = metadata["client_rect"]
    if (not isinstance(rect, list) or len(rect) != 4 or any(type(n) is not int for n in rect)
            or (rect[2]-rect[0], rect[3]-rect[1]) != SUPPORTED.size):
        raise ValueError(f"{sample} has invalid client geometry.")
    with Image.open(folder / metadata["image"], formats=("PNG",)) as source:
        if source.size != SHEET_SIZE:
            raise ValueError(f"{sample} has unexpected crop dimensions.")
        sheet = source.convert("RGB")

    mapping = {}
    x = 0
    for name, box in EVIDENCE_REGIONS.items():
        mapped = metadata["regions"][name]
        width, height = box[2]-box[0], box[3]-box[1]
        image_box = (x, 0, x+width, height)
        if mapped["client_box"] != list(box) or mapped["image_box"] != list(image_box):
            raise ValueError(f"{sample} has an unexpected {name} crop map.")
        mapping[name] = image_box
        x += width
    time = datetime.fromisoformat(metadata["utc"])
    if time.utcoffset() is None:
        raise ValueError(f"{sample} needs a timestamp with a timezone.")
    return sheet, mapping, time


def redact_sample(sheet, mapping):
    tower_box = mapping["tower_panel"]
    crop = sheet.crop(tower_box)
    redact_portrait(crop)
    sheet.paste(crop, tower_box[:2])


def frame_from_sample(sheet, mapping, index, seconds):
    image = Image.new("RGB", SUPPORTED.size)
    for name, box in EVIDENCE_REGIONS.items():
        image.paste(sheet.crop(mapping[name]), box[:2])
    return Frame(index, seconds, image, (0, 0, *SUPPORTED.size))


def read_frame(folder, sample, index):
    sheet, mapping, _ = read_sample(folder, sample)
    redact_sample(sheet, mapping)
    return frame_from_sample(sheet, mapping, index, float(index))


@dataclass(frozen=True)
class ReplaySample:
    name: str
    seconds: float
    fields: dict
    strategy: DryRunReport


def replay(folder: Path, *, cancelled=lambda: False):
    pngs = {p.stem for p in folder.glob("sample-*.png") if SAMPLE.fullmatch(p.stem)}
    manifests = {p.stem for p in folder.glob("sample-*.json") if SAMPLE.fullmatch(p.stem)}
    if not pngs or pngs != manifests or len(pngs) > EVIDENCE_LIMIT:
        raise ValueError("Choose a recording folder with matching sample PNG and JSON files.")
    dry_run = DryRun()
    start = previous = None
    for index, name in enumerate(sorted(pngs), start=1):
        if cancelled():
            return
        sheet, mapping, stamp = read_sample(folder, name)
        if previous is not None and stamp < previous:
            raise ValueError(f"{name} precedes the previous capture timestamp.")
        start = start or stamp
        previous = stamp
        seconds = (stamp-start).total_seconds()
        redact_sample(sheet, mapping)
        frame = frame_from_sample(sheet, mapping, index, seconds)
        fields = interpret(frame)
        yield ReplaySample(name, seconds, fields, dry_run.observe(frame, fields, hud_only=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence_dir", type=Path)
    parser.add_argument("--frames", action="store_true", help="Include individual readings and strategy checks.")
    args = parser.parse_args()
    try:
        samples = list(replay(args.evidence_dir))
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    output = {
        "samples": len(samples),
        "duration_seconds": round(samples[-1].seconds, 3),
        "known_fields": Counter(name for item in samples for name, evidence in item.fields.items()
                                if evidence.reading.value is not None),
        "proposals": Counter(item.strategy.action for item in samples),
        "confirmed_strategy_steps": samples[-1].strategy.observed_steps,
        "dispatch": False,
    }
    if args.frames:
        output["frames"] = [
            {"sample": item.name, "seconds": item.seconds,
             "readings": {name: evidence.reading.value for name, evidence in item.fields.items()},
             "strategy": asdict(item.strategy)}
            for item in samples
        ]
    print(json.dumps(output, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
