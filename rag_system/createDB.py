import os
import unicodedata
import re
import uuid
import time
import shutil
import logging
import subprocess
import tempfile
import torch
import config
from dataclasses import dataclass, field
from typing import Optional
from docx import Document
from docx.text.paragraph import Paragraph
from docx.table import Table
from sentence_transformers import SentenceTransformer
from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    VectorParams,
    SparseVectorParams,
    SparseIndexParams,
    Modifier,
    PointStruct,
    SparseVector,
)
try:
    from fastembed import SparseTextEmbedding
    SPARSE_AVAILABLE = True
except ImportError:
    SPARSE_AVAILABLE = False

try:
    from pdfminer.high_level import extract_text as pdfminer_extract
    from pdfminer.layout import LAParams
    PDF_AVAILABLE = True
except ImportError:
    PDF_AVAILABLE = False

# =============================================================================
# CONFIG
# =============================================================================
DATA_DIR = os.path.join(os.path.dirname(__file__), config.DATA_DIR)
COLLECTION_NAME = os.getenv("COLLECTION_NAME", config.COLLECTION_NAME)

# Dense embedding
DENSE_MODEL = os.getenv("DENSE_EMBED_MODEL", config.DENSE_EMBED_MODEL)

# Sparse retrieval
SPARSE_MODEL = "Qdrant/bm25"
# Mặc định Qdrant/bm25 dùng từ dừng và bộ cắt hậu tố tiếng Anh: "y" (y tế), "an" (an sinh),
# "so", "do", "a" (điểm a) bị xóa. Tắt bộ cắt hậu tố thì fastembed bỏ luôn danh sách từ dừng.
SPARSE_OPTIONS = {"disable_stemmer": True}

# Chunking
MIN_CHUNK_CHARS = 40
CHUNK_MAX_CHARS = 1200

# Qdrant
BATCH_SIZE = 256
MAX_RETRIES = 3

SUPPORTED_EXT = {".doc", ".docx", ".pdf"}
FILTER_NON_OFFICIAL_DOCS = True

NON_OFFICIAL_PATTERNS = [
    "du thao",
    "duthao",
    "dự thảo",

    "so sanh",
    "so sánh",

    "xin y kien",
    "xin ý kiến",

    "chinh ly",
    "chỉnh lý",

    "gui doan dbqh",
    "gửi đoàn dbqh",

    "gui xin y kien",
    "gửi xin ý kiến",
]

# =============================================================================
# LOGGING
# =============================================================================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# =============================================================================
# LIBREOFFICE
# =============================================================================
LIBREOFFICE_BIN = (
    shutil.which("libreoffice")
    or shutil.which("soffice")
    or "libreoffice"
)

# =============================================================================
# DATA STRUCTURE
# =============================================================================
@dataclass
class Chunk:
    id: str
    # enriched text để LLM đọc
    text: str
    # nội dung dùng để embedding
    raw_text: str
    source_file: str
    chuong: str
    dieu: str
    khoan: str
    chunk_type: str
    dense_vector: list = field(default_factory=list)
    sparse_indices: list = field(default_factory=list)
    sparse_values: list = field(default_factory=list)

# =============================================================================
# REGEX PHÁP LÝ
# =============================================================================
RE_CHUONG = re.compile(
    r"(?i)^Chương\s+[IVXLCDM\d]+"
)
RE_DIEU = re.compile(
    r"(?i)^Điều\s+\d+[a-zA-Z]?\s*[\.:]?"
)
# Khoản:
# 1.
# 2.
# 15.
RE_KHOAN = re.compile(
    r"^\d+\.\s*"
)
# Điểm:
# a)
# b)
# đ)
# a.
#
# KHÔNG dùng để chunk.
RE_DIEM = re.compile(
    r"^[a-zđ]\s*[\)\.]",
    re.IGNORECASE,
)
RE_TABLE = re.compile(
    r"^\[BẢNG\]"
)
# Tiêu đề phụ lục đứng riêng một dòng: "Phụ lục I", "PHỤ LỤC II: DANH MỤC ...".
# Câu "Phụ lục I ban hành kèm theo ..." trong thân Điều không khớp (sau số hiệu là chữ thường).
# Phần sau khối chữ ký ("Nơi nhận:") là mẫu biểu, quy trình đính kèm: không thuộc Điều cuối của văn bản.
ATTACHED_LABEL = "Nội dung kèm theo văn bản"
RE_NOI_NHAN = re.compile(r"Nơi\s+nhận\s*:")
RE_MAU_SO = re.compile(r"^(Mẫu\s+số\s+[\w.\-]*\w)")
# Số mẫu ở một ô bất kỳ của dòng đầu bảng: "Cột 2: Mẫu số 14B-HSB"
RE_MAU_SO_CELL = re.compile(r"(?:^|\|\s*)(?:Cột\s+\d+:\s*)?(Mẫu\s+số\s+[\w.\-]*\w)")


def is_form_title(line: str) -> bool:
    return bool(RE_MAU_SO.match(line)) or (line.startswith("MẪU") and line == line.upper())
RE_PHU_LUC = re.compile(
    r"^(?:PHỤ\s+LỤC|Phụ\s+lục)(?:\s+(?:số\s+)?[IVXLC\d]+)?\s*(?:[.:–-]\s*(?P<title>[^a-zđà-ỹ].*))?$"
)

# =============================================================================
# HELPER
# =============================================================================
def normalize_filename_for_filter(name: str) -> str:
    return (
        name.lower()
        .replace("_", " ")
        .replace("-", " ")
    )

def should_skip_file(filename: str) -> tuple[bool, str]:
    """
    Trả:
        (True, reason) nếu file không nên index.
    """
    # Word temp/lock file
    if filename.startswith("~$"):
        return True, "Word temporary file"
    if not FILTER_NON_OFFICIAL_DOCS:
        return False, ""
    normalized = normalize_filename_for_filter(filename)
    for pattern in NON_OFFICIAL_PATTERNS:
        if pattern in normalized:
            return True, f"non-official pattern='{pattern}'"
    return False, ""
def make_chunk_id(
    filename: str,
    dieu: str,
    khoan: str,
    raw_text: str,
) -> str:
    """
    Sinh ID cố định cho chunk.

    Cùng:
        file + Điều + Khoản + nội dung
    => luôn tạo ra cùng một UUID.

    Giúp tránh sinh ID ngẫu nhiên khác nhau
    mỗi lần chạy createDB.py.
    """
    key = (
        f"{filename}|"
        f"{dieu}|"
        f"{khoan}|"
        f"{raw_text}"
    )
    return str(
        uuid.uuid5(
            uuid.NAMESPACE_URL,
            key,
        )
    )
# =============================================================================
# 1. ĐỌC WORD
# =============================================================================

def serialize_table(table: Table) -> str:
    """
    Chuyển bảng Word thành text có cấu trúc.

    Ví dụ:

    [BẢNG]
    Đối tượng: Người lao động | Mức đóng: 8%
    ...
    """

    rows = []

    for row in table.rows:
        cells = [
            re.sub(r"\s+", " ", cell.text).strip()
            for cell in row.cells
        ]

        if any(cells):
            rows.append(cells)

    if not rows:
        return ""

    def is_header(row):
        non_empty = [c for c in row if c]

        if not non_empty:
            return False

        numeric = sum(
            1
            for c in non_empty
            if re.match(r"^[\d\.,\s%]+$", c)
        )

        return numeric < len(non_empty) / 2

    # Tiêu đề nhiều tầng (ô gộp lặp lại: "Lao động nam" > "Thời điểm sinh" > "Tháng"): ghép các tầng
    # cho từng cột. Chỉ áp dụng khi sau 2-3 dòng tiêu đề có dòng số liệu; bảng toàn chữ giữ cách cũ.
    first_data = next((k for k, row in enumerate(rows) if not is_header(row)), None)
    has_header = (
        len(rows) > 1
        and is_header(rows[0])
    )

    if first_data in (2, 3):
        headers = []
        for col in range(max(len(row) for row in rows[:first_data])):
            parts = []
            for row in rows[:first_data]:
                part = row[col] if col < len(row) else ""
                if part and (not parts or parts[-1] != part):
                    parts.append(part)
            headers.append(" - ".join(parts) or f"Cột {col + 1}")
        data_rows = rows[first_data:]
    elif has_header:
        headers = rows[0]
        data_rows = rows[1:]
    else:
        headers = [
            f"Cột {i + 1}"
            for i in range(len(rows[0]))
        ]
        data_rows = rows

    lines = ["[BẢNG]"]

    for row in data_rows:
        pairs = []

        for i, cell in enumerate(row):
            if not cell:
                continue

            if i < len(headers):
                col = headers[i]
            else:
                col = f"Cột {i + 1}"

            pairs.append(
                f"{col}: {cell}"
            )

        if pairs:
            lines.append(
                " | ".join(pairs)
            )

    return "\n".join(lines)


def read_docx(path: str) -> str:
    """
    Đọc docx theo đúng thứ tự paragraph/table.
    """

    try:
        doc = Document(path)

        parts = []

        for child in doc.element.body.iterchildren():

            tag = child.tag.split("}")[-1]

            # Paragraph
            if tag == "p":

                para = Paragraph(
                    child,
                    doc
                )

                text = para.text.strip()

                if text:
                    parts.append(text)

            # Table
            elif tag == "tbl":

                table = Table(
                    child,
                    doc
                )

                serialized = serialize_table(
                    table
                )

                if serialized:
                    parts.append(serialized)

        return "\n".join(parts)

    except Exception as e:

        log.error(
            f"Lỗi đọc DOCX {path}: {e}"
        )

        return ""


def read_pdf(path: str) -> str:
    """
    Đọc PDF có text layer bằng pdfminer.six.

    Lưu ý:
    - PDF scan (ảnh) sẽ trả về chuỗi rỗng → bị bỏ qua như file lỗi
    - Encoding tiếng Việt: pdfminer xử lý tốt UTF-8 và Windows-1258
    - Toàn bộ trang được đọc (không giới hạn trang)
    """
    if not PDF_AVAILABLE:
        log.error(
            "pdfminer.six chưa cài. "
            "Cài bằng: pip install pdfminer.six"
        )
        return ""

    try:
        # LAParams tối ưu cho văn bản pháp luật VN:
        # - line_margin nhỏ hơn mặc định → không gộp dòng bị ngắt giữa chừng
        # - char_margin lớn hơn mặc định → gộp ký tự trong cùng từ
        laparams = LAParams(
            line_margin=0.3,
            char_margin=2.0,
            word_margin=0.1,
            boxes_flow=0.5,
        )
        text = pdfminer_extract(
            path,
            laparams=laparams,
            codec="utf-8",
        )

        if not text or not text.strip():
            log.warning(
                f"   PDF không có text layer "
                f"(có thể là scan): {os.path.basename(path)}"
            )
            return ""

        # Dọn dẹp các ký tự lạ thường gặp trong PDF export
        # - Form feed \x0c (page break) → newline
        # - Soft hyphen \xad → bỏ
        # - Zero-width space → bỏ
        text = text.replace("\x0c", "\n")
        text = text.replace("\xad", "")
        text = text.replace("​", "")

        # Chuẩn hóa nhiều dòng trắng liên tiếp
        text = re.sub(r"\n{3,}", "\n\n", text)

        log.info(
            f"   PDF đọc OK → {len(text)} ký tự"
        )
        return text

    except Exception as e:
        log.error(
            f"Lỗi đọc PDF {path}: {e}"
        )
        return ""


def read_doc(path: str) -> str:
    """
    .doc Word 97-2003:

    doc
      ↓
    LibreOffice
      ↓
    docx tạm
      ↓
    python-docx
    """

    if not (
        shutil.which("libreoffice")
        or shutil.which("soffice")
    ):

        log.error(
            "LibreOffice chưa được cài. "
            "Cài bằng: sudo apt install libreoffice"
        )

        return ""

    with tempfile.TemporaryDirectory() as tmpdir:

        try:

            result = subprocess.run(
                [
                    LIBREOFFICE_BIN,
                    "--headless",
                    "--convert-to",
                    "docx",
                    "--outdir",
                    tmpdir,
                    path,
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )

            if result.returncode != 0:

                log.error(
                    f"LibreOffice lỗi convert {path}: "
                    f"{result.stderr.strip()}"
                )

                return ""

            basename = os.path.splitext(
                os.path.basename(path)
            )[0]

            docx_path = os.path.join(
                tmpdir,
                basename + ".docx"
            )

            if not os.path.exists(docx_path):

                log.error(
                    f"Không tìm thấy DOCX sau convert: "
                    f"{docx_path}"
                )

                return ""

            content = read_docx(docx_path)

            log.info(
                f"   LibreOffice convert OK "
                f"→ {len(content)} ký tự"
            )

            return content

        except subprocess.TimeoutExpired:

            log.error(
                f"LibreOffice timeout: {path}"
            )

            return ""

        except Exception as e:

            log.error(
                f"Lỗi đọc DOC {path}: {e}"
            )

            return ""


def read_file(path: str) -> str:

    ext = os.path.splitext(path)[1].lower()

    if ext == ".docx":
        return read_docx(path)

    if ext == ".doc":
        return read_doc(path)

    if ext == ".pdf":
        return read_pdf(path)

    return ""


# =============================================================================
# 2. LEGAL CHUNKING
# =============================================================================

def build_chunk_text(
    dieu: str,
    khoan: str,
    body_lines: list[str],
) -> str:
    """
    Xây raw_text.

    Điều 34...
    2. Lao động nam...
    a) ...
    b) ...
    """

    lines = []

    if dieu and dieu != "Chưa xác định":
        lines.append(dieu)

    if khoan:
        lines.append(khoan)

    lines.extend(body_lines)

    return "\n".join(lines).strip()


def split_long_legal_chunk(
    dieu: str,
    khoan: str,
    body_lines: list[str],
    max_chars: int = CHUNK_MAX_CHARS,
) -> list[str]:
    """
    Chia chunk pháp lý quá dài nhưng vẫn giữ ngữ cảnh.

    Quy tắc:
    - Chunk bình thường giữ:
        Điều
        Khoản
        nội dung
    - Nếu Khoản quá dài:
        mọi sub-chunk vẫn giữ Điều + Khoản
    - Nếu chính dòng Khoản quá dài:
        chỉ giữ "số Khoản" làm prefix,
        phần nội dung còn lại của Khoản đưa xuống body để chia.
    - Có chống infinite loop.
    """

    # ---------------------------------------------------------
    # 1. Build full chunk trước
    # ---------------------------------------------------------

    full_lines = []

    if dieu and dieu != "Chưa xác định":
        full_lines.append(dieu)

    if khoan:
        full_lines.append(khoan)

    full_lines.extend(body_lines)

    full_text = "\n".join(full_lines).strip()

    # Không cần split
    if len(full_text) <= max_chars:
        return [full_text]


    # ---------------------------------------------------------
    # 2. Tạo prefix bình thường = Điều + Khoản
    # ---------------------------------------------------------

    normal_prefix = []

    if dieu and dieu != "Chưa xác định":
        normal_prefix.append(dieu)

    if khoan:
        normal_prefix.append(khoan)

    normal_prefix_text = "\n".join(
        normal_prefix
    ).strip()

    body_to_split = list(body_lines)


    # ---------------------------------------------------------
    # 3. Nếu chính Điều + Khoản đã quá dài
    # ---------------------------------------------------------

    if len(normal_prefix_text) >= max_chars - 100:

        # VD:
        # "2. Lao động nam đang đóng BHXH ..."
        #
        # tách thành:
        # khoan_number  = "2."
        # khoan_content = "Lao động nam đang đóng BHXH ..."

        match = re.match(
            r"^(\d+\.)\s*(.*)",
            khoan
        )

        if match:
            khoan_number = match.group(1)
            khoan_content = match.group(2).strip()
        else:
            khoan_number = ""
            khoan_content = khoan.strip()

        prefix = []

        if dieu and dieu != "Chưa xác định":
            prefix.append(dieu)

        if khoan_number:
            prefix.append(khoan_number)

        # Nội dung dài của Khoản đưa xuống body
        if khoan_content:
            body_to_split.insert(
                0,
                khoan_content
            )

    else:
        prefix = normal_prefix


    prefix_text = "\n".join(
        prefix
    ).strip()

    # phần ký tự còn lại dành cho nội dung
    available = (
        max_chars
        - len(prefix_text)
        - 1
    )

    # Safety:
    # không bao giờ để available <= 0
    available = max(
        available,
        100
    )


    # ---------------------------------------------------------
    # 4. Helper chia một dòng cực dài
    # ---------------------------------------------------------

    def split_one_line(line: str) -> list[str]:

        parts = []

        remaining = line.strip()

        while remaining:

            if len(remaining) <= available:
                parts.append(remaining)
                break

            # ưu tiên cắt tại khoảng trắng
            cut = remaining.rfind(
                " ",
                0,
                available
            )

            if cut <= 0:
                cut = available

            part = remaining[:cut].strip()

            if part:
                parts.append(part)

            new_remaining = (
                remaining[cut:].strip()
            )

            # chống infinite loop:
            # mỗi vòng bắt buộc phải ngắn đi
            if len(new_remaining) >= len(remaining):

                new_remaining = (
                    remaining[
                        available:
                    ].strip()
                )

            remaining = new_remaining

        return parts


    # ---------------------------------------------------------
    # 5. Split body
    # ---------------------------------------------------------

    results = []

    current_body = []

    for line in body_to_split:

        candidate = "\n".join(
            prefix
            + current_body
            + [line]
        ).strip()

        # vẫn nằm trong hard cap
        if len(candidate) <= max_chars:

            current_body.append(line)

            continue


        # -----------------------------------------------------
        # Flush chunk đang có
        # -----------------------------------------------------

        if current_body:

            chunk = "\n".join(
                prefix
                + current_body
            ).strip()

            if chunk:
                results.append(chunk)

            current_body = []


        # -----------------------------------------------------
        # Nếu bản thân line quá dài
        # -----------------------------------------------------

        candidate_single = "\n".join(
            prefix + [line]
        ).strip()

        if len(candidate_single) > max_chars:

            pieces = split_one_line(
                line
            )

            for piece in pieces:

                piece_chunk = "\n".join(
                    prefix + [piece]
                ).strip()

                if piece_chunk:
                    results.append(
                        piece_chunk
                    )

        else:

            current_body = [line]


    # ---------------------------------------------------------
    # 6. Flush cuối
    # ---------------------------------------------------------

    if current_body:

        chunk = "\n".join(
            prefix
            + current_body
        ).strip()

        if chunk:
            results.append(chunk)


    # ---------------------------------------------------------
    # 7. Fallback safety
    # ---------------------------------------------------------

    if not results:

        return [
            full_text[:max_chars]
        ]

    final_results = []

    for chunk in results:

        if len(chunk) <= max_chars:
            final_results.append(chunk)
            continue

        # Safety cuối cùng:
        # tuyệt đối không để chunk > max_chars thoát ra ngoài
        remaining = chunk.strip()

        while remaining:

            if len(remaining) <= max_chars:
                final_results.append(remaining)
                break

            cut = remaining.rfind(
                " ",
                0,
                max_chars
            )

            if cut <= 0:
                cut = max_chars

            part = remaining[:cut].strip()

            if part:
                final_results.append(part)

            new_remaining = remaining[cut:].strip()

            if len(new_remaining) >= len(remaining):
                new_remaining = remaining[max_chars:].strip()

            remaining = new_remaining

    return final_results


def split_long_table(
    raw: str,
    max_chars: int = CHUNK_MAX_CHARS,
) -> list[str]:

    if len(raw) <= max_chars:
        return [raw]

    header = "[BẢNG]"
    available = max_chars - len(header) - 1

    body_lines = [
        line.strip()
        for line in raw.splitlines()
        if line.strip()
        and line.strip() != "[BẢNG]"
    ]

    results = []
    current = []

    def split_text(text: str) -> list[str]:
        """Chia cả một dòng cực dài thành các phần <= available."""

        parts = []
        remaining = text.strip()

        while remaining:

            if len(remaining) <= available:
                parts.append(remaining)
                break

            cut = remaining.rfind(
                " ",
                0,
                available
            )

            if cut <= 0:
                cut = available

            part = remaining[:cut].strip()

            if part:
                parts.append(part)

            new_remaining = remaining[cut:].strip()

            # chống infinite loop
            if len(new_remaining) >= len(remaining):
                new_remaining = remaining[available:].strip()

            remaining = new_remaining

        return parts


    for line in body_lines:

        # ------------------------------------------------
        # Một dòng tự nó quá dài
        # ------------------------------------------------
        if len(line) > available:

            # flush dữ liệu đang giữ
            if current:
                results.append(
                    "\n".join(
                        [header] + current
                    ).strip()
                )
                current = []

            # chia chính dòng dài đó
            pieces = split_text(line)

            for piece in pieces:
                results.append(
                    f"{header}\n{piece}"
                )

            continue


        # ------------------------------------------------
        # Dòng bình thường
        # ------------------------------------------------

        candidate = "\n".join(
            [header] + current + [line]
        )

        if len(candidate) <= max_chars:

            current.append(line)

        else:

            if current:
                results.append(
                    "\n".join(
                        [header] + current
                    ).strip()
                )

            current = [line]


    if current:

        results.append(
            "\n".join(
                [header] + current
            ).strip()
        )


    return results


def chunk_text(
    text: str,
    filename: str,
) -> list[Chunk]:
    """
    FINAL LEGAL CHUNKING STRATEGY

    Chương
      → metadata

    Điều
      → metadata + context header

    Khoản
      → chunk chính

    Điểm
      → giữ trong Khoản

    Điều không có Khoản
      → toàn bộ nội dung Điều thành chunk

    Bảng
      → chunk riêng

    Khoản > CHUNK_MAX_CHARS
      → split nhưng giữ lại header Điều + Khoản
    """

    if not text or len(text.strip()) < 10:
        return []

    chunks = []

    current_chuong = "Chưa xác định"
    current_dieu = "Chưa xác định"

    current_khoan = ""

    # Nội dung thuộc Khoản hoặc Điều hiện tại
    body_lines = []

    # Đánh dấu Điều này đã gặp khoản chưa
    has_khoan = False

    # Khoản hiện tại đã ghi ra (trước một bảng) mà chưa có nội dung mới: không ghi lại
    khoan_emitted = False

    # Đang ở phụ lục (dòng "Điều N" trong mẫu biểu là nội dung, không phải Điều của văn bản)
    in_appendix = False
    # Đã qua khối chữ ký, chưa gặp tiêu đề mới: nhãn lấy theo mẫu biểu
    after_signature = False


    def add_chunk(
        raw_text: str,
        chunk_type: str = "legal",
        khoan_value: str = "",
    ):

        raw_text = raw_text.strip()

        if len(raw_text) < MIN_CHUNK_CHARS:
            return

        enriched = (
            f"[Nguồn: {filename}"
            f" | {current_chuong}"
            f" | {current_dieu}"
        )

        if khoan_value:
            enriched += (
                f" | {khoan_value}"
            )

        enriched += (
            f"]\n{raw_text}"
        )

        chunks.append(
            Chunk(
                id=make_chunk_id(
                    filename=filename,
                    dieu=current_dieu,
                    khoan=khoan_value,
                    raw_text=raw_text,
                ),
                text=enriched,
                raw_text=raw_text,
                source_file=filename,
                chuong=current_chuong,
                dieu=current_dieu,
                khoan=khoan_value,
                chunk_type=chunk_type,
            )
        )


    def flush_legal():

        nonlocal body_lines
        nonlocal current_khoan
        nonlocal khoan_emitted

        if (
            not body_lines
            and (not current_khoan or khoan_emitted)
        ):
            return

        sub_chunks = split_long_legal_chunk(
            dieu=current_dieu,
            khoan=current_khoan,
            body_lines=body_lines,
        )

        for sub in sub_chunks:

            add_chunk(
                sub,
                chunk_type="legal",
                khoan_value=current_khoan,
            )

        body_lines = []
        khoan_emitted = True


    def flush_article_without_khoan():
        """
        Điều không có Khoản.

        VD:
        Điều 1. Phạm vi điều chỉnh
        Luật này quy định...
        """

        nonlocal body_lines

        if not body_lines:
            return

        sub_chunks = split_long_legal_chunk(
            dieu=current_dieu,
            khoan="",
            body_lines=body_lines,
        )

        for sub in sub_chunks:

            add_chunk(
                sub,
                chunk_type="legal",
                khoan_value="",
            )

        body_lines = []


    def signature_ends_here(table_lines, next_line, after_next) -> bool:
        """Bảng chữ ký đứng riêng; sau đó mỗi mẫu biểu mới (tên mẫu, bảng mở đầu bằng số mẫu) là một mục riêng."""
        if len(table_lines) < 2:
            return False
        starts_form = is_form_title(next_line) or (
            bool(RE_TABLE.match(next_line)) and bool(RE_MAU_SO_CELL.search(after_next)))
        if after_signature:
            return starts_form
        if starts_form or RE_TABLE.match(next_line):
            return signature_starts("\n".join(table_lines))
        return False

    def signature_starts(table_raw: str) -> bool:
        return (
            not in_appendix
            and not after_signature
            and bool(RE_NOI_NHAN.search(table_raw))
            and bool(RE_DIEU.match(current_dieu) or current_dieu == "Chưa xác định")
        )

    def start_section(label: str):
        nonlocal current_dieu, current_khoan, body_lines, has_khoan
        if has_khoan:
            flush_legal()
        else:
            flush_article_without_khoan()
        current_dieu = re.sub(r"\s+", " ", label).strip()
        current_khoan = ""
        body_lines = []
        has_khoan = False

    lines = text.splitlines()

    i = 0

    while i < len(lines):

        line = lines[i].strip()

        i += 1

        if not line:
            continue


        # ============================================================
        # TABLE
        # ============================================================

        if RE_TABLE.match(line):

            # Flush legal text trước bảng
            if has_khoan:
                flush_legal()
            else:
                flush_article_without_khoan()

            table_lines = [line]

            while i < len(lines):

                next_line = lines[i].strip()

                if not next_line:
                    i += 1
                    break

                # Table kết thúc khi sang Chương/Điều/Phụ lục
                if (
                    RE_CHUONG.match(next_line)
                    or RE_DIEU.match(next_line)
                    or RE_PHU_LUC.match(next_line)
                    or signature_ends_here(
                        table_lines, next_line,
                        lines[i + 1].strip() if i + 1 < len(lines) else "")
                ):
                    break

                table_lines.append(
                    next_line
                )

                i += 1

            table_raw = "\n".join(
                table_lines
            )

            if after_signature:
                form = RE_MAU_SO_CELL.search(table_lines[1] if len(table_lines) > 1 else "")
                if form:
                    start_section(form.group(1))

            table_chunks = split_long_table(
                table_raw
            )

            for table_chunk in table_chunks:

                add_chunk(
                    table_chunk,
                    chunk_type="table",
                    khoan_value=current_khoan,
                )

            if signature_starts(table_raw):
                start_section(ATTACHED_LABEL)
                after_signature = True

            continue


        # ============================================================
        # CHƯƠNG
        # ============================================================
        if RE_CHUONG.match(line):
            if has_khoan:
                flush_legal()
            else:
                flush_article_without_khoan()
            current_chuong = line
            in_appendix = False
            after_signature = False
            current_dieu = "Chưa xác định"
            current_khoan = ""
            body_lines = []
            has_khoan = False
            continue
        # ============================================================
        # PHỤ LỤC: bảng, danh mục sau phần Điều không thuộc Điều cuối cùng
        # ============================================================
        appendix = RE_PHU_LUC.match(line)
        if appendix:
            if has_khoan:
                flush_legal()
            else:
                flush_article_without_khoan()
            heading = line.rstrip(" .:")
            if not appendix.group("title"):
                # Dòng kế tiếp viết hoa toàn bộ là tên phụ lục.
                j = i
                while j < len(lines) and not lines[j].strip():
                    j += 1
                if (j < len(lines) and lines[j].strip() == lines[j].strip().upper()
                        and re.search(r"[A-ZĐ]", lines[j]) and not RE_TABLE.match(lines[j].strip())):
                    heading = f"{heading}. {lines[j].strip()}"
                    i = j + 1
            current_dieu = re.sub(r"\s+", " ", heading).strip()
            current_khoan = ""
            body_lines = []
            has_khoan = False
            in_appendix = True
            after_signature = False
            continue
        # ============================================================
        # TÊN MẪU BIỂU sau khối chữ ký: "Mẫu số 01 ...", "MẪU PHIẾU THANH TOÁN ..."
        # ============================================================
        if after_signature and is_form_title(line):
            form = RE_MAU_SO.match(line)
            start_section(form.group(1) if form else line)
            if current_dieu != line:
                body_lines.append(line)
            continue
        # ============================================================
        # ĐIỀU
        # ============================================================
        if RE_DIEU.match(line) and in_appendix:
            # Điều trong mẫu hợp đồng, mẫu quyết định của phụ lục
            body_lines.append(line)
            continue
        if RE_DIEU.match(line):
            after_signature = False
            if has_khoan:
                flush_legal()
            else:
                flush_article_without_khoan()
            current_dieu = line
            current_khoan = ""
            body_lines = []
            has_khoan = False
            continue
        # ============================================================
        # KHOẢN
        # ============================================================
        if RE_KHOAN.match(line):
            if has_khoan:
                flush_legal()
            else:
                pass
            current_khoan = line
            khoan_emitted = False
            has_khoan = True
            if body_lines:
                intro = body_lines
                body_lines = []
                intro_chunks = split_long_legal_chunk(
                    dieu=current_dieu,
                    khoan="",
                    body_lines=intro,
                )
                for sub in intro_chunks:
                    add_chunk(
                        sub,
                        chunk_type="legal",
                        khoan_value="",
                    )
            continue

        # ============================================================
        # ĐIỂM + TEXT THƯỜNG
        # ============================================================
        body_lines.append(line)
    # ===============================================================
    # FINAL FLUSH
    # ================================================================
    if has_khoan:
        flush_legal()
    else:
        flush_article_without_khoan()

    return chunks

# =============================================================================
# 3. EMBEDDING
# =============================================================================
# File trong data_bhxh có tiền tố mã băm lặp lại: "75b0e2eecb14__75b0e2eecb14__Luật.doc".
RE_HASH_PREFIX = re.compile(r"^(?:[0-9a-f]{12}__)+")


def clean_source_name(name: str) -> str:
    """Tên file hiển thị/trích dẫn: bỏ tiền tố mã băm, chuẩn hoá Unicode NFC."""
    return unicodedata.normalize("NFC", RE_HASH_PREFIX.sub("", os.path.basename(name)))


def load_file_chunks(path: str) -> list[Chunk]:
    return chunk_text(read_file(os.fspath(path)), clean_source_name(os.fspath(path)))


def embedding_device() -> str:
    return os.getenv("EMBED_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu")


def embed_chunks(
    chunks: list[Chunk],
    dense_model: SentenceTransformer,
    sparse_model: Optional[object],
) -> list[Chunk]:
    texts = [
        c.raw_text
        for c in chunks
    ]
    log.info(
        f"Encoding {len(texts)} chunks (dense)..."
    )
    batch_size = int(os.getenv("EMBED_BATCH_SIZE", "16"))
    if batch_size <= 0:
        raise ValueError("EMBED_BATCH_SIZE must be positive")
    device = embedding_device()
    if getattr(dense_model, "_createdb_cpu_fallback", False) is True:
        device = "cpu"
    dense_vecs = []
    for start in range(0, len(texts), batch_size):
        batch = texts[start:start + batch_size]
        try:
            vectors = dense_model.encode(
                batch, batch_size=batch_size, device=device,
                show_progress_bar=False, normalize_embeddings=True,
            )
        except torch.OutOfMemoryError:
            if not device.startswith("cuda"):
                raise
            torch.cuda.empty_cache()
            log.warning("CUDA hết bộ nhớ; chuyển lô hiện tại và các lô sau sang CPU.")
            dense_model.to("cpu")
            # Persist the fallback across separate upsert batches.
            dense_model._createdb_cpu_fallback = True
            device = "cpu"
            vectors = dense_model.encode(
                batch, batch_size=batch_size, device=device,
                show_progress_bar=False, normalize_embeddings=True,
            )
        dense_vecs.extend(vectors)
    sparse_vecs = None
    if sparse_model is not None:
        log.info(
            "Encoding chunks (sparse BM25)..."
        )
        sparse_vecs = list(
            sparse_model.embed([unicodedata.normalize('NFC', text) for text in texts])
        )
    for idx, chunk in enumerate(chunks):
        chunk.dense_vector = (
            dense_vecs[idx].tolist()
        )
        if sparse_vecs is not None:
            sv = sparse_vecs[idx]
            chunk.sparse_indices = (
                sv.indices.tolist()
            )
            chunk.sparse_values = (
                sv.values.tolist()
            )
    return chunks

# =============================================================================
# 4. QDRANT
# =============================================================================
def ensure_collection(
    client: QdrantClient,
    use_sparse: bool,
    dim: int,
    *,
    collection_name: Optional[str] = None,
):
    collection_name = collection_name or COLLECTION_NAME
    existing = {
        c.name
        for c in client.get_collections().collections
    }
    if collection_name in existing:
        info = client.get_collection(
            collection_name
        )
        vectors = (
            info.config.params.vectors
            or {}
        )
        sparse_vectors = (
            info.config.params.sparse_vectors
            or {}
        )
        dense = vectors.get("dense") if isinstance(vectors, dict) else None
        existing_dim = dense.size if dense is not None else None
        has_sparse = (
            "sparse" in sparse_vectors
        )
        if (
            existing_dim == dim
            and (not use_sparse or has_sparse)
        ):
            log.info(f"Collection '{collection_name}' có schema phù hợp.")
            return
        raise RuntimeError(
            f"Collection '{collection_name}' không khớp schema: "
            f"dense.size hiện có={existing_dim}, size model={dim}; "
            f"sparse hiện có={has_sparse}, yêu cầu={use_sparse}. "
            "Hãy chọn collection đích mới; collection hiện có được giữ nguyên."
        )
    sparse_cfg = {}
    if use_sparse:
        sparse_cfg = {
            "sparse": SparseVectorParams(
                index=SparseIndexParams(
                    on_disk=False
                ),
                # BM25 của fastembed chỉ có tần suất; IDF do Qdrant tính.
                modifier=Modifier.IDF,
            )
        }
    client.create_collection(
        collection_name=collection_name,
        vectors_config={
            "dense": VectorParams(
                size=dim,
                distance=Distance.COSINE,
            )
        },
        sparse_vectors_config=sparse_cfg,
    )
    log.info(
        f"Đã tạo collection '{collection_name}' "
        f"(dense={dim}, sparse={use_sparse})"
    )

def build_point(
    chunk: Chunk,
    use_sparse: bool,
) -> PointStruct:
    vectors = {
        "dense": chunk.dense_vector
    }
    if (
        use_sparse
        and chunk.sparse_indices
    ):
        vectors["sparse"] = SparseVector(
            indices=chunk.sparse_indices,
            values=chunk.sparse_values,
        )
    return PointStruct(
        id=chunk.id,
        vector=vectors,
        payload={
            "text": chunk.text,
            "raw_text": chunk.raw_text,
            "source_file": chunk.source_file,
            "chuong": chunk.chuong,
            "dieu": chunk.dieu,
            "khoan": chunk.khoan,
            "chunk_type": chunk.chunk_type,
        },
    )

def upsert_batch(
    client: QdrantClient,
    points: list[PointStruct],
):
    for attempt in range(
        1,
        MAX_RETRIES + 1,
    ):
        try:
            client.upsert(
                collection_name=COLLECTION_NAME,
                points=points,
            )
            return True
        except Exception as e:
            wait = 2 ** attempt
            log.warning(
                f"Upsert lỗi "
                f"{attempt}/{MAX_RETRIES}: {e}. "
                f"Retry sau {wait}s..."
            )
            time.sleep(wait)
    return False

def upsert_all(
    client: QdrantClient,
    chunks: list[Chunk],
    use_sparse: bool,
):
    total = len(chunks)
    log.info(
        f"Đang lưu {total} points "
        f"(batch={BATCH_SIZE})..."
    )
    success = 0
    for i in range(
        0,
        total,
        BATCH_SIZE,
    ):
        batch_chunks = chunks[
            i:i + BATCH_SIZE
        ]
        points = [
            build_point(c, use_sparse)
            for c in batch_chunks
        ]
        ok = upsert_batch(
            client,
            points,
        )
        if ok:

            success += len(points)
        log.info(
            f"[{success}/{total}] ✓"
        )
    log.info(
        f"Hoàn tất: "
        f"{success}/{total} points."
    )

# =============================================================================
# 5. STATS / VALIDATION
# =============================================================================
def print_stats(
    chunks: list[Chunk],
):
    if not chunks:
        return
    lengths = [
        len(c.raw_text)
        for c in chunks
    ]
    legal = sum(
        c.chunk_type == "legal"
        for c in chunks
    )
    tables = sum(
        c.chunk_type == "table"
        for c in chunks
    )
    too_long = [
        c
        for c in chunks
        if len(c.raw_text) > CHUNK_MAX_CHARS
    ]
    short = [
        c
        for c in chunks
        if len(c.raw_text) < 80
    ]
    log.info(
        "─── CHUNK STATS ─────────────────────────"
    )
    log.info(
        f"Tổng        : {len(chunks)}"
    )
    log.info(
        f"Legal       : {legal}"
    )
    log.info(
        f"Table       : {tables}"
    )
    log.info(
        f"Avg length  : "
        f"{sum(lengths) // len(lengths)}"
    )
    log.info(
        f"Min / Max   : "
        f"{min(lengths)} / {max(lengths)}"
    )
    log.info(
        f"< 80 chars  : {len(short)}"
    )
    log.info(
        f"> {CHUNK_MAX_CHARS}: "
        f"{len(too_long)}"
    )
    if too_long:
        log.error(
            "❌ Có chunk vượt hard cap!"
        )
        for c in too_long[:5]:
            log.error(
                f"{len(c.raw_text)} chars | "
                f"{c.source_file} | "
                f"{c.dieu} | "
                f"{c.khoan}"
            )
    log.info(
        "─────────────────────────────────────────"
    )

def print_sample_chunks(
    chunks: list[Chunk],
    n: int = 5,
):
    log.info(
        "─── SAMPLE CHUNKS ───────────────────────"
    )
    for idx, chunk in enumerate(
        chunks[:n],
        1,
    ):
        log.info(
            f"\n--- CHUNK {idx} ---\n"
            f"{chunk.raw_text[:1000]}"
        )

# =============================================================================
# MAIN
# =============================================================================

def main():
    # -------------------------------------------------------------------------
    # Validate LibreOffice
    # -------------------------------------------------------------------------
    if not (
        shutil.which("libreoffice")
        or shutil.which("soffice")
    ):
        log.warning(
            "LibreOffice chưa cài "
            "→ file .doc sẽ bị bỏ qua."
        )

    # -------------------------------------------------------------------------
    # Validate pdfminer
    # -------------------------------------------------------------------------
    if not PDF_AVAILABLE:
        log.warning(
            "pdfminer.six chưa cài "
            "→ file .pdf sẽ bị bỏ qua. "
            "Cài bằng: pip install pdfminer.six"
        )

    # -------------------------------------------------------------------------
    # Dense model
    # -------------------------------------------------------------------------
    log.info(
        f"Đang tải dense model: "
        f"{DENSE_MODEL}"
    )
    dense_model = SentenceTransformer(
        DENSE_MODEL,
        device=embedding_device(),
    )
    actual_dim = (
        dense_model
        .get_sentence_embedding_dimension()
    )
    log.info(
        f"Dense dimension: {actual_dim}"
    )

    # -------------------------------------------------------------------------
    # Sparse model
    # -------------------------------------------------------------------------
    sparse_model = None
    if SPARSE_AVAILABLE:
        log.info(
            f"Đang tải sparse model: "
            f"{SPARSE_MODEL}"
        )
        sparse_model = SparseTextEmbedding(
            model_name=SPARSE_MODEL,
            **SPARSE_OPTIONS,
        )
    else:
        log.warning(
            "fastembed chưa cài "
            "→ chỉ dùng dense."
        )
    use_sparse = (
        sparse_model is not None
    )

    # -------------------------------------------------------------------------
    # Qdrant
    # -------------------------------------------------------------------------
    client = QdrantClient(
        "localhost",
        port=6333,
    )
    ensure_collection(
        client,
        use_sparse,
        actual_dim,
    )

    # -------------------------------------------------------------------------
    # Find files
    # -------------------------------------------------------------------------
    all_files = []
    skipped_files = []
    for root, _, files in os.walk(
        DATA_DIR
    ):
        for filename in files:
            ext = os.path.splitext(
                filename
            )[1].lower()
            if ext not in SUPPORTED_EXT:
                continue
            skip, reason = should_skip_file(
                filename
            )
            if skip:
                skipped_files.append(
                    (
                        os.path.join(
                            root,
                            filename,
                        ),
                        reason,
                    )
                )
                continue
            all_files.append(
                os.path.join(
                    root,
                    filename,
                )
            )
    log.info(
        f"Tìm thấy {len(all_files)} "
        f"file hợp lệ."
    )
    log.info(
        f"Bỏ qua {len(skipped_files)} file."
    )
    for path, reason in skipped_files[:10]:
        log.info(
            f"SKIP: {os.path.basename(path)} "
            f"({reason})"
        )

    # -------------------------------------------------------------------------
    # Read + chunk
    # -------------------------------------------------------------------------
    all_chunks = []
    successful_files = 0
    for path in all_files:
        fname = os.path.basename(path)
        log.info(
            f"▶ {fname}"
        )
        chunks = load_file_chunks(path)
        if not chunks:
            log.warning(
                "   Không tạo được chunk."
            )
            continue
        successful_files += 1
        legal_count = sum(
            c.chunk_type == "legal"
            for c in chunks
        )
        table_count = sum(
            c.chunk_type == "table"
            for c in chunks
        )
        log.info(
            f"   {len(chunks)} chunks "
            f"| legal={legal_count} "
            f"| table={table_count}"
        )
        all_chunks.extend(
            chunks
        )
    # -------------------------------------------------------------------------
    # Validate chunks BEFORE expensive embedding
    # -------------------------------------------------------------------------
    if not all_chunks:
        log.error(
            "Không có chunk nào."
        )
        return
    log.info(
        f"\nTổng: {len(all_chunks)} chunks "
        f"từ {successful_files} file đọc thành công."
    )
    print_stats(
        all_chunks
    )
    # Fail-fast:
    invalid_chunks = [
        c
        for c in all_chunks
        if len(c.raw_text) > CHUNK_MAX_CHARS
    ]
    if invalid_chunks:

        raise RuntimeError(
            "Chunking chưa hợp lệ: "
            f"{len(invalid_chunks)} chunk "
            f"vượt {CHUNK_MAX_CHARS} ký tự."
        )
    # -------------------------------------------------------------------------
    # Embed
    # -------------------------------------------------------------------------
    all_chunks = embed_chunks(
        all_chunks,
        dense_model,
        sparse_model,
    )
    # -------------------------------------------------------------------------
    # Qdrant
    # -------------------------------------------------------------------------
    upsert_all(
        client,
        all_chunks,
        use_sparse,
    )

    # -------------------------------------------------------------------------
    # Final verification
    # -------------------------------------------------------------------------
    info = client.get_collection(
        COLLECTION_NAME
    )
    log.info(
        f"Qdrant points_count = "
        f"{info.points_count}"
    )
    log.info(
        "✨ DONE — indexing hoàn tất."
    )
if __name__ == "__main__":
    main()