"""Inspect labeled full-client captures through the passive lifecycle."""
from datetime import datetime
import argparse
import json
from pathlib import Path

from .camera_calibration import load_camera_frame
from .profile import read_json
from .tds_dry_run import TEEHEE_PATH
from .tds_lifecycle import Lifecycle, approved_modifier_names, load_decoders


def replay_session(folder, calibration=None):
    setup = read_json(TEEHEE_PATH)["setup"]
    decoder = load_decoders(calibration) if calibration else None
    if calibration and (approval := calibration / "approved-modifiers.json").is_file():
        setup["modifiers"] = approved_modifier_names(approval, setup)
    tracker = Lifecycle(setup, decoder)
    pairs = sorted(folder.glob("*/capture.json"))
    if not pairs:
        raise ValueError("Choose an extracted session folder with client.png and capture.json pairs.")
    if len(pairs) > 120:
        raise ValueError("Choose a session with up to 120 captures.")
    previous = float("-inf")
    for index, manifest in enumerate(pairs, start=1):
        metadata = read_json(manifest)
        instant = datetime.fromisoformat(metadata["utc"])
        if instant.utcoffset() is None or instant.timestamp() <= previous:
            raise ValueError("Capture times must increase and include a timezone.")
        previous = instant.timestamp()
        frame = load_camera_frame(manifest.with_name("client.png"), frame_id=index, timestamp=previous)
        obs = tracker.recognize(frame)
        report = tracker.step(obs)
        yield {"capture": manifest.parent.name, "label": metadata.get("label"),
               "recognized_screen": obs.state if obs else None, "state": report.state,
               "proposal": report.proposal, "command": report.command, "evidence": report.evidence,
               "setup_verified": report.setup_verified, "outcome": report.outcome, "reward": report.reward}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", type=Path)
    parser.add_argument("--calibration", type=Path)
    args = parser.parse_args()
    try:
        results = list(replay_session(args.session, args.calibration))
    except (KeyError, TypeError, OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
