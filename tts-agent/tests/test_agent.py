import hashlib
import json
from pathlib import Path
import tempfile
import threading
import types
from datetime import datetime, timezone, timedelta
from uuid import uuid4
import unittest
from unittest.mock import MagicMock, patch
from learnable_tts_agent.audio_validation import validate
from learnable_tts_agent.config import https_url
from learnable_tts_agent.model_manager import download, validate_manifest, verify
from learnable_tts_agent.inference.vieneu_adapter import SmokeAdapter, VieNeuAdapter, segments
from learnable_tts_agent.job_worker import process


class AgentTests(unittest.TestCase):
    def job(self, **changes):
        return {"jobId": str(uuid4()), "leaseToken": "a" * 64, "modelId": "smoke", "modelVersion": "smoke-v1",
                "textSnapshot": "Private text", "voiceId": "learnable_vi", "speed": 1,
                "leaseExpiresAt": (datetime.now(timezone.utc) + timedelta(seconds=180)).isoformat(), **changes}

    def manifest(self):
        return {"modelId":"test", "modelVersion":"v1", "license":"test-only", "provenance":"fixture",
            "files":[{"path":"adapter/weights.bin", "size":3, "sha256":hashlib.sha256(b"abc").hexdigest(), "url":"https://model.invalid/weights"}]}

    def test_pcm_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"out.wav"
            SmokeAdapter().synthesize("test", "learnable_vi", 1, path)
            self.assertEqual(1, validate(path))
            path.write_bytes(path.read_bytes()[:-1])
            with self.assertRaises((ValueError, EOFError)):
                validate(path)

    def test_paths_and_cached_checksum(self):
        for name in ("../model", "C:secret", "CON.bin", "nested/NUL", "a\\b", "manifest.json", "weights.part"):
            manifest=self.manifest(); manifest["files"][0]["path"]=name
            with self.assertRaises(ValueError):
                validate_manifest(manifest)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); raw=json.dumps(self.manifest()).encode()
            (root/"manifest.json").write_bytes(raw)
            (root/"manifest.sha256").write_text(hashlib.sha256(raw).hexdigest())
            (root/"adapter").mkdir(); (root/"adapter/weights.bin").write_bytes(b"abc")
            self.assertEqual("v1", verify(root)["modelVersion"])
            (root/"adapter/weights.bin").write_bytes(b"bad")
            with self.assertRaises(ValueError):
                verify(root)

    def test_download_has_pinned_manifest(self):
        import httpx
        raw=json.dumps(self.manifest()).encode()
        real_client=httpx.Client
        transport=httpx.MockTransport(lambda req:httpx.Response(200, content=raw if req.url.path=="/manifest" else b"abc"))
        with tempfile.TemporaryDirectory() as tmp, patch("learnable_tts_agent.model_manager.httpx.Client", side_effect=lambda **kw:real_client(transport=transport,**kw)):
            with self.assertRaises(ValueError):
                download("https://model.invalid/manifest", "0"*64, Path(tmp))
            folder=download("https://model.invalid/manifest",hashlib.sha256(raw).hexdigest(),Path(tmp))
            self.assertEqual("v1", verify(folder)["modelVersion"])

    def test_text_order_and_bounds(self):
        text="Thuật ngữ học thuật 123\n"*100
        chunks=list(segments(text))
        self.assertEqual(text,"".join(chunks))
        self.assertTrue(all(0<len(chunk)<=200 for chunk in chunks))

    def test_sdk_uses_standard_cuda_lora_not_default_onnx(self):
        engine=MagicMock(); factory=MagicMock(return_value=engine)
        with patch("learnable_tts_agent.inference.vieneu_adapter.importlib.metadata.version",return_value="3.3.0"), \
             patch("learnable_tts_agent.inference.vieneu_adapter.cuda_info",return_value={}), \
             patch.dict("sys.modules",{"vieneu":types.SimpleNamespace(Vieneu=factory)}), patch.dict("os.environ"):
            adapter=VieNeuAdapter("base","kaggle_adapter","v1","ngoc_huyen")
            self.assertEqual("standard",factory.call_args.kwargs["mode"])
            self.assertEqual("cuda",factory.call_args.kwargs["backbone_device"])
            self.assertIsNone(factory.call_args.kwargs["gguf_filename"])
            engine.backbone.half.assert_called_once()
            engine.load_lora_adapter.assert_called_once_with("kaggle_adapter")
            engine.get_preset_voice.assert_called_once_with("ngoc_huyen")
            adapter.close(); engine.close.assert_called_once()

    def test_worker_retries_lost_completion_response(self):
        calls=[]
        class Api:
            attempts=0
            def post(self,path,body=None):
                calls.append(path)
                if path.endswith("upload-url"):return {"url":"https://storage.invalid/upload"}
                if path.endswith("complete"):
                    self.attempts+=1
                    if self.attempts==1:raise ConnectionError()
        with patch("learnable_tts_agent.job_worker.upload") as upload:
            self.assertTrue(process(Api(), self.job(), SmokeAdapter(), threading.Event()))
            upload.assert_called_once()
            self.assertEqual(2,sum(path.endswith("complete") for path in calls))
            self.assertFalse(any(path.endswith("fail") for path in calls))

    def test_wrong_model_never_uploads(self):
        api=MagicMock()
        with patch("learnable_tts_agent.job_worker.upload") as upload:
            self.assertFalse(process(api, self.job(modelId="other"), SmokeAdapter(), threading.Event()))
            upload.assert_not_called()
        self.assertTrue(api.post.call_args.args[0].endswith("fail"))

    def test_https_only(self):
        for url in ("http://example.com","https://token@example.com","file:///model"):
            with self.assertRaises(ValueError):https_url(url)
