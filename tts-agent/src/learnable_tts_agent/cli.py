import argparse
import getpass
import json
import logging
import os
from pathlib import Path
import signal
import threading
import sys
from .api_client import ApiClient
from .config import api_url, cache_root, read_settings
from .model_manager import download, verify, digest
from .inference.vieneu_adapter import VieNeuAdapter, SmokeAdapter, from_package, cuda_info
from .job_worker import run
from .credentials import Credentials
from .lifecycle import Journal, setup_logging
from .runtime_process import RuntimeAdapter


def main():
    parser = argparse.ArgumentParser(description="LearnAble outbound-only TTS agent")
    parser.add_argument("--sdk-path", type=Path, default=os.environ.get("LEARNABLE_VIENEU_PATH"))
    commands = parser.add_subparsers(dest="command", required=True)
    pair = commands.add_parser("pair")
    pair.add_argument("--agent-id", required=True)
    pair.add_argument("--expires-at", required=True)
    pair.add_argument("--model-version", default="ngoc-huyen-kaggle-20261108")
    model = commands.add_parser("download-model")
    model.add_argument("--manifest-url", required=True)
    model.add_argument("--manifest-sha256", required=True)
    commands.add_parser("doctor")
    worker = commands.add_parser("run")
    worker.add_argument("--model-dir", type=Path)
    worker.add_argument("--adapter-dir", type=Path)
    worker.add_argument("--adapter-sha256")
    worker.add_argument("--model-version", default="ngoc-huyen-kaggle-20261108")
    worker.add_argument("--preset-voice")
    worker.add_argument("--smoke", action="store_true")
    worker.add_argument("--runtime-exe", type=Path)
    commands.add_parser("desktop")
    commands.add_parser("unpair")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        if args.command == "desktop":
            from .desktop import main as desktop_main
            raise SystemExit(desktop_main())
        elif args.command == "doctor":
            print(json.dumps(cuda_info(), indent=2))
        elif args.command == "download-model":
            print(download(args.manifest_url, args.manifest_sha256, cache_root()))
        elif args.command == "pair":
            url = api_url(read_settings())
            registration = {"token": getpass.getpass("Device token returned by web registration: ").strip(),
                            "agentId": args.agent_id, "expiresAt": args.expires_at}
            api = ApiClient(url, registration["token"])
            try:
                api.post("tts-agents/heartbeat", {"modelVersion": args.model_version, "capabilities": "{}"})
                Credentials().save(url, registration)
                print("Paired. Credentials expire after eight hours; revoke unused devices on the web dashboard.")
            finally:
                api.close()
                registration.clear()
        elif args.command == "unpair":
            url = api_url(read_settings())
            vault = Credentials()
            credential = vault.load(url)
            if credential:
                api = ApiClient(url, credential["token"])
                try:
                    api.delete("tts-agents/current")
                finally:
                    api.close()
                    vault.clear(url)
        else:
            command = [str(args.runtime_exe)] if args.runtime_exe else [sys.executable,
                str(Path(__file__).resolve().parents[2] / "scripts" / "runtime_launcher.py")]
            if args.smoke:
                adapter = SmokeAdapter()
                logging.warning("SMOKE MODE: silent protocol-test audio only")
            elif args.model_dir:
                adapter = RuntimeAdapter(args.model_dir, command, verify(args.model_dir))
            elif args.adapter_dir and args.adapter_sha256:
                if digest(args.adapter_dir / "adapter_model.safetensors") != args.adapter_sha256.lower():
                    raise ValueError("Local Kaggle adapter checksum mismatch")
                adapter = RuntimeAdapter(args.adapter_dir, command,
                    {"modelId": "vieneu-learnable", "modelVersion": args.model_version},
                    {"sha256": args.adapter_sha256, "presetVoice": args.preset_voice,
                     "sdkPath": str(Path(args.sdk_path).resolve()) if args.sdk_path else None})
            else:
                parser.error("Provide --model-dir, or --adapter-dir with --adapter-sha256 for the existing local Kaggle environment")
            try:
                url = api_url(read_settings())
                credential = Credentials().load(url)
                if not credential:
                    raise RuntimeError("Pair this device first")
                api = ApiClient(url, credential["token"])
                stop = threading.Event()
                signal.signal(signal.SIGINT, lambda *_: stop.set())
                signal.signal(signal.SIGTERM, lambda *_: stop.set())
                try:
                    from .config import data_root
                    setup_logging(data_root())
                    run(api, adapter, stop, journal=Journal(data_root() / "jobs"))
                finally:
                    api.close()
            finally:
                if hasattr(adapter, "close"):
                    adapter.close()
    except Exception as error:
        # SDK/httpx exception messages can contain private text or signed URLs. Do not print them.
        parser.exit(1, f"Operation failed ({type(error).__name__}); check pairing, model files and runtime compatibility.\n")


if __name__ == "__main__":
    main()
