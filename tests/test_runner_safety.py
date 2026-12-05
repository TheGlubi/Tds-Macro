from tempfile import TemporaryDirectory
import threading
import unittest

from test_offline import Harness
from tdsmacro.desktop import HeldButton, InputSubmissionError, Target, Windows
from tdsmacro.engine import Worker


class DesktopStub:
    def __init__(self):
        self.capturing = threading.Event()
        self.cleaned = threading.Event()
        self.closed = False

    def capture(self):
        self.capturing.set()
        self.cleaned.wait(1)
        return None

    def cleanup(self):
        self.cleaned.set()

    def close(self):
        self.closed = True


class RunnerSafety(unittest.TestCase):
    def run_worker(self, factory, expect_capture):
        with TemporaryDirectory() as path:
            h = Harness(path)
            desktop = DesktopStub()
            h.arbiter.backend = desktop
            worker = Worker(h.engine, desktop, listener=lambda: factory(desktop))
            self.assertTrue(h.arbiter.cancelled())
            worker.start()
            worker.join(3)
            self.assertFalse(worker.is_alive())
            self.assertEqual(desktop.capturing.is_set(), expect_capture)
            self.assertTrue(desktop.closed)
            self.assertTrue(desktop.cleaned.is_set())
            self.assertTrue(h.arbiter.cancelled())
            self.assertEqual(h.engine.state, "Faulted")
            self.assertIn("listener failed", h.engine.note)

    def test_listener_initialization_failure(self):
        def unavailable(_):
            raise OSError("no input desktop")
        self.run_worker(unavailable, False)

    def test_listener_polling_failure_cleans_up_while_capture_is_blocked(self):
        class Listener:
            def __init__(self, desktop):
                self.desktop = desktop
                self.initial = True

            def hot_stop(self):
                if self.initial:
                    self.initial = False
                    return False
                self.desktop.capturing.wait(1)
                raise OSError("lost input desktop")

            def close(self):
                pass
        self.run_worker(Listener, True)

    def test_partial_submission_releases_only_accepted_mouse_down(self):
        attempts = []
        def release():
            attempts.append("up")
            return len(attempts) == 2
        held = HeldButton(release)
        with self.assertRaisesRegex(InputSubmissionError, "outcome is uncertain"):
            held.submitted(1)
        self.assertFalse(held.held)
        self.assertEqual(attempts, ["up", "up"])
        held.cleanup()
        self.assertTrue(held.submitted(2))
        with self.assertRaises(InputSubmissionError):
            held.submitted(0)
        self.assertEqual(len(attempts), 2)

    def test_partial_submission_retains_ownership_until_cleanup_succeeds(self):
        attempts = []
        def release():
            attempts.append(1)
            return len(attempts) == 4
        held = HeldButton(release)
        with self.assertRaisesRegex(InputSubmissionError, "three attempts"):
            held.submitted(1)
        self.assertEqual(len(attempts), 3)
        self.assertTrue(held.held)
        held.cleanup()
        self.assertFalse(held.held)

    def test_windows_click_never_reissues_down_after_partial_submission(self):
        class User:
            GetAsyncKeyState = staticmethod(lambda _key: 0)
            SetCursorPos = staticmethod(lambda *_point: True)
            WindowFromPoint = staticmethod(lambda _point: 9)
            GetAncestor = staticmethod(lambda _handle,_flag: 9)
        native = Windows.__new__(Windows)
        native.user = User()
        native.safe = lambda _target: True
        submitted = []
        def send(*events):
            submitted.append(events)
            return 1
        native.send_mouse = send
        native.button = HeldButton(lambda: native.send_mouse(4) == 1)
        with self.assertRaisesRegex(InputSubmissionError, "outcome is uncertain"):
            native.click(Target(1,2,(0,0,20,20)),(5,5),lambda:False)
        native.close()
        self.assertEqual(submitted,[(2,4),(4,)])

    def test_unrequested_camera_jump_stops(self):
        with TemporaryDirectory() as path:
            h = Harness(path)
            h.model.state = "ModeAndModifiers"
            h.model.correct_config = False
            h.tick()
            # Simulate a recognized setup screen already being watched without a click.
            h.engine.current = "ModeAndModifiers"
            h.model.state = "CameraAlignment"
            h.tick(3)
            self.assertEqual(h.engine.state,"Faulted")
            self.assertFalse(h.sent)

    def test_reconnect_while_loading_discards_pending_and_starts_fresh(self):
        with TemporaryDirectory() as path:
            h = Harness(path)
            for _ in range(50):
                h.tick()
                if h.engine.current == "Loading":
                    break
            self.assertEqual(h.engine.current, "Loading")
            h.model.state = "Reconnecting"
            h.complete()
            self.assertEqual(h.engine.wins, 1)
            self.assertEqual(h.engine.reconnects, 1)
            self.assertEqual(h.engine.generation, 1)

    def test_fast_loading_can_be_missed_only_after_verified_dispatch(self):
        with TemporaryDirectory() as path:
            h = Harness(path)
            for _ in range(50):
                h.tick()
                if h.model.state == "Loading":
                    break
            self.assertEqual(h.engine.current, "ModeAndModifiers")
            h.model.until = h.now
            h.complete()
            self.assertEqual(h.engine.wins, 1)
