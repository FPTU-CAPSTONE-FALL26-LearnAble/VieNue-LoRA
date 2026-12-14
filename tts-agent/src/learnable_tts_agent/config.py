import os
import json
from pathlib import Path
from urllib.parse import urlsplit


def https_url(value):
    if not isinstance(value, str) or any(character.isspace() or ord(character) < 32 for character in value):
        raise ValueError("Supply an HTTPS URL without whitespace")
    url = urlsplit(value)
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.fragment:
        raise ValueError("Supply an HTTPS URL without embedded credentials")
    return value


def api_url():
    return https_url(os.environ.get("LEARNABLE_API_URL", "")).rstrip("/")


def cache_root():
    return data_root() / "models"


DEFAULT_API_URL = "https://api.learnable.site/api/v1"


def api_url(settings):
    """The configured backend, or the LearnAble production API when none is set."""
    return (settings or {}).get("apiUrl") or DEFAULT_API_URL


def data_root():
    return Path(os.environ.get("LEARNABLE_TTS_HOME", str(
        Path(os.environ.get("LOCALAPPDATA", Path.home())) / "LearnAbleTTS")))


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def read_settings(root=None):
    path = (root or data_root()) / "config" / "settings.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_settings(value, root=None):
    # Persist only public configuration, never request bodies or credentials.
    allowed = {"apiUrl", "dashboardUrl", "modelDir", "runtimeCommand", "deviceLabel", "bundledModel"}
    if set(value) - allowed:
        raise ValueError("Unsupported configuration field")
    if "runtimeCommand" in value and (not isinstance(value["runtimeCommand"], list) or
            not value["runtimeCommand"] or not all(isinstance(v, str) and v for v in value["runtimeCommand"])):
        raise ValueError("Runtime command must be an explicit executable argument list")
    for name in ("apiUrl", "dashboardUrl"):
        if value.get(name):
            https_url(value[name])
            if urlsplit(value[name]).query:
                raise ValueError("Configuration URLs cannot contain a query")
    atomic_json((root or data_root()) / "config" / "settings.json", value)


def adopt_bundled_model(settings, app_dir):
    """Select the model the installer placed in <app>/models/<version>, once per bundled version.

    A newly installed version becomes active even if an older model folder was selected; a later
    manual choice in Settings (e.g. rolling back) is kept until a different version is installed.
    Returns the updated settings, or None when nothing changes."""
    models = Path(app_dir) / "models"
    bundled = sorted(p for p in models.iterdir() if (p / "manifest.json").is_file()) if models.is_dir() else []
    if len(bundled) != 1 or settings.get("bundledModel") == bundled[0].name:
        return None
    return {**settings, "modelDir": str(bundled[0]), "bundledModel": bundled[0].name}
