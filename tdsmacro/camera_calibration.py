"""Local Cataclysm camera references and named viewport placement marks."""
from __future__ import annotations

from base64 import b64decode, b64encode
from dataclasses import asdict, dataclass
from io import BytesIO
from itertools import combinations
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageStat

from .calibration import bounds_are_valid, contrast_score, markers
from .operator import SUPPORTED, load_viewport, viewport_mismatches
from .profile import read_json, write_json
from .visual import Frame


ANCHOR_MIN_SIZE = 24
ANCHOR_MAX_SIZE = 192
ANCHORS = ("Landmark A", "Landmark B")


def edges(image):
    image = image.convert("L").filter(ImageFilter.FIND_EDGES)
    return image.crop((1, 1, image.width-1, image.height-1))


def load_camera_frame(path, *, frame_id=1, timestamp=0.0):
    metadata = path.with_name("capture.json")
    if load_viewport(path, metadata, annotation_path=None).effective != SUPPORTED:
        raise ValueError("The reference needs English 2560 × 1440 fullscreen, 96 DPI and 100% UI scale.")
    if read_json(metadata).get("client_fills_monitor") is not True:
        raise ValueError("Use a verified fullscreen client capture.")
    with Image.open(path, formats=("PNG",)) as source:
        if source.size != SUPPORTED.size:
            raise ValueError("The full screenshot must measure 2560 × 1440.")
        image = source.convert("RGB")
    return Frame(frame_id, timestamp, image, (0, 0, *image.size))


@dataclass(frozen=True)
class LandmarkScore:
    name: str
    pixels: float
    structure: float

    @property
    def passed(self):
        return self.pixels >= .96 and self.structure >= .60


@dataclass(frozen=True)
class Landmark:
    name: str
    box: tuple[int, int, int, int]
    patch: Image.Image

    def score(self, image):
        current = image.crop(self.box)
        reference_edges, current_edges = edges(self.patch), edges(current)
        difference = ImageStat.Stat(ImageChops.difference(reference_edges, current_edges)).sum[0]
        energy = ImageStat.Stat(reference_edges).sum[0]
        return LandmarkScore(self.name, contrast_score(self.patch, current), max(0.0, 1-difference/energy))


@dataclass(frozen=True)
class CameraCalibration:
    landmarks: tuple[Landmark, ...]
    placements: dict[str, tuple[int, int]]

    @classmethod
    def from_frame(cls, frame, regions, placements, allowed_slots):
        if viewport_mismatches(frame, SUPPORTED):
            raise ValueError("A calibrated full-size client frame is required.")
        landmarks = tuple(Landmark(name, box, frame.image.crop(box))
                          for name, box in regions.items() if bounds_are_valid(box, SUPPORTED.size))
        camera = cls(landmarks, dict(placements))
        camera.validate(allowed_slots)
        return camera

    def validate(self, allowed_slots):
        if {anchor.name for anchor in self.landmarks} != set(ANCHORS) or len(self.landmarks) != len(ANCHORS):
            raise ValueError("Mark two separate world-landmark rectangles.")
        for anchor in self.landmarks:
            left, top, right, bottom = anchor.box
            if (not bounds_are_valid(anchor.box, SUPPORTED.size)
                    or not all(ANCHOR_MIN_SIZE <= size <= ANCHOR_MAX_SIZE for size in (right-left, bottom-top))
                    or anchor.patch.size != (right-left, bottom-top)):
                raise ValueError(f"{anchor.name} must be a {ANCHOR_MIN_SIZE}–{ANCHOR_MAX_SIZE} pixel rectangle.")
            if ImageStat.Stat(edges(anchor.patch)).mean[0] < 7:
                raise ValueError(f"{anchor.name} needs a visible textured edge, such as a permanent corner.")
        for first, second in combinations(self.landmarks, 2):
            a, b = first.box, second.box
            if max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3]):
                raise ValueError("Choose non-overlapping landmark regions.")
        if self.placements.keys() - set(allowed_slots):
            raise ValueError("One or more marks are outside the Teehee strategy.")
        width, height = SUPPORTED.size
        if any(not (0 <= x < width and 0 <= y < height) for x, y in self.placements.values()):
            raise ValueError("A placement mark is outside the client.")
        if len(self.placements.values()) != len(set(self.placements.values())):
            raise ValueError("Two tower slots share the same point.")

    def compare(self, frame):
        if viewport_mismatches(frame, SUPPORTED):
            return None
        return tuple(landmark.score(frame.image) for landmark in self.landmarks)

    def save(self, path):
        patches = []
        for anchor in self.landmarks:
            with BytesIO() as data:
                anchor.patch.save(data, "PNG")
                patches.append({"name": anchor.name, "box": anchor.box,
                                "patch_png": b64encode(data.getvalue()).decode("ascii")})
        write_json(path, {"schema_version": 1, "map": "Cataclysm", "viewport": asdict(SUPPORTED),
                          "landmarks": patches, "placements": self.placements})

    @classmethod
    def load(cls, path: Path, allowed_slots):
        data = read_json(path, limit=1_200_000)
        viewport = asdict(SUPPORTED)
        viewport["size"] = list(SUPPORTED.size)
        if (not isinstance(data, dict) or data.get("schema_version") != 1
                or data.get("map") != "Cataclysm" or data.get("viewport") != viewport):
            raise ValueError("Unsupported Cataclysm calibration.")
        raw = data.get("landmarks")
        if not isinstance(raw, list) or len(raw) != len(ANCHORS):
            raise ValueError("Expected two saved landmarks.")
        landmarks = []
        for item in raw:
            if not isinstance(item, dict) or item.get("name") not in ANCHORS or not isinstance(item.get("patch_png"), str):
                raise ValueError("Invalid landmark metadata.")
            box = markers({item["name"]: item.get("box")}, 4)[item["name"]]
            with Image.open(BytesIO(b64decode(item["patch_png"], validate=True)), formats=("PNG",)) as source:
                if not all(ANCHOR_MIN_SIZE <= side <= ANCHOR_MAX_SIZE for side in source.size):
                    raise ValueError("Saved landmark dimensions are invalid.")
                landmarks.append(Landmark(item["name"], box, source.convert("RGB")))
        camera = cls(tuple(landmarks), markers(data.get("placements"), 2))
        camera.validate(allowed_slots)
        return camera
