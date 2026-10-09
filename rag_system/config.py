
"""
config.py — Cấu hình trung tâm, đọc từ file .env
Cài thư viện: pip install python-dotenv
"""
import os
from pathlib import Path
from dotenv import load_dotenv

# Tìm và load file .env (từ thư mục gốc dự án)
_env_path = Path(__file__).parent.parent / ".env"
if _env_path.exists():
    load_dotenv(_env_path)
else:
    load_dotenv(Path(__file__).parent / ".env")


def _bool(key: str, default: bool) -> bool:
    """Đọc biến bool từ env (True/False/true/false/1/0)."""
    val = os.getenv(key, "")
    if val.lower() in ("true", "1", "yes"):
        return True
    if val.lower() in ("false", "0", "no"):
        return False
    return default


# ─── API KEYS ────────────────────────────────────────────────────
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
if not GEMINI_API_KEY:
    raise ValueError(
        "GEMINI_API_KEY chưa được set!\n"
        "1. Tạo key tại: https://aistudio.google.com/apikey\n"
        "2. Thêm vào file .env: GEMINI_API_KEY=AIza..."
    )

# ─── MODELS ──────────────────────────────────────────────────────
DENSE_EMBED_MODEL = os.getenv("DENSE_EMBED_MODEL", "truro7/vn-law-embedding")
RERANKER_MODEL    = os.getenv("RERANKER_MODEL",    "cross-encoder/ms-marco-MiniLM-L-6-v2")
GEMINI_MODEL      = os.getenv("GEMINI_MODEL",      "gemini-2.5-flash-lite")

# ─── QDRANT ──────────────────────────────────────────────────────
QDRANT_HOST       = os.getenv("QDRANT_HOST",       "localhost")
QDRANT_PORT       = int(os.getenv("QDRANT_PORT",   "6333"))
COLLECTION_NAME   = os.getenv("COLLECTION_NAME",   "BHXH")

# ─── SERVER PORTS ────────────────────────────────────────────────
TTS_PORT          = int(os.getenv("TTS_PORT",      "3636"))
RAG_PORT          = int(os.getenv("RAG_PORT",      "4040"))
TTS_SERVER_URL    = f"http://localhost:{TTS_PORT}"
RAG_SERVER_URL    = f"http://localhost:{RAG_PORT}"

# ─── RAG PIPELINE ────────────────────────────────────────────────
USE_HYDE          = _bool("USE_HYDE",          False)
USE_EXPAND        = _bool("USE_EXPAND",        False)
RETRIEVAL_TOP_K   = int(os.getenv("RETRIEVAL_TOP_K", "8"))
USE_RERANKER      = _bool("USE_RERANKER",      True)
FINAL_TOP_K       = int(os.getenv("FINAL_TOP_K",     "3"))
USE_COMPRESSION   = _bool("USE_COMPRESSION",   False)
MMR_LAMBDA        = float(os.getenv("MMR_LAMBDA",    "0.65"))

# ─── GENERATION ──────────────────────────────────────────────────
USE_COT           = _bool("USE_COT",           False)
USE_FEWSHOT       = _bool("USE_FEWSHOT",       True)
USE_SELFCHECK     = _bool("USE_SELFCHECK",     False)

# ─── DATA ────────────────────────────────────────────────────────
DATA_DIR          = os.getenv("DATA_DIR",      "data_cminh")

# ─── CLIENT / AUDIO ──────────────────────────────────────────────
SAMPLE_RATE       = 24000
AUDIO_CHANNELS    = 1
STT_LANGUAGE      = "vi-VN"
LISTEN_TIMEOUT    = 5
PHRASE_TIME_LIMIT = 10
EXIT_KEYWORDS     = {"thoát", "tắt", "exit", "quit", "dừng"}