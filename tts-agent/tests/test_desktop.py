import hashlib
import io
import json
import logging
from pathlib import Path
import struct
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from datetime import datetime, timezone, timedelta
from uuid import uuid4
import httpx
from learnable_tts_agent.api_client import ApiClient
from learnable_tts_agent.audio_validation import validate
from learnable_tts_agent.config import read_settings, save_settings
from learnable_tts_agent.credentials import Credentials
from learnable_tts_agent.errors import AgentError
from learnable_tts_agent.inference.vieneu_adapter import SmokeAdapter
from learnable_tts_agent.job_worker import process, Lease, run, upload
from learnable_tts_agent.lifecycle import Control, Journal, SafeFormatter
from learnable_tts_agent.model_manager import download, verify
from learnable_tts_agent.runtime_process import RuntimeAdapter


def job(**changes):
    return {"jobId": str(uuid4()), "leaseToken": "a" * 64, "modelId": "smoke", "modelVersion": "smoke-v1",
            "textSnapshot": "PRIVATE SLIDE", "voiceId": "learnable_vi", "speed": 1,
            "leaseExpiresAt": (datetime.now(timezone.utc) + timedelta(seconds=60)).isoformat(), **changes}


def rejected(status):
    return httpx.HTTPStatusError("PRIVATE URL OR TEXT", request=httpx.Request("POST", "https://api.invalid"),
        response=httpx.Response(status))


class FakeApi:
    def __init__(self, failure=None):
        self.calls, self.failure = [], failure

    def post(self, path, body=None):
        self.calls.append((path, body))
        if self.failure:
            self.failure(path)
        if path.endswith("upload-url"):
            return {"url": "https://storage.invalid/?secret=SIGNED"}


class DesktopTests(unittest.TestCase):
    def test_cancelled_lease_before_loading_never_uploads_or_completes(self):
        def cancel(path):
            if path.endswith("heartbeat"):
                raise rejected(409)
        api, adapter = FakeApi(cancel), Mock(model_id="smoke", model_version="smoke-v1")
        with patch("learnable_tts_agent.job_worker.upload") as put:
            self.assertFalse(process(api, job(), adapter, threading.Event()))
            adapter.synthesize_job.assert_not_called()
            put.assert_not_called()
            self.assertFalse(any(path.endswith("complete") for path, _ in api.calls))

    def test_lease_loss_during_inference_suppresses_upload(self):
        stop = threading.Event()
        class Adapter(SmokeAdapter):
            def synthesize(self, *args):
                super().synthesize(*args)
                stop.set()
        with patch("learnable_tts_agent.job_worker.upload") as put:
            self.assertFalse(process(FakeApi(), job(), Adapter(), stop))
            put.assert_not_called()

    def test_uncertain_complete_is_never_failed_or_reuploaded(self):
        def fail(path):
            if path.endswith("complete"):
                raise ConnectionError("PRIVATE")
        api = FakeApi(fail)
        stop = Mock()
        stop.is_set.return_value = False
        stop.wait.return_value = False
        with patch("learnable_tts_agent.job_worker.upload") as put:
            self.assertFalse(process(api, job(), SmokeAdapter(), stop))
            put.assert_called_once()
        self.assertEqual(3, sum(p.endswith("complete") for p, _ in api.calls))
        self.assertFalse(any(p.endswith("fail") for p, _ in api.calls))

    def test_validation_failure_is_non_retryable(self):
        class Broken(SmokeAdapter):
            def synthesize(self, text, voice, speed, output):
                output.write_bytes(b"not wave")
        api = FakeApi()
        self.assertFalse(process(api, job(), Broken(), threading.Event()))
        self.assertEqual(False, api.calls[-1][1]["retryable"])

    def test_expired_lease_is_not_revived(self):
        item = job(leaseExpiresAt=(datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat())
        with self.assertRaises(AgentError):
            Lease(FakeApi(), item, threading.Event())

    def test_renewed_server_expiry_changes_deadline(self):
        api = FakeApi()
        api.remaining = lambda expiry: float(expiry)
        api.post = lambda *_: {"leaseExpiresAt": "120"}
        lease = Lease(api, job(leaseExpiresAt="60"), threading.Event())
        original = lease.deadline
        lease.renew()
        self.assertGreater(lease.deadline - original, 59)

    def test_pause_defers_new_claims_and_resume_is_explicit(self):
        control, api = Control(), FakeApi()
        control.pause()
        control.stop.wait = lambda *_: control.stop.set() or True
        run(api, SmokeAdapter(), control.stop, control)
        self.assertEqual([], api.calls)
        control.resume()
        self.assertFalse(control.paused.is_set())

    def test_shutdown_during_claim_does_not_infer(self):
        control = Control()
        class Api(FakeApi):
            def post(self, path, body=None):
                if path.endswith("claim"):
                    control.stop.set()
                    return job()
                return super().post(path, body)
        adapter = Mock(model_id="smoke", model_version="smoke-v1", capabilities={})
        run(Api(), adapter, control.stop, control)
        adapter.synthesize_job.assert_not_called()

    def test_journal_never_keeps_text_tokens_or_recovers_stale_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            journal = Journal(root)
            journal.record(str(uuid4()), "UPLOADING")
            raw = next(root.glob("*.json")).read_text()
            self.assertEqual({"jobId", "stage"}, set(json.loads(raw)))
            crashed = root / "tts-crashed"
            crashed.mkdir()
            (crashed / "audio.wav").write_bytes(b"PRIVATE AUDIO")
            journal.recover()
            self.assertEqual([], list(root.iterdir()))

    def test_log_formatter_discards_remote_text_and_exception(self):
        record = logging.LogRecord("learnable_tts_agent", logging.ERROR, "file", 1,
            "PRIVATE https://signed.invalid?token=secret", (), (ValueError, ValueError("TOKEN"), None))
        raw = SafeFormatter().format(record)
        self.assertNotIn("PRIVATE", raw)
        self.assertNotIn("TOKEN", raw)
        self.assertNotIn("http", raw)

    def test_runtime_failure_pauses_without_claiming_next_job(self):
        control = Control()
        class Api(FakeApi):
            def post(self, path, body=None):
                if path.endswith("claim"):
                    return job(modelId="other")
                return super().post(path, body)
        control.stop.wait = lambda *_: control.stop.set() or True
        run(Api(), SmokeAdapter(), control.stop, control)
        self.assertTrue(control.paused.is_set())

    def test_config_rejects_secrets_and_credential_urls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                save_settings({"token": "SECRET"}, root)
            with self.assertRaises(ValueError):
                save_settings({"apiUrl": "https://api.invalid?token=SECRET"}, root)
            save_settings({"apiUrl": "https://api.invalid/api/v1"}, root)
            self.assertEqual("https://api.invalid/api/v1", read_settings(root)["apiUrl"])

    def test_credential_expiry_deletes_secret_and_accounts_do_not_leak(self):
        backend = Mock()
        backend.get_password.return_value = json.dumps({"token": "a" * 64,
            "expiresAt": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()})
        self.assertIsNone(Credentials(backend).load("https://api.invalid"))
        backend.delete_password.assert_called_once_with("LearnAble.TTS.Desktop", "https://api.invalid")
        with self.assertRaises(ValueError):
            Credentials(backend).save("https://api.invalid", {"token": "bad", "agentId": str(uuid4()), "expiresAt": "future"})

    def test_exact_riff_and_duplicate_data_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "audio.wav"
            SmokeAdapter().synthesize("test", "learnable_vi", 1, path)
            raw = path.read_bytes()
            path.write_bytes(raw + b"extra")
            with self.assertRaises(ValueError):
                validate(path)
            extra = b"data" + struct.pack("<I", 2) + b"\x00\x00"
            duplicate = bytearray(raw + extra)
            struct.pack_into("<I", duplicate, 4, len(duplicate) - 8)
            path.write_bytes(duplicate)
            with self.assertRaises(ValueError):
                validate(path)

    def test_http_contract_and_server_clock(self):
        api = ApiClient("https://api.invalid/api/v1", "PRIVATE")
        transport = httpx.MockTransport(lambda req: httpx.Response(200, headers={"Date": "Mon, 23 Nov 2026 10:00:00 GMT"},
            json={"success": True, "data": {"leaseExpiresAt": "2026-11-23T10:03:00Z"}}))
        api.client.close()
        api.client = httpx.Client(transport=transport, base_url="https://api.invalid/api/v1/")
        result = api.post("tts-jobs/test/heartbeat", {"leaseToken": "SECRET"})
        self.assertAlmostEqual(180, api.remaining(result["leaseExpiresAt"]), delta=.1)
        api.close()

    def test_runtime_is_lazy_and_cancellation_terminates_child(self):
        with tempfile.TemporaryDirectory() as tmp:
            command = Path(tmp) / "runtime.exe"
            command.write_bytes(b"fixture")
            process_mock = Mock()
            process_mock.poll.return_value = None
            with patch("learnable_tts_agent.runtime_process.subprocess.Popen", return_value=process_mock) as spawn, \
                 patch("learnable_tts_agent.windows.ProcessJob"):
                adapter = RuntimeAdapter(tmp, [str(command)], {"modelId": "smoke", "modelVersion": "smoke-v1"})
                spawn.assert_not_called()
                with self.assertRaises(AgentError):
                    adapter.synthesize_job(job(), Path(tmp) / "out.wav", lambda: True, lambda *_: None)
                process_mock.terminate.assert_called_once()
                self.assertEqual(-3, spawn.call_args.kwargs["stderr"])

    def test_corrupt_download_is_not_activated(self):
        manifest = {"modelId": "fixture", "modelVersion": "v1", "license": "fixture", "provenance": "fixture",
            "files": [{"path": "weights.bin", "size": 3, "sha256": hashlib.sha256(b"abc").hexdigest(), "url": "https://model.invalid/file"}]}
        raw = json.dumps(manifest).encode()
        real = httpx.Client
        transport = httpx.MockTransport(lambda req: httpx.Response(200, content=raw if req.url.path == "/manifest" else b"bad"))
        with tempfile.TemporaryDirectory() as tmp, patch("learnable_tts_agent.model_manager.httpx.Client", side_effect=lambda **kw: real(transport=transport, **kw)):
            with self.assertRaises(ValueError):
                download("https://model.invalid/manifest", hashlib.sha256(raw).hexdigest(), Path(tmp))
            self.assertFalse((Path(tmp) / "v1").exists())

    def test_package_rejects_unlisted_executable_code(self):
        from test_agent import AgentTests
        manifest = AgentTests().manifest()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = json.dumps(manifest).encode()
            (root / "manifest.json").write_bytes(raw)
            (root / "manifest.sha256").write_text(hashlib.sha256(raw).hexdigest())
            (root / "adapter").mkdir()
            (root / "adapter/weights.bin").write_bytes(b"abc")
            (root / "adapter/unlisted.py").write_text("untrusted")
            with self.assertRaises(ValueError):
                verify(root)
