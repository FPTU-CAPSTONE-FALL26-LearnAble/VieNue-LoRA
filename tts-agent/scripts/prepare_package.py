"""Materialize a distributable offline bundle from existing HF caches and the lecturer's Kaggle adapter."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
from urllib.parse import quote

os.environ["HF_HUB_OFFLINE"] = "1"
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from learnable_tts_agent.model_manager import digest, validate_manifest
from learnable_tts_agent.config import https_url
from huggingface_hub import snapshot_download

parser=argparse.ArgumentParser()
parser.add_argument("--adapter-dir",type=Path,required=True)
parser.add_argument("--output",type=Path,required=True)
parser.add_argument("--base-url",required=True)
parser.add_argument("--model-version",default="ngoc-huyen-kaggle-20261108")
parser.add_argument("--weight-license",required=True)
parser.add_argument("--voice-license",required=True)
args=parser.parse_args()
https_url(args.base_url)
if args.output.exists():
    raise SystemExit("Output must be a new directory; existing files are never overwritten")
base=Path(snapshot_download("pnnbao-ump/VieNeu-TTS-0.3B",local_files_only=True))
codec=Path(snapshot_download("neuphonic/neucodec",local_files_only=True))
semantic=Path(snapshot_download("facebook/w2v-bert-2.0",local_files_only=True))
adapter_config=json.loads((args.adapter_dir/"adapter_config.json").read_bytes())
if adapter_config["base_model_name_or_path"]!="pnnbao-ump/VieNeu-TTS-0.3B":
    raise SystemExit("Adapter was trained against a different base model")
args.output.mkdir(parents=True)
shutil.copytree(base,args.output/"backbone",symlinks=False,ignore=shutil.ignore_patterns(".gitattributes",".cache",".git"))
(args.output/"adapter").mkdir()
for name in ("adapter_config.json","adapter_model.safetensors","voices.json","tokenizer.json","tokenizer_config.json"):
    source=args.adapter_dir/name
    if source.exists():shutil.copyfile(source,args.output/"adapter"/name)
codec_root=args.output/"hf-cache/hub/models--neuphonic--neucodec"
shutil.copytree(codec,codec_root/"snapshots"/codec.name,symlinks=False,ignore=shutil.ignore_patterns(".gitattributes",".cache",".git"))
(codec_root/"refs").mkdir()
(codec_root/"refs/main").write_text(codec.name,encoding="ascii")
semantic_root=args.output/"hf-cache/hub/models--facebook--w2v-bert-2.0"
shutil.copytree(semantic,semantic_root/"snapshots"/semantic.name,symlinks=False,ignore=shutil.ignore_patterns(".gitattributes",".cache",".git"))
(semantic_root/"refs").mkdir()
(semantic_root/"refs/main").write_text(semantic.name,encoding="ascii")
manifest={"modelId":"vieneu-learnable","modelVersion":args.model_version,"license":args.weight_license,
    "provenance":f"VieNeu SDK 3.3.0; base {base.name}; codec {codec.name}; semantic encoder {semantic.name}; adapter {digest(args.adapter_dir/'adapter_model.safetensors')}",
    "runtime":{"backbonePath":"backbone","adapterPath":"adapter","codecCachePath":"hf-cache","presetVoice":"ngoc_huyen",
        "voiceId":"learnable_vi","weightLicense":args.weight_license,"voiceLicense":args.voice_license},"files":[]}
for path in sorted(args.output.rglob("*")):
    if path.is_file():
        relative=path.relative_to(args.output).as_posix()
        manifest["files"].append({"path":relative,"size":path.stat().st_size,"sha256":digest(path),"url":args.base_url.rstrip("/")+"/"+quote(relative,safe="/")})
validate_manifest(manifest)
raw=json.dumps(manifest,ensure_ascii=False,indent=2).encode("utf-8")
(args.output/"manifest.json").write_bytes(raw)
checksum=hashlib.sha256(raw).hexdigest()
(args.output/"manifest.sha256").write_text(checksum,encoding="ascii")
print(f"Prepared {len(manifest['files'])} files. Manifest SHA-256: {checksum}")
