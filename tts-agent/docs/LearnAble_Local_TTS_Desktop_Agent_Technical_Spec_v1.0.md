# LearnAble — Local TTS Desktop Agent
## Technical Specification v1.0 (Draft for implementation review)

**Ngày:** 2026-11-23  
**Dự án:** LearnAble — nền tảng học tập cho sinh viên khiếm thị  
**Phạm vi:** Desktop/Background TTS Agent cho giảng viên trên Windows  
**Trạng thái:** Proposed design; **chưa triển khai hoặc kiểm thử end-to-end**  
**Nguồn đối chiếu:** `CURRENT_IMPLEMENTATION_CONTEXT.md` (static source audit, 2026-11-23); `LearnAble_VieNeu_TTS_Agent_Context.md` (historical handoff); các quyết định kiến trúc trong hội thoại.  
**Tham khảo:** https://docs.vieneu.io/vi/docs/getting-started/system-requirements/

> **Phân loại:** **[EXISTING]** đã được xác nhận từ source audit; **[NEW]** cần phát triển; **[CHANGE]** cần sửa hoặc mở rộng; **[VERIFY]** cần kiểm chứng trên môi trường thực tế. Không hiểu các quyết định đề xuất là tính năng đã hoàn thành.

---

## 1. Mục tiêu và phạm vi

### 1.1 Mục tiêu

Cung cấp ứng dụng `LearnAble TTS Agent` cài qua Windows Installer (`.exe`), tự khởi chạy khi giảng viên đăng nhập Windows, hoạt động ở System Tray, nhận công việc tạo giọng đọc từ LearnAble Backend, dùng GPU NVIDIA của máy giảng viên để chạy **VieNeu-TTS-0.3B + LoRA adapter tương thích**, tạo WAV, upload qua S3 presigned URL, và trả kết quả để giảng viên nghe thử/chỉnh sửa/regenerate/approve trên web.

### 1.2 Quyết định kiến trúc đã chốt

1. **TTS only**; không triển khai STT, không microphone capture/transcription.
2. **Một Agent gắn với đúng một giảng viên tại một thời điểm**; một giảng viên có thể sở hữu nhiều thiết bị (giữ chính sách hiện có, tối đa 5 registration còn hiệu lực, trừ khi thay đổi sau).
3. **Windows Installer + System Tray + Auto Start** theo phiên đăng nhập Windows; không dùng Windows Service ở MVP.
4. **Local GPU inference**; không gửi text đến dịch vụ TTS cloud bên thứ ba.
5. **Backend .NET 8 là nguồn sự thật** về ownership, queue, lease, audio version và approval.
6. **Outbound HTTPS only**; Agent không mở inbound API/port, không kết nối trực tiếp PostgreSQL, không lưu AWS access key.
7. **Tách ứng dụng, AI runtime và model artifacts** để cập nhật độc lập.
8. **Dùng protocol TTS Agent hiện có** trước khi mở rộng endpoint.

### 1.3 Ngoài phạm vi MVP

- STT; realtime audio streaming; voice cloning tự phục vụ; fine-tuning trực tiếp trên máy giảng viên; multi-lecturer/shared-GPU worker; CPU/GGUF fallback chưa được kiểm chứng; tự động tạo bản dịch tiếng Anh; thay thế toàn bộ hệ thống TTS câu hỏi thi/assistant hiện dùng `ITtsClient`.
- Frontend redesign toàn diện; chỉ mô tả các điểm tích hợp cần có.
- QLoRA training là hướng R&D riêng; không phải điều kiện để Agent chạy inference.

## 2. Hiện trạng code và gap analysis

| Thành phần | Trạng thái | Ghi chú |
|---|---|---|
| Upload PDF và trích text từng trang | **[EXISTING]** | `LearningMaterialsController`, PdfPig; **không đồng nghĩa có OCR ảnh scan** |
| Chỉnh narration, generate/regenerate, batch, job status, preview, approve | **[EXISTING]** | `LocalTtsController` + `LocalTtsService` |
| Device register, heartbeat, claim, renew, upload-url, complete/fail | **[EXISTING]** | `TtsAgentsController` + device-token auth |
| Per-lecturer queue, idempotency, lease, source-hash check | **[EXISTING]** | PostgreSQL, một active job/device |
| Staging S3, backend verify/seal final WAV | **[EXISTING]** | `ILocalTtsStorage` dùng S3, kể cả khi `Storage:Provider=Local` |
| Runnable Windows GPU Agent | **[NEW]** | Chưa thấy trong repo được audit |
| Installer, tray, autostart, local model management | **[NEW]** | Chưa thấy trong repo được audit |
| One-time code pairing | **[CHANGE]** | Hiện tại `register` trả token một lần; chưa có code pairing desktop |
| Credential rotation / unattended reauthentication | **[CHANGE]** | Registration hiện có hiệu lực 8 giờ |
| Kaggle LoRA checkpoint | **[VERIFY]** | Có artifact lịch sử; chưa benchmark inference trên Windows |
| QLoRA training | **Not implemented** | Không được coi là chức năng sẵn có |

**Ranh giới quan trọng:** flow narration của PDF bằng device Agent **khác** flow server TTS cho câu hỏi thi/assistant qua `ITtsClient`. Không tự động chuyển các flow kia sang desktop Agent trong scope này.

## 3. Logical architecture

```mermaid
flowchart TB
  L[Lecturer — LearnAble Web] --> API[LearnAble .NET 8 API]
  API <--> DB[(PostgreSQL: materials, slides, jobs, devices, audio)]
  API <--> S3[(AWS S3: PDF, staging WAV, final WAV)]
  subgraph PC[Lecturer Windows PC]
    TRAY[System Tray UI / Lifecycle]
    ID[Pairing & Device Credential]
    WORKER[Job Worker / Lease Renew]
    MODEL[Model & Runtime Manager]
    GPU[VieNeu-TTS 0.3B + LoRA / NVIDIA GPU]
    WAV[WAV Validator / Temp Journal]
    TRAY --> ID
    TRAY --> WORKER
    WORKER --> MODEL --> GPU --> WAV
  end
  ID <-->|HTTPS outbound| API
  WORKER <-->|HTTPS outbound| API
  WAV -->|Presigned PUT HTTPS| S3
  API -->|Playback URL / approval| L
```

### 3.1 Backend responsibility

- Xác thực giảng viên và tenant/university; sở hữu material/slide/job.
- Tạo immutable generation snapshot (text, voice, speed, model identity), idempotency và queue.
- Cấp/thu hồi credential Agent; xác thực claim và lease.
- Cấp presigned PUT URL staging có thời hạn ngắn; kiểm tra WAV và seal sang final object key riêng.
- Quản lý trạng thái audio/version; chỉ giảng viên có quyền mới approve; sinh viên chỉ nghe bản đã publish.

### 3.2 Desktop Agent responsibility

- Khởi động theo Windows user session, System Tray, Pause/Resume/Exit.
- Pairing và lưu credential an toàn; báo online/capability/model version.
- Poll/claim job; renew lease xuyên suốt load model, inference, upload; xử lý cancel/failure.
- Kiểm tra driver/CUDA/VRAM/disk; tải và xác minh đúng runtime/model.
- Sinh WAV đúng contract; upload staging; gọi complete; cleanup file tạm.
- Ghi log kỹ thuật đã loại bỏ secret/text nhạy cảm; phục hồi crash ở mức an toàn.

## 4. Windows application packaging

### 4.1 Phương án MVP

- **Python Agent Controller + PySide6 (hoặc tương đương) cho System Tray**.
- **PyInstaller `--onedir`** cho controller; **Inno Setup** tạo `LearnAble-TTS-Setup.exe`.
- AI runtime PyTorch/CUDA, tokenizer/codec và model được quản lý như **runtime bundle/model artifacts riêng**. Đây là lựa chọn thiết kế, cần xác minh kỹ native DLL/packaging.
- Per-user installation ưu tiên; không đòi quyền Administrator để chạy hằng ngày.
- Chỉ một instance Agent cho mỗi Windows user; tránh hai worker tranh cùng device credential.

### 4.2 Bố trí dữ liệu

```text
%LOCALAPPDATA%\LearnAbleTTS\
  config\              # Non-secret configuration
  logs\                # Rotating redacted logs
  jobs\                # Journal + temporary WAV
  downloads\           # Partial downloads
  models\              # Versioned base/adapter/voice assets
  runtime\             # Versioned inference dependencies (nếu dùng)
```

`Program Files` (nếu installer dùng) chỉ chứa executable và tài nguyên bất biến; không ghi model/cache vào thư mục cần quyền admin. Credential lưu qua Windows Credential Manager/DPAPI, không ghi plaintext vào config, logs hoặc journal.

### 4.3 Startup/Shutdown

- Auto Start **sau khi user login**, không chạy trước khi có user session.
- Khởi động vào `Idle` nếu đã pairing và runtime đủ điều kiện; **không load model vào VRAM khi Idle**.
- Khi Pause: ngừng claim job mới; mặc định để job hiện tại hoàn thành rồi mới Paused.
- Khi Exit: ngừng claim; cố gắng báo fail/cancel hoặc release hợp lệ; nếu không thể thì chờ lease timeout phía backend.
- Khi restart: đối chiếu local journal với backend, **không tự complete job chỉ vì có WAV local**.

## 5. System Tray UX và state machine

### 5.1 Các trạng thái

`STARTING`, `PAIRING_REQUIRED`, `MODEL_SETUP_REQUIRED`, `IDLE`, `CLAIMING`, `LOADING_MODEL`, `GENERATING`, `UPLOADING`, `PAUSING`, `PAUSED`, `OFFLINE`, `ERROR`, `UPDATING`.

Trạng thái là **Agent UI/runtime state** đề xuất; **không thay thế** các job status backend hiện có (`PENDING`, `PROCESSING`, `UPLOADING`, `COMPLETED`, `CANCELLED`, `FAILED`).

### 5.2 Tray menu tối thiểu

- Status: Connected/Offline/Paused; lecturer/device label; model version; GPU readiness.
- `Open Dashboard`, `Pause/Resume`, `Check GPU`, `View Logs`, `Check for Updates`, `Unpair Device`, `Exit`.
- Không hiển thị token, presigned URL hoặc nội dung slide trong toast/log mặc định.
- Thông báo khi cần pairing, thiếu model, thiếu VRAM, job thất bại, hoặc update cần restart.

## 6. Device pairing, identity và ownership

### 6.1 Quy tắc ownership

- Một registration Agent có **một lecturer owner** và university scope; không cho Agent nhận job của lecturer khác.
- Nếu chuyển tài khoản: unpair/revoke, xóa credential local, rồi pair mới; không tái sử dụng credential cũ.
- Một lecturer có thể có nhiều Agent; backend quyết định job được claim bởi thiết bị nào, mỗi device chỉ một active job.
- Thiết bị bị revoke hoặc lecturer membership/security version không hợp lệ phải bị từ chối.

### 6.2 Phương án PoC — existing registration

1. Lecturer đăng nhập web bằng JWT hợp lệ.
2. Web gọi `POST /api/v1/tts-agents/register` với device name, AgentVersion, ModelVersion, Capabilities.
3. Credential trả về **một lần** và được nhập/cấp cho Agent qua kênh an toàn trong PoC.
4. Agent lưu token qua DPAPI/Credential Manager; dùng `Authorization: TtsAgent <token>`.
5. Agent heartbeat, claim, renew, upload, complete theo API hiện có.

**Rủi ro PoC:** việc copy/paste token có thể gây lộ secret; chỉ dùng cho thử nghiệm có kiểm soát.

### 6.3 Production pairing — **[CHANGE] đề xuất**

- Agent tạo pairing request với **random device secret/proof** và hiển thị one-time code; code không phải device token.
- Lecturer đăng nhập web, nhập code và **xác nhận tên thiết bị, university, thời hạn**.
- Backend ràng buộc pairing request với lecturer, dùng TTL ngắn (đề xuất 5 phút), single-use, rate limit và attempt cap; Agent poll trạng thái bằng proof không đoán được.
- Chỉ Agent giữ proof mới nhận credential; chống người khác nhập code trước và lấy token.
- Audit event: created/approved/claimed/expired/revoked; không log code/token thô.
- Cần thiết kế endpoint/schema mới sau khi rà soát backend; **không coi route pairing code là đã tồn tại**.

### 6.4 Credential lifetime

**[EXISTING]** Registration hiện hết hạn sau 8 giờ. Đây là blocker cho Auto Start/unattended operation dài hạn. **[CHANGE]** Cần quyết định một trong hai:

- MVP bảo thủ: pairing lại khi credential hết hạn (đơn giản nhưng UX kém); hoặc
- Production: short-lived access token + **rotating refresh credential**, revoke server-side, phát hiện reuse, ràng buộc device và lecturer; không cấp token vô hạn.

**Khuyến nghị:** PoC giữ nguyên 8 giờ; trước production triển khai rotation an toàn và kiểm thử logout/revoke/Windows restart. Cần xác minh chính sách an ninh trường học trước khi chốt TTL.

## 7. Existing API contract — integration mapping

### 7.1 Lecturer-facing APIs **[EXISTING]**

| Hành động | Route |
|---|---|
| TTS options | `GET /api/v1/lecturer/tts-options` |
| Slides | `GET /api/v1/lecturer/materials/{materialId}/slides` |
| Sửa text | `PATCH /api/v1/lecturer/slides/{slideId}/tts-text` |
| Generate / Regenerate | `POST /api/v1/lecturer/slides/{slideId}/audio/generate` / `regenerate` |
| Batch generate | `POST /api/v1/lecturer/materials/{materialId}/audio/generate` |
| Job / Batch | `GET /api/v1/lecturer/tts-jobs/{jobId}` / `tts-batches/{batchId}` |
| Cancel | `POST /api/v1/lecturer/tts-jobs/{jobId}/cancel` |
| Preview / Approve | `GET /api/v1/lecturer/slides/{slideId}/audio/{audioId}/playback-url` / `POST .../approve` |
| List / Revoke device | `GET /api/v1/lecturer/tts-agents` / `DELETE .../{agentId}` |

### 7.2 Agent-facing APIs **[EXISTING]**

| Hành động | Route | Auth |
|---|---|---|
| Register | `POST /api/v1/tts-agents/register` | Lecturer JWT |
| Device heartbeat | `POST /api/v1/tts-agents/heartbeat` | Device token |
| Claim | `POST /api/v1/tts-agents/jobs/claim` | Device token |
| Renew lease | `POST /api/v1/tts-jobs/{jobId}/heartbeat` | Device token + lease token |
| Request S3 PUT | `POST /api/v1/tts-jobs/{jobId}/upload-url` | Device token + lease token |
| Complete | `POST /api/v1/tts-jobs/{jobId}/complete` | Device token + lease token |
| Fail | `POST /api/v1/tts-jobs/{jobId}/fail` | Device token + lease token |

`Claim` trả text snapshot, model ID/version, voice, speed, lease token và lease expiry. Phải dùng đúng request/response DTO trong source, **không tự phát minh payload fields**. Chỉ voice cấu hình và synthesis speed `1` được backend hiện tại chấp nhận.

### 7.3 Backend changes cần đánh giá

- **P0 trước production:** pairing-code endpoints, secure credential rotation, model version registration/compatibility, cancel propagation (nếu API hiện tại chưa báo cancel cho Agent trong lúc inference).
- **P1:** device status/last seen chi tiết, update policy, orphan staging S3 cleanup, metrics/diagnostics.
- Không sửa backend nếu PoC có thể dùng API hiện tại; contract changes phải có migration và compatibility strategy.

## 8. Job execution and failure handling

### 8.1 Happy path

```mermaid
sequenceDiagram
  participant W as Lecturer Web
  participant B as .NET Backend
  participant D as PostgreSQL
  participant A as Windows Agent
  participant S as AWS S3
  W->>B: Generate slide / batch
  B->>D: Immutable audio snapshot + PENDING job
  A->>B: Claim (device token)
  B->>D: Ownership/model/source check + lease
  B-->>A: TextSnapshot, voice, speed=1, model version, lease token
  A->>A: Load compatible model + LoRA; synthesize; validate WAV
  loop While processing
    A->>B: Renew lease
  end
  A->>B: Request staging PUT URL
  B-->>A: Presigned HTTPS URL
  A->>S: PUT audio/wav
  A->>B: Complete (lease token)
  B->>S: Read + validate + seal immutable final WAV
  B->>D: Job COMPLETED; audio READY_FOR_REVIEW
  W->>B: Preview then Approve
  B->>D: APPROVED + published audio pointer
```

### 8.2 Lease and retries

- **[EXISTING]** Lease mặc định **180 giây**, tối đa **3 attempts**; job/lease token và source hash được kiểm tra khi complete.
- **[NEW]** Renew chạy độc lập với inference thread (không bị block khi PyTorch chạy lâu). Lập lịch renew sớm hơn expiry, có jitter; không hardcode 180 giây là giá trị vĩnh viễn.
- Không claim thêm job khi đang xử lý một job.
- Nếu mất lease, bị revoke, model mismatch hoặc source stale: **không upload/complete**, dọn WAV local theo retention policy và chờ backend retry/cancel.
- Nếu PUT thành công nhưng complete timeout: kiểm tra lease, retry complete có giới hạn và idempotency nếu backend hỗ trợ; không giả định hoàn tất.
- Nếu process crash/Windows shutdown: backend reclaim sau lease expiry; job hoàn tất trước đó không cần regenerate.
- Batch 30 slides: hoàn tất theo từng slide, phần chưa hoàn tất tiếp tục sau khi Agent trở lại; không coi batch là một transaction nguyên khối.

### 8.3 Error taxonomy đề xuất

`DEVICE_UNPAIRED`, `DEVICE_REVOKED`, `AUTH_EXPIRED`, `NETWORK_UNAVAILABLE`, `MODEL_MISSING`, `MODEL_VERSION_MISMATCH`, `MODEL_DOWNLOAD_FAILED`, `GPU_UNAVAILABLE`, `CUDA_INCOMPATIBLE`, `GPU_OUT_OF_MEMORY`, `INFERENCE_FAILED`, `INVALID_WAV`, `LEASE_EXPIRED`, `UPLOAD_FAILED`, `BACKEND_REJECTED`, `UNEXPECTED_ERROR`.

Mapping lỗi sang retryable/non-retryable cần theo **contract hiện có của `TtsFailRequest`** và chính sách queue; không retry vô hạn với lỗi cấu hình/model.

## 9. Model, inference và distribution

### 9.1 Model baseline

- **[EXISTING evidence]** Repo có LoRA scripts cho legacy `pnnbao-ump/VieNeu-TTS-0.3B`; Kaggle lịch sử có adapter và sample WAV. **Không suy ra** adapter tương thích với SDK default `v3 Turbo`.
- **[NEW]** Agent cần pin đúng base model revision, tokenizer, codec, voice/reference assets và adapter version; không tải `latest` không kiểm soát.
- **[VERIFY]** Chạy inference thực tế trên Windows, đo peak VRAM, startup/load time, thời gian synthesize, tiếng Việt, tiếng Anh (nếu yêu cầu sau), phát âm số/ký hiệu và chất lượng giọng.
- **Không mặc định** chuyển sang GGUF/ONNX hoặc QLoRA; các dạng lượng tử hóa cần benchmark và chứng minh tương thích với adapter.

### 9.2 Model manifest đề xuất

```json
{
  "schema_version": 1,
  "model_id": "learnable-vieneu-0.3b",
  "model_version": "<release-version>",
  "base_model": "pnnbao-ump/VieNeu-TTS-0.3B",
  "base_revision": "<pinned-revision>",
  "adapter_revision": "<pinned-revision>",
  "runtime_version": "<compatible-runtime>",
  "files": [
    {"path": "<artifact-path>", "sha256": "<verified-sha256>", "size_bytes": 0}
  ]
}
```

Ví dụ trên chỉ là **schema minh họa**, không phải manifest thật. Các placeholder phải được thay bằng giá trị xác minh từ artifact. Manifest nên được phân phối qua kênh tin cậy, có chữ ký hoặc bảo đảm tính xác thực tương đương; hash đơn lẻ không chống được manifest bị thay thế.

### 9.3 Model download/update

- First run: GPU check → kiểm tra disk → download artifact theo version → resume khi mất mạng → verify size/hash/signature → atomic activate.
- Không xóa model đang phục vụ active job; chỉ switch version khi Idle.
- Giữ một version trước để rollback trong giới hạn dung lượng; cleanup cache theo chính sách.
- Có thể dùng signed artifact URL hoặc registry được bảo vệ; không nhúng AWS secret vào Agent.
- Không tải checkpoint từ URL tùy ý do job/user truyền vào.

### 9.4 TTS audio contract

- **[EXISTING backend]** RIFF/WAVE, PCM16, 1–2 channels, sample rate **8–48 kHz**, tối đa **32 MiB**, exact RIFF length; S3 staging `Content-Type: audio/wav`.
- **[NEW]** Audio Processor convert/clamp float waveform → signed PCM16, đúng header/chunk size, không tạo WAV stream chưa finalize.
- Baseline legacy engine thường xuất **24 kHz**; phải lấy sample rate thực tế từ engine, không hardcode sai; chỉ resample khi có lý do rõ ràng.
- Có giới hạn text/page và phân đoạn an toàn nếu model không xử lý được text dài; join audio không làm mất/đảo thứ tự nội dung; reject audio rỗng/NaN/clipping bất thường.
- Tôn trọng text snapshot và voice/speed backend cung cấp; không tự sửa nội dung học thuật.

## 10. System requirements — proposed MVP target

**Đây là mục tiêu kỹ thuật cần benchmark, không phải cấu hình đã được chứng minh cho adapter LearnAble.** Tài liệu VieNeu chính thức mô tả nhiều runtime/model mode; không lấy yêu cầu GGUF CPU áp vào PyTorch + LoRA GPU.

| Thành phần | Mức tối thiểu mục tiêu | Khuyến nghị |
|---|---|---|
| OS | Windows 10/11 x64 | Windows 11 x64 |
| CPU | Intel Core i5 / tương đương | i5/i7 đời mới / tương đương |
| RAM | 8 GB | 16 GB |
| GPU | NVIDIA CUDA-compatible | NVIDIA RTX |
| VRAM | **4 GB — phải benchmark** | **8 GB** |
| Disk trống | **5 GB — ước tính sơ bộ** | 10 GB+ |
| Driver | Phù hợp đúng CUDA/PyTorch build | Driver cập nhật, đã test |
| Internet | HTTPS tới API, model registry và S3 | Ổn định để tải model/upload WAV |
| Python thủ công | Không yêu cầu | Không yêu cầu |

**Release gate:** nếu benchmark 4 GB thất bại, **nâng mức tối thiểu chính thức** thay vì quảng bá hỗ trợ 4 GB không có bằng chứng. Không bắt giảng viên tự cài CUDA Toolkit/Python nếu runtime bundle đã chứa đủ dependency; NVIDIA driver vẫn có thể cần cài/cập nhật.

## 11. Security, privacy và observability

### 11.1 Bảo mật

- HTTPS/TLS, outbound-only; từ chối endpoint HTTP trong production.
- Device credential lưu bằng Windows-protected storage, không export plaintext, không hiển thị trong UI.
- Không lưu AWS access key, database connection string, lecturer JWT trong Agent.
- Redact token, lease token, signed URLs, text snapshot, S3 keys nhạy cảm khỏi log/telemetry.
- Ký số installer/updater nếu có thể; kiểm tra authenticity của runtime/model packages.
- Rate-limit pairing; single-use code; revoke từ web; không trust `DeviceName`/GPU capabilities do client tự khai báo để cấp quyền.
- Tách university/lecturer authorization phía backend; Agent không được quyết định tenant scope.
- Staging PUT URL có hiệu lực ngắn; không upload ngoài key do backend cấp; final key chỉ backend ghi.

### 11.2 Logs/metrics

- Log cấu trúc: timestamp, agent version, device ID pseudonymous, job ID, stage, duration, error code, retry count; không log text/audio payload mặc định.
- Metrics: pairing success, idle/online, claim rate, model load time, inference latency, peak VRAM, WAV size/duration, upload latency, job success/failure, lease loss, crash count.
- Local log rotation và retention (đề xuất 7–14 ngày), opt-in export diagnostics đã redact.

### 11.3 S3 cleanup

**[VERIFY]** Audit không thấy cơ chế tự xóa staging object sau complete. Đề xuất lifecycle rule cho `tts-staging/` với retention phù hợp và kiểm tra policy bucket/IAM thực tế; không tự ý xóa final audio/version còn được tham chiếu.

## 12. Acceptance criteria (MVP)

| ID | Tiêu chí nghiệm thu | Phương pháp |
|---|---|---|
| AC-01 | Cài bằng `.exe`, giảng viên không cần cài Python thủ công | Fresh Windows VM |
| AC-02 | Agent tự chạy khi user login, hiển thị tray, không chiếm GPU khi Idle | Restart + GPU monitor |
| AC-03 | Pair một lecturer; không claim job lecturer khác | Cross-account negative test |
| AC-04 | Revoke/unpair làm Agent ngừng claim; secret không lưu plaintext | Auth/security test |
| AC-05 | Agent nhận job đúng model/version, text/voice/speed snapshot | Contract integration test |
| AC-06 | TTS sinh WAV hợp lệ, backend accept/seal S3 | Real GPU E2E |
| AC-07 | Giảng viên preview, regenerate và approve từng slide | Web/API E2E |
| AC-08 | Batch nhiều trang giữ các trang đã hoàn thành sau restart | Shutdown/crash recovery test |
| AC-09 | Renew lease khi inference lâu; không complete sau lease loss | Fault injection |
| AC-10 | Pause không nhận job mới; Resume hoạt động; Exit an toàn | UI/lifecycle test |
| AC-11 | Model download checksum fail không được activate; update không làm gián đoạn active job | Corrupt artifact/update test |
| AC-12 | Benchmark thực tế trên cấu hình tối thiểu công bố, không OOM ở test workload | GPU benchmark report |
| AC-13 | Không có token, signed URL, nội dung slide trong logs mặc định | Log review |
| AC-14 | Không mở inbound port, không chứa AWS static credentials | Network/package audit |

**Lưu ý:** AC-03/04 cần thống nhất PoC pairing hay production pairing trước khi chốt test case cuối; AC-12 là điều kiện công bố cấu hình tối thiểu.

## 13. Test plan và benchmark

1. **Packaging:** Windows 10/11 sạch; có/không GPU; user không có admin; uninstall/reinstall; auto-start; multi-instance.
2. **Model:** đúng/sai adapter, thiếu codec, sai checksum, mất mạng khi download, thiếu disk, update/rollback.
3. **GPU:** NVIDIA 4 GB và 8 GB; peak VRAM, RAM, load time, RTF (real-time factor), latency theo số ký tự; nhiều job liên tiếp.
4. **Audio:** tiếng Việt dấu thanh, số, ký hiệu, viết tắt, text dài, trang trống, reference voice, clip/NaN, WAV header, 32 MiB limit; nghe đánh giá chất lượng bằng người thật.
5. **Backend integration:** pairing, token expiry, revoke, source change, job cancel, lease expire, stale model, retry, duplicate complete, S3 upload timeout.
6. **Recovery:** sleep/wake, Wi-Fi disconnect, Windows restart, crash khi generating/uploading, server restart.
7. **Security:** token exposure, tampered manifest, unauthorized lecturer/tenant, replay pairing code, secret cleanup on unpair.
8. **Accessibility:** trạng thái rõ ràng, keyboard navigation, screen-reader labels nếu có desktop dashboard; không buộc giảng viên thao tác với terminal.

**Benchmark report bắt buộc ghi:** GPU model/VRAM/driver, Windows build, runtime versions, base+adapter hashes, text corpus, duration, inference latency, peak VRAM/RAM, error rate, WAV format, chất lượng nghe. Chưa có kết quả benchmark nên không điền số liệu giả.

## 14. Phased implementation roadmap

### Phase 0 — Feasibility spike (blocker)
- Chốt artifact thật (base revision, adapter, codec, voice assets).
- Chạy inference Python local trên Windows NVIDIA 8 GB; tạo WAV hợp lệ.
- Benchmark GPU 4 GB nếu muốn công bố minimum 4 GB.
- Kiểm tra backend deployed version và API contract so với source audit.

### Phase 1 — Headless Agent PoC
- Python worker, secure config/token, claim/renew, inference, validate WAV, PUT S3, complete/fail.
- Dùng registration/token hiện có, chưa làm pairing code; test một slide và batch.
- Test lease, timeout, revoke, idempotency, model mismatch.

### Phase 2 — Windows Desktop MVP
- System Tray, Auto Start, GPU/model readiness, Pause/Resume/Exit.
- PyInstaller onedir + Inno Setup; per-user data directories; logs; first-run setup.
- Local model manager download/verify; crash recovery.

### Phase 3 — Production hardening
- One-time pairing code + credential rotation; revoke UX.
- Signed updates/rollback, S3 staging cleanup, observability.
- Cross-machine test matrix, accessibility checks, release checklist.

## 15. Risks and open decisions

| Risk / quyết định | Tác động | Hướng xử lý |
|---|---|---|
| LoRA adapter không load được với runtime đóng gói | Blocker | Phase 0 benchmark, pin revision |
| 4 GB VRAM không đủ | OOM | Điều chỉnh minimum; cân nhắc tối ưu sau benchmark |
| 8 giờ token expiry | Agent không chạy unattended | Production rotation hoặc chấp nhận re-pair ở PoC |
| PyTorch/CUDA package quá lớn | Installer/download nặng | Runtime bundle tách riêng, cache và resume |
| Sleep/shutdown làm mất lease | Retry/trùng inference | Backend là source of truth, lease-safe journal |
| Không có OCR cho PDF scan | Không có text để đọc | Manual narration hoặc OCR thuộc feature khác |
| Chỉ speed=1 trong backend | Không có nhiều tốc độ synth | Giữ MVP đúng contract; thay đổi có kiểm soát nếu FR yêu cầu |
| S3 staging không tự cleanup | Tăng chi phí | Lifecycle/retention sau xác minh |
| Chưa rõ model license/data rights | Rủi ro phân phối | Review license/provenance trước release |
| LoRA tiếng Anh chưa được xác minh | Chất lượng thấp | Benchmark ngôn ngữ; không cam kết chưa kiểm thử |

## 16. Definition of Done

- Có installer `.exe` cài và gỡ sạch trên Windows được hỗ trợ.
- Agent chạy nền và tự khởi động khi lecturer login; UI có trạng thái rõ ràng.
- Một Agent chỉ gắn một lecturer; credential được bảo vệ, revoke hiệu lực.
- Tạo được audio WAV từ slide text bằng **GPU local**; backend chấp nhận, seal S3, lecturer preview/approve, student playback theo quyền.
- Chạy batch, xử lý lỗi và crash/restart không làm mất audio đã hoàn tất hoặc publish sai.
- Có báo cáo benchmark chứng minh minimum thực tế; không quảng cáo thông số chưa test.
- Có test/security/release checklist, logs đã redact và hướng dẫn cài đặt ngắn cho giảng viên.

---

## Appendix A — Source code references (from static audit)

- Backend: `src/LearnAble.API/Controllers/{LearningMaterialsController,LocalTtsController,TtsAgentsController,StudentSlideAudioController}.cs`.
- Backend: `src/LearnAble.Services/Implementations/LocalTtsService*.cs`; `src/LearnAble.Services/DTOs/Audio/LocalTtsDtos.cs`.
- Backend: `src/LearnAble.API/Authentication/TtsAgentAuthenticationHandler.cs`.
- Backend: `src/LearnAble.Services/Audio/LocalTtsWave.cs`; `src/LearnAble.Repositories/Storage/S3ObjectStorage.cs` (exact paths should be verified in checkout).
- AI repo: `src/vieneu/standard.py`, `src/vieneu/factory.py`, `finetune/train.py`, `finetune/train_rtx3050ti.py`, `finetune/merge_lora.py`, `finetune/test_lora.py`.
- Existing context: `CURRENT_IMPLEMENTATION_CONTEXT.md` (2026-11-23), `LearnAble_VieNeu_TTS_Agent_Context.md` (2026-11-05).

**Document control:** v1.0 is a design baseline, not a claim that any new Agent module, pairing-code API, Windows installer or model benchmark has been implemented.
