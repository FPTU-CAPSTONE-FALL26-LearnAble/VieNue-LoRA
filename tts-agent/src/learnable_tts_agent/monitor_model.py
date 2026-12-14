"""Display logic for the monitor window. No Qt imports, so it is unit-testable."""
from datetime import datetime, timezone

STATE_LABELS = {
    "STARTING": ("Starting", "info"),
    "PAIRING_REQUIRED": ("Pairing required", "warning"),
    "MODEL_SETUP_REQUIRED": ("Model setup required", "warning"),
    "IDLE": ("Ready · waiting for jobs", "success"),
    "CLAIMING": ("Ready · checking for jobs", "success"),
    "LOADING_MODEL": ("Loading model", "info"),
    "GENERATING": ("Generating audio", "info"),
    "UPLOADING": ("Uploading audio", "info"),
    "COMPLETING": ("Completing", "info"),
    "PAUSING": ("Pausing", "warning"),
    "PAUSED": ("Paused", "warning"),
    "OFFLINE": ("Server unreachable", "warning"),
    "ERROR": ("Error", "destructive"),
    "UPDATING": ("Installing package", "info"),
}
CODE_LABELS = {
    "VERIFYING_MODEL": "verifying model checksums",
    "CHECKING_GPU": "checking the GPU",
    "AUTH_EXPIRED": "server rejected the token (revoked, password changed or expired)",
    "CREDENTIAL_EXPIRED": "device token expired (8-hour limit)",
    "DEVICE_UNPAIRED": "no device token",
    "NETWORK_UNAVAILABLE": "cannot reach the server",
    "SERVER_ERROR": "server error or restarting",
    "REQUEST_REJECTED": "server rejected the request",
    "MODEL_MISSING": "model or runtime not found",
    "MODEL_INVALID": "model failed checksum verification",
    "MODEL_VERSION_MISMATCH": "model version does not match the job",
    "GPU_UNAVAILABLE": "NVIDIA GPU unavailable",
    "GPU_OUT_OF_MEMORY": "GPU out of memory",
    "GPU_CHECK_FAILED": "GPU check failed",
    "INFERENCE_FAILED": "audio generation failed",
    "INVALID_WAV": "generated audio is invalid",
    "LEASE_EXPIRED": "job lease expired or was revoked",
}
JOB_TYPES = {"MaterialSlide": "Material page", "Question": "Question", "QuestionOption": "Answer option",
             "ExamPaperScenario": "Exam scenario", "ExamScenario": "Exam scenario"}
LANGUAGES = {"vi": "Vietnamese", "en": "English"}
PHASES = [("LOADING_MODEL", "Load model"), ("GENERATING", "Generate"), ("UPLOADING", "Upload"), ("COMPLETING", "Complete")]
STAGE_LABELS = {
    "startup": "startup", "verify": "model check", "doctor": "GPU check", "heartbeat": "heartbeat",
    "claim": "claim job", "queue": "read queue", "lease": "renew lease", "generate": "generate audio",
    "upload-url": "get upload link", "upload": "upload audio", "complete": "complete job",
}
QUEUE_STATUS = {"PENDING": "Pending", "PROCESSING": "Processing", "UPLOADING": "Uploading"}
QUEUE_KINDS = {"page": "Material page", "question": "Question", "scenario": "Exam scenario"}


def code_text(code):
    if code.startswith("HTTP_") and code[5:].isdigit():
        return f"server returned HTTP {code[5:]}"
    return CODE_LABELS.get(code, code)


def clock(seconds):
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60:02d}:{rest % 60:02d}"


def ago(then, now):
    if then is None:
        return "never"
    seconds = max(0, int(now - then))
    if seconds < 60:
        return f"{seconds} s ago"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    return f"{seconds // 3600} h ago"


def state_text(state, code):
    label, tone = STATE_LABELS.get(state, (state or "Starting", "info"))
    detail = code_text(code) if code else ""
    if state == "STARTING" and not code:
        detail = ""
    if state == "PAUSED" and code:
        detail = "paused after an error: " + detail + ". Fix it, then choose Pause / Resume in the tray menu."
    return label, detail, tone


def expiry_text(expires, now=None):
    """Returns (text, tone) for the device token's expiry, shown in local time."""
    if not expires:
        return "Device not paired", "warning"
    try:
        moment = datetime.fromisoformat(expires.replace("Z", "+00:00"))
    except ValueError:
        return "Cannot read the token expiry", "warning"
    if moment.tzinfo is None:
        return "Cannot read the token expiry", "warning"
    now = now or datetime.now(timezone.utc)
    left = (moment - now).total_seconds()
    local = moment.astimezone().strftime("%H:%M %d/%m")
    if left <= 0:
        return f"Expired at {local}. Register the device again on the web, then Pair Device.", "destructive"
    hours, minutes = divmod(int(left // 60), 60)
    remain = f"{hours} h {minutes} min" if hours else f"{minutes} min"
    return f"Expires at {local} ({remain} left)", "warning" if left <= 1800 else "muted"


def problem_text(problem, now):
    if not problem:
        return "None"
    parts = [STAGE_LABELS.get(problem.get("stage"), problem.get("stage") or "")]
    if problem.get("httpStatus"):
        parts.append(f"HTTP {problem['httpStatus']}")
    elif problem.get("errorType"):
        parts.append(problem["errorType"])
    return " · ".join(p for p in parts if p) + f" · {ago(problem.get('at'), now)}"


def job_view(job, now):
    """Text for the running job card, or None when idle."""
    if not job:
        return None
    phase = job.get("phase", "LOADING_MODEL")
    index = next((i for i, (key, _) in enumerate(PHASES) if key == phase), 0)
    done, total = job.get("done"), job.get("total")
    if phase == "LOADING_MODEL":
        bar, step = None, "Loading the selected model on this computer."
    elif phase == "GENERATING" and total:
        bar, step = (done, total), f"Chunk {done}/{total} (up to 256 characters each, generated in batches)"
    elif phase == "GENERATING":
        bar, step = None, "Generating audio…"
    else:
        bar, step = (1, 1), dict(PHASES)[phase] + "…"
    meta = [JOB_TYPES.get(job.get("jobType"), job.get("jobType") or "Job")]
    meta.append(f"{job.get('chars', 0):,} characters")
    return {"title": " · ".join(meta), "jobId": job.get("jobId", ""), "phaseIndex": index, "bar": bar, "step": step,
            "elapsed": clock(now - job.get("startedAt", now)),
            "phaseElapsed": clock(now - job.get("phaseStartedAt", now)),
            "model": "Model: " + (job.get("modelId") or "Not provided") + " @ " + (job.get("modelVersion") or "Not provided") +
                     " · Voice: " + (job.get("voiceId") or "Not provided")}


def history_rows(history):
    rows = []
    for item in history:
        finished = datetime.fromtimestamp(item["finishedAt"]).strftime("%H:%M:%S")
        result = "Done" if item["ok"] else "Error: " + code_text(item["code"])
        audio = f"{item['audioSeconds']:.1f} s" if isinstance(item.get("audioSeconds"), (int, float)) else ""
        rows.append({"cells": [finished, JOB_TYPES.get(item["jobType"], item["jobType"]),
                               f"{item['chars']:,}", result, audio, clock(item["durationSeconds"])],
                     "ok": item["ok"], "jobId": item["jobId"]})
    return rows


def queue_view(queue):
    """Summary line, tone and table rows for the server queue card."""
    if queue is None:
        return "Queue not read yet. The agent reads it every 30 seconds while idle.", "muted", []
    if queue.get("status") == "unsupported":
        return ("The server does not support the queue view yet (backend update needed). "
                "Jobs are still claimed normally."), "muted", []
    if queue.get("status") != "ok":
        status = queue.get("httpStatus")
        return "Cannot read the queue" + (f" (HTTP {status})" if status else "") + ". Will retry.", "warning", []
    data = queue.get("data") or {}
    items = [i for i in data.get("items", []) if isinstance(i, dict)]
    rows = [[QUEUE_KINDS.get(i.get("kind"), i.get("kind", "")), QUEUE_STATUS.get(i.get("status"), i.get("status", "")),
             str(i.get("modelVersion") or ""), str(i.get("count", 0)), str(i.get("claimable", 0))] for i in items]
    pending = sum(int(i.get("count", 0)) for i in items if i.get("status") == "PENDING")
    claimable = int(data.get("claimable", sum(int(i.get("claimable", 0)) for i in items)))
    device, server = data.get("deviceModelVersion"), data.get("serverModelVersion")
    if not pending:
        return "No pending jobs for this account.", "success", rows
    if claimable:
        return f"{pending} pending job(s); this device can claim {claimable}.", "success", rows
    reason = ""
    if device and server and device != server:
        reason = f" The server queues jobs for {server}; this device runs {device}."
    return (f"{pending} pending job(s), but this device cannot claim any.{reason} "
            "Check the model version or regenerate the audio."), "destructive", rows
