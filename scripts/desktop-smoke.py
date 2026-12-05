"""Exercise the desktop through real captures and OS input on a dedicated display."""
import argparse
import ctypes as C
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import tkinter as tk

from tdsmacro.app import App, NAV
from tdsmacro.desktop import X11, capture_pixels, configure_dpi


def execute(directory, scenario, expected, *, scale, timeout, screenshots=None, stop=False):
    configure_dpi()
    root = tk.Tk()
    root.tk.call("tk","scaling",scale)
    app = App(root, Path(directory))
    root.geometry("1140x760+70+55")
    app.scenario.set(scenario)
    app.repeat.set(False)
    root.update()
    if screenshots:
        screenshots.mkdir(parents=True, exist_ok=True)
        for page in NAV:
            app.show(page)
            root.update()
            x,y = root.winfo_rootx(),root.winfo_rooty()
            capture_pixels((x,y,x+root.winfo_width(),y+root.winfo_height())).save(
                screenshots / f"{page.lower()}-{scale}.png")
        app.show("Dashboard")
    now = time.monotonic()
    stopped_at = None
    send_key = None
    native = None
    report = {}

    def hotkey(pressed):
        nonlocal native, send_key
        if sys.platform == "win32":
            C.windll.user32.keybd_event(0x77, 0, 0 if pressed else 2, 0)
        else:
            if native is None:
                native = X11()
                send_key = native.test.XTestFakeKeyEvent
                send_key.argtypes = [C.c_void_p, C.c_uint, C.c_int, C.c_ulong]
                send_key.restype = C.c_int
            send_key(native.display, native.stop_code, int(pressed), 0)
            native.x.XSync(native.display, 0)

    def poll():
        nonlocal stopped_at
        engine = app.engine
        if stop and engine and engine.state == "InMatch" and stopped_at is None:
            # Exercise the independent watchdog, even without Tk event bindings.
            app.range.window.unbind("<F8>")
            app.root.unbind("<F8>")
            stopped_at = time.monotonic()
            hotkey(True)
        if engine and engine.done:
            report.update(state=engine.state, note=engine.note, matches=app.journal.history(),
                          duration=round(time.monotonic()-now, 2))
            if stopped_at is not None:
                report["stop_observed_ms"] = round(1000*(time.monotonic()-stopped_at), 2)
                hotkey(False)
            if screenshots and engine.last:
                engine.last.frame.image.save(screenshots / f"range-{scenario}-{scale}.png")
            app.close()
        elif time.monotonic()-now > timeout:
            report.update(state="Timed out", note=engine.note if engine else "Could not start.")
            if stopped_at is not None:
                hotkey(False)
            app.close()
        else:
            root.after(20, poll)

    root.after(150, app.start)
    root.after(180, poll)
    root.mainloop()
    if native is not None:
        native.close()
    print(f"{scenario} / scale {scale}: {report}", flush=True)
    if report.get("state") != expected:
        return False
    if stop:
        return report.get("stop_observed_ms",1000) < 250
    if scenario in ("normal","delay","defeat","disconnect"):
        matches = report.get("matches", [])
        return bool(matches and matches[0]["outcome"] == ("Defeat" if scenario == "defeat" else "Victory"))
    return True


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--scenario", default="normal")
    args.add_argument("--expected", default="Stopped")
    args.add_argument("--scale", type=float, default=1.333)
    args.add_argument("--timeout", type=float, default=30)
    args.add_argument("--screenshots", type=Path)
    args.add_argument("--stop", action="store_true")
    options = args.parse_args()
    with TemporaryDirectory(prefix="tds-desktop-test-") as directory:
        success = execute(directory, options.scenario, options.expected, scale=options.scale,
                          timeout=options.timeout, screenshots=options.screenshots, stop=options.stop)
    raise SystemExit(0 if success else 1)
