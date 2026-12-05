"""Mark Cataclysm viewpoints and strategy placement points on a local capture."""
import tkinter as tk
from tkinter import filedialog, ttk
from pathlib import Path

from PIL import Image, ImageTk

from .camera_calibration import ANCHORS, CameraCalibration, load_camera_frame
from .profile import read_json
from .tds_dry_run import TEEHEE_PATH


class CameraEditor:
    def __init__(self, app, path):
        self.path = path
        self.app = app
        self.dialog = tk.Toplevel(app.root)
        self.dialog.title("Cataclysm camera and placements")
        self.dialog.geometry("1060x680")
        self.dialog.minsize(820, 480)
        self.dialog.transient(app.root)
        self.frame = None
        self.regions, self.points = {}, {}
        self.corner = None
        towers = read_json(TEEHEE_PATH)["towers"]
        self.slots = {f"{name} · {tower['type']}": tower["placement"] for name, tower in towers.items()}
        layout = ttk.Frame(self.dialog, padding=12)
        layout.pack(fill="both", expand=True)
        toolbar = ttk.Frame(layout)
        toolbar.pack(fill="x")
        for title, callback in (("Open reference capture", self.open_reference), ("Check another capture", self.compare),
                                ("Save local calibration", self.save), ("Remove mark", self.remove)):
            app.button(toolbar, title, callback)
        marks = ttk.Frame(layout)
        marks.pack(fill="x")
        self.selected = tk.StringVar(master=self.dialog, value=ANCHORS[0])
        self.zoom = tk.BooleanVar(master=self.dialog)
        selector = ttk.Combobox(marks, textvariable=self.selected, state="readonly", width=40,
                                values=(*ANCHORS, *self.slots))
        selector.pack(side="left", padx=(0, 10))
        selector.bind("<<ComboboxSelected>>", self.changed)
        ttk.Checkbutton(marks, text="Actual size", variable=self.zoom, command=self.draw).pack(side="left")
        self.note = tk.StringVar(master=self.dialog, value="Open a full Cataclysm client capture with its capture.json.")
        self.count = tk.StringVar(master=self.dialog)
        ttk.Label(layout, textvariable=self.note, wraplength=850).pack(anchor="w", pady=(5, 2))
        ttk.Label(layout, textvariable=self.count, style="Muted.TLabel").pack(anchor="w", pady=(0, 5))
        preview = ttk.Frame(layout)
        preview.pack(fill="both", expand=True)
        preview.rowconfigure(0, weight=1)
        preview.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(preview, bg="#22262c", highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        horizontal = ttk.Scrollbar(preview, orient="horizontal", command=self.canvas.xview)
        vertical = ttk.Scrollbar(preview, orient="vertical", command=self.canvas.yview)
        horizontal.grid(row=1, column=0, sticky="ew")
        vertical.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(xscrollcommand=horizontal.set, yscrollcommand=vertical.set)
        self.canvas.bind("<Button-1>", self.mark)
        self.canvas.bind("<Configure>", lambda event: self.draw())
        self.update_count()

    def changed(self, _event):
        self.corner = None
        self.draw()

    def choose(self):
        path = filedialog.askopenfilename(parent=self.dialog, title="Full Cataclysm client PNG",
                                          filetypes=[("Client screenshot", "*.png")])
        return load_camera_frame(Path(path)) if path else None

    def stored(self):
        return CameraCalibration.load(self.path, self.slots.values())

    def open_reference(self):
        try:
            frame = self.choose()
            if frame is None:
                return
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            self.note.set(str(error))
            return
        existing = None
        if self.path.is_file():
            try:
                existing = self.stored()
            except (OSError, ValueError, Image.DecompressionBombError):
                pass
        matched = bool(existing and all(anchor.passed for anchor in existing.compare(frame)))
        self.frame = frame
        self.corner = None
        self.regions = {item.name: item.box for item in existing.landmarks} if matched else {}
        self.points = existing.placements.copy() if matched else {}
        self.note.set("Saved view matched. You can refine the marks." if matched else
                      "Mark two permanent terrain edges with two clicks each. Choose a tower ID and click its intended point.")
        self.update_count()
        self.draw()

    def compare(self):
        try:
            candidate = self.choose()
            if candidate is None:
                return
            camera = self.draft() if self.frame else self.stored()
            scores = camera.compare(candidate)
            if scores is None:
                raise ValueError("The current capture does not match the supported viewport.")
            details = " · ".join(f"{item.name}: {'match' if item.passed else 'mismatch'} "
                                 f"({item.pixels:.0%} color, {item.structure:.0%} edges)" for item in scores)
            self.note.set(details)
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            self.note.set(str(error))

    def mark(self, event):
        if self.frame is None:
            return
        x = int(self.canvas.canvasx(event.x) / self.scale_x)
        y = int(self.canvas.canvasy(event.y) / self.scale_y)
        if not (0 <= x < self.frame.image.width and 0 <= y < self.frame.image.height):
            return
        name = self.selected.get()
        if name in self.slots:
            self.points[self.slots[name]] = (x, y)
            self.note.set(f"{name} marked at ({x}, {y}).")
        elif self.corner is None:
            self.corner = x, y
            self.note.set(f"{name}: click the opposite corner.")
        else:
            cx, cy = self.corner
            self.corner = None
            self.regions[name] = (min(x, cx), min(y, cy), max(x, cx), max(y, cy))
            self.note.set(f"{name} marked. Choose a separate permanent edge for the other landmark.")
        self.update_count()
        self.draw()

    def remove(self):
        name = self.selected.get()
        self.points.pop(self.slots.get(name), None)
        self.regions.pop(name, None)
        self.corner = None
        self.update_count()
        self.draw()

    def draft(self):
        if self.frame is None:
            raise ValueError("Open a full Cataclysm reference capture first.")
        return CameraCalibration.from_frame(self.frame, self.regions, self.points, self.slots.values())

    def save(self):
        try:
            self.draft().save(self.path)
            self.note.set("Saved locally. The next monitor session will compare these landmarks on every capture.")
        except (OSError, ValueError) as error:
            self.note.set(str(error))

    def update_count(self):
        self.count.set(f"Landmarks {len(self.regions)}/2 · strategy placements {len(self.points)}/{len(self.slots)}")

    def draw(self):
        if self.frame is None:
            return
        source = self.frame.image
        image = source
        if not self.zoom.get():
            image = source.copy()
            image.thumbnail((max(1, self.canvas.winfo_width()), max(1, self.canvas.winfo_height())))
            self.canvas.xview_moveto(0)
            self.canvas.yview_moveto(0)
        self.scale_x, self.scale_y = image.width/source.width, image.height/source.height
        self.photo = ImageTk.PhotoImage(image, master=self.canvas)
        self.canvas.delete("all")
        self.canvas.configure(scrollregion=(0, 0, image.width, image.height))
        self.canvas.create_image(0, 0, image=self.photo, anchor="nw")
        for name, (x0, y0, x1, y1) in self.regions.items():
            box = (x0*self.scale_x, y0*self.scale_y, x1*self.scale_x, y1*self.scale_y)
            self.canvas.create_rectangle(box, outline="#76dcf0", width=2)
            self.canvas.create_text(box[0]+3, box[1]-3, text=name, anchor="sw", fill="#76dcf0")
        selected = self.selected.get()
        for title, slot in self.slots.items():
            if slot not in self.points:
                continue
            x, y = self.points[slot]
            x, y = x*self.scale_x, y*self.scale_y
            self.canvas.create_oval(x-3, y-3, x+3, y+3, outline="#ffbb59", width=2)
            if title == selected:
                self.canvas.create_text(x+6, y-3, text=title, anchor="w", fill="#ffbb59")
        if self.corner:
            x, y = self.corner[0]*self.scale_x, self.corner[1]*self.scale_y
            self.canvas.create_oval(x-3, y-3, x+3, y+3, outline="#76dcf0", width=2)
