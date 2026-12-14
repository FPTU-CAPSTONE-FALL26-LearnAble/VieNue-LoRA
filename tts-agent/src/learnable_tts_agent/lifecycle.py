from collections import deque
import json
import logging
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
import re
import threading
import time
from .config import atomic_json


STATES = frozenset("STARTING PAIRING_REQUIRED MODEL_SETUP_REQUIRED IDLE CLAIMING LOADING_MODEL GENERATING "
                   "UPLOADING COMPLETING PAUSING PAUSED OFFLINE ERROR UPDATING".split())


JOB_PHASES = ("LOADING_MODEL", "GENERATING", "UPLOADING", "COMPLETING")
STAGES = frozenset("startup verify doctor heartbeat claim queue lease generate upload-url upload complete".split())
LOG_EVENTS = frozenset({"JOB_STARTED", "JOB_COMPLETE", "JOB_FAILED", "CONNECTION_FAILED", "RECOVERY", "AUTH_REQUIRED",
                        "REQUEST_FAILED", "STARTUP_FAILED", "CREDENTIAL_EXPIRED"})


class Monitor:
    """Thread-safe snapshot the tray UI polls. Holds counts, phases and ids only, never text or tokens."""

    def __init__(self, history=30):
        self._lock = threading.Lock()
        self._job = None
        self._history = deque(maxlen=history)
        self._queue = None
        self._contact = None
        self._problem = None
        self._credential_expires = None

    def job_started(self, job, now=None):
        text = job.get("textSnapshot") or ""
        with self._lock:
            self._job = {"jobId": str(job.get("jobId", "")), "jobType": job.get("jobType") or "MaterialSlide",
                         "language": job.get("language") or "", "modelId": job.get("modelId") or "",
                         "modelVersion": job.get("modelVersion") or "", "voiceId": job.get("voiceId") or "",
                         "chars": len(text), "phase": "LOADING_MODEL",
                         "done": None, "total": None, "startedAt": now or time.time()}
            self._job["phaseStartedAt"] = self._job["startedAt"]

    def phase(self, phase):
        with self._lock:
            if self._job and phase in JOB_PHASES and self._job["phase"] != phase:
                self._job.update(phase=phase, phaseStartedAt=time.time())

    def progress(self, done, total):
        with self._lock:
            if self._job and isinstance(done, int) and isinstance(total, int) and 0 <= done <= total and total > 0:
                self._job.update(done=done, total=total)
                if self._job["phase"] == "LOADING_MODEL":
                    self._job.update(phase="GENERATING", phaseStartedAt=time.time())

    def job_finished(self, ok, code="", audio_seconds=None):
        with self._lock:
            if not self._job:
                return
            job, now = self._job, time.time()
            self._history.appendleft({"finishedAt": now, "jobId": job["jobId"], "jobType": job["jobType"],
                                      "language": job["language"], "chars": job["chars"], "ok": bool(ok),
                                      "code": "" if ok else (code or "INFERENCE_FAILED"),
                                      "audioSeconds": audio_seconds, "durationSeconds": now - job["startedAt"]})
            self._job = None

    def contact(self):
        with self._lock:
            self._contact = time.time()

    def problem(self, stage, http_status=None, error_type=None):
        with self._lock:
            self._problem = {"at": time.time(), "stage": stage, "httpStatus": http_status, "errorType": error_type}

    def set_queue(self, value):
        with self._lock:
            self._queue = dict(value, fetchedAt=time.time()) if value is not None else None

    def set_credential_expiry(self, value):
        with self._lock:
            self._credential_expires = value

    def snapshot(self):
        with self._lock:
            return {"job": dict(self._job) if self._job else None, "history": [dict(h) for h in self._history],
                    "queue": dict(self._queue) if self._queue else None, "contact": self._contact,
                    "problem": dict(self._problem) if self._problem else None,
                    "credentialExpires": self._credential_expires}


class Control:
    def __init__(self, listener=lambda state, code: None, monitor=None):
        self.stop = threading.Event()
        self.paused = threading.Event()
        self.active = threading.Event()
        self.listener = listener
        self.monitor = monitor or Monitor()
        self.last_error = ""
        self.pause_reason = ""

    def state(self, state, code=""):
        if state not in STATES:
            raise ValueError("Invalid lifecycle state")
        if code:
            self.last_error = code
        if state in JOB_PHASES:
            self.monitor.phase(state)
        self.listener(state, code)

    def pause(self):
        self.paused.set()
        self.state("PAUSING" if self.active.is_set() else "PAUSED")

    def resume(self):
        self.pause_reason = ""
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
        payload["event"] = event if event in LOG_EVENTS else "AGENT_EVENT"
        stage = getattr(record, "stage", None)
        if stage in STAGES:
            payload["stage"] = stage
        status = getattr(record, "httpStatus", None)
        if type(status) is int and 100 <= status <= 599:
            payload["httpStatus"] = status
        error_type = getattr(record, "errorType", None)
        if isinstance(error_type, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", error_type):
            payload["errorType"] = error_type
        code = getattr(record, "code", None)
        if isinstance(code, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", code):
            payload["code"] = code
        job_id = getattr(record, "job_id", "")
        from uuid import UUID
        try:
            payload["jobId"] = str(UUID(job_id))
        except (ValueError, TypeError, AttributeError):
            pass
        job_type = getattr(record, "jobType", None)
        if job_type in ("MaterialSlide", "Question", "QuestionOption", "ExamPaperScenario"):
            payload["jobType"] = job_type
        try:
            payload["paperId"] = str(UUID(getattr(record, "paperId", None)))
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
