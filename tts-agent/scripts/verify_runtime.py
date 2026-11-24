"""Offline integration check of the runtime bridge and a verified local model."""
import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from learnable_tts_agent.audio_validation import validate
from learnable_tts_agent.model_manager import verify
from learnable_tts_agent.runtime_process import RuntimeAdapter, doctor


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", required=True, type=Path)
    parser.add_argument("--runtime-exe", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    command = [str(args.runtime_exe.resolve())] if args.runtime_exe else [sys.executable, str(Path(__file__).with_name("runtime_launcher.py").resolve())]
    manifest = verify(args.model_dir)
    info = doctor(command)
    adapter = RuntimeAdapter(args.model_dir, command, manifest)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    item = {"modelId": manifest["modelId"], "modelVersion": manifest["modelVersion"],
        "voiceId": manifest["runtime"].get("voiceId", "learnable_vi"), "speed": 1,
        "textSnapshot": "Xin chào. Đây là bài kiểm tra âm thanh LearnAble."}
    try:
        adapter.synthesize_job(item, args.output, lambda: False, lambda *_: None)
        print(json.dumps({**info, "durationSeconds": validate(args.output),
            "elapsedSeconds": round(time.monotonic() - started, 2), "modelVersion": manifest["modelVersion"]}))
    finally:
        adapter.close()


if __name__ == "__main__":
    main()
