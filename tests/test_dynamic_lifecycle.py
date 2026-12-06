from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import cv2
import numpy as np
from PIL import Image, ImageDraw

from tdsmacro.camera_registration import DynamicCamera, Surface, SurfaceFit, fit_surface, mark_patch, projection, verify_projection
from tdsmacro.evidence_session import EvidenceSession, export_session
from tdsmacro.operator import SUPPORTED
from tdsmacro.tds_lifecycle import Lifecycle
from tdsmacro.visual import Frame, Observation, Reading


SIZE = SUPPORTED.size
BOUNDS = (0, 0, *SIZE)
SETUP = dict(map="Cataclysm", mode="Solo Fallen", speed=2, loadout=["Operator", "Commander"],
             modifiers=["a", "b", "c", "d", "e"], excluded_modifiers=["Limitation Makes Creativity"])


class DynamicTests(unittest.TestCase):
    def test_independent_surfaces_transform_and_blank_is_rejected(self):
        image = Image.new("RGB", SIZE, (60, 73, 85))
        draw = ImageDraw.Draw(image)
        randomizer = random.Random(6)
        polygons = {
            "ground": [(530, 440), (1130, 440), (1130, 990), (530, 990)],
            "platform": [(1430, 440), (2010, 440), (2010, 990), (1430, 990)],
        }
        marks = {"a": ("ground", 815, 710), "b": ("platform", 1745, 680), "border": ("ground", 531, 441)}
        for vertices in polygons.values():
            x, y = vertices[0]
            for _ in range(190):
                px, py = randomizer.randrange(x+8, x+560), randomizer.randrange(y+8, y+515)
                radius = randomizer.randrange(5, 16)
                color = randomizer.choice(("white", "black", "gray", "orange"))
                draw.rectangle((px, py, px+radius, py+radius), fill=color)
                draw.line((px+radius, py, px+12, py-8), fill="blue", width=2)
        original = Frame(1, 1, image, BOUNDS)
        camera = DynamicCamera.from_frame(original, polygons, marks, marks)
        destination = np.zeros((SIZE[1], SIZE[0], 3), np.uint8)
        expected = {}
        for slot, matrix in {
            "a": [[1.04, -.11, 120], [.095, 1.04, -65], [.000052, -.00012, 1]],
            "b": [[.86, .09, 192], [-.09, .89, 230], [-.00002, .00006, 1]],
        }.items():
            matrix = np.asarray(matrix)
            plane, x, y = marks[slot]
            vertices = polygons[plane]
            mask = np.zeros(destination.shape[:2], np.uint8)
            cv2.fillConvexPoly(mask, np.asarray(vertices), 255)
            warped = cv2.warpPerspective(np.asarray(image), matrix, SIZE)
            visible = cv2.warpPerspective(mask, matrix, SIZE) > 0
            destination[visible] = warped[visible]
            expected[slot] = projection(matrix, [(x, y)])[0]
        with TemporaryDirectory() as temp:
            path = Path(temp)/"camera.json"
            camera.save(path)
            camera = DynamicCamera.load(path, marks)
        registration = camera.register(Frame(2, 2, Image.fromarray(destination), BOUNDS))
        self.assertEqual(set(registration.points), {"a", "b"}, registration)
        self.assertIn("border", registration.rejected)
        for name, point in registration.points.items():
            self.assertLess(float(np.linalg.norm(expected[name]-point)), 3)
        invalid = camera.register(Frame(3, 3, Image.new("RGB", SIZE), BOUNDS))
        self.assertFalse(invalid.points)
        self.assertEqual(set(invalid.rejected), set(marks))

    def test_polygon_and_slot_guards(self):
        image = Image.new("RGB", SIZE)
        frame = Frame(1, 0, image, BOUNDS)
        with self.assertRaisesRegex(ValueError, "terrain area"):
            DynamicCamera.from_frame(frame, {"hud": [(0, 0), (120, 50), (300, 10)]}, {}, ())
        with self.assertRaisesRegex(ValueError, "permanent terrain"):
            DynamicCamera.from_frame(frame, {"flat": [(600, 600), (900, 600), (900, 900), (600, 900)]}, {}, ())

    def test_local_terrain_can_disagree_with_a_valid_surface_fit(self):
        reference = np.full((256, 256), 100, np.uint8)
        cv2.rectangle(reference, (106, 110), (121, 134), 250, -1)
        cv2.circle(reference, (136, 120), 7, 20, -1)
        cv2.line(reference, (125, 139), (143, 129), 190, 2)
        mark = ("ground", 124, 125)
        target = np.array(mark[1:])
        patch = mark_patch(reference, [(80, 80), (170, 80), (170, 170), (80, 170)], *mark[1:])
        fit = SurfaceFit("ground", 30, .1, "Registered.", np.eye(3))
        # A nearby seam shifts slightly and can corroborate a small correction.
        moved = cv2.warpAffine(reference, np.float32([[1, 0, 3], [0, 1, -2]]), (256, 256))
        found, reason = verify_projection(moved, fit, mark, patch, target, at_edge=False)
        self.assertIsNone(reason)
        np.testing.assert_array_equal(found, target+[3, -2])
        # A repeated pattern with a distant shift must never pull a point off the fit.
        moved = cv2.warpAffine(reference, np.float32([[1, 0, 12], [0, 1, -2]]), (256, 256))
        found, reason = verify_projection(moved, fit, mark, patch, target, at_edge=False)
        self.assertIsNone(found)
        self.assertIsNotNone(reason)

    def test_exact_matches_cannot_authorize_extreme_foreshortening(self):
        points = np.float32([(x, y) for x in range(500, 1001, 100) for y in range(400, 901, 100)])
        descriptors = np.random.default_rng(42).integers(1, 255, size=(len(points), 128), dtype=np.uint8)
        surface = Surface("slope", ((450, 350), (1050, 350), (1050, 950), (450, 950)), points, descriptors)
        compressed = points*np.float32([1.5, .24])+np.float32([40, 220])
        fit = fit_surface(surface, compressed, descriptors.astype(np.float32))
        self.assertEqual(fit.inliers, len(points))
        self.assertIsNone(fit.matrix)
        self.assertIn("compressed", fit.reason)


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tracker = Lifecycle(SETUP)
        self.frame = 0

    def state(self, state, fields=None, controls=(), *, samples=2):
        for _ in range(samples):
            self.frame += 1
            values = {"state": state, **(fields or {})}
            readings = {name: Reading(value, self.frame, float(self.frame), (0, 0, 0, 0), "test", 1)
                        for name, value in values.items()}
            result = self.tracker.step(Observation(Frame(self.frame, float(self.frame), None, BOUNDS),
                                                   readings, frozenset(controls)))
        return result

    def test_full_sequence_result_deduplication_and_restart(self):
        self.assertEqual(self.state("Lobby", controls=("open_maps",)).proposal, "Propose ordinary map selection")
        no_evidence = self.state("MapSelection", controls=("vip",))
        self.assertNotIn("fallback", no_evidence.proposal)
        ordinary = self.state("MapSelection", {"ordinary_cataclysm": True}, ("cataclysm", "vip"))
        self.assertIn("ordinary list", ordinary.proposal)
        self.assertIn("fallback", self.state("MapSelection", {"ordinary_cataclysm": False}, ("vip",)).proposal)
        self.assertIn("through VIP", self.state("VipSelection", controls=("vip_cataclysm",)).proposal)
        self.assertFalse(self.state("ModeAndModifiers", {**SETUP, "speed": 1}).setup_verified)
        self.state("ModeAndModifiers", SETUP, ("start",))
        self.state("Loading")
        self.assertTrue(self.state("MatchReady").setup_verified)
        self.assertTrue(self.state("InMatch").setup_verified)
        self.assertEqual(self.state("Results", {"result": "Victory", "reward": 42}, ("play_again",)).reward, 42)
        self.state("Results", {"result": "Victory", "reward": 42})
        self.assertEqual(self.tracker.outcomes["Victory"], 1)
        self.state("Loading")
        self.assertFalse(self.state("InMatch").setup_verified)
        self.state("Reconnecting")
        self.assertEqual(self.state("Lobby").state, "Lobby")
        self.assertIn("Launch Roblox", self.tracker.missing_client().proposal)
        self.assertEqual(self.state("Joining").state, "Joining")

    def test_unexpected_screen_and_unknown_do_not_become_setup(self):
        self.state("Loading")
        self.assertEqual(self.state("Results", {"result": "Defeat"}).state, "Unknown transition")
        self.assertEqual(self.tracker.step(None).state, "Unknown")
        self.assertEqual(self.tracker.outcomes["Defeat"], 0)


class ExportTests(unittest.TestCase):
    def test_capture_failure_keeps_the_label_pending_and_releases_shortcut(self):
        attempted = []

        class Shortcut:
            closed = False
            events = iter(("capture", "capture", "skip", "capture"))

            def event(self):
                return next(self.events)

            def close(self):
                self.closed = True

        shortcut = Shortcut()

        def save(folder, label, **parameters):
            attempted.append((folder, label, parameters["sequence"]))
            if len(attempted) == 1:
                raise OSError("Focus changed.")

        with TemporaryDirectory() as root:
            session = EvidenceSession(Path(root), "Ctrl+Shift+F9", ["camera-anchor", "loading", "camera-shifted"],
                                      source_factory=object, hotkey_factory=lambda _: shortcut, save=save)
            session.run()
        self.assertEqual([(label, i) for _, label, i in attempted],
                         [("camera-anchor", 1), ("camera-anchor", 1), ("camera-shifted", 3)])
        self.assertEqual({folder for folder, _, _ in attempted}, {session.folder})
        self.assertTrue(shortcut.closed)
        self.assertEqual(session.progress.saved, 2)
        self.assertIn("1 labels skipped", session.progress.note)

    def test_zip_parts_are_below_limit_and_keep_pairs(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            session = root/"session-test"
            for index in range(3):
                capture = session/f"{index+1:03d}-camera-anchor"
                capture.mkdir(parents=True)
                (capture/"client.png").write_bytes(b"x"*1100)
                (capture/"capture.json").write_text("{}")
            destination, count = export_session(session, root, limit=2200)
            self.assertEqual(count, 3)
            for archive in destination.glob("*.zip"):
                self.assertLess(archive.stat().st_size, 2200)
                with ZipFile(archive) as source:
                    self.assertIsNone(source.testzip())
                    self.assertEqual(len(source.namelist()), 2)
                    self.assertEqual(len({name.split("/")[0] for name in source.namelist()}), 1)
