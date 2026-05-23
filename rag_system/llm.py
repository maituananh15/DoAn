# import os
# import json
# import requests
# import google.generativeai as genai
# from http.server import BaseHTTPRequestHandler, HTTPServer

# # --- CẤU HÌNH ---
# GEMINI_API_KEY = "AIzaSyA4ZUrTkwMfo7yUh63DU3Fh3IXLa5LkB-A"
# TTS_SERVER_URL = "http://localhost:3636"

# genai.configure(api_key=GEMINI_API_KEY)
# model = genai.GenerativeModel('gemini-2.5-flash-lite')

# class LLMHandler(BaseHTTPRequestHandler):
#     def do_POST(self):
#         content_length = int(self.headers['Content-Length'])
#         post_data = self.rfile.read(content_length)
#         request_json = json.loads(post_data.decode('utf-8'))
#         user_input = request_json.get("text", "")
        
#         print(f"\n🤖 Đang xử lý câu hỏi: {user_input}")

#         try:
#             # 1. Gọi Gemini với chế độ STREAM=TRUE
#             response = model.generate_content(user_input, stream=True)

#             self.send_response(200)
#             self.send_header('Content-type', 'application/octet-stream')
#             self.send_header('Transfer-Encoding', 'chunked')
#             self.end_headers()

#             buffer_text = ""
            
#             # 2. Vừa nhận chữ từ LLM vừa xử lý ngay
#             for chunk in response:
#                 buffer_text += chunk.text
                
#                 # Tìm vị trí dấu câu gần nhất để ngắt nhịp (, . ! ? \n)
#                 last_punct_idx = max(
#                     buffer_text.rfind('.'), buffer_text.rfind(','),
#                     buffer_text.rfind('!'), buffer_text.rfind('?'), 
#                     buffer_text.rfind('\n')
#                 )

#                 if last_punct_idx != -1:
#                     # Lấy ra câu hoàn chỉnh
#                     sentence = buffer_text[:last_punct_idx+1].strip()
#                     # Phần chưa hoàn chỉnh giữ lại cho vòng lặp sau
#                     buffer_text = buffer_text[last_punct_idx+1:].strip()

#                     if len(sentence) > 2:
#                         print(f"⏩ Đang gửi câu sang TTS: {sentence}")
#                         self.send_to_tts_and_forward(sentence)

#             # 3. Gửi nốt đoạn text cuối cùng nếu không kết thúc bằng dấu câu
#             if buffer_text.strip():
#                 print(f"⏩ Đang gửi câu sang TTS: {buffer_text.strip()}")
#                 self.send_to_tts_and_forward(buffer_text.strip())

#             # Kết thúc stream về client
#             self.wfile.write(b'0\r\n\r\n')
#             print("✅ Đã xử lý xong toàn bộ câu trả lời.")

#         except Exception as e:
#             print(f"❌ Lỗi tại LLM Server: {e}")

#     def send_to_tts_and_forward(self, text):
#         """Hàm phụ trợ gửi 1 câu sang TTS và forward âm thanh về Client"""
#         try:
#             with requests.post(TTS_SERVER_URL, json={"text": text}, stream=True) as r:
#                 for audio_chunk in r.iter_content(chunk_size=4096):
#                     if audio_chunk:
#                         chunk_size = hex(len(audio_chunk))[2:].encode('utf-8')
#                         self.wfile.write(chunk_size + b'\r\n')
#                         self.wfile.write(audio_chunk + b'\r\n')
#                         self.wfile.flush()
#         except Exception as e:
#             print(f"❌ Lỗi kết nối tới TTS Server: {e}")

# if __name__ == "__main__":
#     port = 5050
#     print(f"🚀 LLM Gateway đang chạy tại http://localhost:{port}")
#     httpd = HTTPServer(('', port), LLMHandler)
#     httpd.serve_forever()


import os
import json
import requests
import re
import google.generativeai as genai
from http.server import BaseHTTPRequestHandler, HTTPServer

# --- CẤU HÌNH ---
# Lưu ý: Nên dùng biến môi trường os.getenv('GEMINI_API_KEY') thay vì hardcode để bảo mật
GEMINI_API_KEY = "AIzaSyA4ZUrTkwMfo7yUh63DU3Fh3IXLa5LkB-A" 
TTS_SERVER_URL = "http://localhost:3636"
PORT = 5050

genai.configure(api_key=GEMINI_API_KEY)
model = genai.GenerativeModel('gemini-2.5-flash-lite')

def clean_text_for_tts(text):
    """
    Hàm chắt lọc, dọn dẹp markdown để TTS đọc tự nhiên hơn.
    Xóa các ký tự in đậm, in nghiêng, tiêu đề (**, *, #, _, ~, `).
    """
    text = re.sub(r'\*|\#|_|~|`', '', text) 
    return text.strip()

class LLMHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        content_length = int(self.headers['Content-Length'])
        post_data = self.rfile.read(content_length)
        request_json = json.loads(post_data.decode('utf-8'))
        
        # Nhận Augmented Prompt (Context + Câu hỏi) từ rag.py gửi sang
        prompt = request_json.get("text", "")
        
        print(f"\n🤖 Đã nhận prompt từ RAG, độ dài: {len(prompt)} ký tự")

        try:
            # 1. Gọi Gemini với chế độ STREAM=TRUE
            response = model.generate_content(prompt, stream=True)

            self.send_response(200)
            self.send_header('Content-type', 'application/octet-stream')
            self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()

            buffer_text = ""
            
            # 2. Vừa nhận chữ từ LLM vừa xử lý ngay
            for chunk in response:
                buffer_text += chunk.text
                
                # Tìm vị trí dấu câu gần nhất để ngắt nhịp (, . ! ? \n)
                last_punct_idx = max(
                    buffer_text.rfind('.'), buffer_text.rfind(','),
                    buffer_text.rfind('!'), buffer_text.rfind('?'), 
                    buffer_text.rfind('\n')
                )

                if last_punct_idx != -1:
                    # Lấy ra câu hoàn chỉnh và dọn dẹp markdown
                    sentence = buffer_text[:last_punct_idx+1].strip()
                    sentence = clean_text_for_tts(sentence)
                    
                    # Phần chưa hoàn chỉnh giữ lại cho vòng lặp sau
                    buffer_text = buffer_text[last_punct_idx+1:].strip()

                    if len(sentence) > 2:
                        print(f"⏩ Đang gửi câu sang TTS: {sentence}")
                        self.send_to_tts_and_forward(sentence)

            # 3. Gửi nốt đoạn text cuối cùng nếu không kết thúc bằng dấu câu
            if buffer_text.strip():
                final_sentence = clean_text_for_tts(buffer_text)
                print(f"⏩ Đang gửi câu sang TTS: {final_sentence}")
                self.send_to_tts_and_forward(final_sentence)

            # Kết thúc stream về client
            self.wfile.write(b'0\r\n\r\n')
            print("✅ Đã xử lý xong toàn bộ câu trả lời.")

        except Exception as e:
            print(f"❌ Lỗi tại LLM Server: {e}")
            self.send_error(500, f"Internal Server Error: {str(e)}")

    def send_to_tts_and_forward(self, text):
        """Hàm phụ trợ gửi 1 câu sang TTS và forward âm thanh dạng chunk về Client"""
        try:
            with requests.post(TTS_SERVER_URL, json={"text": text}, stream=True) as r:
                for audio_chunk in r.iter_content(chunk_size=4096):
                    if audio_chunk:
                        chunk_size = hex(len(audio_chunk))[2:].encode('utf-8')
                        self.wfile.write(chunk_size + b'\r\n')
                        self.wfile.write(audio_chunk + b'\r\n')
                        self.wfile.flush()
        except Exception as e:
            print(f"❌ Lỗi kết nối tới TTS Server: {e}")

if __name__ == "__main__":
    print(f"🚀 LLM Gateway đang chạy tại http://localhost:{PORT}")
    httpd = HTTPServer(('', PORT), LLMHandler)
    httpd.serve_forever()