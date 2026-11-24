"""Separate executable entry point: no backend credentials, no inbound listener."""
import contextlib
import json
import logging
import os
from pathlib import Path
import sys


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
    request = json.loads(sys.stdin.buffer.read(512 * 1024))
    with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        adapter = None
        try:
            from learnable_tts_agent.model_manager import verify, digest
            from learnable_tts_agent.inference.vieneu_adapter import from_package, cuda_info, VieNeuAdapter
            from learnable_tts_agent.audio_validation import validate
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
            Path(request["stagePath"]).write_text("GENERATING", encoding="ascii")
            adapter.synthesize(request["text"], request["voice"], request["speed"], Path(request["output"]))
            try:
                validate(Path(request["output"]))
            except (ValueError, EOFError):
                return 24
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
