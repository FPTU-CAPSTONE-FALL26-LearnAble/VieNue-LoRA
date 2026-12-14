"""Controller-side runtime bridge; importing it never imports torch or the SDK."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from .errors import AgentError


def read_stage(path):
    """Parse the runtime's stage file: "GENERATING" or "GENERATING <done>/<total>".

    Returns (stage, done, total) or None. The runtime replaces the file atomically, but on Windows
    a read can still meet a sharing violation; that is a missed update, never a failed job."""
    try:
        text = path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        return None
    word, _, rest = text.partition(" ")
    if word != "GENERATING":
        return None
    done, _, total = rest.partition("/")
    if done.isdigit() and total.isdigit() and 0 <= int(done) <= int(total) and int(total) > 0:
        return word, int(done), int(total)
    return word, None, None


class RuntimeAdapter:
    def __init__(self, model_dir, command, manifest, local_setup=None):
        self.folder, self.command = Path(model_dir), list(command)
        if not self.command or not Path(self.command[0]).is_file():
            raise AgentError("MODEL_MISSING")
        self.model_id = manifest["modelId"]
        self.model_version = manifest["modelVersion"]
        self.capabilities = {"agentVersion": "0.3.4", "localGpu": True, "protocol": 1,
                             "jobTypes": ["ExamPaperScenario"]}
        self.process = None
        self.local_setup = local_setup
        self.job_object = None

    @property
    def is_warm(self):
        return self.process is not None and self.process.poll() is None

    def synthesize_job(self, job, output, cancelled, state, progress=None):
        stage_path = output.with_suffix(".stage")
        result_path = output.with_suffix(".result")
        result_path.unlink(missing_ok=True)
        stage_path.unlink(missing_ok=True)
        request = {"modelDir": str(self.folder.resolve()), "output": str(output.resolve()),
                   "stagePath": str(stage_path.resolve()), "resultPath": str(result_path.resolve()), "text": job["textSnapshot"],
                   "voice": job["voiceId"], "speed": job["speed"], "language": job.get("language"),
                   "modelId": job["modelId"], "modelVersion": job["modelVersion"]}
        if self.local_setup:
            request["localSetup"] = self.local_setup
        environment = os.environ.copy()
        # Child inference gets neither device tokens nor cloud/DB credentials.
        for name in list(environment):
            if name.upper().startswith(("AWS_", "DB_", "JWT_", "LEARNABLE_API_", "TTS_API_", "OPENAI_", "TTS__APIKEY")) or name.upper() in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN"):
                environment.pop(name)
        environment.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PYTHONUTF8="1")
        try:
            if self.process is None or self.process.poll() is not None:
                self.close()
                self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, env=environment, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if sys.platform == "win32":
                    from .windows import ProcessJob
                    self.job_object = ProcessJob(self.process)
            self.process.stdin.write(json.dumps(request, ensure_ascii=False).encode("utf-8") + b"\n")
            self.process.stdin.flush()
            started = time.monotonic()
            last = None
            while True:
                if cancelled():
                    raise AgentError("LEASE_EXPIRED")
                # Bound a hung CUDA driver even if backend keeps renewing.
                if time.monotonic() - started > 3600:
                    raise AgentError("INFERENCE_FAILED")
                if result_path.exists():
                    result = json.loads(result_path.read_text(encoding="ascii"))
                    if result != {"code": 0}:
                        raise AgentError("INFERENCE_FAILED")
                    return
                if self.process.poll() is not None:
                    codes = {20: "GPU_UNAVAILABLE", 21: "GPU_OUT_OF_MEMORY", 22: "MODEL_VERSION_MISMATCH", 23: "MODEL_MISSING", 24: "INVALID_WAV"}
                    raise AgentError(codes.get(self.process.returncode, "INFERENCE_FAILED"))
                current = read_stage(stage_path)
                if current and current != last:
                    if last is None:
                        state("GENERATING")
                    if progress and current[1] is not None:
                        progress(current[1], current[2])
                    last = current
                time.sleep(.1)
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=5)
            if self.process.stdin is not None:
                try:
                    self.process.stdin.close()
                except OSError:
                    pass
            self.process = None
        if self.job_object is not None:
            self.job_object.close()
            self.job_object = None


def doctor(command):
    result = subprocess.run([*command, "--doctor"], capture_output=True, timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise AgentError("GPU_UNAVAILABLE")
    raw = json.loads(result.stdout)
    return {name: raw[name] for name in ("gpu", "vramBytes", "torch", "cuda")}
