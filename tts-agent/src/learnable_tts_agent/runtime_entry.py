"""Separate executable entry point: no backend credentials, no inbound listener."""
import contextlib
import json
import logging
import os
from pathlib import Path
import sys


def write_stage(path, text):
    """Atomic, best-effort stage report for the controller. A sharing violation on Windows
    (the controller reading at the same instant) must never fail inference."""
    try:
        pending = path.with_suffix(".stage-tmp")
        pending.write_text(text, encoding="ascii")
        os.replace(pending, path)
    except OSError:
        pass


def main():
    # Suppress SDK/native chatter before loading the model: it can contain text.
    logging.disable(logging.CRITICAL)
    if "--doctor" in sys.argv:
        with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            from learnable_tts_agent.inference.vieneu_adapter import cuda_info
            try:
                result = cuda_info()
            except Exception:
                return 20
        print(json.dumps(result))
        return 0
    incoming = sys.stdin.buffer
    with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        adapter = None
        try:
            from learnable_tts_agent.model_manager import verify, digest
            from learnable_tts_agent.inference.vieneu_adapter import from_package, cuda_info, VieNeuAdapter
            from learnable_tts_agent.audio_validation import validate
            identity = None
            while raw := incoming.readline(512 * 1024 + 1):
                if len(raw) > 512 * 1024 or not raw.endswith(b"\n"):
                    return 25
                request = json.loads(raw)
                current = (request["modelDir"], request["modelId"], request["modelVersion"],
                           json.dumps(request.get("localSetup"), sort_keys=True))
                if adapter is not None and current != identity:
                    return 22  # A controller restart is required to switch model packages.
                if adapter is None:
                    folder = Path(request["modelDir"])
                    try:
                        cuda_info()
                    except Exception:
                        return 20
                    if request.get("localSetup"):
                        setup = request["localSetup"]
                        if digest(folder / "adapter_model.safetensors") != setup["sha256"].lower():
                            return 22
                        adapter = VieNeuAdapter("pnnbao-ump/VieNeu-TTS-0.3B", folder, request["modelVersion"],
                            setup.get("presetVoice"), setup.get("sdkPath"))
                        if request["modelId"] != adapter.model_id:
                            return 22
                    else:
                        manifest = verify(folder)
                        if manifest["modelId"] != request["modelId"] or manifest["modelVersion"] != request["modelVersion"]:
                            return 22
                        adapter = from_package(folder, manifest)
                    identity = current
                stage_path = Path(request["stagePath"])
                write_stage(stage_path, "GENERATING")
                # Only adapters that route voices by language take it; the V9 adapter keeps its signature.
                extra = {"language": request.get("language")} if getattr(adapter, "accepts_language", False) is True else {}
                if getattr(adapter, "reports_progress", False) is True:
                    extra["progress"] = lambda done, total, target=stage_path: write_stage(target, f"GENERATING {done}/{total}")
                adapter.synthesize(request["text"], request["voice"], request["speed"], Path(request["output"]), **extra)
                try:
                    validate(Path(request["output"]))
                except (ValueError, EOFError):
                    return 24
                result = Path(request["resultPath"])
                pending = result.with_suffix(".pending")
                pending.write_text('{"code":0}', encoding="ascii")
                pending.replace(result)
            return 0
        except FileNotFoundError:
            return 23
        except Exception as error:
            # Compare types, never copy a potentially sensitive error message.
            return 21 if type(error).__name__ == "OutOfMemoryError" else 25
        finally:
            if adapter is not None:
                adapter.close()


if __name__ == "__main__":
    raise SystemExit(main())
