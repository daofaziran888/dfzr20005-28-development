"""印签授权相关时间工具：统一解析授权时段和动作时间，业务动作可显式传入时间便于测试。"""
from __future__ import annotations

from datetime import datetime


def parse_time(value: object) -> datetime | None:
    """把 ISO 字符串或 datetime 解析成带秒精度的时间；空值或非法值返回 None。"""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.replace(microsecond=0)
    text = str(value).strip().replace("T", " ")
    # 兼容 "YYYY-MM-DD HH:MM:SS" 与 "YYYY-MM-DD HH:MM"
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def now() -> datetime:
    return datetime.now().replace(microsecond=0)


def format_time(value: datetime | None) -> str:
    if value is None:
        return ""
    return value.strftime("%Y-%m-%d %H:%M:%S")
