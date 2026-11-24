import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


@unittest.skipUnless(sys.platform == "win32" and importlib.util.find_spec("PySide6"), "Qt/Windows required")
class TrayTests(unittest.TestCase):
    def test_startup_builds_tray_without_model_or_token(self):
        from PySide6.QtWidgets import QApplication, QSystemTrayIcon
        from learnable_tts_agent.desktop import main
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen", "LEARNABLE_TTS_HOME": tmp}), \
             patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=True), \
             patch.object(QApplication, "exec", return_value=0), \
             patch("learnable_tts_agent.desktop.RuntimeAdapter") as adapter, \
             patch.object(QSystemTrayIcon, "showMessage"):
            self.assertEqual(0, main())
            adapter.assert_not_called()
            self.assertTrue((Path(tmp) / "config/instance.lock").exists())

    def test_windows_job_closure_terminates_inference_child(self):
        import subprocess
        from learnable_tts_agent.windows import ProcessJob
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
            creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            job = ProcessJob(child)
            self.assertIsNone(child.poll())
            job.close()
            # KILL_ON_JOB_CLOSE may report exit code 0 on Windows. The contract
            # is prompt termination, not a particular process exit status.
            child.wait(timeout=5)
            self.assertIsNotNone(child.poll())
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
