"""Run the actual agent adapter against an existing local Kaggle checkpoint, offline."""
import argparse
import json
import logging
import os
from pathlib import Path
import sys
import time

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from learnable_tts_agent.inference.vieneu_adapter import VieNeuAdapter
from learnable_tts_agent.audio_validation import validate
from learnable_tts_agent.model_manager import digest

parser = argparse.ArgumentParser()
parser.add_argument("--sdk-path", type=Path, required=True)
parser.add_argument("--adapter-dir", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
logging.basicConfig(level=logging.WARNING)
import torch
torch.cuda.reset_peak_memory_stats()
started = time.monotonic()
adapter = VieNeuAdapter("pnnbao-ump/VieNeu-TTS-0.3B", args.adapter_dir, "ngoc-huyen-kaggle-20261108", "ngoc_huyen", args.sdk_path)
try:
    args.output.parent.mkdir(parents=True, exist_ok=True)
    adapter.synthesize("Xin chào. Đây là bài kiểm tra âm thanh LearnAble.", "learnable_vi", 1, args.output)
    print(json.dumps({"durationSeconds":validate(args.output), "elapsedSeconds":round(time.monotonic()-started,2),
        "peakAllocatedBytes":torch.cuda.max_memory_allocated(), "gpu":torch.cuda.get_device_name(0),
        "adapterSha256":digest(args.adapter_dir/"adapter_model.safetensors")},ensure_ascii=False))
finally:
    adapter.close()
