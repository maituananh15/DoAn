"""Kiểu dữ liệu chung; không phụ thuộc mã trả lời hoặc bộ tính của Emily."""
from dataclasses import dataclass
from random import Random
from typing import Callable


@dataclass(frozen=True)
class Khung:
    id: str
    chu_de: str
    mau: list[str]
    sinh: Callable[[Random], dict]
    dap_an: Callable[[dict], dict]


def so(value: int, unit: str = '') -> list[str]:
    """Các cách viết cùng một số, giữ đơn vị để tránh khớp số không liên quan."""
    tail = (' ' + unit) if unit and unit != '%' else unit
    return list(dict.fromkeys([str(value) + tail, f'{value:,}'.replace(',', '.') + tail,
                              f'{value:02d}' + tail]))


def oracle(groups, dieu, can_biet='bao_nhieu_tien', cam=()):
    return dict(phai_co=groups, khong_duoc_co=list(cam), dieu=[dieu], can_biet=can_biet)
