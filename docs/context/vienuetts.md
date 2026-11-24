Mục tiêu: sinh audio (TTS) cho câu hỏi và đáp án trong hệ thống thi LearnAble dành cho thí sinh khiếm thị.

1. Finetune model (repo VieNue-LoRA): xong
Model: LoRA trên pnnbao-ump/VieNeu-TTS-0.3B, dataset ngochuyen_voice (giọng Ngọc Huyền, license CC BY-NC 4.0, chỉ dùng phi thương mại).
Train trên Kaggle, GPU T4, 108 phút: 3.975 clip (9,6 giờ audio), eval_loss 4,92 → 4,24, không overfit.
Adapter nằm ở finetune/output/kaggle/vieneu-lora/ngoc_huyen-full-.../best_adapter (không có trong git).
Kernel phải bấm chạy trên web Kaggle, vì chạy qua CLI thì không đọc được secret HF_TOKEN (codec neuphonic/neucodec bị gate).
2. API TTS (repo VieNue-LoRA): xong
apps/tts_api.py (FastAPI): POST /v1/tts trả WAV, có cache, X-API-Key; kèm stage Docker và docs/TTS_API.md.
Đã chạy thật với adapter: 4/4 request HTTP 200, cache HIT 19 ms.
Branch claude/tts-model-kaggle-finetune-ebd73c đã push lên GitHub. Trang tạo PR đã mở trong trình duyệt, chỉ cần bạn bấm Create pull request.
3. Hosting: chưa chốt
Gợi ý rẻ cho sinh viên: dùng Kaggle (30 giờ GPU/tuần, reset hằng tuần) hoặc laptop + Cloudflare Tunnel khi demo.
m7i-flex.large (8 GB, chỉ CPU) đủ RAM nhưng chậm. Muốn dùng máy này thì cần thêm cấu hình chạy CPU (chưa làm).
4. Backend .NET (repo Backend-LearnAble): đang làm
Luồng đã chốt: giảng viên upload đề → job nền gọi FastAPI → lưu WAV lên S3 → cập nhật DB.
Branch feat/api-model-tts đã pull theo main.
3 file Monitoring bạn sửa dở nằm trong stash b21a008.
MonitoringTests.cs đã sửa cho biên dịch được; lúc chạy vẫn sẽ lỗi cho tới khi áp lại stash.
Phiên TTS audio cho câu hỏi thi (FastAPI → S3 → DB) đang ở trạng thái chờ. Báo cáo mới nhất của nó: Backend-LearnAble.csproj và Program.cs ở thư mục gốc không phải do phiên đó tạo. Hai file này có từ ngày 30/10, trông như do lỡ chạy dotnet new console.
Việc còn treo
Bấm tạo PR cho repo VieNue-LoRA.
Đổi tên C:\Users\June\.kaggle\access_token.txt thành access_token, và thu hồi token KGAT_87e5… đã dán trong chat.
Chọn nơi host FastAPI.
Chờ phiên backend làm xong, kiểm tra kết quả rồi commit; phiên đó sẽ hỏi bạn trước khi commit.