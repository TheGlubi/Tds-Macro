import runpy
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from tdsmacro.endurance import Health
from tdsmacro.profile import read_json

SCRIPTS = Path(__file__).resolve().parents[1]/"scripts"


class HealthTests(unittest.TestCase):
    def test_early_outcomes_then_frozen_runner_fails_even_with_fresh_frames(self):
        health = Health(0)
        for tick in range(25):
            failure = health.check(tick,worker=True,state="InMatch",frame=tick,captured=tick,
                                   progress=(3,5,2),results=3)
        self.assertIn("No meaningful progress",failure)

    def test_worker_or_capture_loss_fails_even_with_previous_results(self):
        for worker in (True,False):
            health = Health(0)
            health.check(0,worker=True,state="Loading",frame=0,captured=0,progress=(0,),results=3)
            failure = health.check(4,worker=worker,state="Loading",frame=0,captured=0,progress=(0,),results=3)
            self.assertIsNotNone(failure)

    def test_backoff_and_loading_allow_expected_legitimate_waits(self):
        health = Health(0)
        for tick in range(21):
            self.assertIsNone(health.check(tick,worker=True,state="Reconnecting",frame=tick,captured=tick,
                                           progress=(1,),results=1))

    def test_independent_supervisor_rejects_frozen_ui_after_heartbeat(self):
        supervise = runpy.run_path(str(SCRIPTS/"desktop-soak.py"))["supervise"]
        with TemporaryDirectory() as temp:
            root = Path(temp)
            heartbeat, report = root/"heartbeat.json",root/"report.json"
            command = [sys.executable,"-c",
                       "import pathlib,sys,time; pathlib.Path(sys.argv[1]).write_text('{\"elapsed\": 1}'); time.sleep(30)",
                       str(heartbeat)]
            self.assertEqual(supervise(command,heartbeat,report,30,startup_limit=2,ui_limit=.4),1)
            self.assertIn("heartbeat timed out",read_json(report)["failure"])

    def test_failed_verification_retains_stdout_traceback_and_exit_status(self):
        with TemporaryDirectory() as temp:
            report = Path(temp)/"check.txt"
            runner = [sys.executable,str(SCRIPTS/"verify-command.py"),str(report),"-c"]
            result = subprocess.run([*runner,"print('stdout evidence'); raise RuntimeError('stderr evidence')"])
            self.assertEqual(result.returncode,1)
            recorded = report.read_text()
            self.assertIn("stdout evidence",recorded)
            self.assertIn("Traceback (most recent call last)",recorded)
            self.assertIn("RuntimeError: stderr evidence",recorded)
            result = subprocess.run([*runner,"raise SystemExit(17)"])
            self.assertEqual(result.returncode,17)
