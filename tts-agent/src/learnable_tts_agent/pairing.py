"""Pairing validation and public errors. Never expose credentials or remote messages."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from uuid import UUID
import httpx
from .api_client import ApiClient
from .credentials import timestamp
from .errors import AgentError, http_failure
from .model_manager import validate_manifest, verify

PAIR_MESSAGES = {
    "PAIR_TOKEN_INVALID": "Enter the 64-character device token from device registration, not your login JWT.",
    "PAIR_AGENT_INVALID": "Agent ID must be the UUID from the same device registration.",
    "PAIR_EXPIRY_INVALID": "Enter Expires at in ISO 8601 format, including its timezone.",
    "PAIR_EXPIRED": "This registration has expired. Register the device again on the website.",
    "PAIR_MODEL_INVALID": "The model package could not be verified. Check the model folder in Settings.",
    "PAIR_AUTH_REJECTED": "The server rejected this device token (401/403). Register again and copy all three fields from that registration.",
    "PAIR_SERVER_UNAVAILABLE": "The LearnAble server is unavailable. Retry when the server is reachable.",
    "PAIR_REQUEST_REJECTED": "The server rejected device pairing. Check the registration and retry.",
    "PAIR_NETWORK_FAILED": "Cannot reach the LearnAble server. Check your connection and retry.",
    "PAIR_SAVE_FAILED": "The server accepted the device, but Windows Credential Manager could not save it.",
}

def validate_registration(registration, now=None):
    if not re.fullmatch(r"[0-9a-fA-F]{64}", registration.get("token", "")):
        raise AgentError("PAIR_TOKEN_INVALID")
    try:
        UUID(registration.get("agentId", ""))
    except (ValueError, TypeError, AttributeError):
        raise AgentError("PAIR_AGENT_INVALID") from None
    try:
        expiry = timestamp(registration.get("expiresAt", ""))
    except (ValueError, TypeError, AttributeError):
        raise AgentError("PAIR_EXPIRY_INVALID") from None
    if expiry <= (now or datetime.now(timezone.utc)):
        raise AgentError("PAIR_EXPIRED")

def describe_model(manifest):
    runtime = manifest.get("runtime") or {}
    names = {"vi": "Vietnamese", "en": "English"}
    languages = runtime.get("languages") or []
    return {"model": f"{manifest['modelId']} @ {manifest['modelVersion']}",
            "languages": ", ".join(names[code] for code in ("vi", "en") if code in languages) or "Not declared"}

def read_model_summary(folder):
    """Read bounded, checksum-pinned display metadata; full weights are verified during pairing/start."""
    if not folder:
        return {"model": "Not selected", "languages": "Not declared"}
    try:
        folder = Path(folder)
        path = folder / "manifest.json"
        if path.stat().st_size > 8 * 1024**2:
            raise ValueError()
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != (folder / "manifest.sha256").read_text(encoding="ascii").strip():
            raise ValueError()
        manifest = json.loads(raw)
        validate_manifest(manifest)
        return describe_model(manifest)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"model": "Package metadata unavailable", "languages": "Not declared"}

def pair_device(base, registration, model_dir, vault, client_factory=None):
    validate_registration(registration)
    try:
        manifest = verify(Path(model_dir))
    except (OSError, ValueError, TypeError, KeyError):
        raise AgentError("PAIR_MODEL_INVALID") from None
    api = None
    try:
        api = (client_factory or ApiClient)(base, registration["token"])
        api.post("tts-agents/heartbeat", {"modelVersion": manifest["modelVersion"], "capabilities": "{}"})
    except httpx.HTTPStatusError as error:
        status = http_failure(error)
        code = "PAIR_AUTH_REJECTED" if status in (401, 403) else "PAIR_SERVER_UNAVAILABLE" if status >= 500 else "PAIR_REQUEST_REJECTED"
        raise AgentError(code) from None
    except (httpx.TransportError, ValueError):
        raise AgentError("PAIR_NETWORK_FAILED") from None
    finally:
        if api is not None:
            api.close()
    try:
        vault.save(base, registration)
    except Exception:
        raise AgentError("PAIR_SAVE_FAILED") from None
    return describe_model(manifest)

def pairing_message(error):
    return PAIR_MESSAGES.get(getattr(error, "code", ""), "Device pairing failed. Check the registration and retry.")
