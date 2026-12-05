"""Score the passive reader locally on hand-labeled Game Monitor evidence."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import re
import sys

from PIL import Image

from tdsmacro.game_monitor import EVIDENCE_REGIONS, interpret
from tdsmacro.operator import SUPPORTED
from tdsmacro.profile import read_json
from tdsmacro.visual import Frame


SAMPLE = re.compile(r"sample-[0-9]{4}")
FIELDS = ("wave", "cash", "tower", "level", "quote", "card", "cash_covers_quote")


def labeled_split(path):
    data = read_json(path)
    references, validation = data["reference"], data["validation"]
    if (not isinstance(references, list) or not isinstance(validation, dict)
            or not references or not validation
            or any(not isinstance(sample, str) or not SAMPLE.fullmatch(sample)
                   for sample in [*references, *validation])
            or len(set(references)) != len(references) or set(references) & validation.keys()):
        raise ValueError("Use separate, nonempty reference and validation sample lists.")
    if any(not isinstance(labels, dict) or not labels or labels.keys() - set(FIELDS)
           for labels in validation.values()):
        raise ValueError("Validation rows must contain manually checked monitor fields.")
    for sample in validation.values():
        for name, value in sample.items():
            if value is not None and type(value) not in {
                "wave": (int, str), "cash": (int,), "tower": (str,), "level": (int,),
                "quote": (int,), "card": (str,), "cash_covers_quote": (bool,),
            }[name]:
                raise ValueError(f"Invalid truth value type for {name}.")
    return validation


def read_frame(folder, sample, index):
    metadata = read_json(folder / f"{sample}.json")
    settings = asdict(SUPPORTED)
    settings["size"] = list(SUPPORTED.size)
    if metadata["schema_version"] != 1 or metadata["viewport"] != settings:
        raise ValueError(f"{sample} uses unsupported capture settings.")
    if metadata["image"] != f"{sample}.png":
        raise ValueError(f"{sample} has an unexpected image name.")
    with Image.open(folder / metadata["image"], formats=("PNG",)) as source:
        # The app emits touching crops at y=0 and pads the bottom of shorter regions.
        expected_size = (sum(box[2]-box[0] for box in EVIDENCE_REGIONS.values()),
                         max(box[3]-box[1] for box in EVIDENCE_REGIONS.values()))
        if source.size != expected_size:
            raise ValueError(f"{sample} has unexpected crop dimensions.")
        sheet = source.convert("RGB")
    image = Image.new("RGB", SUPPORTED.size)
    x = 0
    for name, box in EVIDENCE_REGIONS.items():
        mapped = metadata["regions"][name]
        width, height = box[2]-box[0], box[3]-box[1]
        image_box = (x, 0, x+width, height)
        if mapped["client_box"] != list(box) or mapped["image_box"] != list(image_box):
            raise ValueError(f"{sample} has an unexpected {name} crop map.")
        image.paste(sheet.crop(image_box), box[:2])
        x += width
    return Frame(index, float(index), image, (0, 0, *SUPPORTED.size))


def summarize(pairs):
    total = len(pairs)
    known = sum(expected is not None for expected, _ in pairs)
    correct = sum(expected is not None and type(actual) is type(expected) and actual == expected
                  for expected, actual in pairs)
    missed = sum(expected is not None and actual is None for expected, actual in pairs)
    rejected = sum(expected is None and actual is None for expected, actual in pairs)
    false_readings = total - correct - missed - rejected
    emitted = total - missed - rejected

    def rate(count, denominator):
        return round(count / denominator, 4) if denominator else None

    return {
        "labeled": total, "readable": known, "correct_readings": correct,
        "false_readings": false_readings, "readable_but_unknown": missed,
        "correctly_unknown": rejected,
        "accuracy_when_reported": rate(correct, emitted),
        "accuracy_on_readable": rate(correct, known),
        "unknown_rate": rate(missed + rejected, total),
    }


def evaluate(folder, validation):
    pairs = {name: [] for name in FIELDS}
    for index, (sample, labels) in enumerate(validation.items(), start=1):
        fields = interpret(read_frame(folder, sample, index))
        for name, expected in labels.items():
            pairs[name].append((expected, fields[name].reading.value))
    return {"validation_frames": len(validation),
            "fields": {name: summarize(values) for name, values in pairs.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence_dir", type=Path)
    parser.add_argument("manual_labels", type=Path)
    args = parser.parse_args()
    try:
        report = evaluate(args.evidence_dir, labeled_split(args.manual_labels))
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    json.dump(report, sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
