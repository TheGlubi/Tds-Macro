"""Local perspective registration from features on individually calibrated surfaces."""
from base64 import b64decode, b64encode
from dataclasses import asdict, dataclass, field
from functools import cached_property
from hashlib import sha256
from itertools import zip_longest

import cv2
import numpy as np

from .operator import SUPPORTED, viewport_mismatches
from .profile import read_json, write_json


MAX_FEATURES = 550
MAX_SURFACES = 8
MIN_INLIERS = 12
FEATURE_TILE = 100  # Half-resolution pixels.
PATCH_RADIUS = 32
PATCH_PAD = 9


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
    # Share the budget across the field of view. Gravel and foliage can
    # otherwise crowd out less textured walls and platform edges.
    ranked = sorted(range(len(points)), key=lambda idx: points[idx].response, reverse=True)
    tiles = {}
    for index in ranked:
        tile = tuple(int(n)//FEATURE_TILE for n in points[index].pt)
        tiles.setdefault(tile, []).append(index)
    indices = [index for row in zip_longest(*tiles.values()) for index in row if index is not None][:limit]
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
    candidates: int = 0


@dataclass(frozen=True)
class Registration:
    surfaces: tuple[SurfaceFit, ...]
    points: dict
    rejected: dict


def mark_patch(gray, polygon, x, y):
    left, top = x-PATCH_RADIUS, y-PATCH_RADIUS
    size = PATCH_RADIUS*2+1
    mask = np.zeros((size, size), np.uint8)
    cv2.fillConvexPoly(mask, np.asarray(polygon, np.int32)-(left, top), 255)
    return gray[top:top+size, left:left+size].copy(), cv2.erode(mask, np.ones((5, 5), np.uint8))


def detail(image):
    # High-pass luminance retains permanent geometry despite broad lighting changes.
    luminance = image.astype(np.float32)
    return luminance - cv2.GaussianBlur(luminance, (0, 0), 2)


def verify_projection(gray, fit, mark, reference, target, *, at_edge):
    _, x, y = mark
    patch, mask = reference
    template = detail(patch)
    texture = template[mask != 0]
    if len(texture) < patch.size*.45 or np.std(texture) < 2.5:
        if at_edge or np.count_nonzero(np.linalg.norm(fit.matched-(x, y), axis=1) <= 100) < 6:
            return None, "The placement lacks nearby distinctive terrain."
        return target, None
    inverse = np.linalg.inv(fit.matrix)
    origin = np.array([[1, 0, PATCH_RADIUS+PATCH_PAD-x], [0, 1, PATCH_RADIUS+PATCH_PAD-y], [0, 0, 1]])
    size = patch.shape[0]+2*PATCH_PAD
    rectified = cv2.warpPerspective(gray, origin@inverse, (size, size))
    scores = cv2.matchTemplate(detail(rectified), template, cv2.TM_CCORR_NORMED, mask=mask)
    scores[~np.isfinite(scores)] = -1
    _, peak, _, peak_xy = cv2.minMaxLoc(scores)
    dx, dy = (n-PATCH_PAD for n in peak_xy)
    if peak < (.80 if at_edge else .62) or max(abs(dx), abs(dy)) >= PATCH_PAD:
        return None, "Nearby terrain does not corroborate the projected placement."
    # A second peak several pixels away often means a repetitive surface.
    px, py = peak_xy
    scores[max(0, py-3):py+4, max(0, px-3):px+4] = -1
    if peak-float(scores.max()) < .05 and (at_edge or max(abs(dx), abs(dy)) >= 3):
        return None, "Nearby terrain has ambiguous alignment."
    corrected = projection(fit.matrix, [(x+dx, y+dy)])
    if corrected is None or np.linalg.norm(corrected[0]-target) > (4 if at_edge else 6):
        return None, "Local terrain disagrees with the surface transform."
    return corrected[0], None


def fit_surface(surface, current_points, current_descriptors):
    pairs = []

    def reject(reason, count=0, error=None):
        return SurfaceFit(surface.name, count, error, reason, candidates=len(pairs))

    if len(current_points) < MIN_INLIERS:
        return reject("Too little visible terrain texture.")
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    forward = matcher.knnMatch(surface.match_descriptors, current_descriptors, k=2)
    backward = matcher.match(current_descriptors, surface.match_descriptors)
    occupied_old, occupied_new = set(), set()
    # SIFT may assign multiple orientations to the same physical location.
    # Count that location once when deciding if the fit has enough support.
    ranked = sorted((pair for pair in forward if len(pair) == 2), key=lambda pair: pair[0].distance)
    for first, second in ranked:
        if first.distance >= .75*second.distance or backward[first.trainIdx].trainIdx != first.queryIdx:
            continue
        source_cell = tuple(np.rint(surface.points[first.queryIdx]/3).astype(int))
        target_cell = tuple(np.rint(current_points[first.trainIdx]/3).astype(int))
        if source_cell not in occupied_old and target_cell not in occupied_new:
            pairs.append((first.queryIdx, first.trainIdx))
            occupied_old.add(source_cell)
            occupied_new.add(target_cell)
    if len(pairs) < MIN_INLIERS:
        return reject("Too few distinct landmark matches.")

    old_indices, new_indices = zip(*pairs)
    old, new = surface.points[list(old_indices)], current_points[list(new_indices)]
    matrix, inliers = cv2.findHomography(old, new, cv2.USAC_MAGSAC, 3.0, maxIters=3500, confidence=.995)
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
    affine, _ = cv2.estimateAffine2D(old, new, method=cv2.LMEDS)
    if affine is not None:
        simpler = np.vstack((affine, [0, 0, 1]))
        residual = np.linalg.norm(projection(simpler, old)-new, axis=1)
        if np.percentile(residual, 90) <= 1.8:
            matrix = simpler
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
    for point in (*hull, hull.mean(axis=0)):
        derivatives = projection(matrix, [point, point+[1, 0], point+[0, 1]])
        if derivatives is None:
            return reject("Perspective is singular near the landmarks.", count, error)
        longest, shortest = np.linalg.svd(derivatives[1:]-derivatives[0], compute_uv=False)
        if not .45 <= shortest <= longest <= 2.05 or longest/shortest > 1.8:
            return reject("Terrain is too compressed or skewed for reliable placement.", count, error)
    return SurfaceFit(surface.name, count, error, "Registered.", matrix, support, old, len(pairs))


@dataclass(frozen=True)
class DynamicCamera:
    surfaces: tuple[Surface, ...]
    marks: dict
    reference_digest: str
    patches: dict = field(default_factory=dict)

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
        gray = np.asarray(frame.image.convert("L"))
        polygons = {surface.name: surface.polygon for surface in surfaces}
        return cls(camera.surfaces, camera.marks, camera.reference_digest, {
            name: mark_patch(gray, polygons[surface], x, y) for name, (surface, x, y) in marks.items()
        })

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
        polygons = {surface.name: np.asarray(surface.polygon, np.float32) for surface in self.surfaces}
        points, rejected = {}, {}
        width, height = frame.image.size
        gray = np.asarray(frame.image.convert("L")) if self.patches else None
        for name, (surface, x, y) in self.marks.items():
            fit = results[surface]
            if fit.matrix is None:
                rejected[name] = fit.reason
                continue
            distance = cv2.pointPolygonTest(fit.support, (x, y), True)
            at_edge = distance < 8
            near = np.count_nonzero(np.linalg.norm(fit.matched-(x, y), axis=1) <= (100 if at_edge else 170))
            # No point outside the inlier hull is extrapolated. Points close
            # to its edge also need a strong independent terrain match.
            if (near < (6 if at_edge else 3) or distance < 0 or at_edge and (
                    name not in self.patches or cv2.pointPolygonTest(polygons[surface], (x, y), True) < 8)):
                rejected[name] = "Placement lies outside the supported landmark area."
                continue
            transformed = projection(fit.matrix, [(x, y)])
            if transformed is None:
                rejected[name] = "Projection is singular at the placement."
                continue
            target = transformed[0]
            if name in self.patches:
                target, issue = verify_projection(gray, fit, (surface, x, y), self.patches[name], target, at_edge=at_edge)
                if issue:
                    rejected[name] = issue
                    continue
            if not (0 <= target[0] < width-1 and 0 <= target[1] < height-1):
                rejected[name] = "Projected placement falls outside the client."
                continue
            points[name] = tuple(round(float(n), 2) for n in target)
        return Registration(tuple(results.values()), points, rejected)

    def save(self, path):
        write_json(path, {"schema_version": 1, "map": "Cataclysm", "viewport": asdict(SUPPORTED),
                          "surfaces": [{"name": surface.name, "polygon": surface.polygon,
                                        "keypoints": surface.points.tolist(),
                                        "descriptors": b64encode(surface.descriptors.tobytes()).decode("ascii")}
                                       for surface in self.surfaces],
                          "marks": self.marks, "reference_digest": self.reference_digest,
                          "mark_patches": {name: [b64encode(plane.tobytes()).decode("ascii") for plane in pair]
                                           for name, pair in self.patches.items()}})

    @classmethod
    def load(cls, path, allowed_slots):
        data = read_json(path, limit=2_500_000)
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
        patches = {}
        size = PATCH_RADIUS*2+1
        for name, planes in data.get("mark_patches", {}).items():
            if name not in data["marks"] or not isinstance(planes, list) or len(planes) != 2:
                raise ValueError("Invalid placement verification patch.")
            patch, mask = [np.frombuffer(b64decode(raw, validate=True), np.uint8).reshape(size, size) for raw in planes]
            if not np.isin(mask, [0, 255]).all():
                raise ValueError("Invalid placement verification mask.")
            patches[name] = patch, mask
        camera = cls(tuple(surfaces), data["marks"], data["reference_digest"], patches)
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
