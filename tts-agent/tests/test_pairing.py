import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
from datetime import datetime, timezone, timedelta
from uuid import uuid4
import unittest
from unittest.mock import Mock, patch
import httpx
from learnable_tts_agent.errors import AgentError
from learnable_tts_agent import pairing
from learnable_tts_agent.lifecycle import Monitor
from learnable_tts_agent.monitor_model import job_view
from learnable_tts_agent.job_worker import run
from learnable_tts_agent.runtime_process import RuntimeAdapter

def registration():
    return {"token": "a" * 64, "agentId": str(uuid4()),
            "expiresAt": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()}

def manifest():
    return {"modelId": "vieneu-learnable", "modelVersion": "v2", "runtime": {"languages": ["vi", "en"]}}

class PairingTests(unittest.TestCase):
    def test_bad_registration_is_rejected_before_model_or_network(self):
        for field, value, code in [("token", "JWT-PRIVATE", "PAIR_TOKEN_INVALID"),
                                   ("agentId", "PRIVATE", "PAIR_AGENT_INVALID"),
                                   ("expiresAt", "no timezone", "PAIR_EXPIRY_INVALID"),
                                   ("expiresAt", "2020-01-01T00:00:00+00:00", "PAIR_EXPIRED")]:
            with self.subTest(field=field), patch.object(pairing, "verify") as verify, patch.object(pairing, "ApiClient") as api:
                value = {**registration(), field: value}
                with self.assertRaises(AgentError) as error:
                    pairing.pair_device("https://api.invalid", value, ".", Mock())
                self.assertEqual(code, error.exception.code)
                verify.assert_not_called()
                api.assert_not_called()

    def test_success_verifies_model_heartbeats_and_saves_after_server_accepts(self):
        vault, api, value = Mock(), Mock(), registration()
        with patch.object(pairing, "verify", return_value=manifest()), patch.object(pairing, "ApiClient", return_value=api):
            result = pairing.pair_device("https://api.invalid", value, ".", vault)
        api.post.assert_called_once_with("tts-agents/heartbeat", {"modelVersion": "v2", "capabilities": "{}"})
        api.close.assert_called_once()
        vault.save.assert_called_once_with("https://api.invalid", value)
        self.assertEqual("Vietnamese, English", result["languages"])

    def test_auth_failures_do_not_save_or_expose_remote_body_or_token(self):
        for status, code in [(401, "PAIR_AUTH_REJECTED"), (403, "PAIR_AUTH_REJECTED"),
                             (500, "PAIR_SERVER_UNAVAILABLE"), (400, "PAIR_REQUEST_REJECTED")]:
            with self.subTest(status=status):
                response = httpx.Response(status, request=httpx.Request("POST", "https://secret.invalid/?signature=PRIVATE"))
                api, vault = Mock(), Mock()
                api.post.side_effect = httpx.HTTPStatusError("PRIVATE", request=response.request, response=response)
                with patch.object(pairing, "verify", return_value=manifest()), patch.object(pairing, "ApiClient", return_value=api):
                    with self.assertRaises(AgentError) as error:
                        pairing.pair_device("https://api.invalid", registration(), ".", vault)
                self.assertEqual(code, error.exception.code)
                self.assertNotIn("PRIVATE", pairing.pairing_message(error.exception))
                vault.save.assert_not_called()
                api.close.assert_called_once()

    def test_model_network_and_windows_storage_errors_are_distinct(self):
        with patch.object(pairing, "verify", side_effect=ValueError("PRIVATE")), patch.object(pairing, "ApiClient") as api:
            with self.assertRaises(AgentError) as error:
                pairing.pair_device("https://api.invalid", registration(), ".", Mock())
            self.assertEqual("PAIR_MODEL_INVALID", error.exception.code)
            api.assert_not_called()
        for failure, expected in [(httpx.ConnectError("PRIVATE"), "PAIR_NETWORK_FAILED"), (None, "PAIR_SAVE_FAILED")]:
            api, vault = Mock(), Mock()
            api.post.side_effect = failure
            vault.save.side_effect = OSError("PRIVATE")
            with patch.object(pairing, "verify", return_value=manifest()), patch.object(pairing, "ApiClient", return_value=api):
                with self.assertRaises(AgentError) as error:
                    pairing.pair_device("https://api.invalid", registration(), ".", vault)
                self.assertEqual(expected, error.exception.code)

    def test_supported_languages_come_from_metadata_not_folder_name(self):
        with tempfile.TemporaryDirectory(prefix="Vietnamese-model-") as folder:
            data = {**manifest(), "license": "fixture", "provenance": "fixture",
                    "files": [{"path": "weights.bin", "size": 1, "sha256": "a" * 64, "url": "https://example.invalid/weights"}]}
            raw = json.dumps(data).encode()
            Path(folder, "manifest.json").write_bytes(raw)
            Path(folder, "manifest.sha256").write_text(hashlib.sha256(raw).hexdigest())
            summary = pairing.read_model_summary(folder)
            self.assertEqual({"model": "vieneu-learnable @ v2", "languages": "Vietnamese, English"}, summary)
            Path(folder, "manifest.sha256").write_text("0" * 64)
            self.assertEqual("Package metadata unavailable", pairing.read_model_summary(folder)["model"])

    def test_english_job_displays_claimed_voice_and_model_without_text_or_lease(self):
        monitor = Monitor()
        monitor.job_started({"jobId": "job", "jobType": "Question", "language": "en", "voiceId": "learnable_en",
                             "modelId": "actual-model", "modelVersion": "actual-version", "textSnapshot": "PRIVATE TEXT", "leaseToken": "PRIVATE LEASE"})
        view = job_view(monitor.snapshot()["job"], 0)
        self.assertNotIn("English", view["title"])
        self.assertNotIn("Language:", view["model"])
        self.assertIn("learnable_en", view["model"])
        self.assertIn("actual-model @ actual-version", view["model"])
        self.assertNotIn("PRIVATE", json.dumps(monitor.snapshot()))

    def test_worker_does_not_poll_removed_server_queue(self):
        stop, api = threading.Event(), Mock()
        def post(path, body=None):
            if path.endswith("claim"):
                stop.set()
            return None
        api.post.side_effect = post
        adapter = Mock(model_version="v", capabilities={})
        run(api, adapter, stop)
        api.get.assert_not_called()

@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Qt required")
class PairDialogTests(unittest.TestCase):
    def test_form_import_validation_masking_and_cancel_cleanup(self):
        from PySide6.QtWidgets import QApplication, QDialog, QLineEdit
        from learnable_tts_agent.pair_dialog import PairDeviceDialog
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            owned = QApplication.instance() is None
            app = QApplication.instance() or QApplication([])
            dialog = PairDeviceDialog(pairing.describe_model(manifest()))
            try:
                dialog.accept()
                self.assertEqual(QDialog.Rejected, dialog.result())
                self.assertIn("64-character", dialog.error.text())
                value = registration()
                dialog.json_input.setPlainText(json.dumps({"success": True, "data": value}))
                dialog.import_registration()
                self.assertEqual(value, dialog.registration())
                self.assertEqual("", dialog.json_input.toPlainText())
                self.assertEqual(QLineEdit.Password, dialog.fields["token"].echoMode())
                dialog.accept()
                self.assertEqual(QDialog.Accepted, dialog.result())
                dialog.reject()
                self.assertTrue(all(not field.text() for field in dialog.fields.values()))
            finally:
                dialog.close()
                app.processEvents()
                if owned:
                    app.shutdown()
