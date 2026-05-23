import json
import requests
import numpy as np
import sounddevice as sd
import time
import speech_recognition as sr

# Cấu hình âm thanh (Khớp với XTTS)
SAMPLE_RATE = 24000
CHANNELS = 1
RAG_SERVER_URL = "http://localhost:4040"  # Gọi vào RAG Server thay vì LLM

def listen_and_transcribe():
    """Hàm bật Mic, ghi âm và chuyển thành Text (STT)"""
    r = sr.Recognizer()
    with sr.Microphone() as source:
        print("\n" + "="*40)
        print("🎤 AI Đang lắng nghe... (Hãy nói gì đó)")
        # Chỉnh độ nhạy theo tiếng ồn môi trường
        r.adjust_for_ambient_noise(source, duration=0.5) 
        try:
            # Lắng nghe tối đa 5 giây im lặng, giới hạn câu nói 10 giây
            audio = r.listen(source, timeout=5, phrase_time_limit=10)
            print("🔄 Đang chuyển giọng nói thành văn bản...")
            
            # Sử dụng Google STT tiếng Việt
            text = r.recognize_google(audio, language="vi-VN")
            print(f"✍️ Bạn đã nói: '{text}'")
            return text
        except sr.WaitTimeoutError:
            print("⚠️ Không nghe thấy bạn nói gì.")
            return None
        except sr.UnknownValueError:
            print("⚠️ Không thể nhận diện được giọng nói.")
            return None
        except sr.RequestError as e:
            print(f"❌ Lỗi kết nối Google STT API: {e}")
            return None

def start_client():
    stream = sd.OutputStream(samplerate=SAMPLE_RATE, channels=CHANNELS, dtype='int16')
    stream.start()

    try:
        while True:
            # 1. Thu âm & STT
            input_text = listen_and_transcribe()
            
            if not input_text:
                time.sleep(1) # Nghỉ 1 chút rồi nghe lại
                continue
                
            if input_text.lower() in ['thoát', 'tắt', 'exit']:
                print("👋 Tạm biệt!")
                break
                    
            print("⏳ Đang gửi yêu cầu lên hệ thống RAG...")
            start_total = time.time()
            first_chunk_time = None

            # 2. Gửi Text lên RAG Server và nhận Stream Âm thanh trả về
            try:
                with requests.post(RAG_SERVER_URL, json={"text": input_text}, stream=True) as r:
                    if r.status_code != 200:
                        print(f"❌ Lỗi từ RAG server: Mã {r.status_code}")
                        continue

                    for chunk in r.iter_content(chunk_size=4096):
                        if chunk:
                            if first_chunk_time is None:
                                first_chunk_time = time.time()
                                print(f"🎧 AI bắt đầu nói sau {first_chunk_time - start_total:.2f} giây")

                            # 3. Phát âm thanh ra loa
                            audio_array = np.frombuffer(chunk, dtype='int16')
                            stream.write(audio_array)

                end_total = time.time()
                print(f"✅ Đã phát xong (tổng thời gian xử lý: {end_total - start_total:.2f} giây)\n")
            except requests.exceptions.ConnectionError:
                print(f"❌ Không thể kết nối tới RAG Server tại {RAG_SERVER_URL}")
                time.sleep(2)

    except KeyboardInterrupt:
        print("\n🛑 Dừng Client.")
    except Exception as e:
        print(f"❌ Lỗi hệ thống: {e}")
    finally:
        stream.stop()
        stream.close()

if __name__ == "__main__":
    start_client()