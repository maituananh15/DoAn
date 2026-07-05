"""
start.py — Khởi động toàn bộ hệ thống BHXH Voice Assistant
════════════════════════════════════════════════════════════════
Khởi động đúng thứ tự: TTS → RAG → Client

Cách dùng:
    # Khởi động tất cả (mỗi service 1 terminal riêng)
    python start.py tts      # Terminal 1: khởi động TTS server
    python start.py rag      # Terminal 2: khởi động RAG server
    python start.py client   # Terminal 3: khởi động voice client
    python start.py client --text   # Chế độ gõ text (không cần mic)

    # Kiểm tra toàn bộ hệ thống
    python start.py check
"""

import sys
import os
import subprocess
import time
import requests

# Thêm thư mục rag_system vào path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import TTS_SERVER_URL, RAG_SERVER_URL, TTS_PORT, RAG_PORT


def check_service(url: str, name: str) -> bool:
    """Kiểm tra service đang chạy hay không."""
    try:
        requests.post(url, json={"text": "test"}, timeout=3)
        print(f"  ✅ {name} ({url})")
        return True
    except requests.exceptions.ConnectionError:
        print(f"  ❌ {name} ({url}) — CHƯA CHẠY")
        return False
    except Exception:
        print(f"  ✅ {name} ({url}) — đang chạy")
        return True


def cmd_check():
    print("\n══ Kiểm tra trạng thái hệ thống ══")
    ok_tts = check_service(TTS_SERVER_URL, f"TTS Server  :port {TTS_PORT}")
    ok_rag = check_service(RAG_SERVER_URL, f"RAG Server  :port {RAG_PORT}")
    print()
    if ok_tts and ok_rag:
        print("✅ Hệ thống sẵn sàng! Chạy: python start.py client")
    else:
        print("⚠️  Một số service chưa chạy. Thứ tự khởi động:")
        print("   1. python start.py tts    (Terminal 1)")
        print("   2. python start.py rag    (Terminal 2)")
        print("   3. python start.py client (Terminal 3)")


def cmd_tts():
    """Khởi động TTS server từ thư mục tts_system/."""
    tts_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "tts_system")
    server  = os.path.join(tts_dir, "server.py")

    if not os.path.exists(server):
        print(f"❌ Không tìm thấy: {server}")
        sys.exit(1)

    print(f"🔊 Khởi động TTS Server (từ {tts_dir})...")
    os.chdir(tts_dir)
    os.execv(sys.executable, [sys.executable, server])


def cmd_rag():
    """Khởi động RAG server."""
    rag_dir = os.path.dirname(os.path.abspath(__file__))
    server  = os.path.join(rag_dir, "rag.py")

    print(f"🌐 Khởi động RAG Server...")
    os.chdir(rag_dir)
    os.execv(sys.executable, [sys.executable, server])


def cmd_client(text_mode=False):
    """Khởi động voice client."""
    client_dir  = os.path.dirname(os.path.abspath(__file__))
    client_file = os.path.join(client_dir, "client.py")

    args = [sys.executable, client_file]
    if text_mode:
        args.append("--text")

    os.chdir(client_dir)
    os.execv(sys.executable, args)


# ─── MAIN ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(0)

    cmd = sys.argv[1].lower()

    if cmd == "check":
        cmd_check()
    elif cmd == "tts":
        cmd_tts()
    elif cmd == "rag":
        cmd_rag()
    elif cmd == "client":
        text_mode = "--text" in sys.argv
        cmd_client(text_mode)
    else:
        print(f"Lệnh không hợp lệ: {cmd}")
        print("Dùng: tts | rag | client | check")
        sys.exit(1)