"""Evidence-gated camera initialization proposals for a newly loaded match."""

from dataclasses import dataclass
from math import dist

import cv2
import numpy as np


STAGES = {
    "spawn": ("camera_overview", "Set the calibrated overview zoom"),
    "overview": ("camera_center", "Center the Cataclysm landmark"),
    "centered": ("camera_heading", "Align heading against a second landmark"),
    "oriented": ("camera_build_zoom", "Set the calibrated build zoom"),
}
CAMERA_CONTROLS = frozenset(command for command, _ in STAGES.values())
CAMERA_STAGES = frozenset((*STAGES, "build"))
MAX_RESIDUAL_SHIFT = 24
MAX_FRAME_SHIFT = 4
MIN_LANDMARK_AREA = 4_000


@dataclass(frozen=True)
class CameraProposal:
    message: str
    reason: str
    aligned: bool = False
    command: str | None = None


class CameraInitialization:
    def __init__(self, opening_slot):
        self.opening_slot = opening_slot
        self.previous = None

    def reset(self):
        self.previous = None

    def assess(self, frame, reference, registered, lifecycle_view):
        points = registered.points
        if self.opening_slot not in points:
            issue = registered.rejected.get(self.opening_slot, "The first strategy placement is unbound.")
        elif len(points) < 3:
            issue = "Need three distributed registered strategy marks, including the first placement."
        elif cv2.contourArea(cv2.convexHull(np.asarray(list(points.values()), dtype=np.float32))) < MIN_LANDMARK_AREA:
            issue = "Registered marks are too close together to verify the build view."
        elif any(dist(point, reference[slot][1:]) > MAX_RESIDUAL_SHIFT for slot, point in points.items()):
            issue = "A registered point is too far from the calibrated build view."
        else:
            prior = self.previous
            self.previous = frame.id, points.copy()
            if (prior and frame.id > prior[0] and prior[1].keys() == points.keys()
                    and all(dist(point, prior[1][slot]) <= MAX_FRAME_SHIFT for slot, point in points.items())):
                return CameraProposal("Build camera verified", "Two fresh frames agree on the corrected build points.", True)
            return CameraProposal("Confirm a second aligned frame", "Build points are within the calibrated tolerance.")

        self.reset()
        pose = lifecycle_view.get("camera_stage") if lifecycle_view else None
        if pose in STAGES:
            command, message = STAGES[pose]
            if command in lifecycle_view.buttons:
                return CameraProposal(message, issue, command=command)
            return CameraProposal(message, f"{issue} Waiting for verified {command} control evidence.")
        if pose == "build":
            return CameraProposal("Verify the calibrated build view", issue)
        return CameraProposal("Identify the loaded camera view",
                              f"{issue} Need a visible spawn or overview anchor before planning a camera adjustment.")
