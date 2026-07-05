"""
createDB.py  —  Pipeline nạp dữ liệu BHXH vào Qdrant (Ubuntu Linux version)
═══════════════════════════════════════════════════════════════════════════════
Khác với Windows version:
  ✓ Đọc .doc  → LibreOffice convert sang .docx rồi đọc (1 dòng lệnh)
  ✓ Đọc .docx → python-docx đọc thẳng (giữ nguyên)
  ✓ Không cần decode UTF-16LE thủ công
  ✓ Qdrant chạy qua Docker: docker run -p 6333:6333 qdrant/qdrant

Cách chạy:
  # 1. Khởi động Qdrant (1 lần)
  docker run -d -p 6333:6333 -v $(pwd)/qdrant_storage:/qdrant/storage qdrant/qdrant

  # 2. Chạy indexing
  python createDB.py

Yêu cầu:
  pip install python-docx sentence-transformers qdrant-client fastembed
  sudo apt install libreoffice   # để đọc file .doc cũ
"""

import os
import re
import uuid
import time
import shutil
import logging
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Optional

from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from docx.table import Table
from sentence_transformers import SentenceTransformer
from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance, VectorParams,
    SparseVectorParams, SparseIndexParams,
    PointStruct, SparseVector,
)

try:
    from fastembed import SparseTextEmbedding
    SPARSE_AVAILABLE = True
except ImportError:
    SPARSE_AVAILABLE = False
    logging.warning("fastembed chưa cài — chỉ dùng dense. Cài: pip install fastembed")

# ─── CONFIG ──────────────────────────────────────────────────────────────────
DATA_DIR        = "data_bhxh"
COLLECTION_NAME = "BHXH"
DENSE_MODEL     = "all-MiniLM-L6-v2"
SPARSE_MODEL    = "Qdrant/bm25"
DENSE_DIM       = 384
CHUNK_MAX_LINES = 8
OVERLAP_LINES   = 2
MIN_CHUNK_CHARS = 40
BATCH_SIZE      = 64
MAX_RETRIES     = 3
SUPPORTED_EXT   = {".doc", ".docx"}

# LibreOffice binary (Ubuntu)
LIBREOFFICE_BIN = shutil.which("libreoffice") or shutil.which("soffice") or "libreoffice"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# ─── DATA CLASS ──────────────────────────────────────────────────────────────

@dataclass
class Chunk:
    id          : str
    text        : str        # enriched (header + raw) — cho LLM đọc
    raw_text    : str        # nội dung thuần — để EMBED
    source_file : str
    chuong      : str
    dieu        : str
    chunk_type  : str        # "legal" | "table"
    dense_vector : list = field(default_factory=list)
    sparse_indices: list = field(default_factory=list)
    sparse_values : list = field(default_factory=list)


# ─── 1. ĐỌC FILE (Linux version — đơn giản hơn Windows) ─────────────────────

def serialize_table(table: Table) -> str:
    """
    Chuyển bảng Word thành text có cấu trúc.
    VD: "Đối tượng: Người lao động | Mức đóng: 8%"
    """
    rows = []
    for row in table.rows:
        cells = [cell.text.strip() for cell in row.cells]
        if any(cells):
            rows.append(cells)

    if not rows:
        return ""

    # Hàng đầu là header nếu không toàn số/ký hiệu
    def is_header(row):
        non_empty = [c for c in row if c]
        if not non_empty:
            return False
        numeric = sum(1 for c in non_empty if re.match(r"^[\d\.,\s%]+$", c))
        return numeric < len(non_empty) / 2

    has_header = len(rows) > 1 and is_header(rows[0])
    headers    = rows[0] if has_header else [f"Cột {i+1}" for i in range(len(rows[0]))]
    data_rows  = rows[1:] if has_header else rows

    lines = ["[BẢNG]"]
    for row in data_rows:
        pairs = []
        for i, cell in enumerate(row):
            if cell:
                col = headers[i] if i < len(headers) else f"Cột {i+1}"
                pairs.append(f"{col}: {cell}")
        if pairs:
            lines.append(" | ".join(pairs))

    return "\n".join(lines)


def read_docx(path: str) -> str:
    """
    Đọc .docx bằng python-docx.
    Duyệt theo thứ tự xuất hiện trong file (paragraph xen kẽ table).
    """
    try:
        doc   = Document(path)
        parts = []

        for child in doc.element.body.iterchildren():
            tag = child.tag.split("}")[-1] if "}" in child.tag else child.tag

            if tag == "p":
                para = Paragraph(child, doc)
                t = para.text.strip()
                if t:
                    parts.append(t)

            elif tag == "tbl":
                table      = Table(child, doc)
                serialized = serialize_table(table)
                if serialized:
                    parts.append(serialized)

        return "\n".join(parts)

    except Exception as e:
        log.error(f"Lỗi đọc docx {path}: {e}")
        return ""


def read_doc(path: str) -> str:
    """
    Đọc .doc (Word 97-2003) trên Linux bằng LibreOffice.
    LibreOffice convert .doc → .docx trong thư mục temp rồi đọc bằng python-docx.
    Đơn giản và chính xác hơn nhiều so với decode UTF-16LE thủ công trên Windows.
    """
    if not shutil.which(LIBREOFFICE_BIN.split("/")[-1]):
        log.error(
            "LibreOffice chưa cài. Cài bằng: sudo apt install libreoffice\n"
            "Hoặc convert thủ công: libreoffice --headless --convert-to docx file.doc"
        )
        return ""

    with tempfile.TemporaryDirectory() as tmpdir:
        try:
            # LibreOffice convert .doc → .docx (headless = không cần màn hình)
            result = subprocess.run(
                [
                    LIBREOFFICE_BIN,
                    "--headless",
                    "--convert-to", "docx",
                    "--outdir", tmpdir,
                    path,
                ],
                capture_output = True,
                text           = True,
                timeout        = 30,
            )

            if result.returncode != 0:
                log.error(f"LibreOffice lỗi convert {path}: {result.stderr}")
                return ""

            # Tìm file .docx vừa tạo
            basename = os.path.splitext(os.path.basename(path))[0]
            docx_path = os.path.join(tmpdir, f"{basename}.docx")

            if not os.path.exists(docx_path):
                log.error(f"Không tìm thấy file output: {docx_path}")
                return ""

            content = read_docx(docx_path)
            log.info(f"   LibreOffice convert OK → {len(content)} ký tự")
            return content

        except subprocess.TimeoutExpired:
            log.error(f"LibreOffice timeout khi convert {path}")
            return ""
        except Exception as e:
            log.error(f"Lỗi đọc doc {path}: {e}")
            return ""


def read_file(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".docx":
        return read_docx(path)
    if ext == ".doc":
        return read_doc(path)
    return ""


# ─── 2. CHUNKING ─────────────────────────────────────────────────────────────

RE_CHUONG = re.compile(r"(?i)^Chương\s+[IVXLCDM\d]+")
RE_DIEU   = re.compile(r"(?i)^Điều\s+\d+[\.:]?")
RE_KHOAN  = re.compile(r"^\d+\.")
RE_DIEM   = re.compile(r"^[a-zđ]\)", re.IGNORECASE)
RE_TABLE  = re.compile(r"^\[BẢNG\]")


def chunk_text(text: str, filename: str) -> list[Chunk]:
    """
    Chunking theo cấu trúc pháp lý: Chương → Điều → Khoản/Điểm.

    Cải tiến:
    [1] raw_text tách khỏi enriched text → embed không nhiễu metadata
    [2] Sliding window overlap 2 dòng → chunk liền mạch ngữ nghĩa
    [3] Block [BẢNG] giữ nguyên thành 1 chunk riêng
    """
    if not text or len(text.strip()) < 10:
        return []

    chunks: list[Chunk] = []
    current_chuong = "Chưa xác định"
    current_dieu   = "Chưa xác định"
    current_lines: list[str] = []
    overlap_buffer: list[str] = []

    def flush(chunk_type: str = "legal"):
        nonlocal current_lines, overlap_buffer

        raw = "\n".join(current_lines).strip()
        if len(raw) >= MIN_CHUNK_CHARS:
            enriched = f"[Nguồn: {filename} | {current_chuong} | {current_dieu}]\n{raw}"
            chunks.append(Chunk(
                id          = str(uuid.uuid4()),
                text        = enriched,
                raw_text    = raw,
                source_file = filename,
                chuong      = current_chuong,
                dieu        = current_dieu,
                chunk_type  = chunk_type,
            ))
            if chunk_type == "legal":
                overlap_buffer = (current_lines[-OVERLAP_LINES:]
                                  if len(current_lines) >= OVERLAP_LINES
                                  else current_lines[:])
            else:
                overlap_buffer = []
        current_lines = []

    def start_new_chunk(seed_line: str = ""):
        nonlocal current_lines
        current_lines = list(overlap_buffer)
        if seed_line:
            current_lines.append(seed_line)

    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        i += 1

        if not line:
            continue

        # Block bảng — gom thành 1 chunk độc lập
        if RE_TABLE.match(line):
            flush()
            table_lines = [line]
            while i < len(lines):
                next_line = lines[i].strip()
                if not next_line or RE_DIEU.match(next_line) or RE_CHUONG.match(next_line):
                    break
                table_lines.append(next_line)
                i += 1
            current_lines = table_lines
            flush(chunk_type="table")
            start_new_chunk()
            continue

        # Chương — chỉ cập nhật metadata
        if RE_CHUONG.match(line):
            flush()
            current_chuong = line
            overlap_buffer = []
            continue

        # Điều — cắt chunk, reset overlap
        if RE_DIEU.match(line):
            flush()
            current_dieu   = line
            overlap_buffer = []
            start_new_chunk(seed_line=line)
            continue

        # Khoản / Điểm — cắt chunk, giữ overlap
        if RE_KHOAN.match(line) or RE_DIEM.match(line):
            flush()
            start_new_chunk(seed_line=line)
            continue

        current_lines.append(line)

        # Fallback: chunk quá dài
        if len(current_lines) >= CHUNK_MAX_LINES + OVERLAP_LINES:
            flush()
            start_new_chunk()

    flush()
    return chunks


# ─── 3. EMBEDDING ────────────────────────────────────────────────────────────

def embed_chunks(
    chunks      : list[Chunk],
    dense_model : SentenceTransformer,
    sparse_model: Optional[object],
) -> list[Chunk]:
    """Embed raw_text (không phải enriched text) để vector không bị nhiễu metadata."""
    texts = [c.raw_text for c in chunks]

    log.info(f"   Encoding {len(texts)} chunks (dense)...")
    dense_vecs = dense_model.encode(
        texts,
        batch_size          = 64,
        show_progress_bar   = True,
        normalize_embeddings= True,
    )

    sparse_vecs = None
    if sparse_model is not None:
        log.info("   Encoding chunks (sparse BM25)...")
        sparse_vecs = list(sparse_model.embed(texts))

    for idx, chunk in enumerate(chunks):
        chunk.dense_vector = dense_vecs[idx].tolist()
        if sparse_vecs is not None:
            sv = sparse_vecs[idx]
            chunk.sparse_indices = sv.indices.tolist()
            chunk.sparse_values  = sv.values.tolist()

    return chunks


# ─── 4. QDRANT ───────────────────────────────────────────────────────────────

def ensure_collection(client: QdrantClient, use_sparse: bool):
    """
    Tạo collection nếu chưa có.
    Nếu schema cũ (không có dense/sparse) → xóa và tạo lại.
    """
    existing = {c.name for c in client.get_collections().collections}

    if COLLECTION_NAME in existing:
        info       = client.get_collection(COLLECTION_NAME)
        has_dense  = "dense" in (info.config.params.vectors or {})
        has_sparse = "sparse" in (info.config.params.sparse_vectors or {})

        if has_dense and (has_sparse == use_sparse):
            log.info(f"Collection '{COLLECTION_NAME}' schema hợp lệ — bỏ qua tạo mới.")
            return

        log.warning(f"Schema cũ (dense={has_dense}, sparse={has_sparse}) — xóa và tạo lại...")
        client.delete_collection(COLLECTION_NAME)

    sparse_cfg = (
        {"sparse": SparseVectorParams(index=SparseIndexParams(on_disk=False))}
        if use_sparse else {}
    )
    client.create_collection(
        collection_name     = COLLECTION_NAME,
        vectors_config      = {"dense": VectorParams(size=DENSE_DIM, distance=Distance.COSINE)},
        sparse_vectors_config = sparse_cfg,
    )
    log.info(f"Đã tạo collection '{COLLECTION_NAME}' (sparse={use_sparse}).")


def build_point(chunk: Chunk, use_sparse: bool) -> PointStruct:
    vectors: dict = {"dense": chunk.dense_vector}
    if use_sparse and chunk.sparse_indices:
        vectors["sparse"] = SparseVector(
            indices = chunk.sparse_indices,
            values  = chunk.sparse_values,
        )
    return PointStruct(
        id      = chunk.id,
        vector  = vectors,
        payload = {
            "text"       : chunk.text,
            "raw_text"   : chunk.raw_text,
            "source_file": chunk.source_file,
            "chuong"     : chunk.chuong,
            "dieu"       : chunk.dieu,
            "chunk_type" : chunk.chunk_type,
        },
    )


def upsert_batch(client: QdrantClient, points: list[PointStruct]):
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            client.upsert(collection_name=COLLECTION_NAME, points=points)
            return
        except Exception as e:
            wait = 2 ** attempt
            log.warning(f"Upsert thất bại lần {attempt}/{MAX_RETRIES}: {e}. Thử lại sau {wait}s...")
            time.sleep(wait)
    log.error(f"Bỏ qua batch {len(points)} points sau {MAX_RETRIES} lần thất bại.")


def upsert_all(client: QdrantClient, chunks: list[Chunk], use_sparse: bool):
    points = [build_point(c, use_sparse) for c in chunks]
    total  = len(points)
    log.info(f"Đang lưu {total} points vào Qdrant (batch={BATCH_SIZE})...")

    success = 0
    for i in range(0, total, BATCH_SIZE):
        batch = points[i: i + BATCH_SIZE]
        upsert_batch(client, batch)
        success += len(batch)
        log.info(f"   [{success}/{total}] ✓")

    log.info(f"Hoàn tất: {success}/{total} points đã lưu.")


# ─── 5. STATS ────────────────────────────────────────────────────────────────

def print_stats(chunks: list[Chunk]):
    if not chunks:
        return
    lengths      = [len(c.raw_text) for c in chunks]
    legal_count  = sum(1 for c in chunks if c.chunk_type == "legal")
    table_count  = sum(1 for c in chunks if c.chunk_type == "table")

    log.info("─── CHUNK STATS ──────────────────────────────")
    log.info(f"  Tổng          : {len(chunks)} chunks")
    log.info(f"  Legal         : {legal_count}")
    log.info(f"  Table         : {table_count}")
    log.info(f"  Avg length    : {sum(lengths)//len(lengths)} ký tự")
    log.info(f"  Min / Max     : {min(lengths)} / {max(lengths)} ký tự")

    short = [c for c in chunks if len(c.raw_text) < 80]
    if short:
        log.warning(f"  ⚠ {len(short)} chunk < 80 ký tự:")
        for c in short[:3]:
            log.warning(f"    [{c.dieu}] {c.raw_text[:60]!r}")
    log.info("──────────────────────────────────────────────")


# ─── MAIN ────────────────────────────────────────────────────────────────────

def main():
    # Kiểm tra LibreOffice (cần để đọc .doc)
    if not shutil.which("libreoffice") and not shutil.which("soffice"):
        log.warning("LibreOffice chưa cài — file .doc sẽ bị bỏ qua!")
        log.warning("Cài bằng: sudo apt install libreoffice")

    log.info("Đang tải dense model...")
    dense_model = SentenceTransformer(DENSE_MODEL)

    sparse_model = None
    if SPARSE_AVAILABLE:
        log.info("Đang tải sparse BM25 model...")
        sparse_model = SparseTextEmbedding(model_name=SPARSE_MODEL)
    else:
        log.warning("Bỏ qua sparse — chỉ dùng dense.")

    use_sparse = sparse_model is not None

    # Kết nối Qdrant (Docker đang chạy tại localhost:6333)
    client = QdrantClient("localhost", port=6333)
    ensure_collection(client, use_sparse)

    # Thu thập files
    all_files = [
        os.path.join(root, f)
        for root, _, files in os.walk(DATA_DIR)
        for f in files
        if os.path.splitext(f)[1].lower() in SUPPORTED_EXT
    ]
    log.info(f"Tìm thấy {len(all_files)} files trong '{DATA_DIR}'")

    all_chunks: list[Chunk] = []

    # Phase 1: Read + Chunk
    for path in all_files:
        fname = os.path.basename(path)
        ext   = os.path.splitext(fname)[1].lower()
        log.info(f"▶  {fname}")

        content = read_file(path)
        if not content:
            log.warning("   Không đọc được nội dung — bỏ qua.")
            continue

        chunks = chunk_text(content, fname)
        if not chunks:
            log.warning("   Không có chunk nào — kiểm tra lại file!")
            continue

        log.info(f"   {len(chunks)} chunks "
                 f"({sum(1 for c in chunks if c.chunk_type=='table')} bảng)")
        all_chunks.extend(chunks)

    if not all_chunks:
        log.error("Không có chunk nào để index. Dừng.")
        return

    log.info(f"\nTổng: {len(all_chunks)} chunks từ {len(all_files)} files")
    print_stats(all_chunks)

    # Phase 2: Embed
    all_chunks = embed_chunks(all_chunks, dense_model, sparse_model)

    # Phase 3: Index vào Qdrant
    upsert_all(client, all_chunks, use_sparse)

    log.info("✨ DONE — Pipeline hoàn tất.")


if __name__ == "__main__":
    main()