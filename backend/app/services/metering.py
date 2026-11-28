"""换表起读与能耗计算共享的读数工具。

核心约定：空值（None / 空串）表示起读「未知」，与真实读数 0 严格区分。
未知起读不得按 0 代算用量，计算结果返回 None 由调用方挂起签认。
"""
from __future__ import annotations

from typing import Any


def is_known_reading(value: Any) -> bool:
    """读数是否已确认：真实 0 也算已知，None/空串/纯空白才算未知。"""
    if value is None:
        return False
    if isinstance(value, str) and not value.strip():
        return False
    return True


def parse_reading(value: Any) -> float | None:
    """把读数解析成数值；未知或无法解析时返回 None，绝不回退为 0。"""
    if not is_known_reading(value):
        return None
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def compute_usage(start: Any, current: Any) -> float | None:
    """实用度数 = 本次读数 - 起读。

    起读未知（含空值）时返回 None；真实起读 0 时照常计算（如 140 - 0 = 140）。
    """
    start_value = parse_reading(start)
    current_value = parse_reading(current)
    if start_value is None or current_value is None:
        return None
    return current_value - start_value


def round_number(value: float) -> Any:
    """整数值去掉小数点，保持与抄表读数展示习惯一致。"""
    if value is None:
        return None
    if float(value).is_integer():
        return int(value)
    return round(value, 4)
