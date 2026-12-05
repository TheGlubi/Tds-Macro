"""Run bounded checks through the interpreter shipped inside an extracted ZIP."""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import importlib
import json
from pathlib import Path
import platform
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


BUNDLE = Path(__file__).resolve().parents[1]


def verify_interpreter():
    runtime = (BUNDLE / "python").resolve()
    if sys.platform != "win32" or struct.calcsize("P") != 8 or platform.machine().upper() != "AMD64":
        raise RuntimeError("The package verification requires a native Windows x64 Python.")
    if Path(sys.executable).resolve() != (runtime / "python.exe").resolve():
        raise RuntimeError(f"Expected the extracted bundle's interpreter, got {sys.executable!r}.")
    if Path(sys.prefix).resolve() != runtime:
        raise RuntimeError(f"Python's runtime prefix is outside the extracted bundle: {sys.prefix!r}.")
    return runtime


def check_resources(runtime):
    sys.path.insert(0, str(BUNDLE))
    for name, root in (
        ("tdsmacro.app", BUNDLE), ("tdsmacro.operator", BUNDLE), ("cv2", runtime), ("numpy", runtime),
        ("tkinter", runtime), ("_tkinter", runtime),
        ("PIL.Image", runtime), ("PIL.ImageTk", runtime),
        ("PIL._imaging", runtime), ("PIL._imagingtk", runtime),
    ):
        module = importlib.import_module(name)
        if not Path(module.__file__).resolve().is_relative_to(root):
            raise RuntimeError(f"{name} resolved outside the package: {module.__file__!r}.")

    import tkinter as tk
    from PIL import Image, ImageFont
    from tdsmacro.operator import ANNOTATION, reference_masks
    from tdsmacro.profile import read_json
    from tdsmacro.wave import wave_masks

    tcl = tk.Tcl()
    anchors, glyphs = reference_masks()
    if not {"heading", "cash_anchor", "panel_anchor"} <= anchors.keys():
        raise RuntimeError("Operator anchor resources are incomplete.")
    if set(glyphs) != {"cash", "level", "quote"} or any(not group for group in glyphs.values()):
        raise RuntimeError("Operator glyph resources are incomplete.")
    if read_json(ANNOTATION).get("effective_mode") != "fullscreen":
        raise RuntimeError("Operator viewport annotation is missing or unexpected.")
    wave_label, wave_glyphs = wave_masks()
    if not wave_label or not {"0", "3", "4", "/", "-"} <= wave_glyphs.keys():
        raise RuntimeError("Game Monitor wave resources are incomplete.")
    with Image.open(BUNDLE / "tdsmacro" / "app-icon.png") as icon:
        icon.load()
    ImageFont.load_default().getbbox("TDS Macro")
    return {"tcl": tcl.eval("info patchlevel"), "tk": tk.TkVersion, "operator_anchors": sorted(anchors)}


class TestResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed = 0

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed += 1

    def counts(self):
        # A class-level skip can be recorded before any test in that class starts.
        return {
            "tests_ran": self.testsRun, "passed": self.passed, "failures": len(self.failures),
            "errors": len(self.errors), "skipped": len(self.skipped),
            "expected_failures": len(self.expectedFailures), "unexpected_successes": len(self.unexpectedSuccesses),
            "skip_reasons": [{"test": str(test), "reason": reason} for test, reason in self.skipped],
        }


def desktop_unavailable():
    """Detect a nonvisible window station without trying to drive the desktop."""
    class UserObjectFlags(ctypes.Structure):
        _fields_ = [
            ("inherit", wintypes.BOOL), ("reserved", wintypes.BOOL), ("flags", wintypes.DWORD),
        ]

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetProcessWindowStation.argtypes = []
    user32.GetProcessWindowStation.restype = wintypes.HANDLE
    user32.GetUserObjectInformationW.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    user32.GetUserObjectInformationW.restype = wintypes.BOOL

    station = user32.GetProcessWindowStation()
    info = UserObjectFlags()
    size = wintypes.DWORD()
    if not station or not user32.GetUserObjectInformationW(station, 1, ctypes.byref(info), ctypes.sizeof(info), ctypes.byref(size)):
        raise ctypes.WinError(ctypes.get_last_error())
    if not info.flags & 1:
        return "The process window station is nonvisible."

    user32.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    user32.OpenInputDesktop.restype = wintypes.HANDLE
    user32.CloseDesktop.argtypes = [wintypes.HANDLE]
    user32.CloseDesktop.restype = wintypes.BOOL
    desktop = user32.OpenInputDesktop(0, False, 1)
    if not desktop:
        error = ctypes.get_last_error()
        if error in (2, 5, 6):
            return f"No accessible input desktop (Win32 error {error})."
        raise ctypes.WinError(error)
    if not user32.CloseDesktop(desktop):
        raise ctypes.WinError(ctypes.get_last_error())
    return None


def gui_start():
    sys.path.insert(0, str(BUNDLE))
    import tkinter as tk
    from PIL import Image, ImageTk
    from tdsmacro.app import App
    from tdsmacro.camera_view import CameraEditor
    from tdsmacro.evidence_session import WindowsCaptureHotkey

    with TemporaryDirectory(prefix="tds-verification-") as temp:
        root = tk.Tk()
        try:
            app = App(root, Path(temp))
            photo = ImageTk.PhotoImage(Image.new("RGB", (2, 2)), master=root)
            root.update_idletasks()
            root.update()
            if not root.winfo_viewable() or photo.width() != 2 or app.current != "Dashboard":
                raise RuntimeError("The dashboard and its Tk image did not initialize.")
            app.show("Game Monitor")
            root.update()
            if (not app.pages["Game Monitor"].winfo_viewable()
                    or len(app.monitor_fields) != 7
                    or any(values[0].get() != "Unknown" for values in app.monitor_fields.values())):
                raise RuntimeError("The Game Monitor did not open with seven cleared fields.")
            strategy = app.strategy_view
            strategy.parent.master.select(strategy.parent)
            root.update()
            if not strategy.details.winfo_viewable() or "Teehee v1" not in strategy.action.get():
                raise RuntimeError("The Teehee dry-run view did not open.")
            app.show("Calibration")
            camera = CameraEditor(app, app.camera_path)
            root.update()
            if not camera.canvas.winfo_viewable() or "placements 0/30" not in camera.count.get():
                raise RuntimeError("The Cataclysm calibration editor did not open.")
            camera.dialog.destroy()
            dynamic = CameraEditor(app, app.dynamic_path, dynamic=True)
            app.evidence_session_dialog()
            root.update()
            if not dynamic.canvas.winfo_viewable() or not app.evidence_view.dialog.winfo_viewable():
                raise RuntimeError("The dynamic camera editor or evidence session did not open.")
            if sys.platform == "win32":
                hotkey = WindowsCaptureHotkey("Ctrl+Shift+F9")
                try:
                    hotkey.pressed()
                finally:
                    hotkey.close()
            dynamic.dialog.destroy()
            print("Tk opened the monitor, dry run, camera editors and evidence-session controls.", flush=True)
        finally:
            root.destroy()


def verify(report_dir):
    report_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "platform": sys.platform, "interpreter": sys.executable,
        "python_version": sys.version, "os": platform.platform(),
        "imports_and_resources": "not run", "gui": {"status": "not run"},
        "interactive_input": "not run", "roblox": "not run",
    }
    print(json.dumps(report, indent=2), flush=True)
    try:
        runtime = verify_interpreter()
        report["imports_and_resources"] = "running"
        report["resources"] = check_resources(runtime)
        report["imports_and_resources"] = "passed"

        tests = unittest.defaultTestLoader.discover(str(BUNDLE / "tests"))
        result = unittest.TextTestRunner(verbosity=2, resultclass=TestResult).run(tests)
        report["tests"] = result.counts()
        if not result.wasSuccessful() or not result.testsRun:
            return 1

        reason = desktop_unavailable()
        if reason:
            report["gui"] = {"status": "skipped", "reason": reason}
        else:
            report["gui"] = {"status": "running"}
            gui_log = report_dir / "gui-startup.log"
            with gui_log.open("wb") as output:
                try:
                    gui = subprocess.run(
                        [sys.executable, "-u", "-I", str(Path(__file__).resolve()), "--gui-child"],
                        cwd=BUNDLE, stdout=output, stderr=subprocess.STDOUT, timeout=25,
                    )
                except subprocess.TimeoutExpired:
                    report["gui"] = {"status": "failed", "reason": "25-second startup timeout"}
                    return 1
            report["gui"] = {
                "status": "passed" if gui.returncode == 0 else "failed", "exit_code": gui.returncode,
                "checks": ["Dashboard", "Game Monitor idle page", "Teehee dry-run view", "Cataclysm calibration editor",
                           "Dynamic camera editor", "Evidence session", "Win32 hotkey registration", "Pillow PhotoImage"],
            }
            if gui.returncode:
                return gui.returncode
        return 0
    except Exception:
        if report["imports_and_resources"] == "running":
            report["imports_and_resources"] = "failed"
        raise
    finally:
        rendered = json.dumps(report, indent=2) + "\n"
        (report_dir / "native-windows.json").write_text(rendered, encoding="utf-8")
        print(rendered, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report_dir", type=Path, nargs="?")
    parser.add_argument("--gui-child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.gui_child:
        verify_interpreter()
        gui_start()
        return 0
    if args.report_dir is None:
        parser.error("Provide a report directory.")
    return verify(args.report_dir.resolve())


if __name__ == "__main__":
    raise SystemExit(main())
