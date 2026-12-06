"""Configure passive capture sessions and export local evidence parts."""
from pathlib import Path
from queue import Empty, SimpleQueue
import os
import sys
from threading import Thread
import tkinter as tk
from tkinter import filedialog, ttk

from .evidence_session import EvidenceSession, HOTKEYS, export_session


LIFECYCLE_SETUP = (
    "map-confirmed", "lifecycle-loadout", "solo-mode", "fallen-vote", *("modifier-before", "modifier-after")*5,
    "modifiers-confirmed", "speed-normal", "speed-double", "loading", "camera-spawn", "camera-overview",
    "camera-centered", "camera-oriented", "camera-anchor", "match-ready", "match-start", "results", "play-again",
    "repeat-transition",
)
PLANS = {
    "Lifecycle · ordinary": ", ".join(("client-ready", "tds-joining", "lobby", "map-list", *LIFECYCLE_SETUP)),
    "Lifecycle · VIP fallback": ", ".join(("client-ready", "tds-joining", "lobby", "map-list-no-cataclysm", "vip-map",
                                             *LIFECYCLE_SETUP)),
    "Lifecycle · recovery": "disconnect, rejoin, tds-joining, lobby",
    "Camera views": "camera-anchor, camera-shifted, camera-shifted, camera-shifted, camera-anchor",
    "Join and setup": "lobby, map-list, mode-modifiers-speed, loading, camera-anchor",
    "Placement and result": "tower-slot-empty, loadout-hover-price, placement-legal, placement-illegal, "
                            "placement-confirmed, tower-selected, same-type-other-slot, upgrade-path-choice, results",
}


class EvidenceView:
    def __init__(self, app):
        self.app = app
        self.session = None
        self.export = None
        self.dialog = tk.Toplevel(app.root)
        self.dialog.title("Evidence capture session")
        self.dialog.transient(app.root)
        self.dialog.protocol("WM_DELETE_WINDOW", self.dialog.withdraw)
        panel = ttk.Frame(self.dialog, padding=14)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="Press your shortcut in Roblox for each label. Add Alt to the shortcut to skip a label.",
                  wraplength=650).pack(anchor="w")
        row = ttk.Frame(panel)
        row.pack(fill="x", pady=4)
        self.key = tk.StringVar(master=panel, value=app.settings.get("evidence_hotkey", next(iter(HOTKEYS))))
        self.keys = ttk.Combobox(row, state="readonly", values=tuple(HOTKEYS), textvariable=self.key, width=17)
        self.keys.pack(side="left", padx=(0, 8))
        self.preset = tk.StringVar(master=panel, value=next(iter(PLANS)))
        presets = ttk.Combobox(row, state="readonly", values=tuple(PLANS), textvariable=self.preset, width=21)
        presets.pack(side="left", padx=(0, 8))
        ttk.Label(panel, text="Capture labels in order. Remove unavailable screens before arming.").pack(anchor="w")
        self.plan_text = tk.Text(panel, width=79, height=5, wrap="word")
        self.plan_text.pack(fill="x", pady=(0, 5))
        self.plan_text.insert("1.0", PLANS[self.preset.get()])
        presets.bind("<<ComboboxSelected>>", self.choose_plan)
        ttk.Label(panel, text="Preset captures use English fullscreen and 100% in-game UI scale. "
                             "Hide chat and voice overlays before saving full frames.", wraplength=650).pack(anchor="w")
        actions = ttk.Frame(panel)
        actions.pack(fill="x")
        self.start_button = app.button(actions, "Arm shortcut", self.start)
        self.stop_button = app.button(actions, "Stop session", self.stop)
        self.open_button = app.button(actions, "Open session folder", self.open_folder)
        self.export_button = app.button(actions, "Export split ZIPs", self.export_parts)
        self.status = tk.StringVar(master=panel)
        ttk.Label(panel, textvariable=self.status, style="Accent.TLabel", wraplength=650).pack(anchor="w", pady=(4, 2))
        self.status.set("Evidence stays local.")
        self.refresh()

    def choose_plan(self, _event):
        self.plan_text.delete("1.0", "end")
        self.plan_text.insert("1.0", PLANS[self.preset.get()])

    def start(self):
        from .profile import write_json
        try:
            labels = [label.strip() for label in self.plan_text.get("1.0", "end").split(",") if label.strip()]
            self.session = EvidenceSession(self.app.directory / "capture-sessions", self.key.get(), labels)
            self.app.settings["evidence_hotkey"] = self.key.get()
            write_json(self.app.directory / "settings.json", self.app.settings, backup=True)
            self.session.thread.start()
            self.dialog.withdraw()
        except (ValueError, OSError) as error:
            self.status.set(str(error))
        self.refresh()

    def stop(self):
        if self.session:
            self.session.stop()

    def open_folder(self):
        if self.session and self.session.progress.saved and sys.platform == "win32":
            try:
                os.startfile(self.session.folder)
            except OSError as error:
                self.status.set(str(error))

    def export_parts(self):
        if self.session and self.session.thread.is_alive() or self.export is not None:
            return
        folder = filedialog.askdirectory(parent=self.dialog, title="Choose a completed evidence session",
                                         initialdir=self.session.folder if self.session and self.session.progress.saved else
                                         self.app.directory / "capture-sessions")
        if not folder:
            return
        target = filedialog.askdirectory(parent=self.dialog, title="Export destination")
        if not target:
            return
        self.export = result = SimpleQueue()
        self.status.set("Writing local ZIP parts…")

        def work():
            try:
                result.put(export_session(Path(folder), Path(target)))
            except (OSError, ValueError) as error:
                result.put(error)

        Thread(target=work, name="evidence-export", daemon=True).start()

    def refresh(self):
        progress = self.session.progress if self.session else None
        active = self.session and self.session.thread.is_alive()
        self.start_button.state(["!disabled"] if sys.platform == "win32" and not active else ["disabled"])
        self.stop_button.state(["!disabled"] if active else ["disabled"])
        self.open_button.state(["!disabled"] if progress and progress.saved and sys.platform == "win32" else ["disabled"])
        self.export_button.state(["disabled"] if active or self.export else ["!disabled"])
        if self.export:
            try:
                result = self.export.get_nowait()
            except Empty:
                pass
            else:
                self.export = None
                if isinstance(result, Exception):
                    self.status.set(str(result))
                else:
                    path, count = result
                    self.status.set(f"Saved {count} ZIP part(s) under 30 MiB in {path}.")
        elif progress is not None:
            text = f"{progress.saved}/{progress.total} saved · {progress.note}"
            if progress != getattr(self, "shown_progress", None):
                self.status.set(text)
                self.shown_progress = progress
        self.dialog.after(150, self.refresh)
