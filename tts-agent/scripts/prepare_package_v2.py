"""Build an offline VieNeu-TTS-v2 model package (no LoRA) for local install or manual hand-over.

The package is a folder with manifest.json + manifest.sha256; the desktop agent verifies every file
before use. It is meant to be zipped and handed over (e.g. a restricted Drive link) - never committed.
Send the printed manifest SHA-256 to lecturers through a separate channel so they can check it.

    python scripts/prepare_package_v2.py --reference-voices <V9 best_adapter/voices.json> \
        --output <new dir> --model-version vieneu-v2-ngoc-huyen-20261206 --base-url https://<host>/<path>

--base-url is only used when the package is served for the in-app URL install; a folder install
ignores it, but the manifest format requires an https URL per file.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
from urllib.parse import quote

os.environ["HF_HUB_OFFLINE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from learnable_tts_agent.model_manager import digest, validate_manifest  # noqa: E402
from learnable_tts_agent.config import https_url  # noqa: E402
from learnable_tts_agent.inference.vieneu_adapter import load_voice_table, V2_ENGINE  # noqa: E402
from huggingface_hub import snapshot_download  # noqa: E402

V2 = ("pnnbao-ump/VieNeu-TTS-v2", "b62b1cbddec67cb1d26ac602965d39f0a7faddf2")
# Clip ngochuyen_03753 of pnnbao-ump/ngochuyen_voice @1ebbfbd (CC BY-NC 4.0); same codes V9 shipped.
REFERENCE_TEXT = ("Nghị quyết này đã quy định những điểm mới trong việc cấp thị thực điện tử "
                  "tạo thuận lợi cho người nước ngoài nhập cảnh vào Việt Nam.")
NOTICE = """LearnAble TTS model package (VieNeu-TTS-v2)

Model weights: pnnbao-ump/VieNeu-TTS-v2, revision {rev}, Apache License 2.0.
Codec: neuphonic/neucodec; semantic encoder: facebook/w2v-bert-2.0 (see their model cards).
Voice reference: clip ngochuyen_03753 from the dataset "ngochuyen_voice" by pnnbao-ump,
https://huggingface.co/datasets/pnnbao-ump/ngochuyen_voice, licensed CC BY-NC 4.0
(https://creativecommons.org/licenses/by-nc/4.0/). Modified: encoded and used as a voice-cloning
reference. Non-commercial use only.
"""


def copy_snapshot(source, target, skip=()):
    shutil.copytree(source, target, symlinks=False,
                    ignore=shutil.ignore_patterns(".gitattributes", ".cache", ".git", *skip))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--reference-voices", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--model-version", required=True)
    p.add_argument("--base-url", required=True)
    p.add_argument("--batch-size", type=int, default=8)
    a = p.parse_args()
    https_url(a.base_url)
    if a.output.exists():
        raise SystemExit("Output must be a new directory; existing files are never overwritten")

    ref = json.loads(a.reference_voices.read_text(encoding="utf-8"))
    preset = ref["presets"][ref["default_voice"]]
    if preset["text"].strip() != REFERENCE_TEXT:
        raise SystemExit("Reference voices file is not the Ngọc Huyền clip ngochuyen_03753")
    voices = {"presets": {"ngoc_huyen": {"codes": [int(c) for c in preset["codes"]], "text": REFERENCE_TEXT}},
              "voices": {"learnable_vi": {"language": "vi", "preset": "ngoc_huyen"},
                         "learnable_en": {"language": "en", "preset": "ngoc_huyen"}}}

    base = Path(snapshot_download(V2[0], revision=V2[1], local_files_only=True))
    codec = Path(snapshot_download("neuphonic/neucodec", local_files_only=True))
    semantic = Path(snapshot_download("facebook/w2v-bert-2.0", local_files_only=True))

    a.output.mkdir(parents=True)
    copy_snapshot(base, a.output / "backbone", skip=("*.gguf",))  # GGUF path rejected (66/100 failures)
    (a.output / "voices").mkdir()
    (a.output / "voices" / "learnable_voices.json").write_text(json.dumps(voices, ensure_ascii=False), encoding="utf-8")
    load_voice_table(a.output / "voices" / "learnable_voices.json")  # same validation the agent runs
    (a.output / "NOTICE.txt").write_text(NOTICE.format(rev=V2[1]), encoding="utf-8")
    for repo, snap in (("models--neuphonic--neucodec", codec), ("models--facebook--w2v-bert-2.0", semantic)):
        root = a.output / "hf-cache" / "hub" / repo
        copy_snapshot(snap, root / "snapshots" / snap.name)
        (root / "refs").mkdir()
        (root / "refs" / "main").write_text(snap.name, encoding="ascii")

    weight_license = "Apache-2.0 (pnnbao-ump/VieNeu-TTS-v2)"
    voice_license = "CC-BY-NC-4.0 (pnnbao-ump/ngochuyen_voice clip ngochuyen_03753; non-commercial, attribution in NOTICE.txt)"
    manifest = {"modelId": "vieneu-learnable", "modelVersion": a.model_version, "license": weight_license,
                "provenance": f"VieNeu SDK 3.3.0; v2 {V2[1]}; codec {codec.name}; semantic encoder {semantic.name}; "
                              f"voice reference sha256 {digest(a.output / 'voices' / 'learnable_voices.json')}",
                "runtime": {"engine": V2_ENGINE, "backbonePath": "backbone", "codecCachePath": "hf-cache",
                            "voicesPath": "voices/learnable_voices.json", "voiceId": "learnable_vi",
                            "languages": ["vi", "en"], "batchSize": a.batch_size,
                            "weightLicense": weight_license, "voiceLicense": voice_license},
                "files": []}
    for path in sorted(a.output.rglob("*")):
        if path.is_file():
            rel = path.relative_to(a.output).as_posix()
            manifest["files"].append({"path": rel, "size": path.stat().st_size, "sha256": digest(path),
                                      "url": a.base_url.rstrip("/") + "/" + quote(rel, safe="/")})
    validate_manifest(manifest)
    raw = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    (a.output / "manifest.json").write_bytes(raw)
    checksum = hashlib.sha256(raw).hexdigest()
    (a.output / "manifest.sha256").write_text(checksum, encoding="ascii")
    print(f"Prepared {len(manifest['files'])} files. Manifest SHA-256: {checksum}")


if __name__ == "__main__":
    main()
