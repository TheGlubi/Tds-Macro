"""Local perspective registration from features on individually calibrated surfaces."""
from base64 import b64decode, b64encode
from dataclasses import asdict, dataclass
from functools import cached_property
from hashlib import sha256

import cv2
import numpy as np

from .operator import SUPPORTED, viewport_mismatches
from .profile import read_json, write_json


MAX_FEATURES = 550
MAX_SURFACES = 8
MIN_INLIERS = 12


def scene_mask(size):
    width, height = size
    mask = np.zeros((height, width), np.uint8)
    mask[260:1240, 360:width-320] = 255
    return mask


def features(image, mask, limit):
    gray = np.asarray(image.convert("L").resize((image.width//2, image.height//2)))
    mask = cv2.resize(mask, gray.shape[::-1], interpolation=cv2.INTER_NEAREST)
    gray = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(16, 9)).apply(gray)
    # OpenCV applies the global feature cap before the mask. Keep enough of
    # the image for narrow, low-contrast terrain surfaces to have candidates.
    detector = cv2.SIFT_create(nfeatures=max(limit, 6600), contrastThreshold=.012, edgeThreshold=14)
    points, descriptors = detector.detectAndCompute(gray, mask)
    if descriptors is None:
        return np.empty((0, 2), np.float32), np.empty((0, 128), np.uint8)
    indices = sorted(range(len(points)), key=lambda idx: points[idx].response, reverse=True)[:limit]
    return np.array([points[i].pt for i in indices], np.float32)*2, descriptors[indices].astype(np.uint8)


def projection(matrix, points):
    points = np.asarray(points, dtype=np.float64)
    projected = np.c_[points, np.ones(len(points))] @ matrix.T
    if not np.isfinite(projected).all() or np.any(np.abs(projected[:, 2]) < 1e-6):
        return None
    result = projected[:, :2] / projected[:, 2, None]
    return result if np.isfinite(result).all() else None


@dataclass(frozen=True)
class Surface:
    name: str
    polygon: tuple
    points: np.ndarray
    descriptors: np.ndarray

    @cached_property
    def match_descriptors(self):
        return self.descriptors.astype(np.float32)


@dataclass(frozen=True)
class SurfaceFit:
    name: str
    inliers: int
    error: float | None
    reason: str
    matrix: np.ndarray | None = None
    support: np.ndarray | None = None
    matched: np.ndarray | None = None


@dataclass(frozen=True)
class Registration:
    surfaces: tuple[SurfaceFit, ...]
    points: dict
    rejected: dict


def fit_surface(surface, current_points, current_descriptors):
    def reject(reason, count=0, error=None):
        return SurfaceFit(surface.name, count, error, reason)

    if len(current_points) < MIN_INLIERS:
        return reject("Too little visible terrain texture.")
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    forward = matcher.knnMatch(surface.match_descriptors, current_descriptors, k=2)
    backward = matcher.match(current_descriptors, surface.match_descriptors)
    pairs = [(first.queryIdx, first.trainIdx) for pair in forward if len(pair) == 2
             for first, second in [pair]
             if first.distance < .75*second.distance and backward[first.trainIdx].trainIdx == first.queryIdx]
    if len(pairs) < MIN_INLIERS:
        return reject("Too few distinct landmark matches.", len(pairs))

    old_indices, new_indices = zip(*pairs)
    old, new = surface.points[list(old_indices)], current_points[list(new_indices)]
    matrix, inliers = cv2.findHomography(old, new, cv2.RANSAC, 3.0, maxIters=3500, confidence=.995)
    if matrix is None or inliers is None or not np.isfinite(matrix).all():
        return reject("Could not fit a stable perspective transform.")
    good = inliers.ravel().astype(bool)
    count = int(good.sum())
    if count < MIN_INLIERS or count / len(pairs) < .28:
        return reject("Landmark matches disagree about the surface.", count)
    if np.count_nonzero(~good) >= MIN_INLIERS:
        # An independent coherent motion indicates repeated terrain or mixed
        # elevation. Withhold this plane if the alternative is competitive.
        competing, others = cv2.findHomography(old[~good], new[~good], cv2.RANSAC, 3.0,
                                               maxIters=1600, confidence=.99)
        if competing is not None and others is not None and int(others.sum()) >= max(12, .62*count):
            first = projection(matrix, surface.polygon)
            second = projection(competing, surface.polygon)
            if first is None or second is None or np.median(np.linalg.norm(first-second, axis=1)) > 7:
                return reject("Competing terrain transforms make the surface ambiguous.", count)
    old, new = old[good], new[good]
    support = cv2.convexHull(old)
    area = cv2.contourArea(support)
    if area < max(900, .12*cv2.contourArea(np.asarray(surface.polygon, np.float32))):
        return reject("Matches cover too little of the reference surface.", count)
    warped = projection(matrix, old)
    if warped is None:
        return reject("Perspective projection is singular.", count)
    error = float(np.percentile(np.linalg.norm(warped-new, axis=1), 90))
    if error > 2.75 or abs(np.linalg.det(matrix)) < 1e-9:
        return reject("Perspective fit has too much error.", count, error)
    inverse = projection(np.linalg.inv(matrix), new)
    if inverse is None or np.percentile(np.linalg.norm(inverse-old, axis=1), 90) > 4:
        return reject("Reverse projection has too much error.", count, error)

    # Check scale, orientation and perspective across supported terrain. A fit
    # near a vanishing line can reproject its inliers and still be unusable.
    hull = support[:, 0]
    corners = projection(matrix, hull)
    denominators = np.c_[hull, np.ones(len(hull))] @ matrix[2]
    warped_area = cv2.contourArea(corners.astype(np.float32), oriented=True) if corners is not None else 0
    if (corners is None or np.any(denominators*denominators[0] <= 0)
            or max(abs(denominators))/min(abs(denominators)) > 2.2
            or warped_area*cv2.contourArea(support, oriented=True) <= 0
            or not .28 <= abs(warped_area)/area <= 3.8):
        return reject("Perspective is flipped, extreme or poorly supported.", count, error)
    return SurfaceFit(surface.name, count, error, "Registered.", matrix, support, old)


@dataclass(frozen=True)
class DynamicCamera:
    surfaces: tuple[Surface, ...]
    marks: dict
    reference_digest: str

    @classmethod
    def from_frame(cls, frame, regions, marks, allowed_slots):
        if viewport_mismatches(frame, SUPPORTED):
            raise ValueError("Use a verified full client capture.")
        if len(regions) > MAX_SURFACES:
            raise ValueError("Use up to eight placement surfaces.")
        surfaces = []
        for name, vertices in regions.items():
            polygon = validated_polygon(vertices)
            mask = np.zeros((frame.image.height, frame.image.width), np.uint8)
            cv2.fillConvexPoly(mask, np.asarray(polygon, np.int32), 255)
            mask = cv2.bitwise_and(mask, scene_mask(frame.image.size))
            points, vectors = features(frame.image, mask, MAX_FEATURES)
            inside = [i for i, point in enumerate(points) if cv2.pointPolygonTest(
                np.asarray(polygon, np.float32), tuple(map(float, point)), False) >= 0]
            points, vectors = points[inside][:MAX_FEATURES], vectors[inside][:MAX_FEATURES]
            if len(points) < MIN_INLIERS or cv2.contourArea(cv2.convexHull(points)) < .12*cv2.contourArea(np.asarray(polygon, np.float32)):
                raise ValueError(f"{name} needs more distributed permanent terrain detail.")
            surfaces.append(Surface(name, polygon, points, vectors))
        camera = cls(tuple(surfaces), dict(marks), sha256(frame.image.tobytes()).hexdigest())
        camera.validate(allowed_slots)
        return camera

    def validate(self, allowed_slots):
        by_name = {surface.name: surface for surface in self.surfaces}
        if not 1 <= len(by_name) == len(self.surfaces) <= MAX_SURFACES:
            raise ValueError("Mark one or more separate terrain surfaces.")
        if self.marks.keys() - set(allowed_slots):
            raise ValueError("A placement does not belong to this strategy.")
        if len({tuple(mark[1:]) for mark in self.marks.values()}) != len(self.marks):
            raise ValueError("Two named placements share a point.")
        for name, (surface, x, y) in self.marks.items():
            if (surface not in by_name or type(x) is not int or type(y) is not int
                    or cv2.pointPolygonTest(np.asarray(by_name[surface].polygon, np.float32), (x, y), False) <= 0):
                raise ValueError(f"{name} must be inside its assigned surface.")

    def register(self, frame):
        if viewport_mismatches(frame, SUPPORTED):
            return Registration((), {}, {name: "Unsupported viewport." for name in self.marks})
        current_points, current_vectors = features(frame.image, scene_mask(frame.image.size), 3200)
        current_vectors = current_vectors.astype(np.float32)
        results = {surface.name: fit_surface(surface, current_points, current_vectors) for surface in self.surfaces}
        points, rejected = {}, {}
        width, height = frame.image.size
        for name, (surface, x, y) in self.marks.items():
            fit = results[surface]
            if fit.matrix is None:
                rejected[name] = fit.reason
                continue
            if (cv2.pointPolygonTest(fit.support, (x, y), True) < 8
                    or np.count_nonzero(np.linalg.norm(fit.matched-(x, y), axis=1) <= 170) < 3):
                rejected[name] = "Placement lies outside the supported landmark area."
                continue
            transformed = projection(fit.matrix, [(x, y)])
            if transformed is None or not (0 <= transformed[0, 0] < width-1 and 0 <= transformed[0, 1] < height-1):
                rejected[name] = "Projected placement falls outside the client."
                continue
            points[name] = tuple(round(float(n), 2) for n in transformed[0])
        return Registration(tuple(results.values()), points, rejected)

    def save(self, path):
        write_json(path, {"schema_version": 1, "map": "Cataclysm", "viewport": asdict(SUPPORTED),
                          "surfaces": [{"name": surface.name, "polygon": surface.polygon,
                                        "keypoints": surface.points.tolist(),
                                        "descriptors": b64encode(surface.descriptors.tobytes()).decode("ascii")}
                                       for surface in self.surfaces],
                          "marks": self.marks, "reference_digest": self.reference_digest})

    @classmethod
    def load(cls, path, allowed_slots):
        data = read_json(path, limit=2_000_000)
        viewport = asdict(SUPPORTED) | {"size": list(SUPPORTED.size)}
        if data.get("schema_version") != 1 or data.get("map") != "Cataclysm" or data.get("viewport") != viewport:
            raise ValueError("Unsupported dynamic camera calibration.")
        surfaces = []
        for item in data["surfaces"]:
            name = item["name"]
            if not isinstance(name, str) or not 1 <= len(name) <= 32:
                raise ValueError("Invalid surface name.")
            polygon = validated_polygon(item["polygon"])
            points = np.array(item["keypoints"], np.float32)
            if not MIN_INLIERS <= len(points) <= MAX_FEATURES or points.shape != (len(points), 2) or not np.isfinite(points).all():
                raise ValueError("Invalid reference keypoints.")
            hull = np.asarray(polygon, np.float32)
            if any(cv2.pointPolygonTest(hull, tuple(map(float, point)), False) < 0 for point in points):
                raise ValueError("Feature coordinates fall outside their reference surface.")
            raw = b64decode(item["descriptors"], validate=True)
            vectors = np.frombuffer(raw, dtype=np.uint8).reshape(len(points), 128)
            surfaces.append(Surface(name, polygon, points, vectors))
        camera = cls(tuple(surfaces), data["marks"], data["reference_digest"])
        camera.validate(allowed_slots)
        return camera


def validated_polygon(vertices):
    width, height = SUPPORTED.size
    if (not isinstance(vertices, (list, tuple)) or not 3 <= len(vertices) <= 8
            or any(not isinstance(point, (list, tuple)) or len(point) != 2
                   or any(type(n) is not int for n in point)
                   or not (360 <= point[0] < width-320 and 260 <= point[1] < min(height, 1240))
                   for point in vertices)):
        raise ValueError("Mark 3–8 surface corners inside the terrain area, away from the HUD.")
    contour = np.asarray(vertices, np.float32)
    if not cv2.isContourConvex(contour) or cv2.contourArea(contour) < 4000:
        raise ValueError("Mark a convex surface of sufficient size, with corners in order.")
    return tuple(tuple(point) for point in vertices)
