import re
from docx import Document


# =========================================================
# CONFIG
# =========================================================

FILE_PATH = "data_bhxh/Luat BHXH 2014.docx"

CHUNK_MAX_CHARS = 1200


# =========================================================
# REGEX
# =========================================================

RE_CHUONG = re.compile(r"(?i)^Chương\s+[IVXLCDM\d]+")
RE_DIEU   = re.compile(r"(?i)^Điều\s+\d+[a-zA-Z]?\s*[\.:]?")

# Khoản: 1. 2. 3. ...
RE_KHOAN  = re.compile(r"^\d+\.\s*")


# =========================================================
# ĐỌC DOCX
# =========================================================

def read_docx(path):
    doc = Document(path)

    lines = []

    for para in doc.paragraphs:
        text = para.text.strip()

        if text:
            lines.append(text)

    return "\n".join(lines)


# =========================================================
# BUILD CHUNK
# =========================================================

def build_chunk(dieu, khoan, body):
    lines = []

    if dieu:
        lines.append(dieu)

    if khoan:
        lines.append(khoan)

    lines.extend(body)

    return "\n".join(lines).strip()


# =========================================================
# SPLIT KHOẢN QUÁ DÀI
# =========================================================

def split_long_chunk(dieu, khoan, body):
    """
    Chia Khoản dài an toàn.

    - Bình thường: giữ Điều + toàn bộ dòng Khoản làm prefix.
    - Nếu bản thân prefix quá dài:
      chỉ giữ Điều + số Khoản (VD: "2.") làm prefix,
      còn nội dung Khoản được đưa vào body để chia.
    """

    full = build_chunk(
        dieu,
        khoan,
        body
    )

    if len(full) <= CHUNK_MAX_CHARS:
        return [full]

    # -------------------------------------------------
    # Tạo prefix
    # -------------------------------------------------

    normal_prefix = []

    if dieu:
        normal_prefix.append(dieu)

    if khoan:
        normal_prefix.append(khoan)

    normal_prefix_text = "\n".join(normal_prefix)

    body_to_split = list(body)

    # -------------------------------------------------
    # Nếu Điều + Khoản đã quá dài
    # -------------------------------------------------

    if len(normal_prefix_text) >= CHUNK_MAX_CHARS - 100:

        # lấy số Khoản: "1.", "2.", "15."...
        match = re.match(r"^(\d+\.)\s*(.*)", khoan)

        if match:
            khoan_number = match.group(1)
            khoan_content = match.group(2).strip()
        else:
            khoan_number = ""
            khoan_content = khoan

        prefix = []

        if dieu:
            prefix.append(dieu)

        if khoan_number:
            prefix.append(khoan_number)

        # phần nội dung dài của Khoản đem xuống body
        if khoan_content:
            body_to_split.insert(0, khoan_content)

    else:
        prefix = normal_prefix

    prefix_text = "\n".join(prefix).strip()

    # số ký tự thực sự còn lại
    available = CHUNK_MAX_CHARS - len(prefix_text) - 1

    # tuyệt đối không cho <= 0
    if available < 100:
        available = 100

    results = []
    current = []

    # -------------------------------------------------
    # helper chia một dòng cực dài
    # -------------------------------------------------

    def split_one_line(line):
        parts = []

        remaining = line.strip()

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

    # -------------------------------------------------
    # Split body
    # -------------------------------------------------

    for line in body_to_split:

        candidate = "\n".join(
            prefix + current + [line]
        ).strip()

        if len(candidate) <= CHUNK_MAX_CHARS:
            current.append(line)
            continue

        # flush chunk hiện tại
        if current:

            chunk = "\n".join(
                prefix + current
            ).strip()

            results.append(chunk)

            current = []

        # dòng này tự nó quá dài
        candidate_single = "\n".join(
            prefix + [line]
        ).strip()

        if len(candidate_single) > CHUNK_MAX_CHARS:

            pieces = split_one_line(line)

            for piece in pieces:

                piece_chunk = "\n".join(
                    prefix + [piece]
                ).strip()

                results.append(piece_chunk)

        else:
            current = [line]

    # cuối cùng
    if current:

        chunk = "\n".join(
            prefix + current
        ).strip()

        results.append(chunk)

    return results

# =========================================================
# CHUNKING
# =========================================================

def chunk_text(text):

    chunks = []

    current_chuong = ""
    current_dieu = ""
    current_khoan = ""

    body = []

    # Điều hiện tại đã gặp Khoản chưa
    has_khoan = False


    def flush():
        """
        Đẩy Khoản / Điều hiện tại thành chunk.
        """

        nonlocal body
        nonlocal current_khoan

        if not body and not current_khoan:
            return

        sub_chunks = split_long_chunk(
            current_dieu,
            current_khoan,
            body
        )

        for chunk in sub_chunks:

            chunks.append({
                "chuong": current_chuong,
                "dieu": current_dieu,
                "khoan": current_khoan,
                "text": chunk
            })

        body = []


    lines = text.splitlines()

    for line in lines:

        line = line.strip()

        if not line:
            continue


        # ============================================
        # CHƯƠNG
        # ============================================

        if RE_CHUONG.match(line):

            flush()

            current_chuong = line

            current_dieu = ""
            current_khoan = ""

            body = []

            has_khoan = False

            continue


        # ============================================
        # ĐIỀU
        # ============================================

        if RE_DIEU.match(line):

            flush()

            current_dieu = line

            current_khoan = ""

            body = []

            has_khoan = False

            continue


        # ============================================
        # KHOẢN
        # ============================================

        if RE_KHOAN.match(line):

            # nếu đang có khoản trước
            if has_khoan:
                flush()

            # nếu trước khoản đầu tiên có text
            # thì lưu thành chunk của Điều
            elif body:
                flush()

            current_khoan = line

            body = []

            has_khoan = True

            continue


        # ============================================
        # ĐIỂM a), b), c), d)...
        # và text bình thường
        #
        # KHÔNG CUT
        # ============================================

        body.append(line)


    # cuối file
    flush()

    return chunks


# =========================================================
# MAIN
# =========================================================

text = read_docx(FILE_PATH)

chunks = chunk_text(text)


print("\n")
print("=" * 100)
print(f"TỔNG CHUNK: {len(chunks)}")
print("=" * 100)


for i, chunk in enumerate(chunks, 1):

    print("\n")
    print("=" * 100)

    print(f"CHUNK #{i}")
    print(f"Length : {len(chunk['text'])} chars")

    print(f"Chương : {chunk['chuong']}")
    print(f"Điều   : {chunk['dieu']}")
    print(f"Khoản  : {chunk['khoan']}")

    print("-" * 100)

    print(chunk["text"])

    print("=" * 100)