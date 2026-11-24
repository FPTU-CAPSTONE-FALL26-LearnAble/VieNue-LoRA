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
