# Astrobot — mic, OLED và loa qua ESP32-S3 + USB

Lộ trình robot Bảo: giai đoạn 1 có sơ đồ và hướng dẫn kiểm tra phần cứng, sketch `Hardware_Check/Hardware_Check.ino`. Bên dưới mô tả luồng cũ, chưa phải WSS/QR sản phẩm.

Giai đoạn 2 có cổng WSS và firmware kiểm tra Internet, sketch `WSS_Check/WSS_Check.ino`; chưa ghép mic/AI/loa.

Bản thử trên nhánh `develop`. Arduino sketch: **Astrobot_Voice/Astrobot_Voice.ino**.
Giữ nguyên backend/web DoAn. Không có ngữ cảnh nhiều lượt vì API hiện tại chưa dùng lịch sử khi sinh câu trả lời.

## Luồng sử dụng

1. OLED hiện **Chờ gọi — Hey Robot**.
2. Nói **Hey Robot**, chờ **Mời nói** rồi mới nói câu hỏi tiếng Việt.
3. ESP32 phát hiện giọng nói, thu tối đa 8 giây; im lặng khoảng 1 giây kết thúc.
4. PhoWhisper-small CPU int8 nhận dạng; OLED hiện câu hỏi rồi **Đang suy nghĩ**.
5. Gọi `POST /api/chat` của RAG DoAn lấy cùng câu trả lời cho OLED và XTTS.
6. Chia câu trả lời thành đoạn ngắn, tạo giọng đoạn kế tiếp trong lúc phát đoạn hiện tại. PCM 24 kHz mono được hạ âm lượng và gửi từng block qua USB; OLED hiện đoạn đang đọc.
7. Kết thúc trả về chờ gọi. Không nghe khi AI suy nghĩ/tạo giọng/phát, không hỗ trợ nói chen.

Đợi AI sinh xong text, sau đó tạo và phát TTS theo đoạn tối đa 220 ký tự, prefetch trước một đoạn. Không đợi tạo xong toàn bộ audio; tổng tối đa 120 giây audio. Mỗi đoạn TTS có read timeout 45 giây, bridge gửi heartbeat khi đợi. Không chạy Whisper/gọi AI trong lúc chờ từ gọi; chỉ có keyword spotter trên PC.

## Dây và nguồn

| Thiết bị | Chân ESP32-S3 |
|---|---|
| OLED SSD1306 128×64, địa chỉ 0x3C | SDA 8, SCL/SCK 9, VDD 3V3, GND |
| Mic I2S (đọc tương thích INMP441, chưa xác định chip) | SD 7, WS 15, SCK 16; L/R GND; VDD 3V3, GND |
| MAX98357A | BCLK 4, LRC 5, DIN 6; VIN 3V3, GND; SD/GAIN trống |
| Loa | Hai đầu +/− trên MAX98357A |

Giữ nguyên nguồn 3V3 và âm lượng nhỏ. Cả bridge và firmware giới hạn peak ±1200/32768. Chưa giải quyết phép đo VIN/5V khoảng 1,2 V; không tăng công suất.

## Chuẩn bị PC

Từ thư mục gốc DoAn:

```bash
hardware/esp32_voice/setup.sh
hardware/esp32_voice/setup_backend.sh
hardware/esp32_voice/prepare_asr.sh
```

- Bridge có `.venv` riêng, không sửa `.venv` dự án.
- Backend dùng overlay `.runtime/tts-venv` và `.runtime/rag-venv`, tái sử dụng các gói lớn của `.venv` dự án. Overlay cố định NumPy/Transformers tương thích, thêm mutagen cho XTTS local; không cài đè môi trường gốc.
- `setup_backend.sh` yêu cầu môi trường Python 3.10 và các gói nền đã có của DoAn, cùng CLI `uv`; đây không phải installer đầy đủ cho máy mới.
- `prepare_models.py` tải model keyword spotting GigaSpeech 3.3M của sherpa-onnx từ release chính thức, kiểm tra SHA256 archive và tạo BPE cho `HEY ROBOT`. Model trong `models/`, không commit lên Git.
- `prepare_asr.sh` tải [PhoWhisper-small chính thức của VinAI](https://huggingface.co/vinai/PhoWhisper-small), chuyển sang CTranslate2 int8 để chạy CPU. Model chuyên tiếng Việt, huấn luyện trên 844 giờ đa dạng giọng; không gửi âm thanh lên cloud. Thiếu model sẽ báo lỗi, không tự quay về Whisper base.
- ASR cân bằng mức âm thanh và yêu cầu nói lại khi điểm nhận dạng thấp. Điểm cao vẫn có thể nhận sai; không tự thay từ như “bạng” thành “bạn”. Cần thử giọng thật nhiều vùng miền, độ tuổi, khoảng cách và tiếng ồn trước khi triển khai cho người dân.
- Thử ba câu giọng tổng hợp cho thấy cải thiện so với base nhưng vẫn sai một số từ; đây chưa phải đánh giá độ chính xác giọng thật. Nguồn model: [VinAI PhoWhisper](https://github.com/VinAIResearch/PhoWhisper), BSD-3-Clause.

### Vì sao dùng sherpa-onnx thay openWakeWord?

Bản đầu chọn keyword spotting với từ khóa khai báo bằng subword để có thể đổi câu kích hoạt nhanh, không chạy nhận dạng toàn bộ lời nói khi chờ gọi. Người dùng đã đổi từ Hey Astrobot sang Hey Robot cho dễ gọi hơn. Chưa huấn luyện riêng giọng người dùng; độ chính xác và kích hoạt nhầm cần thử thực tế. Mô hình nền tiếng Anh, nên phát âm gần “hey robot”, đợi OLED phản hồi. `--wake-threshold 0.35` khó kích hoạt hơn; `0.15` dễ hơn nhưng tăng nguy cơ kích hoạt nhầm. Mặc định 0.25.

Đã hiệu chỉnh mic từ dịch phải 13 bit (khuếch đại x8, có cắt đỉnh khi nói gần) sang 16 bit chuẩn, và giảm thang ngưỡng VAD tương ứng. Bộ dò Hey Robot đã nhận giọng tổng hợp ở ba mức âm lượng; vẫn cần xác nhận giọng thật.

Model và tài liệu: https://k2-fsa.github.io/sherpa/onnx/kws/pretrained_models/index.html

## Chạy AI và giọng nói

Không chạy trùng server đang có. Mở lần lượt các terminal, đợi mỗi dịch vụ sẵn sàng rồi mới mở tiếp để tránh nạp model đồng thời làm đầy RAM.

```bash
# Terminal 1: database đã có dữ liệu BHXH; không tạo lại/index lại
# Nếu đã chạy thì bỏ qua.
docker start qdrant
hardware/esp32_voice/run_rag.sh

# Terminal 2: đợi RAG sẵn sàng rồi chạy XTTS
hardware/esp32_voice/run_tts.sh
```

RAG vẫn đọc `.env` của DoAn và dùng Gemini/Qdrant/model hiện tại. Không ghi API key vào code hoặc hướng dẫn.

`run_tts.sh` chỉ dùng bộ giọng nữ mới `voice_main.pth` và `vocab_xtts.json`, tạo symlink trong `.runtime/tts/model`. Thiếu tài nguyên phải dừng, không tự chuyển giọng. `GET /health` nhận diện conditioning đã nạp bằng SHA256. Hai file giọng nam cũ đã bỏ theo yêu cầu 13/11/2026; model XTTS dùng chung giữ nguyên.

Checkpoint gốc 5,3 GB gồm trạng thái huấn luyện. `prepare_tts.py` dùng memory mapping để tạo bản **chỉ chứa trọng số suy luận ~1,8 GB**, bỏ optimizer và các module huấn luyện không dùng; không thay đổi checkpoint gốc. Lần đầu cần thêm khoảng 1,8 GB đĩa. Chỉ dùng checkpoint tin cậy sẵn có của DoAn.

Kiểm tra model và cổng dịch vụ, không mở USB:

```bash
hardware/esp32_voice/.venv/bin/python hardware/esp32_voice/voice_bridge.py --check
```

`--check` kiểm tra có dịch vụ lắng nghe và nạp model; không xác nhận API/Gemini/TTS chạy hoàn chỉnh. XTTS hiện xuất raw PCM int16 little-endian mono 24 kHz, không phải WAV.

## Xem, biên dịch và nạp Arduino

Mở **Astrobot_Voice/Astrobot_Voice.ino** trong Arduino IDE 2.3.10.

- Board ESP32S3 Dev Module; ESP32 core 3.3.12; U8g2 2.36.19.
- Flash 16 MB, PSRAM OPI, partition 3 MB APP / FAT 9 MB, USB CDC on boot theo cấu hình đã dùng.
- Không mở Serial Monitor cùng bridge.

FQBN chính xác:

```text
esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi,PartitionScheme=app3M_fat9M_16MB,CDCOnBoot=default
```

Hoặc CLI (compile không mở cổng/nạp board):

```bash
hardware/esp32_voice/arduino.sh compile
# Dừng bản echo và bridge trước khi nạp:
systemctl --user stop esp32-speech.service
hardware/esp32_voice/arduino.sh upload
```

CLI mặc định lấy từ Arduino IDE đã cài tại `/opt/arduino-ide-2.3.10`; có thể đặt biến `ARDUINO_CLI`. Cổng mặc định ổn định:

```text
/dev/serial/by-id/usb-1a86_USB_Single_Serial_5C38184547-if00
```

## Chạy bộ giao tiếp

Sau khi nạp firmware protocol v2 và RAG/XTTS sẵn sàng:

```bash
hardware/esp32_voice/start.sh
```

Trong lần triển khai này, bản thử đang chạy bằng các systemd user service tạm thời (không enable tự khởi động):

```bash
systemctl --user status astrobot-voice.service
# Dừng bộ giao tiếp trước khi mở Serial Monitor/nạp firmware:
systemctl --user stop astrobot-voice.service
# Khi cần dừng cả AI/TTS thử nghiệm:
systemctl --user stop astrobot-rag-test.service astrobot-tts-test.service
```

Sau khi dừng service, có thể chạy `start.sh` foreground; Ctrl+C để dừng. Không tự bật theo PC. Script từ chối nếu dịch vụ echo còn chạy; serial mở exclusive và có lock chống hai bridge mới cùng mở cổng. USB mất kết nối thì chờ/kết nối lại mỗi 3 giây.

Mặc định không lưu âm thanh ra file và không log nội dung hỏi/đáp ở bridge. Backend DoAn hiện có log nội dung riêng — phần này giữ nguyên. Nếu muốn xem nội dung bridge để debug:

```bash
hardware/esp32_voice/start.sh --log-text
```

Các tùy chọn: `--port`, `--rag-url` (mặc định `http://127.0.0.1:4040/api/chat`), `--tts-url` (mặc định `http://127.0.0.1:3636`), `--wake-model`, `--wake-threshold`, `--whisper-model`.

Nếu USB chưa cắm, cắm cáp dữ liệu rồi chạy/nạp lại. Nếu OLED còn hiện bản echo, cần nạp đúng sketch mới; hai giao thức không tương thích.

## Kiểm thử

```bash
hardware/esp32_voice/run_tests.sh   # .venv cho bộ chính, .runtime/rag-venv cho 4 file test RAG cần torch/dotenv
hardware/esp32_voice/arduino.sh compile
```

Trước khi coi bản thử dùng được cần kiểm tra với phần cứng thật:

- Gọi Hey Robot khoảng 10 lần gần mic; kiểm tra nhận đúng và không kích hoạt bởi hội thoại/âm thanh khác.
- Hỏi câu BHXH, kiểm tra OLED và lời đọc là cùng câu trả lời, không còn echo.
- Câu trả lời dài hơn 8 giây, lỗi AI/TTS, không nói sau từ gọi và rút/cắm lại USB.
- Loa phát xong phải trở về chờ gọi, không tự gọi lại chính mình.

## Giao thức USB v2

921600 baud. Header ASCII kết thúc `\n`, firmware chấp nhận `\r\n`; binary theo đúng số byte, **không thêm newline sau payload**.

| PC → ESP32 | Phản hồi / hành vi |
|---|---|
| HELLO | READY 2; ngừng mic/loa, chờ lệnh |
| IDLE | IDLE_OK; gửi MIC 1024 + 1024 byte PCM 16 kHz mono |
| LISTEN | ARMED → LISTENING → AUDIO n + n byte PCM; hoặc NO_SPEECH sau 12s |
| FRAME 1024 + 1024 byte | FRAME_OK; bitmap SSD1306 page layout |
| PLAY_BEGIN 24000 | PLAY_READY; mở loa, mic tắt |
| PCM n + n byte | PCM_OK; n chẵn, 1–1024 byte; ACK sau khi ghi I2S |
| PLAY_END | DONE; chờ PC gửi IDLE |
| PING | PONG; heartbeat |
| STOP | STOPPED; đóng I2S |

Firmware timeout 15 giây khi mic/loa đang chạy, 240 giây khi chờ PC. Lỗi framing buộc handshake/reset để không phát dữ liệu lệch khung.

## Quay về echo cũ

Dừng bridge mới bằng Ctrl+C, hoặc `systemctl --user stop astrobot-voice.service` nếu đang chạy service. Nạp lại sketch cũ:
`Speech_Echo.ino` (bản echo cũ), với cùng FQBN; sau đó:

```bash
systemctl --user start esp32-speech.service
```

Không cần phục hồi toàn bộ flash gốc để quay về bài echo. Bản backup flash 16 MB cũ vẫn giữ nguyên ở thư mục thử trước.

## Kết quả kiểm tra tại máy (2026-10-28)

- 12 unittest qua, Arduino compile/nạp đúng cấu hình. Đã kiểm tra MIC/NO_SPEECH/OLED/ACK và playback 9 giây peak 1200.
- RAG câu BHXH thật: 315 ký tự trong 24.72 giây; đây là một mẫu, không phải cam kết độ trễ.
- Cùng đoạn văn thử: TTS toàn bài cần 5.44 giây trước khi có audio; bản prefetch bắt đầu phát sau 2.3 giây, hoàn thành hai đoạn qua board trong 17.98 giây gồm thời gian phát.
- Hey Robot được nhận từ giọng tổng hợp ở gain 1/4/10. Chưa xác nhận wake và vòng hỏi đáp bằng giọng thật sau đổi tên.
- Microphone đã bỏ khuếch đại số x8 gây clipping; vẫn cần thử khoảng cách/giọng người dùng thực tế.


## Cấu hình thử GPU: nghe medium, tra cứu hybrid

Không đổi `.env` hay source backend/web. `start.sh` giữ cấu hình CPU cũ để quay lại. Cấu hình mới dùng PhoWhisper-medium GPU int8_float16 + XTTS GPU, embedding CPU, reranker GPU FP16, Gemini 3.5 Flash qua API. Gemini 2.5 Flash đã thử gọi thật nhưng trả 404, nên dùng 3.5 Flash; API có thể trả 503 khi quá tải.

```bash
uv pip install --python hardware/esp32_voice/.venv/bin/python -r hardware/esp32_voice/requirements-gpu.txt
hardware/esp32_voice/prepare_asr.sh medium
# Dừng RAG/bridge cũ trước khi mở tiến trình thay thế.
# Terminal 1:
hardware/esp32_voice/run_rag_hybrid.sh
# Terminal 2, sau khi RAG và XTTS sẵn sàng:
hardware/esp32_voice/start_gpu.sh
```

`rag_hybrid.py` tái sử dụng pipeline hiện có. Bộ xếp hạng chấm từng cặp, tối đa 1024 token/cặp để tránh vượt VRAM; có thể bỏ sót thông tin ở cuối đoạn khi chấm điểm, còn context gốc gửi AI vẫn được giữ. Chỉ xử lý một lượt RAG cùng lúc. Đã loại phương án đưa toàn bộ tra cứu lên CPU vì reranker mất gần 69 giây trong lượt thử. `ASTROBOT_GEMINI_MODEL` có thể đổi model API riêng tiến trình, không sửa `.env`.

`start_gpu.sh` dùng CUDA12/cuDNN9 trong môi trường bridge riêng. Lỗi GPU báo rõ, không âm thầm đổi model. Muốn quay lại: dừng bridge GPU và RAG hybrid, chạy `run_rag.sh` cùng `start.sh` như trước. Không mở hai bridge cùng lúc. Nếu restart RAG, dừng bridge GPU trước để tránh peak bộ nhớ khi nạp RAG, chờ RAG sẵn sàng rồi chạy bridge.

Kết quả thử trên i5-10400F/RTX 2060 SUPER 8GB: 5 câu XTTS tổng hợp, PhoWhisper-medium GPU lượt đầu 1.21s, bốn lượt sau 0.28–0.37s; còn sai từ, chưa chứng minh chất lượng giọng vùng miền. Hybrid đã trả kết quả tra cứu trong khoảng 3.5s và dùng khoảng 4.7GB GPU ở một thời điểm quan sát (không phải peak đã đảm bảo). 16 unit tests PASS. ESP32 không hiện cổng USB ở cuối lượt thử, nên chưa xác nhận vòng mic–AI–loa trên board với cấu hình này.

Lượt API thử lại thành công: câu hỏi nghỉ thai sản trả lời sau 10.98s; XTTS tạo 200 ký tự đầu trong 4.2s thành 11.47s âm thanh. Một lượt trước gặp Gemini 503; tốc độ và tính sẵn sàng API vẫn biến động.

### Chặn câu trả lời AI bị cắt
Profile hybrid bọc SDK bằng `complete_stream.py`: giữ client gốc sống, đợi trạng thái kết thúc STOP rồi mới chuyển nội dung sang bridge. Output budget 4096; nếu MAX_TOKENS thì bỏ bản dở dang và thử lại một lần với 8192. Stream lỗi/không có trạng thái hoàn tất bị từ chối. `/api/chat` vốn trả toàn bộ câu trả lời nên vẫn giữ giao thức cũ; không sửa backend gốc. Ngân sách lớn hơn có thể tăng thời gian chờ/chi phí token thực tế.


### Chữ OLED đi cùng đoạn đọc

OLED dùng cửa sổ bốn dòng, cuộn từng dòng và giữ lại ba dòng. Mốc cuộn lấy từ word timestamps của PhoWhisper trên chính audio XTTS; không dùng chu kỳ đổi trang cố định. Các từ lệch nhỏ được nội suy; độ khớp dưới 70% thì báo lỗi thay vì phát đoạn có thể thiếu lời. Cùng model ASR đã nạp, không tải thêm model GPU. Mốc cuộn gần lời đọc, không phải timestamp DAC chính xác.

`clear_tts.py` dùng speed 0.85, repetition_penalty 10, temperature 0.65 (thử lại 0.75). Kiểm tra hữu hạn, năng lượng và thời lượng theo số từ; bỏ toàn bộ audio lỗi và tạo lại một lần, không cắt cụt. HTTP chỉ trả 200 và Content-Length sau khi hoàn tất; lỗi trả 502. Guard chưa chứng minh mọi phát âm đều đúng. Peak±1200, nguồn 3V3 giữ nguyên.

Firmware đặt I2C 400kHz để giảm chặn I2S khi cuộn. Đã compile/nạp và phát hai đoạn 10.03s/12.04s trên board; tổng 10.29s/12.29s, đủ 14 FRAME, ACK 42.8–43.4ms. Không ghi âm người dùng; đây là kiểm tra protocol/thời gian, chưa thay thế đánh giá nghe thực tế.

Adapter Gemini yêu cầu dẫn đầy đủ tên văn bản/năm từ context, không đoán hiệu lực. Câu có khoản/điều nhưng thiếu tên hoặc năm sẽ được tạo lại; không phát bản thiếu nguồn. Lượt API thật đã trả Khoản 3 Điều 3 Luật Bảo hiểm xã hội 2014. Tài liệu cũ không tự chứng minh quy định hiện hành.



### Số khoản/điều và âm cuối nhỏ

XTTS tokenizer cho `vi` hiện chỉ dùng basic_cleaners, chưa chuẩn hóa chữ số. `speech_text.py` chuyển số nguyên độc lập sang chữ Việt bằng num2words 0.5.14, ví dụ `Khoản 3 Điều 3.` thành `Khoản ba, Điều ba.`; giữ nguyên ngày, số thập phân, khoảng, mã văn bản, số có zero đầu. Chuẩn hóa trước khi chia trang để chữ OLED và lời đọc cùng nội dung. Đây là đổi cách đọc, không bổ sung tên luật hay sửa giá trị/căn cứ AI.

PCM có leveler nhẹ theo khối 80ms (gain tối đa 2.5, bỏ nền RMS<35, làm mượt gain), giảm chênh lệch âm nhỏ/lớn. Peak vẫn giới hạn±1200; RMS của phần nhỏ có tăng. Không đổi nguồn/amp. Cần nghe đánh giá tiếng nền/méo; không hứa chữa được mọi phát âm sai của XTTS. Mỗi đoạn chỉ ghi log chỉ số/thời lượng sau DONE, không ghi thêm nội dung hay âm thanh mic.

Kiểm tra mới nhất: 40 unit tests PASS; đoạn lỗi cũ lặp hai lần sinh 10.23s audio trong 3.32s, khớp từ đủ ngưỡng. Không coi ngưỡng 70% là xác minh đầy đủ nội dung pháp lý hay mọi phát âm.

Giới hạn chờ AI: SDK Gemini 20s/request, attempts 1; profile tắt retry tầng RAG. Bridge HTTP readtimeout 45s, OLED cập nhật thời gian chờ mỗi 5s. Khi lỗi/timeout, báo trên OLED rồi về chờ gọi. Giới hạn này không bảo đảm Gemini luôn trả lời thành công; tránh đứng im nhiều phút.

## Wi-Fi cấu hình qua web, nguồn riêng

ESP32 có trang cấu hình cục bộ, không còn phải nhập SSID/mật khẩu vào code. Lần đầu hoặc khi không nối được Wi-Fi 30s, robot phát AP `Robot-xxxx`, mật khẩu ngẫu nhiên hiện trên OLED, địa chỉ web `http://192.168.4.1/`. Mở Wi-Fi điện thoại để nối AP này (chấp nhận giữ kết nối dù không có Internet), mở địa chỉ trên, tìm/chọn mạng 2.4GHz rồi nhập mật khẩu và địa chỉ PC/cổng. Trang không tự mở thì nhập địa chỉ thủ công vào trình duyệt. Mạng không có mật khẩu phải đánh dấu xác nhận. Wi-Fi trường có captive login hoặc WPA Enterprise chưa được hỗ trợ.

Robot lưu cấu hình vào NVS, khởi động sau tự nối mạng đã lưu. Muốn đổi mạng chủ động, khi robot đang bật hãy giữ BOOT 3s để mở trang cấu hình; không giữ BOOT trong lúc reset/cấp nguồn vì sẽ vào bootloader. Khi PC mất liên lạc 45s, portal được mở; robot tiếp tục thử kết nối trong nền nếu không có điện thoại cấu hình. AP cấu hình tự tắt sau khi khôi phục được kết nối PC; portal mở bằng BOOT sẽ giữ cho đến khi lưu/khởi động lại.

`compile-wifi` tự chuẩn bị token ghép nối PC (file 0600, Git ignored) và nạp cùng firmware. Wi-Fi không nằm trong header. Qua web có thể đổi cả địa chỉ/cổng/token của PC; trường token để trống giữ mã hiện tại. `configure_wifi.py` hiện chỉ chuẩn bị mã ghép nối, không hỏi Wi-Fi. Không sửa `wifi_config.example.h` theo hướng dẫn cũ.

```bash
hardware/esp32_voice/arduino.sh compile-wifi
systemctl --user stop astrobot-voice.service
hardware/esp32_voice/arduino.sh upload-wifi
```

Trên PC, với RAG/TTS đã chạy, dùng `start_wifi.sh`. Chỉ chạy một bridge. Bản USB giữ riêng trong `Astrobot_Voice/`; bản Wi-Fi ở `Astrobot_WiFi/`. Không đổi chân phụ kiện, nguồn hoặc peak 1200.

**Giới hạn quan trọng:** transport hiện tại là TCP 8765 có token, chỉ dành cho LAN/VPN tin cậy, chưa mã hóa TLS. Không forward cổng này trực tiếp ra Internet. Robot ở trường còn PC ở nhà cần thêm đường truy cập từ xa có mã hóa và transport tương ứng; chỉ cấu hình Wi-Fi không đủ. User đã xác nhận PC ở nhà luôn chạy: không cần mua thêm server, nhưng đường truy cập từ xa vẫn chưa thiết lập. PC hiện có cloudflared, chưa khởi chạy/publish tunnel cho robot. Kết nối mạng trường có thể cô lập thiết bị; hotspot riêng thuận tiện khi báo cáo nhưng vẫn phải có đường tới PC.

Kiểm tra: 47 unit tests PASS gồm TCP/AUTH/EOF và chuẩn bị pairing; firmware portal compile PASS. Chưa nạp bản portal do không có thiết bị USB, chưa kiểm chứng trang web/captive DNS/NVS/reconnect trên board. Chưa xác nhận kết nối trường–nhà. Không coi compile hoặc unit tests là bằng chứng hoạt động thực tế.

## Trò chuyện với Emily trên PC — 14/11/2026

Không cần ESP32. Dùng PhoWhisper-medium cho tiếng Việt, RAG hiện có và conditioning nữ `tts_system/model/voice_main.pth` mới. Tên bản thử là **Emily**. Script tự chọn GPU khi CUDA hoạt động, chuyển CPU khi không có CUDA; CPU chậm hơn và có thể mất hơn một phút để tìm/trả lời. Model XTTS chung giữ nguyên. Script không chọn giọng nam khi thiếu giọng nữ. Tốc độ 1.0 và sampling theo `tts_system/check.py`; cần nghe thật để đánh giá chất lượng.

Chạy từ gốc dự án, mỗi lệnh server ở một terminal, tránh khởi động trùng:

```bash
docker start qdrant
hardware/esp32_voice/run_rag_hybrid.sh
hardware/esp32_voice/run_tts.sh
hardware/esp32_voice/start_pc.sh
```

Mở `http://127.0.0.1:8877`, bấm **Nghe Emily chào** để kiểm tra loa. Bấm **Bật trò chuyện**, cho phép mic, nói **“Hi Emily”**, đọc kiểu Việt **“hai e mi ly”**. Ngừng khoảng một giây và đợi Emily chào rồi mới hỏi. Emily nhận câu hỏi tới khi im 700ms (tối đa 30 giây), hiện transcript, trả lời và đọc. Sau chào chờ 20 giây; sau trả lời nghe tiếp 10 giây rồi về chờ gọi tên. Không nhận micframes khi phát giọng; dùng tai nghe để hạn chế âm vọng sau phát. **Tắt trò chuyện** ngắt mic ngay, chờ lượt đang xử lý kết thúc và không tự phát kết quả đến muộn. Mặt canvas chớp mắt và miệng theo mức audio; tải bản SVG bằng liên kết **Tải mặt robot**.

Khi tắt trò chuyện, có thể **Thu bằng mic** rồi **Kết thúc thu**, kiểm tra/sửa transcript và **Gửi câu hỏi**, hoặc gõ câu hỏi. Trang hiện câu trả lời và thời gian ASR/RAG/TTS; có **Dừng đọc**/**Đọc lại**. Nếu trình duyệt chặn tự phát, bấm nút phát trên thanh audio. Bản thử chưa truyền lịch sử nhiều lượt: mỗi câu cần đủ nội dung. Wake dùng PhoWhisper cục bộ và whitelist câu gọi, chưa phải model KWS đã đo false positive/false negative với giọng người dùng. Không dùng giọng STT/TTS của hệ điều hành. Tên/câu gọi trong firmware và bridge phần cứng cũ chưa được chuyển ở bước PC này.

ASR nhận WAV 16k mono; TTS trả WAV 24k mono và xác minh SHA256 conditioning của dịch vụ đang chạy. Chỉ server thử nghe ởlocalhost; không sửa tunnel/firmware. Không tạo file ghi âm hoặc ghi lịch sử vào webdemo; backend RAG hiện có vẫn có log chẩn đoán. Câu trả lời tham chiếu corpus hiện có, cần đối chiếu căn cứ/hiệu lực khi đánh giá, chưa nghiệm thu chất lượng pháp lý toàn corpus.

Kiểm tra:

```bash
hardware/esp32_voice/run_tests.sh -q
node hardware/esp32_voice/tests/pc_ai_ui_check.cjs
node hardware/esp32_voice/tests/emily_voice_check.cjs
```

## Luồng trả lời Adaptive RAG — 27/11/2026

`rag_hybrid.py` thay `rag.process_web_query` bằng `wrap_answerer(AdaptiveRAG.answer)`; mã trong `rag_system/` giữ nguyên. Mỗi câu hỏi đi qua 6 tầng:

```text
1. Xã giao       answer_flow: clean_question → match_intent (chào hỏi trả ngay)
2. Kho đã duyệt  answer_flow: AnswerBank (kho/answers.json), bỏ qua với câu tình huống cá nhân
3. Phân loại     query_router.classify: lookup | reasoning | follow_up (quy tắc, không gọi AI)
4. Viết lại      lookup: expand_terms (GLOSSARY 32 cặp từ đời thường → thuật ngữ luật)
                 reasoning/follow_up: query_rewriter.rewrite (Gemini, ≤ 6 giây, lỗi → dự phòng tại chỗ)
5. Tìm + đa dạng ≤ 3 truy vấn, gộp theo chunk_id, rerank; context_select.diversify ≤ 2 đoạn/văn bản
                 (trừ văn bản được nêu số hiệu trong câu hỏi)
6. Sinh + thử lại adaptive_prompt (cho phép suy luận có căn cứ); từ chối mà đoạn tốt nhất ≥ 0,5 điểm
                 thì thử lại đúng 1 lần với 10 đoạn, mức suy nghĩ medium
```

Tham số chính (`adaptive_rag.py`, `context_select.py`, `conversation_memory.py`):

| Tham số | Giá trị | Ý nghĩa |
|---|---|---|
| `K_BY_KIND` | lookup 5, reasoning 8, follow_up 8 | số đoạn đưa cho Gemini |
| `THINKING_BY_KIND` | minimal / low / low | mức suy nghĩ Gemini |
| `RETRIEVE_TOP_K`, `SECONDARY_TOP_K` | 16, 8 | số đoạn lấy sau rerank cho truy vấn đầu / truy vấn phụ |
| `MAX_PER_SOURCE` | 2 | số đoạn tối đa mỗi văn bản |
| `RETRY_MIN_SCORE`, `RETRY_K`, `RETRY_THINKING` | 0,5; 10; medium | điều kiện và cấu hình thử lại |
| Bộ nhớ hội thoại | 120 giây, 3 lượt, theo `session` | robot gửi `session: "robot"`; web không gửi `session` thì dùng `web-<user_id>` |

Khóa Gemini: dùng `GEMINI_API_KEY`. Nếu điền `GEMINI_API_KEY_PAID` (và `GEMINI_PAID_BASE_URL` khi mua qua bên bán lại) thì `key_fallback.py` chỉ dùng khóa đó khi khóa chính hết hạn mức gói miễn phí (hết theo ngày: tới 0 giờ giờ Thái Bình Dương; theo phút: chỉ lượt đó). Để trống thì tắt.

Bộ đề đánh giá (120 câu: 45 tra cứu, 40 suy luận, 20 hỏi tiếp, 15 ngoài phạm vi) và cách chạy:

```bash
cd hardware/esp32_voice
.venv/bin/python eval_rag.py --check-data                       # đáp án khớp nguồn trong Qdrant
.venv/bin/python eval_rag.py --label <ten> --prev .runtime/eval/B1-moc.json --delay 5
```

Gói Gemini miễn phí giới hạn 15 lượt/phút và 500 lượt/ngày; câu suy luận/hỏi tiếp gọi Gemini 2 lần nên dùng `--delay 5`. Kết quả ghi `.runtime/eval/<ten>.json`.
