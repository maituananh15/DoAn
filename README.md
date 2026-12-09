# Emily — robot và web tư vấn bảo hiểm xã hội, bảo hiểm y tế, bảo hiểm thất nghiệp

Emily trả lời câu hỏi của người dân về bảo hiểm xã hội, bảo hiểm y tế và bảo hiểm thất nghiệp. Mỗi câu trả lời nêu điều
luật có số hiệu trước, rồi áp vào hoàn cảnh người hỏi. Người dùng có thể hỏi bằng giọng nói qua robot ESP32-S3, hoặc
gõ trên web.

## Kiến trúc

```text
Robot ESP32-S3 (mic, loa, OLED) ── WSS ──> emily-gateway 8766 ──> emily-ai 8877 ──┬──> emily-tts 3636 (đọc)
                                                                 (nghe, hỏi, đọc)  │
Trình duyệt ─────────────── HTTPS ──> emily-web 5050 ──────────────────────────────┴──> emily-rag 4040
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
- **emily-web** (`web_demo/emily_web`): Flask và Gunicorn. Có đăng ký tài khoản, đăng nhập, hỏi đáp có nhớ theo
  từng cuộc trò chuyện, lịch sử, ghép đôi robot bằng mã 6 số. Giới hạn 50 câu mỗi ngày cho mỗi tài khoản.
- **emily-gateway** (`hardware/esp32_voice/emily_gateway.py`): nối robot qua WebSocket bảo mật. Nhận âm thanh từ
  robot, chuyển cho emily-ai, gửi câu trả lời và âm thanh đọc về robot, lưu cuộc trò chuyện vào tài khoản đã ghép đôi.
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
