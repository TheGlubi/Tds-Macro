"""Desktop editor, calibration and recorder smoke test on a dedicated display."""
import ctypes as C
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch

from tdsmacro.app import App
from tdsmacro.desktop import Desktop, capture_pixels, configure_dpi
from tdsmacro.profile import read_json
from tdsmacro.visual import CONTROLS, POSITIONS, Frame, center, recognize


def run(directory):
    configure_dpi()
    root = tk.Tk()
    app = App(root, directory)

    def render():
        root.update_idletasks()
        root.update()

    try:
        app.show("Strategies")
        app.make_profile()
        created = app.pick.get()
        app.inspect_action(create=True)
        render()
        dialog = next(child for child in root.winfo_children() if isinstance(child, tk.Toplevel))
        form = dialog.winfo_children()[0]
        buttons = [widget for child in form.winfo_children() if isinstance(child, ttk.Frame)
                   for widget in child.winfo_children() if isinstance(widget, ttk.Button)]
        next(widget for widget in buttons if widget.cget("text") == "Save action").invoke()
        assert app.editor_data()["actions"][0]["kind"] == "wait"
        app.duplicate()
        duplicate = app.pick.get()
        assert created != duplicate
        exported = directory/"exported.json"
        with patch("tdsmacro.app.filedialog.asksaveasfilename", return_value=str(exported)):
            app.export_profile()
        assert read_json(exported)["id"] == duplicate
        with patch("tdsmacro.app.filedialog.askopenfilename", return_value=str(exported)):
            app.import_profile()
        assert app.pick.get() != duplicate
        app.editor.delete("1.0","end")
        app.editor.insert("1.0","{")
        assert not app.save_editor(silent=True)
        app.open_profile()
        assert app.editor.get("1.0","end-1c") == "{"
        app.pick.set("offline-demo")
        app.open_profile()
        app.show("Calibration")
        app.open_range()
        render()
        app.complete_grab()
        assert app.calibration and "Lobby" in app.cal_note.get()
        app.points["test"] = (66, 207)
        app.cal_regions["marker"] = (30,40,42,48)
        second_capture = directory/"second-capture.png"
        app.calibration.save(second_capture)
        with patch("tdsmacro.app.filedialog.askopenfilename", return_value=str(second_capture)):
            app.compare_calibration()
        assert "Compared 1 regions" in app.cal_note.get()
        comparison = next(child for child in root.winfo_children()
                          if isinstance(child,tk.Toplevel) and child.title()=="Reference and current capture")
        comparison.destroy()
        app.save_calibration()
        drafts = list((directory/"calibration").glob("*/calibration.json"))
        assert len(drafts) == 1 and read_json(drafts[0])["points"]["test"] == [66,207]
        assert (drafts[0].parent/read_json(drafts[0])["templates"][0]["image"]).is_file()
        with patch("tdsmacro.app.filedialog.askopenfilename",return_value=str(drafts[0])):
            app.open_calibration_draft()
        assert app.points["test"] == (66,207) and app.cal_regions["marker"] == (30,40,42,48)
        app.show("Strategies")
        app.record_start()
        render()
        desktop = Desktop(lambda: app.target)

        def screen():
            bounds = app.target.bounds
            stamp = time.monotonic()
            return recognize(Frame(1,stamp,capture_pixels(bounds),bounds),now=stamp)

        def press(point):
            frame = desktop.capture()
            assert desktop.click(frame,point,lambda:False)
            render()

        try:
            for state in ("Lobby","SoloNavigation","MapSelection","ModeAndModifiers"):
                assert screen().state == state
                press(center(CONTROLS["primary"]))
            limit = time.monotonic()+3
            while screen().state == "Loading" and time.monotonic() < limit:
                root.after(40)
                render()
            assert screen().state == "CameraAlignment"
            press(center(CONTROLS["primary"]))
            assert screen().state == "MatchReady"
            press(center(CONTROLS["primary"]))
            assert screen().state == "InMatch"
            press(center(POSITIONS["A"]))
            assert screen().get("tower_present_A") is True and screen().get("tower_A") == 0
            assert any(entry["draft"] and entry["draft"]["kind"] == "place" for entry in app.recorder.entries)
            app.range.canvas.focus_force()
            render()
            if sys.platform == "win32":
                C.windll.user32.keybd_event(0x25,0,0,0)
                C.windll.user32.keybd_event(0x25,0,2,0)
            else:
                native = desktop.native
                send = native.test.XTestFakeKeyEvent
                send.argtypes = [C.c_void_p,C.c_uint,C.c_int,C.c_ulong]
                send.restype = C.c_int
                key = native.x.XKeysymToKeycode(native.display,0xff51)
                send(native.display,key,1,0)
                send(native.display,key,0,0)
                native.x.XSync(native.display,0)
            deadline = time.monotonic()+1
            while screen().get("camera") != "Rear" and time.monotonic() < deadline:
                root.after(20)
                render()
            assert screen().get("camera") == "Rear"
            assert any(entry["kind"] == "keyboard" and entry["draft"] and entry["draft"]["kind"] == "camera"
                       for entry in app.recorder.entries)
        finally:
            desktop.close()
        print("Editor, action inspector, import/export, draft recovery, calibration and recorded placement passed.")
    finally:
        app.close()


if __name__ == "__main__":
    with TemporaryDirectory(prefix="tds-ui-test-") as directory:
        run(Path(directory))
