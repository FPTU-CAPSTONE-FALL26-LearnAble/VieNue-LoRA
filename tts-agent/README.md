# LearnAble TTS Desktop Agent

Canonical desktop source: this directory in VieNue-LoRA. Backend APIs remain in Backend-LearnAble. Model weights, LoRA checkpoints, Python environments and generated binaries are not part of this source package. The backend copy is retained temporarily for comparison; make future desktop changes here.

Windows tray controller and an independent GPU inference executable for the existing lecturer-owned TTS queue. The controller makes outbound HTTPS requests to the backend/S3. It opens no inbound listener and stores no AWS credentials, lecturer password or JWT. The .NET API remains responsible for university scope, ownership, leases and audio publication.

The implementation follows phases 1–2 of [the technical specification](docs/LearnAble_Local_TTS_Desktop_Agent_Technical_Spec_v1.0.md). Production pairing codes and rotating refresh credentials remain phase 3. This version uses existing registrations that expire after eight hours. Release gates remain: packaged GPU inference, real backend/S3 integration, fresh Windows installation, and hardware benchmarks. Unit tests alone do not establish these.

## Install and connect

1. Install `LearnAble-TTS-Setup.exe`. Installation is per user. Keep **Start with Windows** selected to run the agent after Windows sign-in.
2. From the tray, open **Settings**. Enter the HTTPS backend URL including `/api/v1`, the HTTPS lecturer dashboard URL, and a device label. The included runtime executable is selected automatically.
3. Select **Check for Updates / Install Package → Model**. Obtain the HTTPS manifest URL and its SHA-256 through a trusted operator channel. Download is resumable; file hashes and sizes are checked before activation. Alternatively select an already verified local model folder in Settings.
4. On the backend's `/local-tts/` page, sign in as Lecturer, expand **Kết nối LearnAble TTS Desktop Agent**, and register the device. Copy the returned agent ID, expiry and masked token into **Pair Device**. The clipboard token is available once and the page clears the details after two minutes. Clear the clipboard after pasting.
5. Use **Check GPU**, then generate narration on the lecturer web page. The agent loads the model only after claiming work, creates finalized PCM16 WAV, uploads the staging object and requests backend completion. Preview and approval remain on the web page.

Credentials are stored with Windows Credential Manager explicitly; there is no alternate keyring/plaintext fallback. An agent must unpair before switching accounts. **Unpair Device** revokes the current registration and removes its local credential. If offline or connected to an older server without self-revoke, the app removes the local secret and tells the user to revoke on the lecturer dashboard. Re-pair after expiry; there is no indefinite background token.

## Lifecycle and storage

Data lives under `%LOCALAPPDATA%\LearnAbleTTS\` (override with `LEARNABLE_TTS_HOME` for development):

```text
config/      Public settings and single-instance lock
logs/        Redacted structured logs; 14 daily rotations
jobs/        Stage journals and temporary per-job WAV
models/      Verified immutable model versions
runtime/     Independently downloaded runtime versions
```

**Pause** finishes the current job and stops claiming. **Exit** stops new work, terminates inference, and allows cleanup; interrupted work is recovered by backend lease expiry. A Windows Job Object ties child inference lifetime to its controller, including controller crashes. Restart never uploads or completes a job based on a local WAV/journal. Old temporary work is discarded; the backend remains the source of truth.

The first job loads the model in a separate runtime process. Successful jobs reuse that process and its loaded model, including while Idle or Paused; GPU memory stays occupied until the worker stops. Cancellation, failed jobs, authentication shutdown, model/runtime changes and Exit close the runtime; the next job then reloads it. Update the controller and runtime together: the persistent runtime uses newline-delimited requests and atomic per-job completion files, and is incompatible with the older one-shot runtime. Readiness checks query CUDA properties without loading weights. Lease renewal runs in a separate thread during model loading, synthesis and upload. Renewed expiry comes from the backend response; older null responses use the originally granted lifetime conservatively. A failed renewal stops further upload/completion. Completion response loss has bounded idempotent retries; uncertain completion is never followed by a fail mutation.

Model/runtime packages are activated only while work is stopped. New downloads use a staging directory, verify every file, then rename atomically. Existing version directories cannot be overwritten with different manifests. Prior versions remain available for manual rollback through Settings; automatic deletion of prior versions is intentionally not enabled. Runtime/model authenticity depends on the operator's trusted manifest hash. Do not accept a hash delivered through the same untrusted channel as a package.

Normal logs include only event codes, valid job IDs and bounded numeric durations/sizes. SDK output, text, tokens, signed URLs and exception strings are suppressed. The runtime is passed only inference parameters, not device credentials. It runs with Hugging Face/Transformers offline mode enabled and strips cloud/database credential variables from its environment.

## Backend compatibility

Existing device protocol is retained. Two backward-compatible additions are included:

- `POST /api/v1/tts-jobs/{jobId}/heartbeat` now returns `data.leaseExpiresAt`; clients ignoring response data continue to work.
- `DELETE /api/v1/tts-agents/current` requires `TtsAgent` authentication and revokes only the authenticated device. No client-supplied device/lecturer/tenant identifier is accepted.

No database migration is needed. Server question/assistant `ITtsClient` flows are unchanged. The supplied backend static lecturer page provides controlled PoC registration; the separate frontend repository was not changed.

## Build on Windows x64

Use an isolated controller environment with [packaging/controller-requirements.txt](packaging/controller-requirements.txt), plus a separate reviewed GPU environment containing the VieNeu SDK and dependencies. Do not install the GPU stack into the controller environment. Install PyInstaller in the runtime build environment as release tooling.

From `tts-agent/`:

```powershell
python -m PyInstaller --noconfirm packaging/controller.spec
# In the reviewed GPU environment:
python -m PyInstaller --noconfirm packaging/runtime.spec
# Use the installed/portable Inno Setup compiler:
ISCC.exe packaging/LearnAbleTTS.iss
```

Or call `scripts/build_windows.ps1` with explicit `-ControllerPython`, `-RuntimePython` and `-InnoCompiler` executable paths. It installs no dependencies. Output is `dist/installer/LearnAble-TTS-Setup.exe`; the separate onedir builds are `dist/LearnAble-TTS-Agent/` and `dist/LearnAble-TTS-Runtime/`. By default the installer does not include model weights. To ship one download for lecturers, bundle a verified model package:

```powershell
ISCC.exe /O<output dir> /DModelDir=<package folder> /DModelVersion=<modelVersion> packaging/LearnAbleTTS.iss
```

This produces `LearnAble-TTS-Setup-<modelVersion>.exe` plus a `-1.bin` data file (disk spanning, needed above 2.1 GB) that must stay next to it; zip both into one archive. The model is installed to `{app}\models\<modelVersion>` and the agent selects it on its first start after installation (once per bundled version, so a later manual rollback in Settings is kept). The lecturer only pairs the device. Code-sign release installers with the organization's certificate; no certificate is supplied by this repository.

The runtime specification includes the verified base's Qwen3 model/Qwen2 tokenizer and the legacy SDK dependencies. It does not select the SDK's default v3 Turbo or a GGUF fallback. Native DLL and dynamic import behavior must be exercised in the resulting executable, not inferred from a successful source run.

The Inno script starts only after user sign-in and writes HKCU startup configuration. Uninstall removes application/startup files; models/configuration and Credential Manager entries are retained to avoid silently destroying user data. Unpair before uninstalling to revoke/remove the credential. Manual removal of retained user data is documented in Settings/data paths above.

## Prepare model/runtime packages

`scripts/prepare_package.py` materializes an offline model package from existing Hugging Face caches and a local adapter. Required arguments are `--adapter-dir`, a new `--output` folder, `--base-url`, `--model-version`, `--weight-license` and `--voice-license`. It never publishes files, downloads weights or includes Trainer pickle state. It copies base/tokenizer, adapter, voices and codec cache, then writes `manifest.json` and `manifest.sha256`.

The existing model manifest contract uses `modelId`, `modelVersion`, `license`, `provenance`, `runtime` and `files`. Runtime fields include backbonePath, adapterPath, codecCachePath, presetVoice, voiceId, weightLicense and voiceLicense. Each file has path, size, SHA-256 and HTTPS URL. Pin base/codec revisions through the prepared snapshot/provenance and review all executable model code. `trust_remote_code` in the upstream SDK makes this review necessary even for an offline package.

### VieNeu-TTS-v2 package (bilingual, no LoRA)

`scripts/prepare_package_v2.py` builds a v2 package from local caches: v2 backbone pinned to `b62b1cb` (GGUF excluded), codec and semantic-encoder caches, `voices/learnable_voices.json` and `NOTICE.txt`. Arguments: `--reference-voices` (the V9 `best_adapter/voices.json`; its Ngọc Huyền reference is checked), a new `--output`, `--model-version`, `--base-url` (only used for URL installs), optional `--batch-size` (default 8). The manifest sets `runtime.engine = vieneu-v2`; packages without that field keep loading the V9 adapter unchanged.

- Voices: `learnable_vi` (language `vi`, also mixed text) and `learnable_en` (language `en`) both use the Ngọc Huyền reference. A job whose `language` does not match its voice is rejected.
- Text is split at sentence boundaries, normalised (numbers, %, dates, units) and generated in batches; a CUDA out-of-memory error halves the batch and retries down to 1.
- Backend: set `LOCAL_TTS_MODEL_VERSION` to the package `modelVersion`, and add an `en` question voice (`learnable_en`, same model/version), at the same time the package is installed. Otherwise the agent connects but receives no jobs.

Hand-over without GitHub or S3: zip the package folder, share it through a restricted link (the voice reference is CC BY-NC 4.0; attribution is in `NOTICE.txt`), and send the printed manifest SHA-256 separately. The lecturer unzips it, chooses the folder in Settings → model folder, and compares the SHA-256 with `manifest.sha256` before starting. The agent verifies every file against the manifest before loading. Keep the previous V9 folder for rollback.

`scripts/prepare_runtime_package.py` manifests a reviewed runtime onedir build for independent distribution. Its arguments are `--source`, a new `--output`, `--version`, `--base-url` and `--license`. Runtime manifests identify `modelId=learnable-tts-runtime` and the verified `entrypoint`. No script uploads packages or alters S3 policy. Review weight/voice redistribution rights before publishing a model package.

## Developer commands

The CLI remains available for headless development. Set `LEARNABLE_API_URL` to the HTTPS API base including `/api/v1`. Pair by importing a web registration using `pair --agent-id ... --expires-at ...`; the token is requested through a hidden prompt. `run --model-dir ...` uses the separate runtime bridge; pass `--runtime-exe` for a packaged runtime. Source-mode runs can use the same reviewed Python environment for the runtime launcher. The legacy local `--adapter-dir`/`--adapter-sha256` mode is retained for developer testing and runs in a child process as well.

```powershell
python -B tests/run_tests.py
# In the separate Backend-LearnAble repository: dotnet build LearnAble.BE.sln
# In Backend-LearnAble: dotnet test tests/LearnAble.Tests/LearnAble.Tests.csproj --filter "FullyQualifiedName~LocalTts|FullyQualifiedName~TtsClient|FullyQualifiedName~MaterialApi"
```

Tests mock network/model operations, validate failure and lease behavior, and include an offscreen Qt tray startup test when Qt/Windows is present. `scripts/gpu_smoke.py` explicitly runs the real local GPU adapter against cached artifacts; it is separate from the unit suite. A short smoke success does not prove the proposed 4 GB minimum across page lengths or establish pronunciation quality.

Implementation references: [Qt tray API](https://doc.qt.io/qtforpython-6/PySide6/QtWidgets/QSystemTrayIcon.html), [PyInstaller runtime paths](https://pyinstaller.org/en/stable/runtime-information.html), [Inno portable compiler notes](https://jrsoftware.org/inno-setup/documentation/topic_technotes.htm), [VieNeu system requirements](https://docs.vieneu.io/vi/docs/getting-started/system-requirements/). Upstream system requirements cover several model/runtime families; they are not a benchmark for this LearnAble adapter.

## Shared scenario support (Agent 0.3.3)

Desktop and CLI workers using RuntimeAdapter advertise jobTypes: ["ExamPaperScenario"] on the worker heartbeat before each claim, while preserving GPU/protocol metadata. Pairing alone sends no support capability. The SDK adapters and smoke adapter do not advertise scenario support.

Scenario jobs use paperId and may have slideId: null. The worker checks the claimed modelId/modelVersion before inference, forwards text/voice/speed/language unchanged, and uses the supplied jobId/lease for heartbeat, upload and complete. Backend compatibility and source revision/hash checks remain authoritative. Monitor accepts ExamPaperScenario and the legacy display alias ExamScenario. Sanitized JOB_STARTED/JOB_COMPLETE/JOB_FAILED logs contain jobId, jobType, paperId and stage; text, credentials, leases and signed URLs are excluded.

Version 0.3.3 changes the controller only; the warm-runtime request protocol is unchanged. An installer built without ModelDir retains the installed model. Before installing an update, exit the agent, retain the previous installer and record the new installer SHA-256. After owner-approved installation, confirm the running version and lecturer/tts-agents heartbeat capability/model, then test scenario retry through Processing to Ready and page/question/option regression. Do not bypass backend compatibility checks or modify queued production records to force a claim. English still needs a matching backend QuestionVoices entry; changing the model does not rebind an existing queued job.

Run tests from the AI repository root: .venv/Scripts/python.exe -B tts-agent/tests/run_tests.py. Scenario fixtures in tests/test_scenario.py cover null slideId, heartbeat ordering/capabilities, runtime inputs and reuse, valid stub WAV completion, expired/lost lease, model mismatch, CLI startup, Monitor labels and sanitized logs. Stub tests do not prove GPU, S3 or production behavior.
