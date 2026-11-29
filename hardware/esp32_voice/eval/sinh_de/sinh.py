"""Sinh JSONL câu hỏi có oracle độc lập, cân bằng và tái lập bằng seed."""

import argparse
from collections import Counter
import json
from pathlib import Path
from random import Random
import time
from typing import Iterator

from .bien_the import bien_the
from .khung import KHUNG


_THU_TOI_DA = 2000
_ORACLE_FIELDS = ("phai_co", "khong_duoc_co", "dieu", "can_biet")


def sinh_cau(n: int, seed: int = 1) -> Iterator[dict]:
    """Sinh đúng n câu duy nhất, số câu giữa các khung chênh tối đa một."""
    if not isinstance(n, int):
        raise TypeError("n phải là số nguyên")
    if n < 0:
        raise ValueError("n không được âm")
    if n == 0:
        return
    if not KHUNG:
        raise ValueError("KHUNG phải có ít nhất một khung tình huống")
    ids = [frame.id for frame in KHUNG]
    if len(ids) != len(set(ids)):
        raise ValueError("Mỗi khung phải có id duy nhất")

    rng = Random(seed)
    seen = set()
    counts = Counter()
    for index in range(n):
        frame = KHUNG[index % len(KHUNG)]
        for _ in range(_THU_TOI_DA):
            slots = frame.sinh(rng)
            canonical = rng.choice(frame.mau).format(**slots)
            question, kinds = bien_the(canonical, rng, slots.get("xung_ho", "mình"))
            if question not in seen:
                break
        else:
            raise RuntimeError(
                f"Khung {frame.id!r} không đủ câu hỏi duy nhất: đã sinh "
                f"{counts[frame.id]} câu, thử thêm {_THU_TOI_DA} lần vẫn trùng. "
                "Cần bổ sung mẫu câu hoặc biến thể có ý nghĩa."
            )

        oracle = frame.dap_an(slots)
        seen.add(question)
        counts[frame.id] += 1
        yield {
            "id": f"sinh-{index + 1:07d}",
            "khung": frame.id,
            "chu_de": frame.chu_de,
            "question": question,
            "history": slots.get("lich_su", []),
            "kieu": kinds,
            "slots": slots,
            **{key: oracle[key] for key in _ORACLE_FIELDS},
        }


def _so_khong_am(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("n phải là số nguyên") from exc
    if number < 0:
        raise argparse.ArgumentTypeError("n không được âm")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--n", type=_so_khong_am, default=100000)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    start = time.perf_counter()
    count = 0
    try:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as output:
            for row in sinh_cau(args.n, args.seed):
                output.write(json.dumps(row, ensure_ascii=False) + "\n")
                count += 1
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(2, f"Không thể sinh đề ({count} câu đã ghi): {exc}\n")
    print(json.dumps({
        "n": count,
        "seed": args.seed,
        "out": str(args.out),
        "so_khung": min(count, len(KHUNG)),
        "thoi_gian_giay": round(time.perf_counter() - start, 3),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
