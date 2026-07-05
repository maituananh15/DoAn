
## Cài đặt

### Yêu cầu hệ thống

- Ubuntu 20.04+ (hoặc Debian-based)
- Python 3.10+
- NVIDIA GPU (khuyến nghị — TTS và rerank dùng CUDA)
- Docker

### Bước 1 — Cài gói hệ thống

```bash
# Đọc file .doc cũ (Word 97-2003)
sudo apt install libreoffice

# Âm thanh (mic + loa)
sudo apt install portaudio19-dev flac
```

### Bước 2 — Tạo môi trường Python

```bash
conda create -n bhxh python=3.10
conda activate bhxh
pip install -r requirements.txt
```

### Bước 3 — Khởi động Qdrant bằng Docker

```bash
docker run -d \
  --name qdrant \
  -p 6333:6333 \
  -v $(pwd)/qdrant_storage:/qdrant/storage \
  qdrant/qdrant

# Kiểm tra: mở http://localhost:6333/dashboard
```

> Lần sau chỉ cần `docker start qdrant` — data vẫn được giữ nguyên.

### Bước 4 — Tải model XTTS

```bash
cd tts_system/
python check.py
```

### Bước 5 — Cấu hình API key

Mở `rag_system/config.py` và điền Gemini API key:

```python
GEMINI_API_KEY = "AIza...key_của_bạn..."
```

Lấy key tại: [aistudio.google.com/apikey](https://aistudio.google.com/apikey)

### Bước 6 — Index dữ liệu BHXH

Đặt các file `.doc`/`.docx` vào thư mục `data_cminh/`, sau đó chạy:

```bash
cd rag_system/
python createDB.py
```

Quá trình này sẽ:
- Đọc và chunking tài liệu theo cấu trúc pháp lý (Chương → Điều → Khoản)
- Tạo dense embedding (MiniLM) + sparse BM25
- Lưu vào Qdrant collection `BHXH`

---

## Chạy hệ thống

Mở **3 terminal riêng biệt**, chạy theo thứ tự:

```bash
# Terminal 1 — TTS Server (chạy từ thư mục tts_system/)
cd tts_system/
python server.py

# Terminal 2 — RAG Server (sau khi TTS sẵn sàng)
cd rag_system/
python rag.py

# Terminal 3 — Voice Client (sau khi RAG sẵn sàng)
cd rag_system/
python client.py

# Hoặc chế độ gõ text (không cần mic, dùng để test)
python client.py --text
```

### Kiểm tra hệ thống

```bash
# Kiểm tra Qdrant
curl http://localhost:6333/collections

# Kiểm tra TTS server
curl -X POST http://localhost:3636 \
  -H "Content-Type: application/json" \
  -d '{"text": "Xin chào"}'

# Kiểm tra RAG server
curl -X POST http://localhost:4040 \
  -H "Content-Type: application/json" \
  -d '{"text": "Nghỉ thai sản được mấy tháng?"}'
```

---

