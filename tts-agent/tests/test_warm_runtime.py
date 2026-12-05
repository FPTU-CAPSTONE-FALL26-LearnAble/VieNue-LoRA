import io
import json
import logging
from pathlib import Path
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import Mock, patch

from learnable_tts_agent import runtime_entry
from learnable_tts_agent.runtime_process import RuntimeAdapter
from learnable_tts_agent.inference.vieneu_adapter import SmokeAdapter
from learnable_tts_agent.job_worker import process, run
from test_desktop import FakeApi, job


class WarmRuntimeTests(unittest.TestCase):
    def requests(self, root):
        return [{"modelDir": str(root), "modelId": "smoke", "modelVersion": "smoke-v1",
                 "stagePath": str(root / f"{i}.stage"), "resultPath": str(root / f"{i}.result"),
                 "output": str(root / f"{i}.wav"), "text": "test", "voice": "learnable_vi", "speed": 1}
                for i in range(2)]

    def test_runtime_loads_once_for_two_requests_and_closes_at_eof(self):
        with tempfile.TemporaryDirectory() as tmp:
            requests = self.requests(Path(tmp))
            adapter = Mock()
            incoming = types.SimpleNamespace(buffer=io.BytesIO(b"".join(
                json.dumps(item).encode() + b"\n" for item in requests)))
            previous = logging.root.manager.disable
            try:
                with patch.object(sys, "stdin", incoming), patch.object(sys, "argv", ["runtime"]), \
                     patch("learnable_tts_agent.model_manager.verify", return_value={"modelId": "smoke", "modelVersion": "smoke-v1"}), \
                     patch("learnable_tts_agent.inference.vieneu_adapter.cuda_info"), \
                     patch("learnable_tts_agent.inference.vieneu_adapter.from_package", return_value=adapter) as load, \
                     patch("learnable_tts_agent.audio_validation.validate"):
                    self.assertEqual(0, runtime_entry.main())
                load.assert_called_once()
                self.assertEqual(2, adapter.synthesize.call_count)
                adapter.close.assert_called_once()
                for item in requests:
                    self.assertEqual({"code": 0}, json.loads(Path(item["resultPath"]).read_text()))
            finally:
                logging.disable(previous)

    def test_controller_reuses_process_across_jobs_and_close_releases_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "runtime.py"
            script.write_text('import sys,json,pathlib\nfor line in sys.stdin.buffer:\n r=json.loads(line)\n pathlib.Path(r["resultPath"]).write_text(\'{"code":0}\')\n')
            adapter = RuntimeAdapter(root, [sys.executable, str(script)], {"modelId": "smoke", "modelVersion": "smoke-v1"})
            try:
                adapter.synthesize_job(job(), root / "one.wav", lambda: False, lambda *_: None)
                child = adapter.process
                adapter.synthesize_job(job(), root / "two.wav", lambda: False, lambda *_: None)
                self.assertIs(child, adapter.process)
                self.assertIsNone(child.poll())
            finally:
                adapter.close()
            self.assertIsNotNone(child.poll())

    def test_worker_keeps_model_after_success_and_closes_on_shutdown(self):
        class Adapter(SmokeAdapter):
            close = Mock()
        adapter = Adapter()
        with patch("learnable_tts_agent.job_worker.upload"):
            self.assertTrue(process(FakeApi(), job(), adapter, threading.Event()))
        adapter.close.assert_not_called()
        stop = threading.Event()
        stop.set()
        run(FakeApi(), adapter, stop)
        adapter.close.assert_called_once()
