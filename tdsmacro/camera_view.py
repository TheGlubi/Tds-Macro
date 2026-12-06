"""Mark Cataclysm viewpoints and strategy placement points on a local capture."""
import tkinter as tk
from tkinter import filedialog, ttk
from pathlib import Path

from PIL import Image, ImageTk

from .camera_calibration import ANCHORS, CameraCalibration, load_camera_frame
from .camera_registration import DynamicCamera, validated_polygon
from .profile import read_json
from .tds_dry_run import TEEHEE_PATH


SURFACES = tuple(f"Surface {number}" for number in range(1, 9))


class CameraEditor:
    def __init__(self, app, path, *, dynamic=False):
        self.path = path
        self.app = app
        self.dynamic = dynamic
        self.projected = None
        self.vertices = []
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
        choices = SURFACES if dynamic else ANCHORS
        self.selected = tk.StringVar(master=self.dialog, value=choices[0])
        self.zoom = tk.BooleanVar(master=self.dialog)
        selector = ttk.Combobox(marks, textvariable=self.selected, state="readonly", width=40,
                                values=(*choices, *self.slots))
        selector.pack(side="left", padx=(0, 10))
        selector.bind("<<ComboboxSelected>>", self.changed)
        if dynamic:
            app.button(marks, "Finish surface", self.finish_surface)
            app.button(marks, "Back to reference", self.back_to_reference)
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
        self.vertices.clear()
        self.draw()
        if self.projected:
            self.show_projection_status()

    def choose(self):
        path = filedialog.askopenfilename(parent=self.dialog, title="Full Cataclysm client PNG",
                                          filetypes=[("Client screenshot", "*.png")])
        return load_camera_frame(Path(path)) if path else None

    def stored(self):
        cls = DynamicCamera if self.dynamic else CameraCalibration
        return cls.load(self.path, self.slots.values())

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
            except (KeyError, TypeError, OSError, ValueError, Image.DecompressionBombError):
                pass
        if self.dynamic:
            from hashlib import sha256
            digest = sha256(frame.image.tobytes()).hexdigest()
            matched = existing is not None and existing.reference_digest == digest
        else:
            matched = bool(existing and all(anchor.passed for anchor in existing.compare(frame)))
        self.frame = frame
        self.projected = None
        self.corner = None
        self.vertices.clear()
        if self.dynamic:
            self.regions = {item.name: item.polygon for item in existing.surfaces} if matched else {}
            self.points = existing.marks.copy() if matched else {}
        else:
            self.regions = {item.name: item.box for item in existing.landmarks} if matched else {}
            self.points = existing.placements.copy() if matched else {}
        self.note.set("Saved view matched. You can refine the marks." if matched else
                      "Mark 3–8 corners of a single terrain plane, then finish the surface." if self.dynamic else
                      "Mark two permanent terrain edges with two clicks each. Choose a tower ID and click its intended point.")
        self.update_count()
        self.draw()

    def compare(self):
        try:
            candidate = self.choose()
            if candidate is None:
                return
            camera = self.draft() if self.frame else self.stored()
            if self.dynamic:
                result = camera.register(candidate)
                self.projected = candidate, result
                self.show_projection_status()
                self.draw()
                return
            scores = camera.compare(candidate)
            if scores is None:
                raise ValueError("The current capture does not match the supported viewport.")
            details = " · ".join(f"{item.name}: {'match' if item.passed else 'mismatch'} "
                                 f"({item.pixels:.0%} color, {item.structure:.0%} edges)" for item in scores)
            self.note.set(details)
        except (KeyError, TypeError, OSError, ValueError, Image.DecompressionBombError) as error:
            self.note.set(str(error))

    def show_projection_status(self):
        _, result = self.projected
        selected = self.slots.get(self.selected.get())
        status = " · ".join(f"{fit.name}: {fit.inliers}/{fit.candidates} inliers. {fit.reason}"
                            for fit in result.surfaces)
        issue = result.rejected.get(selected)
        if issue:
            status = f"{self.selected.get()}: {issue}\n{status}"
        self.note.set(f"{len(result.points)} projected · {len(result.rejected)} withheld. {status}")

    def mark(self, event):
        if self.frame is None or self.projected is not None:
            return
        x = int(self.canvas.canvasx(event.x) / self.scale_x)
        y = int(self.canvas.canvasy(event.y) / self.scale_y)
        if not (0 <= x < self.frame.image.width and 0 <= y < self.frame.image.height):
            return
        name = self.selected.get()
        if self.dynamic:
            if name in self.slots:
                import cv2
                import numpy as np
                options = [key for key, polygon in self.regions.items() if cv2.pointPolygonTest(
                    np.asarray(polygon, np.float32), (x, y), False) > 0]
                if len(options) != 1:
                    self.note.set("Mark a point inside exactly one saved surface.")
                    return
                self.points[self.slots[name]] = (options[0], x, y)
                self.note.set(f"{name} belongs to {options[0]}.")
            elif len(self.vertices) < 8:
                self.vertices.append((x, y))
            self.update_count()
            self.draw()
            return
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
        if self.dynamic:
            self.points = {slot: mark for slot, mark in self.points.items() if mark[0] != name}
        self.vertices.clear()
        self.corner = None
        self.update_count()
        self.draw()

    def draft(self):
        if self.frame is None:
            raise ValueError("Open a full Cataclysm reference capture first.")
        cls = DynamicCamera if self.dynamic else CameraCalibration
        return cls.from_frame(self.frame, self.regions, self.points, self.slots.values())

    def finish_surface(self):
        if self.selected.get() not in SURFACES or self.projected is not None:
            return
        try:
            self.regions[self.selected.get()] = validated_polygon(self.vertices)
        except ValueError as error:
            self.note.set(str(error))
            return
        self.vertices.clear()
        self.note.set("Surface saved in the draft. Choose a tower ID to mark a placement within this surface.")
        self.update_count()
        self.draw()

    def back_to_reference(self):
        self.projected = None
        self.draw()

    def save(self):
        try:
            self.draft().save(self.path)
            self.note.set("Saved locally. The next monitor session will check this camera reference.")
        except (OSError, ValueError) as error:
            self.note.set(str(error))

    def update_count(self):
        kind = f"Surfaces {len(self.regions)}" if self.dynamic else f"Landmarks {len(self.regions)}/2"
        self.count.set(f"{kind} · strategy placements {len(self.points)}/{len(self.slots)}")

    def draw(self):
        active = self.projected[0] if self.projected else self.frame
        if active is None:
            return
        source = active.image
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
        if self.dynamic:
            self.draw_surfaces()
            return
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

    def draw_surfaces(self):
        def scaled(point):
            return point[0]*self.scale_x, point[1]*self.scale_y

        if self.projected:
            points = self.projected[1].points
        else:
            for polygon in self.regions.values():
                vertices = [coordinate for point in polygon for coordinate in scaled(point)]
                self.canvas.create_polygon(vertices, outline="#76dcf0", fill="", width=2)
            for point in self.vertices:
                x, y = scaled(point)
                self.canvas.create_oval(x-3, y-3, x+3, y+3, outline="#76dcf0", width=2)
            points = {key: mark[1:] for key, mark in self.points.items()}
        for label, slot in self.slots.items():
            if slot in points:
                x, y = scaled(points[slot])
                self.canvas.create_oval(x-4, y-4, x+4, y+4, outline="#ffbb59", width=2)
                self.canvas.create_text(x+6, y, text=label.split(" · ")[0], anchor="w", fill="#ffbb59")
