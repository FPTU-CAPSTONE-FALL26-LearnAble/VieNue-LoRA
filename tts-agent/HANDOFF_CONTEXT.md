# Bàn giao: LearnAble Local TTS Agent + Backend queue

Cập nhật: 2026-12-07. Tài liệu này giúp một AI hoặc người khác nắm nhanh trạng thái để làm tiếp.

> Không ghi token, JWT, device token, mật khẩu DB, connection string hay signed upload URL vào log, tài liệu hoặc báo cáo.

## 1. Bối cảnh

- **LearnAble** là nền tảng học tập phi thương mại (capstone FPTU). Giọng đọc dùng giấy phép CC BY-NC nên được phép, miễn ghi công. Nếu dự án bắt đầu thu tiền thì phải xem lại giấy phép.
- **Local TTS Agent** là app chạy trên máy Windows có GPU của giảng viên (máy chủ dự án: RTX 3050 Ti).
  - Agent lấy job đọc audio từ backend production `https://api.learnable.site/api/v1`.
  - Nó tạo audio bằng model **VieNeu-TTS-v2**, upload WAV lên link do server cấp, rồi báo complete.
- Có 3 loại job:
  - `page`: trang slide của tài liệu.
  - `question`: câu hỏi.
  - `ExamScenario`: phần dẫn truyện (scenario) của đề thi.
- Thứ tự nhận job là page → question → scenario. Mỗi agent chỉ giữ một lease tại một thời điểm.

## 2. Repo và nhánh

| Phần | Đường dẫn | Nhánh | Trạng thái |
|---|---|---|---|
| Agent (Python) | `D:\FPTseason\Ky9\capstone\VieNue-LoRA\tts-agent` | `feat/tts-agent-v2` | Đã push. PR #1 trên `FPTU-CAPSTONE-FALL26-LearnAble/VieNue-LoRA` (repo của chủ dự án; push nhánh agent lên đây là được). |
| Backend (.NET 8) | worktree `D:\FPTseason\Ky9\capstone\backend\Backend-LearnAble-queue` | `feat/tts-agent-queue` | **Chỉ có commit local, CHƯA push**. Commit: `614c8bd` (queue endpoint), `1f81fbf` (Scenario chạy qua Local TTS). |
| Backend checkout chính | `D:\FPTseason\Ky9\capstone\backend\Backend-LearnAble` | `feat/local-tts-compose-config` | Đang merge dở. **KHÔNG được động vào.** |

Commit gần nhất của agent:
- `4b711dd`: coi 401/403 từ queue là "server chưa hỗ trợ".
- `ed4a87a`: trạng thái tray bằng tiếng Anh, bản 0.3.2.
- `330baea`: ẩn ô API URL.
- `4a6943e`: ghi `crash.log`.
- `ece88c5`: UI tiếng Anh và URL server mặc định.
- `422072c`: logo.

## 3. Kiến trúc agent

- **Controller**: app tray PySide6, đóng gói bằng PyInstaller onedir với `console=False`.
- **Runtime**: exe riêng, chạy inference trên GPU.
- **Installer**: Inno Setup, kèm sẵn model; file lớn được chia thành nhiều file `.bin`.
- Các file chính trong `src/learnable_tts_agent/`:
  - `desktop.py`: tray menu, ghép thiết bị (pair), thông báo. Có faulthandler ghi crash vào `logs/crash.log`.
  - `config.py`: `DEFAULT_API_URL = "https://api.learnable.site/api/v1"`, `api_url(settings)`.
  - `settings_dialog.py`: đã bỏ hẳn ô API URL. Phần nâng cao chỉ còn "Web dashboard URL" và "Runtime".
  - `job_worker.py`: vòng lặp claim → synthesize → upload → complete. Hàm `poll_queue` đọc `GET tts-agents/queue`.
  - `monitor_window.py`, `monitor_model.py`, `logs_dialog.py`, `log_reader.py`: cửa sổ Monitor và trình xem log. Toàn bộ UI bằng tiếng Anh.
  - `theme.py`: logo nằm ở `assets/learnable-logo.png`.
  - `inference/vieneu_adapter.py`: adapter cho VieNeu v2. Bảng giọng đọc là `voices/learnable_voices.json` trong gói model.
- Device token được lưu trong Windows Credential Manager, mục `LearnAble.TTS.Desktop`, theo từng API URL. Người dùng nhập token qua hộp thoại Pair Device.
- Phiên bản 0.3.2 được khai báo ở `pyproject.toml`, `packaging/LearnAbleTTS.iss` và `runtime_process.py` (agentVersion).

### Model và voice
- Gói model `vieneu-v2-ngoc-huyen-20261206` nằm ở `finetune/output/packages/`.
- Model là VieNeu-TTS-v2 song ngữ, không dùng LoRA.
- Voice ID chọn **giọng đọc**, không chọn model:
  - `learnable_vi`: tiếng Việt.
  - `learnable_en`: tiếng Anh.
  - Cả hai dùng đoạn ghi âm mẫu của giọng Ngọc Huyền.
- Voice ID phải khớp với ngôn ngữ của job, nếu không job bị từ chối.

## 4. Backend (nhánh `feat/tts-agent-queue`, chưa push)

- `LocalTtsService` được chia thành nhiều file partial:
  - `.Agent.cs`: điều phối job.
  - `.Queue.cs`: endpoint queue.
  - `.Scenario.cs`: job scenario.
- Endpoint `GET tts-agents/queue` chỉ trả về số lượng job và phiên bản model, không trả nội dung.
- Job Scenario:
  - Dùng entity `ExamPaperScenarioAudioGeneration`, khóa theo `ExamPaperId`.
  - Đã thêm các cột `LocalAgentId`, `LocalLeaseHash`, `LocalUploadKey`, `ModelVersion`.
  - Chủ sở hữu job là `ExamSubject.CreatedBy`. Job dùng voice và model mặc định tiếng Việt.
  - Khi upload: file lên khóa staging trước, sau đó được seal sang khóa cuối `{prefix}/scenarios/{paperId}/{guid}.wav`.
- Migration `AddScenarioLocalTtsLease`:
  - **Phải được áp vào DB trước khi deploy.** Migration chạy thủ công, không tự chạy khi deploy.
  - Khi tạo migration, dùng project Repositories làm startup project, với các biến môi trường DB đặt giá trị giả.
- Test:
  - 39 test TTS/scenario đều pass.
  - Bộ test đầy đủ chỉ còn 7 test Proctoring fail. 7 test này fail sẵn trên `main`, không do nhánh này gây ra.

## 5. Bản phát hành

- Thư mục phát hành: `C:\Users\June\LearnAbleTTS-release\v0.3.2\`.
  - Installer: `LearnAble-TTS-Setup-vieneu-v2-ngoc-huyen-20261206.exe`, kèm file `-1.bin` (6,2 GB).
  - Hướng dẫn cài: `HUONG_DAN_CAI_DAT.txt`.
  - Zip: `LearnAble-TTS-v2-NgocHuyen-20261206-agent-0.3.2.zip`
    - SHA-256: `b09dd6a44e77c45b99e79ed61e8013ccb7390d15473e3b120186590d15f799a2`
- Bản 0.3.1 (installer `.exe` + `.bin`) vẫn còn trong `v0.3.1\`. Zip của 0.3.1 đã xóa.
- App đã cài ở `%LOCALAPPDATA%\Programs\LearnAbleTTS`, dùng controller 0.3.2.
- **Commit `4b711dd` (sửa 401) chưa có trong zip 0.3.2.**

## 6. Vấn đề đã biết

- **Monitor báo "Can't read the queue (401)"**
  - Nguyên nhân: production chưa có endpoint queue, và server trả 401 cho mọi route lạ.
  - Lỗi này vô hại.
  - Đã sửa trong `4b711dd`; cần build lại controller để bản sửa có hiệu lực.
- **Agent bản đóng gói từng tự tắt sau khi upload** (17:35, ngày 2026-12-06)
  - Windows Error Reporting ghi lỗi 0xc0000409 trong `ucrtbase.dll`. Lỗi chỉ xảy ra ở bản đóng gói; chạy từ source thì xử lý 7 job không lỗi.
  - Chưa rõ nguyên nhân gốc. `logs/crash.log` sẽ ghi stack trace nếu lỗi tái diễn.
- Ổ đĩa sắp đầy: C còn khoảng 3,3 GB, D còn khoảng 3,7 GB.

## 7. Việc còn lại

1. **Chủ dự án tự làm:** upload zip 0.3.2 lên Drive, rồi cập nhật SHA-256 trên website.
2. **Backend (cần chủ dự án đồng ý):** push `feat/tts-agent-queue`, mở PR, áp migration `AddScenarioLocalTtsLease`, rồi deploy. Sau khi push có thể xóa worktree bằng `git worktree remove`.
3. **Dọn ổ đĩa:** đang **dừng theo yêu cầu của chủ dự án**. Đừng xóa gì khi chưa được hỏi lại. Các ứng viên để xóa:
   - Installer `.exe` + `.bin` của 0.3.2 (nội dung đã có trong zip).
   - Bản 0.3.1.
   - Thư mục `tts-agent/build` (292 MB) và `tts-agent/dist` (5,1 GB).
   - Zip 0.3.2, chỉ sau khi đã upload lên Drive.
4. **Tùy chọn:** build lại controller có bản sửa 401 và đóng gói 0.3.3.

## 8. Quy tắc bắt buộc

- Không merge, deploy, chạy migration DB hay lệnh phá hủy khi chưa có sự đồng ý rõ ràng của chủ dự án.
- Không thêm cờ bỏ qua quyền (`--dangerously-*`, `--yolo`) cho agent nào được khởi chạy.
- Chủ dự án test trực tiếp trên production bằng máy của họ.

## 9. Lệnh chạy test và build

- Test agent:
  ```
  .venv/Scripts/python.exe tts-agent/tests/run_tests.py
  ```
  Chạy từ thư mục gốc repo VieNue-LoRA.
- Test UI Qt cần một venv có PySide6. Chạy từ thư mục `tts-agent`:
  ```
  PYTHONPATH="src;tests" <uivenv>/Scripts/python.exe -m unittest test_monitor
  ```
- Build controller:
  ```
  pyinstaller packaging/controller.spec
  ```
  Chạy bằng venv đã cài `controller-requirements.txt`.
