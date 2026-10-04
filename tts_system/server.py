import os
import json
import torch
import re
from http.server import BaseHTTPRequestHandler, HTTPServer
from TTS.tts.configs.xtts_config import XttsConfig
from TTS.tts.models.xtts import Xtts

# ─── CONFIG ──────────────────────────────────────────────────────────────────
MODEL_DIR    = "model/"
LATENTS_FILE = f"{MODEL_DIR}voice_main.pth"
TTS_PORT     = 3636
device       = "cuda:0" if torch.cuda.is_available() else "cpu"

# ─── LOAD MODEL ──────────────────────────────────────────────────────────────
print("⏳ Đang tải mô hình XTTS...")
config = XttsConfig()
config.load_json(f"{MODEL_DIR}config.json")
XTTS_MODEL = Xtts.init_from_config(config)
XTTS_MODEL.load_checkpoint(
    config,
    checkpoint_path = f"{MODEL_DIR}model.pth",
    vocab_path      = f"{MODEL_DIR}vocab_xtts.json",
    use_deepspeed   = False,
)
XTTS_MODEL.to(device)

latents           = torch.load(LATENTS_FILE, map_location=device, weights_only=True)
gpt_cond_latent   = latents["gpt_cond_latent"].to(device)
speaker_embedding = latents["speaker_embedding"].to(device)
print(f"✅ XTTS sẵn sàng! Device: {device}")


# ─── TEXT SPLITTING ───────────────────────────────────────────────────────────

def split_text_smartly(text: str, min_words: int = 5) -> list[str]:
    phrases = re.split(r'([.!?;])', text)
    chunks, current = [], ""
    for i in range(0, len(phrases) - 1, 2):
        phrase = phrases[i].strip()
        punct  = phrases[i + 1].strip() if i + 1 < len(phrases) else ""
        if not phrase:
            continue
        current += phrase + punct + " "
        if len(current.split()) >= min_words:
            chunks.append(current.strip())
            current = ""
    if len(phrases) % 2 != 0 and phrases[-1].strip():
        current += phrases[-1].strip()
    if current.strip():
        if chunks:
            chunks[-1] += " " + current.strip()
        else:
            chunks.append(current.strip())
    return [c for c in chunks if c.strip()]


# ─── HTTP HANDLER ─────────────────────────────────────────────────────────────

class StreamingTTSHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            length     = int(self.headers['Content-Length'])
            body       = json.loads(self.rfile.read(length).decode('utf-8'))
            input_text = body.get("text", "").strip()

            if not input_text:
                self.send_error(400, "No text")
                return

            chunks = split_text_smartly(input_text)
            if not chunks:
                self.send_error(400, "Empty after split")
                return

            print(f"🚀 TTS: {len(chunks)} chunk(s) | '{input_text[:60]}'")

            self.send_response(200)
            self.send_header('Content-type', 'application/octet-stream')
            self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()

            with torch.inference_mode():
                for i, text_chunk in enumerate(chunks):
                    outputs = XTTS_MODEL.inference(
                        text               = text_chunk,
                        language           = "vi",
                        gpt_cond_latent    = gpt_cond_latent,
                        speaker_embedding  = speaker_embedding,
                        repetition_penalty = 2.0,
                        temperature        = 0.7,
                        speed              = 0.95,
                    )
                    audio_data = (outputs["wav"] * 32767).astype('int16').tobytes()

                    try:
                        chunk_size = hex(len(audio_data))[2:].encode('utf-8')
                        self.wfile.write(chunk_size + b'\r\n')
                        self.wfile.write(audio_data + b'\r\n')
                        self.wfile.flush()
                        print(f"   ✓ chunk {i+1}/{len(chunks)}")
                    except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                        print(f"   ⚠ Client ngắt kết nối ở chunk {i+1}")
                        return  # Dừng gửi, không crash

            # Kết thúc chunked stream
            try:
                self.wfile.write(b'0\r\n\r\n')
                self.wfile.flush()
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                pass  # Bình thường nếu client đã đóng

        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            print("⚠ Client ngắt kết nối.")
        except Exception as e:
            print(f"❌ Lỗi TTS handler: {e}")

    def log_message(self, format, *args):
        pass


# ─── MAIN ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    httpd = HTTPServer(('', TTS_PORT), StreamingTTSHandler)
    print("=" * 40)
    print(f"🔊 TTS Server : http://localhost:{TTS_PORT}")
    print(f"🖥️  Device     : {device}")
    print("=" * 40)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n🛑 TTS Server dừng.")
        httpd.server_close()
