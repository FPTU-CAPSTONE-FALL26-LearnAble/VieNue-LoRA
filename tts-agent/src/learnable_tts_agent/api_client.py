import httpx
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import time
from .config import https_url


class ApiClient:
    def __init__(self, base, token="", scheme="TtsAgent"):
        self.server_time = None
        self.server_received = None
        self.client = httpx.Client(base_url=https_url(base).rstrip("/") + "/", timeout=40,
            headers={"Authorization": f"{scheme} {token}"} if token else {}, follow_redirects=False)

    def post(self, path, body=None):
        response = self.client.post(path, json=body or {})
        return self._data(response)

    def get(self, path):
        return self._data(self.client.get(path))

    def delete(self, path):
        return self._data(self.client.delete(path))

    def remaining(self, expiry):
        from .credentials import timestamp
        # Use the HTTP server clock where available. Expiries are never logged.
        now = (self.server_time + timedelta(seconds=time.monotonic() - self.server_received)
               if self.server_time is not None and self.server_received is not None else datetime.now(timezone.utc))
        return (timestamp(expiry) - now).total_seconds()

    def _data(self, response):
        response.raise_for_status()
        if response.headers.get("date"):
            self.server_time = parsedate_to_datetime(response.headers["date"])
            self.server_received = time.monotonic()
        result = response.json()
        if not result.get("success"):
            raise RuntimeError("Backend rejected the operation")
        return result.get("data")

    def close(self):
        self.client.close()
