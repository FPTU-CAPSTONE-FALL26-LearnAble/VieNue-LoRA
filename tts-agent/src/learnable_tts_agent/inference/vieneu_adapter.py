"""Interface inspected in VieNue-LoRA c68d7d0: standard PyTorch + PEFT, never default v3turbo."""
import importlib.metadata
import json
import os
from pathlib import Path
import sys
import wave


def cuda_info():
    import torch
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable. Check NVIDIA driver and CUDA-enabled PyTorch installation")
    device = torch.cuda.get_device_properties(0)
    return {"gpu": device.name, "vramBytes": device.total_memory, "torch": torch.__version__, "cuda": torch.version.cuda}


def segments(text, limit=200):
    while text:
        cut = min(len(text), limit)
        if cut < len(text):
            boundary = max(text.rfind(" ", 0, cut), text.rfind("\n", 0, cut))
            if boundary > 0:
                cut = boundary + 1
        chunk, text = text[:cut], text[cut:]
        yield chunk


class VieNeuAdapter:
    def __init__(self, backbone, adapter, model_version, preset_voice=None, sdk_path=None):
        if sdk_path:
            sys.path.insert(0, str(Path(sdk_path).resolve() / "src"))
        if importlib.metadata.version("vieneu") != "3.3.0":
            raise RuntimeError("Use the inspected VieNeu SDK 3.3.0 environment")
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        self.capabilities = cuda_info()
        from vieneu import Vieneu
        self.model_id = "vieneu-learnable"
        self.model_version = model_version
        self.voice_id = "learnable_vi"
        self.model = Vieneu(mode="standard", backbone_repo=str(backbone), backbone_device="cuda",
                            gguf_filename=None, codec_repo="neuphonic/neucodec", codec_device="cpu")
        try:
            # The inspected SDK initially loads float32. FP16 reduces steady-state backbone memory on 4 GB CUDA devices.
            self.model.backbone.half()
            self.capabilities["precision"] = "float16"
            self.model.load_lora_adapter(str(adapter))
            self.voice = self.model.get_preset_voice(preset_voice)
        except Exception:
            self.model.close()
            raise

    def synthesize(self, text, voice, speed, output):
        if not text.strip() or speed != 1 or voice != self.voice_id:
            raise ValueError("Unsupported voice, synthesis speed or empty text")
        import numpy as np
        import soundfile as sf
        rate, frames = self.model.sample_rate, 0
        with sf.SoundFile(str(output), mode="w", samplerate=rate, channels=1, subtype="PCM_16", format="WAV") as target:
            for index, chunk in enumerate(segments(text)):
                samples = np.asarray(self.model.infer(text=chunk, voice=self.voice, max_chars=256, skip_normalize=True), dtype=np.float32)
                if samples.ndim != 1 or samples.size == 0 or not np.isfinite(samples).all():
                    raise ValueError("Model produced invalid audio")
                if np.mean(np.abs(samples) > 1) > .01:
                    raise ValueError("Model produced excessive clipping")
                pause = int(rate * 0.15) if index else 0
                frames += samples.size + pause
                if frames * 2 + 44 > 32 * 1024**2:
                    raise ValueError("Audio exceeds server limit; shorten this page's narration")
                if pause:
                    target.write(np.zeros(pause, dtype=np.float32))
                target.write(np.clip(samples, -1, 1))

    def close(self):
        self.model.close()


V2_ENGINE = "vieneu-v2"
MAX_WAV_BYTES = 32 * 1024**2


def load_voice_table(path):
    """Package voice table: voice ids -> language + pre-encoded reference (codes, text)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    presets, voices = data.get("presets"), data.get("voices")
    if not isinstance(presets, dict) or not isinstance(voices, dict) or not voices:
        raise ValueError("Voice table requires presets and voices")
    table = {}
    for voice_id, entry in voices.items():
        preset = presets.get(entry.get("preset"))
        if entry.get("language") not in ("vi", "en") or not isinstance(preset, dict):
            raise ValueError("Invalid voice entry")
        codes, text = preset.get("codes"), preset.get("text")
        if not isinstance(codes, list) or not codes or not all(type(c) is int and c >= 0 for c in codes) \
                or not isinstance(text, str) or not text.strip():
            raise ValueError("Invalid voice reference")
        table[voice_id] = {"language": entry["language"], "codes": codes, "text": text}
    return table


class VieNeuV2Adapter:
    """VieNeu-TTS-v2 (bilingual, no LoRA). One model; voices are pre-encoded reference clips chosen by
    voice id and checked against the job language. Text is split at sentence boundaries, normalised,
    and generated in batches; CUDA out-of-memory halves the batch before giving up."""
    accepts_language = True
    reports_progress = True

    def __init__(self, backbone, voices_file, model_version, sdk_path=None, batch_size=8):
        if sdk_path:
            sys.path.insert(0, str(Path(sdk_path).resolve() / "src"))
        if importlib.metadata.version("vieneu") != "3.3.0":
            raise RuntimeError("Use the inspected VieNeu SDK 3.3.0 environment")
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        self.voices = load_voice_table(voices_file)
        self.capabilities = cuda_info()
        # Load the codec package before the backbone touches CUDA: the reverse order crashed
        # with an access violation on Windows.
        import neucodec  # noqa: F401
        from vieneu import Vieneu
        from vieneu_utils.phonemize_text import normalize_to_chunks
        from vieneu_utils.core_utils import join_audio_chunks
        self._chunks, self._join = normalize_to_chunks, join_audio_chunks
        self.model_id = "vieneu-learnable"
        self.model_version = model_version
        self.batch_size = max(1, int(batch_size))
        self.model = Vieneu(mode="standard", backbone_repo=str(backbone), backbone_device="cuda",
                            gguf_filename=None, codec_repo="neuphonic/neucodec", codec_device="cpu")
        try:
            self.model.backbone.half()
        except Exception:
            self.model.close()
            raise
        self.capabilities.update(precision="float16", engine=V2_ENGINE,
                                 languages=sorted({v["language"] for v in self.voices.values()}))

    def _generate(self, chunks, voice, progress=None):
        import torch
        out, start, size = [], 0, self.batch_size
        while start < len(chunks):
            if progress:
                progress(start, len(chunks))
            group = chunks[start:start + size]
            try:
                wavs = self.model.infer_batch(group, ref_codes=voice["codes"], ref_text=voice["text"],
                                              skip_normalize=True, apply_watermark=False)
            except torch.cuda.OutOfMemoryError:
                torch.cuda.empty_cache()
                if size == 1:
                    raise
                size = max(1, size // 2)
                continue
            out.extend(wavs)
            start += len(group)
        if progress:
            progress(len(chunks), len(chunks))
        return out

    def synthesize(self, text, voice, speed, output, language=None, progress=None):
        import numpy as np
        import soundfile as sf
        entry = self.voices.get(voice)
        if not text.strip() or speed != 1 or entry is None or (language and language != entry["language"]):
            raise ValueError("Unsupported voice, language, synthesis speed or empty text")
        chunks = self._chunks(text, max_chars=256)
        if not chunks:
            raise ValueError("Text has nothing to read")
        wavs = self._generate(chunks, entry, progress)
        for index, samples in enumerate(wavs):
            if np.asarray(samples).size == 0:  # one retry for a chunk that produced no speech
                wavs[index] = self._generate([chunks[index]], entry)[0]
        samples = []
        for wav in wavs:
            wav = np.asarray(wav, dtype=np.float32)
            if wav.ndim != 1 or wav.size == 0 or not np.isfinite(wav).all():
                raise ValueError("Model produced invalid audio")
            samples.append(wav)
        audio = self.model._apply_watermark(self._join(samples, self.model.sample_rate, 0.15, 0.0))
        audio = np.asarray(audio, dtype=np.float32)
        if np.mean(np.abs(audio) > 1) > .01:
            raise ValueError("Model produced excessive clipping")
        if audio.size * 2 + 44 > MAX_WAV_BYTES:
            raise ValueError("Audio exceeds server limit; shorten this page's narration")
        sf.write(str(output), np.clip(audio, -1, 1), self.model.sample_rate, subtype="PCM_16", format="WAV")

    def close(self):
        self.model.close()


def from_package(folder, manifest, sdk_path=None):
    runtime = manifest.get("runtime", {})
    if not runtime.get("weightLicense") or not runtime.get("voiceLicense"):
        raise ValueError("Package must declare weight and voice usage terms")
    verified = {item["path"] for item in manifest["files"]}
    def directory(field):
        name = runtime.get(field, "")
        path = (folder / name).resolve()
        if not name or not path.is_relative_to(folder.resolve()) or path == folder.resolve() or not path.is_dir():
            raise ValueError("Runtime path must be inside package")
        if not any(file.startswith(name.rstrip("/") + "/") for file in verified):
            raise ValueError("Runtime directory is not in the manifest")
        return path
    hf_home = directory("codecCachePath")
    os.environ["HF_HOME"] = str(hf_home)
    os.environ["HF_HUB_CACHE"] = str(hf_home / "hub")
    os.environ["HF_MODULES_CACHE"] = str(folder.parent / "runtime" / manifest["modelVersion"] / "modules")
    if runtime.get("engine") == V2_ENGINE:
        name = runtime.get("voicesPath", "")
        if name not in verified or not (folder / name).resolve().is_relative_to(folder.resolve()):
            raise ValueError("Voice table is not in the manifest")
        result = VieNeuV2Adapter(directory("backbonePath"), folder / name, manifest["modelVersion"], sdk_path,
                                 runtime.get("batchSize", 8))
        result.model_id = manifest["modelId"]
        return result
    result = VieNeuAdapter(directory("backbonePath"), directory("adapterPath"), manifest["modelVersion"], runtime.get("presetVoice"), sdk_path)
    result.model_id = manifest["modelId"]
    result.voice_id = runtime.get("voiceId", "learnable_vi")
    return result


class SmokeAdapter:
    model_id, model_version, capabilities = "smoke", "smoke-v1", {"smoke": True}
    def synthesize(self, text, voice, speed, output):
        if not text.strip() or speed != 1:
            raise ValueError("Invalid smoke request")
        with wave.open(str(output), "wb") as target:
            target.setnchannels(1)
            target.setsampwidth(2)
            target.setframerate(8000)
            target.writeframes(b"\0" * 16000)
