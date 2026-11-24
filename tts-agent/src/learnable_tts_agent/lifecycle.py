import json
import logging
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
import threading
from .config import atomic_json


STATES = frozenset("STARTING PAIRING_REQUIRED MODEL_SETUP_REQUIRED IDLE CLAIMING LOADING_MODEL GENERATING "
                   "UPLOADING PAUSING PAUSED OFFLINE ERROR UPDATING".split())


class Control:
    def __init__(self, listener=lambda state, code: None):
        self.stop = threading.Event()
        self.paused = threading.Event()
        self.active = threading.Event()
        self.listener = listener
        self.last_error = ""

    def state(self, state, code=""):
        if state not in STATES:
            raise ValueError("Invalid lifecycle state")
        if code:
            self.last_error = code
        self.listener(state, code)

    def pause(self):
        self.paused.set()
        self.state("PAUSING" if self.active.is_set() else "PAUSED")

    def resume(self):
        self.paused.clear()
        self.state("IDLE")


class Journal:
    """Diagnostic stages only. A local WAV is never proof of backend completion."""
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def record(self, job_id, stage):
        from uuid import UUID
        UUID(job_id)
        atomic_json(self.root / (job_id + ".json"), {"jobId": job_id, "stage": stage})

    def recover(self):
        # Never resume an old lease or upload old audio. Backend owns retry/reclaim.
        for path in self.root.glob("*.json"):
            path.unlink()
        for path in self.root.glob("*.wav"):
            path.unlink()
        for path in self.root.glob("*.stage"):
            path.unlink()
        import shutil
        for path in self.root.glob("tts-*"):
            if path.is_dir() and not path.is_symlink() and path.resolve().parent == self.root.resolve():
                shutil.rmtree(path)


class SafeFormatter(logging.Formatter):
    def format(self, record):
        # Do not serialize exception/third-party strings, URLs, arbitrary text or args.
        payload = {"time": self.formatTime(record), "level": record.levelname}
        event = getattr(record, "event", "AGENT_EVENT")
        payload["event"] = event if event in {"JOB_COMPLETE", "JOB_FAILED", "CONNECTION_FAILED", "RECOVERY", "AUTH_REQUIRED"} else "AGENT_EVENT"
        job_id = getattr(record, "job_id", "")
        from uuid import UUID
        try:
            payload["jobId"] = str(UUID(job_id))
        except (ValueError, TypeError, AttributeError):
            pass
        for name in ("durationSeconds", "wavBytes", "audioSeconds"):
            value = getattr(record, name, None)
            if isinstance(value, (int, float)) and 0 <= value < 10**12:
                payload[name] = round(value, 3)
        return json.dumps(payload)


def setup_logging(root):
    directory = Path(root) / "logs"
    directory.mkdir(parents=True, exist_ok=True)
    handler = TimedRotatingFileHandler(directory / "agent.log", when="midnight", backupCount=14, encoding="utf-8")
    handler.setFormatter(SafeFormatter())
    logger = logging.getLogger("learnable_tts_agent")
    for previous in logger.handlers:
        previous.close()
    logger.handlers[:] = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)


def close_logging():
    logger = logging.getLogger("learnable_tts_agent")
    for handler in logger.handlers:
        handler.close()
    logger.handlers.clear()
