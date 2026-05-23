import os
import re
import uuid
import time
import logging
from dataclasses import dataclass, field
from typing import Optional

import nltk
from docx import Document
from sentence_transformers import SentenceTransformer
from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    VectorParams,
    SparseVectorParams,
    SparseIndexParams,
    PointStruct,
    SparseVector,
)

try:
    from fastembed import SparseTextEmbedding
    SPARSE_AVAILABLE = True
except ImportError:
    SPARSE_AVAILABLE = False
    logging.warning("fastembed không tìm thấy — chỉ dùng dense vector. Cài: pip install fastembed")

# ─── CONFIG ──────────────────────────────────────────────────────────────────
DATA_DIR         = "data_cminh"
COLLECTION_NAME  = "BHXH"
DENSE_MODEL      = "all-MiniLM-L6-v2"
SPARSE_MODEL     = "Qdrant/bm25"
DENSE_DIM        = 384
CHUNK_MAX_LINES  = 8      # fallback: tránh chunk quá dài
OVERLAP_LINES    = 2      # [FIX 2] số dòng giữ lại từ chunk trước làm overlap
MIN_CHUNK_CHARS  = 40     # filter chunk rác (nâng từ 15 lên 40)
BATCH_SIZE       = 64
MAX_RETRIES      = 3
SUPPORTED_EXT    = {".doc", ".docx"}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# ─── DATA CLASS ──────────────────────────────────────────────────────────────

@dataclass
class Chunk:
    id: str
    text: str           # enriched text: [metadata header] + raw — dùng cho LLM đọc
    raw_text: str       # nội dung thuần — dùng để EMBED (fix v2: không nhiễu metadata)
    source_file: str
    chuong: str
    dieu: str
    chunk_type: str     # "legal" | "table" — để debug và filter
    dense_vector: list = field(default_factory=list)
    sparse_indices: list = field(default_factory=list)
    sparse_values: list = field(default_factory=list)


# ─── 1. ĐỌC FILE ─────────────────────────────────────────────────────────────

def serialize_table(table) -> str:
    """
    [FIX 3] Chuyển bảng Word thành chuỗi có cấu trúc thay vì đọc cell rời.

    Chiến lược:
    - Hàng đầu tiên = header
    - Các hàng tiếp theo = "Header_cột_1: giá trị | Header_cột_2: giá trị"
    - Nếu không có header rõ ràng (cell đầu trống/số) → dùng thứ tự cột

    Ví dụ output:
      [BẢNG]
      Đối tượng: Người lao động | Mức đóng BHXH: 8% | Mức đóng BHYT: 1.5%
      Đối tượng: Người sử dụng lao động | Mức đóng BHXH: 17% | Mức đóng BHYT: 3%
    """
    rows = []
    for row in table.rows:
        cells = [cell.text.strip() for cell in row.cells]
        # Bỏ hàng trống hoàn toàn
        if not any(cells):
            continue
        rows.append(cells)

    if not rows:
        return ""

    # Heuristic: hàng đầu là header nếu không chứa toàn số/ký hiệu
    def is_header_row(row):
        non_empty = [c for c in row if c]
        if not non_empty:
            return False
        # Header thường là text thuần, không phải số hay %
        numeric_count = sum(1 for c in non_empty if re.match(r"^[\d\.,\s%]+$", c))
        return numeric_count < len(non_empty) / 2

    has_header = len(rows) > 1 and is_header_row(rows[0])
    headers = rows[0] if has_header else [f"Cột {i+1}" for i in range(len(rows[0]))]
    data_rows = rows[1:] if has_header else rows

    lines = ["[BẢNG]"]
    for row in data_rows:
        # Ghép từng cell với tên cột tương ứng
        pairs = []
        for i, cell in enumerate(row):
            if cell:
                col_name = headers[i] if i < len(headers) else f"Cột {i+1}"
                pairs.append(f"{col_name}: {cell}")
        if pairs:
            lines.append(" | ".join(pairs))

    return "\n".join(lines)


def read_docx(path: str) -> str:
    """
    Đọc .docx — xử lý cả paragraph và table.
    [FIX 3] Table được serialize thành text có cấu trúc, không đọc cell rời.
    """
    try:
        doc = Document(path)
        parts = []

        # Duyệt theo thứ tự xuất hiện trong document (paragraph xen kẽ table)
        # python-docx expose body elements qua doc.element.body
        from docx.oxml.ns import qn
        body = doc.element.body

        for child in body.iterchildren():
            tag = child.tag.split("}")[-1] if "}" in child.tag else child.tag

            if tag == "p":
                # Paragraph thông thường
                from docx.text.paragraph import Paragraph
                para = Paragraph(child, doc)
                t = para.text.strip()
                if t:
                    parts.append(t)

            elif tag == "tbl":
                # Bảng — serialize toàn bộ bảng thành 1 block text
                from docx.table import Table
                table = Table(child, doc)
                serialized = serialize_table(table)
                if serialized:
                    parts.append(serialized)

        return "\n".join(parts)
    except Exception as e:
        log.error(f"Lỗi đọc docx {path}: {e}")
        return ""


def read_doc(path: str) -> str:
    """Đọc .doc (Word 97-2003) bằng decode UTF-16LE."""
    vi_chars = set(
        "àáảãạăắặằẳẵâấầẩẫậđèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ"
        "ÀÁẢÃẠĂẮẶẰẲẴÂẤẦẨẪẬĐÈÉẺẼẸÊẾỀỂỄỆÌÍỈĨỊÒÓỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÙÚỦŨỤƯỨỪỬỮỰỲÝỶỸỴ"
    )
    try:
        with open(path, "rb") as f:
            raw = f.read()

        segments, i = [], 0
        while i < len(raw) - 1:
            try:
                ch = raw[i: i + 2].decode("utf-16-le")
                if ch.isprintable() or ch in "\n\r\t":
                    buf, j = "", i
                    while j < len(raw) - 1:
                        try:
                            c = raw[j: j + 2].decode("utf-16-le")
                            if c.isprintable() or c in "\n\r\t":
                                buf += c
                                j += 2
                            else:
                                break
                        except Exception:
                            break
                    if len(buf.strip()) > 15:
                        segments.append(buf.strip())
                    i = j
                else:
                    i += 1
            except Exception:
                i += 1

        good = [s for s in segments if any(c in vi_chars for c in s)]
        if not good:
            log.warning(f"Không thấy nội dung tiếng Việt: {path}")
            return ""

        lines = [l.strip() for l in "\n".join(good).replace("\r", "\n").split("\n") if l.strip()]
        result = "\n".join(lines)
        log.info(f"   {len(lines)} dòng, {len(result)} ký tự")
        return result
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


# ─── 2. CHUNKING v3 ──────────────────────────────────────────────────────────

RE_CHUONG = re.compile(r"(?i)^Chương\s+[IVXLCDM\d]+")
RE_DIEU   = re.compile(r"(?i)^Điều\s+\d+[\.:]?")
RE_KHOAN  = re.compile(r"^\d+\.")
RE_DIEM   = re.compile(r"^[a-zđ]\)", re.IGNORECASE)
RE_TABLE  = re.compile(r"^\[BẢNG\]")  # [FIX 3] nhận diện block bảng


def chunk_text(text: str, filename: str) -> list[Chunk]:
    """
    Chunking theo cấu trúc pháp lý với 3 cải tiến:

    [FIX 1] raw_text tách biệt hoàn toàn khỏi enriched text
            → embed_chunks() sẽ dùng raw_text, không bị nhiễu metadata

    [FIX 2] Sliding window overlap = OVERLAP_LINES dòng
            → Mỗi chunk mới bắt đầu bằng N dòng cuối của chunk trước
            → Khoản/Điểm kế tiếp có ngữ cảnh từ Khoản/Điểm trước

    [FIX 3] Block [BẢNG] được giữ nguyên thành 1 chunk riêng
            → Không bị cắt vụn bởi fallback hay neo Khoản/Điểm
    """
    if not text or len(text.strip()) < 10:
        return []

    chunks: list[Chunk] = []
    current_chuong  = "Chưa xác định"
    current_dieu    = "Chưa xác định"
    current_lines: list[str] = []
    overlap_buffer: list[str] = []   # [FIX 2] giữ N dòng cuối của chunk trước

    def flush(chunk_type: str = "legal"):
        """
        Đóng gói chunk hiện tại, cập nhật overlap_buffer, reset current_lines.
        """
        nonlocal current_lines, overlap_buffer

        raw = "\n".join(current_lines).strip()

        if len(raw) >= MIN_CHUNK_CHARS:
            enriched = f"[Nguồn: {filename} | {current_chuong} | {current_dieu}]\n{raw}"
            chunks.append(Chunk(
                id          = str(uuid.uuid4()),
                text        = enriched,   # cho LLM đọc
                raw_text    = raw,        # [FIX 1] cho embed — không có header
                source_file = filename,
                chuong      = current_chuong,
                dieu        = current_dieu,
                chunk_type  = chunk_type,
            ))
            # [FIX 2] Cập nhật overlap: giữ N dòng cuối làm đầu chunk kế tiếp
            # Bảng không dùng overlap (nội dung độc lập)
            if chunk_type == "legal":
                overlap_buffer = current_lines[-OVERLAP_LINES:] if len(current_lines) >= OVERLAP_LINES else current_lines[:]
            else:
                overlap_buffer = []

        current_lines = []

    def start_new_chunk(seed_line: str = ""):
        """
        Bắt đầu chunk mới với overlap từ chunk trước.
        seed_line: dòng neo (Điều/Khoản/Điểm) được thêm sau overlap.
        """
        nonlocal current_lines
        # [FIX 2] Chèn overlap vào đầu chunk mới
        current_lines = list(overlap_buffer)
        if seed_line:
            current_lines.append(seed_line)

    # ── Duyệt từng dòng ──────────────────────────────────────────────────────
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        i += 1

        if not line:
            continue

        # [FIX 3] Bắt đầu block bảng — gom tất cả dòng của bảng vào 1 chunk
        if RE_TABLE.match(line):
            flush()                          # đóng chunk legal đang mở (nếu có)
            table_lines = [line]
            while i < len(lines):
                next_line = lines[i].strip()
                # Kết thúc bảng khi gặp dòng trống hoặc neo pháp lý mới
                if not next_line or RE_DIEU.match(next_line) or RE_CHUONG.match(next_line):
                    break
                table_lines.append(next_line)
                i += 1
            # Lưu toàn bộ bảng thành 1 chunk riêng, không overlap
            current_lines = table_lines
            flush(chunk_type="table")
            start_new_chunk()                # reset với overlap_buffer rỗng
            continue

        # Neo Chương — chỉ cập nhật metadata
        if RE_CHUONG.match(line):
            flush()
            current_chuong = line
            overlap_buffer = []              # Chương mới → xóa overlap
            continue

        # Neo Điều — cắt chunk, Điều mới là seed
        if RE_DIEU.match(line):
            flush()
            current_dieu = line
            overlap_buffer = []              # Điều mới → xóa overlap (context khác hẳn)
            start_new_chunk(seed_line=line)
            continue

        # Neo Khoản / Điểm — cắt chunk, giữ overlap
        if RE_KHOAN.match(line) or RE_DIEM.match(line):
            flush()
            start_new_chunk(seed_line=line)  # [FIX 2] overlap từ Khoản trước
            continue

        # Dòng text thông thường
        current_lines.append(line)

        # Fallback: chunk quá dài
        if len(current_lines) >= CHUNK_MAX_LINES + OVERLAP_LINES:
            flush()
            start_new_chunk()

    flush()   # chunk cuối cùng
    return chunks


# ─── 3. EMBEDDING ────────────────────────────────────────────────────────────

def embed_chunks(
    chunks: list[Chunk],
    dense_model: SentenceTransformer,
    sparse_model: Optional[object],
) -> list[Chunk]:
    """
    [FIX 1] Embed raw_text — không bị nhiễu header metadata.
    v2 bug: texts = [c.text for c in chunks]  ← embed enriched text (sai)
    v3 fix: texts = [c.raw_text for c in chunks]  ← embed nội dung thuần (đúng)
    """
    # ✅ Dùng raw_text để encode, không phải enriched text
    texts = [c.raw_text for c in chunks]

    log.info(f"   Encoding {len(texts)} chunks (dense)...")
    dense_vecs = dense_model.encode(
        texts,
        batch_size=32,
        show_progress_bar=True,
        normalize_embeddings=True,   # chuẩn hóa cho cosine similarity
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
    existing = {c.name for c in client.get_collections().collections}

    if COLLECTION_NAME in existing:
        # Kiểm tra schema có đúng không
        info = client.get_collection(COLLECTION_NAME)
        has_dense  = "dense" in (info.config.params.vectors or {})
        has_sparse = "sparse" in (info.config.params.sparse_vectors or {})

        if has_dense and (has_sparse == use_sparse):
            log.info(f"Collection '{COLLECTION_NAME}' schema hợp lệ — bỏ qua tạo mới.")
            return
        else:
            log.warning(
                f"Collection '{COLLECTION_NAME}' có schema cũ "
                f"(dense={has_dense}, sparse={has_sparse}) — xóa và tạo lại..."
            )
            client.delete_collection(COLLECTION_NAME)

    # Tạo mới với schema đúng
    sparse_cfg = (
        {"sparse": SparseVectorParams(index=SparseIndexParams(on_disk=False))}
        if use_sparse else {}
    )
    client.create_collection(
        collection_name=COLLECTION_NAME,
        vectors_config={"dense": VectorParams(size=DENSE_DIM, distance=Distance.COSINE)},
        sparse_vectors_config=sparse_cfg,
    )
    log.info(f"Đã tạo collection '{COLLECTION_NAME}' (sparse={use_sparse}).")


def build_point(chunk: Chunk, use_sparse: bool) -> PointStruct:
    vectors: dict = {"dense": chunk.dense_vector}
    if use_sparse and chunk.sparse_indices:
        vectors["sparse"] = SparseVector(
            indices=chunk.sparse_indices,
            values=chunk.sparse_values,
        )
    return PointStruct(
        id=chunk.id,
        vector=vectors,
        payload={
            "text":        chunk.text,        # enriched — LLM đọc
            "raw_text":    chunk.raw_text,    # thuần — debug/display
            "source_file": chunk.source_file,
            "chuong":      chunk.chuong,
            "dieu":        chunk.dieu,
            "chunk_type":  chunk.chunk_type,  # "legal" | "table"
        },
    )


def upsert_batch(client: QdrantClient, points: list[PointStruct]):
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            client.upsert(collection_name=COLLECTION_NAME, points=points)
            return
        except Exception as e:
            wait = 2 ** attempt
            log.warning(f"Upsert thất bại (lần {attempt}/{MAX_RETRIES}): {e}. Thử lại sau {wait}s...")
            time.sleep(wait)
    log.error(f"Bỏ qua batch {len(points)} points sau {MAX_RETRIES} lần thất bại.")


def upsert_all(client: QdrantClient, chunks: list[Chunk], use_sparse: bool):
    points = [build_point(c, use_sparse) for c in chunks]
    total  = len(points)
    log.info(f"Đang lưu {total} points vào Qdrant (batch_size={BATCH_SIZE})...")

    success = 0
    for i in range(0, total, BATCH_SIZE):
        batch = points[i: i + BATCH_SIZE]
        upsert_batch(client, batch)
        success += len(batch)
        log.info(f"   [{success}/{total}] ✓")

    log.info(f"Hoàn tất: {success}/{total} points đã lưu.")


# ─── 5. STATS & SANITY CHECK ─────────────────────────────────────────────────

def print_stats(chunks: list[Chunk]):
    """In thống kê chunk để kiểm tra chất lượng trước khi index."""
    if not chunks:
        return

    legal_chunks = [c for c in chunks if c.chunk_type == "legal"]
    table_chunks = [c for c in chunks if c.chunk_type == "table"]
    lengths      = [len(c.raw_text) for c in chunks]

    log.info("─── CHUNK STATS ───────────────────────────────")
    log.info(f"  Tổng chunks    : {len(chunks)}")
    log.info(f"  Legal chunks   : {len(legal_chunks)}")
    log.info(f"  Table chunks   : {len(table_chunks)}")
    log.info(f"  Độ dài trung bình : {sum(lengths)//len(lengths)} ký tự")
    log.info(f"  Ngắn nhất      : {min(lengths)} ký tự")
    log.info(f"  Dài nhất       : {max(lengths)} ký tự")

    # Cảnh báo chunk quá ngắn lọt qua (40-80 ký tự)
    short = [c for c in chunks if len(c.raw_text) < 80]
    if short:
        log.warning(f"  ⚠ {len(short)} chunk < 80 ký tự — nên kiểm tra lại:")
        for c in short[:3]:
            log.warning(f"    [{c.dieu}] {c.raw_text[:60]!r}...")
    log.info("───────────────────────────────────────────────")


# ─── MAIN ────────────────────────────────────────────────────────────────────

def main():
    for pkg in ("punkt",):
        try:
            nltk.data.find(f"tokenizers/{pkg}")
        except LookupError:
            nltk.download(pkg, quiet=True)

    log.info("Đang tải dense model...")
    dense_model = SentenceTransformer(DENSE_MODEL)

    sparse_model = None
    if SPARSE_AVAILABLE:
        log.info("Đang tải sparse BM25 model...")
        sparse_model = SparseTextEmbedding(model_name=SPARSE_MODEL)
    else:
        log.warning("Bỏ qua sparse — chỉ dùng dense vector.")

    use_sparse = sparse_model is not None

    client = QdrantClient("localhost", port=6333)
    ensure_collection(client, use_sparse)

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
        log.info(f"▶  {fname}")
        content = read_file(path)
        chunks  = chunk_text(content, fname)

        if not chunks:
            log.warning("   Không có chunk nào — kiểm tra lại file!")
            continue

        log.info(f"   {len(chunks)} chunks ({sum(1 for c in chunks if c.chunk_type=='table')} bảng)")
        all_chunks.extend(chunks)

    if not all_chunks:
        log.error("Không có chunk nào để index. Dừng.")
        return

    log.info(f"\nTổng: {len(all_chunks)} chunks từ {len(all_files)} files")
    print_stats(all_chunks)

    # Phase 2: Embed (dùng raw_text — FIX 1)
    all_chunks = embed_chunks(all_chunks, dense_model, sparse_model)

    # Phase 3: Index
    upsert_all(client, all_chunks, use_sparse)

    log.info("✨ DONE — Pipeline v3 hoàn tất.")


if __name__ == "__main__":
    main()