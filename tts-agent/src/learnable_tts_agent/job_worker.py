"""Sequential device protocol. Lease renewal runs independently of model execution."""
import json
import logging
from pathlib import Path
import random
import tempfile
import threading
import time
from uuid import UUID
import httpx
from .audio_validation import validate
from .config import https_url
from .credentials import timestamp
from .errors import AgentError, http_failure
from .lifecycle import Control

log = logging.getLogger(__name__)


def upload(url, path, cancelled=lambda: False):
    # Isolated client: never forward the backend Authorization header to S3.
    def chunks():
        with path.open("rb") as stream:
            while block := stream.read(64 * 1024):
                if cancelled():
                    raise AgentError("LEASE_EXPIRED")
                yield block
    with httpx.Client(timeout=30, follow_redirects=False) as client:
        response = client.put(https_url(url), content=chunks(), headers={
            "Content-Type": "audio/wav", "Content-Length": str(path.stat().st_size)})
        response.raise_for_status()


class Lease:
    def __init__(self, api, job, stop):
        from datetime import datetime, timezone
        self.api, self.stop = api, stop
        self.prefix = f"tts-jobs/{job['jobId']}"
        self.body = {"leaseToken": job["leaseToken"]}
        self.done, self.lost = threading.Event(), threading.Event()
        self.seconds = (api.remaining(job["leaseExpiresAt"]) if hasattr(api, "remaining") else
                        (timestamp(job["leaseExpiresAt"]) - datetime.now(timezone.utc)).total_seconds())
        if not 5 < self.seconds <= 905:
            raise AgentError("LEASE_EXPIRED")
        self.deadline = time.monotonic() + self.seconds - 2
        self.thread = threading.Thread(target=self._run, daemon=True, name="lease-renewal")

    def cancelled(self):
        return self.stop.is_set() or self.lost.is_set() or time.monotonic() >= self.deadline

    def check(self):
        if self.cancelled():
            raise AgentError("LEASE_EXPIRED")

    def renew(self):
        self.check()
        result = self.api.post(self.prefix + "/heartbeat", self.body)
        # Older servers return null: conservatively reuse the initially granted
        # lifetime, never an assumed 180-second constant.
        seconds = self.api.remaining(result["leaseExpiresAt"]) if result and hasattr(self.api, "remaining") else self.seconds
        self.deadline = time.monotonic() + min(seconds, 900) - 2
        self.check()

    def _run(self):
        while not self.done.wait(min(15, self.seconds / 3) * random.uniform(.8, 1)):
            try:
                self.renew()
            except Exception:
                self.lost.set()
                return

    def close(self):
        self.done.set()
        self.thread.join(timeout=45)


def process(api, job, adapter, stop, control=None, journal=None):
    control = control or Control()
    job_id = str(UUID(job["jobId"]))
    prefix, body = f"tts-jobs/{job_id}", {"leaseToken": job["leaseToken"]}
    lease = None
    finalizing = False
    completed = False
    started = time.monotonic()
    try:
        if job["modelId"] != adapter.model_id or job["modelVersion"] != adapter.model_version:
            raise AgentError("MODEL_VERSION_MISMATCH")
        lease = Lease(api, job, stop)
        lease.thread.start()
        lease.renew()
        if journal:
            journal.record(job_id, "LOADING_MODEL")
        with tempfile.TemporaryDirectory(prefix="tts-", dir=journal.root if journal else None) as folder:
            output = Path(folder) / "audio.wav"
            control.state("GENERATING" if getattr(adapter, "is_warm", False) is True else "LOADING_MODEL")
            if hasattr(adapter, "synthesize_job"):
                adapter.synthesize_job(job, output, lease.cancelled, control.state)
            else:
                control.state("GENERATING")
                extra = {"language": job.get("language")} if getattr(adapter, "accepts_language", False) is True else {}
                adapter.synthesize(job["textSnapshot"], job["voiceId"], job["speed"], output, **extra)
            audio_seconds = validate(output)
            wav_bytes = output.stat().st_size
            lease.check()
            control.state("UPLOADING")
            if journal:
                journal.record(job_id, "UPLOADING")
            link = api.post(prefix + "/upload-url", body)
            lease.check()
            upload(link["url"], output, lease.cancelled)
            lease.check()
            # Avoid a renewal racing successful completion and getting 409.
            lease.close()
            lease.renew()
            finalizing = True
            if journal:
                journal.record(job_id, "COMPLETING")
            for attempt in range(3):
                lease.check()
                try:
                    api.post(prefix + "/complete", body)
                    break
                except Exception as error:
                    if http_failure(error) in (400, 401, 403, 404, 409, 422) or attempt == 2:
                        raise
                    if stop.wait(2 ** attempt):
                        raise AgentError("LEASE_EXPIRED") from None
        if journal:
            journal.record(job_id, "COMPLETED")
        log.info("job complete", extra={"event": "JOB_COMPLETE", "job_id": job_id,
            "durationSeconds": time.monotonic() - started, "wavBytes": wav_bytes, "audioSeconds": audio_seconds})
        completed = True
        return True
    except Exception as error:
        code = error.code if isinstance(error, AgentError) else "INFERENCE_FAILED"
        log.warning("job failed", extra={"event": "JOB_FAILED", "job_id": job_id})
        if journal:
            journal.record(job_id, "COMPLETION_UNKNOWN" if finalizing else "ABANDONED")
        # Completion may already have committed. Backend lease/idempotency owns
        # recovery; an uncertain complete must not be followed by a fail mutation.
        if not finalizing and (lease is None or not lease.cancelled()) and http_failure(error) not in (401, 403, 404, 409):
            try:
                retryable = error.retryable if isinstance(error, AgentError) else isinstance(error, (OSError, httpx.TransportError))
                api.post(prefix + "/fail", {**body, "retryable": retryable})
            except Exception:
                pass
        control.state("ERROR", code)
        return False
    finally:
        if lease and lease.thread.ident is not None:
            lease.close()
        if not completed and hasattr(adapter, "close"):
            adapter.close()


def run(api, adapter, stop, control=None, journal=None):
    try:
        return _run(api, adapter, stop, control, journal)
    finally:
        if hasattr(adapter, "close"):
            adapter.close()


def _run(api, adapter, stop, control=None, journal=None):
    control = control or Control()
    delay = 2
    if journal:
        journal.recover()
    while not stop.is_set():
        if control.paused.is_set():
            control.state("PAUSED")
            stop.wait(.25)
            continue
        try:
            api.post("tts-agents/heartbeat", {"modelVersion": adapter.model_version, "capabilities": json.dumps(adapter.capabilities)})
            control.state("CLAIMING")
            job = api.post("tts-agents/jobs/claim")
            if job:
                control.active.set()
                try:
                    success = process(api, job, adapter, stop, control, journal)
                    if not success and control.last_error in {
                            "MODEL_VERSION_MISMATCH", "MODEL_MISSING", "GPU_UNAVAILABLE", "GPU_OUT_OF_MEMORY", "INVALID_WAV", "INFERENCE_FAILED"}:
                        control.paused.set()  # Do not drain the queue on a broken local runtime.
                finally:
                    control.active.clear()
            else:
                control.state("IDLE")
                stop.wait(5)
            delay = 2
        except Exception as error:
            if http_failure(error) in (401, 403):
                log.warning("authentication required", extra={"event": "AUTH_REQUIRED"})
                control.state("PAIRING_REQUIRED", "AUTH_EXPIRED")
                return
            control.state("OFFLINE", "NETWORK_UNAVAILABLE")
            log.warning("connection failed", extra={"event": "CONNECTION_FAILED"})
            stop.wait(delay + random.random())
            delay = min(delay * 2, 60)
