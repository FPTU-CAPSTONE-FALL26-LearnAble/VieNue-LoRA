import importlib.util
import io
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from datetime import datetime, timezone, timedelta

import httpx
from learnable_tts_agent import monitor_model as model
from learnable_tts_agent.desktop import startup_failure
from learnable_tts_agent.errors import AgentError
from learnable_tts_agent.job_worker import poll_queue, process, run
from learnable_tts_agent.lifecycle import Control, Monitor, SafeFormatter
from learnable_tts_agent.runtime_process import read_stage
from learnable_tts_agent import runtime_entry
from test_desktop import FakeApi, job, rejected


def record(**extra):
    item = logging.LogRecord("learnable_tts_agent", logging.WARNING, __file__, 1, "PRIVATE MESSAGE", None, None)
    item.__dict__.update(extra)
    return json.loads(SafeFormatter().format(item))


class MonitorTests(unittest.TestCase):
    def test_job_lifecycle_never_keeps_text(self):
        monitor = Monitor()
        monitor.job_started(job(jobType="Question", language="en", textSnapshot="PRIVATE TEXT"))
        monitor.phase("GENERATING")
        monitor.progress(3, 12)
        current = monitor.snapshot()["job"]
        self.assertEqual((12, 3, 12, "GENERATING"), (current["chars"], current["done"], current["total"], current["phase"]))
        monitor.job_finished(True, audio_seconds=4.5)
        snap = monitor.snapshot()
        self.assertIsNone(snap["job"])
        self.assertEqual((True, 4.5), (snap["history"][0]["ok"], snap["history"][0]["audioSeconds"]))
        self.assertNotIn("PRIVATE", json.dumps(snap))

    def test_progress_leaves_loading_phase_and_rejects_nonsense(self):
        monitor = Monitor()
        monitor.job_started(job())
        monitor.progress(5, 2)
        self.assertEqual("LOADING_MODEL", monitor.snapshot()["job"]["phase"])
        monitor.progress(0, 4)
        self.assertEqual(("GENERATING", 0, 4), tuple(monitor.snapshot()["job"][k] for k in ("phase", "done", "total")))

    def test_control_phase_states_feed_the_monitor(self):
        control = Control()
        control.monitor.job_started(job())
        control.state("UPLOADING")
        self.assertEqual("UPLOADING", control.monitor.snapshot()["job"]["phase"])


class DiagnosticsTests(unittest.TestCase):
    def test_formatter_keeps_only_whitelisted_diagnostics(self):
        payload = record(event="REQUEST_FAILED", stage="claim", httpStatus=502, errorType="HTTPStatusError", code="SERVER_ERROR")
        self.assertEqual(("REQUEST_FAILED", "claim", 502, "HTTPStatusError", "SERVER_ERROR"),
                         tuple(payload[k] for k in ("event", "stage", "httpStatus", "errorType", "code")))
        bad = record(event="X", stage="https://secret", httpStatus="401", errorType="has space: secret", code="lower")
        self.assertEqual({"time", "level", "event"}, set(bad))
        self.assertNotIn("PRIVATE", json.dumps(bad))

    def test_worker_separates_server_errors_from_network_errors(self):
        for failure, event, code in [(rejected(502), "REQUEST_FAILED", "SERVER_ERROR"),
                                     (httpx.ConnectError("PRIVATE HOST"), "CONNECTION_FAILED", "NETWORK_UNAVAILABLE")]:
            stop, control, states = threading.Event(), Control(), []
            control.listener = lambda state, c: (states.append((state, c)), stop.set())
            def fail(path, failure=failure):
                raise failure
            stream = io.StringIO()
            handler = logging.StreamHandler(stream)
            handler.setFormatter(SafeFormatter())
            logger = logging.getLogger("learnable_tts_agent")
            logger.addHandler(handler)
            try:
                run(FakeApi(fail), Mock(model_version="v", capabilities={}), stop, control)
            finally:
                logger.removeHandler(handler)
            line = json.loads(stream.getvalue().splitlines()[0])
            self.assertEqual((event, "heartbeat"), (line["event"], line["stage"]))
            self.assertIn(("OFFLINE", code), states)
            self.assertEqual("heartbeat", control.monitor.snapshot()["problem"]["stage"])

    def test_failed_job_records_stage_and_status(self):
        def fail(path):
            if path.endswith("upload-url"):
                raise rejected(500)
        api, adapter, control = FakeApi(fail), Mock(model_id="smoke", model_version="smoke-v1"), Control()
        adapter.synthesize_job.side_effect = lambda job, output, *a, **k: output.write_bytes(b"x")
        with patch("learnable_tts_agent.job_worker.validate", return_value=1.0):
            self.assertFalse(process(api, job(), adapter, threading.Event(), control))
        history = control.monitor.snapshot()["history"][0]
        self.assertEqual((False, "HTTP_500"), (history["ok"], history["code"]))
        self.assertEqual(("upload-url", 500), tuple(control.monitor.snapshot()["problem"][k] for k in ("stage", "httpStatus")))
        self.assertTrue(callable(adapter.synthesize_job.call_args.kwargs["progress"]))

    def test_server_upload_failure_pauses_queue_but_lease_conflict_does_not(self):
        from learnable_tts_agent.job_worker import pauses_queue
        for status, paused in ((500, True), (403, True), (409, False)):
            stop, control, claims = threading.Event(), Control(), []
            def post(path, body=None, status=status):
                if path.endswith("claim"):
                    claims.append(path)
                    if len(claims) > 1:
                        stop.set()
                        return None
                    return job()
                if path.endswith("upload-url"):
                    raise rejected(status)
                if path.endswith("/fail"):
                    return None
                if path == "tts-agents/heartbeat" and control.paused.is_set():
                    stop.set()
            api = FakeApi()
            api.post = post
            adapter = Mock(model_id="smoke", model_version="smoke-v1", capabilities={})
            adapter.synthesize_job.side_effect = lambda job, output, *a, **k: output.write_bytes(b"x")
            original = control.listener
            control.listener = lambda state, code: stop.set() if state == "PAUSED" else None
            with patch("learnable_tts_agent.job_worker.validate", return_value=1.0),                  patch("learnable_tts_agent.job_worker.Lease") as lease:
                lease.return_value.cancelled.return_value = False
                lease.return_value.thread.ident = None
                run(api, adapter, stop, control)
            self.assertEqual(paused, control.paused.is_set(), status)
            self.assertEqual(1 if paused else 2, len(claims), status)
            if paused:
                self.assertEqual(f"HTTP_{status}", control.pause_reason)
        self.assertFalse(pauses_queue("NETWORK_UNAVAILABLE"))
        self.assertTrue(pauses_queue("INFERENCE_FAILED"))

    def test_api_url_defaults_to_learnable_production(self):
        from learnable_tts_agent.config import DEFAULT_API_URL, api_url
        self.assertEqual("https://api.learnable.site/api/v1", DEFAULT_API_URL)
        self.assertEqual(DEFAULT_API_URL, api_url({}))
        self.assertEqual(DEFAULT_API_URL, api_url({"apiUrl": ""}))
        self.assertEqual("https://staging.example/api/v1", api_url({"apiUrl": "https://staging.example/api/v1"}))

    def test_logo_asset_ships_with_the_package(self):
        from learnable_tts_agent.theme import LOGO
        self.assertTrue(LOGO.is_file())
        self.assertEqual(bytes([0x89]) + b"PNG", LOGO.read_bytes()[:4])

    def test_exam_scenario_jobs_have_labels(self):
        self.assertEqual("Exam scenario", model.JOB_TYPES["ExamScenario"])
        _, _, rows = model.queue_view({"status": "ok", "data": {"claimable": 1, "items": [
            {"kind": "scenario", "status": "PENDING", "modelVersion": "v2", "count": 1, "claimable": 1}]}})
        self.assertEqual("Exam scenario", rows[0][0])

    def test_paused_state_explains_automatic_pause(self):
        label, detail, tone = model.state_text("PAUSED", "HTTP_500")
        self.assertEqual("Paused", label)
        self.assertIn("server returned HTTP 500", detail)

    def test_startup_failure_codes(self):
        self.assertEqual("MODEL_MISSING", startup_failure("verify", FileNotFoundError()))
        self.assertEqual("MODEL_INVALID", startup_failure("verify", ValueError()))
        self.assertEqual("GPU_UNAVAILABLE", startup_failure("doctor", AgentError("GPU_UNAVAILABLE")))
        self.assertEqual("GPU_CHECK_FAILED", startup_failure("doctor", OSError()))


class QueuePollTests(unittest.TestCase):
    def test_unknown_route_answered_with_401_counts_as_unsupported(self):
        from learnable_tts_agent.job_worker import poll_queue
        for status, expected in ((401, "unsupported"), (403, "unsupported"), (500, "error")):
            monitor, api = Monitor(), Mock()
            api.get.side_effect = rejected(status)
            poll_queue(api, monitor, None, now=100)
            self.assertEqual(expected, monitor.snapshot()["queue"]["status"], status)

    def test_polls_at_low_cadence_and_backs_off_when_unsupported(self):
        monitor, api = Monitor(), Mock()
        api.get.return_value = {"claimable": 1, "items": []}
        last = poll_queue(api, monitor, None, now=100)
        self.assertEqual("ok", monitor.snapshot()["queue"]["status"])
        self.assertEqual(last, poll_queue(api, monitor, last, now=110))
        self.assertEqual(1, api.get.call_count)
        api.get.side_effect = rejected(404)
        last = poll_queue(api, monitor, last, now=131)
        self.assertEqual("unsupported", monitor.snapshot()["queue"]["status"])
        self.assertEqual(last, poll_queue(api, monitor, last, now=131 + 300))
        self.assertEqual(2, api.get.call_count)

    def test_clients_without_get_are_skipped(self):
        monitor = Monitor()
        self.assertIsNone(poll_queue(FakeApi(), monitor, None))
        self.assertIsNone(monitor.snapshot()["queue"])


class ProgressProtocolTests(unittest.TestCase):
    def test_stage_parsing_is_backward_compatible(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.stage"
            self.assertIsNone(read_stage(path))
            path.write_text("GENERATING", encoding="ascii")
            self.assertEqual(("GENERATING", None, None), read_stage(path))
            path.write_text("GENERATING 3/12", encoding="ascii")
            self.assertEqual(("GENERATING", 3, 12), read_stage(path))
            path.write_text("GENERATING 9/2", encoding="ascii")
            self.assertEqual(("GENERATING", None, None), read_stage(path))

    def test_locked_stage_file_is_a_missed_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.stage"
            path.write_text("GENERATING 1/2", encoding="ascii")
            with patch.object(Path, "read_text", side_effect=PermissionError()):
                self.assertIsNone(read_stage(path))

    def test_runtime_stage_write_is_atomic_and_best_effort(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.stage"
            runtime_entry.write_stage(path, "GENERATING 2/5")
            self.assertEqual("GENERATING 2/5", path.read_text(encoding="ascii"))
            self.assertFalse(path.with_suffix(".stage-tmp").exists())
            with patch("learnable_tts_agent.runtime_entry.os.replace", side_effect=PermissionError()):
                runtime_entry.write_stage(path, "GENERATING 3/5")  # must not raise
            self.assertEqual("GENERATING 2/5", path.read_text(encoding="ascii"))

    def test_runtime_passes_progress_only_to_reporting_adapters(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seen = {}

            class Reporting:
                reports_progress = accepts_language = True
                model_id, model_version = "m", "v"

                def synthesize(self, text, voice, speed, output, language=None, progress=None):
                    progress(1, 3)
                    seen["stage"] = (root / "0.stage").read_text(encoding="ascii")
                    progress(3, 3)
                    output.write_bytes(b"wav")

                def close(self):
                    pass

            request = {"modelDir": str(root), "modelId": "m", "modelVersion": "v", "text": "t", "voice": "learnable_vi",
                       "speed": 1, "language": "vi", "output": str(root / "0.wav"), "stagePath": str(root / "0.stage"),
                       "resultPath": str(root / "0.result")}
            stdin = io.TextIOWrapper(io.BytesIO((json.dumps(request) + "\n").encode()), encoding="utf-8")
            with patch.object(sys, "stdin", stdin), patch.object(sys, "argv", ["runtime"]), \
                 patch("learnable_tts_agent.model_manager.verify", return_value={"modelId": "m", "modelVersion": "v"}), \
                 patch("learnable_tts_agent.inference.vieneu_adapter.cuda_info", return_value={}), \
                 patch("learnable_tts_agent.inference.vieneu_adapter.from_package", return_value=Reporting()), \
                 patch("learnable_tts_agent.audio_validation.validate", return_value=1.0):
                self.assertEqual(0, runtime_entry.main())
            self.assertEqual("GENERATING 1/3", seen["stage"])
            self.assertEqual("GENERATING 3/3", (root / "0.stage").read_text(encoding="ascii"))


class MonitorModelTests(unittest.TestCase):
    def test_queue_view_explains_version_mismatch(self):
        queue = {"status": "ok", "data": {"deviceModelVersion": "v2", "serverModelVersion": "v1", "claimable": 0,
                 "items": [{"kind": "page", "status": "PENDING", "modelVersion": "v1", "count": 4, "claimable": 0}]}}
        summary, tone, rows = model.queue_view(queue)
        self.assertEqual("destructive", tone)
        self.assertIn("v1", summary)
        self.assertEqual([["Material page", "Pending", "v1", "4", "0"]], rows)
        self.assertEqual("muted", model.queue_view({"status": "unsupported"})[1])
        self.assertEqual("success", model.queue_view({"status": "ok", "data": {"items": []}})[1])

    def test_job_view_phases_and_progress(self):
        now = time.time()
        loading = model.job_view({"jobType": "Question", "language": "en", "chars": 1524, "phase": "LOADING_MODEL",
                                  "startedAt": now - 65, "phaseStartedAt": now - 65}, now)
        self.assertEqual((0, None, "01:05"), (loading["phaseIndex"], loading["bar"], loading["elapsed"]))
        self.assertEqual("Question · 1,524 characters", loading["title"])
        generating = model.job_view({"phase": "GENERATING", "done": 2, "total": 6, "startedAt": now, "phaseStartedAt": now}, now)
        self.assertEqual((1, (2, 6)), (generating["phaseIndex"], generating["bar"]))
        self.assertIsNone(model.job_view(None, now))

    def test_expiry_text(self):
        now = datetime(2026, 12, 6, 7, 0, tzinfo=timezone.utc)
        self.assertEqual("destructive", model.expiry_text("2026-12-06T06:59:00+00:00", now)[1])
        self.assertEqual("warning", model.expiry_text("2026-12-06T07:20:00+00:00", now)[1])
        self.assertEqual("muted", model.expiry_text("2026-12-06T14:38:41+00:00", now)[1])
        self.assertIn("7 h 38 min", model.expiry_text("2026-12-06T14:38:41+00:00", now)[0])
        self.assertEqual("warning", model.expiry_text(None)[1])

    def test_code_text(self):
        self.assertEqual("server returned HTTP 409", model.code_text("HTTP_409"))
        self.assertEqual("GPU out of memory", model.code_text("GPU_OUT_OF_MEMORY"))


@unittest.skipUnless(sys.platform == "win32" and importlib.util.find_spec("PySide6"), "Qt/Windows required")
class MonitorWindowTests(unittest.TestCase):
    def test_window_renders_running_job_without_server_queue(self):
        from PySide6.QtWidgets import QApplication
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            owned = QApplication.instance() is None
            app = QApplication.instance() or QApplication([])
            from learnable_tts_agent.monitor_window import MonitorWindow
            monitor = Monitor()
            monitor.job_started(job(jobType="MaterialSlide", language="vi"))
            monitor.progress(3, 12)
            monitor.set_queue({"status": "unsupported"})
            with tempfile.TemporaryDirectory() as tmp:
                window = MonitorWindow(monitor, tmp, lambda: {"state": "GENERATING", "code": ""})
                window.show_tab(0)
                self.assertEqual((0, 12, 3), (window.bar.minimum(), window.bar.maximum(), window.bar.value()))
                self.assertTrue(window.job_box.isVisibleTo(window))
                self.assertFalse(hasattr(window, "queue_summary"))
                self.assertIn("Voice: learnable_vi", window.job_model.text())
                self.assertEqual("Generating audio", window.state_pill.text())
                window.timer.stop()
                window.logs.timer.stop()
                window.close()
            app.processEvents()
            if owned:
                app.shutdown()


if __name__ == "__main__":
    unittest.main()
