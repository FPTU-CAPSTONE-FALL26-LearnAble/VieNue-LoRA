"""Display logic for the monitor window. No Qt imports, so it is unit-testable."""
from datetime import datetime, timezone

STATE_LABELS = {
    "STARTING": ("Đang khởi động", "info"),
    "PAIRING_REQUIRED": ("Cần đăng ký thiết bị", "warning"),
    "MODEL_SETUP_REQUIRED": ("Cần chọn model", "warning"),
    "IDLE": ("Sẵn sàng · chờ job", "success"),
    "CLAIMING": ("Sẵn sàng · đang hỏi job", "success"),
    "LOADING_MODEL": ("Đang nạp model", "info"),
    "GENERATING": ("Đang tạo audio", "info"),
    "UPLOADING": ("Đang upload audio", "info"),
    "COMPLETING": ("Đang báo hoàn tất", "info"),
    "PAUSING": ("Đang tạm dừng", "warning"),
    "PAUSED": ("Đã tạm dừng", "warning"),
    "OFFLINE": ("Mất kết nối máy chủ", "warning"),
    "ERROR": ("Lỗi", "destructive"),
    "UPDATING": ("Đang cài gói", "info"),
}
CODE_LABELS = {
    "VERIFYING_MODEL": "đang kiểm tra checksum model",
    "CHECKING_GPU": "đang kiểm tra GPU",
    "AUTH_EXPIRED": "máy chủ từ chối token (bị thu hồi, đổi mật khẩu hoặc hết hạn)",
    "CREDENTIAL_EXPIRED": "token thiết bị đã hết hạn 8 giờ",
    "DEVICE_UNPAIRED": "chưa có token thiết bị",
    "NETWORK_UNAVAILABLE": "không kết nối được máy chủ",
    "SERVER_ERROR": "máy chủ lỗi hoặc đang khởi động lại",
    "REQUEST_REJECTED": "máy chủ từ chối yêu cầu",
    "MODEL_MISSING": "không tìm thấy model hoặc runtime",
    "MODEL_INVALID": "model không qua kiểm tra checksum",
    "MODEL_VERSION_MISMATCH": "phiên bản model không khớp job",
    "GPU_UNAVAILABLE": "không dùng được GPU NVIDIA",
    "GPU_OUT_OF_MEMORY": "GPU hết bộ nhớ",
    "GPU_CHECK_FAILED": "kiểm tra GPU lỗi",
    "INFERENCE_FAILED": "tạo audio lỗi",
    "INVALID_WAV": "audio tạo ra không hợp lệ",
    "LEASE_EXPIRED": "job bị thu hồi hoặc hết hạn giữ",
}
JOB_TYPES = {"MaterialSlide": "Trang tài liệu", "Question": "Câu hỏi", "QuestionOption": "Đáp án",
             "ExamScenario": "Bối cảnh đề thi"}
LANGUAGES = {"vi": "Tiếng Việt", "en": "Tiếng Anh"}
PHASES = [("LOADING_MODEL", "Nạp model"), ("GENERATING", "Tạo audio"), ("UPLOADING", "Upload"), ("COMPLETING", "Hoàn tất")]
STAGE_LABELS = {
    "startup": "khởi động", "verify": "kiểm tra model", "doctor": "kiểm tra GPU", "heartbeat": "heartbeat",
    "claim": "nhận job", "queue": "đọc hàng đợi", "lease": "gia hạn job", "generate": "tạo audio",
    "upload-url": "xin link upload", "upload": "upload audio", "complete": "báo hoàn tất",
}
QUEUE_STATUS = {"PENDING": "Đang chờ", "PROCESSING": "Đang xử lý", "UPLOADING": "Đang upload"}
QUEUE_KINDS = {"page": "Trang tài liệu", "question": "Câu hỏi", "scenario": "Bối cảnh đề thi"}


def code_text(code):
    if code.startswith("HTTP_") and code[5:].isdigit():
        return f"máy chủ trả HTTP {code[5:]}"
    return CODE_LABELS.get(code, code)


def clock(seconds):
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60:02d}:{rest % 60:02d}"


def ago(then, now):
    if then is None:
        return "chưa có"
    seconds = max(0, int(now - then))
    if seconds < 60:
        return f"{seconds} giây trước"
    if seconds < 3600:
        return f"{seconds // 60} phút trước"
    return f"{seconds // 3600} giờ trước"


def state_text(state, code):
    label, tone = STATE_LABELS.get(state, (state or "Đang khởi động", "info"))
    detail = code_text(code) if code else ""
    if state == "STARTING" and not code:
        detail = ""
    if state == "PAUSED" and code:
        detail = "tự dừng sau lỗi: " + detail + ". Sửa lỗi rồi chọn Pause / Resume trong menu khay."
    return label, detail, tone


def expiry_text(expires, now=None):
    """Returns (text, tone) for the device token's expiry, shown in local time."""
    if not expires:
        return "Chưa đăng ký thiết bị", "warning"
    try:
        moment = datetime.fromisoformat(expires.replace("Z", "+00:00"))
    except ValueError:
        return "Không đọc được hạn token", "warning"
    if moment.tzinfo is None:
        return "Không đọc được hạn token", "warning"
    now = now or datetime.now(timezone.utc)
    left = (moment - now).total_seconds()
    local = moment.astimezone().strftime("%H:%M %d/%m")
    if left <= 0:
        return f"Đã hết hạn lúc {local}. Đăng ký máy lại trên web rồi Pair Device.", "destructive"
    hours, minutes = divmod(int(left // 60), 60)
    remain = f"{hours} giờ {minutes} phút" if hours else f"{minutes} phút"
    return f"Hết hạn lúc {local} (còn {remain})", "warning" if left <= 1800 else "muted"


def problem_text(problem, now):
    if not problem:
        return "Không có"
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
        bar, step = None, "Lần đầu sau khi mở ứng dụng, nạp model mất khoảng 2 phút."
    elif phase == "GENERATING" and total:
        bar, step = (done, total), f"Đoạn {done}/{total} (mỗi đoạn tối đa 256 ký tự, tạo theo lô)"
    elif phase == "GENERATING":
        bar, step = None, "Đang tạo audio…"
    else:
        bar, step = (1, 1), dict(PHASES)[phase] + "…"
    meta = [JOB_TYPES.get(job.get("jobType"), job.get("jobType") or "Job")]
    if job.get("language"):
        meta.append(LANGUAGES.get(job["language"], job["language"]))
    meta.append(f"{job.get('chars', 0):,} ký tự".replace(",", "."))
    return {"title": " · ".join(meta), "jobId": job.get("jobId", ""), "phaseIndex": index, "bar": bar, "step": step,
            "elapsed": clock(now - job.get("startedAt", now)),
            "phaseElapsed": clock(now - job.get("phaseStartedAt", now))}


def history_rows(history):
    rows = []
    for item in history:
        finished = datetime.fromtimestamp(item["finishedAt"]).strftime("%H:%M:%S")
        result = "Hoàn tất" if item["ok"] else "Lỗi: " + code_text(item["code"])
        audio = f"{item['audioSeconds']:.1f} s" if isinstance(item.get("audioSeconds"), (int, float)) else ""
        rows.append({"cells": [finished, JOB_TYPES.get(item["jobType"], item["jobType"]),
                               f"{item['chars']:,}".replace(",", "."), result, audio, clock(item["durationSeconds"])],
                     "ok": item["ok"], "jobId": item["jobId"]})
    return rows


def queue_view(queue):
    """Summary line, tone and table rows for the server queue card."""
    if queue is None:
        return "Chưa đọc hàng đợi. Agent đọc lại mỗi 30 giây khi đang chờ job.", "muted", []
    if queue.get("status") == "unsupported":
        return ("Máy chủ chưa hỗ trợ xem hàng đợi (cần cập nhật backend). "
                "Job vẫn được nhận bình thường."), "muted", []
    if queue.get("status") != "ok":
        status = queue.get("httpStatus")
        return "Không đọc được hàng đợi" + (f" (HTTP {status})" if status else "") + ". Sẽ thử lại sau.", "warning", []
    data = queue.get("data") or {}
    items = [i for i in data.get("items", []) if isinstance(i, dict)]
    rows = [[QUEUE_KINDS.get(i.get("kind"), i.get("kind", "")), QUEUE_STATUS.get(i.get("status"), i.get("status", "")),
             str(i.get("modelVersion") or ""), str(i.get("count", 0)), str(i.get("claimable", 0))] for i in items]
    pending = sum(int(i.get("count", 0)) for i in items if i.get("status") == "PENDING")
    claimable = int(data.get("claimable", sum(int(i.get("claimable", 0)) for i in items)))
    device, server = data.get("deviceModelVersion"), data.get("serverModelVersion")
    if not pending:
        return "Không có job nào đang chờ cho tài khoản này.", "success", rows
    if claimable:
        return f"{pending} job đang chờ, máy này nhận được {claimable}.", "success", rows
    reason = ""
    if device and server and device != server:
        reason = f" Máy chủ tạo job cho {server}, máy này chạy {device}."
    return (f"{pending} job đang chờ nhưng máy này không nhận được job nào.{reason} "
            "Kiểm tra phiên bản model hoặc tạo lại audio."), "destructive", rows
