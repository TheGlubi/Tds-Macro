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


def execute(directory, scenario, expected, *, scale, timeout, screenshots=None, stop=False, focus_loss=False, pause_resume=False):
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
    focus_lost_at = None
    pause_at = None
    foreground = None

    def emitted():
        return sum(row["status"] == "sent" for row in app.journal.feed(app.engine.session, limit=1000))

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
        nonlocal stopped_at, focus_lost_at, pause_at, foreground
        engine = app.engine
        if engine and engine.state == "InMatch":
            if focus_loss and focus_lost_at is None:
                foreground = tk.Toplevel(root)
                foreground.geometry("180x100+810+50")
                foreground.title("Desktop focus test")
                foreground.wait_visibility()
                foreground.focus_force()
                report["sent_on_focus_loss"] = emitted()
                focus_lost_at = time.monotonic()
            if pause_resume and pause_at is None:
                app.pause()
                report["sent_on_pause"] = emitted()
                pause_at = time.monotonic()
        if (pause_resume and pause_at is not None and "sent_during_pause" not in report
                and time.monotonic()-pause_at >= .65):
            report["sent_during_pause"] = emitted()-report["sent_on_pause"]
            app.pause()
        if stop and engine and engine.state == "InMatch" and stopped_at is None:
            # Exercise the independent watchdog, even without Tk event bindings.
            app.range.window.unbind("<F8>")
            app.root.unbind("<F8>")
            stopped_at = time.monotonic()
            hotkey(True)
        if engine and engine.done:
            report.update(state=engine.state, note=engine.note, matches=app.journal.history(),
                          duration=round(time.monotonic()-now, 2))
            if focus_lost_at is not None:
                report["sent_after_focus_loss"] = emitted()-report["sent_on_focus_loss"]
            if stopped_at is not None:
                if sys.platform == "win32":
                    report["button_released"] = not bool(C.c_short(C.windll.user32.GetAsyncKeyState(1)).value & 0x8000)
                else:
                    report["button_released"] = not bool(native.pointer_info(native.root)[1] & (1 << 8))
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
    if report.get("state") != expected and not (focus_loss and report.get("state") == "BlockedUnknown"):
        return False
    if stop:
        return report.get("stop_observed_ms",1000) < 250 and report.get("button_released") is True
    if focus_loss:
        return report.get("sent_after_focus_loss") == 0 and ("focus" in report["note"] or "recognized screen" in report["note"])
    if pause_resume and report.get("sent_during_pause") != 0:
        return False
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
    group = args.add_mutually_exclusive_group()
    group.add_argument("--stop", action="store_true")
    group.add_argument("--focus-loss", action="store_true")
    group.add_argument("--pause-resume", action="store_true")
    options = args.parse_args()
    with TemporaryDirectory(prefix="tds-desktop-test-") as directory:
        success = execute(directory, options.scenario, options.expected, scale=options.scale,
                          timeout=options.timeout, screenshots=options.screenshots, stop=options.stop,
                          focus_loss=options.focus_loss,pause_resume=options.pause_resume)
    raise SystemExit(0 if success else 1)
