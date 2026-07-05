# """
# config.py — Cấu hình trung tâm cho toàn bộ hệ thống RAG BHXH
# Chỉnh sửa file này để thay đổi cấu hình, không cần sửa code.
# """
# import os

# # ─── API KEYS ────────────────────────────────────────────────────────────────
# GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "AQ.Ab8RN6I3c_zEMqb4f_reclIatv3gkH7g2i5jIT68ydlBVf5aow")

# # ─── MODELS ──────────────────────────────────────────────────────────────────
# DENSE_EMBED_MODEL = "all-MiniLM-L6-v2"

# # ⚡ RERANKER: ms-marco-MiniLM-L-6-v2 nhanh hơn bge-reranker-v2-m3 khoảng 6 lần
# # Đánh đổi: accuracy giảm ~5% nhưng latency giảm từ 43s → ~3s
# RERANKER_MODEL    = "cross-encoder/ms-marco-MiniLM-L-6-v2"

# GEMINI_MODEL      = "gemini-2.5-flash-lite"

# # ─── QDRANT ──────────────────────────────────────────────────────────────────
# QDRANT_HOST       = "localhost"
# QDRANT_PORT       = 6333
# COLLECTION_NAME   = "BHXH"

# # ─── SERVER PORTS ────────────────────────────────────────────────────────────
# TTS_PORT          = 3636
# RAG_PORT          = 4040
# TTS_SERVER_URL    = f"http://localhost:{TTS_PORT}"
# RAG_SERVER_URL    = f"http://localhost:{RAG_PORT}"

# # ─── RAG PIPELINE ────────────────────────────────────────────────────────────
# # Tầng 1 - Pre-retrieval
# # ⚡ TẮT HyDE: tiết kiệm ~20-24s mỗi query (HyDE gọi Gemini API thêm 1 lần)
# # Bật lại khi câu hỏi phức tạp và không cần tốc độ
# USE_HYDE          = False   # ← ĐỔI True→False: tiết kiệm 20s+
# USE_EXPAND        = False

# # Tầng 2 - Retrieval
# # ⚡ Giảm top_k: ít candidates hơn → rerank nhanh hơn
# RETRIEVAL_TOP_K   = 8       # ← ĐỔI 10→8
# USE_RERANKER      = True

# # Tầng 3 - Post-retrieval
# # ⚡ Giảm final_top_k: ít token hơn → Gemini generate nhanh hơn
# FINAL_TOP_K       = 3       # ← ĐỔI 5→3
# USE_COMPRESSION   = False
# MMR_LAMBDA        = 0.65

# # Tầng 4 - Generation
# USE_COT           = False   # ← ĐỔI True→False: CoT thêm ~1-2s và nhiều token
# USE_FEWSHOT       = True
# USE_SELFCHECK     = False

# # ─── CLIENT / AUDIO ──────────────────────────────────────────────────────────
# SAMPLE_RATE       = 24000
# AUDIO_CHANNELS    = 1
# STT_LANGUAGE      = "vi-VN"
# LISTEN_TIMEOUT    = 5
# PHRASE_TIME_LIMIT = 10
# EXIT_KEYWORDS     = {"thoát", "tắt", "exit", "quit", "dừng"}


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
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
if not GEMINI_API_KEY:
    raise ValueError(
        "GEMINI_API_KEY chưa được set!\n"
        "1. Tạo key tại: https://aistudio.google.com/apikey\n"
        "2. Thêm vào file .env: GEMINI_API_KEY=AIza..."
    )

# ─── MODELS ──────────────────────────────────────────────────────
DENSE_EMBED_MODEL = os.getenv("DENSE_EMBED_MODEL", "all-MiniLM-L6-v2")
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