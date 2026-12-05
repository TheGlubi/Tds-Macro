"""Tk view for the pending Teehee proposal and local recording replay."""
from pathlib import Path
from queue import Empty, SimpleQueue
import threading
import tkinter as tk
from tkinter import filedialog, ttk

from PIL import Image

from .tds_replay import read_sample, redact_sample, replay


class StrategyView:
    def __init__(self, app, parent):
        self.app = app
        self.parent = parent
        self.job = None
        self.samples = ()
        self.index = 0
        self.play_after = None
        self.action = tk.StringVar(master=parent)
        self.reason = tk.StringVar(master=parent)
        self.location = tk.StringVar(master=parent, value="Local replay")
        self.sample_number = tk.StringVar(master=parent, value="1")
        row = ttk.Frame(parent)
        row.pack(fill="x")
        self.app.button(row, "Open recording folder", self.load)
        self.close_button = self.app.button(row, "Close recording", self.close_replay)
        self.previous = self.app.button(row, "Previous", lambda: self.select(self.index-1))
        self.following = self.app.button(row, "Next", lambda: self.select(self.index+1))
        self.play = self.app.button(row, "Play", self.toggle_playback)
        self.jump_number = ttk.Entry(row, width=4, textvariable=self.sample_number)
        self.jump_number.pack(side="left", padx=4)
        self.jump = self.app.button(row, "Go", self.jump_to)
        self.crops = self.app.button(row, "View crops", self.show_crops)
        ttk.Label(parent, textvariable=self.location, style="Muted.TLabel").pack(anchor="w")
        ttk.Label(parent, textvariable=self.action, style="Accent.TLabel", wraplength=825).pack(anchor="w", pady=(6, 2))
        ttk.Label(parent, textvariable=self.reason, wraplength=825, justify="left").pack(anchor="w", pady=(0, 5))
        table = ttk.Frame(parent)
        table.pack(fill="both", expand=True)
        self.details = app.multiline(table, height=13, wrap="word", state="disabled")
        scroll = ttk.Scrollbar(table, command=self.details.yview)
        self.details.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.details.pack(fill="both", expand=True)
        self.last = None
        self.render(None)
        self.update_buttons()

    @property
    def replaying(self):
        return self.job is not None or bool(self.samples)

    def update_buttons(self):
        def set_enabled(widget, enabled):
            widget.state(["!disabled"] if enabled else ["disabled"])
        ready = bool(self.samples)
        set_enabled(self.close_button, self.replaying)
        set_enabled(self.previous, ready and self.index > 0)
        set_enabled(self.following, ready and self.index < len(self.samples)-1)
        for widget in (self.play, self.jump, self.jump_number, self.crops):
            set_enabled(widget, ready)

    def render(self, report):
        if report == self.last and self.action.get():
            return
        self.last = report
        self.action.set(report.action if report else "Teehee v1 Commander · passive evaluation")
        self.reason.set(report.reason if report else "Start monitoring or open a local recording to evaluate the strategy.")
        output = ""
        if report:
            output = f"Observed completed steps: {report.observed_steps}\n\n"
            output += "\n".join(f"{check.status} • {check.name}\n{check.detail}\n" for check in report.requirements)
            if report.rules:
                output += "\nRecurring rules\n" + "\n".join(report.rules)
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("1.0", output)
        self.details.configure(state="disabled")

    def load(self):
        folder = filedialog.askdirectory(parent=self.app.root, title="Extracted Game Monitor recording folder")
        if not folder:
            return
        self.close_replay()
        self.app.stop_game_monitor()
        self.folder = path = Path(folder)
        stop = threading.Event()
        done = SimpleQueue()
        self.job = stop, done
        self.location.set("Reading local samples…")
        self.app.display_replay("Reading local recording", None)
        self.update_buttons()

        def work():
            try:
                done.put(tuple(replay(path, cancelled=stop.is_set)))
            except (KeyError, OSError, TypeError, ValueError, Image.DecompressionBombError) as error:
                done.put(error)

        threading.Thread(target=work, name="tds-replay", daemon=True).start()

    def poll(self):
        if self.job is None:
            return
        try:
            result = self.job[1].get_nowait()
        except Empty:
            return
        self.job = None
        if isinstance(result, Exception):
            self.location.set(f"Replay unavailable. {result}")
            self.app.display_replay("Recording could not be read.", None)
        elif result:
            self.samples = result
            self.select(0)
        self.update_buttons()

    def select(self, index):
        if not 0 <= index < len(self.samples):
            return
        self.index = index
        sample = self.samples[index]
        status = f"Replay {index+1}/{len(self.samples)} · {sample.name} · recording +{sample.seconds:.1f} s"
        self.location.set(status)
        self.sample_number.set(str(index+1))
        self.app.display_replay(status, sample.fields)
        self.render(sample.strategy)
        self.update_buttons()

    def jump_to(self):
        try:
            index = int(self.sample_number.get())-1
        except ValueError:
            return
        self.select(index)

    def tick(self):
        self.play_after = None
        if self.index+1 < len(self.samples):
            self.select(self.index+1)
            self.play_after = self.parent.after(250, self.tick)
        else:
            self.play.configure(text="Play")

    def toggle_playback(self):
        if self.play_after:
            self.pause()
        elif self.samples:
            if self.index == len(self.samples)-1:
                self.select(0)
            self.play.configure(text="Pause")
            self.play_after = self.parent.after(250, self.tick)

    def pause(self):
        if self.play_after:
            self.parent.after_cancel(self.play_after)
            self.play_after = None
        self.play.configure(text="Play")

    def close_replay(self):
        was_replaying = self.replaying
        self.pause()
        if self.job:
            self.job[0].set()
            self.job = None
        self.samples = ()
        self.location.set("Local replay")
        self.update_buttons()
        if was_replaying:
            self.app.display_replay("Recording closed.", None)
            self.render(None)

    def show_crops(self):
        if self.samples:
            try:
                sample = self.samples[self.index]
                image, mapping, _ = read_sample(self.folder, sample.name)
                redact_sample(image, mapping)
                self.app.show_local_image(image, f"Replay crops · {sample.name}")
            except (KeyError, OSError, TypeError, ValueError, Image.DecompressionBombError) as error:
                self.location.set(f"Crops unavailable. {error}")
