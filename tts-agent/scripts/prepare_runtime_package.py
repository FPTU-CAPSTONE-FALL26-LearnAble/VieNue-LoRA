"""Create an integrity manifest for a reviewed onedir runtime; never publish it."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from learnable_tts_agent.config import https_url
from learnable_tts_agent.model_manager import digest, validate_manifest, verify


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--license", required=True)
    args = parser.parse_args()
    https_url(args.base_url)
    if args.output.exists() or not (args.source / "LearnAble-TTS-Runtime.exe").is_file():
        parser.error("Use a new output folder and a built runtime source")
    shutil.copytree(args.source, args.output, symlinks=False)
    manifest = {"modelId": "learnable-tts-runtime", "modelVersion": args.version,
        "license": args.license, "provenance": "Reviewed PyInstaller GPU runtime build",
        "entrypoint": "LearnAble-TTS-Runtime.exe", "files": []}
    for path in sorted(args.output.rglob("*")):
        if path.is_file():
            name = path.relative_to(args.output).as_posix()
            manifest["files"].append({"path": name, "size": path.stat().st_size, "sha256": digest(path),
                "url": args.base_url.rstrip("/") + "/" + quote(name, safe="/")})
    validate_manifest(manifest)
    raw = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    (args.output / "manifest.json").write_bytes(raw)
    checksum = hashlib.sha256(raw).hexdigest()
    (args.output / "manifest.sha256").write_text(checksum, encoding="ascii")
    verify(args.output)
    print("Runtime manifest SHA-256: " + checksum)


if __name__ == "__main__":
    main()
