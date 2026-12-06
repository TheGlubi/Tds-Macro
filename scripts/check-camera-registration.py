"""Measure camera projections against manually marked terrain points."""
import argparse
import json
from math import dist
from pathlib import Path
from statistics import mean, median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tdsmacro.camera_calibration import load_camera_frame
from tdsmacro.camera_registration import DynamicCamera
from tdsmacro.profile import read_json


def measure(session, annotations):
    views = annotations["views"]
    reference = annotations["reference"]
    labels = annotations["annotations"]

    def frame(view):
        if Path(view).name != view or view in ("", ".", ".."):
            raise ValueError("Each view must name a directory directly inside the evidence session.")
        return load_camera_frame(session / view / "client.png")

    areas = annotations["surfaces"]
    marks = {name: (row["surface"], *row["points"][reference]) for name, row in labels.items()}
    camera = DynamicCamera.from_frame(frame(reference), areas, marks, marks)
    results = []
    for view in views:
        outcome = camera.register(frame(view))
        rows = {}
        errors = []
        for name, label in labels.items():
            expected = label["points"][view]
            point = outcome.points.get(name)
            error = dist(expected, point) if expected is not None and point is not None else None
            if error is not None:
                errors.append(error)
            rows[name] = {"manual": expected, "projected": point, "error_px": round(error, 2) if error is not None else None,
                          "withheld": outcome.rejected.get(name)}
        results.append({
            "view": view,
            "manual_points": sum(row["manual"] is not None for row in rows.values()),
            "scored_points": len(errors),
            "projected_without_manual_correspondence": sum(row["projected"] is not None and row["manual"] is None
                                                           for row in rows.values()),
            "mean_px": round(mean(errors), 2) if errors else None,
            "median_px": round(median(errors), 2) if errors else None,
            "max_px": round(max(errors), 2) if errors else None,
            "surfaces": [{"name": fit.name, "candidates": fit.candidates, "inliers": fit.inliers,
                          "registered": fit.matrix is not None, "reason": fit.reason} for fit in outcome.surfaces],
            "points": rows,
        })
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", type=Path, help="Folder containing the five capture directories.")
    parser.add_argument("--annotations", type=Path, default=Path(__file__).resolve().parents[1]
                        / "docs/cataclysm-camera-annotations.json")
    args = parser.parse_args()
    try:
        results = measure(args.session, read_json(args.annotations))
    except (KeyError, TypeError, OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    json.dump(results, sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
