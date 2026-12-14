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
    stage = "lease"
    audio_seconds = None
    started = time.monotonic()
    diagnostics = {"job_id": job_id, "jobType": job.get("jobType"), "paperId": job.get("paperId")}
    log.info("job started", extra={**diagnostics, "event": "JOB_STARTED", "stage": stage})
    control.monitor.job_started(job)
    try:
        if job["modelId"] != adapter.model_id or job["modelVersion"] != adapter.model_version:
            raise AgentError("MODEL_VERSION_MISMATCH")
        lease = Lease(api, job, stop)
        lease.thread.start()
        lease.renew()
        if journal:
            journal.record(job_id, "LOADING_MODEL")
        stage = "generate"
        with tempfile.TemporaryDirectory(prefix="tts-", dir=journal.root if journal else None) as folder:
            output = Path(folder) / "audio.wav"
            control.state("GENERATING" if getattr(adapter, "is_warm", False) is True else "LOADING_MODEL")
            if hasattr(adapter, "synthesize_job"):
                adapter.synthesize_job(job, output, lease.cancelled, control.state, progress=control.monitor.progress)
            else:
                control.state("GENERATING")
                extra = {"language": job.get("language")} if getattr(adapter, "accepts_language", False) is True else {}
                if getattr(adapter, "reports_progress", False) is True:
                    extra["progress"] = control.monitor.progress
                adapter.synthesize(job["textSnapshot"], job["voiceId"], job["speed"], output, **extra)
            audio_seconds = validate(output)
            wav_bytes = output.stat().st_size
            lease.check()
            control.state("UPLOADING")
            if journal:
                journal.record(job_id, "UPLOADING")
            stage = "upload-url"
            link = api.post(prefix + "/upload-url", body)
            lease.check()
            stage = "upload"
            upload(link["url"], output, lease.cancelled)
            lease.check()
            # Avoid a renewal racing successful completion and getting 409.
            lease.close()
            stage = "lease"
            lease.renew()
            finalizing = True
            stage = "complete"
            control.state("COMPLETING")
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
        log.info("job complete", extra={**diagnostics, "event": "JOB_COMPLETE", "stage": stage,
            "durationSeconds": time.monotonic() - started, "wavBytes": wav_bytes, "audioSeconds": audio_seconds})
        completed = True
        control.monitor.job_finished(True, audio_seconds=audio_seconds)
        return True
    except Exception as error:
        status = http_failure(error)
        code = (error.code if isinstance(error, AgentError) else
                "LEASE_EXPIRED" if status == 409 else "INFERENCE_FAILED" if stage == "generate" and status is None else
                f"HTTP_{status}" if status else "NETWORK_UNAVAILABLE" if isinstance(error, httpx.TransportError) else "INFERENCE_FAILED")
        log.warning("job failed", extra={**diagnostics, "event": "JOB_FAILED", "stage": stage, "code": code,
                                         "httpStatus": status, "errorType": type(error).__name__})
        control.monitor.problem(stage, status, type(error).__name__)
        control.monitor.job_finished(False, code)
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


LOCAL_FAILURES = frozenset({"MODEL_VERSION_MISMATCH", "MODEL_MISSING", "GPU_UNAVAILABLE", "GPU_OUT_OF_MEMORY",
                            "INVALID_WAV", "INFERENCE_FAILED"})


def pauses_queue(code):
    """Local runtime failures and server HTTP errors pause; a 409 (LEASE_EXPIRED) or a network
    blip does not, because the next heartbeat already backs off while the network is down."""
    return code in LOCAL_FAILURES or (code.startswith("HTTP_") and code != "HTTP_409")


QUEUE_INTERVAL = 30
QUEUE_UNSUPPORTED_INTERVAL = 600


def poll_queue(api, monitor, last, now=None):
    """Refresh the server queue summary at a low cadence. Returns the time of this attempt or `last`."""
    now = time.monotonic() if now is None else now
    if not hasattr(api, "get"):
        return last
    previous = monitor.snapshot()["queue"]
    interval = QUEUE_UNSUPPORTED_INTERVAL if previous and previous.get("status") == "unsupported" else QUEUE_INTERVAL
    if last is not None and now - last < interval:
        return last
    try:
        data = api.get("tts-agents/queue")
        monitor.set_queue({"status": "ok", "data": data if isinstance(data, dict) else {}})
    except Exception as error:
        status = http_failure(error)
        # The queue is only read right after a heartbeat and claim succeeded with the same token, so a
        # 401/403 here means the route is missing: LearnAble answers unknown routes with 401, not 404.
        monitor.set_queue({"status": "unsupported" if status in (401, 403, 404, 405) else "error", "httpStatus": status})
    return now


def _run(api, adapter, stop, control=None, journal=None):
    control = control or Control()
    delay = 2
    if journal:
        journal.recover()
    while not stop.is_set():
        if control.paused.is_set():
            control.state("PAUSED", control.pause_reason)
            stop.wait(.25)
            continue
        stage = "heartbeat"
        try:
            api.post("tts-agents/heartbeat", {"modelVersion": adapter.model_version, "capabilities": json.dumps(adapter.capabilities)})
            control.monitor.contact()
            stage = "claim"
            control.state("CLAIMING")
            job = api.post("tts-agents/jobs/claim")
            if job:
                control.active.set()
                try:
                    success = process(api, job, adapter, stop, control, journal)
                    if not success and pauses_queue(control.last_error):
                        # Do not drain the queue on a broken local runtime, or burn GPU minutes on
                        # jobs the server cannot accept (for example an upload that keeps failing).
                        control.pause_reason = control.last_error
                        control.paused.set()
                finally:
                    control.active.clear()
            else:
                control.state("IDLE")
                stop.wait(5)
            delay = 2
        except Exception as error:
            status = http_failure(error)
            control.monitor.problem(stage, status, type(error).__name__)
            if status in (401, 403):
                log.warning("authentication required", extra={"event": "AUTH_REQUIRED", "stage": stage, "httpStatus": status})
                control.state("PAIRING_REQUIRED", "AUTH_EXPIRED")
                return
            if status:
                # The server answered: not a network outage. 5xx is usually a restart or deploy.
                code = "SERVER_ERROR" if status >= 500 else "REQUEST_REJECTED"
                log.warning("request failed", extra={"event": "REQUEST_FAILED", "stage": stage, "httpStatus": status})
            else:
                code = "NETWORK_UNAVAILABLE"
                log.warning("connection failed", extra={"event": "CONNECTION_FAILED", "stage": stage,
                                                        "errorType": type(error).__name__})
            control.state("OFFLINE", code)
            stop.wait(delay + random.random())
            delay = min(delay * 2, 60)
