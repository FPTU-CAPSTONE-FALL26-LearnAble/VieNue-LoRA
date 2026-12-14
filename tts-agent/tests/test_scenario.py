import io
import json
import logging
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from learnable_tts_agent import cli, monitor_model
from learnable_tts_agent.inference.vieneu_adapter import SmokeAdapter
from learnable_tts_agent.job_worker import process, run
from learnable_tts_agent.lifecycle import SafeFormatter
from learnable_tts_agent.runtime_process import RuntimeAdapter
from test_desktop import FakeApi, job


class ScenarioTests(unittest.TestCase):
    def setUp(self):
        previous = logging.root.manager.disable
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, previous)

    def scenario(self, **changes):
        return job(jobType="ExamPaperScenario", slideId=None, paperId=str(uuid4()),
                   language="vi", sourceHash="fixture", sourceRevision=str(uuid4()), **changes)

    def test_scenario_claim_generates_valid_audio_and_completes_with_same_lease(self):
        item, api = self.scenario(), FakeApi()
        adapter = SmokeAdapter()
        adapter.accepts_language = True
        adapter.synthesize = Mock(side_effect=lambda text, voice, speed, output, **kw:
                                  SmokeAdapter().synthesize(text, voice, speed, output))
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(SafeFormatter())
        logger = logging.getLogger("learnable_tts_agent.job_worker")
        logger.addHandler(handler)
        previous = logger.level
        logger.setLevel(logging.INFO)
        try:
            with patch("learnable_tts_agent.job_worker.upload") as upload:
                self.assertTrue(process(api, item, adapter, threading.Event()))
                upload.assert_called_once()
        finally:
            logger.removeHandler(handler)
            logger.setLevel(previous)
        args = adapter.synthesize.call_args
        self.assertEqual((item["textSnapshot"], item["voiceId"], item["speed"]), args.args[:3])
        self.assertEqual({"language": "vi"}, args.kwargs)
        prefix = "tts-jobs/" + item["jobId"]
        self.assertEqual([prefix + "/" + s for s in ("heartbeat", "upload-url", "heartbeat", "complete")],
                         [path for path, _ in api.calls])
        self.assertTrue(all(body == {"leaseToken": item["leaseToken"]} for _, body in api.calls))
        events = [json.loads(line) for line in stream.getvalue().splitlines()]
        self.assertEqual(["JOB_STARTED", "JOB_COMPLETE"], [e["event"] for e in events])
        for event in events:
            self.assertEqual((item["jobId"], item["jobType"], item["paperId"]),
                             (event["jobId"], event["jobType"], event["paperId"]))
            self.assertIn("stage", event)
        for secret in (item["textSnapshot"], item["leaseToken"], "SIGNED"):
            self.assertNotIn(secret, stream.getvalue())

    def test_page_question_and_answer_option_still_complete(self):
        for kind in ("MaterialSlide", "Question", "QuestionOption"):
            with self.subTest(kind=kind):
                api = FakeApi()
                with patch("learnable_tts_agent.job_worker.upload") as upload:
                    self.assertTrue(process(api, job(jobType=kind), SmokeAdapter(), threading.Event()))
                    upload.assert_called_once()
                self.assertTrue(api.calls[-1][0].endswith("/complete"))

    def test_scenario_expired_lease_and_model_mismatch_never_infer_or_complete(self):
        for changes in ({"modelId": "other"}, {"modelVersion": "other"},
                        {"leaseExpiresAt": "2000-01-01T00:00:00+00:00"}):
            with self.subTest(changes=changes):
                api, adapter = FakeApi(), Mock(model_id="smoke", model_version="smoke-v1")
                with patch("learnable_tts_agent.job_worker.upload") as upload:
                    self.assertFalse(process(api, self.scenario(**changes), adapter, threading.Event()))
                    upload.assert_not_called()
                adapter.synthesize_job.assert_not_called()
                self.assertFalse(any(path.endswith("complete") for path, _ in api.calls))

    def test_scenario_losing_lease_after_inference_never_uploads(self):
        stop, api = threading.Event(), FakeApi()
        class Adapter(SmokeAdapter):
            def synthesize(self, *args):
                super().synthesize(*args)
                stop.set()
        with patch("learnable_tts_agent.job_worker.upload") as upload:
            self.assertFalse(process(api, self.scenario(), Adapter(), stop))
            upload.assert_not_called()
        self.assertFalse(any(path.endswith(("upload-url", "complete")) for path, _ in api.calls))

    def test_worker_heartbeat_advertises_scenario_before_claim_and_keeps_gpu(self):
        stop = threading.Event()
        adapter = RuntimeAdapter(".", [sys.executable], {"modelId": "smoke", "modelVersion": "smoke-v1"})
        adapter.capabilities.update(gpu="fixture GPU", vramBytes=4096)
        calls = []
        class Api:
            def post(self, path, body=None):
                calls.append((path, body))
                if path.endswith("claim"):
                    stop.set()
        run(Api(), adapter, stop)
        self.assertEqual(["tts-agents/heartbeat", "tts-agents/jobs/claim"], [p for p, _ in calls])
        heartbeat = calls[0][1]
        capabilities = json.loads(heartbeat["capabilities"])
        self.assertEqual("smoke-v1", heartbeat["modelVersion"])
        self.assertEqual(["ExamPaperScenario"], capabilities["jobTypes"])
        self.assertEqual(("fixture GPU", 4096, True, 1, "0.3.4"),
                         tuple(capabilities[k] for k in ("gpu", "vramBytes", "localGpu", "protocol", "agentVersion")))

    def test_cli_run_uses_runtime_adapter_capabilities(self):
        with tempfile.TemporaryDirectory() as folder:
            manifest = {"modelId": "fixture-id", "modelVersion": "fixture-version"}
            with patch.object(sys, "argv", ["agent", "run", "--model-dir", folder]), \
                 patch.object(cli, "read_settings", return_value={}), patch.object(cli, "verify", return_value=manifest), \
                 patch.object(cli, "Credentials") as vault, patch.object(cli, "ApiClient"), \
                 patch.object(cli, "setup_logging"), patch.object(cli.signal, "signal"), patch.object(cli, "Journal"), \
                 patch.object(cli, "run") as worker:
                vault.return_value.load.return_value = {"token": "PRIVATE"}
                cli.main()
            adapter = worker.call_args.args[1]
            self.assertEqual(["ExamPaperScenario"], adapter.capabilities["jobTypes"])
            self.assertEqual(("fixture-id", "fixture-version"), (adapter.model_id, adapter.model_version))

    def test_monitor_labels_and_log_reject_untrusted_identifiers(self):
        for kind in ("ExamPaperScenario", "ExamScenario"):
            self.assertEqual("Exam scenario", monitor_model.JOB_TYPES[kind])
        record = logging.LogRecord("agent", logging.WARNING, __file__, 1, "PRIVATE", (), None)
        record.__dict__.update(event="JOB_FAILED", jobType="PRIVATE", paperId="PRIVATE",
                               leaseToken="PRIVATE", textSnapshot="PRIVATE", url="PRIVATE")
        payload = SafeFormatter().format(record)
        self.assertNotIn("PRIVATE", payload)

    def test_scenario_failure_logs_paper_and_job_without_payload(self):
        item = self.scenario(modelId="other")
        with self.assertLogs("learnable_tts_agent.job_worker", level="INFO") as logs:
            self.assertFalse(process(FakeApi(), item, SmokeAdapter(), threading.Event()))
        event = json.loads(SafeFormatter().format(logs.records[-1]))
        self.assertEqual(("JOB_FAILED", item["paperId"], item["jobId"], "ExamPaperScenario", "lease"),
                         tuple(event[k] for k in ("event", "paperId", "jobId", "jobType", "stage")))

    def test_runtime_bridge_preserves_scenario_inputs_and_reuses_child(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            script = root / "stub.py"
            script.write_text("import sys,json,pathlib\nfor line in sys.stdin.buffer:\n r=json.loads(line)\n pathlib.Path(r['output']).write_text(json.dumps(r))\n pathlib.Path(r['resultPath']).write_text('{\\\"code\\\":0}')\n")
            adapter = RuntimeAdapter(root, [sys.executable, str(script)],
                                     {"modelId": "smoke", "modelVersion": "smoke-v1"})
            try:
                child = None
                for index in range(2):
                    item = self.scenario()
                    output = root / f"{index}.json"
                    adapter.synthesize_job(item, output, lambda: False, lambda *_: None)
                    request = json.loads(output.read_text())
                    self.assertEqual(tuple(item[k] for k in ("textSnapshot", "voiceId", "speed", "language", "modelId", "modelVersion")),
                                     tuple(request[k] for k in ("text", "voice", "speed", "language", "modelId", "modelVersion")))
                    self.assertNotIn("leaseToken", request)
                    if child is not None:
                        self.assertIs(child, adapter.process)
                    child = adapter.process
            finally:
                adapter.close()
