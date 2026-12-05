"""Supervised wall-clock endurance run on a dedicated desktop."""
import argparse
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import tkinter as tk

from tdsmacro.app import App
from tdsmacro.desktop import configure_dpi
from tdsmacro.endurance import Health, resource_result, resources
from tdsmacro.profile import read_json, write_json


def run(directory, total, interval, report, heartbeat):
    configure_dpi()
    root = tk.Tk()
    app = App(root, directory)
    app.repeat.set(True)
    root.geometry("1140x760+70+55")
    root.update()
    started = time.monotonic()
    health = Health(started)
    next_sample, next_heartbeat = 0, 0
    samples = []
    last_fault_win = None
    finished = False
    ui_pulse = started
    closing_ui = threading.Event()

    def request_stop_if_ui_stalls():
        while not closing_ui.wait(.25):
            if time.monotonic()-ui_pulse > 4:
                if app.engine is not None:
                    app.engine.arbiter.fail("Native endurance UI stopped responding.")
                return

    guard = threading.Thread(target=request_stop_if_ui_stalls,daemon=True,name="endurance-ui-guard")
    guard.start()

    def poll():
        nonlocal next_sample, next_heartbeat, last_fault_win, finished, ui_pulse
        now = ui_pulse = time.monotonic()
        elapsed = now-started
        if elapsed >= next_heartbeat:
            try:
                write_json(heartbeat, {"elapsed":elapsed})
            except PermissionError:
                # Retry on the next tick if a Windows reader briefly holds the file.
                pass
            else:
                next_heartbeat = elapsed+.5
        engine, worker = app.engine, app.worker
        if engine is None:
            if elapsed < 8:
                root.after(100,poll)
                return
            write_json(report,{"target_seconds":total,"complete":False,"failure":"Engine never initialized.",
                               "resource_growth":"unavailable","samples":[]})
            app.close()
            return
        observation = engine.last
        wave = observation.get("wave") if observation else None
        progress = (engine.generation, wave, len(engine.completed), engine.wins, engine.losses, engine.interrupted)
        frame, captured = worker.capture_health if worker else (-1,None)
        results = engine.wins+engine.losses+engine.interrupted
        failure = health.check(now,worker=bool(worker and worker.is_alive() and not engine.done),
                               state=engine.state,frame=frame,captured=captured,progress=progress,results=results)
        if engine.done:
            failure = f"Runner stopped: {engine.note}"
        if not failure and app.range and engine.state == "InMatch":
            model = app.range.model
            if model.state == "InMatch":
                model.scenario = "defeat" if engine.generation % 6 == 0 else "normal"
                if model.wave == 2 and engine.wins % 7 == 2 and engine.wins != last_fault_win:
                    # Fault oracle only. The runner still consumes screenshots.
                    model.state = "Reconnecting"
                    last_fault_win = engine.wins
        closing = bool(failure or elapsed >= total)
        if elapsed >= next_sample or closing:
            snapshot = {
                **resources(), "elapsed_seconds":round(elapsed,2), "state":engine.state,
                "worker_alive":bool(worker and worker.is_alive()), "capture_id":frame,
                "capture_age_seconds":round(now-captured,3) if captured is not None else None,
                "last_progress_age_seconds":round(now-health.progress_at,3) if health.progress_at is not None else None,
                "threads":threading.active_count(), "wins":engine.wins, "losses":engine.losses,
                "interruptions":engine.interrupted, "retained_frames":len(list(app.journal.folder.glob("*.png"))),
            }
            samples.append(snapshot)
            print(json.dumps(snapshot),flush=True)
            next_sample = elapsed+interval
            growth = resource_result(samples)
            if closing and not failure:
                if not all((engine.wins,engine.losses,engine.interrupted)):
                    failure = "Expected mock victory, defeat and injected disconnect were not all observed."
                elif growth == "failed":
                    failure = "Memory or open-resource growth exceeded the limit."
            finished = closing and not failure
            write_json(report,{"target_seconds":total,"complete":finished,"failure":failure,
                               "resource_growth":growth,"samples":samples,"last_status":engine.note})
        if closing:
            app.close()
        else:
            root.after(100,poll)

    root.after(150,app.start)
    root.after(250,poll)
    try:
        root.mainloop()
    finally:
        closing_ui.set()
        guard.join(.5)
    return finished


def supervise(command, heartbeat, report, total, *, startup_limit=15, ui_limit=6):
    process = subprocess.Popen(command)
    started = last = time.monotonic()
    sequence = None
    failure = None
    try:
        while process.poll() is None:
            now = time.monotonic()
            try:
                tick = read_json(heartbeat)["elapsed"]
            except (OSError, ValueError, KeyError):
                tick = None
            if tick is not None and tick != sequence:
                sequence, last = tick, now
            if now-last > (startup_limit if sequence is None else ui_limit):
                failure = "Native UI heartbeat timed out."
                break
            if now-started > total+startup_limit+ui_limit:
                failure = "Native run exceeded its independent wall-clock deadline."
                break
            time.sleep(.1)
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    if failure:
        try:
            previous = read_json(report)
        except (OSError, ValueError):
            previous = {"target_seconds":total,"samples":[]}
        write_json(report,{**previous,"complete":False,"failure":failure,"resource_growth":"unavailable"})
        print(failure,file=sys.stderr)
        return 1
    if process.returncode == 0 and read_json(report).get("complete") is not True:
        print("Native worker exited without a passing result.",file=sys.stderr)
        return 1
    return process.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds",type=int,default=7200)
    parser.add_argument("--sample-interval",type=int,default=60)
    parser.add_argument("--report",type=Path,required=True)
    parser.add_argument("--worker-heartbeat",type=Path,help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.seconds < 120 or args.sample_interval < 1:
        parser.error("Specify at least 120 seconds and a positive sample interval.")
    with TemporaryDirectory(prefix="tds-desktop-soak-") as temp:
        directory = Path(temp)
        if args.worker_heartbeat:
            return 0 if run(directory,args.seconds,args.sample_interval,args.report,args.worker_heartbeat) else 1
        write_json(args.report,{"target_seconds":args.seconds,"complete":False,"samples":[]})
        heartbeat = directory/"heartbeat.json"
        return supervise([sys.executable,__file__,*sys.argv[1:],"--worker-heartbeat",str(heartbeat)],
                         heartbeat,args.report,args.seconds)


if __name__ == "__main__":
    raise SystemExit(main())
