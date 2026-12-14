import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

@unittest.skipUnless(sys.platform == "win32" and importlib.util.find_spec("PySide6"), "Qt/Windows required")
class PairLifecycleTests(unittest.TestCase):
    def test_pair_success_rejection_cancel_and_monitor_refresh_in_real_event_loop(self):
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join(sys.path)
        result = subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("ui_pair_lifecycle_probe.py"))],
                                env=environment, capture_output=True, text=True, timeout=30)
        self.assertEqual(0, result.returncode, result.stderr[-2000:] + result.stdout[-1000:])
        state = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual((20, 4, False, False), (state["completed"], state["canceled"], state["workerOnGui"], state["timedOut"]))
        self.assertGreater(state["ticks"], 20)
