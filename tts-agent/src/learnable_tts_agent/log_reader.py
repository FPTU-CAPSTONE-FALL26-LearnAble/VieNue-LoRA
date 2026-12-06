"""Read the agent's sanitized JSON-lines log for display. No Qt imports, so it is unit-testable."""
import json
from pathlib import Path

MAX_TAIL_BYTES = 2 * 1024 * 1024

EVENT_LABELS = {
    "JOB_COMPLETE": "Hoàn tất job",
    "JOB_FAILED": "Job lỗi",
    "CONNECTION_FAILED": "Mất kết nối máy chủ",
    "RECOVERY": "Khôi phục sau khi khởi động",
    "AUTH_REQUIRED": "Máy chủ từ chối token thiết bị",
    "REQUEST_FAILED": "Máy chủ trả lỗi",
    "STARTUP_FAILED": "Khởi động worker lỗi",
    "CREDENTIAL_EXPIRED": "Token thiết bị hết hạn (8 giờ)",
    "AGENT_EVENT": "Sự kiện agent",
}
STAGE_LABELS = {
    "startup": "khởi động", "verify": "kiểm tra model", "doctor": "kiểm tra GPU", "heartbeat": "heartbeat",
    "claim": "nhận job", "queue": "đọc hàng đợi", "lease": "gia hạn job", "generate": "tạo audio",
    "upload-url": "xin link upload", "upload": "upload audio", "complete": "báo hoàn tất",
}
LEVEL_LABELS = {"DEBUG": "Gỡ lỗi", "INFO": "Thông tin", "WARNING": "Cảnh báo", "ERROR": "Lỗi", "CRITICAL": "Nghiêm trọng"}


def log_files(folder):
    """Current log first, then rotated days newest first (agent.log.YYYY-MM-DD)."""
    folder = Path(folder)
    current = folder / "agent.log"
    rotated = sorted((p for p in folder.glob("agent.log.*") if p.is_file()), key=lambda p: p.name, reverse=True)
    return ([current] if current.is_file() else []) + rotated


def _details(entry):
    parts = []
    if entry.get("stage") in STAGE_LABELS:
        parts.append("bước: " + STAGE_LABELS[entry["stage"]])
    if isinstance(entry.get("httpStatus"), int):
        parts.append(f"HTTP {entry['httpStatus']}")
    if isinstance(entry.get("code"), str):
        parts.append(entry["code"])
    if isinstance(entry.get("errorType"), str):
        parts.append(entry["errorType"])
    if isinstance(entry.get("audioSeconds"), (int, float)):
        parts.append(f"audio {entry['audioSeconds']:.1f} s")
    if isinstance(entry.get("durationSeconds"), (int, float)):
        parts.append(f"xử lý {entry['durationSeconds']:.1f} s")
    if isinstance(entry.get("wavBytes"), (int, float)):
        parts.append(f"{entry['wavBytes'] / 1024:.0f} KB")
    return " · ".join(parts)


def read_entries(path, limit=1000):
    """Return up to `limit` newest entries, newest first. Unparseable lines are kept as raw text."""
    path = Path(path)
    if not path.is_file():
        return []
    with path.open("rb") as stream:
        size = stream.seek(0, 2)
        stream.seek(max(0, size - MAX_TAIL_BYTES))
        data = stream.read()
    lines = data.decode("utf-8", errors="replace").splitlines()
    if size > MAX_TAIL_BYTES and lines:
        lines = lines[1:]  # first line may be cut mid-record
    entries = []
    for line in reversed(lines):
        line = line.strip()
        if not line:
            continue
        try:
            raw = json.loads(line)
            if not isinstance(raw, dict):
                raise ValueError
        except ValueError:
            entries.append({"time": "", "level": "INFO", "levelLabel": "Thông tin", "event": "",
                            "eventLabel": line[:300], "jobId": "", "details": "", "raw": line})
        else:
            level = str(raw.get("level", "INFO"))
            event = str(raw.get("event", "AGENT_EVENT"))
            entries.append({"time": str(raw.get("time", "")), "level": level,
                            "levelLabel": LEVEL_LABELS.get(level, level), "event": event,
                            "eventLabel": EVENT_LABELS.get(event, event), "jobId": str(raw.get("jobId", "")),
                            "details": _details(raw), "raw": line})
        if len(entries) >= limit:
            break
    return entries
