import json
from pathlib import Path
import tempfile
import threading
import types
from datetime import datetime, timezone, timedelta
from uuid import uuid4
import unittest
from unittest.mock import MagicMock, patch
import numpy as np
from learnable_tts_agent.audio_validation import validate
from learnable_tts_agent.inference import vieneu_adapter as va
from learnable_tts_agent.job_worker import process


class OutOfMemory(Exception):
    pass


def voice_table(path, **override):
    data = {"presets": {"ngoc_huyen": {"codes": [1, 2, 3], "text": "Câu mẫu."}},
            "voices": {"learnable_vi": {"language": "vi", "preset": "ngoc_huyen"},
                       "learnable_en": {"language": "en", "preset": "ngoc_huyen"}}}
    data.update(override)
    Path(path).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


class V2AdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.engine = MagicMock()
        self.engine.sample_rate = 24000
        self.engine._apply_watermark.side_effect = lambda wav: wav
        self.engine.infer_batch.side_effect = lambda texts, **kw: [np.full(2400, .1, np.float32) for _ in texts]
        self.factory = MagicMock(return_value=self.engine)
        self.chunker = MagicMock(side_effect=lambda text, max_chars: [s for s in text.split("|") if s])
        self.torch = types.SimpleNamespace(cuda=types.SimpleNamespace(OutOfMemoryError=OutOfMemory, empty_cache=MagicMock()))
        modules = {"vieneu": types.SimpleNamespace(Vieneu=self.factory), "neucodec": types.ModuleType("neucodec"),
                   "vieneu_utils": types.ModuleType("vieneu_utils"),
                   "vieneu_utils.phonemize_text": types.SimpleNamespace(normalize_to_chunks=self.chunker),
                   "vieneu_utils.core_utils": types.SimpleNamespace(
                       join_audio_chunks=lambda wavs, sr, silence, crossfade: np.concatenate(wavs)),
                   "torch": self.torch}
        for p in (patch.dict("sys.modules", modules), patch.dict("os.environ"),
                  patch.object(va.importlib.metadata, "version", return_value="3.3.0"),
                  patch.object(va, "cuda_info", return_value={"gpu": "test"})):
            p.start()
            self.addCleanup(p.stop)

    def adapter(self, batch_size=8):
        return va.VieNeuV2Adapter("backbone", voice_table(self.root / "voices.json"), "v2-test", batch_size=batch_size)

    def test_loads_v2_standard_cuda_fp16_without_lora(self):
        adapter = self.adapter()
        kw = self.factory.call_args.kwargs
        self.assertEqual(("standard", "cuda", None, "cpu"), (kw["mode"], kw["backbone_device"], kw["gguf_filename"], kw["codec_device"]))
        self.engine.backbone.half.assert_called_once()
        self.engine.load_lora_adapter.assert_not_called()
        self.assertEqual(["en", "vi"], adapter.capabilities["languages"])
        adapter.close()
        self.engine.close.assert_called_once()

    def test_voice_table_rejects_bad_entries(self):
        for bad in ({"voices": {}}, {"voices": {"x": {"language": "fr", "preset": "ngoc_huyen"}}},
                    {"presets": {"ngoc_huyen": {"codes": [], "text": "a"}}},
                    {"presets": {"ngoc_huyen": {"codes": [1], "text": " "}}}):
            with self.assertRaises(ValueError):
                va.load_voice_table(voice_table(self.root / "bad.json", **bad))

    def test_routes_voice_by_language_and_normalises(self):
        adapter = self.adapter()
        out = self.root / "en.wav"
        adapter.synthesize("Choose the incorrect answer.", "learnable_en", 1, out, language="en")
        self.assertGreater(validate(out), 0)
        self.chunker.assert_called_once_with("Choose the incorrect answer.", max_chars=256)
        kw = self.engine.infer_batch.call_args.kwargs
        self.assertEqual(([1, 2, 3], "Câu mẫu.", True), (kw["ref_codes"], kw["ref_text"], kw["skip_normalize"]))
        adapter.synthesize("Đúng.", "learnable_vi", 1, self.root / "page.wav")  # page jobs carry no language
        for args in (("x", "learnable_vi", 1, out, "en"), ("x", "unknown", 1, out, None),
                     ("x", "learnable_vi", 1.2, out, None), ("  ", "learnable_vi", 1, out, None)):
            with self.assertRaises(ValueError):
                adapter.synthesize(*args[:4], language=args[4])

    def test_batches_and_halves_on_out_of_memory(self):
        adapter = self.adapter(batch_size=4)
        calls = []
        def infer_batch(texts, **kw):
            calls.append(len(texts))
            if len(calls) == 1:
                raise OutOfMemory()
            return [np.full(100, .1, np.float32) for _ in texts]
        self.engine.infer_batch.side_effect = infer_batch
        adapter.synthesize("|".join(f"Câu {i}." for i in range(5)), "learnable_vi", 1, self.root / "long.wav")
        self.assertEqual([4, 2, 2, 1], calls)
        self.torch.cuda.empty_cache.assert_called_once()

    def test_out_of_memory_at_batch_one_is_raised(self):
        adapter = self.adapter(batch_size=1)
        self.engine.infer_batch.side_effect = OutOfMemory()
        with self.assertRaises(OutOfMemory):
            adapter.synthesize("Một câu.", "learnable_vi", 1, self.root / "x.wav")

    def test_empty_chunk_is_retried_once_then_rejected(self):
        adapter = self.adapter()
        results = iter([[np.array([], np.float32), np.full(10, .1, np.float32)], [np.full(10, .1, np.float32)]])
        self.engine.infer_batch.side_effect = lambda texts, **kw: next(results)
        adapter.synthesize("A.|B.", "learnable_vi", 1, self.root / "ok.wav")
        self.engine.infer_batch.side_effect = lambda texts, **kw: [np.array([], np.float32) for _ in texts]
        with self.assertRaises(ValueError):
            adapter.synthesize("A.", "learnable_vi", 1, self.root / "bad.wav")

    def test_from_package_selects_engine(self):
        for name in ("backbone", "hf-cache", "voices"):
            (self.root / name).mkdir()
        voice_table(self.root / "voices" / "v.json")
        manifest = {"modelId": "vieneu-learnable", "modelVersion": "v2-test",
                    "files": [{"path": "backbone/c.json"}, {"path": "hf-cache/x"}, {"path": "voices/v.json"}],
                    "runtime": {"engine": va.V2_ENGINE, "backbonePath": "backbone", "codecCachePath": "hf-cache",
                                "voicesPath": "voices/v.json", "batchSize": 4, "weightLicense": "a", "voiceLicense": "b"}}
        adapter = va.from_package(self.root, manifest)
        self.assertIsInstance(adapter, va.VieNeuV2Adapter)
        self.assertEqual(4, adapter.batch_size)
        manifest["runtime"]["voicesPath"] = "voices/missing.json"
        with self.assertRaises(ValueError):
            va.from_package(self.root, manifest)
        manifest["runtime"].pop("engine")
        manifest["runtime"]["adapterPath"] = "voices"
        with patch.object(va, "VieNeuAdapter") as legacy:
            va.from_package(self.root, manifest)
            legacy.assert_called_once()  # no engine field -> the V9 adapter, unchanged


class LanguagePassThroughTests(unittest.TestCase):
    def test_worker_passes_language_only_to_language_aware_adapters(self):
        seen = []
        class Aware:
            model_id, model_version, capabilities, accepts_language = "m", "v", {}, True
            def synthesize(self, text, voice, speed, output, language=None):
                seen.append(language)
                va.SmokeAdapter().synthesize(text, voice, speed, output)
        class Legacy(va.SmokeAdapter):
            model_id, model_version = "m", "v"
        class Api:
            def post(self, path, body=None):
                return {"url": "https://storage.invalid/u"} if path.endswith("upload-url") else None
        job = lambda: {"jobId": str(uuid4()), "leaseToken": "a" * 64, "modelId": "m", "modelVersion": "v",
                       "textSnapshot": "Yes.", "voiceId": "learnable_en", "speed": 1, "language": "en",
                       "leaseExpiresAt": (datetime.now(timezone.utc) + timedelta(seconds=180)).isoformat()}
        with patch("learnable_tts_agent.job_worker.upload"):
            self.assertTrue(process(Api(), job(), Aware(), threading.Event()))
            self.assertTrue(process(Api(), job(), Legacy(), threading.Event()))
        self.assertEqual(["en"], seen)


class BundledModelTests(unittest.TestCase):
    def test_installer_model_is_adopted_once_per_version(self):
        from learnable_tts_agent.config import adopt_bundled_model
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            self.assertIsNone(adopt_bundled_model({}, app))  # no bundled model
            (app / "models" / "v2-a").mkdir(parents=True)
            (app / "models" / "v2-a" / "manifest.json").write_text("{}")
            old = {"apiUrl": "https://x.invalid/api/v1", "modelDir": "D:/models/v9"}
            first = adopt_bundled_model(old, app)
            self.assertEqual((str(app / "models" / "v2-a"), "v2-a", old["apiUrl"]),
                             (first["modelDir"], first["bundledModel"], first["apiUrl"]))
            rolled_back = {**first, "modelDir": "D:/models/v9"}
            self.assertIsNone(adopt_bundled_model(rolled_back, app))  # manual choice kept
            (app / "models" / "v2-a").rename(app / "models" / "v2-b")
            self.assertEqual("v2-b", adopt_bundled_model(rolled_back, app)["bundledModel"])


if __name__ == "__main__":
    unittest.main()
