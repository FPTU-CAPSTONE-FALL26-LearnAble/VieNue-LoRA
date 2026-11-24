"""Windows Credential Manager only; no plaintext or alternate-backend fallback."""
import json
import re
import sys
from datetime import datetime, timezone
from .config import https_url


def timestamp(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Timezone required")
    return result


class Credentials:
    service = "LearnAble.TTS.Desktop"

    def __init__(self, backend=None):
        if backend is None:
            if sys.platform != "win32":
                raise RuntimeError("Windows Credential Manager required")
            from keyring.backends.Windows import WinVaultKeyring
            backend = WinVaultKeyring()
        self.backend = backend

    def save(self, api_url, registration):
        from uuid import UUID
        token = registration["token"]
        if not re.fullmatch(r"[0-9a-fA-F]{64}", token):
            raise ValueError("Invalid device credential")
        UUID(registration["agentId"])
        if timestamp(registration["expiresAt"]) <= datetime.now(timezone.utc):
            raise ValueError("Expired device credential")
        self.backend.set_password(self.service, https_url(api_url).rstrip("/"), json.dumps({
            "token": token, "agentId": registration["agentId"], "expiresAt": registration["expiresAt"]}))

    def load(self, api_url):
        raw = self.backend.get_password(self.service, https_url(api_url).rstrip("/"))
        if not raw:
            return None
        result = json.loads(raw)
        if timestamp(result["expiresAt"]) <= datetime.now(timezone.utc):
            self.clear(api_url)
            return None
        return result

    def clear(self, api_url):
        name = https_url(api_url).rstrip("/")
        if self.backend.get_password(self.service, name) is not None:
            self.backend.delete_password(self.service, name)
