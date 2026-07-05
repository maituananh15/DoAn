import json
import requests
import numpy as np
import sounddevice as sd
import time
import speech_recognition as sr

# ─── CONFIG ──────────────────────────────────────────────────────────────────
SAMPLE_RATE     = 24000
CHANNELS        = 1
RAG_SERVER_URL  = "http://localhost:4040"
REQUEST_TIMEOUT = 180       # tăng lên 3 phút — rerank + generation có thể lâu
EXIT_KEYWORDS   = {'thoát', 'tắt', 'exit', 'quit', 'dừng'}


def listen_and_transcribe():
    r = sr.Recognizer()
    with sr.Microphone() as source:
        print("\n" + "="*40)
        print("🎤  Đang lắng nghe... (nói gì đó)")
        r.adjust_for_ambient_noise(source, duration=0.5)
        try:
            audio = r.listen(source, timeout=5, phrase_time_limit=10)
            print("🔄  Đang nhận dạng giọng nói...")
            text = r.recognize_google(audio, language="vi-VN")
            print(f"✍️   Bạn nói: \"{text}\"")
            return text
        except sr.WaitTimeoutError:
            print("⏱️   Không nghe thấy gì.")
            return None
        except sr.UnknownValueError:
            print("❓  Không nhận dạng được giọng nói.")
            return None
        except sr.RequestError as e:
            print(f"❌  Lỗi Google STT: {e}")
            return None


def query_and_play(text: str, audio_stream: sd.OutputStream):
    print(f"⏳  Đang xử lý (pipeline RAG + TTS)...")
    t_start        = time.time()
    first_audio_at = None
    got_any_audio  = False

    try:
        with requests.post(
            RAG_SERVER_URL,
            json    = {"text": text},
            stream  = True,
            timeout = REQUEST_TIMEOUT,   # ← tăng từ 60s lên 180s
        ) as r:
            if r.status_code != 200:
                print(f"❌  RAG server lỗi: HTTP {r.status_code}")
                return

            for chunk in r.iter_content(chunk_size=4096):
                if not chunk:
                    continue

                if first_audio_at is None:
                    first_audio_at = time.time()
                    print(f"🔊  AI bắt đầu nói sau {first_audio_at - t_start:.1f}s")

                got_any_audio = True
                audio_array = np.frombuffer(chunk, dtype=np.int16)
                audio_stream.write(audio_array)

        elapsed = time.time() - t_start
        if got_any_audio:
            print(f"✅  Xong (tổng {elapsed:.1f}s)")
        else:
            print(f"⚠️   Không nhận được audio (elapsed {elapsed:.1f}s)")

    except requests.exceptions.Timeout:
        print(f"❌  Timeout sau {REQUEST_TIMEOUT}s — pipeline quá chậm.")
        print("    Thử giảm RETRIEVAL_TOP_K trong config.py.")
    except requests.exceptions.ConnectionError:
        print(f"❌  Không kết nối được RAG Server tại {RAG_SERVER_URL}")
        print("    Hãy chạy python rag.py trước.")
        time.sleep(2)
    except Exception as e:
        print(f"❌  Lỗi không xác định: {e}")


def start_client():
    print("\n" + "═"*50)
    print("  BHXH Voice Assistant — Astrobot")
    print("  Nói 'thoát' hoặc nhấn Ctrl+C để dừng")
    print("═"*50 + "\n")

    stream = sd.OutputStream(
        samplerate = SAMPLE_RATE,
        channels   = CHANNELS,
        dtype      = 'int16',
    )
    stream.start()

    try:
        while True:
            input_text = listen_and_transcribe()

            if not input_text:
                time.sleep(0.5)
                continue

            if input_text.lower().strip() in EXIT_KEYWORDS:
                print("👋  Tạm biệt!")
                break

            query_and_play(input_text, stream)

    except KeyboardInterrupt:
        print("\n🛑  Dừng client.")
    finally:
        stream.stop()
        stream.close()


if __name__ == "__main__":
    start_client()