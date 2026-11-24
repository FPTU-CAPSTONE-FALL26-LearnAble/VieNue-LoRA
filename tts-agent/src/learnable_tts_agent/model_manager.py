import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import httpx
from .config import https_url


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def validate_manifest(manifest):
    for field in ("modelId", "modelVersion", "license", "provenance"):
        if not isinstance(manifest.get(field), str) or not manifest[field].strip():
            raise ValueError(f"Manifest requires {field}")
    if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}", manifest["modelVersion"]) or manifest["modelVersion"].endswith("."):
        raise ValueError("Invalid model version")
    if manifest["modelVersion"].split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
        raise ValueError("Reserved model version")
    files = manifest.get("files", [])
    maximum = 20000 if manifest["modelId"] == "learnable-tts-runtime" else 2000
    if not 0 < len(files) <= maximum:
        raise ValueError("Invalid package file count")
    seen = set()
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    for item in files:
        name = item["path"]
        path = PurePosixPath(name)
        pattern = r"[A-Za-z0-9_.-]{1,151}" if manifest["modelId"] == "learnable-tts-runtime" else r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,150}"
        if path.is_absolute() or str(path) != name or len(path.parts) > 16 or any(
                not re.fullmatch(pattern, part) or part in (".", "..") or part.endswith(".") or part.split(".")[0].upper() in reserved for part in path.parts):
            raise ValueError("Unsafe package path")
        if name.casefold() in seen or name.casefold() in {"manifest.json", "manifest.sha256"} or name.lower().endswith(".part"):
            raise ValueError("Duplicate or reserved package path")
        seen.add(name.casefold())
        if type(item["size"]) is not int or not 0 < item["size"] <= 20 * 1024**3 or not re.fullmatch(r"[0-9a-fA-F]{64}", item["sha256"]):
            raise ValueError("Invalid package integrity metadata")
        https_url(item["url"])


def download(url, checksum, root):
    if not re.fullmatch(r"[0-9a-fA-F]{64}", checksum):
        raise ValueError("Supply an operator-verified manifest SHA-256")
    with httpx.Client(timeout=60, follow_redirects=False) as client:
        raw = bytearray()
        with client.stream("GET", https_url(url)) as response:
            response.raise_for_status()
            for block in response.iter_bytes():
                raw.extend(block)
                if len(raw) > 8 * 1024**2:
                    raise ValueError("Manifest exceeds 8 MB")
        if hashlib.sha256(raw).hexdigest() != checksum.lower():
            raise ValueError("Manifest checksum mismatch")
        manifest = json.loads(raw)
        validate_manifest(manifest)
        root.mkdir(parents=True, exist_ok=True)
        active = root / manifest["modelVersion"]
        if active.exists():
            # Version directories are immutable. Never replace an active model.
            existing = verify(active)
            if digest(active / "manifest.json") != checksum.lower():
                raise ValueError("Version already installed with another manifest")
            return active
        folder = root / (manifest["modelVersion"] + ".download")
        folder.mkdir(parents=True, exist_ok=True)
        if folder.is_symlink():
            raise ValueError("Unsafe download directory")
        required = sum(item["size"] for item in manifest["files"])
        existing_bytes = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file() and not p.is_symlink())
        if shutil.disk_usage(root).free < max(0, required - existing_bytes) + 64 * 1024**2:
            raise ValueError("Insufficient disk space for package")
        for item in manifest["files"]:
            target = folder / item["path"]
            if not target.resolve().is_relative_to(folder.resolve()):
                raise ValueError("Package path resolves outside the cache")
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_file() and target.stat().st_size == item["size"] and digest(target) == item["sha256"].lower():
                continue
            partial = target.with_name(target.name + ".part")
            offset = partial.stat().st_size if partial.exists() else 0
            if offset == item["size"] and digest(partial) == item["sha256"].lower():
                os.replace(partial, target)
                continue
            if offset >= item["size"]:
                partial.unlink()
                offset = 0
            with client.stream("GET", item["url"], headers={"Range": f"bytes={offset}-"} if offset else {}) as response:
                response.raise_for_status()
                resume = offset > 0 and response.status_code == 206
                if resume and not response.headers.get("content-range", "").startswith(f"bytes {offset}-"):
                    raise ValueError("Invalid resume response")
                size = offset if resume else 0
                with partial.open("ab" if resume else "wb") as output:
                    for block in response.iter_bytes():
                        size += len(block)
                        if size > item["size"]:
                            raise ValueError("File exceeds declared size")
                        output.write(block)
            if partial.stat().st_size != item["size"] or digest(partial) != item["sha256"].lower():
                partial.unlink(missing_ok=True)
                raise ValueError("Model file checksum mismatch")
            os.replace(partial, target)
        (folder / "manifest.json").write_bytes(raw)
        (folder / "manifest.sha256").write_text(checksum.lower(), encoding="ascii")
        verify(folder)
        os.replace(folder, active)
        return active


def verify(folder):
    folder = Path(folder)
    if (folder / "manifest.json").stat().st_size > 8 * 1024**2:
        raise ValueError("Manifest exceeds 8 MB")
    if digest(folder / "manifest.json") != (folder / "manifest.sha256").read_text(encoding="ascii").strip():
        raise ValueError("Cached manifest changed")
    manifest = json.loads((folder / "manifest.json").read_bytes())
    validate_manifest(manifest)
    allowed = {item["path"].casefold() for item in manifest["files"]} | {"manifest.json", "manifest.sha256"}
    for path in folder.rglob("*"):
        if path.is_symlink() or (path.is_file() and path.relative_to(folder).as_posix().casefold() not in allowed):
            raise ValueError("Unverified file in model package")
    for item in manifest["files"]:
        path = folder / item["path"]
        if path.is_symlink() or not path.resolve().is_relative_to(folder.resolve()) or path.stat().st_size != item["size"] or digest(path) != item["sha256"].lower():
            raise ValueError("Cached model failed integrity verification")
    return manifest
