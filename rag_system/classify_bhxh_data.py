#!/usr/bin/env python3
"""
classify_bhxh_data.py
─────────────────────
Phân loại toàn bộ file trong data_bhxh/ thành các nhóm:
  BHXH         – Bảo hiểm xã hội (hưu trí, ốm đau, thai sản…)
  BHYT         – Bảo hiểm y tế
  BHTN         – Bảo hiểm thất nghiệp
  TNLD_BNN     – Tai nạn lao động / Bệnh nghề nghiệp
  CAN_KIEM_TRA – Không xác định được, nội dung thưa, đọc lỗi
  DUPLICATE    – File trùng nội dung với file khác đã xử lý

Chiến lược phân loại:
  1. Đọc tên file → keyword nhanh
  2. Đọc nội dung (docx/doc/pdf/txt) → keyword kỹ hơn
  3. Gán nhãn theo hệ thống điểm (score per category)
  4. Score thấp hoặc nội dung ngắn → CAN_KIEM_TRA

Chiến lược phát hiện trùng lặp:
  - Hash SHA-256 của toàn bộ nội dung file (binary) → trùng byte-for-byte
  - Hash SHA-256 của văn bản đã chuẩn hóa (strip whitespace, lowercase)
    → trùng nội dung dù định dạng khác (ví dụ .doc vs .docx cùng nội dung)
  - File trùng đầu tiên được giữ lại (file "gốc"), các bản sau → DUPLICATE/
  - Trong DUPLICATE/ mỗi file được đổi tên thêm hậu tố: _DUP_<tên file gốc>

Dùng:
  # Phân loại + copy vào data_bhxh_classified/ (mặc định, an toàn)
  python classify_bhxh_data.py --data data_bhxh/

  # Chỉ định thư mục đích khác
  python classify_bhxh_data.py --data data_bhxh/ --out-dir data_classified/

  # Phân loại + move (xóa bản gốc, tiết kiệm dung lượng)
  python classify_bhxh_data.py --data data_bhxh/ --move

  # Chỉ phân loại + ghi JSON, KHÔNG copy file
  python classify_bhxh_data.py --data data_bhxh/ --no-copy

  # In chi tiết điểm từng file
  python classify_bhxh_data.py --data data_bhxh/ --verbose
"""

import os
import re
import json
import shutil
import hashlib
import argparse
import logging
from pathlib import Path
from collections import defaultdict
from typing import Optional

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# ─── CONSTANTS ────────────────────────────────────────────────────────────────

SUPPORTED_EXTS = {".docx", ".doc", ".pdf", ".txt"}

# Số ký tự đọc để phân loại (dùng toàn bộ nội dung cho hash)
READ_CHARS = 4000

# Nếu nội dung < số này → CAN_KIEM_TRA
MIN_CONTENT_CHARS = 80

# Score vượt ngưỡng này mới được gán nhóm
SCORE_THRESHOLD = 3

# ─── KEYWORD RULES ────────────────────────────────────────────────────────────
# weight 5 = dấu hiệu đặc trưng rất mạnh (số văn bản, từ độc quyền)
# weight 3 = từ chủ chốt
# weight 1 = từ phụ, có thể xuất hiện trong nhiều nhóm

RULES: dict[str, list[tuple[str, int]]] = {

    "BHYT": [
        (r'\b40/2015/QH13\b', 5),
        (r'\b46/2014/QH13\b', 5),
        (r'\b25/2008/QH12\b', 5),
        (r'\bNĐ-CP.*bảo\s+hiểm\s+y\s+tế\b', 4),
        (r'\bTT.*BHYT\b', 4),
        (r'bảo\s+hiểm\s+y\s+tế', 5),
        (r'\bBHYT\b', 4),
        (r'thẻ\s+(bảo\s+hiểm\s+y\s+tế|BHYT)', 4),
        (r'khám\s+(chữa\s+bệnh|bệnh)\s+BHYT', 4),
        (r'cơ\s+sở\s+khám\s+chữa\s+bệnh', 3),
        (r'quỹ\s+bảo\s+hiểm\s+y\s+tế', 4),
        (r'mức\s+hưởng\s+BHYT', 4),
        (r'đồng\s+chi\s+trả', 3),
        (r'thanh\s+toán\s+(chi\s+phí\s+)?khám\s+chữa\s+bệnh', 3),
        (r'tuyến\s+(khám\s+chữa\s+bệnh|điều\s+trị)', 3),
        (r'vượt\s+tuyến', 3),
        (r'bệnh\s+viện', 2),
        (r'thuốc\s+(điều\s+trị|thiết\s+yếu)', 2),
        (r'y\s+tế', 1),
    ],

    "BHTN": [
        (r'\b38/2013/TT-BLĐTBXH\b', 5),
        (r'\b28/2015/TT-BLĐTBXH\b', 5),
        (r'\b196/2013/NĐ-CP\b', 5),
        (r'\b61/2020/NĐ-CP\b', 5),
        (r'bảo\s+hiểm\s+thất\s+nghiệp', 5),
        (r'\bBHTN\b', 4),
        (r'trợ\s+cấp\s+thất\s+nghiệp', 5),
        (r'mất\s+việc\s+làm', 4),
        (r'chấm\s+dứt\s+hợp\s+đồng\s+lao\s+động', 3),
        (r'hỗ\s+trợ\s+học\s+nghề', 4),
        (r'hỗ\s+trợ\s+tìm\s+việc\s+làm', 4),
        (r'trung\s+tâm\s+dịch\s+vụ\s+việc\s+làm', 3),
        (r'đăng\s+ký\s+thất\s+nghiệp', 4),
        (r'thông\s+báo\s+tìm\s+kiếm\s+việc\s+làm', 3),
        (r'thất\s+nghiệp', 3),
        (r'việc\s+làm', 1),
    ],

    "TNLD_BNN": [
        (r'\b84/2015/QH13\b', 5),
        (r'\b39/2016/TT-BLĐTBXH\b', 5),
        (r'\bNĐ.*tai\s+nạn\s+lao\s+động\b', 4),
        (r'tai\s+nạn\s+lao\s+động', 5),
        (r'\bTNLĐ\b', 4),
        (r'bệnh\s+nghề\s+nghiệp', 5),
        (r'\bBNN\b', 4),
        (r'suy\s+giảm\s+khả\s+năng\s+lao\s+động', 4),
        (r'giám\s+định\s+(y\s+khoa|thương\s+tật)', 4),
        (r'tỷ\s+lệ\s+thương\s+tật', 4),
        (r'trợ\s+cấp\s+tai\s+nạn', 4),
        (r'trợ\s+cấp\s+bệnh\s+nghề\s+nghiệp', 4),
        (r'điều\s+kiện\s+lao\s+động\s+(có\s+hại|nặng\s+nhọc|độc\s+hại)', 3),
        (r'phương\s+tiện\s+bảo\s+hộ\s+lao\s+động', 3),
        (r'an\s+toàn\s+lao\s+động', 2),
        (r'vệ\s+sinh\s+lao\s+động', 2),
        (r'thương\s+tật', 3),
    ],

    "BHXH": [
        (r'\b58/2014/QH13\b', 5),
        (r'\b105/2014/QH13\b', 4),
        (r'\b01/2016/TT-BHXH\b', 4),
        (r'\b59/2015/TT-BLĐTBXH\b', 5),
        (r'\bTT\s*59.*2015\b', 4),
        (r'\bNĐ\s*115.*2015\b', 4),
        (r'\bNĐ\s*134.*2015\b', 4),
        (r'(chế\s+độ\s+)?hưu\s+trí', 4),
        (r'lương\s+hưu', 5),
        (r'điều\s+kiện\s+hưởng\s+lương\s+hưu', 5),
        (r'tuổi\s+(nghỉ\s+hưu|hưu\s+trí)', 4),
        (r'đóng\s+bảo\s+hiểm\s+xã\s+hội', 4),
        (r'thời\s+gian\s+đóng\s+BHXH', 4),
        (r'chế\s+độ\s+ốm\s+đau', 5),
        (r'trợ\s+cấp\s+ốm\s+đau', 4),
        (r'nghỉ\s+ốm', 3),
        (r'chế\s+độ\s+thai\s+sản', 5),
        (r'(trợ\s+cấp|nghỉ)\s+thai\s+sản', 4),
        (r'sinh\s+con', 2),
        (r'(trợ\s+cấp\s+)?dưỡng\s+sức.*sau\s+(ốm|sinh)', 3),
        (r'\bBHXH\b', 4),
        (r'bảo\s+hiểm\s+xã\s+hội', 4),
        (r'quỹ\s+bảo\s+hiểm\s+xã\s+hội', 4),
        (r'cơ\s+quan\s+bảo\s+hiểm\s+xã\s+hội', 3),
        (r'mức\s+bình\s+quân\s+tiền\s+lương\s+tháng\s+đóng\s+bảo\s+hiểm', 4),
        (r'tỷ\s+lệ\s+hưởng\s+lương\s+hưu', 4),
        (r'người\s+lao\s+động', 1),
        (r'hợp\s+đồng\s+lao\s+động', 1),
    ],
}

# ─── TEXT EXTRACTION ──────────────────────────────────────────────────────────

def extract_text_docx(path: Path, max_chars: int) -> Optional[str]:
    try:
        import docx
        doc = docx.Document(str(path))
        buf = []
        count = 0
        for para in doc.paragraphs:
            buf.append(para.text)
            count += len(para.text)
            if count >= max_chars:
                break
        return "\n".join(buf)[:max_chars]
    except Exception as e:
        log.debug(f"docx read error {path.name}: {e}")
        return None


def extract_text_doc(path: Path, max_chars: int) -> Optional[str]:
    for cmd in ["antiword", "catdoc"]:
        try:
            import subprocess
            result = subprocess.run(
                [cmd, str(path)],
                capture_output=True, text=True, timeout=15,
            )
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout[:max_chars]
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
    return extract_text_docx(path, max_chars)


def extract_text_pdf(path: Path, max_chars: int) -> Optional[str]:
    try:
        from pdfminer.high_level import extract_text as pm_extract
        text = pm_extract(str(path), maxpages=5)
        if text and text.strip():
            return text[:max_chars]
    except Exception:
        pass
    try:
        import pypdf
        reader = pypdf.PdfReader(str(path))
        buf = []
        count = 0
        for page in reader.pages[:8]:
            t = page.extract_text() or ""
            buf.append(t)
            count += len(t)
            if count >= max_chars:
                break
        text = "\n".join(buf)[:max_chars]
        if text.strip():
            return text
    except Exception:
        pass
    return None


def extract_text_txt(path: Path, max_chars: int) -> Optional[str]:
    for enc in ("utf-8", "utf-8-sig", "cp1258", "latin-1"):
        try:
            with open(path, encoding=enc, errors="replace") as f:
                return f.read(max_chars)
        except Exception:
            continue
    return None


def extract_text(path: Path, max_chars: int = READ_CHARS) -> Optional[str]:
    ext = path.suffix.lower()
    if ext == ".docx":
        return extract_text_docx(path, max_chars)
    elif ext == ".doc":
        return extract_text_doc(path, max_chars)
    elif ext == ".pdf":
        return extract_text_pdf(path, max_chars)
    elif ext == ".txt":
        return extract_text_txt(path, max_chars)
    return None


# ─── DUPLICATE DETECTION ──────────────────────────────────────────────────────

def file_hash(path: Path) -> str:
    """SHA-256 của toàn bộ bytes file — phát hiện trùng byte-for-byte."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def content_hash(text: str) -> str:
    """SHA-256 của văn bản đã chuẩn hóa — phát hiện trùng nội dung dù khác định dạng."""
    normalized = re.sub(r'\s+', ' ', text.lower().strip())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


# ─── SCORING ──────────────────────────────────────────────────────────────────

def score_text(text: str) -> dict[str, float]:
    text_lower = text.lower()
    scores: dict[str, float] = defaultdict(float)
    for category, rules in RULES.items():
        for pattern, weight in rules:
            matches = re.findall(pattern, text_lower, re.IGNORECASE)
            scores[category] += min(len(matches), 5) * weight
    return dict(scores)


def classify(filename: str, content: Optional[str]) -> tuple[str, dict, str]:
    if not content or len(content.strip()) < MIN_CONTENT_CHARS:
        return "CAN_KIEM_TRA", {}, "nội dung quá ngắn hoặc không đọc được"

    combined = (filename + " ") * 3 + content
    scores = score_text(combined)

    if not scores:
        return "CAN_KIEM_TRA", scores, "không khớp pattern nào"

    best_cat = max(scores, key=scores.get)
    best_score = scores[best_cat]
    sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)

    if best_score < SCORE_THRESHOLD:
        return "CAN_KIEM_TRA", scores, f"score thấp ({best_score:.1f} < {SCORE_THRESHOLD})"

    reason = f"{best_cat} score={best_score:.1f}"
    if len(sorted_scores) > 1:
        second_score = sorted_scores[1][1]
        reason += f" (2nd={sorted_scores[1][0]}:{second_score:.1f})"

    return best_cat, scores, reason


# ─── FILE COLLECTION ──────────────────────────────────────────────────────────

def collect_files(data_dir: Path) -> list[Path]:
    files = []
    for root, _, fnames in os.walk(data_dir):
        for fname in fnames:
            p = Path(root) / fname
            if p.suffix.lower() in SUPPORTED_EXTS and not fname.startswith("~$"):
                files.append(p)
    return sorted(files)


# ─── MAIN ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Phân loại + dedup file BHXH data")
    parser.add_argument("--data", default="data_bhxh", help="Thư mục chứa dữ liệu gốc")
    parser.add_argument("--out-dir", default="data_bhxh_classified",
                        help="Thư mục đích (mặc định: data_bhxh_classified)")
    parser.add_argument("--output", default="classify_result.json",
                        help="File JSON kết quả")
    parser.add_argument("--move", action="store_true",
                        help="Move file thay vì copy (xóa bản gốc)")
    parser.add_argument("--no-copy", action="store_true",
                        help="Chỉ phân loại + ghi JSON, không copy/move")
    parser.add_argument("--verbose", "-v", action="store_true",
                        help="In chi tiết scores từng file")
    args = parser.parse_args()

    data_dir = Path(args.data)
    if not data_dir.exists():
        log.error(f"Không tìm thấy thư mục: {data_dir}")
        return

    files = collect_files(data_dir)
    log.info(f"Tìm thấy {len(files)} file trong {data_dir}")

    # ── Vòng lặp chính: phân loại + dedup ────────────────────────────────────
    seen_file_hashes:    dict[str, str] = {}   # file_hash    → rel path đầu tiên
    seen_content_hashes: dict[str, str] = {}   # content_hash → rel path đầu tiên

    results:     dict[str, list] = defaultdict(list)
    all_records: list[dict]      = []

    for i, path in enumerate(files, 1):
        rel = str(path.relative_to(data_dir))
        log.info(f"[{i:4d}/{len(files)}] {rel}")

        # ── Bước 1: Hash file (byte-for-byte) ────────────────────────────────
        try:
            fh = file_hash(path)
        except Exception as e:
            log.warning(f"  Không đọc được file: {e}")
            fh = None

        if fh and fh in seen_file_hashes:
            original = seen_file_hashes[fh]
            log.info(f"  → DUPLICATE (byte) của: {original}")
            record = {
                "file": rel,
                "category": "DUPLICATE",
                "reason": f"byte-identical với {original}",
                "duplicate_of": original,
                "duplicate_type": "byte",
                "scores": {},
            }
            results["DUPLICATE"].append(rel)
            all_records.append(record)
            continue

        if fh:
            seen_file_hashes[fh] = rel

        # ── Bước 2: Trích xuất text ───────────────────────────────────────────
        content = extract_text(path)

        # ── Bước 3: Hash nội dung (text normalized) ───────────────────────────
        if content and len(content.strip()) >= MIN_CONTENT_CHARS:
            ch = content_hash(content)
            if ch in seen_content_hashes:
                original = seen_content_hashes[ch]
                log.info(f"  → DUPLICATE (nội dung) của: {original}")
                record = {
                    "file": rel,
                    "category": "DUPLICATE",
                    "reason": f"nội dung giống với {original}",
                    "duplicate_of": original,
                    "duplicate_type": "content",
                    "scores": {},
                }
                results["DUPLICATE"].append(rel)
                all_records.append(record)
                continue
            seen_content_hashes[ch] = rel

        # ── Bước 4: Phân loại ────────────────────────────────────────────────
        category, scores, reason = classify(path.name, content)

        record = {
            "file": rel,
            "category": category,
            "reason": reason,
            "scores": {k: round(v, 1) for k, v in
                       sorted(scores.items(), key=lambda x: x[1], reverse=True)},
        }
        results[category].append(rel)
        all_records.append(record)

        if args.verbose:
            score_str = " | ".join(f"{k}:{v:.0f}" for k, v in
                                   sorted(scores.items(), key=lambda x: x[1], reverse=True))
            log.info(f"  → {category:15s} | {reason} | [{score_str}]")
        else:
            log.info(f"  → {category}")

    # ── Tóm tắt ──────────────────────────────────────────────────────────────
    cats_order = ["BHXH", "BHYT", "BHTN", "TNLD_BNN", "CAN_KIEM_TRA", "DUPLICATE"]
    print("\n" + "=" * 65)
    print("KẾT QUẢ PHÂN LOẠI")
    print("=" * 65)
    for cat in cats_order:
        count = len(results.get(cat, []))
        bar = "█" * min(count, 35)
        print(f"  {cat:<18} {count:4d}  {bar}")
    print(f"  {'TỔNG':<18} {len(files):4d}")
    print("=" * 65)

    # In danh sách DUPLICATE
    dups = results.get("DUPLICATE", [])
    if dups:
        print(f"\n🔁 DUPLICATE ({len(dups)} file) — nên xóa hoặc kiểm tra lại:")
        for rec in [r for r in all_records if r["category"] == "DUPLICATE"][:40]:
            print(f"    {rec['file']}")
            print(f"      └─ {rec['reason']}")
        if len(dups) > 40:
            print(f"    ... và {len(dups)-40} file khác (xem {args.output})")

    # In danh sách CAN_KIEM_TRA
    ckt = results.get("CAN_KIEM_TRA", [])
    if ckt:
        print(f"\n⚠️  CAN_KIEM_TRA ({len(ckt)} file):")
        for f in ckt[:30]:
            print(f"    {f}")
        if len(ckt) > 30:
            print(f"    ... và {len(ckt)-30} file khác (xem {args.output})")

    # ── Ghi JSON ─────────────────────────────────────────────────────────────
    output_data = {
        "summary": {cat: len(results.get(cat, [])) for cat in cats_order},
        "total": len(files),
        "records": all_records,
        "by_category": {cat: results.get(cat, []) for cat in cats_order},
        "duplicate_detail": [
            r for r in all_records if r["category"] == "DUPLICATE"
        ],
    }
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(output_data, f, ensure_ascii=False, indent=2)
    log.info(f"Đã ghi kết quả → {args.output}")

    # ── Copy / Move file ra thư mục đích riêng ───────────────────────────────
    if not args.no_copy:
        out_dir = Path(args.out_dir)
        action = "move" if args.move else "copy"
        log.info(f"Bắt đầu {action} file → {out_dir}/")

        out_dir.mkdir(parents=True, exist_ok=True)
        for cat in cats_order:
            (out_dir / cat).mkdir(exist_ok=True)

        ok = err = 0
        for record in all_records:
            src = data_dir / record["file"]
            cat = record["category"]

            # Lấy tên file gốc, cắt bớt nếu quá dài (Linux giới hạn 255 bytes)
            raw_name = Path(record["file"]).name
            stem, suffix = Path(raw_name).stem, Path(raw_name).suffix

            # DUPLICATE: thêm hậu tố _DUP ngắn gọn (không thêm tên file gốc)
            if cat == "DUPLICATE":
                base = f"{stem}_DUP{suffix}"
            else:
                base = raw_name

            # Cắt tên nếu vượt 200 ký tự (an toàn cho mọi FS)
            if len(base.encode("utf-8")) > 200:
                max_stem = 190 - len(suffix.encode("utf-8"))
                stem_bytes = stem.encode("utf-8")[:max_stem]
                # Tránh cắt giữa ký tự UTF-8 multi-byte
                stem_cut = stem_bytes.decode("utf-8", errors="ignore")
                base = f"{stem_cut}{suffix}"

            dst = out_dir / cat / base

            # Tránh ghi đè nếu tên trùng → thêm _1, _2, ...
            if dst.exists():
                b_stem = Path(base).stem
                b_suf  = Path(base).suffix
                n = 1
                while dst.exists():
                    candidate = f"{b_stem}_{n}{b_suf}"
                    # Cắt lại nếu vẫn dài
                    if len(candidate.encode("utf-8")) > 200:
                        candidate = f"{b_stem[:150]}_{n}{b_suf}"
                    dst = out_dir / cat / candidate
                    n += 1

            try:
                if args.move:
                    shutil.move(str(src), dst)
                else:
                    shutil.copy2(src, dst)
                ok += 1
                log.debug(f"  {action}: {src.name} → {cat}/{dst.name}")
            except Exception as e:
                log.warning(f"  Lỗi {action} {src.name}: {e}")
                err += 1

        log.info(f"Hoàn tất {action}: {ok} file thành công, {err} lỗi")

        print(f"\n📂 Thư mục đích: {out_dir.resolve()}/")
        for cat in cats_order:
            cat_dir = out_dir / cat
            if cat_dir.exists():
                count = len(list(cat_dir.iterdir()))
                if count:
                    flag = "  ⚠️" if cat == "CAN_KIEM_TRA" else ("  🔁" if cat == "DUPLICATE" else "")
                    print(f"   ├── {cat:<20} ({count:4d} file){flag}")
    else:
        log.info("--no-copy: bỏ qua bước copy/move file.")


if __name__ == "__main__":
    main()