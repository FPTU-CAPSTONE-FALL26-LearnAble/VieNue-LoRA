# LearnAble — Single-Model Bilingual TTS
## Technical Specification

| Field | Value |
|---|---|
| Version | 1.1 — Proposed |
| Date | 2026-11-28 |
| Scope | FR-39 shared TTS; FR-55 local runtime; exam-question audio |
| Architecture decision | Single Model Multi-Language (VI/EN) |
| Status | Design; compatibility and quality gates pending |

## 1. Context and objectives
LearnAble supports learning and examinations for visually impaired students. Existing Vietnamese TTS reads English with an accent that is difficult to understand. Improve English intelligibility without losing Vietnamese pronunciation or the Ngọc Huyền voice, and without requiring a second deployed TTS backbone or paid TTS service. Training runs on Kaggle; inference runs on lecturer devices. Generate and approve exam audio before an exam, store finalized audio in private S3, and let students play authorized audio without local model inference during the exam.

### 1.1 Confirmed baseline (user-reported)
- VieNeu-TTS 0.3B notebook backbone; exact model repository/revision still to inspect.
- Dataset: `pnnbao-ump/ngochuyen_voice` (Ngọc Huyền).
- LoRA rank 16, alpha 32, dropout 0.05; 3 epochs, FP16, notebook mode `full`.
- Kaggle T4 ×2 available; only GPU 0 used. Saved run reported successful, duration 1h48m.
- FastAPI deployed checkpoint is not yet verified against notebook output. Successful training does not establish audio quality, export compatibility or deployed checkpoint identity.
- Earlier handoff dated 2026-11-05 describes an exploratory Vietnamese dataset `ngoctrinh1209/vietnamese-tts`, Colab and legacy encoder resampling to 16 kHz. These are historical context, not the confirmed training configuration. Use Ngọc Huyền for replay.
- New English source selected: LJ Speech v1.1. No commercial Enhanced model; no second English engine in release.

### 1.2 Scope boundaries
In scope: compatibility audit, dataset curation, replay-based adaptation, checkpoint evaluation, local inference optimization, language-aware API, exam-question audio generation/approval and integration tests. Reuse existing backend contracts when possible. Out of scope: STT training, real-time assistant, full exam engine redesign, paid TTS, training a foundation model from scratch, guaranteed code-switching without testing. Existing learning-material and shared TTS consumers must not regress; their UI redesign is not required.

## 2. Mandatory decision gates
| Gate | Evidence required | Pass / fail action |
|---|---|---|
| G0 — Inventory | Base repository + revision, adapter config, trainer code, meaning of `full`, trainable parameter count, tokenizer/normalizer/codec, deployed artifact hash | Backup VI checkpoint and reproduce baseline; stop if provenance cannot be established |
| G1 — English feasibility | Generate EN using current base and adapted checkpoint with suitable English reference if supported; inspect English text path, audio encoding and speaker/reference conditioning | If viable, try small replay experiment; if English representation unsupported or unintelligible with no credible remediation, stop legacy training and evaluate a verified open bilingual VieNeu backbone |
| G2 — Smoke test | Finite loss, valid audio, no OOM, correct VI/EN pairing, verified speaker conditioning | Proceed only if viable; do not treat loss alone as success |
| G3 — Quality | Held-out VI/EN metrics and listening tests meet agreed thresholds | Select best validation checkpoint; rollback or revise otherwise |
| G4 — Deployment | Target hardware benchmark, offline inference, API and exam integration tests | Release one approved model package only |

Fallback must remain single-model: evaluate an open bilingual VieNeu release (e.g. v2/v3 Turbo if verified suitable). Check license, model card, trainer and hardware independently. Do not assume old adapter or codec tokens can migrate. Re-encode raw audio and train a fresh adapter if necessary. Do not replace production VI model before approval.

## 3. Architecture
```mermaid
flowchart TD
  VI[Ngoc Huyen VI data] --> P[Curate and preprocess]
  EN[LJ Speech EN data] --> P
  P --> T[Kaggle LoRA with replay]
  B[Backbone and backed-up VI checkpoint] --> T
  T --> E[Quality and regression evaluation]
  E --> O[Compatible export or quantization]
  O --> M[Versioned model artifact]
  M --> R[Lecturer local FastAPI runtime]
  UI[Lecturer UI] --> R
  R --> Q[Language and voice resolution / queue / cache]
  Q --> S[Single VieNeu engine]
  S --> A[Audio preview]
  A --> BE[.NET 8 approval and upload API]
  BE --> ST[Private S3 audio]
  ST --> U[Authorized student playback]
```
Browser-to-local-runtime integration is a proposed topology: validate existing transport, HTTPS/mixed-content, CORS and local network permission behavior before committing. Never assume cloud .NET can reach lecturer localhost. If browser access is unsuitable, evaluate a local desktop bridge or local agent making outbound authenticated requests. No public exposure of lecturer inference port.

## 4. Dataset specification
| Source | Purpose | Selection |
|---|---|---|
| https://huggingface.co/datasets/pnnbao-ump/ngochuyen_voice | VI experience replay and voice retention | Verified clean subset from original train split |
| https://keithito.com/LJ-Speech-Dataset/ | EN adaptation, single female American English narrator | Clean subset; normalized transcript checked against spoken audio |
| https://huggingface.co/datasets/jpalgo/lj-speech-original | Candidate parquet mirror | Verify live schema, revision, provenance and audio equivalence before use |
| LearnAble authored exam sentences | Independent domain evaluation | VI/EN and optional mixed sentences; training only if paired with consented recordings |

LJ Speech is a public-domain-in-US corpus according to its publisher; verify applicable rights, mirror provenance, voice usage and Ngọc Huyền dataset terms before training or redistributing weights. Do not assume commercial permissions. Listen to at least 20 representative clips per source; assess clarity, speed, background noise, alignment and clipping. LJ Speech is audiobook narration, not a guaranteed optimal instructional voice. Do not synthesize reference training labels from an unverified TTS engine.

### 4.1 Data preparation
- Record source revision, original ID, speaker, language, duration, checksum and split; preserve originals.
- Prefer 3–10 second clips for initial experiment, mono; actual sample rate and codec must follow inspected trainer. Do not hard-code legacy 16 kHz if backbone differs.
- Reject empty/mismatched transcripts, corrupt audio, severe noise/clipping and language mismatches; preserve accents, punctuation and negation. Use English normalized transcript only when matching audio.
- Split by source utterance/book/chapter where available; group duplicates and near-duplicates; fixed seed 42 proposed. Keep train/validation/test disjoint; avoid reusing held-out examples in replay. If previous VI split cannot be reconstructed, use fresh independent VI regression prompts and disclose historical leakage risk.
- Manifest is internal interchange, not assumed trainer schema: `id,audio_path,text,language,speaker_id,duration_seconds,source,source_revision,split,sha256`.
- Inspect trainer before adapting manifest and codec encoding. Verify multi-speaker/reference conditioning; if unsupported, do not blindly mix Ngọc Huyền and LJ voices into one single-speaker trainer.
- Use streaming/subsets where supported. Persist manifests, encoded data and rejected-record reports outside ephemeral Kaggle storage. Keep private data private.

### 4.2 Experiment plan (proposed budgets)
| ID | Training | VI | EN | Purpose |
|---|---|---:|---:|---|
| E0 | No training | 0 | 0 | Base and current VI checkpoint baseline, including EN reference if supported |
| E1 | 1 epoch maximum | 120 | 80 | Pipeline smoke test |
| E2 | 1 epoch initially | 300 | 200 | Replay adaptation |
| E3 | 1–2 epochs | 600 | 400 | Expand only if E2 promising |
| E4 | Optional matched budget | 250 | 250 | Compare 50/50 replay against E2 |

Counts are starting estimates, excluding validation/test. Target 60:40 VI:EN by audio duration or encoded token budget; inspect actual lengths and adjust. If insufficient VI data, avoid excessive duplication and document effective sampling. E4 is optional; skip unnecessary training. Use same fixed evaluation set and comparable training budget for comparisons. Do not claim these sample counts can teach a new language from scratch.

## 5. Fine-tuning strategy
- Continue from a COPY of compatible existing adapter only after G0/G1. Freeze base weights and confirm trainable parameter report; if mode `full` actually updates backbone, revise strategy and document.
- Initial LoRA r16/alpha32/dropout0.05, FP16, GPU0; keep original target modules. Start LR 2e-5; test up to 5e-5 if justified. Batch size 1 initially; gradient accumulation 8 proposed; verify trainer support. One short run first, checkpoint periodically, evaluate and early stop based on bilingual validation, not training loss alone.
- Experience replay reduces but does not eliminate catastrophic forgetting. Monitor VI voice and pronunciation, not just CER. Do not train English-only on the production adapter. Reset optimizer/scheduler for a new adaptation stage unless deliberate resume is justified.
- Keep LoRA first (known successful setup). QLoRA is optional only if supported and memory limits justify it; it is not an inference quantization guarantee. T4 ×2 is not a single 32 GB GPU; do not add DDP unless measured need.
- Persist base ID/revision, adapter files, tokenizer/codec configs, seed, dataset manifest/hash, code commit, train config, loss curves, GPU peak and evaluation output. Preserve v1 VI immutable; use separate experiment paths. Select by validation; final test once on frozen selected model.

## 6. Local inference and optimization
- One loaded VieNeu backbone and one effective bilingual weight set; voice presets/reference assets may differ by language but must not instantiate separate backbones. No adapter switching required for final design.
- Lazy initialization; single inference worker and concurrency 1 by default; bounded queue, timeouts and cancellation. Ensure no duplicate model copies from multiple FastAPI workers.
- Hardware detection, explicit supported device/precision selection, clear error if insufficient memory; CPU fallback only when demonstrated compatible. Limit CPU threads on weak machines. Do not assume lecturer has NVIDIA GPU.
- Benchmark native runtime first, then compatible quantized/export format (GGUF/ONNX/INT8/INT4 as applicable). Validate quality after each change; codec/vocoder must also be accounted for. Do not assume successful export.
- 0.3B parameters alone imply roughly 600 MB FP16 backbone weights (decimal, theoretical); full runtime memory includes codec, activations, framework, buffers and OS. Training data size does not directly increase inference weights if architecture unchanged.
- Cache key: SHA256 of canonical text + resolved language + voice ID/revision + speed + format + model artifact version + normalizer version + synthesis settings. Cache scoped by authorized exam/tenant; atomic writes; invalidate on text/config/model changes. Do not share confidential questions across tenants. No plaintext question logging by default.
- Measure on actual target devices (CPU-only office PC and available GPU PC, including RTX 3050 8GB if available). Record CPU/RAM/GPU/VRAM/OS, cold/warm latency, peak RAM/VRAM, RTF and package size. Minimum supported hardware is pending measurement.

## 7. API contract (proposed; adapt existing routes)
### 7.1 Local API
| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness without loading model |
| GET | `/api/v1/tts/capabilities` | Readiness, model version, supported languages/voices/devices/formats |
| POST | `/api/v1/tts/generate` | Enqueue a single question/option audio generation |
| GET | `/api/v1/tts/jobs/{jobId}` | State, progress, result or error |
| GET | `/api/v1/tts/jobs/{jobId}/audio` | Authorized preview/download of successful result |
| POST | `/api/v1/tts/jobs/{jobId}/cancel` | Cancel pending/running job (cooperative) |

Example request (IDs illustrative):
```json
{"questionId":"q-001","contentVersion":"v3","text":"Which statement is NOT correct?","language":"en","voiceId":"en_default","speed":1.0,"format":"wav"}
```
`language`: vi/en required for MVP, `auto`/`mixed` optional only after validation. Never translate question text. `voiceId` must be valid for language, resolved to verified preset; defaults via capabilities. Speed range proposed 0.75–1.5, default 1.0; verify implementation and intelligibility. WAV MVP. Validate nonempty text, max 4000 characters proposed, IDs, authorization and queue limit. Segment longer content deterministically without changing meaning. API fields are application contract, not claimed VieNeu SDK options. No modelId selection required; return modelVersion for traceability.

HTTP 202 example:
```json
{"jobId":"job-001","status":"queued","modelVersion":"v2-bilingual-candidate","cacheHit":false}
```
Job states: queued → running → succeeded/failed/cancelled; running may enter cancelling. Succeeded result includes audio path/endpoint, durationSeconds, sampleRate, SHA256, resolvedLanguage, voiceId, modelVersion and contentVersion. Cache hit may return a completed job. Never return local absolute filesystem paths. Errors: 400/422 invalid request, 401/403 unauthorized, 404 not found, 409 stale content/version, 429 queue full, 503 model unavailable/insufficient resources; stable error codes and safe message. Do not silently switch language or engine.

### 7.2 Backend and exam lifecycle
Use existing .NET 8 question/approval endpoints if present; otherwise propose draft upload, approve and retrieve endpoints after inspecting repository. Lecturer owns generation rights; student only retrieves approved audio within permitted exam scope. Generate question stem and each option independently where options are shuffled, keyed by stable option ID, not display order. Render option labels according to current order; prevent stale audio after question edits. On approval verify question revision and audio checksum, mark approved atomically, persist model version, voice, language, speed, storage key and approval actor/time. Private S3 with scoped short-lived signed URLs; no static cloud credentials in lecturer client. Access checks before URL generation; avoid exposing answer keys and unpublished exams. Student playback must not invoke synthesis. Missing, unapproved, stale or invalid required audio must block publication with an accessible error identifying affected items (AC12); no silent inaccessible exam. Do not change exam timing, answer saving or submission behavior.

## 8. Evaluation protocol and release criteria
Create independent 200 prompts: 100 VI (30 ordinary, 20 technical, 20 numbers, 30 exam), 80 EN (50 exam, 30 terminology), 20 mixed optional diagnostic. Include NOT/EXCEPT, không đúng/ngoại trừ, quantities, option labels, dates and homographs. Use paired samples with identical text, speed and appropriate reference; assess blind/randomized listening where possible. Collect consent and anonymize feedback from target users. Use ASR-based WER/CER as proxy only, with fixed recognizer and normalization; manually verify critical words, accent, omissions, and inserted text. Report MOS and listener count; speaker similarity via listening or consistent metric. Compare old checkpoint, base, candidate and quantized artifact.

| AC | Requirement | Verification |
|---|---|---|
| AC01 | One active TTS backbone, no paid endpoint | Runtime inventory/offline test |
| AC02 | VI and EN intelligible with appropriate voices | Held-out listening + WER/CER; EN WER target ≤5% or agreed improvement from baseline |
| AC03 | VI retained | CER increase ≤1 percentage point, MOS drop ≤0.3 proposed; preserve Ngọc Huyền identity via listening |
| AC04 | No critical omissions/insertions in tested exam prompts | 100% manually checked critical words and numbers on test set |
| AC05 | Language API and validation | Contract tests VI/EN, invalid language, invalid voice/speed, empty text |
| AC06 | Queue and cache safe | Concurrent requests, dedup, version invalidation, cancel, OOM recovery |
| AC07 | Local resource fit | No OOM on agreed minimum machine; record peak RAM/VRAM and latency; RTF ≤1 aspirational, not hard release gate for pre-generation |
| AC08 | Approved audio stored and access-controlled | Private S3, stale edits, ownership, signed URL and unauthorized tests |
| AC09 | Student playback independent of lecturer | Shut down lecturer runtime and test exam playback |
| AC10 | Rollback and reproducibility | Restore immutable VI artifact; reproduce candidate config and hashes |
| AC11 | Voice/speed config and existing callers preserved | Regression integration tests |
| AC12 | Exam audio completeness before publication: 100% of required question stems and answer options have approved, playable audio matching their current content revision; block publication when any required audio is missing, unapproved, stale or invalid | Test complete VI/EN and mixed-language exams (separate VI/EN questions); remove, invalidate or edit an audio item and verify publication is blocked with an accessible error identifying the affected item; regenerate and approve, then verify publication succeeds |

All numeric quality targets are proposed, not achieved. Agree thresholds and target hardware before formal release. Mixed-language is optional extension unless product owner confirms mandatory; test and advertise only verified capabilities. A candidate that fails critical-word accuracy must not be used for exams regardless of average score. Manual lecturer review remains required.

## 9. Risks and mitigation
| Risk | Mitigation |
|---|---|
| 0.3B English frontend/backbone unsuitable | G1 and limited experiments; bilingual VieNeu fallback without second runtime model |
| Voice mixing/forgetting | Speaker-conditioning audit, replay, low LR, validation, immutable rollback |
| Kaggle quota/session loss | Small experiments, persist artifacts regularly, no unnecessary DDP |
| CPU/VRAM limits | Measure before claim; compatible optimization, single worker, pre-generation |
| Quantization degrades speech | Paired evaluation and reject bad exports |
| Confidential exam leakage | Local inference, scoped private cache, authenticated storage, no question logs |
| Browser/local transport blocked | Integration spike, secure local bridge alternative |
| Rights unclear | Gate on source/voice/redistribution permissions |

## 10. Agent execution instructions
1. Read actual repository and notebook before editing. Identify existing .NET/FastAPI contracts and deployment config; do not invent CLI flags or training manifest schema.
2. Implement G0/G1 first and report evidence. Never overwrite the successful checkpoint. Do not launch full training before compatibility and data checks.
3. Make small reproducible commits; add tests and document commands/config. Do not claim runs were performed if not executed.
4. Follow companion WBS IDs and gates. Keep assumptions explicit; do not add commercial models or a second TTS backbone without user approval.
5. Deliver notebook/scripts, manifests, artifact metadata, benchmark report, API tests, integration docs and rollback instructions. Secrets stay in environment/secret store.

## 11. Sources and open decisions
Basis: user-reported 0.3B training configuration in conversation (2026-11-28); `LearnAble_VieNeu_TTS_Agent_Context.md` dated 2026-11-05 for FR-39 and historical pipeline; user-selected LJ Speech and single-model architecture. Source links above are references to inspect, not fresh live verification. Open: exact base revision, FastAPI loaded checkpoint, trainer multi-speaker/language support, actual dataset availability/rights, minimum lecturer hardware, existing API topology, thresholds and mixed-language requirement. No code execution, training, listening or deployment has been performed as part of this specification.
