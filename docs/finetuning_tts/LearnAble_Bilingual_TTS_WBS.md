# LearnAble — Bilingual TTS Work Breakdown Structure

**Version:** 1.0 (proposed) · **Date:** 2026-11-28  
**Companion:** `LearnAble_Bilingual_TTS_SPEC.md`  
**Goal:** One VieNeu TTS model supporting VI/EN, preserving Ngọc Huyền voice and fitting resource-constrained lecturer devices.  
**Baseline:** VieNeu 0.3B, Ngọc Huyền dataset, LoRA r16/alpha32/dropout0.05, FP16, 3 epochs, T4 GPU0, user-reported successful run 1h48m. FastAPI deployed artifact not verified.

## 1. Planning conventions
- P0: mandatory blocker/release requirement; P1: important; P2: optional improvement.
- Status: see §1A (updated 2026-12-01). Existing Vietnamese training is a baseline, not a completed bilingual task.
- Effort is estimated hands-on engineering hours for one developer, not elapsed calendar time; GPU runs separately consume variable Kaggle time/quota. Estimates are assumptions, not commitments.
- IDs are local planning IDs, not assigned Jira tickets. Map to existing FR-39/FR-55 and exam-question work items after verifying backlog; no Jira changes made.
- Gates G0–G4 correspond to companion spec. Never overwrite original VI checkpoint.

## 1A. Status update — 2026-12-01
Legend: ✅ Done · 🟡 Partial · ⛔ Blocked · ⬜ Not started. Evidence: `docs/finetuning_tts/G0_G1_report.md`.

**Gates:** G0 🟡 (training provenance verified; off-device backup + deployed hash pending) · G1 🟡 (text path OK; E0 audio not run; decision pending) · G2–G4 ⬜.

| ID | Status | Note / evidence |
|---|---|---|
| 1.1 | ✅ | Base `VieNeu-TTS-0.3B@4c4056e` (Qwen3, VI-only). Actual trainer = Kaggle V9 script (`scriptVersionId 366938141`): `full` = LoRA, 3 epochs, all data, fp16. 6.42M/250.5M trainable (2.56%). Commits 8a178fb, aeba404 |
| 1.2 | 🟡 | V9 output downloaded to `finetune/output/kaggle_v9/` with `SHA256SUMS` verified (adapter `ff93e9d4…`). S3 upload via CLI denied (`learnable-terraform` has no `s3:PutObject`), so it is being uploaded manually. Restore test pending. Commit 547dd1b |
| 1.3 | ⛔ | Need the deployed agent manifest/cache to compare hashes. `adapter_config` has `revision: null` → pin the base revision |
| 1.4 | 🟡 | sea-g2p emits English IPA; tokenizer 0 UNK. Training has no reference while inference prepends one, a speaker-conditioning risk. Encoding unchanged |
| 1.5 | ⬜ | E0 (base vs V9 on the 200 prompts, incl. EN) not run → G1 decision pending |
| 2.1 | ⬜ | Rights not verified (Ngọc Huyền adapter declared CC BY-NC 4.0) |
| 2.2 | ⬜ | Listening not done |
| 2.3 | 🟡 | `finetune/bilingual/build_manifest.py` + tests (seed 42, sha256, LJ grouped by chapter). Not run on real data |
| 2.4 | ⬜ | After G1. V9's text filter drops digits/acronyms, so it must be redesigned for EN |
| 2.5 | 🟡 | `finetune/bilingual/replay_sampler.py` + tests (60:40 by duration, no oversampling). Not run on real data |
| 4.1 | 🟡 | `finetune/bilingual/eval/eval_prompts.jsonl` (100 VI / 80 EN / 20 mixed, critical words tagged). Needs human review |
| WP3, 4.2–4.5, WP5, WP6, WP7 | ⬜ | Not started. 6.1 can start in parallel |
| WP8 | ⬜ | Conditional. Recommended to evaluate VieNeu-TTS-v2 alongside E0 |

## 2. WBS hierarchy and task register

### WP1 — Inventory and feasibility (G0/G1)
| ID | Task | Depends on | Priority | Hours | Deliverable / Definition of Done |
|---|---|---|---|---:|---|
| 1.1 | Inspect notebook, repo and training config | — | P0 | 2 | Exact base ID/revision, `full` meaning, trainable params, tokenizer/codec and LoRA target modules recorded |
| 1.2 | Backup Vietnamese checkpoint | 1.1 | P0 | 1 | Immutable external artifact, checksum and restore test |
| 1.3 | Audit FastAPI model loading | 1.1 | P0 | 2 | Runtime model path/version/hash compared with notebook; differences documented |
| 1.4 | Audit English frontend and speaker conditioning | 1.1 | P0 | 3 | Text normalization, encoding, reference voice behavior and trainer support tested |
| 1.5 | Baseline generation and feasibility gate | 1.2,1.3,1.4,4.1 | P0 | 3 | Base/current VI English and Vietnamese samples, findings; G0/G1 decision |

**Subtotal: 11 h.** G1 fail → stop legacy training; evaluate verified bilingual VieNeu alternative under conditional WP8. No second deployed backbone.

### WP2 — Dataset preparation
| ID | Task | Depends on | Priority | Hours | Deliverable / Definition of Done |
|---|---|---|---|---:|---|
| 2.1 | Verify LJ Speech and Ngọc Huyền source/access/rights | 1.1 | P0 | 2 | Source revisions, license/consent/provenance notes; blockers resolved before use |
| 2.2 | Load and listen to representative samples | 2.1 | P0 | 2 | ≥20 per source, audio/transcript/speaker quality report |
| 2.3 | Curate data, deduplicate and split | 2.2 | P0 | 3 | Reproducible manifest, disjoint splits, rejection report and seed |
| 2.4 | Implement compatible preprocessing/encoding | 1.4,2.3 | P0 | 4 | Correct audio format and codec; trainer schema verified, smoke encoding successful |
| 2.5 | Build replay sampling | 2.4 | P0 | 2 | Initial 60:40 VI:EN duration/token budget, E1/E2 subsets, counts and hours logged |

**Subtotal: 13 h.** WP2 can overlap WP1 except dependencies; do not encode against unverified codec.

### WP3 — Kaggle bilingual adaptation (G2)
| ID | Task | Depends on | Priority | Hours | Deliverable / Definition of Done |
|---|---|---|---|---:|---|
| 3.1 | Reproduce training environment | 1.5,2.5 | P0 | 2 | Versions, GPU0, FP16, seed, memory tracking, persistent output path |
| 3.2 | Resume cloned adapter with replay | 3.1 | P0 | 3 | Original immutable; r16/alpha32/dropout .05; verified frozen backbone and new stage config |
| 3.3 | Run E1 smoke test | 3.2 | P0 | 2 | 120 VI + 80 EN proposed, finite loss, valid audio, no OOM; G2 |
| 3.4 | Run E2 controlled experiment | 3.3,4.2 | P0 | 3 | 300 VI + 200 EN proposed; loss/checkpoints/memory and validation results persisted |
| 3.5 | Expand E3 or compare E4 only if needed | 3.4,4.3 | P2 | 3 | Evidence-based experiment, matched comparison budget documented |
| 3.6 | Package best adapter/checkpoint metadata | 4.4 | P0 | 2 | Version, checksums, source revision, config, manifest and reproducibility record |

**Subtotal: 12 h core + 3 h optional.** Actual GPU hours unknown; previous VI run is not a reliable duration estimate for bilingual training. Stop when quality gate fails without credible improvement or when target reached.

### WP4 — Evaluation and catastrophic forgetting prevention (G3)
| ID | Task | Depends on | Priority | Hours | Deliverable / Definition of Done |
|---|---|---|---|---:|---|
| 4.1 | Author independent evaluation prompts | — | P0 | 3 | 100 VI, 80 EN, 20 mixed diagnostic; critical words and numbers tagged |
| 4.2 | Build evaluation harness | 1.5,4.1 | P0 | 4 | Fixed ASR normalization, WER/CER, RTF and audio manifest; validation separate from final test |
| 4.3 | Assess E1/E2 validation and forgetting | 3.3,4.2 | P0 | 3 | Paired VI retention/EN improvement, voice consistency, listener feedback; iterate or stop |
| 4.4 | Select model and final held-out evaluation | 3.4,4.3; 3.5 if run | P0 | 3 | Selected by validation; final test and human review; G3 decision |
| 4.5 | Prepare experimental report | 4.4,5.4 | P1 | 3 | Tables, methods, actual measurements, limitations, no fabricated results |

**Subtotal: 16 h.** Agree thresholds before formal release; proposed VI CER increase ≤1 pp, MOS drop ≤0.3, critical-word accuracy 100% on test set; EN WER target ≤5% or agreed baseline-relative improvement. Mixed is diagnostic unless required.

### WP5 — Runtime optimization and packaging
| ID | Task | Depends on | Priority | Hours | Deliverable / Definition of Done |
|---|---|---|---|---:|---|
| 5.1 | Build single-engine model manager | 1.3 | P0 | 3 | Lazy load, one backbone/worker, version identity and readiness |
| 5.2 | Device detection and resource controls | 5.1 | P0 | 3 | Supported CPU/GPU path, bounded concurrency, errors and thread limits |
| 5.3 | Evaluate compatible export/quantization | 3.6 | P1 | 4 | Native baseline and supported optimization trial; reject unsupported/low-quality formats |
| 5.4 | Hardware benchmark + quality regression | 5.2,5.3 | P0 | 4 | Actual target devices, peak RAM/VRAM, cold/warm latency, RTF, package size and paired quality |
| 5.5 | Package and version release artifact | 5.4,4.4 | P0 | 3 | One model package, dependency lock, checksums, offline smoke test and rollback |

**Subtotal: 17 h.** If optimization unsupported, document it and benchmark native artifact; release only if it fits agreed hardware.

### WP6 — FastAPI and LearnAble integration
| ID | Task | Depends on | Priority | Hours | Deliverable / Definition of Done |
|---|---|---|---|---:|---|
| 6.1 | Inspect existing API/UI and local connectivity | 1.3 | P0 | 3 | Contract mapping, browser HTTPS/CORS/local bridge decision |
| 6.2 | Implement capabilities and language-aware generation | 5.1,6.1 | P0 | 4 | vi/en, validated voice/speed, model version, no model switch, tests |
| 6.3 | Implement bounded job queue and cache | 6.2 | P0 | 4 | Job status/cancel, concurrency, scoped cache, version invalidation and error tests |
| 6.4 | Integrate .NET approval/private S3 storage | 6.1,6.3 | P0 | 5 | Revision-checked upload and approval, metadata/checksum, authorization and signed URLs; AC12 completeness check before exam publication |
| 6.5 | Integrate lecturer UI preview and regenerate | 6.2,6.4 | P0 | 4 | VI/EN selection, preview, approval, accessible status/errors |
| 6.6 | Integrate student playback | 6.4 | P0 | 3 | Approved version playback, stable option IDs under shuffle, no synthesis during exam |
| 6.7 | Optional batch/auto/mixed extension | 6.3,4.4 | P2 | 4 | Only verified capabilities advertised; deterministic segmentation and tests |

**Subtotal: 23 h core + 4 h optional.** Reuse existing APIs and authorization; actual scope may shrink after audit.

### WP7 — System testing and handover (G4)
| ID | Task | Depends on | Priority | Hours | Deliverable / Definition of Done |
|---|---|---|---|---:|---|
| 7.1 | End-to-end functional regression | 5.5,6.5,6.6 | P0 | 4 | VI/EN, preview/regenerate/approve/playback, old FR-39 callers and exam flow preserved |
| 7.2 | Failure, security and accessibility tests | 7.1 | P0 | 4 | Stale version, unauthorized access, queue saturation, missing audio, runtime offline, shuffled options and keyboard/screen-reader checks; AC12 publication gate for missing/unapproved/stale/invalid required audio, then regenerate/approve and retry |
| 7.3 | Release acceptance and rollback drill | 7.2,4.5 | P0 | 2 | AC01–AC12 evidence; G4 approval, rollback tested |
| 7.4 | Documentation and capstone demo | 7.3 | P1 | 3 | Install/run guide, API examples, architecture, benchmark report and demo script |

**Subtotal: 13 h.** No release if exam-critical content errors or access-control defects remain.

### WP8 — Conditional fallback (only if G1/G2/G3 fails)
| ID | Task | Depends on | Priority | Hours | Deliverable / Definition of Done |
|---|---|---|---|---:|---|
| 8.1 | Verify open bilingual VieNeu candidates | Failed gate | P0 conditional | 3 | Model card/license, language, hardware, reference voice and trainer comparison |
| 8.2 | Benchmark candidate before training | 8.1,4.1 | P0 conditional | 3 | Baseline VI/EN, voice clarity and memory; decision to adapt or use pretrained |
| 8.3 | Rebuild compatible data/adapter pipeline if required | 8.2,2.3 | P0 conditional | 5 | Fresh compatible encoding and training config; no reuse of incompatible weights/tokens |

**Conditional subtotal: 11 h**, excluding reruns of WP3–WP7. Re-estimate affected tasks; do not double count unchanged work. If no compatible model meets constraints, report blocker and request scope decision; do not silently introduce a second TTS model.

## 3. Milestones and sequencing
| Milestone | Exit criteria | Tasks |
|---|---|---|
| M1 — Baseline safe | G0/G1; checkpoint backup, English/speaker feasibility | WP1 + 4.1 |
| M2 — Data ready | Rights, manifests, encoding and replay validated | WP2 |
| M3 — Training viable | G2 passed | 3.1–3.3 |
| M4 — Bilingual candidate | G3 passed, artifact preserved | 3.4–3.6 + WP4 quality tasks |
| M5 — Local deployable | Hardware fit, optimized/native package | WP5 |
| M6 — Exam integration | UI, API, S3, student playback tested | WP6 |
| M7 — Release | G4, report and rollback | WP7 |

```mermaid
flowchart LR
  A[WP1 audit] --> B[WP2 data]
  A --> H[WP5 runtime skeleton]
  A --> I[WP6 API spike]
  J[4.1 test prompts] --> A
  B --> C[WP3 smoke and train]
  C --> D[WP4 evaluation]
  D -->|pass| E[WP5 optimize/package]
  D -->|fail| F[WP8 fallback]
  F --> C
  H --> E
  I --> G[WP6 integration]
  E --> G
  G --> K[WP7 release]
```
Milestone dependencies are conceptual; detailed task register governs. Evaluation is iterative (4.3 after E1, update after E2); avoid circular scheduling. UI/API work may overlap training using mock engine, but final tests require approved artifact.

## 4. Effort summary
| Work package | Core hours | Optional hours |
|---|---:|---:|
| WP1 | 11 | 0 |
| WP2 | 13 | 0 |
| WP3 | 12 | 3 |
| WP4 | 16 | 0 |
| WP5 | 17 | 0 |
| WP6 | 23 | 4 |
| WP7 | 13 | 0 |
| Total | 105 | 7 |

Core = 105 hands-on hours; optional = 7; conditional fallback = 11 plus rework. At an assumed 6 productive engineering hours/day, core is about 17.5 developer-days, excluding GPU wait, recruitment/listening availability and review. Re-estimate after G1 and API inventory; no fixed deadline inferred.

## 5. Suggested Jira epics and deliverables
| Epic (proposed) | WBS | Output |
|---|---|---|
| [AI] VieNeu bilingual feasibility and data preparation | WP1–2 | Compatibility report, reproducible data manifest |
| [AI] Bilingual adaptation and retention evaluation | WP3–4 | Kaggle notebook, checkpoint, experiment report |
| [AI] Resource-efficient single-model local runtime | WP5 | Versioned model package, hardware benchmark |
| [BE/FE] Language-aware exam audio workflow | WP6 | API, UI, S3 approval/playback integration |
| [QA] Accessible exam audio validation and handover | WP7 | Test evidence, release and rollback docs |

## 6. Global Definition of Done
- Source changes reviewed; scripts/configs reproducible and pinned where practical; tests pass; no secrets or confidential exam text committed.
- Real experimental evidence attached, including failed runs and known limitations. No claims of English capability, CPU-only support or deployment before tests.
- Immutable VI baseline and final release artifact backed up; dataset rights documented.
- Single deployed model, Vietnamese retention, English intelligibility, critical-word correctness and approved playback satisfy agreed acceptance gates.
- Remaining blockers and deferred scope recorded; report includes infrastructure constraints and actual hardware results.

## 7. Immediate execution checklist
- [x] 1.1 Inspect exact backbone and trainer mode.
- [~] 1.2 Back up successful Ngọc Huyền checkpoint outside Kaggle. (local + SHA256 done; S3 copy and restore test pending)
- [ ] 1.3 Verify deployed FastAPI artifact.
- [~] 4.1 Prepare evaluation prompts. (draft generated; review pending)
- [~] 1.4–1.5 Test English feasibility and conditioning before training. (text path checked; E0 audio pending)
- [ ] 2.1–2.2 Verify and listen to LJ Speech and VI replay source.
- [ ] Decide G1; proceed with small E1 only if viable.

## 8. Assumptions and blockers
Planning is based on the conversation and historical handoff; exact repository, notebook and deployment source have not been inspected. All tasks and estimates are proposed, not performed. Dataset licensing, actual English support, speaker conditioning, target hardware and existing contracts remain open. No Jira items created. See SPEC for detailed acceptance criteria and API contract.
