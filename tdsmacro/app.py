"""Standalone desktop interface for the offline range and passive TDS observation."""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
import logging
import os
from queue import Empty, SimpleQueue
from pathlib import Path
import sys
import time
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED

from PIL import Image, ImageDraw, ImageTk

from .calibration import Binding, Template, Viewport, bounds_are_valid, inspect, restore_draft
from .camera_calibration import CameraCalibration
from .camera_view import CameraEditor
from .camera_registration import DynamicCamera
from .desktop import Desktop, InputArbiter, Target, capture_pixels, configure_dpi
from .engine import Engine, Worker
from .evidence_view import EvidenceView
from .game_monitor import GameMonitor
from .journal import Journal
from .mock_interface import MOCK_INTERFACE
from .mock import RangeWindow, SCENARIOS
from .profile import FIELDS, KINDS, MAX_PROFILE, new_profile, read_json, save_profile, validate, write_bytes, write_json
from .recorder import Recorder
from .strategy_view import StrategyView
from .tds_dry_run import DryRun, TEEHEE_PATH
from .tds_lifecycle import approved_modifier_names, load_decoders
from .visual import Frame, SIZE, recognize

BACKGROUND, SURFACE, TEXT, MUTED, ACCENT = "#16181c", "#22262c", "#f2f3f5", "#aab0ba", "#e4a64b"
HERE = Path(__file__).parent
NAV = ("Dashboard", "Game Monitor", "Strategies", "Calibration", "History", "Settings")


def data_dir():
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "TDS Macro"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home()/".local/share") / "tds-macro"


class App:
    def __init__(self, root, directory):
        self.root, self.directory = root, directory
        self.root.title("TDS Macro")
        self.icon = tk.PhotoImage(file=HERE/"app-icon.png")
        self.root.iconphoto(True, self.icon)
        self.root.geometry("1140x760")
        self.root.minsize(920, 630)
        self.root.configure(bg=BACKGROUND)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.style()
        self.journal = Journal(directory / "diagnostics")
        self.profiles = {}
        for path in sorted((HERE / "profiles").glob("*.json")) + sorted((directory / "profiles").glob("*.json")):
            try:
                data = read_json(path)
                if not validate(data):
                    self.profiles[data["id"]] = data
            except (ValueError, OSError, RecursionError):
                continue
        self.settings = {"scenario":"normal", "repeat":True}
        try:
            current = read_json(directory / "settings.json")
            if current.get("scenario") in SCENARIOS and type(current.get("repeat")) is bool:
                self.settings.update(current)
        except (OSError, ValueError, AttributeError):
            pass
        self.pick = tk.StringVar(value="offline-demo")
        self.scenario = tk.StringVar(value=self.settings["scenario"])
        self.repeat = tk.BooleanVar(value=self.settings["repeat"])
        self.note = tk.StringVar(value="Ready for an offline run.")
        self.status = tk.StringVar(value="Idle")
        self.stats = tk.StringVar(value="Start an offline session to measure results.")
        self.editor_note = tk.StringVar()
        self.cal_note = tk.StringVar(value="Load a screenshot or capture the offline range.")
        self.record_note = tk.StringVar(value="Recorder is idle.")
        self.range = None
        self.target = None
        self.engine = None
        self.elapsed = 0
        self.worker = None
        self.recorder = None
        self.record_mode = False
        self.last_preview = None
        self.history_at = 0.0
        self.record_count = 0
        self.game_monitor = None
        self.evidence_view = None
        self.camera_path = directory / "calibration" / "cataclysm-camera.json"
        self.dynamic_path = directory / "calibration" / "cataclysm-dynamic.json"
        self.current = "Dashboard"
        self.edited = None
        self.autosave = None
        self.calibration = None
        self.points = {}
        self.region_origin = None
        self.cal_regions = {}
        self.root.bind("<F8>", lambda _: self.stop())
        self.root.bind("<F7>", lambda _: self.pause())
        self.build()
        self.update_profiles()
        self.open_profile()
        self.show("Dashboard")
        self.poll()

    def style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", background=BACKGROUND, foreground=TEXT, bordercolor="#353b44",
                        fieldbackground=SURFACE, focuscolor=ACCENT, font=("Segoe UI", 10))
        style.configure("TFrame", background=BACKGROUND)
        style.configure("Panel.TFrame", background=SURFACE)
        style.configure("TLabel", background=BACKGROUND, foreground=TEXT)
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("Heading.TLabel", font=("Segoe UI", 20, "bold"))
        style.configure("Brand.TLabel", font=("Segoe UI", 14, "bold"))
        style.configure("Accent.TLabel", foreground=ACCENT)
        style.configure("TButton", padding=(11, 7), background=SURFACE, foreground=TEXT)
        style.map("TButton", background=[("active", "#303640")], foreground=[("disabled", "#777f89")])
        style.configure("Primary.TButton", background=ACCENT, foreground=BACKGROUND)
        style.map("Primary.TButton", background=[("active","#f2bc66")], foreground=[("disabled","#777f89")])
        style.configure("Current.TButton", background=SURFACE, foreground=ACCENT)
        style.configure("Treeview", fieldbackground=SURFACE, background=SURFACE, rowheight=28)
        style.configure("Treeview.Heading", background="#303640", foreground=TEXT)
        style.map("Treeview", background=[("selected", "#4c4030")], foreground=[("selected", TEXT)])
        style.map("TCombobox", fieldbackground=[("readonly", SURFACE)], foreground=[("readonly", TEXT)])
        self.root.option_add("*TCombobox*Listbox.background", SURFACE)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)

    @staticmethod
    def button(parent, label, command, primary=False):
        button = ttk.Button(parent, text=label, command=command,
                            style="Primary.TButton" if primary else "TButton")
        button.pack(side="left", padx=(0, 6), pady=3)
        return button

    @staticmethod
    def heading(parent, title, description=None):
        ttk.Label(parent, text=title, style="Heading.TLabel").pack(anchor="w", pady=(0, 5))
        if description:
            ttk.Label(parent, text=description, style="Muted.TLabel", wraplength=900).pack(anchor="w", pady=(0, 12))

    @staticmethod
    def multiline(parent, **kwargs):
        return tk.Text(parent, bg=SURFACE, fg=TEXT, insertbackground=TEXT, selectbackground="#685234",
                       relief="flat", undo=True, padx=10, pady=8, font=("Consolas", 10), **kwargs)

    @staticmethod
    def table(parent, fields):
        view = ttk.Treeview(parent, columns=[name for name, _ in fields], show="headings")
        for name, width in fields:
            view.heading(name, text=name)
            view.column(name, width=width, stretch=False)
        scroll = ttk.Scrollbar(parent, orient="vertical", command=view.yview)
        view.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        view.pack(fill="both", expand=True)
        return view

    def build(self):
        top = ttk.Frame(self.root, padding=(24, 12))
        top.pack(fill="x")
        ttk.Label(top, text="TDS Macro", style="Brand.TLabel").pack(side="left", padx=(0, 24))
        self.nav = {}
        for name in NAV:
            self.nav[name] = self.button(top, name, lambda value=name: self.show(value))
        ttk.Label(top, text="OFFLINE MODE", style="Accent.TLabel").pack(side="right", padx=(8, 0))
        ttk.Separator(self.root).pack(fill="x")
        container = ttk.Frame(self.root, padding=(25, 15))
        container.pack(fill="both", expand=True)
        self.pages = {name: ttk.Frame(container) for name in NAV}
        self.build_dashboard(self.pages["Dashboard"])
        self.build_game_monitor(self.pages["Game Monitor"])
        self.build_editor(self.pages["Strategies"])
        self.build_calibration(self.pages["Calibration"])
        self.build_history(self.pages["History"])
        self.build_settings(self.pages["Settings"])

    def show(self, name):
        if self.current == "Game Monitor" and name != self.current:
            self.strategy_view.close_replay()
            self.stop_game_monitor()
        for key, page in self.pages.items():
            page.pack_forget()
            self.nav[key].configure(style="Current.TButton" if key == name else "TButton")
        self.pages[name].pack(fill="both", expand=True)
        self.current = name
        if name == "History":
            self.refresh_history()

    def build_game_monitor(self, page):
        self.heading(page, "Game Monitor", "Start monitoring, then switch to Roblox and play manually. "
                     "Use English, 100% in-game UI scale and 2560 × 1440 fullscreen at 100% Windows scaling.")
        actions = ttk.Frame(page)
        actions.pack(fill="x")
        self.monitor_start = self.button(actions, "Start monitoring", self.start_game_monitor, primary=True)
        self.monitor_stop = self.button(actions, "Stop", self.stop_game_monitor)
        self.monitor_stop.state(["disabled"])
        self.monitor_evidence = tk.BooleanVar(master=self.root)
        self.monitor_collect = ttk.Checkbutton(actions, text="Save evidence crops for this match",
                                               variable=self.monitor_evidence)
        self.monitor_collect.pack(side="left", padx=(8, 0))
        self.monitor_status = tk.StringVar(master=self.root, value="Monitor stopped.")
        self.monitor_evidence_status = tk.StringVar(master=self.root)
        ttk.Label(page, textvariable=self.monitor_status, style="Accent.TLabel", wraplength=840).pack(anchor="w", pady=(10, 3))
        ttk.Label(page, textvariable=self.monitor_evidence_status, style="Muted.TLabel", wraplength=840).pack(anchor="w")
        self.monitor_open = self.button(page, "Open evidence folder", self.open_monitor_evidence)
        self.monitor_open.pack_configure(side="top", anchor="w")
        self.monitor_open.state(["disabled"])
        tabs = ttk.Notebook(page)
        tabs.pack(fill="both", expand=True, pady=(8, 0))
        table = ttk.Frame(tabs, padding=10)
        plan = ttk.Frame(tabs, padding=8)
        tabs.add(table, text="Readings")
        tabs.add(plan, text="Teehee dry run")
        self.monitor_fields = {}
        for column, title in enumerate(("Reading", "Current value", "Match confidence", "Evidence")):
            ttk.Label(table, text=title, style="Accent.TLabel").grid(row=0, column=column, sticky="w", padx=(0, 15), pady=(0, 5))
        table.columnconfigure(3, weight=1)
        for row, (name, title) in enumerate((
            ("cash", "Cash"), ("wave", "Wave"), ("tower", "Selected tower"), ("level", "Displayed level"),
            ("quote", "Next upgrade price"), ("card", "Upgrade availability"), ("cash_covers_quote", "Cash covers price"),
        ), start=1):
            ttk.Label(table, text=title).grid(row=row, column=0, sticky="nw", padx=(0, 15), pady=5)
            values = tuple(tk.StringVar(master=self.root, value=value) for value in ("Unknown", "—", ""))
            self.monitor_fields[name] = values
            for column, variable in enumerate(values, start=1):
                ttk.Label(table, textvariable=variable, wraplength=395 if column == 3 else 125,
                          style="Muted.TLabel" if column == 3 else "TLabel").grid(
                              row=row, column=column, sticky="nw", padx=(0, 15), pady=5)
        self.strategy_view = StrategyView(self, plan)
        if sys.platform != "win32":
            self.monitor_start.state(["disabled"])
            self.monitor_status.set("Passive Roblox capture requires Windows.")

    def start_game_monitor(self):
        if sys.platform != "win32" or (self.game_monitor and self.game_monitor.thread.is_alive()):
            return
        self.strategy_view.close_replay()
        folder = self.directory / "game-monitor-evidence" if self.monitor_evidence.get() else None
        camera, issue = None, None
        camera_path = self.dynamic_path if self.dynamic_path.is_file() else self.camera_path
        if camera_path.is_file():
            try:
                slots = [tower["placement"] for tower in read_json(TEEHEE_PATH)["towers"].values()]
                cls = DynamicCamera if camera_path == self.dynamic_path else CameraCalibration
                camera = cls.load(camera_path, slots)
            except (KeyError, TypeError, OSError, ValueError, Image.DecompressionBombError) as error:
                issue = f"Saved camera reference unavailable. {error}"
        decoder, lifecycle_issue = None, None
        modifier_names = None
        try:
            decoder = load_decoders(self.directory / "calibration" / "tds-lifecycle")
        except (KeyError, TypeError, OSError, ValueError, Image.DecompressionBombError) as error:
            lifecycle_issue = f"Lifecycle calibration unavailable. {error}"
        approval_file = self.directory / "calibration" / "tds-lifecycle" / "approved-modifiers.json"
        if approval_file.is_file():
            try:
                modifier_names = approved_modifier_names(approval_file, read_json(TEEHEE_PATH)["setup"])
            except (OSError, ValueError) as error:
                lifecycle_issue = f"Modifier review unavailable. {error}"
        self.game_monitor = GameMonitor(folder, dry_run=DryRun(camera, camera_issue=issue,
                                                               lifecycle_decoder=decoder, lifecycle_issue=lifecycle_issue,
                                                               approved_modifiers=modifier_names))
        self.game_monitor.thread.start()
        self.refresh_game_monitor()

    def stop_game_monitor(self):
        if self.game_monitor:
            self.game_monitor.stop()
            self.refresh_game_monitor()

    def open_monitor_evidence(self):
        batch = self.game_monitor.batch if self.game_monitor else None
        if batch and batch.count and sys.platform == "win32":
            try:
                os.startfile(batch.folder)
            except OSError as error:
                self.monitor_evidence_status.set(str(error))

    def refresh_game_monitor(self):
        if not self.game_monitor:
            return
        monitor = self.game_monitor
        alive = monitor.thread.is_alive()
        active = alive and not monitor.stop_event.is_set()
        self.monitor_start.state(["disabled"] if alive else ["!disabled"])
        self.monitor_collect.state(["disabled"] if alive else ["!disabled"])
        self.monitor_stop.state(["!disabled"] if active else ["disabled"])
        batch = monitor.batch
        self.monitor_open.state(["!disabled"] if batch and batch.count else ["disabled"])
        if self.strategy_view.replaying:
            return
        view = monitor.view()
        self.monitor_status.set(view.status)
        if batch:
            status = batch.status if active or batch.closed else f"{batch.count} evidence samples saved locally. {batch.folder}"
        else:
            status = "Evidence saving is off."
        self.monitor_evidence_status.set(status)
        self.show_monitor_fields(view.fields)
        self.strategy_view.render(view.strategy)

    def display_replay(self, status, fields):
        self.monitor_status.set(status)
        self.monitor_evidence_status.set("Local recording · gameplay input disabled")
        self.show_monitor_fields(fields)

    def show_monitor_fields(self, fields):
        for name, (value_text, confidence, reason) in self.monitor_fields.items():
            evidence = fields.get(name) if fields else None
            value = evidence.reading.value if evidence else None
            if value is None:
                display = "Unknown"
            elif name in ("cash", "quote"):
                display = f"${value:,}"
            elif type(value) is bool:
                display = "Yes" if value else "No"
            else:
                display = str(value).capitalize() if name == "card" else str(value)
            value_text.set(display)
            confidence.set(f"{evidence.reading.quality:.0%}" if value is not None else "—")
            reason.set(evidence.reason if evidence else "")

    def build_dashboard(self, page):
        self.heading(page, "Session")
        row = ttk.Frame(page)
        row.pack(fill="x")
        ttk.Label(row, text="Strategy").pack(side="left", padx=(0, 6))
        self.selector = ttk.Combobox(row, state="readonly", width=31)
        self.selector.pack(side="left", padx=(0, 12))
        self.selector.bind("<<ComboboxSelected>>", self.select_profile)
        self.start_btn = self.button(row, "Start offline", self.start, primary=True)
        self.pause_btn = self.button(row, "Pause / Resume", self.pause)
        self.stop_btn = self.button(row, "Stop  F8", self.stop)
        ttk.Label(page, textvariable=self.status, style="Accent.TLabel").pack(anchor="w", pady=(10, 2))
        ttk.Label(page, textvariable=self.note, wraplength=1020).pack(anchor="w")
        ttk.Label(page, textvariable=self.stats, style="Muted.TLabel").pack(anchor="w", pady=(4, 10))
        inner = ttk.Panedwindow(page, orient="horizontal")
        inner.pack(fill="both", expand=True)
        left, right = ttk.Frame(inner), ttk.Frame(inner)
        inner.add(left, weight=3)
        inner.add(right, weight=2)
        ttk.Label(left, text="Range capture").pack(anchor="w")
        self.preview = tk.Canvas(left, background=SURFACE, highlightthickness=0, width=515, height=325)
        self.preview.pack(fill="both", expand=True, padx=(0, 8), pady=(4, 0))
        self.preview.create_text(20, 20, text="No capture yet", anchor="nw", fill=MUTED)
        ttk.Label(right, text="Activity").pack(anchor="w")
        self.activity = self.multiline(right, width=18, height=10, wrap="word", state="disabled")
        self.activity.pack(fill="both", expand=True, pady=(4, 0))

    def build_editor(self, page):
        self.heading(page, "Strategies", "Edit profile data and verify dependencies before running a saved revision.")
        row = ttk.Frame(page)
        row.pack(fill="x")
        self.editor_select = ttk.Combobox(row, state="readonly", width=31)
        self.editor_select.pack(side="left", padx=(0, 10))
        self.editor_select.bind("<<ComboboxSelected>>", self.select_profile)
        for label, command in (("New", self.make_profile), ("Duplicate", self.duplicate), ("Import", self.import_profile),
                               ("Export", self.export_profile), ("Validate", self.validate_editor), ("Save", self.save_editor)):
            self.button(row, label, command, label == "Save")
        toolbar = ttk.Frame(page)
        toolbar.pack(fill="x")
        for label, command in (("Add action", lambda: self.inspect_action(create=True)),
                               ("Inspect action", self.inspect_action),
                               ("Move up", lambda: self.move_action(-1)), ("Move down", lambda: self.move_action(1)),
                               ("Undo", lambda: self.history_edit("undo")), ("Redo", lambda: self.history_edit("redo")),
                               ("Record clicks", self.record_start), ("Review recording", self.record_review)):
            self.button(toolbar, label, command)
        tools = ttk.Frame(page)
        tools.pack(fill="x")
        self.button(tools, "Strategy setup", self.edit_setup)
        self.button(tools, "Add recurring rule", lambda: self.inspect_action(create=True, rules=True))
        ttk.Label(page, textvariable=self.record_note, style="Muted.TLabel").pack(anchor="w")
        ttk.Label(page, textvariable=self.editor_note, wraplength=1050, style="Accent.TLabel").pack(anchor="w", pady=(4, 5))
        pane = ttk.Panedwindow(page, orient="horizontal")
        pane.pack(fill="both", expand=True)
        left, right = ttk.Frame(pane), ttk.Frame(pane)
        pane.add(left, weight=2)
        pane.add(right, weight=3)
        self.actions = self.table(left, (("Action",200),("Kind",90),("Wave",70)))
        self.actions.bind("<Double-1>", lambda _event: self.inspect_action())
        scroll = ttk.Scrollbar(right, orient="vertical")
        scroll.pack(side="right", fill="y")
        self.editor = self.multiline(right, width=55, height=20, wrap="none", yscrollcommand=scroll.set)
        self.editor.pack(fill="both", expand=True)
        scroll.configure(command=self.editor.yview)
        self.editor.bind("<<Modified>>", self.edit_changed)

    def build_calibration(self, page):
        self.heading(page, "Calibration", "Inspect the mock detector or annotate a local reference screenshot.")
        row = ttk.Frame(page)
        row.pack(fill="x")
        for label, command in (("Open range", self.open_range), ("Capture range", self.grab_range),
                               ("Load image", self.load_image), ("Open draft", self.open_calibration_draft),
                               ("Compare current", self.compare_calibration),
                               ("Save calibration draft", self.save_calibration)):
            self.button(row, label, command, label == "Capture range")
        row = ttk.Frame(page)
        row.pack(fill="x")
        ttk.Label(row, text="Marker name").pack(side="left", padx=(0, 8))
        self.marker = ttk.Entry(row, width=18)
        self.marker.insert(0, "placement-a")
        self.marker.pack(side="left")
        self.marker_mode = tk.StringVar(value="Point")
        ttk.Combobox(row, textvariable=self.marker_mode, values=("Point","Region"), state="readonly", width=12).pack(side="left", padx=8)
        ttk.Label(row, text="Click the preview to mark a point, or click two corners for a region.", style="Muted.TLabel").pack(side="left")
        runtime_row = ttk.Frame(page)
        runtime_row.pack(fill="x")
        self.button(runtime_row,"Bind saved draft",self.bind_calibration)
        self.button(runtime_row,"Check runtime calibration",self.check_runtime_calibration)
        self.button(runtime_row,"Capture game frame",self.capture_game_frame)
        self.button(runtime_row,"Inspect Operator panel",self.inspect_operator_panel)
        self.button(runtime_row,"Cataclysm camera and placements",lambda: CameraEditor(self, self.camera_path))
        evidence_row = ttk.Frame(page)
        evidence_row.pack(fill="x")
        self.button(evidence_row,"Dynamic Cataclysm camera",lambda: CameraEditor(self, self.dynamic_path, dynamic=True))
        self.button(evidence_row,"Evidence session",self.evidence_session_dialog)
        ttk.Label(page, textvariable=self.cal_note, style="Accent.TLabel", wraplength=1050).pack(anchor="w", pady=(4, 8))
        self.cal_canvas = tk.Canvas(page, background=SURFACE, highlightthickness=0, width=690, height=370)
        self.cal_canvas.pack(fill="both", expand=True)
        self.cal_canvas.bind("<Button-1>", self.cal_click)
        self.cal_canvas.bind("<Configure>", lambda _: self.draw_calibration())

    def build_history(self, page):
        self.heading(page, "History", "Results and rewards recorded from recognized evidence.")
        row = ttk.Frame(page)
        row.pack(fill="x")
        for label, command in (("Refresh", self.refresh_history), ("Open evidence", self.open_evidence),
                               ("Export diagnostics", self.export_diagnostics)):
            self.button(row, label, command)
        table = ttk.Frame(page)
        table.pack(fill="both", expand=True, pady=(8, 0))
        self.history = self.table(table, (("Time",150),("Profile revision",205),("Outcome",110),
                                          ("Wall time",95),("Reward",90),("Reason",260)))

    def build_settings(self, page):
        self.heading(page, "Settings", "Choose how the offline test range runs.")
        ttk.Label(page, text="Test scenario").pack(anchor="w")
        ttk.Combobox(page, state="readonly", textvariable=self.scenario, values=SCENARIOS,
                     width=29).pack(anchor="w", pady=(4, 14))
        ttk.Checkbutton(page, text="Repeat after victory or defeat", variable=self.repeat).pack(anchor="w")
        ttk.Label(page, text="F7 pauses or resumes while the app or range has focus. F8 stops the worker.",
                  style="Muted.TLabel", wraplength=920).pack(anchor="w", pady=(15, 8))
        ttk.Label(page, text=f"Local data: {self.directory}", style="Muted.TLabel", wraplength=950).pack(anchor="w")
        ttk.Label(page, text="Live input is disabled. Calibration drafts are reference data for review.",
                  style="Accent.TLabel").pack(anchor="w", pady=(8, 6))
        row = ttk.Frame(page)
        row.pack(fill="x", pady=12)
        self.button(row, "Save settings", self.save_settings, primary=True)

    def save_settings(self):
        self.settings.update(scenario=self.scenario.get(), repeat=self.repeat.get())
        write_json(self.directory/"settings.json", self.settings, backup=True)
        self.note.set("Settings saved.")

    def children_changed(self):
        return self.worker is not None and self.worker.is_alive()

    def update_profiles(self):
        values = [f"{profile['name']}  [{key}]" for key,profile in self.profiles.items()]
        for combo in (self.selector, self.editor_select):
            combo.configure(values=values)
            if self.pick.get() in self.profiles:
                combo.current(list(self.profiles).index(self.pick.get()))

    def select_profile(self, event):
        if event.widget.current() < 0:
            return
        if self.autosave:
            self.root.after_cancel(self.autosave)
            self.autosave = None
            self.save_editor(silent=True)
        self.pick.set(list(self.profiles)[event.widget.current()])
        self.update_profiles()
        self.open_profile()

    def open_profile(self):
        self.edited = self.pick.get()
        profile = self.profiles[self.edited]
        self.set_editor(profile, clear=True)
        unresolved = profile.get("unresolved", [])
        self.editor_note.set(f"Revision {profile['revision']}" + (f" • {len(unresolved)} unresolved items" if unresolved else ""))
        draft = self.draft_path()
        if draft.is_file() and draft.stat().st_size <= MAX_PROFILE:
            self.editor.delete("1.0","end")
            self.editor.insert("1.0",draft.read_text(encoding="utf-8"))
            self.editor.edit_modified(False)
            self.editor.edit_reset()
            self.editor_note.set("Recovered unsaved edits. Validate and save to apply them.")

    def draft_path(self):
        return self.directory/"drafts"/f"{self.edited}.json"

    def set_editor(self, profile, clear=False):
        self.editor.edit_separator()
        self.editor.delete("1.0", "end")
        self.editor.insert("1.0", json.dumps(profile, indent=2, ensure_ascii=False))
        self.editor.edit_separator()
        self.editor.edit_modified(False)
        if clear:
            self.editor.edit_reset()
        self.actions.delete(*self.actions.get_children())
        for collection in ("actions","rules"):
            for index, action in enumerate(profile.get(collection, [])):
                rule = collection == "rules"
                self.actions.insert("", "end", iid=f"r{index}" if rule else str(index),
                                    values=(action["id"], f"Rule · {action['kind']}" if rule else action["kind"],
                                            f"{action.get('earliest', 1)}–{action.get('latest', 40)}"))

    def editor_data(self):
        data = json.loads(self.editor.get("1.0", "end"))
        issues = validate(data)
        if issues:
            raise ValueError("\n".join(issues))
        if data["id"] != self.edited:
            raise ValueError("Use Duplicate or Import to give a strategy a new ID.")
        return data

    def edit_changed(self, _event):
        if not self.editor.edit_modified():
            return
        self.editor.edit_modified(False)
        if self.autosave:
            self.root.after_cancel(self.autosave)
        self.autosave = self.root.after(1400, lambda: self.save_editor(silent=True))

    def save_editor(self, silent=False):
        self.autosave = None
        try:
            data = self.editor_data()
            existing = self.profiles[self.edited]
            data["revision"] = existing["revision"]
            if data != existing:
                data["revision"] += 1
                save_profile(self.directory/"profiles", data)
                self.profiles[data["id"]] = data
                self.update_profiles()
                self.set_editor(data)
            self.draft_path().unlink(missing_ok=True)
            self.editor_note.set(f"Revision {data['revision']} saved locally." +
                                 (f" • {len(data['unresolved'])} unresolved items" if data["unresolved"] else ""))
            return True
        except (ValueError, OSError, RecursionError) as error:
            self.editor_note.set(str(error).split("\n")[0])
            draft = self.draft_path()
            raw = self.editor.get("1.0","end-1c").encode("utf-8")
            if len(raw) <= MAX_PROFILE:
                try:
                    draft.parent.mkdir(parents=True,exist_ok=True)
                    write_bytes(draft,raw)
                except OSError:
                    self.editor_note.set(f"{self.editor_note.get()} Draft could not be written.")
            if not silent:
                messagebox.showerror("Strategy validation", str(error), parent=self.root)
            return False

    def validate_editor(self):
        try:
            data = self.editor_data()
            issues = validate(data, executable=True, calibration="mock-v1")
            messagebox.showinfo("Strategy validation", "\n".join(issues) if issues else "Profile passes schema and calibration ID checks.", parent=self.root)
        except (ValueError, RecursionError) as error:
            messagebox.showerror("Strategy validation", str(error), parent=self.root)

    def add_profile(self, data):
        save_profile(self.directory/"profiles", data)
        self.profiles[data["id"]] = data
        self.pick.set(data["id"])
        self.update_profiles()
        self.open_profile()

    def make_profile(self):
        data = new_profile()
        data["setup"].update(loadout=["Mock set"], modifiers=["Mock set"])
        self.add_profile(data)

    def duplicate(self):
        try:
            data = deepcopy(self.editor_data())
            data.update(id=uuid4().hex, revision=1, name=f"{data['name'][:91]} copy")
            self.add_profile(data)
        except (ValueError, OSError, RecursionError) as error:
            messagebox.showerror("Duplicate strategy", str(error), parent=self.root)

    def import_profile(self):
        path = filedialog.askopenfilename(parent=self.root, filetypes=[("Strategy JSON","*.json")])
        if not path:
            return
        try:
            data = read_json(Path(path))
            issues = validate(data)
            if issues:
                raise ValueError("\n".join(issues))
            if data["id"] in self.profiles:
                data.update(id=uuid4().hex, revision=1, name=f"{data['name'][:90]} import")
            self.add_profile(data)
        except (OSError, ValueError, RecursionError) as error:
            messagebox.showerror("Import strategy", str(error), parent=self.root)

    def export_profile(self):
        try:
            data = self.editor_data()
            destination = filedialog.asksaveasfilename(parent=self.root, defaultextension=".json",
                                                      initialfile=f"{data['id']}.json")
            if destination:
                write_json(Path(destination), data)
        except (OSError, ValueError, RecursionError) as error:
            messagebox.showerror("Export strategy", str(error), parent=self.root)

    def move_action(self, offset):
        selection = self.actions.selection()
        if not selection:
            return
        try:
            data = self.editor_data()
        except (ValueError, RecursionError) as error:
            self.editor_note.set(str(error).split("\n")[0])
            return
        if selection[0].startswith("r"):
            self.editor_note.set("Recurring rules use priority. Edit the rule to change it.")
            return
        index = int(selection[0])
        if index >= len(data["actions"]) or not 0 <= index+offset < len(data["actions"]):
            return
        actions = data["actions"]
        actions[index], actions[index+offset] = actions[index+offset], actions[index]
        issues = validate(data)
        if issues:
            self.editor_note.set(issues[0])
            return
        self.set_editor(data)
        self.actions.selection_set(str(index+offset))
        self.save_editor(silent=True)

    def inspect_action(self, create=False, rules=False):
        selection = self.actions.selection()
        if not create and not selection:
            self.editor_note.set("Select an action to inspect its conditions and expected outcome.")
            return
        try:
            data = self.editor_data()
        except (ValueError, RecursionError) as error:
            self.editor_note.set(str(error).split("\n")[0])
            return
        rules = rules if create else selection[0].startswith("r")
        collection = "rules" if rules else "actions"
        index = len(data[collection]) if create else int(selection[0].lstrip("r"))
        if not create and index >= len(data[collection]):
            return
        item = ({
            "id":f"action-{uuid4().hex[:8]}", "kind":"wait", "target":None, "params":{},
            "after":[], "when":{}, "verify":{"field":"wave","op":"ge","value":1},
            "earliest":1, "latest":40, "timeout_ms":2200, "retry":"observe", "late":"stop",
        } if create else data[collection][index])
        if create and rules:
            item.update(priority=50, cooldown_ms=0)
        dialog = tk.Toplevel(self.root)
        dialog.title("Recurring rule inspector" if rules else "Action inspector")
        dialog.transient(self.root)
        dialog.minsize(620, 540)
        dialog.grab_set()
        form = ttk.Frame(dialog, padding=18)
        form.pack(fill="both", expand=True)
        form.columnconfigure(1, weight=1)
        variables = {}
        definitions = [
            ("id","Action ID",()), ("kind","Kind",tuple(sorted(KINDS))),
            ("target","Target",("", *data["towers"], *data["setup"]["consumables"])),
            ("earliest","First wave",()), ("latest","Last wave",()), ("timeout_ms","Timeout (ms)",()),
            ("late","Missed wave window",("stop","skip")), ("retry","Retry",("observe","never")),
            ("after","Dependencies (JSON)",()), ("params","Parameters (JSON)",()),
            ("when","Prerequisites (JSON)",()), ("verify","Expected outcome (JSON)",()),
            ("review","Recording review",("","required")),
        ]
        json_fields = {"after","params","when","verify"}
        number_fields = {"earliest","latest","timeout_ms"}
        if rules:
            definitions.extend((("priority","Priority",()),("cooldown_ms","Cooldown (ms)",()),
                                ("rotation","Rotation group",()),("spacing_ms","Rotation spacing (ms)",())))
            number_fields.update(("priority","cooldown_ms","spacing_ms"))
        for row,(key,label,options) in enumerate(definitions):
            ttk.Label(form,text=label).grid(row=row,column=0,sticky="w",pady=4,padx=(0,10))
            raw = item.get(key)
            value = json.dumps(raw,ensure_ascii=False) if key in json_fields else str(raw) if raw is not None else ""
            variables[key] = tk.StringVar(value=value)
            if options:
                field = ttk.Combobox(form,textvariable=variables[key],values=options,state="readonly")
            else:
                field = ttk.Entry(form,textvariable=variables[key])
            field.grid(row=row,column=1,sticky="ew",pady=4)

        def apply(delete=False):
            try:
                if delete:
                    data[collection].pop(index)
                else:
                    update = dict(item)
                    for key, variable in variables.items():
                        raw = variable.get()
                        if key in json_fields:
                            update[key] = json.loads(raw)
                        elif key in number_fields:
                            update[key] = int(raw) if raw else None
                        elif key == "review" and not raw:
                            update.pop(key, None)
                        else:
                            update[key] = raw or None
                    if create:
                        data[collection].append(update)
                    else:
                        data[collection][index] = update
                errors = validate(data)
                if errors:
                    raise ValueError("\n".join(errors))
            except ValueError as error:
                if delete:
                    data[collection].insert(index,item)
                elif create and len(data[collection]) > index:
                    data[collection].pop()
                elif not create:
                    data[collection][index] = item
                messagebox.showerror("Action validation",str(error),parent=dialog)
                return
            self.set_editor(data)
            self.save_editor(silent=True)
            dialog.destroy()

        controls = ttk.Frame(form)
        controls.grid(row=len(definitions),column=0,columnspan=2,sticky="w",pady=(8,0))
        self.button(controls,"Save action",apply,primary=True)
        if not create:
            self.button(controls,"Remove action",lambda:apply(delete=True))
        self.button(controls,"Cancel",dialog.destroy)
        tools = ttk.Frame(form)
        tools.grid(row=len(definitions)+1,column=0,columnspan=2,sticky="w")
        preceding = data["actions"] if rules else data["actions"][:index]
        self.button(tools,"Choose dependencies",lambda: self.choose_dependencies(dialog, variables["after"], preceding))
        self.button(tools,"Add condition",lambda: self.add_condition(dialog,variables["when"]))
        self.button(tools,"Add outcome condition",lambda: self.add_condition(dialog,variables["verify"]))

    def edit_fields(self, parent, title, fields, apply):
        dialog = tk.Toplevel(parent)
        dialog.title(title)
        dialog.transient(parent)
        area = ttk.Frame(dialog, padding=16)
        area.pack(fill="both",expand=True)
        values = {}
        for index,(key,label,value,choices) in enumerate(fields):
            ttk.Label(area,text=label).grid(row=index,column=0,sticky="w",padx=(0,12),pady=4)
            variable = tk.StringVar(value=value)
            values[key] = variable
            if choices:
                entry = ttk.Combobox(area,textvariable=variable,values=choices,state="readonly",width=42)
            else:
                entry = ttk.Entry(area,textvariable=variable,width=44)
            entry.grid(row=index,column=1,sticky="ew",pady=4)
        def save():
            try:
                apply({key: value.get() for key,value in values.items()})
            except (ValueError,OSError) as error:
                messagebox.showerror(title,str(error),parent=dialog)
                return
            dialog.destroy()
        row = ttk.Frame(area)
        row.grid(row=len(fields),columnspan=2,sticky="w")
        self.button(row,"Apply",save,True)
        self.button(row,"Cancel",dialog.destroy)

    def edit_setup(self):
        try:
            data = self.editor_data()
        except ValueError as error:
            self.editor_note.set(str(error))
            return
        keys = (("map","Map"),("mode","Mode"),("speed","Speed"),("calibration","Calibration ID"),
                ("loadout","Loadout, comma separated"),("modifiers","Modifiers, comma separated"))
        def apply(values):
            for key in ("loadout","modifiers"):
                values[key] = [name.strip() for name in values[key].split(",") if name.strip()]
            values["speed"] = int(values["speed"])
            data["setup"].update(values)
            problems = validate(data)
            if problems:
                raise ValueError("\n".join(problems))
            self.set_editor(data)
            self.save_editor(silent=True)
        self.edit_fields(self.root,"Strategy setup",[
            (key,label,", ".join(data["setup"][key]) if key in ("loadout","modifiers") else str(data["setup"][key]),
             ("1","2") if key=="speed" else ()) for key,label in keys], apply)

    def choose_dependencies(self, parent, value, preceding):
        dialog = tk.Toplevel(parent)
        dialog.title("Preceding actions")
        dialog.transient(parent)
        selected = set(json.loads(value.get()))
        choices = tk.Listbox(dialog, selectmode="multiple", width=46)
        choices.pack(fill="both",expand=True,padx=12,pady=12)
        for n,action in enumerate(preceding):
            choices.insert("end",action["id"])
            if action["id"] in selected:
                choices.selection_set(n)
        def apply():
            value.set(json.dumps([preceding[index]["id"] for index in choices.curselection()]))
            dialog.destroy()
        self.button(dialog,"Apply",apply,True)

    def add_condition(self, parent, destination):
        def apply(values):
            raw = values["value"]
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = raw
            term = {"field":values["field"],"op":values["op"],"value":parsed}
            existing = json.loads(destination.get())
            join = values["join"]
            destination.set(json.dumps({join:[existing,term]} if existing and join != "replace" else term))
        self.edit_fields(parent,"Condition",[
            ("field","Observation","wave",tuple(sorted(FIELDS))),
            ("op","Comparison","ge",("eq","ge","le","in")),
            ("value","Value","1",()), ("join","Combine with current condition","all",("all","any","replace")),
        ],apply)

    def history_edit(self, direction):
        try:
            getattr(self.editor, f"edit_{direction}")()
        except tk.TclError:
            pass

    def ensure_range(self, fresh=False):
        if self.range and self.range.alive() and fresh:
            self.range.close()
        if not self.range or not self.range.alive():
            self.range = RangeWindow(self.root, self.scenario.get(), recording=self.record_click,
                                     stop=self.stop, pause=self.pause, focus_lost=self.record_focus_lost)
        self.range.window.lift()
        self.range.canvas.focus_force()
        self.update_target()

    def open_range(self):
        self.ensure_range()
        self.cal_note.set("Offline range open. Use Capture range to inspect its pixels.")

    def update_target(self):
        self.target = (Target(self.range.window.winfo_id(), self.range.canvas.winfo_id(), self.range.bounds())
                       if self.range and self.range.alive() else None)

    def start(self):
        if getattr(self, "_game_capture_pending", False):
            self.note.set("Wait for the passive capture to finish.")
            return
        if self.children_changed():
            return
        if self.edited == self.pick.get() and not self.save_editor(silent=True):
            self.note.set("Fix the strategy validation errors before starting.")
            return
        profile = self.profiles[self.pick.get()]
        self.record_mode = False
        try:
            # Validate the profile before opening or sending any input.
            self.engine = Engine(profile, InputArbiter(None), self.journal, interface=MOCK_INTERFACE, repeat=self.repeat.get())
            self.ensure_range(fresh=True)
            backend = Desktop(lambda: self.target)
            self.engine.arbiter.backend = backend
            self.worker = Worker(self.engine, backend)
            self.worker.start()
            self.last_preview = None
            self.history_at = 0.0
        except (OSError, ValueError, tk.TclError) as error:
            self.status.set("Start blocked")
            self.note.set(str(error).split("\n")[0])
            messagebox.showinfo("Start blocked", str(error), parent=self.root)

    def pause(self):
        if not self.children_changed():
            return
        pause = self.engine.arbiter.paused
        if pause.is_set():
            if self.range and self.range.alive():
                self.range.window.lift()
                self.range.canvas.focus_force()
            pause.clear()
        else:
            pause.set()

    def stop(self):
        self.record_mode = False
        if self.children_changed():
            self.engine.arbiter.stop()

    def close(self):
        if self.evidence_view is not None:
            self.evidence_view.stop()
        self.strategy_view.close_replay()
        self.stop_game_monitor()
        self.stop()
        if self.worker:
            self.worker.join(.7)
        if self.autosave:
            self.save_editor(silent=True)
        self.root.destroy()

    def poll(self):
        if self.current == "Game Monitor":
            self.strategy_view.poll()
            self.refresh_game_monitor()
        self.update_target()
        running = self.children_changed()
        self.start_btn.configure(state="disabled" if running else "normal")
        self.stop_btn.configure(state="normal" if running else "disabled")
        self.pause_btn.configure(state="normal" if running else "disabled")
        if self.engine:
            engine = self.engine
            if running or engine.done:
                self.status.set(engine.state)
                self.note.set(engine.note)
            elapsed = max(1, time.monotonic()-engine.started) if running else getattr(self, "elapsed", 1)
            self.elapsed = elapsed
            rate = f"{engine.coins*3600/elapsed:.0f}/h over session wall time" if engine.rewards else "No confirmed rewards"
            self.stats.set(f"{engine.wins} wins   {engine.losses} losses   {engine.interrupted} interrupted   "
                           f"{int(elapsed)} s   •   {engine.coins} confirmed coins   •   {rate}")
            last = engine.last
            if last and self.current == "Dashboard" and last.frame.id != self.last_preview:
                self.last_preview = last.frame.id
                self.show_capture(last.frame.image)
            if self.current == "Dashboard" and time.monotonic() > self.history_at:
                self.history_at = time.monotonic()+1
                feed = self.journal.feed(engine.session, 24)
                body = "\n\n".join(f"{row['status']}   {row['action']}" for row in feed)
                self.activity.configure(state="normal")
                self.activity.delete("1.0", "end")
                self.activity.insert("1.0", body)
                self.activity.configure(state="disabled")
        self.root.after(100, self.poll)

    def show_capture(self, image):
        preview = image.copy()
        preview.thumbnail((max(100,self.preview.winfo_width()-12), max(100,self.preview.winfo_height()-12)))
        self.preview_image = ImageTk.PhotoImage(preview, master=self.preview)
        self.preview.delete("all")
        self.preview.create_image(6, 6, anchor="nw", image=self.preview_image)

    def record_start(self):
        if self.children_changed():
            self.record_note.set("Stop the running session before recording.")
            return
        try:
            profile = self.editor_data()
        except (ValueError, RecursionError) as error:
            self.record_note.set(str(error).split("\n")[0])
            return
        self.recorder = Recorder(self.directory/"recordings", profile)
        self.record_mode = True
        self.record_count = 0
        self.ensure_range(fresh=True)
        self.record_note.set("Recording clicks and camera arrow keys in the offline range. Open Review recording to stop.")

    def record_focus_lost(self):
        if self.recorder:
            self.recorder.discard()

    def record_click(self, point, timestamp, image, *, before, key=None):
        if not self.record_mode or self.children_changed() or self.range.canvas.focus_get() != self.range.canvas:
            return
        self.recorder.event(point, timestamp, image, before, key=key)
        if not before:
            self.record_count = len(self.recorder.entries)
            self.record_note.set(f"{self.record_count} recorded inputs • review to edit or add semantic drafts.")
            if self.record_count == 60:
                self.record_mode = False

    def record_review(self):
        self.record_mode = False
        if not self.recorder or not self.recorder.entries:
            self.record_note.set("No recording available.")
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Recording review")
        dialog.geometry("840x560")
        view = self.table(dialog, (("Input",95),("Screen",160),("Classification",180),("Draft",330)))
        for entry in self.recorder.entries:
            draft = entry["draft"]
            view.insert("", "end", iid=str(entry["id"]), values=(f"{entry['id']} · {entry.get('control','left')}", entry["state"],
                        "Review needed" if draft else "Unclassified", f"{draft['kind']} {draft['target']}" if draft else ""))
        row = ttk.Frame(dialog, padding=6)
        row.pack(fill="x")

        def add():
            selected = view.selection()
            if not selected:
                return
            entry = self.recorder.entries[int(selected[0])-1]
            if not entry["draft"]:
                messagebox.showinfo("Recording", "This click has no supported semantic interpretation.", parent=dialog)
                return
            try:
                data = self.editor_data()
                data["actions"].append(entry["draft"])
                errors = validate(data)
                if errors:
                    raise ValueError("\n".join(errors))
                self.set_editor(data)
                self.save_editor(silent=True)
                self.record_note.set("Draft added. Review its conditions and verifier, then remove its review marker.")
                dialog.destroy()
            except ValueError as error:
                messagebox.showerror("Recording", str(error), parent=dialog)

        def evidence():
            selected = view.selection()
            if selected:
                entry = self.recorder.entries[int(selected[0])-1]
                self.image_dialog(self.recorder.directory / entry["after"], "Recorded post-click evidence")

        self.button(row, "Open evidence", evidence)
        self.button(row, "Add draft to editor", add, True)

    def grab_range(self):
        self.ensure_range()
        self.root.after(160, self.complete_grab)

    def complete_grab(self):
        if self.target:
            try:
                self.set_calibration(capture_pixels(self.target.bounds))
            except OSError as error:
                self.cal_note.set(str(error))

    def load_image(self):
        path = filedialog.askopenfilename(parent=self.root, filetypes=[("Screenshots","*.png *.jpg *.jpeg *.bmp")])
        if path:
            try:
                with Image.open(path) as image:
                    if image.width*image.height > 20_000_000:
                        raise ValueError("Screenshot exceeds the image size limit.")
                    self.set_calibration(image.convert("RGB"), path=Path(path))
            except (OSError, ValueError, Image.DecompressionBombError) as error:
                self.cal_note.set(str(error))

    def set_calibration(self, image, *, path=None):
        self.calibration = image
        self.calibration_path = path
        self.operator_regions = {}
        self.points, self.cal_regions, self.region_origin = {}, {}, None
        stamp = time.monotonic()
        obs = recognize(Frame(1, stamp, image, (0, 0, *image.size)), now=stamp)
        values = "  •  ".join(f"{name}: {obs.get(name)}" for name in ("wave","cash","selected","level") if obs.get(name) is not None)
        state = obs.state or "Unknown"
        self.cal_note.set(f"{image.width} × {image.height}  •  Mock detector: {state}" + (f"  •  {values}" if values else ""))
        self.draw_calibration()

    def inspect_operator_panel(self):
        from .operator import ANNOTATION, inspect_file
        image_path = getattr(self, "calibration_path", None)
        if image_path is None:
            self.cal_note.set("Load a TDS client screenshot before inspecting the Operator panel.")
            return
        sibling = image_path.with_name("capture.json")
        metadata = tk.StringVar(value=str(sibling) if sibling.is_file() else "")
        correction = tk.StringVar(value=str(ANNOTATION))
        show = tk.BooleanVar(value=False)
        dialog = tk.Toplevel(self.root)
        dialog.title("Passive Operator inspection")
        dialog.transient(self.root)
        dialog.grab_set()
        layout = ttk.Frame(dialog, padding=15)
        layout.pack(fill="both",expand=True)
        for label, field in (("Capture metadata",metadata),("Viewport annotation",correction)):
            row = ttk.Frame(layout)
            row.pack(fill="x")
            ttk.Label(row,text=label,width=20).pack(side="left")
            ttk.Entry(row,textvariable=field,width=60).pack(side="left",fill="x",expand=True,padx=6)
            def choose(target=field):
                name = filedialog.askopenfilename(parent=dialog,filetypes=[("JSON","*.json")])
                if name:
                    target.set(name)
            self.button(row,"Choose JSON",choose)
        status = ttk.Label(layout,wraplength=860,justify="left")
        status.pack(anchor="w", pady=8)
        table = ttk.Frame(layout)
        table.pack(fill="both",expand=True)
        results = self.table(table,(("Field",145),("Value",95),("Similarity",85),("Detector",180),("Region / evidence",345)))
        current = {}

        def show_regions():
            self.operator_regions = current.copy() if show.get() else {}
            self.draw_calibration()

        def inspect():
            results.delete(*results.get_children())
            current.clear()
            try:
                if not metadata.get():
                    raise ValueError("Choose the screenshot's capture.json first.")
                result = inspect_file(image_path,Path(metadata.get()),
                                      Path(correction.get()) if correction.get() else None)
            except (OSError,ValueError,Image.DecompressionBombError) as error:
                status.configure(text=str(error))
                show_regions()
                return
            viewport = result.viewport.effective
            description = (f"{viewport.size[0]} × {viewport.size[1]}, {viewport.dpi} DPI, "
                           f"{viewport.mode}, {viewport.language}, UI scale {viewport.ui_scale_percent}%")
            if result.viewport.correction:
                description += f"\nDeclared {result.viewport.declared.mode}. {result.viewport.correction}"
            if result.rejection:
                description += f"\n{result.rejection}"
            status.configure(text=description)
            labels = {"operator":"Selected panel","level":"Displayed level","cash":"Current cash",
                      "quote":"Next upgrade quote","card":"Upgrade card","cash_covers_quote":"Cash covers quote"}
            for key,evidence in result.fields.items():
                reading = evidence.reading
                value = reading.value
                display = "Unknown" if value is None else "Yes" if value is True else "No" if value is False else str(value)
                region = str(reading.region) if reading.region != (0,0,0,0) else "Computed"
                score = "—" if key == "cash_covers_quote" else f"{reading.quality:.3f}"
                results.insert("","end",values=(labels[key],display,score,reading.detector,
                                                 f"{region} {evidence.reason}"))
                if reading.region != (0,0,0,0):
                    current[labels[key]] = reading.region
            show_regions()

        buttons = ttk.Frame(layout)
        buttons.pack(fill="x",pady=(4,0))
        self.button(buttons,"Inspect",inspect,True)
        self.button(buttons,"Close",dialog.destroy)
        ttk.Checkbutton(buttons,text="Show regions in preview",variable=show,command=show_regions).pack(side="left")
        inspect()

    def draw_calibration(self):
        if not self.calibration:
            return
        image = self.calibration.copy()
        image.thumbnail((max(1, self.cal_canvas.winfo_width()-16), max(1, self.cal_canvas.winfo_height()-16)))
        scale = image.width/self.calibration.width
        self.cal_scale, self.cal_display = scale, image.size
        draw = ImageDraw.Draw(image)
        for name, (x, y) in self.points.items():
            x, y = int(x*scale), int(y*scale)
            draw.ellipse((x-4,y-4,x+4,y+4), outline=ACCENT, width=2)
            draw.text((x+6, y+3), name, fill=ACCENT)
        for name, region in self.cal_regions.items():
            box = tuple(int(value*scale) for value in region)
            draw.rectangle(box, outline=ACCENT, width=2)
            draw.text((box[0]+3,box[1]+3), name, fill=ACCENT)
        for region in getattr(self,"operator_regions",{}).values():
            box = tuple(round(value*scale) for value in region)
            draw.rectangle(box,outline="#76dcf0",width=2)
        self.cal_photo = ImageTk.PhotoImage(image, master=self.cal_canvas)
        self.cal_canvas.delete("all")
        self.cal_canvas.create_image(8, 8, image=self.cal_photo, anchor="nw")

    def cal_click(self, event):
        if not self.calibration or not 0 <= event.x-8 < self.cal_display[0] or not 0 <= event.y-8 < self.cal_display[1]:
            return
        name = self.marker.get().strip()
        if name not in self.points and name not in self.cal_regions and len(self.points)+len(self.cal_regions) >= 64:
            self.cal_note.set("A calibration draft supports up to 64 named points or regions.")
            return
        if not name or len(name) > 80:
            self.cal_note.set("Enter a marker name of 1–80 characters.")
            return
        point = (min(self.calibration.width-1,int((event.x-8)/self.cal_scale)),
                 min(self.calibration.height-1,int((event.y-8)/self.cal_scale)))
        if self.marker_mode.get() == "Point":
            self.points[name] = point
            self.cal_note.set(f"{name}: {point}")
        elif self.region_origin is None:
            self.region_origin = (name, point)
            self.cal_note.set("Click the opposite corner.")
        else:
            name, first = self.region_origin
            box = (min(point[0], first[0]), min(point[1], first[1]),
                   max(point[0], first[0]), max(point[1], first[1]))
            if not bounds_are_valid(box,self.calibration.size):
                self.cal_note.set("Choose a corner that gives the region a positive width and height.")
                return
            self.cal_regions[name] = box
            self.region_origin = None
            self.cal_note.set(f"{name}: {box}")
        self.draw_calibration()

    def open_calibration_draft(self):
        path = filedialog.askopenfilename(parent=self.root, filetypes=[("Calibration JSON","*.json")])
        if not path:
            return
        try:
            image, points, regions = restore_draft(Path(path))
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            self.cal_note.set(str(error))
            return
        self.set_calibration(image)
        self.points, self.cal_regions = points, regions
        self.cal_note.set(f"Restored {len(points)} points and {len(regions)} regions.")
        self.draw_calibration()

    def bind_calibration(self):
        source = filedialog.askopenfilename(parent=self.root,filetypes=[("Calibration JSON","*.json")])
        if not source:
            return
        path = Path(source)
        def apply(values):
            from tempfile import TemporaryDirectory
            import shutil
            data = read_json(path)
            restore_draft(path)
            controls = {}
            for row in values["controls"].split(","):
                if row.strip():
                    name, point = row.split("=",1)
                    controls[name.strip()] = point.strip()
            data["runtime"] = {
                **(data.get("runtime") or {}),
                "id":values["id"],
                "viewport":{"dpi":int(values["dpi"]),"mode":values["mode"],"language":values["language"],
                            "ui_scale_percent":int(values["scale"])},
                "landmarks":[part.strip() for part in values["anchors"].split(",") if part.strip()],
                "templates":[part.strip() for part in values["templates"].split(",") if part.strip()],
                "controls":controls,
            }
            with TemporaryDirectory() as temp:
                copy = Path(temp)/"calibration.json"
                shutil.copyfile(path.parent/"reference.png",copy.parent/"reference.png")
                write_json(copy,data)
                binding = Binding.load(copy)
            write_json(path,data,backup=True)
            self.cal_note.set(f"Validated {binding.id}. Available for passive comparison.")
        self.edit_fields(self.root,"Bind runtime calibration",[
            ("id","Calibration ID","",()),("dpi","Measured DPI","96",()),
            ("mode","Display mode","windowed",("windowed","fullscreen")),
            ("language","UI language","en",()),("scale","UI scale (%)","100",()),
            ("anchors","Landmark regions (comma separated)","",()),
            ("templates","Observation regions (comma separated)","",()),
            ("controls","Control=point bindings (comma separated)","",()),
        ],apply)

    def check_runtime_calibration(self):
        source = filedialog.askopenfilename(parent=self.root,filetypes=[("Calibration JSON","*.json")])
        if not source:
            return
        try:
            binding = Binding.load(Path(source))
        except (ValueError,OSError,Image.DecompressionBombError) as error:
            self.cal_note.set(str(error))
            return
        frame_path = filedialog.askopenfilename(parent=self.root,filetypes=[("Current screenshot","*.png *.jpg *.jpeg")])
        if not frame_path:
            return

        def apply(values):
            with Image.open(frame_path) as image:
                if image.size != binding.viewport.size:
                    raise ValueError("Screenshot size differs from the binding.")
                current = image.convert("RGB")
            stamp = time.monotonic()
            frame = Frame(1,stamp,current,(0,0,*current.size))
            viewport = Viewport(current.size,int(values["dpi"]),values["mode"],values["language"],int(values["scale"]))
            readings = binding.observe(frame,viewport,now=stamp)
            if readings is None:
                self.cal_note.set(f"{binding.id}: viewport or landmark evidence did not match.")
                return
            self.cal_note.set(f"{binding.id}: landmarks matched. " +
                              ", ".join(f"{key} {'matched' if value.value else 'mismatch'}"
                                        for key,value in readings.items()))

        self.edit_fields(self.root,"Current screenshot settings",[
            ("dpi","Observed DPI","",()), ("mode","Display mode","windowed",("windowed","fullscreen")),
            ("language","UI language","",()), ("scale","UI scale (%)","",()),
        ],apply)

    def evidence_session_dialog(self):
        if self.evidence_view is None:
            self.evidence_view = EvidenceView(self)
        self.evidence_view.dialog.deiconify()
        self.evidence_view.dialog.lift()

    def capture_game_frame(self):
        from .game_capture import SAMPLES, capture_burst
        if sys.platform != "win32":
            self.cal_note.set("Passive Roblox client capture requires Windows. You can open an existing screenshot here.")
            return
        if self.children_changed() or getattr(self, "_game_capture_pending", False):
            self.cal_note.set("Wait for the current capture or stop the offline session first.")
            return

        def apply(values):
            if self.children_changed() or getattr(self, "_game_capture_pending", False):
                raise ValueError("Wait for the current capture or stop the offline session first.")
            scale = int(values["scale"])
            count = int(values["count"])
            if not 1 <= count <= 8:
                raise ValueError("Choose between one and eight full client captures.")
            if not 25 <= scale <= 400:
                raise ValueError("Enter the observed UI scale between 25 and 400 percent.")
            from .profile import identifier
            if not identifier(values["language"]):
                raise ValueError("Use a short UI language code such as en.")
            self.settings["game_capture"] = {"mode":values["mode"],"language":values["language"],"scale":scale}
            write_json(self.directory/"settings.json",self.settings,backup=True)
            self._game_capture_pending = True
            result = SimpleQueue()
            self.cal_note.set("Switch to the visible Roblox Player within five seconds. Capture saves locally.")

            def capture():
                try:
                    result.put(capture_burst(self.directory/"game-captures",values["label"],count=count,
                                             mode=values["mode"],language=values["language"],scale=scale))
                except Exception as error:
                    result.put(error)

            def finish():
                try:
                    output = result.get_nowait()
                except Empty:
                    self.root.after(150,finish)
                    return
                self._game_capture_pending = False
                if isinstance(output,Exception):
                    self.cal_note.set(str(output))
                    return
                folder, captures, issue = output
                latest = captures[-1]/"client.png"
                with Image.open(latest) as image:
                    self.set_calibration(image.convert("RGB"), path=latest)
                note = f"Saved {len(captures)} screenshot pair(s) to {folder}."
                self.cal_note.set(f"{note} Capture stopped. {issue}" if issue else note)

            def start_capture():
                threading.Thread(target=capture,daemon=True,name="passive-capture").start()
                finish()

            self.root.after(5000,start_capture)

        preferences = self.settings.get("game_capture")
        if not isinstance(preferences,dict):
            preferences = {}
        self.edit_fields(self.root,"Capture Roblox client evidence",[
            ("label","Evidence label","loadout-idle",SAMPLES),
            ("mode","Observed display mode",preferences.get("mode","windowed"),("windowed","fullscreen")),
            ("language","Observed UI language",preferences.get("language","en"),()),
            ("scale","Observed UI scale (%)",preferences.get("scale",100),()),
            ("count","Frames (one or short burst)","1",("1","4","8")),
        ],apply)

    def compare_calibration(self):
        if not self.calibration or not self.cal_regions:
            self.cal_note.set("Mark a reference region before comparing a second screenshot.")
            return
        path = filedialog.askopenfilename(parent=self.root, filetypes=[("Screenshots","*.png *.jpg *.jpeg *.bmp")])
        if not path:
            return
        try:
            with Image.open(path) as source:
                if source.width*source.height > 20_000_000:
                    raise ValueError("Screenshot exceeds the image size limit.")
                current = source.convert("RGB")
        except (ValueError, OSError) as error:
            self.cal_note.set(str(error))
            return
        stamp = time.monotonic()
        frame = Frame(1, stamp, current, (0,0,*current.size))
        templates = tuple(Template(name, box) for name,box in self.cal_regions.items())
        readings = inspect(self.calibration,frame,templates,now=stamp)
        dialog = tk.Toplevel(self.root)
        dialog.title("Reference and current capture")
        layout = ttk.Frame(dialog,padding=14)
        layout.pack(fill="both",expand=True)
        images = ttk.Frame(layout)
        images.pack(fill="x")
        dialog.photos = []
        for name,picture in (("Reference",self.calibration),("Current",current)):
            preview = picture.copy()
            annotated = ImageDraw.Draw(preview)
            for region in self.cal_regions.values():
                if bounds_are_valid(region,preview.size):
                    annotated.rectangle(region,outline=ACCENT,width=3)
            preview.thumbnail((460,330))
            photo = ImageTk.PhotoImage(preview,master=dialog)
            dialog.photos.append(photo)
            pane = ttk.Frame(images,padding=(0,0,10,8))
            pane.pack(side="left")
            ttk.Label(pane,text=name,style="Muted.TLabel").pack(anchor="w")
            ttk.Label(pane,image=photo).pack()
        table = ttk.Frame(layout)
        table.pack(fill="both",expand=True)
        results = self.table(table,(("Region",220),("Evidence",130),("Similarity",100),("Threshold",100)))
        for template in templates:
            reading = readings[template.name]
            label = "Unknown" if reading.value is None else "Match" if reading.value else "Mismatch"
            results.insert("", "end", values=(template.name,label,
                           f"{reading.quality:.1%}" if reading.value is not None else "Unavailable",
                           f"{template.threshold:.1%}"))
        if self.calibration.size != current.size:
            self.cal_note.set(f"Viewport mismatch. Reference {self.calibration.size}; current {current.size}.")
        else:
            self.cal_note.set(f"Compared {len(templates)} regions against the reference.")

    def save_calibration(self):
        if not self.calibration:
            self.cal_note.set("Capture or open an image before saving.")
            return
        draft = self.directory/"calibration"/uuid4().hex[:12]
        draft.mkdir(parents=True)
        self.calibration.save(draft/"reference.png")
        templates = []
        for name,box in self.cal_regions.items():
            if bounds_are_valid(box,self.calibration.size):
                filename = f"region-{len(templates)+1:02}.png"
                self.calibration.crop(box).save(draft/filename)
                templates.append({"name":name,"bounds":box,"image":filename,"threshold":.96})
        write_json(draft/"calibration.json", {"schema_version":1, "status":"draft", "reference":"reference.png",
                                             "size":self.calibration.size, "points":self.points, "regions":self.cal_regions,
                                             "templates":templates})
        self.cal_note.set(f"Draft saved to {draft}")

    def refresh_history(self):
        self.matches = self.journal.history()
        self.history.delete(*self.history.get_children())
        for index,row in enumerate(self.matches):
            detail = json.loads(row["details"])
            self.history.insert("", "end", iid=str(index), values=(
                time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(row["timestamp"])),
                row["profile"], row["outcome"], f"{row['duration']:.1f} s",
                row["reward"] if row["reward"] is not None else "Unknown", detail.get("reason", "")))

    def open_evidence(self):
        selected = self.history.selection()
        if not selected:
            return
        detail = json.loads(self.matches[int(selected[0])]["details"])
        name = detail.get("image")
        if name and Path(name).name == name:
            self.image_dialog(self.journal.folder/name, "Match evidence")
        else:
            messagebox.showinfo("Match evidence", "This match has no retained screenshot.", parent=self.root)

    def image_dialog(self, path, title):
        try:
            with Image.open(path) as source:
                image = source.copy()
            self.show_local_image(image, title)
        except OSError as error:
            messagebox.showinfo(title, str(error), parent=self.root)

    def show_local_image(self, image, title):
        image.thumbnail((900, 580))
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.photo = ImageTk.PhotoImage(image, master=dialog)
        ttk.Label(dialog, image=dialog.photo).pack()

    def export_diagnostics(self):
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension=".zip", initialfile="tds-diagnostics.zip")
        if not path:
            return
        try:
            with ZipFile(path,"w",ZIP_DEFLATED) as dest:
                dest.writestr("matches.json", json.dumps(self.journal.history(2000), indent=2))
                dest.writestr("events.json", json.dumps(self.journal.feed(limit=20000), indent=2))
                for image in self.journal.folder.glob("*.png"):
                    dest.write(image, "evidence/"+image.name)
        except OSError as error:
            messagebox.showerror("Export diagnostics", str(error), parent=self.root)


def main(argv=None):
    parser = argparse.ArgumentParser(description="TDS Macro offline desktop application")
    parser.add_argument("--data-dir", type=Path, default=data_dir())
    args = parser.parse_args(argv)
    configure_dpi()
    root = tk.Tk()

    def report_callback(exc_type, exc, trace):
        logging.error("Desktop callback failed", exc_info=(exc_type, exc, trace))

    root.report_callback_exception = report_callback
    App(root, args.data_dir)
    root.mainloop()
