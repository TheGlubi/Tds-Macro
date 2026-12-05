"""Accelerated pixel-driven endurance test with periodic recognized disconnects."""
import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from test_offline import Harness  # noqa: E402


def resources(seconds, engine, journal):
    proc = Path("/proc/self")
    rss = None
    fds = None
    if proc.exists():
        rss = int((proc/"statm").read_text().split()[1])*os.sysconf("SC_PAGE_SIZE")//1024
        fds = len(list((proc/"fd").iterdir()))
    return {"simulated_seconds":round(seconds), "rss_kib":rss, "fds":fds,
            "threads":threading.active_count(), "wins":engine.wins,
            "interruptions":engine.interrupted, "retained_frames":len(list(journal.folder.glob("*.png")))}


def run(directory, seconds):
    h = Harness(directory, "normal", repeat=True)
    begin = h.now
    wall = time.monotonic()
    next_sample = 0
    samples = []
    injected_for_win = None
    while h.now-begin < seconds and not h.engine.done:
        # The harness is the failure oracle only. The runner still consumes rendered frames.
        if (h.model.state == "InMatch" and h.model.wave == 2 and h.engine.wins % 7 == 2
                and h.engine.wins != injected_for_win):
            h.model.state = "Reconnecting"
            injected_for_win = h.engine.wins
        h.tick()
        # The unit harness keeps all fake inputs for debugging. Real input is not retained in memory.
        if len(h.sent) > 300:
            del h.sent[:-100]
        elapsed = h.now-begin
        if elapsed >= next_sample:
            samples.append(resources(elapsed, h.engine, h.journal))
            next_sample += seconds/4
    samples.append(resources(h.now-begin, h.engine, h.journal))
    report = {
        "speed": "accelerated mock clock using rendered frames and fake pointer",
        "wall_seconds":round(time.monotonic()-wall, 2),
        "goal_seconds":seconds, "state":h.engine.state, "note":h.engine.note, "samples":samples,
    }
    print(json.dumps(report,indent=2), flush=True)
    passed = (not h.engine.done and h.engine.wins > 0 and h.engine.interrupted > 0
              and max(sample["retained_frames"] for sample in samples) <= 30)
    if os.name == "posix" and all(sample["rss_kib"] is not None for sample in samples):
        passed &= samples[-1]["rss_kib"]-samples[1]["rss_kib"] < 32768
        passed &= samples[0]["fds"] == samples[-1]["fds"]
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=7200)
    args = parser.parse_args()
    if args.seconds < 120:
        parser.error("Use at least 120 simulated seconds to exercise repeated failures.")
    with TemporaryDirectory(prefix="tds-soak-") as directory:
        success = run(directory, args.seconds)
    raise SystemExit(0 if success else 1)
