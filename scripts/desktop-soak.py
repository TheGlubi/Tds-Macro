"""Wall-clock endurance test of the real desktop runner on a dedicated display."""
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import tkinter as tk

from tdsmacro.app import App
from tdsmacro.desktop import configure_dpi


def sample(app, elapsed):
    proc = Path("/proc/self")
    rss, fds = None, None
    if proc.exists():
        rss = int((proc/"statm").read_text().split()[1])*os.sysconf("SC_PAGE_SIZE")//1024
        fds = len(list((proc/"fd").iterdir()))
    engine = app.engine
    return {
        "elapsed_seconds":round(elapsed, 1), "state":engine.state, "rss_kib":rss,
        "fds":fds, "threads":threading.active_count(), "wins":engine.wins,
        "losses":engine.losses, "interruptions":engine.interrupted,
        "retained_frames":len(list(app.journal.folder.glob("*.png"))),
    }


def run(directory, total, interval, report):
    configure_dpi()
    root = tk.Tk()
    app = App(root, directory)
    app.repeat.set(True)
    root.geometry("1140x760+70+55")
    root.update()
    started = time.monotonic()
    next_sample = 0
    samples = []
    last_fault_win = None
    finished = False

    def poll():
        nonlocal next_sample, last_fault_win, finished
        engine = app.engine
        elapsed = time.monotonic()-started
        if engine is None:
            root.after(100, poll)
            return
        state = engine.state
        if app.range and state == "InMatch":
            model = app.range.model
            if model.state == "InMatch":
                model.scenario = "defeat" if engine.generation % 6 == 0 else "normal"
                if (model.wave == 2 and engine.wins % 7 == 2 and engine.wins != last_fault_win):
                    # Fault oracle only. No readings or engine decisions are injected.
                    model.state = "Reconnecting"
                    last_fault_win = engine.wins
        if elapsed >= next_sample or elapsed >= total or engine.done:
            snapshot = sample(app, elapsed)
            samples.append(snapshot)
            next_sample += interval
            print(json.dumps(snapshot), flush=True)
            report.write_text(json.dumps({"target_seconds":total,"complete":False,"samples":samples},indent=2)+"\n")
        if elapsed >= total or engine.done:
            finished = elapsed >= total and not engine.done and engine.wins > 0 and engine.losses > 0 and engine.interrupted > 0
            if len(samples) > 2 and samples[-1]["rss_kib"] is not None:
                finished &= samples[-1]["rss_kib"]-samples[1]["rss_kib"] < 32768
                finished &= abs(samples[-1]["fds"]-samples[1]["fds"]) <= 3
            report.write_text(json.dumps({"target_seconds":total,"complete":finished,"samples":samples,
                                          "last_status":engine.note},indent=2)+"\n")
            app.close()
        else:
            root.after(100, poll)

    root.after(150,app.start)
    root.after(250,poll)
    root.mainloop()
    return finished


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=7200)
    parser.add_argument("--sample-interval", type=int, default=300)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if args.seconds < 120 or args.sample_interval < 1:
        parser.error("Specify at least 120 seconds and a positive sample interval.")
    with TemporaryDirectory(prefix="tds-desktop-soak-") as path:
        success = run(Path(path),args.seconds,args.sample_interval,args.report)
    raise SystemExit(0 if success else 1)
