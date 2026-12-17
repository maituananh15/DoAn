# Emily — robot tư vấn bảo hiểm xã hội, bảo hiểm y tế, bảo hiểm thất nghiệp

Emily trả lời câu hỏi của người dân về bảo hiểm xã hội, bảo hiểm y tế và bảo hiểm thất nghiệp. Mỗi câu trả lời nêu điều
luật có số hiệu trước, rồi áp vào hoàn cảnh người hỏi. Người dùng hỏi bằng giọng nói qua robot ESP32-S3. Người vận hành
theo dõi robot và các lượt tư vấn trên trang quản trị.

## Kiến trúc

```text
Robot ESP32-S3 (mic, loa, OLED) ── WSS ──> emily-gateway 8766 ──> emily-ai 8877 ──┬──> emily-tts 3636 (đọc)
                                                                 (nghe, hỏi, đọc)  │
Người quản trị ──────────── HTTPS ──> emily-web 5050 ──────────────────────────────┴──> emily-rag 4040
                                                                                        ├──> Qdrant 6333 (kho luật)
                                                                                        └──> Gemini (viết câu trả lời)
```

- **emily-rag** (`hardware/esp32_voice/rag_hybrid.py`): Adaptive RAG gồm các bước sau.
  - Chuẩn hoá câu hỏi và nhận ý định.
  - Tìm kiếm lai: vector `truro7/vn-law-embedding` và BM25, xếp hạng lại bằng reranker trên GPU.
  - Thêm dữ kiện tính sẵn theo luật: tuổi nghỉ hưu, tỷ lệ lương hưu, thai sản, ốm đau, thất nghiệp, bảo hiểm y tế…
  - Gemini viết câu trả lời ngắn để robot đọc.
  - Chuỗi khoá Gemini dự phòng: khoá chính, `GEMINI_API_KEY_2` đến `GEMINI_API_KEY_20`, rồi khoá trả phí. Khi hết
    lượt theo phút thì chờ rồi thử lại.
- **emily-web** (`web_demo/emily_web`): trang quản trị, dùng Flask và Gunicorn. Chỉ tài khoản quản trị đăng nhập được.
  - Tổng quan: robot có đang kết nối, dịch vụ nào không chạy, số lượt hỏi và thời gian chờ trong 7 ngày.
  - Robot: danh sách robot, liên kết bằng mã 6 số, gỡ liên kết.
  - Văn bản luật: danh sách văn bản trong kho và ngày hiệu lực, chỉ xem.
  - Lịch sử tư vấn: câu hỏi, câu trả lời, căn cứ, thời gian chờ; lọc theo robot, kết quả và ngày.
- **emily-gateway** (`hardware/esp32_voice/emily_gateway.py`): nối robot qua WebSocket bảo mật. Nhận âm thanh từ
  robot, chuyển cho emily-ai, gửi câu trả lời và âm thanh đọc về robot, lưu từng lượt hỏi để trang quản trị xem lại.
- **emily-ai** (`hardware/esp32_voice/pc_ai.py`): nhận dạng giọng nói, gọi emily-rag, gọi emily-tts để đọc. Có trang
  bàn thử trên máy, không cần robot.
- **emily-tts** (`hardware/esp32_voice/run_tts.sh`, mô hình ở `tts_system/model`): đọc tiếng Việt. Lớp
  `speech_text.normalize_speech` đổi số hiệu văn bản, ngày tháng và số tiền thành lời dễ nghe.
- **Firmware robot** (`hardware/esp32_voice/Emily`): Arduino cho ESP32-S3, phát âm thanh ADPCM.
  - Cấu hình Wi-Fi qua cổng web, có nút bấm.
  - OLED hiện khuôn mặt theo trạng thái (nghe, suy nghĩ, nói), mã QR cấu hình Wi-Fi, mã ghép đôi, âm lượng và báo lỗi.
  - Chữ câu trả lời chỉ hiện trên bản nối USB cũ (`Astrobot_Voice` với `voice_bridge.py`), bản Wi-Fi không hiện.
- **Kho luật** (`rag_system/db_bhxh`): văn bản gốc `.docx`, đã nạp vào collection Qdrant `BHXH`. Mã tìm kiếm dùng
  chung ở `rag_system/`.

## Chạy

Các dịch vụ là unit systemd của người dùng. Cách cài và nhật ký triển khai ở `deploy/README.md`.

```bash
docker start qdrant
deploy/install-services.sh --start
deploy/emily-status.sh
```

`emily-status.sh` báo trạng thái và sức khỏe của rag, tts, ai, gateway, web và đường hầm Cloudflare. Đường hầm đưa web
ra `app.ragbhxh.bond` và cổng robot ra `robot.ragbhxh.bond`.

Tạo tài khoản quản trị (lệnh sẽ hỏi mật khẩu), rồi đăng nhập ở `http://127.0.0.1:5050`:

```bash
(cd web_demo && ../.venv/bin/python -m emily_web.tao_quan_tri quantri)
```

Khóa Gemini và cấu hình RAG nằm trong tệp `.env` ở thư mục gốc. Tệp này không đưa vào git.

Nạp hoặc dựng lại kho luật: dùng `hardware/esp32_voice/add_kb_source.py` để thêm văn bản, hoặc `rebuild_kb.py` để dựng
lại. Cả hai mặc định chỉ đọc, phải thêm `--apply` mới ghi.

Biên dịch và nạp firmware: `hardware/esp32_voice/arduino.sh compile-emily` và `upload-emily`. Dây nối, nguồn và giao
thức xem `hardware/esp32_voice/README.md`.

## Kiểm thử

```bash
hardware/esp32_voice/run_tests.sh
(cd web_demo && ../.venv/bin/python -m unittest discover -s tests -t .)
python3 -m unittest deploy/test_units.py
```

Đánh giá câu trả lời nằm trong `hardware/esp32_voice`. Kết quả ghi vào `.runtime/eval/`.

- `eval_rag.py`: chấm các bộ đề trong `eval/` qua HTTP và so với lần chạy trước.
- `eval_moc.py`: chấm theo tiêu chí câu trả lời mốc. Đúng đáp án, mở đầu bằng điều luật có số hiệu, có câu
  "Như vậy,", ngắn, dễ nghe, kết thúc bằng một câu hỏi lại.
- `eval/sinh_de/tang_a.py`: kiểm dữ kiện tính sẵn trên hàng chục nghìn câu sinh tự động, không gọi Gemini.

## Mã và mô hình bên thứ ba

- `tts_system/TTS`: Coqui TTS 0.22.0, giấy phép MPL-2.0.
- Mô hình giọng đọc XTTS-v2 tiếng Việt (anhnh2002/vnTTS): giấy phép Coqui Public Model License 1.0.0, chỉ dùng phi thương mại.

Chi tiết ở `tts_system/NOTICE.txt`.
